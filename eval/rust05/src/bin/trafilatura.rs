//! Preserve the layout of the selected article on the already sanitized DOM.
use std::io::{self, Read};
use trafilatura::dom::{Document, NodeId};
use trafilatura::{Config, Options};

fn prose(value: &str) -> String {
    value.split_whitespace().collect::<Vec<_>>().join(" ")
}

fn same_characters(a: &str, b: &str) -> bool {
    let visible = |ch: &char| !ch.is_whitespace();
    a.chars().filter(visible).eq(b.chars().filter(visible))
}

fn table(doc: &Document, node: NodeId, lines: &mut Vec<String>) -> Option<()> {
    let mut rows = vec![];
    let mut caption = None;
    for child in doc.children(node) {
        match doc.tag_name(child) {
            "caption" if caption.is_none() && rows.is_empty() => {
                caption = Some(prose(&doc.text_content(child)));
            }
            "thead" | "tbody" | "tfoot" => rows.extend(doc.children(child)),
            "tr" => rows.push(child),
            _ => return None,
        }
    }
    let columns = doc.children(*rows.first()?).len();
    // Reject ragged or nested tables instead of manufacturing padded data cells.
    if !(1..=128).contains(&columns) {
        return None;
    }
    let separator = format!("{}|", "|---".repeat(columns));
    if let Some(title) = caption {
        lines.push(format!("| {title} | {}", " | ".repeat(columns - 1)));
        lines.push(separator.clone());
    }
    for row in rows {
        let cells = doc.children(row);
        if doc.tag_name(row) != "tr" || cells.len() != columns {
            return None;
        }
        let mut line = String::from("| ");
        let mut heading = false;
        for cell in cells {
            if !matches!(doc.tag_name(cell), "th" | "td") || !doc.children(cell).is_empty() {
                return None;
            }
            heading |= doc.tag_name(cell) == "th";
            let text = prose(&doc.text_content(cell));
            if text.contains('|') {
                return None;
            }
            line.push_str(&text);
            line.push_str(" | ");
        }
        lines.push(line);
        if heading {
            lines.push(separator.clone());
        }
    }
    Some(())
}

fn render(doc: &Document, node: NodeId, lines: &mut Vec<String>, depth: usize) -> Option<()> {
    if depth > 80 {
        return None;
    }
    match doc.tag_name(node) {
        "body" | "article" | "div" | "main" | "section" | "ol" | "ul" | "dl" => {
            if !doc.text(node).trim().is_empty() {
                return None;
            }
            for child in doc.children(node) {
                render(doc, child, lines, depth + 1)?;
                if !doc.tail(child).trim().is_empty() {
                    return None;
                }
            }
        }
        "table" => table(doc, node, lines)?,
        "pre" => lines.push(doc.text_content(node).trim().to_owned()),
        "h1" | "h2" | "h3" | "h4" | "h5" | "h6" | "a" | "p" | "blockquote" | "li" | "dt" | "dd" => {
            if doc.children(node).iter().any(|id| {
                !matches!(
                    doc.tag_name(*id),
                    "strong" | "em" | "b" | "i" | "a" | "code" | "span"
                )
            }) {
                return None;
            }
            let value = prose(&doc.text_content(node));
            if !value.is_empty() {
                lines.push(match doc.tag_name(node) {
                    "li" | "dt" => format!("- {value}"),
                    "dd" => format!("  {value}"),
                    _ => value,
                });
            }
        }
        "span" if doc.text_content(node).trim().is_empty() => (),
        _ => return None,
    }
    Some(())
}

fn article(html: &str, structured: bool) -> Option<String> {
    let options = Options::default()
        .with_exclude_comments(true)
        .with_images(false)
        .with_links(false)
        .with_exclude_tables(false)
        .with_fallback(true);
    let primary = trafilatura::extract(html, &options).ok()?;
    if !structured {
        return Some(primary.content_text);
    }
    let doc = Document::parse(html);
    let body = doc.body()?;
    let visible = doc.text_content(body);
    // Do not reintroduce words the extractor skipped. For short code samples the
    // library's baseline path can emit both pre and its nested code a second time.
    if !same_characters(&visible, &primary.content_text) {
        if !html.contains("<pre>") {
            return Some(primary.content_text);
        }
        let structural = options
            .with_config(Config::default().with_min_extracted_size(1))
            .with_fallback(false);
        if !trafilatura::extract(html, &structural)
            .is_ok_and(|r| same_characters(&visible, &r.content_text))
        {
            return Some(primary.content_text);
        }
    }
    let mut lines = Vec::new();
    if render(&doc, body, &mut lines, 0).is_none() || lines.is_empty() {
        return Some(primary.content_text);
    }
    Some(lines.join("\n"))
}

fn main() -> io::Result<()> {
    let mut html = String::new();
    io::stdin()
        .take(6 * 1024 * 1024 + 1)
        .read_to_string(&mut html)?;
    if html.len() > 6 * 1024 * 1024 {
        return Err(io::Error::other("serialized HTML limit"));
    }
    let structured = std::env::args().nth(1).as_deref() == Some("--structured");
    if let Some(text) = article(&html, structured) {
        print!("{text}");
    } else {
        eprintln!("extractor returned no result");
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn selection_guard_rejects_lost_reordered_or_duplicated_text() {
        assert!(same_characters("A B\nC", "ABC"));
        assert!(!same_characters("A B C", "AC"));
        assert!(!same_characters("A B C", "BAC"));
        assert!(!same_characters("A B C", "ABCC"));
    }

    #[test]
    fn unsupported_tables_keep_the_original_result() {
        let html = "<article><table><tr><td>One</td><td>Two</td></tr><tr><td>Three</td></tr></table></article>";
        assert_eq!(article(html, true), article(html, false));
    }

    #[test]
    fn nested_code_is_emitted_once_and_keeps_newlines() {
        let html = "<article><h2>Example</h2><p>Invoke after binding a key.</p><pre><code>verify(key)\nreturn False</code></pre><ol><li>Release the lock.</li></ol></article>";
        let text = article(html, true).unwrap();
        assert_eq!(
            text,
            "Example\nInvoke after binding a key.\nverify(key)\nreturn False\n- Release the lock."
        );
    }
}
