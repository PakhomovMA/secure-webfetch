"""Operator-only macOS relay for an approved HTTP Negotiate proxy."""
import argparse
import asyncio
import ctypes
import fcntl
import os
import socket
from contextlib import ExitStack
from pathlib import Path
from urllib.parse import urlsplit

from .contract import Denial
from .policy import PolicyStore

ROOT = Path(__file__).resolve().parents[1]


class Connector:
    def release(self, handle):
        self.lib.dmz_proxy_close(handle)

    def __init__(self, library, proxy):
        endpoint = urlsplit(proxy)
        if (endpoint.scheme != "http" or not endpoint.hostname or not endpoint.port or
                endpoint.username is not None or endpoint.path or endpoint.query or endpoint.fragment):
            raise ValueError("provide the fixed operator HTTP proxy as http://host:port")
        self.proxy = proxy.encode("ascii")
        self.lib = ctypes.CDLL(str(library))
        try:
            self.open_tunnel = self.lib.dmz_proxy_open_v1
        except AttributeError:
            raise ValueError("incompatible DMZ proxy library; re-install the bundle or run scripts/build-proxy") from None
        self.open_tunnel.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.POINTER(ctypes.c_int),
                                            ctypes.POINTER(ctypes.c_long)]
        self.open_tunnel.restype = ctypes.c_void_p
        self.lib.dmz_proxy_close.argtypes = [ctypes.c_void_p]
        self.lib.dmz_proxy_close.restype = None

    def connect(self, ip):
        fd = ctypes.c_int(-1)
        status = ctypes.c_long()
        handle = self.open_tunnel(self.proxy, ip.encode("ascii"), ctypes.byref(fd), ctypes.byref(status))
        if not handle:
            print(f"upstream CONNECT failed (HTTP {status.value or 'unavailable'}).", flush=True)
            raise OSError("proxy refused tunnel")
        try:
            return socket.socket(fileno=os.dup(fd.value)), handle
        except BaseException:
            self.lib.dmz_proxy_close(handle)
            raise


async def copy(reader, writer):
    while data := await reader.read(32768):
        writer.write(data)
        await writer.drain()


class Relay:
    def __init__(self, store, connector):
        self.store, self.connector = store, connector
        self.active = 0

    async def handle(self, reader, writer):
        if self.active >= 8:
            writer.close()
            return
        self.active += 1
        established = False
        try:
            async with asyncio.timeout(20):
                async with asyncio.timeout(3):
                    header = await reader.readuntil(b"\r\n\r\n")
                request, *_ = header[:-4].split(b"\r\n")
                method, authority, version = request.decode("ascii").split(" ")
                host, port = authority.rsplit(":", 1)
                policy = self.store.current()
                if (method != "CONNECT" or version != "HTTP/1.1" or port != "443" or
                        policy.offline or host not in policy.hosts):
                    raise ValueError("destination")
                target, _ = await policy.endpoint(policy.authorize(f"https://{host}/"))
                # A connect attempt has its own six-second libcurl deadline. Reclaim
                # the handle even if this client disconnects during authentication.
                pending = asyncio.create_task(asyncio.to_thread(self.connector.connect, target))
                try:
                    sock, handle = await asyncio.shield(pending)
                except asyncio.CancelledError:
                    sock, handle = await pending
                    sock.close()
                    self.connector.release(handle)
                    raise
                with ExitStack() as resources:
                    resources.callback(self.connector.release, handle)
                    resources.callback(sock.close)
                    if self.store.current().version != policy.version:
                        raise Denial("POLICY_UNAVAILABLE")
                    source, sink = await asyncio.open_connection(sock=sock)
                    resources.callback(sink.close)
                    writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
                    await writer.drain()
                    established = True
                    tasks = [asyncio.create_task(copy(reader, sink)), asyncio.create_task(copy(source, writer))]
                    try:
                        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                    finally:
                        for task in tasks:
                            task.cancel()
                        await asyncio.gather(*tasks, return_exceptions=True)
        except Denial as error:
            if not established:
                writer.write(b"HTTP/1.1 403 " + error.code.encode("ascii") + b"\r\nConnection: close\r\n\r\n")
        except (ValueError, OSError, EOFError, asyncio.LimitOverrunError, TimeoutError):
            if not established:
                writer.write(b"HTTP/1.1 403 Forbidden\r\nConnection: close\r\n\r\n")
        finally:
            writer.close()
            self.active -= 1


async def lane(relay, compose):
    await run_lane(relay, [*compose, "exec", "-T", "gateway", "/opt/dmz/.venv/bin/python",
                           "-I", "-u", "/opt/dmz/dmz/uplink.py"])


async def run_lane(relay, argv):
    while True:
        proc = await asyncio.create_subprocess_exec(
            *argv, stdin=asyncio.subprocess.PIPE,
            env={k: os.environ[k] for k in ("PATH", "HOME", "DOCKER_CONTEXT", "DMZ_CONFIG_DIR",
                 "DMZ_PORT", "COMPOSE_PROJECT_NAME", "DMZ_PUBLIC") if k in os.environ},
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, limit=4096)
        try:
            if await proc.stdout.readline() == b"DMZ/1\n":
                await relay.handle(proc.stdout, proc.stdin)
        finally:
            proc.stdin.close()
            if proc.returncode is None:
                try:
                    await asyncio.wait_for(proc.wait(), 2)
                except TimeoutError:
                    proc.kill()
            await proc.wait()
        await asyncio.sleep(0.1 if proc.returncode == 0 else 1)


async def main():
    from .local import config_dir
    parser = argparse.ArgumentParser()
    parser.add_argument("--proxy", required=True)
    parser.add_argument("--enabled", type=Path, required=True)
    args = parser.parse_args()
    library = ROOT / "offline/bin/dmz-proxy.dylib"
    if not library.is_file():
        library = ROOT / ".runtime/dmz-proxy.dylib"
    connector = Connector(library, args.proxy)
    store = PolicyStore(config_dir() / "policy/policy.json", True)
    if store.current().offline:
        raise ValueError("select a public policy for the operator relay")
    compose = ["docker", "compose", "--env-file", "/dev/null", "-f", str(ROOT / "compose.yaml"),
               "-f", str(ROOT / "docker/proxy.yaml")]
    with (config_dir() / "relay.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        relay = Relay(store, connector)
        async with asyncio.TaskGroup() as group:
            lanes = [group.create_task(lane(relay, compose)) for _ in range(4)]
            while args.enabled.is_file():
                await asyncio.sleep(0.25)
            for task in lanes:
                task.cancel()


if __name__ == "__main__":
    asyncio.run(main())
