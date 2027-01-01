"""Exercise the actual ZeroClaw provider factory against a loopback-only fake."""

import asyncio
import json
from pathlib import Path

import pytest

from research.native import BINARY, environment, provider
from research.turn import Stop

BASE = Path("config/research-model.toml").read_text().split("[providers.models.")[0]
needs_binary = pytest.mark.skipif(not BINARY.exists(), reason="make provider")
CONTEXT = {
    "mode": "quick",
    "words": ["Array", "map"],
    "next_step": "search",
    "unread_indices": [],
    "untrusted": [],
}


def test_only_dedicated_model_env(tmp_path, monkeypatch):
    for name in (
        "OPENAI_API_KEY",
        "KIMI_API_KEY",
        "OPENCODE_AUTH_CONTENT",
        "ZEROCLAW_agents__research__model_provider",
    ):
        monkeypatch.setenv(name, "DO_NOT_PASS")
    monkeypatch.setenv("ZEROCLAW_providers__models__custom__docs__api_key", "fixture")
    env = environment(tmp_path / "config.toml")
    assert "DO_NOT_PASS" not in str(env)
    assert env["ZEROCLAW_providers__models__custom__docs__api_key"] == "fixture"


@pytest.fixture
def config(tmp_path):
    tmp_path.chmod(0o700)
    path = tmp_path / "config.toml"
    path.touch(mode=0o600)
    return path


async def test_public_config_permissions(config):
    config.chmod(0o644)
    with pytest.raises(Stop, match="MODEL_CONFIG"):
        async with provider(path=config):
            pytest.fail("unsafe permissions accepted")


@needs_binary
@pytest.mark.parametrize(
    "change",
    [
        ("ollama.local", "ollama.missing"),
        ("max_tokens = 768", "max_tokens = 9000"),
        ("[agents.research]", "[agents.research]\nenabled=false"),
        ("schema_version = 4", "schema_version = 9999"),
    ],
)
async def test_fail_closed(config, change):
    config.write_text(Path("config/research-model.toml").read_text().replace(*change, 1))
    with pytest.raises(Stop, match="MODEL_CONFIG"):
        async with provider(path=config):
            pytest.fail("invalid config used")


@needs_binary
@pytest.mark.parametrize(
    "family,extra",
    [
        ("ollama", ""),
        ("deepseek", ""),
        ("openai", 'wire_api = "chat_completions"'),
        ("openai", 'wire_api = "responses"'),
        ("moonshot", 'endpoint = "code"\nextra_headers = { "User-Agent" = "ZeroClaw/0.9.1" }'),
        ("custom", "native_tools = true"),
    ],
)
async def test_native_switch(config, family, extra, monkeypatch):
    requests = []

    async def handle(reader, writer):
        try:
            head = await reader.readuntil(b"\r\n\r\n")
            size = int(head.lower().split(b"content-length: ")[1].split(b"\r")[0])
            data = json.loads(await reader.readexactly(size))
            requests.append((head, data))
            call = {
                "id": "test",
                "type": "function",
                "function": {"name": "search_index", "arguments": '{"words":[0,1]}'},
            }
            msg = (
                {"role": "assistant", "content": None, "tool_calls": [call]}
                if "tools" in data
                else {"role": "assistant", "content": '{"passages":[0]}'}
            )
            body = json.dumps(
                {
                    "id": "fixture",
                    "object": "chat.completion",
                    "created": 1,
                    "model": "fixture",
                    "choices": [
                        {
                            "index": 0,
                            "message": msg,
                            "finish_reason": "tool_calls" if "tools" in data else "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 77, "completion_tokens": 12, "total_tokens": 89},
                }
            ).encode()
            if b"POST /v1/responses " in head:
                item = (
                    {
                        "type": "function_call",
                        "id": "fc_test",
                        "call_id": "test",
                        **call["function"],
                    }
                    if data.get("tools")
                    else {
                        "type": "message",
                        "role": "assistant",
                        "content": [{"type": "output_text", "text": msg["content"]}],
                    }
                )
                body = json.dumps(
                    {
                        "id": "resp_test",
                        "status": "completed",
                        "object": "response",
                        "model": "fixture",
                        "output": [item],
                        "usage": {"input_tokens": 77, "output_tokens": 12, "total_tokens": 89},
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

    async with await asyncio.start_server(handle, "127.0.0.1", 0) as listener:
        port = listener.sockets[0].getsockname()[1]
        alias = f"{family}.local"
        base = BASE.replace("ollama.local", alias)
        config.write_text(
            base
            + f"""[providers.models.{alias}]
uri = "http://127.0.0.1:{port}/v1"
model = "fixture"
max_tokens = 512
timeout_secs = 5
{extra}
"""
        )
        if family != "ollama":
            monkeypatch.setenv(f"ZEROCLAW_providers__models__{family}__local__api_key", "demo-only")
        async with provider(path=config) as client:
            assert client.model == alias + "/fixture"
            assert await client.infer(CONTEXT) == {
                "tokens": 89,
                "name": "search_index",
                "args": {"words": [0, 1]},
            }
            assert await client.infer({**CONTEXT, "next_step": "finish"}) == {
                "tokens": 89,
                "selection": {"passages": [0]},
            }
    assert client.process.returncode is not None
    assert len(requests) == 2
    head, body = requests[0]
    assert body["model"] == "fixture"
    if "responses" in extra:
        assert b"POST /v1/responses " in head and body["max_output_tokens"] == 512
        assert [t["name"] for t in body["tools"]] == ["search_index"]
    else:
        assert b"POST /v1/chat/completions " in head
        assert body.get("max_tokens", body.get("max_completion_tokens")) == 512
        assert [t["function"]["name"] for t in body["tools"]] == ["search_index"]
    assert b"demo-only" not in json.dumps(body).encode()
    if family != "ollama":
        assert b"authorization: bearer demo-only" in head.lower()
    if family == "moonshot":
        assert b"user-agent: zeroclaw/0.9.1" in head.lower()
