"""Offline cross-checks for the published Rust-00 observations."""

import json
from pathlib import Path

import jsonschema
import pytest
from report import distribution, summarize

HERE = Path(__file__).parent


def read(name):
    return json.loads((HERE / name).read_text())


def test_complete_series():
    report = summarize(HERE)
    assert distribution(range(1, 101)) == {"n": 100, "p50": 50, "p95": 95}
    assert all(r["n"] == 30 for r in report["cold"].values())
    for launch in report["launch"].values():
        assert launch["ready_ms"]["n"] == 30
        assert launch["ready_ms"]["p95"] >= launch["init_ms"]["p95"] > 0
        assert launch["four_max_fds"] >= 4
        assert launch["four_max_rss_kib"] > 0
    for row in report["warm"].values():
        assert row["request_ms"]["n"] == 100
        assert row["request_ms"]["p50"] > 0
        assert all(g["peak_bytes"] > 0 and g["cpu_ms"] >= 0 for g in row["cgroups"].values())
    for scenario in read("research.json")["scenarios"].values():
        assert scenario["passed"] == scenario["attempts"] == 7


@pytest.mark.parametrize(
    "tool,stopped,denied,revoked",
    [
        ("secure_fetch", "POLICY_UNAVAILABLE", "DENIED_HOST", "DENIED_HOST"),
        ("research", "BROKER_OFFLINE", "DENIED_REDIRECT", "NO_APPROVED_RESULTS"),
    ],
)
def test_examples(tool, stopped, denied, revoked):
    record = read("contracts.json")[tool]
    assert {"stopped", "success", "denied", "cancellation", "revoked"} <= record.keys()
    schema = record["schema"]
    assert schema["name"] == tool
    for key, example in record.items():
        if key == "schema":
            continue
        jsonschema.validate(example["arguments"], schema["inputSchema"])
        if key == "cancellation":
            assert example["jsonrpc_error"] == {"code": 0, "message": "Request cancelled"}
            assert example["origin_released"] and example["audit"] == "CANCELLED"
            assert example["ping"] == {}
            continue
        data = example["structuredContent"]
        # Dynamic UUID and timestamp placeholders are strings. Do not validate formats here.
        jsonschema.validate(data, schema["outputSchema"])
        assert data["request_id"] == "<request_id>"
        code = {"denied": denied, "revoked": revoked, "stopped": stopped}.get(key)
        assert data.get("code") == code and example["isError"] == bool(code)
        if not code:
            assert data["trust_level"] == "untrusted_external_content"


def test_same_baseline():
    fetch, research = [
        read("contracts.json")[tool]["success"]["structuredContent"]
        for tool in ("secure_fetch", "research")
    ]
    dr09 = read("../dr09/baseline.json")
    assert fetch["sha256"] == research["sources"][0]["document_sha256"]
    assert fetch["policy_version"] == research["policy_version"] == dr09["contract"]["policy"]
    assert dr09["revision"] == "e038c2c56021008eadb30cd41173ce71044c69ab"


def test_opencode_states():
    traces = read("cli.json")
    for state, tool, expected in [
        ("no_operator", "dmz_secure_fetch", "POLICY_UNAVAILABLE"),
        ("no_research_broker", "zc_research", "BROKER_OFFLINE"),
        ("lazy", "dmz_secure_fetch", "rolls back"),
        ("deep", "zc_research", "rolls back"),
    ]:
        assert traces[state]["tool"] == tool
        assert traces[state]["observed"] == expected
