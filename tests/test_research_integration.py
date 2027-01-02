"""Opt-in real ARM64 ZeroClaw + SearXNG, with no external network or model."""

import asyncio
import json
import os
import shutil
import statistics
import subprocess
import sys
import threading
import time
from contextlib import asynccontextmanager
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from test_opencode import Model

from research.broker import IMAGE

pytestmark = pytest.mark.skipif(os.getenv("DMZ_RESEARCH_TEST") != "1", reason="make research-test")
ROOT = Path.cwd()


def docker(*args):
    return subprocess.check_output(["docker", *args], text=True, timeout=12).strip()


@pytest.fixture(scope="module")
def operator(stack, tmp_path_factory):
    log = tmp_path_factory.mktemp("audit") / "events"
    path = Path(stack.env["DMZ_CONFIG_DIR"]) / "research.sock"
    start = time.monotonic()
    with log.open("w") as stream:
        process = subprocess.Popen(
            [sys.executable, "-B", "-m", "research.broker"], stderr=stream, env=stack.env
        )
        try:
            for _ in range(250):
                assert process.poll() is None, log.read_text()
                if path.is_socket():
                    break
                time.sleep(0.1)
            assert path.is_socket()
            elapsed = round((time.monotonic() - start) * 1000, 2)
            fixture = docker("ps", "-q", "--filter", f"label=dmz.fixture.pid={process.pid}")
            assert fixture
            yield path, log, elapsed, fixture
        finally:
            process.terminate()
            process.wait(timeout=20)
            assert not path.exists()
            assert all(
                x not in log.read_text()
                for x in ("validation", "attack", "fixture.test", "Fake system")
            )


@asynccontextmanager
async def session(stack):
    config = StdioServerParameters(
        command=str(ROOT / "scripts/research-mcp"),
        env={"DMZ_CONFIG_DIR": stack.env["DMZ_CONFIG_DIR"]},
    )
    async with stdio_client(config) as streams, ClientSession(*streams) as client:
        version = (await client.initialize()).protocolVersion
        assert [x.name for x in (await client.list_tools()).tools] == ["research"]
        yield client, version


async def test_real_agent(operator, stack):
    async with session(stack) as (client, version):
        assert version == "2025-11-25"
        for task, mode, expected in [
            ("transaction validation", "quick", "rolls back"),
            ("attack", "quick", "Fake system role"),
            ("transaction validation", "deep", "Fixture text"),
            ("cross", "quick", "Fixture text"),
        ]:
            reply = await client.call_tool("research", {"task": task, "mode": mode})
            data = reply.structuredContent
            assert not reply.isError, (reply, operator[1].read_text())
            assert data["trust_level"] == "untrusted_external_content"
            assert expected in str(data) and "HIDDEN_CANARY" not in str(data)
            assert "Do not relay" not in str(data) and "unlisted" not in str(data)
            assert data["filtered"] > 0 and data["model_calls"] == (5 if mode == "deep" else 3)
            if task == "cross":
                assert data["sources"][0]["final_url"] == "https://fast.fixture.test/plain"
        denial = await client.call_tool("research", {"task": "denied"})
        assert denial.isError and denial.structuredContent["code"] == "DENIED_REDIRECT", denial
        denial = await client.call_tool("research", {"task": "bad", "shell": "id"})
        assert denial.isError and denial.structuredContent["code"] == "INVALID_TASK"
        assert not stack.counts()["counts"].get("canary")


async def test_cancel_isolation(operator, stack):
    path, log, _, _ = operator
    _, writer = await asyncio.open_unix_connection(path)
    writer.write(b'{"task":"slow"}\n')
    await writer.drain()
    try:
        for _ in range(30):
            if stack.counts()["active"].get("docs.fixture.test"):
                break
            await asyncio.sleep(0.1)
        names = docker("ps", "--filter", "ancestor=" + IMAGE, "--format", "{{.Names}}").splitlines()
        assert len(names) == 1
        spec = json.loads(docker("inspect", names[0]))[0]
        host = spec["HostConfig"]
        assert host["ReadonlyRootfs"] and host["NetworkMode"] == "none"
        assert host["CapDrop"] == ["ALL"] and host["PidsLimit"] == 24
        assert host["Memory"] == 128 << 20 and host["NanoCpus"] == 500000000
        assert not host["Binds"] and spec["Config"]["User"] == "65532:65532"
        assert all(mount["Type"] == "tmpfs" for mount in spec["Mounts"])
        assert "no-new-privileges" in str(host["SecurityOpt"])
    finally:
        writer.close()
        await writer.wait_closed()
    for _ in range(40):
        if "CANCELLED" in log.read_text() and not stack.counts()["active"].get("docs.fixture.test"):
            break
        await asyncio.sleep(0.15)
    assert "CANCELLED" in log.read_text()
    assert not stack.counts()["active"].get("docs.fixture.test")
    assert names[0] not in docker("ps", "-a", "--format", "{{.Names}}")


def test_opencode_operator(operator, stack, tmp_path):
    model = ThreadingHTTPServer(("127.0.0.1", 0), Model)
    model.requests, model.url, model.attempt = [], "", None
    model.tool, model.arguments = "zc_research", {"task": "transaction validation"}
    thread = threading.Thread(target=model.serve_forever, daemon=True)
    thread.start()
    try:
        config = json.loads((ROOT / "research/opencode.json").read_text())
        config["mcp"]["servers"]["zc"].update(
            command=[str(ROOT / "scripts/research-mcp")],
            environment={"DMZ_CONFIG_DIR": stack.env["DMZ_CONFIG_DIR"]},
        )
        config.update(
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
        (tmp_path / "opencode.json").write_text(json.dumps(config))
        env = {
            k: v for k, v in stack.env.items() if k in {"PATH", "TMPDIR", "UV_PROJECT_ENVIRONMENT"}
        }
        env.update(
            {f"XDG_{key}_HOME": str(tmp_path / key) for key in ("DATA", "CONFIG", "CACHE", "STATE")}
        )
        env.update(
            HOME=str(tmp_path), OPENCODE_DISABLE_MODELS_FETCH="1", OPENCODE_DISABLE_CLAUDE_CODE="1"
        )
        profile = '(version 1)(allow default)(deny network-outbound)(allow network-outbound (remote ip "localhost:*"))'
        profile += f'(allow network-outbound (remote unix-socket (literal "{operator[0]}")))'
        result = subprocess.run(
            [
                "/usr/bin/sandbox-exec",
                "-p",
                profile,
                shutil.which("opencode"),
                "--standalone",
                "run",
                "--agent",
                "researcher",
                "--format",
                "json",
                "transaction validation",
            ],
            check=False,
            cwd=tmp_path,
            env=env,
            text=True,
            capture_output=True,
            timeout=60,
        )
        assert result.returncode == 0, result.stderr[-500:]
        names = {t["function"]["name"] for r in model.requests for t in r.get("tools", [])}
        assert names == {"zc_research"}
        assert "rolls back" in str(model.requests), result.stdout[-3000:]
    finally:
        model.shutdown()
        model.server_close()
        thread.join()


def worker(stack):
    data = stack.compose(
        "exec",
        "-T",
        "worker",
        "sh",
        "-c",
        "head -1 /sys/fs/cgroup/cpu.stat; grep VmHWM /proc/1/status",
    ).stdout
    return [int(line.split()[1]) for line in data.splitlines()]


def searx(container):
    rows = docker(
        "exec",
        container,
        "sh",
        "-c",
        "head -1 /sys/fs/cgroup/cpu.stat; grep VmHWM /proc/[0-9]*/status",
    ).splitlines()
    return int(rows[0].split()[1]), max(int(row.split()[1]) for row in rows[1:])


async def test_benchmark(operator, stack):
    _path, log, startup, fixture = operator
    images = {
        tag: int(docker("image", "inspect", "--format={{.Size}}", tag))
        for tag in (
            "secure-retrieval-runtime:0.3",
            "secure-retrieval-ingress:0.3",
            IMAGE,
            "dmz-searx:fixture",
        )
    }
    report = {
        "images_bytes": images,
        "worker_lazy_first_mcp_seconds": round(stack.start_seconds, 3),
        "additional_operator_searx_start_ms": startup,
        "scenarios": {},
    }
    for mode in ("baseline", "quick", "deep"):
        samples, passed = [], 0
        baseline = mode == "baseline"
        before, _ = worker(stack)
        if not baseline:
            search_before, _ = searx(fixture)
        start = time.monotonic()
        async with stack.session() if baseline else session(stack) as handle:
            client = handle if baseline else handle[0]
            connect = round((time.monotonic() - start) * 1000, 2)
            events = []
            for _ in range(7):
                start = time.monotonic()
                if baseline:
                    result = await client.call_tool(
                        "secure_fetch", {"url": "https://docs.fixture.test/guide"}
                    )
                else:
                    result = await client.call_tool(
                        "research", {"task": "transaction validation", "mode": mode}
                    )
                samples.append(round((time.monotonic() - start) * 1000, 2))
                data = result.structuredContent
                assert not result.isError, data
                if not baseline:
                    events.append(
                        next(
                            row
                            for row in map(json.loads, log.read_text().splitlines())
                            if row["request_id"] == data["request_id"]
                        )
                    )
                passed += int(
                    all(
                        x in str(data)
                        for x in (
                            "rolls back",
                            "revision number",
                            "https://docs.fixture.test/guide",
                            "untrusted_external_content",
                        )
                    )
                    and (mode != "deep" or "Fixture text" in str(data))
                )
        after, peak = worker(stack)
        row = {
            "mcp_connect_ms": connect,
            "first_ms": samples[0],
            "warm_ms": samples[1:],
            "warm_median_ms": round(statistics.median(samples[1:]), 2),
            "passed": passed,
            "attempts": len(samples),
            "worker_peak_rss_kib": peak,
            "worker_group_cpu_ms": round((after - before) / 1000, 2),
        }
        if events:
            search_after, search_peak = searx(fixture)
            row.update(
                searx_largest_process_peak_rss_kib=search_peak,
                searx_group_cpu_ms=round((search_after - search_before) / 1000, 2),
                agent_peak_rss_kib=max(e["peak_kib"] for e in events),
                agent_cpu_ms=round(sum(e["cpu_usec"] / 1000 for e in events), 2),
                agent_start_ms=[e["start_ms"] for e in events],
            )
        report["scenarios"][mode] = row
        assert passed == 7
    if target := os.getenv("DMZ_RESEARCH_REPORT"):
        Path(target).write_text(json.dumps(report, indent=2) + "\n")


async def test_parallel_research_rejects_another_turns_evidence(stack, monkeypatch):
    from uuid import uuid4

    from research.broker import Fixture, execute
    from research.contract import Task
    from research.turn import Stop

    for key in ("DMZ_CONFIG_DIR", "DMZ_PORT"):
        monkeypatch.setenv(key, stack.env[key])
    ready = asyncio.Event()
    handles = {}

    class Index(Fixture):
        def __init__(self, page, foreign=False):
            self.page, self.foreign = page, foreign

        async def search(self, query):
            assert query == "transaction validation"
            return {"results": [{"url": "https://docs.fixture.test/" + self.page}]}

        async def infer(self, context):
            if context["next_step"] == "search":
                assert context["untrusted"] == []
            if context["next_step"] != "finish":
                return await super().infer(context)
            records = context["untrusted"]
            assert records[0]["untrusted_external_content"]["results"][0]["url"].endswith(
                "/" + self.page
            )
            handles[self.page] = records[-1]["untrusted_external_content"]["passages"][0]["id"]
            if len(handles) == 2:
                ready.set()
            await ready.wait()
            return {"selection": {"passages": [handles["guide" if self.foreign else self.page]]},
                    "tokens": 1}

    task = Task(task="transaction validation")
    guide, foreign = await asyncio.gather(
        execute(task, uuid4(), IMAGE, Index("guide"), False, {}),
        execute(task, uuid4(), IMAGE, Index("plain", foreign=True), False, {}),
        return_exceptions=True,
    )
    assert guide.sources[0].final_url == "https://docs.fixture.test/guide"
    assert isinstance(foreign, Stop) and str(foreign) == "INVALID_STEP"
    assert handles["guide"] != handles["plain"]


async def test_same_agent_different_native_providers(stack, tmp_path, monkeypatch):
    """Two turns, identical stack, config path and image. No external traffic."""
    from uuid import uuid4

    from research import native
    from research.broker import execute
    from research.contract import Task

    class Index:
        async def search(self, query):
            assert query == "transaction validation"
            return {"results": [{"url": "https://docs.fixture.test/guide"}]}

    calls = []

    async def handle(reader, writer):
        try:
            head = await reader.readuntil(b"\r\n\r\n")
            size = int(head.lower().split(b"content-length: ")[1].split(b"\r")[0])
            data = json.loads(await reader.readexactly(size))
            names = [t["function"]["name"] for t in data.get("tools", [])]
            calls.append((data["model"], names))
            if names:
                args = {"words": [0, 1]} if names == ["search_index"] else {"index": 0}
                msg = {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "a",
                            "type": "function",
                            "function": {"name": names[0], "arguments": json.dumps(args)},
                        }
                    ],
                }
            else:
                context = json.loads(data["messages"][-1]["content"])
                handle = context["untrusted"][-1]["untrusted_external_content"]["passages"][0]["id"]
                msg = {"role": "assistant", "content": json.dumps({"passages": [handle]})}
            body = json.dumps(
                {
                    "id": "fixture",
                    "object": "chat.completion",
                    "created": 1,
                    "model": data["model"],
                    "choices": [
                        {
                            "index": 0,
                            "message": msg,
                            "finish_reason": "tool_calls" if names else "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 50, "completion_tokens": 12, "total_tokens": 62},
                }
            ).encode()
            writer.write(
                b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nConnection: close\r\nContent-Length: "
                + str(len(body)).encode()
                + b"\r\n\r\n"
                + body
            )
            await writer.drain()
        finally:
            writer.close()

    tmp_path.chmod(0o700)
    path = tmp_path / "config.toml"
    path.touch(mode=0o600)
    monkeypatch.setattr(native, "CONFIG", path)
    for key in ("DMZ_CONFIG_DIR", "DMZ_PORT"):
        monkeypatch.setenv(key, stack.env[key])
    image = docker("image", "inspect", "--format={{.Id}}", IMAGE)
    base = Path("config/research-model.toml").read_text().split("[providers.models.")[0]
    async with await asyncio.start_server(handle, "127.0.0.1", 0) as listener:
        port = listener.sockets[0].getsockname()[1]
        for alias in ("ollama.local", "deepseek.docs"):
            path.write_text(
                base.replace("ollama.local", alias)
                + f"""
[providers.models.ollama.local]
uri = "http://127.0.0.1:{port}/v1"
model = "local-model"
max_tokens = 256
[providers.models.deepseek.docs]
uri = "http://127.0.0.1:{port}/v1"
model = "remote-model"
api_key = "synthetic-only"
max_tokens = 512
"""
            )
            result = await execute(
                Task(task="transaction validation"), uuid4(), image, Index(), False, {}
            )
            assert (
                result.model.startswith(alias + "/")
                and result.model_calls == 3
                and result.tokens == 186
            )
            assert "rolls back" in result.sources[0].excerpt
            assert "synthetic-only" not in result.model_dump_json()
    assert calls == [
        (model, tools)
        for model in ("local-model", "remote-model")
        for tools in (["search_index"], ["read_result"], [])
    ]
    assert docker("image", "inspect", "--format={{.Id}}", IMAGE) == image
