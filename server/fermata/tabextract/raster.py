"""Whether a page is a picture of music rather than vector engraving."""

from __future__ import annotations

import pymupdf as fitz

from .. import glyph_rhythm as glyph


# A page is a scan when its images, whole or in strips, cover this share of it;
# engraved pages carry no images that size.
_SCAN_IMAGE_SHARE = 0.5
# Fewer drawn items than a tab staff has lines cannot hold a staff, so over a
# page-sized image they are a border or a stamp, not engraving.
_SCAN_STRAY_DRAWN_ITEMS = 6


def _has_visible_text(page) -> bool:
    """Whether any non-blank text on the page is actually drawn. OCR text lies
    over a scan in render mode 3 (invisible), so it does not count."""
    try:
        trace = page.get_texttrace()
    except Exception:
        return bool(page.get_text("text").strip())
    for span in trace:
        if span.get("type") == 3 or span.get("opacity", 1.0) == 0:
            continue
        if any(chr(char[0]).strip() for char in span.get("chars", ())):
            return True
    return False


def _image_share(page) -> float:
    """The share of the page its placed images cover together (their union),
    from 0 to 1, so a scan placed as strips counts as a whole page."""
    area = abs(page.rect)
    if not area:
        return 0.0
    try:
        infos = page.get_image_info()
    except Exception:
        return 0.0
    rects = [r for r in (fitz.Rect(info["bbox"]) & page.rect for info in infos)
             if not r.is_empty]
    return min(1.0, _union_area(rects) / area)


def _union_area(rects) -> float:
    """Area covered by axis-aligned rectangles, overlaps counted once."""
    xs = sorted({x for r in rects for x in (r.x0, r.x1)})
    total = 0.0
    for left, right in zip(xs, xs[1:]):
        spans = sorted((r.y0, r.y1) for r in rects if r.x0 <= left and r.x1 >= right)
        covered, top, bottom = 0.0, None, None
        for y0, y1 in spans:
            if bottom is None or y0 > bottom:
                if bottom is not None:
                    covered += bottom - top
                top, bottom = y0, y1
            else:
                bottom = max(bottom, y1)
        if bottom is not None:
            covered += bottom - top
        total += covered * (right - left)
    return total


def _page_is_raster(page) -> bool:
    """Whether a page is a picture of music: nothing drawn or written, or mostly
    images with too little drawn and written over them to be engraving."""
    drawings = glyph.page_drawings(page)
    image_page = _image_share(page) >= _SCAN_IMAGE_SHARE
    if not drawings:
        return image_page or not _has_visible_text(page)
    if not image_page:
        return False
    if sum(len(d.get("items", ())) for d in drawings) < _SCAN_STRAY_DRAWN_ITEMS:
        return True
    return not _has_visible_text(page)
