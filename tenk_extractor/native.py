"""Resolve section boundaries using the filing itself, from local headings, page columns and links."""

from bisect import bisect_left, bisect_right
from collections import defaultdict
from itertools import islice
import re

from . import core
from .declarations import needs_staff_refinement, refine_declarations, refine_staff_record
from .indexed_sections import refine_indexed_sections


COMBINED = re.compile(r"combined\s+" + core.CAPTIONS["7"], re.I)
CONTINUATION = re.compile(
    r"(?i)^\s*(?:about\s+market\s+risk|of\s+financial\s+conditions?\s+and\s+results?\s+of\s+operations?)?"
    r"\s*[,.:–—-]?\s*\(continued\)"
)
INDEX_TITLE = re.compile(r"(?im)^\s*(?:index(?:\s+to\s+(?:form\s+)?10-k)?|table\s+of\s+contents)\s*$")
INDEX_ROW = re.compile(
    r"(?im)^[ \t]*(?P<label>(?:items?\s+)?(?P<item>1[ABC]|7A|1[0-6]|[1-9]))"
    r"(?:\s*[.:–—-]\s*|\s+)"
)
PAGE_RANGE = re.compile(r"(?<=\d)\s*[-–—]\s*(?=\d)")
PAGE_HEADER = re.compile(
    r"(?im)^[ \t]*(?P<page>\d{1,4})[ \t]*\n\s*"
    r"(?P<part>part[ \t]+(?:I{1,3}|IV)[ \t]*[-–—])?[ \t]*\Z"
)
MDA_TITLE_END = re.compile(r"(?i)^\s*of\s+financial\s+conditions?\s+and\s+results?\s+of\s+operations?\b")
EXPLANATORY_NOTE = re.compile(r"(?im)^[ \t]*explanatory\s+note[ \t]*$")
BULLET_PREFIX = re.compile(r"(?:^|\n)[ \t]*[•●▪]\s*\Z")
LIST_INTRODUCTION = re.compile(r"(?i)\b(?:as\s+follows|(?:as\s+)?(?:set\s+forth|listed|described)\s+below)\s*:\s*\Z")


def source_headings(text, found):
    entries = list(found)
    if re.search(r"combined\s+management", text, re.I):
        for match in core.NUMBERED.finditer(text):
            if core.item_number(match["number"]) == "7" and not match["combined"]:
                caption = COMBINED.match(text, match.end(), match.end() + 190)
                if caption:
                    entries.append(core.Heading("7", match.start("heading"), caption.end(), ("7",)))
    return sorted(entries, key=lambda h: h.start)


def verified_contents_links(headings, anchors, links):
    """Identify a contents block from ordered, forward, heading-matched links.

    SEC tables often hyperlink the caption or page number without the Item label.
    A numeric link needs a matching numbered source row close to its origin.
    """
    positions = [h.start for h in headings]
    hints = []
    for origin, target, label in links:
        destination = anchors.get(target)
        if destination is None or destination - origin < 500:
            continue
        label = " ".join(label.split())
        if not label or len(label) > 210:
            continue
        nearby = headings[bisect_left(positions, destination - 90):bisect_right(positions, destination + 90)]
        if not nearby:
            continue
        row_id = bisect_right(positions, origin) - 1
        row = headings[row_id] if row_id >= 0 and origin - headings[row_id].start < 210 else None
        if label.isdecimal():
            if row is None or origin > row.caption_end + 100:
                continue
            item = row.item
        else:
            heading = next(core.headings(label), None)
            item = heading.item if heading else next(
                (h.item for h in nearby if core.CAPTION_RE[h.item].match(label)), None)
            if item is None and COMBINED.match(label):
                item = "7"
        dest = min((h for h in nearby if h.item == item),
                   key=lambda h: abs(h.start - destination), default=None)
        if dest:
            origin_start = row.start if row and row.item == item else origin
            hints.append((origin_start, dest))
    groups = []
    for origin, dest in hints:
        if not groups:
            groups.append([])
        group = groups[-1]
        if group:
            last_origin, last = group[-1]
            if last == dest and origin - last_origin < 300:
                continue
            if (origin - last_origin > 2600 or core.ORDER[last.item] >= core.ORDER[dest.item]
                    or last.start >= dest.start):
                groups.append([])
                group = groups[-1]
        group.append((origin, dest))
    rows, destinations = set(), defaultdict(set)
    for group in groups:
        if len(group) < 3 or group[-1][0] >= group[0][1].start:
            continue
        left, right = group[0][0], group[-1][0]
        rows.update(headings[bisect_left(positions, left):bisect_right(positions, right)])
        for _, head in group:
            destinations[head.item].add(head)
    return rows, destinations


def printed_contents_rows(text, entries):
    """A labeled TOC can have printed page columns even when it lacks links."""
    spans = set()
    for i, head in enumerate(entries):
        if head.item != "1":
            continue
        if not core.TABLE_OF_CONTENTS_TITLE.search(text[max(0, head.start - 420):head.start]):
            continue
        rows, page_rows = [], 0
        for row, following in zip(entries[i:], entries[i + 1:]):
            # Only accept tightly spaced, ordered rows. A last row may cross
            # a part break, but it must never absorb the start of the body.
            if following.start - row.caption_end > 2400:
                break
            if core.ORDER[following.item] <= core.ORDER[row.item]:
                break
            rows.append(row)
            page_rows += int(core.toc_fragment(text[row.caption_end:following.start]))
        if len(rows) >= 5 and page_rows >= 3:
            spans.update(rows)
    return spans


def indexed_page_columns(text, entries):
    """Recognize bare-number rows in an index by their ordered captions and printed page ranges."""
    prefix = text[:60000]
    locations = [h.start for h in entries]
    result = set()
    for title in INDEX_TITLE.finditer(prefix):
        limit = min(title.end() + 10000, len(prefix))
        first = INDEX_ROW.search(prefix, title.end(), min(limit, title.end() + 1200))
        if first is None or first["item"] != "1":
            continue
        if not re.search(r"\bpage(?:s)?\b", prefix[title.end():first.start()], re.I):
            continue
        rows = []
        for match in INDEX_ROW.finditer(prefix, first.start(), limit):
            item = match["item"].upper()
            caption = core.CAPTION_RE[item].match(prefix, match.end(), min(match.end() + 190, limit))
            if not caption:
                continue
            start = match.start("label")
            if rows and (start - rows[-1][2] > 1600 or core.ORDER[item] <= core.ORDER[rows[-1][0]]):
                break
            rows.append((item, start, caption.end()))
        if len(rows) < 6:
            continue
        votes = sum(core.toc_fragment(PAGE_RANGE.sub("-", prefix[end:following[1]]))
                    for (_, _, end), following in zip(rows, rows[1:]))
        if votes * 2 >= len(rows) and votes >= 4:
            left, right = rows[0][1], rows[-1][1]
            result.update(entries[bisect_left(locations, left):bisect_right(locations, right)])
    return result


def cover_references(text, entries, contents, destinations):
    """Exclude explicitly introduced bullet lists in a cover note preceding a verified contents table."""
    if not contents or not destinations:
        return set()
    cutoff = min(h.start for h in contents)
    note = next(EXPLANATORY_NOTE.finditer(text, 0, cutoff), None)
    if note is None:
        return set()
    groups = []
    group = []
    for h in entries:
        if h.start <= note.end() or h.start >= cutoff:
            continue
        target = destinations.get(h.item, ())
        prefix = text[max(note.end(), h.start - 180):h.start]
        bullet = BULLET_PREFIX.search(prefix)
        if len(target) != 1 or next(iter(target)).start <= cutoff or not bullet:
            group = []
            continue
        if LIST_INTRODUCTION.search(prefix[:bullet.start()]):
            group = [h]
            groups.append(group)
        elif group:
            previous = group[-1]
            separator = text[previous.caption_end:h.start - len(prefix) + bullet.start()].strip()
            if (h.start - previous.start < 500 and core.ORDER[h.item] > core.ORDER[previous.item]
                    and re.search(r";(?:\s+(?:and|or))?$", separator, re.I)):
                group.append(h)
            else:
                group = []
    return {h for group in groups if len(group) >= 3 for h in group}


def without_continuations(text, entries):
    result, seen = [], set()
    for h in entries:
        if h.item in seen and CONTINUATION.match(text[h.caption_end:h.caption_end + 140]):
            continue
        seen.add(h.item)
        result.append(h)
    return result


def repeated_page_start(text, starts, destinations):
    # The anchor may point to a running title immediately above the real
    # title. Require repeated identical running labels after printed page
    # numbers and exactly one remaining body title. Two issuer chapters
    # with the same title do not establish this pattern.
    if len(destinations) != 1 or len(starts) < 3:
        return None
    anchored, = destinations
    if anchored not in starts:
        return None
    idx = starts.index(anchored)
    if idx + 1 == len(starts):
        return None
    # An anchor can also land on the true title itself. All later copies
    # must be page headers of one uniform style on consecutive numbered pages.
    if idx == 0:
        repeats = starts[1:]
        labels = {core.clean_block(text[h.start:h.caption_end]) for h in repeats}
        numbers = [PAGE_HEADER.search(text[max(0, h.start - 120):h.start]) for h in repeats]
        if len(labels) == 1 and all(numbers):
            pages = [int(m["page"]) for m in numbers]
            style = {(m["part"] or "").casefold() for m in numbers}
            first_page = PAGE_HEADER.search(text[max(0, anchored.start - 120):anchored.start])
            different_title = core.clean_block(text[anchored.start:anchored.caption_end]) not in labels
            if (len(style) == 1 and (different_title or first_page is None)
                    and all(b == a + 1 for a, b in zip(pages, pages[1:]))):
                return anchored
    following = starts[idx + 1]
    if text[anchored.caption_end:following.start].strip() or following.start - anchored.start > 160:
        return None
    label = core.clean_block(text[anchored.start:anchored.caption_end])
    if label == core.clean_block(text[following.start:following.caption_end]):
        return None
    for candidate in starts:
        if candidate == following:
            continue
        if core.clean_block(text[candidate.start:candidate.caption_end]) != label:
            return None
        before = text[max(0, candidate.start - 220):candidate.start].rstrip().splitlines()
        if not before or not re.fullmatch(r"(?:\d{1,4}|[ivx]{1,5})", before[-1].strip(), re.I):
            return None
    return following


def enough_body(text, start, record):
    if record["status"] != "extracted":
        return True
    body = core.PAGE_LINE.sub("", text[start.caption_end:record["offsets"][1]])
    if start.item == "7":
        body = MDA_TITLE_END.sub("", body)
    return len(list(islice(re.finditer(r"[^\W\d_]+", body), 6))) == 6


def title_only(record, item):
    if record.get("status") != "extracted":
        return False
    value = record["text"]
    if len(value) > 190:
        return False
    heading = next(core.headings(value), None)
    if heading is None or heading.item != item or heading.start:
        return False
    body = value[heading.caption_end:]
    if item == "7":
        body = MDA_TITLE_END.sub("", body)
    return not core.compact(body)


def infer_sections(text, anchors, links, output, found):
    headings = source_headings(text, found)
    if not headings:
        return
    contents, destinations = verified_contents_links(headings, anchors, links)
    contents.update(printed_contents_rows(text, headings))
    contents.update(indexed_page_columns(text, headings))
    excluded = (contents | cover_references(text, headings, contents, destinations)
                | core.cross_reference_rows(text, headings).keys()
                | core.toc_declaration_rows(text, headings).keys())
    anchored = set().union(*destinations.values())
    candidates = []
    for i, h in enumerate(headings):
        end = headings[i + 1].start if i + 1 < len(headings) else len(text)
        if h not in excluded and (h in anchored or not core.toc_fragment(text[h.caption_end:end])):
            candidates.append(h)
    entries = without_continuations(text, candidates)
    continuations = {h.item for h in set(candidates) - set(entries)}
    by_position = {h.start: h for h in entries}
    in_contents = {h.item for h in contents}
    by_item = defaultdict(list)
    for h in entries:
        by_item[h.item].append(h)
    parts = core.part_headings(text)
    for item, current in output.items():
        if current.get("reason") != "unverified_boundaries":
            continue
        starts = by_item[item]
        if len(starts) == 1:
            start = starts[0]
        else:
            start = repeated_page_start(text, starts, destinations[item])
            if start is None:
                continue
            if any(starts[0].start < h.start < starts[-1].start and h.item != item for h in entries):
                continue
        local_parts = parts
        if len(starts) > 1:
            # "Part I - Item 1A" can be printed at the top of each page.
            # Ignore only the part markers attached to verified running titles.
            running_positions = {h.start for h in starts if h != start}
            local_parts = [p for p in parts if p.end() not in running_positions]
        end = next(iter(core.end_options(start, entries, local_parts, len(text))), None)
        if not end:
            continue
        closing = by_position.get(end)
        resolved_end = closing is not None and closing.item in continuations
        combined = item == "7" and re.search(r"\bcombined\s+management", text[start.start:start.caption_end], re.I)
        if not (item in in_contents or start in anchored or resolved_end or combined):
            continue
        if closing and len(by_item[closing.item]) > 1 and destinations[closing.item] != {closing}:
            continue
        # Do not bridge across a new registrant, a repeated body Item, or a
        # local section ordering reset. Only proven running labels may repeat.
        if any(start.start < h.start < end and (h.item != item or len(starts) == 1) for h in entries):
            continue
        if len(starts) > 1:
            method = "source_running_headers"
        elif start in anchored:
            method = "source_contents_link"
        elif item in in_contents:
            method = "source_contents_rows"
        else:
            method = "source_number_and_caption"
        record = core.section_record(text, start, end, method)
        if item == "1B" and needs_staff_refinement(record):
            record = refine_staff_record(text, record)
        if enough_body(text, start, record):
            _, part_end = core.part_limits(local_parts, start.start, len(text))
            conflicting = any(len(group) == 1 and core.ORDER[group[0].item] < core.ORDER[item]
                              and start.start < group[0].start < part_end for group in by_item.values())
            if conflicting and record["status"] == "extracted":
                continue
            output[item] = record


PIPE_HEADING = re.compile(rf"(?im)^[ \t]*(?P<label>item\s+(?P<number>{core.NUMBER})(?!\w)[. \t]*\|[ \t]*)")
REPORT_FOOTER = re.compile(
    r"(?im)^(?P<report>[^\n]{0,100}\bform[ \t]+10[-–]k)[ \t]+(?P<page>\d{1,4})"
    r"[ \t]*\n\s*table of contents[ \t]*\n\s*\Z"
)


def repeated_divider_headers(text, pipe):
    # A running title can name a chapter from an earlier page. Require an
    # initial header immediately above a differently styled body heading,
    # then identical headers on consecutively numbered pages of the same report.
    running, last_page = {}, {}
    for i, h in enumerate(pipe):
        before = max(0, h.start - 230)
        footer = REPORT_FOOTER.search(text[before:h.start])
        line_end = text.find("\n", h.caption_end)
        if not footer or line_end < 0 or text[h.caption_end:line_end].strip():
            continue
        footer_start = before + footer.start()
        label = text[h.start:h.caption_end]
        key = (footer["report"].strip().casefold(), label)
        page = int(footer["page"])
        following = pipe[i + 1] if i + 1 < len(pipe) else None
        if (following and following.item == h.item
                and not text[h.caption_end:following.start].strip()
                and text[following.start:following.caption_end] != label):
            last_page[key] = (page, h, footer_start)
        elif key in last_page and last_page[key][0] + 1 == page:
            _, previous, previous_footer = last_page[key]
            running[previous] = previous_footer
            running[h] = footer_start
            last_page[key] = (page, h, footer_start)
    return running


def linked_pipe_sections(text, anchors, links, output, found):
    """Resolve two adjacent numbered chapters whose body titles use a vertical divider."""
    pipe = []
    for match in PIPE_HEADING.finditer(text):
        item = core.item_number(match["number"])
        pattern = core.CAPTION_RE.get(item)
        if pattern and (caption := pattern.match(text, match.end(), match.end() + 190)):
            pipe.append(core.Heading(item, match.start("label"), caption.end(), (item,)))
    if not pipe:
        return
    headings = sorted([*found, *pipe], key=lambda h: h.start)
    contents, destinations = verified_contents_links(headings, anchors, links)
    if not destinations:
        return
    running = repeated_divider_headers(text, pipe)
    excluded = contents | running.keys()
    body = [h for h in headings if h not in excluded]
    for item, current in output.items():
        if current.get("reason") != "unverified_boundaries":
            continue
        starts = [h for h in body if h.item == item]
        if len(starts) != 1 or starts[0] not in pipe or destinations[item] != {starts[0]}:
            continue
        start = starts[0]
        closing = next((h for h in body if h.start > start.start), None)
        if (closing is None or closing not in pipe or core.ORDER[closing.item] != core.ORDER[item] + 1
                or destinations[closing.item] != {closing}
                or sum(h.item == closing.item for h in body) != 1
                or core.PART.search(text, start.caption_end, closing.start)):
            continue
        record = core.section_record(text, start, closing.start, "source_linked_divider_headings")
        if enough_body(text, start, record):
            cursor, parts = start.start, []
            for heading, footer in sorted(running.items(), key=lambda pair: pair[1]):
                if cursor <= footer < heading.caption_end <= closing.start:
                    parts.append(text[cursor:footer])
                    cursor = heading.caption_end
            if parts:
                parts.append(text[cursor:closing.start])
                record["cleaned_text"] = core.remove_page_furniture(core.clean_block("\n".join(parts)))
            output[item] = record


def refine_sections(text, anchors, links, output, source_kind, found=None, source=None):
    """Refine the base results in place using the existing rendered source and offsets."""
    if found is None:
        found = list(core.headings(text))
    refine_declarations(text, output, found, source=source)
    for item, record in output.items():
        if title_only(record, item):
            output[item] = {"status": "unextracted", "reason": "unverified_boundaries"}
    if source_kind == "html" and any(r.get("reason") == "unverified_boundaries" for r in output.values()):
        infer_sections(text, anchors, links, output, found)
        if "|" in text and any(r.get("reason") == "unverified_boundaries" for r in output.values()):
            linked_pipe_sections(text, anchors, links, output, found)
        refine_indexed_sections(text, anchors, links, output, found)
    return output


