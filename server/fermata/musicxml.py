"""MusicXML 4.0 emission for guitar tab, per docs/musicxml-tab-profile.md (the
Rule numbers). `tuning` is lowest string first: tuning[i] is staff line i+1."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from datetime import date

# Divisions per quarter note (Rule 2): every duration must be whole, and a
# double-dotted 32nd needs 32. 480 is what notation programs write.
DIVISIONS = 480

# tabextract's duration codes (the value's denominator) to `<type>` names.
TYPE_NAMES = {
    1: "whole",
    2: "half",
    4: "quarter",
    8: "eighth",
    16: "16th",
    32: "32nd",
}

# Augmentation dots multiply a note's written value by these.
_DOT_FACTORS = (1.0, 1.5, 1.75)

# General MIDI Acoustic Guitar (nylon), numbered from 1 as MusicXML writes it.
_MIDI_PROGRAM_NYLON_GUITAR = 25

_STEP_SEMITONES = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}

# Line-of-fifths letters: position n is _FIFTHS_LETTERS[(n + 1) % 7] with alter
# (n + 1) // 7, so 0 is C, 6 is F sharp and -2 is B flat.
_FIFTHS_LETTERS = ("F", "C", "G", "D", "A", "E", "B")

# The spellings spell_pitch considers, as line-of-fifths positions: F flat (-8)
# to B sharp (12), the single-accidental range.
_FIFTHS_MIN = -8
_FIFTHS_MAX = 12

# Also used as an ECMAScript RegExp by the instrument editor (instruments.limits);
# whitespace is spelled out because Python and JavaScript differ on `\s`.
_PITCH_PAD = r"[ \t\n\r\f\v]*"
PITCH_NAME_PATTERN = rf"^{_PITCH_PAD}([A-Ga-g])(#{{1,2}}|b{{1,2}}|)(-?[0-9]+){_PITCH_PAD}$"
PITCH_NAME_GROUPS = ("step", "accidentals", "octave")
_PITCH_NAME_RE = re.compile(PITCH_NAME_PATTERN)

# MusicXML's `positive-divisions` excludes zero, so a zero-length beat is left out.
_MIN_DURATION = 1

# MusicXML's `octave` is 0 to 9. A fret misread from merged digits ("78") can
# land past it; that note is left out rather than failing the whole file.
MIN_OCTAVE = 0
MAX_OCTAVE = 9


class InferredRest(list):
    """The empty `notes` slot of a rest deduced from the meter, not printed.
    The mark is the type: it survives copy and pickle, but not slicing, list() or JSON."""

    __slots__ = ()


def inferred_rest() -> InferredRest:
    """A fresh notes list marked as inferred silence."""
    return InferredRest()


def is_inferred_rest(notes) -> bool:
    """Whether this beat's notes slot marks silence deduced from the meter."""
    return isinstance(notes, InferredRest)


# How a harmonic is played; either way it is written at the printed fret (Rule 19).
HARMONIC_NATURAL = "natural"
HARMONIC_ARTIFICIAL = "artificial"
HARMONIC_KINDS = (HARMONIC_NATURAL, HARMONIC_ARTIFICIAL)


class MarkedNote(tuple):
    """A `(string, fret)` tuple carrying a tie (#81) and a harmonic (#63). The marks
    survive copy and pickle, not tuple() or JSON: move the object."""

    def __new__(cls, string, fret, harmonic=None, tie_start=False, tie_stop=False):
        note = super().__new__(cls, (string, fret))
        if harmonic is not None and harmonic not in HARMONIC_KINDS:
            raise ValueError(f"not a harmonic kind: {harmonic!r}")
        note.harmonic = harmonic
        note.tie_start = bool(tie_start)
        note.tie_stop = bool(tie_stop)
        return note

    def __reduce__(self):
        # A tuple subclass is rebuilt from its contents alone, dropping the marks.
        string, fret = self
        return (MarkedNote, (string, fret, self.harmonic, self.tie_start, self.tie_stop))

    def with_marks(self, harmonic=..., tie_start=..., tie_stop=...) -> "MarkedNote":
        """A copy with the marks given; `...` leaves a mark as it is."""
        string, fret = self
        return MarkedNote(
            string, fret,
            harmonic=self.harmonic if harmonic is ... else harmonic,
            tie_start=self.tie_start if tie_start is ... else tie_start,
            tie_stop=self.tie_stop if tie_stop is ... else tie_stop,
        )

    def __repr__(self):
        marks = []
        if self.harmonic:
            marks.append(self.harmonic)
        if self.tie_stop:
            marks.append("tie-stop")
        if self.tie_start:
            marks.append("tie-start")
        string, fret = self
        return f"<note {fret}.{string}{' ' + ' '.join(marks) if marks else ''}>"


def mark_note(note, harmonic=..., tie_start=..., tie_stop=...) -> MarkedNote:
    """`note` with the marks given, from a plain `(string, fret)` or a MarkedNote."""
    if isinstance(note, MarkedNote):
        return note.with_marks(harmonic=harmonic, tie_start=tie_start, tie_stop=tie_stop)
    string, fret = note
    return MarkedNote(
        string, fret,
        harmonic=None if harmonic is ... else harmonic,
        tie_start=False if tie_start is ... else tie_start,
        tie_stop=False if tie_stop is ... else tie_stop,
    )


def note_harmonic(note):
    """Which kind of harmonic this note is, or None for an ordinary note."""
    return getattr(note, "harmonic", None)


def note_tie_start(note) -> bool:
    """Whether a tie is drawn from this note to the next of the same pitch."""
    return bool(getattr(note, "tie_start", False))


def note_tie_stop(note) -> bool:
    """Whether a tie arrives at this note from the previous of the same pitch."""
    return bool(getattr(note, "tie_stop", False))


# Part of the published profile (Rule 14): a consumer may match on it.
INFERRED_REST_FOOTNOTE = (
    "silence deduced from the time signature, not read from a rest printed in "
    "the source"
)


def _fifths_position(n: int) -> tuple[str, int]:
    """The (step, alter) at position n on the line of fifths."""
    return _FIFTHS_LETTERS[(n + 1) % 7], (n + 1) // 7


def spell_pitch(midi: int, fifths: int = 0) -> tuple[str, int, int]:
    """Spell a MIDI note as MusicXML (step, alter, octave) in a key (Rule 13). The
    octave follows the spelling: MIDI 60 spelled B sharp is octave 3."""
    pitch_class = midi % 12
    centre = fifths + 2
    best = None
    for n in range(_FIFTHS_MIN, _FIFTHS_MAX + 1):
        if (7 * n) % 12 != pitch_class:
            continue
        rank = (abs(n - centre), abs(_fifths_position(n)[1]), n)
        if best is None or rank < best:
            best = rank
    step, alter = _fifths_position(best[-1])
    octave = (midi - alter - _STEP_SEMITONES[step]) // 12 - 1
    return step, alter, octave


def parse_pitch_name(name) -> tuple[str, int, int]:
    """A tuning entry like "E2", "F#2" or "Eb3" as (step, alter, octave).
    fullmatch: Python's `$` also matches before a final newline."""
    m = _PITCH_NAME_RE.fullmatch(str(name))
    if not m:
        raise ValueError(f"not a pitch name: {name!r}")
    accidentals = m.group(2)
    alter = len(accidentals) if accidentals.startswith("#") else -len(accidentals)
    return m.group(1).upper(), alter, int(m.group(3))


def pitch_midi(step: str, alter: int, octave: int) -> int:
    return 12 * (octave + 1) + _STEP_SEMITONES[step] + alter


def tuning_midi(name) -> int:
    return pitch_midi(*parse_pitch_name(name))


def open_string_midi(tuning, string: int, capo: int = 0) -> int:
    """The sounding pitch of an open string, by MusicXML string number (1 is
    the highest), capo included."""
    if not 1 <= string <= len(tuning):
        raise ValueError(f"string {string} is not on a {len(tuning)}-string instrument")
    return tuning_midi(tuning[len(tuning) - string]) + (capo or 0)


def is_representable(midi: int, fifths: int = 0) -> bool:
    """Whether `<pitch>` can express this note (Rule 11), checked on the spelled
    octave: MIDI 131 is B9, but C flat 10."""
    return MIN_OCTAVE <= spell_pitch(midi, fifths)[2] <= MAX_OCTAVE


def unrepresentable_notes(measures, tuning, fifths=0, capo=None) -> int:
    """How many notes build() leaves out for having no writable `<pitch>`.
    Pass build()'s `fifths` and `capo`, or the count won't match the file."""
    tuning = list(tuning) if tuning else []
    if not tuning:
        return 0
    count = 0
    for measure_in in measures:
        beats_in, _ts = _split_measure(measure_in, None)
        for voice in voices_of(beats_in):
            for _code, _dots, notes in voice:
                for string, fret in notes or ():
                    string, fret = int(string), int(fret)
                    if not 1 <= string <= len(tuning):
                        count += 1
                        continue
                    midi = open_string_midi(tuning, string, capo) + fret
                    if not is_representable(midi, fifths):
                        count += 1
    return count


def beat_divisions(duration_code: int, dots: int = 0) -> int:
    """One beat's length in divisions; whole for any code in TYPE_NAMES."""
    if not duration_code:
        return 0
    factor = _DOT_FACTORS[min(max(dots, 0), len(_DOT_FACTORS) - 1)]
    return round(DIVISIONS * 4 * factor / duration_code)


def voices_of(beats):
    """A measure's beats as a list of voices; a flat list is one voice."""
    if not beats:
        return []
    return list(beats) if isinstance(beats[0], list) else [beats]


def writes_a_note(duration_code, dots, notes) -> bool:
    """Whether build() writes this beat as a `<note>`, not a `<forward>` (Rule 14)
    or nothing (zero length). Shared so written_beats matches the file."""
    if is_inferred_rest(notes):
        return False
    return beat_divisions(duration_code, dots) >= _MIN_DURATION


def written_beats(measures) -> int:
    """How many `<note>` beats build() writes, a chord counted once (Rule 7)."""
    count = 0
    for measure_in in measures:
        beats_in, _ts = _split_measure(measure_in, None)
        for voice in voices_of(beats_in):
            count += sum(1 for beat in voice if writes_a_note(*beat))
    return count


def _sub(parent, tag, text=None, **attrib):
    el = ET.SubElement(parent, tag, {k: str(v) for k, v in attrib.items()})
    if text is not None:
        el.text = str(text)
    return el


def _append_note(measure, duration, type_name, dots, voice, note_id, string=None,
                 fret=None, midi=None, fifths=0, chord=False, harmonic=None,
                 tie_start=False, tie_stop=False):
    """One `<note>`, a rest when `string` is None. Ties write `<tie>` and `<tied>`
    (Rule 18); the player reads only `<tied>`."""
    note = _sub(measure, "note", id=note_id)
    if string is None:
        _sub(note, "rest")
    else:
        if chord:
            _sub(note, "chord")
        step, alter, octave = spell_pitch(midi, fifths)
        pitch = _sub(note, "pitch")
        _sub(pitch, "step", step)
        # <alter> is left out for a natural, as notation programs write it.
        if alter:
            _sub(pitch, "alter", alter)
        _sub(pitch, "octave", octave)
    _sub(note, "duration", duration)
    if tie_stop:
        _sub(note, "tie", type="stop")
    if tie_start:
        _sub(note, "tie", type="start")
    _sub(note, "voice", voice)
    if type_name:
        _sub(note, "type", type_name)
    for _ in range(dots):
        _sub(note, "dot")
    # After the dots and before the notations: the schema's order.
    if harmonic:
        _sub(note, "notehead", "diamond")
    if string is not None:
        notations = _sub(note, "notations")
        if tie_stop:
            _sub(notations, "tied", type="stop")
        if tie_start:
            _sub(notations, "tied", type="start")
        technical = _sub(notations, "technical")
        _sub(technical, "string", string)
        _sub(technical, "fret", fret)
        if harmonic:
            _sub(_sub(technical, "harmonic"), harmonic)


def _append_forward(measure, duration, voice):
    """Advance one voice without a note or rest: how inferred silence is written
    (Rule 14), so Rule 8's sum over the voice still shows the gap."""
    forward = _sub(measure, "forward")
    _sub(forward, "duration", duration)
    _sub(forward, "footnote", INFERRED_REST_FOOTNOTE)
    _sub(forward, "voice", voice)


def _append_barline(measure, location, mark):
    """One `<barline>` (Rule 15) from a mark's `bar_style`, `repeat`,
    `ending_number` and `ending_type`. `times` is never written: twice is the default."""
    barline = _sub(measure, "barline", location=location)
    bar_style = mark.get("bar_style")
    if bar_style:
        _sub(barline, "bar-style", bar_style)
    ending_number = mark.get("ending_number")
    if ending_number is not None:
        _sub(barline, "ending", number=ending_number, type=mark["ending_type"])
    repeat = mark.get("repeat")
    if repeat:
        _sub(barline, "repeat", direction=repeat)


def _append_attributes(measure, ts, fifths, tuning, capo, opening):
    """`<attributes>` in the schema's order. Only the opening measure declares
    divisions, key, clef and tuning; a later one carries just a new `<time>`."""
    attributes = _sub(measure, "attributes")
    if opening:
        _sub(attributes, "divisions", DIVISIONS)
        key = _sub(attributes, "key")
        _sub(key, "fifths", fifths)
    if ts:
        time = _sub(attributes, "time")
        _sub(time, "beats", ts[0])
        _sub(time, "beat-type", ts[1])
    if opening:
        clef = _sub(attributes, "clef")
        _sub(clef, "sign", "TAB")
        # <line> is optional for TAB; the spec's tablature example writes 5.
        _sub(clef, "line", 5)
        details = _sub(attributes, "staff-details")
        # Schema order: staff-lines, staff-tuning*, capo.
        _sub(details, "staff-lines", len(tuning))
        for index, name in enumerate(tuning):
            step, alter, octave = parse_pitch_name(name)
            st = _sub(details, "staff-tuning", line=index + 1)
            _sub(st, "tuning-step", step)
            if alter:
                _sub(st, "tuning-alter", alter)
            _sub(st, "tuning-octave", octave)
        if capo:
            _sub(details, "capo", capo)
    return attributes


def _append_navigation(measure, record):
    """One navigation `<direction>` (Rule 16) from a record's `symbol` or `words`,
    and `sound` (None when the page draws no target)."""
    direction = _sub(measure, "direction", placement="above")
    dtype = _sub(direction, "direction-type")
    symbol = record.get("symbol")
    if symbol:
        _sub(dtype, symbol)
    else:
        _sub(dtype, "words", record.get("words") or "")
    sound = record.get("sound")
    if sound:
        _sub(direction, "sound", **{k: str(v) for k, v in sorted(sound.items())})


def _append_tempo(measure, tempo):
    direction = _sub(measure, "direction", placement="above")
    dtype = _sub(direction, "direction-type")
    metronome = _sub(dtype, "metronome")
    _sub(metronome, "beat-unit", "quarter")
    _sub(metronome, "per-minute", tempo)
    # <metronome> is engraved; <sound> is what a player reads.
    _sub(direction, "sound", tempo=tempo)


def _append_part_list(root, part_id, part_name):
    """`<part-list>` with one score-part; midi-instrument's id must match the
    score-instrument's."""
    part_list = _sub(root, "part-list")
    score_part = _sub(part_list, "score-part", id=part_id)
    _sub(score_part, "part-name", part_name)
    instrument_id = f"{part_id}-I1"
    instrument = _sub(score_part, "score-instrument", id=instrument_id)
    _sub(instrument, "instrument-name", part_name)
    midi = _sub(score_part, "midi-instrument", id=instrument_id)
    _sub(midi, "midi-channel", 1)
    _sub(midi, "midi-program", _MIDI_PROGRAM_NYLON_GUITAR)


def _split_measure(measure_in, in_effect):
    """One entry of `measures` as (beats, meter); bare beats keep `in_effect`."""
    if measure_in and isinstance(measure_in, tuple) and len(measure_in) == 2:
        beats_in, measure_ts = measure_in
    else:
        beats_in, measure_ts = measure_in, None
    return beats_in, tuple(measure_ts) if measure_ts else in_effect


def build(title, tempo, tuning, ts, measures, fifths=0, capo=None,
          part_name="Guitar", encoding_date=None, barlines=None,
          directions=None):
    """Emit one tab part as a MusicXML 4.0 document. `measures`: (beats, ts) or bare
    beats, voices of (duration_code, dots, notes); barlines/directions by bar number."""
    tuning = list(tuning) if tuning else []
    if not tuning:
        raise ValueError("a tab part needs a tuning: one entry per string, lowest first")
    part_id = "P1"

    root = ET.Element("score-partwise", {
        "version": "4.0",
        "xmlns:xsi": "http://www.w3.org/2001/XMLSchema-instance",
        "xsi:noNamespaceSchemaLocation": "http://www.musicxml.org/xsd/musicxml.xsd",
    })
    # The header is a sequence: work, identification, part-list.
    if title:
        work = _sub(root, "work")
        _sub(work, "work-title", title)
    identification = _sub(root, "identification")
    encoding = _sub(identification, "encoding")
    _sub(encoding, "software", "Fermata")
    _sub(encoding, "encoding-date", encoding_date or date.today().isoformat())
    _append_part_list(root, part_id, part_name)

    part = _sub(root, "part", id=part_id)
    in_effect = tuple(ts) if ts else None
    for index, measure_in in enumerate(measures):
        beats_in, measure_ts = _split_measure(measure_in, in_effect)
        measure_number = index + 1
        measure = _sub(part, "measure", number=measure_number)
        opening = index == 0
        if opening or measure_ts != in_effect:
            _append_attributes(measure, measure_ts, fifths, tuning, capo, opening)
            in_effect = measure_ts
        if opening and tempo:
            _append_tempo(measure, tempo)

        marks = (barlines or {}).get(measure_number, {})
        if "left" in marks:
            _append_barline(measure, "left", marks["left"])
        nav = (directions or {}).get(measure_number, {})
        for record in nav.get("before", ()):
            _append_navigation(measure, record)

        written = 0
        for voice_number, voice in enumerate(voices_of(beats_in), start=1):
            if voice_number > 1 and written:
                backup = _sub(measure, "backup")
                _sub(backup, "duration", written)
            written = 0
            for onset_index, (duration_code, dots, notes) in enumerate(voice):
                duration = beat_divisions(duration_code, dots)
                if duration < _MIN_DURATION:
                    # Unwritable and silent; onset_index still advances (Rule 17).
                    continue
                if not writes_a_note(duration_code, dots, notes):
                    # What else writes_a_note rejects: inferred silence (Rule 14).
                    _append_forward(measure, duration, voice_number)
                    written += duration
                    continue
                type_name = TYPE_NAMES.get(duration_code)
                dot_count = min(max(dots, 0), len(_DOT_FACTORS) - 1)
                # Notes `<pitch>` can't express are left out (Rule 11); a beat
                # that loses all of them stays as a rest so the voice adds up.
                writable = []
                for note in notes or ():
                    string, fret = note
                    string, fret = int(string), int(fret)
                    if not 1 <= string <= len(tuning):
                        continue
                    midi = open_string_midi(tuning, string, capo) + fret
                    if is_representable(midi, fifths):
                        writable.append((string, fret, midi, note))
                if not writable:
                    note_id = f"n{measure_number}-{voice_number}-{onset_index}-0"
                    _append_note(measure, duration, type_name, dot_count, voice_number,
                                 note_id)
                else:
                    for position, (string, fret, midi, note) in enumerate(writable):
                        note_id = (
                            f"n{measure_number}-{voice_number}-{onset_index}-{position}")
                        _append_note(
                            measure, duration, type_name, dot_count, voice_number,
                            note_id, string=string, fret=fret, midi=midi,
                            fifths=fifths, chord=position > 0,
                            harmonic=note_harmonic(note),
                            tie_start=note_tie_start(note),
                            tie_stop=note_tie_stop(note),
                        )
                written += duration

        for record in nav.get("after", ()):
            _append_navigation(measure, record)
        if "right" in marks:
            _append_barline(measure, "right", marks["right"])

    ET.indent(root, space="  ")
    body = ET.tostring(root, encoding="unicode")
    return f'<?xml version="1.0" encoding="UTF-8"?>\n{body}\n'
