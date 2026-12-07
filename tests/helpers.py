"""Synthetic pages for tests: no real documents are used anywhere in the test suite."""
from __future__ import annotations

from pathlib import Path

LINES = ["Minutes of the Library Committee", "Reference: MS/12/3",
         "The committee met on Tuesday and agreed", "to purchase new shelving for the reading room.",
         "Further correspondence is filed at FO 371/12345."]


def page(path: Path, *, rotate=0, tilt=0, lines=LINES):
    from PIL import Image, ImageDraw, ImageFont
    font = ImageFont.load_default(size=34)
    image = Image.new("RGB", (1400, 900), "white")
    draw = ImageDraw.Draw(image)
    for i, line in enumerate(lines):
        draw.text((80, 80 + i * 70), line, fill="black", font=font)
    if tilt:
        image = image.rotate(tilt, expand=True, fillcolor="white")
    if rotate:
        image = image.rotate(-rotate, expand=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix.lower() == ".pdf":
        image.save(path, "PDF", resolution=150, save_all=True, append_images=[image.rotate(0)])
    else:
        image.save(path)
    return path


def blank(path: Path):
    from PIL import Image
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (800, 600), "white").save(path)
    return path
