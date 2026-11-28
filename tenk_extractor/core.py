"""Extract 10-K sections using source boundaries and checked fallback results."""

import re
import unicodedata
from dataclasses import dataclass
from html import unescape
from urllib.parse import unquote

from lxml import html


ITEMS = ("1", "1A", "1B", "1C", "7")
CAPTIONS = {
    "1": r"(?:description\s+of\s+)?business\b",
    "1A": r"risk\s+factors?\b",
    "1B": r"unresolved\s+staff\s+comments?\b",
    "1C": r"cyber[\s-]*security\b",
    "2": r"(?:(?:description\s+of|our)\s+)?propert(?:y|ies)\b",
    "3": r"legal\s+proceedings\b",
    "4": r"(?:mine\s+safety\s+disclosures?|submission\s+of\s+matters\s+to\s+a\s+vote)\b",
    "5": r"market\s+for\b",
    "6": r"(?:\[?reserved|selected\s+financial\s+data)\b",
    "7": r"management(?:['’]|\b)\s*s?\s+(?:discussion\s+and\s+analysis|narrative\s+analysis)\b",
    "7A": r"(?:\[?reserved\b|(?:(?:quantitative|qualitative)\s+and\s+)?(?:quantitative|qualitative)\s+disclo(?:s?ures?)\b)",
    "8": r"(?:consolidated\s+)?financial\s+statements\b",
    "9": r"changes\s+in\s+and\s+disagreements\b",
    "10": r"directors\b",
    "11": r"executive\s+compensation\b",
    "12": r"security\s+ownership\b",
    "13": r"certain\s+relationships\b",
    "14": r"(?:principal\s+accountant|exhibits)\b",
    "15": r"exhibits\b",
    "16": r"form\s+10-k\s+summary\b",
}
ORDER = {item: i for i, item in enumerate(CAPTIONS)}
ROMAN = dict(zip(("I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX"), "123456789"))
NUMBER = r"(?:[17][ \t]*(?:\.[ \t]*)?[ABC]|1[0-6]|[1-9]|VIII|VII|VI|IV|III|II|IX|I|V)"
NUMBERED = re.compile(rf"(?im)^[ \t]*(?:items?\s*[:.]?\s*|(?=1[ \t]*(?:\.[ \t]*)?[ABC][ \t]*[.:–—-]))(?P<number>{NUMBER})(?!\w)"
                      r"(?P<combined>[\s.]+(?:and|&)\s+2(?!\w))?[\s.:–—-]*")
BARE_LINK = re.compile(rf"(?i)items?\s+(?P<number>{NUMBER})[.\s]*$")
PART = re.compile(r"(?im)^[ \t]*part[ \t]+(IV|III|II|I|11|111|[1-4])\.?[ \t]*$")
CAPTION_RE = {item: re.compile(pattern, re.I) for item, pattern in CAPTIONS.items()}
MISNUMBERED_MARKET_RISK = re.compile(r"(?i)(?:qualitative\s+and\s+quantitative|quantitative\s+and\s+qualitative)\s+disclosures?\s+about\s+market\s+risk\b")
OMNIBUS = re.compile(r"following\s+(?:items|information).{0,160}?omitted.{0,100}?general\s+instruction\s+j", re.I | re.S)
OMISSION_FOOTNOTE = re.compile(r"(?im)^[ \t]*\*\s*items?\s+(?:is|are)\s+omitted\s+in\s+accordance\s+with\s+general\s+instruction\s+j\b")
MARKED_CAPTION = re.compile(r"[\s.\w’'()-]{0,140}\*\s*\Z")
OMIT_STATEMENT = re.compile(r"\b(?:omitted|not\s+applicable|none|no\s+unresolved\s+staff\s+comments|not\s+required\s+(?:to|for))\b", re.I)
INCORPORATED = re.compile(r"\bincorporated\s+(?:herein\s+)?by\s+reference\b", re.I)
CONTINUED = re.compile(r"(?i)^\s*(?:of\s+financial\s+conditions?\s+and\s+results?\s+of\s+operations?\s*)?\(\s*continued\s*\)")
BLOCKS = {"address", "blockquote", "br", "div", "h1", "h2", "h3", "h4", "h5", "hr", "li", "p", "pre", "tr"}
HIDDEN = {"head", "script", "style", "ix:header", "ix:hidden"}
HIDDEN_STYLE = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden", re.I)
PUNCTUATION = str.maketrans({"\x91": "‘", "\x92": "’", "\x93": "“", "\x94": "”"})
HTML_MARKUP = re.compile(rb"(?i)<(?:html\b|body\b|!doctype\s+html\b)")
DOC_START = re.compile(rb"(?im)^\s*<DOCUMENT[ \t]*>[ \t]*\r?$")
TEXT_START = re.compile(rb"(?im)^\s*<TEXT[ \t]*>")
DOC_END = re.compile(rb"(?im)^\s*</(?:TEXT|DOCUMENT)[ \t]*>")
SEC_FORMATTING = re.compile(r"(?i)</?(?:PAGE|TABLE|CAPTION|S|C|FN|P|BR|PRE)\b[^>]*>")
PAGE_LINE = re.compile(r"(?im)^\s*(?:table of contents|[–—-]?\d{1,4}[–—-]?|page\s*[-–]?\s*\d{1,4}|[^\n]{1,55}\|\s*\d{4}\s+form\s+10-k\s*\|\s*\d+)\s*$")


@dataclass(frozen=True)
class Source:
    payload: bytes
    kind: str
    container: str
    name: str | None = None
    form: str | None = None


@dataclass(frozen=True)
class Heading:
    item: str
    start: int
    caption_end: int
    combined: bool


def field(block, name):
    match = re.search(rb"(?im)^[ \t]*<" + name + rb">[ \t]*([^<\r\n]+)", block)
    return match.group(1).decode("ascii", errors="replace").strip() if match else None


def primary_document(raw, expected_form="10-K"):
    """Resolve the matching SEC document and detect its format from bytes."""
    starts = list(DOC_START.finditer(raw))
    name = None
    form = None
    if starts:
        matches = []
        for i, start in enumerate(starts):
            stop = starts[i + 1].start() if i + 1 < len(starts) else len(raw)
            block = raw[start.end():stop]
            text = TEXT_START.search(block)
            if text is None:
                continue
            header = block[:text.start()]
            form = field(header, b"TYPE")
            if (form or "").replace("-", "").upper() != expected_form.replace("-", "").upper():
                continue
            end = DOC_END.search(block, text.end())
            body = block[text.end():end.start() if end else len(block)].strip()
            matches.append((field(header, b"SEQUENCE"), field(header, b"FILENAME"), form, body))
        if len(matches) > 1:
            matches = [record for record in matches if record[0] == "1"]
        if len(matches) != 1:
            raise ValueError(f"Could not identify a unique {expected_form} main document")
        _, name, form, raw = matches[0]
    if raw.lstrip().startswith(b"%PDF-"):
        kind = "pdf"
    elif HTML_MARKUP.search(raw[:128000]):
        kind = "html"
    elif b"\x00" in raw[:512] and not raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        kind = "binary"
    else:
        kind = "plain_text"
    return Source(raw, kind, "sgml" if starts else "standalone", name, form)


def decode(payload):
    if payload.startswith((b"\xff\xfe", b"\xfe\xff")):
        return payload.decode("utf-16").translate(PUNCTUATION)
    try:
        text = payload.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = payload.decode("cp1252", errors="replace")
    return text.translate(PUNCTUATION)


def render(source):
    text = decode(source.payload)
    if source.kind == "plain_text":
        plain = unescape(SEC_FORMATTING.sub("\n", text)).translate(PUNCTUATION)
        return plain.replace("\r\n", "\n").replace("\r", "\n"), {}, []
    root = html.fromstring(text.encode("utf-8"), parser=html.HTMLParser(encoding="utf-8"))
    body = root.find("body")
    pieces, anchors, links = [], {}, []
    offset = 0

    def emit(value):
        nonlocal offset
        if value:
            pieces.append(value.translate(PUNCTUATION))
            offset += len(value)

    def visit(node, preformatted=False):
        tag = node.tag
        if not isinstance(tag, str) or tag in HIDDEN:
            return
        if "hidden" in node.attrib or HIDDEN_STYLE.search(node.get("style", "")):
            return
        preformatted = preformatted or tag == "pre"
        frame = "\n" if tag in BLOCKS else " " if tag in {"td", "th"} else ""
        emit(frame)
        for attr in ("id", "name"):
            if value := node.get(attr):
                anchors.setdefault(value, offset)
        if tag == "a" and node.get("href", "").startswith("#"):
            links.append((offset, unquote(node.get("href")[1:]), "".join(node.itertext())))
        if node.text:
            emit(node.text if preformatted else re.sub(r"\s+", " ", node.text))
        for child in node:
            visit(child, preformatted)
            if child.tail:
                emit(child.tail if preformatted else re.sub(r"\s+", " ", child.tail))
        emit(frame)

    visit(body if body is not None else root)
    return "".join(pieces), anchors, links


def item_number(token):
    token = re.sub(r"[^\w]", "", token.upper())
    return ROMAN.get(token, token)


def headings(text):
    seen = set()
    for match in NUMBERED.finditer(text):
        item = item_number(match.group("number"))
        pattern = MISNUMBERED_MARKET_RISK if item == "7B" else CAPTION_RE.get(item)
        if pattern and (caption := pattern.match(text, match.end(), match.end() + 190)):
            if item == "7B":
                item = "7A"
            title_rest = text[caption.end():caption.end() + 120].lstrip(" \t.")
            if item in seen and CONTINUED.match(title_rest):
                continue
            if not text.startswith(",", caption.end()):
                yield Heading(item, match.start(), caption.end(), bool(match.group("combined")))
                seen.add(item)


def linked_headings(found, anchors, links):
    mapped = {}
    for origin, target, label in links:
        destination = anchors.get(target)
        if destination is None or destination - origin < 500:
            continue
        full = next(headings(label.strip()), None)
        bare = BARE_LINK.fullmatch(label.strip())
        item = full.item if full else item_number(bare.group("number")) if bare else None
        nearby = [h for h in found if h.item == item and abs(h.start - destination) <= 240]
        if nearby:
            mapped.setdefault(item, set()).add(min(nearby, key=lambda h: abs(h.start - destination)))
    ordered = sorted((next(iter(hits)) for hits in mapped.values() if len(hits) == 1), key=lambda h: h.start)
    if len(ordered) >= 3 and all(ORDER[a.item] < ORDER[b.item] for a, b in zip(ordered, ordered[1:])):
        return {h.item: h for h in ordered}
    return {}


def toc_fragment(text):
    normalized = " ".join(text.replace("\u200b", "").split())
    if len(normalized) > 210:
        return False
    prose = re.search(r"(?i)\b(?:we|our|the company|the registrant)\s+(?:[^\W\d_]+\s+){2,}[^.!?]*[.!?](?=\s|$)", normalized)
    return not prose and not OMIT_STATEMENT.search(normalized) and bool(re.fullmatch(
        r"[ .\[\]a-zA-Z’'&()–—-]{0,165}(?:\d{1,4}(?:[-–]\d{1,4})?|[ivx]{1,5})(?:\s+part\s+[ivx]+[.]?)?", normalized, re.I))


def clean_block(text):
    return "\n".join(line for row in text.splitlines() if (line := " ".join(row.split())))


def compact(text):
    text = re.sub(r"\[([^\[\]\n]+)\]\([^\n)]{1,300}\)", r"\1", PAGE_LINE.sub("", text))
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())


def boundary_match(source, other):
    left, right = compact(source), compact(other)
    if min(len(left), len(right)) < 105:
        return left == right or (min(len(left), len(right)) > 9 and left.endswith(right))
    front = any(left[n:n + 40] in right[:n + 120] for n in (30, 60))
    back = any(left[-n - 40:-n] in right[-n - 120:] for n in (10, 35))
    return front and back


def explicit_status(text):
    body = PAGE_LINE.sub("", text)
    if len(body) < 550 and INCORPORATED.search(body) and re.search(r"\b(?:exhibit|annual\s+report)\b", body, re.I):
        return "incorporated_by_reference"
    if len(body) > 350 or not (match := OMIT_STATEMENT.search(body)):
        return "extracted"
    statement = match.group().lower()
    if statement == "omitted":
        return "omitted"
    if statement == "not applicable" or statement.startswith("not required"):
        return "not_applicable"
    return "none"


def section_record(text, start, end, method, omitted=False):
    value = clean_block(text[start.start:end])
    record = {"status": "omitted" if omitted else explicit_status(value), "text": value,
              "method": method, "offsets": [start.start, end]}
    if start.combined:
        record["covered_items"] = ["1", "2"]
    return record


def part_limits(parts, start, length):
    before = [hit.start() for hit in parts if hit.start() < start]
    after = [hit.start() for hit in parts if hit.start() > start]
    return (before[-1] if before else 0, after[0] if after else length)


def end_options(item, seed, entries, parts, length):
    boundary = part_limits(parts, seed.start, length)[1]
    later = [h.start for h in entries if seed.start < h.start < boundary and ORDER[h.item] > ORDER[item]]
    # A Part heading bounds a subsection but the end of a damaged file is ambiguous.
    return later[:3] + ([boundary] if not later and boundary < length else [])


def extract(raw, fallback=None, expected_form="10-K"):
    """Return five sections, with source offsets and explicit review states."""
    source = primary_document(raw, expected_form=expected_form)
    if source.kind not in {"html", "plain_text"}:
        return source, {item: {"status": "review", "reason": "unsupported_" + source.kind} for item in ITEMS}
    text, anchors, links = render(source)
    found = list(headings(text))
    linked = linked_headings(found, anchors, links)
    parts = list(PART.finditer(text))
    candidates = [h for i, h in enumerate(found) if h in linked.values()
                  or not toc_fragment(text[h.caption_end:found[i + 1].start if i + 1 < len(found) else len(text)])]
    by_item = {item: [h for h in candidates if h.item == item] for item in CAPTIONS}
    unique = {item: values[0] for item, values in by_item.items() if len(values) == 1}
    unique.update(linked)
    notes = [match.start() for match in OMISSION_FOOTNOTE.finditer(text)]
    marked = {h: next_h.start for h, next_h in zip(found, found[1:])
              if notes and any(0 < note - h.start < 6000 for note in notes)
              and MARKED_CAPTION.fullmatch(text[h.caption_end:next_h.start])}
    output = {}
    pending = {}
    for item in ITEMS:
        start = unique.get(item)
        options = [(h, end) for h in by_item[item] for end in end_options(item, h, candidates, parts, len(text))]
        if start is not None:
            if start in marked:
                output[item] = section_record(text, start, marked[start], "omission_footnote", omitted=True)
                continue
            part_start, part_end = part_limits(parts, start.start, len(text))
            local_next = next((h for h in candidates if start.start < h.start < part_end), None)
            if local_next and local_next.item != item:
                residual = compact(text[start.caption_end:local_next.start])
                omitted_tail = len(residual) < 20 or (item == "7" and residual.startswith("offinancialcondition") and len(residual) < 68)
                if omitted_tail and OMNIBUS.search(text[part_start:start.start]) and not OMIT_STATEMENT.search(text[start.caption_end:local_next.start]):
                    output[item] = section_record(text, start, local_next.start, "general_instruction_j", omitted=True)
                    continue
            end = next((n for seed, n in options if seed == start), None)
            following = next((h for h in candidates if h.start == end), None)
            unique_in_part = following is not None and sum(
                part_start <= h.start < part_end for h in by_item[following.item]
            ) == 1 and part_start > 0
            if end and (following is None or unique.get(following.item) == following or unique_in_part):
                prior = [h for h in unique.values() if ORDER[h.item] < ORDER[item] and part_start <= h.start < part_end]
                short = explicit_status(clean_block(text[start.start:end])) != "extracted"
                if short or all(h.start < start.start for h in prior):
                    method = "toc_anchor" if item in linked and following and following.item in linked else "number_and_caption"
                    output[item] = section_record(text, start, end, method)
                    continue
        if item in {"1A", "1B", "1C"} and not any(h.item == item for h in found) and "1" in unique and any(n in unique for n in ("2", "3", "4", "5")):
            output[item] = {"status": "absent"}
        else:
            pending[item] = options

    remaining = {item for item, options in pending.items() if options}
    if remaining and fallback and source.kind == "html":
        for method, sections in fallback(source.payload):
            for item in tuple(remaining):
                options = pending[item]
                value = sections.get(item, "")
                agreeing = [(start, end) for start, end in options if boundary_match(text[start.start:end], value)] if value else []
                if len(agreeing) == 1:
                    start, end = agreeing[0]
                    output[item] = section_record(text, start, end, method + "_source_verified")
                    remaining.remove(item)
            if not remaining:
                break
    for item in pending:
        output.setdefault(item, {"status": "review", "reason": "unverified_boundaries"})
    return source, {item: output[item] for item in ITEMS}
