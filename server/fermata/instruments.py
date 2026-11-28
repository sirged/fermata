"""Instrument definitions. Strings run from the highest number down (a guitar's
string 6 is entry 0), not by pitch; tunings are nominal, without the capo."""

from . import musicxml, names

# Only "string" is implemented. `fretted: False` means an unfretted string
# instrument (a violin), not a non-string one. See db.py's schema comment.
VALID_KINDS = {"string"}
DEFAULT_KIND = "string"

MAX_NAME_CHARS = 80

MIN_STRINGS = 1
MAX_STRINGS = 24

MIN_FRETS = 1
MAX_FRETS = 36

# Real reference pitches run from about 392 to 466 Hz; these wider bounds only
# reject a typo or a zero.
MIN_REFERENCE_HZ = 300.0
MAX_REFERENCE_HZ = 600.0
DEFAULT_REFERENCE_HZ = 440.0

# Playable by the MIDI synth the tuning is checked against, and writable as
# MusicXML, whose `octave` starts at 0 (so the floor is C0, not MIDI's C-1).
MIN_MIDI = 12 * (musicxml.MIN_OCTAVE + 1)
MAX_MIDI = 127

# Concert A - the note a reference pitch names.
REFERENCE_MIDI = 69

# Presets carry no string_count; it is derived from string_pitches. Fret counts
# are typical values, for the player to adjust.
PRESETS = [
    {
        "key": "guitar-standard",
        "name": "Guitar (standard)",
        "fretted": True,
        "string_pitches": ["E2", "A2", "D3", "G3", "B3", "E4"],
        "fret_count": 22,
    },
    {
        "key": "guitar-drop-d",
        "name": "Guitar (dropped D)",
        "fretted": True,
        "string_pitches": ["D2", "A2", "D3", "G3", "B3", "E4"],
        "fret_count": 22,
    },
    {
        "key": "guitar-dadgad",
        "name": "Guitar (DADGAD)",
        "fretted": True,
        "string_pitches": ["D2", "A2", "D3", "G3", "A3", "D4"],
        "fret_count": 22,
    },
    {
        "key": "guitar-open-g",
        "name": "Guitar (open G)",
        "fretted": True,
        "string_pitches": ["D2", "G2", "D3", "G3", "B3", "D4"],
        "fret_count": 22,
    },
    {
        "key": "guitar-seven-string",
        "name": "Seven-string guitar",
        "fretted": True,
        "string_pitches": ["B1", "E2", "A2", "D3", "G3", "B3", "E4"],
        "fret_count": 24,
    },
    {
        "key": "bass-four-string",
        "name": "Bass (four string)",
        "fretted": True,
        "string_pitches": ["E1", "A1", "D2", "G2"],
        "fret_count": 24,
    },
    {
        "key": "bass-five-string",
        "name": "Bass (five string)",
        "fretted": True,
        "string_pitches": ["B0", "E1", "A1", "D2", "G2"],
        "fret_count": 24,
    },
    {
        # Reentrant: string 4 is the G above string 3's C.
        "key": "ukulele",
        "name": "Ukulele (soprano)",
        "fretted": True,
        "string_pitches": ["G4", "C4", "E4", "A4"],
        "fret_count": 12,
    },
    {
        "key": "violin",
        "name": "Violin",
        "fretted": False,
        "string_pitches": ["G3", "D4", "A4", "E5"],
        "fret_count": None,
    },
    {
        "key": "viola",
        "name": "Viola",
        "fretted": False,
        "string_pitches": ["C3", "G3", "D4", "A4"],
        "fret_count": None,
    },
    {
        "key": "cello",
        "name": "Cello",
        "fretted": False,
        "string_pitches": ["C2", "G2", "D3", "A3"],
        "fret_count": None,
    },
]


def presets() -> list[dict]:
    """The presets as a client sees them, with each string's details worked
    out at the default reference pitch."""
    out = []
    for preset in PRESETS:
        pitches = list(preset["string_pitches"])
        out.append(
            {
                **preset,
                "kind": DEFAULT_KIND,
                "string_pitches": pitches,
                "string_count": len(pitches),
                "capo": 0 if preset["fretted"] else None,
                "reference_pitch": DEFAULT_REFERENCE_HZ,
                "strings": string_details(pitches, DEFAULT_REFERENCE_HZ, 0),
            }
        )
    return out


def frequency(midi: int, reference_hz: float = DEFAULT_REFERENCE_HZ) -> float:
    """The equal-tempered frequency of a MIDI note, in Hz, unrounded."""
    return reference_hz * 2 ** ((midi - REFERENCE_MIDI) / 12)


def pitch_name(step: str, alter: int, octave: int) -> str:
    """A parsed pitch back as a name, in one canonical spelling."""
    accidental = "#" * alter if alter > 0 else "b" * -alter
    return f"{step}{accidental}{octave}"


def spell_midi(midi: int) -> str:
    """A MIDI note as a pitch name ("A2", "F#3"), spelled in no key."""
    return pitch_name(*musicxml.spell_pitch(midi))


def string_details(string_pitches, reference_hz: float, capo: int | None = 0) -> list[dict]:
    """Each string's number, its nominal tuning, and what it sounds (`sounding_*`
    adds the capo). String numbers run opposite to list order."""
    count = len(string_pitches)
    capo = capo or 0
    details = []
    for index, pitch in enumerate(string_pitches):
        midi = musicxml.tuning_midi(pitch)
        sounding = midi + capo
        details.append(
            {
                "number": count - index,
                "pitch": pitch,
                "midi": midi,
                "frequency": frequency(midi, reference_hz),
                "sounding_pitch": spell_midi(sounding),
                "sounding_midi": sounding,
                "sounding_frequency": frequency(sounding, reference_hz),
            }
        )
    return details


def limits() -> dict:
    """The bounds `normalise` applies, for a client to check a draft before saving."""
    return {
        "max_name_chars": MAX_NAME_CHARS,
        "name_ignored_pattern": names.IGNORED_PATTERN,
        "min_strings": MIN_STRINGS,
        "max_strings": MAX_STRINGS,
        "min_frets": MIN_FRETS,
        "max_frets": MAX_FRETS,
        "min_reference_hz": MIN_REFERENCE_HZ,
        "max_reference_hz": MAX_REFERENCE_HZ,
        "default_reference_hz": DEFAULT_REFERENCE_HZ,
        "min_midi": MIN_MIDI,
        "max_midi": MAX_MIDI,
        "pitch_pattern": musicxml.PITCH_NAME_PATTERN,
        "pitch_groups": list(musicxml.PITCH_NAME_GROUPS),
    }


def _whole_number(value, field: str) -> int:
    """`value` as an int, or a readable ValueError: import has no pydantic in front."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{field} must be a whole number")
    return value


def _finite_number(value, field: str) -> float:
    """As `_whole_number`, for a float field."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field} must be a number")
    return value


def normalise(
    *,
    kind,
    name,
    fretted,
    string_count,
    string_pitches,
    fret_count,
    capo,
    reference_pitch,
    allow_last_fret_capo=False,
) -> dict:
    """Check a definition and return the values to store; ValueError for a person.
    `allow_last_fret_capo` is for import: older libraries may hold one."""
    kind = kind or DEFAULT_KIND
    if kind not in VALID_KINDS:
        raise ValueError(
            f"kind must be one of {sorted(VALID_KINDS)} - nothing else is implemented yet"
        )

    name = names.clean_name(name, what="an instrument", max_chars=MAX_NAME_CHARS)

    fretted = bool(fretted)

    string_count = _whole_number(string_count, "string_count")
    if not MIN_STRINGS <= string_count <= MAX_STRINGS:
        raise ValueError(f"string_count must be between {MIN_STRINGS} and {MAX_STRINGS}")

    # Frets and capo first: the capo shifts each string's sounding pitch,
    # which the range check below uses.
    if fretted:
        if fret_count is None:
            raise ValueError("fret_count is required on a fretted instrument")
        fret_count = _whole_number(fret_count, "fret_count")
        if not MIN_FRETS <= fret_count <= MAX_FRETS:
            raise ValueError(f"fret_count must be between {MIN_FRETS} and {MAX_FRETS}")
        capo = 0 if capo is None else _whole_number(capo, "capo")
        # Below the last fret: a capo on it leaves nothing to fret.
        top = fret_count if allow_last_fret_capo else fret_count - 1
        if not 0 <= capo <= top:
            raise ValueError(
                f"capo must be between 0 and the fret count ({fret_count})"
                if allow_last_fret_capo
                else f"capo must be between 0 and {fret_count - 1}, below the last fret ({fret_count})"
            )
    else:
        # Named, since the usual cause is a fretted preset switched to
        # unfretted with its fret count left behind.
        if fret_count is not None:
            raise ValueError("fret_count does not apply to an unfretted instrument")
        # A capo of 0 just means "no capo" from a client that always sends it.
        if capo not in (None, 0):
            raise ValueError("capo does not apply to an unfretted instrument")
        capo = None

    # Not stripped here: the pitch grammar says which whitespace may surround a
    # name, so the editor, which checks with the same pattern, agrees.
    pitches = [str(p) for p in (string_pitches or [])]
    if len(pitches) != string_count:
        raise ValueError(
            f"string_count is {string_count} but {len(pitches)} string pitch(es) were given"
        )
    canonical = []
    for index, pitch in enumerate(pitches):
        number = string_count - index
        try:
            step, alter, octave = musicxml.parse_pitch_name(pitch)
        except ValueError:
            raise ValueError(
                f"string {number}: {pitch!r} is not a pitch name (E2, F#2, Eb3)"
            ) from None
        midi = musicxml.pitch_midi(step, alter, octave)
        if not MIN_MIDI <= midi <= MAX_MIDI:
            raise ValueError(f"string {number}: {pitch.strip()} is outside the playable range")
        # The capo's bound alone says nothing about a string already near
        # the top.
        if capo and not MIN_MIDI <= midi + capo <= MAX_MIDI:
            raise ValueError(
                f"string {number}: {pitch.strip()} with a capo at fret {capo} "
                "sounds outside the playable range"
            )
        # One spelling per pitch ("e2" becomes "E2") so name comparisons work;
        # the accidental is kept as written, since Eb and D# differ to a player.
        canonical.append(pitch_name(step, alter, octave))

    reference_pitch = _finite_number(reference_pitch, "reference_pitch")
    if not MIN_REFERENCE_HZ <= reference_pitch <= MAX_REFERENCE_HZ:
        raise ValueError(
            f"reference_pitch must be between {MIN_REFERENCE_HZ} and {MAX_REFERENCE_HZ} Hz"
        )

    return {
        "kind": kind,
        "name": name,
        "fretted": fretted,
        "string_count": string_count,
        "string_pitches": canonical,
        "fret_count": fret_count if fretted else None,
        "capo": capo if fretted else None,
        "reference_pitch": float(reference_pitch),
    }
