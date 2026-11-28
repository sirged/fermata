"""Navigation marks (D.C., D.S., To Coda, Fine, segno, coda): read per page,
anchored to bars, resolved into <direction> records."""

from __future__ import annotations

import bisect
import collections
import re

from .. import glyph_rhythm as glyph


# How far above its staff a mark may sit, in staff spaces: a sanity bound just
# under VOLTA_HEIGHT_MAX_SPACES; the phrase itself identifies the mark.
NAV_BAND_SPACES = 12.0
# How far a coda's label ("Coda", "Coda 2") may be from its sign, in sign
# heights. Usually 0: the sign is drawn inside the word's own text line.
NAV_LABEL_GAP_HEIGHTS = 3.0
# Max distance of a sign's digit from its baseline, in sign heights; a time
# signature's digits sit a sign height or more off it.
NAV_SIGN_DIGIT_BASELINE_HEIGHTS = 0.5
# Max distance from an instruction's text to the barline it fires on, in tab
# staff spaces. Under the narrowest bar, so only one boundary can qualify.
NAV_BOUNDARY_SNAP_SPACES = 2.0


# A jump instruction, anchored at both ends so prose that mentions the phrase
# ("repeat after D.C.") is not a mark.
_NAV_JUMP_RE = re.compile(
    r"^(?:(?P<dc>D\.\s?C\.|Da\s+Capo)|(?P<ds>D\.\s?S\.|Dal\s+Segno))"
    r"(?:\s*(?P<num>\d+))?"
    r"(?:\s*al\s*(?:(?P<coda>Coda)|(?P<fine>Fine))(?:\s*\d+)?)?"
    r"(?:\s*x\s*\d+)?"
    r"\.?$",
    re.IGNORECASE)
# "To Coda", optionally numbered, anchored likewise. A list ("To Coda 1, 2")
# matches but gives no number: MusicXML's `tocoda` names one coda.
_NAV_TO_CODA_RE = re.compile(
    r"^To\s*Coda\b"
    r"(?:\s*(?:(?P<num>\d+)|\d+(?:\s*[,&]\s*\d+)+))?"
    r"\.?$",
    re.IGNORECASE)
# A coda label and its number. The leading integer is the system's bar number,
# which Finale puts in the same text line ("41 Coda", "55 Coda 1").
_NAV_CODA_LABEL_RE = re.compile(
    r"^(?:\d+\s*)?Coda\b(?:\s*(?P<num>\d+))?$", re.IGNORECASE)
# "Fine" as the whole span, so "Fine = Finish, end of the piece" is not a mark.
_NAV_FINE_RE = re.compile(r"^Fine\.?$")
# Music-font glyphs reach the text layer as private-use codepoints (Maestro's
# coda is U+F0DE); they are stripped so `^Coda$` can anchor.
_PUA_RE = re.compile("[\ue000-\uf8ff]")


class _NavMark:
    """One mark read off the page, not yet anchored: `kind` is segno, coda,
    tocoda, jump or fine; `back_to` start (D.C.) or segno (D.S.)."""

    __slots__ = ("kind", "text", "number", "back_to", "until",
                 "x0", "y0", "x1", "y1")

    def __init__(self, kind, text, x0, y0, x1, y1, number=None,
                 back_to=None, until=None):
        self.kind = kind
        self.text = text
        self.number = number
        self.back_to = back_to
        self.until = until
        self.x0, self.y0, self.x1, self.y1 = x0, y0, x1, y1

    @property
    def opens_a_section(self):
        return self.kind in ("segno", "coda")

    def __repr__(self):  # pragma: no cover - debugging aid
        return (f"_NavMark({self.kind!r}, {self.text!r}, num={self.number}, "
                f"x={self.x0:.1f}-{self.x1:.1f}, y={self.y0:.1f})")


def _text_lines(page):
    """Every non-blank text line as (text, x0, y0, x1, y1), spans joined: MuseScore
    splits "D.C. al Fine" after "Fin"."""
    out = []
    d = page.get_text("dict")
    for block in d.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            text = "".join(span.get("text", "") for span in line.get("spans", []))
            if text.strip():
                x0, y0, x1, y1 = line["bbox"]
                out.append((text, x0, y0, x1, y1))
    return out


def _nav_text_marks(lines):
    """Navigation marks in _text_lines output, at most one per line, longest
    phrase first ("D.S. al Coda" and "To Coda" both hold "Coda")."""
    marks = []
    for text, x0, y0, x1, y1 in lines:
        clean = _PUA_RE.sub("", text).strip()
        if not clean:
            continue
        m = _NAV_JUMP_RE.match(clean)
        if m:
            marks.append(_NavMark(
                "jump", clean, x0, y0, x1, y1,
                number=int(m.group("num")) if m.group("num") else None,
                back_to="start" if m.group("dc") else "segno",
                until="coda" if m.group("coda") else ("fine" if m.group("fine") else None)))
            continue
        m = _NAV_TO_CODA_RE.match(clean)
        if m:
            marks.append(_NavMark(
                "tocoda", clean, x0, y0, x1, y1,
                number=int(m.group("num")) if m.group("num") else None))
            continue
        m = _NAV_CODA_LABEL_RE.match(clean)
        if m:
            marks.append(_NavMark(
                "coda", clean, x0, y0, x1, y1,
                number=int(m.group("num")) if m.group("num") else None))
            continue
        if _NAV_FINE_RE.match(clean):
            marks.append(_NavMark("fine", clean, x0, y0, x1, y1))
    return marks


def _read_navigation_marks(page):
    """Every navigation mark on the page: signs from the music font, instructions
    from the text layer. A coda sign and its label become one mark."""
    text_marks = _nav_text_marks(_text_lines(page))
    # A coda sign inside a "To Coda" line's box ("To Coda ⊕") names the
    # target, not a coda section head.
    tocoda_boxes = [(m.x0, m.y0, m.x1, m.y1) for m in text_marks
                    if m.kind == "tocoda"]
    signs = []
    for ev in glyph.navigation_glyph_events(page):
        if any(x0 <= ev.x0 and ev.x1 <= x1 and y0 <= ev.y0 and ev.y1 <= y1
               for x0, y0, x1, y1 in tocoda_boxes):
            continue
        signs.append(_NavMark(ev.category, "", ev.x0, ev.y0, ev.x1, ev.y1))

    # A sign's number is a music-font digit on its baseline, read from the glyph:
    # in the text layer it arrives fused and off by one.
    digit_events = glyph.navigation_digit_events(page)
    for sign in signs:
        height = max(sign.y1 - sign.y0, 1.0)
        owner_digit = None
        best_gap = None
        for d in digit_events:
            if abs(d.y0 - sign.y0) > height * NAV_SIGN_DIGIT_BASELINE_HEIGHTS:
                continue
            gap = max(d.x0 - sign.x1, sign.x0 - d.x1, 0.0)
            if gap > height * NAV_LABEL_GAP_HEIGHTS:
                continue
            if best_gap is None or gap < best_gap:
                owner_digit, best_gap = d, gap
        if owner_digit is not None:
            sign.number = glyph.DIGIT_CATS[owner_digit.category]

    # Fold a coda label into its sign, which keeps the position: the label's
    # line may start with the bar number. Box gap, as the line often holds the sign.
    kept = []
    for mark in text_marks:
        if mark.kind != "coda":
            kept.append(mark)
            continue
        owner = None
        best_gap = None
        for sign in signs:
            if sign.kind != "coda":
                continue
            height = max(sign.y1 - sign.y0, 1.0)
            if abs(sign.y0 - mark.y0) > height:
                continue
            gap = max(mark.x0 - sign.x1, sign.x0 - mark.x1, 0.0)
            if gap > height * NAV_LABEL_GAP_HEIGHTS:
                continue
            if best_gap is None or gap < best_gap:
                owner, best_gap = sign, gap
        if owner is None:
            kept.append(mark)
        elif owner.number is None:
            owner.number = mark.number
    return sorted(signs + kept, key=lambda m: (m.y0, m.x0))


def _nav_owner_in_band(nearest, candidates, mark):
    """The staff in `nearest`'s band the mark overlaps most in x, else `nearest`:
    side-by-side systems are ruled a point or two apart in either order."""
    mates = [s for s in candidates if s.band == nearest.band]
    best, best_overlap = nearest, 0.0
    for s in mates:
        overlap = min(s.x1, mark.x1) - max(s.x0, mark.x0)
        if overlap > best_overlap:
            best, best_overlap = s, overlap
    return best


def _assign_nav_marks(marks, staves, tab_for_top):
    """({id(tab_staff): [marks]}, unowned). A mark belongs to the nearest staff
    below it, as it sits above its system, else the nearest above."""
    by_top = sorted(staves, key=lambda s: s.top)
    by_bottom = sorted(staves, key=lambda s: s.bottom)
    buckets = collections.defaultdict(list)
    unowned = []
    for mark in marks:
        below = [s for s in by_top if s.top >= mark.y1 - 0.5]
        owner = _nav_owner_in_band(below[0], below, mark) if below else None
        gap = (owner.top - mark.y1) if owner is not None else None
        if owner is None:
            above = [s for s in reversed(by_bottom) if s.bottom <= mark.y0 + 0.5]
            owner = _nav_owner_in_band(above[0], above, mark) if above else None
            gap = (mark.y0 - owner.bottom) if owner is not None else None
        if owner is None or gap > owner.spacing * NAV_BAND_SPACES:
            unowned.append(mark)
            continue
        # The owner is a system's top staff; the bars are its tab staff's. A
        # notation staff with no tab partner has no bar grid.
        tab = tab_for_top.get(id(owner))
        if tab is None:
            unowned.append(mark)
            continue
        buckets[id(tab)].append(mark)
    return buckets, unowned


def _apply_nav_marks(marks, bounds, staff_first_bar, spacing):
    """([(document bar, mark)], refused). A segno or coda takes the bar its left
    edge is in; an instruction the nearest closing barline (Finale aligns its
    right edge, MuseScore its left). A mark entirely outside `bounds` is refused."""
    n_bars = len(bounds) - 1
    snap = spacing * NAV_BOUNDARY_SNAP_SPACES
    anchored = []
    refused = []
    for mark in marks:
        if mark.x1 < bounds[0] or mark.x0 > bounds[-1]:
            refused.append(mark)
            continue
        local = None
        if not mark.opens_a_section:
            # No bar closes at the staff's left end. A straddled boundary ranks
            # by distance to the nearer text edge.
            best = None
            for i, b in enumerate(bounds[1:], start=1):
                outside = max(mark.x0 - b, b - mark.x1, 0.0)
                if outside > snap:
                    continue
                rank = outside if outside > 0 else min(b - mark.x0, mark.x1 - b)
                if best is None or rank < best[0]:
                    best = (rank, i - 1)
            if best is not None:
                local = best[1]
        if local is None:
            local = bisect.bisect_right(bounds, mark.x0) - 1
        local = min(max(local, 0), n_bars - 1)
        anchored.append((staff_first_bar + local, mark))
    return anchored, refused


def _resolve_nav_marks(anchored, refused=()):
    """(directions, unresolved_bars, coda_was_refused) for musicxml.build. Every
    mark is written; its `<sound>` only when its target was read."""
    codas = {}
    segnos = {}
    fine = None
    for bar, mark in anchored:
        if mark.kind == "coda":
            codas.setdefault(mark.number, bar)
        elif mark.kind == "segno":
            segnos.setdefault(mark.number, bar)
        elif mark.kind == "fine" and fine is None:
            fine = bar

    def coda_id(number):
        return "coda" if number is None else f"coda{number}"

    def segno_id(number):
        return "segno" if number is None else f"segno{number}"

    directions = {}
    unresolved = []

    def add(bar, where, record):
        directions.setdefault(bar, {}).setdefault(where, []).append(record)

    for bar, mark in sorted(anchored, key=lambda pair: (pair[0], pair[1].kind)):
        if mark.kind == "segno":
            sid = segno_id(mark.number)
            add(bar, "before", {"symbol": "segno", "sound": {"segno": sid}})
        elif mark.kind == "coda":
            cid = coda_id(mark.number)
            add(bar, "before", {"symbol": "coda", "sound": {"coda": cid}})
        elif mark.kind == "fine":
            add(bar, "after", {"words": mark.text, "sound": {"fine": "yes"}})
        elif mark.kind == "tocoda":
            sound = None
            if mark.number in codas:
                sound = {"tocoda": coda_id(mark.number)}
            elif mark.number is None and len(codas) == 1:
                # An unnumbered "To Coda" names the only coda; with several, none.
                sound = {"tocoda": coda_id(next(iter(codas)))}
            if sound is None:
                unresolved.append(bar)
            add(bar, "after", {"words": mark.text, "sound": sound})
        elif mark.kind == "jump":
            sound = None
            if mark.back_to == "start":
                sound = {"dacapo": "yes"}
            elif mark.number in segnos:
                # "D.S. 2" names the segno printed with a 2, wherever it is
                # on the page: numbers don't follow reading order.
                sound = {"dalsegno": segno_id(mark.number)}
            elif mark.number is None and len(segnos) == 1:
                # An unnumbered D.S. names the only segno; with several, none.
                sound = {"dalsegno": segno_id(next(iter(segnos)))}
            # "al Coda" / "al Fine" says where to stop; MusicXML carries that
            # on the Coda or Fine mark, so the jump is unresolved without one.
            if (sound is None
                    or (mark.until == "coda" and not codas)
                    or (mark.until == "fine" and fine is None)):
                unresolved.append(bar)
            add(bar, "after", {"words": mark.text, "sound": sound})
    coda_was_refused = any(mark.kind == "coda" for mark in refused)
    return directions, sorted(set(unresolved)), coda_was_refused
