import unittest

from tenk_extractor.core import ITEMS, clean_block, headings, primary_document, render, section_record
from tenk_extractor.declarations import refine_declarations, refine_staff_record


def pending():
    return {item: {"status": "unextracted", "reason": "unverified_boundaries"} for item in ITEMS}


def staff_status(statement):
    source = f"Item 1B. Unresolved Staff Comments.\n{statement}\nItem 2. Properties\nWe lease two sites."
    start, end = list(headings(source))
    record = section_record(source, start, end.start, "number_and_caption")
    return refine_staff_record(source, record)


class DeclarationRules(unittest.TestCase):
    def test_whole_negative_statement_in_staff_section(self):
        statement = ("We have no unresolved comments with the SEC staff regarding our periodic "
                     "or current reports under the Exchange Act.")
        record = staff_status(statement + "\n-14-")
        self.assertEqual(record["status"], "none")
        self.assertTrue(record["text"].endswith(statement + "\n-14-"))
        self.assertEqual(staff_status(statement + " Another staff comment remains.")["status"], "extracted")
        self.assertEqual(staff_status("Nothing to report.")["status"], "none")
        self.assertEqual(staff_status("Nothing to report on the earlier notice. One comment remains.")["status"],
                         "extracted")

    def test_bullet_and_lettered_omissions_preserve_source_caption(self):
        for intro, marker in [
            ("The following Items have been omitted pursuant to General Instruction J of Form 10-K:",
             ("·", "·", "·")),
            ("The following items have been omitted in accordance with General Instructions J(1) to Form 10-K:",
             ("(A)\n", "(B)\n", "(C)\n")),
            ("The following Items have been omitted pursuant to General Instruction J of Form 10‑K:",
             ("•", "•", "•")),
        ]:
            text = (f"Part I\n{intro}\n{marker[0]} Item 1. Business.\n"
                    f"{marker[1]} Item 1C. Cybersecurity.\n{marker[2]} Item 2. Properties.\n"
                    "Item 1B. Unresolved Staff Comments.\nNone.\nItem 4. Mine Safety Disclosures.\nNone.")
            result = pending()
            refine_declarations(text, result)
            self.assertEqual(result["1"]["status"], "omitted")
            self.assertEqual(result["1C"]["status"], "omitted")
            self.assertEqual(result["1C"]["text"], "Item 1C. Cybersecurity.")
            start, end = result["1C"]["offsets"]
            self.assertEqual(clean_block(text[start:end]), result["1C"]["text"])
            self.assertEqual(result["1B"]["status"], "unextracted")

    def test_omissions_require_an_affirmative_list_and_no_conflicting_body(self):
        rows = "· Item 1. Business.\n· Item 1C. Cybersecurity.\n· Item 2. Properties.\n"
        intro = "The following Items have been omitted pursuant to General Instruction J of Form 10-K:\n"
        for source in [intro.replace("have been omitted", "may be omitted") + rows,
                       intro + rows + "Item 1C. Cybersecurity.\nWe maintain a security team.",
                       intro + "· Item 1. Business.\n· Item 1C. Cybersecurity.\nWe maintain a security team."]:
            output = pending()
            refine_declarations(source, output)
            self.assertEqual(output["1C"]["status"], "unextracted")

    def test_two_captions_share_one_labeled_omission_row(self):
        intro = "The following items have been omitted in accordance with General Instruction J to Form 10-K:"
        source = (intro + "\n(a)\nItem 1, Business\n(b)\nItem 1A, Risk Factors and Item 1C, Cyber Security"
                  "\n(c)\nItem 2, Properties\nItem 1B. Unresolved Staff Comments.\nNot applicable.")
        result = pending()
        refine_declarations(source, result)
        for item, expected in [("1A", "Item 1A, Risk Factors"), ("1C", "Item 1C, Cyber Security")]:
            self.assertEqual(result[item]["status"], "omitted")
            self.assertEqual(result[item]["text"], expected)
            self.assertEqual(source[slice(*result[item]["offsets"])], expected)
        misleading = source.replace("Risk Factors and Item", "Risk Factors mentions Item")
        output = pending()
        refine_declarations(misleading, output)
        self.assertEqual(output["1A"]["status"], "unextracted")
        self.assertEqual(output["1C"]["status"], "unextracted")
        narrative = source.replace("Cyber Security\n", "Cyber Security remain fully disclosed.\n")
        output = pending()
        refine_declarations(narrative, output)
        self.assertEqual(output["1C"]["status"], "unextracted")
        substantive = source + "\nItem 1C, Cyber Security\nThe company reviews information security risks."
        output = pending()
        refine_declarations(substantive, output)
        self.assertEqual(output["1C"]["status"], "unextracted")

    def test_unpunctuated_number_in_a_multi_item_omission_row(self):
        source = ("The following items have been omitted in accordance with General Instruction J(1) to Form 10-K:\n"
                  "(A) Item 1   Business.\n(B) Item 1A   Risk Factors and Item 1C, Cybersecurity.\n"
                  "(C) Item 2   Properties.\nItem 1B. Unresolved Staff Comments.\nNot applicable.")
        output = pending()
        refine_declarations(source, output)
        for item, caption in [("1A", "Item 1A Risk Factors"), ("1C", "Item 1C, Cybersecurity.")]:
            record = output[item]
            self.assertEqual(record["status"], "omitted")
            self.assertEqual(record["text"], caption)
            self.assertEqual(clean_block(source[slice(*record["offsets"])]), caption)

    def test_omission_columns_require_a_matching_html_row_and_complete_captions(self):
        raw = (b"<html><body><p>The following Items have been omitted in accordance with General "
               b"Instruction J to Form 10-K:</p><table><tr><td>Item 1.<br>Item 1A.<br>Item 2.</td>"
               b"<td>Business<br>Risk Factors<br>Properties</td></tr></table>"
               b"<h3>Item 1B. Unresolved Staff Comments.</h3><p>Nothing to report.</p>"
               b"<h3>Item 4. Mine Safety Disclosures.</h3></body></html>")
        source = primary_document(raw)
        text = render(source)[0]
        output = pending()
        staff, closing = [h for h in headings(text) if h.item in {"1B", "4"}]
        output["1B"] = section_record(text, staff, closing.start, "general_instruction_j", omitted=True)
        refine_declarations(text, output, source=source)
        self.assertEqual(output["1B"]["status"], "none")
        self.assertTrue(output["1B"]["text"].endswith("Nothing to report."))
        record = output["1A"]
        self.assertEqual(record["status"], "omitted")
        self.assertNotIn("offsets", record)
        self.assertEqual([text[a:b] for a, b in record["source_spans"]], ["Item 1A.", "Risk Factors"])
        self.assertEqual(record["text"], "Item 1A. Risk Factors")
        for damaged in [raw.replace(b"Risk Factors<br>Properties", b"Properties<br>Risk Factors"),
                        raw.replace(b"<br>Properties", b""),
                        raw.replace(b"<td>Business", b"</tr><tr><td>Business"),
                        raw.replace(b"</body>", b"<h3>Item 1A. Risk Factors.</h3><p>Risk remains.</p></body>")]:
            source = primary_document(damaged)
            output = pending()
            refine_declarations(render(source)[0], output, source=source)
            self.assertEqual(output["1A"]["status"], "unextracted")

    def test_unpaginated_omission_index_with_explicit_body(self):
        source = ("INDEX\nPart I\nItem 1. Business*\nItem 1A. Risk Factors*\n"
                  "Item 1B. Unresolved Staff Comments\nItem 2. Properties*\n"
                  "Item 3. Legal Proceedings*\nPart II\nItem 16. Form 10-K Summary.\n"
                  "* Item is omitted in accordance with General Instruction J to Form 10-K.\n3\n"
                  "Part I\nItem 1B. Unresolved Staff Comments.\nNone.\n"
                  "Item 4. Mine Safety Disclosures.\nNot applicable.")
        output = pending()
        refine_declarations(source, output)
        self.assertEqual(output["1B"]["status"], "none")
        self.assertEqual(output["1B"]["text"], "Item 1B. Unresolved Staff Comments.\nNone.")
        output = pending()
        refine_declarations(source.replace("None.", "None in June. One remains open."), output)
        self.assertEqual(output["1B"]["status"], "unextracted")
        output = pending()
        refine_declarations(source.replace("Comments\nItem 2.", "Comments\nOne open comment.\nItem 2."), output)
        self.assertEqual(output["1B"]["status"], "unextracted")


if __name__ == "__main__":
    unittest.main()
