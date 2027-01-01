"""Measure the shipped stdio launchers against private, disposable offline fixtures."""

import argparse
import json
import os
import select
import subprocess as sp
import sys
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path.cwd()
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
from conftest import Stack

from dmz.provision import provision

FETCH = "secure_fetch"
RESEARCH = "research"
TOOLS = {FETCH: "scripts/mcp", RESEARCH: "scripts/research-mcp"}
GUIDE = {"url": "https://docs.fixture.test/guide"}
QUICK = {"task": "transaction validation", "mode": "quick"}
DEEP = dict(QUICK, mode="deep")
clock = time.perf_counter


def ms(start):
    return round(1000 * (clock() - start), 3)


def save(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


@contextmanager
def laboratory():
    endpoint = sp.check_output(
        ["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"], text=True
    )
    if not endpoint.startswith("unix://") or os.getenv("DOCKER_HOST"):
        raise ValueError("Use a local Docker context without a DOCKER_HOST override")
    if Path(".env").exists():
        raise ValueError("Use a clean fixture checkout without Compose .env overrides")
    with TemporaryDirectory(dir="/tmp", prefix="rust00-") as tmp:
        stack = Stack(Path(tmp))
        for key in list(stack.env):
            if key.startswith(("DMZ_", "COMPOSE_")) and key not in {
                "DMZ_PORT",
                "DMZ_CONFIG_DIR",
                "DMZ_BROKER_SOCKET",
                "DMZ_LAZY",
                "COMPOSE_PROJECT_NAME",
            }:
                del stack.env[key]
        provision(Path(stack.env["DMZ_CONFIG_DIR"]))
        try:
            yield stack
        finally:
            stack.compose("down", "--volumes", "--timeout", "5")


@contextmanager
def broker(stack, tool):
    fetch = tool == FETCH
    path = (
        Path(stack.env["DMZ_BROKER_SOCKET"])
        if fetch
        else Path(stack.env["DMZ_CONFIG_DIR"]) / "research.sock"
    )
    args = ["dmz.broker", str(path)] if fetch else ["research.broker"]
    log = stack.scratch / (tool + ".log")
    with log.open("w") as stream:
        process = sp.Popen([sys.executable, "-B", "-m", *args], env=stack.env, stderr=stream)
        try:
            deadline = clock() + 30
            while not path.is_socket():
                if process.poll() is not None or clock() > deadline:
                    raise RuntimeError(log.read_text()[-500:])
                time.sleep(0.025)
            yield process
        finally:
            process.terminate()
            process.wait(50)


class Client:
    def __init__(self, stack, tool):
        self.tool = tool
        self.seq = 0
        self.started = clock()
        self.process = sp.Popen(
            [TOOLS[tool]],
            env=stack.env,
            stdin=sp.PIPE,
            stdout=sp.PIPE,
            bufsize=0,
            start_new_session=True,
        )
        self.stats = {}

    def send(self, method, params, notify=False):
        frame = {"jsonrpc": "2.0", "method": method, "params": params}
        if not notify:
            self.seq += 1
            frame["id"] = self.seq
        self.process.stdin.write(json.dumps(frame).encode() + b"\n")

    def frame(self):
        if not select.select([self.process.stdout], [], [], 105)[0]:
            raise TimeoutError(self.tool)
        response = json.loads(self.process.stdout.readline())
        if response["id"] != self.seq:
            raise RuntimeError(response)
        return response

    def read(self):
        return self.frame()["result"]

    def connect(self):
        self.send(
            "initialize",
            {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "offline", "version": "1"},
            },
        )
        assert self.read()["protocolVersion"] == "2025-11-25"
        self.stats["init_ms"] = ms(self.started)
        self.send("notifications/initialized", {}, True)
        self.send("tools/list", {})
        tools = self.read()["tools"]
        self.stats["ready_ms"] = ms(self.started)
        assert [x["name"] for x in tools] == [self.tool]
        self.schema = tools[0]

    def request(self, args):
        self.send("tools/call", {"name": self.tool, "arguments": args})

    def call(self, args, expected=None):
        self.request(args)
        result = self.read()
        data = result["structuredContent"]
        assert json.loads(result["content"][0]["text"]) == data
        assert data.get("code") == expected and result["isError"] == bool(expected), data
        if not expected:
            assert data["trust_level"] == "untrusted_external_content"
            if args in (GUIDE, QUICK, DEEP):
                assert "rolls back" in str(data)
        return data

    def close(self):
        self.process.stdin.close()
        if not select.select([self.process.stdout], [], [], 8)[0]:
            os.killpg(self.process.pid, 9)
        _, status, usage = os.wait4(self.process.pid, 0)
        self.process.returncode = os.waitstatus_to_exitcode(status)
        self.process.stdout.close()
        assert self.process.returncode == 0
        self.stats.update(
            cpu_ms=round((usage.ru_utime + usage.ru_stime) * 1000, 3), max_rss_bytes=usage.ru_maxrss
        )


@contextmanager
def client(stack, tool):
    c = Client(stack, tool)
    try:
        c.connect()
        yield c
    finally:
        c.close()


def cold(stack, out, n):
    samples = []
    with broker(stack, FETCH):
        for i in range(n):
            assert not stack.compose("ps", "-aq").stdout.strip()
            start = clock()
            with client(stack, FETCH) as fetch:
                fetch.call(GUIDE)
                first = ms(start)
            extra = clock()
            with broker(stack, RESEARCH):
                search = ms(extra)
                with client(stack, RESEARCH) as research:
                    research.call(DEEP)
                    deep = ms(extra)
            samples.append(
                {
                    "fetch_first_ms": first,
                    "broker_search_ms": search,
                    "additional_deep_ms": deep,
                    "fetch": fetch.stats,
                    "research": research.stats,
                }
            )
            save(out / "cold.json", samples)
            print(i + 1, first, deep, flush=True)
            stack.compose("down", "--volumes", "--timeout", "5")


def main():
    if not __debug__ or sys.platform != "darwin":
        raise SystemExit("Use unoptimized Python on macOS (wait4 RSS units and lsof).")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=["cold", "ready", "contracts"])
    parser.add_argument("out", type=Path)
    parser.add_argument("--starts", type=int, default=30)
    parser.add_argument("--warm", type=int, default=100)
    args = parser.parse_args()
    if min(args.starts, args.warm) < 1:
        parser.error("Use positive sample counts")
    if (args.out / (args.phase + ".json")).exists():
        parser.error("Choose a fresh output directory for this phase")
    args.out.mkdir(exist_ok=True, parents=True)
    with laboratory() as stack:
        if args.phase == "cold":
            cold(stack, args.out, args.starts)
        else:
            measure(stack, args)


def snapshot(clients):
    groups = {c.process.pid for c in clients}
    rows = sp.check_output(["ps", "-A", "-o", "pid=,pgid=,rss="], text=True)
    members = [r.split() for r in rows.splitlines() if int(r.split()[1]) in groups]
    assert len({g for _, g, _ in members}) == len(groups)
    ids = ",".join(pid for pid, _, _ in members)
    files = sp.check_output(["/usr/sbin/lsof", "-nP", "-a", "-p", ids, "-Ff"], text=True)
    return {
        "processes": len(members),
        "rss_kib": sum(int(m[2]) for m in members),
        "fds": sum(f.startswith("f") and f[1:].isdigit() for f in files.splitlines()),
    }


def cgroups(stack, operator):
    result = {}
    for service in ["worker", "gateway", "fixture", "parser", "ingress", "search"]:
        if service == "search":
            cmd = ["docker", "ps", "-q", "--filter", f"label=dmz.fixture.pid={operator.pid}"]
            container = sp.check_output(cmd, text=True).strip()
        else:
            container = stack.compose("ps", "-q", service).stdout.strip()
        cmd = [
            "docker",
            "exec",
            container,
            "sh",
            "-ec",
            "cd /sys/fs/cgroup; cat memory.peak; head -1 cpu.stat",
        ]
        peak, name, cpu = sp.check_output(cmd, text=True).split()
        assert name == "usage_usec"
        result[service] = {"peak_bytes": int(peak), "cpu_us": int(cpu)}
    return result


def concurrent(stack, tool):
    # Four resident clients. Keep the two-slot research operator below saturation.
    with ExitStack() as pool:
        clients = [pool.enter_context(client(stack, tool)) for _ in range(4)]
        samples = [snapshot(clients)]
        for i in (0, 2):
            batch = clients[i : i + 2]
            for c in batch:
                c.request(GUIDE if tool == FETCH else DEEP)
            samples.append(snapshot(clients))
            for c in batch:
                assert not c.read()["isError"]
            samples.append(snapshot(clients))
    return samples


def ready(stack, args, operator):
    data = {"launch": {}, "concurrent": {}, "warm": {}}
    for tool in TOOLS:
        rows = data["launch"][tool] = []
        for i in range(args.starts):
            with client(stack, tool) as c:
                c.stats.update(snapshot([c]))
            rows.append(c.stats)
        print(tool, len(rows), flush=True)
        data["concurrent"][tool] = concurrent(stack, tool)
        save(args.out / "ready.json", data)
    for name, tool, payload in [
        ("guide", FETCH, GUIDE),
        ("quick", RESEARCH, QUICK),
        ("deep", RESEARCH, DEEP),
    ]:
        row = data["warm"][name] = {"samples_ms": [], "before": cgroups(stack, operator)}
        audit = stack.scratch / "research.log"
        offset = len(audit.read_text().splitlines())
        with client(stack, tool) as c:
            t = clock()
            c.call(payload)
            row["first_ms"] = ms(t)
            for _ in range(args.warm):
                t = clock()
                c.call(payload)
                row["samples_ms"].append(ms(t))
            row["end"] = snapshot([c])
        row["session"] = c.stats
        if tool == RESEARCH:
            events = [json.loads(line) for line in audit.read_text().splitlines()[offset:]]
            assert len(events) == args.warm + 1 and all(e["code"] == "OK" for e in events)
            row["agent"] = {
                "cpu_us": sum(e["cpu_usec"] for e in events),
                "peak_kib": max(e["peak_kib"] for e in events),
            }
        row["after"] = cgroups(stack, operator)
        save(args.out / "ready.json", data)
        print(name, len(row["samples_ms"]), flush=True)


def measure(stack, args):
    if args.phase == "contracts":
        offline = {}
        for tool, payload, expected in [
            (FETCH, GUIDE, "POLICY_UNAVAILABLE"),
            (RESEARCH, QUICK, "BROKER_OFFLINE"),
        ]:
            with client(stack, tool) as c:
                offline[tool] = example(c, payload, expected)
    stack.compose("up", "-d", "--no-build", "--pull", "never", "--wait", "--wait-timeout", "45")
    with broker(stack, RESEARCH) as operator:
        if args.phase == "contracts":
            sp.run(["make", "smoke"], env=stack.env, check=True)
            contracts(stack, args.out, offline)
        else:
            ready(stack, args, operator)


def example(c, args, expected=None):
    data = c.call(args, expected)
    for record in [data, *data.get("sources", [])]:
        for key in ["request_id", "fetch_id", "retrieved_at"]:
            if key in record:
                record[key] = "<" + key + ">"
    return {"arguments": args, "isError": bool(expected), "structuredContent": data}


def cancel(stack, c):
    args = {"url": "https://docs.fixture.test/slow"} if c.tool == FETCH else {"task": "slow"}
    c.request(args)

    def wait_active(active):
        deadline = clock() + 8
        while clock() < deadline:
            if bool(stack.counts()["active"].get("docs.fixture.test")) == active:
                return
            time.sleep(0.1)
        raise TimeoutError("origin active state")

    wait_active(True)
    c.send("notifications/cancelled", {"requestId": c.seq, "reason": "offline check"}, True)
    wait_active(False)
    error = c.frame()["error"]
    assert error == {"code": 0, "message": "Request cancelled"}
    c.send("ping", {})
    assert c.read() == {}
    if c.tool == RESEARCH:
        log = (stack.scratch / "research.log").read_text()
    else:
        log = stack.compose("logs", "--no-log-prefix", "worker").stdout
    assert "CANCELLED" in log
    return {
        "arguments": args,
        "notification": "notifications/cancelled",
        "origin_released": True,
        "audit": "CANCELLED",
        "jsonrpc_error": error,
        "ping": {},
    }


def contracts(stack, out, offline):
    result = {}
    with client(stack, FETCH) as f, client(stack, RESEARCH) as r:
        for c, args, denied, error in [
            (f, GUIDE, {"url": "https://unlisted.fixture.test/"}, "DENIED_HOST"),
            (r, DEEP, {"task": "denied"}, "DENIED_REDIRECT"),
        ]:
            result[c.tool] = {
                "schema": c.schema,
                "stopped": offline[c.tool],
                "success": example(c, args),
                "denied": example(c, denied, error),
                "cancellation": cancel(stack, c),
            }
        result[RESEARCH]["quick"] = example(r, QUICK)
        for word in ["attack", "cross"]:
            result[RESEARCH][word] = example(r, {"task": word})
        restricted = json.loads((ROOT / "config/policy.json").read_text())
        restricted["hosts"].remove("docs.fixture.test")
        path = stack.scratch / "restricted.json"
        save(path, restricted)
        sp.run(["scripts/run", "-m", "dmz.admin", path], env=stack.env, check=True)
        result[FETCH]["revoked"] = example(f, GUIDE, "DENIED_HOST")
        result[RESEARCH]["revoked"] = example(r, QUICK, "NO_APPROVED_RESULTS")
        assert not stack.counts()["counts"].get("canary")
    save(out / "contracts.json", result)


if __name__ == "__main__":
    main()
