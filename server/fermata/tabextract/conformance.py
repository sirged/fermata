"""Ties, and whether each bar adds up to its meter (the MusicXML profile's
Rule 8), counted from the same beats model the emitter reads."""

from __future__ import annotations

import collections
from typing import NamedTuple

from .. import musicxml as mxl
from .beats import _beat_quarters
from .meter import _measure_quarter_length


class _TieReport(NamedTuple):
    """What _resolve_ties did. `unpaired` counts erased tie ends, not ties;
    `ends` is each as (bar, voice, string, fret, "start" or "stop")."""
    written: int
    unpaired: int
    bars: list[int]
    ends: tuple = ()


def _resolve_ties(measures) -> _TieReport:
    """Pair each tie start with a stop in its voice's next sounding beat, or erase
    it; the held note takes the struck note's string and fret. Beats are
    replaced, not mutated: their notes list can be a tab column's own."""
    written = 0
    unpaired = 0
    bars = []
    ends = []
    closed = set()

    class _Slot:
        """One sounding beat of one voice: where it lives, and its notes."""
        __slots__ = ("bar", "voice", "voice_number", "index", "notes")

        def __init__(self, bar, voice, voice_number, index):
            self.bar = bar
            self.voice = voice
            self.voice_number = voice_number
            self.index = index
            self.notes = voice[index][2]

        def replace(self, note_index, note):
            notes = list(self.notes)
            notes[note_index] = note
            code, dots, _old = self.voice[self.index]
            self.voice[self.index] = (code, dots, notes)
            self.notes = notes

        def remark(self, note_index, **marks):
            self.replace(note_index, mxl.mark_note(self.notes[note_index], **marks))

    per_voice = collections.defaultdict(list)
    for index, measure_in in enumerate(measures):
        # A measure is (beats, meter) or a bare beats list.
        beats_in = (measure_in[0] if isinstance(measure_in, tuple) and len(measure_in) == 2
                    else measure_in)
        for voice_number, voice in enumerate(mxl.voices_of(beats_in), start=1):
            for beat_index, (_code, _dots, notes) in enumerate(voice):
                if not notes and mxl.is_inferred_rest(notes):
                    continue
                per_voice[voice_number].append(
                    _Slot(index + 1, voice, voice_number, beat_index))

    for slots in per_voice.values():
        for position, slot in enumerate(slots):
            starts = [i for i, n in enumerate(slot.notes)
                      if mxl.note_tie_start(n)]
            following = slots[position + 1] if position + 1 < len(slots) else None
            for note_index in starts:
                note = slot.notes[note_index]
                partner = None
                if following is not None:
                    for i, candidate in enumerate(following.notes):
                        if (id(following), i) in closed:
                            continue
                        if mxl.note_tie_stop(candidate):
                            partner = i
                            break
                if partner is None:
                    unpaired += 1
                    bars.append(slot.bar)
                    ends.append(_tie_end(slot, note, "start"))
                    slot.remark(note_index, tie_start=False)
                    continue
                string, fret = note
                # Keep the partner's own tie start: a chain's middle note is
                # both a stop and a start.
                following.replace(partner, mxl.MarkedNote(
                    string, fret, tie_stop=True,
                    tie_start=mxl.note_tie_start(following.notes[partner]),
                    harmonic=mxl.note_harmonic(note)))
                closed.add((id(following), partner))
                written += 1

    # Stops no start reached.
    for slots in per_voice.values():
        for slot in slots:
            for i, note in enumerate(slot.notes):
                if mxl.note_tie_stop(note) and (id(slot), i) not in closed:
                    unpaired += 1
                    bars.append(slot.bar)
                    ends.append(_tie_end(slot, note, "stop"))
                    slot.remark(i, tie_stop=False)
    return _TieReport(written, unpaired, sorted(set(bars)), tuple(ends))


def _tie_end(slot, note, end):
    """One erased tie end as _TieReport.ends records it."""
    string, fret = note
    return (slot.bar, slot.voice_number, int(string), int(fret), end)


def _voice_quarters(beats, count_inferred=True) -> list[float]:
    """Each voice's length in quarters; `count_inferred=False` leaves out
    inferred rests, giving what was read."""
    return [sum(_beat_quarters(code, dots) for code, dots, notes in v
                if count_inferred or not mxl.is_inferred_rest(notes))
            for v in mxl.voices_of(beats)]


class _BarConformance(NamedTuple):
    """How many bars fail Rule 8, and how. `defective` counts a bar once;
    overfull + short counts a bar with one voice each way twice."""

    overfull: int
    short: int
    defective: int
    counted: int
    # Bars holding silence deduced from the meter (1-based). A padded bar with
    # a meter is always also short; a meterless bar is padded but not measured.
    padded: int = 0
    padded_bars: tuple[int, ...] = ()
    # Total inferred silence in quarter notes, read off the emitted beats.
    inferred_quarters: float = 0.0
    # Listed because _rhythm_report takes the union with unread bars, and a
    # bar can be both.
    defective_bars: tuple[int, ...] = ()
    # Pickup bars lifted out of `short`/`defective` (_anacrusis_bars); listed
    # because the exemption is an assumption.
    anacrusis: int = 0
    anacrusis_bars: tuple[int, ...] = ()


def _anacrusis_bars(bar_info, last_index) -> tuple[int, ...]:
    """Bars a pickup excuses from Rule 8, or (). Bar 1 must be short in every
    voice and the final bar, in the same meter, must corroborate: complete
    (returns bar 1) or short by what bar 1 has (returns both)."""
    tol = 1e-6
    if len(bar_info) < 2:
        return ()
    i1, min1, max1, b1 = bar_info[0]
    iN, minN, maxN, bN = bar_info[-1]
    if i1 != 1 or iN != last_index or b1 != bN:
        return ()
    if not (max1 < b1 - tol):
        return ()
    final_complete = abs(minN - bN) <= tol and abs(maxN - bN) <= tol
    if final_complete:
        return (1,)
    final_short = maxN < bN - tol
    if final_short and abs((max1 + maxN) - bN) <= tol:
        return (1, iN)
    return ()


def _bar_conformance(measures) -> _BarConformance:
    """Count bars whose voices don't add up to the meter (Rule 8), each way.
    Inferred rests are left out, else a padded bar could never be short."""
    overfull = 0
    short = 0
    counted = 0
    padded_bars = []
    defective_bars = []
    inferred_quarters = 0.0
    # For _anacrusis_bars; last_index includes meterless trailing bars.
    bar_info = []
    last_index = 0
    for index, (beats, ts) in enumerate(measures, start=1):
        last_index = index
        # Before the meterless skip: such a bar still writes its `<forward>`.
        bar_inferred = sum(_beat_quarters(code, dots)
                           for v in mxl.voices_of(beats) for code, dots, notes in v
                           if mxl.is_inferred_rest(notes))
        if bar_inferred:
            padded_bars.append(index)
            inferred_quarters += bar_inferred
        if not ts:
            continue
        counted += 1
        budget = _measure_quarter_length(ts)
        voices = _voice_quarters(beats, count_inferred=False)
        if not voices:
            continue
        over = max(voices) > budget + 1e-6
        under = min(voices) < budget - 1e-6
        overfull += over
        short += under
        if over or under:
            defective_bars.append(index)
        bar_info.append((index, min(voices), max(voices), budget))
    # A pickup is short by definition, so only the short count moves.
    anacrusis = _anacrusis_bars(bar_info, last_index)
    excused = []
    for bar in anacrusis:
        if bar in defective_bars:
            defective_bars.remove(bar)
            short -= 1
            excused.append(bar)
    return _BarConformance(overfull, short, len(defective_bars), counted,
                           len(padded_bars), tuple(padded_bars),
                           inferred_quarters, tuple(defective_bars),
                           len(excused), tuple(excused))
