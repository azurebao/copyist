"""Command line: `copyist` opens the app; `copyist ocr FOLDER` runs without a browser."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import sys

from . import __version__, config, images, llm, tesseract


def main(argv=None):
    parser = argparse.ArgumentParser(prog="copyist", description="Turn photographs and scans into checked, searchable text.")
    parser.add_argument("--version", action="version", version=f"copyist {__version__}")
    commands = parser.add_subparsers(dest="command")

    serve = commands.add_parser("serve", help="open the app in your browser (the default)")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument("--no-browser", action="store_true", help="do not open a browser window")

    ocr = commands.add_parser("ocr", help="transcribe a folder without the browser")
    ocr.add_argument("folder")
    ocr.add_argument("--output", help="output folder (default: FOLDER/copyist-output)")
    ocr.add_argument("--mode", choices=config.MODES, help="tesseract, model or both (default: your setting)")
    ocr.add_argument("--lang", help="Tesseract languages, e.g. eng or eng+fra (default: your setting)")
    ocr.add_argument("--all", action="store_true", help="also redo items that already have a transcription")

    commands.add_parser("doctor", help="check that everything Copyist needs is installed")

    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")  # e.g. a Windows console in a legacy code page
        except (AttributeError, ValueError):
            pass
    args = parser.parse_args(argv)
    if args.command in (None, "serve"):
        from .server import serve as run_server
        run_server(port=getattr(args, "port", 8765), open_browser=not getattr(args, "no_browser", False))
        return 0
    if args.command == "doctor":
        return doctor()
    if args.command == "ocr":
        return batch(args)
    return 0


def doctor():
    ok = True
    print(f"Copyist {__version__}, Python {sys.version.split()[0]}")
    engine = tesseract.engine_info()
    if engine["found"]:
        print(f"  ✓ Tesseract: {engine['version']} ({len(engine['languages'])} languages: "
              f"{', '.join(engine['languages'][:12])}{' …' if len(engine['languages']) > 12 else ''})")
    else:
        ok = False
        print("  ✗ Tesseract is not installed. Run the installer again, or see the README.")
    print(f"  {'✓' if images.heif_available() else '–'} iPhone photos (HEIC)")
    print(f"  {'✓' if images.pdf_available() else '–'} PDF files")
    settings = config.Settings()
    if llm.configured(settings):
        print(f"  ✓ Model: {settings.get('model')} via {settings.get('preset')}")
    else:
        print("  – No model set up (Tesseract only). Choose one in the app's Settings.")
    print(f"  Settings file: {settings.path}")
    return 0 if ok else 1


def batch(args):
    from .pipeline import process
    from .project import Project
    settings = config.Settings()
    mode = args.mode or settings.get("mode")
    if mode in ("model", "both") and not llm.configured(settings):
        if mode == "model":
            print("No model is set up. Open the app (run `copyist`) and choose one in Settings.", file=sys.stderr)
            return 2
        print("No model is set up; reading with Tesseract only.")
        mode = "tesseract"
    if mode in ("tesseract", "both") and not tesseract.find_tesseract():
        print("Tesseract is not installed.", file=sys.stderr)
        return 2
    languages = args.lang.split("+") if args.lang else settings.get("languages")
    project = Project(args.folder, args.output)
    rows = project.summaries(refresh=True)
    todo = [r["id"] for r in rows if args.all or r["status"] in ("new", "failed", "empty")]
    print(f"{len(rows)} pages found, {len(todo)} to read. Results go to {project.output}")
    done = 0

    def one(item_id):
        nonlocal done
        try:
            summary = process(project, item_id, settings, mode=mode, languages=languages)
            status = summary["status"]
        except Exception as exc:
            status = f"failed ({type(exc).__name__}: {exc})"
        done += 1
        print(f"[{done}/{len(todo)}] {item_id}: {status}", flush=True)

    try:
        with ThreadPoolExecutor(max_workers=int(settings.get("workers") or 1)) as pool:
            list(pool.map(one, todo))
    except KeyboardInterrupt:
        print("\nStopped. Finished pages are saved; run again to continue.")
        return 130
    counts = project.counts(project.summaries())
    print(f"Done: {counts['draft']} drafts, {counts['checked']} checked, {counts['failed']} failed, {counts['empty']} empty.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
