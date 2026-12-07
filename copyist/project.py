"""A project is a source folder plus an output folder. Everything is kept as plain files:

  <output>/<name>.md                one Markdown transcription per image or PDF page
  <output>/.copyist/items/*.json    what each OCR engine and model returned, for checking
  <output>/.copyist/references.json confirmed and inherited archive references
  <output>/.copyist/page_numbers.json printed page numbers a person has confirmed
  <output>/.copyist/catalogue.json  an imported finding aid (optional)
  <output>/exports/                 combined exports

Source files are never changed. A transcription a person has edited or marked
checked is never overwritten by a later machine run; the new result is kept
beside it for the person to choose.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
import re
import tempfile
import threading
import time

from . import images, pagenumbers, references

OUTPUT_NAME = "copyist-output"
HUMAN_STATES = {"checked", "blank"}
STATES = ("new", "draft", "checked", "blank", "failed", "empty")


def now():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def write_atomic(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=path.suffix)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        replace(temp, path)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


def replace(source, target, attempts=20):
    """os.replace, retried briefly: on Windows a virus scanner, the search indexer or an
    editor can hold the target open for a moment."""
    for attempt in range(attempts):
        try:
            return os.replace(source, target)
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(0.1)


def body_hash(body: str) -> str:
    return hashlib.sha256(body.strip().encode("utf-8")).hexdigest()


# Front matter: one "key: value" per line; values are JSON, which YAML readers also accept.

def render_md(fields: dict, body: str) -> str:
    lines = ["---"]
    for key, value in fields.items():
        if value is None or value == "" or value == []:
            continue
        lines.append(f"{key}: {json.dumps(value, ensure_ascii=False)}")
    lines.append("---")
    return "\n".join(lines) + "\n\n" + body.strip() + "\n"


def parse_md(text: str):
    if not text.startswith("---\n"):
        return {}, text
    end = text.find("\n---", 4)
    if end < 0:
        return {}, text
    fields = {}
    for line in text[4:end].splitlines():
        key, sep, value = line.partition(":")
        if not sep or not key.strip():
            continue
        value = value.strip()
        try:
            fields[key.strip()] = json.loads(value)
        except ValueError:
            fields[key.strip()] = value.strip("'\"")
    rest = text[end + 4:]
    return fields, rest.lstrip("\n").rstrip("\n")


class Project:
    def __init__(self, source, output=None):
        self.source = Path(source).expanduser().resolve()
        if not self.source.is_dir():
            raise ValueError("That folder does not exist")
        self.output = Path(output).expanduser().resolve() if output else self.source / OUTPUT_NAME
        if self.output == self.source:
            raise ValueError("Choose an output folder different from the image folder")
        self.meta = self.output / ".copyist"
        self.lock = threading.RLock()
        self._items = None
        self._index = None
        self._md_cache = {}

    # Items -------------------------------------------------------------------

    def scan(self, refresh=False):
        with self.lock:
            if self._items is None or refresh:
                self._items = images.scan(self.source, exclude=self.output)
                self._index = {item["id"]: item for item in self._items}
            return self._items

    def item(self, item_id):
        self.scan()
        if item_id not in self._index:
            self.scan(refresh=True)
        if item_id not in self._index:
            raise KeyError("No such image in this folder")
        return self._index[item_id]

    def source_file(self, item_id):
        return images.resolve(self.source, item_id)

    # Files for one item --------------------------------------------------------

    def sidecar_path(self, item_id):
        return self.meta / "items" / (hashlib.sha1(item_id.encode("utf-8")).hexdigest()[:20] + ".json")

    def read_sidecar(self, item_id):
        path = self.sidecar_path(item_id)
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def write_sidecar(self, item_id, data):
        write_atomic(self.sidecar_path(item_id), json.dumps(data, ensure_ascii=False, indent=1))

    def _md_candidates(self, item_id):
        rel, page = images.split_id(item_id)
        pure = PurePosixPath(rel)
        stem = pure.with_suffix("").as_posix() + (f".p{page:03d}" if page else "")
        full = pure.as_posix() + (f".p{page:03d}" if page else "")
        return [self.output / (stem + ".md"), self.output / (full + ".md")]

    def md_path(self, item_id, for_writing=False):
        """The transcription file for an item. Two sources with the same name
        (a.jpg, a.png) are kept apart by adding the extension to the second."""
        for path in self._md_candidates(item_id):
            if path.is_file():
                fields, _ = self._read_md_file(path)
                if self._owns(fields, item_id):
                    return path
        if not for_writing:
            return None
        for path in self._md_candidates(item_id):
            if not path.exists():
                return path
        raise ValueError("Cannot choose a file name for this transcription")

    @staticmethod
    def _owns(fields, item_id):
        rel, page = images.split_id(item_id)
        return fields.get("source") == rel and (fields.get("page") or None) == page

    def _read_md_file(self, path: Path):
        try:
            st = path.stat()
        except OSError:
            return {}, ""
        key = str(path)
        cached = self._md_cache.get(key)
        if cached and cached[0] == (st.st_mtime_ns, st.st_size):
            return cached[1], cached[2]
        fields, body = parse_md(path.read_text(encoding="utf-8", errors="replace"))
        self._md_cache[key] = ((st.st_mtime_ns, st.st_size), fields, body)
        return fields, body

    def read_md(self, item_id):
        path = self.md_path(item_id)
        if not path:
            return None
        fields, body = self._read_md_file(path)
        return {"path": path, "fields": fields, "body": body}

    def write_md(self, item_id, body, changes: dict):
        """Create or update the transcription, keeping fields not named in `changes`."""
        with self.lock:
            path = self.md_path(item_id, for_writing=True)
            fields = self._read_md_file(path)[0] if path.is_file() else {}
            rel, page = images.split_id(item_id)
            ordered = {"source": rel, "page": page}
            for key in ("status", "reference", "page_number", "engine", "model", "ocr_language", "ocr_confidence",
                        "source_sha256", "created", "updated", "checked"):
                if key in changes:
                    ordered[key] = changes[key]
                elif key in fields:
                    ordered[key] = fields[key]
            ordered.setdefault("created", now())
            ordered["updated"] = now()
            for key, value in fields.items():  # keep anything a person added
                ordered.setdefault(key, value)
            write_atomic(path, render_md(ordered, body))
            self._md_cache.pop(str(path), None)
            return path

    # State --------------------------------------------------------------------

    def summary(self, item, references=None, page_numbers=None):
        item_id = item["id"]
        md = self.read_md(item_id)
        side = self.read_sidecar(item_id) or {}
        refs = (self.references() if references is None else references).get(item_id) or {}
        confirmed = ((self.page_numbers() if page_numbers is None else page_numbers).get(item_id) or {}).get("value")
        suggested = side.get("page_number") or {}
        if md:
            status = md["fields"].get("status") or "draft"
        elif side.get("status") in ("failed", "empty"):
            status = side["status"]
        else:
            status = "new"
        recorded = side.get("source_stat")
        changed = bool(recorded and (recorded.get("size") != item["size"] or abs(recorded.get("mtime", 0) - item["mtime"]) > 1))
        return {"id": item_id, "path": item["path"], "page": item["page"], "status": status,
                "reference": refs.get("reference") or (md["fields"].get("reference") if md else None),
                "reference_state": refs.get("state"),
                "page_number": confirmed or None,
                "page_number_suggested": None if confirmed else suggested.get("suggested"),
                "page_number_clear": bool(suggested.get("clear")) and not confirmed,
                "source_changed": changed, "pending_result": bool(side.get("pending")),
                "error": side.get("error") if status in ("failed", "empty") else None,
                "words": len((md["body"] if md else "").split())}

    def summaries(self, refresh=False):
        refs, numbers = self.references(), self.page_numbers()
        return [self.summary(item, refs, numbers) for item in self.scan(refresh)]

    def counts(self, rows):
        counts = {state: 0 for state in STATES}
        for row in rows:
            counts[row["status"]] = counts.get(row["status"], 0) + 1
        counts["total"] = len(rows)
        return counts

    # Human actions --------------------------------------------------------------

    def save(self, item_id, body, status=None):
        self.item(item_id)
        md = self.read_md(item_id)
        changes = {}
        if status:
            if status not in ("draft", "checked", "blank"):
                raise ValueError("Unknown status")
            changes["status"] = status
            if status in HUMAN_STATES:
                changes["checked"] = now()
        elif not md:
            changes["status"] = "draft"
        changes["engine"] = (md["fields"].get("engine") if md else None) or "manual"
        path = self.write_md(item_id, body, changes)
        side = self.read_sidecar(item_id) or {"id": item_id}
        side["human_edited"] = True
        side["written_hash"] = body_hash(body)
        if side.get("status") in ("failed", "empty"):
            side["status"] = "manual"
        self.write_sidecar(item_id, side)
        return path

    def adopt(self, item_id, which):
        """Replace the transcription with a machine result kept in the sidecar."""
        side = self.read_sidecar(item_id) or {}
        source = {"model": (side.get("model") or {}).get("text"),
                  "tesseract": (side.get("tesseract") or {}).get("text"),
                  "pending": (side.get("pending") or {}).get("text")}.get(which)
        if not source:
            raise ValueError("That result is not available")
        md = self.read_md(item_id)
        status = md["fields"].get("status") if md else "draft"
        self.write_md(item_id, source, {"status": "draft" if status in HUMAN_STATES else status})
        side["written_hash"] = body_hash(source)
        side["human_edited"] = False
        if which == "pending":
            pending = side.pop("pending")
            side["model"], side["tesseract"] = pending.get("model"), pending.get("tesseract")
        self.write_sidecar(item_id, side)

    # References ---------------------------------------------------------------

    def references(self):
        path = self.meta / "references.json"
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def set_reference(self, item_id, reference, *, forward=False):
        """Confirm a reference for one item (empty clears it). With `forward`, the
        following items that have no confirmed reference of their own inherit it,
        up to the next item with a confirmed reference."""
        with self.lock:
            items = self.scan()
            ids = [i["id"] for i in items]
            if item_id not in ids:
                raise KeyError("No such image in this folder")
            refs = self.references()
            reference = (reference or "").strip()
            # Clearing or changing an item also clears what it passed on.
            for key, value in list(refs.items()):
                if value.get("state") == "inherited" and value.get("from") == item_id:
                    del refs[key]
            if reference:
                refs[item_id] = {"reference": reference, "state": "confirmed", "at": now()}
            else:
                refs.pop(item_id, None)
            touched = [item_id]
            if reference and forward:
                for later in ids[ids.index(item_id) + 1:]:
                    if refs.get(later, {}).get("state") == "confirmed":
                        break
                    refs[later] = {"reference": reference, "state": "inherited", "from": item_id, "at": now()}
                    touched.append(later)
            write_atomic(self.meta / "references.json", json.dumps(refs, ensure_ascii=False, indent=1))
            for key in set(touched) | {k for k in ids if k not in refs}:
                self._sync_reference(key, (refs.get(key) or {}).get("reference"))
            return refs

    def _sync_reference(self, item_id, reference):
        md = self.read_md(item_id)
        if md and (md["fields"].get("reference") or None) != (reference or None):
            self.write_md(item_id, md["body"], {"reference": reference})

    # Page numbers ---------------------------------------------------------------

    def page_numbers(self):
        try:
            return json.loads((self.meta / "page_numbers.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def set_page_numbers(self, values: dict):
        """Confirm page numbers, {item_id: "12"}; an empty value clears one."""
        with self.lock:
            numbers = self.page_numbers()
            for item_id, value in values.items():
                self.item(item_id)
                value = str(value or "").strip()
                if value and (len(value) > 12 or not re.fullmatch(r"[0-9A-Za-z\-–.ivxlcdmIVXLCDM ]+", value)):
                    raise ValueError("A page number may contain only digits, letters (e.g. 12a, xiv) and dashes")
                if value:
                    numbers[item_id] = {"value": value, "at": now()}
                else:
                    numbers.pop(item_id, None)
            write_atomic(self.meta / "page_numbers.json", json.dumps(numbers, ensure_ascii=False, indent=1))
            for item_id in values:
                md = self.read_md(item_id)
                value = (numbers.get(item_id) or {}).get("value")
                if md and (md["fields"].get("page_number") or None) != value:
                    self.write_md(item_id, md["body"], {"page_number": value})
            return numbers

    def accept_clear_page_numbers(self):
        """Confirm every suggestion with clear evidence that has no confirmed number yet."""
        rows = self.summaries()
        values = {r["id"]: r["page_number_suggested"] for r in rows if r["page_number_clear"] and r["page_number_suggested"]}
        if values:
            self.set_page_numbers(values)
        return len(values)

    def page_issues(self, rows=None):
        """Gaps and repeats, from confirmed numbers and clear suggestions."""
        rows = rows if rows is not None else self.summaries()
        return pagenumbers.sequence_issues([
            {"id": r["id"], "reference": r["reference"],
             "page_number": r["page_number"] or (r["page_number_suggested"] if r["page_number_clear"] else None)}
            for r in rows])

    def catalogue(self):
        path = self.meta / "catalogue.json"
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def import_catalogue(self, raw: bytes, name: str):
        """Keep a copy of a CSV finding aid with the project (the original file is not needed later)."""
        if Path(name or "").suffix.lower() not in (".csv", ".tsv", ".txt"):
            raise ValueError("Choose a .csv file")
        entries = references.parse_catalogue(raw)
        data = {"name": Path(name).name, "imported": now(), "entries": entries}
        write_atomic(self.meta / "catalogue.json", json.dumps(data, ensure_ascii=False, indent=1))
        return data

    def remove_catalogue(self):
        (self.meta / "catalogue.json").unlink(missing_ok=True)

    # Reading and export ---------------------------------------------------------

    def search(self, query, limit=2000):
        query = (query or "").strip().lower()
        out = []
        for item in self.scan():
            md = self.read_md(item["id"])
            if not md:
                continue
            body = md["body"]
            ref = md["fields"].get("reference") or ""
            haystack = body.lower()
            at = haystack.find(query) if query else 0
            if query and at < 0 and query not in item["path"].lower() and query not in ref.lower():
                continue
            at = max(at, 0)
            snippet = body[max(0, at - 80): at + 160].replace("\n", " ")
            out.append({"id": item["id"], "path": item["path"], "page": item["page"],
                        "status": md["fields"].get("status") or "draft", "reference": ref or None,
                        "snippet": ("…" if at > 80 else "") + snippet})
            if len(out) >= limit:
                break
        return out

    def export(self, fmt, statuses=None):
        rows = []
        catalogue = (self.catalogue() or {}).get("entries") or []
        for item in self.scan():
            md = self.read_md(item["id"])
            if not md:
                continue
            status = md["fields"].get("status") or "draft"
            if statuses and status not in statuses:
                continue
            reference = md["fields"].get("reference")
            match = references.catalogue_matches(catalogue, reference)[:1] if reference and catalogue else []
            rows.append({"id": item["id"], "source": item["path"], "page": item["page"], "status": status,
                         "page_number": md["fields"].get("page_number"),
                         "reference": reference, "catalogue_title": match[0]["title"] if match else None,
                         "catalogue_date": match[0]["date"] if match else None, "text": md["body"]})
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        directory = self.output / "exports"
        if fmt == "md":
            parts = [f"# {self.source.name}\n"]
            for r in rows:
                title = r["source"] + (f", page {r['page']}" if r["page"] else "")
                meta = ([f"Status: {r['status']}"] + ([f"Reference: {r['reference']}"] if r["reference"] else [])
                        + ([f"Page number: {r['page_number']}"] if r["page_number"] else []))
                if r["catalogue_title"]:
                    meta.append(f"Catalogue: {r['catalogue_title']}" + (f" ({r['catalogue_date']})" if r["catalogue_date"] else ""))
                parts.append(f"## {title}\n\n*{' · '.join(meta)}*\n\n{r['text'].strip()}\n")
            text = "\n".join(parts)
        elif fmt == "txt":
            text = "\n\n".join(f"===== {r['source']}" + (f" p.{r['page']}" if r["page"] else "") +
                               (f" [{r['reference']}]" if r["reference"] else "") + " =====\n" + r["text"].strip()
                               for r in rows) + "\n"
        elif fmt == "csv":
            buffer = io.StringIO()
            writer = csv.DictWriter(buffer, fieldnames=list(rows[0].keys()) if rows else
                                    ["id", "source", "page", "status", "page_number", "reference", "catalogue_title", "catalogue_date", "text"])
            writer.writeheader()
            writer.writerows(rows)
            text = "﻿" + buffer.getvalue()  # Excel opens UTF-8 CSV correctly with a BOM
        elif fmt == "json":
            text = json.dumps(rows, ensure_ascii=False, indent=1)
        else:
            raise ValueError("Unknown export format")
        path = directory / f"{re.sub(r'[^A-Za-z0-9._-]+', '_', self.source.name) or 'export'}-{stamp}.{fmt}"
        write_atomic(path, text)
        return {"path": str(path), "name": path.name, "count": len(rows)}
