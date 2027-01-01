"""Cold stdio and installed OpenCode against a disposable offline operator."""

import asyncio
import json
import os
import shutil
import subprocess
import threading
import time
from contextlib import asynccontextmanager
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest
from conftest import Stack
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from test_opencode import Model

ROOT = Path.cwd()
pytestmark = pytest.mark.skipif(os.getenv("DMZ_RESEARCH_TEST") != "1", reason="make research-test")


@asynccontextmanager
async def session(env):
    params = StdioServerParameters(
        command=str(ROOT / "scripts/research-mcp"), args=["--auto"], env=env
    )
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()
        assert [x.name for x in (await client.list_tools()).tools] == ["research"]
        yield client


async def until(condition, seconds=15):
    async with asyncio.timeout(seconds):
        while not condition():
            await asyncio.sleep(0.1)


def run_opencode(work, env):
    with ThreadingHTTPServer(("127.0.0.1", 0), Model) as model:
        model.requests, model.url, model.attempt = [], "", None
        model.tool, model.arguments = "zc_research", {"task": "transaction validation"}
        spec = json.loads((ROOT / "research/opencode.json").read_text())
        spec["mcp"]["servers"]["zc"]["command"] = [str(ROOT / "scripts/research-mcp"), "--auto"]
        spec["mcp"]["servers"]["zc"]["environment"] = env
        spec.update(
            model="localfixture/fixture",
            policies=[
                {"action": "provider.use", "resource": "*", "effect": "deny"},
                {"action": "provider.use", "resource": "localfixture", "effect": "allow"},
            ],
            providers={
                "localfixture": {
                    "package": "@opencode/ai/providers/openai-compatible",
                    "name": "Synthetic",
                    "settings": {
                        "baseURL": f"http://127.0.0.1:{model.server_port}/v1",
                        "apiKey": "fixture-only",
                    },
                    "models": {"fixture": {"name": "Fixture"}},
                }
            },
        )
        (work / "opencode.json").write_text(json.dumps(spec))
        thread = threading.Thread(target=model.serve_forever, daemon=True)
        thread.start()
        try:
            isolated = {
                k: os.environ[k] for k in ("PATH", "UV_PROJECT_ENVIRONMENT") if k in os.environ
            }
            isolated.update(
                HOME=str(work), OPENCODE_DISABLE_MODELS_FETCH="1", OPENCODE_DISABLE_CLAUDE_CODE="1"
            )
            isolated.update(
                {f"XDG_{key}_HOME": str(work / key) for key in ("DATA", "CONFIG", "CACHE", "STATE")}
            )
            engine = (
                subprocess.check_output(
                    ["docker", "context", "inspect", "--format={{.Endpoints.docker.Host}}"],
                    text=True,
                    timeout=5,
                )
                .strip()
                .removeprefix("unix://")
            )
            socket_dir = Path(env["DMZ_CONFIG_DIR"]).resolve()
            profile = (
                "(version 1)(allow default)(deny network-outbound)"
                '(allow network-outbound (remote ip "localhost:*"))'
            )
            for path in (engine, "/var/run/docker.sock", socket_dir / "research.sock"):
                profile += f"(allow network-outbound (remote unix-socket (literal {json.dumps(str(path))})))"
            result = subprocess.run(
                [
                    "/usr/bin/sandbox-exec",
                    "-p",
                    profile,
                    shutil.which("opencode"),
                    "run",
                    "--agent",
                    "researcher",
                    "--format",
                    "json",
                    "transaction validation",
                ],
                cwd=work,
                env=isolated,
                text=True,
                capture_output=True,
                timeout=100,
                check=False,
            )
            assert result.returncode == 0, (result.stderr[-2000:], result.stdout[-2000:])
            assert {t["function"]["name"] for r in model.requests for t in r.get("tools", [])} == {
                "zc_research"
            }
            assert "rolls back" in str(model.requests), result.stdout[-2000:]
            assert "https://docs.fixture.test/guide" in str(model.requests)
        finally:
            model.shutdown()
            thread.join()


async def test_open_code_cold_concurrent_idle_and_restart(tmp_path):
    if not shutil.which("opencode") or not Path("/usr/bin/sandbox-exec").exists():
        pytest.skip("OpenCode and macOS sandbox are required for offline verification")
    root = tmp_path / "c"
    # Keep the activation socket below macOS sun_path's limit.
    env = {
        "DMZ_CONFIG_DIR": str(root),
        "DMZ_RESEARCH_AUTO_DEMO": "1",
        "DMZ_RESEARCH_IDLE_SECONDS": "3",
        "DMZ_RESEARCH_LIVE": "0",
    }
    if venv := os.getenv("UV_PROJECT_ENVIRONMENT"):
        env["UV_PROJECT_ENVIRONMENT"] = venv
    work = tmp_path / "project"
    work.mkdir()
    log = root / "activation.log"

    def contents():
        return log.read_text() if log.exists() else ""

    def project_id():
        projects = [
            line.split()[-1]
            for line in contents().splitlines()
            if line.startswith("Research fixture project ")
        ]
        assert len(projects) == 1
        return projects[0]

    def assert_project_removed(project):
        assert not subprocess.check_output(
            ["docker", "ps", "-aq", "--filter", f"label=com.docker.compose.project={project}"],
            text=True,
        ).strip()

    assert not (root / "research.sock").exists()
    async with session(dict(env, DMZ_RESEARCH_IDLE_SECONDS="0")) as broken:
        failure = await broken.call_tool("research", {"task": "transaction validation"})
        assert failure.isError and failure.structuredContent["code"] == "BROKER_OFFLINE"
        assert "idle timeout" in contents()
        assert not (root / "research.sock").exists()

    async with session(env) as mcp:
        bad = await mcp.call_tool("research", {"task": "https://example.test/"})
        assert bad.isError and bad.structuredContent["code"] == "INVALID_TASK"
        assert "Research broker ready" not in contents()
        start = time.monotonic()
        async with asyncio.TaskGroup() as group:
            group.create_task(asyncio.to_thread(run_opencode, work, env))
            await until(lambda: "Research fixture project " in contents(), seconds=12)
            second = await mcp.call_tool("research", {"task": "transaction validation"})
        assert not second.isError, (second, contents())
        assert '"code": "OK"' in contents()
        assert contents().count("Research broker ready") == 1
        assert contents().count('"code": "OK"') == 2, contents()
        print(f"OpenCode and concurrent MCP response after {time.monotonic() - start:.2f} s")

        # A request outlives the idle window and a disconnect cancels its job.
        first_project = project_id()
        stack = Stack(tmp_path)
        stack.env.update(COMPOSE_PROJECT_NAME=first_project, DMZ_CONFIG_DIR=str(root))

        def origin_busy():
            return bool(stack.counts()["active"].get("docs.fixture.test"))

        async with session(env) as another:
            pending = asyncio.create_task(another.call_tool("research", {"task": "slow"}))
            await until(origin_busy, seconds=8)
            await asyncio.sleep(3.2)
            assert (root / "research.sock").is_socket() and origin_busy()
            pending.cancel()
            await asyncio.gather(pending, return_exceptions=True)
        await until(lambda: '"code": "CANCELLED"' in contents())
        assert not origin_busy()
        await until(lambda: not (root / "research.sock").exists())
        # A new request can arrive while the prior operator is still cleaning up.
        denied = await mcp.call_tool("research", {"task": "denied"})
        assert denied.isError and denied.structuredContent["code"] == "DENIED_REDIRECT", contents()
        second_project = project_id()
        assert second_project != first_project
        assert_project_removed(first_project)
        await until(lambda: "Research operator stopped" in contents())
        assert_project_removed(second_project)
        print("Operator stopped twice and removed both Compose projects")
