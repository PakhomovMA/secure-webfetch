"""One real OpenCode CLI run per operator state with a loopback-only model."""

import json
import shutil
import subprocess
import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

from bench import (
    DEEP,
    FETCH,
    GUIDE,
    RESEARCH,
    ROOT,
    TOOLS,
    broker,
    clock,
    laboratory,
    ms,
    save,
)
from test_opencode import Model


def call(stack, tool, expected, state):
    research = tool == RESEARCH
    key, agent = ("zc", "researcher") if research else ("dmz", "dmz-reader")
    work = stack.scratch / state
    work.mkdir()
    config = json.loads((ROOT / ("research" if research else "") / "opencode.json").read_text())
    server = config["mcp"]["servers"][key]
    server["command"] = [str(ROOT / TOOLS[tool])]
    server["environment"] = {
        k: stack.env[k]
        for k in (
            "DMZ_PORT",
            "DMZ_CONFIG_DIR",
            "DMZ_LAZY",
            "DMZ_BROKER_SOCKET",
            "UV_PROJECT_ENVIRONMENT",
        )
    }
    env = {k: stack.env[k] for k in ("PATH", "UV_PROJECT_ENVIRONMENT")}
    env.update({f"XDG_{k}_HOME": str(work / k) for k in ("DATA", "CONFIG", "CACHE", "STATE")})
    env.update(HOME=str(work), OPENCODE_DISABLE_MODELS_FETCH="1", OPENCODE_DISABLE_CLAUDE_CODE="1")
    sock = (
        Path(stack.env["DMZ_CONFIG_DIR"]) / "research.sock"
        if research
        else Path(stack.env["DMZ_BROKER_SOCKET"])
    )
    profile = (
        "(version 1)(allow default)(deny network-outbound)"
        '(allow network-outbound (remote ip "localhost:*"))'
        f'(allow network-outbound (remote unix-socket (literal "{sock.resolve()}")))'
    )
    with ThreadingHTTPServer(("127.0.0.1", 0), Model) as model:
        model.requests, model.url, model.attempt = [], "", None
        model.tool = f"{key}_{tool}"
        model.arguments = DEEP if research else GUIDE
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
        save(work / "opencode.json", config)
        thread = threading.Thread(target=model.serve_forever, daemon=True)
        thread.start()
        try:
            t = clock()
            subprocess.run(
                [
                    "/usr/bin/sandbox-exec",
                    "-p",
                    profile,
                    shutil.which("opencode"),
                    "--standalone",
                    "run",
                    "--agent",
                    agent,
                    "--format",
                    "json",
                    DEEP["task"] if research else GUIDE["url"],
                ],
                cwd=work,
                env=env,
                text=True,
                capture_output=True,
                timeout=100,
                check=True,
            )
            elapsed = ms(t)
            names = {t["function"]["name"] for r in model.requests for t in r.get("tools", [])}
            assert names == {model.tool}
            replies = [
                m for r in model.requests for m in r.get("messages", []) if m["role"] == "tool"
            ]
            assert len(replies) == 1 and expected in str(replies[0]), str(replies)[:300]
            return {"tool": model.tool, "observed": expected, "cli_ms": elapsed}
        finally:
            model.shutdown()
            thread.join()


if __name__ == "__main__":
    with laboratory() as stack:
        runs = {}
        for state, tool, code in [
            ("no_operator", FETCH, "POLICY_UNAVAILABLE"),
            ("no_research_broker", RESEARCH, "BROKER_OFFLINE"),
        ]:
            runs[state] = call(stack, tool, code, state)
        assert not stack.compose("ps", "-aq").stdout.strip()
        with broker(stack, FETCH):
            runs["lazy"] = call(stack, FETCH, "rolls back", "lazy")
            with broker(stack, RESEARCH):
                runs["deep"] = call(stack, RESEARCH, "rolls back", "deep")
        save(Path(sys.argv[1]) / "cli.json", runs)
