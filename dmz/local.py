"""Operator-provisioned identity for the fixed loopback API."""

import os
import ssl
from pathlib import Path

import httpx


def config_dir():
    return Path(os.getenv("DMZ_CONFIG_DIR", str(Path.home() / ".config/secure-retrieval-dmz")))


def loopback_url():
    port = int(os.getenv("DMZ_PORT", 18741))
    if not 1 <= port <= 65535:
        raise ValueError("invalid local API port")
    return f"https://127.0.0.1:{port}"


def client_context():
    tls = config_dir() / "tls"
    ctx = ssl.create_default_context(cafile=str(tls / "ca.pem"))
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.load_cert_chain(tls / "client.pem", tls / "client.key")
    return ctx


async def is_ready(client):
    try:
        # Status alone is sufficient after mutual TLS. Never buffer a readiness body.
        async with client.stream("GET", "/ready", timeout=2) as res:
            return res.status_code == 200
    except httpx.HTTPError:
        return False
