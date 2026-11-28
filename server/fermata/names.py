"""The one rule for a name a person types: a setlist's, a drill preset's, an
instrument's. Each caller brings only its own length limit."""

import re
import unicodedata

# Ceiling on the raw text, refused by the request models before any cleaning;
# generous, as cleaning can still bring a real name under its limit.
MAX_RAW_NAME_CHARS = 1000

# C0 and C1 controls. A NUL or a newline is no part of a name, and stored it
# travels into every place the name is shown or logged.
_CONTROL_RANGES = r"\x00-\x1f\x7f-\x9f"
_CONTROL_CHARS = re.compile(f"[{_CONTROL_RANGES}]")

# Cf is invisible formatting: U+202E would reorder the text shown around a name.
# Cs is a lone surrogate, which an archive can carry and the database can't store.
_DROPPED_CATEGORIES = ("Cf", "Cs")

# Everything dropped, as an ECMAScript pattern (u flag) for the client. Python's
# re has no \p{...}, so clean_name checks the category by hand.
IGNORED_PATTERN = "[{}{}]".format(
    _CONTROL_RANGES, "".join(f"\\p{{{category}}}" for category in _DROPPED_CATEGORIES)
)


def clean_name(value, *, what: str, max_chars: int) -> str:
    """The name as stored: controls and invisibles dropped, whitespace collapsed.
    ValueError if empty or over `max_chars`; `what` is e.g. "a setlist"."""
    if not isinstance(value, str):
        raise ValueError(f"{what} needs a name")
    kept = "".join(
        ch for ch in _CONTROL_CHARS.sub("", value)
        if unicodedata.category(ch) not in _DROPPED_CATEGORIES
    )
    cleaned = re.sub(r"\s+", " ", kept).strip()
    if not cleaned:
        raise ValueError(f"{what} needs a name")
    if len(cleaned) > max_chars:
        raise ValueError(f"{what} name can be at most {max_chars} characters")
    return cleaned
