"""Recover chapter intervals using explicit evidence from the filing's index."""

from bisect import bisect_right
from collections import defaultdict
import re

from . import core


INDEX_COLUMN = re.compile(r"(?i)(?:(?:I|II|III|IV) )?(?P<item>1[ABC]?|7A|[2-9]) [1-9]\d{0,3}\b")
NUMBERED_SUCCESSORS = {"1": ("1A",), "1A": ("1B", "6"), "1B": ("1C", "2"),
                       "1C": ("2",), "7": ("7A", "8")}
NUMBERED_CYBER = re.compile(r"(?im)^\s*(?:items?\s*[.:]?\s*1\s*\.?\s*c\b|1\s*\.?\s*c[. \t]+cyber)")
SHIFTED_LABEL = re.compile(r"(?im)^[ \t]*(?P<label>item\s*(?P<number>6A|6|7)(?!\w)[\s.:-]*)")


def index_label(label, item):
    return (core.CAPTION_RE[item].match(label)
            and len(label) <= 145
            and not re.search(r"[.!?](?:\s|$)", label.rstrip(".")))


def caption_only_index(text, anchors, links, output):
    # Match a caption link, its adjacent Item and page columns, and the same
    # standalone caption at the destination. Some indexes place Part I and II
    # sections in narrative order, so validate each pair locally.
    destinations = defaultdict(set)
    for origin, key, label in links:
        end = anchors.get(key)
        if end is None or origin >= 20000 or end - origin < 1000:
            continue
        label = core.clean_block(label)
        hit = re.match(r"\s*" + re.escape(label) + r"\s+", text[origin:origin + 290], re.I) if label else None
        if not hit or not (cols := INDEX_COLUMN.match(" ".join(text[origin + hit.end():origin + 370].split()))):
            continue
        item = cols["item"].upper()
        if not index_label(label, item):
            continue
        dest = re.match(r"(?i)\s*(?:table of contents\s+)?(?P<title>" + re.escape(label) + r")[ \t]*\n",
                        text[end:end + 290])
        if dest:
            destinations[item].add((origin, end + dest.start("title"), end + dest.end("title")))
    unique = {item: next(iter(values)) for item, values in destinations.items() if len(values) == 1}
    if len(unique) < 5:
        return
    for item, current in output.items():
        if current.get("reason") != "unverified_boundaries" or item not in unique:
            continue
        start = unique[item]
        later = sorted((v for k, v in unique.items() if k != item and v[1] > start[1]), key=lambda v: v[1])
        if not later:
            continue
        expected = {unique[n] for n in NUMBERED_SUCCESSORS[item] if n in unique}
        end = later[0]
        if end not in expected or not start[0] < end[0] or end[1] - start[2] < 12:
            continue
        heading = core.Heading(item, start[1], start[2], (item,))
        output[item] = core.section_record(text, heading, end[1], "source_index_caption")
    if (output["1C"].get("reason") == "unverified_boundaries" and "1C" not in destinations
            and output["1B"].get("method") == "source_index_caption"
            and output["1B"]["offsets"][1] == unique.get("2", (None, None))[1]
            and not NUMBERED_CYBER.search(text)):
        output["1C"] = {"status": "absent"}


def numbered_index_mdna(text, anchors, links, output, found):
    if output["7"].get("reason") != "unverified_boundaries":
        return
    positions = [h.start for h in found]
    hits = defaultdict(set)
    for origin, key, label in links:
        target = anchors.get(key)
        if target is None or origin > 20000 or target - origin < 1000:
            continue
        i = bisect_right(positions, origin) - 1
        if i < 0:
            continue
        row = found[i]
        if row.item not in {"7", "7A", "8"} or not row.start <= origin <= row.caption_end:
            continue
        if not index_label(core.clean_block(label), row.item):
            continue
        j = bisect_right(positions, target - 1)
        if j == len(found) or found[j].item != row.item or found[j].start - target > 300:
            continue
        heading = found[j]
        before = core.clean_block(text[target:heading.start])
        running = re.fullmatch(
            r"(?:Table of Contents\n)?Item[ \t]+" + row.item + r"[ \t]*\|[^\n]{1,145}", before, re.I)
        if not running and before.casefold() not in {"", "table of contents"}:
            continue
        prefix = re.search(r"(?im)^\s*(?P<line>Item[ \t]+" + row.item + r"[ \t]*\|)", text[target:heading.start])
        boundary = target + prefix.start("line") if running and prefix else heading.start
        hits[row.item].add((row.start, heading, boundary))
    if not all(len(hits[item]) == 1 for item in ("7", "7A", "8")):
        return
    (origin, start, _), (next_origin, end, boundary), (last_origin, last, _) = (
        next(iter(hits[item])) for item in ("7", "7A", "8"))
    if not (origin < next_origin < last_origin < start.start < boundary <= end.start < last.start):
        return
    if any(start.start < h.start < boundary and core.ORDER[h.item] >= core.ORDER["7"] for h in found):
        return
    record = core.section_record(text, start, boundary, "source_numbered_index")
    if len(core.compact(text[start.caption_end:boundary])) >= 200:
        output["7"] = record


def refine_indexed_sections(text, anchors, links, output, found):
    if links and not found:
        caption_only_index(text, anchors, links, output)
    if links and found:
        numbered_index_mdna(text, anchors, links, output, found)
    if output["7"].get("reason") == "unverified_boundaries" and not any(h.item == "7" for h in found):
        shifted_numbering(text, output)
    staff = output["1B"]
    if (output["1C"].get("reason") == "unverified_boundaries" and staff.get("offsets")
            and staff["status"] in {"none", "not_applicable"}
            and all(output[item]["status"] == "omitted" for item in ("1", "1A", "7"))
            and not NUMBERED_CYBER.search(text)
            and not re.search(r"(?im)^\s*cyber\s*security\s*$", text)):
        output["1C"] = {"status": "absent"}
    if (output["1C"].get("reason") == "unverified_boundaries" and staff.get("offsets")
            and any(output[item].get("offsets") for item in ("1", "1A"))
            and not any(h.item == "1C" for h in found)
            and not NUMBERED_CYBER.search(text)):
        end = staff["offsets"][1]
        following = next(core.headings(text[end:end + 180]), None)
        if (following and following.start == 0 and following.item == "2"
                and staff["status"] in {"none", "not_applicable"}
                and not re.search(r"(?im)^\s*cyber\s*security\s*$", text[slice(*staff["offsets"])])):
            output["1C"] = {"status": "absent"}


def shifted_numbering(text, output):
    """Recognize MD&A when consecutive legal captions are shifted by one Item."""
    roles = {"6": "7", "6A": "7A", "7": "8"}
    hits = []
    for match in SHIFTED_LABEL.finditer(text):
        number = match["number"].upper()
        role = roles[number]
        caption = core.CAPTION_RE[role].match(text, match.end(), match.end() + 190)
        if caption:
            hits.append(core.Heading(role, match.start("label"), caption.end(), (role,)))
    if [h.item for h in hits] != ["7", "7A", "8", "7", "7A", "8"]:
        return
    first, second, third, start, end, _ = hits
    if (not core.toc_fragment(text[first.caption_end:second.start])
            or not core.toc_fragment(text[second.caption_end:third.start])
            or start.start - third.start < 600 or end.start - start.caption_end < 200):
        return
    record = core.section_record(text, start, end.start, "source_shifted_numbering")
    record["printed_item"] = "6"
    output["7"] = record
