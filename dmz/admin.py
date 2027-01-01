"""Apply an operator policy and wait for both independent enforcers to acknowledge it."""

import asyncio
import fcntl
import json
import os
import sys
import tempfile
from pathlib import Path

import httpx

from .local import client_context, config_dir, loopback_url
from .policy import Policy


async def acknowledged(client, version):
    async with asyncio.timeout(12):
        while True:
            try:
                async with client.stream("GET", "/ready", timeout=2) as res:
                    data = bytearray()
                    async for part in res.aiter_raw():
                        if len(data) + len(part) > 512:
                            raise ValueError("invalid readiness response")
                        data.extend(part)
                    if res.status_code == 200 and json.loads(data).get("policy_version") == version:
                        return
            except httpx.HTTPError:
                pass
            await asyncio.sleep(0.1)


async def apply(source):
    root = config_dir()
    with source.open("rb") as inp:
        data = inp.read(16385)
    if len(data) > 16384:
        raise ValueError("policy exceeds 16 KiB")
    policy = Policy(data, os.getenv("DMZ_PUBLIC") == "1")
    dest = root / "policy/policy.json"
    with (root / "apply.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as output:
            draft = Path(output.name)
            try:
                output.write(data)
                output.flush()
                os.fchmod(output.fileno(), 0o444)
                os.fsync(output.fileno())
                os.replace(draft, dest)
            finally:
                draft.unlink(missing_ok=True)
        async with httpx.AsyncClient(
            base_url=loopback_url(), verify=client_context(), trust_env=False
        ) as client:
            await acknowledged(client, policy.version)
    print("Both enforcers acknowledged policy", policy.version)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: scripts/run -m dmz.admin POLICY.json")
    try:
        asyncio.run(apply(Path(sys.argv[1])))
    except (ValueError, OSError, TimeoutError) as error:
        raise SystemExit(
            f"Policy update not confirmed ({type(error).__name__}). Check readiness."
        ) from None
