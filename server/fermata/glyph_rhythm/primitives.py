"""Stems, beams and tie/slur curves: the parts of the notation drawn as
vector paths rather than font glyphs."""

import collections
import math

from .events import page_drawings
from .tolerances import REFERENCE_STAFF_SPACING, _Tol

Stem = collections.namedtuple("Stem", "x y0 y1")
# A beam carries its centreline endpoints: on a slanted beam the bbox centre is
# far from where the end stems meet it. See beam_y_at.
Beam = collections.namedtuple("Beam", "x0 x1 y_at_x0 y_at_x1")
Curve = collections.namedtuple("Curve", "pts x0 x1 y0 y1")


def beam_y_at(beam, x):
    """The beam's centreline y where the stem at `x` meets it."""
    span = beam.x1 - beam.x0
    if span <= 0:
        return (beam.y_at_x0 + beam.y_at_x1) / 2
    t = (x - beam.x0) / span
    t = 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)
    return beam.y_at_x0 + (beam.y_at_x1 - beam.y_at_x0) * t


def _iter_line_contours(items):
    """Group a drawing path's consecutive 'l' items into point-chains, one per
    outline: a path can hold two beam levels in one fill."""
    contours = []
    cur = []
    for item in items:
        if item[0] != "l":
            if cur:
                contours.append(cur)
                cur = []
            continue
        p1, p2 = item[1], item[2]
        if cur and abs(cur[-1].x - p1.x) < 0.05 and abs(cur[-1].y - p1.y) < 0.05:
            cur.append(p2)
        else:
            if cur:
                contours.append(cur)
            cur = [p1, p2]
    if cur:
        contours.append(cur)
    return contours


def _polygon_area(pts):
    area = 0.0
    n = len(pts)
    for i in range(n):
        x1, y1 = pts[i].x, pts[i].y
        x2, y2 = pts[(i + 1) % n].x, pts[(i + 1) % n].y
        area += x1 * y2 - x2 * y1
    return abs(area) / 2.0


# A beam is one filled quadrilateral (4 points, 5 if closed); larger contours are
# rejected before the all-pairs long-axis measurement.
_BEAM_MAX_CONTOUR_POINTS = 8


def _beam_from_contour(pts, tol):
    """The Beam a thin filled quadrilateral draws, or None. Thickness is area /
    long axis, not bbox height, so a steep beam still passes."""
    n = len(pts)
    if n < 3 or n > _BEAM_MAX_CONTOUR_POINTS:
        return None
    xs = [p.x for p in pts]
    ys = [p.y for p in pts]
    x0, x1 = min(xs), max(xs)
    width = x1 - x0
    if width < tol.beam_min_width or width > tol.beam_max_width:
        return None
    long_axis = 0.0
    for i in range(n):
        for j in range(i + 1, n):
            d = math.hypot(pts[i].x - pts[j].x, pts[i].y - pts[j].y)
            if d > long_axis:
                long_axis = d
    if long_axis <= 0:
        return None
    thickness = _polygon_area(pts) / long_axis
    if not (tol.beam_min_thickness <= thickness <= tol.beam_max_thickness):
        return None
    # Centreline y at each end: average the corner ys clustered at that end.
    edge = width * 0.25
    left = [p.y for p in pts if p.x <= x0 + edge]
    right = [p.y for p in pts if p.x >= x1 - edge]
    y_at_x0 = sum(left) / len(left) if left else (min(ys) + max(ys)) / 2
    y_at_x1 = sum(right) / len(right) if right else (min(ys) + max(ys)) / 2
    return Beam(x0, x1, y_at_x0, y_at_x1)


def _is_barline(y0, y1, staff_top, staff_bottom, tol):
    """True when both ends of a vertical sit on the staff's outer lines. Tight at
    both: "spans most of the staff" would drop a long stem beamed below it."""
    slack = tol.barline_tol
    return abs(y0 - staff_top) <= slack and abs(y1 - staff_bottom) <= slack


def extract_stems_beams_curves(page, y_lo, y_hi, x_lo, x_hi, tol=None):
    if tol is None:
        tol = _Tol(REFERENCE_STAFF_SPACING, y_hi - y_lo, x_hi - x_lo)
    stems, beams, curves = [], [], []
    band_lo = y_lo - tol.drawing_band_pad
    band_hi = y_hi + tol.drawing_band_pad
    x_pad_lo = x_lo - tol.drawing_x_pad
    x_pad_hi = x_hi + tol.drawing_x_pad

    def add_stem(x, y0, y1):
        if _is_barline(y0, y1, y_lo, y_hi, tol):
            return
        stems.append(Stem(x, y0, y1))

    for d in page_drawings(page):
        rect = d.get("rect")
        if rect is None:
            continue
        if not (x_pad_lo <= rect.x0 and rect.x1 <= x_pad_hi):
            continue
        if not (band_lo <= rect.y0 and rect.y1 <= band_hi):
            continue
        items = d.get("items", [])
        fill = d.get("fill")
        is_dark_fill = bool(fill) and any(c is not None and c < 0.3 for c in fill)

        # One candidate per contour; the 're'/'c' pass below always runs too, as
        # one path can hold a beam, a stem and a filled tie together.
        for contour in _iter_line_contours(items):
            beam = _beam_from_contour(contour, tol) if is_dark_fill else None
            if beam is not None:
                beams.append(beam)
                continue
            p1, p2 = contour[0], contour[-1]
            dy = abs(p1.y - p2.y)
            if abs(p1.x - p2.x) < tol.stem_line_max_dx and tol.stem_min_height <= dy <= tol.stem_max_height:
                add_stem((p1.x + p2.x) / 2, min(p1.y, p2.y), max(p1.y, p2.y))

        for item in items:
            if item[0] == "re":
                r = item[1]
                if r.width < tol.stem_rect_max_width and tol.stem_min_height <= r.height <= tol.stem_max_height:
                    add_stem((r.x0 + r.x1) / 2, r.y0, r.y1)
                elif (
                    is_dark_fill
                    and tol.beam_min_thickness <= r.height <= tol.beam_rect_max_height
                    and tol.beam_min_width <= r.width <= tol.beam_max_width
                ):
                    yc = (r.y0 + r.y1) / 2
                    beams.append(Beam(r.x0, r.x1, yc, yc))
            elif item[0] == "c":
                p0, p1, p2, p3 = item[1], item[2], item[3], item[4]
                xs = [p0.x, p1.x, p2.x, p3.x]
                ys = [p0.y, p1.y, p2.y, p3.y]
                curves.append(Curve((p0, p1, p2, p3), min(xs), max(xs), min(ys), max(ys)))
    stems.sort(key=lambda s: s.x)
    beams.sort(key=lambda b: b.x0)
    return stems, beams, curves
