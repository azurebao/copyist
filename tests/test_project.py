import json
from pathlib import Path
import tempfile
import unittest

from copyist import images, project as proj
from tests.helpers import blank, page


class ProjectFiles(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "photos"
        page(self.root / "a.jpg")
        page(self.root / "a.png")
        page(self.root / "sub" / "IMG_10.jpg")
        page(self.root / "sub" / "IMG_2.jpg")
        blank(self.root / ".hidden" / "x.jpg")
        (self.root / "notes.txt").write_text("not an image")
        self.p = proj.Project(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def test_scan_order_and_skips(self):
        ids = [i["id"] for i in self.p.scan()]
        self.assertEqual(ids, ["a.jpg", "a.png", "sub/IMG_2.jpg", "sub/IMG_10.jpg"])
        self.p.write_md("a.jpg", "text", {"status": "draft"})
        self.assertEqual(len(self.p.scan(refresh=True)), 4)  # the output folder is never scanned

    def test_pdf_pages_are_items(self):
        page(self.root / "book.pdf")
        ids = [i["id"] for i in self.p.scan(refresh=True)]
        self.assertIn("book.pdf#p1", ids)
        self.assertIn("book.pdf#p2", ids)
        image = images.open_image(*self.p.source_file("book.pdf#p2"))
        self.assertGreater(image.size[0], 1000)

    def test_same_stem_gets_separate_files(self):
        first = self.p.write_md("a.jpg", "jpg text", {"status": "draft"})
        second = self.p.write_md("a.png", "png text", {"status": "draft"})
        self.assertEqual(first.name, "a.md")
        self.assertEqual(second.name, "a.png.md")
        self.assertEqual(self.p.read_md("a.jpg")["body"], "jpg text")
        self.assertEqual(self.p.read_md("a.png")["body"], "png text")

    def test_front_matter_round_trip_and_unknown_fields_kept(self):
        path = self.p.write_md("a.jpg", "Line one\n\nLine: two", {"status": "draft", "reference": "MS/1/2"})
        text = path.read_text().replace("---\n\n", 'tags: ["mine"]\n---\n\n', 1)
        path.write_text(text)
        self.p.write_md("a.jpg", "Edited", {"status": "checked"})
        md = self.p.read_md("a.jpg")
        self.assertEqual(md["fields"]["status"], "checked")
        self.assertEqual(md["fields"]["reference"], "MS/1/2")
        self.assertEqual(md["fields"]["tags"], ["mine"])
        self.assertEqual(md["body"], "Edited")

    def test_resolve_refuses_paths_outside(self):
        for bad in ("../x.jpg", "/etc/passwd", "sub/../../x.jpg", "notes.txt", ""):
            with self.assertRaises(ValueError):
                images.resolve(self.root, bad)

    def test_save_marks_checked(self):
        self.p.save("a.jpg", "Hand typed", "checked")
        summary = self.p.summary(self.p.item("a.jpg"))
        self.assertEqual(summary["status"], "checked")
        self.assertTrue(self.p.read_md("a.jpg")["fields"]["checked"])

    def test_reference_forward_stops_at_next_confirmed(self):
        self.p.set_reference("sub/IMG_2.jpg", "MS/9/9")
        self.p.set_reference("a.jpg", "MS/1/1", forward=True)
        refs = self.p.references()
        self.assertEqual(refs["a.png"], {**refs["a.png"], "reference": "MS/1/1", "state": "inherited", "from": "a.jpg"})
        self.assertEqual(refs["sub/IMG_2.jpg"]["reference"], "MS/9/9")
        self.assertNotIn("sub/IMG_10.jpg", refs)
        # Clearing the first page clears what it passed on.
        self.p.set_reference("a.jpg", "")
        self.assertEqual(set(self.p.references()), {"sub/IMG_2.jpg"})

    def test_reference_written_into_existing_transcription(self):
        self.p.write_md("a.png", "text", {"status": "draft"})
        self.p.set_reference("a.jpg", "MS/1/1", forward=True)
        self.assertEqual(self.p.read_md("a.png")["fields"]["reference"], "MS/1/1")

    def test_exports(self):
        self.p.write_md("a.jpg", "Alpha text", {"status": "checked", "reference": "MS/12/2"})
        self.p.write_md("a.png", "Beta text", {"status": "draft"})
        self.p.import_catalogue(b"reference,title,date\nMS/12/1-MS/12/9,Committee minutes,1950\n", "cat.csv")
        for fmt in ("md", "txt", "csv", "json"):
            out = self.p.export(fmt)
            self.assertEqual(out["count"], 2)
            self.assertTrue(Path(out["path"]).is_file())
        rows = json.loads(Path(self.p.export("json", ["checked"])["path"]).read_text())
        self.assertEqual([r["catalogue_title"] for r in rows], ["Committee minutes"])

    def test_search(self):
        self.p.write_md("a.jpg", "The reading room was cold", {"status": "draft"})
        self.assertEqual([r["id"] for r in self.p.search("reading ROOM")], ["a.jpg"])
        self.assertEqual(self.p.search("absent words"), [])

    def test_output_must_differ_from_source(self):
        with self.assertRaises(ValueError):
            proj.Project(self.root, self.root)


if __name__ == "__main__":
    unittest.main()
