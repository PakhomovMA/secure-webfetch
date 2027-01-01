"""Own one on-demand broker and only the services started for it."""

import asyncio
import os
import socket
import sys
from contextlib import asynccontextmanager
from uuid import uuid4

from dmz.local import config_dir
from dmz.provision import provision

from .broker import output, serve
from .online import ROOT, compose_call, online, prepare


@asynccontextmanager
async def fixtures():
    provision(config_dir())
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        os.environ["DMZ_PORT"] = str(sock.getsockname()[1])
    project = "dmz-research-auto-" + uuid4().hex[:12]
    command = [
        "docker",
        "compose",
        "--env-file",
        "/dev/null",
        "-p",
        project,
        "-f",
        str(ROOT / "compose.yaml"),
    ]
    print("Research fixture project", project, flush=True)
    try:
        await compose_call(
            command,
            "up",
            "-d",
            "--no-build",
            "--pull",
            "never",
            "--wait",
            "--wait-timeout",
            "35",
        )
        yield
    finally:
        await compose_call(command, "down", "--volumes", "--timeout", "5")


async def main(activation_fd):
    if not (await output("context", "inspect", "--format={{.Endpoints.docker.Host}}")).startswith(
        b"unix://"
    ):
        raise ValueError("Research requires a local Docker context")
    idle = int(os.getenv("DMZ_RESEARCH_IDLE_SECONDS", "120"))
    if not 1 <= idle <= 3600:
        raise ValueError("Research idle timeout must be between 1 and 3600 seconds")
    if os.getenv("DMZ_RESEARCH_LIVE") == "1":
        async with online(prepare()) as search:
            await serve(True, search_container=search, idle=idle, activation_fd=activation_fd)
    else:
        async with fixtures():
            await serve(
                False,
                local_eval=os.getenv("DMZ_RESEARCH_AUTO_DEMO") != "1",
                idle=idle,
                activation_fd=activation_fd,
            )
    print("Research operator stopped", flush=True)


if __name__ == "__main__":
    asyncio.run(main(int(sys.argv[1])))
