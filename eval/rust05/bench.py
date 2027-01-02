"""Measure disposable extractors inside the unchanged baseline image."""

import argparse
import asyncio
import hashlib
import importlib.metadata
import json
import os
import re
import signal
import subprocess
import sys
import time
from dataclasses import replace
from itertools import chain
from pathlib import Path

from corpus import ABSENT, HTML, TEXT, cases
from extra import unseen

ROOT = Path("/experiment")
EXTRACT = "/opt/dmz/dmz/extract.py"
PYTHON = "/opt/dmz/.venv/bin/python"
ENGINES = ("python", "rs-trafilatura", "trafilatura")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read_cgroup(name):
    return Path("/sys/fs/cgroup", name).read_text().strip()


def metadata():
    assert not any(
        int(line.split()[1], 16) == 0
        for line in Path("/proc/net/route").read_text().splitlines()[1:]
    )
    assert os.getuid() == 65532 and os.statvfs("/").f_flag & os.ST_RDONLY
    assert read_cgroup("memory.max") == str(448 << 20)
    assert read_cgroup("pids.max") == "48"
    quota, period = map(int, read_cgroup("cpu.max").split())
    assert quota == 2 * period
    expected = os.environ["BASELINE_EXTRACT_SHA"]
    got = digest(Path(EXTRACT).read_bytes())
    assert got == expected, (got, expected)
    return {
        "extract_sha256": got,
        "runtime_image": os.environ["BASELINE_IMAGE_ID"],
        "parser_sha256": digest(Path("/opt/dmz/dmz/parser.py").read_bytes()),
        "cpu_max": read_cgroup("cpu.max"),
        "pids_max": read_cgroup("pids.max"),
        "memory_max": read_cgroup("memory.max"),
        "toolchain_python": sys.version.split()[0],
        "versions": {
            package: importlib.metadata.version(package) for package in ("lxml", "trafilatura")
        },
    }


def start(command):
    return subprocess.Popen(
        ["/usr/bin/time", "-v", *command],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
        env={"LANG": "C.UTF-8", "TMPDIR": "/tmp"},
    )


def kill(proc):
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def finish(proc, payload=b"", timeout=12):
    try:
        output, stderr = proc.communicate(payload, timeout=timeout)
    except subprocess.TimeoutExpired:
        kill(proc)
        output, stderr = proc.communicate()
        return 124, output, stderr
    return proc.returncode, output, stderr


def number(stats, field, kind):
    match = re.search(rb"^\s*" + field + rb": ([0-9.]+)$", stats, re.MULTILINE)
    return kind(match[1]) if match else None


def normalize(text):
    return " ".join(text.split())


def load_excerpts():
    # Execute just the unchanged independent scoring functions from the pinned
    # research snapshot. This does not import provider/MCP dependencies.
    import ast

    source = ast.parse((ROOT / "baseline_turn.py").read_text())
    item = ast.Module(
        body=[
            node
            for node in source.body
            if isinstance(node, ast.FunctionDef) and node.name in ("terms", "excerpts")
        ],
        type_ignores=[],
    )
    ns = {"re": re}
    exec(compile(item, "baseline_turn.py", "exec"), ns)  # noqa: S102 - pinned source only
    return ns["excerpts"]


def observe(case, engine, excerpt_fn, repeat=0):
    args = [EXTRACT] if engine == "python" else [str(ROOT / "candidate.py"), engine]
    start_ns = time.perf_counter_ns()
    proc = start([PYTHON, "-I", "-B", *args, case.mime, str(case.limit)])
    rc, output, stats = finish(proc, case.data)
    elapsed = (time.perf_counter_ns() - start_ns) / 1e6
    result = json.loads(output) if rc == 0 else None
    content = result["content"] if result is not None else ""
    normalized = normalize(content)
    excerpts = excerpt_fn(normalized, case.topic)
    rss = number(stats, rb"Maximum resident set size \(kbytes\)", int)
    cpu = number(stats, rb"User time \(seconds\)", float)
    system = number(stats, rb"System time \(seconds\)", float)
    return {
        "id": case.id,
        "group": case.group,
        "split": case.split,
        "mime": case.mime,
        "engine": engine,
        "repeat": repeat,
        "input_bytes": len(case.data),
        "input_sha256": digest(case.data),
        "facts": len(case.facts),
        "facts_found": [fact for fact in case.facts if normalize(fact) in normalized],
        "quoted_facts": [
            fact for fact in case.facts if any(normalize(fact) in x for x in excerpts)
        ],
        "excerpt_sha256": digest(json.dumps(excerpts, ensure_ascii=False).encode()),
        "content_sha256": digest(content.encode()) if result is not None else None,
        "size_bytes": len(content.encode()),
        "chars": len(content),
        "code": rc,
        "expected_status": case.expected_status,
        "expected_truncated": case.truncated,
        "truncated": result["truncated"] if result is not None else None,
        "expected_match": None if case.expected_text is None else content == case.expected_text,
        "canaries": [marker for marker in ABSENT if marker in content],
        "invalid_output": len(output) > 1000000
        or len(content.encode()) > 153600
        or len(content) > case.limit,
        "raw_links": "://" in content or "www." in content.lower(),
        "candidate_no_result": b"extractor returned no result" in stats,
        "ms": round(elapsed, 3),
        "cpu_ms": round((cpu + system) * 1000, 3)
        if cpu is not None and system is not None
        else None,
        "rss_kib": rss,
    }


def fault_probe(mode):
    # Apply the real entry-point resource limits before inducing a synthetic
    # dependency failure. The common wrapper must contain unrelated children.
    import resource
    import runpy
    import types

    from lxml import etree

    module = types.ModuleType("trafilatura")

    def fail(_tree, **_kwargs):
        assert resource.getrlimit(resource.RLIMIT_CPU) == (4, 5)
        assert resource.getrlimit(resource.RLIMIT_AS) == (320 << 20, 320 << 20)
        print(f"limits applied:{os.getpid()}", file=sys.stderr, flush=True)
        if mode == "cpu":
            while True:
                pass
        if mode == "memory":
            return bytes(384 << 20)
        if mode == "cancel":
            # The Rust adapter also starts an inner process. Verify group cleanup.
            nested = subprocess.Popen(["/bin/sleep", "60"])
            print(f"nested:{nested.pid}", file=sys.stderr, flush=True)
            nested.wait()
        if mode == "wall":
            time.sleep(60)
        return etree.tostring(_tree, method="text", encoding="unicode")

    module.extract = fail
    sys.modules["trafilatura"] = module
    sys.argv[:] = [EXTRACT, HTML, "12000"]
    runpy.run_path(EXTRACT, run_name="__main__")


def run_faults():
    data = b"<article><p>Failure probe fixture.</p></article>"
    outcomes = {}
    for mode in ("cpu", "memory", "cancel", "wall"):
        bad = start([PYTHON, "-B", __file__, "--fault", mode])
        if mode == "cancel":
            bad.stdin.write(data)
            bad.stdin.close()
            bad.stdin = None
            while True:
                ready = bad.stderr.readline()
                if ready.startswith(b"nested:"):
                    nested = int(ready.split(b":", 1)[1])
                    break
                if not ready:
                    raise RuntimeError("no synthetic nested process")
        good = start([PYTHON, "-I", "-B", EXTRACT, TEXT, "12000"])
        assert finish(good, b"Independent parse.")[0] == 0
        if mode == "cancel":
            kill(bad)
            bad.communicate(timeout=3)
            # The container PID 1 can briefly keep a killed descendant as zombie.
            status = Path(f"/proc/{nested}/status")
            assert not status.exists() or "\nState:\tZ" in status.read_text()
            outcomes[mode] = {"group_killed": True, "neighbor_ok": True}
            continue
        rc, _, stats = finish(bad, data)
        assert b"limits applied:" in stats
        if mode == "cpu":
            assert b"Command terminated by signal 24" in stats and rc in (
                signal.SIGXCPU,
                128 + signal.SIGXCPU,
                -signal.SIGXCPU,
            ), (rc, stats)
        else:
            assert rc == (2 if mode == "memory" else 124), (rc, stats)
        outcomes[mode] = {"exit_status": rc, "neighbor_ok": True}
    return outcomes


async def parser_contract():
    import httpx

    from dmz.parser import app

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://fixture.test",
        trust_env=False,
    ) as client:
        headers = {"content-type": TEXT, "x-dmz-limit": "12000"}
        allowed = await client.post("/transform", content=b"a " * (5 << 19), headers=headers)
        denied = await client.post("/transform", content=b"a" * ((5 << 20) + 1), headers=headers)
        mime = await client.post(
            "/transform", content=b"a", headers={**headers, "content-type": "application/json"}
        )
        assert (
            allowed.status_code == 200
            and allowed.json()["truncated"]
            and len(allowed.json()["content"]) == 12000
        )
        assert denied.status_code == 413 and denied.json() == {"code": "TOO_LARGE"}
        assert mime.status_code == 422 and mime.json() == {"code": "FETCH_ERROR"}
        return {
            "5mib": allowed.status_code,
            "5mib+1": denied.status_code,
            "invalid_mime": mime.status_code,
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fault", choices=("cpu", "memory", "cancel", "wall"))
    parser.add_argument("--controls-only", action="store_true")
    parser.add_argument("--late-evidence-only", action="store_true")
    parser.add_argument("--faults-only", action="store_true")
    parser.add_argument("--parity", action="store_true", help="Compare both Rust renderers with Python")
    args = parser.parse_args()
    if args.fault:
        fault_probe(args.fault)
        return
    print(json.dumps({"metadata": metadata()}), flush=True)
    if args.faults_only:
        print(json.dumps({"budgets": run_faults(), "parser_contract": asyncio.run(parser_contract())}))
        return
    excerpt_fn = load_excerpts()
    engines = ("python", "trafilatura", "structured") if args.parity else ENGINES
    inputs = chain(cases(), unseen()) if args.parity else cases()
    for i, case in enumerate(inputs):
        if args.late_evidence_only and case.group != "late-evidence":
            continue
        if args.controls_only and case.group not in (
            "max35",
            "depth",
            "threshold",
            "binary",
            "exact",
        ):
            continue
        assert case.split in ("dev", "holdout")
        rotated = engines[i % len(engines) :] + engines[: i % len(engines)]
        for engine in rotated:
            row = observe(case, engine, excerpt_fn)
            if args.controls_only:
                print(json.dumps(row, ensure_ascii=False), flush=True)
            else:
                print(json.dumps(row, ensure_ascii=False))
        sys.stdout.flush()
    if args.controls_only or args.late_evidence_only:
        return
    for repeat in range(1, 21):
        anchor = next(case for case in cases() if case.id == "rust-study-example")
        for mime, label in ((HTML, "html"), (TEXT, "plain")):
            query = replace(anchor, id="study-repeat-" + label, group="study-repeat", mime=mime)
            rotated = engines[repeat % len(engines) :] + engines[: repeat % len(engines)]
            for engine in rotated:
                print(json.dumps(observe(query, engine, excerpt_fn, repeat), ensure_ascii=False))
        sys.stdout.flush()
    print(json.dumps({"budgets": run_faults(), "parser_contract": asyncio.run(parser_contract())}))


if __name__ == "__main__":
    main()
