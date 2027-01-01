"""One parser and policy format, independently enforced by worker and gateway."""

import asyncio
import hashlib
import ipaddress
import os
import re
import socket
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import httpx
from pydantic import Field, ValidationError

from .contract import Denial, Strict

FIXTURES = frozenset(f"{name}.fixture.test" for name in ("docs", "fast", "third", "fourth"))
LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
NAME = re.compile(rf"(?:{LABEL}\.)+{LABEL}", re.ASCII)
# Transition, translation, multicast, special-purpose and benchmarking prefixes.
SPECIAL = tuple(
    map(
        ipaddress.ip_network,
        (
            "0.0.0.0/8",
            "100.64.0.0/10",
            "192.0.0.0/24",
            "192.88.99.0/24",
            "64:ff9b::/96",
            "64:ff9b:1::/48",
            "2001::/23",
            "2002::/16",
            "::ffff:0:0/96",
        ),
    )
)


def hostname(value: str) -> bool:
    return bool(
        len(value) <= 253
        and NAME.fullmatch(value)
        and not any(part.startswith("xn--") for part in value.split("."))
        and re.fullmatch("[a-z][a-z0-9-]*", value.rsplit(".", 1)[1])
    )


def canonical(value: str) -> httpx.URL:
    if (
        not value
        or len(value) > 2048
        or not value.isascii()
        or any(ord(c) < 33 or ord(c) == 127 or c in "\\#" for c in value)
        or re.search(r"%(?![\da-fA-F]{2})", value)
    ):
        raise Denial("INVALID_URL")
    try:
        parsed = urlsplit(value)
        if parsed.scheme != "https" or not parsed.netloc or "@" in parsed.netloc:
            raise Denial("INVALID_URL")
        host = (parsed.hostname or "").lower()
        if parsed.netloc.lower() not in (host, host + ":443", "[" + host + "]", "[" + host + "]:443"):
            raise Denial("INVALID_URL")
        try:
            ipaddress.ip_address(host)
        except ValueError:
            pass
        else:
            raise Denial("DENIED_IP")
        if not hostname(host):
            raise Denial("INVALID_URL")
        url = httpx.URL(value).copy_with(port=None)
        if url.host != host or len(str(url)) > 2048:
            raise Denial("INVALID_URL")
        return url
    except ValueError, httpx.InvalidURL:
        raise Denial("INVALID_URL") from None


class Rules(Strict):
    mode: Literal["offline-fixtures", "personal-approved-public"]
    hosts: list[str] = Field(max_length=64)
    deny_networks: list[str] = Field(max_length=256)


class Policy:
    def __init__(self, data: bytes, public_enabled: bool):
        self.version = hashlib.sha256(data).hexdigest()
        self.rules = Rules.model_validate_json(data)
        self.hosts = frozenset(self.rules.hosts)
        self.offline = self.rules.mode == "offline-fixtures"
        self.deny = tuple(ipaddress.ip_network(cidr) for cidr in self.rules.deny_networks)
        if (
            not all(hostname(h) for h in self.hosts)
            or (self.offline and not self.hosts <= FIXTURES)
            or (
                not self.offline
                and (
                    not public_enabled or not self.hosts or any(h.endswith(".test") for h in self.hosts)
                )
            )
        ):
            raise ValueError("invalid policy")

    def authorize(self, value: str) -> httpx.URL:
        url = canonical(value)
        if url.host not in self.hosts:
            raise Denial("DENIED_HOST")
        return url

    def public_address(self, address: str) -> str:
        ip = ipaddress.ip_address(address)
        if (
            "%" in address
            or not ip.is_global
            or ip.is_multicast
            or ip.is_reserved
            or (ip.version == 6 and ip not in ipaddress.ip_network("2000::/3"))
            or any(ip in network for network in (*SPECIAL, *self.deny))
        ):
            raise Denial("DENIED_IP")
        return str(ip)

    async def endpoint(self, url: httpx.URL) -> tuple[str, int]:
        self.authorize(str(url))
        if self.offline:
            return "127.0.0.1", 9443
        records = await asyncio.get_running_loop().getaddrinfo(
            url.host, 443, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP
        )
        addresses = [self.public_address(r[4][0]) for r in records]
        if not addresses:
            raise Denial("DENIED_IP")
        return addresses[0], 443


class PolicyStore:
    def __init__(self, path: Path | None = None, public_enabled: bool | None = None):
        self.path = path or Path(os.getenv("DMZ_POLICY", "/etc/dmz/policy.json"))
        self.public_enabled = (
            os.getenv("DMZ_PUBLIC") == "1" if public_enabled is None else public_enabled
        )

    def current(self) -> Policy:
        try:
            with self.path.open("rb") as source:
                data = source.read(16385)
            if len(data) > 16384:
                raise ValueError
            return Policy(data, self.public_enabled)
        except OSError, ValueError, ValidationError:
            raise Denial("POLICY_UNAVAILABLE") from None
