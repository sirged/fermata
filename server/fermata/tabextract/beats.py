"""Building one bar's beats, from the glyph decode or from note spacing, and
fitting each voice's rests to the bar."""

from __future__ import annotations

import bisect

from .. import musicxml as mxl
# Imported from glyph_rhythm, which can't import this package back.
from ..glyph_rhythm.stems import _ONSET_SHARE_SPACINGS
from .voices import (
    _assign_group_voices, _cluster_pitched_glyph_events, _mark_from_notehead, _onsets,
    _share_unison_digits, _stem_group_duration, _stem_groups,
)

# (quarter-note units, duration code): 1 whole, 2 half, 4 quarter...
_PLAIN_DURATIONS = [(4.0, 1), (2.0, 2), (1.0, 4), (0.5, 8), (0.25, 16), (0.125, 32)]


def _snap_duration(quarter_units):
    """The nearest plain (undotted) duration code to a length in quarters."""
    best = min(_PLAIN_DURATIONS, key=lambda p: abs(p[0] - quarter_units))
    return best[1]


def _infer_measure_rhythm(columns_in_measure, measure_quarter_len, bar_end_x):
    """Durations in quarters for a bar's columns, proportional to the x-gap to
    the next column (or `bar_end_x`), summing to measure_quarter_len."""
    if not columns_in_measure:
        return []
    xs = [c["x"] for c in columns_in_measure]
    if len(xs) == 1:
        gaps = [measure_quarter_len]
    else:
        gaps = [b - a for a, b in zip(xs, xs[1:])]
        gaps.append(bar_end_x - xs[-1])
    total = sum(gaps)
    if total <= 0:
        return [measure_quarter_len / len(xs)] * len(xs)
    return [g / total * measure_quarter_len for g in gaps]


# How close (staff spacings) a rest sits to a pitched onset to count as that
# onset's other voice. Consecutive sixteenths are about 1.25 spacings apart.
_REST_ONSET_MERGE_SPACINGS = 0.8

# How far (notation spacings) an onset may reach for another column: a chord's
# bass digit sits a little right; the next onset is at least ~1.25 away.
_CHORD_SPLIT_SPACINGS = 0.6


def _match_onset_columns(onset_groups, cols_sorted, col_xcs, used, x_tol, split_tol):
    """Hand one onset's tab digits to its groups, heads by pitch matching digits
    by string; spare digits go to the lowest voice."""
    heads = sorted(((m, g) for g in onset_groups for m in g.members),
                   key=lambda mg: mg[0].y)
    needed = len(heads)
    ox = sum(m.x for m, _ in heads) / needed

    digits = []
    anchor = None
    while len(digits) < needed:
        # Further columns must sit beside the first, not just in the window.
        centre, reach = (ox, x_tol) if anchor is None else (anchor, split_tol)
        lo = bisect.bisect_left(col_xcs, centre - reach)
        hi = bisect.bisect_right(col_xcs, centre + reach)
        best_i, best_d = None, None
        for i in range(lo, hi):
            if used[i]:
                continue
            d = abs(col_xcs[i] - centre)
            if best_d is None or d < best_d:
                best_i, best_d = i, d
        if best_i is None:
            break
        used[best_i] = True
        if anchor is None:
            anchor = col_xcs[best_i]
        digits.extend(cols_sorted[best_i]["notes"])

    digits.sort(key=lambda n: n[0])  # by string: 1 is the highest-pitched
    per_group = {id(g): [] for g in onset_groups}
    # Digits by notehead position, so a coincident twin left without one can
    # share it; first writer wins.
    taken = {}
    for (m, g), digit in zip(heads, digits):
        digit = _mark_from_notehead(digit, m)
        per_group[id(g)].append(digit)
        taken.setdefault((round(m.x, 2), round(m.y, 2)), (digit, id(g)))
    starved, shared_here = _share_unison_digits(heads, digits, taken, per_group)
    leftover = digits[needed:]
    if leftover:
        # More fret numbers than noteheads: the tab shows them, so keep them.
        per_group[id(max(onset_groups, key=lambda g: g.y))].extend(leftover)
    for g in onset_groups:
        per_group[id(g)].sort(key=lambda n: n[0])
    return per_group, starved, shared_here, len(leftover)


def _rest_beats_for(quarters, limit=12, inferred=False):
    """Silence as plain rest beats, longest first; `inferred` marks them deduced
    from the meter (musicxml.InferredRest)."""
    out = []
    remaining = quarters
    for q, code in _PLAIN_DURATIONS:
        while remaining >= q - 1e-6 and len(out) < limit:
            out.append((code, 0, mxl.inferred_rest() if inferred else []))
            remaining -= q
    return out


def _pad_voice_to_budget(tagged, budget, bar_first_x, onset_tol):
    """Pad a voice with inferred silence to the whole bar, in place, so a late
    entry doesn't start on the downbeat. Inferred beats stay out of Rule 8 sums."""
    total = sum(_beat_quarters(code, dots) for _x, code, dots, _n in tagged)
    deficit = budget - total
    if deficit <= 1e-6:
        return
    fills = _rest_beats_for(deficit, inferred=True)
    if not fills:
        return
    # A voice whose first note sits well right of the bar's first onset
    # entered late, so its silence belongs at the front.
    late = not tagged or (tagged[0][0] - bar_first_x) > onset_tol
    x = (bar_first_x - 1.0) if late else (tagged[-1][0] + 1.0)
    inserted = [(x, code, dots, notes) for code, dots, notes in fills]
    if late:
        tagged[:0] = inserted
    else:
        tagged.extend(inserted)


def _single_notatable_rest(quarters):
    """The one (duration_code, dots) a single rest of exactly this many
    quarters is written with (up to two dots), or None if it needs two."""
    for code in (1, 2, 4, 8, 16, 32):
        for dots in (0, 1, 2):
            if abs(_beat_quarters(code, dots) - quarters) < 1e-6:
                return code, dots
    return None


def _reduce_overlong_rests(voice, budget):
    """Shorten in place any rest longer than the bar to the voice's remaining
    room, if one rest spells it. Returns how many were reduced."""
    reduced = 0
    for i, (x, code, dots, notes) in enumerate(voice):
        if notes:
            continue  # a sounding beat (or an unmatched-column placeholder), not a rest
        if _beat_quarters(code, dots) <= budget + 1e-6:
            continue
        other = sum(_beat_quarters(c, d)
                    for j, (_x, c, d, _n) in enumerate(voice) if j != i)
        remaining = budget - other
        if remaining <= 1e-6:
            continue
        cd = _single_notatable_rest(remaining)
        if cd is None:
            continue
        voice[i] = (x, cd[0], cd[1], notes)
        reduced += 1
    return reduced


def _measure_rest_beats(x, budget):
    """Beats for a printed whole-measure rest: one rest if one spells the meter,
    else longest first (5/4)."""
    cd = _single_notatable_rest(budget)
    if cd is not None:
        return [(x, cd[0], cd[1], [])]
    return [(x + k, code, dots, [])
            for k, (code, dots, _n) in enumerate(_rest_beats_for(budget))]


def _separate_whole_measure_rest(live, budget):
    """Move a whole rest out of a voice its other events fill into a voice of
    its own (a silent voice has no stems to be made from). Returns the count."""
    separated = 0
    for voice in list(live):
        for i, (x, code, dots, notes) in enumerate(voice):
            if notes or code != 1 or dots:
                continue  # not a plain whole rest - the whole-measure glyph
            other = sum(_beat_quarters(c, d)
                        for j, (_x, c, d, _n) in enumerate(voice) if j != i)
            if other < budget - 1e-6:
                continue  # room remains: _reduce_overlong_rests handles it
            del voice[i]
            live.append(_measure_rest_beats(x, budget))
            separated += 1
            break  # at most one whole-measure rest lifted per voice
    return separated


def _build_measure_beats_glyph(m_cols, m_lo, m_hi, note_events, note_xs, x_tol,
                               notation_spacing, budget=None):
    """One measure's voices from the notation staff's glyph events matched to tab
    columns; an unmatched column becomes an eighth. Tolerances are in
    `notation_spacing`; without `budget` (quarters) no rests are inferred."""
    lo_i = bisect.bisect_left(note_xs, m_lo)
    hi_i = bisect.bisect_left(note_xs, m_hi)
    measure_events = note_events[lo_i:hi_i]
    onset_tol = notation_spacing * _ONSET_SHARE_SPACINGS
    merge_tol = notation_spacing * _REST_ONSET_MERGE_SPACINGS
    split_tol = notation_spacing * _CHORD_SPLIT_SPACINGS
    groups = _stem_groups([n for n in measure_events if not n.is_rest], onset_tol)
    rest_clusters = _cluster_pitched_glyph_events([n for n in measure_events if n.is_rest])

    voice_groups = _assign_group_voices(groups, onset_tol)
    polyphonic = len(voice_groups) > 1
    voice_of = {id(g): vi for vi, gs in enumerate(voice_groups) for g in gs}

    cols_sorted = sorted(m_cols, key=lambda c: c["x"])
    col_xcs = [c["xc"] for c in cols_sorted]
    used = [False] * len(cols_sorted)

    tagged = [[] for _ in voice_groups]  # per voice: (x, code, dots, notes)
    unmatched_glyph_notes = 0
    unison_digits_shared = 0
    spare_digits = 0
    onsets = _onsets(groups, onset_tol)
    for onset in onsets:
        per_group, missing, shared, spare = _match_onset_columns(
            onset, cols_sorted, col_xcs, used, x_tol, split_tol)
        unmatched_glyph_notes += missing
        unison_digits_shared += shared
        spare_digits += spare
        for g in onset:
            notes = per_group[id(g)]
            if not notes:
                # A notehead with no fret number, already counted above.
                continue
            code, dots = _stem_group_duration(g)
            tagged[voice_of[id(g)]].append((g.x, code, dots, notes))

    _place_rest_clusters(rest_clusters, onsets, voice_groups, voice_of, tagged,
                         merge_tol, polyphonic)

    unmatched_columns = 0
    for i, col in enumerate(cols_sorted):
        if not used[i]:
            unmatched_columns += 1
            tagged[_placeholder_voice(col, tagged)].append(
                (col["x"], 8, 0, col["notes"]))

    for t in tagged:
        t.sort(key=lambda b: b[0])

    # A voice with no notes would be padded into a phantom all-rest voice;
    # a bar of nothing but decoded rests keeps them.
    noted = [t for t in tagged if any(notes for _x, _c, _d, notes in t)]
    live = noted if noted else [t for t in tagged if t]

    # Lift mis-voiced whole rests first, then trim over-read rests, then pad,
    # so a moved rest isn't also trimmed, nor a trimmed voice padded as short.
    whole_measure_rests_separated = 0
    overlong_rests_reduced = 0
    if budget:
        whole_measure_rests_separated = _separate_whole_measure_rest(live, budget)
        for t in live:
            overlong_rests_reduced += _reduce_overlong_rests(t, budget)

    if len(live) > 1 and budget:
        first_x = min(t[0][0] for t in live)
        for t in live:
            _pad_voice_to_budget(t, budget, first_x, onset_tol)

    return ([[(code, dots, notes) for _x, code, dots, notes in t] for t in live],
            unmatched_columns, unmatched_glyph_notes, unison_digits_shared,
            overlong_rests_reduced, whole_measure_rests_separated,
            max(0, unmatched_glyph_notes - spare_digits))


def _voice_mean_y(groups):
    return sum(g.y for g in groups) / len(groups) if groups else 0.0


def _mean_string(notes):
    return sum(s for s, _f in notes) / len(notes) if notes else 0.0


def _placeholder_voice(col, tagged):
    """The voice whose notes sit on the nearest strings to an unmatched tab
    column: with no notation event, its string is the only signal."""
    target = _mean_string(col["notes"])
    best, best_d = 0, None
    for vi, beats in enumerate(tagged):
        strings = [s for _x, _c, _d, notes in beats for s, _f in notes]
        if not strings:
            continue
        d = abs(sum(strings) / len(strings) - target)
        if best_d is None or d < best_d:
            best, best_d = vi, d
    return best


def _place_rest_clusters(rest_clusters, onsets, voice_groups, voice_of, tagged,
                         merge_tol, polyphonic):
    """Decoded rests as beats in the right voice. A rest at a sounding onset is
    dropped in a monophonic bar and given to a free voice in a polyphonic one."""
    onset_xs = [sum(g.x for g in o) / len(o) for o in onsets]
    voice_y = {vi: _voice_mean_y(gs) for vi, gs in enumerate(voice_groups)}

    for cluster in rest_clusters:
        rx = sum(ev.x for ev in cluster) / len(cluster)
        j = bisect.bisect_left(onset_xs, rx)
        hit = None
        for k in (j - 1, j):
            if 0 <= k < len(onset_xs) and abs(onset_xs[k] - rx) <= merge_tol:
                hit = onsets[k]
                break

        if not polyphonic:
            if hit is not None:
                continue  # the other voice's rest under a sounding note
            # the longest reading, so a collapsed pair doesn't shorten the bar
            rep = min(cluster, key=lambda ev: (ev.duration_code, -ev.dotted))
            tagged[0].append((rx, rep.duration_code, rep.dotted, []))
            continue

        if hit is None:
            continue  # no onset to pin it to - see the docstring
        # A rest can't share an onset with its voice's note or another rest.
        free = set(voice_y) - {voice_of[id(g)] for g in hit}
        free = {v for v in free
                if not any(abs(bx - rx) <= merge_tol for bx, _c, _d, _n in tagged[v])}
        if not free:
            continue  # every voice is already sounding here
        for ev in sorted(cluster, key=lambda e: e.y):
            if not free:
                break
            v = min(free, key=lambda k: abs(voice_y[k] - ev.y))
            free.discard(v)
            tagged[v].append((ev.x, ev.duration_code, ev.dotted, []))


_DOT_FACTORS = (1.0, 1.5, 1.75)


def _beat_quarters(code, dots) -> float:
    if not code:
        return 0.0
    return (4.0 / code) * _DOT_FACTORS[min(dots, len(_DOT_FACTORS) - 1)]
