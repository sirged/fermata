"""Which rhythm source each tab staff resolves to (the PROV_* values), and why."""

from __future__ import annotations

from .. import glyph_rhythm as glyph

# Where one tab staff's durations came from. Document warnings and the rhythm
# confidence are all derived from the set of these, in _rhythm_report.
PROV_GLYPHS = "glyphs"
PROV_GLYPHS_DEGRADED = "glyphs-degraded"
PROV_SPACING = "spacing"

# Share of a staff's glyphs left unclassified; an unmapped flag or rest gives a
# wrong duration silently, so past these the decode is distrusted.
_UNKNOWN_RATIO_FALLBACK = 0.35
_UNKNOWN_RATIO_WARN = 0.10


class _RhythmSource:
    """One tab staff's resolved rhythm source: where its durations come
    from, the decoded events if any, and what to tell the user about it."""

    __slots__ = ("provenance", "note_events", "note_xs", "detail", "stats")

    def __init__(self, provenance, note_events=None, detail=None, stats=None):
        self.provenance = provenance
        self.note_events = note_events or []
        self.note_xs = [n.x for n in self.note_events]
        self.detail = detail
        self.stats = stats or {}

    @property
    def uses_glyphs(self):
        return self.provenance in (PROV_GLYPHS, PROV_GLYPHS_DEGRADED)


def _resolve_rhythm_source(page, std_staff, pair_reason, decoded):
    """Decide how one tab staff's durations will be read, and say why.
    `decoded` memoises decode_note_events per notation staff."""
    if std_staff is None:
        return _RhythmSource(PROV_SPACING, detail=pair_reason or "no paired notation staff")

    key = id(std_staff)
    if key not in decoded:
        decoded[key] = glyph.decode_note_events(
            page, std_staff.top, std_staff.bottom, std_staff.x0, std_staff.x1,
            std_staff.line_ys, std_staff.spacing,
        )
    note_events, stats = decoded[key]

    font_warnings = stats.get("font_warnings") or []
    if not note_events:
        detail = font_warnings[0] if font_warnings else (
            "no readable music-font note glyphs on the paired notation staff"
        )
        return _RhythmSource(PROV_SPACING, detail=detail, stats=stats)

    ratio = stats.get("unknown_ratio", 0.0)
    unknown = stats.get("unknown_glyphs", 0)
    at_flag = stats.get("unknown_at_flag_position", 0)
    sample = stats.get("unknown_gid_or_name_sample") or []
    unknown_heads = stats.get("unknown_noteheads", 0)
    head_sample = stats.get("unknown_notehead_sample") or []

    if unknown_heads and ratio <= _UNKNOWN_RATIO_FALLBACK:
        # Reported however few: on a dense staff a couple of unknown heads
        # barely move the ratio, yet each loses its duration and its voice.
        return _RhythmSource(
            PROV_GLYPHS_DEGRADED, note_events, stats=stats,
            detail=(
                f"{unknown_heads} notehead(s) on the paired notation staff are outside "
                f"this decoder's calibrated vocabulary ({head_sample[:6]}) - each one's "
                "duration was inferred from what the bar had left over rather than read, "
                "and its tab digits may have been attached to another voice"
            ),
        )

    if ratio > _UNKNOWN_RATIO_FALLBACK:
        return _RhythmSource(
            PROV_SPACING, note_events, stats=stats,
            detail=(
                f"{unknown} of {stats.get('band_glyphs', 0)} music glyphs on the paired "
                f"notation staff are outside this decoder's calibrated vocabulary "
                f"({ratio:.0%}) - durations from it cannot be trusted "
                f"(unrecognised glyphs: {sample[:6]})"
            ),
        )
    if at_flag or ratio > _UNKNOWN_RATIO_WARN:
        why = (
            f"{at_flag} unrecognised glyph(s) sit where a flag attaches to a stem"
            if at_flag else
            f"{unknown} of {stats.get('band_glyphs', 0)} music glyphs are unrecognised ({ratio:.0%})"
        )
        return _RhythmSource(
            PROV_GLYPHS_DEGRADED, note_events, stats=stats,
            detail=(
                f"{why} - some durations on this system may be wrong "
                f"(unrecognised glyphs: {sample[:6]})"
            ),
        )
    undecided = stats.get("undecided_rests", 0)
    if undecided:
        # Maestro and Opus draw the half and whole rest with one glyph; read as
        # a half where position doesn't say, so a bar may be two quarters short.
        return _RhythmSource(
            PROV_GLYPHS_DEGRADED, note_events, stats=stats,
            detail=(
                f"{undecided} rest(s) on the paired notation staff are drawn with the one "
                "glyph that serves as both the half and the whole rest, and their position "
                "did not say which - each was read as a half rest, so a bar holding one may "
                "be short by two quarter notes of silence"
            ),
        )
    no_stem = stats.get("no_stem_noteheads", 0)
    if no_stem:
        # A filled head with no stem goes out as a quarter, its longest reading,
        # with no voice signal. Not ratio-gated.
        return _RhythmSource(
            PROV_GLYPHS_DEGRADED, note_events, stats=stats,
            detail=(
                f"{no_stem} notehead(s) on the paired notation staff have no stem this "
                "decoder could find, so no flag or beam could be counted for them - each "
                "was given the longest duration its notehead alone allows (a quarter) "
                "rather than a read one, and reads long wherever the score wrote it "
                "shorter"
            ),
        )
    stem_bearing = stats.get("stem_bearing_noteheads", 0)
    if stats.get("stem_count", 0) == 0 and stem_bearing:
        # No stem anywhere under stem-bearing heads means the stem pass failed;
        # head shapes still fix whole and half notes, so keep it, degraded.
        return _RhythmSource(
            PROV_GLYPHS_DEGRADED, note_events, stats=stats,
            detail=(
                f"the paired notation staff decoded {stem_bearing} stem-bearing notehead(s) "
                "but the stem/beam vector pass found no stems on it at all - so no note's "
                "flags, beams or voice could be read, and any duration shorter than the "
                "notehead shape alone fixes would have been floored to a quarter"
            ),
        )
    return _RhythmSource(PROV_GLYPHS, note_events, stats=stats)
