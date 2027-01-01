import asyncio
import json
import math
import os
import statistics
import time
from pathlib import Path


HOSTS = ("docs", "fast", "third", "fourth")


def usage(stack, role):
    code = """import json, pathlib
p=pathlib.Path('/sys/fs/cgroup')
print(json.dumps(dict(peak_bytes=int((p/'memory.peak').read_text()),
 cpu_usec=int((p/'cpu.stat').read_text().split()[1]), fds=len(list(pathlib.Path('/proc/1/fd').iterdir())))))
"""
    return json.loads(stack.compose("exec", "-T", role, "python", "-B", "-c", code).stdout)


def summary(samples):
    return {
        "p50": round(statistics.median(samples), 2),
        "p95": round(sorted(samples)[math.ceil(0.95 * len(samples)) - 1], 2),
    }


async def test_parallel_baseline(stack):
    report = {"version": "0.3", "lazy_start_seconds": round(stack.start_seconds, 2), "scenarios": []}
    for n in (1, 4, 8):
        rows = []
        ids = []
        before = usage(stack, "worker")
        for batch in range(4):

            async def timed(i):
                marker = f"n{n}-b{batch}-i{i}"
                began = time.monotonic()
                response = await stack.call("delay?id=" + marker, HOSTS[i % 4])
                elapsed = (time.monotonic() - began) * 1000
                assert response["content"] == "Fixture text " + marker
                assert (
                    not response["cache_hit"]
                    and response["trust_level"] == "untrusted_external_content"
                )
                return response["request_id"], elapsed

            batch_rows = await asyncio.gather(*(timed(i) for i in range(n)))
            ids.extend(row[0] for row in batch_rows)
            rows.extend(row[1] for row in batch_rows)
        logs = stack.compose("logs", "--no-log-prefix", "worker").stdout.splitlines()
        events = [json.loads(line) for line in logs if line.startswith("{")]
        requests = [e for e in events if e.get("request_id") in ids]
        assert len(requests) == n * 4 and all(e["decision"] == "allow" for e in requests)
        flight_ids = {e["flight_id"] for e in requests}
        events = [e for e in events if e["event"] == "retrieval" and e["flight_id"] in flight_ids]
        assert len(events) == len(flight_ids) == n * 4
        after = usage(stack, "worker")
        assert after["fds"] <= before["fds"] + 24 and after["peak_bytes"] < 640 << 20
        report["scenarios"].append(
            {
                "parallel": n,
                "requests": n * 4,
                "end_to_end_ms": summary(rows),
                **{
                    key: summary([e[key] for e in events])
                    for key in ("queue_ms", "network_ms", "extract_ms")
                },
                "wire_bytes": sum(e["wire_bytes"] for e in events),
                "worker_cpu_ms": round((after["cpu_usec"] - before["cpu_usec"]) / 1000, 2),
                "worker_peak_mib": round(after["peak_bytes"] / (1 << 20), 2),
                "parser_peak_mib": round(usage(stack, "parser")["peak_bytes"] / (1 << 20), 2),
                "worker_fds_before": before["fds"],
                "worker_fds_after": after["fds"],
            }
        )
    observed = stack.counts()
    assert 1 < observed["total_peak"] <= 8 and max(observed["peak"].values()) <= 2
    report["origin_peak"] = observed["total_peak"]
    report["origin_per_host_peak"] = max(observed["peak"].values())
    if output := os.getenv("DMZ_REPORT_PATH"):
        Path(output).write_text(json.dumps(report, indent=2) + "\n")


async def test_singleflight_and_mixed_traffic(stack):
    before = stack.counts()["counts"].get("delay", 0)
    results = await asyncio.gather(*(stack.call("delay?id=shared") for _ in range(8)))
    assert all(r["content"] == "Fixture text shared" for r in results)
    assert len({r["request_id"] for r in results}) == 8
    assert stack.counts()["counts"]["delay"] == before + 1
    calls = [stack.call("delay?id=" + str(i)) for i in range(7)]
    calls.append(stack.call("denied", "fast"))
    results = await asyncio.gather(*calls)
    assert results[-1]["code"] == "DENIED_REDIRECT"
    assert [r["content"] for r in results[:-1]] == ["Fixture text " + str(i) for i in range(7)]
    assert stack.counts()["counts"].get("canary", 0) == 0
