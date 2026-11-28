"""What the tab staff says: tuning name, fret digits per string, harmonic
brackets, and the note columns the digits form."""

from __future__ import annotations

import collections
import re

from .. import musicxml as mxl
from . import harmonics


DEFAULT_TUNING = ["E2", "A2", "D3", "G3", "B3", "E4"]
DROP_D_TUNING = ["D2", "A2", "D3", "G3", "B3", "E4"]

# Where the tuning came from, carried beside `tuning`. A printed label caps
# confidence at medium.
TUNING_FROM_INSTRUMENT = "instrument"
TUNING_FROM_LABEL = "label"
TUNING_ASSUMED_STANDARD = "assumed standard"

# Printed tuning names, strings ordered like DEFAULT_TUNING. Case-sensitive on
# word boundaries, as a false match transposes the score; first match wins.
_NAMED_TUNINGS = [
    ("Drop D", ["Drop D"], DROP_D_TUNING),
    ("DADGAD", ["DADGAD", "D A D G A D"], ["D2", "A2", "D3", "G3", "A3", "D4"]),
    ("Open G", ["Open G"], ["D2", "G2", "D3", "G3", "B3", "D4"]),
    ("Open D", ["Open D"], ["D2", "A2", "D3", "F#3", "A3", "D4"]),
    ("Drop C", ["Drop C"], ["C2", "G2", "C3", "F3", "A3", "D4"]),
]

_NAMED_TUNING_MATCHERS = [
    (label, [re.compile(r"\b" + re.escape(alias) + r"\b") for alias in aliases], tuning)
    for label, aliases, tuning in _NAMED_TUNINGS
]


def read_tuning(text: str) -> tuple[list[str], str] | None:
    """(tuning, label) for a tuning name printed in the page's text, or None.
    The tuning is a fresh list."""
    for label, matchers, tuning in _NAMED_TUNING_MATCHERS:
        if any(matcher.search(text) for matcher in matchers):
            return list(tuning), label
    return None

# Tuning instructions that are detected but not applied: `tuning` and the
# MusicXML stay as they are, and the reading is reported as incomplete.
_HALF_STEP_DOWN_RE = re.compile(
    r"(?:tune[d]?\s+)?(?:down|lower)\s+(?:a\s+|one\s+)?(?:half|1/2|½)[\s-]*(?:step|tone)"
    r"|(?:half|1/2|½)[\s-]*(?:step|tone)\s+(?:down|lower|flat)",
    re.IGNORECASE,
)
# "capo", but not the "da capo" of a repeat. The number is for the message
# only; horizontal whitespace, so a bare "Capo" can't take the next line's.
_CAPO_RE = re.compile(
    r"(?<!da )(?<!dal )\bcapo\b[ \t]*[:\-]?[ \t]*(?:at[ \t]*|on[ \t]*)?(?:fret[ \t]*)?"
    r"(\d{1,2}|[IVX]{1,4})?",
    re.IGNORECASE,
)


def unread_tuning_instructions(text: str) -> list[str]:
    """Tuning instructions in this page's text that are not applied, as short
    phrases shown to the player as they are."""
    found = []
    if _HALF_STEP_DOWN_RE.search(text):
        found.append("tune down a half step")
    capo = _CAPO_RE.search(text)
    if capo:
        found.append(f"capo {capo.group(1)}" if capo.group(1) else "capo")
    return found


class _DigitToken:
    __slots__ = ("text", "bbox", "font", "size", "harmonic", "opened", "closed")

    def __init__(self, text, bbox, font, size):
        self.text = text
        self.bbox = bbox  # (x0, y0, x1, y1)
        self.font = font
        self.size = size
        # Drawn inside a harmonic bracket pair (_mark_harmonic_digits).
        self.harmonic = False
        # Which bracket marks went to this digit, so a two-digit number read
        # as two tokens is enclosed as a whole.
        self.opened = False
        self.closed = False

    @property
    def x0(self):
        return self.bbox[0]

    @property
    def x1(self):
        return self.bbox[2]

    @property
    def yc(self):
        return (self.bbox[1] + self.bbox[3]) / 2

    @property
    def width(self):
        return self.bbox[2] - self.bbox[0]


def _extract_digit_tokens(page):
    """All spans that are purely ASCII digits, 1-2 chars, in any font: position
    on a tab staff, not the font, identifies a fret number."""
    tokens = []
    d = page.get_text("dict")
    for block in d.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                text = span.get("text", "").strip()
                if text.isdigit() and 1 <= len(text) <= 2:
                    tokens.append(_DigitToken(text, span["bbox"], span.get("font"), span.get("size")))
    return tokens


# A harmonic's fret number is bracketed with single guillemets. The gap is in
# tab line spacings and can be negative: the larger marks' boxes overlap.
HARMONIC_BRACKETS = ("‹", "›")   # < and > as single guillemets
HARMONIC_BRACKET_GAP_SPACINGS = 0.9
# How far off the digit's centre line a bracket may sit, in spacings. An outer
# bound only: a mark goes to the nearest digit (see _mark_harmonic_digits).
HARMONIC_BRACKET_Y_SPACINGS = 1.0


def _harmonic_bracket_marks(page):
    """Every harmonic bracket character as (char, bbox), from character boxes:
    a span's box often covers the whole bracketed number."""
    marks = []
    for block in page.get_text("rawdict").get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                for ch in span.get("chars", []):
                    if ch["c"] in HARMONIC_BRACKETS:
                        marks.append((ch["c"], ch["bbox"]))
    return marks


def _mark_harmonic_digits(tokens_for_staff, staff, marks):
    """Flag fret numbers a bracket pair encloses; returns the count. Each mark
    goes to its nearest digit: marks are taller than a chord's string gap."""
    if not marks or not tokens_for_staff:
        return 0
    gap = staff.spacing * HARMONIC_BRACKET_GAP_SPACINGS
    y_tol = staff.spacing * HARMONIC_BRACKET_Y_SPACINGS
    opening, closing = HARMONIC_BRACKETS
    before = set()
    after = set()
    for ch, bbox in marks:
        if ch == opening:
            side, reach = before, [t for t in tokens_for_staff
                                   if -gap <= t.bbox[0] - bbox[2] <= gap]
        elif ch == closing:
            side, reach = after, [t for t in tokens_for_staff
                                  if -gap <= bbox[0] - t.bbox[2] <= gap]
        else:
            continue
        mid = (bbox[1] + bbox[3]) / 2
        reach = [t for t in reach if abs(t.yc - mid) <= y_tol]
        if reach:
            side.add(id(min(reach, key=lambda t: abs(t.yc - mid))))
    found = 0
    for tok in tokens_for_staff:
        tok.opened = id(tok) in before
        tok.closed = id(tok) in after
        if tok.opened and tok.closed:
            tok.harmonic = True
            found += 1
    return found


def _assign_tokens_to_tab_staves(tokens, tab_staves):
    """Return ({staff_index: [tokens]}, unmatched_tokens)."""
    by_staff = collections.defaultdict(list)
    unmatched = []
    for tok in tokens:
        best = None
        best_d = None
        for i, st in enumerate(tab_staves):
            pad = st.spacing * 0.75
            if st.top - pad <= tok.yc <= st.bottom + pad and st.x0 - 5 <= tok.x0 <= st.x1 + 5:
                center = (st.top + st.bottom) / 2
                d = abs(tok.yc - center)
                if best is None or d < best_d:
                    best, best_d = i, d
        if best is None:
            unmatched.append(tok)
        else:
            by_staff[best].append(tok)
    return by_staff, unmatched


# No standard guitar has more frets than this; a merge result above it is a
# sign two unrelated notes were concatenated, not a real fret number.
_MAX_SANE_FRET = 24
# A bracketed (harmonic) number is a touch point, which can lie an octave past
# the last fret, over the sound hole.
_MAX_SANE_TOUCH_FRET = _MAX_SANE_FRET + 12


def _sane_fret(text, bracketed):
    return int(text) <= (_MAX_SANE_TOUCH_FRET if bracketed else _MAX_SANE_FRET)


def _merge_multidigit(tokens_for_staff, staff):
    """Merge adjacent digits on a string into 2-digit frets: (merged_notes,
    merges refused over the fret ceiling, PDF spans over it). Callers warn on both."""
    per_string = collections.defaultdict(list)
    for tok in tokens_for_staff:
        s = staff.string_for_y(tok.yc)
        per_string[s].append(tok)

    merged_notes = []  # (x0, string, fret_text, yc, harmonic)
    rejected = 0
    suspicious = 0
    for s, toks in per_string.items():
        toks.sort(key=lambda t: t.x0)
        i = 0
        # Widths of 1-char tokens only: 2-char widths would widen the window
        # enough to join a "5" and a separate "7" into "57".
        single_widths = [t.width for t in toks if len(t.text) == 1]
        avg_w = sum(single_widths) / len(single_widths) if single_widths else 5.0
        while i < len(toks):
            t = toks[i]
            if (
                len(t.text) == 1
                and i + 1 < len(toks)
                and len(toks[i + 1].text) == 1
                and (toks[i + 1].x0 - t.x1) < avg_w * 0.35
                and abs(toks[i + 1].yc - t.yc) < 1.5
            ):
                nxt = toks[i + 1]
                fret_text = t.text + nxt.text
                bracketed = t.harmonic or nxt.harmonic or (t.opened and nxt.closed)
                if not _sane_fret(fret_text, bracketed):
                    rejected += 1
                    merged_notes.append((t.x0, s, t.text, t.yc, t.harmonic))
                    i += 1
                else:
                    merged_notes.append((t.x0, s, fret_text, (t.yc + nxt.yc) / 2,
                                         bracketed))
                    i += 2
            else:
                if len(t.text) == 2 and not _sane_fret(t.text, t.harmonic):
                    suspicious += 1
                merged_notes.append((t.x0, s, t.text, t.yc, t.harmonic))
                i += 1
    merged_notes.sort(key=lambda n: n[0])
    return merged_notes, rejected, suspicious


def _group_into_columns(notes, x_tol=1.5, wide_chord_ratio=0.35):
    """(x0, string, fret_text, yc, harmonic) sorted by x0 into [{"x", "notes"}].
    Narrow gaps against the median merge, for a chord's offset bass digit."""
    columns = []
    for x0, s, fret, yc, harmonic in notes:
        note = mxl.MarkedNote(s, fret, harmonic=harmonics.kind(fret) if harmonic else None)
        if columns and (x0 - columns[-1]["x"]) < x_tol:
            columns[-1]["notes"].append(note)
            columns[-1]["x"] = min(columns[-1]["x"], x0)
        else:
            columns.append({"x": x0, "notes": [note]})

    if len(columns) > 2:
        gaps = [b["x"] - a["x"] for a, b in zip(columns, columns[1:])]
        median_gap = sorted(gaps)[len(gaps) // 2]
        merged = [columns[0]]
        for col, gap in zip(columns[1:], gaps):
            used_strings = {s for s, _ in merged[-1]["notes"]}
            new_strings = {s for s, _ in col["notes"]}
            if (
                median_gap > 0
                and gap < median_gap * wide_chord_ratio
                and not (used_strings & new_strings)
            ):
                merged[-1]["notes"].extend(col["notes"])
            else:
                merged.append(col)
        columns = merged

    for col in columns:
        seen = set()
        deduped = []
        for note in col["notes"]:
            s = note[0]
            if s in seen:
                continue
            seen.add(s)
            deduped.append(note)
        col["notes"] = sorted(deduped, key=lambda n: n[0])
    return columns
