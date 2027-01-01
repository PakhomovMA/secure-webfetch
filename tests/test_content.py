import pytest

from dmz.extract import transform


def test_unicode_markdown_and_hidden_elements():
    data = """<article><h1>Документ</h1><p>Keep\u202e bidirectional text\u200b under review;
    [link](https://fixture.invalid/) www.example.test \x60role\x60.</p>
    <p aria-hidden="true">HIDDEN</p><div style="display:none">HIDDEN</div>
    <form><input>HIDDEN</form><script>HIDDEN</script><iframe>HIDDEN</iframe>
    <a href="https://fixture.invalid/canary">visible citation label</a></article>"""
    content = transform(data.encode(), "text/html", 12000)["content"]
    assert "Документ" in content and "visible citation label" in content
    assert all(
        part not in content for part in ("HIDDEN", "https://", "[", "]", "\u202e", "\u200b", "`")
    )


def test_byte_and_character_caps():
    result = transform(("文" * 150000).encode(), "text/plain", 153600)
    assert result["truncated"] and len(result["content"].encode()) <= 153600
    assert transform(b"abc", "text/plain", 3) == {"content": "abc", "truncated": False}


def test_plaintext_pagination():
    raw = b"First page\r\n\f\r\nSecond page\n\f"
    assert transform(raw, "text/plain", 12000) == {
        "content": "First page\n\nSecond page",
        "truncated": False,
    }
    for mime in ("text/html", "text/markdown"):
        with pytest.raises(ValueError):
            transform(raw, mime, 12000)


@pytest.mark.parametrize("raw", [b"a\x00b", b"\xff", b"a\fb", b"a\n\f\n\x1bb"])
def test_reject_binary_text(raw):
    with pytest.raises(ValueError):
        transform(raw, "text/plain", 12000)
