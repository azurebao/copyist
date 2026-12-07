"""Local OCR with Tesseract: orientation probes, measured deskew, explicit failures.

Engine confidence is not measured accuracy. Every transform is recorded so a
reader can see what was done to the page before it was read.
"""
from __future__ import annotations

import csv
import io
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time

OCR_VERSION = "1.0"
TESSDATA_URL = "https://github.com/tesseract-ocr/tessdata_fast/raw/main/{code}.traineddata"
LANG_CODE = re.compile(r"^[a-z]{3}(?:_[a-z]+)*$")
# Languages in tessdata_fast that Copyist offers to download.
DOWNLOADABLE = sorted(set("""afr amh ara asm aze aze_cyrl bel ben bod bos bre bul cat ceb ces chi_sim chi_sim_vert
chi_tra chi_tra_vert chr cos cym dan deu deu_latf div dzo ell eng enm epo est eus fao fas fil fin fra frm fry gla gle
glg grc guj hat heb hin hrv hun hye iku ind isl ita ita_old jav jpn jpn_vert kan kat kat_old kaz khm kir kmr kor lao
lat lav lit ltz mal mar mkd mlt mon mri msa mya nep nld nor oci ori pan pol por pus que ron rus san sin slk slv snd
spa spa_old sqi srp srp_latn sun swa swe syr tam tat tel tgk tha tir ton tur uig ukr urd uzb uzb_cyrl vie yid yor""".split()))
_languages_cache = {}
# Ask for word boxes directly: the "tsv" config file is missing from a folder of downloaded languages.
TSV = ("-c", "tessedit_create_tsv=1", "-c", "tessedit_create_txt=0")
WINDOWS_PATHS = (r"C:\Program Files\Tesseract-OCR\tesseract.exe",
                 r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe")


class OCRFailure(RuntimeError):
    def __init__(self, message, diagnostics):
        super().__init__(message)
        self.diagnostics = diagnostics


def find_tesseract():
    """The Tesseract executable, or None. COPYIST_TESSERACT overrides the search."""
    override = os.environ.get("COPYIST_TESSERACT")
    if override:
        return override if Path(override).is_file() else None
    found = shutil.which("tesseract")
    if found:
        return found
    # Apps started from a desktop launcher may not see the shell's PATH.
    for candidate in ("/opt/homebrew/bin/tesseract", "/usr/local/bin/tesseract", *WINDOWS_PATHS):
        if Path(candidate).is_file():
            return candidate
    return None


def decode(data):
    return data.decode("utf-8", errors="replace") if isinstance(data, bytes) else data or ""


def invoke(arguments, timeout=120):
    """Run a command and capture failures, including timeouts and undecodable bytes."""
    start = time.perf_counter()
    try:
        result = subprocess.run(arguments, capture_output=True, timeout=timeout,
                                env={**os.environ, "OMP_THREAD_LIMIT": "1"})
        return {"command": arguments, "returncode": result.returncode,
                "stdout": decode(result.stdout), "stderr": decode(result.stderr),
                "elapsed_seconds": time.perf_counter() - start, "timed_out": False}
    except subprocess.TimeoutExpired as exc:
        return {"command": arguments, "returncode": None, "stdout": decode(exc.stdout),
                "stderr": decode(exc.stderr), "elapsed_seconds": time.perf_counter() - start,
                "timed_out": True}
    except OSError as exc:
        return {"command": arguments, "returncode": None, "stdout": "", "stderr": str(exc),
                "elapsed_seconds": time.perf_counter() - start, "timed_out": False}


def user_tessdata() -> Path:
    """Where languages downloaded from inside Copyist are kept."""
    from .config import config_dir
    return config_dir() / "tessdata"


def languages(refresh=False):
    """{"system_dir", "system": set, "user": set}: languages Tesseract has, and ones Copyist downloaded."""
    tess = find_tesseract()
    if not tess:
        return {"system_dir": None, "system": set(), "user": set()}
    if refresh or tess not in _languages_cache:
        call = invoke([tess, "--list-langs"], timeout=20)
        lines = (call["stdout"] or "").splitlines()
        found = re.search(r'"(.+?)"', lines[0]) if lines else None
        _languages_cache[tess] = (found.group(1) if found else None, {l.strip() for l in lines[1:] if l.strip()})
    system_dir, system = _languages_cache[tess]
    folder = user_tessdata()
    user = {p.stem for p in folder.glob("*.traineddata")} if folder.is_dir() else set()
    return {"system_dir": system_dir, "system": set(system), "user": user}


def tessdata_args(lang: str):
    """Point Tesseract at Copyist's own language folder when a requested language was downloaded there.

    Tesseract reads from one folder, so languages it already had are copied in beside the downloaded ones.
    """
    wanted = [l for l in lang.split("+") if l]
    info = languages()
    if all(l in info["system"] for l in wanted):
        return []
    folder = user_tessdata()
    for code in wanted:
        target = folder / f"{code}.traineddata"
        if target.is_file():
            continue
        source = Path(info["system_dir"] or "") / f"{code}.traineddata"
        if code in info["system"] and source.is_file():
            folder.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
        else:
            raise RuntimeError(f"OCR language not installed: {code}")
    return ["--tessdata-dir", str(folder)]


def download_language(code: str, timeout=120):
    """Download one language model from the Tesseract project (tessdata_fast) into Copyist's folder."""
    import urllib.request
    if not LANG_CODE.fullmatch(code or "") or code not in DOWNLOADABLE:
        raise ValueError("Unknown OCR language")
    folder = user_tessdata()
    folder.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(TESSDATA_URL.format(code=code), headers={"User-Agent": "Copyist"})
    fd, temp = tempfile.mkstemp(dir=folder, prefix=".download-", suffix=".tmp")
    try:
        size = 0
        with os.fdopen(fd, "wb") as out, urllib.request.urlopen(request, timeout=timeout) as response:
            while True:
                block = response.read(1 << 20)
                if not block:
                    break
                size += len(block)
                if size > 300 * 1024 * 1024:
                    raise ValueError("The download is larger than expected")
                out.write(block)
        if size < 10_000:
            raise ValueError("The download was not a language file")
        os.replace(temp, folder / f"{code}.traineddata")
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise
    return {"code": code, "bytes": size}


def engine_info(refresh=False):
    """Version and installed languages, for the settings page and `copyist doctor`."""
    tess = find_tesseract()
    if not tess:
        return {"found": False, "path": None, "version": None, "languages": [], "downloadable": []}
    version = invoke([tess, "--version"], timeout=20)
    text = (version["stdout"] or version["stderr"]).strip().splitlines()
    info = languages(refresh=True)
    names = (info["system"] | info["user"]) - {"osd"}
    return {"found": True, "path": tess, "version": text[0] if text else None,
            "languages": sorted(names), "downloaded": sorted(info["user"]),
            "downloadable": [c for c in DOWNLOADABLE if c not in names]}


def read_tsv(text):
    rows = csv.DictReader(io.StringIO(text), delimiter="\t", quoting=csv.QUOTE_NONE)
    return [r for r in rows if str(r.get("text") or "").strip()]


def unpack(call):
    words = read_tsv(call["stdout"]) if call["returncode"] == 0 else []
    paragraphs, confidence = {}, []
    for word in words:
        par = tuple(word.get(k) for k in ("page_num", "block_num", "par_num"))
        line = word.get("line_num")
        paragraphs.setdefault(par, {}).setdefault(line, []).append(word["text"])
        try:
            value = float(word["conf"])
            if value >= 0:
                confidence.append(value)
        except (KeyError, TypeError, ValueError):
            pass
    text = "\n\n".join("\n".join(" ".join(ws) for ws in lines.values()) for lines in paragraphs.values())
    return {"text": text, "words": words,
            "mean_engine_confidence": sum(confidence) / len(confidence) if confidence else None,
            "low_confidence_word_fraction": sum(c < 60 for c in confidence) / len(confidence) if confidence else 1.0,
            "word_count": len(words)}


def candidate_score(result):
    """Confidence-weighted character count; penalises rotated gibberish without any reference text."""
    score = 0.0
    for word in result["words"]:
        try:
            c = float(word["conf"])
            if c >= 60:
                score += min(20, len(word["text"])) * (c / 100) ** 2
        except (KeyError, TypeError, ValueError):
            pass
    return score


def deskew(image, max_angle=12):
    """Estimate small in-plane rotation by ink projection.

    Does not correct perspective, curved pages or several sheets at different angles.
    """
    from PIL import Image, ImageChops, ImageFilter, ImageOps
    start = time.perf_counter()
    small = ImageOps.grayscale(image)
    small.thumbnail((900, 1100))
    ink = ImageChops.subtract(small.filter(ImageFilter.GaussianBlur(6)), small)
    ink = ink.point(lambda v: 255 if v > 20 else 0)

    def score(angle):
        tilted = ink.rotate(angle, resample=Image.Resampling.BILINEAR)
        w, h = tilted.size
        tilted = tilted.crop((int(w * .10), int(h * .08), int(w * .90), int(h * .92)))
        values = list(tilted.resize((1, tilted.height), Image.Resampling.BOX).tobytes())
        return sum((b - a) ** 2 for a, b in zip(values, values[1:])) / max(1, len(values))

    coarse = [(score(a), a) for a in range(-max_angle, max_angle + 1)]
    best = max(coarse)
    fine = [(score(best[1] + step / 5), best[1] + step / 5) for step in range(-4, 5)]
    value, angle = max(fine)
    base = score(0)
    # Weak evidence or a maximum on the search boundary: keep the image as it is.
    if value < max(8, base * 1.2) or abs(angle) >= max_angle:
        angle = 0.0
    output = image.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True, fillcolor="white") if angle else image
    return output, {"counterclockwise_degrees": round(angle, 2), "projection_score": value,
                    "zero_score": base, "search_limit_degrees": max_angle,
                    "elapsed_seconds": time.perf_counter() - start}


def correction_worthwhile(original, corrected, minimum_gain=1.05):
    """Accept a transform only on a clear gain in local OCR evidence."""
    before, after = candidate_score(original), candidate_score(corrected)
    accept = after > 0 and after >= max(before * minimum_gain, before + 5)
    return accept, {"before_score": before, "after_score": after,
                    "before_word_count": original.get("word_count", len(original["words"])),
                    "after_word_count": corrected.get("word_count", len(corrected["words"])),
                    "accepted": accept}


def line_structure(result):
    """Words with a letter or digit, and the distinct Tesseract lines holding them."""
    words = [w for w in result.get("words", []) if re.search(r"\w", str(w.get("text", "")))]
    lines = {tuple(w.get(k) for k in ("page_num", "block_num", "par_num", "line_num")) for w in words}
    return len(words), len(lines)


def tilt_worthwhile(original, corrected, minimum_gain=1.05, tolerance=0.95, minimum_words=20):
    """Keep a straightened read if OCR clearly improves, or if its lines hold together
    better without clear harm to recognition.

    A slightly tilted page is often read just as confidently but split into more,
    shorter lines; the score alone cannot see that, the line count can.
    """
    accept, decision = correction_worthwhile(original, corrected, minimum_gain)
    before_words, before_lines = line_structure(original)
    after_words, after_lines = line_structure(corrected)
    before_ratio = before_lines / before_words if before_words else None
    after_ratio = after_lines / after_words if after_words else None
    lines_better = (min(before_words, after_words) >= minimum_words
                    and decision["after_score"] >= tolerance * decision["before_score"]
                    and after_words >= tolerance * before_words
                    and after_ratio <= tolerance * before_ratio)
    decision.update(before_lines=before_lines, after_lines=after_lines,
                    score_gain=accept, line_structure_better=lines_better,
                    accepted=accept or lines_better)
    return accept or lines_better, decision


def recognise(image, *, lang="eng", psm=3, rotation=None, strategy="guarded", timeout=120):
    """OCR a PIL image (already EXIF-corrected). Returns (result, oriented_image).

    guarded: four orientation probes on sparse text with tilt candidates, then a
    full-resolution before/after comparison that keeps a deskew only when it helps.
    fast: no probes; read the page as it is (or as `rotation` turns it).
    `rotation` is clockwise degrees and skips the orientation probes.
    An empty or failed read raises OCRFailure; it is never reported as success.
    """
    start = time.perf_counter()
    tess = find_tesseract()
    if not tess:
        raise RuntimeError("Tesseract is not installed")
    page = image.convert("RGB")
    original_dimensions = list(page.size)
    calls = []
    with tempfile.TemporaryDirectory(prefix="copyist-ocr-") as scratch:
        directory = Path(scratch)

        data_args = tessdata_args(lang)

        def run(im, name, mode):
            image_path = directory / (name + ".png")
            im.save(image_path)
            call = invoke([tess, str(image_path), "stdout", *data_args, "-l", lang, "--psm", str(mode), *TSV], timeout)
            call["stage"] = name
            calls.append({k: v for k, v in call.items() if k not in ("stdout", "command")})
            return call, unpack(call)

        probes = []
        orientation_note = "rotation chosen by the user" if rotation is not None else "not probed"
        if rotation is None and strategy == "guarded":
            probe = page.copy()
            probe.thumbnail((1600, 1600))
            for degree in (0, 90, 180, 270):
                oriented = probe.rotate(-degree, expand=True)
                call, result = run(oriented, f"orientation-{degree}", 11)
                entry = {"rotation_clockwise": degree, "score": candidate_score(result),
                         "word_count": result["word_count"], "returncode": call["returncode"]}
                tilted, estimate = deskew(oriented, max_angle=20)
                if estimate["counterclockwise_degrees"]:
                    c, candidate = run(tilted, f"orientation-{degree}-tilted", 11)
                    tilted_score = candidate_score(candidate)
                    if c["returncode"] == 0 and tilted_score > entry["score"]:
                        entry.update(score=tilted_score, word_count=candidate["word_count"])
                probes.append(entry)
            rotation = max(probes, key=lambda x: x["score"])["rotation_clockwise"]
            orientation_note = "four-orientation OCR comparison"
        rotation = int(rotation or 0) % 360
        page = page.rotate(-rotation, expand=True) if rotation else page
        correction = {"counterclockwise_degrees": 0.0}
        decision = None
        if strategy == "guarded":
            candidate, estimate = deskew(page, max_angle=20)
            call, result = run(page, "final-original", psm)
            decision = {"accepted": False, "proposed_degrees": estimate["counterclockwise_degrees"],
                        "reason": "no supported tilt estimate"}
            if estimate["counterclockwise_degrees"]:
                second_call, second = run(candidate, "final-corrected", psm)
                accept, decision = tilt_worthwhile(result, second)
                decision["proposed_degrees"] = estimate["counterclockwise_degrees"]
                decision["reason"] = ("OCR score improved" if decision["score_gain"] else
                                      "lines hold together better without OCR loss" if accept else
                                      "no clear gain; kept the unstraightened page")
                if accept and second_call["returncode"] == 0:
                    call, result, page, correction = second_call, second, candidate, estimate
                else:
                    decision["accepted"] = False
        else:
            call, result = run(page, "final", psm)
    reasons = []
    if decision and decision.get("proposed_degrees") and not decision["accepted"]:
        reasons.append("Straightening was rejected, check the page geometry")
    if call["returncode"] != 0:
        state = "failed"
        reasons.append("Tesseract failed or timed out" + (f": {call['stderr'].strip()[:300]}" if call["stderr"].strip() else ""))
    elif not result["text"].strip():
        state = "empty"
        reasons.append("No text recognised (the page is not thereby blank)")
    else:
        state = "draft"
    if state == "draft" and (result["mean_engine_confidence"] or 0) < 50:
        reasons.append("Tesseract read this page poorly (handwriting, a non-Latin script or vertical text?), read it with a model")
    elif result["mean_engine_confidence"] is None or result["mean_engine_confidence"] < 85 or result["low_confidence_word_fraction"] > .1:
        reasons.append("Low-confidence text, check against the image")
    if probes:
        values = sorted((p["score"] for p in probes), reverse=True)
        if values[0] < 20 or values[0] < values[1] * 1.5:
            reasons.append("Orientation evidence is weak")
    words = result.pop("words")
    result.update(status=state, engine="tesseract", ocr_version=OCR_VERSION, language=lang, psm=psm,
                  strategy=strategy, rotation_clockwise=rotation, orientation=orientation_note,
                  orientation_probes=probes, deskew=correction, correction_decision=decision,
                  input_dimensions=original_dimensions, ocr_dimensions=list(page.size),
                  review_reasons=reasons, calls=calls, elapsed_seconds=time.perf_counter() - start,
                  low_confidence_words=[w["text"] for w in words if _conf(w) is not None and _conf(w) < 60][:200])
    if state in ("failed", "empty"):
        raise OCRFailure("No text recognised" if state == "empty" else "Tesseract failed", result)
    return result, page


def _conf(word):
    try:
        return float(word["conf"])
    except (KeyError, TypeError, ValueError):
        return None
