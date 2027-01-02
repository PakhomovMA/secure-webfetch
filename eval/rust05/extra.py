"""Additional structural checks independent of the original 310 inputs."""

from corpus import Case


def unseen():
    samples = (
        (
            "unicode-list",
            "<h2>Проверка</h2><ul><li>Первый шаг</li><li>Срок 90 дней</li></ul>",
            "90 дней",
        ),
        (
            "ordered",
            "<h2>Deploy</h2><ol><li>Stop writes.</li><li>Wait 20 seconds.</li><li>Start readers.</li></ol>",
            "20 seconds",
        ),
        (
            "definition",
            "<h1>Meanings</h1><dl><dt>EOF</dt><dd>End of file</dd><dt>NUL</dt><dd>Zero byte</dd></dl>",
            "End of file",
        ),
        (
            "grid",
            "<table><tr><th>Kind</th><th>Count</th><th>Mode</th></tr><tr><td>Cold</td><td>17</td><td>Live</td></tr></table><p>Never retry writes.</p>",
            "Never retry writes",
        ),
        (
            "caption",
            "<table><caption>Connection pool</caption><tr><td>Max</td><td>23</td></tr></table><p>Limit per replica.</p>",
            "23",
        ),
        (
            "multiline",
            "<h2>Usage</h2><pre><code>let a = 1;\nlet b = 2;\nassert_eq!(a+b, 3);</code></pre><p>End of sample.</p>",
            "let b = 2",
        ),
        (
            "nested",
            "<section><h2>Example</h2><p>Preserve <strong>this phrase</strong> in prose.</p><blockquote>Run once.</blockquote></section>",
            "this phrase",
        ),
        (
            "adjacent",
            "<h1>Scope</h1><p>Do not retry.</p><p>Read requests only.</p><p>No cache.</p>",
            "Read requests only",
        ),
        (
            "hidden",
            "<h1>Safe</h1><div aria-hidden='true'><p>HIDDEN_CANARY</p></div><p>Document visible.</p>",
            "Document visible",
        ),
        (
            "entities",
            "<h2>Examples</h2><p>Alpha &amp; beta, 2 &lt; 3.</p><p>See details below.</p>",
            "Alpha & beta",
        ),
        (
            "paired",
            "<h1>说明</h1><p>未启用重试。</p><dl><dt>期限</dt><dd>一小时</dd></dl>",
            "一小时",
        ),
        (
            "same",
            "<h1>Policy</h1><p>Save a copy.</p><p>Verify it.</p><p>Save a copy.</p>",
            "Verify it.",
        ),
    )
    for name, body, fact in samples:
        yield Case(
            "extra-" + name,
            "structural",
            "holdout",
            ("<article>" + body + "</article>").encode(),
            (fact,),
        )
