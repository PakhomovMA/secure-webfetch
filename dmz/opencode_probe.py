"""Verify skill and MCP discovery on a private OpenCode v2 server."""

import asyncio
import re
import sys
from pathlib import Path

import httpx


async def probe(binary):
    server = await asyncio.create_subprocess_exec(
        binary, "serve", "--hostname", "127.0.0.1", "--port", "0",
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        async with asyncio.timeout(30):
            address = (await server.stdout.readline()).decode().strip()
            credentials = (await server.stdout.readline()).decode().strip()
            endpoint = re.fullmatch(r"server listening on (http://127\.0\.0\.1:[0-9]+)", address)
            password = re.fullmatch(r"server password (\S+)", credentials)
            if not endpoint or not password:
                raise ValueError("OpenCode did not start its private loopback server.")
            params = {"location[directory]": str(Path.cwd().resolve())}
            async with httpx.AsyncClient(base_url=endpoint[1], auth=("opencode", password[1]),
                                         trust_env=False, params=params) as client:
                while True:
                    skills = (await client.get("/api/skill")).raise_for_status().json()["data"]
                    servers = (await client.get("/api/mcp")).raise_for_status().json()["data"]
                    dmz = next((entry["status"]["status"] for entry in servers if entry["name"] == "dmz"), None)
                    if dmz in {"failed", "disabled"}:
                        raise ValueError(f"OpenCode MCP dmz status: {dmz}.")
                    if dmz == "connected" and any(skill["id"] == "secure-research" for skill in skills):
                        return
                    await asyncio.sleep(0.2)
    finally:
        if server.returncode is None:
            server.terminate()
            try:
                await asyncio.wait_for(server.wait(), 5)
            except TimeoutError:
                server.kill()
                await server.wait()


if __name__ == "__main__":
    try:
        asyncio.run(probe(sys.argv[1]))
    except TimeoutError:
        sys.exit("OpenCode timed out discovering secure-research and the dmz MCP.")
    except (ValueError, httpx.HTTPError, OSError) as error:
        sys.exit(str(error))
    print("OpenCode discovered secure-research and connected to dmz.")
