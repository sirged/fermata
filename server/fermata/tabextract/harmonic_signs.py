"""Other harmonic signs (harmonic text, MuseScore's unmapped SMuFL diamonds),
tied to the notes they govern; a marker no note takes up becomes an issue."""

from __future__ import annotations

import bisect
import re

from .. import glyph_rhythm as glyph
from .. import musicxml as mxl
from . import harmonics
from .frets import HARMONIC_BRACKETS, HARMONIC_BRACKET_Y_SPACINGS
from .navigation import _text_lines

# Harmonic text at a line's start, so footnote prose isn't a marker; the
# abbreviations refuse a capitalised word after them (initials: "A. H. Name").
_HARMONIC_TEXT_RE = re.compile(
    r"^(?:(?:nat|art)\.\s*|(?:natural|artificial|optional)\s+)?"
    r"(?:harm(?:onics?\b|\.|\b)"
    r"|(?-i:(?:[NA]\.\s?H\.|h\.\s?[IVX]+\b)(?!\s*[A-Z][a-z])))", re.IGNORECASE)
# A qualifier set on its own line above "harm.".
_QUALIFIER_RE = re.compile(r"^(?:nat|art)\.$|^(?:natural|artificial)$", re.IGNORECASE)
_NATURAL_RE = re.compile(r"^(?:(?i:nat\.|natural\s)|N\.\s?H\.)")
_ARTIFICIAL_RE = re.compile(r"^(?:(?i:art\.|artificial\s)|A\.\s?H\.)")
# The touch fret some markers print: "h.XII", "harm. VII", "at 12th fret".
_ROMAN_FRET_RE = re.compile(r"(?:\bh\.|(?i:harm)\S*)\s?([IVX]+)\b")
_ORDINAL_FRET_RE = re.compile(r"\b(\d{1,2})\s?(?:st|nd|rd|th)\s+fret\b", re.IGNORECASE)
_ROMAN = {"I": 1, "V": 5, "X": 10}
# Longer lines are prose, not a marker.
MARKER_MAX_CHARS = 40
_NOT_TEXT_RE = re.compile(r"[^\x20-\x7e]")

# SMuFL's diamond noteheads. glyph_rhythm's tables leave them unmapped (their
# durations are not calibrated), so they are tied to notes here instead.
SMUFL_DIAMONDS = range(0xE0D8, 0xE0E6)
DIAMOND_MARKER = "diamond"

# How far past its left edge a marker reaches for its column, in tab line
# spacings: text stands a little before its note, a diamond on it.
TEXT_REACH = 5.0
DIAMOND_REACH = 1.0

# Widest a bracket pair can be with nothing or one fret number inside, in tab
# line spacings.
BRACKET_PAIR_MAX_SPACINGS = 3.0


def _roman(numeral):
    values = [_ROMAN[c] for c in numeral]
    return sum(-v if v < nxt else v for v, nxt in zip(values, values[1:] + [0]))


def reading(text):
    """(kind, touch fret) a marker's text names, each None where it names none."""
    kind = (mxl.HARMONIC_NATURAL if _NATURAL_RE.match(text)
            else mxl.HARMONIC_ARTIFICIAL if _ARTIFICIAL_RE.match(text) else None)
    roman = _ROMAN_FRET_RE.search(text)
    ordinal = _ORDINAL_FRET_RE.search(text)
    fret = _roman(roman.group(1)) if roman else int(ordinal.group(1)) if ordinal else None
    return kind, fret


class Marker:
    """A harmonic marker, its box (placed the way a navigation mark is), and
    the kind and touch fret its text names."""

    __slots__ = ("text", "x0", "y0", "x1", "y1", "kind", "fret")

    def __init__(self, text, x0, y0, x1, y1):
        self.text = text
        self.x0, self.y0, self.x1, self.y1 = x0, y0, x1, y1
        self.kind, self.fret = (None, None) if text == DIAMOND_MARKER else reading(text)

    def box(self):
        return [round(v, 1) for v in (self.x0, self.y0, self.x1, self.y1)]


def _is_marker(text):
    return len(text) <= MARKER_MAX_CHARS and bool(_HARMONIC_TEXT_RE.match(text))


def _line_below(lines, i):
    """The line set directly under lines[i] and overlapping it, if any."""
    text, x0, y0, x1, y1 = lines[i]
    for j in range(i + 1, len(lines)):
        _t, bx0, by0, bx1, by1 = lines[j]
        if by0 > y1 + min(y1 - y0, by1 - by0) * 0.25:
            return None
        if by0 >= y1 - (y1 - y0) * 0.5 and bx0 < x1 and bx1 > x0:
            return j
    return None


def read_markers(page) -> list[Marker]:
    """Every harmonic text marker and unmapped SMuFL diamond on the page; one
    set over two lines ("art." above "harm.") is read as one."""
    lines = []
    for text, x0, y0, x1, y1 in _text_lines(page):
        # Music symbols set in a text font ride along on some lines.
        clean = " ".join(_NOT_TEXT_RE.sub("", text).split())
        if clean:
            lines.append((clean, x0, y0, x1, y1))
    lines.sort(key=lambda line: (line[2], line[1]))
    out = []
    used = set()
    for i, (text, x0, y0, x1, y1) in enumerate(lines):
        if i in used or not (_is_marker(text) or _QUALIFIER_RE.match(text)):
            continue
        j = _line_below(lines, i)
        if j is not None and j not in used:
            below, bx0, _by0, bx1, by1 = lines[j]
            joined = f"{text} {below}"
            if _is_marker(joined) and (not _is_marker(text) or reading(joined) != reading(text)):
                text, x0, x1, y1 = joined, min(x0, bx0), max(x1, bx1), by1
                used.add(j)
        if _is_marker(text):
            out.append(Marker(text, x0, y0, x1, y1))
    for e in glyph.extract_glyph_events(page).events:
        if e.smufl and e.category is None and e.code in SMUFL_DIAMONDS:
            # The trace's box is the font's metrics; the ink is where it is.
            y0 = e.ink_y0 if e.ink_y0 is not None else e.y0
            y1 = e.ink_y1 if e.ink_y1 is not None else e.y1
            out.append(Marker(DIAMOND_MARKER, e.x0, y0, e.x1, y1))
    return out


def tie_markers(columns, markers, spacing):
    """Mark the notes each marker governs in one staff's `columns`; returns the
    markers no note took up. Text runs on over following harmonic columns up to
    the next marker, since "art. harm." labels the passage under it."""
    xs = [c["x"] for c in columns]
    first = {}
    for m in markers:
        # Text also reaches a column under its own extent.
        reach = (m.x0 + DIAMOND_REACH * spacing if m.text == DIAMOND_MARKER
                 else max(m.x0 + TEXT_REACH * spacing, m.x1))
        i = bisect.bisect_left(xs, m.x0 - spacing)
        if i < len(xs) and xs[i] <= reach:
            first[id(m)] = i
    text_starts = sorted({first[id(m)] for m in markers
                          if id(m) in first and m.text != DIAMOND_MARKER})
    leftover = []
    # Diamonds first, so a passage text runs over already holds their notes.
    for m in sorted(markers, key=lambda m: m.text != DIAMOND_MARKER):
        i = first.get(id(m))
        if i is None:
            leftover.append(m)
            continue
        stop = (i + 1 if m.text == DIAMOND_MARKER
                else next((s for s in text_starts if s > i), len(columns)))
        if not _tie(m, columns, i, stop):
            leftover.append(m)
    return leftover


def _tie(m, columns, start, stop):
    """Mark the notes `m` governs in columns[start:stop]; whether any were."""
    diamond = m.text == DIAMOND_MARKER
    tied = 0
    for i in range(start, stop):
        notes = columns[i]["notes"]
        marked = [k for k, n in enumerate(notes) if mxl.note_harmonic(n)]
        if i > start and not marked:
            break
        targets = marked or [k for k, n in enumerate(notes) if harmonics.kind(n[1])]
        if diamond and not marked and len(targets) != 1:
            # A diamond over a chord: which note it is on is not read.
            break
        for k in targets:
            note = notes[k]
            if m.fret is not None and int(note[1]) != m.fret:
                continue
            label = (harmonics.kind(note[1], m.kind) if m.kind
                     else mxl.note_harmonic(note) or harmonics.kind(note[1]))
            notes[k] = mxl.mark_note(note, harmonic=label)
            tied += 1
    return tied > 0


def empty_bracket_pairs(tokens, staff, marks):
    """(x, string) for each bracket pair round no harmonic fret number; `marks`
    is frets._harmonic_bracket_marks for the page."""
    opening, closing = HARMONIC_BRACKETS
    line_tol = staff.spacing * 0.5
    y_tol = staff.spacing * HARMONIC_BRACKET_Y_SPACINGS
    width = staff.spacing * BRACKET_PAIR_MAX_SPACINGS

    def on_staff(bbox):
        mid = (bbox[1] + bbox[3]) / 2
        return (staff.top - y_tol <= mid <= staff.bottom + y_tol
                and staff.x0 - width <= bbox[0] <= staff.x1 + width)

    opens = sorted((b for c, b in marks if c == opening and on_staff(b)), key=lambda b: b[0])
    closes = sorted((b for c, b in marks if c == closing and on_staff(b)), key=lambda b: b[0])
    out = []
    taken = set()
    for o in opens:
        mid = (o[1] + o[3]) / 2
        pair = next((i for i, c in enumerate(closes) if i not in taken
                     and abs((c[1] + c[3]) / 2 - mid) <= line_tol
                     and 0 <= c[0] - o[0] <= width), None)
        if pair is None:
            continue
        taken.add(pair)
        c = closes[pair]
        # A two-token fret carries its brackets as `opened` and `closed`.
        if any((t.harmonic or t.opened or t.closed) and o[0] <= t.bbox[0] and t.bbox[2] <= c[2]
               and abs(t.yc - mid) <= y_tol for t in tokens):
            continue
        out.append((o[0], staff.string_for_y(mid)))
    return out
