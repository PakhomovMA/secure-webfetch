import asyncio
import json
import subprocess

import httpx


async def test_persistent_process_crash_restart(stack):
    def epoch():
        info = json.loads(subprocess.check_output(["docker", "inspect", stack.worker_id]))[0]
        return info["State"]["StartedAt"]

    old = epoch()
    stack.compose(
        "exec", "-T", "worker", "python", "-B", "-c", "import os,signal;os.kill(1, signal.SIGTERM)"
    )
    async with httpx.AsyncClient(base_url=stack.url, verify=stack.tls, trust_env=False) as client:
        async with asyncio.timeout(24):
            while True:
                try:
                    if epoch() != old and (await client.get("/ready", timeout=2)).status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                await asyncio.sleep(0.2)
    async with stack.session() as mcp:
        answer = await mcp.call_tool("secure_fetch", {"url": "https://docs.fixture.test/plain"})
    assert answer.structuredContent["status"] == "ok"
    assert stack.compose("ps", "-q", "worker").stdout.strip() == stack.worker_id
