"""Find source images (and PDF pages) in a folder, and open them as upright pictures.

Source files are only ever read, never changed.
"""
from __future__ import annotations

import hashlib
import io
from pathlib import Path, PurePosixPath

IMAGE_TYPES = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp", ".bmp", ".gif", ".heic", ".heif"}
PDF_TYPES = {".pdf"}
SKIP_DIRS = {"__pycache__", "node_modules", "$RECYCLE.BIN", "System Volume Information"}
PDF_SCALE = 300 / 72  # render PDF pages at 300 dpi


def heif_available():
    try:
        import pillow_heif  # noqa: F401
        return True
    except ImportError:
        return False


def pdf_available():
    try:
        import pypdfium2  # noqa: F401
        return True
    except ImportError:
        return False


def _register_heif():
    try:
        import pillow_heif
        pillow_heif.register_heif_opener()
    except ImportError:
        pass


def pdf_page_count(path):
    import pypdfium2 as pdfium
    pdf = pdfium.PdfDocument(str(path))
    try:
        return len(pdf)
    finally:
        pdf.close()


def scan(source: Path, exclude: Path | None = None):
    """Items in reading order: one per image, one per PDF page.

    Each item: {"id", "path" (relative, posix), "page" (1-based or None), "size", "mtime"}.
    Hidden folders and the output folder are skipped.
    """
    source = Path(source).resolve()
    exclude = Path(exclude).resolve() if exclude else None
    items = []
    for path in sorted(_walk(source, exclude), key=lambda p: _natural(p.relative_to(source).as_posix())):
        rel = path.relative_to(source).as_posix()
        st = path.stat()
        suffix = path.suffix.lower()
        if suffix in PDF_TYPES:
            if not pdf_available():
                continue
            try:
                count = pdf_page_count(path)
            except Exception:  # an unreadable PDF is listed as one failed item
                count = 1
            for page in range(1, count + 1):
                items.append({"id": f"{rel}#p{page}", "path": rel, "page": page,
                              "size": st.st_size, "mtime": st.st_mtime})
        else:
            items.append({"id": rel, "path": rel, "page": None, "size": st.st_size, "mtime": st.st_mtime})
    return items


def _walk(root: Path, exclude):
    try:
        entries = list(root.iterdir())
    except OSError:
        return
    for entry in entries:
        if entry.name.startswith(".") or entry.name in SKIP_DIRS:
            continue
        if entry.is_dir() and not entry.is_symlink():
            if exclude and entry.resolve() == exclude:
                continue
            yield from _walk(entry, exclude)
        elif entry.is_file():
            suffix = entry.suffix.lower()
            if suffix in IMAGE_TYPES and (suffix not in {".heic", ".heif"} or heif_available()):
                yield entry
            elif suffix in PDF_TYPES:
                yield entry


def _natural(text):
    """Sort IMG_2 before IMG_10."""
    import re
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", text)]


def split_id(item_id: str):
    """'a/b.pdf#p3' -> ('a/b.pdf', 3); 'a/b.jpg' -> ('a/b.jpg', None)."""
    if "#p" in item_id:
        path, _, page = item_id.rpartition("#p")
        if page.isdigit() and Path(path).suffix.lower() in PDF_TYPES:
            return path, int(page)
    return item_id, None


def resolve(source: Path, item_id: str) -> tuple[Path, int | None]:
    """The source file for an item id, refusing anything outside the source folder."""
    rel, page = split_id(item_id)
    pure = PurePosixPath(rel)
    if pure.is_absolute() or ".." in pure.parts or not rel or "\\" in rel:
        raise ValueError("Invalid item")
    root = Path(source).resolve()
    path = (root / Path(*pure.parts)).resolve()
    if root not in path.parents or not path.is_file():
        raise ValueError("Invalid item")
    suffix = path.suffix.lower()
    if suffix not in IMAGE_TYPES | PDF_TYPES:
        raise ValueError("Not an image")
    return path, page


def open_image(path: Path, page: int | None = None):
    """An upright RGB PIL image: EXIF orientation applied; PDF pages rendered at 300 dpi."""
    from PIL import Image, ImageOps
    if Path(path).suffix.lower() in PDF_TYPES:
        import pypdfium2 as pdfium
        pdf = pdfium.PdfDocument(str(path))
        try:
            rendered = pdf[(page or 1) - 1].render(scale=PDF_SCALE).to_pil()
        finally:
            pdf.close()
        return rendered.convert("RGB")
    if Path(path).suffix.lower() in {".heic", ".heif"}:
        _register_heif()
    with Image.open(path) as original:
        original.seek(0)
        return ImageOps.exif_transpose(original).convert("RGB")


def jpeg_bytes(image, max_side=2000, quality=88):
    """A resized JPEG copy for previews and for sending to a model."""
    from PIL import Image
    copy = image.copy()
    if max_side and max(copy.size) > max_side:
        copy.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    copy.save(buffer, "JPEG", quality=quality, optimize=True)
    return buffer.getvalue()


def sha256_file(path: Path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()
