"""Stream SEC 10-K sections from files inside annual ZIP archives."""

import argparse
import hashlib
import json
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from lxml.etree import LxmlError

from .core import ITEMS, extract
from .engines import ENGINE_NAMES, run_engine


def extract_entry(raw, engines, timeout):
    errors = {}

    def fallback(payload):
        # The primary document is used throughout. The optional parsers run only on review cases.
        for engine in engines:
            sections, error = run_engine(engine, payload, timeout)
            if error:
                errors[engine] = error
            else:
                yield engine, sections

    try:
        source, sections = extract(raw, fallback if engines else None)
        return {"format": source.kind, "container": source.container, "primary_name": source.name,
                "form": source.form, "sections": sections, "fallback_errors": errors}
    except (ValueError, RecursionError, LxmlError) as exc:
        return {"error": str(exc), "sections": {item: {"status": "review"} for item in ITEMS}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="A directory of annual ZIPs, one ZIP, or a source document")
    parser.add_argument("--output", type=Path, required=True, help="A new UTF-8 JSONL file")
    parser.add_argument("--years", type=int, nargs="+")
    parser.add_argument("--limit", type=int, help="Maximum source documents, across all inputs")
    parser.add_argument("--engine-timeout", type=int, default=35)
    parser.add_argument("--engines", nargs="*", choices=ENGINE_NAMES, default=list(ENGINE_NAMES))
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1 or args.engine_timeout < 1:
        parser.error("limits and timeouts must be positive")
    paths = sorted(args.input.glob("*.zip")) if args.input.is_dir() else [args.input]
    if args.years:
        paths = [p for p in paths if p.name[:4].isdigit() and int(p.name[:4]) in args.years]
    if not paths or not all(p.is_file() for p in paths):
        parser.error("no source files matched")
    if args.output.exists() or not args.output.parent.is_dir():
        parser.error("output must be a new file in an existing directory")

    count = 0
    with args.output.open("x", encoding="utf-8", newline="\n") as destination:
        def write(path, member, raw, header_offset=None):
            row = {"archive": path.name, "member": member, "sha256": hashlib.sha256(raw).hexdigest(),
                   "zip_header_offset": header_offset,
                   **extract_entry(raw, args.engines, args.engine_timeout)}
            destination.write(json.dumps(row, ensure_ascii=False) + "\n")

        for path in paths:
            if args.limit and count >= args.limit:
                break
            if path.suffix.casefold() == ".zip":
                with ZipFile(path) as archive:
                    for member in archive.infolist():
                        if member.is_dir():
                            continue
                        try:
                            write(path, member.filename, archive.read(member), member.header_offset)
                        except (OSError, BadZipFile, RuntimeError, NotImplementedError) as exc:
                            row = {"archive": path.name, "member": member.filename, "zip_header_offset": member.header_offset, "error": str(exc),
                                   "sections": {item: {"status": "review"} for item in ITEMS}}
                            destination.write(json.dumps(row, ensure_ascii=False) + "\n")
                        count += 1
                        if args.limit and count >= args.limit:
                            break
            else:
                write(path, path.name, path.read_bytes())
                count += 1
    print(f"Wrote {count} documents to {args.output}")


if __name__ == "__main__":
    main()
