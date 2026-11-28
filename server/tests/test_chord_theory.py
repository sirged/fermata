"""trainer.chord_tones, the arithmetic chord flash cards are graded on; mirrored
from web/src/lib/trainer/chord-theory.js's chordTones."""

import re
from pathlib import Path

from fermata import trainer

ROOTS = trainer.PITCH_CLASSES
QUALITIES = list(trainer.CHORD_QUALITIES)

# Known chords, by hand


def test_known_major_triads_are_exactly_right():
    assert trainer.chord_tones("C", "major") == ("C", "E", "G")
    assert trainer.chord_tones("G", "major") == ("G", "B", "D")
    assert trainer.chord_tones("D", "major") == ("D", "F#", "A")
    assert trainer.chord_tones("A", "major") == ("A", "C#", "E")
    # Ab, not G#: PITCH_CLASSES spells one sharp OR flat per pitch class.
    assert trainer.chord_tones("E", "major") == ("E", "Ab", "B")
    assert trainer.chord_tones("F", "major") == ("F", "A", "C")


def test_known_minor_triads_are_exactly_right():
    assert trainer.chord_tones("A", "minor") == ("A", "C", "E")
    assert trainer.chord_tones("E", "minor") == ("E", "G", "B")
    assert trainer.chord_tones("D", "minor") == ("D", "F", "A")
    assert trainer.chord_tones("C", "minor") == ("C", "Eb", "G")


def test_known_dominant_sevenths_are_exactly_right():
    assert trainer.chord_tones("G", "dominant7") == ("G", "B", "D", "F")
    assert trainer.chord_tones("C", "dominant7") == ("C", "E", "G", "Bb")
    assert trainer.chord_tones("A", "dominant7") == ("A", "C#", "E", "G")
    assert trainer.chord_tones("B", "dominant7") == ("B", "Eb", "F#", "A")


def test_known_minor_sevenths_are_exactly_right():
    assert trainer.chord_tones("A", "minor7") == ("A", "C", "E", "G")
    assert trainer.chord_tones("D", "minor7") == ("D", "F", "A", "C")
    assert trainer.chord_tones("E", "minor7") == ("E", "G", "B", "D")
    assert trainer.chord_tones("C", "minor7") == ("C", "Eb", "G", "Bb")


def test_known_major_sevenths_are_exactly_right():
    assert trainer.chord_tones("C", "major7") == ("C", "E", "G", "B")
    assert trainer.chord_tones("F", "major7") == ("F", "A", "C", "E")
    assert trainer.chord_tones("G", "major7") == ("G", "B", "D", "F#")
    assert trainer.chord_tones("E", "major7") == ("E", "Ab", "B", "Eb")


# Exhaustive: every root x quality


def test_every_root_and_quality_combination_has_the_right_note_count_and_no_repeats():
    assert len(ROOTS) == 12
    assert QUALITIES == ["major", "minor", "dominant7", "minor7", "major7"]
    for root in ROOTS:
        for quality in QUALITIES:
            tones = trainer.chord_tones(root, quality)
            expected_length = len(trainer.CHORD_QUALITIES[quality])
            assert len(tones) == expected_length, f"{root} {quality}"
            assert len(set(tones)) == expected_length, f"{root} {quality} has a repeated tone"
            assert tones[0] == root, f"{root} {quality} does not start on its own root"


def test_a_major_and_a_minor_triad_sharing_a_root_differ_in_exactly_the_third():
    for root in ROOTS:
        major = trainer.chord_tones(root, "major")
        minor = trainer.chord_tones(root, "minor")
        assert major[0] == minor[0]
        assert major[2] == minor[2]
        assert major[1] != minor[1]


def test_a_dominant_seventh_is_its_major_triad_plus_one_more_note():
    for root in ROOTS:
        major = trainer.chord_tones(root, "major")
        seventh = trainer.chord_tones(root, "dominant7")
        assert seventh[:3] == major
        assert len(seventh) == 4


def test_a_minor_seventh_is_its_minor_triad_plus_one_more_note():
    """Built on the minor triad, which is what tells it from a dominant seventh."""
    for root in ROOTS:
        minor = trainer.chord_tones(root, "minor")
        seventh = trainer.chord_tones(root, "minor7")
        assert seventh[:3] == minor
        assert len(seventh) == 4


def test_a_major_seventh_is_its_major_triad_plus_one_more_note():
    for root in ROOTS:
        major = trainer.chord_tones(root, "major")
        seventh = trainer.chord_tones(root, "major7")
        assert seventh[:3] == major
        assert len(seventh) == 4


def test_an_unknown_root_or_quality_names_no_chord():
    assert trainer.chord_tones("H", "major") is None
    assert trainer.chord_tones("C", "augmented") is None


# Cross-side parity (#252)


def test_chord_qualities_mirror_chord_theory_js_interval_for_interval():
    """CHORD_QUALITIES matches chord-theory.js's QUALITIES, parsed from the source;
    nothing connects the two copies at runtime."""
    js_path = (
        Path(__file__).resolve().parents[2]
        / "web"
        / "src"
        / "lib"
        / "trainer"
        / "chord-theory.js"
    )
    source = js_path.read_text(encoding="utf-8")
    match = re.search(r"export const QUALITIES = \{([\s\S]*?)\n\};", source)
    assert match, "could not find QUALITIES in chord-theory.js"
    body = match.group(1)
    frontend = {}
    for name, intervals in re.findall(r"(\w+):\s*\{[^}]*intervals:\s*\[([^\]]*)\]", body):
        frontend[name] = tuple(int(step.strip()) for step in intervals.split(","))
    assert frontend, "no qualities parsed out of chord-theory.js's QUALITIES"
    assert frontend == trainer.CHORD_QUALITIES
