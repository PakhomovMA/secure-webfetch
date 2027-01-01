"""Operator-owned proxy stack for local Ollama and a private SearXNG instance."""

import asyncio
import fcntl
import json
import os
import re
import socket
import subprocess
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

from dmz.contract import Denial
from dmz.local import config_dir
from dmz.policy import Policy, PolicyStore
from dmz.provision import provision
from dmz.relay import Connector, Relay, run_lane

from .turn import require

ROOT = Path(__file__).resolve().parents[1]
UPSTREAM = ROOT / ".runtime/proxy-operator"
ENGINES = ("search.yahoo.com", "api.mwmbl.org", "developer.mozilla.org")


class SearchPolicy:
    """Provider addresses do not become document capabilities or vice versa."""

    def __init__(self, documents):
        self.documents = documents

    def current(self):
        current = self.documents.current()
        if current.offline:
            raise Denial("POLICY_UNAVAILABLE")
        return Policy(
            json.dumps(
                {
                    "mode": current.rules.mode,
                    "hosts": list(ENGINES),
                    "deny_networks": current.rules.deny_networks,
                }
            ).encode(),
            True,
        )


def proxy_required():
    if any(
        v for k, v in os.environ.items() if k.lower() in {"http_proxy", "https_proxy", "all_proxy"}
    ):
        return True
    state = subprocess.check_output(["/usr/sbin/scutil", "--proxy"], text=True, timeout=4)
    return bool(re.search(r"Enable\s*:\s*1\b", state))


class HomeUpstream:
    """No listening socket. Only the numeric 443 peer validated by the relay."""

    def __init__(self, store):
        self.store = store

    def connect(self, target):
        policy = self.store.current()
        if policy.offline or proxy_required() or (UPSTREAM / "policy/policy.json").exists():
            raise OSError("personal route unavailable")
        address = policy.public_address(target)
        family = socket.AF_INET6 if ":" in address else socket.AF_INET
        sock = socket.socket(family, socket.SOCK_STREAM)
        try:
            sock.settimeout(4)
            sock.connect((address, 443))
            return sock, None
        except BaseException:
            sock.close()
            raise

    def release(self, handle):
        pass


def prepare():
    """Never point a local public run at the offline installation."""
    managed = (UPSTREAM / "instance.json").is_file()
    directory = UPSTREAM if managed else ROOT / ".runtime/research-public"
    if "DMZ_CONFIG_DIR" in os.environ and config_dir().resolve() != directory.resolve():
        raise SystemExit(
            "Задан другой DMZ_CONFIG_DIR. Для локального публичного режима используйте отдельное окружение."
        )
    if managed and not (UPSTREAM / "enabled").is_file():
        raise SystemExit(
            "Прокси остановлен. Возобновите scripts/proxy up с прежними ограничениями."
        )
    os.environ["DMZ_CONFIG_DIR"] = str(directory)
    os.environ["DMZ_RESEARCH_LIVE"] = "1"
    if not managed:
        if proxy_required() or (UPSTREAM / "policy/policy.json").exists():
            raise SystemExit(
                "Настроен прокси или найдена его политика. Проверьте scripts/proxy up. Прямой выход отключён."
            )
        path = directory / "policy/policy.json"
        initial = not directory.exists()
        if not initial and not path.is_file():
            raise SystemExit(
                "Нет политики публичного профиля. Восстановите файл policy/policy.json из проверенной копии."
            )
        provision(directory)
        (directory / "anchors").mkdir(exist_ok=True)
        if initial:
            data = (ROOT / "config/research-public.json").read_bytes()
            Policy(data, True)
            draft = directory / ("policy-" + uuid4().hex)
            draft.write_bytes(data)
            draft.chmod(0o444)
            os.replace(draft, path)
    return managed


def upstream(store, managed):
    if not managed:
        return HomeUpstream(store)
    library = ROOT / "offline/bin/dmz-proxy.dylib"
    if not library.exists():
        library = ROOT / ".runtime/dmz-proxy.dylib"
    return Connector(library, json.loads((UPSTREAM / "instance.json").read_bytes())["proxy"])


async def compose_call(compose, *args, timeout=50):
    proc = await asyncio.create_subprocess_exec(
        *compose,
        *args,
        cwd=ROOT,
        env={
            k: os.environ[k]
            for k in ("PATH", "HOME", "DOCKER_CONTEXT", "DMZ_CONFIG_DIR", "DMZ_PORT")
            if k in os.environ
        },
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        async with asyncio.timeout(timeout):
            result, _ = await proc.communicate()
        require(proc.returncode == 0, "UNAVAILABLE")
        return result.decode().strip()
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()


@asynccontextmanager
async def online(managed):
    store = PolicyStore(config_dir() / "policy/policy.json", True)
    require(not store.current().offline)
    with (config_dir() / "research.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            os.environ["DMZ_PORT"] = str(sock.getsockname()[1])
        compose = [
            "docker",
            "compose",
            "--env-file",
            "/dev/null",
            "-p",
            "dmz-live-" + uuid4().hex[:12],
            "-f",
            str(ROOT / "compose.yaml"),
            "-f",
            str(ROOT / "docker/proxy.yaml"),
            "-f",
            str(ROOT / "docker/search.yaml"),
        ]
        tasks = []
        try:
            await compose_call(
                compose,
                "up",
                "-d",
                "--no-build",
                "--pull",
                "never",
                "--wait",
                "--wait-timeout",
                "40",
            )
            search = await compose_call(compose, "ps", "-q", "search")
            gateway = await compose_call(compose, "ps", "-q", "gateway")
            providers = SearchPolicy(store)
            for service, rules, interpreter, script in (
                (gateway, store, "/opt/dmz/.venv/bin/python", "/opt/dmz/dmz/uplink.py"),
                (
                    search,
                    providers,
                    "/usr/local/searxng/.venv/bin/python",
                    "/usr/local/searxng/uplink.py",
                ),
            ):
                relay = Relay(rules, upstream(rules, managed))
                argv = ["docker", "exec", "-i", service, interpreter, "-I", "-u", script]
                tasks.extend(asyncio.create_task(run_lane(relay, argv)) for _ in range(4))
            yield search
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await compose_call(compose, "down", "--volumes", "--timeout", "5")
