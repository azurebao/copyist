"""The local web app. Listens on 127.0.0.1 only; the browser page is the interface.

Requests must carry the session cookie set when the page loads, and name a host of
127.0.0.1 or localhost, so other web pages and other computers cannot use it.
"""
from __future__ import annotations

from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hashlib
import json
import mimetypes
import os
from pathlib import Path
import secrets
import subprocess
import sys
import threading
import traceback
from urllib.parse import parse_qs, urlsplit

from . import __version__, config, images, jobs, llm, references, tesseract
from .project import Project

STATIC = Path(__file__).with_name("static")
MAX_BODY = 32 * 1024 * 1024  # a large catalogue CSV
COOKIE = "copyist_session"


class HTTPError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


class App:
    def __init__(self, settings: config.Settings):
        self.settings = settings
        self.jobs = jobs.Jobs(settings)
        self.token = secrets.token_urlsafe(32)
        self.projects: dict[str, Project] = {}
        self.lock = threading.Lock()
        self._engine = None

    # Helpers ------------------------------------------------------------------

    def engine(self, refresh=False):
        if self._engine is None or refresh:
            self._engine = tesseract.engine_info(refresh)
        return self._engine

    def project(self, source) -> Project:
        if not source:
            raise HTTPError(400, "No folder given")
        with self.lock:
            project = self.projects.get(str(Path(source).expanduser().resolve()))
        if not project:
            # A folder opened in an earlier session can be reopened from the recent list.
            recent = {r["source"]: r for r in self.settings.get("recent") or []}
            entry = recent.get(source)
            if not entry:
                raise HTTPError(404, "Open this folder first")
            project = self.open(entry["source"], entry.get("output"))
        return project

    def open(self, source, output=None):
        try:
            project = Project(source, output or None)
        except ValueError as exc:
            raise HTTPError(400, str(exc))
        project.output.mkdir(parents=True, exist_ok=True)
        with self.lock:
            self.projects[str(project.source)] = project
        self.settings.remember(str(project.source), str(project.output))
        return project

    def project_view(self, project, refresh=False):
        rows = project.summaries(refresh)
        catalogue = project.catalogue()
        return {"source": str(project.source), "output": str(project.output), "name": project.source.name,
                "counts": project.counts(rows), "items": rows, "page_issues": project.page_issues(rows),
                "catalogue": {"name": catalogue["name"], "count": len(catalogue["entries"])} if catalogue else None}

    def custom_patterns(self):
        try:
            return references.compile_custom(self.settings.get("reference_patterns") or "")
        except ValueError:
            return []

    # API ------------------------------------------------------------------------

    def api(self, method, path, query, body):
        q = lambda key, default=None: (query.get(key) or [default])[0]
        if method == "GET" and path == "/api/state":
            return {"version": __version__, "settings": self.settings.public(), "presets": config.PRESETS,
                    "engine": self.engine(refresh=q("refresh") == "1"), "heic": images.heif_available(),
                    "platform": "windows" if os.name == "nt" else sys.platform,
                    "pdf": images.pdf_available(), "recent": self.settings.get("recent") or [],
                    "model_ready": llm.configured(self.settings), "run": self.jobs.status()}
        if method == "POST" and path == "/api/settings":
            try:
                self.settings.update(body.get("changes") or {})
            except (ValueError, TypeError) as exc:
                raise HTTPError(400, str(exc))
            return {"settings": self.settings.public(), "model_ready": llm.configured(self.settings)}
        if method == "POST" and path == "/api/model/test":
            try:
                return llm.test_connection(self.settings)
            except llm.ModelError as exc:
                raise HTTPError(400, str(exc))
        if method == "POST" and path == "/api/model/list":
            try:
                return {"models": llm.list_models(self.settings)}
            except llm.ModelError as exc:
                raise HTTPError(400, str(exc))
        if method == "GET" and path == "/api/browse":
            return browse(q("path"))
        if method == "POST" and path == "/api/project/open":
            project = self.open(body.get("source") or "", body.get("output"))
            return self.project_view(project, refresh=True)
        if method == "POST" and path == "/api/project/forget":
            self.settings.forget(body.get("source") or "")
            return {"recent": self.settings.get("recent")}
        if method == "GET" and path == "/api/project":
            return self.project_view(self.project(q("source")), refresh=q("refresh") == "1")
        if method == "GET" and path == "/api/item":
            return self.item_view(self.project(q("source")), q("id"))
        if method == "POST" and path == "/api/item/save":
            project = self.project(body.get("source"))
            try:
                project.save(body.get("id"), str(body.get("body") or ""), body.get("status"))
            except (KeyError, ValueError) as exc:
                raise HTTPError(400, str(exc))
            return self.item_view(project, body.get("id"))
        if method == "POST" and path == "/api/item/adopt":
            project = self.project(body.get("source"))
            try:
                project.adopt(body.get("id"), body.get("which"))
            except (KeyError, ValueError) as exc:
                raise HTTPError(400, str(exc))
            return self.item_view(project, body.get("id"))
        if method == "POST" and path == "/api/item/reference":
            project = self.project(body.get("source"))
            try:
                project.set_reference(body.get("id"), body.get("reference"), forward=bool(body.get("forward")))
            except (KeyError, ValueError) as exc:
                raise HTTPError(400, str(exc))
            return self.item_view(project, body.get("id"))
        if method == "POST" and path == "/api/item/page-number":
            project = self.project(body.get("source"))
            try:
                project.set_page_numbers({body.get("id"): body.get("value")})
            except (KeyError, ValueError) as exc:
                raise HTTPError(400, str(exc))
            return self.item_view(project, body.get("id"))
        if method == "POST" and path == "/api/page-numbers/accept":
            project = self.project(body.get("source"))
            count = project.accept_clear_page_numbers()
            return {"accepted": count, **self.project_view(project)}
        if method == "POST" and path == "/api/run":
            return self.run(body)
        if method == "POST" and path == "/api/run/stop":
            return {"stopping": self.jobs.stop()}
        if method == "GET" and path == "/api/run":
            return {"run": self.jobs.status(float(q("since", "0") or 0))}
        if method == "GET" and path == "/api/search":
            return {"results": self.project(q("source")).search(q("q", ""))}
        if method == "POST" and path == "/api/export":
            project = self.project(body.get("source"))
            try:
                return project.export(body.get("format"), body.get("statuses") or None)
            except ValueError as exc:
                raise HTTPError(400, str(exc))
        if method == "POST" and path == "/api/catalogue/import":
            project = self.project(body.get("source"))
            try:
                data = project.import_catalogue(str(body.get("content") or "").encode("utf-8"), body.get("name") or "")
            except ValueError as exc:
                raise HTTPError(400, str(exc))
            return {"catalogue": {"name": data["name"], "count": len(data["entries"])}}
        if method == "POST" and path == "/api/catalogue/remove":
            self.project(body.get("source")).remove_catalogue()
            return {"catalogue": None}
        if method == "GET" and path == "/api/catalogue":
            catalogue = self.project(q("source")).catalogue() or {"entries": []}
            needle = (q("q", "") or "").lower()
            entries = [e for e in catalogue["entries"] if not needle or needle in
                       (e["reference"] + " " + e["title"] + " " + e["description"]).lower()]
            return {"entries": entries[:300], "total": len(entries)}
        if method == "POST" and path == "/api/languages/download":
            try:
                result = tesseract.download_language(str(body.get("code") or ""))
            except ValueError as exc:
                raise HTTPError(400, str(exc))
            except OSError as exc:
                raise HTTPError(502, f"Could not download the language: {exc}")
            return {"downloaded": result, "engine": self.engine(refresh=True)}
        if method == "POST" and path == "/api/references/test":
            try:
                custom = references.compile_custom(str(body.get("patterns") or ""))
            except ValueError as exc:
                raise HTTPError(400, str(exc))
            return {"references": references.find_references(str(body.get("text") or "")[:20000], custom)}
        if method == "POST" and path == "/api/reveal":
            reveal(self.project(body.get("source")).output)
            return {"ok": True}
        raise HTTPError(404, "Not found")

    def item_view(self, project, item_id):
        try:
            item = project.item(item_id)
        except KeyError as exc:
            raise HTTPError(404, str(exc))
        summary = project.summary(item)
        md = project.read_md(item_id)
        side = project.read_sidecar(item_id) or {}
        ids = [i["id"] for i in project.scan()]
        at = ids.index(item_id)
        catalogue = (project.catalogue() or {}).get("entries") or []
        reference = summary["reference"]
        refs = project.references().get(item_id) or {}
        text = md["body"] if md else ""
        tess = side.get("tesseract") or {}
        model = side.get("model") or {}
        return {
            "summary": summary, "body": text, "fields": md["fields"] if md else {},
            "file": str(md["path"]) if md else None,
            "tesseract": {k: tess.get(k) for k in ("text", "status", "mean_engine_confidence", "rotation_clockwise",
                                                   "review_reasons", "low_confidence_words", "language")} if tess else None,
            "model": {k: model.get(k) for k in ("text", "model", "provider", "error", "elapsed_seconds", "usage", "truncated")} if model else None,
            "page_number": {"value": summary["page_number"], **(side.get("page_number") or {})},
            "pending": side.get("pending"), "warnings": side.get("warnings") or [],
            "error": side.get("error"), "processed_at": side.get("processed_at"),
            "reference_candidates": side.get("reference_candidates") or
                                    references.find_references(text, self.custom_patterns()),
            "reference": {"value": reference, "state": refs.get("state"), "from": refs.get("from")},
            "catalogue_matches": references.catalogue_matches(catalogue, reference)[:5] if reference and catalogue else [],
            "catalogue_suggestions": references.suggest(catalogue, text, custom=self.custom_patterns()) if catalogue and not reference else [],
            "has_catalogue": bool(catalogue),
            "prev": ids[at - 1] if at > 0 else None, "next": ids[at + 1] if at + 1 < len(ids) else None,
            "position": at + 1, "total": len(ids)}

    def run(self, body):
        project = self.project(body.get("source"))
        mode = body.get("mode") or self.settings.get("mode")
        if mode not in config.MODES:
            raise HTTPError(400, "Unknown mode")
        if mode in ("model", "both") and not llm.configured(self.settings):
            raise HTTPError(400, "No model is set up yet. Choose one in Settings, or read with Tesseract only.")
        engine = self.engine()
        languages = body.get("languages") or self.settings.get("languages")
        if mode in ("tesseract", "both"):
            if not engine["found"] and mode == "tesseract":
                raise HTTPError(400, "Tesseract is not installed. See the installation guide.")
            missing = [l for l in languages if engine["found"] and l not in engine["languages"]]
            if missing:
                raise HTTPError(400, "These OCR languages are not installed: " + ", ".join(missing))
        rotation = body.get("rotation")
        if rotation not in (None, 0, 90, 180, 270):
            raise HTTPError(400, "Rotation must be 0, 90, 180 or 270")
        try:
            return {"run": self.jobs.start(project, body.get("ids") or [], mode=mode, languages=languages,
                                           rotation=rotation)}
        except (RuntimeError, ValueError) as exc:
            raise HTTPError(409, str(exc))

    # Media --------------------------------------------------------------------

    def image(self, query):
        project = self.project((query.get("source") or [None])[0])
        item_id = (query.get("id") or [""])[0]
        size = int((query.get("size") or ["1600"])[0])
        size = max(160, min(4000, size))
        try:
            path, page = project.source_file(item_id)
        except ValueError as exc:
            raise HTTPError(404, str(exc))
        st = path.stat()
        key = hashlib.sha1(f"{item_id}|{st.st_size}|{st.st_mtime_ns}|{size}".encode()).hexdigest()[:24]
        cache = project.meta / "previews" / (key + ".jpg")
        if not cache.is_file():
            data = images.jpeg_bytes(images.open_image(path, page), size, quality=85)
            cache.parent.mkdir(parents=True, exist_ok=True)
            tmp = cache.with_suffix(".tmp")
            tmp.write_bytes(data)
            os.replace(tmp, cache)
        return cache.read_bytes()

    def witness(self, query):
        project = self.project((query.get("source") or [None])[0])
        name = (query.get("name") or [""])[0]
        folder = (project.meta / "witness").resolve()
        path = (folder / name).resolve()
        if path.parent != folder or not path.is_file() or path.suffix != ".png":
            raise HTTPError(404, "Not found")
        return path.read_bytes()

    def download(self, query):
        project = self.project((query.get("source") or [None])[0])
        name = (query.get("name") or [""])[0]
        path = (project.output / "exports" / name).resolve()
        if path.parent != (project.output / "exports").resolve() or not path.is_file():
            raise HTTPError(404, "Not found")
        return path


def browse(path=None):
    """Folders inside a folder, for the folder picker. Shows folder names only."""
    base = Path(path).expanduser() if path else Path.home()
    try:
        base = base.resolve()
        entries = sorted(base.iterdir(), key=lambda p: p.name.lower())
    except OSError:
        raise HTTPError(400, "Cannot open that folder")
    dirs, count = [], 0
    for entry in entries:
        if entry.name.startswith("."):
            continue
        try:
            if entry.is_dir():
                dirs.append({"name": entry.name, "path": str(entry)})
            elif entry.suffix.lower() in images.IMAGE_TYPES | images.PDF_TYPES:
                count += 1
        except OSError:
            continue
    roots = [{"name": "Home", "path": str(Path.home())}]
    if os.name == "nt":
        roots += [{"name": f"{d}:", "path": f"{d}:\\"} for d in windows_drives()]
    if sys.platform == "darwin" and Path("/Volumes").is_dir():
        roots += [{"name": v.name, "path": str(v)} for v in Path("/Volumes").iterdir() if not v.name.startswith(".")]
    return {"path": str(base), "parent": str(base.parent) if base.parent != base else None,
            "dirs": dirs, "images": count, "roots": roots}


def windows_drives():
    import string
    return [d for d in string.ascii_uppercase if os.path.exists(f"{d}:\\")]


def reveal(path: Path):
    if sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    elif os.name == "nt":
        os.startfile(str(path))  # type: ignore[attr-defined]
    else:
        subprocess.Popen(["xdg-open", str(path)])


def handler_for(app: App, port_holder: dict):
    class Handler(BaseHTTPRequestHandler):
        server_version = "Copyist"
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):  # quiet: paths can contain private folder names
            pass

        def _host_ok(self):
            host = (self.headers.get("Host") or "").lower()
            port = port_holder["port"]
            return host in (f"127.0.0.1:{port}", f"localhost:{port}")

        def _session_ok(self):
            jar = cookies.SimpleCookie(self.headers.get("Cookie") or "")
            value = jar.get(COOKIE)
            return bool(value) and secrets.compare_digest(value.value, app.token)

        def _send(self, status, data: bytes, content_type, extra=None):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            for key, value in (extra or {}).items():
                self.send_header(key, value)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)

        def _json(self, status, value):
            self._send(status, json.dumps(value, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

        def do_GET(self):
            self._handle("GET")

        def do_POST(self):
            self._handle("POST")

        def _handle(self, method):
            url = urlsplit(self.path)
            path, query = url.path, parse_qs(url.query)
            try:
                if not self._host_ok():
                    raise HTTPError(403, "Forbidden")
                if method == "GET" and path in ("/", "/index.html"):
                    page = (STATIC / "index.html").read_bytes()
                    self._send(200, page, "text/html; charset=utf-8", {
                        "Set-Cookie": f"{COOKIE}={app.token}; Path=/; HttpOnly; SameSite=Strict",
                        "Content-Security-Policy": "default-src 'self'; img-src 'self' data: blob:; style-src 'self'; "
                                                   "script-src 'self'; connect-src 'self'; frame-ancestors 'none'"})
                    return
                if method == "GET" and path.startswith("/static/"):
                    name = path[len("/static/"):]
                    target = (STATIC / name).resolve()
                    if STATIC.resolve() not in target.parents or not target.is_file():
                        raise HTTPError(404, "Not found")
                    kind = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
                    if kind.startswith("text/") or kind in ("application/javascript", "application/json"):
                        kind += "; charset=utf-8"
                    self._send(200, target.read_bytes(), kind)
                    return
                if not self._session_ok():
                    raise HTTPError(401, "Reload the Copyist page")
                if method == "GET" and path == "/media/image":
                    self._send(200, app.image(query), "image/jpeg")
                    return
                if method == "GET" and path == "/media/witness":
                    self._send(200, app.witness(query), "image/png")
                    return
                if method == "GET" and path == "/media/export":
                    target = app.download(query)
                    self._send(200, target.read_bytes(), mimetypes.guess_type(target.name)[0] or "application/octet-stream",
                               {"Content-Disposition": f'attachment; filename="{target.name}"'})
                    return
                if not path.startswith("/api/"):
                    raise HTTPError(404, "Not found")
                body = {}
                if method == "POST":
                    if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                        raise HTTPError(415, "JSON required")
                    length = int(self.headers.get("Content-Length") or 0)
                    if length > MAX_BODY:
                        raise HTTPError(413, "Too large")
                    body = json.loads(self.rfile.read(length) or b"{}")
                    if not isinstance(body, dict):
                        raise HTTPError(400, "Bad request")
                self._json(200, app.api(method, path, query, body))
            except HTTPError as exc:
                self._json(exc.status, {"error": str(exc)})
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception as exc:
                traceback.print_exc()
                try:
                    self._json(500, {"error": f"{type(exc).__name__}: {exc}"})
                except OSError:
                    pass

    return Handler


def serve(port=8765, open_browser=True, settings=None):
    app = App(settings or config.Settings())
    holder = {"port": port}
    for attempt in range(20):
        try:
            server = ThreadingHTTPServer(("127.0.0.1", port + attempt), handler_for(app, holder))
            break
        except OSError:
            continue
    else:
        raise SystemExit(f"No free port between {port} and {port + 19}")
    holder["port"] = server.server_address[1]
    server.daemon_threads = True
    url = f"http://127.0.0.1:{holder['port']}/"
    print(f"Copyist {__version__} is running at {url}")
    print("Keep this window open while you work. Press Ctrl+C to stop.")
    if open_browser:
        import webbrowser
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        app.jobs.stop()
        server.server_close()
    return app
