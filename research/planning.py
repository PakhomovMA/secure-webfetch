"""A bounded, deterministic plan for the optional single-agent Deep loop."""

import re
from itertools import combinations
from typing import Annotated
from urllib.parse import urlsplit

from pydantic import Field, model_validator

from dmz.contract import Strict

from .contract import Coverage
from .state import Question, ResearchState, Stop, require

MAX_QUESTIONS = 4
SEPARATORS = {"and", "versus", "vs", "vs.", "и", "или", "против"}
Word = Annotated[int, Field(ge=0, lt=32)]
Group = Annotated[tuple[Word, ...], Field(min_length=1, max_length=32)]


class Plan(Strict):
    groups: tuple[Group, ...] = Field(min_length=1, max_length=MAX_QUESTIONS)

    @model_validator(mode="after")
    def ordered(self):
        indices = [i for group in self.groups for i in group]
        if indices != sorted(set(indices)):
            raise ValueError("duplicate or unordered word")
        return self

    def questions(self, words):
        require(self.groups[-1][-1] < len(words))
        return [Question(" ".join(words[i] for i in group)) for group in self.groups]


def build_plan(topic):
    # Derive the plan before any untrusted input arrives. Keep the final clause
    # intact if further splitting would exceed the public response bound.
    groups, current = [], []
    words = topic.split()
    for i, word in enumerate(words):
        if (
            word.casefold() in SEPARATORS
            and current
            and i + 1 < len(words)
            and len(groups) < MAX_QUESTIONS - 1
        ):
            groups.append(tuple(current))
            current = []
        else:
            current.append(i)
    return Plan(groups=(*groups, tuple(current))).questions(words)


def keywords(text):
    return set(re.findall(r"[^\W_]+", text.casefold())) - SEPARATORS


def mentions_version(text, subject):
    """A version immediately following the named subject can qualify a partial match."""
    pattern = rf"(?<!\w){re.escape(subject)}\s+v?\d+(?:\.\d+)*(?!\w)"
    return bool(re.search(pattern, text.casefold()))


def possible_conflict(left, right, anchors):
    """Conservative signals for review, never a choice of which source is true."""
    common = keywords(left) & keywords(right)
    if not common & anchors or len(common) < 2:
        return False
    positive = {"enabled", "mandatory", "required", "включено", "обязательно"}
    negative = {"disabled", "optional", "off", "отключено", "необязательно"}
    a, b = keywords(left), keywords(right)
    if (a & positive and b & negative) or (a & negative and b & positive):
        return True
    pattern = r"\b(\d+(?:[.,]\d+)?)\s*(ms|seconds?|days?|мс|секунд[ыа]?|дней)\b"
    values = [re.findall(pattern, s.casefold()) for s in (left, right)]
    return any(x != y and unit == other for x, unit in values[0] for y, other in values[1])


class Planner:
    def __init__(self, state: ResearchState, topic: str):
        self.state = state
        state.plan = build_plan(topic)
        self.can_refine = len(topic.split()) > 1
        self.reason = None
        self.local_selection = False
        self.added = set()
        self.trace("plan")

    def trace(self, action):
        self.state.trace.append({"question": self.state.active, "decision": action})

    def evaluate(self, handles):
        state = self.state
        # A mirror is one piece of evidence even if it occupies another result slot.
        unique = {}
        for handle in handles:
            passage, doc = state.resolve(handle)
            excerpt = doc.text[passage.start : passage.end]
            unique.setdefault((doc.sha256, passage.start, passage.end), (handle, excerpt, doc))
        for q in state.plan:
            wanted = keywords(q.text)
            relevant = [
                (h, s, d)
                for h, s, d in unique.values()
                if wanted & keywords(s) and keywords(s) - wanted
            ]
            found = set().union(*(keywords(s) for _, s, _ in relevant))
            if not relevant and len(wanted) == 1:
                # A one-word lookup may name a page. An exact path component
                # is a locator only, so the question remains an explicit gap.
                relevant = [
                    (h, s, d)
                    for h, s, d in unique.values()
                    if wanted.intersection(urlsplit(d.url).path.casefold().split("/"))
                ]
            if len(wanted) >= 3 and len(wanted & found) < 2:
                # A shared product name alone cannot support a multi-term claim.
                version_query = wanted & {"version", "versions", "версия", "версии"}
                relevant = [
                    (h, s, d)
                    for h, s, d in relevant
                    if version_query and any(mentions_version(s, term) for term in wanted & found)
                ]
            q.evidence = tuple(h for h, _, _ in relevant)
            needs_confirmation = bool(
                wanted & {"verify", "verification", "independent", "confirmation", "подтверждение"}
            )
            corroborated = len({d.sha256 for _, _, d in relevant}) >= 2
            q.contradictions.clear()
            for (h, first, left), (k, second, right) in combinations(relevant, 2):
                if left.sha256 != right.sha256 and possible_conflict(first, second, wanted):
                    q.contradictions.add(tuple(sorted((h, k))))
            if q.contradictions:
                q.status = "conflict"
            elif wanted and wanted <= found and (not needs_confirmation or corroborated):
                q.status = "covered"
            else:
                q.status = "gap"
            q.gaps.discard("missing_terms")
            if q.status == "gap":
                q.gaps.add("missing_terms")

    def after_step(self, op, result):
        state = self.state
        self.trace(op)
        if op == "read_result":
            self.evaluate(state.passages)
            # When the index offers alternatives, check at least two documents
            # before treating a single lexical match as sufficient.
            if all(q.status == "covered" for q in state.plan) and (
                len(state.urls) == 1 or len({d.sha256 for d in state.documents.values()}) >= 2
            ):
                self.reason = "covered"
                return
            state.active = next(
                (i for i, q in enumerate(state.plan) if q.status != "covered"), state.active
            )
            if state.question.status == "covered":
                state.question.status = "checking"
            docs = list(state.documents.values())
            if docs and any(d.sha256 == docs[-1].sha256 for d in docs[:-1]):
                self.trace("duplicate")
        elif not result["results"] and len(state.queries) > 1:
            self.trace("repeated_results")
            if len(state.read) == len(state.urls):
                self.reason = "no_progress"

    def next_step(self):
        state = self.state
        remaining = state.remaining()
        if self.reason:
            return "finish"
        if not remaining.reads or remaining.calls <= 1 or remaining.tokens <= 2048:
            self.reason = "budget"
            return "finish"
        if len(state.read) < len(state.urls):
            return "read"
        if remaining.searches and (not state.queries or self.can_refine):
            return "search"
        self.reason = "exhausted"
        return "finish"

    def followup(self):
        """Bind additional reads to the most relevant remaining approved result."""
        state = self.state
        wanted = keywords(state.question.text)
        unread = [i for i in range(len(state.urls)) if i not in state.read]
        return max(unread, key=lambda i: len(wanted & keywords(state.urls[i])))

    def best_available(self):
        state = self.state
        chosen = []
        for q in state.plan:
            if q.contradictions:
                positions = {key: i for i, key in enumerate(state.passages)}
                first_pair = min(
                    (sorted(pair, key=positions.get) for pair in q.contradictions),
                    key=lambda pair: [positions[key] for key in pair],
                )
                chosen.extend(first_pair)
        for q in state.plan:
            if q.evidence:
                chosen.append(q.evidence[0])
        return list(dict.fromkeys(chosen))[:4]

    def finish(self, handles):
        state = self.state
        require(len(handles) <= 4 and len(set(handles)) == len(handles))
        for h in handles:
            state.resolve(h)
        if any(q.contradictions for q in state.plan):
            # Preserve both sides even if a model selects only one of them.
            handles = list(dict.fromkeys(self.best_available() + list(handles)))[:4]
        # Do not let another URL for the same text consume a citation slot.
        distinct = {}
        for h in handles:
            passage, doc = state.resolve(h)
            distinct.setdefault((doc.sha256, passage.start, passage.end), h)
        handles = tuple(distinct.values())
        self.evaluate(handles)
        if not any(q.evidence for q in state.plan):
            self.trace("no_evidence")
            raise Stop("NO_EVIDENCE")
        if any(q.status == "conflict" for q in state.plan):
            self.reason = "conflict"
        elif all(q.status == "covered" for q in state.plan):
            self.reason = "covered"
        elif self.reason in (None, "covered"):
            self.reason = "exhausted"
        self.trace(self.reason)
        return tuple(handles)

    def summary(self, handles):
        return {
            "coverage": "sufficient" if self.reason == "covered" else "partial",
            "reason": self.reason,
            "questions": tuple(
                Coverage(
                    question=q.text,
                    status=q.status,
                    sources=tuple(handles.index(h) for h in q.evidence),
                )
                for q in self.state.plan
            ),
        }
