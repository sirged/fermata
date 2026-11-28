"""An OSError said to a person, with paths relative to the library so an
answer never shows the host's folder layout; the full text is logged."""

import logging
import os
from pathlib import Path

log = logging.getLogger("fermata.oserrors")


def _shown(name, root: Path) -> str:
    path = Path(os.fsdecode(name))
    for base in (root, Path(os.path.realpath(root))):
        try:
            return path.relative_to(base).as_posix() or "."
        except ValueError:
            continue
    return path.name


def describe(exc: OSError, root: Path) -> str:
    log.warning("filesystem error: %s", exc)
    if exc.strerror is None:
        # Raised with a message of its own rather than by the system.
        return str(exc) or type(exc).__name__
    reason = exc.strerror
    names = [_shown(n, root) for n in (exc.filename, exc.filename2) if n is not None]
    return f"{reason} ({' -> '.join(names)})" if names else reason
