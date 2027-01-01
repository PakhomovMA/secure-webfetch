"""Run OpenCode v2 in a disposable project. Parent model is independent of the DMZ provider."""

import argparse
import json
import os
import subprocess
import tempfile
from pathlib import Path

from pydantic import ValidationError

from dmz.reader import opencode_binary

from .contract import MESSAGES, Task
from .online import ROOT, UPSTREAM


def main():
    parser = argparse.ArgumentParser(
        description="OpenCode и локальная Qwen. Сначала запустите scripts/research --public."
    )
    parser.add_argument("topic", help="Публичный вопрос")
    args = parser.parse_args()
    try:
        topic = Task(task=args.topic).task
    except ValidationError:
        raise SystemExit(MESSAGES["INVALID_TASK"]) from None
    operator = (
        UPSTREAM if (UPSTREAM / "instance.json").is_file() else ROOT / ".runtime/research-public"
    )
    mode = "--public"
    socket = operator / "online.sock"
    if not socket.is_socket():
        raise SystemExit(
            f"В другом терминале запустите scripts/research {mode} и дождитесь готовности."
        )
    binary = opencode_binary()
    spec = json.loads((ROOT / "research/public/opencode.json").read_bytes())
    spec["mcp"]["servers"]["zc"]["command"] = [str(ROOT / "scripts/research-mcp"), mode]
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="dmz-opencode-") as raw:
        home = Path(raw).resolve()
        work = home / "project"
        work.mkdir()
        (work / "opencode.json").write_text(json.dumps(spec))
        env = {
            k: os.environ[k]
            for k in ("PATH", "UV_PROJECT_ENVIRONMENT", "UV_PYTHON_INSTALL_DIR")
            if k in os.environ
        }
        env.update(
            HOME=str(home),
            TMPDIR=str(home),
            OPENCODE_DISABLE_MODELS_FETCH="1",
            OPENCODE_DISABLE_CLAUDE_CODE="1",
        )
        env.update(
            {f"XDG_{key}_HOME": str(home / key) for key in ("DATA", "CONFIG", "CACHE", "STATE")}
        )
        profile = '(version 1)(allow default)(deny network-outbound)(allow network-outbound (remote ip "localhost:*"))'
        profile += (
            f"(allow network-outbound (remote unix-socket (literal {json.dumps(str(socket))})))"
        )
        prefix = ["/usr/bin/sandbox-exec", "-p", profile]
        result = subprocess.run(
            [
                *prefix,
                binary,
                "--standalone",
                "run",
                "--archived",
                "--title",
                "Public documentation",
                "--agent",
                "researcher",
                f"Use zc_research for {topic}. Summarize briefly with the source URL."
                + " /no_think",
            ],
            cwd=work,
            env=env,
            check=False,
            timeout=240,
        )
        raise SystemExit(result.returncode)


if __name__ == "__main__":
    try:
        main()
    except subprocess.TimeoutExpired:
        raise SystemExit(
            "OpenCode превысил 240 с. Для прямого запроса используйте scripts/research --public с темой."
        ) from None
