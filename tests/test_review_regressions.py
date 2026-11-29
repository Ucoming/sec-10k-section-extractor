import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from tenk_extractor.__main__ import extract_entry
from tenk_extractor.core import explicit_status, extract, primary_document, render, clean_block


EXAMPLE = b"""<html><body>
<h2>Part I Item 1&#151; Business</h2><p>We make tools.</p>
<h2>Item 1A&#150; Risk Factors</h2><p>We face risks.</p>
<table><tr><td>42</td></tr></table><p>Known metrics</p><p>21</p><p>Table of Contents</p>
<h2>Item 1B. Unresolved Staff Comments</h2><p>None.</p>
<h2>Item 1C. Cybersecurity</h2>
<p>None of the incidents were material. We monitor our systems.</p>
<h2>Item 2. Properties</h2><p>We occupy a factory.</p>
<h2>Part II: Items 7 and 7A. Management&#8217;s Discussion &amp; Analysis</h2>
<p>Our sales rose. &#149; Volume improved.</p>
<h2>Item 8. Financial Statements</h2><p>The notes appear here.</p>
</body></html>"""


def document(form, payload=EXAMPLE, sequence=1):
    return (f"<DOCUMENT>\n<TYPE>{form}\n<SEQUENCE>{sequence}\n<TEXT>\n".encode()
            + payload + b"\n</TEXT>\n</DOCUMENT>\n")


class ReviewRegressions(unittest.TestCase):
    def test_matching_glued_headings_and_wrapped_cyber_reference(self):
        raw = b"""<html><body>
        <div>Item 1BUSINESS</div><p>We sell hardware.</p>
        <p>Our filing describes risks in Item</p><p>1C. Cybersecurity to this Form 10-K.</p>
        <div>Item 1ARISK FACTORS</div><p>Revenue can vary.</p>
        <div>Item 1BUNRESOLVED STAFF COMMENTS</div><p>None.</p>
        <div>Item 1CCYBERSECURITY</div><p>Our team manages information security.</p>
        <div>Item 2PROPERTIES</div><p>We lease a factory.</p>
        <div>Part II</div>
        <div>Item 7MANAGEMENT'S DISCUSSIONANDANALYSIS</div><p>Sales improved.</p>
        <div>Item 7AQUANTITATIVE AND QUALITATIVE DISCLOSURES ABOUT MARKET RISK</div><p>Not applicable.</p>
        </body></html>"""
        _, sections = extract(raw)
        self.assertTrue(sections["1"]["text"].endswith("1C. Cybersecurity to this Form 10-K."))
        self.assertTrue(sections["1C"]["text"].endswith("Our team manages information security."))
        self.assertTrue(sections["7"]["text"].endswith("Sales improved."))

    def test_running_part_labels_do_not_truncate_a_section(self):
        filing = b"""<html><body><div>Part I</div>
        <h2>Items 1 and 2. Business and Properties</h2><p>Business text begins here.</p>
        <div>1</div><div>Table of Contents</div><div>Part I</div><p>The first continuation.</p>
        <div>2</div><div>Table of Contents</div><div>Part I</div><p>The second continuation.</p>
        <div>3</div><div>Table of Contents</div><div>Part I</div><p>The last continuation.</p>
        <h2>Item 1A. Risk Factors</h2><p>Material risks.</p>
        <h2>Item 3. Legal Proceedings</h2><p>None.</p></body></html>"""
        _, sections = extract(filing)
        self.assertTrue(sections["1"]["text"].endswith("The last continuation."))
        self.assertEqual(sections["1"]["covered_items"], ["1", "2"])
        self.assertEqual(sections["1A"]["text"], "Item 1A. Risk Factors\nMaterial risks.")

    def test_unrelated_legacy_item_1c_ends_the_staff_statement(self):
        filing = b"""<html><body>
        <h2>Item 1. Business</h2><p>Manufacturing operations.</p>
        <h2>Item 1B. Unresolved Staff Comments</h2><p>None.</p>
        <h2>Item 1C. Information About Our Executive Officers</h2><p>Officer profiles.</p>
        <h2>Item 2. Properties</h2><p>Leased offices.</p></body></html>"""
        _, sections = extract(filing)
        self.assertEqual(sections["1B"]["text"], "Item 1B. Unresolved Staff Comments\nNone.")
        self.assertEqual(sections["1B"]["status"], "none")
        self.assertEqual(sections["1C"]["status"], "absent")

    def test_shifted_mda_numbering_requires_both_index_and_body(self):
        index = (b"<div>Item 6. Management's Discussion and Analysis</div><div>4</div>"
                 b"<div>Item 6A. Quantitative and Qualitative Disclosures About Market Risk</div><div>9</div>"
                 b"<div>Item 7. Financial Statements</div><div>10</div>")
        business = b"<h2>Item 1. Business</h2><p>" + b"Company information. " * 40 + b"</p>"
        body = (b"<h2>Item 6. Management's Discussion and Analysis</h2><p>"
                + b"Operating results for our business are discussed below. " * 9
                + b"</p><h2>Item 6A. Quantitative and Qualitative Disclosures About Market Risk</h2>"
                b"<p>Not required.</p><h2>Item 7. Financial Statements</h2><p>Balance sheet.</p>")
        raw = b"<html><body>" + index + business + body + b"</body></html>"
        result = extract(raw)[1]["7"]
        self.assertEqual(result["printed_item"], "6")
        self.assertEqual(result["status"], "extracted")
        self.assertNotIn("Item 6A", result["text"])
        blank = extract(b"<html><body>" + business + body + b"</body></html>")[1]["7"]
        self.assertEqual(blank["status"], "unextracted")
        self.assertNotIn("text", blank)

    def test_default_production_entry_renders_once_and_returns_source_slices(self):
        with patch("tenk_extractor.core.render", wraps=render) as renderer:
            filing = extract_entry(EXAMPLE, include_rendered=True)
        renderer.assert_called_once()
        self.assertEqual(filing["fallback_errors"], {})
        for record in filing["sections"].values():
            start, end = record["offsets"]
            self.assertEqual(record["text"], clean_block(filing["rendered_text"][start:end]))

    def test_headings_encoding_and_complete_text(self):
        _, sections = extract(EXAMPLE)
        self.assertEqual(sections["1"]["text"], "Item 1\u2014 Business\nWe make tools.")
        self.assertEqual(sections["1A"]["text"],
                         "Item 1A\u2013 Risk Factors\nWe face risks.\n42\nKnown metrics\n21\nTable of Contents")
        self.assertEqual(sections["1A"]["cleaned_text"],
                         "Item 1A\u2013 Risk Factors\nWe face risks.\n42\nKnown metrics")
        self.assertEqual(sections["1B"]["status"], "none")
        self.assertEqual(sections["1C"]["status"], "extracted")
        self.assertEqual(sections["1C"]["text"],
                         "Item 1C. Cybersecurity\nNone of the incidents were material. We monitor our systems.")
        self.assertEqual(sections["7"]["covered_items"], ["7", "7A"])
        self.assertEqual(sections["7"]["text"],
                         "Items 7 and 7A. Management\u2019s Discussion & Analysis\nOur sales rose. \u2022 Volume improved.")

    def test_text_entities_and_combined_business(self):
        raw = (b'PART I\nItems 1 and 2&#151; Business and Properties\nThis is a body.\n'
               b'Item 3. Legal Proceedings\nPending.\nPART II\nItem 7. Management\x92s Discussion & Analysis\n'
               b'Sales grew.\nItem 8. Financial Statements\nAppendix.')
        _, sections = extract(raw)
        self.assertEqual(sections["1"]["covered_items"], ["1", "2"])
        self.assertEqual(sections["1"]["text"], "Items 1 and 2\u2014 Business and Properties\nThis is a body.")
        self.assertEqual(sections["7"]["text"], "Item 7. Management\u2019s Discussion & Analysis\nSales grew.")

    def test_compact_part_heading(self):
        formatted = EXAMPLE.replace(b"Part I Item 1", b"Part I&#151;Item 1")
        _, sections = extract(formatted)
        self.assertEqual(sections["1"]["text"], "Item 1\u2014 Business\nWe make tools.")

    def test_market_risk_ampersand_ends_mdna(self):
        for title in ("Item 7A. QUANTITATIVE &amp; QUALITATIVE DISCLOSURES ABOUT MARKET RISK",
                      "Item 7A. Quantitative&amp;Qualitative Disclosures About Market Risk",
                      "Item 7B. Qualitative &amp; Quantitative Disclosures About Market Risk"):
            with self.subTest(title=title):
                filing = (f"<html><body><h2>Item 7. Management's Discussion and Analysis</h2>"
                          f"<p>Sales grew.</p><h2>{title}</h2><p>Not applicable.</p>"
                          f"<h2>Item 8. Financial Statements</h2></body></html>").encode()
                _, sections = extract(filing)
                self.assertEqual(sections["7"]["status"], "extracted")
                self.assertEqual(sections["7"]["text"], "Item 7. Management's Discussion and Analysis\nSales grew.")

    def test_short_declarations_and_narrative_guards(self):
        staff = "Item 1B. Unresolved Staff Comments\n"
        mdna = "Item 7. Management's Discussion and Analysis\n"
        checks = {
            "none": [staff + body for body in (
                "We have no unresolved staff comments.", "The Company has no unresolved staff comments.",
                "There are no unresolved comments from the SEC staff.",
                "The Corporation has no unresolved staff comments.",
                "We have not received any written comments from the Commission staff that remain unresolved.",
                "There are no unresolved comments from the staff of the Securities and Exchange Commission "
                "as of the date of this Annual Report on Form 10-K.",
                "Neither Pinnacle West nor APS has received written comments regarding its periodic or current reports "
                "from the SEC staff that were issued 180 days or more preceding the end of its 2024 fiscal year and that remain unresolved.",
                "There are no unresolved written comments that were received from the SEC staff 180 days or more before "
                "the end of our fiscal year relating to our periodic or current reports under the Securities Exchange Act of 1934.",
                "Con Edison\nCon Edison has no unresolved comments from the SEC staff.\nCECONY\n"
                "CECONY has no unresolved comments from the SEC staff.",
                "None.\n31\nCYBERSECURITY",
            )],
            "incorporated_by_reference": [mdna + body for body in (
                "Reference is made to the Annual Report, which is incorporated herein by reference.",
                "Incorporated by reference to pages 12 through 40 of the 2004 Annual Report.",
                "Pages 12 through 40 of the Annual Report are incorporated herein by reference.",
                "The Registrant's Annual Report is incorporated herein by reference (see Exhibit 13).",
            )],
            "extracted": [
                staff + "We have no unresolved staff comments. We responded to two requests this year.",
                staff + "Con Edison\nCon Edison has no unresolved comments from the SEC staff.\nCECONY\n"
                "CECONY is responding to an unresolved comment about the filing.",
                mdna + "Discussion in the Annual Report is incorporated by reference. Revenue rose 5%.",
                mdna + "Demand was strong. See the Annual Report incorporated herein by reference.",
                "Item 1C. Cybersecurity\nNone of the incidents were material. We monitor our systems.",
            ],
        }
        for expected, cases in checks.items():
            for filing in cases:
                with self.subTest(filing=filing):
                    self.assertEqual(explicit_status(filing), expected)

    def test_item_1b_footer_and_smaller_company_statements(self):
        header = "Item 1B. Unresolved Staff Comments\n"
        for body, expected in (
            ("None.\n29\nTable of Content", "none"),
            ("None.\nTable of Content", "extracted"),
            ("None.\n29\nTable of Content was revised.", "extracted"),
            ("Not applicable for smaller reporting companies.", "not_applicable"),
            ("Not applicable for smaller reporting companies. The SEC asked us about liquidity.", "extracted"),
        ):
            with self.subTest(body=body):
                self.assertEqual(explicit_status(header + body), expected)

    def test_toc_declaration_bounds_and_body_priority(self):
        prefix = (b'Table of Contents\nItem 1. Business\n1\nItem 1A. Risk Factors\n6\n'
                  b'Item 1B. Unresolved Staff Comments\nN/A\nItem 1C. Cybersecurity\n9\nItem 2. Properties\n11\n'
                  b'Item 3. Legal Proceedings\n12\nPART I\nItem 1. Business\nWe manufacture tools.\n'
                  b'Item 1A. Risk Factors\nDemand is variable.\n')
        tail = b'Item 1C. Cybersecurity\nOur security committee meets monthly.\nItem 2. Properties\nWe lease the office.'
        _, result = extract(prefix + tail)
        self.assertEqual(result['1B']['status'], 'not_applicable')
        self.assertEqual(result['1B']['method'], 'toc_declaration')
        self.assertEqual(result['1B']['text'], 'Item 1B. Unresolved Staff Comments\nN/A')
        self.assertEqual(result['1A']['text'], 'Item 1A. Risk Factors\nDemand is variable.')
        body = b'Item 1B. Unresolved SEC Staff Comments\nThe SEC asked us to explain our accounting.\n'
        _, result = extract(prefix + body + tail)
        self.assertEqual(result['1B']['status'], 'extracted')
        self.assertEqual(result['1B']['text'], body.decode().strip())
        self.assertEqual(result['1A']['text'], 'Item 1A. Risk Factors\nDemand is variable.')

    def test_forms_and_unknown_reasons(self):
        for form in ("10-K405", "10-KSB", "10-KSB/A", "10-K/A", "10-KT", "10-KT405"):
            with self.subTest(form=form):
                source, sections = extract(document(form))
                self.assertEqual(source.form, form)
                self.assertEqual(sections["7"]["status"], "extracted")
        self.assertEqual(primary_document(document("10-K/A") + document("10-K", sequence=2)).form, "10-K")
        source, sections = extract(document("10-Q"))
        self.assertEqual(source.form, "10-Q")
        self.assertEqual(sections["1"]["reason"], "unsupported_form")
        self.assertEqual(primary_document(document("10-K", sequence=2) + document("10-K", sequence=3)).issue,
                         "ambiguous_main_document")

    def test_cross_reference_index_is_not_body(self):
        raw = (b'Company Overview\nThe main body uses separate titles.\nForm 10-K Cross-Reference Index\n'
               b'Item 1. Business\nGeneral development\nPages 3-5, 18\nItem 1A. Risk Factors\nPages 37-51\n'
               b'Item 1B. Unresolved Staff Comments\nNone\nItem 1C. Cybersecurity\nPage 54\n'
               b'Item 2. Properties\nPages 11, 32\nItem 7. Management\'s Discussion and Analysis\n'
               b'Critical estimates\nPages 34-36, 65-72\nItem 8. Financial Statements\nPages 56-108')
        _, sections = extract(raw)
        for item in ("1", "1A", "1C", "7"):
            self.assertEqual(sections[item], {"status": "unextracted", "reason": "cross_reference_index"})
        self.assertEqual(sections["1B"]["status"], "none")
        self.assertEqual(sections["1B"]["text"], "Item 1B. Unresolved Staff Comments\nNone")

    def test_metadata_from_filing_and_member(self):
        header = (b'ACCESSION NUMBER: 0000123456-25-000123\nCENTRAL INDEX KEY: 0000654321\n'
                  b'CONFORMED PERIOD OF REPORT: 20241231\nFILED AS OF DATE: 20250317\n')
        result = extract_entry(header + document("10-K/A"), [], 5,
                               '0000123000_2023-12-31_Example_10-K_2024-02-01.txt', True)
        self.assertEqual(result["cik"], "0000654321")
        self.assertEqual(result["cik_attribution"], "member_conflict")
        self.assertEqual(result["accession_number"], "0000123456-25-000123")
        self.assertEqual(result["period_of_report"], "2024-12-31")
        self.assertEqual(result["filing_date"], "2025-03-17")
        self.assertEqual(result["form"], "10-K/A")
        self.assertIn("The notes appear here.", result["rendered_text"])
        plain = extract_entry(EXAMPLE, [], 5, '0000123000_2023-12-31_Example_10-K_2024-02-01.html')
        self.assertEqual(plain["form"], "10-K")
        self.assertEqual(plain["period_of_report"], "2023-12-31")
        self.assertIsNone(plain["accession_number"])

    def test_joint_filing_cik_attribution(self):
        facts = (b'<ix:header><ix:hidden>'
                 b'<ix:nonNumeric name="dei:EntityCentralIndexKey">0001326160</ix:nonNumeric>'
                 b'<ix:nonNumeric name="dei:EntityCentralIndexKey">0000017797</ix:nonNumeric>'
                 b'<ix:nonNumeric name="dei:EntityCentralIndexKey">20290</ix:nonNumeric>'
                 b'</ix:hidden></ix:header>')
        original = EXAMPLE.replace(b'<body>', b'<body>' + facts)
        for cik in ('0000017797', '0000020290'):
            member = f'{cik}_2024-12-31_None_Example_10-K_2025-02-27.html'
            row = extract_entry(original, [], 5, member)
            self.assertEqual(row['cik'], cik)
            self.assertEqual(row['member_cik'], cik)
            self.assertEqual(row['filing_cik'], '0001326160')
            self.assertEqual(row['cik_attribution'], 'verified_member')
            self.assertEqual(row['registrant_ciks'], ['0001326160', '0000017797', '0000020290'])
        self.assertEqual(extract_entry(original, [], 5)['cik_attribution'], 'joint_unassigned')

    def test_body_type_line_is_not_a_filing_form(self):
        body = b"Item 1. Business\nWe sell tools.\nItem 2. Properties\nType: Leased\n"
        path = "0001045810_2025-01-26_NVDA_NVIDIA_10-K_2025-02-26.txt"
        for name in (path, None):
            row = extract_entry(body, [], 5, name)
            self.assertEqual(row["sections"]["1"]["status"], "extracted")
            self.assertEqual(row["form"], "10-K" if name else None)
        unsupported = extract_entry(b"<SEC-HEADER>\nCONFORMED SUBMISSION TYPE: 10-Q\n</SEC-HEADER>\n" + body, [], 5)
        self.assertEqual(unsupported["sections"]["1"]["reason"], "unsupported_form")

    def test_single_file_summary_and_status_only(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            filing = root / "0001045810_2025-01-26_NVDA_NVIDIA_10-K_2025-02-26.txt"
            filing.write_bytes(b"Item 1. Business\nOur main activity.\nItem 2. Properties\nLeased site.")
            output, summary = root / "out.jsonl", root / "summary.json"
            subprocess.run([sys.executable, "-B", "-m", "tenk_extractor", str(filing), "--output", str(output),
                            "--summary", str(summary), "--status-only", "--engines"], check=True, capture_output=True)
            row = json.loads(output.read_text(encoding="utf-8"))
            self.assertNotIn("text", row["sections"]["1"])
            self.assertNotIn("cleaned_text", row["sections"]["1"])
            report = json.loads(summary.read_text(encoding="utf-8"))
            self.assertEqual(list(report), ["2025"])
            self.assertEqual(report["2025"]["unextracted_reasons"]["7"], {"unverified_boundaries": 1})

    def test_cli_resume_parallel_and_summary(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            archive, output, summary = (root / name for name in ("2024_filings.zip", "out.jsonl", "summary.json"))
            with ZipFile(archive, "w") as zip_file:
                for member in ("first.htm", "second.htm", "third.htm"):
                    zip_file.writestr(member, EXAMPLE)
            cmd = [sys.executable, "-B", "-m", "tenk_extractor", str(archive), "--output", str(output)]
            subprocess.run(cmd + ["--limit", "1", "--engines"], check=True, capture_output=True)
            first = output.read_bytes()
            failed = subprocess.run(cmd + ["--resume", "--status-only"], capture_output=True)
            self.assertNotEqual(failed.returncode, 0)
            self.assertEqual(output.read_bytes(), first)
            changed = json.loads(first)
            changed["extractor_version"] = "0.2.4"
            old_version = (json.dumps(changed) + "\n").encode("utf-8")
            output.write_bytes(old_version)
            failed = subprocess.run(cmd + ["--resume"], capture_output=True)
            self.assertNotEqual(failed.returncode, 0)
            self.assertEqual(output.read_bytes(), old_version)
            changed = json.loads(first)
            changed["processing_options"]["code_sha256"] = "0" * 64
            output.write_text(json.dumps(changed) + "\n", encoding="utf-8")
            stale = output.read_bytes()
            failed = subprocess.run(cmd + ["--resume", "--engines"], capture_output=True)
            self.assertNotEqual(failed.returncode, 0)
            self.assertEqual(output.read_bytes(), stale)
            output.write_bytes(first)
            subprocess.run(cmd + ["--resume", "--workers", "2", "--summary", str(summary), "--engines"],
                           check=True, capture_output=True)
            self.assertTrue(output.read_bytes().startswith(first))
            rows = [json.loads(line) for line in output.read_text(encoding="utf-8").splitlines()]
            self.assertEqual([r["member"] for r in rows], ["first.htm", "second.htm", "third.htm"])
            report = json.loads(summary.read_text(encoding="utf-8"))["2024"]
            self.assertEqual(report["files"], 3)
            self.assertEqual(report["section_statuses"]["1B"], {"none": 3})
