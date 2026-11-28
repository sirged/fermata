"""The MusicXML emitter and the profile's conformance rules. Schema child order is also
asserted directly, since the XSD check usually skips."""

import os
import re
import xml.etree.ElementTree as ET

import pytest

from fermata import musicxml, tabextract

DEFAULT_TUNING = tabextract.DEFAULT_TUNING
DROP_D = tabextract.DROP_D_TUNING


def _one_bar(beats, ts=(4, 4), **kwargs):
    return musicxml.build("T", None, DEFAULT_TUNING, ts, [(beats, ts)], **kwargs)


def _root(xml: str):
    return ET.fromstring(xml)


def _notes(root):
    return root.findall("./part/measure/note")


# Rules 1-5: document form and required structure


def test_document_is_score_partwise_version_4():
    root = _root(_one_bar([[(4, 0, [(1, 0)])]]))
    assert root.tag == "score-partwise"
    assert root.get("version") == "4.0"


def test_no_doctype_is_emitted():
    """MusicXML 4.0 deprecates the DTDs, and secure parsers refuse an external DTD
    reference."""
    xml = _one_bar([[(4, 0, [(1, 0)])]])
    assert "<!DOCTYPE" not in xml
    assert xml.startswith('<?xml version="1.0" encoding="UTF-8"?>')


def test_part_list_declares_the_part_the_music_is_in():
    root = _root(_one_bar([[(4, 0, [(1, 0)])]]))
    declared = [sp.get("id") for sp in root.findall("./part-list/score-part")]
    assert declared == ["P1"]
    assert [p.get("id") for p in root.findall("./part")] == ["P1"]
    # midi-instrument must reference an existing score-instrument.
    instruments = {si.get("id") for si in root.findall("./part-list/score-part/score-instrument")}
    for midi in root.findall("./part-list/score-part/midi-instrument"):
        assert midi.get("id") in instruments


def test_attributes_children_are_in_schema_order():
    """<attributes> is an xs:sequence."""
    root = _root(_one_bar([[(4, 0, [(1, 0)])]]))
    attributes = root.find("./part/measure/attributes")
    order = [child.tag for child in attributes]
    assert order == ["divisions", "key", "time", "clef", "staff-details"]


def test_note_children_are_in_schema_order():
    """chord?, pitch, duration, ..., voice, type, dot*, ..., notations: voice before type."""
    root = _root(_one_bar([[(4, 1, [(1, 0), (2, 2)])]]))
    first, second = _notes(root)
    assert [c.tag for c in first] == [
        "pitch", "duration", "voice", "type", "dot", "notations"]
    assert [c.tag for c in second] == [
        "chord", "pitch", "duration", "voice", "type", "dot", "notations"]


def test_rest_is_a_note_with_rest_in_place_of_pitch():
    root = _root(_one_bar([[(4, 0, [])]]))
    (rest,) = _notes(root)
    assert [c.tag for c in rest] == ["rest", "duration", "voice", "type"]


def test_staff_details_declares_six_lines_and_one_tuning_per_string():
    root = _root(_one_bar([[(4, 0, [(1, 0)])]]))
    details = root.find("./part/measure/attributes/staff-details")
    assert details.findtext("staff-lines") == "6"
    tunings = details.findall("staff-tuning")
    assert len(tunings) == 6
    assert [t.tag for t in details] == ["staff-lines"] + ["staff-tuning"] * 6


def test_staff_tuning_line_1_is_the_lowest_string_not_the_highest():
    """MusicXML numbers staff lines from the bottom and strings from the top, so line 1
    is the low E. Backwards still validates and mirrors every note."""
    root = _root(_one_bar([[(4, 0, [(1, 0)])]]))
    details = root.find("./part/measure/attributes/staff-details")
    by_line = {
        t.get("line"): (t.findtext("tuning-step"), t.findtext("tuning-octave"))
        for t in details.findall("staff-tuning")
    }
    assert by_line["1"] == ("E", "2")  # bottom line, string 6, low E
    assert by_line["2"] == ("A", "2")
    assert by_line["3"] == ("D", "3")
    assert by_line["4"] == ("G", "3")
    assert by_line["5"] == ("B", "3")
    assert by_line["6"] == ("E", "4")  # top line, string 1, high E


def test_drop_d_tuning_lowers_only_the_bottom_line():
    root = _root(musicxml.build("T", None, DROP_D, (4, 4), [([[(4, 0, [(6, 0)])]], (4, 4))]))
    details = root.find("./part/measure/attributes/staff-details")
    tunings = details.findall("staff-tuning")
    assert (tunings[0].findtext("tuning-step"), tunings[0].findtext("tuning-octave")) == ("D", "2")
    assert (tunings[5].findtext("tuning-step"), tunings[5].findtext("tuning-octave")) == ("E", "4")
    (note,) = _notes(root)
    assert note.find("pitch/step").text == "D"
    assert note.find("pitch/octave").text == "2"


def test_tab_clef_is_declared():
    root = _root(_one_bar([[(4, 0, [(1, 0)])]]))
    clef = root.find("./part/measure/attributes/clef")
    assert clef.findtext("sign") == "TAB"


def test_every_note_carries_a_string_and_a_fret():
    beats = [[(8, 0, [(1, 0), (3, 5)]), (8, 0, []), (4, 0, [(6, 12)])]]
    root = _root(_one_bar(beats))
    pitched = [n for n in _notes(root) if n.find("rest") is None]
    assert len(pitched) == 3
    for note in pitched:
        technical = note.find("notations/technical")
        assert technical.findtext("string") is not None
        assert technical.findtext("fret") is not None
    # A rest carries neither.
    rests = [n for n in _notes(root) if n.find("rest") is not None]
    assert rests and all(n.find("notations") is None for n in rests)


def test_capo_follows_the_tunings_and_raises_the_sounding_pitch():
    """staff-details puts capo after the staff-tunings, which stay the open values."""
    root = _root(_one_bar([[(4, 0, [(1, 0)])]], capo=2))
    details = root.find("./part/measure/attributes/staff-details")
    assert [c.tag for c in details][-1] == "capo"
    assert details.findtext("capo") == "2"
    assert details.findall("staff-tuning")[5].findtext("tuning-step") == "E"
    (note,) = _notes(root)
    # Open first string, capo 2: F#4.
    assert note.findtext("pitch/step") == "F"
    assert note.findtext("pitch/alter") == "1"
    assert note.findtext("pitch/octave") == "4"


# Rule 2: divisions


def test_divisions_makes_every_duration_an_integer():
    """No duration needs a fraction, so a consumer checks Rule 8 in integers."""
    for code in musicxml.TYPE_NAMES:
        for dots in (0, 1, 2):
            value = musicxml.beat_divisions(code, dots)
            assert value == int(value)
            assert value > 0


def test_the_tightest_duration_is_the_double_dotted_thirty_second():
    # 1/8 quarter * 7/4 = 7/32 quarter = 105 at 480; it sets the minimum DIVISIONS.
    assert musicxml.beat_divisions(32, 2) == 105
    assert musicxml.beat_divisions(4, 0) == musicxml.DIVISIONS


def test_divisions_is_declared_once_and_time_again_only_on_a_change():
    measures = [
        ([[(4, 0, [(1, 0)])] * 4], (4, 4)),
        ([[(4, 0, [(1, 0)])] * 4], (4, 4)),
        ([[(4, 0, [(1, 0)])] * 3], (3, 4)),
    ]
    root = _root(musicxml.build("T", None, DEFAULT_TUNING, (4, 4), measures))
    bars = root.findall("./part/measure")
    assert len(bars) == 3
    assert len(root.findall("./part/measure/attributes/divisions")) == 1
    assert bars[1].find("attributes") is None
    changed = bars[2].find("attributes")
    assert [c.tag for c in changed] == ["time"]
    assert changed.findtext("time/beats") == "3"


# Rules 6-8: voices, backup, and the sum invariant


def _voice_sums(measure):
    """Duration written per voice as a consumer reads it; chord members don't advance."""
    sums = {}
    for child in measure:
        if child.tag == "backup":
            continue
        if child.tag != "note":
            continue
        if child.find("chord") is not None:
            continue
        voice = child.findtext("voice")
        sums[voice] = sums.get(voice, 0) + int(child.findtext("duration"))
    return sums


def test_voices_are_numbered_from_one_in_order():
    beats = [
        [(4, 0, [(1, 0)]), (4, 0, [(1, 2)]), (4, 0, [(1, 3)])],
        [(2, 1, [(5, 0)])],
    ]
    root = _root(_one_bar(beats, ts=(3, 4)))
    voices = [n.findtext("voice") for n in _notes(root)]
    assert set(voices) == {"1", "2"}
    assert voices == ["1", "1", "1", "2"]


def test_backup_returns_to_the_start_of_the_measure():
    beats = [
        [(4, 0, [(1, 0)]), (4, 0, [(1, 2)]), (4, 0, [(1, 3)])],
        [(2, 1, [(5, 0)])],
    ]
    root = _root(_one_bar(beats, ts=(3, 4)))
    measure = root.find("./part/measure")
    (backup,) = measure.findall("backup")
    assert int(backup.findtext("duration")) == 3 * musicxml.DIVISIONS


def test_a_monophonic_measure_needs_no_backup():
    root = _root(_one_bar([[(4, 0, [(1, 0)])] * 4]))
    assert root.findall("./part/measure/backup") == []


def test_both_voices_sum_to_the_measure_duration():
    beats = [
        [(4, 0, [(1, 0)]), (4, 0, [(1, 2)]), (4, 0, [(1, 3)])],
        [(2, 1, [(5, 0)])],
    ]
    root = _root(_one_bar(beats, ts=(3, 4)))
    expected = 3 * musicxml.DIVISIONS
    assert _voice_sums(root.find("./part/measure")) == {"1": expected, "2": expected}


def test_a_chord_does_not_advance_the_voice():
    """Only a chord's first note advances the position."""
    beats = [[(4, 0, [(6, 0), (5, 2), (4, 2), (3, 1)])] + [(4, 0, [(1, 0)])] * 3]
    root = _root(_one_bar(beats))
    measure = root.find("./part/measure")
    assert len(_notes(root)) == 7
    assert _voice_sums(measure) == {"1": 4 * musicxml.DIVISIONS}


def test_an_overfull_bar_is_emitted_as_read_not_padded_or_trimmed():
    """A bar that doesn't add up is emitted as read, so other tools can find it."""
    over = [[(4, 0, [(1, 0)])] * 5]  # five quarters in 4/4
    root = _root(_one_bar(over))
    assert _voice_sums(root.find("./part/measure")) == {"1": 5 * musicxml.DIVISIONS}
    short = [[(4, 0, [(1, 0)])] * 2]
    root = _root(_one_bar(short))
    assert _voice_sums(root.find("./part/measure")) == {"1": 2 * musicxml.DIVISIONS}


def test_each_voice_sums_as_read_in_the_emitted_file_for_every_shape():
    """Each voice sums correctly for every shape that can change Rule 8's answer."""
    D = musicxml.DIVISIONS
    cases = [
        ([[(4, 0, [(1, 0)])]], [D]),
        ([[(4, 1, [(1, 0)])]], [D + D // 2]),
        ([[(4, 2, [(1, 0)])]], [D + D // 2 + D // 4]),
        # A chord is one beat (Rule 7).
        ([[(4, 0, [(6, 0), (5, 2), (4, 2), (3, 1)])]], [D]),
        # A printed rest counts; an inferred one doesn't (Rule 14).
        ([[(4, 0, [])]], [D]),
        ([[(4, 0, musicxml.inferred_rest())]], [0]),
        ([[(4, 0, [(1, 0)]), (4, 0, musicxml.inferred_rest())]], [D]),
        # A note with no writable pitch keeps its beat as a rest (Rule 11).
        ([[(4, 0, [(1, 78)])]], [D]),
        ([[(2, 0, [(1, 0)])], [(4, 0, [(5, 0)]), (4, 0, [(5, 2)])]], [2 * D, 2 * D]),
        # Three voices (#133).
        ([[(4, 0, [(1, 0)])] * 2, [(4, 0, [(5, 0)]), (4, 0, [(5, 2)])],
          [(2, 0, [(6, 0)])]], [2 * D, 2 * D, 2 * D]),
        # A flat list of beats is one voice.
        ([(4, 0, [(1, 0)]), (8, 0, [(1, 2)])], [D + D // 2]),
    ]
    for beats, expected in cases:
        measure = _root(_one_bar(beats, ts=(4, 4))).find("./part/measure")
        sums = _voice_sums(measure)
        assert sorted(sums.values()) == sorted(v for v in expected if v), beats


# Rule 14: inferred silence


def _padded_bar(ts=(3, 4)):
    """A 3/4 bar whose second voice sounds one quarter, padded with a half of inferred
    silence."""
    return [
        [(4, 0, [(1, 0)]), (4, 0, [(1, 2)]), (4, 0, [(1, 3)])],
        [(4, 0, [(5, 0)]), (2, 0, musicxml.inferred_rest())],
    ]


def test_inferred_silence_is_a_forward_and_not_a_rest():
    """Rule 14: a rest claims one was engraved; inferred silence as a rest would hide
    the missing notes from Rule 8."""
    measure = _root(_one_bar(_padded_bar(), ts=(3, 4))).find("./part/measure")
    rests = [n for n in measure.findall("note") if n.find("rest") is not None]
    assert rests == [], "inferred silence must not be written as a rest"
    (forward,) = measure.findall("forward")
    assert int(forward.findtext("duration")) == 2 * musicxml.DIVISIONS
    assert forward.findtext("voice") == "2", "and it says which voice it belongs to"
    assert forward.findtext("footnote") == musicxml.INFERRED_REST_FOOTNOTE


def test_forward_children_are_in_schema_order():
    """forward's sequence is duration, footnote?, level?, voice?, staff?."""
    measure = _root(_one_bar(_padded_bar(), ts=(3, 4))).find("./part/measure")
    (forward,) = measure.findall("forward")
    assert [c.tag for c in forward] == ["duration", "footnote", "voice"]


def test_a_padded_measure_fails_rule_8_for_a_consumer_that_never_heard_of_us():
    """A consumer summing notes and rests sees the padded voice short by the padding."""
    measure = _root(_one_bar(_padded_bar(), ts=(3, 4))).find("./part/measure")
    expected = 3 * musicxml.DIVISIONS
    sums = _voice_sums(measure)
    assert sums["1"] == expected, "the voice that was fully read still adds up"
    assert sums["2"] == musicxml.DIVISIONS, "the padded one falls short by the padding"


def test_a_forward_still_advances_the_position_for_the_following_voice():
    """A <forward> holds a real position, so <backup> returns to the measure start."""
    beats = [
        [(4, 0, [(1, 0)]), (2, 0, musicxml.inferred_rest())],
        [(4, 0, [(5, 0)]), (4, 0, [(5, 2)]), (4, 0, [(5, 3)])],
    ]
    measure = _root(_one_bar(beats, ts=(3, 4))).find("./part/measure")
    (backup,) = measure.findall("backup")
    assert int(backup.findtext("duration")) == 3 * musicxml.DIVISIONS
    # Leading silence too.
    leading = [
        [(2, 0, musicxml.inferred_rest()), (4, 0, [(1, 0)])],
        [(4, 0, [(5, 0)]), (4, 0, [(5, 2)]), (4, 0, [(5, 3)])],
    ]
    measure = _root(_one_bar(leading, ts=(3, 4))).find("./part/measure")
    children = [c.tag for c in measure if c.tag in ("forward", "note", "backup")]
    assert children[:2] == ["forward", "note"], children
    (backup,) = measure.findall("backup")
    assert int(backup.findtext("duration")) == 3 * musicxml.DIVISIONS


def test_an_inferred_rest_is_still_an_ordinary_rest_to_everything_else():
    """The marker sits in the beat's notes slot, so it must stay falsy and empty for
    readers that only ask whether a beat has notes."""
    marked = musicxml.inferred_rest()
    assert not marked
    assert len(marked) == 0
    assert marked == []
    assert musicxml.is_inferred_rest(marked)
    assert not musicxml.is_inferred_rest([])
    assert not musicxml.is_inferred_rest(None)
    assert not musicxml.is_inferred_rest([(1, 0)])
    # A fresh list each time.
    other = musicxml.inferred_rest()
    marked.append((1, 0))
    assert other == []


# Rules 9-13: fret, string and pitch


def test_open_strings_sound_their_tuning():
    for string, expected in enumerate(reversed(DEFAULT_TUNING), start=1):
        midi = musicxml.open_string_midi(DEFAULT_TUNING, string)
        assert midi == musicxml.tuning_midi(expected)
    assert musicxml.open_string_midi(DEFAULT_TUNING, 6) == 40  # low E2
    assert musicxml.open_string_midi(DEFAULT_TUNING, 1) == 64  # high E4


def test_a_fret_raises_the_open_string_by_that_many_semitones():
    root = _root(_one_bar([[(4, 0, [(3, 2)])]]))
    (note,) = _notes(root)
    # Third string G3, second fret A3.
    assert note.findtext("pitch/step") == "A"
    assert note.findtext("pitch/octave") == "3"
    assert note.find("pitch/alter") is None


@pytest.mark.parametrize("string,fret,midi", [
    (1, 0, 64), (1, 12, 76), (2, 0, 59), (3, 0, 55),
    (4, 0, 50), (5, 0, 45), (6, 0, 40), (6, 3, 43),
])
def test_emitted_pitch_matches_the_computed_midi_number(string, fret, midi):
    root = _root(_one_bar([[(4, 0, [(string, fret)])]]))
    (note,) = _notes(root)
    step = note.findtext("pitch/step")
    alter = int(note.findtext("pitch/alter") or 0)
    octave = int(note.findtext("pitch/octave"))
    assert musicxml.pitch_midi(step, alter, octave) == midi


def test_spelling_round_trips_for_every_pitch_and_every_key():
    """Every spelling resolves back to its MIDI number."""
    for fifths in range(-7, 8):
        for midi in range(0, 128):
            step, alter, octave = musicxml.spell_pitch(midi, fifths)
            assert musicxml.pitch_midi(step, alter, octave) == midi
            # Never a double sharp or flat.
            assert -1 <= alter <= 1


@pytest.mark.parametrize("fifths,scale", [
    (0, ["C", "D", "E", "F", "G", "A", "B"]),
    (1, ["G", "A", "B", "C", "D", "E", "F#"]),
    (2, ["D", "E", "F#", "G", "A", "B", "C#"]),
    (4, ["E", "F#", "G#", "A", "B", "C#", "D#"]),
    (7, ["C#", "D#", "E#", "F#", "G#", "A#", "B#"]),
    (-1, ["F", "G", "A", "Bb", "C", "D", "E"]),
    (-3, ["Eb", "F", "G", "Ab", "Bb", "C", "D"]),
    (-4, ["Ab", "Bb", "C", "Db", "Eb", "F", "G"]),
    (-6, ["Gb", "Ab", "Bb", "Cb", "Db", "Eb", "F"]),
])
def test_every_note_of_a_key_is_spelled_the_way_the_key_spells_it(fifths, scale):
    """A note in the key has exactly one correct spelling, in every key."""
    spelled = set()
    for midi in range(60, 84):
        step, alter, _octave = musicxml.spell_pitch(midi, fifths)
        spelled.add(step + ("#" * alter if alter > 0 else "b" * -alter))
    for name in scale:
        assert name in spelled, f"{name} missing from {sorted(spelled)} at fifths={fifths}"


def test_a_tied_spelling_prefers_the_plain_letter_then_the_flat():
    # C major: A flat over G sharp (both need an accidental; flat wins).
    assert musicxml.spell_pitch(68, 0)[:2] == ("A", -1)
    # A flat major: E natural over F flat (the plain letter wins first).
    assert musicxml.spell_pitch(64, -4)[:2] == ("E", 0)


def test_the_key_signature_is_written_once_as_fifths():
    root = _root(_one_bar([[(4, 0, [(1, 0)])]], fifths=-3))
    assert root.findtext("./part/measure/attributes/key/fifths") == "-3"
    assert len(root.findall("./part/measure/attributes/key")) == 1


def test_the_key_changes_spelling_but_never_the_sounding_pitch():
    """A misread key moves only the spelling."""
    beats = [[(4, 0, [(2, 2)])]]  # second string, second fret: MIDI 61
    sharp = _root(_one_bar(beats, fifths=2))
    flat = _root(_one_bar(beats, fifths=-4))
    (a,) = _notes(sharp)
    (b,) = _notes(flat)
    assert (a.findtext("pitch/step"), a.findtext("pitch/alter")) == ("C", "1")
    assert (b.findtext("pitch/step"), b.findtext("pitch/alter")) == ("D", "-1")
    for note in (a, b):
        step = note.findtext("pitch/step")
        alter = int(note.findtext("pitch/alter"))
        assert musicxml.pitch_midi(step, alter, int(note.findtext("pitch/octave"))) == 61
        assert note.findtext("notations/technical/string") == "2"
        assert note.findtext("notations/technical/fret") == "2"


# Odds and ends the emitter must not get wrong


def test_a_hostile_title_is_escaped_not_injected():
    title = 'A & B <script>"x"</script>'
    xml = musicxml.build(title, None, DEFAULT_TUNING, (4, 4), [([[(4, 0, [(1, 0)])]], (4, 4))])
    root = _root(xml)  # would raise if the title broke the document
    assert root.findtext("./work/work-title") == title
    assert "<script>" not in xml


def test_tempo_is_emitted_both_for_engraving_and_for_playback():
    root = _root(musicxml.build("T", 96, DEFAULT_TUNING, (4, 4), [([[(4, 0, [(1, 0)])]], (4, 4))]))
    direction = root.find("./part/measure/direction")
    assert direction.findtext("direction-type/metronome/per-minute") == "96"
    assert direction.find("sound").get("tempo") == "96"


def test_no_tempo_means_no_direction_at_all():
    root = _root(_one_bar([[(4, 0, [(1, 0)])]]))
    assert root.findall("./part/measure/direction") == []


def test_a_tuning_is_required():
    with pytest.raises(ValueError):
        musicxml.build("T", None, [], (4, 4), [([[(4, 0, [(1, 0)])]], (4, 4))])


def test_a_bare_beats_list_is_accepted_as_the_one_voice_case():
    """A measure given as one flat list of beats is one voice."""
    xml = musicxml.build("T", None, DEFAULT_TUNING, (4, 4), [[(4, 0, [(1, 0)])]])
    root = _root(xml)
    assert [n.findtext("voice") for n in _notes(root)] == ["1"]


def test_measures_are_numbered_from_one_consecutively():
    measures = [([[(4, 0, [(1, 0)])]], (4, 4))] * 4
    root = _root(musicxml.build("T", None, DEFAULT_TUNING, (4, 4), measures))
    assert [m.get("number") for m in root.findall("./part/measure")] == ["1", "2", "3", "4"]


# Navigation marks (Rule 16)


def _nav_build(directions):
    measures = [([[(4, 0, [(1, 0)])]], (4, 4))] * 2
    return _root(musicxml.build("T", None, DEFAULT_TUNING, (4, 4), measures,
                                directions=directions))


def test_a_sign_is_written_before_the_notes_and_an_instruction_after_them():
    """Rule 16: a sign opens the bar (before the notes) and an instruction fires at
    its end (after them); position in the measure is the only distinction."""
    root = _nav_build({
        2: {"before": [{"symbol": "segno", "sound": {"segno": "segno"}}],
            "after": [{"words": "D.C. al Fine", "sound": {"dacapo": "yes"}}]},
    })
    measure = root.findall("./part/measure")[1]
    tags = [el.tag for el in measure]
    assert tags.index("direction") < tags.index("note")
    assert len(tags) - 1 - tags[::-1].index("direction") > tags.index("note")


def test_a_sign_is_written_as_the_element_musicxml_has_for_it():
    root = _nav_build({1: {"before": [
        {"symbol": "segno", "sound": {"segno": "segno"}},
        {"symbol": "coda", "sound": {"coda": "coda2"}},
    ]}})
    directions = root.findall("./part/measure/direction")
    assert directions[0].find("direction-type/segno") is not None
    assert directions[0].find("sound").get("segno") == "segno"
    assert directions[1].find("direction-type/coda") is not None
    assert directions[1].find("sound").get("coda") == "coda2"
    assert root.findall("./part/measure/direction/direction-type/words") == []


def test_an_instruction_with_no_target_is_written_as_words_with_no_sound():
    """An instruction whose target isn't in the file is written as words with no
    `<sound>`."""
    root = _nav_build({1: {"after": [{"words": "D.S. al Coda", "sound": None}]}})
    direction = root.find("./part/measure/direction")
    assert direction.findtext("direction-type/words") == "D.S. al Coda"
    assert direction.find("sound") is None


def test_directions_are_placed_above_and_carry_no_duration():
    """A direction adds no `<duration>`, so it can't move a Rule 8 figure."""
    plain = musicxml.build("T", None, DEFAULT_TUNING, (4, 4),
                           [([[(4, 0, [(1, 0)])]], (4, 4))] * 2)
    marked = musicxml.build("T", None, DEFAULT_TUNING, (4, 4),
                            [([[(4, 0, [(1, 0)])]], (4, 4))] * 2,
                            directions={1: {"after": [
                                {"words": "Fine", "sound": {"fine": "yes"}}]}})
    root = _root(marked)
    assert root.find("./part/measure/direction").get("placement") == "above"
    strip = re.sub(r"\s*<direction .*?</direction>", "", marked, flags=re.S)
    assert strip == plain, "a direction changed something other than itself"


# Rule 17: note identifiers

# xs:NCName: (Letter | '_') (NCNameChar)*, so every id is prefixed with "n".
_NCNAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]*$")


def _ids(root):
    return [n.get("id") for n in root.findall("./part/measure/note")]


def test_every_note_carries_an_id_including_rests():
    """Rule 17: every `<note>` gets an id, rests included (see the profile doc)."""
    beats = [[(4, 0, [(1, 0)]), (4, 0, []), (4, 0, [(1, 78)])]]  # note, rest, unwritable (Rule 11)
    root = _root(_one_bar(beats))
    ids = _ids(root)
    assert len(ids) == 3
    assert all(ids), "every <note>, sounding or not, carries an id"


def test_ids_are_valid_ncnames():
    """`id` is an xs:NCName, which can't start with a digit: hence the `n` prefix."""
    root = _root(_one_bar([[(4, 0, [(1, 0), (2, 2)]), (4, 0, [])]]))
    for note_id in _ids(root):
        assert _NCNAME_RE.match(note_id), note_id


def test_ids_are_unique_within_a_chord_and_across_beats():
    beats = [[(4, 0, [(6, 0), (5, 2), (4, 2), (3, 1)])] + [(4, 0, [(1, 0)])] * 3]
    root = _root(_one_bar(beats))
    ids = _ids(root)
    assert len(ids) == len(set(ids)) == 7, ids


def test_ids_are_unique_across_voices_and_measures():
    beats = [
        [(4, 0, [(1, 0)]), (4, 0, [(1, 2)]), (4, 0, [(1, 3)])],
        [(2, 1, [(5, 0)])],
    ]
    measures = [(beats, (3, 4))] * 3
    root = _root(musicxml.build("T", None, DEFAULT_TUNING, (3, 4), measures))
    ids = [n.get("id") for n in root.findall("./part/measure/note")]
    assert len(ids) == len(set(ids)) == 12, ids


def test_chord_members_get_distinct_ids_by_position():
    """The id's `chord` component is the position among a beat's written notes, from 0."""
    root = _root(_one_bar([[(4, 0, [(6, 0), (5, 2), (4, 2)])]]))
    notes = root.findall("./part/measure/note")
    assert [n.get("id") for n in notes] == ["n1-1-0-0", "n1-1-0-1", "n1-1-0-2"]


def test_a_dropped_beat_still_advances_the_onset_index():
    """A beat dropped by Rule 2's `_MIN_DURATION` guard still counts in the onset index,
    so later ids don't depend on it."""
    # Code 0 isn't in TYPE_NAMES and resolves to 0 divisions.
    beats = [[(4, 0, [(1, 0)]), (0, 0, [(1, 1)]), (4, 0, [(1, 2)])]]
    root = _root(_one_bar(beats))
    ids = [n.get("id") for n in root.findall("./part/measure/note")]
    assert ids == ["n1-1-0-0", "n1-1-2-0"]


def test_a_forward_still_advances_the_onset_index_for_the_notes_after_it():
    """A `<forward>`'s onset still counts, so the next note's id names its true position."""
    beats = [[(4, 0, [(1, 0)]), (2, 0, musicxml.inferred_rest()),
              (4, 0, [(1, 2)])]]
    root = _root(_one_bar(beats, ts=(3, 4)))
    ids = [n.get("id") for n in root.findall("./part/measure/note")]
    assert ids == ["n1-1-0-0", "n1-1-2-0"]


def test_ids_are_deterministic_across_re_emission():
    """Ids derive from position only: re-emitting gives identical ids."""
    beats = [
        [(4, 0, [(1, 0)]), (4, 0, [(1, 2), (2, 2)]), (4, 0, [])],
        [(2, 1, [(5, 0)])],
    ]
    first = _one_bar(beats, ts=(3, 4))
    second = _one_bar(beats, ts=(3, 4))
    assert first == second


def test_ids_are_stable_under_an_unrelated_measure_change():
    """An id names a position, so changing another measure doesn't perturb it."""
    measure_a = [[(4, 0, [(1, 0)]), (4, 0, [(1, 2)])]]
    other_measures = [
        [[(4, 0, [(1, 0)])] * 4],
        [[(4, 0, [(1, 0)])] * 4, [(4, 0, [(1, 0)])] * 4],
    ]
    for other in other_measures:
        root = _root(musicxml.build(
            "T", None, DEFAULT_TUNING, (4, 4),
            [(measure_a, (4, 4)), (other, (4, 4))]))
        first_measure_ids = [n.get("id") for n in
                             root.find("./part/measure[@number='1']").findall("note")]
        assert first_measure_ids == ["n1-1-0-0", "n1-1-1-0"]


# Rules 18 and 19: ties and harmonics


def test_a_tie_is_written_in_both_of_the_specifications_spellings():
    """Rule 18: both `<tie>` (sound, under `<note>`) and `<tied>` (mark, under
    `<notations>`) at both ends, in schema order. alphaTab reads only `<tied>`."""
    held = musicxml.MarkedNote(1, 5, tie_start=True)
    landing = musicxml.MarkedNote(1, 5, tie_stop=True)
    root = _root(musicxml.build("T", None, DEFAULT_TUNING, (4, 4),
                                [([[(2, 0, [(2, 3)]), (2, 0, [held])]], (4, 4)),
                                 ([[(2, 0, [landing]), (2, 0, [(2, 3)])]], (4, 4))]))
    measures = root.findall("./part/measure")
    start = measures[0].findall("./note")[-1]
    stop = measures[1].findall("./note")[0]
    assert [c.tag for c in start] == [
        "pitch", "duration", "tie", "voice", "type", "notations"]
    assert start.find("tie").get("type") == "start"
    assert [c.tag for c in start.find("notations")] == ["tied", "technical"]
    assert start.find("notations/tied").get("type") == "start"
    assert stop.find("tie").get("type") == "stop"
    assert stop.find("notations/tied").get("type") == "stop"
    assert len(root.findall(".//tie")) == 2 and len(root.findall(".//tied")) == 2


def test_a_note_in_the_middle_of_a_tie_chain_stops_before_it_starts():
    """Rule 18: a note held on carries both ends, stop before start."""
    middle = musicxml.MarkedNote(1, 5, tie_start=True, tie_stop=True)
    root = _root(_one_bar([[(4, 0, [middle])]]))
    note = _notes(root)[0]
    assert [c.get("type") for c in note.findall("tie")] == ["stop", "start"]
    assert [c.get("type") for c in note.findall("notations/tied")] == ["stop", "start"]


def test_a_harmonic_is_named_drawn_as_a_diamond_and_pitched_where_touched():
    """Rule 19: a harmonic names its kind, is drawn with a diamond head after the
    dots, and is pitched at the printed fret (no stopped fret for an artificial)."""
    for kind, fret, pitch in ((musicxml.HARMONIC_NATURAL, 7, ("F", "1", "4")),
                              (musicxml.HARMONIC_ARTIFICIAL, 19, ("F", "1", "5"))):
        note = musicxml.MarkedNote(2, fret, harmonic=kind)
        root = _root(_one_bar([[(2, 1, [note]), (4, 0, [(1, 0)])]]))
        written, plain = _notes(root)
        assert [c.tag for c in written.find("notations/technical/harmonic")] == [kind]
        assert written.findtext("notations/technical/fret") == str(fret)
        assert written.findtext("notehead") == "diamond"
        tags = [c.tag for c in written]
        assert tags.index("dot") < tags.index("notehead") < tags.index("notations")
        assert (written.findtext("pitch/step"), written.findtext("pitch/alter"),
                written.findtext("pitch/octave")) == pitch
        assert plain.find("notehead") is None, "an ordinary note is untouched"
    with pytest.raises(ValueError):
        musicxml.MarkedNote(2, 7, harmonic="pinch")


def test_a_marked_note_is_still_a_plain_string_fret_pair():
    """MarkedNote is a (string, fret) tuple to readers that want just that, and a
    plain tuple answers the mark questions too."""
    marked = musicxml.MarkedNote(3, 7, harmonic=musicxml.HARMONIC_NATURAL,
                                 tie_start=True)
    assert marked == (3, 7)
    string, fret = marked
    assert (string, fret) == (3, 7)
    assert musicxml.note_harmonic(marked) == musicxml.HARMONIC_NATURAL
    assert musicxml.note_tie_start(marked) and not musicxml.note_tie_stop(marked)
    assert musicxml.note_harmonic((3, 7)) is None
    assert not musicxml.note_tie_start((3, 7))
    assert not musicxml.note_tie_stop((3, 7))
    # mark_note takes either; `...` leaves a field alone.
    grown = musicxml.mark_note((3, 7), tie_stop=True)
    assert grown == (3, 7) and musicxml.note_tie_stop(grown)
    kept = musicxml.mark_note(marked, tie_stop=True)
    assert musicxml.note_harmonic(kept) == musicxml.HARMONIC_NATURAL
    assert musicxml.note_tie_start(kept) and musicxml.note_tie_stop(kept)
    cleared = musicxml.mark_note(marked, tie_start=False)
    assert not musicxml.note_tie_start(cleared)
    assert musicxml.note_harmonic(cleared) == musicxml.HARMONIC_NATURAL


def test_marks_do_not_change_what_a_note_is_worth():
    """Ties and harmonics carry no duration: beats and durations are unchanged."""
    plain = [[(2, 0, [(1, 5)]), (2, 0, [(2, 3)])]]
    marked = [[(2, 0, [musicxml.MarkedNote(
        1, 5, harmonic=musicxml.HARMONIC_NATURAL)]), (2, 0, [(2, 3)])]]
    assert (musicxml.written_beats([(plain, (4, 4))])
            == musicxml.written_beats([(marked, (4, 4))]) == 2)
    without = _root(_one_bar(plain))
    with_marks = _root(_one_bar(marked))
    assert len(_notes(without)) == len(_notes(with_marks))
    assert ([n.findtext("duration") for n in _notes(without)]
            == [n.findtext("duration") for n in _notes(with_marks)])


# Validation against the real schema


def _emitted_samples():
    return {
        "monophonic": musicxml.build(
            "Monophonic", 80, DEFAULT_TUNING, (4, 4),
            [([[(4, 0, [(1, 0)]), (4, 0, [(2, 2)]), (4, 0, [(3, 2)]), (4, 0, [(1, 3)])]], (4, 4))],
            fifths=0),
        "two-voice": musicxml.build(
            "Two Voice", None, DEFAULT_TUNING, (3, 4),
            [([[(4, 0, [(1, 0)]), (4, 0, [(2, 1)]), (4, 0, [(1, 3)])],
               [(2, 1, [(5, 0)])]], (3, 4))],
            fifths=1),
        "everything": musicxml.build(
            "Everything", 120, DROP_D, (4, 4), [
                ([[(4, 0, [(6, 0), (5, 2), (4, 2)]), (8, 0, []), (8, 1, [(1, 5)]),
                   (16, 0, [(2, 3)]), (32, 2, [(2, 5)])]], (4, 4)),
                ([[(4, 0, [(1, 12)])], [(4, 0, [(6, 3)])]], (1, 4)),
                ([[(2, 0, [(3, 0)])]], (2, 4)),
            ], fifths=-2, capo=3),
        # Rule 14: `<forward>` with a footnote, leading and trailing.
        "inferred-silence": musicxml.build(
            "Inferred Silence", None, DEFAULT_TUNING, (3, 4), [
                ([[(4, 0, [(1, 0)]), (4, 0, [(1, 2)]), (4, 0, [(1, 3)])],
                  [(4, 0, [(5, 0)]), (2, 0, musicxml.inferred_rest())]], (3, 4)),
                ([[(2, 0, musicxml.inferred_rest()), (4, 0, [(1, 5)])],
                  [(4, 0, [(6, 0)]), (4, 0, [(6, 2)]), (4, 0, [(6, 3)])]], (3, 4)),
            ]),
        # Rule 15: `<barline>` with bar-style, repeat and both ending pairs, in
        # schema order (`ending` before `repeat` on one right barline).
        "barlines": musicxml.build(
            "Repeat Structure", None, DEFAULT_TUNING, (4, 4), [
                [[(4, 0, [(1, 0)]), (4, 0, [(1, 2)]), (4, 0, [(1, 3)]), (4, 0, [(1, 5)])]],
                [[(4, 0, [(2, 0)]), (4, 0, [(2, 2)]), (4, 0, [(2, 3)]), (4, 0, [(2, 5)])]],
                [[(4, 0, [(3, 0)]), (4, 0, [(3, 2)]), (4, 0, [(3, 3)]), (4, 0, [(3, 5)])]],
            ], barlines={
                1: {"left": {"bar_style": "heavy-light", "repeat": "forward"}},
                2: {
                    "left": {"ending_number": "1", "ending_type": "start"},
                    "right": {"bar_style": "light-heavy", "ending_number": "1",
                              "ending_type": "stop", "repeat": "backward"},
                },
                3: {
                    "left": {"ending_number": "2", "ending_type": "start"},
                    "right": {"bar_style": "light-heavy", "ending_number": "2",
                              "ending_type": "discontinue"},
                },
            }),
        # Rule 16: every `<direction>` shape: segno, coda, words with and without
        # `<sound>`, and all four jump attributes.
        "navigation": musicxml.build(
            "Navigation", None, DEFAULT_TUNING, (4, 4), [
                [[(4, 0, [(1, 0)]), (4, 0, [(1, 2)]), (4, 0, [(1, 3)]), (4, 0, [(1, 5)])]],
                [[(4, 0, [(2, 0)]), (4, 0, [(2, 2)]), (4, 0, [(2, 3)]), (4, 0, [(2, 5)])]],
                [[(4, 0, [(3, 0)]), (4, 0, [(3, 2)]), (4, 0, [(3, 3)]), (4, 0, [(3, 5)])]],
            ], directions={
                1: {"before": [{"symbol": "segno", "sound": {"segno": "segno"}}],
                    "after": [{"words": "To Coda", "sound": {"tocoda": "coda"}}]},
                2: {"before": [{"symbol": "coda", "sound": {"coda": "coda"}}],
                    "after": [{"words": "Fine", "sound": {"fine": "yes"}},
                              {"words": "D.S. al Coda",
                               "sound": {"dalsegno": "segno"}}]},
                3: {"after": [{"words": "D.C. al Fine", "sound": {"dacapo": "yes"}},
                              {"words": "D.S. al Fine", "sound": None}]},
            }),
        # Rules 18 and 19: `<tie>` (between duration and voice), `<tied>` (before
        # technical) and `<harmonic>` (after string/fret), all strict sequences.
        "ties-and-harmonics": musicxml.build(
            "Ties and Harmonics", None, DEFAULT_TUNING, (4, 4), [
                ([[(4, 0, [(1, 0)]),
                   (4, 0, [musicxml.MarkedNote(1, 12, tie_start=True)]),
                   (2, 0, [musicxml.MarkedNote(1, 12, tie_start=True, tie_stop=True)])]],
                 (4, 4)),
                ([[(4, 0, [musicxml.MarkedNote(
                        1, 12, tie_stop=True,
                        harmonic=musicxml.HARMONIC_NATURAL)]),
                   (4, 1, [musicxml.MarkedNote(
                        2, 7, harmonic=musicxml.HARMONIC_NATURAL)]),
                   (8, 0, [musicxml.MarkedNote(
                        2, 4, harmonic=musicxml.HARMONIC_ARTIFICIAL)]),
                   (4, 0, [musicxml.MarkedNote(
                        3, 5, harmonic=musicxml.HARMONIC_ARTIFICIAL),
                       musicxml.MarkedNote(4, 5)])]], (4, 4)),
            ]),
    }


def test_every_sample_parses_as_xml():
    for name, xml in _emitted_samples().items():
        assert ET.fromstring(xml) is not None, name


def test_validates_against_xsd():
    """Validate against the real MusicXML 4.0 schema; skipped unless
    FERMATA_MUSICXML_XSD is a local musicxml.xsd (its own imports name remote URLs)."""
    path = os.environ.get("FERMATA_MUSICXML_XSD")
    if not path or not os.path.isfile(path):
        pytest.skip("FERMATA_MUSICXML_XSD not set to a musicxml.xsd")
    lxml_etree = pytest.importorskip("lxml.etree")
    schema = lxml_etree.XMLSchema(lxml_etree.parse(path))
    for name, xml in _emitted_samples().items():
        doc = lxml_etree.fromstring(xml.encode("utf-8"))
        if not schema.validate(doc):
            errors = "; ".join(f"line {e.line}: {e.message}" for e in schema.error_log)
            pytest.fail(f"{name} failed MusicXML 4.0 validation: {errors}")


# The examples the profile document publishes


def _example_paths():
    """The profile document's example files; skips when docs/ is absent."""
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[2] / "docs" / "examples"
    if not root.is_dir():
        pytest.skip("docs/examples is not present in this checkout")
    return sorted(root.glob("*.musicxml"))


def test_the_profile_document_quotes_the_footnote_this_emitter_writes():
    """The footnote Rule 14 publishes in the profile document matches the emitter's."""
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[2] / "docs"
    profile = root / "musicxml-tab-profile.md"
    if not profile.is_file():
        pytest.skip("docs/musicxml-tab-profile.md is not present in this checkout")
    text = profile.read_text(encoding="utf-8")
    assert musicxml.INFERRED_REST_FOOTNOTE in text, (
        "the footnote in musicxml.py is not the one Rule 14 publishes")


def _profile_section(text, heading, next_heading):
    """The text of one `## heading` section, up to the next heading."""
    start = text.index(heading) + len(heading)
    end = text.index(next_heading, start)
    return text[start:end]


def _first_fenced_xml_block(section_text):
    m = re.search(r"```xml\n(.*?)\n```", section_text, flags=re.S)
    assert m, "no ```xml fenced block in this section"
    return m.group(1)


def _elements_equal(a, b):
    """Structural equality, recursively: the doc snippet and the file indent differently."""
    if a.tag != b.tag or a.attrib != b.attrib:
        return False
    if (a.text or "").strip() != (b.text or "").strip():
        return False
    ac, bc = list(a), list(b)
    return len(ac) == len(bc) and all(_elements_equal(x, y) for x, y in zip(ac, bc))


def test_example_1_and_2_note_listings_match_their_published_files():
    """Examples 3 and 4 elide their notes, so have nothing to check."""
    import pathlib

    root_dir = pathlib.Path(__file__).resolve().parents[2] / "docs"
    profile = root_dir / "musicxml-tab-profile.md"
    if not profile.is_file():
        pytest.skip("docs/musicxml-tab-profile.md is not present in this checkout")
    text = profile.read_text(encoding="utf-8")

    example_1 = _first_fenced_xml_block(
        _profile_section(text, "## Example 1: one monophonic bar",
                         "## Example 2: two voices in one bar"))
    example_2 = _first_fenced_xml_block(
        _profile_section(text, "## Example 2: two voices in one bar",
                         "## Example 3: repeat barline and two endings"))

    published_1 = ET.parse(root_dir / "examples" / "monophonic.musicxml").getroot()
    assert _elements_equal(ET.fromstring(example_1), published_1), (
        "Example 1's inline snippet has drifted from monophonic.musicxml")

    # Example 2 elides its <staff-tuning>s, so compare only the children after
    # <attributes>.
    published_2_measure = ET.parse(
        root_dir / "examples" / "two-voice.musicxml").getroot().find("./part/measure")
    example_2_body = [c for c in ET.fromstring(example_2) if c.tag != "attributes"]
    published_2_body = [c for c in published_2_measure if c.tag != "attributes"]
    assert len(example_2_body) == len(published_2_body) and all(
        _elements_equal(x, y) for x, y in zip(example_2_body, published_2_body)), (
        "Example 2's inline note/backup listing has drifted from two-voice.musicxml")


def test_the_published_examples_exist_and_conform():
    """The profile document's reference files pass the rules it states."""
    paths = _example_paths()
    assert [p.name for p in paths] == [
        "monophonic.musicxml", "navigation.musicxml", "repeat-structure.musicxml",
        "two-voice.musicxml"]
    for path in paths:
        root = ET.parse(path).getroot()
        assert root.tag == "score-partwise"
        assert root.get("version") == "4.0"
        divisions = int(root.findtext("./part/measure/attributes/divisions"))
        beats = int(root.findtext("./part/measure/attributes/time/beats"))
        beat_type = int(root.findtext("./part/measure/attributes/time/beat-type"))
        expected = round(divisions * 4 * beats / beat_type)
        for measure in root.findall("./part/measure"):
            sums = _voice_sums(measure)
            assert sums, path.name
            for voice, total in sums.items():
                assert total == expected, f"{path.name} voice {voice}: {total} != {expected}"
        for note in root.findall("./part/measure/note"):
            if note.find("rest") is not None:
                continue
            assert note.findtext("notations/technical/string") is not None, path.name
            assert note.findtext("notations/technical/fret") is not None, path.name
            octave = int(note.findtext("pitch/octave"))
            assert musicxml.MIN_OCTAVE <= octave <= musicxml.MAX_OCTAVE


def test_the_published_examples_validate_against_xsd():
    path = os.environ.get("FERMATA_MUSICXML_XSD")
    if not path or not os.path.isfile(path):
        pytest.skip("FERMATA_MUSICXML_XSD not set to a musicxml.xsd")
    lxml_etree = pytest.importorskip("lxml.etree")
    schema = lxml_etree.XMLSchema(lxml_etree.parse(path))
    for example in _example_paths():
        doc = lxml_etree.parse(str(example))
        if not schema.validate(doc):
            errors = "; ".join(f"line {e.line}: {e.message}" for e in schema.error_log)
            pytest.fail(f"{example.name} failed MusicXML 4.0 validation: {errors}")
