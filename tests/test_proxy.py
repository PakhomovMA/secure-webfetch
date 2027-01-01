"""A synthetic upstream proxy supplies real TLS through the air-gapped Docker stack."""
import asyncio
import json
import socket
import ssl
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from dmz.policy import PolicyStore
from dmz.provision import provision
from dmz.relay import Connector, Relay, lane
from dmz.smoke import server
from mcp import ClientSession
from mcp.client.stdio import stdio_client


def tls_origin(root, anchors):
    now = datetime.now(UTC)
    ca = ec.generate_private_key(ec.SECP256R1())
    key = ec.generate_private_key(ec.SECP256R1())
    issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "DMZ test CA")])
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "docs.example.org")])

    def builder(subject, public):
        return (x509.CertificateBuilder().issuer_name(issuer).subject_name(subject)
                .public_key(public).serial_number(x509.random_serial_number())
                .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=1))
                .add_extension(x509.SubjectKeyIdentifier.from_public_key(public), False)
                .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca.public_key()), False))

    root_cert = (builder(issuer, ca.public_key()).add_extension(x509.BasicConstraints(True, 0), True)
                 .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), True)
                 .sign(ca, hashes.SHA256()))
    cert = (builder(name, key.public_key()).add_extension(x509.BasicConstraints(False, None), True)
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("docs.example.org")]), False)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), False)
            .sign(ca, hashes.SHA256()))
    pem = serialization.Encoding.PEM
    (anchors / "ca.pem").write_bytes(root_cert.public_bytes(pem))
    (root / "cert.pem").write_bytes(cert.public_bytes(pem))
    (root / "key.pem").write_bytes(key.private_bytes(pem, serialization.PrivateFormat.PKCS8,
                                                    serialization.NoEncryption()))
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(root / "cert.pem", root / "key.pem")
    return tls


async def test_proxy_stack(tmp_path, monkeypatch):
    root = tmp_path / "operator"
    provision(root)
    anchors = root / "anchors"
    anchors.mkdir()
    tls = tls_origin(root, anchors)
    hosts = ["docs.example.org", "wrong.example.org", "private.example.org"]
    policy = root / "policy/policy.json"
    policy.chmod(0o644)
    policy.write_text(json.dumps(dict(mode="personal-approved-public", hosts=hosts, deny_networks=[])))
    numeric = "93.184.216.34"
    # Replace only the DNS answer. The real authorization and address validator run.
    loop = asyncio.get_running_loop()
    resolve = loop.getaddrinfo
    async def dns(host, port, **kwargs):
        if host in hosts:
            address = "10.0.0.1" if host == hosts[2] else numeric
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, port))]
        return await resolve(host, port, **kwargs)
    monkeypatch.setattr(loop, "getaddrinfo", dns)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    from uuid import uuid4
    for k, v in dict(DMZ_PORT=str(port), DMZ_CONFIG_DIR=str(root),
                     COMPOSE_PROJECT_NAME="dmz-relay-test-" + uuid4().hex[:10],
                     KRB5CCNAME="MEMORY:dmz-fixture", NO_PROXY="*").items():
        monkeypatch.setenv(k, v)
    compose = ["docker", "compose", "-f", "compose.yaml", "-f", "docker/proxy.yaml"]
    heads, origins = [], []
    refuse = False

    async def proxy(reader, writer):
        try:
            head = await reader.readuntil(b"\r\n\r\n")
            heads.append(head.splitlines()[0])
            if refuse:
                writer.write(b"HTTP/1.1 407 Proxy Authentication Required\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                return
            writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
            await writer.drain()
            await writer.start_tls(tls, ssl_handshake_timeout=4)
            origins.append(await reader.readuntil(b"\r\n\r\n"))
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nContent-Length: 6\r\n\r\nsample")
        except (OSError, EOFError, TimeoutError):
            pass
        finally:
            writer.close()

    lib = tmp_path / "proxy.dylib"
    bundle = Path("offline/bin/dmz-proxy.dylib")
    if bundle.is_file():
        lib = bundle.resolve()
    else:
        subprocess.run(["scripts/build-proxy", lib], check=True)
    async with await asyncio.start_server(proxy, "127.0.0.1", 0) as upstream:
        relay = Relay(PolicyStore(policy, True), Connector(lib, f"http://127.0.0.1:{upstream.sockets[0].getsockname()[1]}"))
        subprocess.run([*compose, "up", "-d", "--no-build", "--pull", "never", "--wait"], check=True)
        lanes = [asyncio.create_task(lane(relay, compose)) for _ in range(4)]
        try:
            async with stdio_client(server()) as streams, ClientSession(*streams) as client:
                await client.initialize()
                async def fetch(host, path="page"):
                    result = await client.call_tool("secure_fetch", {"url": f"https://{host}/{path}"})
                    return result.structuredContent
                for attempt in range(5):
                    good = await fetch(hosts[0])
                    if good["status"] == "ok":
                        break
                    await asyncio.sleep(.4)
                assert good.get("content") == "sample", good
                assert (await fetch("unlisted.example.org"))["code"] == "DENIED_HOST"
                assert (await fetch(hosts[2]))["code"] == "DENIED_IP"
                assert len(heads) == 1
                assert (await fetch(hosts[1]))["status"] == "error"
                burst = await asyncio.gather(*(fetch(hosts[0], f"page-{n}") for n in range(6)))
                assert all(item.get("content") == "sample" for item in burst)
                direct = await asyncio.create_subprocess_exec(*compose, "exec", "-T", "gateway", "python", "-c",
                    "import socket; s=socket.create_connection(('127.0.0.1',18443),2); "
                    "s.sendall(b'CONNECT unlisted.example.org:443 HTTP/1.1\\r\\n\\r\\n'); "
                    "assert s.recv(128).startswith(b'HTTP/1.1 403')")
                assert await direct.wait() == 0
                refuse = True
                assert (await fetch(hosts[0]))["status"] == "error"
                assert heads == [f"CONNECT {numeric}:443 HTTP/1.1".encode()] * 9
                assert len(origins) == 7 and b"Host: docs.example.org" in origins[0]
            for role in ("worker", "gateway", "parser"):
                subprocess.run([*compose, "exec", "-T", role, "python", "-c",
                                "import errno,socket; "
                                "s=socket.socket(); s.settimeout(1); assert s.connect_ex(('93.184.216.34',443)) == errno.ENETUNREACH"], check=True)
        finally:
            for task in lanes:
                task.cancel()
            await asyncio.gather(*lanes, return_exceptions=True)
            subprocess.run([*compose, "down", "--volumes", "--timeout", "3"], check=True)
