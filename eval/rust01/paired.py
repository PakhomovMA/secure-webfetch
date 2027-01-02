"""Paired Rust-00 measurements against a single isolated ready broker on macOS."""

import json
import os
import subprocess
import sys
from contextlib import ExitStack, contextmanager
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "rust00"))
import bench
from report import distribution

RUST = str(HERE / "launch")
PYTHON = bench.TOOLS[bench.RESEARCH]
COMMANDS = {"python": PYTHON, "rust": RUST}


@contextmanager
def laboratory():
    with bench.laboratory() as stack:
        stack.env = {
            k: v
            for k, v in stack.env.items()
            if k.startswith("DMZ_")
            or k
            in {
                "HOME",
                "PATH",
                "TMPDIR",
                "UV_PROJECT_ENVIRONMENT",
                "UV_PYTHON_INSTALL_DIR",
                "COMPOSE_PROJECT_NAME",
                "RESEARCH_MCP_BIN",
                "DOCKER_CONTEXT",
            }
        }
        yield stack


@contextmanager
def ready(stack):
    stack.compose("up", "-d", "--no-build", "--pull", "never", "--wait", "--wait-timeout", "45")
    with bench.broker(stack, bench.RESEARCH) as operator:
        yield operator


def session(stack, name):
    bench.TOOLS[bench.RESEARCH] = COMMANDS[name]
    return bench.client(stack, bench.RESEARCH)


def order(index):
    return ("python", "rust") if index % 2 == 0 else ("rust", "python")


def run(stack, operator, path):
    result = {
        "base": "785adb97d6c311c99bcdcc23c134fb188eace4bd",
        "binary_bytes": Path(os.environ["RESEARCH_MCP_BIN"]).stat().st_size,
        "images": {
            tag: subprocess.check_output(
                ["docker", "image", "inspect", "--format={{.Id}}", tag],
                text=True,
            ).strip()
            for tag in (
                "secure-retrieval-runtime:0.3",
                "secure-retrieval-ingress:0.3",
                "dmz-research:db1b751",
                "dmz-searx:fixture",
            )
        },
        "launch": {"python": [], "rust": []},
        "concurrent": {},
        "warm": {},
    }
    for i in range(30):
        for name in order(i):
            with session(stack, name) as c:
                c.stats.update(bench.snapshot([c]))
            result["launch"][name].append(c.stats)
    print("launch 30 pairs", flush=True)
    bench.save(path, result)
    for name, launcher in COMMANDS.items():
        bench.TOOLS[bench.RESEARCH] = launcher
        result["concurrent"][name] = bench.concurrent(stack, bench.RESEARCH)
    bench.save(path, result)
    for mode, payload in (("quick", bench.QUICK), ("deep", bench.DEEP)):
        row = result["warm"][mode] = {name: {"samples_ms": []} for name in COMMANDS}
        log = stack.scratch / "research.log"
        offset = len(log.read_text().splitlines())
        row["before"] = bench.cgroups(stack, operator)
        with ExitStack() as pool:
            clients = {name: pool.enter_context(session(stack, name)) for name in COMMANDS}
            for i in range(101):
                for name in order(i):
                    started = bench.clock()
                    data = clients[name].call(payload)
                    elapsed = bench.ms(started)
                    assert data["profile"] == "offline-scripted"
                    assert data["model_calls"] == (3 if mode == "quick" else 5)
                    if i:
                        row[name]["samples_ms"].append(elapsed)
                    else:
                        row[name]["first_ms"] = elapsed
                if i % 20 == 0:
                    print(mode, i, flush=True)
                    bench.save(path, result)
            for name, c in clients.items():
                row[name]["end"] = bench.snapshot([c])
        row["after"] = bench.cgroups(stack, operator)
        events = [json.loads(e) for e in log.read_text().splitlines()[offset:]]
        assert len(events) == 202 and all(e["code"] == "OK" for e in events)
        for name, c in clients.items():
            row[name]["session"] = c.stats
            selected = [events[2 * i + order(i).index(name)] for i in range(101)]
            row[name]["agent"] = {
                "cpu_us": sum(e["cpu_usec"] for e in selected),
                "peak_kib": max(e["peak_kib"] for e in selected),
            }
        bench.save(path, result)
    return result


def summarize(data):
    result = {}
    for name in COMMANDS:
        rows = data["launch"][name]
        concurrent = data["concurrent"][name]
        stats = {k: distribution(row[k] for row in rows) for k in rows[0]}
        for k in ("rss_kib", "fds", "processes"):
            stats["four_max_" + k] = max(p[k] for p in concurrent)
        for mode in ("quick", "deep"):
            stats[mode] = distribution(data["warm"][mode][name]["samples_ms"])
        assert len(rows) == 30 and stats["quick"]["n"] == stats["deep"]["n"] == 100
        result[name] = stats
    return result


if __name__ == "__main__":
    path = Path(sys.argv[1])
    if path.exists():
        raise SystemExit("Choose a fresh result path")
    with laboratory() as stack, ready(stack) as operator:
        print(json.dumps(summarize(run(stack, operator, path)), indent=2))
