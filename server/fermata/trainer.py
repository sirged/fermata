"""Validates per-attempt results from the trainer drills (#27, #28) and saved
drill scopes (#236); the drill's time is a practice session elsewhere."""

import json
from typing import Any

from . import names

# A second drill arrives as a widened tuple, not a migration.
DRILLS = ("fret_to_note",)

# 'position_to_note': a position shown, a note named. 'note_to_position': a
# note named, a position tapped.
DIRECTIONS = ("position_to_note", "note_to_position")

# One spelling per pitch class, no octave, matching web/src/lib/trainer/
# neck.js's pitchClass, so missed notes group without folding "Db" into "C#".
PITCH_CLASSES = ("C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B")

# Bounds any instrument could have (instruments.py's, plus fret 0 for open): an
# attempt is checked against its question, not a live instrument row.
MIN_STRING_NUMBER = 1
MAX_STRING_NUMBER = 24
MIN_FRET = 0
MAX_FRET = 36

# Milliseconds, informational only; the bound just catches a units mistake.
MAX_RESPONSE_MS = 10 * 60 * 1000


def _position(string_value, fret_value, *, string_field: str, fret_field: str):
    """A (string, fret) pair, both present or both absent; raises ValueError."""
    if string_value is None and fret_value is None:
        return None, None
    if string_value is None or fret_value is None:
        raise ValueError(f"{string_field} and {fret_field} must both be given, or neither")
    if isinstance(string_value, bool) or not isinstance(string_value, int):
        raise ValueError(f"{string_field} must be a whole number")
    if isinstance(fret_value, bool) or not isinstance(fret_value, int):
        raise ValueError(f"{fret_field} must be a whole number")
    if not MIN_STRING_NUMBER <= string_value <= MAX_STRING_NUMBER:
        raise ValueError(
            f"{string_field} must be between {MIN_STRING_NUMBER} and {MAX_STRING_NUMBER}"
        )
    if not MIN_FRET <= fret_value <= MAX_FRET:
        raise ValueError(f"{fret_field} must be between {MIN_FRET} and {MAX_FRET}")
    return string_value, fret_value


def _note(value, field: str) -> str:
    if value not in PITCH_CLASSES:
        raise ValueError(f"{field} must be one of {list(PITCH_CLASSES)}")
    return value


def normalise_attempt(
    *,
    drill,
    direction,
    target_string=None,
    target_fret=None,
    target_note,
    given_string=None,
    given_fret=None,
    given_note,
    response_ms=None,
) -> dict[str, Any]:
    """Check one attempt and return the row to store, `correct` computed here.
    Raises ValueError with a message for a person."""
    if drill not in DRILLS:
        raise ValueError(f"drill must be one of {list(DRILLS)}")
    if direction not in DIRECTIONS:
        raise ValueError(f"direction must be one of {list(DIRECTIONS)}")

    target_string, target_fret = _position(
        target_string, target_fret, string_field="target_string", fret_field="target_fret"
    )
    given_string, given_fret = _position(
        given_string, given_fret, string_field="given_string", fret_field="given_fret"
    )
    target_note = _note(target_note, "target_note")
    given_note = _note(given_note, "given_note")

    if direction == "position_to_note":
        # The question named a position; the answer is a note, not a tap.
        if target_string is None:
            raise ValueError(
                "position_to_note needs target_string and target_fret - the position asked about"
            )
        if given_string is not None:
            raise ValueError(
                "position_to_note is answered with a note, not a tapped position - "
                "given_string/given_fret must be omitted"
            )
    else:
        # The question named a note only, so there is no single target
        # position (see db.py); the answer must be a tap.
        if target_string is not None:
            raise ValueError(
                "note_to_position has no single target position - "
                "target_string/target_fret must be omitted"
            )
        if given_string is None:
            raise ValueError(
                "note_to_position is answered by tapping a position - "
                "given_string and given_fret are required"
            )

    if response_ms is not None:
        if isinstance(response_ms, bool) or not isinstance(response_ms, int):
            raise ValueError("response_ms must be a whole number")
        if not 0 <= response_ms <= MAX_RESPONSE_MS:
            raise ValueError(f"response_ms must be between 0 and {MAX_RESPONSE_MS}")

    return {
        "drill": drill,
        "direction": direction,
        "target_string": target_string,
        "target_fret": target_fret,
        "target_note": target_note,
        "given_string": given_string,
        "given_fret": given_fret,
        "given_note": given_note,
        "correct": given_note == target_note,
        "response_ms": response_ms,
    }


def attempt_dict(row) -> dict:
    """One attempt as the API presents it, with `correct` as a bool."""
    d = dict(row)
    d["correct"] = bool(d["correct"])
    return d


# Chord flash cards (#28), in their own table: a chord is a set of notes.

CHORD_DRILLS = ("chord_flashcards",)

# shape_to_name: a fingering was shown, a chord name was chosen.
# name_to_shape: a chord was named, a shape was tapped.
CHORD_DIRECTIONS = ("shape_to_name", "name_to_shape")

# Semitones from the root (#28, #252). Mirrors chord-theory.js's QUALITIES;
# test_chord_theory.py pins the two equal.
CHORD_QUALITIES = {
    "major": (0, 4, 7),
    "minor": (0, 3, 7),
    "dominant7": (0, 4, 7, 10),
    "minor7": (0, 3, 7, 10),
    "major7": (0, 4, 7, 11),
}


def chord_tones(root: str, quality: str) -> tuple[str, ...] | None:
    """The pitch classes of a chord, or None for an unknown root or quality.
    The server's copy of chord-theory.js's chordTones, to grade independently."""
    if root not in PITCH_CLASSES or quality not in CHORD_QUALITIES:
        return None
    i = PITCH_CLASSES.index(root)
    return tuple(PITCH_CLASSES[(i + step) % 12] for step in CHORD_QUALITIES[quality])


def _chord_quality(value, field: str) -> str:
    if value not in CHORD_QUALITIES:
        raise ValueError(f"{field} must be one of {list(CHORD_QUALITIES)}")
    return value


def _shape(value, field: str, *, allow_empty: bool = True):
    """A list of {string, fret} positions within the `_position` bounds, or
    None when not given. Empty is allowed unless `allow_empty` is False."""
    if value is None:
        return None
    if not isinstance(value, list):
        raise ValueError(f"{field} must be a list of positions")
    if not value and not allow_empty:
        raise ValueError(f"{field} must not be empty")
    out = []
    for entry in value:
        string_value = entry.get("string") if isinstance(entry, dict) else getattr(entry, "string", None)
        fret_value = entry.get("fret") if isinstance(entry, dict) else getattr(entry, "fret", None)
        if isinstance(string_value, bool) or not isinstance(string_value, int):
            raise ValueError(f"{field} entries need a whole-number string")
        if isinstance(fret_value, bool) or not isinstance(fret_value, int):
            raise ValueError(f"{field} entries need a whole-number fret")
        if not MIN_STRING_NUMBER <= string_value <= MAX_STRING_NUMBER:
            raise ValueError(f"{field} string must be between {MIN_STRING_NUMBER} and {MAX_STRING_NUMBER}")
        if not MIN_FRET <= fret_value <= MAX_FRET:
            raise ValueError(f"{field} fret must be between {MIN_FRET} and {MAX_FRET}")
        out.append({"string": string_value, "fret": fret_value})
    return out


def _notes_list(value, field: str):
    if not isinstance(value, list):
        raise ValueError(f"{field} must be a list of pitch classes")
    return [_note(n, field) for n in value]


def normalise_chord_attempt(
    *,
    drill,
    direction,
    target_root,
    target_quality,
    target_shape=None,
    given_root=None,
    given_quality=None,
    given_notes=None,
    given_shape=None,
    response_ms=None,
) -> dict[str, Any]:
    """Check one chord attempt and return the row to store, `correct` computed here.
    `correct` compares tone sets, not names. Raises ValueError for a person."""
    if drill not in CHORD_DRILLS:
        raise ValueError(f"drill must be one of {list(CHORD_DRILLS)}")
    if direction not in CHORD_DIRECTIONS:
        raise ValueError(f"direction must be one of {list(CHORD_DIRECTIONS)}")

    target_root = _note(target_root, "target_root")
    target_quality = _chord_quality(target_quality, "target_quality")
    target_tones = set(chord_tones(target_root, target_quality) or ())

    target_shape = _shape(target_shape, "target_shape", allow_empty=False)
    given_shape = _shape(given_shape, "given_shape")

    if direction == "shape_to_name":
        # The question showed a shape; the answer is a chord name, not a tap.
        if target_shape is None:
            raise ValueError("shape_to_name needs target_shape - the fingering that was shown")
        if given_shape is not None or given_notes is not None:
            raise ValueError(
                "shape_to_name is answered with a chord name, not a shape - "
                "given_notes/given_shape must be omitted"
            )
        if given_root is None or given_quality is None:
            raise ValueError(
                "shape_to_name needs given_root and given_quality - the chord that was chosen"
            )
        given_root = _note(given_root, "given_root")
        given_quality = _chord_quality(given_quality, "given_quality")
        given_tones = set(chord_tones(given_root, given_quality) or ())
        correct = bool(target_tones) and given_tones == target_tones
        given_notes_json = None
        given_shape_json = None
    else:
        # The question named a chord only; the answer must be a tap.
        if target_shape is not None:
            raise ValueError("name_to_shape has no shape to show - target_shape must be omitted")
        if given_root is not None or given_quality is not None:
            raise ValueError(
                "name_to_shape is answered by tapping a shape, not choosing a name - "
                "given_root/given_quality must be omitted"
            )
        if given_notes is None or given_shape is None:
            raise ValueError(
                "name_to_shape needs given_notes and given_shape - what was tapped and what it sounded"
            )
        given_notes = _notes_list(given_notes, "given_notes")
        correct = bool(target_tones) and set(given_notes) == target_tones
        given_notes_json = json.dumps(given_notes)
        given_shape_json = json.dumps(given_shape)
        given_root = None
        given_quality = None

    if response_ms is not None:
        if isinstance(response_ms, bool) or not isinstance(response_ms, int):
            raise ValueError("response_ms must be a whole number")
        if not 0 <= response_ms <= MAX_RESPONSE_MS:
            raise ValueError(f"response_ms must be between 0 and {MAX_RESPONSE_MS}")

    return {
        "drill": drill,
        "direction": direction,
        "target_root": target_root,
        "target_quality": target_quality,
        "target_shape": json.dumps(target_shape) if target_shape is not None else None,
        "given_root": given_root,
        "given_quality": given_quality,
        "given_notes": given_notes_json,
        "given_shape": given_shape_json,
        "correct": correct,
        "response_ms": response_ms,
    }


def chord_attempt_dict(row) -> dict:
    """One chord attempt as the API presents it, JSON columns decoded."""
    d = dict(row)
    d["correct"] = bool(d["correct"])
    for field in ("target_shape", "given_shape", "given_notes"):
        d[field] = json.loads(d[field]) if d[field] is not None else None
    return d


# Named drill scopes (#236), checked against any instrument's bounds, so a
# seven-string preset still loads on a six-string.

# Matches web/src/lib/trainer/constraints.js's KEY_QUALITIES.
KEY_QUALITIES = ("major", "minor")

# The same limit as api_models.MAX_SETLIST_NAME_CHARS.
MAX_PRESET_NAME_CHARS = 200

MAX_PRESET_STRINGS = MAX_STRING_NUMBER


def _preset_strings(string_numbers) -> list[int]:
    """The string set, deduplicated and sorted. Empty is refused: a stored preset
    names every string, so an empty one can't pass for a failed write."""
    if not isinstance(string_numbers, (list, tuple)):
        raise ValueError("strings must be a list of string numbers")
    numbers = set()
    for value in string_numbers:
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("every string number must be a whole number")
        if not MIN_STRING_NUMBER <= value <= MAX_STRING_NUMBER:
            raise ValueError(
                f"every string number must be between {MIN_STRING_NUMBER} "
                f"and {MAX_STRING_NUMBER}"
            )
        numbers.add(value)
    if not numbers:
        raise ValueError("a preset needs at least one string")
    if len(numbers) > MAX_PRESET_STRINGS:
        raise ValueError(f"a preset may name at most {MAX_PRESET_STRINGS} strings")
    return sorted(numbers)


def _preset_key(key_root, key_quality) -> tuple[str | None, str | None]:
    """The key, or no key at all: root and quality both given, or neither."""
    if key_root is None and key_quality is None:
        return None, None
    if key_root is None or key_quality is None:
        raise ValueError("key_root and key_quality must both be given, or neither")
    if key_root not in PITCH_CLASSES:
        raise ValueError(f"key_root must be one of {list(PITCH_CLASSES)}")
    if key_quality not in KEY_QUALITIES:
        raise ValueError(f"key_quality must be one of {list(KEY_QUALITIES)}")
    return key_root, key_quality


def normalise_preset(
    *, name, start_fret, end_fret, strings, key_root=None, key_quality=None
) -> dict:
    """Check a named scope and return {'preset': row, 'strings': string set}.
    Raises ValueError with a message for a person."""
    for value, field in ((start_fret, "start_fret"), (end_fret, "end_fret")):
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"{field} must be a whole number")
        if not MIN_FRET <= value <= MAX_FRET:
            raise ValueError(f"{field} must be between {MIN_FRET} and {MAX_FRET}")
    if start_fret > end_fret:
        raise ValueError("start_fret must not be past end_fret")
    root, quality = _preset_key(key_root, key_quality)
    return {
        "preset": {
            "name": names.clean_name(name, what="a preset", max_chars=MAX_PRESET_NAME_CHARS),
            "start_fret": start_fret,
            "end_fret": end_fret,
            "key_root": root,
            "key_quality": quality,
        },
        "strings": _preset_strings(strings),
    }


def preset_dict(row, string_numbers) -> dict:
    """One preset as the API presents it, with its sorted string set."""
    d = dict(row)
    d["strings"] = sorted(string_numbers)
    return d
