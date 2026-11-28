"""Shared wording for messages a person reads."""


def plural(count: int, word: str, many: str | None = None) -> str:
    """`1 score`, `3 scores`: a count with its noun, never `score(s)`."""
    return f"{count} {word if count == 1 else (many or word + 's')}"
