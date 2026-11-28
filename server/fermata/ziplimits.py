"""Reading a zip member with a cap on what it inflates to, so a small archive
cannot unpack into all of memory (a zip bomb)."""

import zipfile

MiB = 1024 * 1024
_CHUNK = MiB


class TooLarge(ValueError):
    """A member inflates past its cap."""

    def __init__(self, name: str, limit: int):
        super().__init__(f"{name} unpacks to more than {limit // MiB} MB")
        self.name = name
        self.limit = limit


def read_capped(zf: zipfile.ZipFile, name: str, limit: int) -> bytes:
    """The member's bytes, or TooLarge (counted while reading, as the declared
    size can lie). KeyError if there is no such member."""
    info = zf.getinfo(name)
    if info.file_size > limit:
        raise TooLarge(name, limit)
    out = bytearray()
    with zf.open(info) as member:
        while chunk := member.read(_CHUNK):
            out += chunk
            if len(out) > limit:
                raise TooLarge(name, limit)
    return bytes(out)
