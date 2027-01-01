"""Fixed local parser entry point. Stdin contains bytes, stdout one bounded result."""

import json
import re
import sys
import unicodedata

HIDE = frozenset(
    (
        "script style form input button iframe object embed svg math canvas video "
        "audio img link meta head noscript template nav footer aside textarea"
    ).split()
)


class StructureLimit(ValueError):
    pass


def hidden(node):
    return (node.tag in HIDE or "hidden" in node.attrib or "inert" in node.attrib
            or node.get("aria-hidden", "").lower() == "true" or "style" in node.attrib)


def article(data):
    from lxml import etree, html
    import trafilatura

    # Reject excessive structure before an HTML recovery parser can silently clip it.
    parser = etree.HTMLPullParser(
        events=("start", "end"), no_network=True, huge_tree=False, recover=True, encoding="utf-8"
    )
    depth = count = 0
    excerpts = []
    partial = False
    for start in range(0, len(data), 8192):
        parser.feed(data[start : start + 8192])
        for event, node in parser.read_events():
            if event == "start":
                depth += 1
                count += 1
                if depth > 80:
                    raise StructureLimit("structure")
                if count > 50000:
                    partial = True
                    break
            else:
                # Save only fully closed early blocks. Hidden ancestors must still
                # suppress a block when we detach it from the full article.
                if (count <= 4096 and len(excerpts) < 96 and node.tag in {"p", "h1", "h2", "pre"}
                        and not hidden(node) and not any(
                            hidden(a) or a.tag in {"p", "h1", "h2", "pre"} for a in node.iterancestors()
                        )):
                    excerpts.append(node)
                depth -= 1
        if partial:
            break
    if partial:
        if not excerpts:
            raise StructureLimit("structure")
        pieces = [etree.tostring(n, method="html", encoding="utf-8", with_tail=False) for n in excerpts]
        if sum(map(len, pieces)) > 512 * 1024:
            raise StructureLimit("structure")
        data = b"<article>" + b"".join(pieces) + b"</article>"
    else:
        parser.close()
    del parser, excerpts
    tree = html.fromstring(
        data, parser=html.HTMLParser(no_network=True, encoding="utf-8", remove_comments=True)
    )
    root = html.Element("div")
    root.append(tree)
    for node in list(tree.iter()):
        if not isinstance(node.tag, str):
            continue
        if hidden(node):
            node.drop_tree()
        else:
            node.attrib.clear()
    return (
        trafilatura.extract(
            root,
            output_format="txt",
            include_links=False,
            include_images=False,
            include_comments=False,
            include_tables=True,
        )
        or root.text_content()
    ), partial


def transform(data, mime, limit):
    text = data.decode("utf-8-sig", errors="strict")
    if mime == "text/plain" and "\f" in text:
        # Paginated RFC text places a form feed on its own line between pages.
        # Keep the line boundary and never emit the printer control character.
        text = re.sub(r"(?<=\n)\f(?=\r?\n|\Z)", "", text)
    if any(ord(c) < 32 and c not in "\n\r\t" for c in text):
        raise ValueError("binary")
    partial = False
    if mime == "text/html":
        text, partial = article(text.encode())
    text = "".join(
        c for c in text if c in "\n\t" or unicodedata.category(c) not in {"Cf", "Cc", "Cs", "Zl", "Zp"}
    )
    # Neutralize markup delimiters and autolink schemes; clients must render text as text.
    text = text.translate(str.maketrans({"[": "［", "]": "］", "<": "‹", ">": "›", "`": "ˋ"}))
    text = re.sub(r"(?i)([a-z][a-z0-9+.\-]{0,30}):(?=//)", r"\1꞉", text)
    text = re.sub(r"(?i)\bwww\.", "www．", text)
    text = text.strip()
    clipped = text[:limit].encode()[:153600].decode("utf-8", "ignore")
    return {"content": clipped, "truncated": partial or len(clipped) < len(text)}


if __name__ == "__main__":
    import resource

    resource.setrlimit(resource.RLIMIT_CPU, (4, 5))
    if sys.platform.startswith("linux"):
        resource.setrlimit(resource.RLIMIT_AS, (320 << 20, 320 << 20))
    try:
        result = transform(sys.stdin.buffer.read((5 << 20) + 1), sys.argv[1], int(sys.argv[2]))
        print(json.dumps(result, ensure_ascii=False))
    except StructureLimit:
        sys.exit(3)
    except Exception:
        sys.exit(2)
