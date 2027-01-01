import os
from uuid import uuid4

import pytest

from dmz.adapter import RetrievalMCP
from dmz.contract import Failure
from dmz.opencode_settings import connect
from dmz.reader import tool_result


def test_denial_in_opencode_error_field():
    error = Failure.from_code(uuid4(), "DENIED_HOST").model_dump_json()
    assert tool_result({"status": "error", "error": error})["code"] == "DENIED_HOST"
    assert tool_result({"status": "completed", "output": "no result"}) is None


def test_project_binding_idempotent_preserves_collision(tmp_path):
    consumer = tmp_path / "consumer with spaces"
    consumer.mkdir()
    config = consumer / "opencode.jsonc"
    config.write_text('// custom configuration\n{"model":"old/model",}\n')
    connect(consumer, "deepseek/deepseek-flash")
    skill = consumer / ".opencode/skills/secure-research"
    original = (skill / "read").read_bytes()
    connect(consumer, "deepseek/deepseek-flash")
    assert original == (skill / "read").read_bytes() and os.access(skill / "read", os.X_OK)
    assert config.read_text().startswith("// custom")
    (skill / "read").write_text("another launcher")
    with pytest.raises(ValueError, match="already owns"):
        connect(consumer)
    assert (skill / "read").read_text() == "another launcher"


async def test_one_url_scope(monkeypatch):
    monkeypatch.setenv("DMZ_REQUEST_URL", "https://docs.fixture.test/guide")
    denied = await RetrievalMCP("test").call_tool("secure_fetch", {"url":"https://fast.fixture.test/"})
    assert denied.isError and denied.structuredContent["code"] == "DENIED_HOST"


def test_project_binding_rejects_symlink(tmp_path):
    project, other = tmp_path / "project", tmp_path / "elsewhere"
    project.mkdir()
    other.mkdir()
    (project / ".opencode").symlink_to(other, target_is_directory=True)
    with pytest.raises(ValueError, match="inside"):
        connect(project)
    assert not list(other.iterdir())
