"""Staves (six lines tab, five notation), barlines and repeat dots from a
page's vector primitives, and how tab and notation staves pair into systems."""

from __future__ import annotations

import collections

from .. import glyph_rhythm as glyph
from .wording import _bar_list


class _Staff:
    def __init__(self, kind, line_ys, x0, x1, band=0):
        self.kind = kind  # "tab" (6 lines) or "standard" (5 lines)
        self.line_ys = line_ys  # sorted top->bottom
        self.x0 = x0
        self.x1 = x1
        # Horizontal band of the page. Side-by-side staves share a band with
        # nearly equal `top`, so (band, x0) is the reading order, not `top`.
        self.band = band

    @property
    def reading_order(self):
        return (self.band, self.x0)

    @property
    def top(self):
        return self.line_ys[0]

    @property
    def bottom(self):
        return self.line_ys[-1]

    @property
    def spacing(self):
        return (self.bottom - self.top) / (len(self.line_ys) - 1)

    def string_for_y(self, y):
        """Nearest line index -> string number (1 = top line = high string)."""
        best_i, best_d = 0, abs(y - self.line_ys[0])
        for i, ly in enumerate(self.line_ys):
            d = abs(y - ly)
            if d < best_d:
                best_i, best_d = i, d
        return best_i + 1


# Pieces of one broken staff line abut. The gap is not what keeps joining
# safe (pieces that don't belong together can be ~1pt apart): the sibling test is.
STAFF_LINE_JOIN_GAP = 1.0

# A joined run counts only if at least this many OTHER rows span the same x
# extent: a five-line staff gives four siblings.
STAFF_LINE_SIBLINGS_REQUIRED = 4

# The lines of one staff are drawn to the same x; this is slack, not a threshold.
STAFF_LINE_SIBLING_TOLERANCE = 2.0

# Lower length floor (fraction of page width) for a short system such as a
# side coda; such runs must still pass the sibling and spacing tests.
SHORT_STAFF_LEN_RATIO = 0.10

# Minimum gap between a staff's lines, in points. Staves are ruled about 5pt
# (notation) and 7.7pt (tab) apart; ornaments and chord grids under 3pt.
STAFF_LINE_MIN_SPACING = 3.0

# Max gap, in line spacings, for lines to join one group. In spacings, not
# points: the notation-to-tab gap is ~4.3 tab spacings at any staff size.
STAFF_CLUSTER_WINDOW_SPACES = 2.5

# Ceiling on that window, in points: on a large staff 2.5 spacings would sweep
# in a coda system ruled ~16pt below.
STAFF_CLUSTER_WINDOW_DEFAULT_PT = 15.0

# A rule drawn along the page's own edge is page furniture, not a staff.
PAGE_EDGE_TOLERANCE = 1.0

# Strokes closer than this, in staff spaces, are one barline (a repeat's thin
# and thick pair). On notation staves real bar gaps come within 0.005 of it.
BARLINE_STROKE_MERGE_SPACES = 1.0


def _long_horizontal_segments(page, min_len_ratio=0.25,
                              short_len_ratio=SHORT_STAFF_LEN_RATIO):
    """(y, x0, x1) for horizontal lines long enough to be staff lines, collinear
    pieces joined. A run needs sibling rows, so a volta isn't a seventh tab line."""
    min_len = page.rect.width * min_len_ratio
    top, bottom = page.rect.y0, page.rect.y1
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
            if y - top <= PAGE_EDGE_TOLERANCE or bottom - y <= PAGE_EDGE_TOLERANCE:
                continue
            rows[round(y, 1)].append(span)

    # Every maximal run of touching pieces, as (y, x0, x1, pieces).
    runs = []
    for y, spans in rows.items():
        spans.sort()
        run_x0, run_x1, pieces = spans[0][0], spans[0][1], 1
        for x0, x1 in spans[1:]:
            if x0 - run_x1 <= STAFF_LINE_JOIN_GAP:
                run_x1 = max(run_x1, x1)
                pieces += 1
                continue
            runs.append((y, run_x0, run_x1, pieces))
            run_x0, run_x1, pieces = x0, x1, 1
        runs.append((y, run_x0, run_x1, pieces))

    long_enough = [r for r in runs if r[2] - r[1] >= min_len]
    kept = [r for r in long_enough
            if r[3] == 1 or _has_staff_siblings(r[0], r[1], r[2], long_enough)]

    # Short runs (SHORT_STAFF_LEN_RATIO) find siblings among short runs only,
    # so they can't change which long runs are kept.
    short_len = page.rect.width * short_len_ratio
    short = [r for r in runs if short_len <= r[2] - r[1] < min_len]
    for r in short:
        rows = _staff_sibling_rows(r[0], r[1], r[2], short)
        if len(rows) - 1 < STAFF_LINE_SIBLINGS_REQUIRED:
            continue
        if not _rows_are_staff_spaced(rows):
            continue
        kept.append(r)

    return [(y, x0, x1) for y, x0, x1, pieces in kept]


def _staff_sibling_rows(y, x0, x1, runs):
    """Every row carrying a run at this run's x extent, this row included."""
    tol = STAFF_LINE_SIBLING_TOLERANCE
    rows = {other_y for other_y, ox0, ox1, _pieces in runs
            if abs(ox0 - x0) <= tol and abs(ox1 - x1) <= tol}
    rows.add(y)
    return sorted(rows)


def _has_staff_siblings(y, x0, x1, runs):
    """Do enough other rows span this run's extent for it to be a staff line?"""
    return len(_staff_sibling_rows(y, x0, x1, runs)) - 1 >= STAFF_LINE_SIBLINGS_REQUIRED


def _rows_are_staff_spaced(rows):
    """Are consecutive rows at least STAFF_LINE_MIN_SPACING apart?"""
    return all(b - a >= STAFF_LINE_MIN_SPACING for a, b in zip(rows, rows[1:]))


def _staff_cluster_window(ys):
    """Gap in points above which two of the sorted `ys` are in different groups;
    the upper-quartile gap lands on the tab spacing."""
    gaps = sorted(b - a for a, b in zip(ys, ys[1:]))
    if len(gaps) < 4:
        return STAFF_CLUSTER_WINDOW_DEFAULT_PT
    line_spacing = gaps[3 * len(gaps) // 4]  # upper quartile ~ tablature line spacing
    return min(STAFF_CLUSTER_WINDOW_DEFAULT_PT, STAFF_CLUSTER_WINDOW_SPACES * line_spacing)


def _detect_staves(page):
    """(staves in reading order, line groups of neither 5 nor 6). Side-by-side
    systems' `top`s are near-equal either way: sort by (band, x0), not `top`."""
    segs = _long_horizontal_segments(page)
    if not segs:
        return [], []

    ys = sorted({round(y, 1) for y, _x0, _x1 in segs})
    window = _staff_cluster_window(ys)
    band_of = {ys[0]: 0}
    band = 0
    for prev, y in zip(ys, ys[1:]):
        if (y - prev) > window:
            band += 1
        band_of[y] = band

    bands = collections.defaultdict(list)
    for y, x0, x1 in segs:
        bands[band_of[round(y, 1)]].append((y, x0, x1))

    staves = []
    anomalies = []
    for band in sorted(bands):
        for x0, x1, rows in _band_columns(bands[band]):
            c = sorted({round(y, 1) for y, _a, _b in rows})
            n = len(c)
            if n == 6:
                staves.append(_Staff("tab", c, x0, x1, band))
            elif n == 5:
                staves.append(_Staff("standard", c, x0, x1, band))
            else:
                anomalies.append({"line_count": n, "ys": c, "x0": x0, "x1": x1,
                                  "band": band})
    return staves, anomalies


def _band_columns(rows):
    """Split one band into [(x0, x1, rows), ...] left to right, each a maximal
    run of rows whose x extents overlap."""
    columns = []
    for y, x0, x1 in sorted(rows, key=lambda r: (r[1], r[2])):
        if columns and x0 <= columns[-1][1]:
            columns[-1][1] = max(columns[-1][1], x1)
            columns[-1][2].append((y, x0, x1))
        else:
            columns.append([x0, x1, [(y, x0, x1)]])
    return [(x0, x1, rows) for x0, x1, rows in columns]


def _vertical_segments(page, min_len=15.0):
    """(x, y0, y1, width) for every vertical line; `width` in points (per
    drawing, missing is 0.0) is all that tells thick barline strokes from thin."""
    segs = []
    for d in glyph.page_drawings(page):
        stroke_width = d.get("width")
        for item in d.get("items", []):
            if item[0] == "l":
                p1, p2 = item[1], item[2]
                if abs(p1.x - p2.x) < 0.08 and abs(p1.y - p2.y) >= min_len:
                    x = (p1.x + p2.x) / 2
                    segs.append((x, min(p1.y, p2.y), max(p1.y, p2.y),
                                 stroke_width if stroke_width is not None else 0.0))
            elif item[0] == "re":
                r = item[1]
                if r.width < 1.0 and r.height >= min_len:
                    x = (r.x0 + r.x1) / 2
                    segs.append((x, r.y0, r.y1, r.width))
    return segs


# Stroke width in points at or above which a barline stroke is thick. Thin
# strokes run under 1pt, thick ones over 2pt, on every engraver seen.
BARLINE_THICK_MIN_PT = 1.5

# A repeat's dots sit this many staff spaces either side of the staff's centre.
REPEAT_DOT_OFFSET_TAB = 1.0
REPEAT_DOT_OFFSET_STANDARD = 0.5
REPEAT_DOT_OFFSET_TOLERANCE = 0.05

# How far from a barline group's extent to look for its dots, in staff spaces.
REPEAT_DOT_SEARCH_SPACES = 2.5


class _Barline:
    """One barline and its repeat. `shape` is the strokes, 't' thin and 'H'
    thick; `x` the leftmost (the bar boundary); `edges` (first, last) stroke x."""

    __slots__ = ("x", "shape", "repeat", "repeat_unread", "edges")

    def __init__(self, x, shape, repeat=None, repeat_unread=False, edges=None):
        self.x = x
        self.shape = shape
        self.repeat = repeat
        self.repeat_unread = repeat_unread
        self.edges = edges if edges is not None else (x, x)

    def __repr__(self):
        return f"<_Barline {self.shape!r}@{self.x:.1f} repeat={self.repeat!r}>"


def _read_repeat_dots(page, staff, group_x0, group_x1, stroke_count):
    """(direction, found_any) for repeat dots beside a barline group; "both"
    only for three or more strokes, found_any if any dot-shaped glyph was seen."""
    expected = (REPEAT_DOT_OFFSET_TAB if staff.kind == "tab"
                else REPEAT_DOT_OFFSET_STANDARD)
    reach = staff.spacing * REPEAT_DOT_SEARCH_SPACES
    candidates = glyph.dot_like_glyph_events(
        page, staff.top, staff.bottom, group_x0 - reach, group_x1 + reach)
    if not candidates:
        return None, False

    mid = (staff.top + staff.bottom) / 2
    by_x = collections.defaultdict(list)
    for e in candidates:
        offset = (e.yc - mid) / staff.spacing
        if abs(abs(offset) - expected) <= REPEAT_DOT_OFFSET_TOLERANCE:
            by_x[round(e.xc, 1)].append(offset)

    found_any = bool(candidates)
    left_pair = right_pair = False
    for x, offsets in by_x.items():
        has_above = any(o < 0 for o in offsets)
        has_below = any(o > 0 for o in offsets)
        if not (has_above and has_below):
            continue
        if x < group_x0:
            left_pair = True
        elif x > group_x1:
            right_pair = True

    if left_pair and right_pair:
        if stroke_count < 3:
            return None, found_any
        return "both", found_any
    if right_pair:
        return "forward", found_any
    if left_pair:
        return "backward", found_any
    return None, found_any


def _detect_barlines(segs, staff, page=None):
    """This staff's _Barline records in x order. `segs` is the page's
    _vertical_segments, computed once; without `page`, no repeat dots are read.
    Strokes chain off the previous one, not the first, so `ttHt` stays whole."""
    xs = []
    span = staff.bottom - staff.top
    for x, y0, y1, width in segs:
        if y0 <= staff.top + span * 0.3 and y1 >= staff.bottom - span * 0.3:
            if staff.x0 - 2 <= x <= staff.x1 + 2:
                xs.append((round(x, 1), width))
    by_x = {}
    for x, width in xs:
        if x not in by_x or width > by_x[x]:
            by_x[x] = width
    xs = sorted(by_x.items())

    merge_tol = staff.spacing * BARLINE_STROKE_MERGE_SPACES
    groups = []
    prev = None
    for x, width in xs:
        if prev is not None and x - prev < merge_tol:
            groups[-1].append((x, width))
        else:
            groups.append([(x, width)])
        prev = x

    barlines = []
    for group in groups:
        boundary_x = group[0][0]
        group_x0, group_x1 = group[0][0], group[-1][0]
        shape = "".join("H" if w >= BARLINE_THICK_MIN_PT else "t" for _x, w in group)
        repeat = None
        repeat_unread = False
        if page is not None:
            # Not gated on "H" in shape: a missing stroke width reads a
            # thick stroke as thin, and the dots are still there.
            repeat, found_any = _read_repeat_dots(
                page, staff, group_x0, group_x1, len(group))
            if repeat is None and found_any:
                repeat_unread = True
        if repeat is None and not repeat_unread and shape.count("H") >= 2:
            # A back-to-back repeat's shape with no readable direction: unread,
            # so it still gets a bar style and a warning.
            repeat_unread = True
        barlines.append(_Barline(boundary_x, shape, repeat, repeat_unread,
                                  edges=(group_x0, group_x1)))
    return barlines


# Largest gap, in line spacings, between staves of one system. A notation
# staff sits 3-7 tab spacings above its tab staff; the next system is far lower.
_SYSTEM_GAP_SPACINGS = 12.0
# A notation staff and its tab staff span the same x extent; this fraction of
# the narrower rules out pairing across columns.
_PAIR_MIN_X_OVERLAP = 0.6
# A second notation staff within this ratio of the best gap makes the pairing
# a guess, so the tab staff falls back to the spacing heuristic.
_PAIR_AMBIGUITY_RATIO = 1.5


def _group_systems(staves):
    """Cluster staves into systems by vertical gap, each list top to bottom,
    so a tab staff is only paired inside its own system."""
    ordered = sorted(staves, key=lambda s: s.top)
    systems = []
    for st in ordered:
        if systems:
            prev = systems[-1][-1]
            limit = max(prev.spacing, st.spacing) * _SYSTEM_GAP_SPACINGS
            if st.top - prev.bottom <= limit:
                systems[-1].append(st)
                continue
        systems.append([st])
    return systems


def _x_overlap_ratio(a, b):
    overlap = min(a.x1, b.x1) - max(a.x0, b.x0)
    narrower = min(a.x1 - a.x0, b.x1 - b.x0)
    if narrower <= 0:
        return 0.0
    return max(0.0, overlap) / narrower


def _pair_standard_staves(staves):
    """({id(tab_staff): std_staff}, {id(tab_staff): reason}). Exclusive, else lead
    and bass tab staves sharing a notation staff would both take its durations."""
    pairs = {}
    reasons = {}
    for system in _group_systems(staves):
        tabs = [s for s in system if s.kind == "tab"]
        stds = [s for s in system if s.kind == "standard"]
        if not tabs:
            continue
        if not stds:
            for t in tabs:
                reasons[id(t)] = "no notation staff in this tab staff's own system"
            continue
        # Hand out notation staves closest pair first, so each goes to one tab staff.
        candidates = []
        for t in tabs:
            for s in stds:
                if s.bottom > t.top + max(t.spacing, s.spacing) * 0.5:
                    continue  # notation is engraved above its tab staff
                gap = t.top - s.bottom
                if gap > max(t.spacing, s.spacing) * _SYSTEM_GAP_SPACINGS:
                    continue
                if _x_overlap_ratio(t, s) < _PAIR_MIN_X_OVERLAP:
                    continue
                candidates.append((gap, t, s))
        candidates.sort(key=lambda c: c[0])
        per_tab = collections.defaultdict(list)
        for gap, t, s in candidates:
            per_tab[id(t)].append((gap, s))
        taken = set()
        for gap, t, s in candidates:
            if id(t) in pairs or id(t) in reasons:
                continue
            mine = per_tab[id(t)]
            if len(mine) > 1 and mine[1][0] <= mine[0][0] * _PAIR_AMBIGUITY_RATIO:
                reasons[id(t)] = (
                    "two notation staves are equally plausible for this tab staff - "
                    "pairing would be a guess"
                )
                continue
            if id(s) in taken:
                reasons[id(t)] = (
                    "the notation staff for this system is already read by another tab staff"
                )
                continue
            taken.add(id(s))
            pairs[id(t)] = s
        for t in tabs:
            if id(t) not in pairs and id(t) not in reasons:
                reasons[id(t)] = "no notation staff within reach in this tab staff's own system"
    return pairs, reasons


# A discarded group this size or larger was probably a staff, and took music with it.
_STAFF_SIZED_GROUP = 5


def _discard_report(discarded_groups):
    """(warnings, fret_confidence_override | None, systems_unread, pages); a
    staff-sized discarded group is a missing system and caps the confidence."""
    if not discarded_groups:
        return [], None, 0, []
    warnings = []
    staff_sized = 0
    staff_sized_pages = []
    for page_no, anomalies in discarded_groups:
        counts = sorted(a.get("line_count", 0) for a in anomalies)
        on_this_page = sum(1 for n in counts if n >= _STAFF_SIZED_GROUP)
        staff_sized += on_this_page
        if on_this_page:
            staff_sized_pages.append(page_no)
        warnings.append(
            f"page {page_no}: {len(anomalies)} group(s) of staff lines could not be read as a "
            f"staff and were ignored (line counts: {counts}) - a staff has 5 lines and a "
            "tablature staff 6, so any other count is a group this pass cannot interpret"
        )
    if not staff_sized:
        return warnings, None, 0, []
    warnings.append(
        f"{staff_sized} of the ignored group(s) had at least {_STAFF_SIZED_GROUP} lines, which "
        "is the size of a staff - if any of those was one, that whole system's bars and notes "
        "are MISSING from this transcription rather than wrong in it, and every count and "
        f"bar-conformance figure here describes only the systems that were read "
        f"(systems_unread={staff_sized}, on page(s) {_bar_list(staff_sized_pages)})"
    )
    return warnings, (
        "medium - read directly from vector text spans, but "
        f"{staff_sized} staff-sized group(s) of lines on this score could not be read as a "
        "staff and were skipped, so notes may be missing entirely rather than misread"
    ), staff_sized, staff_sized_pages
