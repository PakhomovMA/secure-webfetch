"""Bounded evidence and progress for one broker request."""

from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID, uuid4

from dmz.contract import Document

from .contract import Source, Task

MAX_MODEL_BYTES = 32000
PASSAGES_PER_DOCUMENT = 4
PASSAGE_CHARS = 600


class Stop(Exception):
    pass


def require(condition, code="INVALID_STEP"):
    if not condition:
        raise Stop(code)


@dataclass(frozen=True, slots=True)
class Limits:
    searches: int
    reads: int
    calls: int
    tokens: int = MAX_MODEL_BYTES


@dataclass(slots=True)
class Question:
    text: str
    status: str = "pending"
    documents: list[UUID] = field(default_factory=list)
    gaps: set[str] = field(default_factory=set)
    contradictions: set[tuple[str, str]] = field(default_factory=set)
    evidence: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class RetrievedDocument:
    id: UUID
    url: str
    final_url: str
    redirects: tuple[str, ...]
    policy_version: str
    retrieved_at: datetime
    sha256: str
    fetch_id: UUID
    text: str
    truncated: bool


@dataclass(frozen=True, slots=True)
class Passage:
    id: str
    document_id: UUID
    start: int
    end: int


class ResearchState:
    def __init__(self, task: Task):
        self.plan = [Question(task.task)]
        self.active = 0
        self.trace: list[dict] = []
        self.selected: tuple[str, ...] = ()
        self.limits = Limits(2, 4, 7) if task.mode == "deep" else Limits(1, 1, 3)
        self.urls: list[str] = []
        self.queries: list[str] = []
        self.read: set[int] = set()
        self.history: list[dict] = []
        self.documents: dict[UUID, RetrievedDocument] = {}
        self.passages: dict[str, Passage] = {}
        self.pending: dict | None = None
        self.outside = self.filtered = self.calls = self.tokens = 0
        self.closed = False

    @property
    def question(self):
        require(not self.closed)
        return self.plan[self.active]

    def remaining(self):
        return Limits(
            self.limits.searches - len(self.queries),
            self.limits.reads - len(self.read),
            self.limits.calls - self.calls,
            self.limits.tokens - self.tokens,
        )

    def register(self, doc: Document, text: str, spans: list[tuple[int, int]]):
        require(
            not self.closed
            and len(self.documents) < self.limits.reads
            and 1 <= len(spans) <= PASSAGES_PER_DOCUMENT
            and len(text) <= 24000
            and all(
                0 <= start < end <= len(text) and end - start <= PASSAGE_CHARS
                for start, end in spans
            ),
            "LIMIT",
        )
        document = RetrievedDocument(
            uuid4(),
            doc.requested_url,
            doc.final_url,
            doc.redirect_chain,
            doc.policy_version,
            doc.retrieved_at,
            doc.sha256,
            doc.request_id,
            text,
            doc.truncated,
        )
        self.documents[document.id] = document
        self.question.documents.append(document.id)
        pieces = []
        for start, end in spans:
            handle = "p_" + uuid4().hex
            self.passages[handle] = Passage(handle, document.id, start, end)
            pieces.append({"id": handle, "text": text[start:end]})
        return pieces

    def resolve(self, handle):
        require(not self.closed and handle in self.passages)
        passage = self.passages[handle]
        return passage, self.documents[passage.document_id]

    def source(self, handle):
        passage, document = self.resolve(handle)
        return Source(
            url=document.url,
            final_url=document.final_url,
            redirects=document.redirects,
            document_sha256=document.sha256,
            excerpt=document.text[passage.start : passage.end],
            truncated=document.truncated or len(document.text) > PASSAGE_CHARS,
            fetch_id=document.fetch_id,
        )

    def accept(self, handles):
        require(1 <= len(handles) <= 4 and len(set(handles)) == len(handles))
        for handle in handles:
            self.resolve(handle)
        self.question.evidence = tuple(handles)
        self.question.status = "selected"

    def record_conflict(self, first, second):
        _, left = self.resolve(first)
        _, right = self.resolve(second)
        require(left.id != right.id)
        self.question.contradictions.add(tuple(sorted((first, second))))

    def close(self):
        for question in self.plan:
            question.text = ""
            question.documents.clear()
            question.gaps.clear()
            question.contradictions.clear()
            question.evidence = ()
        self.plan.clear()
        self.documents.clear()
        self.passages.clear()
        self.urls.clear()
        self.queries.clear()
        self.read.clear()
        self.history.clear()
        self.trace.clear()
        self.selected = ()
        self.active = 0
        self.pending = None
        self.outside = self.filtered = self.calls = self.tokens = 0
        self.closed = True
