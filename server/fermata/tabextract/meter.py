"""The time-signature timeline (each bar measured against the meter in force
there) and the document's key signature."""

from __future__ import annotations

from .. import glyph_rhythm as glyph
from .staves import _detect_barlines, _vertical_segments


def _detect_time_signature(page, standard_staff):
    """Two stacked plain-text digits near the start of a standard staff, or
    None, which is a normal result."""
    d = page.get_text("dict")
    candidates = []
    for block in d.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                text = span.get("text", "").strip()
                if text.isdigit() and len(text) == 1:
                    bbox = span["bbox"]
                    yc = (bbox[1] + bbox[3]) / 2
                    x0 = bbox[0]
                    if (
                        standard_staff.top - 2 <= yc <= standard_staff.bottom + 2
                        and standard_staff.x0 - 5 <= x0 <= standard_staff.x0 + 40
                    ):
                        candidates.append((x0, yc, text))
    if len(candidates) < 2:
        return None
    candidates.sort(key=lambda c: c[0])
    mid = (standard_staff.top + standard_staff.bottom) / 2
    for i in range(len(candidates)):
        for j in range(len(candidates)):
            if i == j:
                continue
            x0a, ya, ta = candidates[i]
            x0b, yb, tb = candidates[j]
            if abs(x0a - x0b) < 3.0 and ya < mid < yb:
                return int(ta), int(tb)
    return None


def _measure_quarter_length(ts: tuple[int, int]) -> float:
    """Quarter-note budget for one measure: 3/4 and 6/8 both budget 3.0."""
    return ts[0] * 4.0 / ts[1]


def _ts_at(timeline, page_idx, y, x):
    """The last time signature printed at or before (page, y, x). `y` must be the
    system top exactly: tuples compare y before x, so a hair more matches every
    entry in the system."""
    best = None
    for entry_page, entry_y, entry_x, ts in sorted(timeline):
        if (entry_page, entry_y, entry_x) <= (page_idx, y, x):
            best = ts
        else:
            break
    return best


# The x for a meter at a staff's start, so it also covers a first bar whose tab
# boundary lands a hair left of the notation staff.
_SYSTEM_START_X = float("-inf")


def _append_ts(timeline, entry):
    """Add one timeline entry unless it repeats the meter already in force."""
    if timeline and timeline[-1][3] == entry[3]:
        return
    timeline.append(entry)


def _mid_system_meters(page, staff, vseg):
    """([(x, ts)], unreadable reasons) for meters part-way along a notation staff;
    x is a staff space left of the barline, to absorb tab-boundary rounding."""
    out = []
    unreadable = []
    opening = staff.x0 + staff.spacing * glyph.TS_LEAD_SPACINGS
    for bl in _detect_barlines(vseg, staff):
        bx = bl.x
        if bx <= opening or bx >= staff.x1 - staff.spacing:
            continue
        ts, why = glyph.decode_meter_after_barline(
            page, staff.top, staff.bottom, bx, staff.x1, staff.spacing)
        if ts is not None:
            out.append((bx - staff.spacing, ts))
        elif why and why.startswith(glyph.UNREADABLE_DIGIT_REASON):
            # A meter was printed here but one of its digits couldn't be named.
            unreadable.append(why)
    return out, unreadable


def _build_time_signature_timeline(pages_with_tab):
    """(timeline, reasons, opening_read, unreadable) for every printed meter;
    entries are (page_index, staff_top, x, (num, den)), repeats collapsed."""
    timeline = []
    reasons = []
    unreadable = []
    opening_read = False
    first_staff = True
    for page_idx, page, _tab_staves, std_staves in pages_with_tab:
        vseg = _vertical_segments(page) if std_staves else []
        # Side-by-side systems share a `top`: only a band's leftmost uses
        # _SYSTEM_START_X, or a right block's meter reaches back onto the left's bars.
        bands_started: set = set()
        for s in std_staves:
            leftmost_in_band = s.band not in bands_started
            bands_started.add(s.band)
            ts, reason = glyph.decode_time_signature(page, s.top, s.bottom, s.x0, s.spacing)
            if ts is None:
                reasons.append(reason)
                if reason and reason.startswith(glyph.UNREADABLE_DIGIT_REASON):
                    unreadable.append(reason)
            else:
                opening_read = opening_read or first_staff
                # One staff space of reach-back, the same slack as _mid_system_meters.
                opening_x = _SYSTEM_START_X if leftmost_in_band else s.x0 - s.spacing
                _append_ts(timeline, (page_idx, s.top, opening_x, ts))
            first_staff = False
            mid, mid_unreadable = _mid_system_meters(page, s, vseg)
            unreadable.extend(mid_unreadable)
            for x, mid_ts in mid:
                _append_ts(timeline, (page_idx, s.top, x, mid_ts))
    return timeline, reasons, opening_read, unreadable


def _detect_key_signature(pages_with_tab) -> tuple[int, str, str | None]:
    """(fifths, source, reason) from the first staff that yields a key; 0 when
    none is read. It only picks spellings, so a later key change costs no notes."""
    reason = None
    for _page_idx, page, _tab_staves, std_staves in pages_with_tab:
        for s in std_staves:
            fifths, why = glyph.decode_key_signature(page, s.top, s.bottom, s.x0, s.spacing)
            if fifths is not None:
                return fifths, "glyph-decoded", None
            if reason is None:
                reason = why
    return 0, "not detected (assumed no key signature)", reason
