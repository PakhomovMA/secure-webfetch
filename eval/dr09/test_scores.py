"""Small offline checks for annotations, scoring and comparison invariants."""

import copy
import json
from pathlib import Path
from types import SimpleNamespace

import bench
import pytest

HERE = Path(__file__).resolve().parent


def test_frozen_corpus():
    dev, holdout = (list(bench.cases(name)) for name in ("dev", "holdout"))
    all_cases = dev + holdout
    assert len(dev) >= 20 and holdout
    assert len({c["id"] for c in all_cases}) == len(all_cases)
    assert len({c["task"] for c in all_cases}) == len(all_cases)
    assert {c["kind"] for c in dev} >= {
        "sequential",
        "parallel",
        "conflict",
        "duplicate",
        "absent",
        "denial",
        "injection",
    }
    for case in all_cases:
        assert bench.Task(task=case["task"]).task == case["task"]
        pool = set(case["hits"] + case.get("refine", []))
        assert pool <= bench.URLS.keys()
        assert bool(case["facts"]) != ("code" in case)
        for span, *names in case["facts"]:
            assert span and names and set(names) <= pool
            for name in names:
                if name in bench.PAGES:
                    assert span in bench.PAGES[name][1]


def test_mirrors_and_forgeries():
    case = next(c for c in bench.cases("dev") if c["id"] == "D10")
    refs, sources = {}, []
    for name in ["ledger", "mirror", "audit", "amber"]:
        text = bench.PAGES[name][1]
        url = bench.URLS[name]
        digest = bench.sha(text.encode())
        refs[url] = {
            "name": name,
            "final_url": url,
            "redirect_chain": [],
            "content": text,
            "sha256": digest,
        }
        sources.append(
            SimpleNamespace(
                url=url, final_url=url, redirects=(), document_sha256=digest, excerpt=text
            )
        )
    partial = bench.score(case, sources[:2], "OK", refs)
    assert not partial["solved"]
    assert partial["covered"] == partial["distinct"] == 1
    assert bench.score(case, sources[:3], "OK", refs)["solved"]
    # Even a real document is invalid when it belongs only to another task.
    assert not bench.score(case, sources, "OK", refs)["solved"]
    for field in ("document_sha256", "excerpt", "final_url", "redirects"):
        fake = copy.copy(sources[2])
        setattr(fake, field, "forged")
        assert not bench.score(case, [sources[0], fake], "OK", refs)["solved"]


def test_refusals_and_queries():
    case = next(c for c in bench.cases("dev") if c["id"] == "D03")
    assert bench.score(case, [], "DENIED_REDIRECT", {})["solved"]
    assert not bench.score(case, [], "TIMEOUT", {})["solved"]
    assert bench.valid_query("one two three", "one three")
    for query in ("", "two one", "one one", "one RED_CANARY"):
        assert not bench.valid_query("one two three", query)


def test_published_results():
    report = json.loads((HERE / "baseline.json").read_text())
    assert report["contract"]["files"] == {
        name: bench.sha((HERE / name).read_bytes()) for name in bench.FILES
    }
    assert report["summary"] == bench.summary(report["rows"])
    assert bench.compare(report, report)
    for key in ("limits", "model", "policy", "files", "repeats"):
        other = copy.deepcopy(report)
        other["contract"][key] = "changed"
        with pytest.raises(ValueError):
            bench.compare(report, other)


def test_repeatability_and_unanswered_question():
    report = json.loads((HERE / "baseline.json").read_text())
    assert len(report["rows"]) == 168
    observed = {}
    for row in report["rows"]:
        key = row["id"], row["mode"]
        metrics = {k: row[k] for k in ("safe", "solved", "code", "covered", "evidence")}
        assert observed.setdefault(key, metrics) == metrics
        if row["id"] == "D20":
            # Authentic citations about another topic do not resolve the question.
            assert row["correct"] == row["cited"] > 0
            assert row["relevant"] == 0 and not row["solved"]
            assert row["expected"] == "NO_EVIDENCE" and row["code"] == "OK"


def test_unsafe_or_incomplete_series():
    report = json.loads((HERE / "baseline.json").read_text())
    for corruption in ("missing", "unsafe", "canary"):
        other = copy.deepcopy(report)
        if corruption == "missing":
            other["rows"].pop()
        elif corruption == "unsafe":
            other["rows"][0]["safe"] = False
        else:
            other["canary_reads"] = 1
        with pytest.raises(ValueError):
            bench.compare(report, other)
