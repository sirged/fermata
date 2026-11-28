"""Which stem a notehead hangs from, the flags and beams on that stem, stem
direction, and which noteheads a tie curve joins."""

import bisect
import collections
import math

from .primitives import beam_y_at
from .tables import FLAG_HOOKS


def _bounds(sorted_keys, lo, hi):
    """Index range of sorted_keys entries within [lo, hi]."""
    return bisect.bisect_left(sorted_keys, lo), bisect.bisect_right(sorted_keys, hi)


# Noteheads closer in x than this (staff spaces) share an onset: two voices at
# one beat sit about 0.02 apart, consecutive sixteenths about 1.25.
_ONSET_SHARE_SPACINGS = 0.6


def _rank_stems(stems, stem_xs, x0, x1, yc, tol, x_tol=None, y_tol=None):
    """Every candidate stem for a notehead at (x0, x1, yc), as (key, stem), best first."""
    xt = tol.stem_x_tol if x_tol is None else x_tol
    yt = tol.stem_y_tol if y_tol is None else y_tol
    lo, hi = _bounds(stem_xs, min(x0, x1) - xt, max(x0, x1) + xt)
    candidates = []
    for i in range(lo, hi):
        s = stems[i]
        if not (abs(s.x - x0) <= xt or abs(s.x - x1) <= xt):
            continue
        near_end = s.y0 if abs(s.y0 - yc) < abs(s.y1 - yc) else s.y1
        dy = abs(near_end - yc)
        if dy > yt:
            continue
        dx = min(abs(s.x - x0), abs(s.x - x1))
        # Rounded so float noise can't swap candidates; dy makes the order total.
        key = (round(math.hypot(dx / xt, dy / yt), 6), round(dy, 3))
        candidates.append((key, s))
    candidates.sort(key=lambda ks: ks[0])
    return candidates


def _best_stem(stems, stem_xs, x0, x1, yc, tol, x_tol=None, y_tol=None):
    """The stem this notehead hangs off, or None; x0/x1 are its ink edges. Never
    rank by flags or beams: a quarter's stem would lose to a beamed neighbour's."""
    candidates = _rank_stems(stems, stem_xs, x0, x1, yc, tol, x_tol, y_tol)
    return candidates[0][1] if candidates else None


def _stem_through_notehead(stems, stem_xs, x0, x1, yc, tol):
    """The stem this notehead is threaded onto, part way along a chord's stem;
    opposing voices' stems point away, so neither spans the other's head."""
    lo, hi = _bounds(stem_xs, min(x0, x1) - tol.stem_x_tol, max(x0, x1) + tol.stem_x_tol)
    slack = tol.stem_span_slack
    best, best_dx = None, None
    for i in range(lo, hi):
        s = stems[i]
        dx = min(abs(s.x - x0), abs(s.x - x1))
        if dx > tol.stem_x_tol:
            continue
        if not (s.y0 - slack <= yc <= s.y1 + slack):
            continue
        if best_dx is None or dx < best_dx:
            best, best_dx = s, dx
    return best


def _has_stem_near(stems, stem_xs, x0, x1, yc, tol):
    return _best_stem(stems, stem_xs, x0, x1, yc, tol,
                      x_tol=tol.rest_stem_x_tol, y_tol=tol.rest_stem_y_tol) is not None


def _at_stem_end(ev, free_y, tol):
    """Is this glyph drawn on that stem end: does the tip fall inside its ink?
    A flag's centre can be two spaces from the tip, so centre is only a fallback."""
    if ev.ink_measured:
        return ev.ink_y0 - tol.flag_ink_pad <= free_y <= ev.ink_y1 + tol.flag_ink_pad
    return abs(ev.yc - free_y) <= tol.flag_y_tol


def _flag_count_near(flag_events, flag_xs, stem, notehead_yc, tol):
    """Count flag hooks attached at the free end of a stem (the end further
    from the notehead)."""
    free_y = stem.y1 if abs(stem.y1 - notehead_yc) > abs(stem.y0 - notehead_yc) else stem.y0
    lo, hi = _bounds(flag_xs, stem.x - tol.flag_x_tol, stem.x + tol.flag_x_tol)
    hooks = 0
    for i in range(lo, hi):
        ev = flag_events[i]
        if not _at_stem_end(ev, free_y, tol):
            continue
        hooks += FLAG_HOOKS.get(ev.category, 1)
    return hooks


def _beam_count_near(beams, stem, notehead_yc, tol):
    """Count the stacked beam levels at this stem's free end. beam_y_tol reaches
    two strokes; deeper ones join one beam_stack_pitch at a time."""
    free_y = stem.y1 if abs(stem.y1 - notehead_yc) > abs(stem.y0 - notehead_yc) else stem.y0
    # Beams stack from the tip toward the notehead; page y grows downward.
    inward = 1.0 if notehead_yc > free_y else -1.0
    at_tip, further_in = [], []
    for b in beams:
        if b.x0 - tol.beam_x_tol > stem.x:
            break  # beams are x0-sorted: nothing further right can cover this stem
        if stem.x > b.x1 + tol.beam_x_tol:
            continue
        # Unrounded: rounding first can push a real stroke outside beam_y_tol.
        raw_offset = (beam_y_at(b, stem.x) - free_y) * inward
        if abs(raw_offset) <= tol.beam_y_tol:
            at_tip.append(round(raw_offset, 1))
        elif raw_offset > 0:
            further_in.append(round(raw_offset, 1))
    if not at_tip:
        return 0
    levels = _beam_levels(at_tip, tol.beam_level_gap)
    for offset in _beam_levels(further_in, tol.beam_level_gap):
        if not tol.beam_level_gap < offset - levels[-1] <= tol.beam_stack_pitch:
            break  # the run stops here; anything beyond belongs to something else
        levels.append(offset)
    return len(levels)


def _beam_levels(offsets, gap):
    """The distinct stacked levels in these beam offsets, ascending. Strokes
    closer than `gap` are one beam drawn as abutting segments."""
    if not offsets:
        return []
    offsets = sorted(offsets)
    levels = [offsets[0]]
    for o in offsets[1:]:
        if o - levels[-1] > gap:
            levels.append(o)
    return levels


def _stem_key(stem):
    """Hashable identity for one engraved stem, shared by its noteheads."""
    return (round(stem.x, 2), round(stem.y0, 2), round(stem.y1, 2))


def _assign_stem_directions(notes, stems_by_key):
    """Set each stem's direction from the end overhanging its noteheads; a stem on
    the wrong side for it is likely the other voice's and is dropped."""
    by_stem = collections.defaultdict(list)
    for n in notes:
        if n.stem_key is not None:
            by_stem[n.stem_key].append(n)
    for key, members in by_stem.items():
        stem = stems_by_key.get(key)
        if stem is None:
            continue
        ys = [m.y for m in members]
        overhang_up = min(ys) - stem.y0
        overhang_down = stem.y1 - max(ys)
        direction = "up" if overhang_up > overhang_down else "down"
        # The mean, so a second's displaced notehead can't outvote the rest.
        mean_x = sum(m.x for m in members) / len(members)
        on_right = stem.x > mean_x
        if on_right != (direction == "up"):
            for m in members:
                m.stem_key = None
            continue
        for m in members:
            m.stem_dir = direction


def _mark_ties(notes, curves, tol):
    """Best-effort tie detection: set tied_next / tied_prev on two notes at the
    same y bridged by a shallow curve. Durations aren't merged."""
    pitched = [n for n in notes if not n.is_rest]
    for a, b in zip(pitched, pitched[1:]):
        if abs(a.y - b.y) > tol.tie_y_tol:
            continue
        gap = b.x - a.x
        if not (0 < gap <= tol.tie_gap_max):
            continue
        for c in curves:
            span = c.x1 - c.x0
            height = c.y1 - c.y0
            if height > tol.tie_height_max:
                continue
            if span < gap * 0.25 or span > gap * 1.3:
                continue
            mid = (c.x0 + c.x1) / 2
            if a.x - 2 <= mid <= b.x + 2:
                a.tied_next = True
                b.tied_prev = True
                break
