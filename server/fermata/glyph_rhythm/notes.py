"""The duration model and decode_note_events: noteheads, stems, flags,
beams, dots and rests on one notation staff, read into NoteEvents."""

import collections
from typing import NamedTuple

from .dots import _assign_dots
from .events import extract_glyph_events
from .primitives import extract_stems_beams_curves
from .stems import (
    _ONSET_SHARE_SPACINGS, _assign_stem_directions, _at_stem_end, _beam_count_near, _best_stem,
    _flag_count_near, _has_stem_near, _mark_ties, _rank_stems, _stem_key,
    _stem_through_notehead,
)
from .tables import DOT_CATS, FLAG_CATS, NOTEHEAD_CATS, REST_CATS, REST_VALUES, smufl_unknown_kind
from .tolerances import _Tol, _spacing_from_lines

DURATION_CODE = {4.0: 1, 2.0: 2, 1.0: 4, 0.5: 8, 0.25: 16, 0.125: 32}

# A half rest's ink centre is a quarter space above a line, a whole rest's a
# quarter below. Window in spaces; near 0 is an unmeasured rest's baseline.
REST_PARITY_MIN = 0.125
REST_PARITY_MAX = 0.375


def half_or_whole_rest(yc, line_ys, spacing):
    """(base_units, decided) for a one-glyph rest, 2.0 half or 4.0 whole, by which
    side of a line the ink sits. Undecided reads as half for the caller to report."""
    if not line_ys or not spacing or spacing <= 0:
        return 2.0, False
    offset = (yc - line_ys[0]) / spacing
    offset -= round(offset)
    if REST_PARITY_MIN <= abs(offset) <= REST_PARITY_MAX:
        # Page y grows down: a positive offset is ink below the line.
        return (4.0 if offset > 0 else 2.0), True
    return 2.0, False


class NoteEvent:
    __slots__ = ("x", "y", "base_units", "flags", "dotted", "is_rest",
                 "category", "notehead_kind", "tied_next", "tied_prev",
                 "stem_dir", "stem_key")

    def __init__(self, x, y, base_units, flags, dotted, is_rest, category,
                 notehead_kind=None, stem_key=None):
        self.x = x
        self.y = y
        self.base_units = base_units
        self.flags = flags  # int hook/beam count found
        self.dotted = dotted  # 0, 1 or 2
        self.is_rest = is_rest
        self.category = category
        self.notehead_kind = notehead_kind
        # Both ends of a tie: the second note isn't struck, so the tab often
        # prints no fret for it (see conformance._resolve_ties).
        self.tied_next = False
        self.tied_prev = False
        # stem_key: the stem this notehead hangs off (a chord shares one).
        # stem_dir: "up"/"down", which separates voices. Both None without a stem.
        self.stem_key = stem_key
        self.stem_dir = None

    @property
    def quarter_units(self):
        u = self.base_units / (2 ** self.flags)
        if self.dotted == 1:
            u *= 1.5
        elif self.dotted == 2:
            u *= 1.75
        return u

    @property
    def duration_code(self):
        # snap to nearest known plain code, then report dots separately
        plain = self.base_units / (2 ** self.flags)
        return DURATION_CODE.get(plain, DURATION_CODE[min(DURATION_CODE, key=lambda k: abs(k - plain))])

    def __repr__(self):
        d = "." * self.dotted
        kind = "R" if self.is_rest else (self.notehead_kind or "?")
        return f"<{kind} 1/{self.duration_code}{d} @x={self.x:.1f}>"


def _harmonic_attack_flag(head_ev, flag_events, tol):
    """The grace-note flag just left of a `notehead_whole` that makes it a natural
    harmonic, not a whole note, or None. A full-size flag is another voice's."""
    for f in flag_events:
        dx = head_ev.xc - f.xc
        if dx <= 0 or dx > tol.spacing * 2.5:
            continue
        if abs(f.yc - head_ev.yc) > tol.spacing * 2.0:
            continue
        # Grace scale: the flag's metrics-box height (its font size) is well
        # under the head's; a same-size neighbour flag would be 1.0.
        if not (0 < head_ev.height) or f.height >= head_ev.height * 0.8:
            continue
        return f
    return None


class _StaffGlyphs(NamedTuple):
    """One notation staff's glyphs and paths, by category, x-sorted for bisecting."""
    events: list
    stems: list
    stem_xs: list
    beams: list
    curves: list
    flag_events: list
    flag_xs: list
    dot_events: list
    # Unrecognised glyphs by kind (smufl_unknown_kind); Maestro and Opus ones
    # can't be classified, so all count as meaningful.
    unknown_meaningful: list
    unknown_noteheads: list
    unknown_furniture: list


def decode_note_events(page, staff_top, staff_bottom, staff_x0, staff_x1, line_ys,
                       spacing=None):
    """Decode one standard-notation staff: (NoteEvents sorted by x, stats). Empty
    line_ys leaves rests undecided. Callers must act on `stats`, not only log it."""
    tol = _Tol(spacing if spacing else _spacing_from_lines(line_ys),
               staff_bottom - staff_top, staff_x1 - staff_x0)
    glyphs = extract_glyph_events(page)
    stats = _empty_stats(glyphs)
    if not glyphs.events:
        return [], stats

    staff = _gather_staff(page, glyphs, staff_top, staff_bottom, staff_x0, staff_x1, tol)

    # Dots first: one dot glyph belongs to exactly one note (see _assign_dots).
    dot_owners = [e for e in staff.events
                  if e.category in NOTEHEAD_CATS or e.category in REST_CATS]
    dots_unassigned_at = []
    dot_counts, dots_unassigned_no_candidate, dots_unassigned_eliminated = _assign_dots(
        dot_owners, staff.dot_events, tol, staff.stems, unassigned_at=dots_unassigned_at)

    coincident_stem, coincident_split_pairs, coincident_unsplit_pairs = (
        _bind_coincident_pairs(staff, tol))

    notes = []
    stems_by_key = {}
    undecided_rests = 0
    no_stem_noteheads = 0
    no_stem_at = []
    for ev in staff.events:
        dots = min(dot_counts.get(id(ev), 0), 2)
        if ev.category in NOTEHEAD_CATS:
            base, flags, stem, floored = _read_notehead(ev, staff, coincident_stem, tol)
            no_stem_noteheads += floored
            if floored:
                no_stem_at.append(ev.xc)
            key = None
            if stem is not None:
                key = _stem_key(stem)
                stems_by_key[key] = stem
            notes.append(NoteEvent(ev.xc, ev.yc, base, flags, dots,
                                   False, ev.category, notehead_kind=ev.category,
                                   stem_key=key))
        elif ev.category in REST_CATS:
            rest = _read_rest(ev, staff, line_ys, tol)
            if rest is None:
                continue  # it's a flag - counted via the notehead's stem (see FLAG_HOOKS)
            cat, base, undecided = rest
            undecided_rests += undecided
            notes.append(NoteEvent(ev.xc, ev.yc, base, 0, dots, True, cat))

    notes.sort(key=lambda n: n.x)
    _assign_stem_directions(notes, stems_by_key)
    _mark_ties(notes, staff.curves, tol)

    stats.update({
        "unknown_glyphs": len(staff.unknown_meaningful),
        "unknown_ratio": (len(staff.unknown_meaningful) / len(staff.events)
                          if staff.events else 0.0),
        "unknown_noteheads": len(staff.unknown_noteheads),
        "unknown_furniture": len(staff.unknown_furniture),
        "unknown_at_flag_position": _unknown_at_flag_position(staff, tol),
        "unknown_gid_or_name_sample": sorted(
            {(u.family, u.calibration_key) for u in staff.unknown_meaningful}, key=repr)[:20],
        "unknown_notehead_sample": sorted(
            {(u.family, u.calibration_key) for u in staff.unknown_noteheads}, key=repr)[:20],
        "band_glyphs": len(staff.events),
        "note_events": len(notes),
        "stem_count": len(staff.stems),
        "stem_bearing_noteheads": sum(
            1 for n in notes
            if not n.is_rest and n.notehead_kind in NOTEHEAD_CATS
            and n.notehead_kind != "notehead_whole"),
        "beam_segment_count": len(staff.beams),
        "curve_count": len(staff.curves),
        "undecided_rests": undecided_rests,
        "no_stem_noteheads": no_stem_noteheads,
        "dots_unassigned": dots_unassigned_no_candidate + dots_unassigned_eliminated,
        "dots_unassigned_no_candidate": dots_unassigned_no_candidate,
        "dots_unassigned_eliminated": dots_unassigned_eliminated,
        "dots_unassigned_at": dots_unassigned_at,
        "coincident_split_pairs": coincident_split_pairs,
        "coincident_unsplit_pairs": coincident_unsplit_pairs,
        "no_stem_at": no_stem_at,
    })
    return notes, stats


def _empty_stats(glyphs):
    """The decode's stats before anything is read."""
    return {
        "unknown_glyphs": 0,
        "unknown_ratio": 0.0,
        # Unread glyphs where a flag attaches: uncalibrated flags, wrong durations.
        "unknown_at_flag_position": 0,
        "unknown_gid_or_name_sample": [],
        "band_glyphs": 0,
        "note_events": 0,
        "stem_count": 0,
        # Noteheads that take a stem (all but whole notes). With zero stems, the
        # stem/beam pass failed for the staff (see rhythm._resolve_rhythm_source).
        "stem_bearing_noteheads": 0,
        "beam_segment_count": 0,
        "curve_count": 0,
        # One-glyph rests read as half rests because position couldn't decide.
        "undecided_rests": 0,
        # Quarter-or-shorter heads with no stem, emitted as quarters, plus natural
        # harmonics (_harmonic_attack_flag).
        "no_stem_noteheads": 0,
        # Augmentation dots bound to no note (see _assign_dots).
        "dots_unassigned": 0,
        "dots_unassigned_no_candidate": 0,
        "dots_unassigned_eliminated": 0,
        # Positions, so the caller can name the bar.
        "dots_unassigned_at": [],
        "no_stem_at": [],
        # Unison pairs given a stem each, and those left unsplit.
        "coincident_split_pairs": 0,
        "coincident_unsplit_pairs": 0,
        "font_warnings": list(glyphs.warnings),
    }


def _gather_staff(page, glyphs, staff_top, staff_bottom, staff_x0, staff_x1, tol):
    """The glyphs in this staff's band, and the stems, beams and curves
    drawn across it."""
    pad = (staff_bottom - staff_top) * 1.6
    band_lo, band_hi = staff_top - pad, staff_bottom + pad
    x_pad = tol.glyph_x_pad
    events = [e for e in glyphs.events
              if band_lo <= e.yc <= band_hi and staff_x0 - x_pad <= e.xc <= staff_x1 + x_pad]

    stems, beams, curves = extract_stems_beams_curves(
        page, staff_top, staff_bottom, staff_x0, staff_x1, tol)

    flag_events = sorted((e for e in events if e.category in FLAG_CATS), key=lambda e: e.xc)
    dot_events = sorted((e for e in events if e.category in DOT_CATS), key=lambda e: e.xc)
    unknown_kinds = [(e, smufl_unknown_kind(e.code) if e.smufl else "duration")
                     for e in events if e.category is None]
    return _StaffGlyphs(
        events=events,
        stems=stems,
        stem_xs=[s.x for s in stems],
        beams=beams,
        curves=curves,
        flag_events=flag_events,
        flag_xs=[e.xc for e in flag_events],
        dot_events=dot_events,
        unknown_meaningful=[e for e, kind in unknown_kinds if kind != "furniture"],
        unknown_noteheads=[e for e, kind in unknown_kinds if kind == "notehead"],
        unknown_furniture=[e for e, kind in unknown_kinds if kind == "furniture"],
    )


def _bind_coincident_pairs(staff, tol):
    """Give each copy of a unison drawn twice (once per voice) its own stem.
    Returns ({id(glyph event): Stem}, split pairs, unsplit pairs)."""
    groups = collections.defaultdict(list)
    for ev in staff.events:
        if ev.category in NOTEHEAD_CATS and ev.category not in (
                "notehead_whole", "notehead_half"):
            groups[(ev.family, ev.gid, round(ev.x0, 2), round(ev.y0, 2))].append(ev)
    coincident_stem = {}
    split_pairs = 0
    unsplit_pairs = 0
    dup_groups = [g for g in groups.values() if len(g) >= 2]
    if not dup_groups:
        return coincident_stem, split_pairs, unsplit_pairs

    claimed_xs = _claimed_stem_xs(staff, dup_groups, tol)
    onset_tol = tol.spacing * _ONSET_SHARE_SPACINGS
    for group in dup_groups:
        rep = group[0]
        ex0, ex1 = rep.stem_edges
        candidates = _rank_stems(staff.stems, staff.stem_xs, ex0, ex1, rep.yc, tol)
        runner = None
        for _key, stem in candidates[1:]:
            if not any(abs(stem.x - cx) <= onset_tol for cx in claimed_xs):
                runner = stem
                break
        if candidates and runner is not None:
            split_pairs += 1
            coincident_stem[id(group[0])] = candidates[0][1]
            coincident_stem[id(group[1])] = runner
            for member in group[2:]:
                coincident_stem[id(member)] = candidates[0][1]
        elif candidates:
            # No free runner-up: both on the winner, counted as unsplit.
            unsplit_pairs += 1
            for member in group:
                coincident_stem[id(member)] = candidates[0][1]
    return coincident_stem, split_pairs, unsplit_pairs


def _claimed_stem_xs(staff, dup_groups, tol):
    """The stem x-columns claimed by every other notehead's own best stem.
    Keyed on x, not identity: one printed stem can arrive as abutting segments."""
    dup_ids = {id(m) for g in dup_groups for m in g}
    claimed = set()
    for ev in staff.events:
        if (ev.category in NOTEHEAD_CATS
                and ev.category != "notehead_whole"
                and id(ev) not in dup_ids):
            ex0, ex1 = ev.stem_edges
            own = _best_stem(staff.stems, staff.stem_xs, ex0, ex1, ev.yc, tol)
            if own is not None:
                claimed.add(round(own.x, 2))
    return claimed


def _read_notehead(ev, staff, coincident_stem, tol):
    """One notehead's (base duration, flag count, stem, floored); floored is 1
    where no stem could settle the duration."""
    stem = None
    floored = 0
    # Only quarter-or-shorter heads need their stem for duration.
    duration_needs_stem = False
    harmonic_head = (ev.category == "notehead_whole"
                     and _harmonic_attack_flag(ev, staff.flag_events, tol) is not None)
    if ev.category == "notehead_whole" and not harmonic_head:
        # Whole notes take no stem, so a nearby one would be a false hit.
        base, flags = 4.0, 0
    elif harmonic_head:
        # A natural harmonic: duration floored. The only stem in reach is the
        # grace note's.
        base, flags = 1.0, 0
        floored = 1
    elif ev.category == "notehead_half":
        # A half note's stem gives only its voice; a neighbour's may be taken,
        # and _assign_stem_directions rejects the contradictions.
        base, flags = 2.0, 0
        ex0, ex1 = ev.stem_edges
        stem = _best_stem(staff.stems, staff.stem_xs, ex0, ex1, ev.yc, tol)
    else:
        base = 1.0  # filled/x/diamond head: quarter-or-shorter
        flags = 0
        duration_needs_stem = True
        ex0, ex1 = ev.stem_edges
        if id(ev) in coincident_stem:
            # Decided with its twin (see _bind_coincident_pairs).
            stem = coincident_stem[id(ev)]
        else:
            stem = _best_stem(staff.stems, staff.stem_xs, ex0, ex1, ev.yc, tol)
        if stem is not None:
            hooks = _flag_count_near(staff.flag_events, staff.flag_xs, stem, ev.yc, tol)
            beam_levels = _beam_count_near(staff.beams, stem, ev.yc, tol)
            flags = max(hooks, beam_levels)
    if stem is None and ev.category != "notehead_whole":
        # An inner chord member: the chord's stem runs through it. For voice
        # grouping only; the chord's duration comes from all its members.
        ex0, ex1 = ev.stem_edges
        stem = _stem_through_notehead(staff.stems, staff.stem_xs, ex0, ex1, ev.yc, tol)
        if stem is None and duration_needs_stem:
            floored = 1
    return base, flags, stem, floored


def _read_rest(ev, staff, line_ys, tol):
    """One rest glyph's (category, base duration, undecided), or None where
    the glyph is really a flag."""
    if ev.category == "flag8_or_rest_quarter":
        # One glyph draws both: a stem near it means a flag. Barlines are kept
        # out of the stems, or a rest beside one would vanish.
        if _has_stem_near(staff.stems, staff.stem_xs, ev.x0 - tol.rest_stem_pad,
                          ev.x1 + tol.rest_stem_pad, ev.yc, tol):
            return None
        cat = "rest_quarter"
    else:
        cat = ev.category
    undecided = 0
    if cat == "rest_half_whole":
        base, decided = half_or_whole_rest(ev.yc, line_ys, tol.spacing)
        if not decided or not ev.ink_measured:
            # Without the ink the position is the baseline, which sits on the
            # grid for this glyph: no evidence either way.
            base, undecided = 2.0, 1
    else:
        # The glyph spells the value (REST_VALUES).
        base = REST_VALUES.get(cat, 1.0)
    return cat, base, undecided


def _unknown_at_flag_position(staff, tol):
    """How many unrecognised non-furniture glyphs sit where a flag attaches."""
    suspect = 0
    for u in staff.unknown_meaningful:
        stem = _best_stem(staff.stems, staff.stem_xs, u.x0, u.x1, u.yc, tol,
                          x_tol=tol.flag_x_tol, y_tol=tol.flag_y_tol)
        if stem is None:
            continue
        free_y = stem.y1 if abs(stem.y1 - u.yc) > abs(stem.y0 - u.yc) else stem.y0
        if _at_stem_end(u, free_y, tol):
            suspect += 1
    return suspect
