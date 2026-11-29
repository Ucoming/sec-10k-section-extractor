import unittest

from tenk_extractor.core import headings
from tenk_extractor.registrant_sections import refine_registrant_sections


CAPTIONS = {"7": "Management's Discussion and Analysis",
            "7A": "Quantitative and Qualitative Disclosures about Market Risk",
            "8": "Financial Statements"}


def joint_filing():
    names = ["Clear River Power Company", "Clear River Transmission Company"]
    text = "Exact name of registrant as specified in its charter\n"
    for i, name in enumerate(names, 1):
        text += f"001-0000{i}\n{name.upper()}\n88-000000{i}\n(An Oregon Corporation)\n"
    links, anchors = [], {}
    for step, (item, title) in enumerate(CAPTIONS.items(), 1):
        text += f"Item {item}. {title}\n"
        for i, name in enumerate(names):
            page = str(10 * i + step)
            text += name + "\n"
            links.append((len(text), f"{item}-{i}", page))
            text += page + "\n"
    for i, name in enumerate(names):
        text += name + "\nFinancial Section\n"
        for item, title in CAPTIONS.items():
            anchors[f"{item}-{i}"] = len(text)
            text += f"Item {item}. {title}\n"
            text += (f"{name} describes actual operating results for the current fiscal year. " * 4) + "\n"
    return text, anchors, links


def run(src, *, issuer="CLEAR RIVER POWER CO", attribution="filename"):
    text, anchors, links = src
    output = {"7": {"status": "unextracted", "reason": "unverified_boundaries"}}
    filename = f"0000070001_2019-12-31_None_{issuer}_10-K_2020-02-24.html" if issuer else None
    refine_registrant_sections(text, anchors, links, output, list(headings(text)), filename,
                               cik_attribution=attribution)
    return output["7"]


class RegistrantSections(unittest.TestCase):
    def test_name_matched_on_cover_and_both_boundaries(self):
        src = joint_filing()
        for i, issuer in enumerate(("CLEAR RIVER POWER CO", "CLEAR RIVER TRANSMISSION CO OR")):
            with self.subTest(issuer=issuer):
                result = run(src, issuer=issuer)
                self.assertEqual(result["offsets"], [src[1][f"7-{i}"], src[1][f"7A-{i}"]])
                self.assertEqual(result["covered_registrants"], [result["registrant"]])

    def test_missing_partial_or_conflicting_identity(self):
        src = joint_filing()
        for name in (None, "CLEAR RIVER", "CLEAR RIVER POWER CO NV"):
            self.assertEqual(run(src, issuer=name)["status"], "unextracted")
        self.assertEqual(run(src, attribution="member_conflict")["status"], "unextracted")

    def test_wrong_chapter_or_missing_closing_link_remains_unresolved(self):
        text, anchors, links = joint_filing()
        # Swapping both links is internally consistent in the index; the
        # actual issuer heading in the destination chapter vetoes that result.
        swapped = dict(anchors)
        swapped["7-0"] = anchors["7-1"]
        swapped["7A-0"] = anchors["7A-1"]
        self.assertEqual(run((text, swapped, links))["status"], "unextracted")
        incomplete = [link for link in links if link[1] != "7A-0"]
        self.assertEqual(run((text, anchors, incomplete))["status"], "unextracted")


if __name__ == "__main__":
    unittest.main()
