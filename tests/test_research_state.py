import asyncio
import hashlib
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from dmz.contract import SECURITY_NOTE, Document
from research import broker
from research.contract import Task
from research.state import ResearchState, Stop
from research.turn import excerpt_spans


def document(text):
    base = "https://docs.fixture.test"
    return Document(
        status="ok",
        trust_level="untrusted_external_content",
        security_notes=(SECURITY_NOTE,),
        request_id=uuid4(),
        requested_url=base + "/redirect",
        final_url=base + "/guide",
        redirect_chain=(base + "/guide",),
        retrieved_at=datetime.now(UTC),
        content_type="text/plain",
        content=text,
        sha256=hashlib.sha256(text.encode()).hexdigest(),
        truncated=True,
        policy_version="1" * 64,
    )


def test_evidence_provenance_and_task_local_ids():
    task = Task(task="documentation", mode="deep")
    first, other = ResearchState(task), ResearchState(task)
    text = "効果 ё " * 390 + "documentation final words"
    doc = document(text)
    spans = excerpt_spans(text, task.task)
    pieces = first.register(doc, text, spans)
    [sibling] = other.register(doc, text, spans[:1])
    assert len(pieces) == 4
    for piece, (start, end) in zip(pieces, spans, strict=True):
        passage, stored = first.resolve(piece["id"])
        assert (passage.start, passage.end) == (start, end)
        assert stored.id != doc.request_id
        assert stored.policy_version == doc.policy_version
        assert stored.retrieved_at == doc.retrieved_at
        src = first.source(piece["id"])
        assert src.excerpt == piece["text"] == stored.text[start:end]
        assert src.url == doc.requested_url and src.final_url == doc.final_url
        assert src.redirects == doc.redirect_chain and src.document_sha256 == doc.sha256
        assert src.truncated and src.fetch_id == doc.request_id
    handle = pieces[0]["id"]
    for ids in ((sibling["id"],), ("p_" + uuid4().hex,), (handle, handle)):
        with pytest.raises(Stop, match="INVALID_STEP"):
            first.accept(ids)
        assert not first.question.evidence
    first.accept([handle])
    assert first.question.evidence == (handle,)
    [additional] = first.register(document("different"), "different", [(0, 9)])
    first.record_conflict(handle, additional["id"])
    assert first.question.contradictions == {tuple(sorted((handle, additional["id"])))}
    first.close()
    assert not (first.plan or first.documents or first.passages)
    with pytest.raises(Stop, match="INVALID_STEP"):
        first.resolve(handle)
    assert other.source(sibling["id"]).excerpt == sibling["text"]


def test_ledger_bounded_at_four_documents_and_sixteen_passages():
    state = ResearchState(Task(task="document", mode="deep"))
    text = "𐍈" * 24000
    doc = document(text)
    spans = [(i, i + 600) for i in range(0, 2400, 600)]
    for _ in range(4):
        state.register(doc, text, spans)
    assert len(state.documents) == 4 and len(state.passages) == 16
    assert sum(len(row.text.encode()) for row in state.documents.values()) == 384000
    with pytest.raises(Stop, match="LIMIT"):
        state.register(doc, text, spans)
    short = ResearchState(Task(task="document"))
    with pytest.raises(Stop, match="LIMIT"):
        short.register(doc, text + "x", spans)
    with pytest.raises(Stop, match="LIMIT"):
        short.register(doc, text, spans + [(0, 1)])
    assert not (short.documents or short.passages)


@pytest.mark.parametrize("exit_mode", ["success", "failure", "cancel"])
async def test_broker_clears_state_on_every_exit(exit_mode, monkeypatch):
    captured = []
    running = asyncio.Event()

    class ObservedTurn:
        def __init__(self, task, *_):
            self.state = ResearchState(task)
            self.state.register(document("evidence"), "evidence", [(0, 8)])
            self.state.history.append({"untrusted_external_content": "evidence"})
            captured.append(self.state)

        async def check(self):
            pass

    async def agent(*_):
        running.set()
        if exit_mode == "cancel":
            await asyncio.Event().wait()
        if exit_mode == "failure":
            raise Stop("UNAVAILABLE")
        return "ok"

    monkeypatch.setattr(broker, "client_context", lambda: False)
    monkeypatch.setattr(broker, "Turn", ObservedTurn)
    monkeypatch.setattr(broker, "run_agent", agent)
    pending = asyncio.create_task(
        broker.execute(Task(task="documentation"), uuid4(), "", broker.Fixture(""), False, {})
    )
    await running.wait()
    if exit_mode == "cancel":
        pending.cancel()
        with pytest.raises(asyncio.CancelledError):
            await pending
    elif exit_mode == "failure":
        with pytest.raises(Stop, match="UNAVAILABLE"):
            await pending
    else:
        assert await pending == "ok"
    [state] = captured
    assert state.closed and not (state.plan or state.documents or state.passages or state.history)
