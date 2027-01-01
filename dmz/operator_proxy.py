"""Manage the optional proxy instance. This entry point is for the operator only."""
import argparse
import asyncio
import fcntl
import hashlib
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from .admin import apply
from .opencode_settings import ROOT, connect
from .policy import Policy, canonical
from .provision import provision
from .relay import Connector


def locked(path):
    with path.open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return False
        except BlockingIOError:
            return True


def main():
    parser = argparse.ArgumentParser()
    command = parser.add_subparsers(dest="command", required=True)
    up = command.add_parser("up")
    up.add_argument("--proxy", required=True, help="operator's HTTP CONNECT proxy, http://host:port")
    up.add_argument("--allow", action="append", required=True, help="HTTPS URL; authorizes its exact hostname")
    up.add_argument("--ca", type=Path, help="operator-supplied PEM CA chain")
    up.add_argument("--project", type=Path)
    up.add_argument("--model")
    up.add_argument("--port", type=int)
    allow = command.add_parser("allow", help="add an exact hostname to the existing proxy instance")
    allow.add_argument("url")
    command.add_parser("down")
    args = parser.parse_args()
    root = ROOT / ".runtime/proxy-operator"
    if not root.is_dir() and args.command != "up":
        if args.command == "down":
            return
        raise ValueError("set up the proxy instance with scripts/proxy up first")
    if args.command == "up":
        caller = Path(os.getenv("DMZ_CALLER_DIR", os.getcwd()))
        if args.project:
            args.project = caller / args.project
        if args.ca:
            args.ca = caller / args.ca
    provision(root)
    with (root / "operator.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        operate(args, root)


def operate(args, root):
    token = hashlib.sha256(os.fsencode(ROOT)).hexdigest()[:12]
    settings = root / "instance.json"
    previous = json.loads(settings.read_text()) if settings.is_file() else {}
    if args.command == "allow":
        if not previous:
            raise ValueError("set up the proxy instance with scripts/proxy up first")
        args.proxy, args.port = previous["proxy"], previous["port"]
        args.allow, args.project, args.model, args.ca = [args.url], None, None, None
    port = getattr(args, "port", None)
    if port is None:
        port = previous.get("port")
    if port is None:
        with socket.socket() as probe:
            try:
                probe.bind(("127.0.0.1", 18742))
            except OSError:
                probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
    if not 1 <= port <= 65535:
        raise ValueError("invalid port")
    os.environ.update(DMZ_CONFIG_DIR=str(root), DMZ_PUBLIC="1", DMZ_PORT=str(port),
                      COMPOSE_PROJECT_NAME="dmz-proxy-" + token)
    endpoint = subprocess.check_output(["docker", "context", "inspect", "--format",
                                        "{{.Endpoints.docker.Host}}"], text=True).strip()
    if not os.environ.get("DOCKER_HOST", endpoint).startswith("unix://"):
        raise ValueError("select a local Docker engine")
    compose = ["docker", "compose", "--env-file", "/dev/null", "-f", str(ROOT / "compose.yaml"),
               "-f", str(ROOT / "docker/proxy.yaml")]
    for container in subprocess.check_output([*compose, "ps", "-aq"], text=True).split():
        owner = subprocess.check_output(["docker", "inspect", "--format",
            '{{index .Config.Labels "com.docker.compose.project.working_dir"}}', container], text=True)
        if Path(owner.strip()).resolve() != ROOT:
            raise ValueError("Compose project belongs to another installation")
    enabled = root / "enabled"
    relay_lock = root / "relay.lock"
    if args.command == "down":
        enabled.unlink(missing_ok=True)
        subprocess.run([*compose, "down", "--timeout", "22"], check=True)
        for _ in range(50):
            if not locked(relay_lock):
                return
            time.sleep(.1)
        raise RuntimeError("relay is still stopping")
    if args.project and not args.project.is_dir():
        raise ValueError("project directory does not exist")
    hosts = sorted({canonical(url).host for url in args.allow})
    candidate = {"mode": "personal-approved-public", "hosts": hosts, "deny_networks": []}
    # Repeat up preserves operator-added IP denies and already approved hosts.
    live = root / "policy/policy.json"
    old = json.loads(live.read_bytes())
    if old["mode"] == candidate["mode"]:
        candidate["hosts"] = sorted(set(hosts) | set(old["hosts"]))
        candidate["deny_networks"] = old["deny_networks"]
    data = json.dumps(candidate, indent=2).encode()
    Policy(data, True)
    library = ROOT / "offline/bin/dmz-proxy.dylib"
    if not library.is_file():
        library = ROOT / ".runtime/dmz-proxy.dylib"
        subprocess.run([ROOT / "scripts/build-proxy", library], check=True)
    Connector(library, args.proxy)
    instance = {"proxy": args.proxy, "port": port}
    if previous != instance and locked(relay_lock):
        raise ValueError("stop this instance with scripts/proxy down before changing proxy or port")
    anchors = root / "anchors"
    anchors.mkdir(exist_ok=True)
    anchors.chmod(0o755)
    if args.ca:
        import ssl
        ssl.create_default_context(cafile=str(args.ca))
        with tempfile.NamedTemporaryFile(dir=anchors, delete=False) as out:
            out.write(args.ca.read_bytes())
            os.fchmod(out.fileno(), 0o444)
        os.replace(out.name, anchors / "ca.pem")
    if old["mode"] == "offline-fixtures":
        with tempfile.NamedTemporaryFile(dir=live.parent, delete=False) as out:
            out.write(data)
            os.fchmod(out.fileno(), 0o444)
        os.replace(out.name, live)
    subprocess.run([*compose, "up", "-d", "--no-build", "--pull", "never", "--wait"], check=True)
    with tempfile.NamedTemporaryFile(dir=root) as out:
        out.write(data)
        out.flush()
        asyncio.run(apply(Path(out.name)))
    settings.write_text(json.dumps(instance))
    enabled.touch()
    if not locked(relay_lock):
        with (root / "relay.log").open("ab") as log:
            proc = subprocess.Popen([sys.executable, "-B", "-m", "dmz.relay", "--proxy", args.proxy,
                                     "--enabled", str(enabled)], cwd=ROOT, stdin=subprocess.DEVNULL,
                                    stdout=log, stderr=log, start_new_session=True)
            for _ in range(50):
                if locked(relay_lock):
                    break
                if proc.poll() is not None:
                    raise RuntimeError("relay startup failed; see .runtime/proxy-operator/relay.log")
                time.sleep(.1)
            else:
                raise RuntimeError("timed out starting the relay")
    from .smoke import check_public
    asyncio.run(check_public(args.allow[0]))
    if args.project:
        connect(args.project, args.model)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, RuntimeError, TimeoutError, subprocess.SubprocessError) as error:
        raise SystemExit(f"Proxy setup: {error}") from None
