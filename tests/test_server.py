from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
import urllib.error
from urllib.parse import quote
import urllib.request

from copyist import config, server, tesseract
from tests.helpers import page


class Server(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name) / "photos"
        page(cls.root / "a.jpg")
        page(cls.root / "b.jpg")
        cls.settings = config.Settings(Path(cls.tmp.name) / "config")
        cls.settings.update({"mode": "tesseract", "api_key": "sk-secret-value"})
        cls.app = server.App(cls.settings)
        holder = {"port": 0}
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.handler_for(cls.app, holder))
        holder["port"] = cls.httpd.server_address[1]
        cls.base = f"http://127.0.0.1:{holder['port']}"
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.cookie = f"{server.COOKIE}={cls.app.token}"
        cls.src = quote(str(cls.root), safe="")

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.tmp.cleanup()

    def call(self, path, body=None, *, cookie=True, host=None, content_type="application/json"):
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(self.base + path, data=data, method="POST" if body is not None else "GET")
        if cookie:
            request.add_header("Cookie", self.cookie)
        if host:
            request.add_header("Host", host)
        if body is not None:
            request.add_header("Content-Type", content_type)
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                raw = response.read()
                return response.status, (json.loads(raw) if response.headers.get_content_type() == "application/json" else raw)
        except urllib.error.HTTPError as error:
            with error:
                return error.code, json.loads(error.read() or b"{}")

    def test_index_sets_cookie(self):
        with urllib.request.urlopen(self.base + "/") as response:
            self.assertIn(server.COOKIE, response.headers["Set-Cookie"])
            self.assertIn("SameSite=Strict", response.headers["Set-Cookie"])
            self.assertIn("script-src 'self'", response.headers["Content-Security-Policy"])

    def test_guards(self):
        self.assertEqual(self.call("/api/state", cookie=False)[0], 401)
        self.assertEqual(self.call("/api/state", host="attacker.example")[0], 403)
        self.assertEqual(self.call("/api/run/stop", {}, content_type="text/plain")[0], 415)
        self.assertEqual(self.call("/api/project?source=" + quote("/etc"))[0], 404)

    def test_key_never_returned(self):
        status, state = self.call("/api/state")
        self.assertEqual(status, 200)
        self.assertNotIn("sk-secret-value", json.dumps(state))
        self.assertTrue(state["settings"]["api_key_set"])

    def test_open_read_check_flow(self):
        status, view = self.call("/api/project/open", {"source": str(self.root)})
        self.assertEqual(status, 200)
        self.assertEqual(view["counts"]["new"], 2)
        status, data = self.call(f"/media/image?source={self.src}&id=../../config/settings.json")
        self.assertEqual(status, 404)
        status, raw = self.call(f"/media/image?source={self.src}&id=a.jpg&size=300")
        self.assertEqual(status, 200)
        self.assertEqual(raw[:2], b"\xff\xd8")
        if not tesseract.find_tesseract():
            self.skipTest("Tesseract is not installed")
        status, run = self.call("/api/run", {"source": str(self.root), "ids": ["a.jpg", "b.jpg"], "mode": "tesseract"})
        self.assertEqual(status, 200, run)
        for _ in range(240):
            state = self.call("/api/run")[1]["run"]
            if state["state"] == "finished":
                break
            time.sleep(0.5)
        self.assertEqual(state["done"], 2)
        item = self.call(f"/api/item?source={self.src}&id=a.jpg")[1]
        self.assertIn("Committee", item["body"])
        self.assertEqual([c["label"] for c in item["reference_candidates"]], ["MS/12/3", "FO 371/12345"])
        saved = self.call("/api/item/save", {"source": str(self.root), "id": "a.jpg", "body": "Fixed", "status": "checked"})[1]
        self.assertEqual(saved["summary"]["status"], "checked")
        ref = self.call("/api/item/reference", {"source": str(self.root), "id": "a.jpg", "reference": "MS/12/3", "forward": True})[1]
        self.assertEqual(ref["reference"]["state"], "confirmed")
        self.assertEqual(self.call(f"/api/item?source={self.src}&id=b.jpg")[1]["reference"]["state"], "inherited")
        export = self.call("/api/export", {"source": str(self.root), "format": "csv"})[1]
        status, raw = self.call(f"/media/export?source={self.src}&name={export['name']}")
        self.assertEqual(status, 200)
        self.assertIn(b"MS/12/3", raw)
        self.assertEqual(self.call(f"/media/export?source={self.src}&name=../a.md")[0], 404)

    def test_model_mode_needs_a_model(self):
        self.call("/api/project/open", {"source": str(self.root)})
        status, data = self.call("/api/run", {"source": str(self.root), "ids": ["a.jpg"], "mode": "model"})
        self.assertEqual(status, 400)
        self.assertIn("Settings", data["error"])

    def test_reference_pattern_check(self):
        status, data = self.call("/api/references/test", {"text": "J001-002-0034", "patterns": "J\\d{3}-\\d{3}-\\d{4}"})
        self.assertEqual([r["label"] for r in data["references"]], ["J001-002-0034"])
        self.assertEqual(self.call("/api/references/test", {"text": "x", "patterns": "(bad"})[0], 400)


if __name__ == "__main__":
    unittest.main()
