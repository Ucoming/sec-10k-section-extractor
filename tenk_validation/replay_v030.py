"""Replay the 0.3.0 full-section references using the production entry point."""

import argparse
from collections import Counter
from contextlib import ExitStack
from hashlib import sha256
import json
from pathlib import Path
import sys
import unicodedata
from zipfile import ZipFile


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from tenk_extractor.__main__ import code_fingerprint, extract_entry
from tenk_extractor.core import clean_block

TYPOGRAPHY = str.maketrans({i: bytes([i]).decode("cp1252") for i in range(128, 160)
                            if i not in (129, 141, 143, 144, 157)})


def score(record, reference):
    if record["status"] in {"review", "unextracted"}:
        return record["status"]
    text = unicodedata.normalize("NFC", record.get("text", "").translate(TYPOGRAPHY))
    normalized = " ".join(text.split())
    digest = sha256(normalized.encode()).hexdigest() if normalized else None
    if digest != reference["text_sha256"]:
        return "wrong_text" if record["status"] == reference["status"] else "wrong_text_and_status"
    if record["status"] != reference["status"]:
        return "wrong_status"
    return "correct_absent" if record["status"] == "absent" else "exact"


def verify_locations(rendered, record):
    if "text" not in record:
        return
    if "source_spans" in record:
        spans = record["source_spans"]
        if len(spans) < 2 or "offsets" in record:
            raise ValueError("A multi-span record must identify its separate source locations")
    else:
        spans = [record["offsets"]]
    previous_end = 0
    parts = []
    for start, end in spans:
        if not previous_end <= start < end <= len(rendered):
            raise ValueError(f"Invalid or out-of-order source span {start}, {end}")
        parts.append(clean_block(rendered[start:end]))
        previous_end = end
    if " ".join(parts) != record["text"]:
        raise ValueError("Section text differs from its rendered source location(s)")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("corpus", type=Path, help="Folder containing the source annual ZIPs")
    parser.add_argument("--group", help="Restrict to a group label in the reference manifest")
    parser.add_argument("--report", type=Path, help="Write the replay counts and prior outstanding cases to JSON")
    args = parser.parse_args()
    manifest = json.loads((HERE / "v030_references.json").read_text(encoding="utf-8"))
    previous = json.loads((HERE / "v030_validation.json").read_text(encoding="utf-8"))
    former_reviews = {(r["member"], r["item"]) for r in previous["remaining_review"]}
    archives, counts, exceptions, resolved = {}, Counter(), [], []
    fingerprint = code_fingerprint()
    filing_count = 0
    with ExitStack() as stack:
        for filing in manifest["filings"]:
            targets = {item: ref for item, ref in filing["items"].items()
                       if not args.group or args.group in ref["groups"]}
            if not targets:
                continue
            name = filing["archive"]
            if name not in archives:
                archive = stack.enter_context(ZipFile(args.corpus / name))
                archives[name] = archive, {m.header_offset: m for m in archive.infolist()}
            archive, index = archives[name]
            member = index[filing["offset"]]
            if member.filename != filing["member"]:
                raise ValueError(f"Archive member changed at offset {filing['offset']} in {name}")
            raw = archive.read(member)
            if sha256(raw).hexdigest() != filing["sha256"]:
                raise ValueError(f"Source hash changed for {member.filename}")
            parsed = extract_entry(raw, source_name=member.filename, include_rendered=True)
            if parsed.get("error"):
                raise ValueError(f"{member.filename}: {parsed['error']}")
            filing_count += 1
            for item, reference in targets.items():
                record = parsed["sections"][item]
                verify_locations(parsed.get("rendered_text"), record)
                outcome = score(record, reference)
                counts[outcome] += 1
                if (member.filename, item) in former_reviews:
                    text = " ".join(record.get("text", "").split())
                    resolved.append({"member": member.filename, "item": item, "outcome": outcome,
                                     "reference": reference,
                                     **{k: v for k, v in record.items() if k not in ("text", "cleaned_text")},
                                     "normalized_characters": len(text), "start_excerpt": text[:190],
                                     "end_excerpt": text[-190:]})
                if outcome not in {"exact", "correct_absent"}:
                    exceptions.append([member.filename, item, outcome])
    if not counts:
        parser.error("no references matched the requested group")
    if fingerprint != code_fingerprint():
        raise RuntimeError("Extractor code changed during replay")
    report = {"code_sha256": fingerprint, "filings": filing_count, "counts": counts, "exceptions": exceptions}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.report:
        report["previously_unresolved"] = resolved
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if set(counts) - {"exact", "correct_absent", "review", "unextracted"}:
        raise SystemExit(2)
    if counts["review"] or counts["unextracted"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
