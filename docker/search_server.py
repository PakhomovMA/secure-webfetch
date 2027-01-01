"""Private SearXNG on loopback. Only the operator can supply search tunnels."""

import os
import secrets
import signal
import subprocess

from uplink import publish_listener

publish_listener()
os.environ["SEARXNG_SECRET"] = secrets.token_hex(32)
with subprocess.Popen([".venv/bin/granian", "searx.webapp:app"]) as server:
    signal.signal(signal.SIGTERM, lambda *_: server.terminate())
    raise SystemExit(server.wait())
