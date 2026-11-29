"""Locate 10-K sections and return their text from the original filing."""

import re
import unicodedata
from dataclasses import dataclass
from html import unescape
from urllib.parse import unquote

from lxml import html


ITEMS = ("1", "1A", "1B", "1C", "7")
MARKET_RISK_CONJUNCTION = r"(?:\s+and\s+|\s*&\s*)"
CAPTIONS = {
    "1": r"(?:(?:description\s+of|the)\s+)?business\b",
    "1A": r"risk\s+factors?\b",
    "1B": r"unresolved\s+(?:SEC\s+)?staff\s+comments?\b",
    "1C": r"cyber[\s-]*security\b",
    "2": r"(?:(?:(?:description\s+of|our)\s+)?propert(?:y|ies)\b|communities(?=[. \t]*(?:\n|$)))",
    "3": r"legal\s+proceedings\b",
    "4": r"(?:mine\s+safety\s+disclosures?|submission\s+of\s+matters\s+to\s+a\s+vote)\b",
    "5": r"market\s+for\b",
    "6": r"(?:\[?reserved|selected\s+financial\s+data)\b",
    "7": r"management(?:\s*['’]\s*s|s['’]|\b(?:\s+s)?)\s+(?:discussion\s*(?:and|&)\s*analy\s*sis|narrative\s+analysis)\b",
    "7A": rf"(?:\[?reserved\b|(?:(?:quantitative|qualitative){MARKET_RISK_CONJUNCTION})?(?:quantitative|qualitative)\s+disclo(?:s?ures?)\b)",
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
NUMBER = r"(?:[17][ \t]*(?:\.[ \t]*)?[ABC]|IB|1[0-6]|[1-9]|VIII|VII|VI|IV|III|II|IX|I|V)"
PART_LABEL = r"part[ \t]+(?:IV|III|II|I|111|11|[1-4])\b[ \t]*[.:–—-]?"
NUMBERED = re.compile(
    rf"(?im)^[ \t\u200b\ufeff]*(?:{PART_LABEL}[ \t]*(?:\|[ \t]*)?)?"
    rf"(?P<heading>(?:items?\s*[:.]?\s*|(?=1[ \t]*(?:\.[ \t]*)?[ABC][ \t]*[.:–—-]))"
    rf"(?P<number>{NUMBER})(?:(?!\w)|(?<=1A)(?=risk\s+factors?\b)|"
    rf"(?<=1B)(?=unresolved\s+(?:sec\s+)?staff\s+comments?\b)|(?<=1C)(?=cyber[\s-]*security\b)|"
    rf"(?<=1)(?=business\b)|(?<=2)(?=properties\b)|(?<=3)(?=legal\s+proceedings\b)|"
    rf"(?<=4)(?=mine\s+safety\s+disclosures?\b)|(?<=7)(?=management)|"
    rf"(?<=7A)(?=quantitative\b|qualitative\b))"
    rf"(?:[\s.]+(?:and|&)\s+(?P<combined>2|7[ \t]*\.?[ \t]*A)(?!\w))?[\s.:–—\u200b\ufeff-]*)"
)
BARE_LINK = re.compile(rf"(?i)items?\s+(?P<number>{NUMBER})[.\s]*$")
PART = re.compile(rf"(?im)^[ \t]*{PART_LABEL}[ \t]*(?=$|(?:\|[ \t]*)?items?\s*[.:]?\s*{NUMBER}\b)")
TRAILING_PART = re.compile(rf"(?im)^[ \t]*{PART_LABEL}[ \t]*$\s*\Z")
CAPTION_RE = {item: re.compile(pattern, re.I) for item, pattern in CAPTIONS.items()}
MISNUMBERED_MARKET_RISK = re.compile(
    rf"(?i)(?:qualitative{MARKET_RISK_CONJUNCTION}quantitative|quantitative{MARKET_RISK_CONJUNCTION}qualitative)"
    r"\s+disclosures?\s+about\s+market\s+risk\b")
OMNIBUS = re.compile(r"following\s+(?:items|information).{0,160}?omitted.{0,100}?general\s+instructions?\s+j", re.I | re.S)
OMISSION_FOOTNOTE = re.compile(r"(?im)^[ \t]*\*\s*items?\s+(?:is|are)\s+omitted\s+in\s+accordance\s+with\s+general\s+instructions?\s+j\b")
MARKED_CAPTION = re.compile(r"[\s.\w’'()-]{0,140}\*\s*\Z")
OMIT_STATEMENT = re.compile(r"\b(?:omitted|not\s+applicable|none|no\s+unresolved\s+staff\s+comments|not\s+required\s+(?:to|for))\b", re.I)
INCORPORATED = re.compile(r"\bincorporated\s+(?:herein\s+)?by\s+reference\b", re.I)
REFERENCE_OPENING = re.compile(
    r"(?i)^(?:see\s+|reference is made to\b|incorporated (?:herein )?by reference\b|"
    r"pages?\s+\d|(?:the\s+)?(?:information|response|discussion|table|financial statements|material)\b|"
    r"(?:the\s+)?(?:registrant|company)['’]s\s+(?:\d{4}\s+)?annual report\b)"
)
REFERENCE_TARGET = re.compile(r"\b(?:exhibit|annual\s+report)\b", re.I)
STAFF_SOURCE = (r"(?:the )?(?:(?:SEC|Commission|Securities and Exchange Commission) staff|"
                r"staff of (?:the )?(?:SEC|Commission|Securities and Exchange Commission))")
STAFF_COMMENTS = (rf"(?:(?:material )?unresolved (?:SEC )?staff comments?|"
                  rf"(?:material )?unresolved (?:written )?comments? (?:that (?:were|have been) received )?from {STAFF_SOURCE})")
STAFF_NONE = re.compile(
    rf"(?i)(?:as of the filing of this form 10-k, )?"
    rf"(?:(?:there (?:are|were) (?:currently )?|we (?:have|had) |"
    rf"(?:the )?(?:company|corporation|registrant) (?:has|had) )?no {STAFF_COMMENTS}|"
    rf"we (?:do|did) not have any {STAFF_COMMENTS})"
    rf"(?: (?:exist|were outstanding)| at the time of filing this form 10-k|"
    rf" at [A-Z]+ \d{{1,2}}, \d{{4}}| required to be disclosed (?:under this item|in this annual report on form 10-k)|"
    rf" as of (?:(?:the date of )?this (?:annual report(?: on form 10-k)?|form 10-k)|[A-Z]+ \d{{1,2}}, \d{{4}})|"
    rf" that were issued 180 days or more preceding [A-Z]+ \d{{1,2}}, \d{{4}}|"
    rf" 180 days or more before the end of (?:our|its) (?:\d{{4}} )?fiscal year relating to (?:our|its) "
    rf"periodic or current reports under the Securities Exchange Act of 1934(?:, as amended)?)?"
)
STAFF_NO_RECEIPT = re.compile(
    rf"(?i)(?:(?:we|(?:the )?(?:company|corporation|registrant)) (?:have|has|had) not received |"
    rf"neither [a-z0-9 &'-]{{1,60}} nor [a-z0-9 &'-]{{1,60}} (?:have|has|had) received )"
    rf"(?:any )?(?:written )?comments? (?:regarding (?:its|their) periodic or current reports )?from {STAFF_SOURCE} "
    rf"(?:that were issued 180 days or more preceding the end of (?:its|their) \d{{4}} fiscal year and )?"
    rf"that (?:remain|are) unresolved"
)
TABLE_OF_CONTENTS_TITLE = re.compile(r"(?im)^[ \t]*table of contents[ \t]*$")
TOC_DECLARATION = re.compile(r"(?:n\s*[./]?\s*a\.?|not applicable|none|omitted)", re.I)
CONTINUED = re.compile(r"(?i)^\s*(?:of\s+financial\s+conditions?\s+and\s+results?\s+of\s+operations?\s*)?\(\s*continued\s*\)")
CAPTION_IN_SENTENCE = {
    "1A": re.compile(r"(?i)[ \t]+is not a required disclosure\b"),
    "1C": re.compile(r"(?i)\s+to\s+this\s+form\s+10[-–‑−]k\b"),
}
BLOCKS = {"address", "blockquote", "br", "div", "h1", "h2", "h3", "h4", "h5", "hr", "li", "p", "pre", "tr"}
HIDDEN = {"head", "script", "style", "ix:header", "ix:hidden"}
HIDDEN_STYLE = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden", re.I)
PUNCTUATION = str.maketrans({i: bytes([i]).decode("cp1252") for i in range(128, 160)
                             if i not in {129, 141, 143, 144, 157}})
HTML_MARKUP = re.compile(rb"(?i)<(?:html\b|body\b|!doctype\s+html\b)")
DOC_START = re.compile(rb"(?im)^\s*<DOCUMENT[ \t]*>[ \t]*\r?$")
TEXT_START = re.compile(rb"(?im)^\s*<TEXT[ \t]*>")
DOC_END = re.compile(rb"(?im)^\s*</(?:TEXT|DOCUMENT)[ \t]*>")
SEC_FORMATTING = re.compile(r"(?i)</?(?:PAGE|TABLE|CAPTION|S|C|FN|P|BR|PRE)\b[^>]*>")
PAGE_LINE = re.compile(r"(?im)^\s*(?:table of contents|[–—-]?\d{1,4}[–—-]?|page\s*[-–]?\s*\d{1,4}|[^\n]{1,55}\|\s*\d{4}\s+form\s+10-k\s*\|\s*\d+)\s*$")
NAVIGATION_LINE = re.compile(r"(?i)(?:back to (?:the )?)?table of contents\.?")
PAGE_FURNITURE = re.compile(
    r"(?i)(?:page[ \t]*[-–]?[ \t]*\d{1,4}(?: of \d{1,4})?|"
    r"(?:[\w &’'.,-]{1,60}[ \t]+)?\d{4}[ \t]+form[ \t]+10-k[ \t]*\|[ \t]*\d{1,4}|"
    r"[^|]{1,55}\|[ \t]*\d{4}[ \t]+form[ \t]+10-k[ \t]*\|[ \t]*\d{1,4})"
)
PAGE_NUMBER = re.compile(r"[–—-]?\d{1,4}[–—-]?")
RUNNING_LABEL = re.compile(r"(?:(?i:table of content\.?)|Index|INDEX|CYBERSECURITY|"
                           r"[A-Z][A-Z0-9 .,&’'-]{2,64} (?:INC|CORP|LTD|LLC|PLC|LIMITED|CORPORATION)"
                           r"\.?(?: AND SUBSIDIARIES)?)")
FORM_FAMILY = frozenset({"10K", "10K405", "10KSB", "10KSB405", "10KT", "10KT405"})
CROSS_REFERENCE_TITLE = re.compile(r"(?im)^[ \t]*(?:form[ \t]+10-k[ \t]+)?cross[- ]reference[ \t]+index[ \t]*$")
CROSS_REFERENCE_PAGE = re.compile(r"(?im)^[ \t]*pages?\s+\d+(?:\s*[-–,]\s*\d+)*[ \t]*$")


@dataclass(frozen=True)
class Source:
    payload: bytes
    kind: str
    container: str
    name: str | None = None
    form: str | None = None
    issue: str | None = None


@dataclass(frozen=True)
class Heading:
    item: str
    start: int
    caption_end: int
    covered_items: tuple[str, ...]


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
        document_forms = []
        expected = normalize_form(expected_form)
        for i, start in enumerate(starts):
            stop = starts[i + 1].start() if i + 1 < len(starts) else len(raw)
            block = raw[start.end():stop]
            text = TEXT_START.search(block)
            if text is None:
                continue
            header = block[:text.start()]
            form = field(header, b"TYPE")
            normalized_form = normalize_form(form)
            if form:
                document_forms.append(form)
            if not (normalized_form == expected or expected == "10K" and normalized_form.removesuffix("/A") in FORM_FAMILY):
                continue
            end = DOC_END.search(block, text.end())
            body = block[text.end():end.start() if end else len(block)].strip()
            amended = normalized_form.endswith("/A")
            priority = (amended, normalized_form.removesuffix("/A") != "10K")
            matches.append((priority, field(header, b"SEQUENCE"), field(header, b"FILENAME"), form, body))
        if not matches:
            form = document_forms[0] if document_forms else None
            return Source(b"", "unknown", "sgml", form=form, issue="unsupported_form" if form else "missing_main_document")
        best = min(record[0] for record in matches)
        matches = [record for record in matches if record[0] == best]
        if len(matches) > 1:
            matches = [record for record in matches if record[1] == "1"]
        if len(matches) != 1:
            return Source(b"", "unknown", "sgml", issue="ambiguous_main_document")
        _, _, name, form, raw = matches[0]
    if raw.lstrip().startswith(b"%PDF-"):
        kind = "pdf"
    elif HTML_MARKUP.search(raw[:128000]):
        kind = "html"
    elif b"\x00" in raw[:512] and not raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        kind = "binary"
    else:
        kind = "plain_text"
    return Source(raw, kind, "sgml" if starts else "standalone", name, form)


def normalize_form(value):
    return re.sub(r"[\s-]+", "", value or "").upper()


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
            label = "".join(node.itertext()).translate(PUNCTUATION)
            links.append((offset, unquote(node.get("href")[1:]), label))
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
    if token == "IB":
        return "1B"
    return ROMAN.get(token, token)


def headings(text):
    seen = set()
    for match in NUMBERED.finditer(text):
        item = item_number(match.group("number"))
        extra = match.group("combined")
        if extra and (item, item_number(extra)) not in {("1", "2"), ("7", "7A")}:
            continue
        pattern = MISNUMBERED_MARKET_RISK if item == "7B" else CAPTION_RE.get(item)
        if pattern and (caption := pattern.match(text, match.end(), match.end() + 190)):
            if item == "7B":
                item = "7A"
            suffix = CAPTION_IN_SENTENCE.get(item)
            if suffix and suffix.match(text, caption.end(), caption.end() + 120):
                continue
            title_rest = text[caption.end():caption.end() + 120].lstrip(" \t.")
            if item in seen and CONTINUED.match(title_rest):
                continue
            if not text.startswith(",", caption.end()):
                covered = (item, item_number(extra)) if extra else (item,)
                yield Heading(item, match.start("heading"), caption.end(), covered)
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


def linked_reserved_market_risk(text, found, anchors, links):
    # A "Reserved" TOC row may link to a real heading followed only by a
    # page number. Preserve the body heading so it can terminate Item 7.
    reserved = [h for h in found if h.item == "7A"
                and re.fullmatch(r"(?i)\[?reserved", text[h.caption_end - 8:h.caption_end])]
    if len(reserved) < 2:
        return None
    targets = set()
    for origin, key, label in links:
        if label.strip().strip("[].").casefold() != "reserved":
            continue
        destination = anchors.get(key)
        if destination is None or destination - origin < 1000:
            continue
        if any(h.start <= origin <= h.caption_end for h in reserved):
            targets.update(h for h in reserved if abs(h.start - destination) <= 35)
    if len(targets) == 1:
        return next(iter(targets))
    return None


def toc_fragment(text):
    text = text.replace("\u200b", "")
    normalized = " ".join(text.split())
    if len(normalized) > 210:
        return False
    if part := TRAILING_PART.search(text):
        normalized = " ".join(text[:part.start()].split())
    prose = re.search(r"(?i)\b(?:we|our|the company|the registrant)\s+(?:[^\W\d_]+\s+){2,}[^.!?]*[.!?](?=\s|$)", normalized)
    return not prose and not OMIT_STATEMENT.search(normalized) and bool(re.fullmatch(
        r"[ .\[\]a-zA-Z’'&()–—-]{0,165}(?:\d{1,4}(?:[-–]\d{1,4})?|[ivx]{1,5})(?:\s+part\s+[ivx]+[.]?)?", normalized, re.I))


def clean_block(text):
    return "\n".join(line for row in text.splitlines() if (line := " ".join(row.split())))


def remove_page_furniture(text):
    lines = text.splitlines()
    visible = [line.strip(" \u200b\u200e\u200f\ufeff") for line in lines]
    page_numbers = {i for i, line in enumerate(visible) if PAGE_NUMBER.fullmatch(line)}
    navigation = {i for i, line in enumerate(visible) if NAVIGATION_LINE.fullmatch(line)}
    if len(lines) >= 2 and len(lines) - 2 in page_numbers and RUNNING_LABEL.fullmatch(visible[-1]):
        navigation.add(len(lines) - 1)
    return "\n".join(line for i, line in enumerate(lines) if i not in navigation
                     and not PAGE_FURNITURE.fullmatch(visible[i])
                     and not (i in page_numbers and (i - 1 in navigation or i + 1 in navigation)))


def compact(text):
    text = re.sub(r"\[([^\[\]\n]+)\]\([^\n)]{1,300}\)", r"\1", PAGE_LINE.sub("", text))
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())


def staff_only_statement(lines, body):
    if (body.casefold() in {"all registrants none", "there were no matters required to be reported under this item"}
            or STAFF_NONE.fullmatch(body) or STAFF_NO_RECEIPT.fullmatch(body)):
        return True
    if re.fullmatch(rf"neither [\w &’'-]{{1,60}} nor [\w &’'-]{{1,60}} (?:has|have) {STAFF_COMMENTS} to report",
                    body, re.I):
        return True
    if len(lines) < 4 or len(lines) % 2:
        return False
    # A joint filing may give each company its own label and statement.
    for label, statement in zip(lines[::2], lines[1::2]):
        prefix = label + " "
        if not (len(label) <= 70 and statement.casefold().startswith(prefix.casefold())):
            return False
        declaration = "The company " + statement[len(prefix):].rstrip(".")
        if not (STAFF_NONE.fullmatch(declaration) or STAFF_NO_RECEIPT.fullmatch(declaration)):
            return False
    return True


def explicit_status(text):
    body = remove_page_furniture(text)
    if heading := next(headings(body), None):
        if heading.start == 0:
            body = body[heading.caption_end:]
            if heading.item == "7":
                body = re.sub(r"^\s+of\s+financial\s+conditions?\s+and\s+results?\s+of\s+operations?\b", "", body, flags=re.I)
    body_text = PAGE_LINE.sub("", body).replace("\u200b", "").replace("\u200e", "")
    body = " ".join(body_text.split()).strip(" .:-–—")
    if len(body) < 550 and REFERENCE_OPENING.search(body) and REFERENCE_TARGET.search(body):
        # A short narrative can mention an annual report. Check that the reference statement
        # does not introduce or follow a separate sentence of substantive text.
        if (reference := INCORPORATED.search(body)) and not re.search(r"[.!?]\s+", body[:reference.start()].replace("U.S.", "US")):
            closing = body[reference.end():].strip()
            if not re.search(r"[.!?]\s+", closing) and re.match(r"(?i)^(?:$|[),;(]|to\b|from\b|in\b|into\b|under\b|and\b|at\b|herein\b)", closing):
                return "incorporated_by_reference"
    if re.fullmatch(r"(?:omitted|omitted in accordance with General Instruction J(?: to Form 10-K)?)", body, re.I):
        return "omitted"
    if body.casefold() == "none":
        return "none"
    if heading and heading.item == "1B" and len(body) <= 750:
        lines = [line for row in body_text.splitlines() if (line := " ".join(row.split()).strip(" .:-–—"))]
        if staff_only_statement(lines, body):
            return "none"
    if re.fullmatch(
        r"(?i)(?:n\s*[./]?\s*a|none applicable|"
        r"not applicable(?: (?:to|for) (?:a smaller reporting company|smaller reporting companies))?|"
        r"(?:[^.!?]{0,260}\b)?not required (?:to|for) [^.!?]+|"
        r"disclosure under (?:this item|item 1b) is not required of smaller reporting companies|"
        r"this item(?: (?:1[ABC]?|7))? is not applicable(?: (?:to|for) smaller reporting companies)?|"
        r"(?:this item is )?not applicable because [^.!?]+)", body
    ):
        return "not_applicable"
    if heading and heading.item == "1A" and re.fullmatch(
        r"(?:disclosures? of risk factors? (?:is|are) not required (?:of|by) smaller reporting companies"
        r"(?:,? such as the company)?|not required|"
        r"not applicable\. see,? however,? item 7(?:\s*\([^.!?]{1,260}\))?)", body, re.I
    ):
        return "not_applicable"
    return "extracted"


def section_record(text, start, end, method, omitted=False):
    value = clean_block(text[start.start:end])
    record = {"status": "omitted" if omitted else explicit_status(value), "text": value,
              "cleaned_text": remove_page_furniture(value), "method": method, "offsets": [start.start, end]}
    if len(start.covered_items) > 1:
        record["covered_items"] = list(start.covered_items)
    return record


def part_limits(parts, start, length):
    before = [hit.start() for hit in parts if hit.start() < start]
    after = [hit.start() for hit in parts if hit.start() > start]
    return (before[-1] if before else 0, after[0] if after else length)


PART_PAGE = re.compile(
    r"(?im)^(?:(?:\d{4} annual report[ \t]*\n[ \t]*)?(?P<page>\d{1,4})[ \t]*\n"
    r"(?:[ \t]*[\w &’'.,-]{2,65}[ \t]*\n)?)[ \t\n]*table of contents[ \t\n]*\Z")


def part_headings(text):
    """Keep actual Part transitions and suppress repeated labels on numbered pages."""
    parts = list(PART.finditer(text))
    keep = []
    i = 0
    while i < len(parts):
        start = parts[i]
        label = re.sub(r"[^\w]", "", start.group().casefold())
        j = i + 1
        while j < len(parts) and re.sub(r"[^\w]", "", parts[j].group().casefold()) == label:
            j += 1
        same_part = parts[i:j]
        pages = [PART_PAGE.search(text[max(0, p.start() - 250):p.start()]) for p in same_part]
        running = set()
        for k in range(len(pages) - 2):
            trio = pages[k:k + 3]
            if all(trio) and int(trio[0]["page"]) + 2 == int(trio[1]["page"]) + 1 == int(trio[2]["page"]):
                running.update((k, k + 1, k + 2))
        keep.extend(p for k, p in enumerate(same_part) if k == 0 or k not in running)
        i = j
    return keep


def end_options(seed, entries, parts, length):
    boundary = part_limits(parts, seed.start, length)[1]
    later = [h.start for h in entries if seed.start < h.start < boundary
             and ORDER[h.item] > ORDER[seed.item] and h.item not in seed.covered_items]
    # A Part heading bounds a subsection but the end of a damaged file is ambiguous.
    return later[:3] + ([boundary] if not later and boundary < length else [])


def cross_reference_rows(text, found):
    rows = {}
    for title in CROSS_REFERENCE_TITLE.finditer(text):
        nearby = [h for h in found if title.end() < h.start < title.end() + 24000]
        if not nearby or nearby[0].item != "1" or nearby[0].start - title.end() > 550:
            continue
        if not CROSS_REFERENCE_PAGE.search(text[title.end():title.end() + 650]):
            continue
        for heading, following in zip(nearby, nearby[1:]):
            if ORDER[following.item] <= ORDER[heading.item]:
                break
            rows[heading] = following.start
    return rows


def toc_declaration_rows(text, found):
    titles = [match.end() for match in TABLE_OF_CONTENTS_TITLE.finditer(text)]
    if not titles:
        return {}
    rows = {}
    for previous, heading, following, after in zip(found, found[1:], found[2:], found[3:]):
        if heading.item not in ITEMS or after.start - previous.start > 800:
            continue
        if not (any(0 <= previous.start - title <= 2500 for title in titles)
                and ORDER[previous.item] < ORDER[heading.item] < ORDER[following.item]
                and TOC_DECLARATION.fullmatch(text[heading.caption_end:following.start].strip(" \t\r\n\u200b.:-"))
                and toc_fragment(text[previous.caption_end:heading.start])
                and toc_fragment(text[following.caption_end:after.start])):
            continue
        rows[heading] = following.start
    return rows


def extract_with_text(raw, *, expected_form="10-K", source_name=None, cik_attribution=None):
    """Analyze one primary document, retaining its single rendering for callers."""
    from .native import refine_sections

    source = primary_document(raw, expected_form=expected_form)
    if source.issue or source.kind not in {"html", "plain_text"}:
        reason = source.issue or "unsupported_" + source.kind
        return source, {item: {"status": "unextracted", "reason": reason} for item in ITEMS}, None
    text, anchors, links = render(source)
    found = list(headings(text))
    index_rows = cross_reference_rows(text, found)
    toc_statements = toc_declaration_rows(text, found)
    excluded = index_rows.keys() | toc_statements.keys()
    linked = linked_headings([h for h in found if h not in excluded], anchors, links)
    if "7A" not in linked and (reserved := linked_reserved_market_risk(text, found, anchors, links)):
        if reserved not in excluded:
            linked["7A"] = reserved
    parts = part_headings(text)
    candidates = [h for i, h in enumerate(found) if h not in excluded and (h in linked.values()
                  or not toc_fragment(text[h.caption_end:found[i + 1].start if i + 1 < len(found) else len(text)]))]
    by_item = {item: [h for h in candidates if h.item == item] for item in CAPTIONS}
    unique = {item: values[0] for item, values in by_item.items() if len(values) == 1}
    unique.update(linked)
    notes = [match.start() for match in OMISSION_FOOTNOTE.finditer(text)]
    marked = {h: next_h.start for h, next_h in zip(found, found[1:])
              if notes and any(0 < note - h.start < 6000 for note in notes)
              and MARKED_CAPTION.fullmatch(text[h.caption_end:next_h.start])}
    output = {}
    for item in ITEMS:
        start = unique.get(item)
        options = [(h, end) for h in by_item[item] for end in end_options(h, candidates, parts, len(text))]
        declarations = [(h, end) for h, end in index_rows.items() if h.item == item]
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
                if all(h.start < start.start for h in prior) or explicit_status(clean_block(text[start.start:end])) != "extracted":
                    method = "toc_anchor" if item in linked and following and following.item in linked else "number_and_caption"
                    output[item] = section_record(text, start, end, method)
                    continue
        if not options and len(declarations) == 1:
            declaration = section_record(text, *declarations[0], "cross_reference_declaration")
            if declaration["status"] in {"none", "not_applicable", "omitted"}:
                output[item] = declaration
                continue
        if not by_item[item]:
            toc_matches = [(h, end) for h, end in toc_statements.items() if h.item == item]
            if len(toc_matches) == 1:
                declaration = section_record(text, *toc_matches[0], "toc_declaration")
                if declaration["status"] in {"none", "not_applicable", "omitted"}:
                    output[item] = declaration
                    continue
        if item in {"1A", "1B", "1C"} and not any(h.item == item for h in found) and "1" in unique and any(n in unique for n in ("2", "3", "4", "5")):
            output[item] = {"status": "absent"}
        else:
            reason = "cross_reference_index" if declarations else "unverified_boundaries"
            output[item] = {"status": "unextracted", "reason": reason}

    refine_sections(text, anchors, links, output, source.kind, found=found, source=source)
    if source.kind == "html" and source_name and output["7"].get("reason") == "unverified_boundaries":
        from .registrant_sections import refine_registrant_sections
        if cik_attribution is None:
            from .metadata import filing_metadata
            cik_attribution = filing_metadata(raw, source_name)["cik_attribution"]
        refine_registrant_sections(text, anchors, links, output, found, source_name,
                                   cik_attribution=cik_attribution)
    return source, output, text


def extract(raw, *, expected_form="10-K", source_name=None):
    """Return the primary document and five source-bounded section decisions."""
    source, sections, _ = extract_with_text(raw, expected_form=expected_form, source_name=source_name)
    return source, sections
