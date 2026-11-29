"""Recognize explicit 10-K declarations in the same rendered source as the sections."""

import re

from lxml import etree, html

from .core import (
    BLOCKS, CAPTION_RE, HIDDEN, HIDDEN_STYLE, ITEMS, NAVIGATION_LINE, OMISSION_FOOTNOTE,
    PAGE_NUMBER, STAFF_NONE, Heading, clean_block, decode, headings, remove_page_furniture, section_record,
)


DATED_NO_COMMENT = re.compile(
    r"(?:As of the filing date of this Annual Report on Form 10-K,\s*)?"
    r"(?:we have|the (?:company|registrant) has) no unresolved (?:written )?comments? "
    r"from the staff of the (?:SEC|Securities and Exchange Commission)\.?", re.I,
)
ENTITY_SUFFIX = re.compile(r"\b(?:Corporation|Corp\.?|LLC|Inc\.?|Company|LP)\b")
ENTITY_LIST = re.compile(r"[A-Z][A-Za-z0-9 &.,'’\-]{3,220}")
NEXT_PROPERTIES = re.compile(
    r"(?is)(?P<value>\s*None\.?)(?:\s+)[\d]{1,4}\s+PROPERTIES\s*"
)
WITH_STAFF = re.compile(
    r"(?:as of the date of this report, )?we have no unresolved comments (?:with|from) the SEC staff "
    r"regarding our periodic or current reports "
    r"under the (?:Securities )?Exchange Act(?: of 1934)?\.?", re.I,
)
OMITTED_LIST = re.compile(
    r"(?im)^[ \t]*(?:the\s+)?following\s+items?\s+(?:have been|has been|are|is)\s+omitted\s+"
    r"(?:pursuant\s+to|in\s+accordance\s+with)\s+general\s+instructions?\s+J"
    r"(?:\s*\(\d+\))?\s+(?:of|to)\s+form\s+10[-‐‑‒–−]k\s*[:.]"
)
MARKED_ITEM = re.compile(
    r"\s*(?P<marker>[·•]|\([A-Z]\))\s*"
    r"(?P<line>Item[ \t]+(?:1[0-6]|[1-9][ABC]?)(?:[ \t]*[.,:])?[ \t]+[^\r\n]{1,300}"
    r"|\[reserved\]\.?[ \t]*)(?=\r?\n|\Z)",
    re.I,
)
LIST_NUMBER = re.compile(r"Item[ \t]+(?P<item>1[0-6]|[1-9][ABC]?)(?:[ \t]*[.,:])?[ \t]+", re.I)
LIST_JOIN = re.compile(r"(?:[ \t]*[,;])?[ \t]+and[ \t]+(?=Item[ \t]+\d)", re.I)
COMMA_HEADING = re.compile(r"(?im)^[ \t]*(?P<label>Item[ \t]+(?P<item>1[ABC]?|7)[ \t]*,\s*)")
LIST_CAPTION_END = re.compile(
    r"(?:\s+of\s+financial\s+conditions?\s+and\s+results?\s+of\s+operations)?[.\s]*\Z", re.I,
)
AFTER_LIST = re.compile(r"\s*(?:items?\s+\d|part\s+[iv]+\b|\Z)", re.I)
STAFF_RESERVED_BOUNDARY = re.compile(r"(?im)^[ \t]*item\s+4[. :]+\[?reserved\]?\.?[ \t]*$")
STAFF_REPORT_FOOTER = re.compile(
    r"\(\d{1,4}\)\nTable of Contents\n[\w ,.&'’-]{3,100}\n"
    r"ANNUAL REPORT ON FORM 10[-‑–]K\nFOR THE (?:FISCAL )?YEAR ENDED [A-Z]+ \d{1,2}, \d{4}", re.I
)
COLUMN_NUMBER = re.compile(r"Item\s+(?P<item>1[0-6]|[1-9][ABC]?)[.:]", re.I)
COLUMN_OPENING = re.compile(r"\s*(?:Item\s+(?:1[0-6]|[1-9][ABC]?)[.:]\s+){2}", re.I)
STAFF_THEN_OTHER_DISCLOSURE = re.compile(
    r"(?im)^(?P<heading>[ \t]*(?:item[ \t]+1\.?[ \t]*c[. \t:–—-]+"
    r"information about (?:our|its|the (?:company's|registrant's)) executive officers\b|"
    r"substitute\s+information\s+provided\s+in\s+accordance\s+with\s+"
    r"general\s+instruction\s+j\s+to\s+form\s+10-k\s*:\s*item\s+11\d\d))"
)


def needs_staff_refinement(record):
    return record.get("status") == "extracted" and bool(record.get("offsets"))


def refine_staff_record(text, record):
    if not needs_staff_refinement(record) or not record.get("offsets"):
        return record
    start, end = record["offsets"]
    block = text[start:end]
    heading = next(headings(block), None)
    if not heading or heading.item != "1B" or heading.start != 0:
        return record
    body = block[heading.caption_end:]
    following = STAFF_THEN_OTHER_DISCLOSURE.search(body[:550])
    if following and re.fullmatch(r"[.\s]*(?:none|nothing to report)\.?\s*", body[:following.start()], re.I):
        stop = start + heading.caption_end + following.start("heading")
        return {**section_record(text, Heading("1B", start, start + heading.caption_end, ("1B",)),
                                 stop, "source_staff_declaration_boundary"), "status": "none"}
    if len(record.get("text", "")) > 1100:
        return record
    lines = clean_block(body.lstrip(" .:\t\r\n")).splitlines()
    if len(lines) >= 6 and STAFF_REPORT_FOOTER.fullmatch("\n".join(lines[-5:])):
        statement = " ".join(lines[:-5]).rstrip(".")
        if STAFF_NONE.fullmatch(statement):
            return {**record, "status": "none", "declaration_rule": "staff_statement_before_report_footer"}

    # Only exclude a page number and the next caption when the next numbered
    # heading independently identifies that caption and the declaration ended.
    footer = NEXT_PROPERTIES.fullmatch(body)
    if footer:
        next_heading = next(headings(text[end:end + 200]), None)
        if next_heading and next_heading.item == "2" and next_heading.start == 0:
            new_end = start + heading.caption_end + footer.end("value")
            value = clean_block(text[start:new_end])
            return {**record, "status": "none", "text": value, "cleaned_text": value,
                    "offsets": [start, new_end], "declaration_rule": "following_properties_header"}

    rows = clean_block(body.lstrip(" .:\t\r\n")).splitlines()
    # Ignore a repeated issuer header only when there is also a page number
    # and an explicit navigation marker immediately before it.
    if (len(rows) >= 4 and PAGE_NUMBER.fullmatch(rows[-3])
            and NAVIGATION_LINE.fullmatch(rows[-2]) and rows[-1].isupper()
            and len(rows[-1]) <= 90 and ENTITY_SUFFIX.search(rows[-1].title())
            and text.count(rows[-1]) >= 2):
        rows = rows[:-3]
    else:
        rows = remove_page_furniture("\n".join(rows)).splitlines()
    statement = " ".join(rows)
    if rows and PAGE_NUMBER.fullmatch(rows[-1]):
        statement = " ".join(rows[:-1])
    if (DATED_NO_COMMENT.fullmatch(statement) or WITH_STAFF.fullmatch(statement)
            or statement.rstrip(".").casefold() == "nothing to report"):
        return {**record, "status": "none", "declaration_rule": "explicit_no_comments"}

    # Some joint filers give a single declaration below a list of registrants.
    # Require a recurring label so an isolated narrative is never sufficient.
    if len(rows) == 2 and rows[1].strip().casefold().rstrip(".") == "none":
        label = rows[0]
        if (ENTITY_LIST.fullmatch(label) and len(ENTITY_SUFFIX.findall(label)) >= 2
                and (", " in label or " and " in label) and text.count(label) >= 2):
            return {**record, "status": "none", "declaration_rule": "joint_registrant_declaration"}
    return record


def listed_omissions(text, intro):
    """Read only consecutive labeled rows governed by this affirmative list introduction."""
    cursor = intro.end()
    rows = []
    while row := MARKED_ITEM.match(text, cursor, min(len(text), intro.end() + 9000)):
        marker = row["marker"].upper()
        if rows:
            last = rows[-1]["marker"].upper()
            if marker != last and not (len(marker) == len(last) == 3 and ord(marker[1]) == ord(last[1]) + 1):
                break
            if len(marker) == 3 and marker == last:
                break
        elif len(marker) == 3 and marker != "(A)":
            break
        rows.append(row)
        cursor = row.end("line")
    if len(rows) < 2:
        return
    for row in rows:
        if row is rows[-1] and not AFTER_LIST.match(text, row.end()):
            continue
        yield from omission_row(text, row.start("line"), row.end("line"))


def omission_row(text, start, end):
    # One marked row can enumerate several full Item captions. Reject the
    # whole row if any clause contains narrative or an unrecognized caption.
    joins = list(LIST_JOIN.finditer(text, start, end))
    starts = [start] + [join.end() for join in joins]
    ends = [join.start() for join in joins] + [end]
    claims = []
    for left, right in zip(starts, ends):
        number = LIST_NUMBER.match(text, left, right)
        if not number or (item := number["item"].upper()) not in ITEMS:
            return []
        caption = CAPTION_RE[item].match(text, number.end(), right)
        if not caption:
            return []
        tail = text[caption.end():right]
        caption_complete = LIST_CAPTION_END.fullmatch(tail) if item == "7" else not tail.strip(" .\t")
        if not caption_complete:
            return []
        end_of_caption = left + len(text[left:right].rstrip())
        claims.append((Heading(item, left, caption.end(), (item,)), end_of_caption))
    return claims


def column_lines(cell):
    """Read visible lines in a cell, respecting hard breaks and block children."""
    pieces = []
    for event, node in etree.iterwalk(cell, events=("start", "end")):
        if (not isinstance(node.tag, str) or node.tag in HIDDEN or node.tag == "table"
                or "hidden" in node.attrib or HIDDEN_STYLE.search(node.get("style", ""))):
            return []
        if node.tag in BLOCKS:
            pieces.append("\n")
        content = node.text if event == "start" else node.tail if node is not cell else None
        if content:
            pieces.append(re.sub(r"\s+", " ", content))
    return [line.strip() for line in "".join(pieces).splitlines() if line.strip()]


def aligned_columns(text, start, values):
    """Align every cell to the source immediately following the omission declaration."""
    spans = []
    for value in values:
        token = r"\s+".join(map(re.escape, value.split()))
        match = re.compile(r"\s*(" + token + ")").match(text, start)
        if not match:
            return []
        spans.append(match.span(1))
        start = match.end()
    return spans if AFTER_LIST.match(text, start) else []


def is_column_caption(item, caption):
    if len(caption) > 240 or re.search(r"\bItem\s+\d", caption, re.I):
        return False
    if item == "9A":
        return caption.rstrip(".").casefold() == "controls and procedures"
    pattern = CAPTION_RE.get(item)
    if not pattern or not (match := pattern.match(caption)):
        return False
    if item not in ITEMS:
        return True
    tail = caption[match.end():]
    return bool(LIST_CAPTION_END.fullmatch(tail)) if item == "7" else not tail.strip(" .")


def column_omissions(text, intros, source):
    if source is None or source.kind != "html":
        return
    positions = [intro.end() for intro in intros if COLUMN_OPENING.match(text, intro.end())]
    if not positions:
        return
    root = html.fromstring(decode(source.payload).encode("utf-8"), parser=html.HTMLParser(encoding="utf-8"))
    for row in root.xpath("//tr[count(td|th)=2]"):
        first, second = row.xpath("td|th")
        numbers = column_lines(first)
        if not 3 <= len(numbers) <= 20:
            continue
        labels = [COLUMN_NUMBER.fullmatch(value) for value in numbers]
        if not all(labels):
            continue
        items = [m["item"].upper() for m in labels]
        if len(set(items)) != len(items) or not any(item in ITEMS for item in items):
            continue
        captions = column_lines(second)
        if len(captions) != len(items):
            continue
        # Every positional pair must have the proper caption before any pair is released.
        if not all(is_column_caption(item, caption) for item, caption in zip(items, captions)):
            continue
        for pos in positions:
            spans = aligned_columns(text, pos, numbers + captions)
            if not spans:
                continue
            for index, item in enumerate(items):
                if item in ITEMS:
                    source_spans = [list(spans[index]), list(spans[index + len(items)])]
                    value = " ".join(clean_block(text[a:b]) for a, b in source_spans)
                    yield item, source_spans[0][0], {
                        "status": "omitted", "text": value, "cleaned_text": value,
                        "method": "general_instruction_j_columns", "source_spans": source_spans,
                    }


def staff_after_index(text, found, note):
    # The unpaginated index is followed by its asterisk key and a fresh Part I.
    # Every earlier 1B row must be empty and the only body 1B must expressly say None.
    index_entries = []
    body_entries = []
    for heading, following in zip(found, found[1:]):
        if heading.item == "1B":
            target = index_entries if heading.start < note.start() else body_entries
            target.append((heading, following))
    if not index_entries or len(body_entries) != 1:
        return None
    if any(following.start > note.start() or text[h.caption_end:following.start].strip(" .\t\r\n")
           for h, following in index_entries):
        return None
    if not any(text[h.caption_end:n.start].strip() == "*" for h, n in zip(found, found[1:])
               if index_entries[0][0].start - 1000 < h.start < n.start < note.start()):
        return None
    heading, following = body_entries[0]
    if following.item not in {"1C", "2", "3", "4"}:
        return None
    between = text[note.end():heading.start]
    if len(between) > 1600 or not re.search(r"(?im)^\s*part\s+i\s*$\s*\Z", between):
        return None
    if not re.fullmatch(r"(?i)[.\s]*None\.?\s*", text[heading.caption_end:following.start]):
        return None
    return section_record(text, heading, following.start, "declaration_after_omission_index")


def staff_before_omissions(text, found, intros):
    boundaries = [m.start() for m in intros]
    boundaries.extend(m.start() for m in STAFF_RESERVED_BOUNDARY.finditer(text))
    claims = []
    for heading in found:
        if heading.item != "1B":
            continue
        end = min((p for p in boundaries if heading.caption_end < p <= heading.caption_end + 160), default=None)
        if end and re.fullmatch(r"[.\s]*(?:None|Nothing to report)\.?\s*", text[heading.caption_end:end], re.I):
            claims.append((heading, end))
    if len(claims) == 1:
        return {**section_record(text, *claims[0], "staff_before_general_instruction_j"), "status": "none"}
    return None


def staff_after_verified_section(text, found, previous):
    if previous.get("status") not in {"extracted", "not_applicable"} or "offsets" not in previous:
        return None
    for h, following in zip(found, found[1:]):
        if h.start != previous["offsets"][1] or h.item != "1B":
            continue
        if following.item in {"1C", "2", "3", "4"} and following.start - h.start <= 1000:
            record = section_record(text, h, following.start, "staff_after_verified_section")
            if record["status"] in {"none", "not_applicable"}:
                return record
    return None


def refine_declarations(text, output, found=None, source=None):
    """Apply explicit source declarations. Leave conflicting evidence for boundary review."""
    if needs_staff_refinement(output["1B"]):
        output["1B"] = refine_staff_record(text, output["1B"])
    elif output["1B"].get("method") == "general_instruction_j" and output["1B"].get("offsets"):
        start, end = output["1B"]["offsets"]
        block = text[start:end]
        staff = next(headings(block), None)
        if (staff and staff.start == 0 and staff.item == "1B" and re.fullmatch(
                r"[.\s]*(?:None|Nothing to report)\.?\s*", block[staff.caption_end:], re.I)):
            output["1B"] = {**output["1B"], "status": "none", "method": "explicit_staff_declaration"}
    if output["1B"].get("reason") == "unverified_boundaries":
        found = list(headings(text)) if found is None else found
        if staff := staff_after_verified_section(text, found, output["1A"]):
            output["1B"] = staff
    if not re.search(r"general\s+instructions?\s+j\b", text, re.I):
        return
    found = list(headings(text)) if found is None else found
    claims = {}
    intros = list(OMITTED_LIST.finditer(text))
    if intros and output["1B"]["status"] in {"unextracted", "extracted"}:
        if staff := staff_before_omissions(text, found, intros):
            output["1B"] = staff
    for intro in intros:
        for heading, end in listed_omissions(text, intro):
            record = section_record(text, heading, end, "general_instruction_j_list", omitted=True)
            claims.setdefault(heading.item, []).append((heading.start, record))
    for item, start, record in column_omissions(text, intros, source):
        claims.setdefault(item, []).append((start, record))
    # The ordinary body-heading parser takes different punctuation. Also check
    # for a distinct comma-delimited body heading before accepting a list claim.
    comma_starts = set()
    if claims:
        for match in COMMA_HEADING.finditer(text):
            item = match["item"].upper()
            if CAPTION_RE[item].match(text, match.end()):
                comma_starts.add((item, match.start("label")))
    for item, entries in claims.items():
        if len(entries) != 1:
            continue
        start, record = entries[0]
        if (any(h.item == item and h.start != start for h in found)
                or any(other == item and offset != start for other, offset in comma_starts)):
            continue
        old_start = output[item].get("offsets", [None])[0]
        if old_start is not None and old_start != start:
            continue
        output[item] = record
    if output["1B"].get("reason") == "unverified_boundaries":
        notes = list(OMISSION_FOOTNOTE.finditer(text))
        if len(notes) == 1 and (record := staff_after_index(text, found, notes[0])):
            output["1B"] = record
