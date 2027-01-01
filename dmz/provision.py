"""Operator setup: create isolated local identities and an editable policy directory."""

import ipaddress
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from .local import config_dir


def provision(root):
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if root.is_symlink() or root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o077:
        raise ValueError("configuration directory must be private and owned by the operator")
    policy = root / "policy"
    policy.mkdir(mode=0o755, exist_ok=True)
    policy.chmod(0o755)
    try:
        with (policy / "policy.json").open("xb") as out:
            out.write((Path(__file__).resolve().parents[1] / "config/policy.json").read_bytes())
        (policy / "policy.json").chmod(0o444)
    except FileExistsError:
        pass
    if (root / "tls").is_dir():
        return
    now = datetime.now(UTC)

    def builder(name, key):
        return (
            x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)]))
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), False)
            .not_valid_before(now - timedelta(minutes=1))
            .not_valid_after(now + timedelta(days=365))
        )

    signer = ec.generate_private_key(ec.SECP256R1())
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Local Retrieval DMZ CA")])
    ca = (
        builder("Local Retrieval DMZ CA", signer)
        .issuer_name(ca_name)
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), True)
        .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), True)
        .sign(signer, hashes.SHA256())
    )
    with TemporaryDirectory(dir=root) as scratch:
        bundle = Path(scratch) / "bundle"
        bundle.mkdir(mode=0o700)
        (bundle / "ca.pem").write_bytes(ca.public_bytes(serialization.Encoding.PEM))
        for role, usage in (
            ("ingress", ExtendedKeyUsageOID.SERVER_AUTH),
            ("client", ExtendedKeyUsageOID.CLIENT_AUTH),
        ):
            key = ec.generate_private_key(ec.SECP256R1())
            cert = (
                builder(role, key)
                .issuer_name(ca_name)
                .add_extension(x509.ExtendedKeyUsage([usage]), True)
            )
            cert = cert.add_extension(
                x509.AuthorityKeyIdentifier.from_issuer_public_key(signer.public_key()), False
            )
            if role == "ingress":
                cert = cert.add_extension(
                    x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]),
                    False,
                )
            (bundle / f"{role}.pem").write_bytes(
                cert.sign(signer, hashes.SHA256()).public_bytes(serialization.Encoding.PEM)
            )
            keyfile = bundle / f"{role}.key"
            keyfile.write_bytes(
                key.private_bytes(
                    serialization.Encoding.PEM,
                    serialization.PrivateFormat.PKCS8,
                    serialization.NoEncryption(),
                )
            )
            # The parent is 0700. Only the individual server files are projected into nginx.
            keyfile.chmod(0o444 if role == "ingress" else 0o600)
        for certificate in bundle.glob("*.pem"):
            certificate.chmod(0o444)
        bundle.rename(root / "tls")


if __name__ == "__main__":
    provision(config_dir())
