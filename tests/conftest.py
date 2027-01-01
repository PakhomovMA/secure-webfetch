import asyncio
import json
import os
import socket
import subprocess
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


class Stack:
    def __init__(self, scratch):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        self.url = f"https://127.0.0.1:{port}"
        self.env = {
            **os.environ,
            "COMPOSE_PROJECT_NAME": "dmz-test-" + uuid4().hex[:10],
            "DMZ_CONFIG_DIR": str(scratch / "config"),
            "DMZ_PORT": str(port),
            "DMZ_BROKER_SOCKET": str(scratch / "run/start.sock"),
            "DMZ_LAZY": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        self.scratch = scratch

    def compose(self, *args, check=True):
        return subprocess.run(
            ["docker", "compose", *args],
            env=self.env,
            check=check,
            capture_output=True,
            text=True,
            timeout=75,
        )

    @asynccontextmanager
    async def session(self):
        env = {k: self.env[k] for k in ("DMZ_PORT", "DMZ_CONFIG_DIR", "DMZ_BROKER_SOCKET", "DMZ_LAZY")}
        server = StdioServerParameters(
            command=sys.executable, args=["-B", "-m", "dmz.adapter"], env=env
        )
        async with stdio_client(server) as (read, write), ClientSession(read, write) as client:
            await client.initialize()
            yield client

    async def call(self, path="guide", host="docs", **fields):
        async with httpx.AsyncClient(verify=self.tls, trust_env=False, timeout=22) as client:
            reply = await client.post(
                self.url + "/v1/fetch",
                headers={"x-dmz-client": "mcp-v1"},
                json={"url": f"https://{host}.fixture.test/{path}", **fields},
            )
            reply.raise_for_status()
            return reply.json()

    def counts(self):
        code = """import httpx,ssl
c=ssl.create_default_context(cafile='/trust/fixture.pem')
with httpx.Client(transport=httpx.HTTPTransport(uds="/origin/fixture.sock",verify=c),trust_env=False) as client:
 print(client.get('https://127.0.0.1:9443/counts',extensions={'sni_hostname':'docs.fixture.test'}).text)
"""
        return json.loads(self.compose("exec", "-T", "fixture", "python", "-B", "-c", code).stdout)


@pytest.fixture(scope="session")
def stack(tmp_path_factory):
    instance = Stack(tmp_path_factory.mktemp("compose"))
    from dmz.provision import provision
    import ssl

    config = Path(instance.env["DMZ_CONFIG_DIR"])
    provision(config)
    instance.tls = ssl.create_default_context(cafile=str(config / "tls/ca.pem"))
    instance.tls.load_cert_chain(config / "tls/client.pem", config / "tls/client.key")
    socket_path = Path(instance.env["DMZ_BROKER_SOCKET"])
    broker = subprocess.Popen(
        [sys.executable, "-B", "-m", "dmz.broker", str(socket_path)], env=instance.env
    )
    try:
        for _ in range(100):
            if socket_path.is_socket():
                break
            assert broker.poll() is None
            time.sleep(0.1)
        assert socket_path.is_socket()
        assert not instance.compose("ps", "-aq").stdout.strip()

        async def first():
            async with instance.session() as mcp:
                reply = await mcp.call_tool("secure_fetch", {"url": "https://docs.fixture.test/guide"})
                assert reply.structuredContent["status"] == "ok", reply

        started = time.monotonic()
        asyncio.run(first())
        instance.start_seconds = time.monotonic() - started
        instance.worker_id = instance.compose("ps", "-q", "worker").stdout.strip()
        assert instance.worker_id
        yield instance
    finally:
        broker.terminate()
        broker.wait(timeout=50)
        instance.compose("down", "--volumes", "--timeout", "5")
        assert not instance.compose("ps", "-aq").stdout.strip()
