"""Resolve separately indexed MD&A chapters in multi-registrant 10-Ks."""

from bisect import bisect_left, bisect_right
from collections import defaultdict
import re
import unicodedata

from .core import clean_block, section_record


ARCHIVE_MEMBER = re.compile(
    r"\d{1,10}_\d{4}-\d{2}-\d{2}_[^_]*_(?P<name>[^_]+)_10-?K(?:/A)?_\d{4}-\d{2}-\d{2}\.[^.]+", re.I)
COVER_TITLE = re.compile(r"(?i)exact name of registrant as specified in its charter")
FILE_NUMBER = re.compile(r"\d{1,4}-\d{3,8}")
EIN = re.compile(r"\d{2}-\d{7}")
FINANCIAL_TITLE = re.compile(r"(?im)^[ \t]*(?:consolidated\s+)?financial section[ \t]*$")
SUBSIDIARIES = re.compile(r"\b(?:and|together with) (?:its|their) (?:consolidated )?subsidiaries\b")
SUFFIXES = {"co": "company", "corp": "corporation", "inc": "incorporated", "ltd": "limited"}
STATE_NAMES = dict(zip(
    "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY".split(),
    ("Alabama|Alaska|Arizona|Arkansas|California|Colorado|Connecticut|Delaware|District of Columbia|Florida|Georgia|"
     "Hawaii|Idaho|Illinois|Indiana|Iowa|Kansas|Kentucky|Louisiana|Maine|Maryland|Massachusetts|Michigan|Minnesota|"
     "Mississippi|Missouri|Montana|Nebraska|Nevada|New Hampshire|New Jersey|New Mexico|New York|North Carolina|"
     "North Dakota|Ohio|Oklahoma|Oregon|Pennsylvania|Rhode Island|South Carolina|South Dakota|Tennessee|Texas|Utah|"
     "Vermont|Virginia|Washington|West Virginia|Wisconsin|Wyoming").split("|"), strict=True))


def canonical_name(label):
    words = re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", label).casefold().replace("&", " and "))
    return " ".join(SUFFIXES.get(word, word) for word in words)


def identify_member(text, source_name):
    filename = str(source_name).replace("\\", "/").rsplit("/", 1)[-1]
    member = ARCHIVE_MEMBER.fullmatch(filename)
    if not member:
        return None, {}
    cover = clean_block(text[:40000])
    title = COVER_TITLE.search(cover)
    if not title:
        return None, {}
    lines = cover[title.end():title.end() + 10000].splitlines()
    registrants, matching = {}, []
    member_name = member["name"].strip()
    for file_no, name, tax_id, jurisdiction in zip(lines, lines[1:], lines[2:], lines[3:]):
        # The cover explicitly ties a legal name to an SEC file number and EIN.
        if not FILE_NUMBER.fullmatch(file_no) or not EIN.fullmatch(tax_id) or not 1 < len(name) < 180:
            continue
        key = canonical_name(name)
        if key in registrants:
            return None, {}
        registrants[key] = name
        match = canonical_name(member_name) == key
        # Some corpus labels append the state of incorporation (e.g. "/DE/").
        # Only interpret it as a state when the cover independently confirms it.
        state = re.fullmatch(r"(.+?)[ /]+([A-Z]{2})/?", member_name)
        if state and (full_state := STATE_NAMES.get(state[2])) and canonical_name(state[1]) == key:
            match = match or re.fullmatch(
                rf"\(?(?:An?\s+)?{full_state}\s+(?:Corporation|Limited Liability Company)\)?", jurisdiction, re.I)
        if match:
            matching.append(key)
    return (matching[0] if len(matching) == 1 and len(registrants) >= 2 else None), registrants


def issuer_group(label, registrants):
    """Map the complete heading to one issuer or an explicit pair of issuers."""
    label = " ".join(SUBSIDIARIES.sub("", canonical_name(label)).split())
    if label in registrants:
        return (label,)
    pairs = [(a, b) for a in registrants for b in registrants if a != b and label == f"{a} and {b}"]
    return pairs[0] if len(pairs) == 1 else None


def preceding_label(text, position):
    rows = text[max(0, position - 260):position].rstrip().splitlines()
    return rows[-1].strip() if rows else ""


def index_targets(text, links, anchors, start, stop, entries, positions, registrants):
    mapped = defaultdict(set)
    for origin, target, page in links:
        if not start.caption_end <= origin < stop.start or not re.fullmatch(r"\s*\d{1,4}\s*", page):
            continue
        group = issuer_group(preceding_label(text, origin), registrants)
        destination = anchors.get(target)
        if not group:
            continue
        if destination is None or destination <= stop.start:
            mapped[group].add(None)
            continue
        # A valid link lands on the identified Item, with only layout whitespace
        # between its anchor and its printed heading. Nearby prose is insufficient.
        i = bisect_left(positions, destination)
        if (i < len(entries) and entries[i].item == start.item and positions[i] - destination <= 100
                and not text[destination:positions[i]].strip()):
            mapped[group].add(entries[i])
        else:
            mapped[group].add(None)
    return mapped


def refine_registrant_sections(text, anchors, links, output, found, source_name=None, *, cik_attribution=None):
    """Use matching issuer rows for both bounds and verify the local chapter's issuer."""
    if (output.get("7", {}).get("status") != "unextracted" or not source_name
            or cik_attribution not in {"filename", "verified_member"} or not anchors or not links):
        return output
    if sum(h.item == "7" for h in found) < 3:
        return output
    member, registrants = identify_member(text, source_name)
    if member is None:
        return output
    positions = [h.start for h in found]
    possible = set()
    for start, following, after in zip(found, found[1:], found[2:]):
        if (start.item, following.item, after.item) != ("7", "7A", "8") or after.start - start.start > 14000:
            continue
        starts = index_targets(text, links, anchors, start, following, found, positions, registrants)
        ends = index_targets(text, links, anchors, following, after, found, positions, registrants)
        if len(starts) < 2 or starts.keys() != ends.keys():
            continue
        groups = [g for g in starts if member in g]
        if len(groups) != 1:
            return output
        group, = groups
        if len(starts[group]) != 1 or None in starts[group] or len(ends[group]) != 1 or None in ends[group]:
            return output
        opening, = starts[group]
        closing, = ends[group]
        i = bisect_right(positions, opening.start)
        if i >= len(found) or found[i] != closing:
            return output
        if len(" ".join(text[opening.caption_end:closing.start].split())) < 180:
            return output
        region = list(FINANCIAL_TITLE.finditer(text, max(after.start, opening.start - 30000), opening.start))
        if not region or issuer_group(preceding_label(text, region[-1].start()), registrants) != group:
            return output
        possible.add((opening, closing, group))
    if len(possible) == 1:
        opening, closing, group = possible.pop()
        record = section_record(text, opening, closing.start, "source_registrant_index")
        record["registrant"] = registrants[member]
        record["covered_registrants"] = [registrants[key] for key in group]
        output["7"] = record
    return output
