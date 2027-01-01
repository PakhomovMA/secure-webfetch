import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

import httpx
import pytest

from dmz.contract import FetchInput
from dmz.policy import PolicyStore
from dmz.service import Worker
from dmz.parser import parse

URL = "https://docs.fixture.test/guide"


class Stream(httpx.AsyncByteStream):
    async def __aiter__(self):
        yield b"sample"


@asynccontextmanager
async def rig(tmp_path, monkeypatch, ttl=0):
    path = tmp_path / "policy"
    path.write_bytes(Path("config/policy.json").read_bytes())
    store = PolicyStore(path)
    hops = []
    entered, release = asyncio.Event(), asyncio.Event()

    async def gateway(req):
        if req.url.path == "/version":
            return httpx.Response(200, json={"policy_version": store.current().version})
        hops.append(json.loads(req.content)["url"])
        entered.set()
        await release.wait()
        if hops[-1].endswith("/jump"):
            return httpx.Response(200, headers={"x-dmz-next": "https://fast.fixture.test/guide"})
        return httpx.Response(
            200, headers={"content-type": "text/plain", "x-dmz-wire": "6"}, stream=Stream()
        )

    monkeypatch.setenv("DMZ_CACHE_TTL", str(ttl))
    async with httpx.AsyncClient(
        base_url="http://gateway", transport=httpx.MockTransport(gateway)
    ) as client:
        worker = Worker(client, store)
        worker.parse = parse
        yield worker, path, hops, entered, release


def call(worker, url=URL, limit=100):
    return worker.fetch(FetchInput(url=url, max_chars=limit), uuid4())


async def test_cache_expiry_scope_and_redirect_revocation(tmp_path, monkeypatch):
    async with rig(tmp_path, monkeypatch, ttl=1) as (worker, path, hops, _, release):
        release.set()
        jump = URL.replace("/guide", "/jump")
        original = await call(worker, jump)
        hit = await call(worker, jump)
        assert hit.cache_hit and hit.sha256 == original.sha256 and len(hops) == 2
        assert (await call(worker, jump, 2)).content == "sa" and len(hops) == 4
        await asyncio.sleep(1.05)
        assert not (await call(worker, jump)).cache_hit and len(hops) == 6
        path.write_bytes(path.read_bytes().replace(b'"fast.fixture.test", ', b""))
        assert (await call(worker, jump)).code == "DENIED_HOST"
        path.unlink()
        assert (await call(worker, jump)).code == "POLICY_UNAVAILABLE"


async def test_revoke_during_flight(tmp_path, monkeypatch):
    async with rig(tmp_path, monkeypatch) as (worker, path, hops, entered, release):
        tasks = [asyncio.create_task(call(worker)) for _ in range(8)]
        await entered.wait()
        path.write_bytes(path.read_bytes().replace(b'"docs.fixture.test", ', b""))
        release.set()
        assert all(x.code == "DENIED_HOST" for x in await asyncio.gather(*tasks))
        assert len(hops) == 1 and not worker.flights


@pytest.mark.parametrize("cancel_first", [True, False])
async def test_shared_audit_and_last_subscriber_cleanup(tmp_path, monkeypatch, capsys, cancel_first):
    async with rig(tmp_path, monkeypatch) as (worker, _, hops, entered, release):
        first = asyncio.create_task(call(worker))
        await entered.wait()
        second = asyncio.create_task(call(worker))
        async with asyncio.timeout(2):
            while next(iter(worker.flights.values())).subscribers != 2:
                await asyncio.sleep(0)
        if cancel_first:
            first.cancel()
            await asyncio.gather(first, return_exceptions=True)
        release.set()
        assert (await second).content == "sample" and len(hops) == 1
        await asyncio.gather(first, return_exceptions=True)
        events = [json.loads(s) for s in capsys.readouterr().out.splitlines()]
        retrieval, = (e for e in events if e["event"] == "retrieval")
        requests = [e for e in events if e["event"] == "request"]
        assert len(requests) == 2 and len({e["request_id"] for e in requests}) == 2
        assert all(e["flight_id"] == retrieval["flight_id"] and "wire_bytes" not in e for e in requests)
        assert {e["coalesced"]: e["code"] for e in requests} == {
            False: "CANCELLED" if cancel_first else "OK", True: "OK",
        }
        assert retrieval["outcome"] == "completed"
        assert retrieval["wire_bytes"] == retrieval["decoded_bytes"] == 6
        assert retrieval["network_ms"] > 0 and retrieval["extract_ms"] > 0
        release.clear()
        entered.clear()
        last = asyncio.create_task(call(worker))
        await entered.wait()
        last.cancel()
        await asyncio.gather(last, return_exceptions=True)
        events = [json.loads(s) for s in capsys.readouterr().out.splitlines()]
        retrieval, = (e for e in events if e["event"] == "retrieval")
        assert retrieval["outcome"] == "cancelled"
        assert worker.callers == worker.budget.running == worker.budget.queued == 0
        assert not worker.flights and not worker.budget.hosts


async def test_queue_full_deadline_and_fairness(tmp_path, monkeypatch):
    monkeypatch.setenv("DMZ_PER_HOST", "1")
    monkeypatch.setenv("DMZ_TOTAL", "2")
    monkeypatch.setenv("DMZ_QUEUE", "1")
    async with rig(tmp_path, monkeypatch) as (worker, _, hops, entered, release):
        worker.deadline = 0.2
        slow = asyncio.create_task(call(worker))
        await entered.wait()
        queued = asyncio.create_task(call(worker, URL + "?2"))
        await asyncio.sleep(0.01)
        assert (await call(worker, URL + "?3")).code == "BUSY"
        fast = asyncio.create_task(call(worker, URL.replace("docs.", "fast.")))
        await asyncio.sleep(0.03)
        assert len(hops) == 2 and worker.budget.running == 2
        results = await asyncio.gather(slow, queued, fast)
        assert all(r.code == "TIMEOUT" for r in results)
        assert (
            worker.budget.running == worker.budget.queued == worker.callers == 0 and not worker.flights
        )


async def test_disabled_singleflight_and_different_budgets(tmp_path, monkeypatch):
    async with rig(tmp_path, monkeypatch) as (worker, _, hops, _, release):
        release.set()
        results = await asyncio.gather(call(worker, limit=2), call(worker, limit=4))
        assert [r.content for r in results] == ["sa", "samp"] and len(hops) == 2
        worker.singleflight = False
        results = await asyncio.gather(call(worker), call(worker))
        assert all(r.content == "sample" for r in results) and len(hops) == 4
