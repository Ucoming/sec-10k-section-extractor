"""Review all visible section text in a fresh sample of recent 10-K filings."""

import argparse
import hashlib
import json
import random
import re
import sys
import unicodedata
import warnings
from collections import Counter
from pathlib import Path
from zipfile import ZipFile

from bs4 import XMLParsedAsHTMLWarning

from review_source import MARKER, review_text
from sample import CACHE, ROOT

sys.path.insert(0, str(ROOT.parent))
from tenk_extractor.__main__ import extract_entry
from tenk_extractor.core import ITEMS


def read_json(name):
    return json.loads((ROOT / f"{name}.json").read_text(encoding="utf-8"))


def write_json(name, data):
    (ROOT / f"{name}.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def prepare(corpus):
    name = "content_sample"
    manifest = ROOT / f"{name}.json"
    cases = read_json(name) if manifest.exists() else []
    prior = {(case["archive"], case["member"]) for case in read_json("sample")}
    CACHE.mkdir(parents=True, exist_ok=True)
    for year in range(2019, 2027):
        path, = corpus.glob(f"{year}_*.zip")
        case = next((case for case in cases if case["year"] == year), None)
        with ZipFile(path) as archive:
            if case is None:
                pool = sorted(info.filename for info in archive.infolist() if not info.is_dir()
                              and Path(info.filename).suffix.lower() in {".htm", ".html", ".txt"}
                              and (path.name, info.filename) not in prior)
                member = random.Random(357281 + year).choice(pool)
                raw = archive.read(member)
                case = {"key": f"content{year}", "year": year, "archive": path.name, "member": member,
                        "eligible_members": len(pool), "sha256": digest(raw)}
                cases.append(case)
            else:
                raw = archive.read(case["member"])
                if digest(raw) != case["sha256"]:
                    raise ValueError(f"Source changed for {case['key']}")
        (CACHE / (case["key"] + ".source")).write_bytes(raw)
        kind, source = review_text(raw)
        print(case["key"], kind, case["member"], len(source))
        for match in MARKER.finditer(source):
            start = match.start()
            print(f"{start:7} | {' '.join(source[start:start + 120].split())}")
    write_json(name, cases)


def normalized(text):
    typography = str.maketrans({i: bytes([i]).decode("cp1252") for i in range(128, 160)
                                if i not in {129, 141, 143, 144, 157}})
    return " ".join(unicodedata.normalize("NFC", text.translate(typography)).split())


def first_difference(expected, actual):
    offset = next((i for i, pair in enumerate(zip(expected, actual)) if pair[0] != pair[1]), min(len(expected), len(actual)))
    return {"offset": offset, "reference": expected[max(offset - 35, 0):offset + 100],
            "extracted": actual[max(offset - 35, 0):offset + 100]}


def inspect_result(source, expected, record, source_kind=None):
    if expected is None:
        absent = record["status"] == "absent" and not record.get("text", "").strip()
        return {"outcome": "correct_absent" if absent else "wrong_status"}
    start, stop = expected["range"] if isinstance(expected, dict) else expected
    if not 0 <= start < stop <= len(source):
        raise ValueError(f"Invalid reference range {start}, {stop}")
    status = expected.get("status", "extracted") if isinstance(expected, dict) else "extracted"
    reference = source[start:stop]
    if source_kind == "plain_text":
        reference = re.sub(r"</?(?:PAGE|TABLE|CAPTION|S|C|FN|P|BR|PRE)\b[^>]*>", " ", reference, flags=re.I)
    reference = normalized(reference)
    actual = normalized(record.get("text", ""))
    outcome = "exact" if reference == actual else "different"
    if record["status"] != status:
        outcome = "wrong_status"
    result = {"outcome": outcome, "reference_characters": len(reference), "extracted_characters": len(actual),
              "reference_sha256": digest(reference.encode()), "extracted_sha256": digest(actual.encode())}
    if reference != actual:
        result["first_difference"] = first_difference(reference, actual)
        result["same_nonspace_characters"] = re.sub(r"\s", "", reference) == re.sub(r"\s", "", actual)
    return result


def audit(include_prior):
    cases, references = read_json("content_sample"), read_json("content_references")
    if include_prior:
        cases.extend({**case, "year": int(case["archive"][:4])} for case in read_json("sample") if int(case["archive"][:4]) >= 2020)
        references.update(read_json("references"))
    rows, errors = [], {}
    for case in cases:
        key = case["key"]
        raw = (CACHE / (key + ".source")).read_bytes()
        if digest(raw) != case["sha256"]:
            raise ValueError(f"Source changed for {key}")
        kind, source = review_text(raw)
        extracted = extract_entry(raw, source_name=case["member"])
        if error := extracted.get("error") or extracted.get("fallback_errors"):
            errors[key] = error
        for item in ITEMS:
            record = extracted["sections"][item]
            result = inspect_result(source, references[key][item], record, kind)
            rows.append({"key": key, "year": case["year"], "item": item, "status": record["status"],
                         "method": record.get("method"), **result})
            print(key, item, result["outcome"], result.get("first_difference", ""), flush=True)
    counts = {group: dict(Counter(r["outcome"] for r in rows if (r["year"] == 2019) == (group == "2019")))
              for group in ("2019", "2020–2026")}
    write_json("content_results", {"counts": counts, "core_sha256": digest((ROOT.parent / "tenk_extractor" / "core.py").read_bytes()),
                                   "errors": errors, "rows": rows})
    print(counts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare", type=Path, metavar="CORPUS")
    parser.add_argument("--include-prior", action="store_true", help="Also audit recent files from the boundary benchmark")
    args = parser.parse_args()
    warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)
    if args.prepare:
        prepare(args.prepare)
    else:
        audit(args.include_prior)


if __name__ == "__main__":
    main()
