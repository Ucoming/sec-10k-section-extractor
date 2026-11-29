import unittest

from tenk_extractor import core, native


class NativeBoundaries(unittest.TestCase):
    def test_divider_titles_preserve_body_across_verified_running_header(self):
        for page,interruption,expected in ((15,"",True),(17,"",False),
                (15,"Item 1B. | Unresolved Staff Comments\nA second registrant reports staff comments.\n",False)):
            with self.subTest(page=page,interruption=interruption):
                captions = {"1B":"Unresolved Staff Comments","1C":"Cybersecurity","2":"Properties"}
                text = "TABLE OF CONTENTS\n" + "".join(f"Item {i}. {title}\n" for i,title in captions.items())
                links = [(text.index(f"Item {i}."),i,f"Item {i}. {title}") for i,title in captions.items()]
                text += ("cover text " * 65) + "\nIssuer | 2025 Form 10-K 14\nTABLE OF CONTENTS\n"
                text += "ITEM 1B | Unresolved Staff Comments\n"
                anchors = {"1B":len(text)}
                text += "Item 1B. | Unresolved Staff Comments\nNone.\n"
                anchors["1C"] = len(text)
                text += "Item 1C. | Cybersecurity\nWe assess risks to our networks and to our suppliers.\n"
                text += f"Issuer | 2025 Form 10-K {page}\nTABLE OF CONTENTS\nITEM 1B | Unresolved Staff Comments\n"
                text += interruption + "The board monitors progress throughout the year.\n"
                anchors["2"] = len(text)
                text += "Item 2. | Properties\nOur principal facilities include distribution and manufacturing sites.\n"
                output = {"1C":{"status":"unextracted","reason":"unverified_boundaries"}}
                native.linked_pipe_sections(text,anchors,links,output,list(core.headings(text)))
                if expected:
                    self.assertEqual(output["1C"]["offsets"],[anchors["1C"],anchors["2"]])
                    self.assertEqual(output["1C"]["text"],core.clean_block(text[anchors["1C"]:anchors["2"]]))
                    self.assertIn("ITEM 1B | Unresolved Staff Comments",output["1C"]["text"])
                    self.assertNotIn("Unresolved Staff Comments",output["1C"]["cleaned_text"])
                    self.assertNotIn("Issuer |",output["1C"]["cleaned_text"])
                    self.assertIn("The board monitors progress",output["1C"]["cleaned_text"])
                else:
                    self.assertEqual(output["1C"]["status"], "unextracted")

    def test_repeated_part_headers_do_not_end_risk_factors(self):
        text = (
            "Item 1. Business\nItem 1A. Risk Factors\nItem 2. Properties\n"
            + "cover information " * 40
            + "\nItem 1. BUSINESS\nThe group sells home and vehicle insurance policies.\n"
            "Item 1A. RISK FACTORS\nOur liquidity exposure depends on the\n"
            "19\nPart I - Item 1A. Risk Factors\nsize of the lending portfolio. We assess funding risk quarterly.\n"
            "20\nPart I - Item 1A. Risk Factors\nThe final disclosure concerns funding.\n"
            "Item 2. PROPERTIES\nThe company owns several offices."
        )
        anchors = {item: text.index(f"Item {item}. {caption}") for item, caption in
                   (("1", "BUSINESS"), ("1A", "RISK FACTORS"), ("2", "PROPERTIES"))}
        links = [(text.index(label), item, label) for item, label in
                 (("1", "Item 1. Business"), ("1A", "Item 1A. Risk Factors"), ("2", "Item 2. Properties"))]
        output = {"1A": {"status": "unextracted", "reason": "unverified_boundaries"}}
        native.infer_sections(text, anchors, links, output, list(core.headings(text)))
        self.assertEqual(output["1A"]["method"], "source_running_headers")
        self.assertEqual(output["1A"]["text"], core.clean_block(text[anchors["1A"]:anchors["2"]]))

    def test_index_page_ranges_and_bare_numbered_rows(self):
        for prefix in ("", "ITEM "):
            with self.subTest(prefix=prefix):
                rows = [("1", "Business", "1 – 9"), ("1A", "Risk Factors", "9 – 16"),
                        ("1B", "Unresolved Staff Comments", "16"), ("2", "Properties", "16 – 17"),
                        ("3", "Legal Proceedings", "17"), ("4", "Mine Safety Disclosures", "18"),
                        ("6", "Selected Financial Data", "19")]
                text = "INDEX TO FORM 10-K\nPage\n" + "".join(
                    f"{prefix}{item}. {caption}\n{page}\n" for item, caption, page in rows
                ) + "Item 1. Business\nCompany operations span a large geographic region.\n"
                headings = list(core.headings(text))
                index = native.indexed_page_columns(text, headings)
                self.assertTrue(any(h.item == "1B" for h in index))
                self.assertNotIn(headings[-1], index)

    def test_two_registrants_with_same_title_remain_under_review(self):
        text = (
            "Item 1. BUSINESS\nWe develop and sell household products at retail.\n"
            "Item 1A. Risk Factors\nOne company's risk.\n"
            "Item 1. BUSINESS\nWe manufacture and distribute other products to wholesalers.\n"
            "Item 1A. Risk Factors\nAnother company's risk."
        )
        output = {"1": {"status": "unextracted", "reason": "unverified_boundaries"}}
        native.infer_sections(text, {}, [], output, list(core.headings(text)))
        self.assertEqual(output["1"], {"status": "unextracted", "reason": "unverified_boundaries"})

    def test_title_only_rejects_empty_section_and_preserves_declaration(self):
        self.assertTrue(native.title_only({"status": "extracted", "text": "Item 1B. Unresolved Staff Comments"}, "1B"))
        self.assertFalse(native.title_only({"status": "none", "text": "Item 1B. Unresolved Staff Comments\nNone."}, "1B"))

    def test_cover_note_list_and_separate_registrant_chapters(self):
        captions = {"5": "Market for Common Equity", "6": "Selected Financial Data",
                    "7": "Management's Discussion and Analysis", "8": "Financial Statements"}
        note = "EXPLANATORY NOTE\nInformation for the two registrants is separated as set forth below:\n"
        cover = "".join(f"•\nItem {item}. {caption};\n" for item, caption in captions.items())
        index = "".join(f"Item {item}. {caption}\n{page}\n" for page, (item, caption) in enumerate(captions.items(), 1))
        for repeat in ("", "Item 7. Management's Discussion and Analysis\nAnother registrant reports its own earnings.\n"):
            with self.subTest(two_registrants=bool(repeat)):
                text = note + cover + "TABLE OF CONTENTS\n" + index + ("notice " * 100) + "\n"
                anchors, links = {}, []
                for item, caption in captions.items():
                    label = f"Item {item}. {caption}"
                    anchors[item] = len(text)
                    links.append((text.index(label, len(note + cover)), item, label))
                    text += label + "\nWe report material changes to operations and cash balances.\n"
                    if item == "7":
                        text += repeat
                headings = list(core.headings(text))
                output = {"7": {"status": "unextracted", "reason": "unverified_boundaries"}}
                native.infer_sections(text, anchors, links, output, headings)
                if repeat:
                    self.assertEqual(output["7"]["status"], "unextracted")
                else:
                    self.assertEqual(output["7"]["offsets"], [anchors["7"], anchors["8"]])


if __name__ == "__main__":
    unittest.main()
