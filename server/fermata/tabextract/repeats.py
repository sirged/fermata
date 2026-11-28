"""Repeat barlines and volta brackets as MusicXML form marks. A mark read only
partly is left out and counted, not guessed."""

from __future__ import annotations

import collections
import re

from .. import glyph_rhythm as glyph
from .staves import STAFF_LINE_JOIN_GAP


def _bar_style_for_shape(shape):
    """<bar-style> for a stroke shape, or None for a single thin stroke or for
    "tHt" (_apply_repeat_marks writes heavy-heavy itself)."""
    if shape.count("H") >= 2:
        return None
    if "H" not in shape:
        return "light-light" if len(shape) > 1 else None
    return "heavy-light" if shape[0] == "H" else "light-heavy"


# Snap distance to a bar boundary, in tab staff spaces: a volta hook may sit
# ~0.7 right of the boundary stroke; boundaries are at least ~2.3 apart.
ANCHOR_MARK_SNAP_SPACES = 1.5


def _anchor_mark(x, bounds, lo, hi, spacing):
    """(right_of_local_bar, left_of_local_bar) for the barline x snaps to, or
    the end bars outside [lo, hi]; (None, None) means disclose, don't guess."""
    n_bars = len(bounds) - 1
    if lo <= x <= hi:
        i = min(range(len(bounds)), key=lambda k: abs(bounds[k] - x))
        if abs(bounds[i] - x) <= spacing * ANCHOR_MARK_SNAP_SPACES:
            right_of = i - 1 if i > 0 else None
            left_of = i if i < n_bars else None
            return right_of, left_of
    elif x < lo:
        return None, 0
    elif x > hi:
        return n_bars - 1, None
    return None, None


def _add_form_mark(form_marks, measure, location, bar_style=None, repeat=None,
                    ending_number=None, ending_type=None):
    """Merge one piece of barline structure into (measure, location): one
    <barline> can both close an ending and end a repeat."""
    rec = form_marks.setdefault(measure, {}).setdefault(location, {})
    if bar_style is not None:
        rec["bar_style"] = bar_style
    if repeat is not None:
        rec["repeat"] = repeat
    if ending_number is not None:
        rec["ending_number"] = ending_number
        rec["ending_type"] = ending_type


def _apply_repeat_marks(barline_recs, bounds, lo, hi, staff_first_bar, form_marks, spacing):
    """Add this staff's repeat and bar-style records to form_marks. Returns
    (repeats_unread_bars, form_marks_unanchored_bars) as document bar numbers."""
    repeats_unread_bars = []
    unanchored_bars = []
    for bl in barline_recs:
        bar_style = _bar_style_for_shape(bl.shape)
        if bl.repeat is None and bar_style is None and not bl.repeat_unread:
            continue
        right_of, left_of = _anchor_mark(bl.x, bounds, lo, hi, spacing)
        if right_of is None and left_of is None:
            unanchored_bars.append(staff_first_bar + max(len(bounds) - 2, 0))
            continue
        if bl.repeat_unread:
            local = right_of if right_of is not None else left_of
            repeats_unread_bars.append(staff_first_bar + local)
            # Only the direction is dropped; the strokes seen are still written,
            # heavy-heavy for two thick ones (_bar_style_for_shape gives None).
            unread_style = "heavy-heavy" if bl.shape.count("H") >= 2 else bar_style
            if unread_style is not None:
                if right_of is not None:
                    _add_form_mark(form_marks, staff_first_bar + right_of, "right",
                                    bar_style=unread_style)
                if left_of is not None:
                    _add_form_mark(form_marks, staff_first_bar + left_of, "left",
                                    bar_style=unread_style)
            continue
        if bl.repeat == "both":
            if right_of is not None:
                _add_form_mark(form_marks, staff_first_bar + right_of, "right",
                                bar_style="heavy-heavy", repeat="backward")
            if left_of is not None:
                _add_form_mark(form_marks, staff_first_bar + left_of, "left",
                                repeat="forward")
        elif bl.repeat == "forward":
            if left_of is not None:
                _add_form_mark(form_marks, staff_first_bar + left_of, "left",
                                bar_style="heavy-light", repeat="forward")
            elif right_of is not None:
                _add_form_mark(form_marks, staff_first_bar + right_of, "right",
                                bar_style="heavy-light", repeat="forward")
        elif bl.repeat == "backward":
            if right_of is not None:
                _add_form_mark(form_marks, staff_first_bar + right_of, "right",
                                bar_style="light-heavy", repeat="backward")
            elif left_of is not None:
                _add_form_mark(form_marks, staff_first_bar + left_of, "left",
                                bar_style="light-heavy", repeat="backward")
        elif bar_style is not None:
            if right_of is not None:
                _add_form_mark(form_marks, staff_first_bar + right_of, "right",
                                bar_style=bar_style)
            elif left_of is not None:
                _add_form_mark(form_marks, staff_first_bar + left_of, "left",
                                bar_style=bar_style)
    return repeats_unread_bars, unanchored_bars


# All in staff spaces. Height alone doesn't tell a volta from other brackets;
# the hook and the number decide.
VOLTA_HEIGHT_MIN_SPACES = 2.5
VOLTA_HEIGHT_MAX_SPACES = 13.0
# A downward hook at the left end is required; a closing hook on the right is
# often left out, so it never is.
VOLTA_HOOK_MIN_SPACES = 1.5
VOLTA_HOOK_MAX_SPACES = 4.5
# The left end lands on a barline within this many spaces: what rejects a
# ledger line or a tuplet bracket, which pass everything else.
VOLTA_ANCHOR_SPACES = 0.5
# The ending number's bbox top below the bracket line, and its left right of
# the bracket's left end. A wider dy picks up triplet numerals.
VOLTA_NUMBER_DY = (-0.2, 1.0)
VOLTA_NUMBER_DX = (-0.2, 3.5)
# MusicXML's `ending-number` restriction: comma-separated positive integers
# with no leading zero (`[1-9][0-9]*(, ?[1-9][0-9]*)*`).
_VOLTA_NUMBER_RE = re.compile(r"^\s*([1-9]\d*(?:\s*,\s*[1-9]\d*)*)\s*\.?\s*$")


def _text_spans(page):
    """Every non-blank plain text span on the page, as (text, x0, y0, x1, y1).
    The ending number is plain text, not a music glyph."""
    out = []
    d = page.get_text("dict")
    for block in d.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                text = span.get("text", "")
                if text.strip():
                    x0, y0, x1, y1 = span["bbox"]
                    out.append((text, x0, y0, x1, y1))
    return out


def _volta_horizontal_pieces(page, y0, y1):
    """Near-horizontal primitives in this y band as unwelded (y, x0, x1): two
    abutting endings look like one broken bracket, so the caller welds by hooks."""
    rows = collections.defaultdict(list)
    for d in glyph.page_drawings(page):
        for item in d.get("items", []):
            if item[0] == "l":
                p1, p2 = item[1], item[2]
                if abs(p1.y - p2.y) >= 0.08:
                    continue
                y, span = (p1.y + p2.y) / 2, (min(p1.x, p2.x), max(p1.x, p2.x))
            elif item[0] == "re":
                r = item[1]
                if r.height >= 1.0:
                    continue
                y, span = (r.y0 + r.y1) / 2, (r.x0, r.x1)
            else:
                continue
            if not (y0 <= y <= y1):
                continue
            rows[round(y, 1)].append(span)

    return [(y, x0, x1) for y, spans in rows.items() for x0, x1 in spans]


def _volta_hooks(page, y0, y1, spacing):
    """Short downward vertical strokes in this y band - a volta bracket's
    hook - as (x, top_y, bottom_y)."""
    hooks = []
    min_len = spacing * VOLTA_HOOK_MIN_SPACES
    max_len = spacing * VOLTA_HOOK_MAX_SPACES
    for d in glyph.page_drawings(page):
        for item in d.get("items", []):
            if item[0] == "l":
                p1, p2 = item[1], item[2]
                if abs(p1.x - p2.x) >= 0.08:
                    continue
                length = abs(p1.y - p2.y)
                if not (min_len <= length <= max_len):
                    continue
                top_y, bot_y = min(p1.y, p2.y), max(p1.y, p2.y)
            elif item[0] == "re":
                r = item[1]
                if r.width >= 1.0:
                    continue
                length = r.y1 - r.y0
                if not (min_len <= length <= max_len):
                    continue
                top_y, bot_y = r.y0, r.y1
            else:
                continue
            if y0 - spacing <= top_y <= y1:
                x = (p1.x + p2.x) / 2 if item[0] == "l" else (r.x0 + r.x1) / 2
                hooks.append((x, top_y, bot_y))
    return hooks


def _read_volta_number(spans, left_x, line_y, spacing):
    """The ending number nearest this bracket's left end and line, or None."""
    best = None
    best_key = None
    for text, x0, y0, _x1, _y1 in spans:
        m = _VOLTA_NUMBER_RE.match(text)
        if not m:
            continue
        dy = (y0 - line_y) / spacing
        dx = (x0 - left_x) / spacing
        if not (VOLTA_NUMBER_DY[0] <= dy <= VOLTA_NUMBER_DY[1]):
            continue
        if not (VOLTA_NUMBER_DX[0] <= dx <= VOLTA_NUMBER_DX[1]):
            continue
        key = (abs(dy), abs(dx))
        if best_key is None or key < best_key:
            best_key = key
            best = m.group(1).replace(" ", "")
    return best


def _read_volta_brackets(page, band_top, spacing, x0=None, x1=None):
    """(brackets as (left_x, right_x, line_y, number), downward hooks) above
    `band_top`, the system's top staff line, within `x0`/`x1`."""
    y_hi = band_top
    y_lo = band_top - spacing * VOLTA_HEIGHT_MAX_SPACES
    y_reach_lo = band_top - spacing * VOLTA_HEIGHT_MIN_SPACES
    hooks = _volta_hooks(page, y_lo, y_hi, spacing)
    if x0 is not None:
        hooks = [h for h in hooks if x0 <= h[0] <= x1]
    if not hooks:
        return [], []
    pieces = _volta_horizontal_pieces(page, y_lo, y_hi)
    if x0 is not None:
        # Overlap, not containment: a bracket may overhang its last barline.
        pieces = [pc for pc in pieces if pc[1] <= x1 and pc[2] >= x0]
    if not pieces:
        return [], hooks
    spans = _text_spans(page)

    # A piece starting at another bracket's hook is the next bracket.
    hook_xs = [hx for hx, _htop, _hbot in hooks]

    brackets = []
    used_pieces = set()
    for hx, htop, _hbot in hooks:
        if htop > y_reach_lo:
            continue
        best = None
        for pi, (py, px0, _px1) in enumerate(pieces):
            if pi in used_pieces:
                continue
            if abs(py - htop) > spacing * 0.3 or abs(px0 - hx) > spacing * 0.6:
                continue
            if best is None or abs(px0 - hx) < abs(pieces[best][1] - hx):
                best = pi
        if best is None:
            continue
        used_pieces.add(best)
        py, px0, px1 = pieces[best]
        right_x = px1

        # Weld pieces at the same y abutting within STAFF_LINE_JOIN_GAP.
        grew = True
        while grew:
            grew = False
            for pj, (py2, px02, px12) in enumerate(pieces):
                if pj in used_pieces or abs(py2 - py) > 0.05:
                    continue
                if px02 - right_x > STAFF_LINE_JOIN_GAP:
                    continue
                if any(abs(px02 - ox) <= spacing * 0.6 for ox in hook_xs if ox != hx):
                    continue
                used_pieces.add(pj)
                right_x = max(right_x, px12)
                grew = True

        number = _read_volta_number(spans, hx, py, spacing)
        brackets.append((hx, right_x, py, number))
    brackets.sort()
    return brackets, hooks


def _associate_voltas(brackets, hooks, barline_recs, bounds, lo, hi, staff_first_bar, spacing,
                       bar_spacing):
    """(endings, unread_bars, unanchored_bars). An ending ends at the next
    backward repeat, else its snapped right end, else its first bar, truncated.
    `spacing` is the notation staff's; `bar_spacing` the tab staff's."""
    def _dist_to_group(x, bl):
        e0, e1 = bl.edges
        if e0 <= x <= e1:
            return 0.0
        return min(abs(x - e0), abs(x - e1))

    endings = []
    unread_bars = []
    unanchored_bars = []
    n_bars = len(bounds) - 1
    # Back-to-back endings draw two hooks at one x, so a hook there is spare
    # only where it outnumbers the brackets opening there.
    hook_x_counts = collections.Counter(hx for hx, _htop, _hbot in hooks)
    own_hook_counts = collections.Counter(b[0] for b in brackets)
    for idx, (left_x, right_x, line_y, number) in enumerate(brackets):
        right_of, left_of = _anchor_mark(left_x, bounds, lo, hi, bar_spacing)
        if right_of is None and left_of is None:
            # Only a numbered bracket is reported: unnumbered candidates are
            # mostly ties, slurs or hairpins.
            if number is not None:
                unanchored_bars.append(staff_first_bar + max(n_bars - 1, 0))
            continue
        if lo <= left_x <= hi:
            # Inside the bar grid the left end must land on a barline group's
            # edges; outside it there is no barline at its x.
            nearest_barline = min(
                (_dist_to_group(left_x, bl) for bl in barline_recs), default=float("inf"))
            if nearest_barline > spacing * VOLTA_ANCHOR_SPACES:
                continue
        first_local = left_of if left_of is not None else (
            right_of + 1 if right_of is not None else None)
        if first_local is None or first_local >= n_bars:
            continue
        if number is None:
            unread_bars.append(staff_first_bar + first_local)
            continue

        # A backward repeat in the next bracket's span isn't this one's end.
        next_first_local = None
        if idx + 1 < len(brackets):
            nxt_right_of, nxt_left_of = _anchor_mark(
                brackets[idx + 1][0], bounds, lo, hi, bar_spacing)
            if nxt_left_of is not None:
                next_first_local = nxt_left_of
            elif nxt_right_of is not None:
                next_first_local = nxt_right_of + 1

        last_local = None
        for bl in barline_recs:
            if bl.repeat not in ("backward", "both"):
                continue
            r_of, _l_of = _anchor_mark(bl.x, bounds, lo, hi, bar_spacing)
            if r_of is not None and r_of >= first_local:
                if next_first_local is not None and r_of >= next_first_local:
                    continue
                if last_local is None or r_of < last_local:
                    last_local = r_of
        truncated = False
        if last_local is None:
            nearest_i = min(range(len(bounds)), key=lambda k: abs(bounds[k] - right_x))
            if abs(bounds[nearest_i] - right_x) <= spacing * VOLTA_ANCHOR_SPACES:
                last_local = max(first_local, nearest_i - 1)
            else:
                last_local = first_local
                truncated = True
        last_local = min(last_local, n_bars - 1)

        # Whether the bracket closes with a hook, judged at its own drawn right
        # end, which need not be at the boundary chosen for its extent.
        has_right_hook = any(
            abs(hx - right_x) <= spacing * VOLTA_ANCHOR_SPACES
            and abs(htop - line_y) <= spacing * 1.5
            and hook_x_counts[hx] > own_hook_counts[hx]
            for hx, htop, _hbot in hooks)

        endings.append((staff_first_bar + first_local, staff_first_bar + last_local,
                         number, "stop" if has_right_hook else "discontinue", truncated))
    return endings, unread_bars, unanchored_bars
