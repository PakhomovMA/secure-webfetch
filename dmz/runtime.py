"""Image entry points; arguments come exclusively from Compose."""

import os
import sys

import httpx
import uvicorn


def main():
    role = sys.argv[1]
    if role == "fixture":
        from .fixture import serve

        serve()
    elif role in ("gateway", "service", "parser"):
        path = {
            "gateway": "/gateway/gateway.sock",
            "service": "/api/service.sock",
            "parser": "/parser/parser.sock",
        }[role]
        if role == "gateway" and os.getenv("DMZ_OPERATOR_UPLINK") == "1":
            from .uplink import publish_listener
            publish_listener()
        uvicorn.run(
            f"dmz.{role}:app",
            uds=path,
            access_log=False,
            log_level="warning",
            limit_concurrency=64,
            timeout_keep_alive=2,
            timeout_graceful_shutdown=20,
        )
    elif role == "probe":
        with httpx.Client(transport=httpx.HTTPTransport(uds=sys.argv[2]), timeout=2) as client:
            sys.exit(client.get("http://local/ready").status_code != 200)
    else:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
