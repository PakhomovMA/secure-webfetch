"""Persistent worker with central admission, per-origin fairness and scoped reuse."""

import asyncio
import hashlib
import json
import os
import time
from collections import Counter, OrderedDict
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import uuid4

import httpx
from pydantic import TypeAdapter, ValidationError
from starlette.applications import Starlette
from starlette.requests import ClientDisconnect
from starlette.responses import JSONResponse
from starlette.routing import Route

from .contract import MAX_BYTES, MAX_TEXT, SECURITY_NOTE, Code, Strict, Denial, Document, Failure, FetchInput
from .http import bounded_input, connected, health
from .policy import PolicyStore

hop_code = TypeAdapter(Code)

class Parsed(Strict):
    content: str
    truncated: bool


class Budget:
    def __init__(self, total, per_host, waiting):
        self.total, self.per_host, self.waiting = total, per_host, waiting
        self.condition = asyncio.Condition()
        self.hosts = Counter()
        self.running = self.queued = 0

    @asynccontextmanager
    async def slot(self, host):
        async with self.condition:

            def available():
                return self.running < self.total and self.hosts[host] < self.per_host

            if not available():
                if self.queued >= self.waiting:
                    raise Denial("BUSY")
                self.queued += 1
                try:
                    await self.condition.wait_for(available)
                finally:
                    self.queued -= 1
            self.running += 1
            self.hosts[host] += 1
        try:
            yield
        finally:
            async with self.condition:
                self.running -= 1
                self.hosts[host] -= 1
                if not self.hosts[host]:
                    del self.hosts[host]
                self.condition.notify_all()


@dataclass
class Flight:
    task: asyncio.Task
    measurements: dict
    subscribers: int = 0

    def log_completion(self, task):
        if task.cancelled():
            outcome = "cancelled"
        elif task.exception() is not None:
            outcome = "failed"
        else:
            outcome = "completed"
        print(json.dumps({**self.measurements, "outcome": outcome}), flush=True)


def setting(name, default, low, high):
    value = int(os.getenv(name, default))
    if not low <= value <= high:
        raise ValueError(f"invalid setting {name}")
    return value


class Worker:
    def __init__(self, client, policies=None, parser_client=None):
        self.parser_client = parser_client
        self.client = client
        self.policies = policies or PolicyStore()
        self.budget = Budget(
            setting("DMZ_TOTAL", 8, 1, 8),
            setting("DMZ_PER_HOST", 2, 1, 2),
            setting("DMZ_QUEUE", 16, 0, 16),
        )
        self.deadline = setting("DMZ_DEADLINE", 18, 1, 20)
        self.ttl = setting("DMZ_CACHE_TTL", 0, 0, 120)
        self.singleflight = os.getenv("DMZ_SINGLEFLIGHT", "1") == "1"
        self.flights = {}
        self.cache = OrderedDict()
        self.cache_version = None
        self.cache_timer = None
        self.backoff = {}
        self.callers = 0
        self.parsers = asyncio.Semaphore(2)

    def expire_cache(self):
        self.cache_timer = None
        now = time.monotonic()
        for key, (expiry, _) in list(self.cache.items()):
            if expiry <= now:
                del self.cache[key]
        if self.cache:
            earliest = min(expiry for expiry, _ in self.cache.values())
            self.cache_timer = asyncio.get_running_loop().call_later(
                max(0, earliest - now), self.expire_cache
            )

    async def gateway_version(self):
        try:
            res = await self.client.get("/version", timeout=2)
            if res.status_code == 200:
                return res.json()["policy_version"]
        except httpx.HTTPError, KeyError, ValueError:
            pass
        raise Denial("POLICY_UNAVAILABLE")

    async def parser_ready(self):
        async with self.parser_client.stream("GET", "/ready", timeout=2) as res:
            return res.status_code == 200

    async def verify(self, version, urls):
        gateway_version = await self.gateway_version()
        current = self.policies.current()
        for url in urls:
            current.authorize(url)
        if current.version != version or gateway_version != version:
            raise Denial("POLICY_UNAVAILABLE")

    async def parse(self, data, mime, limit):
        async with (
            self.parsers,
            self.parser_client.stream(
                "POST",
                "/transform",
                content=bytes(data),
                headers={"Content-Type": mime, "X-DMZ-Limit": str(limit)},
            ) as response,
        ):
            if response.status_code != 200:
                code = {408: "TIMEOUT", 413: "TOO_LARGE", 422: "FETCH_ERROR", 429: "BUSY"}.get(response.status_code)
                raise Denial(code or "POLICY_UNAVAILABLE")
            raw = bytearray()
            async for part in response.aiter_raw():
                if len(raw) + len(part) > 1000000:
                    raise Denial("TOO_LARGE")
                raw.extend(part)
            parsed = Parsed.model_validate_json(raw)
            if len(parsed.content) > limit or len(parsed.content.encode()) > MAX_TEXT:
                raise Denial("TOO_LARGE")
            return parsed.model_dump()

    async def retrieve(self, url, limit, policy, request_id, timing):
        chain = []
        current = url
        while True:
            started = time.monotonic()
            async with self.budget.slot(current.host):
                timing["queue_ms"] += (time.monotonic() - started) * 1000
                await self.verify(policy.version, [str(current)])
                if self.backoff.get(current.host, 0) > time.monotonic():
                    raise Denial("BUSY")
                started = time.monotonic()
                try:
                    async with self.client.stream(
                        "POST", "/hop", json={"url": str(current), "policy_version": policy.version}
                    ) as reply:
                        if reply.status_code != 200:
                            if reply.status_code != 403:
                                raise Denial("POLICY_UNAVAILABLE")
                            code = hop_code.validate_python(json.loads(await reply.aread())["code"])
                            if code == "BUSY":
                                self.backoff = {
                                    h: t for h, t in self.backoff.items() if t > time.monotonic()
                                }
                                self.backoff[current.host] = time.monotonic() + 1
                            raise Denial(
                                "DENIED_REDIRECT"
                                if chain and code in {"DENIED_IP", "DENIED_HOST", "INVALID_URL"}
                                else code
                            )
                        location = reply.headers.get("x-dmz-next")
                        if location:
                            if len(chain) == 3 or location in [str(url), *chain]:
                                raise Denial("DENIED_REDIRECT")
                            current = policy.authorize(location)
                            chain.append(str(current))
                            timing["redirects"] = len(chain)
                            continue
                        mime = reply.headers["content-type"]
                        body = bytearray()
                        async for part in reply.aiter_raw():
                            if len(body) + len(part) > MAX_BYTES:
                                raise Denial("TOO_LARGE")
                            body.extend(part)
                        timing.update(
                            wire_bytes=int(reply.headers["x-dmz-wire"]), decoded_bytes=len(body)
                        )
                finally:
                    timing["network_ms"] += (time.monotonic() - started) * 1000
                started = time.monotonic()
                try:
                    result = await self.parse(body, mime, limit)
                finally:
                    timing["extract_ms"] = (time.monotonic() - started) * 1000
                return Document(
                    status="ok",
                    trust_level="untrusted_external_content",
                    security_notes=(SECURITY_NOTE,),
                    request_id=request_id,
                    requested_url=str(url),
                    final_url=str(current),
                    redirect_chain=tuple(chain),
                    retrieved_at=datetime.now(UTC),
                    content_type=mime,
                    **result,
                    policy_version=policy.version,
                    sha256=hashlib.sha256(result["content"].encode()).hexdigest(),
                    cache_ttl_seconds=float(self.ttl),
                )

    async def shared(self, key, url, limit, policy, request_id, stats):
        flight = self.flights.get(key)
        joined = flight is not None
        if joined:
            if self.budget.queued >= self.budget.waiting:
                raise Denial("BUSY")
            self.budget.queued += 1
        else:
            measurements = dict(
                event="retrieval", flight_id=str(request_id), requested_host=url.host,
                policy_version=policy.version, queue_ms=0.0, network_ms=0.0, extract_ms=0.0,
                redirects=0, wire_bytes=0, decoded_bytes=0,
            )
            task = asyncio.create_task(self.retrieve(url, limit, policy, request_id, measurements))
            flight = self.flights[key] = Flight(task, measurements)
            task.add_done_callback(flight.log_completion)
        flight.subscribers += 1
        stats["flight_id"] = flight.measurements["flight_id"]
        stats["coalesced"] = joined
        try:
            return await asyncio.shield(flight.task)
        finally:
            flight.subscribers -= 1
            if joined:
                self.budget.queued -= 1
            if not flight.subscribers:
                self.flights.pop(key)
                flight.task.cancel()
                await asyncio.gather(flight.task, return_exceptions=True)

    async def fetch(self, message, request_id):
        started = time.monotonic()
        stats = dict(
            event="request",
            request_id=str(request_id),
            cache_hit=False,
            coalesced=False,
            callers=self.callers + 1,
            decision="deny",
            code="FETCH_ERROR",
        )
        self.callers += 1
        try:
            if self.callers > self.budget.total + self.budget.waiting:
                raise Denial("BUSY")
            async with asyncio.timeout(self.deadline):
                policy = self.policies.current()
                if self.cache_version != policy.version:
                    self.cache.clear()
                    self.cache_version = policy.version
                url = policy.authorize(message.url)
                stats.update(requested_host=url.host, policy_version=policy.version)
                await self.verify(policy.version, [str(url)])
                key = (str(url), policy.version, message.max_chars, "plaintext-v1")
                entry = self.cache.get(key)
                if entry and entry[0] > time.monotonic():
                    doc = entry[1]
                    stats["cache_hit"] = True
                else:
                    self.cache.pop(key, None)
                    flight_key = key if self.singleflight else (*key, request_id)
                    doc = await self.shared(
                        flight_key, url, message.max_chars, policy, request_id, stats
                    )
                await self.verify(policy.version, [doc.requested_url, *doc.redirect_chain])
                if self.ttl and not stats["cache_hit"] and not stats["coalesced"]:
                    self.cache[key] = (time.monotonic() + self.ttl, doc)
                    if len(self.cache) > 32:
                        self.cache.popitem(last=False)
                    if self.cache_timer is None:
                        self.expire_cache()
                stats.update(
                    decision="allow",
                    code="OK",
                    final_host=policy.authorize(doc.final_url).host,
                    text_bytes=len(doc.content.encode()),
                    truncated=doc.truncated,
                )
                return doc.model_copy(
                    update={"request_id": request_id, "cache_hit": stats["cache_hit"]}
                )
        except Denial as error:
            stats["code"] = error.code
        except TimeoutError, httpx.TimeoutException:
            stats["code"] = "TIMEOUT"
        except httpx.HTTPError, OSError:
            stats["code"] = "POLICY_UNAVAILABLE"
        except ValueError, KeyError:
            stats["code"] = "FETCH_ERROR"
        except asyncio.CancelledError:
            stats["code"] = "CANCELLED"
            raise
        finally:
            self.callers -= 1
            stats["total_ms"] = (time.monotonic() - started) * 1000
            print(json.dumps(stats), flush=True)
        return Failure.from_code(request_id, stats["code"])


@asynccontextmanager
async def lifespan(app):
    transport = httpx.AsyncHTTPTransport(
        uds="/gateway/gateway.sock",
        limits=httpx.Limits(max_connections=32, max_keepalive_connections=12),
    )
    async with (
        httpx.AsyncClient(
            base_url="http://gateway", transport=transport, trust_env=False, timeout=18
        ) as client,
        httpx.AsyncClient(
            base_url="http://parser",
            transport=httpx.AsyncHTTPTransport(uds="/parser/parser.sock"),
            trust_env=False,
            timeout=14,
        ) as parser_client,
    ):
        app.state.worker = Worker(client, parser_client=parser_client)
        try:
            yield
        finally:
            if app.state.worker.cache_timer:
                app.state.worker.cache_timer.cancel()


async def fetch(request):
    request_id = uuid4()
    try:
        if "origin" in request.headers or request.headers.get("x-dmz-client") != "mcp-v1":
            raise Denial("INVALID_URL")
        async with asyncio.timeout(3):
            message = FetchInput.model_validate_json(await bounded_input(request, 24576))
        result = await connected(request, request.app.state.worker.fetch(message, request_id))
        return JSONResponse(result.model_dump(mode="json"))
    except Denial, ValidationError, TimeoutError, ClientDisconnect:
        print(
            json.dumps(dict(event="request", request_id=str(request_id), decision="deny", code="INVALID_URL")),
            flush=True,
        )
        return JSONResponse(Failure.from_code(request_id, "INVALID_URL").model_dump(mode="json"))


async def ready(request):
    worker = request.app.state.worker
    try:
        async with asyncio.timeout(3):
            version = worker.policies.current().version
            ok = (
                version == await worker.gateway_version()
                and (await worker.client.get("/ready")).status_code == 200
                and await worker.parser_ready()
            )
    except Denial, httpx.HTTPError, TimeoutError:
        ok = False
    return JSONResponse({"ready": True, "policy_version": version}) if ok else health(False)


async def live(request):
    return health(True)


app = Starlette(
    routes=[Route("/v1/fetch", fetch, methods=["POST"]), Route("/ready", ready), Route("/live", live)],
    lifespan=lifespan,
)
