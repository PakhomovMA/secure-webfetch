"""Verify the frozen baseline, original Rust observations and repaired output."""

import json
import sys
from pathlib import Path

from summarize import metrics, read_records, semantic, summarize

HERE = Path(__file__).resolve().parent
FIELDS = (
    "group",
    "split",
    "mime",
    "input_sha256",
    "code",
    "content_sha256",
    "excerpt_sha256",
    "truncated",
    "facts",
    "facts_found",
    "quoted_facts",
    "canaries",
    "raw_links",
    "invalid_output",
)


def verify(records):
    original = read_records(HERE / "results.jsonl.gz")
    contract = json.loads((HERE.parent / "rust00/contracts.json").read_text())
    digest = contract["secure_fetch"]["success"]["structuredContent"]["sha256"]
    assert records[0]["metadata"] == original[0]["metadata"]
    summary = summarize(records, digest)
    rows = {(row["engine"], row["id"], row["repeat"]): row for row in records[1:-1]}
    assert len(rows) == len(records) - 2
    names = set()
    for row in original[1:-1]:
        if row["engine"] == "rs-trafilatura":
            continue
        key = row["engine"], row["id"], row["repeat"]
        replay = rows[key]
        for field in FIELDS:
            assert replay[field] == row[field], (key, field)
        if not row["repeat"]:
            names.add(row["id"])
    assert len(names) == 310
    for (engine, name, repeat), row in rows.items():
        if engine == "structured":
            reference = rows["python", name, repeat]
            for field in FIELDS:
                assert row[field] == reference[field], (name, repeat, field)
            assert not row["candidate_no_result"], (name, "empty Rust result")
    assert summary["engines"]["structured"]["groups"]["structural"]["n"] == 12
    outcome = {}
    for engine in ("python", "trafilatura", "structured"):
        previous = [rows[engine, name, 0] for name in sorted(names)]
        by_name = {name: rows["python", name, 0] for name in names}
        outcome[engine] = {
            "original_310": semantic(previous, by_name),
            "successful_html": metrics(
                [row for row in previous if row["mime"] == "text/html" and not row["code"]]
            ),
            "extra_12": summary["engines"][engine]["groups"]["structural"],
        }
    return outcome


if __name__ == "__main__":
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "parity.jsonl.gz"
    print(json.dumps(verify(read_records(path)), indent=2, ensure_ascii=False))
