"""Optional offline section engines, isolated so long parses can be timed out."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from .core import ITEMS, decode


ENGINE_NAMES = ("edgartools", "sec2md")
NAME_TO_ITEM = {"business": "1", "risk_factors": "1A", "unresolved_staff_comments": "1B",
                "cybersecurity": "1C", "mda": "7", "management_discussion": "7"}


def in_process(name, payload):
    if name == "edgartools":
        from edgar.documents import ParserConfig, parse_html

        document = parse_html(decode(payload), ParserConfig(form="10-K", enable_parallel=False))
        items = {}
        for key, section in document.sections.items():
            item = str(getattr(section, "item", "") or NAME_TO_ITEM.get(key, "")).upper()
            if item in ITEMS:
                items[item] = section.text() or section.markdown() or ""
        return items
    if name == "sec2md":
        import sec2md

        pages = sec2md.convert_to_markdown(payload, return_pages=True)
        sections = sec2md.extract_sections(pages, filing_type="10-K")
        return {item: found.markdown() for item in ITEMS
                if (found := sec2md.get_section(sections, f"ITEM {item}")) is not None}
    raise ValueError(f"Unknown engine {name}")


def run_engine(name, payload, timeout=35):
    cache = Path(tempfile.gettempdir()) / "local-tenk-edgartools"
    cache.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["EDGAR_LOCAL_DATA_DIR"] = str(cache)
    program = [sys.executable, "-B", "-X", "utf8", "-m", "tenk_extractor.engines", name]
    # An absolute import root also supports execution from a different directory.
    root = str(Path(__file__).resolve().parents[1])
    env["PYTHONPATH"] = root + os.pathsep + env.get("PYTHONPATH", "")
    try:
        process = subprocess.run(program, input=payload, capture_output=True, timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        return {}, f"timeout after {timeout} seconds"
    if process.returncode:
        error_lines = process.stderr.decode("utf-8", errors="replace").splitlines()
        return {}, error_lines[-1] if error_lines else f"exit {process.returncode}"
    try:
        return json.loads(process.stdout), None
    except ValueError:
        return {}, "invalid engine output"


if __name__ == "__main__":
    print(json.dumps(in_process(sys.argv[1], sys.stdin.buffer.read()), ensure_ascii=False))
