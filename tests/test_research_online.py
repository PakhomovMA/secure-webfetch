"""Personal profile boundary tests. No real search or TCP connections."""

import json
from types import SimpleNamespace

import pytest

from dmz.contract import Denial
from dmz.policy import Policy
from research import online
from research.turn import excerpts, rank_urls


def policies():
    data = {
        "mode": "personal-approved-public",
        "hosts": ["docs.example.org"],
        "deny_networks": ["93.184.216.0/24"],
    }
    return SimpleNamespace(current=lambda: Policy(json.dumps(data).encode(), True))


def test_search_destinations_separate_from_documents():
    documents = policies()
    engines = online.SearchPolicy(documents).current()
    assert engines.authorize("https://search.yahoo.com/").host == "search.yahoo.com"
    with pytest.raises(Denial, match="DENIED_HOST"):
        engines.authorize("https://docs.example.org/")
    with pytest.raises(Denial, match="DENIED_HOST"):
        documents.current().authorize("https://search.yahoo.com/")
    with pytest.raises(Denial, match="DENIED_IP"):
        engines.public_address("93.184.216.34")


def test_home_upstream_pin(monkeypatch, tmp_path):
    monkeypatch.setattr(online, "UPSTREAM", tmp_path)
    monkeypatch.setattr(online, "proxy_required", lambda: False)
    calls = []
    fake = SimpleNamespace(connect=calls.append, settimeout=lambda _: None)
    monkeypatch.setattr(online.socket, "socket", lambda *_: fake)
    upstream = online.HomeUpstream(policies())
    upstream.connect("8.8.8.8")
    for address in ("127.0.0.1", "169.254.169.254", "::1", "93.184.216.34"):
        with pytest.raises(Denial):
            upstream.connect(address)
    monkeypatch.setattr(online, "proxy_required", lambda: True)
    with pytest.raises(OSError):
        upstream.connect("8.8.8.8")
    assert calls == [("8.8.8.8", 443)]


def test_existing_policy_preserved(monkeypatch, tmp_path):
    monkeypatch.setattr(online, "ROOT", tmp_path)
    monkeypatch.setattr(online, "UPSTREAM", tmp_path / "operator")
    monkeypatch.setattr(online, "proxy_required", lambda: False)
    monkeypatch.delenv("DMZ_CONFIG_DIR", raising=False)
    monkeypatch.delenv("DMZ_RESEARCH_LIVE", raising=False)
    monkeypatch.setenv("DMZ_RESEARCH_LIVE", "0")
    selected = tmp_path / ".runtime/research-public"
    path = selected / "policy/policy.json"
    path.parent.mkdir(parents=True)
    selected.chmod(0o700)
    path.write_text(
        '{"mode":"personal-approved-public","hosts":["docs.example.org"],"deny_networks":[]}'
    )
    expected = path.read_bytes()
    assert online.prepare() is False
    assert path.read_bytes() == expected
    path.unlink()
    with pytest.raises(SystemExit):
        online.prepare()
    assert not path.exists()


def test_no_proxy_downgrade(monkeypatch, tmp_path):
    monkeypatch.setattr(online, "UPSTREAM", tmp_path)
    monkeypatch.delenv("DMZ_CONFIG_DIR", raising=False)
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.example.org:3128")
    monkeypatch.setenv("DMZ_RESEARCH_LIVE", "0")
    with pytest.raises(SystemExit):
        online.prepare()
    (tmp_path / "instance.json").write_text("{}")
    with pytest.raises(SystemExit):
        online.prepare()


def test_document_relevance():
    candidates = [
        "https://docs.example.org/windows",
        "https://docs.example.org/ja/multi-stage",
        "https://docs.example.org/en/multi-stage",
    ]
    assert rank_urls(candidates, "multi stage")[0] == candidates[2]
    selected = excerpts(
        "heading " * 900 + "transaction rollback is atomic. ", "transaction rollback"
    )
    assert "rollback" in selected[0] and len(selected) <= 4 and max(map(len, selected)) <= 600


async def test_local_model_timeout_is_actionable(tmp_path, monkeypatch):
    from uuid import uuid4

    import httpx

    from dmz.provision import provision
    from research.contract import Task
    from research.turn import Stop, Turn

    class BusyModel:
        async def infer(self, context):
            raise httpx.ReadTimeout("private detail")

    provision(tmp_path)
    monkeypatch.setenv("DMZ_CONFIG_DIR", str(tmp_path))
    turn = Turn(Task(task="Array map"), uuid4(), None, BusyModel(), False)
    with pytest.raises(Stop, match="^TIMEOUT$"):
        await turn.model()


def test_supplement_only_from_distinct_relevant_documents():
    from uuid import uuid4

    from research.contract import Source
    from research.turn import diverse_evidence

    def source(page, text):
        url = f"https://docs.example.org/{page}"
        return Source(
            url=url,
            final_url=url,
            redirects=(),
            document_sha256="a" * 64,
            excerpt=text,
            fetch_id=uuid4(),
            truncated=True,
        )

    topic = "Docker multi stage builds"
    first = source("build", topic)
    model = (first,) * 4
    other = source("other", "Docker for macOS")
    assert diverse_evidence(model, [first, other], topic) == model
    second = source("stages", "Docker builds in stages")
    result = diverse_evidence(model, [first, other, second], topic)
    assert len(result) == 4 and result[0] == first
    assert result[1].fetch_id == second.fetch_id and result[1].selection == "topic_match"
    assert diverse_evidence((first, second), [first, other, second], topic) == (first, second)
