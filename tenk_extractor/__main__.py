"""Stream SEC 10-K sections from files inside annual ZIP archives."""

import argparse
import hashlib
import json
from collections import Counter, defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from itertools import islice
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from lxml.etree import LxmlError

from . import __version__
from .core import ITEMS, extract_with_text
from .metadata import filing_metadata, is_annual_form


def unextracted_items(reason):
    return {item: {"status": "unextracted", "reason": reason} for item in ITEMS}


def extract_entry(raw, engines=(), timeout=None, source_name=None, include_rendered=False):
    """Extract a filing locally. Empty legacy engine arguments are supported."""
    if engines:
        raise ValueError("The extractor uses native rules. Omit the engines argument.")
    try:
        metadata = filing_metadata(raw, source_name)
        if metadata["form"] and not is_annual_form(metadata["form"]):
            return {**metadata, "extractor_version": __version__, "sections": unextracted_items("unsupported_form")}
        source, sections, rendered = extract_with_text(raw, source_name=source_name,
                                                       cik_attribution=metadata["cik_attribution"])
        if source.form:
            metadata["form"] = source.form
        result = {**metadata, "extractor_version": __version__, "format": source.kind,
                  "container": source.container, "primary_name": source.name,
                  "sections": sections, "fallback_errors": {}}
        if include_rendered and rendered is not None:
            result["rendered_text"] = rendered
        return result
    except (ValueError, RecursionError, LxmlError) as exc:
        return {"error": str(exc), "extractor_version": __version__, "sections": unextracted_items("parse_error")}


def source_entries(paths):
    for path in paths:
        if path.suffix.casefold() != ".zip":
            yield {"archive": path.name, "member": path.name, "zip_header_offset": None,
                   "size": path.stat().st_size, "crc32": None}, path.read_bytes
            continue
        with ZipFile(path) as archive:
            for member in archive.infolist():
                if not member.is_dir():
                    yield {"archive": path.name, "member": member.filename, "zip_header_offset": member.header_offset,
                           "size": member.file_size, "crc32": f"{member.CRC:08x}"}, (
                               lambda archive=archive, member=member: archive.read(member)
                           )


def extract_source(identity, raw, options):
    result = extract_entry(raw, source_name=identity["member"], include_rendered=options["include_rendered_text"])
    if options["status_only"]:
        for section in result["sections"].values():
            section.pop("text", None)
            section.pop("cleaned_text", None)
    return {**identity, "sha256": hashlib.sha256(raw).hexdigest(), "processing_options": options, **result}


def ready_rows(entries, options, workers):
    with ThreadPoolExecutor(max_workers=workers) as pool:
        pending = deque()
        for identity, read in entries:
            try:
                raw = read()
            except (OSError, BadZipFile, RuntimeError, NotImplementedError) as exc:
                pending.append({**identity, "extractor_version": __version__, "processing_options": options,
                                "error": str(exc), "sections": unextracted_items("read_error")})
            else:
                if workers == 1:
                    pending.append(extract_source(identity, raw, options))
                else:
                    pending.append(pool.submit(extract_source, identity, raw, options))
            if len(pending) >= workers:
                row = pending.popleft()
                yield row if isinstance(row, dict) else row.result()
        for row in pending:
            yield row if isinstance(row, dict) else row.result()


def count_row(summary, row):
    archive_year = row["archive"][:4] if row.get("zip_header_offset") is not None else ""
    period = row.get("period_of_report")
    year = archive_year if len(archive_year) == 4 and archive_year.isdigit() else period[:4] if period else "unknown"
    stats = summary[year]
    stats["files"] += 1
    stats["files_with_error"] += bool(row.get("error"))
    for item, section in row["sections"].items():
        stats["section_statuses"][item][section["status"]] += 1
        if section["status"] == "unextracted":
            stats["unextracted_reasons"][item][section.get("reason", "unspecified")] += 1


def code_fingerprint():
    state = hashlib.sha256()
    for path in sorted(Path(__file__).resolve().parent.glob("*.py")):
        state.update(path.name.encode() + b"\0" + hashlib.sha256(path.read_bytes()).digest())
    return state.hexdigest()


def verify_resume(path, entries, options, summary):
    count = 0
    with path.open(encoding="utf-8") as previous:
        for count, line in enumerate(previous, 1):
            try:
                if not line.endswith("\n"):
                    raise ValueError("the last row has no terminating newline")
                row = json.loads(line)
                identity, read = next(entries)
                if row.get("extractor_version") != __version__ or row.get("processing_options") != options:
                    raise ValueError("extractor version or options differ")
                if any(row.get(key) != value for key, value in identity.items()):
                    raise ValueError("source order or identity differs")
                if identity["zip_header_offset"] is None and row.get("sha256") != hashlib.sha256(read()).hexdigest():
                    raise ValueError("standalone source bytes differ")
                count_row(summary, row)
            except (ValueError, StopIteration, KeyError, TypeError) as exc:
                raise ValueError(f"cannot resume at row {count}: {exc}") from exc
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="A directory of annual ZIPs, one ZIP, or a source document")
    parser.add_argument("--output", type=Path, required=True, help="A new UTF-8 JSONL file")
    parser.add_argument("--years", type=int, nargs="+")
    parser.add_argument("--limit", type=int, help="Maximum source documents, across all inputs")
    parser.add_argument("--engines", nargs="*", default=[], help=argparse.SUPPRESS)
    parser.add_argument("--summary", type=Path, help="Write filing errors and section status counts by archive year")
    parser.add_argument("--resume", action="store_true", help="Append to a compatible prior output")
    parser.add_argument("--workers", type=int, default=1, help="Maximum number of filings processed concurrently")
    parser.add_argument("--include-rendered-text", action="store_true", help="Keep the complete rendered primary filing")
    parser.add_argument("--status-only", action="store_true", help="Write metadata, offsets, and section statuses without text")
    args = parser.parse_args()
    if args.engines:
        parser.error("The extractor uses native rules. Omit --engines.")
    if (args.limit is not None and args.limit < 1) or args.workers < 1:
        parser.error("limits and workers must be positive")
    if args.status_only and args.include_rendered_text:
        parser.error("choose either --status-only or --include-rendered-text")
    paths = sorted(args.input.glob("*.zip")) if args.input.is_dir() else [args.input]
    if args.years:
        paths = [p for p in paths if p.name[:4].isdigit() and int(p.name[:4]) in args.years]
    if not paths or not all(p.is_file() for p in paths):
        parser.error("no source files matched")
    if not args.output.parent.is_dir() or (args.output.exists() and not args.resume):
        parser.error("use a new output path, or pass --resume for an existing output")
    if args.summary and (args.summary.resolve() == args.output.resolve() or args.summary.exists()
                         or not args.summary.parent.is_dir()):
        parser.error("summary must be a separate new file in an existing directory")

    options = {"extractor": "native", "engines": [],
               "include_rendered_text": args.include_rendered_text, "status_only": args.status_only,
               "code_sha256": code_fingerprint()}
    summary = defaultdict(lambda: {"files": 0, "files_with_error": 0,
                                   "section_statuses": {item: Counter() for item in ITEMS},
                                   "unextracted_reasons": {item: Counter() for item in ITEMS}})
    entries = source_entries(paths)
    mode, prior = "x", 0
    if args.resume and args.output.exists():
        try:
            prior = verify_resume(args.output, entries, options, summary)
        except ValueError as exc:
            parser.error(str(exc))
        mode = "a"
    new_limit = max(0, args.limit - prior) if args.limit is not None else None
    count = prior
    with args.output.open(mode, encoding="utf-8", newline="\n") as destination:
        for row in ready_rows(islice(entries, new_limit), options, args.workers):
            destination.write(json.dumps(row, ensure_ascii=False) + "\n")
            destination.flush()
            count_row(summary, row)
            count += 1
    if args.summary:
        with args.summary.open("x", encoding="utf-8") as report:
            json.dump(dict(summary), report, indent=2)
            report.write("\n")
    print(f"Wrote {count - prior} new documents ({count} total) to {args.output}")


if __name__ == "__main__":
    main()
