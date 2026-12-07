from pathlib import Path
import tempfile
import unittest

from copyist import pagenumbers, pipeline, project as proj, tesseract
from tests.fakes import StubSettings
from tests.helpers import page

HAVE_TESSERACT = bool(tesseract.find_tesseract())
BODY = ["Minutes of the Library Committee", "The committee met on Tuesday and agreed",
        "to purchase new shelving for the reading room.", "1. Shelving", "2. Lighting", "3. Heating"]


def numbered(number_text, where="bottom"):
    from PIL import Image, ImageDraw, ImageFont
    font = ImageFont.load_default(size=34)
    image = Image.new("RGB", (1400, 1900), "white")
    draw = ImageDraw.Draw(image)
    for i, line in enumerate(BODY):
        draw.text((120, 300 + i * 70), line, fill="black", font=font)
    if number_text:
        draw.text((680, 1750 if where == "bottom" else 90), number_text, fill="black", font=font)
    return image


class Text(unittest.TestCase):
    def test_from_text(self):
        self.assertEqual(pagenumbers.from_text("Body text\n\n- 14 -"), "14")
        self.assertEqual(pagenumbers.from_text("Page 3\nBody"), "3")
        self.assertEqual(pagenumbers.from_text("第5页\n正文"), "5")
        self.assertIsNone(pagenumbers.from_text("1. Shelving\nBody\nmore\n2. Lighting\nend"))
        self.assertIsNone(pagenumbers.from_text("In 1923 the committee met"))
        self.assertEqual(pagenumbers.from_text("EIGHTEENTH ANNUAL REPORT 9\n\nfact that all"), "9")
        self.assertEqual(pagenumbers.from_text("10 BUREAU OF SCIENCE\nbody"), "10")
        self.assertIsNone(pagenumbers.from_text("1 The committee met on Tuesday\nbody"))
        self.assertIsNone(pagenumbers.from_text("Act No. 2785\nbody"))

    def test_number_line(self):
        self.assertEqual(pagenumbers.number_line("-12-"), ("12", "styled"))
        self.assertEqual(pagenumbers.number_line("p.7"), ("7", "explicit"))
        self.assertEqual(pagenumbers.number_line("23"), ("23", "bare"))
        self.assertIsNone(pagenumbers.number_line("1965a"))

    def test_suggestion(self):
        unsure = {"status": "uncertain", "candidates": [{"value": "8"}]}
        self.assertEqual(pagenumbers.suggestion(unsure, None), ("8", False))
        self.assertEqual(pagenumbers.suggestion(unsure, "8"), ("8", True))
        self.assertEqual(pagenumbers.suggestion({"status": "not_found", "candidates": []}, "9"), ("9", False))
        self.assertEqual(pagenumbers.suggestion(None, None), (None, False))

    def test_sequence_issues(self):
        rows = [{"id": "a", "page_number": "1"}, {"id": "b", "page_number": "2"}, {"id": "c", "page_number": "4"},
                {"id": "d", "page_number": "4"}, {"id": "e", "page_number": None}, {"id": "f", "page_number": "1"},
                {"id": "g", "page_number": "3", "reference": "X"}, {"id": "h", "page_number": "4", "reference": "X"}]
        issues = pagenumbers.sequence_issues(rows)
        self.assertEqual([(i["kind"], i["id"]) for i in issues], [("gap", "c"), ("repeat", "d")])
        self.assertEqual(issues[0]["missing"], [3, 3])


@unittest.skipUnless(HAVE_TESSERACT, "Tesseract is not installed")
class Detect(unittest.TestCase):
    def test_explicit_number_is_clear(self):
        result = pagenumbers.detect(numbered("p. 7", "top"))
        self.assertEqual(result["status"], "candidate")
        self.assertEqual(result["candidates"][0]["value"], "7")

    def test_bare_and_dashed_numbers_are_never_misread(self):
        # How sure Tesseract is of a lone number varies between versions (Ubuntu's older build often
        # declines), so finding nothing is allowed; reading the wrong number is not.
        for text, value in (("23", "23"), ("- 12 -", "12")):
            result = pagenumbers.detect(numbered(text))
            if result["status"] != "not_found":
                self.assertEqual(result["candidates"][0]["value"], value)

    def test_list_numbers_are_not_page_numbers(self):
        self.assertEqual(pagenumbers.detect(numbered(None))["status"], "not_found")


class Project(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        for name in ("a.jpg", "b.jpg", "c.jpg"):
            page(self.root / name)
        self.p = proj.Project(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def test_confirm_clear_and_front_matter(self):
        self.p.write_md("a.jpg", "text", {"status": "draft"})
        self.p.set_page_numbers({"a.jpg": "12", "b.jpg": "xiv"})
        self.assertEqual(self.p.read_md("a.jpg")["fields"]["page_number"], "12")
        self.assertEqual(self.p.summary(self.p.item("b.jpg"))["page_number"], "xiv")
        self.p.set_page_numbers({"a.jpg": ""})
        self.assertNotIn("page_number", self.p.read_md("a.jpg")["fields"])
        with self.assertRaises(ValueError):
            self.p.set_page_numbers({"a.jpg": "<script>"})

    def test_accept_clear_suggestions_and_issues(self):
        for item_id, value, clear in (("a.jpg", "1", True), ("b.jpg", "3", True), ("c.jpg", "4", False)):
            self.p.write_sidecar(item_id, {"id": item_id, "page_number": {"suggested": value, "clear": clear}})
        issues = self.p.page_issues()
        self.assertEqual([(i["kind"], i["id"]) for i in issues], [("gap", "b.jpg")])
        self.assertEqual(self.p.accept_clear_page_numbers(), 2)
        self.assertEqual(set(self.p.page_numbers()), {"a.jpg", "b.jpg"})
        self.assertEqual(self.p.summary(self.p.item("c.jpg"))["page_number_suggested"], "4")


@unittest.skipUnless(HAVE_TESSERACT, "Tesseract is not installed")
class Pipeline(unittest.TestCase):
    def test_pipeline_records_suggestion_and_witness(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            numbered("p. 7", "top").save(root / "a.png")
            p = proj.Project(root)
            pipeline.process(p, "a.png", StubSettings(mode="tesseract", languages=["eng"]), mode="tesseract")
            side = p.read_sidecar("a.png")["page_number"]
            self.assertEqual((side["suggested"], side["clear"]), ("7", True))
            self.assertTrue((p.meta / "witness" / side["detected"]["candidates"][0]["witness"]).is_file())
            off = StubSettings(mode="tesseract", languages=["eng"], detect_page_numbers=False)
            pipeline.process(p, "a.png", off, mode="tesseract")
            self.assertIsNone(p.read_sidecar("a.png")["page_number"]["detected"])


if __name__ == "__main__":
    unittest.main()
