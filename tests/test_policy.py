import asyncio
import json
import socket
from pathlib import Path

import pytest

from dmz.contract import Denial
from dmz.policy import Policy, PolicyStore, canonical

OFFLINE = Path("config/policy.json").read_bytes()
PUBLIC = json.dumps(
    {"mode": "personal-approved-public", "hosts": ["docs.example.org"], "deny_networks": ["11.0.0.0/8"]}
).encode()


@pytest.mark.parametrize(
    "url,code",
    [
        ("http://docs.fixture.test/", "INVALID_URL"),
        ("file:///x", "INVALID_URL"),
        ("https://a:b@docs.fixture.test/", "INVALID_URL"),
        ("https://docs.fixture.test/#x", "INVALID_URL"),
        ("https://docs.fixture.test:22/", "INVALID_URL"),
        ("https://docs.fixture.test:/", "INVALID_URL"),
        ("https://docs.fixture.test\\@other/", "INVALID_URL"),
        ("https://docs.fixture.test/%xx", "INVALID_URL"),
        ("https://docs.fixture.test\r/", "INVALID_URL"),
        ("https://[::1]/", "DENIED_IP"),
        ("https://169.254.169.254/", "DENIED_IP"),
        ("https://127.0.0.1/", "DENIED_IP"),
        ("https://xn--abc.example/", "INVALID_URL"),
        ("https://пример.рф/", "INVALID_URL"),
        ("https://docs.fixture.test.extra.org/", "DENIED_HOST"),
        ("https://evilfixture.test/", "DENIED_HOST"),
        ("https://docs.fixture.test./", "INVALID_URL"),
        ("https://0x7f000001/", "INVALID_URL"),
        ("https://docs.fixture.test%2F/", "INVALID_URL"),
        ("https://[::1", "INVALID_URL"),
    ],
)
def test_denied_urls(url, code):
    with pytest.raises(Denial, match=code):
        Policy(OFFLINE, False).authorize(url)


def test_canonical():
    assert (
        str(canonical("HTTPS://DOCS.fixture.test:443/a/../b?q=x")) == "https://docs.fixture.test/b?q=x"
    )


@pytest.mark.parametrize(
    "addr",
    [
        "0.0.0.0",
        "10.2.3.4",
        "172.31.9.1",
        "192.168.1.1",
        "127.0.0.1",
        "169.254.169.254",
        "100.64.0.1",
        "224.0.0.1",
        "240.0.0.1",
        "11.1.1.1",
        "::",
        "::1",
        "fe80::1",
        "fd00::1",
        "ff02::1",
        "::ffff:8.8.8.8",
        "2002:808:808::1",
        "2001:db8::1",
        "64:ff9b::808:808",
        "2001::1",
        "2606:4700::1%en0",
    ],
)
def test_special_destinations(addr):
    with pytest.raises(Denial, match="DENIED_IP"):
        Policy(PUBLIC, True).public_address(addr)


@pytest.mark.parametrize(
    "rules,flag",
    [
        (PUBLIC, False),
        (b"{}", True),
        (OFFLINE.replace(b"offline-fixtures", b"corporate"), True),
        (OFFLINE.replace(b"docs.fixture.test", b"docs.example.org"), True),
        (PUBLIC.replace(b"docs.example.org", b"*.example.org"), True),
        (PUBLIC.replace(b'["docs.example.org"]', b"[]"), True),
    ],
)
def test_invalid_configuration(tmp_path, rules, flag):
    path = tmp_path / "config"
    path.write_bytes(rules)
    with pytest.raises(Denial, match="POLICY_UNAVAILABLE"):
        PolicyStore(path, flag).current()


async def test_rebinding_resolves_each_hop_and_rejects_whole_mixed_answer(monkeypatch):
    answers = [["93.184.216.34"], ["93.184.216.34", "192.168.8.1"]]

    async def resolve(host, port, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, port)) for a in answers.pop(0)]

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", resolve)
    policy = Policy(PUBLIC, True)
    url = policy.authorize("https://docs.example.org/guide")
    assert await policy.endpoint(url) == ("93.184.216.34", 443)
    with pytest.raises(Denial, match="DENIED_IP"):
        await policy.endpoint(url)
