"""Check five manually reviewed FY 2025 semiconductor filings."""

import argparse
import warnings
from collections import Counter
from contextlib import ExitStack
from pathlib import Path
from zipfile import ZipFile

from bs4 import XMLParsedAsHTMLWarning

from content_audit import ROOT, digest, extract_entry, inspect_result, read_json, review_text, write_json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sources = parser.add_mutually_exclusive_group(required=True)
    sources.add_argument("--archive", type=Path, help="FY 2025 ZIP used in the archive benchmark")
    sources.add_argument("--filings-dir", type=Path, help="Directory of primary HTML documents named as on EDGAR")
    parser.add_argument("--report", default="sector_results", help="Output report name without the JSON extension")
    args = parser.parse_args()
    warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)
    results, filings = [], {}
    with ExitStack() as stack:
        archive = stack.enter_context(ZipFile(args.archive)) if args.archive else None
        members = archive.infolist() if archive else ()
        for issuer, case in read_json("sector_cases").items():
            if archive:
                member, = [i for i in members if Path(i.filename).name.startswith(case["cik"] + "_")]
                name, raw = member.filename, archive.read(member)
            else:
                name = case["primary"]
                raw = (args.filings_dir / name).read_bytes()
            kind, source = review_text(raw)
            filing = extract_entry(raw, [], 35, name)
            filings[issuer] = {"member": name, "sha256": digest(raw), "accession": case["accession"],
                               "sec_url": f"https://www.sec.gov/Archives/edgar/data/{int(case['cik'])}/"
                                          f"{case['accession'].replace('-', '')}/{case['primary']}"}
            for item, expected in case["references"].items():
                section = filing["sections"][item]
                if isinstance(expected, str):
                    safe = section["status"] == "unextracted" and section.get("reason") == expected and not section.get("text")
                    assessment = {"outcome": "expected_blank" if safe else "unexpected_cross_reference_output"}
                else:
                    assessment = inspect_result(source, expected, section, kind)
                results.append({"issuer": issuer, "item": item, "status": section["status"], **assessment})
    counts = dict(Counter(row["outcome"] for row in results))
    write_json(args.report, {"counts": counts, "rows": results, "filings": filings,
                                 "core_sha256": digest((ROOT.parent / "tenk_extractor" / "core.py").read_bytes())})
    print(counts)
    if set(counts) - {"exact", "expected_blank"}:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
