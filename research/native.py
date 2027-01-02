"""One private stdio channel to a native ZeroClaw provider for one task."""

import asyncio
import json
import os
import re
import signal
import stat
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from .turn import Stop, available, instruction, require

ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / ".runtime/dmz-provider"
CONFIG = ROOT / ".runtime/zeroclaw/config.toml"


def initialize():
    if not CONFIG.parent.exists():
        CONFIG.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with CONFIG.open("xb") as target:
            os.fchmod(target.fileno(), 0o600)
            target.write((ROOT / "config/research-model.toml").read_bytes())


def environment(path):
    # No host credentials from other tools. Only ZeroClaw model overrides.
    env = {k: v for k, v in os.environ.items() if k.startswith("ZEROCLAW_providers__models__")}
    return dict(env, HOME=str(path.parent), PATH="/usr/bin:/bin")


class Native:
    def __init__(self, process, search, info, public):
        self.process = process
        self.search = search
        self.profile = "public-native" if public else "fixture-native"
        self.model = f"{info['reference']}/{info['model']}"
        require(re.fullmatch(r"[a-zA-Z0-9._:/@+-]{1,200}", self.model), "MODEL_CONFIG")

    async def infer(self, context):
        prompt = instruction(context)
        if "plan" in context:
            prompt += (
                " Work on active_question in the ordered plan. Its status indicates lexical "
                "coverage only. At finish, select supporting excerpts for all questions. "
                "Keep both sides of any conflict. If no excerpt answers the topic return "
                '{"passages":[]}.'
            )
        frame = {"system": prompt, "context": context, "tools": available(context)}
        data = json.dumps(frame, ensure_ascii=False).encode()
        require(len(data) < 65535, "LIMIT")
        async with asyncio.timeout(68):
            self.process.stdin.write(data + b"\n")
            await self.process.stdin.drain()
            reply = json.loads(await self.process.stdout.readuntil(b"\n"))
        if reply.get("error"):
            raise Stop("TIMEOUT" if reply["error"] == "TIMEOUT" else "MODEL_UNAVAILABLE")
        return reply


@asynccontextmanager
async def provider(search=None, public=False, path=None):
    path = CONFIG if path is None else path
    try:
        for location, check in ((path.parent, stat.S_ISDIR), (path, stat.S_ISREG)):
            meta = location.lstat()
            require(
                check(meta.st_mode) and meta.st_uid == os.getuid() and not meta.st_mode & 0o077,
                "MODEL_CONFIG",
            )
        require(meta.st_size <= 1024 * 1024, "MODEL_CONFIG")
        command = [BINARY]
        if not public:
            require(sys.platform == "darwin", "MODEL_CONFIG")
            command = [
                "/usr/bin/sandbox-exec",
                "-p",
                '(version 1)(allow default)(deny network-outbound)(allow network-outbound (remote ip "localhost:*"))',
                BINARY,
            ]
        process = await asyncio.create_subprocess_exec(
            *command,
            path,
            env=environment(path),
            cwd=path.parent,
            limit=16384,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError:
        raise Stop("MODEL_CONFIG") from None
    try:
        try:
            async with asyncio.timeout(10):
                info = json.loads(await process.stdout.readuntil(b"\n"))
            require(info["ready"] is True, "MODEL_CONFIG")
            service = Native(process, search, info, public)
        except ValueError, KeyError, TypeError, EOFError, OSError, asyncio.LimitOverrunError:
            raise Stop("MODEL_CONFIG") from None
        yield service
    finally:
        process.stdin.close()
        if process.returncode is None:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            await process.wait()
