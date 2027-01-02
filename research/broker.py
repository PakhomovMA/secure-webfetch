"""Trusted host operator. No Docker endpoint, image, model or argv in the RPC schema."""

import argparse
import asyncio
import fcntl
import json
import logging
import os
import signal
import stat
import sys
import time
from contextlib import nullcontext
from urllib.parse import urlencode
from uuid import uuid4

import httpx
from pydantic import ValidationError

from dmz.contract import Denial
from dmz.local import client_context, config_dir, loopback_url

from .activation import operator_lock
from .contract import Error, Task, socket_path
from .native import provider
from .refinement import RefinementDenied
from .turn import ManagedSearch, Stop, Turn, require

IMAGE = "dmz-research:db1b751"
SANDBOX = (
    "--pull=never",
    "--network=none",
    "--read-only",
    "--cap-drop=ALL",
    "--security-opt=no-new-privileges",
    "--user=65532:65532",
    "--log-driver=none",
    "--pids-limit=24",
    "--cpus=0.5",
    "--memory=128m",
    "--memory-swap=128m",
    "--ulimit=nofile=64:64",
    "--ulimit=core=0",
    "--ipc=none",
    "--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=8m,uid=65532,gid=65532,mode=700",
)
PIPE = asyncio.subprocess.PIPE


async def docker(*args):
    return await asyncio.create_subprocess_exec(
        "docker",
        *args,
        cwd="/",
        stdin=PIPE,
        stdout=PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        env={k: os.environ[k] for k in ("PATH", "HOME", "DOCKER_CONTEXT") if k in os.environ},
    )


async def output(*args):
    proc = await docker(*args)
    try:
        async with asyncio.timeout(8):
            data, _ = await proc.communicate()
            require(proc.returncode == 0, "UNAVAILABLE")
            return data
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()


class SearchClient:
    """SearXNG is reachable only inside its networkless namespace."""

    def __init__(self, container):
        self.container = container

    async def search(self, query):
        # Keep even synthetic queries out of Docker exec metadata.
        data = urlencode({"q": query, "format": "json", "pageno": "1"}).encode()
        proc = await docker("exec", "-i", self.container, "nc", "127.0.0.1", "8080")
        try:
            async with asyncio.timeout(10):
                proc.stdin.write(
                    b"POST /search HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n"
                    b"Content-Type: application/x-www-form-urlencoded\r\n"
                    + f"Content-Length: {len(data)}\r\n\r\n".encode()
                    + data
                )
                await proc.stdin.drain()
                header = await proc.stdout.readuntil(b"\r\n\r\n")
                require(header.startswith(b"HTTP/1.1 200 "), "UNAVAILABLE")
                size = int(header.lower().split(b"content-length: ")[1].split(b"\r")[0])
                require(0 < size <= 131072, "LIMIT")
                body = await proc.stdout.readexactly(size)
                return json.loads(body)
        finally:
            proc.stdin.close()
            if proc.returncode is None:
                try:
                    async with asyncio.timeout(1):
                        await proc.wait()
                except TimeoutError:
                    proc.kill()
                    await proc.wait()


class Fixture(SearchClient):
    profile = "offline-scripted"
    model = "scripted"

    async def infer(self, context):
        history = context["untrusted"]
        steps = [
            ("search_index", {"words": list(range(len(context["words"])))}),
            ("read_result", {"index": 0}),
        ]
        if context["mode"] == "deep" and len(context["words"]) > 1:
            steps.append(("search_index", {"words": [0]}))
        steps.append(("read_result", {"index": 1}))
        if context["next_step"] not in ("finish", "read_or_finish", "explore") and len(
            history
        ) < len(steps):
            name, args = steps[len(history)]
            return {"name": name, "args": args, "tokens": 1}
        else:
            ids = [
                row["untrusted_external_content"]["passages"][0]["id"]
                for row in history
                if row["name"] == "read_result"
            ]
            return {"selection": {"passages": ids}, "tokens": 1}


async def run_agent(turn, image, metrics):
    started = time.monotonic()
    name = "dmz-turn-" + turn.request_id.hex
    proc = await docker("run", "--rm", "-i", "--name", name, *SANDBOX, image)
    try:
        require(json.loads(await proc.stdout.readline()) == {"op": "ready"}, "UNAVAILABLE")
        metrics["start_ms"] = round((time.monotonic() - started) * 1000, 2)
        reply = {"task": turn.task.task}
        while True:
            proc.stdin.write(json.dumps(reply).encode() + b"\n")
            await proc.stdin.drain()
            frame = json.loads(await proc.stdout.readline())
            if frame["op"] == "done":
                for field in ("peak_kib", "cpu_usec"):
                    require(type(frame[field]) is int and 0 <= frame[field] <= 100000000)
                    metrics[field] = frame[field]
                require(await proc.wait() == 0, "UNAVAILABLE")
                return await turn.report()
            reply = await turn.step(frame)
    finally:
        proc.stdin.close()
        if proc.returncode is None:
            try:
                async with asyncio.timeout(1):
                    await proc.wait()
            except TimeoutError:
                await output("rm", "-f", name)
            finally:
                if proc.returncode is None:
                    proc.kill()
                    await proc.wait()


async def execute(task, request_id, image, backend, public, metrics):
    async with (
        asyncio.timeout(90 if task.mode == "deep" or public else 45),
        (
            nullcontext(backend)
            if isinstance(backend, Fixture)
            else provider(backend.search, public)
        ) as services,
        httpx.AsyncClient(
            base_url=loopback_url(),
            verify=client_context(),
            trust_env=False,
            timeout=22,
            headers={"Accept-Encoding": "identity"},
        ) as client,
    ):
        turn = Turn(task, request_id, client, services, public)
        try:
            await turn.check()
            return await run_agent(turn, image, metrics)
        finally:
            if turn.state.trace:
                metrics["decisions"] = turn.state.trace.copy()
            turn.state.close()


async def serve(
    public, local_eval=False, on_ready=None, audit=True, search_container=None, idle=None,
    activation_fd=None,
):
    # Auto mode inherits a lock from the client that started the supervisor.
    with operator_lock() if activation_fd is None else nullcontext(activation_fd) as lock:
        if activation_fd is None:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            os.pwrite(lock, b"0", 0)
        await serve_locked(public, local_eval, on_ready, audit, search_container, idle, lock)


async def serve_locked(public, local_eval, on_ready, audit, search_container, idle, lock):
    path = socket_path()
    info = path.parent.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077)
    require(not path.exists() and not path.is_symlink())
    image = (await output("image", "inspect", "--format={{.Id}}", IMAGE)).decode().strip()
    if public:
        services = (
            SearchClient(search_container) if search_container else ManagedSearch(config_dir())
        )
    else:
        fixture = (
            (
                await output(
                    "run",
                    "--rm",
                    "-d",
                    "--pull=never",
                    "--network=none",
                    f"--label=dmz.fixture.pid={os.getpid()}",
                    "--log-driver=none",
                    "--read-only",
                    "--cap-drop=ALL",
                    "--security-opt=no-new-privileges",
                    "--pids-limit=80",
                    "--cpus=1",
                    "--memory=384m",
                    "--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=16m",
                    "--tmpfs=/var/cache/searxng:rw,noexec,nosuid,nodev,size=16m,uid=977,gid=977",
                    "-e",
                    "GRANIAN_HOST=127.0.0.1",
                    "-e",
                    "GRANIAN_WORKERS=1",
                    "dmz-searx:fixture",
                )
            )
            .decode()
            .strip()
        )
        services = (SearchClient if local_eval else Fixture)(fixture)
    clients = set()
    activity = asyncio.Event()
    last_active = time.monotonic()

    async def handle(reader, writer):
        nonlocal last_active
        request_id = uuid4()
        started = time.monotonic()
        metrics = {}
        clients.add(asyncio.current_task())
        activity.set()
        jobs = []
        code = "UNAVAILABLE"
        try:
            require(len(clients) <= 2, "BUSY")
            async with asyncio.timeout(2):
                task = Task.model_validate_json(await reader.readuntil(b"\n"))
            job = asyncio.create_task(execute(task, request_id, image, services, public, metrics))
            gone = asyncio.create_task(reader.read(1))
            jobs = [job, gone]
            await asyncio.wait(jobs, return_when=asyncio.FIRST_COMPLETED)
            if gone.done():
                code = "CANCELLED"
                return
            result = job.result()
            code = "OK"
            metrics.update(
                searches=result.searches, fetches=result.fetches, calls=result.model_calls
            )
        except (Denial, Stop) as exc:
            code = str(exc)
            if isinstance(exc, RefinementDenied):
                metrics["refinement_denial"] = exc.reason
        except asyncio.CancelledError:
            code = "CANCELLED"
            raise
        except ValidationError:
            code = "INVALID_TASK" if not jobs else "INVALID_STEP"
        except TimeoutError, httpx.TimeoutException:
            code = "TIMEOUT"
        except Exception:  # noqa: BLE001 - never expose dependency exceptions over RPC
            code = "UNAVAILABLE"
        finally:
            for job in jobs:
                if not job.done():
                    job.cancel()
            await asyncio.gather(*jobs, return_exceptions=True)
            clients.discard(asyncio.current_task())
            last_active = time.monotonic()
            activity.set()
            if audit:
                metrics.update(
                    request_id=str(request_id),
                    code=code,
                    ms=round((time.monotonic() - started) * 1000, 2),
                )
                print(json.dumps(metrics), file=sys.stderr)
            if code == "CANCELLED":
                writer.close()
        try:
            if code != "OK":
                result = Error.create(request_id=request_id, code=code)
            writer.write(result.model_dump_json().encode() + b"\n")
            await writer.drain()
        except OSError:
            pass
        finally:
            writer.close()

    stop = asyncio.Event()

    async def wait_idle():
        while True:
            activity.clear()
            if clients:
                await activity.wait()
                continue
            remaining = idle - (time.monotonic() - last_active)
            if remaining <= 0:
                return
            try:
                async with asyncio.timeout(remaining):
                    await activity.wait()
            except TimeoutError:
                pass

    for sig in (signal.SIGTERM, signal.SIGINT):
        asyncio.get_running_loop().add_signal_handler(sig, stop.set)
    try:
        if not public:
            for _ in range(50):
                try:
                    require((await services.search("validation"))["results"])
                    break
                except Stop, asyncio.IncompleteReadError, OSError:
                    await asyncio.sleep(0.2)
            else:
                raise Stop("UNAVAILABLE")
        async with await asyncio.start_unix_server(handle, path, limit=2048, backlog=4):
            path.chmod(0o600)
            os.pwrite(lock, b"1", 0)
            last_active = time.monotonic()
            if on_ready:
                await on_ready(stop)
            elif idle is not None:
                print("Research broker ready", file=sys.stderr, flush=True)
                tasks = [asyncio.create_task(wait_idle()), asyncio.create_task(stop.wait())]
                try:
                    await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                finally:
                    for task in tasks:
                        task.cancel()
                    await asyncio.gather(*tasks, return_exceptions=True)
            else:
                await stop.wait()
    finally:
        for client in clients:
            client.cancel()
        await asyncio.gather(*clients, return_exceptions=True)
        if not public:
            await output("rm", "-f", fixture)


if __name__ == "__main__":
    logging.disable(logging.INFO)
    parser = argparse.ArgumentParser()
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--public", action="store_true")
    modes.add_argument("--managed", action="store_true")
    modes.add_argument("--local-eval", action="store_true")
    args = parser.parse_args()
    if args.public or args.managed:
        from .cli import main

        asyncio.run(main())
    else:
        asyncio.run(serve(False, args.local_eval))
