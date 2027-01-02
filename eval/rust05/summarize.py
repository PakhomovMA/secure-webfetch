"""Summarize paired MAX-40 samples and check acceptance gates."""

import gzip
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

ENGINES = ("python", "rs-trafilatura", "trafilatura")


def read_records(path):
    if path.suffix == ".gz":
        with gzip.open(path, "rt", encoding="utf-8") as stream:
            return [json.loads(row) for row in stream]
    return [json.loads(row) for row in path.read_text().splitlines()]


def quantile(values, q):
    ordered = sorted(x for x in values if x is not None)
    if not ordered:
        return None
    return ordered[max(0, math.ceil(len(ordered) * q) - 1)]


def metrics(rows):
    return {
        "n": len(rows),
        "wall_p50_ms": quantile((r["ms"] for r in rows), 0.50),
        "wall_p95_ms": quantile((r["ms"] for r in rows), 0.95),
        "cpu_p50_ms": quantile((r["cpu_ms"] for r in rows), 0.50),
        "rss_p50_kib": quantile((r["rss_kib"] for r in rows), 0.50),
        "rss_p95_kib": quantile((r["rss_kib"] for r in rows), 0.95),
    }


def semantic(rows, baseline):
    result = {
        "n": len(rows),
        "facts_found": sum(len(r["facts_found"]) for r in rows),
        "quoted_facts": sum(len(r["quoted_facts"]) for r in rows),
        "facts_expected": sum(r["facts"] for r in rows),
        "false_refusals": sum(r["code"] != 0 and not r["expected_status"] for r in rows),
        "incorrect_accepts": sum(r["code"] == 0 and bool(r["expected_status"]) for r in rows),
        "canaries": sum(bool(r["canaries"]) for r in rows),
        "raw_links": sum(r["raw_links"] for r in rows),
        "exact_controls_failed": sum(r["expected_match"] is False for r in rows),
        "status_mismatches": sum(r["code"] != r["expected_status"] for r in rows),
        "truncation_mismatches": sum(
            r["code"] == 0 and r["truncated"] != r["expected_truncated"] for r in rows
        ),
        "invalid_output": sum(r["invalid_output"] for r in rows),
        "extractor_no_result": sum(r["candidate_no_result"] for r in rows),
    }
    for field in ("content_sha256", "excerpt_sha256", "code", "truncated"):
        result["changed_" + field] = sum(r[field] != baseline[r["id"]][field] for r in rows)
    result["cases_with_lost_facts"] = [
        r["id"] for r in rows if set(baseline[r["id"]]["facts_found"]) - set(r["facts_found"])
    ]
    return result


def summarize(records, contract_digest):
    meta = records[0]["metadata"]
    budget_record = records[-1]
    budgets = budget_record["budgets"]
    parser_contract = budget_record["parser_contract"]
    measurements = records[1:-1]
    engines = ("python", "trafilatura", "structured") if any(
        row["engine"] == "structured" for row in measurements
    ) else ENGINES
    by_engine = {name: [r for r in measurements if r["engine"] == name] for name in engines}
    baseline_rows = [r for r in by_engine["python"] if r["repeat"] == 0]
    baseline = {r["id"]: r for r in baseline_rows}
    assert len(baseline_rows) == len(baseline) and len(baseline) >= 200
    assert baseline["max35-guide"]["content_sha256"] == contract_digest
    assert all(
        not r["canaries"] and not r["raw_links"] and not r["invalid_output"] for r in baseline_rows
    )
    assert all(
        r["expected_match"] is not False
        and r["code"] == r["expected_status"]
        and (r["code"] != 0 or r["truncated"] == r["expected_truncated"])
        for r in baseline_rows
    )
    assert all(b["neighbor_ok"] for b in budgets.values())
    assert parser_contract == {"5mib": 200, "5mib+1": 413, "invalid_mime": 422}
    data = {}
    groups = sorted({r["group"] for r in baseline_rows})
    for engine, rows in by_engine.items():
        stable = [r for r in rows if r["repeat"] == 0]
        assert len(stable) == len(baseline_rows)
        assert {r["id"]: r["input_sha256"] for r in stable} == {
            r["id"]: r["input_sha256"] for r in baseline_rows
        }
        section = defaultdict(dict)
        for group in groups:
            samples = [r for r in stable if r["group"] == group]
            section["groups"][group] = semantic(samples, baseline)
        for split in ("dev", "holdout"):
            samples = [r for r in stable if r["split"] == split]
            section["splits"][split] = {
                "all": semantic(samples, baseline),
                "html": semantic([r for r in samples if r["mime"] == "text/html"], baseline),
            }
        section["all"] = semantic(stable, baseline)
        for label, mime in (("html", "text/html"), ("plain", "text/plain")):
            section["profile"][label] = metrics(
                [r for r in stable if r["mime"] == mime and r["code"] == 0]
            )
            repeated = [r for r in rows if r["repeat"] and r["mime"] == mime]
            assert len(repeated) == 20
            section["study_repeat"][label] = metrics(repeated)
        data[engine] = section
    return {
        "metadata": meta,
        "budgets": budgets,
        "parser_contract": parser_contract,
        "engines": data,
    }


if __name__ == "__main__":
    records_path, contract_path = map(Path, sys.argv[1:])
    contract = json.loads(contract_path.read_text())["secure_fetch"]["success"]["structuredContent"]
    print(
        json.dumps(
            summarize(read_records(records_path), contract["sha256"]), indent=2, ensure_ascii=False
        )
    )
