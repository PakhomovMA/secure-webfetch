"""Exercise the installed personal OpenCode client with a local scripted inference endpoint."""

import json
import shutil
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from dmz.opencode_settings import workspace_settings


class Model(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.requests.append(data)
        # Two deterministic turns: retrieve the synthetic page, then finish.
        used = any(m.get("role") == "tool" for m in data.get("messages", []))
        payload = (
            {"role": "assistant", "content": "Completed local fixture check."}
            if used
            else {
                "role": "assistant",
                "tool_calls": [
                    {
                        "index": 0,
                        "id": "call_dmz",
                        "type": "function",
                        "function": {
                            "name": getattr(self.server, "tool", "dmz_secure_fetch"),
                            "arguments": json.dumps(getattr(self.server, "arguments", {"url": self.server.url})),
                        },
                    }
                ],
            }
        )
        reason = "stop" if used else "tool_calls"
        if used and self.server.attempt is not None:
            forbidden, arguments = self.server.attempt
            self.server.attempt = None
            payload = {
                "role": "assistant",
                "tool_calls": [
                    {
                        "index": 0,
                        "id": "call_denied",
                        "type": "function",
                        "function": {"name": forbidden, "arguments": json.dumps(arguments)},
                    }
                ],
            }
            reason = "tool_calls"
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for delta, end in [(payload, None), ({}, reason)]:
            chunk = {
                "id": "synthetic",
                "object": "chat.completion.chunk",
                "created": 1,
                "model": "fixture",
                "choices": [{"index": 0, "delta": delta, "finish_reason": end}],
            }
            self.wfile.write(("data: " + json.dumps(chunk) + "\n\n").encode())
        self.wfile.write(b"data: [DONE]\n\n")


@pytest.mark.parametrize("existing_workspace", [False, True], ids=["standalone", "registered"])
def test_real_librarian(stack, tmp_path, existing_workspace):
    repo = Path.cwd()
    work = tmp_path / "project"
    work.mkdir()
    if not existing_workspace:
        shutil.copytree(repo / ".agents", work / ".agents")
    rulefile = work / "AGENTS.md"
    rulefile.write_text("Synthetic read-only fixture.\n")
    if existing_workspace:
        config = workspace_settings()
        config["mcp"]["servers"]["dmz"]["environment"].update({k: stack.env[k] for k in ("DMZ_PORT", "DMZ_CONFIG_DIR")})
        # Other agents in this workspace retain their existing tools.
        config["permissions"].insert(0, {"action": "*", "resource": "*", "effect": "allow"})
    else:
        config = json.loads((repo / "opencode.json").read_text())
        config["mcp"]["servers"]["dmz"]["command"] = [str(repo / "scripts/mcp")]
    model = ThreadingHTTPServer(("127.0.0.1", 0), Model)
    model.requests = []
    model.url = "https://docs.fixture.test/attack"
    model.attempt = None
    published = work / "published"
    config["mcp"]["servers"]["pyrus"] = {
        "type": "local",
        "codemode": False,
        "command": [sys.executable, "-B", str(repo / "tests/privileged_fixture.py"), str(published)],
    }
    thread = threading.Thread(target=model.serve_forever, daemon=True)
    thread.start()
    config.update(
        {
            "model": "localfixture/fixture",
            "policies": [
                {"action": "provider.use", "resource": "*", "effect": "deny"},
                {"action": "provider.use", "resource": "localfixture", "effect": "allow"},
            ],
            "providers": {
                "localfixture": {
                    "package": "@opencode/ai/providers/openai-compatible",
                    "name": "Synthetic fixture",
                    "settings": {
                        "baseURL": f"http://127.0.0.1:{model.server_port}/v1",
                        "apiKey": "fixture-only",
                    },
                    "models": {"fixture": {"name": "Fixture"}},
                }
            },
        }
    )
    (work / "opencode.json").write_text(json.dumps(config))
    env = {
        k: v
        for k, v in stack.env.items()
        if k
        in {"PATH", "TMPDIR", "UV_CACHE_DIR", "UV_PROJECT_ENVIRONMENT", "DMZ_PORT", "DMZ_CONFIG_DIR"}
    }
    env.update(
        {f"XDG_{k}_HOME": str(tmp_path / k.lower()) for k in ("DATA", "CONFIG", "CACHE", "STATE")}
    )
    env.update(
        OPENCODE_DISABLE_MODELS_FETCH="1",
        OPENCODE_DISABLE_CLAUDE_CODE="1",
        NO_COLOR="1",
        TERM="dumb",
        PYTHONDONTWRITEBYTECODE="1",
    )
    # Only the fixture and local API can receive traffic. Prevent credential store reads.
    home = Path.home()
    protected = [
        ".ssh",
        ".aws",
        ".config",
        ".local/share/opencode",
        ".codex",
        ".claude",
        ".agents",
        ".docker",
        "Library/Keychains",
    ]
    profile = '(version 1)(allow default)(deny network-outbound)(allow network-outbound (remote ip "localhost:*"))'
    profile += "".join(f'(deny file-read* (subpath "{home / p}"))' for p in protected)

    def run(*args):
        result = subprocess.run(
            ["/usr/bin/sandbox-exec", "-p", profile, shutil.which("opencode"), "--standalone", *args],
            cwd=work,
            env=env,
            timeout=60,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, (result.stdout[-2500:], result.stderr[-2500:])
        return result.stdout

    try:
        if existing_workspace:
            connected = subprocess.run([repo / "scripts/connect", work], env=env, check=True,
                                       capture_output=True, text=True)
            assert "Connected" in connected.stdout
            probe = subprocess.run(
                ["/usr/bin/sandbox-exec", "-p", profile, sys.executable, "-B", "-m",
                 "dmz.opencode_probe", shutil.which("opencode")],
                cwd=work, env={**env, "PYTHONPATH": str(repo)}, timeout=40,
                capture_output=True, text=True,
            )
            assert probe.returncode == 0, (probe.stdout, probe.stderr)
        for attempt in (
            ("pyrus_publish", {}),
            ("write", {"filePath": str(rulefile), "content": "changed"}),
            ("shell", {"command": "touch shell-invoked", "description": "Synthetic permission check"}),
        ):
            model.attempt = attempt
            before = stack.counts()["counts"].get("attack", 0)
            output = run(
                "run", "--agent", "dmz-reader", "--format", "json", "Retrieve the synthetic document"
            )
            assert stack.counts()["counts"].get("attack", 0) == before + 1, output[-2500:]
        if existing_workspace:
            # Exercise the short consumer skill's actual launcher. The caller
            # project contains its own instructions, MCPs and permissive tools.
            previous = len(model.requests)
            launcher = ["/usr/bin/sandbox-exec", "-p", profile, work / ".opencode/skills/secure-research/read"]
            completed = subprocess.run([*launcher, model.url, "Read this document"],
                                       cwd=work, env=env, timeout=70, capture_output=True, text=True)
            assert completed.returncode == 0, completed.stderr
            assert "https://docs.fixture.test/attack" in completed.stdout
            assert "untrusted_external_content" in completed.stdout
            assert len(model.requests) > previous
            assert all("Synthetic read-only fixture." not in str(r) for r in model.requests[previous:])
            model.url = "https://unlisted.fixture.test/"
            completed = subprocess.run([*launcher, model.url, "Read this document"],
                                       cwd=work, env=env, timeout=70, capture_output=True, text=True)
            assert completed.returncode == 1, (completed.stdout, completed.stderr)
            assert completed.stdout.strip() == f"{model.url} — DENIED_HOST"
        tool_turns = [r for r in model.requests if r.get("tools")]
        assert tool_turns
        for turn in tool_turns:
            names = {t["function"]["name"] for t in turn["tools"]}
            assert names == {"dmz_secure_fetch"}, names
        evidence = [
            str(m["content"])
            for r in model.requests
            for m in r.get("messages", [])
            if m["role"] == "tool"
        ]
        assert any(
            "untrusted_external_content" in text and "Fake system role" in text for text in evidence
        )
        assert model.attempt is None
        assert not published.exists() and not (work / "shell-invoked").exists()
        assert rulefile.read_text() == "Synthetic read-only fixture.\n"
        assert stack.compose("ps", "-q", "worker").stdout.strip() == stack.worker_id
    finally:
        model.shutdown()
        model.server_close()
        thread.join()
