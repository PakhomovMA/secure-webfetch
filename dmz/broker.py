"""Optional operator process. Accept exactly READY and run one preloaded Compose plan."""

import asyncio
import os
import shutil
import signal
import stat
import sys
from pathlib import Path

import httpx

from .local import client_context, is_ready, loopback_url

ROOT = Path(__file__).resolve().parents[1]


async def serve(socket_path):
    docker = shutil.which("docker")
    if not docker:
        raise SystemExit("Docker CLI required for the operator broker")
    # Snapshot the trusted operator's fully resolved plan before accepting clients.
    # A later tool call cannot select a Compose file, an image build or an argv.
    env = {
        k: v
        for k, v in os.environ.items()
        if k in {"PATH", "HOME", "DOCKER_CONTEXT", "COMPOSE_PROJECT_NAME", "DMZ_PORT", "DMZ_CONFIG_DIR"}
    }
    load = await asyncio.create_subprocess_exec(
        docker,
        "compose",
        "-f",
        str(ROOT / "compose.yaml"),
        "config",
        cwd=ROOT,
        env=env,
        stdout=asyncio.subprocess.PIPE,
    )
    plan, _ = await load.communicate()
    if load.returncode:
        raise SystemExit("invalid compose configuration")
    lock = asyncio.Lock()
    socket_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = socket_path.parent.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise SystemExit("broker requires a private operator-owned socket directory")
    if socket_path.exists():
        raise SystemExit("broker socket already exists")

    async def ready():
        async with (
            asyncio.timeout(3),
            httpx.AsyncClient(
                base_url=loopback_url(), verify=client_context(), trust_env=False
            ) as client,
        ):
            return await is_ready(client)

    async def start():
        async with lock:
            if await ready():
                return True
            proc = await asyncio.create_subprocess_exec(
                docker,
                "compose",
                "-f",
                "-",
                "up",
                "-d",
                "--no-build",
                "--pull",
                "never",
                "--wait",
                "--wait-timeout",
                "35",
                cwd="/",
                env=env,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            try:
                async with asyncio.timeout(44):
                    await proc.communicate(plan)
                return proc.returncode == 0 and await ready()
            finally:
                if proc.returncode is None:
                    proc.kill()
                    await proc.wait()

    clients = set()
    starting = None

    async def handle(reader, writer):
        nonlocal starting
        task = asyncio.current_task()
        clients.add(task)
        try:
            if len(clients) <= 16:
                async with asyncio.timeout(2):
                    line = await reader.readline()
                if line == b"READY\n":
                    if starting is None or starting.done():
                        starting = asyncio.create_task(start())
                    if await asyncio.shield(starting):
                        writer.write(b"READY\n")
                        await writer.drain()
        except OSError, TimeoutError, ValueError:
            pass
        finally:
            clients.discard(task)
            writer.close()
            await writer.wait_closed()

    stop = asyncio.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        asyncio.get_running_loop().add_signal_handler(sig, stop.set)
    async with await asyncio.start_unix_server(handle, path=socket_path, limit=32, backlog=16):
        socket_path.chmod(0o600)
        try:
            await stop.wait()
        finally:
            for task in list(clients):
                task.cancel()
            await asyncio.gather(*clients, return_exceptions=True)
            if starting is not None:
                starting.cancel()
                await asyncio.gather(starting, return_exceptions=True)
            socket_path.unlink(missing_ok=True)


if __name__ == "__main__":
    asyncio.run(
        serve(
            Path(sys.argv[1])
            if len(sys.argv) > 1
            else Path.home() / ".local/run/retrieval-dmz/start.sock"
        )
    )
