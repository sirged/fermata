"""Time signatures - at a staff's start and just after a barline - and key
signatures, read from the music-font glyphs."""

from .events import extract_glyph_events
from .tables import DIGIT_CATS, NOTEHEAD_CATS, REST_CATS
from .tolerances import _Tol


# alphaTab throws on a \ts outside 1-32 over a power of two; a decoded meter is
# stored, so it passes the rule routes/transcription.py applies to an override.
VALID_TS_DENOMINATORS = (1, 2, 4, 8, 16, 32)


def time_signature_is_valid(ts):
    if not ts:
        return False
    num, den = ts
    return 1 <= num <= 32 and den in VALID_TS_DENOMINATORS


def _group_digit_clusters(digits, gap_ratio=0.6, row_ratio=0.35):
    """Group digit glyphs into runs side by side on one row, such as the '12' of 12/8.
    Without the x-gap test 12/8 reads 1/8; without the row test 3/4 reads 34."""
    if not digits:
        return []
    digits = sorted(digits, key=lambda e: e.x0)
    clusters = [[digits[0]]]
    for prev, cur in zip(digits, digits[1:]):
        gap = cur.x0 - prev.x1
        width = max(prev.width, cur.width, 1.0)
        row = max(prev.height, cur.height, 1.0) * row_ratio
        if gap <= width * gap_ratio and abs(cur.yc - prev.yc) <= row:
            clusters[-1].append(cur)
        else:
            clusters.append([cur])
    return clusters


def _cluster_value(cluster):
    cluster = sorted(cluster, key=lambda e: e.x0)
    return int("".join(str(DIGIT_CATS[e.category]) for e in cluster))


# Prefix of the refusal for an unrecognised glyph among the meter's digits, so
# a caller can tell it from "no meter printed".
UNREADABLE_DIGIT_REASON = "an unrecognised glyph sits among the time-signature digits"


def _unreadable_digit_neighbour(digits, window, mid):
    """An uncategorised glyph adjacent to a read digit in its band, or None.
    Dropping it would assemble a wrong meter: 10/8 with an unmapped '0' reads 1/8."""
    if not digits:
        return None
    unknown = [e for e in window if e.category is None]
    if not unknown:
        return None
    for above in (True, False):
        band = [e for e in digits + unknown if (e.yc < mid) is above]
        for cluster in _group_digit_clusters(band):
            if len(cluster) < 2:
                continue
            stray = [e for e in cluster if e.category is None]
            if stray and any(e.category is not None for e in cluster):
                return stray[0]
    return None


def _cluster_span(cluster):
    return min(e.x0 for e in cluster), max(e.x1 for e in cluster)


_METER_SYMBOL_CATS = ("common_time", "cut_time")


def _stacked_digit_pairs(window, mid):
    """(pairs, why_not): digit runs above and below `mid` whose x-spans overlap,
    widest first. A lone digit is never a meter: an octave clef's 8 is one."""
    digits = [e for e in window if e.category in DIGIT_CATS]
    if len(digits) < 2:
        return [], f"only {len(digits)} time-signature digit glyph(s) found"

    # Refused here so both readers stop, including the key-signature boundary.
    stray = _unreadable_digit_neighbour(digits, window, mid)
    if stray is not None:
        return [], (
            f"{UNREADABLE_DIGIT_REASON} ({stray.family} {stray.calibration_key}), so the "
            "meter would be assembled from only the digits that were recognised - treated "
            "as not detected"
        )

    num_digits = [e for e in digits if e.yc < mid]
    den_digits = [e for e in digits if e.yc >= mid]
    if not num_digits or not den_digits:
        return [], "digit glyphs found but not split across a numerator/denominator band"

    pairs = []
    for nc in _group_digit_clusters(num_digits):
        n0, n1 = _cluster_span(nc)
        for dc in _group_digit_clusters(den_digits):
            d0, d1 = _cluster_span(dc)
            overlap = min(n1, d1) - max(n0, d0)
            if overlap > 0:
                pairs.append((overlap, nc, dc))
    if not pairs:
        return [], "digit glyphs found but numerator/denominator x-spans don't align"

    pairs.sort(key=lambda t: -t[0])
    return pairs, None


def _meter_left_edge(window, mid):
    """The x of the leftmost printed meter in this window, or (None, why).
    The key signature's right boundary: too far left would empty it silently."""
    edges = [e.x0 for e in window if e.category in _METER_SYMBOL_CATS]
    pairs, why_not = _stacked_digit_pairs(window, mid)
    for _overlap, nc, dc in pairs:
        edges.append(min(_cluster_span(nc)[0], _cluster_span(dc)[0]))
    if not edges:
        return None, why_not or "no common-time symbol and no stacked meter digits"
    return min(edges), None


def _signature_from_window(window, mid):
    """Resolve one x-window of glyphs into a time signature, or (None, why)."""
    for e in window:
        if e.category == "common_time":
            return (4, 4), "common_time symbol"
        if e.category == "cut_time":
            return (2, 2), "cut_time symbol"

    # Take the widest-overlapping pair, but only if no near-tied pair uses a
    # different run.
    pairs, why_not = _stacked_digit_pairs(window, mid)
    if not pairs:
        return None, why_not

    best_overlap, best_nc, best_dc = pairs[0]
    for overlap, nc, dc in pairs[1:]:
        if overlap > best_overlap * 0.6 and (nc is not best_nc or dc is not best_dc):
            return None, "ambiguous numerator/denominator digit grouping"

    ts = (_cluster_value(best_nc), _cluster_value(best_dc))
    if not time_signature_is_valid(ts):
        # Emitting it would break the stored transcription (VALID_TS_DENOMINATORS).
        return None, (
            f"digit glyphs grouped into {ts[0]}/{ts[1]}, which is not a usable time "
            "signature - treated as not detected"
        )
    return ts, "stacked digit glyphs (multi-digit aware)"


# Reach of a clef and meter with nothing between them, in staff spaces.
TS_LEAD_SPACINGS = 8.8  # 45pt at the reference staff size
# Hard cap: fits seven accidentals plus the meter (_KEY_LEAD_SPACINGS).
_TS_MAX_LEAD_SPACINGS = 20.0
# Reach past the last key-signature accidental; the meter usually starts about
# 1.6 spaces after it.
_TS_AFTER_ACCIDENTALS_SPACINGS = 4.0
# How far off the staff (spaces) a note still clamps the window: guitar's open
# low strings sit below the staff, an open D about 2 spaces off.
_SOUNDING_BAND_SPACINGS = 2.5


def _first_sounding_x(events, staff_top, staff_bottom, x_lo, x_hi, tol):
    """The x of the leftmost notehead or rest in [x_lo, x_hi] within
    _SOUNDING_BAND_SPACINGS of the staff, or None."""
    lo = staff_top - tol.spacing * _SOUNDING_BAND_SPACINGS
    hi = staff_bottom + tol.spacing * _SOUNDING_BAND_SPACINGS
    played = [e.x0 for e in events
              if lo <= e.yc <= hi and x_lo <= e.x0 <= x_hi
              and (e.category in NOTEHEAD_CATS or e.category in REST_CATS)]
    return min(played) if played else None


def decode_time_signature(page, staff_top, staff_bottom, staff_x0, spacing=None):
    """The time signature at the start of this staff, or (None, why). The window
    stops at the first note, so fingerings and tuplet numbers aren't read."""
    tol = _Tol(spacing if spacing else (staff_bottom - staff_top) / 4.0)
    glyphs = extract_glyph_events(page)
    if not glyphs.events:
        return None, "no music glyphs found"
    mid = (staff_top + staff_bottom) / 2
    band = [e for e in glyphs.events
            if staff_top - tol.spacing <= e.yc <= staff_bottom + tol.spacing
            and staff_x0 - tol.drawing_x_pad <= e.x0
            <= staff_x0 + tol.spacing * _TS_MAX_LEAD_SPACINGS]
    lead = staff_x0 + tol.spacing * TS_LEAD_SPACINGS
    accidentals = [e for e in band if e.category in KEY_ACCIDENTAL_CATS]
    if accidentals:
        lead = max(lead, max(e.x1 for e in accidentals)
                   + tol.spacing * _TS_AFTER_ACCIDENTALS_SPACINGS)
    first_sound = _first_sounding_x(
        glyphs.events, staff_top, staff_bottom,
        staff_x0 - tol.drawing_x_pad, staff_x0 + tol.spacing * _TS_MAX_LEAD_SPACINGS, tol)
    if first_sound is not None:
        lead = min(lead, first_sound)
    return _signature_from_window([e for e in band if e.x0 <= lead], mid)


# Reach past a barline for a meter with nothing between them.
_MID_SYSTEM_LEAD_SPACINGS = 5.0
# Cap, as at a staff's start: a key change at the barline pushes the meter out.
_MID_SYSTEM_MAX_LEAD_SPACINGS = _TS_MAX_LEAD_SPACINGS
# A meter ending this close to the staff's right edge is a courtesy signature
# for the next system, not a change here.
_END_OF_SYSTEM_GUARD_SPACINGS = 4.0


def decode_meter_after_barline(page, staff_top, staff_bottom, barline_x, staff_x1,
                                spacing=None):
    """The time signature just after a barline mid-staff, or (None, why); refuses a
    courtesy signature and digits behind a note. An up-stem read as a barline slips by."""
    tol = _Tol(spacing if spacing else (staff_bottom - staff_top) / 4.0)
    glyphs = extract_glyph_events(page)
    if not glyphs.events:
        return None, "no music glyphs found"
    mid = (staff_top + staff_bottom) / 2
    band = [e for e in glyphs.events
            if staff_top - tol.spacing <= e.yc <= staff_bottom + tol.spacing
            and barline_x < e.x0
            <= barline_x + tol.spacing * _MID_SYSTEM_MAX_LEAD_SPACINGS]
    if not band:
        return None, "nothing is printed just after this barline"
    lead = barline_x + tol.spacing * _MID_SYSTEM_LEAD_SPACINGS
    accidentals = [e for e in band if e.category in KEY_ACCIDENTAL_CATS]
    if accidentals:
        lead = max(lead, max(e.x1 for e in accidentals)
                   + tol.spacing * _TS_AFTER_ACCIDENTALS_SPACINGS)
    first_sound = _first_sounding_x(
        glyphs.events, staff_top, staff_bottom, barline_x,
        barline_x + tol.spacing * _MID_SYSTEM_MAX_LEAD_SPACINGS, tol)
    if first_sound is not None:
        lead = min(lead, first_sound)
    window = [e for e in band if e.x0 <= lead]
    if not window:
        return None, "nothing is printed just after this barline"
    ts, why = _signature_from_window(window, mid)
    if ts is None:
        return None, why
    meter_x0, why_no_meter = _meter_left_edge(window, mid)
    if meter_x0 is None:
        return None, why_no_meter
    played = [e.x0 for e in window
              if e.category in NOTEHEAD_CATS or e.category in REST_CATS]
    if played and min(played) < meter_x0:
        return None, (
            "digit glyphs just after this barline sit behind a note or a rest, so they are "
            "not a meter printed at the barline"
        )
    meter_glyphs = [e for e in window
                    if e.category in DIGIT_CATS or e.category in _METER_SYMBOL_CATS]
    meter_x1 = max(e.x1 for e in meter_glyphs)
    if staff_x1 - meter_x1 < tol.spacing * _END_OF_SYSTEM_GUARD_SPACINGS:
        return None, (
            "the printed meter sits at the end of the system, so it reads as a courtesy "
            "signature for the system that follows rather than a change at this barline"
        )
    return ts, why


# Key signatures use only plain sharps and flats; the parenthesised ones are
# cautionary accidentals on a note.
KEY_ACCIDENTAL_CATS = {"sharp": 1, "flat": -1}
# Clef, up to seven accidentals and the meter.
_KEY_LEAD_SPACINGS = _TS_MAX_LEAD_SPACINGS
# A key signature holds at most seven accidentals.
_MAX_KEY_ACCIDENTALS = 7


def decode_key_signature(page, staff_top, staff_bottom, staff_x0, spacing=None):
    """The key signature at the start of this staff as MusicXML `fifths`, or (None,
    why). Read only between clef and meter, so it declines with no meter."""
    tol = _Tol(spacing if spacing else (staff_bottom - staff_top) / 4.0)
    glyphs = extract_glyph_events(page)
    if not glyphs.events:
        return None, "no music glyphs found"

    lead = tol.spacing * _KEY_LEAD_SPACINGS
    band = [e for e in glyphs.events
            if staff_top - tol.spacing <= e.yc <= staff_bottom + tol.spacing
            and staff_x0 - tol.drawing_x_pad <= e.x0 <= staff_x0 + lead]
    if not band:
        return None, "no music glyphs at the start of this staff"

    mid = (staff_top + staff_bottom) / 2
    meter_x0, why_no_meter = _meter_left_edge(band, mid)
    if meter_x0 is None:
        # An unreadable digit surfaces here as a warning, not the
        # meter_digits_unreadable count, which only the timeline feeds.
        return None, (
            "no meter is printed at the start of this staff, so there is no boundary "
            f"separating a key signature from an accidental on the first note ({why_no_meter})"
        )

    # Leftmost clef: a courtesy clef further along would empty the window.
    clefs = [e for e in band if e.category == "clef"]
    left = min(clefs, key=lambda e: e.x0).x1 if clefs else (staff_x0 - tol.drawing_x_pad)

    if meter_x0 <= left:
        # "Couldn't look" must not read as "no sharps or flats".
        return None, (
            "the printed meter is not to the right of the clef, so no key-signature "
            "window can be established on this staff"
        )

    run = [e for e in band
           if e.category in KEY_ACCIDENTAL_CATS and left <= e.x0 < meter_x0]
    if not run:
        return 0, "no accidentals between the clef and the meter"

    signs = {KEY_ACCIDENTAL_CATS[e.category] for e in run}
    if len(signs) > 1:
        return None, "both sharps and flats between the clef and the meter"
    if len(run) > _MAX_KEY_ACCIDENTALS:
        return None, (
            f"{len(run)} accidentals between the clef and the meter - more than a key "
            "signature can hold"
        )
    return signs.pop() * len(run), (
        f"{len(run)} accidental glyph(s) between the clef and the printed meter"
    )
