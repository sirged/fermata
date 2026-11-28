"""The music-font glyphs drawn on a page, as GlyphEvents with ink positions, and
the page-level queries tabextract makes of them."""

import collections
import io
import weakref

from .fonts import _INK_CACHE_ATTR, _doc_cache, _ink_boxes, _ttfont_class, load_music_fonts
from .tables import (
    DIGIT_CATS, DOT_LIKE_CATS, NAVIGATION_CATS, SMUFL_CODE_MAP, SMUFL_MIN_MAPPED_GLYPHS,
    SMUFL_RANGE, smufl_unknown_kind,
)


class GlyphEvent:
    """One music-font glyph the page drew. (x0, y0, x1, y1) is the metrics box, up
    to half a space off the ink, so `yc` and `stem_edges` use the outline's ink."""

    __slots__ = ("family", "gid", "category", "x0", "y0", "x1", "y1", "code",
                 "smufl", "baseline_y", "ink_y0", "ink_y1", "ink_x0", "ink_x1")

    def __init__(self, family, gid, category, bbox, code, smufl=False,
                 baseline_y=None, ink=None, ink_x=None):
        self.family = family
        self.gid = gid
        self.category = category
        self.x0, self.y0, self.x1, self.y1 = bbox
        self.code = code
        self.smufl = smufl
        # The baseline is the glyph's registration point; ink is None where the
        # font couldn't supply it.
        self.baseline_y = baseline_y
        self.ink_y0, self.ink_y1 = ink if ink is not None else (None, None)
        self.ink_x0, self.ink_x1 = ink_x if ink_x is not None else (None, None)

    @property
    def calibration_key(self):
        """Calibration key: the codepoint for SMuFL (gids are per file), else gid."""
        return f"U+{self.code:04X}" if self.smufl else self.gid

    @property
    def xc(self):
        return (self.x0 + self.x1) / 2

    @property
    def ink_measured(self):
        """Whether the ink extent was read, giving sub-space precision."""
        return self.ink_y0 is not None

    @property
    def stem_edges(self):
        """(left, right) where a stem may attach: ink edges, else the box's."""
        if self.ink_x0 is not None:
            return self.ink_x0, self.ink_x1
        return self.x0, self.x1

    @property
    def yc(self):
        """The ink centre y, else the baseline, else the box centre.
        A rest's baseline sits on the line grid either way, so check ink_measured."""
        if self.ink_y0 is not None:
            return (self.ink_y0 + self.ink_y1) / 2
        if self.baseline_y is not None:
            return self.baseline_y
        return (self.y0 + self.y1) / 2

    @property
    def width(self):
        return self.x1 - self.x0

    @property
    def height(self):
        return self.y1 - self.y0

    def __repr__(self):
        return f"<{self.category or '?'} g{self.gid} @({self.x0:.1f},{self.y0:.1f})>"


class PageGlyphs:
    """One page's music-font glyphs, decoded once, with font warnings."""

    __slots__ = ("events", "fonts", "unknown", "warnings")

    def __init__(self, events, fonts, unknown, warnings):
        self.events = events
        self.fonts = fonts
        self.unknown = unknown
        self.warnings = warnings

    def __iter__(self):
        # kept tuple-unpackable: (events, fonts, unknown)
        return iter((self.events, self.fonts, self.unknown))


# Per-page caches (decoders run once per staff), weakly keyed on the Page.
_GLYPH_EVENTS_CACHE = weakref.WeakKeyDictionary()
_DRAWINGS_CACHE = weakref.WeakKeyDictionary()


def page_drawings(page):
    """page.get_drawings(), memoised: each call re-parses the content stream."""
    cached = _DRAWINGS_CACHE.get(page)
    if cached is None:
        try:
            cached = page.get_drawings()
        except Exception:
            # Not cached, so a failure isn't remembered as a blank page.
            return []
        _DRAWINGS_CACHE[page] = cached
    return cached


def _embedded_font_names(doc, page):
    """Basefont names on this page that have an embedded font program."""
    names = set()
    try:
        fonts = page.get_fonts(full=True)
    except Exception:
        return names
    for f in fonts:
        xref, ext, _ftype, basefont = f[0], f[1], f[2], f[3]
        if not ext or ext in ("n/a", "none"):
            continue
        try:
            content = doc.extract_font(xref)
        except Exception:
            continue
        if isinstance(content, tuple):
            content = content[-1]
        if content:
            names.add(basefont.split("+")[-1])
    return names


def _ink_boxes_by_name(doc, page):
    """A function from a basefont name to its _InkBoxes, loaded lazily.
    None for a name shared by several resources: the trace names only the font."""
    cache = _doc_cache(doc, _INK_CACHE_ATTR)
    xrefs = collections.defaultdict(set)
    try:
        fonts = page.get_fonts(full=True)
    except Exception:
        fonts = []
    for f in fonts:
        xref, ext, _ftype, basefont = f[0], f[1], f[2], f[3]
        if not ext or ext in ("n/a", "none"):
            continue
        xrefs[basefont.split("+")[-1]].add(xref)
    resolved = {}

    def resolve(name):
        if name not in resolved:
            refs = xrefs.get(name) or ()
            boxes = None
            if len(refs) == 1:
                xref = next(iter(refs))
                if xref not in cache:
                    cache[xref] = _load_ink_boxes(doc, xref)
                boxes = cache[xref]
            resolved[name] = boxes
        return resolved[name]

    return resolve


def _load_ink_boxes(doc, xref):
    """The ink boxes of one embedded font resource, or None. Never raises."""
    ttfont_cls = _ttfont_class()
    if ttfont_cls is None:
        return None
    try:
        content = doc.extract_font(xref)
        if isinstance(content, tuple):
            content = content[-1]
        if not content:
            return None
        tt = ttfont_cls(io.BytesIO(content), fontNumber=0)
        if "glyf" not in tt:
            return None
    except Exception:
        return None
    return _ink_boxes(tt)


def _ink_scale(span):
    """The span's font size, to scale an em ink box; None if rotated or unsized."""
    size = span.get("size")
    if not size or size <= 0:
        return None
    d = span.get("dir")
    if d is not None and (abs(d[0] - 1.0) > 1e-6 or abs(d[1]) > 1e-6):
        return None
    return size


def _ink_span_on_page(reader, gid, origin_y, size):
    """(ink top, ink bottom) in page points, or None. Font y is flipped."""
    if reader is None or size is None or origin_y is None:
        return None
    em = reader.span(gid)
    if em is None:
        return None
    ymin, ymax = em
    return origin_y - ymax * size, origin_y - ymin * size


def _ink_x_on_page(reader, gid, origin_x, size):
    """(ink left, ink right) in page points, or None. No flip on this axis."""
    if reader is None or size is None or origin_x is None:
        return None
    em = reader.xspan(gid)
    if em is None:
        return None
    xmin, xmax = em
    return origin_x + xmin * size, origin_x + xmax * size


def _smufl_music_fonts(doc, page, trace):
    """Fonts on this page to read as SMuFL: embedded, drawing a notehead, and not
    mapped only by U+E000 + gid (a fallback that puts text on SMuFL codepoints)."""
    embedded = _embedded_font_names(doc, page)
    mapped = collections.Counter()
    noteheads = collections.Counter()
    identity_only = collections.defaultdict(lambda: True)
    for span in trace:
        chars = span.get("chars")
        if not chars:
            continue
        name = span.get("font", "").split("+")[-1]
        for code, gid, _origin, _bbox in chars:
            if code not in SMUFL_CODE_MAP:
                continue
            mapped[name] += 1
            if code != 0xE000 + gid:
                identity_only[name] = False
            if smufl_unknown_kind(code) == "notehead":
                noteheads[name] += 1
    return {name for name, count in mapped.items()
            if count >= SMUFL_MIN_MAPPED_GLYPHS
            and noteheads[name]
            and not identity_only[name]
            and name in embedded}


def extract_glyph_events(page):
    """Classify every char drawn in a music font; returns a PageGlyphs.
    Unrecognised glyphs get category None and are listed in `unknown`."""
    cached = _GLYPH_EVENTS_CACHE.get(page)
    if cached is not None:
        return cached

    fonts, warnings = load_music_fonts(page.parent, page)
    try:
        trace = page.get_texttrace()
    except Exception:
        trace = []
        warnings = warnings + ["page text trace could not be read"]
    # SMuFL fonts are recognised from the trace, so this comes after it.
    smufl_names = _smufl_music_fonts(page.parent, page, trace)
    if not fonts and not smufl_names:
        result = PageGlyphs([], fonts, [], warnings)
        _GLYPH_EVENTS_CACHE[page] = result
        return result

    # Ink boxes for the SMuFL path; Maestro/Opus use MusicFont.ink.
    ink_for = _ink_boxes_by_name(page.parent, page)

    events = []
    unknown = []
    for span in trace:
        # Usually already stripped of the subset tag, but not always.
        fname = span.get("font", "").split("+")[-1]
        candidates = fonts.get(fname)
        if not candidates:
            # Once any font qualifies as SMuFL, every font's SMuFL-range glyphs
            # are taken: engravers draw missing symbols from a fallback font.
            if not smufl_names:
                continue
            size = _ink_scale(span)
            reader = ink_for(fname)
            for ch in span.get("chars", []):
                code, gid, origin, bbox = ch
                if not SMUFL_RANGE[0] <= code <= SMUFL_RANGE[1]:
                    # plain text (rehearsal marks, fingerings), not a symbol
                    continue
                ox = origin[0] if origin else None
                oy = origin[1] if origin else None
                ev = GlyphEvent(fname, gid, SMUFL_CODE_MAP.get(code), bbox, code, smufl=True,
                                baseline_y=oy,
                                ink=_ink_span_on_page(reader, gid, oy, size),
                                ink_x=_ink_x_on_page(reader, gid, ox, size))
                events.append(ev)
                if ev.category is None:
                    unknown.append(ev)
            continue
        size = _ink_scale(span)
        for ch in span.get("chars", []):
            code, gid, origin, bbox = ch
            # Try each same-named resource until one knows this GID.
            cat = None
            reader = None
            for mf in candidates:
                c = mf.category(gid)
                if c is not None:
                    cat = c
                    reader = mf.ink
                    break
            if reader is None and len(candidates) == 1:
                # An unrecognised glyph can still be placed when there's one resource.
                reader = candidates[0].ink
            ox = origin[0] if origin else None
            oy = origin[1] if origin else None
            ev = GlyphEvent(fname, gid, cat, bbox, code, baseline_y=oy,
                            ink=_ink_span_on_page(reader, gid, oy, size),
                            ink_x=_ink_x_on_page(reader, gid, ox, size))
            events.append(ev)
            if cat is None:
                unknown.append(ev)
    result = PageGlyphs(events, fonts, unknown, warnings)
    _GLYPH_EVENTS_CACHE[page] = result
    return result


def dot_like_glyph_events(page, y0, y1, x0, x1):
    """Dot-shaped glyph events (DOT_LIKE_CATS) centred in this box, x-sorted."""
    glyphs = extract_glyph_events(page)
    return sorted(
        (e for e in glyphs.events
         if e.category in DOT_LIKE_CATS and y0 <= e.yc <= y1 and x0 <= e.xc <= x1),
        key=lambda e: e.xc)


def navigation_glyph_events(page):
    """Every segno and coda sign drawn on this page, x-sorted."""
    glyphs = extract_glyph_events(page)
    return sorted((e for e in glyphs.events if e.category in NAVIGATION_CATS),
                  key=lambda e: e.x0)


def navigation_digit_events(page):
    """Every music-font digit drawn on this page, x-sorted, for numbering signs.
    digit0 isn't in MAESTRO_GID_MAP, so a sign numbered 10 loses its '0'."""
    glyphs = extract_glyph_events(page)
    return sorted((e for e in glyphs.events if e.category in DIGIT_CATS),
                  key=lambda e: e.x0)
