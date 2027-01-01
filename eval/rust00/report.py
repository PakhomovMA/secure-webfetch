"""Summarize raw measurements. Use nearest-rank percentiles throughout."""

import json
import math
import sys
from pathlib import Path


def distribution(values):
    series = sorted(values)
    return {
        "n": len(series),
        "p50": series[math.ceil(0.50 * len(series)) - 1],
        "p95": series[math.ceil(0.95 * len(series)) - 1],
    }


def summarize(directory):
    cold = json.loads((directory / "cold.json").read_text())
    ready = json.loads((directory / "ready.json").read_text())
    result = {
        "cold": {
            key: distribution(r[key] for r in cold)
            for key in ("fetch_first_ms", "broker_search_ms", "additional_deep_ms")
        },
        "launch": {},
        "warm": {},
    }
    for tool in ("secure_fetch", "research"):
        rows = ready["launch"][tool]
        measurements = {key: distribution(row[key] for row in rows) for key in rows[0]}
        for key in ("rss_kib", "fds", "processes"):
            measurements["four_max_" + key] = max(point[key] for point in ready["concurrent"][tool])
        result["launch"][tool] = measurements
    for name in ("guide", "quick", "deep"):
        row = ready["warm"][name]
        result["warm"][name] = {
            "first_ms": row["first_ms"],
            "request_ms": distribution(row["samples_ms"]),
            "session": row["session"],
            "end": row["end"],
            "agent": row.get("agent"),
            "cgroups": {
                service: {
                    "cpu_ms": (after["cpu_us"] - row["before"][service]["cpu_us"]) / 1000,
                    "peak_bytes": after["peak_bytes"],
                }
                for service, after in row["after"].items()
            },
        }
    return result


if __name__ == "__main__":
    print(json.dumps(summarize(Path(sys.argv[1])), indent=2))
