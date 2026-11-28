"""Which harmonic a marked note is labelled, by its touch fret (Rule 19).
Printed text sets the label only where both kinds sound alike."""

from __future__ import annotations

from .. import musicxml as mxl

NATURAL_TOUCH_FRETS = frozenset((3, 4, 5, 7, 9, 12, 19, 24))
NOT_A_HARMONIC_FRETS = frozenset((0, 1, 2, 6, 8, 10, 11))
# Where a natural and an octave artificial sound the same pitch.
EITHER_KIND_FRETS = frozenset((12, 19, 24))


def kind(fret, text=None) -> str | None:
    """The label for a harmonic marked on `fret`, or None where no harmonic
    sounds. `text` is the kind printed over the note, if any."""
    touch = int(fret)
    if touch in NOT_A_HARMONIC_FRETS:
        return None
    if text and touch in EITHER_KIND_FRETS:
        return text
    return mxl.HARMONIC_NATURAL if touch in NATURAL_TOUCH_FRETS else mxl.HARMONIC_ARTIFICIAL
