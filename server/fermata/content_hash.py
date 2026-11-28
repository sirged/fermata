"""A score file's content hash, and the one test of what a valid one looks like."""

import hashlib
import re

# What hash_file returns: a sha1 hex digest.
_CONTENT_HASH = re.compile(r"[0-9a-f]{40}")


def hash_file(path) -> str:
    """A file's content hash (sha1 hex): the one test of "same music"."""
    h = hashlib.sha1()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def is_content_hash(value) -> bool:
    """Whether `value` is shaped like hash_file's output. Hashes name cache
    files, so one from outside (an imported archive) must pass this first."""
    return isinstance(value, str) and _CONTENT_HASH.fullmatch(value) is not None
