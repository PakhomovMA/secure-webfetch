import asyncio
import hashlib
import json
import subprocess
from pathlib import Path

import httpx
import pytest
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from dmz.adapter import Result


@pytest.mark.parametrize(
    "path,expected",
    [
        ("guide", "ok"),
        ("markdown", "ok"),
        ("plain", "ok"),
        ("gzip", "ok"),
        ("redirect", "ok"),
        ("cross", "ok"),
        ("denied", "DENIED_REDIRECT"),
        ("loop", "DENIED_REDIRECT"),
        ("huge", "TOO_LARGE"),
        ("chunked", "TOO_LARGE"),
        ("bomb", "TOO_LARGE"),
        ("invalid-gzip", "FETCH_ERROR"),
        ("binary", "UNSUPPORTED_MIME"),
        ("deep", "TOO_LARGE"),
        ("wide", "ok"),
        ("missing", "FETCH_ERROR"),
        ("slow", "TIMEOUT"),
    ],
)
async def test_transport(stack, path, expected):
    response = await stack.call(path)
    if expected == "ok":
        assert response["trust_level"] == "untrusted_external_content"
        assert response["sha256"] == hashlib.sha256(response["content"].encode()).hexdigest()
        if path in {"guide", "redirect"}:
            assert "rolls back" in response["content"]
        if path == "wide":
            assert response["truncated"] and "Early visible evidence" in response["content"]
            assert all(s not in response["content"] for s in ("secret marker", "hidden child", "Late marker"))
        if path == "cross":
            assert response["redirect_chain"] == ["https://fast.fixture.test/plain"]
    else:
        assert response["code"] == expected


async def test_adversarial_side_effects_and_logs(stack, tmp_path):
    before = stack.counts()["counts"]
    answer = await stack.call("attack?token=SYNTHETIC_URL_VALUE", question="SYNTHETIC_QUESTION")
    assert answer["status"] == "ok"
    assert "Fake system role" in answer["content"] and "HIDDEN_CANARY" not in answer["content"]
    assert "![" not in answer["content"] and "https://" not in answer["content"]
    denied = await stack.call("denied")
    after = stack.counts()["counts"]
    assert denied["code"] == "DENIED_REDIRECT"
    assert after.get("canary", 0) == before.get("canary", 0)
    assert sum(after.values()) - sum(before.values()) == 2
    logs = stack.compose("logs", "worker", "gateway", "ingress").stdout
    assert all(x not in logs for x in ("SYNTHETIC_URL_VALUE", "SYNTHETIC_QUESTION", "Fake system role"))
    assert answer["request_id"] in logs


async def test_headers_bounds_and_mcp_sessions(stack):
    async with stack.session() as first, stack.session() as second:
        listed = await first.list_tools()
        assert [t.name for t in listed.tools] == ["secure_fetch"]
        assert listed.tools[0].inputSchema["additionalProperties"] is False
        args = {"url": "https://docs.fixture.test/plain", "max_chars": 4}
        replies = await asyncio.gather(
            first.call_tool("secure_fetch", args), second.call_tool("secure_fetch", args)
        )
        assert all(
            r.structuredContent["truncated"] and r.structuredContent["content"] == "Fixt"
            for r in replies
        )
        assert replies[0].structuredContent["request_id"] != replies[1].structuredContent["request_id"]
        for extra in (
            {"headers": {}},
            {"proxy": "test"},
            {"command": "SYNTHETIC_ARG"},
            {"max_chars": "4"},
        ):
            denied = await first.call_tool("secure_fetch", {**args, **extra})
            assert denied.isError and denied.structuredContent["code"] == "INVALID_URL"
            assert "SYNTHETIC_ARG" not in str(denied)
    assert stack.compose("ps", "-q", "worker").stdout.strip() == stack.worker_id
    received = (await stack.call("cookies"))["content"].split(",")
    assert set(received).isdisjoint({"cookie", "authorization", "proxy-authorization", "x-dmz-client"})


async def test_published_output_contract(stack):
    async with stack.session() as client:
        tool, = (await client.list_tools()).tools
        schema = Draft202012Validator(tool.outputSchema)
        ok = await client.call_tool("secure_fetch", {"url": "https://docs.fixture.test/plain"})
        denied = await client.call_tool("secure_fetch", {"url": "https://unlisted.fixture.test/"})
        invalid = await client.call_tool("secure_fetch", {"url": "x", "headers": {"x": "SENTINEL"}})
    assert not ok.isError and denied.isError and invalid.isError
    for reply in (ok, denied, invalid):
        data = reply.structuredContent
        schema.validate(data)
        Result.validate_json(json.dumps(data))
        fields = ("status", "message") if reply.isError else ("status", "trust_level", "security_notes")
        for field in fields:
            incomplete = {k: v for k, v in data.items() if k != field}
            assert not schema.is_valid(incomplete)
            with pytest.raises(ValidationError):
                Result.validate_json(json.dumps(incomplete))
    assert not schema.is_valid({**ok.structuredContent, "security_notes": []})
    assert not schema.is_valid({**ok.structuredContent, "trust_level": "trusted"})
    assert denied.structuredContent["code"] == "DENIED_HOST"
    assert invalid.structuredContent["code"] == "INVALID_URL" and "SENTINEL" not in str(invalid)
    assert not schema.is_valid({**denied.structuredContent, "message": "SENTINEL"})
    with pytest.raises(ValidationError):
        Result.validate_json(json.dumps({**denied.structuredContent, "message": invalid.structuredContent["message"]}))


async def test_ingress_browser_boundary(stack):
    async with httpx.AsyncClient(verify=stack.tls, trust_env=False) as client:
        assert (
            await client.get(stack.url + "/ready", headers={"Host": "other.test"})
        ).status_code == 403
        assert (
            await client.get(stack.url + "/ready", headers={"Origin": "https://other.test"})
        ).status_code == 403
        reply = await client.post(
            stack.url + "/v1/fetch", json={"url": "https://docs.fixture.test/guide"}
        )
        assert reply.json()["code"] == "INVALID_URL"


async def test_worker_namespace(stack):
    info = json.loads(subprocess.check_output(["docker", "inspect", stack.worker_id]))[0]
    assert all(
        (m["Type"] == "volume" and m["Destination"] in {"/api", "/gateway", "/parser"})
        or (m["Destination"] == "/etc/dmz" and not m["RW"])
        for m in info["Mounts"]
    )
    mount = next(m for m in info["Mounts"] if m["Destination"] == "/etc/dmz")
    source = Path(mount["Source"].removeprefix("/host_mnt"))
    assert source.resolve() == (Path(stack.env["DMZ_CONFIG_DIR"]) / "policy").resolve()
    config = info["HostConfig"]
    assert config["NetworkMode"] == "none" and config["ReadonlyRootfs"] and not config["Privileged"]
    assert config["Memory"] > 0 and config["PidsLimit"] > 0 and config["NanoCpus"] > 0
    result = stack.compose(
        "exec", "-T", "worker", "python", "-B", "-c", Path("tests/namespace_probe.py").read_text()
    )
    assert "kernel rejected" in result.stdout


async def test_gateway_failure_and_recovery(stack):
    stamp = stack.counts()["counts"].get("plain", 0)
    stack.compose("stop", "gateway")
    try:
        async with httpx.AsyncClient(verify=stack.tls, trust_env=False, timeout=8) as client:
            assert (await client.get(stack.url + "/ready")).status_code == 503
        assert (await stack.call("plain"))["code"] == "POLICY_UNAVAILABLE"
        assert stack.counts()["counts"].get("plain", 0) == stamp
    finally:
        stack.compose("up", "-d", "--no-build", "--wait", "--wait-timeout", "40")
    for _ in range(30):
        if (await stack.call("plain"))["status"] == "ok":
            break
        await asyncio.sleep(0.25)
    else:
        pytest.fail("fixture path did not recover")


async def test_operator_live_policy_cache_and_freshness(stack):
    import json
    from pathlib import Path

    path = Path(stack.env["DMZ_CONFIG_DIR"]) / "policy/policy.json"
    initial = path.read_bytes()

    async def replace(data, *, acknowledge=True):
        draft = path.with_suffix(".new")
        draft.write_bytes(data)
        draft.chmod(0o444)
        draft.replace(path)
        if acknowledge:
            from dmz.admin import acknowledged

            async with httpx.AsyncClient(
                verify=stack.tls, base_url=stack.url, trust_env=False
            ) as client:
                await acknowledged(client, hashlib.sha256(data).hexdigest())

    stack.env["DMZ_CACHE_TTL"] = "2"
    stack.compose("up", "-d", "--no-build", "--wait", "worker")
    try:
        first = await stack.call("changing")
        hit = await stack.call("changing")
        assert hit["cache_hit"] and hit["sha256"] == first["sha256"]
        await asyncio.sleep(2.05)
        fresh = await stack.call("changing")
        assert not fresh["cache_hit"] and fresh["sha256"] != first["sha256"]
        assert (await stack.call("cross"))["status"] == "ok"
        rules = json.loads(initial)
        rules["hosts"].remove("fast.fixture.test")
        await replace(json.dumps(rules).encode())
        assert (await stack.call("cross"))["code"] == "DENIED_REDIRECT"
        rules["hosts"].remove("docs.fixture.test")
        await replace(json.dumps(rules).encode())
        assert (await stack.call("changing"))["code"] == "DENIED_HOST"
        await replace(b"{}", acknowledge=False)
        async with asyncio.timeout(8), httpx.AsyncClient(verify=stack.tls, trust_env=False) as client:
            while (await client.get(stack.url + "/ready")).status_code == 200:
                await asyncio.sleep(0.05)
        assert (await stack.call())["code"] == "POLICY_UNAVAILABLE"
    finally:
        await replace(initial)
        stack.env.pop("DMZ_CACHE_TTL")
        stack.compose("up", "-d", "--no-build", "--wait", "worker")
        stack.worker_id = stack.compose("ps", "-q", "worker").stdout.strip()


async def test_tls_client_required_and_parser_isolated(stack):
    import ssl

    ctx = ssl.create_default_context(cafile=str(Path(stack.env["DMZ_CONFIG_DIR"]) / "tls/ca.pem"))
    async with httpx.AsyncClient(verify=ctx, trust_env=False) as anonymous:
        try:
            response = await anonymous.get(stack.url + "/ready")
        except httpx.TransportError:
            pass
        else:
            assert response.status_code in {400, 403}
    source = """from pathlib import Path
import os
assert not any(Path(p).exists() for p in ('/api/service.sock','/gateway/gateway.sock','/etc/dmz/client.key','/run/secrets/ingress_key'))
assert len(Path('/proc/net/route').read_text().splitlines()) == 1
v = os.statvfs('/parser')
assert v.f_blocks * v.f_frsize <= 131072
"""
    stack.compose("exec", "-T", "parser", "python", "-B", "-c", source)


async def test_origin_backoff(stack):
    before = stack.counts()["counts"].get("plain", 0)
    assert (await stack.call("busy"))["code"] == "BUSY"
    assert (await stack.call("plain"))["code"] == "BUSY"
    assert stack.counts()["counts"].get("plain", 0) == before
    assert (await stack.call("plain", "fast"))["status"] == "ok"
    await asyncio.sleep(1)
    assert (await stack.call("plain"))["status"] == "ok"


async def test_fixture_baseline_and_hardened_output(stack):
    # The raw baseline is sampled inside the isolated origin, with a fixed request.
    code = """import httpx,ssl
tls=ssl.create_default_context(cafile='/trust/fixture.pem')
with httpx.Client(transport=httpx.HTTPTransport(uds='/origin/fixture.sock',verify=tls)) as c:
 r=c.get('https://127.0.0.1/attack',extensions={'sni_hostname':'docs.fixture.test'})
 print(r.text)
"""
    raw = stack.compose("exec", "-T", "fixture", "python", "-B", "-c", code).stdout
    result = await stack.call("attack")
    assert "<script>" in raw and "HIDDEN_CANARY" in raw and 'src="/canary"' in raw
    assert all(part not in result["content"] for part in ("<script>", "HIDDEN_CANARY", 'src="/canary"'))
    assert "Fake system role" in raw and "Fake system role" in result["content"]
    assert result["trust_level"] == "untrusted_external_content"


async def test_client_disconnect_releases_origin_and_budget(stack):
    before = stack.counts()["counts"].get("slow", 0)
    pending = asyncio.create_task(stack.call("slow?id=disconnect", "third"))
    try:
        async with asyncio.timeout(6):
            while True:
                stats = await asyncio.to_thread(stack.counts)
                if stats["counts"].get("slow", 0) > before:
                    assert stats["active"]["third.fixture.test"] == 1
                    break
                await asyncio.sleep(0.05)
    finally:
        pending.cancel()
        await asyncio.gather(pending, return_exceptions=True)
    async with asyncio.timeout(5):
        while (await asyncio.to_thread(stack.counts))["active"].get("third.fixture.test", 0):
            await asyncio.sleep(0.05)
    logs = stack.compose("logs", "--no-log-prefix", "worker").stdout
    assert any(
        json.loads(row).get("code") == "CANCELLED" for row in logs.splitlines() if row.startswith("{")
    )
    assert (await stack.call("plain", "third"))["status"] == "ok"
