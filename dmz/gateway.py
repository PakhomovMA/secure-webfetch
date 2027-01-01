"""Single-hop egress gateway. No tunnel, proxy forwarding or client-selected headers."""

import asyncio
import os
import ssl
import zlib
from collections import Counter
from pathlib import Path

import certifi
import httpx
from pydantic import ValidationError
from starlette.applications import Starlette
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from .contract import MAX_BYTES, Denial, Strict, URLText
from .http import bounded_input, connected, health
from .policy import PolicyStore

TYPES = {"text/html", "text/plain", "text/markdown"}
REDIRECTS = {301, 302, 303, 307, 308}
store = PolicyStore()
TRUST = Path(os.getenv("DMZ_FIXTURE_CERT", "/trust/fixture.pem"))
active = Counter()


class Hop(Strict):
    url: URLText
    policy_version: str


async def read_body(response, limit=MAX_BYTES, ratio=64):
    length = response.headers.get("content-length")
    if length is not None and (
        not length.isascii() or not length.isdigit() or len(length) > 12 or int(length) > limit
    ):
        raise Denial("TOO_LARGE")
    encoding = response.headers.get("content-encoding", "identity").lower()
    if encoding not in {"identity", "gzip"}:
        raise Denial("UNSUPPORTED_MIME")
    decoder = zlib.decompressobj(16 + zlib.MAX_WBITS) if encoding == "gzip" else None
    wire = 0
    body = bytearray()
    async for chunk in response.aiter_raw(chunk_size=16384):
        wire += len(chunk)
        if wire > limit:
            raise Denial("TOO_LARGE")
        if decoder:
            chunk = decoder.decompress(chunk, min(limit, max(4096, wire * ratio)) - len(body) + 1)
            if decoder.unconsumed_tail or decoder.unused_data:
                raise Denial("TOO_LARGE")
        body.extend(chunk)
        if len(body) > limit or (decoder and len(body) > max(4096, wire * ratio)):
            raise Denial("TOO_LARGE")
    if decoder and not decoder.eof:
        raise Denial("FETCH_ERROR")
    return bytes(body), wire


async def hop(message):
    policy = store.current()
    if policy.version != message.policy_version:
        raise Denial("POLICY_UNAVAILABLE")
    url = policy.authorize(message.url)
    if sum(active.values()) >= 8 or active[url.host] >= 2:
        raise Denial("BUSY")
    active[url.host] += 1
    try:
        uplink = not policy.offline and os.getenv("DMZ_OPERATOR_UPLINK") == "1"
        # In this namespace there is no DNS or routed network. The operator
        # endpoint independently authorizes, resolves and pins the CONNECT peer.
        address, port = (url.host, 443) if uplink else await policy.endpoint(url)
        if store.current().version != policy.version:
            raise Denial("POLICY_UNAVAILABLE")
        tls = ssl.create_default_context(cafile=str(TRUST) if policy.offline else certifi.where())
        if uplink and (anchors := Path("/etc/dmz-anchors/ca.pem")).is_file():
            tls.load_verify_locations(cafile=str(anchors))
        tls.minimum_version = ssl.TLSVersion.TLSv1_2
        target = url.copy_with(host=address, port=port)
        # A fresh origin client prevents SNI pooling across names sharing an IP,
        # cookie carry-over and reuse of a previous DNS authorization.
        transport = httpx.AsyncHTTPTransport(
            verify=tls,
            proxy="http://127.0.0.1:18443" if uplink else None,
            uds="/origin/fixture.sock" if policy.offline else None,
            limits=httpx.Limits(max_connections=1),
        )
        async with httpx.AsyncClient(
            transport=transport,
            trust_env=False,
            follow_redirects=False,
            timeout=httpx.Timeout(8, connect=4),
        ) as client:
            async with client.stream(
                "GET",
                target,
                headers={
                    "Host": url.host,
                    "Accept": "text/html,text/plain,text/markdown",
                    "Accept-Encoding": "gzip, identity",
                    "User-Agent": "RetrievalDMZ/0.3",
                },
                extensions={"sni_hostname": url.host},
            ) as response:
                if response.status_code in REDIRECTS:
                    locations = response.headers.get_list("location")
                    if len(locations) != 1:
                        raise Denial("DENIED_REDIRECT")
                    location = locations[0]
                    try:
                        if (
                            not location
                            or len(location) > 2048
                            or not location.isascii()
                            or any(ord(c) < 33 or ord(c) == 127 or c in "\\#" for c in location)
                        ):
                            raise Denial("DENIED_REDIRECT")
                        dest = policy.authorize(
                            location if "://" in location.split("?", 1)[0] else str(url.join(location))
                        )
                    except Denial, httpx.InvalidURL, ValueError:
                        raise Denial("DENIED_REDIRECT") from None
                    return Response(headers={"x-dmz-next": str(dest)})
                if response.status_code in (429, 503):
                    raise Denial("BUSY")
                if response.status_code != 200:
                    raise Denial("FETCH_ERROR")
                mime = response.headers.get("content-type", "").split(";")[0].strip().lower()
                if mime not in TYPES:
                    raise Denial("UNSUPPORTED_MIME")
                data, wire = await read_body(response)
                return Response(data, headers={"content-type": mime, "x-dmz-wire": str(wire)})
    finally:
        active[url.host] -= 1
        if not active[url.host]:
            del active[url.host]


async def dispatch(request):
    try:
        async with asyncio.timeout(16):
            message = Hop.model_validate_json(await bounded_input(request))
            return await connected(request, hop(message))
    except Denial as error:
        code = error.code
    except ValidationError:
        code = "INVALID_URL"
    except TimeoutError, httpx.TimeoutException:
        code = "TIMEOUT"
    except httpx.ProxyError as error:
        code = {
            "403 DENIED_IP": "DENIED_IP", "403 DENIED_HOST": "DENIED_HOST",
            "403 POLICY_UNAVAILABLE": "POLICY_UNAVAILABLE",
        }.get(str(error), "FETCH_ERROR")
    except OSError, httpx.HTTPError, zlib.error, ValueError:
        code = "FETCH_ERROR"
    return JSONResponse({"code": code}, status_code=403)


async def version(request):
    try:
        policy = store.current()
        if policy.offline and not TRUST.is_file():
            return health(False)
        return JSONResponse({"ready": True, "policy_version": policy.version})
    except Denial:
        return health(False)


async def readiness(request):
    try:
        policy = store.current()
        if policy.offline:
            async with asyncio.timeout(2):
                tls = ssl.create_default_context(cafile=str(TRUST))
                _, writer = await asyncio.open_unix_connection(
                    "/origin/fixture.sock", ssl=tls, server_hostname="docs.fixture.test"
                )
                writer.close()
                await writer.wait_closed()
        return health(True)
    except Denial, OSError, TimeoutError:
        return health(False)


app = Starlette(
    routes=[
        Route("/version", version),
        Route("/hop", dispatch, methods=["POST"]),
        Route("/ready", readiness),
    ]
)
