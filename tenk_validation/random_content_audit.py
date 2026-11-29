"""Draw and audit complete section text in SEC filings, by fiscal year."""

import argparse
import re
import warnings
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from random import Random
from zipfile import ZipFile

from bs4 import XMLParsedAsHTMLWarning

from content_audit import (CACHE, ITEMS, ROOT, digest, extract_entry, inspect_result,
                           read_json, review_text, write_json)
from review_source import MARKER
from sample import freeze_sample


GROUPS = {"tuning": (810598, 3, "t"), "holdout": (913675, 2, "h"), "confirmation": (628017, 2, "f"),
          "fresh": (472153, 1, "n"), "post_fix": (753064, 1, "r"), "v022_fresh": (897341, 1, "x")}
POST_FIX_YEARS = (1993, 1994, 1995, 1996, 1997, 1998, 1999, 2002, 2008, 2018, 2019, 2023, 2025)
SHORT_HEADING = re.compile(r"(?i)(?:items?\s*[.:]?\s*(?:1\s*\.?\s*[ABC]|7\s*\.?\s*[AB]|1|2|3|4|7|8)\b|1[ABC][.:–—-])")
BARE_REFERENCE = re.compile(r"(?im)^1[ABC][.:–—-]\s*(?:risk factors?|unresolved staff comments?|cybersecurity)\b")


def load_or_empty(name, default):
    return read_json(name) if (ROOT / f"{name}.json").exists() else default


def prepare(corpus, group):
    seed, size, prefix = GROUPS[group]
    all_cases = load_or_empty("random_content_sample", [])
    cases = [r for r in all_cases if r["group"] == group]
    excluded = {(r["archive"], r["member"]) for name in ("sample", "content_sample") for r in read_json(name)}
    excluded.update((r["archive"], r["member"]) for r in all_cases)
    sector_members = {r["member"] for r in load_or_empty("sector_results", {}).get("filings", {}).values()}
    CACHE.mkdir(parents=True, exist_ok=True)
    for year in POST_FIX_YEARS if group == "post_fix" else range(2019, 2027):
        path, = corpus.glob(f"{year}_*.zip")
        year_cases = [r for r in cases if r["year"] == year]
        with ZipFile(path) as archive:
            if not year_cases:
                members = [m for m in archive.infolist() if not m.is_dir()]
                if group == "v022_fresh" and year == 2024:
                    # The first 120 members supplied cases for the preceding review.
                    members = members[120:]
                eligible = sorted((m for m in members if
                                   Path(m.filename).suffix.casefold() in {".htm", ".html", ".txt"} and
                                   m.filename not in sector_members and (path.name, m.filename) not in excluded),
                                  key=lambda m: (m.filename, m.header_offset))
                for n, member in enumerate(Random(seed + year).sample(eligible, size), 1):
                    year_cases.append({"key": f"{prefix}{year}_{n}", "group": group, "year": year, "archive": path.name,
                                       "member": member.filename, "header_offset": member.header_offset,
                                       "eligible_members": len(eligible), "sha256": digest(archive.read(member))})
                all_cases.extend(year_cases)
            members = {m.header_offset: m for m in archive.infolist()}
            for case in year_cases:
                member = members[case["header_offset"]]
                raw = archive.read(member)
                if member.filename != case["member"] or digest(raw) != case["sha256"]:
                    raise ValueError(f"Archival member changed for {case['key']}")
                (CACHE / (case["key"] + ".source")).write_bytes(raw)
    write_json("random_content_sample", all_cases)


def selected(group):
    if group == "legacy":
        return [{**r, "group": group, "year": int(r["archive"][:4])}
                for r in read_json("sample") if int(r["archive"][:4]) < 2019]
    return [r for r in read_json("random_content_sample") if r["group"] == group]


def get_raw(case):
    raw = (CACHE / (case["key"] + ".source")).read_bytes()
    if digest(raw) != case["sha256"]:
        raise ValueError(f"Sample hash changed for {case['key']}")
    return raw


def review(cases):
    for case in cases:
        kind, source = review_text(get_raw(case))
        print(f"\n{case['key']} {kind} {len(source)} {case['member']}")
        for match in sorted((*MARKER.finditer(source), *BARE_REFERENCE.finditer(source)), key=lambda m: m.start()):
            start = match.start()
            after = " ".join(source[start:start + 148].split())
            if SHORT_HEADING.match(after) or re.match(r"(?i)part\s+ii\b|management|risk factors|cybersecurity", after):
                print(f"{start:7} | {after}")


def score(case, refs):
    raw = get_raw(case)
    kind, source = review_text(raw)
    extraction = extract_entry(raw)
    rows = []
    for item in ITEMS:
        output = extraction["sections"][item]
        expected = refs[item]
        try:
            assessment = inspect_result(source, expected, output, kind)
        except ValueError as exc:
            raise ValueError(f"{case['key']} Item {item}: {exc}") from exc
        expected_range = expected.get("range") if isinstance(expected, dict) else expected
        rows.append({"key": case["key"], "year": case["year"], "group": case["group"], "format": kind, "item": item,
                     "status": output["status"], "method": output.get("method"), "expected_range": expected_range,
                     "offsets": output.get("offsets"), **assessment})
    return rows, extraction.get("error") or extraction.get("fallback_errors")


def audit(group, report, workers):
    cases = selected(group)
    if group == "legacy":
        reference_path = ROOT / "references.json"
        original = read_json("references")
        refs = {r["key"]: original[r["key"]] for r in cases}
    else:
        reference_path = ROOT / f"random_content_references_{group}.json"
        refs = read_json(reference_path.stem)
    if set(refs) != {r["key"] for r in cases} or any(set(items) != set(ITEMS) for items in refs.values()):
        raise ValueError("Every sampled filing needs five reviewed reference decisions")
    rows, errors = [], {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(score, case, refs[case["key"]]) for case in cases]
        for case, future in zip(cases, futures):
            data, error = future.result()
            rows.extend(data)
            if error:
                errors[case["key"]] = error
            print(case["key"], dict(Counter(r["outcome"] for r in data)), flush=True)
    counts = dict(Counter(r["outcome"] for r in rows))
    write_json(report or f"random_content_results_{group}", {"group": group, "counts": counts, "errors": errors, "rows": rows,
               "core_sha256": digest((ROOT.parent / "tenk_extractor" / "core.py").read_bytes()),
               "reference_sha256": digest(reference_path.read_bytes())})
    print(counts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("group", choices=(*GROUPS, "legacy"))
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--prepare", type=Path, metavar="CORPUS")
    modes.add_argument("--review", action="store_true")
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--report")
    args = parser.parse_args()
    warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)
    if args.prepare:
        if args.group == "legacy":
            freeze_sample(args.prepare, CACHE, "confirmation")
        else:
            prepare(args.prepare, args.group)
    elif args.review:
        review(selected(args.group))
    else:
        audit(args.group, args.report, args.workers)


if __name__ == "__main__":
    main()
