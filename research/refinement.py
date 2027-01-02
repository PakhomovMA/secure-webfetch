"""Operator-approved, single-choice Deep search refinements."""

import os
from types import MappingProxyType

from .contract import Task
from .state import ResearchState, Stop, require

# Public task text can contain at most 32 words. Larger integers identify
# complete queries, never positions supplied by a page or a search engine.
FIRST_ID = 32
GLOSSARY = MappingProxyType(
    {
        "python contextlib": (32, "contextmanager"),
        "javascript array map": (33, "callback"),
        "docker multi stage builds": (34, "COPY"),
        "java streams": (35, "Collectors"),
    }
)


class RefinementDenied(Stop):
    """Keep MCP diagnostics stable and expose a bounded operator reason."""

    def __init__(self, reason):
        super().__init__("INVALID_STEP")
        self.reason = reason


def _entry(task: Task, state: ResearchState):
    # In particular, never scan a page for keywords or build a dictionary
    # from its text. Discovery of a relevant term can only motivate a call.
    if (
        os.getenv("DMZ_RESEARCH_REFINEMENT") != "1"
        or task.mode != "deep"
        or not task.task.isascii()
        or state.closed
        or not state.passages
        or state.queries != [task.task]
        or state.remaining().searches <= 0
    ):
        return None
    return GLOSSARY.get(task.task.lower())


def choices(task: Task, state: ResearchState):
    entry = _entry(task, state)
    if entry is None:
        return []
    identifier, term = entry
    return [{"id": identifier, "term": term}]


def query(task: Task, state: ResearchState, indices: list[int]) -> str:
    """Verify typed IDs again at dispatch, independent of the model's view."""
    entry = _entry(task, state)
    if entry is not None:
        identifier, term = entry
        if indices != [identifier]:
            raise RefinementDenied("refinement_invalid_id")
        return f"{task.task} {term}"
    if any(index >= FIRST_ID for index in indices):
        raise RefinementDenied("refinement_not_offered")
    words = task.task.split()
    require(indices == sorted(set(indices)) and 0 <= indices[0] <= indices[-1] < len(words))
    return " ".join(words[index] for index in indices)
