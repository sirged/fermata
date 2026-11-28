import logging
import os
import secrets
from pathlib import Path

import pymupdf as fitz

from .config import CACHE_DIR
from .content_hash import is_content_hash

THUMB_WIDTH = 400

log = logging.getLogger("fermata.thumbs")

# What a damaged or unusual PDF, or an unwritable cache, raises.
_PDF_ERRORS = (RuntimeError, ValueError, OSError, fitz.mupdf.FzErrorBase)


def thumb_path(file_hash: str) -> Path:
    """Raises ValueError for anything but a content hash, which could name a
    file outside the cache."""
    if not is_content_hash(file_hash):
        raise ValueError("not a content hash")
    return CACHE_DIR / "thumbs" / f"{file_hash}.png"


def generate_pdf_thumb(pdf_path: Path, file_hash: str) -> Path | None:
    """Render the first page, unless a thumbnail is already cached; None on failure.
    Written to a temporary name and renamed: a half-written PNG would count as cached."""
    try:
        out = thumb_path(file_hash)
    except ValueError:
        return None
    # A random name, created exclusively: two threads rendering one hash must
    # not write into the same temporary file.
    tmp = out.with_name(f"{out.stem}.{secrets.token_hex(8)}.tmp")
    # The scan calls this for every PDF, so an unwritable cache must read as "no
    # thumbnail", not a scan error per file.
    try:
        if out.exists():
            return out
        out.parent.mkdir(parents=True, exist_ok=True)
        with fitz.open(pdf_path) as doc:
            if doc.page_count == 0:
                return None
            page = doc[0]
            rect = page.rect
            zoom = THUMB_WIDTH / max(rect.width, 1)
            # The top of a very tall, narrow page only: rendered whole, it can
            # take hundreds of MB.
            clip = fitz.Rect(rect.x0, rect.y0, rect.x1, rect.y0 + min(rect.height, 2 * rect.width))
            pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=clip)
            os.close(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666))
            pix.save(tmp, output="png")
        os.replace(tmp, out)
        return out
    except _PDF_ERRORS:
        log.warning("couldn't make a thumbnail of %s", pdf_path.name, exc_info=True)
        return None
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def remove_thumb(file_hash: str) -> None:
    """Drop a cached thumbnail. Rows share one per hash, so the caller checks
    that no other row still has this hash."""
    try:
        thumb_path(file_hash).unlink(missing_ok=True)
    except (OSError, ValueError):
        # A leftover cache file is not worth failing the caller over.
        pass


def pdf_info(pdf_path: Path) -> tuple[int, str | None, str | None]:
    """Return (page_count, title, creator) for a PDF, tolerating bad files."""
    try:
        with fitz.open(pdf_path) as doc:
            meta = doc.metadata or {}
            return doc.page_count, meta.get("title") or None, meta.get("creator") or None
    except _PDF_ERRORS:
        log.warning("couldn't read %s as a PDF", pdf_path.name, exc_info=True)
        return 0, None, None
