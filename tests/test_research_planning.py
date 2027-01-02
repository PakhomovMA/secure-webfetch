"""Exercise the opt-in loop without any model or service network."""

import asyncio
import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pydantic import ValidationError

from dmz.contract import SECURITY_NOTE, Document
from dmz.provision import provision
from research.broker import Fixture
from research.contract import PlannedReport, Result, Task, result_adapter
from research.planning import Plan, build_plan
from research.state import Stop
from research.turn import Turn


@pytest.fixture
def enabled(tmp_path, monkeypatch):
    provision(tmp_path)
    monkeypatch.setenv("DMZ_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("DMZ_RESEARCH_PLAN", "1")
    monkeypatch.delenv("DMZ_RESEARCH_REFINEMENT", raising=False)


def test_plan_schema_and_bounds():
    plan = build_plan("срок и цена and retries versus timeout and limits")
    assert [q.text for q in plan] == ["срок", "цена", "retries", "timeout and limits"]
    for bad in [(), ((32,),), ((True,),), ((0, 0),), ((2,), (1,)), ((0,),) * 5]:
        with pytest.raises(ValidationError):
            Plan(groups=bad)
    with pytest.raises(Stop):
        Plan(groups=((0, 2),)).questions(["one", "two"])


async def run(topic, pages, *, quick=False, low_tokens=False, first_only=False):
    class Index(Fixture):
        async def search(self, query):
            return {
                "results": [{"url": f"https://docs.fixture.test/{i}"} for i in range(len(pages))]
            }

        async def infer(self, context):
            if quick:
                assert "plan" not in context
            else:
                assert context["active_question"] < len(context["plan"]) <= 4
            result = await super().infer(context)
            if first_only and "selection" in result:
                result["selection"]["passages"] = result["selection"]["passages"][:1]
            return result

    def handle(req):
        if req.url.path == "/ready":
            body = json.dumps({"policy_version": turn.policy.version}).encode()
        else:
            url = json.loads(req.content)["url"]
            content = pages[int(url.rsplit("/", 1)[1])]
            body = (
                Document(
                    status="ok",
                    trust_level="untrusted_external_content",
                    security_notes=(SECURITY_NOTE,),
                    request_id=uuid4(),
                    requested_url=url,
                    final_url=url,
                    redirect_chain=(),
                    retrieved_at=datetime.now(UTC),
                    content_type="text/plain",
                    content=content,
                    truncated=False,
                    sha256=hashlib.sha256(content.encode()).hexdigest(),
                    policy_version=turn.policy.version,
                )
                .model_dump_json()
                .encode()
            )
        return httpx.Response(200, stream=httpx.ByteStream(body))

    task = Task(task=topic, mode="quick" if quick else "deep")
    async with httpx.AsyncClient(
        base_url="https://localhost", transport=httpx.MockTransport(handle)
    ) as client:
        turn = Turn(task, uuid4(), client, Index(""), False)
        for _ in range(7):
            response = await turn.step({"op": "model", "tools": ["search_index", "read_result"]})
            if response.get("finish"):
                return await turn.report(), turn.state.trace
            await turn.step({"op": response["name"], "args": response["args"]})
            if low_tokens and turn.state.read:
                turn.state.tokens = 31999
        pytest.fail("unbounded loop")


async def test_quick_bypasses_planning(enabled, monkeypatch):
    monkeypatch.setattr("research.turn.Planner", lambda *args: pytest.fail("planned Quick"))
    report, trace = await run("alpha", ["alpha reference"], quick=True)
    assert not trace and report.model_calls == 3
    assert Result.validate_json(report.model_dump_json()) == report


async def test_early_stop_and_redacted_trace(enabled):
    report, trace = await run("alpha timeout", ["alpha timeout is 10 ms. PRIVATE_MARKER"])
    assert report.coverage == "sufficient" and report.reason == "covered"
    assert (report.searches, report.fetches, report.model_calls) == (1, 1, 3)
    assert trace[0]["decision"] == "plan" and trace[-1]["decision"] == "covered"
    assert "alpha" not in str(trace) and "PRIVATE_MARKER" not in str(trace)
    assert result_adapter().validate_json(report.model_dump_json()) == report
    with pytest.raises(ValidationError):
        Result.validate_json(report.model_dump_json())


async def test_gap_duplicate_results_and_budget(enabled):
    report, trace = await run("alpha and beta", ["alpha is required."])
    assert report.coverage == "partial" and report.reason == "no_progress"
    assert [q.status for q in report.questions] == ["covered", "gap"]
    assert report.questions[1].sources == ()
    assert any(step["decision"] == "repeated_results" and step["question"] == 1 for step in trace)
    report, _ = await run("alpha and beta", ["alpha is required."], low_tokens=True)
    assert report.reason == "budget" and report.sources[0].selection == "topic_match"
    assert report.model_calls == 2
    report, _ = await run("alpha and beta", [f"alpha version {i}" for i in range(6)])
    assert report.reason == "budget" and report.fetches == 4
    assert report.coverage == "partial"


async def test_conflict_survives_one_sided_model_selection(enabled):
    report, _ = await run(
        "alpha timeout", ["alpha timeout 10 ms", "alpha timeout 30 ms"], first_only=True
    )
    assert report.reason == "conflict" and report.coverage == "partial"
    assert report.questions[0].status == "conflict"
    assert len(report.questions[0].sources) == 2
    assert {s.selection for s in report.sources} == {"topic_match", "model"}
    forged = json.loads(report.model_dump_json())
    forged["questions"][0]["sources"] = [0, 3]
    with pytest.raises(ValidationError):
        PlannedReport.model_validate_json(json.dumps(forged))


async def test_same_document_via_mirrors_and_no_evidence(enabled):
    report, trace = await run("alpha and beta", ["alpha value 3", "alpha value 3", "beta value 2"])
    assert report.coverage == "sufficient" and len(report.sources) == 2
    assert any(x["decision"] == "duplicate" for x in trace)
    for pages in ([], ["unrelated weather bulletin"]):
        with pytest.raises(Stop, match="NO_EVIDENCE"):
            await run("alpha", pages)
    with pytest.raises(Stop, match="NO_EVIDENCE"):
        await run("Zeta platform licensing", ["Zeta uses UTF-16."])
    versioned, _ = await run("Zeta version changes", ["Zeta v2.1 requires HTTP."])
    assert versioned.coverage == "partial"
    located, _ = await run("0", ["A page identified by a number."])
    assert located.coverage == "partial" and located.questions[0].status == "gap"


async def test_mcp_planned_contract_uses_the_same_session_for_quick(enabled, tmp_path):
    planned, _ = await run("alpha and beta", ["alpha is required."])
    quick, _ = await run("alpha", ["alpha is required."], quick=True)
    calls = []

    async def serve(reader, writer):
        task = Task.model_validate_json(await reader.readline())
        calls.append(task.mode)
        result = planned if task.mode == "deep" else quick
        writer.write(result.model_dump_json().encode() + b"\n")
        await writer.drain()
        writer.close()

    params = StdioServerParameters(
        command=str(Path.cwd() / "scripts/research-mcp"),
        env={k: os.environ[k] for k in ("DMZ_CONFIG_DIR", "DMZ_RESEARCH_PLAN")},
    )
    async with (
        await asyncio.start_unix_server(serve, tmp_path / "research.sock"),
        stdio_client(params) as streams,
        ClientSession(*streams) as client,
    ):
        await client.initialize()
        [tool] = (await client.list_tools()).tools
        assert "PlannedReport" in tool.outputSchema["$defs"]
        for mode, topic, expected in (
            ("quick", "alpha", quick),
            ("deep", "alpha and beta", planned),
        ):
            reply = await client.call_tool("research", {"task": topic, "mode": mode})
            assert not reply.isError
            assert reply.structuredContent == expected.model_dump(mode="json")
    assert calls == ["quick", "deep"]


@pytest.mark.skipif(os.getenv("DMZ_RESEARCH_TEST") != "1", reason="requires fixture images")
async def test_real_planned_agent_and_trace(monkeypatch, stack):
    from research.broker import IMAGE, execute

    class Index(Fixture):
        async def search(self, query):
            return {
                "results": [
                    {"url": "https://docs.fixture.test/guide"},
                    {"url": "https://docs.fixture.test/plain"},
                ]
            }

    for key in ("DMZ_CONFIG_DIR", "DMZ_PORT"):
        monkeypatch.setenv(key, stack.env[key])
    monkeypatch.setenv("DMZ_RESEARCH_PLAN", "1")
    task = Task(task="transaction and absent", mode="deep")
    metrics = {}
    report = await execute(task, uuid4(), IMAGE, Index(""), False, metrics)
    assert report.coverage == "partial" and report.reason == "no_progress"
    assert [q.status for q in report.questions] == ["covered", "gap"]
    assert report.fetches == report.searches == 2
    assert "transaction" not in str(metrics) and "fixture.test" not in str(metrics)
    assert metrics["decisions"][-1] == {"question": 1, "decision": "no_progress"}
