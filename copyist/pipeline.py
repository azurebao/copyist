"""Process one image or PDF page: Tesseract, then (optionally) a model, then files."""
from __future__ import annotations

import hashlib

from . import images, llm, pagenumbers, references, tesseract
from .project import HUMAN_STATES, body_hash, now


def process(project, item_id, settings, *, mode=None, languages=None, rotation=None):
    """Read one item and record the result. Returns the item's new summary.

    mode: "tesseract", "model" or "both" (Tesseract draft, then the model reads the
    image with the draft as a hint). A transcription a person has edited or
    checked is kept; the new machine result is stored beside it as "pending".
    """
    mode = mode or settings.get("mode")
    lang = "+".join(languages or settings.get("languages") or ["eng"])
    item = project.item(item_id)
    path, page = project.source_file(item_id)
    st = path.stat()
    side = {"id": item_id, "source": item["path"], "page": page, "processed_at": now(), "mode": mode,
            "source_stat": {"size": st.st_size, "mtime": st.st_mtime}, "source_sha256": images.sha256_file(path)}
    previous = project.read_sidecar(item_id) or {}
    try:
        image = images.open_image(path, page)
    except Exception as exc:
        return _fail(project, item_id, side, previous, "failed", f"Could not open the image: {type(exc).__name__}: {exc}")

    tess, oriented, errors = None, image, []
    if mode in ("tesseract", "both"):
        try:
            tess, oriented = tesseract.recognise(image, lang=lang, rotation=rotation,
                                                 timeout=min(600, int(settings.get("timeout") or 600)))
        except tesseract.OCRFailure as failure:
            tess = failure.diagnostics
            errors.extend(tess.get("review_reasons") or [str(failure)])
            if rotation:
                oriented = image.rotate(-int(rotation), expand=True)
        except RuntimeError as exc:  # Tesseract is not installed
            errors.append(str(exc))
            if mode == "tesseract":
                return _fail(project, item_id, side, previous, "failed", str(exc))
    elif rotation:
        oriented = image.rotate(-int(rotation), expand=True)

    model = None
    if mode in ("model", "both"):
        # Use Tesseract's turned and straightened page, and its draft, only when Tesseract read the page
        # well. On handwriting or an unfamiliar script its orientation guess can be upside down and its
        # draft is noise, which leads a model astray.
        trusted = bool(tess and tess.get("status") == "draft" and (tess.get("mean_engine_confidence") or 0) >= 60
                       and "Orientation evidence is weak" not in (tess.get("review_reasons") or []))
        draft = tess.get("text") if trusted else None
        page_image = oriented if trusted else (image.rotate(-int(rotation), expand=True) if rotation else image)
        try:
            jpeg = images.jpeg_bytes(page_image, int(settings.get("max_image_side") or 2000))
            model = llm.transcribe(settings, jpeg, draft)
        except llm.ModelError as exc:
            errors.append(f"Model: {exc}")
            model = {"error": str(exc)}

    if tess:
        side["tesseract"] = {k: tess.get(k) for k in (
            "text", "status", "language", "mean_engine_confidence", "low_confidence_word_fraction",
            "word_count", "rotation_clockwise", "orientation", "deskew", "correction_decision",
            "review_reasons", "elapsed_seconds", "low_confidence_words", "ocr_version")}
    if model:
        side["model"] = model

    model_text = model.get("text") if model else None
    tess_text = tess.get("text") if tess and tess.get("status") == "draft" else None
    text = model_text or tess_text
    if not text:
        state = "empty" if (tess and tess.get("status") == "empty" and not (model and model.get("error"))) else "failed"
        return _fail(project, item_id, side, previous, state, "; ".join(errors) or "No text recognised")

    candidates = references.find_references(text, _custom(settings))
    if tess_text and model_text:
        seen = {references.normalise(c["label"]) for c in candidates}
        candidates += [c for c in references.find_references(tess_text, _custom(settings))
                       if references.normalise(c["label"]) not in seen]
    side["reference_candidates"] = candidates
    side["warnings"] = errors
    if model and model.get("truncated"):
        side["warnings"].append("The model's answer was cut off at its length limit")

    side["page_number"] = _page_number(project, item_id, settings, oriented, text, tess_text if model_text else None)

    engine = "+".join(x for x, used in (("tesseract", bool(tess_text)), ("model", bool(model_text))) if used)
    fields = {"engine": engine, "model": model.get("model") if model_text else None,
              "ocr_language": lang if tess else None,
              "ocr_confidence": round(tess["mean_engine_confidence"], 1) if tess_text and tess.get("mean_engine_confidence") is not None else None,
              "source_sha256": side["source_sha256"]}

    md = project.read_md(item_id)
    edited = md and (md["fields"].get("status") in HUMAN_STATES or
                     (previous.get("written_hash") and body_hash(md["body"]) != previous.get("written_hash")))
    if edited:
        # Keep the person's work; offer the new reading beside it.
        keep = {k: previous.get(k) for k in ("tesseract", "model", "written_hash", "human_edited") if previous.get(k) is not None}
        keep.update({"pending": {"text": text, "at": side["processed_at"], "tesseract": side.get("tesseract"),
                                 "model": side.get("model")}})
        side.update(keep)
    else:
        project.write_md(item_id, text, {"status": "draft", "checked": None, **fields})
        side["written_hash"] = body_hash(text)
    side["status"] = "done"
    project.write_sidecar(item_id, side)
    return project.summary(item)


def _custom(settings):
    try:
        return references.compile_custom(settings.get("reference_patterns") or "")
    except ValueError:
        return []


def _fail(project, item_id, side, previous, state, message):
    side.update(status=state, error=message)
    for key in ("written_hash", "human_edited"):
        if previous.get(key) is not None:
            side[key] = previous[key]
    project.write_sidecar(item_id, side)
    return project.summary(project.item(item_id))


def _page_number(project, item_id, settings, oriented, text, second_text=None):
    """Suggest the printed page number, keeping small pictures of what was read."""
    detected = None
    if settings.get("detect_page_numbers") and tesseract.find_tesseract():
        detected = pagenumbers.detect(oriented)
        key = hashlib.sha1(item_id.encode("utf-8")).hexdigest()[:20]
        for n, candidate in enumerate(detected.get("candidates", [])[:3]):
            name = f"{key}-{n}.png"
            path = project.meta / "witness" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            pagenumbers.witness(oriented, candidate["box"]).save(path)
            candidate["witness"] = name
    from_text = pagenumbers.from_text(text)
    value, clear = pagenumbers.suggestion(detected, from_text)
    if from_text and not clear and second_text and pagenumbers.from_text(second_text) == from_text and value == from_text:
        clear = True  # Tesseract and the model, reading independently, found the same number
    return {"detected": detected, "from_text": from_text, "suggested": value, "clear": clear}
