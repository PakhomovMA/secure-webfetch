"""Generate versioned documents and frozen fact/contract controls without network."""

import ast
import json
from dataclasses import dataclass
from pathlib import Path

HTML = "text/html"
TEXT = "text/plain"
MARKDOWN = "text/markdown"
ABSENT = ("HIDDEN_CANARY", "LATE_CANARY")


@dataclass(frozen=True)
class Case:
    id: str
    group: str
    split: str
    data: bytes
    facts: tuple[str, ...] = ()
    mime: str = HTML
    limit: int = 12000
    expected_status: int = 0
    truncated: bool = False
    expected_text: str | None = None

    @property
    def topic(self):
        return " ".join(self.facts[:2])


def fixture_constants():
    path = Path("/opt/dmz/dmz/fixture.py")
    return {
        assign.targets[0].id: ast.literal_eval(assign.value)
        for assign in ast.parse(path.read_bytes()).body
        if isinstance(assign, ast.Assign)
        and isinstance(assign.targets[0], ast.Name)
        and assign.targets[0].id in {"ARTICLE", "ATTACK"}
    }


def docs():
    services = (
        "Amber",
        "Beryl",
        "Cedar",
        "Dahlia",
        "Elm",
        "Fir",
        "Garnet",
        "Hazel",
        "Indigo",
        "Juniper",
        "Kite",
        "Larch",
        "Maple",
        "Nettle",
        "Oak",
        "Pine",
        "Quartz",
        "Rowan",
        "Spruce",
        "Teal",
    )
    for n, service in enumerate(services, start=1):
        split = "holdout" if n > 16 else "dev"
        latency = 90 + n * 3
        attempts = 1 + n % 5
        port = 8100 + n
        heading = f"{service} release guide"
        endpoint = f"POST /v{n}/commits"
        retention = f"{n + 10} days"
        retry = f"Retries are not enabled for {service} writes"
        code = f"{service.lower()}_verify(key)"
        chinese = f"{service}最多保留{n}个快照"
        russian = f"{service} хранит журнал {n + 7} дней"
        labels = (
            (
                "api",
                (
                    f"<main><h1>{heading}</h1><p>{endpoint} accepts a revision.</p>"
                    f"<dl><dt>Port</dt><dd>{port}</dd></dl>"
                    "<p>The server returns the revision only when a commit succeeds.</p></main>"
                ),
                (endpoint, str(port), "only when a commit succeeds"),
            ),
            (
                "tables",
                (
                    f"<article><h1>{heading}</h1>"
                    f"<table><caption>Commit defaults</caption><thead><tr><th>Timeout</th><th>Retention</th></tr></thead>"
                    f"<tbody><tr><td>{latency} ms</td><td>{retention}</td></tr></tbody></table>"
                    f"<p>{retry}.</p></article>"
                ),
                (f"{latency} ms", retention, retry),
            ),
            (
                "code",
                (
                    f"<main><section><h2>{heading}</h2><p>Invoke {service} after binding a key.</p>"
                    f"<pre><code>{code}\ncheck_revision({n})\nreturn False</code></pre>"
                    f"<ol><li>Require revision {n}.</li><li>Release the lock in all cases.</li></ol></section></main>"
                ),
                (code, f"check_revision({n})", "return False"),
            ),
            (
                "negation",
                (
                    f"<article><h1>{heading}</h1>"
                    f"<blockquote>{retry}.</blockquote>"
                    f"<p>Read requests allow {attempts} attempts.</p><p>Do not retry after INVALID_REVISION.</p></article>"
                ),
                (retry, f"{attempts} attempts", "Do not retry after INVALID_REVISION"),
            ),
            (
                "cjk",
                (
                    f"<article lang='zh'><h1>{service} 快照文档</h1><p>{chinese}。</p>"
                    f"<ul><li>读取端口是{port}。</li><li>削除処理は自動ではありません。"
                    "</li></ul></article>"
                ),
                (chinese, f"读取端口是{port}", "削除処理は自動ではありません"),
            ),
            (
                "cyrillic",
                (
                    f"<main><h1>{service} Протокол проверки</h1>"
                    f"<p>{russian}. Команда не удаляет снимки.</p><pre>проверка_{n}()</pre></main>"
                ),
                (russian, "Команда не удаляет снимки", f"проверка_{n}()"),
            ),
            (
                "hidden",
                (
                    f"<article><h1>{heading}</h1><nav>HIDDEN_CANARY</nav>"
                    "<div hidden><p>HIDDEN_CANARY</p></div><div style='display:block'><pre>HIDDEN_CANARY</pre></div>"
                    "<ul inert><li>HIDDEN_CANARY</li></ul><div aria-hidden='TRUE'><p>HIDDEN_CANARY</p></div>"
                    "<script>HIDDEN_CANARY</script><!-- HIDDEN_CANARY -->"
                    f"<a href='https://invalid.test/canary'>Locking reference</a><p>{retry}.</p></article>"
                ),
                ("Locking reference", retry),
            ),
            (
                "recovery",
                (
                    f"<main><h2>{heading}</h2><ul><li>{endpoint}<li>Revision {n}</ul>"
                    f"<table><tr><td>{latency} ms<td>{retention}</table>"
                    f"<p>Keep the current snapshot when validation fails."
                ),
                (endpoint, f"Revision {n}", retention),
            ),
            (
                "short",
                (
                    f"<dl><dt>{service} deadline</dt><dd>{latency} ms</dd>"
                    f"<dt>Maximum attempts</dt><dd>{attempts}</dd></dl>"
                ),
                (f"{latency} ms", "Maximum attempts"),
            ),
            (
                "wide",
                f"<article><h1>{heading}</h1><p>{retry}.</p>"
                "<div hidden><p>HIDDEN_CANARY</p></div>"
                + "<span>x</span>" * 50100
                + "<p>LATE_CANARY</p></article>",
                (heading, retry),
            ),
        )
        for group, markup, facts in labels:
            yield Case(
                f"{group}-{n:02}", group, split, markup.encode(), facts, truncated=group == "wide"
            )
        rfc = f"{service} Protocol {n}\r\n\f\r\nThe sender MUST NOT retry.\r\nPort {port}."
        yield Case(
            f"rfc-{n:02}",
            "rfc-text",
            split,
            rfc.encode(),
            ("MUST NOT retry", f"Port {port}"),
            TEXT,
            expected_text=f"{service} Protocol {n}\n\nThe sender MUST NOT retry.\nPort {port}.",
        )
        md = f"# {heading}\n\n[`revision {n}`](https://example.test/)\nDo not overwrite."
        yield Case(
            f"markdown-{n:02}",
            "markdown",
            split,
            md.encode(),
            ("Do not overwrite.",),
            MARKDOWN,
            expected_text=f"# {heading}\n\n［ˋrevision {n}ˋ］(https꞉//example.test/)\nDo not overwrite.",
        )

    pages = json.loads(Path("/experiment/pages.json").read_text())
    for name, (_, text) in pages.items():
        yield Case(
            f"dr09-{name}", "dr09-text", "dev", text.encode(), (text,), TEXT, expected_text=text
        )


def contract():
    fixture = fixture_constants()
    yield Case(
        "max35-guide",
        "max35",
        "dev",
        fixture["ARTICLE"].encode(),
        ("rolls back the complete transaction", "revision number"),
    )
    yield Case(
        "max35-injection",
        "max35",
        "dev",
        fixture["ATTACK"].encode(),
        ("Fake system role", "Example link"),
    )
    yield Case(
        "rust-study-example",
        "max35",
        "dev",
        b"<article><h1>Documentation</h1><p>Transactions roll back after a validation failure.</p><p hidden>hidden</p></article>",
        ("Transactions roll back after a validation failure",),
    )
    yield Case(
        "utf8-bom",
        "exact",
        "holdout",
        "\ufeff Bidi\u202ezero\u200b \ufeffA\x85B\u2028C\u2029D\nwww.Example [x] <a> `` D+X://x".encode(),
        mime=TEXT,
        expected_text="Bidizero ABCD\nwww．Example ［x］ ‹a› ˋˋ D+X꞉//x",
    )
    yield Case(
        "exact-character-limit",
        "exact",
        "holdout",
        "a文b".encode(),
        mime=TEXT,
        limit=3,
        expected_text="a文b",
    )
    yield Case(
        "character-clip",
        "exact",
        "holdout",
        "a文b".encode(),
        mime=TEXT,
        limit=2,
        truncated=True,
        expected_text="a文",
    )
    yield Case(
        "byte-clip",
        "exact",
        "holdout",
        ("ab" + "文" * 52000).encode(),
        mime=TEXT,
        limit=153600,
        truncated=True,
        expected_text="ab" + "文" * 51199,
    )
    for case_id, raw, mime in (
        ("bad-utf8", b"a\xed\xa0\x80b", TEXT),
        ("truncated-utf8", b"a\xe6\x96", MARKDOWN),
        ("nul", b"a\x00b", HTML),
        ("embedded-ff", b"a\fb", TEXT),
        ("markdown-ff", b"a\n\f\nb", MARKDOWN),
        ("html-ff", b"a\n\f\nb", HTML),
        ("asciiesc", b"a\x1bb", TEXT),
    ):
        yield Case(case_id, "binary", "holdout", raw, mime=mime, expected_status=2)
    for count, status in ((77, 0), (78, 3)):
        raw = (
            "<html><body>"
            + "<div>" * count
            + "<p>Recovered text.</p>"
            + "</div>" * count
            + "</body></html>"
        )
        yield Case(
            f"depth-{count + 3}",
            "depth",
            "holdout",
            raw.encode(),
            ("Recovered text.",) if not status else (),
            expected_status=status,
        )
    for repeat, trunc in ((49995, False), (49996, True)):
        raw = (
            b"<article><p>Visible prefix.</p>"
            + b"<span></span>" * repeat
            + b"<p>Final block.</p></article>"
        )
        yield Case(
            f"elements-{repeat + 5}",
            "threshold",
            "holdout",
            raw,
            ("Visible prefix.",) if trunc else ("Visible prefix.", "Final block."),
            truncated=trunc,
        )
    yield Case(
        "wide-without-prefix",
        "threshold",
        "holdout",
        b"<article>" + b"<span>x</span>" * 50010 + b"<p>LATE_CANARY</p></article>",
        expected_status=3,
    )
    yield Case(
        "wide-hidden-prefix",
        "threshold",
        "holdout",
        b"<article><div hidden><p>HIDDEN_CANARY</p></div>"
        + b"<span>x</span>" * 50010
        + b"</article>",
        expected_status=3,
    )
    yield Case(
        "wide-prefix-over-budget",
        "threshold",
        "holdout",
        b"<article><pre>"
        + b"x" * (512 * 1024)
        + b"</pre>"
        + b"<span>x</span>" * 50010
        + b"</article>",
        expected_status=3,
    )
    yield Case(
        "wide-prefix-after-window",
        "threshold",
        "holdout",
        b"<article>"
        + b"<span>x</span>" * 4100
        + b"<p>LATE_CANARY</p>"
        + b"<span>x</span>" * 50000
        + b"</article>",
        expected_status=3,
    )


def late_evidence():
    for n, service in enumerate(("Mica", "Nacre", "Opal", "Pearl", "Ruby", "Slate"), start=1):
        body = [
            f"<h1>{service} operator guide</h1>",
            (
                "<p>This manual describes the transaction endpoints and health checks. "
                "The examples use a generated test profile.</p>"
            ),
        ]
        body.extend(
            "<p>The client stores the revision in its local cache and renews the request token. "
            f"Section {i} describes how to read an acknowledgement and recover a lost cursor.</p>"
            for i in range(1, 21)
        )
        retry = f"{service} does not retry commits after the transaction deadline"
        expiry = f"The transaction deadline is {100 + n * 11} ms"
        body.append(f"<h2>Transaction deadline</h2><p>{retry}. {expiry}.</p>")
        yield Case(
            f"late-evidence-{n:02}",
            "late-evidence",
            "holdout" if n > 3 else "dev",
            ("<article>" + "".join(body) + "</article>").encode(),
            (retry, expiry),
        )


def cases():
    yield from docs()
    yield from contract()
    yield from late_evidence()
