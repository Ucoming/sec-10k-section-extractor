"""Freeze and cache a stratified sample from annual 10-K ZIP archives."""

import argparse
import hashlib
import json
import random
import tempfile
from pathlib import Path
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parent
CACHE = Path(tempfile.gettempdir()) / "sec-10k-section-extractor-benchmark"
DEVELOPMENT = ((1997, ".txt"), (1999, ".txt"), (2001, None), (2004, None),
               (2006, None), (2014, None), (2018, None), (2024, None))
VALIDATION = ((1994, ".txt"), (1996, ".txt"), (1998, ".txt"), (1999, None),
              (2000, None), (2003, None), (2005, None), (2008, None), (2011, None),
              (2015, None), (2017, None), (2020, None), (2022, None), (2023, None),
              (2024, None), (2025, None), (2026, None))
CONFIRMATION = ((1998, ".txt"), (2002, ".txt"), (2009, None), (2016, None), (2021, None), (2025, None))
SEEDS = {"development": 27401, "validation": 68219, "confirmation": 94183}


def freeze_sample(corpus, cache, group=None):
    manifest = ROOT / "sample.json"
    records = json.loads(manifest.read_text(encoding="utf-8")) if manifest.exists() else []
    cache.mkdir(parents=True, exist_ok=True)
    selected = {(record["archive"], record["member"]) for record in records}
    groups = [("development", DEVELOPMENT), ("validation", VALIDATION)]
    if group == "confirmation":
        groups.append(("confirmation", CONFIRMATION))
    for group_name, design in groups:
        if all(record["group"] != group_name for record in records):
            for year, extension in design:
                archive, = sorted(corpus.glob(f"{year}_*.zip"))
                with ZipFile(archive) as zf:
                    options = sorted(info.filename for info in zf.infolist() if not info.is_dir()
                                     and (extension is None or info.filename.lower().endswith(extension))
                                     and (archive.name, info.filename) not in selected)
                    name = random.Random(SEEDS[group_name] + year).choice(options)
                    selected.add((archive.name, name))
                    records.append({"key": f"{group_name[0]}{year}", "group": group_name, "archive": archive.name,
                                    "member": name, "eligible_members": len(options)})
    for record in records:
        dest = cache / (record["key"] + ".source")
        if not dest.exists():
            with ZipFile(corpus / record["archive"]) as zf:
                dest.write_bytes(zf.read(record["member"]))
        digest = hashlib.sha256(dest.read_bytes()).hexdigest()
        if digest != record.get("sha256", digest):
            raise ValueError(f"Source changed for {record['key']}")
        record["sha256"] = digest
        print(record["key"], dest.stat().st_size, record["member"], flush=True)
    manifest.write_text(json.dumps(records, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("corpus", type=Path)
    parser.add_argument("--cache", type=Path, default=CACHE)
    parser.add_argument("--confirmation", action="store_true", help="Add the separately seeded six-document sample")
    args = parser.parse_args()
    freeze_sample(args.corpus, args.cache, "confirmation" if args.confirmation else None)


if __name__ == "__main__":
    main()
