from pathlib import Path
import os
import shutil
import tempfile
import unittest
from unittest import mock

from copyist import images, tesseract
from tests.helpers import blank, page


@unittest.skipUnless(tesseract.find_tesseract(), "Tesseract is not installed")
class Recognise(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def read(self, path, lang_override=None, **kw):
        return tesseract.recognise(images.open_image(path), lang=lang_override or "eng", **kw)

    def test_upright_page(self):
        result, _ = self.read(page(self.dir / "a.png"))
        self.assertEqual(result["status"], "draft")
        self.assertIn("Library Committee", result["text"])
        self.assertEqual(result["rotation_clockwise"], 0)

    def test_sideways_page_is_turned(self):
        for turned, expected in ((90, 270), (180, 180), (270, 90)):
            result, oriented = self.read(page(self.dir / f"r{turned}.png", rotate=turned))
            self.assertEqual(result["rotation_clockwise"], expected)
            self.assertIn("Library Committee", result["text"])
            self.assertGreater(oriented.size[0], oriented.size[1])

    def test_tilted_page_is_straightened(self):
        result, _ = self.read(page(self.dir / "tilt.png", tilt=4))
        self.assertAlmostEqual(result["deskew"]["counterclockwise_degrees"], -4, delta=1)

    def test_given_rotation_skips_probes(self):
        result, _ = self.read(page(self.dir / "r.png", rotate=90), rotation=270)
        self.assertEqual(result["orientation_probes"], [])
        self.assertIn("Library Committee", result["text"])

    def test_blank_page_raises(self):
        with self.assertRaises(tesseract.OCRFailure) as ctx:
            self.read(blank(self.dir / "b.png"))
        self.assertEqual(ctx.exception.diagnostics["status"], "empty")

    def test_downloaded_language_folder(self):
        # Pretend a language "zzz" was downloaded: a copy of the English model in Copyist's folder.
        info = tesseract.languages(refresh=True)
        source = Path(info["system_dir"]) / "eng.traineddata"
        with mock.patch.dict(os.environ, {"COPYIST_CONFIG_DIR": str(self.dir / "config")}):
            folder = tesseract.user_tessdata()
            folder.mkdir(parents=True)
            shutil.copyfile(source, folder / "zzz.traineddata")
            self.assertEqual(tesseract.tessdata_args("eng"), [])
            self.assertEqual(tesseract.tessdata_args("eng+zzz"), ["--tessdata-dir", str(folder)])
            self.assertTrue((folder / "eng.traineddata").is_file())  # copied in beside it
            result, _ = self.read(page(self.dir / "z.png"), lang_override="eng+zzz")
            self.assertIn("Library Committee", result["text"])
            with self.assertRaises(RuntimeError):
                tesseract.tessdata_args("eng+notalanguage")
            with self.assertRaises(ValueError):
                tesseract.download_language("../../etc")

    def test_engine_info(self):
        info = tesseract.engine_info()
        self.assertTrue(info["found"])
        self.assertIn("eng", info["languages"])


if __name__ == "__main__":
    unittest.main()
