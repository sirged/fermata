"""Per-bar issue records for proofing. Each locates a figure another stage
computed; the ExtractionResult totals stay the figures of record."""

from __future__ import annotations

import bisect
import enum

from .. import musicxml as mxl
from .beats import _beat_quarters
from .conformance import _voice_quarters
from .frets import _MAX_SANE_FRET
from .meter import _measure_quarter_length
from .report import _quarters_text


class IssueKind(enum.StrEnum):
    """What a record says about its bar. The values are the API's words."""

    # The bar's arithmetic (Rule 8), one record per voice that doesn't add up.
    # A short voice filled out with rests deduced from the meter is VOICE_PADDED.
    BAR_OVERFULL = "bar_overfull"
    BAR_SHORT = "bar_short"
    VOICE_PADDED = "voice_padded"
    # A short opening bar excused as a pickup - an assumption about the page.
    PICKUP_ASSUMED = "pickup_assumed"
    # Nothing was read from the bar; it holds a bar of rests.
    BAR_UNREAD = "bar_unread"
    # How the bar's durations were obtained.
    RHYTHM_FROM_SPACING = "rhythm_from_spacing"
    RHYTHM_DEGRADED = "rhythm_degraded"
    STEM_MISSING = "stem_missing"
    DOT_UNATTACHED = "dot_unattached"
    REST_SHORTENED = "rest_shortened"
    # The notes and their fret numbers.
    NOTES_MISSING = "notes_missing"
    FRET_UNMATCHED = "fret_unmatched"
    FRET_BEYOND_NECK = "fret_beyond_neck"
    DIGIT_UNASSIGNED = "digit_unassigned"
    TIE_UNMATCHED = "tie_unmatched"
    # Harmonic signs not read into a note: brackets round no fret number, or
    # harmonic text or a diamond no note took up.
    HARMONIC_UNPLACED = "harmonic_unplaced"
    HARMONIC_MARKER_UNREAD = "harmonic_marker_unread"
    # Form marks read only partly and left out of the file.
    REPEAT_UNREAD = "repeat_unread"
    VOLTA_UNREAD = "volta_unread"
    VOLTA_TRUNCATED = "volta_truncated"
    NAVIGATION_UNRESOLVED = "navigation_unresolved"


# The kinds a bar's own content settles: once every voice adds up, these no
# longer describe it. The proof queue uses this to mark an edited bar fixed.
ARITHMETIC_KINDS = frozenset({IssueKind.BAR_OVERFULL, IssueKind.BAR_SHORT,
                              IssueKind.VOICE_PADDED})

_KIND_ORDER = {kind: i for i, kind in enumerate(IssueKind)}

# Per-bar tallies _read_bar keeps, by the kind each becomes.
TALLY_KINDS = {
    "notes_missing": IssueKind.NOTES_MISSING,
    "unmatched_columns": IssueKind.FRET_UNMATCHED,
    "rests_shortened": IssueKind.REST_SHORTENED,
}

# A stray digit within this many spacings of the fret band is reported in its
# bar; further out it is page furniture, counted only in the document total.
DIGIT_NEAR_SPACINGS = 1.0

# A bar's region past its outer staff lines, in line spacings: above for ledger
# notes, below for the lowest string's digits.
REGION_PAD_ABOVE = 2.0
REGION_PAD_BELOW = 1.0

# One misreading (a missed triplet, a wrong meter) gives every bar it touches
# the same numbers, so these kinds key on the meter and the length read.
_LENGTH_KEYED = frozenset({*ARITHMETIC_KINDS, IssueKind.PICKUP_ASSUMED})


def pattern_key(record) -> str:
    """The key shared by records one answer is likely to settle, such as
    `bar_short:3/4:2.5`; derived from the record's fields, never stored."""
    kind = IssueKind(record["kind"])
    if kind in _LENGTH_KEYED:
        num, den = record["time_signature"]
        return f"{kind}:{num}/{den}:{_quarters_text(record['found_quarters'])}"
    for field in ("dot_cause", "cause", "tie_end", "digit"):
        if field in record:
            return f"{kind}:{record[field]}"
    return str(kind)


def _beats(quarters, ts):
    """A quarter-note length in the meter's own beat unit (eighths in 6/8)."""
    return quarters * ts[1] / 4


def _arithmetic(bar, beats, ts, anacrusis):
    """The Rule 8 records for one measured bar - see IssueKind."""
    budget = _measure_quarter_length(ts)
    read = _voice_quarters(beats, count_inferred=False)
    if not read:
        return []
    if bar in anacrusis:
        found = max(read)
        return [{
            "kind": IssueKind.PICKUP_ASSUMED, "time_signature": list(ts),
            "expected_quarters": budget, "found_quarters": found,
            "expected_beats": _beats(budget, ts), "found_beats": _beats(found, ts),
        }]
    out = []
    for voice, (found, beats_v) in enumerate(zip(read, mxl.voices_of(beats)), start=1):
        if found > budget + 1e-6:
            kind = IssueKind.BAR_OVERFULL
        elif found < budget - 1e-6:
            kind = IssueKind.BAR_SHORT
        else:
            continue
        record = {
            "kind": kind, "voice": voice, "time_signature": list(ts),
            "expected_quarters": budget, "found_quarters": found,
            "expected_beats": _beats(budget, ts), "found_beats": _beats(found, ts),
        }
        padded = sum(_beat_quarters(code, dots) for code, dots, notes in beats_v
                     if mxl.is_inferred_rest(notes))
        if kind == IssueKind.BAR_SHORT and padded:
            record["kind"] = kind = IssueKind.VOICE_PADDED
            record["padded_quarters"] = padded
        out.append(record)
    return out


def _beyond_neck(beats, tuning, fifths):
    """A record per non-harmonic note past _MAX_SANE_FRET. `written` is False
    where no MusicXML pitch can express it and the file holds a rest (Rule 11)."""
    out = []
    for voice, note in _notes(beats):
        string, fret = int(note[0]), int(note[1])
        if fret <= _MAX_SANE_FRET or mxl.note_harmonic(note):
            continue
        written = (1 <= string <= len(tuning) and mxl.is_representable(
            mxl.open_string_midi(tuning, string) + fret, fifths))
        out.append({"kind": IssueKind.FRET_BEYOND_NECK, "voice": voice,
                    "string": string, "fret": fret, "written": written})
    return out


def _notes(beats):
    """(voice, note) for every note of a bar, voices numbered from 1."""
    for voice, beats_v in enumerate(mxl.voices_of(beats), start=1):
        for _code, _dots, notes in beats_v:
            for note in notes or ():
                yield voice, note


def _has_harmonic(beats):
    return any(mxl.note_harmonic(note) for _voice, note in _notes(beats))


def bar_at(bounds, first_bar, x):
    """The document bar x falls in, as _read_staff assigns columns: a boundary
    belongs to the bar it opens; outside the staff, the end bar."""
    i = bisect.bisect_right(bounds, x) - 1
    return first_bar + min(max(i, 0), len(bounds) - 2)


def bar_issues(*, measures, conformance, unread_bars, prov_bars, tallies, marks,
               tie_ends, repeats_unread_bars, endings_unread_bars,
               endings_truncated_bars, nav_unresolved_bars, tuning, fifths,
               spacing_provenance, degraded_provenance) -> list[dict]:
    """Every issue record for one extraction, in bar order. `tallies` maps a bar
    to a Counter keyed as TALLY_KINDS; `marks` is (bar, kind, fields)."""
    per_bar = {}

    def add(bar, record):
        per_bar.setdefault(bar, []).append(record)

    anacrusis = set(conformance.anacrusis_bars) if conformance else set()
    for bar, (beats, ts) in enumerate(measures, start=1):
        if ts:
            for record in _arithmetic(bar, beats, tuple(ts), anacrusis):
                add(bar, record)
        for record in _beyond_neck(beats, tuning, fifths):
            add(bar, record)
    for bar in unread_bars:
        add(bar, {"kind": IssueKind.BAR_UNREAD})
    for provenance, kind in ((spacing_provenance, IssueKind.RHYTHM_FROM_SPACING),
                             (degraded_provenance, IssueKind.RHYTHM_DEGRADED)):
        for bar in prov_bars.get(provenance, ()):
            add(bar, {"kind": kind})
    for bar, counts in tallies.items():
        for key, kind in TALLY_KINDS.items():
            if counts.get(key):
                add(bar, {"kind": kind, "count": counts[key]})

    stemless = {}
    dots = {}
    markers = {}
    for bar, kind, fields in marks:
        if kind == IssueKind.HARMONIC_MARKER_UNREAD:
            if 1 <= bar <= len(measures) and _has_harmonic(measures[bar - 1][0]):
                continue
            key = (bar, fields["marker"])
            if key in markers:
                box = markers[key]["marker_box"]
                markers[key]["marker_box"] = [*map(min, box[:2], fields["marker_box"][:2]),
                                              *map(max, box[2:], fields["marker_box"][2:])]
            else:
                markers[key] = {"kind": kind, **fields}
                add(bar, markers[key])
        elif kind == IssueKind.STEM_MISSING:
            stemless[bar] = stemless.get(bar, 0) + 1
        elif kind == IssueKind.DOT_UNATTACHED:
            key = (bar, fields["dot_cause"])
            dots[key] = dots.get(key, 0) + fields["count"]
        else:
            add(bar, {"kind": kind, **fields})
    for bar, count in stemless.items():
        add(bar, {"kind": IssueKind.STEM_MISSING, "count": count})
    for (bar, cause), count in dots.items():
        add(bar, {"kind": IssueKind.DOT_UNATTACHED, "count": count, "dot_cause": cause})

    for bar, voice, string, fret, end in tie_ends:
        add(bar, {"kind": IssueKind.TIE_UNMATCHED, "voice": voice, "string": string,
                  "fret": fret, "tie_end": end})
    for bars, kind in ((repeats_unread_bars, IssueKind.REPEAT_UNREAD),
                       (endings_unread_bars, IssueKind.VOLTA_UNREAD),
                       (endings_truncated_bars, IssueKind.VOLTA_TRUNCATED),
                       (nav_unresolved_bars, IssueKind.NAVIGATION_UNRESOLVED)):
        for bar in bars:
            add(bar, {"kind": kind})

    out = []
    for bar in sorted(per_bar):
        records = sorted(per_bar[bar], key=lambda r: (_KIND_ORDER[r["kind"]],
                                                       r.get("voice") or 0))
        for record in records:
            record["kind"] = str(record["kind"])
            record["pattern_key"] = pattern_key(record)
            out.append({"bar": bar, "measure_index": bar - 1, **record})
    return out
