"""Loads the music fonts a page embeds; a Maestro subset's glyph IDs are trusted
only once its outlines match the calibrated fingerprint."""

import collections
import hashlib
import io
import struct

from .tables import (
    MAESTRO_FINGERPRINT_MIN_GLYPHS, MAESTRO_GID_MAP, MAESTRO_GLYF_DIGESTS, OPUS_NAME_MAP,
    OPUS_SPECIAL_NAME_MAP,
)

# fontTools is imported lazily: this module loads at server start, and a broken
# install should only disable glyph decoding (spacing fallback), not the server.
_TTFONT = None
_TTFONT_STATE = "unloaded"  # "unloaded" | "ok" | "missing"


def _ttfont_class():
    global _TTFONT, _TTFONT_STATE
    if _TTFONT_STATE == "unloaded":
        try:
            from fontTools.ttLib import TTFont
        except Exception:
            _TTFONT, _TTFONT_STATE = None, "missing"
        else:
            _TTFONT, _TTFONT_STATE = TTFont, "ok"
    return _TTFONT


def _glyf_digests(tt, gids):
    """{gid: sha256 (32 hex) of its raw `glyf` bytes} for the GIDs this font fills."""
    out = {}
    glyf_raw = tt.getTableData("glyf")
    loca = tt["loca"]
    for gid in gids:
        if gid + 1 >= len(loca):
            continue
        seg = glyf_raw[loca[gid]:loca[gid + 1]]
        if not seg:
            continue  # slot present but unused by this subset - no evidence
        out[gid] = hashlib.sha256(seg).hexdigest()[:32]
    return out


def maestro_fingerprint_ok(tt, digests=None, min_glyphs=None):
    """(ok, detail): is this the calibrated subset MAESTRO_GID_MAP was built on?
    Another Finale version can keep the name and reorder GIDs."""
    expected = MAESTRO_GLYF_DIGESTS if digests is None else digests
    floor = MAESTRO_FINGERPRINT_MIN_GLYPHS if min_glyphs is None else min_glyphs
    try:
        found = _glyf_digests(tt, sorted(MAESTRO_GID_MAP))
    except Exception as exc:
        return False, f"could not read glyph outlines ({type(exc).__name__})"
    if not found:
        return False, "no mapped glyph outlines present"
    matched = []
    mismatched = []
    for gid, digest in sorted(found.items()):
        want = expected.get(gid)
        if want is None:
            # Never seen filled: neither confirms nor condemns the subset.
            continue
        if digest == want:
            matched.append(gid)
        else:
            mismatched.append(gid)
    if mismatched:
        return False, (
            f"{len(mismatched)} glyph outline(s) differ from the calibrated Maestro subset "
            f"(GIDs {mismatched[:6]})"
        )
    if len(matched) < floor:
        return False, (
            f"only {len(matched)} calibrated glyph outline(s) present, need {floor} to "
            "recognise the subset"
        )
    return True, f"{len(matched)} glyph outlines match the calibrated Maestro subset"


# A glyph's ink stays within a couple of ems of its origin (a clef is about 2.2),
# so a larger `glyf` box is corrupt: drop it rather than believe it.
_INK_MAX_EM = 8.0


class _InkBoxes:
    """Each glyph's ink box in one embedded font, in em fractions, from the
    TrueType glyph header (no outline parsing)."""

    __slots__ = ("_glyf", "_loca", "_upem", "_cache")

    def __init__(self, tt):
        self._glyf = tt.getTableData("glyf")
        self._loca = tt["loca"]
        self._upem = tt["head"].unitsPerEm or 1000
        self._cache = {}

    def _header(self, gid):
        """(xMin, yMin, xMax, yMax) in em fractions, or None past `loca` or empty."""
        if gid in self._cache:
            return self._cache[gid]
        out = None
        loca = self._loca
        if gid >= 0 and gid + 1 < len(loca):
            seg = self._glyf[loca[gid]:loca[gid + 1]]
            if len(seg) >= 10:
                _n, xmin, ymin, xmax, ymax = struct.unpack(">hhhhh", seg[:10])
                upem = self._upem
                out = (xmin / upem, ymin / upem, xmax / upem, ymax / upem)
        self._cache[gid] = out
        return out

    def span(self, gid):
        """(yMin, yMax) in em fractions, or None if missing or implausible."""
        box = self._header(gid)
        if box is None:
            return None
        ymin, ymax = box[1], box[3]
        if ymax > ymin and abs(ymin) <= _INK_MAX_EM and abs(ymax) <= _INK_MAX_EM:
            return ymin, ymax
        return None

    def xspan(self, gid):
        """(xMin, xMax) in em fractions, or None, as span."""
        box = self._header(gid)
        if box is None:
            return None
        xmin, xmax = box[0], box[2]
        if xmax > xmin and abs(xmin) <= _INK_MAX_EM and abs(xmax) <= _INK_MAX_EM:
            return xmin, xmax
        return None


def _ink_boxes(tt):
    """An _InkBoxes for this font, or None if unreadable. Never raises."""
    if tt is None:
        return None
    try:
        return _InkBoxes(tt)
    except Exception:
        return None


class MusicFont:
    """One embedded music font resource, mapping GIDs (Maestro) or glyph names
    (Opus) to categories. Per xref: two Opus resources can differ in glyph order."""

    __slots__ = ("family", "xref", "tt", "glyph_order", "ink")

    def __init__(self, family, xref, tt):
        self.family = family  # "Maestro" | "Opus" | "OpusSpecial"
        self.xref = xref
        self.tt = tt
        self.glyph_order = tt.getGlyphOrder() if tt else []
        # Per resource, like the glyph order: a gid means something only here.
        self.ink = _ink_boxes(tt)

    def category(self, gid):
        if self.family == "Maestro":
            return MAESTRO_GID_MAP.get(gid)
        gname = self.glyph_order[gid] if 0 <= gid < len(self.glyph_order) else None
        if gname is None:
            return None
        if self.family == "Opus":
            return OPUS_NAME_MAP.get(gname)
        if self.family == "OpusSpecial":
            return OPUS_SPECIAL_NAME_MAP.get(gname)
        return None


# "OpusText" holds no music symbols. Only Maestro is recognised renamed (by
# digests): Opus glyph names are generic PUA labels that text fonts share too.
MUSIC_FONT_FAMILIES = ("Maestro", "Opus", "OpusSpecial")

# pymupdf's outline-flavour marker. Only TrueType (`glyf`) subsets are
# calibrated; _load_one_font also checks the real table set.
_TRUETYPE_EXTS = ("ttf",)


# Parsed fonts are cached on the Document, by xref: it can't be weak-referenced,
# and a dict keyed on id(doc) would go stale once the address is reused.
_FONT_CACHE_ATTR = "_fermata_music_font_cache"
# The same, for ink boxes of fonts with no MusicFont (_ink_boxes_by_name).
_INK_CACHE_ATTR = "_fermata_ink_box_cache"


def _doc_cache(doc, attr):
    cache = getattr(doc, attr, None)
    if cache is None:
        cache = {}
        try:
            setattr(doc, attr, cache)
        except Exception:
            pass  # uncacheable document: still correct, just not memoised
    return cache


def _font_cache(doc):
    return _doc_cache(doc, _FONT_CACHE_ATTR)


def _load_one_font(doc, xref, base, ext, named=True):
    """(MusicFont | None, warning | None) for one embedded font; never raises.
    With `named` False it is tried as a renamed Maestro."""
    if ext not in _TRUETYPE_EXTS:
        # CFF embeds aren't calibrated; warn only for a font named as a music font.
        if not named:
            return None, None
        return None, f"{base} is embedded with {ext!r} outlines, which this decoder is not calibrated for"
    ttfont_cls = _ttfont_class()
    if ttfont_cls is None:
        return None, "fontTools is not installed - cannot read embedded music fonts"
    try:
        content = doc.extract_font(xref)
        if isinstance(content, tuple):
            content = content[-1]
        if not content:
            return (None, f"{base} font resource is empty") if named else (None, None)
        tt = ttfont_cls(io.BytesIO(content), fontNumber=0)
        if "glyf" not in tt:
            if not named:
                return None, None
            return None, (
                f"{base} is embedded without TrueType `glyf` outlines, which this decoder "
                "is not calibrated for"
            )
        family = base
        if named and base == "Maestro":
            ok, detail = maestro_fingerprint_ok(tt)
            if not ok:
                return None, (
                    f"a font named Maestro on this page is NOT the calibrated Maestro subset "
                    f"({detail}) - its glyph IDs cannot be trusted to mean what this decoder "
                    "thinks they mean, so rhythm falls back to note spacing for it"
                )
        elif not named:
            # A possibly renamed Maestro (e.g. "CIDFont+F1"). Matched GIDs are
            # counted here to tell "no evidence" from "partial, still refused".
            found = _glyf_digests(tt, sorted(MAESTRO_GID_MAP))
            matched = [gid for gid, digest in found.items() if MAESTRO_GLYF_DIGESTS.get(gid) == digest]
            ok, detail = maestro_fingerprint_ok(tt)
            if not ok:
                if matched:
                    return None, (
                        f"font resource {xref} (named {base!r}) partially matches the "
                        f"calibrated Maestro subset ({len(matched)} glyph outline(s) match, "
                        f"{detail}) but is not recognised as it - not treated as Maestro"
                    )
                return None, None
            family = "Maestro"
        mf = MusicFont(family, xref, tt)
        if not mf.glyph_order:
            return (None, f"{base} font resource has no readable glyph order") if named else (None, None)
    except Exception as exc:
        return (
            (None, f"{base} font resource could not be read ({type(exc).__name__}) - ignored")
            if named else (None, None)
        )
    return mf, None


def load_music_fonts(doc, page):
    """({basefont name: [MusicFont, ...]}, warnings) for this page. Spans match by
    name, not xref; same-named xrefs seen so far are identical embeds."""
    cache = _font_cache(doc)
    by_family = collections.defaultdict(list)
    warnings = []
    seen_xrefs = set()
    try:
        fonts = page.get_fonts(full=True)
    except Exception:
        return {}, ["page font list could not be read"]
    for f in fonts:
        xref, ext, _ftype, basefont = f[0], f[1], f[2], f[3]
        if xref in seen_xrefs:
            continue
        base = basefont.split("+")[-1]
        named = base in MUSIC_FONT_FAMILIES
        if not named and ext not in _TRUETYPE_EXTS:
            # No glyf outlines to fingerprint, and Opus is recognised by name only.
            continue
        seen_xrefs.add(xref)
        if xref not in cache:
            cache[xref] = _load_one_font(doc, xref, base, ext, named)
        mf, warn = cache[xref]
        if warn:
            warnings.append(warn)
        if mf is not None:
            by_family[base].append(mf)
    return dict(by_family), warnings
