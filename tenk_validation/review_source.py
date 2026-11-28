"""Render source context for independent review before opening extractor outputs."""

import argparse
import html
import json
import re
import warnings

from bs4 import BeautifulSoup, NavigableString, Tag, XMLParsedAsHTMLWarning

from sample import CACHE, ROOT



def original_text(payload):
    root = BeautifulSoup(payload, "lxml", from_encoding="utf-8")
    parts = []

    def visit(node):
        if type(node) is NavigableString:
            parts.append(str(node))
        if not isinstance(node, Tag) or node.name in {"head", "script", "style", "ix:header", "ix:hidden"}:
            return
        if re.search(r"display\s*:\s*none|visibility\s*:\s*hidden", node.get("style", ""), re.I):
            return
        boundary = "\n" if node.name in {"p", "div", "tr", "li", "hr", "br", "h1", "h2", "h3", "h4", "h5", "pre"} else " " if node.name in {"td", "th"} else ""
        parts.append(boundary)
        for child in node.children:
            visit(child)
        parts.append(boundary)

    visit(root.body or root)
    return "\n".join(line for row in "".join(parts).splitlines() if (line := " ".join(row.split())))


MARKER = re.compile(
    r"(?im)^[ \t]*(?:(?:items?\s*[.:]?\s*(?:\d{1,2}(?:\s*\.?\s*[ABC](?![a-z]))?"
    r"|VIII|VII|VI|IV|III|II|IX|I|V))(?!\w)(?=[\s.,:;()\-–—])"
    r"|part[ \t]+(?:IV|III|II|I)\b|signatures?\b|management[’'\x92]s[ \t]+discussion\b"
    r"|risk[ \t]+factors\b|description[ \t]+of[ \t]+business\b|cybersecurity\s*$)"
)


def review_text(raw):
    # The sampled corpus stores a standalone main document or a single SEC document block.
    match = re.search(rb"(?is)<TEXT\s*>(.*?)(?:</TEXT\s*>|</DOCUMENT\s*>|\Z)", raw)
    payload = match.group(1) if match else raw
    if re.search(rb"(?i)<(?:html\b|body\b|!doctype\s+html\b)", payload[:128000]):
        return "html", original_text(payload)
    try:
        data = payload.decode("utf-8-sig")
    except UnicodeDecodeError:
        data = payload.decode("cp1252", errors="replace")
    data = re.sub(r"(?im)^\s*<(?:PAGE|TABLE|CAPTION|S|C|FN|P|BR)\b[^>]*>\s*$", "\n", data)
    return "plain_text", "\n".join(line for row in html.unescape(data).splitlines()
                                  if (line := " ".join(row.split())))


def load_sample(cache=CACHE):
    return json.loads((ROOT / "sample.json").read_text(encoding="utf-8"))


def main():
    warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("keys", nargs="*")
    parser.add_argument("--group", choices=("development", "validation", "confirmation"))
    args = parser.parse_args()
    for record in load_sample():
        key = record["key"]
        if args.keys and key not in args.keys or args.group and record["group"] != args.group:
            continue
        form, text = review_text((CACHE / (key + ".source")).read_bytes())
        print(f"\n{key} {form} {len(text)} {record['member']}")
        print("  FIRST ", " ".join(text[:280].split()))
        for match in MARKER.finditer(text):
            start = match.start()
            after = " ".join(text[start:start + 138].split())
            before = " ".join(text[max(0, start - 56):start].split())
            print(f"{start:7} | {before} | {after}")
        print("  LAST  ", " ".join(text[-200:].split()))


if __name__ == "__main__":
    main()
