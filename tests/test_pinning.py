import asyncio
import ipaddress
import json
import socket
import ssl

import httpcore
import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization

from dmz import gateway
from dmz.contract import Denial
from dmz.policy import PolicyStore


async def test_numeric_dial_sni_peer_identity_and_fresh_dns(monkeypatch, tmp_path):
    """The transport intercepts only the final numeric dial, delivering it to our TLS origin."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    from datetime import UTC, datetime, timedelta

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "docs.example.org")])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .issuer_name(name)
        .subject_name(name)
        .public_key(key.public_key())
        .serial_number(22)
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("docs.example.org")]), False)
        .sign(key, hashes.SHA256())
    )
    pem, private = tmp_path / "cert.pem", tmp_path / "key.pem"
    pem.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    private.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        )
    )
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(pem, private)
    sni = []
    ctx.set_servername_callback(lambda obj, name, sslctx: sni.append(name))
    seen = []

    async def serve(reader, writer):
        try:
            seen.append(await reader.readuntil(b"\r\n\r\n"))
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nContent-Length: 2\r\n\r\nok")
            await writer.drain()
        finally:
            writer.close()

    dns = [["93.184.216.34"], ["10.0.0.1"], ["93.184.216.34"]]

    async def resolve(name, port, **_):
        assert name in {"docs.example.org", "wrong.example.org"}
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, port)) for a in dns.pop(0)]

    dial = httpcore.AnyIOBackend.connect_tcp
    addresses = []
    async with await asyncio.start_server(serve, "127.0.0.1", 0, ssl=ctx) as server:

        async def local_dial(self, host, port, **kw):
            addresses.append(host)
            assert ipaddress.ip_address(host).is_global and port == 443
            kw["port"] = server.sockets[0].getsockname()[1]
            return await dial(self, host="127.0.0.1", **kw)

        monkeypatch.setattr(httpcore.AnyIOBackend, "connect_tcp", local_dial)
        monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", resolve)
        monkeypatch.setattr(gateway.certifi, "where", lambda: str(pem))
        path = tmp_path / "policy"
        path.write_text(
            json.dumps(
                {
                    "mode": "personal-approved-public",
                    "hosts": ["docs.example.org", "wrong.example.org"],
                    "deny_networks": [],
                }
            )
        )
        policies = PolicyStore(path, True)
        monkeypatch.setattr(gateway, "store", policies)

        def message(host):
            return gateway.Hop(url=f"https://{host}/", policy_version=policies.current().version)

        assert (await gateway.hop(message("docs.example.org"))).body == b"ok"
        with pytest.raises(Denial, match="DENIED_IP"):
            await gateway.hop(message("docs.example.org"))
        with pytest.raises(httpx.ConnectError):
            await gateway.hop(message("wrong.example.org"))
    assert sni == ["docs.example.org", "wrong.example.org"] and not dns
    assert addresses == ["93.184.216.34"] * 2 and len(seen) == 1
    assert b"Host: docs.example.org\r\n" in seen[0]
