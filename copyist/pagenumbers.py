"""Suggest printed page numbers (1–999) from the margins of a page, with evidence.

Only pixels and Tesseract are used. A number is a suggestion until a person
confirms it. "clear" needs a styled or explicit number ("- 12 -", "p. 12") read
the same way twice; a bare number needs a second reading at another scale.
"""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path
import re
import tempfile

from . import tesseract

ALGORITHM = "margin-ocr-2"
DIGITS = re.compile(r"[1-9][0-9]{0,2}")
MARGIN_LINE = re.compile(r"([=~«»–—.\-]*)([1-9][0-9]{0,2})([=~«»–—.\-]*)")
REGIONS = {"top": (.23, .0, .86, .39), "bottom": (.21, .65, .86, 1.)}
WIDE_REGIONS = {"top": (.07, .02, .93, .38), "bottom": (.07, .65, .94, 1.)}
FOOTER_REGION = {"bottom": (.15, .78, .89, 1.)}
EXPLICIT = re.compile(r"(?:page|p\.|pp\.|seite|s\.|第)([1-9][0-9]{0,2})(?:页|頁)?", re.I)
WORD = re.compile(r"[^\W_]{2,}")
UNAVAILABLE = {"algorithm": ALGORITHM, "status": "unavailable", "candidates": []}
TEXT_LINE = re.compile(r"^\s*(?:[-–—=~.\s]*|(?:page|p\.|seite|s\.)\s*|第\s*)([1-9][0-9]{0,2})(?:\s*[-–—=~.]*|\s*(?:页|頁))\s*$", re.I)


def _scan(tess, region, scratch, mode, extra=()):
    if region.width < 2 or region.height < 2:
        return []
    region.save(scratch)
    call = tesseract.invoke([tess, str(scratch), "stdout", *tesseract.tessdata_args("eng"), "-l", "eng", "--psm", str(mode),
                             *extra, *tesseract.TSV], timeout=20)
    if call["returncode"] != 0:
        raise OSError("Page-number OCR did not finish")
    return tesseract.read_tsv(call["stdout"])


def _lines(words):
    lines = defaultdict(list)
    for word in words:
        lines[tuple(word[key] for key in ("block_num", "par_num", "line_num"))].append(word)
    return lines.values()


def _box(words):
    fields = [(int(w["left"]), int(w["top"]), int(w["width"]), int(w["height"])) for w in words]
    return (min(x for x, y, w, h in fields), min(y for x, y, w, h in fields),
            max(x + w for x, y, w, h in fields), max(y + h for x, y, w, h in fields))


def _conf(word):
    try:
        return float(word["conf"])
    except (KeyError, TypeError, ValueError):
        return -1.0


def number_line(value):
    """'12' -> ('12', 'bare'); '-12-' -> ('12', 'styled'); 'p.12' -> ('12', 'explicit')."""
    explicit = EXPLICIT.fullmatch(value)
    if explicit:
        return explicit.group(1), "explicit"
    match = MARGIN_LINE.fullmatch(value)
    if match:
        left, label, right = match.groups()
        if not (left or right):
            return label, "bare"
        if (left + right).strip("."):
            return label, "styled"
    return None


def _independent(line, words, limits, width):
    """A page number stands alone: no text on its own line, not inside a numbered list."""
    x0, y0, x1, y1 = limits
    height = max(y1 - y0, 6)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    nearby = []
    for word in words:
        if word in line or not WORD.search(word["text"]) or _conf(word) < 32:
            continue
        x, y, w, h = (int(word[k]) for k in ("left", "top", "width", "height"))
        if abs(x + w / 2 - cx) > .38 * width or h > 2.4 * height:
            continue
        delta = y + h / 2 - cy
        if abs(delta) < .72 * height:
            return False
        if abs(delta) < 3.7 * height:
            nearby.append(delta)
    return not (sum(d < 0 for d in nearby) >= 2 and sum(d > 0 for d in nearby) >= 2)


def _framed_digits(glyph, threshold):
    """Find the two dashes of '- 12 -' as shapes, and return the digits between them."""
    mask = glyph.point(lambda value: 255 if value < threshold else 0)
    w, h = mask.size
    runs, start = [], None
    for x in range(w + 1):
        if x < w and mask.crop((x, 0, x + 1, h)).getbbox():
            if start is None:
                start = x
        elif start is not None:
            measured = mask.crop((start, 0, x, h)).getbbox()
            if x - start >= 2 and measured and measured[3] - measured[1] >= 2:
                runs.append((start, measured[1], x, measured[3]))
            start = None
    if len(runs) != 3:
        return None
    left, middle, right = runs
    height = middle[3] - middle[1]
    if height < 7:
        return None
    for dash in (left, right):
        thickness = dash[3] - dash[1]
        if (dash[2] - dash[0] < 1.5 * thickness or thickness > .47 * height
                or not middle[1] <= (dash[1] + dash[3]) / 2 <= middle[3]):
            return None
    if max(middle[0] - left[2], right[0] - middle[2]) > .8 * height:
        return None
    x0, y0, x1, y1 = middle
    padding = round(height * .17)
    return glyph.crop((x0, max(0, y0 - padding), x1, min(h, y1 + padding)))


def _reread_framed(tess, glyph, scratch):
    from PIL import Image, ImageOps
    readings = defaultdict(list)
    for threshold in (92, 110, 126):
        isolated = _framed_digits(glyph, threshold)
        if isolated is None:
            continue
        for variant, height, psm in ((isolated, 144, 8), (isolated.point(lambda n: 0 if n < threshold else 255), 96, 10)):
            width = max(2, round(variant.width * height / variant.height))
            padded = ImageOps.expand(variant.resize((width, height), Image.Resampling.LANCZOS), border=28, fill=255)
            words = _scan(tess, padded, scratch, psm, ("-c", "tessedit_char_whitelist=0123456789"))
            value = "".join(word["text"].strip() for word in words)
            score = min((_conf(word) for word in words), default=-1)
            if DIGITS.fullmatch(value) and score >= 28:
                readings[value].append(score)
    if len(readings) == 1:
        label, scores = next(iter(readings.items()))
        if len(scores) >= 2 or max(scores) >= 65:
            return label, max(scores)
    return None


def _candidates(tess, region, scratch, bounds, size, margin, *, alternative=False):
    from PIL import Image, ImageOps
    search = region.copy()
    search.thumbnail((1800, 1550))
    words = _scan(tess, ImageOps.autocontrast(search, cutoff=1) if alternative else search, scratch, 11)
    dx, dy = region.width / search.width, region.height / search.height
    for line in _lines(words):
        compact = "".join(w["text"].strip() for w in line)
        first = number_line(compact)
        if not first and (not compact or len(compact) > 7):
            continue
        limits = _box(line)
        x0, y0, x1, y1 = limits
        centre = (x0 + x1) / (2 * search.width)
        if not .025 < centre < .975 or x1 - x0 > .17 * search.width or (y1 - y0) * dy < .0036 * size[1]:
            continue
        confidence = min(_conf(w) for w in line)
        if first and first[1] == "bare" and (len(first[0]) > 2 or confidence < 42):
            continue
        if not _independent(line, words, limits, search.width):
            continue
        height = max(6, y1 - y0)
        padded = (max(0, int((x0 - height * .5) * dx)), max(0, int((y0 - height * .48) * dy)),
                  min(region.width, int((x1 + height * .5) * dx)), min(region.height, int((y1 + height * .48) * dy)))
        glyph = ImageOps.autocontrast(region.crop(padded), cutoff=1)
        if not first:
            framed = _reread_framed(tess, glyph, scratch)
            if not framed:
                continue
            label, second = framed
            checked_read, corroborated, clear, method = label, True, False, "digit_between_dashes"
        else:
            label, style = first
            if glyph.height < 110:
                glyph = glyph.resize((round(glyph.width * 110 / glyph.height), 110), Image.Resampling.LANCZOS)
            padded_glyph = ImageOps.expand(glyph, border=28, fill=255)
            rereads = [_scan(tess, padded_glyph, scratch, 7),
                       _scan(tess, padded_glyph, scratch, 8, ("-c", "tessedit_char_whitelist=0123456789-"))]
            checked_read, second = None, -1
            for reread in rereads:
                checked = number_line("".join(w["text"].strip() for w in reread))
                score = min((_conf(w) for w in reread), default=-1)
                if checked and score > second:
                    checked_read, second = checked[0], score
            corroborated = checked_read == label and (second >= 50 or (confidence >= 55 and second >= 20))
            # A bare number needs agreement at a second scale: a cropped table cell or
            # show-through from the other side can leave a stray digit on its own.
            if style == "bare" and not corroborated:
                continue
            exact_style = style == "styled" and bool(re.fullmatch(r"[-–—]+[1-9][0-9]{0,2}[-–—]+", compact))
            clear = style != "bare" and corroborated and (confidence >= 40 or exact_style)
            method = "marginal_line"
        where = [round((bounds[0] + padded[0]) / size[0], 6), round((bounds[1] + padded[1]) / size[1], 6),
                 round((bounds[0] + padded[2]) / size[0], 6), round((bounds[1] + padded[3]) / size[1], 6)]
        yield {"value": label, "engine_score": round(confidence, 1), "crop_engine_score": round(second, 1),
               "crop_read": checked_read, "margin": margin, "box": where, "method": method,
               "corroborated": corroborated, "clear": clear}


def _unique(candidates):
    ordered = sorted(candidates, key=lambda c: (c["clear"], c["corroborated"], c["engine_score"]), reverse=True)
    kept = []
    for c in ordered:
        a, b, cc, d = c["box"]
        if any(k["value"] == c["value"] and min(cc, k["box"][2]) > max(a, k["box"][0]) and
               min(d, k["box"][3]) > max(b, k["box"][1]) for k in kept):
            continue
        kept.append(c)
    return kept


def detect(image):
    """Page-number suggestions for an upright PIL image (as read by Tesseract).

    Returns {"algorithm", "status": candidate|uncertain|not_found|unavailable, "candidates": [...]}.
    Each candidate's "box" is in fractions of the image.
    """
    tess = tesseract.find_tesseract()
    if not tess:
        return dict(UNAVAILABLE)
    page = image.convert("L")
    candidates = []
    try:
        with tempfile.TemporaryDirectory(prefix="copyist-pagenumber-") as work:
            scratch = Path(work) / "region.png"
            for alternative, regions in ((False, REGIONS), (True, WIDE_REGIONS), (True, FOOTER_REGION)):
                for margin, fractions in regions.items():
                    bounds = tuple(round(f * length) for f, length in zip(fractions, page.size * 2))
                    candidates.extend(_candidates(tess, page.crop(bounds), scratch, bounds, page.size, margin,
                                                  alternative=alternative))
    except (OSError, ValueError, RuntimeError):
        return dict(UNAVAILABLE)
    candidates = _unique(candidates)
    plausible = {label for c in candidates
                 for label in (c["value"], c["crop_read"] if c["crop_engine_score"] >= 45 else None) if label}
    if not candidates:
        status = "not_found"
    elif len(plausible) == 1 and candidates[0]["clear"]:
        status = "candidate"
    else:
        status = "uncertain"
    return {"algorithm": ALGORITHM, "status": status, "candidates": candidates[:8]}


RUNNING_HEAD = re.compile(r"^\s*(?:([1-9][0-9]{0,2})\s+(\D{3,80})|(\D{3,80}?)\s+([1-9][0-9]{0,2}))\s*$")


def running_head(line):
    """'EIGHTEENTH ANNUAL REPORT 9' or '10 BUREAU OF SCIENCE' -> the number.

    Books often print the page number at the outer end of a capitalised running head.
    """
    match = RUNNING_HEAD.match(line or "")
    if not match:
        return None
    number = match.group(1) or match.group(4)
    words = (match.group(2) or match.group(3)).strip()
    letters = [c for c in words if c.isalpha()]
    if len(words.split()) > 8 or len(letters) < 3 or sum(c.isupper() for c in letters) < .8 * len(letters):
        return None
    return number


def from_text(text):
    """A page number at the top or bottom of a transcription: on its own line, or
    at the end of a capitalised running head."""
    lines = [line for line in (text or "").splitlines() if line.strip()]
    for line in lines[:2] + lines[-2:]:
        match = TEXT_LINE.match(line)
        if match:
            return match.group(1)
    for line in lines[:1] + lines[-1:]:
        number = running_head(line)
        if number:
            return number
    return None


def suggestion(detected, text_value=None):
    """The value to offer, and whether the evidence is clear."""
    candidates = (detected or {}).get("candidates") or []
    if detected and detected.get("status") == "candidate":
        return candidates[0]["value"], True
    if candidates and text_value and candidates[0]["value"] == text_value:
        return text_value, True  # the margin reading and the transcription agree
    if candidates:
        return candidates[0]["value"], False
    if text_value:
        return text_value, False
    return None, False


def witness(image, box, max_size=(600, 300)):
    """A crop around a candidate, for a person to see what was read."""
    w, h = image.size
    x0, y0, x1, y1 = box
    pad_x, pad_y = (x1 - x0) * 1.5, (y1 - y0) * 1.0
    crop = image.crop((max(0, int((x0 - pad_x) * w)), max(0, int((y0 - pad_y) * h)),
                       min(w, int((x1 + pad_x) * w)), min(h, int((y1 + pad_y) * h))))
    crop.thumbnail(max_size)
    return crop


def sequence_issues(rows):
    """Gaps and repeats in page numbers, in folder order, within each reference.

    rows: dicts with "id", "page_number" (str or None) and "reference" (str or None).
    A number lower than the one before starts a new run (a new document) and is not an issue.
    """
    issues = []
    previous = {}
    for row in rows:
        value = row.get("page_number")
        if not value or not str(value).isdigit():
            continue
        number = int(value)
        group = row.get("reference") or ""
        before = previous.get(group)
        if before:
            last_id, last = before
            if number == last:
                issues.append({"kind": "repeat", "id": row["id"], "after": last_id, "page_number": number})
            elif number > last + 1 and number - last <= 50:
                issues.append({"kind": "gap", "id": row["id"], "after": last_id,
                               "missing": [last + 1, number - 1], "page_number": number})
        previous[group] = (row["id"], number)
    return issues
