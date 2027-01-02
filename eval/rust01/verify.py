"""Offline UDS, SDK, OpenCode, cancellation and before-request rollback checks."""

import asyncio
import json
import subprocess
import sys
import time
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from paired import HERE, PYTHON, RUST, bench, laboratory, ready, session

from eval.rust00 import probe

BASELINE = json.loads((HERE.parent / "rust00/contracts.json").read_text())["research"]


def wait(predicate, label):
    end = time.monotonic() + 10
    while time.monotonic() < end:
        if predicate():
            return
        time.sleep(0.1)
    raise TimeoutError(label)


async def sdk(stack):
    params = StdioServerParameters(
        command=RUST,
        env={key: stack.env[key] for key in ("DMZ_CONFIG_DIR", "RESEARCH_MCP_BIN")},
    )
    async with stdio_client(params) as io, ClientSession(*io) as client:
        version = (await client.initialize()).protocolVersion
        assert version == "2025-11-25"
        [tool] = (await client.list_tools()).tools
        assert tool.model_dump(mode="json", by_alias=True, exclude_none=True) == BASELINE["schema"]
        for args, code in [(bench.QUICK, None), ({"task": "denied"}, "DENIED_REDIRECT")]:
            result = await client.call_tool("research", args)
            assert result.isError == bool(code)
            assert result.structuredContent.get("code") == code
            assert result.structuredContent == json.loads(result.content[0].text)
        return {"version": version, "tool": tool.name, "allowed": True, "denied": code}


def interrupted(stack, eof):
    audit = stack.scratch / "research.log"
    offset = len(audit.read_text().splitlines())

    def events():
        return [json.loads(s)["code"] for s in audit.read_text().splitlines()[offset:]]

    def busy():
        return stack.counts()["active"].get("docs.fixture.test", 0)

    with session(stack, "rust") as peer:
        with session(stack, "rust") as client:
            client.request({"task": "slow"})
            wait(lambda: busy() == 1, "origin not active")
            # Submit a second real request to the same broker immediately before cancellation.
            peer.request(bench.DEEP)
            if not eof:
                client.send(
                    "notifications/cancelled", {"requestId": client.seq, "reason": "fixture"}, True
                )
                assert client.frame()["error"] == BASELINE["cancellation"]["jsonrpc_error"]
                client.send("ping", {})
                assert client.read() == {}
        result = peer.read()
        assert not result["isError"] and "rolls back" in str(result["structuredContent"])
        wait(lambda: sorted(events()) == ["CANCELLED", "OK"] and not busy(), "cleanup")
        assert "rolls back" in str(peer.call(bench.QUICK))
    return {"cancelled": True, "neighbor_ok": True, "origin_released": True, "later_call": True}


def verify():
    with laboratory() as stack:
        path = Path(stack.env["DMZ_CONFIG_DIR"])
        with session(stack, "rust") as c:
            assert c.schema == BASELINE["schema"]
            assert not (path / "research.sock").exists()
            assert not stack.compose("ps", "-aq").stdout.strip()
            assert bench.example(c, bench.QUICK, "BROKER_OFFLINE") == BASELINE["stopped"]
        assert not (path / "activation.lock").exists()
        out = {"discovery_starts_stack": False, "broker_offline": True}
        with ready(stack):
            out["sdk"] = asyncio.run(sdk(stack))
            # The Rust-00 helper supplies a local parent, a temporary HOME and a macOS
            # network sandbox allowing only loopback and the operator socket.
            probe.ROOT = HERE
            bench.TOOLS[bench.RESEARCH] = RUST
            spec = json.loads((HERE / "research/opencode.json").read_text())
            server = spec["mcp"]["servers"]["zc"]
            assert server["protocol"] == "legacy" and server["codemode"] is False
            assert (HERE / "research" / server["command"][0]).resolve() == Path(RUST)
            out["opencode"] = probe.call(stack, bench.RESEARCH, "rolls back", "rust")
            for mode in ("cancel", "eof"):
                out[mode] = interrupted(stack, mode == "eof")
            with session(stack, "rust") as c:
                for key in ("success", "quick", "denied", "attack", "cross"):
                    expected = BASELINE[key]
                    actual = bench.example(
                        c, expected["arguments"], expected["structuredContent"].get("code")
                    )
                    assert actual == expected, key
            # No failed request is replayed. A new task uses the former launcher.
            bench.TOOLS[bench.RESEARCH] = PYTHON
            probe.ROOT = Path.cwd()
            out["rollback"] = probe.call(stack, bench.RESEARCH, "rolls back", "python")
            assert not stack.counts()["counts"].get("canary")
            policy = json.loads(Path("config/policy.json").read_text())
            policy["hosts"].remove("docs.fixture.test")
            restricted = stack.scratch / "restricted.json"
            bench.save(restricted, policy)
            subprocess.run(
                ["scripts/run", "-m", "dmz.admin", restricted], env=stack.env, check=True
            )
            with session(stack, "rust") as c:
                assert bench.example(c, bench.QUICK, "NO_APPROVED_RESULTS") == BASELINE["revoked"]
            out["matched_contracts"] = list(BASELINE)
            out["canary_reads"] = 0
            return out


if __name__ == "__main__":
    target = Path(sys.argv[1])
    if target.exists():
        raise SystemExit("Use a fresh output file")
    bench.save(target, verify())
