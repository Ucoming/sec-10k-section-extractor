"""Read filing identifiers from SEC headers, inline facts and archive filenames."""

import re
from datetime import date, datetime
from html import unescape

from .core import FORM_FAMILY, normalize_form


DATE = r"\d{4}-\d{2}-\d{2}"
CORPUS_NAME = re.compile(
    rf"^(?P<cik>\d{{1,10}})_(?P<period>{DATE})_.*_(?P<form>10-?K[^_]*?)_(?P<filed>{DATE})\.[^.]+$", re.I
)
ACCESSION = re.compile(r"(?<!\d)(\d{10})-?(\d{2})-?(\d{6})(?!\d)")
SUBMISSION_HEADER = re.compile(rb"(?im)^[ \t]*<(?:SEC-HEADER|IMS-HEADER)>\s*(.*?)(?:</(?:SEC-HEADER|IMS-HEADER)>|(?=^[ \t]*<DOCUMENT\b)|\Z)", re.S)
DOCUMENT_START = re.compile(rb"(?im)^[ \t]*<DOCUMENT[ \t]*>")
FORM_CODE = re.compile(r"(?:NT\s+)?(?:\d{1,3}-?[A-Z][A-Z0-9-]*|[A-Z]{1,8}-[A-Z0-9-]+)(?:/[A-Z]+)?", re.I)


def header_fields(text, *names):
    for name in names:
        escaped = re.escape(name)
        for match in re.finditer(rf"(?im)^[ \t]*(?:{escaped}:[ \t]*|<{escaped}>[ \t]*)([^<\r\n]+)", text):
            yield match[1].strip()


def first_field(text, *names):
    return next(header_fields(text, *names), None)


def inline_facts(text, name):
    pattern = rf"(?is)<ix:(?:nonnumeric|nonfraction)\b[^>]*\bname\s*=\s*(['\"])dei:{name}\1[^>]*>(.*?)</ix:(?:nonnumeric|nonfraction)\s*>"
    for match in re.finditer(pattern, text):
        yield " ".join(unescape(re.sub(r"<[^>]*>", "", match[2])).split())


def inline_fact(text, name):
    return next(inline_facts(text, name), None)


def iso_date(value):
    if not value:
        return None
    try:
        if re.fullmatch(r"\d{8}", value):
            value = f"{value[:4]}-{value[4:6]}-{value[6:]}"
        return date.fromisoformat(value).isoformat()
    except ValueError:
        for pattern in ("%B %d, %Y", "%b %d, %Y"):
            try:
                return datetime.strptime(value, pattern).date().isoformat()
            except ValueError:
                continue
    return None


def filing_metadata(raw, source_name=None, form=None):
    prefix = raw[:256000]
    if header_match := SUBMISSION_HEADER.search(prefix):
        header = header_match[1].decode("ascii", errors="ignore")
    elif document := DOCUMENT_START.search(prefix):
        candidate = prefix[:document.start()].decode("ascii", errors="ignore")
        header = candidate if first_field(candidate, "ACCESSION NUMBER", "ACCESSION-NUMBER", "CONFORMED SUBMISSION TYPE") else ""
    else:
        header = ""
    cover = prefix.decode("utf-8", errors="replace")
    name = str(source_name or "").replace("\\", "/").rsplit("/", 1)[-1]
    match = CORPUS_NAME.fullmatch(name)
    fields = match.groupdict() if match else {}
    member_cik = fields["cik"].zfill(10) if match else None
    candidates = (*header_fields(header, "CENTRAL INDEX KEY", "CIK"), *inline_facts(cover, "EntityCentralIndexKey"))
    registrants = list(dict.fromkeys(value.zfill(10) for value in candidates if re.fullmatch(r"\d{1,10}", value)))
    filing_cik = registrants[0] if registrants else None
    if member_cik in registrants:
        cik, cik_attribution = member_cik, "verified_member"
    elif member_cik and filing_cik:
        cik, cik_attribution = filing_cik, "member_conflict"
    elif filing_cik:
        cik, cik_attribution = filing_cik, "joint_unassigned" if len(registrants) > 1 else "document"
    else:
        cik, cik_attribution = member_cik, "filename" if member_cik else None
    accession = ACCESSION.search(first_field(header, "ACCESSION NUMBER", "ACCESSION-NUMBER") or name)
    candidates = (form, first_field(header, "CONFORMED SUBMISSION TYPE", "TYPE"), inline_fact(cover, "DocumentType"), fields.get("form"))
    detected = next((value for value in candidates if value and FORM_CODE.fullmatch(value)), None)
    return {
        "cik": cik,
        "member_cik": member_cik,
        "filing_cik": filing_cik,
        "registrant_ciks": registrants,
        "cik_attribution": cik_attribution,
        "accession_number": "-".join(accession.groups()) if accession else None,
        "form": detected.strip().upper() if detected else None,
        "period_of_report": (iso_date(first_field(header, "CONFORMED PERIOD OF REPORT", "PERIOD"))
                             or iso_date(inline_fact(cover, "DocumentPeriodEndDate")) or iso_date(fields.get("period"))),
        "filing_date": iso_date(first_field(header, "FILED AS OF DATE", "FILING-DATE")) or iso_date(fields.get("filed")),
    }


def is_annual_form(value):
    return normalize_form(value).removesuffix("/A") in FORM_FAMILY
