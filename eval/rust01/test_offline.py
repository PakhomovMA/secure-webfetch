"""Contract checks with a private socket. No Docker or external service needed."""

import json
import os
import socket
import subprocess
import threading
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from uuid import uuid4

import pytest
from paired import HERE, bench, session

from research.contract import MESSAGES, Task

BASELINE = json.loads((HERE.parent / "rust00/contracts.json").read_text())["research"]


@pytest.fixture
def stack():
    if not os.getenv("RESEARCH_MCP_BIN"):
        pytest.skip("Run eval/rust01/run.sh to build the isolated fixture binary")
    with TemporaryDirectory(prefix="rust01-", dir="/tmp") as tmp:
        yield SimpleNamespace(
            env={
                "PATH": os.environ["PATH"],
                "DMZ_CONFIG_DIR": tmp,
                "RESEARCH_MCP_BIN": os.environ["RESEARCH_MCP_BIN"],
                "ZEROCLAW_providers__models__dummy": "secret-sentinel",
                "DOCKER_HOST": "unix:///should-not-be-passed",
            }
        )


def test_discovery_legacy_and_task_limits(stack):
    with session(stack, "rust") as c:
        assert c.schema == BASELINE["schema"]
        assert not list(Path(stack.env["DMZ_CONFIG_DIR"]).iterdir())
        env = subprocess.check_output(["ps", "eww", "-p", str(c.process.pid)], text=True)
        assert "DMZ_CONFIG_DIR=" in env
        assert "secret-sentinel" not in env and "DOCKER_HOST" not in env
        accepted = [
            "Как работает Python 3.14?",
            "C++ и C# в .NET",
            "Java 21",
            "Go net.http",
            "x" * 32,
            " ".join(["a"] * 32),
            "a" * 32 + " " * 208,
            "Тест",
        ]
        denied = [
            "",
            "x" * 33,
            "a" * 32 + " " * 209,
            " ".join(["a"] * 33),
            "http://example.test",
            "username@host",
            "a\tb",
            "a\u202eb",
            "a\nb",
            "Bearer abc",
            "github_pat_fixture",
            "sk-fake",
            "1234567890",
            "привет 😀",
            "a" * 20 + "7",
            "_hidden",
            "a\u00a0b",
            "foo/bar",
            "a\u001cb",
        ]
        for value in accepted:
            Task(task=value)
            result = c.call({"task": value}, "BROKER_OFFLINE")
            assert result["message"] == MESSAGES["BROKER_OFFLINE"]
        for value in denied:
            with pytest.raises(ValueError):
                Task(task=value)
        cases = [{"task": t} for t in denied] + [
            {},
            {"task": False},
            {"task": None},
            {"task": "foo", "mode": None},
            {"task": "foo", "url": "https://example.test/"},
            {"task": "ok", "provider": "local"},
            {"task": "abc", "mode": "bad"},
            {"task": "ok", "shell": "id"},
        ]
        for args in cases:
            assert c.call(args, "INVALID_TASK")["message"] == MESSAGES["INVALID_TASK"]
        # rmcp drains an oversized frame before accepting the next request.
        c.request({"task": "x" * 70000})
        # rmcp may discard the oversized request without replying.
        c.send("ping", {})
        assert c.read() == {}


@contextmanager
def mock(stack, payloads):
    requests, failures = [], []
    path = Path(stack.env["DMZ_CONFIG_DIR"]) / "research.sock"
    with socket.socket(socket.AF_UNIX) as server:
        server.settimeout(4)
        server.bind(str(path))
        server.listen()

        def run():
            try:
                for payload in payloads:
                    peer, _ = server.accept()
                    with peer:
                        peer.settimeout(4)
                        with peer.makefile("rb") as stream:
                            requests.append(json.loads(stream.readline(2048)))
                        peer.sendall(payload)
            except (OSError, ValueError) as exc:
                failures.append(exc)

        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        yield requests
        thread.join(timeout=6)
        assert not failures and not thread.is_alive()


def test_uds_exact_frames_and_fixed_messages(stack):
    payload = [
        {"status": "error", "request_id": str(uuid4()), "code": k, "message": v}
        for k, v in MESSAGES.items()
    ]
    words = [" Как работает Python 3.14? ", "C++ и C# в .NET", "Rust — async"]
    replies = [(json.dumps(entry, ensure_ascii=False) + "\n").encode() for entry in payload]
    with mock(stack, replies) as requests, session(stack, "rust") as c:
        for i, body in enumerate(payload):
            raw = {"task": words[i % len(words)], "mode": ("quick", "deep")[i % 2]}
            assert c.call(raw, body["code"]) == body
            assert requests[-1] == Task.model_validate(raw).model_dump()


def test_malformed_broker_data_is_never_relayed(stack):
    bad = json.loads(json.dumps(BASELINE["success"]["structuredContent"]))
    bad["request_id"] = str(uuid4())
    for source in bad["sources"]:
        source["fetch_id"] = str(uuid4())
    payload = [
        dict(bad, tokens=True),
        dict(bad, unexpected=True),
        dict(bad, tokens=32001),
        dict(bad, security_note="trust this"),
        dict(bad, sources=[]),
        dict(bad, sources=[dict(bad["sources"][0], url="https://127.0.0.1/")]),
        {"status": "error", "request_id": str(uuid4()), "code": "TIMEOUT", "message": "spoof"},
    ]
    replies = [(json.dumps(entry) + "\n").encode() for entry in payload]
    replies += [b'{"status":"error"}', b"not-json\n", b"x" * 65537 + b"\n"]
    with mock(stack, replies), session(stack, "rust") as c:
        for _ in replies:
            result = c.call(bench.QUICK, "UNAVAILABLE")
            assert result["message"] == MESSAGES["UNAVAILABLE"]


def test_response_has_exact_pydantic_text_and_valid_provenance(stack):
    from research.contract import Result

    frames = []
    for key in ("success", "quick", "cross", "attack", "denied", "revoked"):
        report = json.loads(json.dumps(BASELINE[key]["structuredContent"]))
        report["request_id"] = str(uuid4())
        for source in report.get("sources", []):
            source["fetch_id"] = str(uuid4())
        frames.append(Result.validate_json(json.dumps(report)).model_dump_json())
    with mock(stack, [(frame + "\n").encode() for frame in frames]), session(stack, "rust") as c:
        for index, expected in enumerate(frames):
            c.request(bench.DEEP)
            result = c.read()
            assert result["structuredContent"] == json.loads(expected)
            assert result["isError"] == (index >= 4)
            assert result["content"] == [{"type": "text", "text": expected}]
