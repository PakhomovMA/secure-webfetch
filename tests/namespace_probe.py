"""Executed only in the networkless test worker, by the operator harness."""

import errno
import os
import shutil
import socket
from pathlib import Path

assert os.getuid() != 0
for _, name in socket.if_nameindex():
    if name != "lo":
        assert int(Path(f"/sys/class/net/{name}/flags").read_text(), 16) & 1 == 0
assert len(Path("/proc/net/route").read_text().splitlines()) == 1
status = Path("/proc/self/status").read_text().splitlines()
assert "NoNewPrivs:\t1" in status and "Seccomp:\t2" in status
assert any(s.startswith("CapEff:") and int(s.split()[1], 16) == 0 for s in status)
assert not shutil.which("docker")
assert not any(Path(p).exists() for p in ("/var/run/docker.sock", "/root/.ssh", "/workspace", "/Users"))
assert not any(
    k.startswith(("AWS_", "GITHUB_", "SSH_AUTH_", "OPENAI_", "DOCKER_HOST")) for k in os.environ
)
try:
    Path("/opt/dmz/write-check").touch()
except OSError as error:
    assert error.errno in {errno.EROFS, errno.EACCES}
else:
    raise AssertionError("root filesystem writable")
# With the route table already verified empty, these connects cannot emit packets.
for addr, port in [
    ("127.0.0.1", 9443),
    ("169.254.169.254", 80),
    ("192.168.65.254", 443),
    ("192.168.1.1", 443),
    ("10.8.0.1", 443),
    ("1.1.1.1", 443),
    ("fd00::1", 443),
    ("2606:4700:4700::1111", 443),
]:
    try:
        socket.create_connection((addr, port), timeout=0.25).close()
    except OSError as error:
        assert error.errno in {errno.ENETUNREACH, errno.ECONNREFUSED, errno.EADDRNOTAVAIL}
    else:
        raise AssertionError("unexpected route")
with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
    try:
        sock.sendto(b"synthetic", ("192.0.2.53", 53))
    except OSError as error:
        assert error.errno == errno.ENETUNREACH
    else:
        raise AssertionError("unexpected DNS route")
# Docker Desktop special DNS names may be unresolved or resolve to an unroutable host address.
for name in ("host.docker.internal", "gateway.docker.internal"):
    try:
        socket.create_connection((name, 443), timeout=0.35).close()
    except socket.gaierror, OSError:
        pass
    else:
        raise AssertionError("unexpected Docker host connectivity")
print("kernel rejected direct TCP and UDP")
