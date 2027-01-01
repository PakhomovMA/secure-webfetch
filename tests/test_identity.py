import asyncio
import os
import ssl
from typing import get_args
from uuid import uuid4

from dmz.adapter import RetrievalMCP
from dmz.contract import Code, ERROR_MESSAGES, Failure
from dmz.provision import provision


def test_every_failure_code_has_a_fixed_wire_diagnostic():
    request_id = uuid4()
    assert set(get_args(Code)) == ERROR_MESSAGES.keys()
    for code in get_args(Code):
        failure = Failure.from_code(request_id, code)
        assert failure.message == ERROR_MESSAGES[code] and failure.message.strip()
        assert Failure.model_validate_json(failure.model_dump_json()) == failure


async def test_counterfeit_loopback_listener_receives_no_request(monkeypatch, tmp_path):
    operator, other = tmp_path / "operator", tmp_path / "other"
    previous = os.umask(0o077)
    try:
        provision(operator)
        provision(other)
    finally:
        os.umask(previous)
    assert (operator / "policy").stat().st_mode & 0o777 == 0o755
    assert (operator / "tls/ca.pem").stat().st_mode & 0o777 == 0o444
    assert (operator / "tls/ingress.pem").stat().st_mode & 0o777 == 0o444
    assert (operator / "tls/client.key").stat().st_mode & 0o777 == 0o600
    assert (operator / "tls").stat().st_mode & 0o777 == 0o700
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(other / "tls/ingress.pem", other / "tls/ingress.key")
    requests = []

    async def listener(reader, writer):
        requests.append(await reader.read(1024))
        writer.close()

    async with await asyncio.start_server(listener, "127.0.0.1", 0, ssl=ctx) as server:
        monkeypatch.setenv("DMZ_PORT", str(server.sockets[0].getsockname()[1]))
        monkeypatch.setenv("DMZ_CONFIG_DIR", str(operator))
        monkeypatch.delenv("DMZ_LAZY", raising=False)
        result = await RetrievalMCP("test").call_tool(
            "secure_fetch", {"url": "https://docs.fixture.test/guide", "question": "local-only context"}
        )
        assert result.structuredContent["code"] == "POLICY_UNAVAILABLE"
    assert requests == []
