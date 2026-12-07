"""End-to-end check in a real (headless) browser: open, read, check, model, fix, library, export.

Not part of the unit tests. Needs Playwright:
    pip install playwright && python -m playwright install chromium
    python tests/e2e_browser.py [screenshot-folder]
Uses generated pages and a stand-in model service; nothing leaves the computer.
"""
from __future__ import annotations

import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests.fakes import FakeService  # noqa: E402
from tests.helpers import blank, page  # noqa: E402


def numbered(path, text, where="bottom"):
    from PIL import Image, ImageDraw, ImageFont
    font = ImageFont.load_default(size=34)
    image = Image.new("RGB", (1400, 1900), "white")
    draw = ImageDraw.Draw(image)
    for i, line in enumerate(["Minutes of the Library Committee", "The committee agreed to buy shelving.",
                              "Further papers are at FO 371/12345."]):
        draw.text((120, 300 + i * 70), line, fill="black", font=font)
    draw.text((680, 1750 if where == "bottom" else 90), text, fill="black", font=font)
    image.save(path)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def main(shots=None):
    from playwright.sync_api import expect, sync_playwright
    work = Path(tempfile.mkdtemp(prefix="copyist-e2e-"))
    folder = work / "Committee papers"
    page(folder / "IMG_0001.jpg")
    page(folder / "IMG_0002.jpg", rotate=90)
    numbered(folder / "IMG_0003.png", "p. 3", "top")
    numbered(folder / "IMG_0004.png", "p. 4", "top")
    blank(folder / "IMG_0005.png")
    page(folder / "minutes.pdf")
    port = free_port()
    env = {**os.environ, "COPYIST_CONFIG_DIR": str(work / "config")}
    server = subprocess.Popen([sys.executable, "-m", "copyist", "serve", "--port", str(port), "--no-browser"], env=env)
    base = f"http://127.0.0.1:{port}/"
    fake = FakeService(reply="COPYIST 4821")  # the text in the settings page's test image
    errors = []
    shot = (lambda pg, name: pg.screenshot(path=str(Path(shots) / f"{name}.png"))) if shots else (lambda pg, name: None)
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(base, timeout=2).close()
                break
            except OSError:
                time.sleep(0.2)
        with sync_playwright() as p:
            browser = p.chromium.launch()
            pg = browser.new_page(viewport={"width": 1400, "height": 900}, locale="en-GB")
            pg.on("console", lambda m: errors.append(f"console {m.type}: {m.text}") if m.type == "error" else None)
            pg.on("pageerror", lambda e: errors.append(f"page error: {e}"))
            pg.on("dialog", lambda d: d.accept())
            tabs = pg.locator("#tabs")
            pg.goto(base)
            pg.get_by_placeholder("Folder path").fill(str(folder))
            pg.get_by_role("button", name="Open", exact=True).click()
            expect(pg.get_by_text("7 pages")).to_be_visible()
            pg.get_by_role("button", name="Start reading").click()
            expect(pg.locator("#runbar")).to_be_visible(timeout=10000)
            expect(pg.locator("#runbar")).to_be_hidden(timeout=600000)
            pg.wait_for_timeout(1500)
            counts = pg.locator("#read-counts").inner_text()
            print("after reading:", counts.replace("\n", " | "))
            assert "To check 6" in counts and "No text found 1" in counts, counts
            expect(pg.get_by_text("Page order")).to_be_visible()
            pg.get_by_role("button", name="Confirm all").click()
            pg.wait_for_timeout(800)
            shot(pg, "1-read")
            tabs.get_by_role("link", name="Check").click()
            pg.wait_for_selector("textarea.editor")
            pg.locator("textarea.editor").fill("Corrected text for MS/12/3")
            pg.keyboard.press("Control+Enter")
            expect(pg.locator(".side .title")).to_have_text("IMG_0002.jpg")
            pg.locator(".side button.chip.ref").first.click()
            pg.get_by_text("Also use for the following pages").click()
            pg.locator(".side").get_by_role("button", name="Set").last.click()
            expect(pg.get_by_text("Reference saved")).to_be_visible()
            pg.goto(base + "#/check/IMG_0003.png")
            expect(pg.locator(".chip.pn").first).to_have_text("3")
            shot(pg, "2-check")
            tabs.get_by_role("link", name="Settings").click()
            pg.locator("select").nth(1).select_option("custom")
            pg.get_by_placeholder("https://").fill(fake.url + "/v1")
            pg.get_by_placeholder("Paste your API key").fill("sk-test-key")
            pg.get_by_placeholder("Model name").fill("vision-a")
            pg.get_by_role("button", name="Test").click()
            expect(pg.locator(".notice.ok", has_text="Working")).to_be_visible(timeout=30000)
            shot(pg, "3-settings")
            fake.reply = "Model reading: Minutes of the Library Committee"
            tabs.get_by_role("link", name="Fix").click()
            expect(pg.locator(".fixcard .name")).to_have_text("IMG_0005.png")
            pg.locator(".fixcard").get_by_role("button", name="Blank page").click()
            expect(pg.get_by_text("Nothing to fix")).to_be_visible()
            pg.goto(base + "#/check/IMG_0001.jpg")
            pg.wait_for_selector("textarea.editor")
            pg.get_by_role("button", name="Read again ▾").click()
            pg.get_by_role("button", name="Tesseract + model").first.click()
            expect(pg.get_by_text("A newer machine reading is available")).to_be_visible(timeout=120000)
            assert pg.locator("textarea.editor").input_value() == "Corrected text for MS/12/3"
            shot(pg, "4-pending")
            tabs.get_by_role("link", name="Library").click()
            pg.get_by_placeholder("Search text").fill("shelving")
            pg.wait_for_timeout(800)
            results = pg.locator(".result .n").all_inner_texts()
            print("library:", results)
            assert "IMG_0002.jpg" in results and "IMG_0001.jpg" not in results, results
            shot(pg, "5-library")
            pg.get_by_text("Export", exact=True).click()
            with pg.expect_download() as download:
                pg.get_by_role("button", name="Spreadsheet (CSV)").click()
            target = work / download.value.suggested_filename
            download.value.save_as(target)
            text = target.read_text(encoding="utf-8-sig")
            assert "page_number" in text.splitlines()[0] and "MS/12/3" in text, text[:300]
            browser.close()
        assert len(fake.requests) >= 2, fake.requests
        assert not errors, errors
        print("end-to-end: passed")
    finally:
        if errors:
            print("browser errors:", *errors, sep="\n  ")
        fake.close()
        server.terminate()
        try:
            server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else None)
