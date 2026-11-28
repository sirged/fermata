"""The one rule for a name a person types (names.clean_name)."""

import pytest

from fermata import names


def clean(value, max_chars=20):
    return names.clean_name(value, what="a setlist", max_chars=max_chars)


@pytest.mark.parametrize(
    "raw, stored",
    [
        ("  Friday   gig  ", "Friday gig"),
        ("Friday\u00a0gig", "Friday gig"),  # no-break space
        ("Friday\u2003\u3000gig", "Friday gig"),  # other Unicode spaces
        ("Friday\x00 gig\x7f", "Friday gig"),
        # A tab or a line break is a control: dropped, not turned into a space.
        ("Tab\there", "Tabhere"),
        ("Line one\r\nLine two", "Line oneLine two"),
        # Byte-order mark, zero-width space, and a right-to-left override pair.
        ("\ufeffFri\u200bday \u202egig\u202c", "Friday gig"),
        # Half a surrogate pair, which only a hand-edited archive can carry.
        ("Friday gig\ud83d", "Friday gig"),
        ("D\u00fao \u21162 \u591c", "D\u00fao \u21162 \u591c"),
    ],
)
def test_a_name_is_cleaned(raw, stored):
    assert clean(raw) == stored


@pytest.mark.parametrize("raw", ["", "   ", "\x00\n\t", "\u200b\u00a0", None, 5])
def test_a_name_with_nothing_left_is_refused(raw):
    with pytest.raises(ValueError, match="^a setlist needs a name$"):
        clean(raw)


def test_an_over_long_name_is_refused_rather_than_cut():
    """Counted in code points, on the cleaned name."""
    assert clean("n" * 20 + "\x00  ") == "n" * 20
    assert clean("\U0001d11e" * 20) == "\U0001d11e" * 20
    with pytest.raises(ValueError, match="^a setlist name can be at most 20 characters$"):
        clean("n" * 21)
