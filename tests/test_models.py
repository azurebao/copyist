from pathlib import Path
import tempfile
import unittest

from copyist import llm, pipeline, project as proj, tesseract
from tests.fakes import FakeService, StubSettings
from tests.helpers import blank, page

HAVE_TESSERACT = bool(tesseract.find_tesseract())


class Connectors(unittest.TestCase):
    def setUp(self):
        self.service = FakeService(reply="```markdown\n# Minutes\n\nMS/12/3 agreed.\n```")

    def tearDown(self):
        self.service.close()

    def test_openai_compatible_request(self):
        settings = StubSettings(provider="openai", preset="custom", base_url=self.service.url + "/v1",
                                api_key="sk-test", model="vision-a")
        out = llm.transcribe(settings, b"\xff\xd8jpeg", "draft words")
        self.assertEqual(out["text"], "# Minutes\n\nMS/12/3 agreed.")  # the code fence is removed
        request = self.service.requests[-1]
        self.assertEqual(request["headers"]["authorization"], "Bearer sk-test")
        content = request["body"]["messages"][1]["content"]
        self.assertTrue(content[1]["image_url"]["url"].startswith("data:image/jpeg;base64,"))
        self.assertIn("draft words", content[0]["text"])
        self.assertEqual(request["body"]["messages"][0]["role"], "system")

    def test_local_server_needs_no_key_and_does_not_think(self):
        settings = StubSettings(provider="openai", preset="ollama", base_url=self.service.url + "/v1", model="vision-a")
        self.assertTrue(llm.transcribe(settings, b"jpeg")["text"])
        body = self.service.requests[-1]["body"]
        self.assertEqual(body["reasoning_effort"], "none")
        self.assertEqual(body["max_tokens"], llm.OPENAI_MAX_TOKENS)

    def test_cloud_thinking_left_to_service_unless_chosen(self):
        settings = StubSettings(provider="openai", preset="openrouter", base_url=self.service.url + "/v1", api_key="k", model="m")
        llm.transcribe(settings, b"jpeg")
        self.assertNotIn("reasoning_effort", self.service.requests[-1]["body"])
        settings.data["reasoning"] = "low"
        llm.transcribe(settings, b"jpeg")
        self.assertEqual(self.service.requests[-1]["body"]["reasoning_effort"], "low")

    def test_anthropic_request_with_effort_and_fallback(self):
        settings = StubSettings(provider="anthropic", preset="anthropic", base_url=self.service.url,
                                api_key="sk-ant-test", model="claude-opus-5-5", effort="high")
        out = llm.transcribe(settings, b"\xff\xd8jpeg", None)
        self.assertEqual(out["text"], "# Minutes\n\nMS/12/3 agreed.")
        self.assertEqual(out["usage"]["output_tokens"], 7)
        request = self.service.requests[-1]
        body = request["body"]
        headers = request["headers"]
        self.assertTrue(headers.get("x-api-key") == "sk-ant-test" or headers.get("authorization") == "Bearer sk-ant-test")
        self.assertIn(llm.FALLBACK_BETA, request["headers"].get("anthropic-beta", ""))
        self.assertEqual(body["fallbacks"], "default")
        self.assertEqual(body["output_config"], {"effort": "high"})
        self.assertEqual(body["messages"][0]["content"][0]["source"]["media_type"], "image/jpeg")
        self.assertNotIn("thinking", body)
        self.assertNotIn("ocr_draft", body["messages"][0]["content"][1]["text"])

    def test_anthropic_older_model_skips_beta(self):
        settings = StubSettings(provider="anthropic", preset="anthropic", base_url=self.service.url,
                                api_key="k", model="claude-haiku-4-5")
        llm.transcribe(settings, b"jpeg")
        body = self.service.requests[-1]["body"]
        self.assertNotIn("fallbacks", body)
        self.assertNotIn("output_config", body)

    def test_refusal_is_an_error(self):
        self.service.stop_reason = "refusal"
        settings = StubSettings(provider="anthropic", base_url=self.service.url, api_key="k", model="claude-opus-5-5")
        with self.assertRaisesRegex(llm.ModelError, "declined"):
            llm.transcribe(settings, b"jpeg")

    def test_bad_key_is_readable(self):
        self.service.status = 401
        settings = StubSettings(provider="openai", base_url=self.service.url + "/v1", api_key="bad", model="m")
        with self.assertRaisesRegex(llm.ModelError, "rejected the API key"):
            llm.transcribe(settings, b"jpeg")

    def test_list_models(self):
        for provider, base in (("openai", self.service.url + "/v1"), ("anthropic", self.service.url)):
            settings = StubSettings(provider=provider, base_url=base, api_key="k", model="m")
            self.assertEqual(llm.list_models(settings), ["vision-a", "vision-b"])

    def test_unconfigured(self):
        with self.assertRaises(llm.ModelError):
            llm.transcribe(StubSettings(provider="none"), b"jpeg")


class Pipeline(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        page(self.root / "a.jpg", rotate=90)
        blank(self.root / "blank.png")
        self.p = proj.Project(self.root)
        self.service = FakeService(reply="Model reading of MS/12/3")
        self.settings = StubSettings(provider="openai", preset="custom", base_url=self.service.url + "/v1",
                                     api_key="k", model="vision-a", languages=["eng"])

    def tearDown(self):
        self.service.close()
        self.tmp.cleanup()

    def test_model_only(self):
        summary = pipeline.process(self.p, "a.jpg", self.settings, mode="model")
        self.assertEqual(summary["status"], "draft")
        md = self.p.read_md("a.jpg")
        self.assertEqual(md["body"], "Model reading of MS/12/3")
        self.assertEqual(md["fields"]["engine"], "model")
        self.assertEqual(self.p.read_sidecar("a.jpg")["reference_candidates"][0]["label"], "MS/12/3")

    @unittest.skipUnless(HAVE_TESSERACT, "Tesseract is not installed")
    def test_both_sends_draft_and_keeps_both(self):
        pipeline.process(self.p, "a.jpg", self.settings, mode="both")
        side = self.p.read_sidecar("a.jpg")
        self.assertIn("committee", side["tesseract"]["text"].lower())
        self.assertEqual(side["tesseract"]["rotation_clockwise"], 270)
        self.assertIn("<ocr_draft>", self.service.requests[-1]["body"]["messages"][1]["content"][0]["text"])
        self.assertEqual(self.p.read_md("a.jpg")["fields"]["engine"], "tesseract+model")

    def test_human_work_is_never_overwritten(self):
        pipeline.process(self.p, "a.jpg", self.settings, mode="model")
        self.p.save("a.jpg", "My careful transcription", "checked")
        self.service.reply = "A different machine reading"
        summary = pipeline.process(self.p, "a.jpg", self.settings, mode="model")
        self.assertEqual(self.p.read_md("a.jpg")["body"], "My careful transcription")
        self.assertTrue(summary["pending_result"])
        self.p.adopt("a.jpg", "pending")
        self.assertEqual(self.p.read_md("a.jpg")["body"], "A different machine reading")
        self.assertEqual(self.p.read_md("a.jpg")["fields"]["status"], "draft")

    def test_unsaved_edit_detected_by_content(self):
        pipeline.process(self.p, "a.jpg", self.settings, mode="model")
        path = self.p.md_path("a.jpg")
        path.write_text(path.read_text().replace("Model reading", "Edited in another editor"))
        pipeline.process(self.p, "a.jpg", self.settings, mode="model")
        self.assertIn("Edited in another editor", self.p.read_md("a.jpg")["body"])

    @unittest.skipUnless(HAVE_TESSERACT, "Tesseract is not installed")
    def test_blank_page_is_reported_not_hidden(self):
        summary = pipeline.process(self.p, "blank.png", self.settings, mode="tesseract")
        self.assertEqual(summary["status"], "empty")
        self.assertIsNone(self.p.read_md("blank.png"))

    def test_model_failure_is_recorded(self):
        self.service.status = 401
        summary = pipeline.process(self.p, "a.jpg", self.settings, mode="model")
        self.assertEqual(summary["status"], "failed")
        self.assertIn("API key", summary["error"])


if __name__ == "__main__":
    unittest.main()
