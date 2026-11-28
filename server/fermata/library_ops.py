"""Moving, renaming, deleting and reorganising the library: the only code that
writes to a person's own files. It keeps the five rules in docs/api.md, "The
endpoints that write to your files"."""

import errno
import logging
import os
import re
import secrets
import shutil
import time
from pathlib import Path, PurePosixPath
from stat import S_ISREG
from typing import NamedTuple

from fastapi import HTTPException

from . import oserrors, scanner
from .wording import plural
from .config import FILE_TYPES, LIBRARY_DIR
from .metadata import parse_path
from .rows import _now, _score_row

log = logging.getLogger("fermata.api")


# An upload's temporary file; one older than STALE_UPLOAD_SECONDS was left by a crash.
_UPLOAD_TEMP_PREFIX = ".fermata-upload-"
_UPLOAD_TEMP_SUFFIX = ".part"
_UPLOAD_TEMP_TOKEN_BYTES = 8
# As long as every name _write_upload generates, for checking a path has room.
UPLOAD_TEMP_NAME_SAMPLE = (
    f"{_UPLOAD_TEMP_PREFIX}{'0' * _UPLOAD_TEMP_TOKEN_BYTES * 2}{_UPLOAD_TEMP_SUFFIX}"
)
# Exactly _write_upload's names, so a look-alike file of someone's is never swept.
_UPLOAD_TEMP_NAME = re.compile(
    re.escape(_UPLOAD_TEMP_PREFIX)
    + f"[0-9a-f]{{{_UPLOAD_TEMP_TOKEN_BYTES * 2}}}"
    + re.escape(_UPLOAD_TEMP_SUFFIX)
)
STALE_UPLOAD_SECONDS = 15 * 60


def sweep_stale_upload_files(root: Path, *, older_than: float = STALE_UPLOAD_SECONDS) -> int:
    """Delete stale upload temporary files in `root` (regular files only, links
    not followed), returning how many."""
    cutoff = time.time() - older_than
    removed = 0
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            if not _UPLOAD_TEMP_NAME.fullmatch(name):
                continue
            path = os.path.join(dirpath, name)
            try:
                st = os.lstat(path)
                if S_ISREG(st.st_mode) and st.st_mtime < cutoff:
                    os.unlink(path)
                    removed += 1
            except OSError:
                continue
    if removed:
        log.info("removed %s left in the library", plural(removed, "unfinished upload file"))
    return removed


def _write_upload(src, dest: Path, *, replacing: bool) -> None:
    """Write an upload to `dest` completely or not at all, via a temporary file
    in the same folder that a scan ignores."""
    token = secrets.token_hex(_UPLOAD_TEMP_TOKEN_BYTES)
    tmp = dest.parent / f"{_UPLOAD_TEMP_PREFIX}{token}{_UPLOAD_TEMP_SUFFIX}"
    try:
        # Not tempfile, whose 0600 would hide the score from others sharing the
        # library; 0666 lets the umask decide.
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o666)
        with os.fdopen(fd, "wb") as out:
            shutil.copyfileobj(src, out)
            out.flush()
            os.fsync(out.fileno())
        if replacing:
            _keep_file_ownership(dest, tmp)
        os.replace(tmp, dest)
    except BaseException:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:  # pragma: no cover - the folder itself went away
            pass
        raise


def _make_parents(dest, made: list) -> None:
    """Create the folders above `dest`, outermost first, adding each to `made`
    as soon as it exists so a failure part way can still remove them."""
    missing = []
    parent = dest.parent
    while not os.path.lexists(parent):
        missing.append(parent)
        parent = parent.parent
    for folder in reversed(missing):
        try:
            folder.mkdir()
        except FileExistsError:
            # Made by something else in the meantime, so not ours to remove.
            continue
        made.append(folder)


def _undo_writes(written_paths: list) -> None:
    """Remove what a failed write made - an import's files and folders, an
    upload's folders - files before the folders they are in."""
    for path in reversed(written_paths):
        try:
            if path.is_dir() and not path.is_symlink():
                path.rmdir()
            else:
                path.unlink()
        except OSError:
            pass


def _keep_file_ownership(original: Path, replacement: Path) -> None:
    """Carry the replaced file's permissions, and owner where allowed, over,
    so a replace doesn't hand the score to Fermata's user. Best effort."""
    try:
        st = original.stat()
        # Permission bits only: no setuid or setgid on a score.
        os.chmod(replacement, st.st_mode & 0o777)
        if hasattr(os, "chown"):
            os.chown(replacement, st.st_uid, st.st_gid)
    except OSError:
        pass


# A path segment: not only dots, no separators, control or Windows-forbidden
# characters (`:` opens an NTFS data stream). Trailing dots are _reject_trailing's.
_VALID_SEGMENT = re.compile(r'^(?!\.+$)[^/\\:<>"|?*\x00-\x1f]+$')

# Windows strips these from the end of a component, so ".fermata-trash." would
# pass the trash check and land in the trash.
_TRAILING = " ."


def _reject_trailing(part: str, field: str) -> None:
    """Refuse a segment ending in a space or dot, which Windows silently drops."""
    if part and part[-1] in _TRAILING:
        raise HTTPException(
            422,
            f"{field} segment {part!r} ends in a space or a dot. Windows silently drops "
            "those, so the folder Fermata recorded and the folder on disk would be two "
            "different places - and one of them could be inside Fermata's own trash.",
        )


# NTFS's limit on a name, in UTF-16 units; every name is held to it.
MAX_SEGMENT_UNITS = 255
# ext4's limit, in UTF-8 bytes; new names only, as NTFS may already hold longer.
MAX_SEGMENT_BYTES = 255
# Linux's PATH_MAX, closing NUL included.
PATH_MAX_BYTES = 4096


def _utf8_size(text: str) -> int:
    return len(text.encode("utf-8", "surrogatepass"))


def _reject_overlong_name(part: str, field: str) -> None:
    """Refuse a name no filesystem stores, before a stat fails with ENAMETOOLONG."""
    if len(part.encode("utf-16-le", "surrogatepass")) // 2 > MAX_SEGMENT_UNITS:
        raise HTTPException(
            422,
            f"{field} segment {part[:40]!r}... is longer than any filesystem stores a name "
            f"({MAX_SEGMENT_UNITS} characters)",
        )


def _reject_long_new_name(part: str, field: str) -> None:
    size = _utf8_size(part)
    if size > MAX_SEGMENT_BYTES:
        raise HTTPException(
            422,
            f"{field} segment {part[:40]!r}... is {size} bytes long; a new folder or file "
            f"name can be at most {MAX_SEGMENT_BYTES} bytes",
        )


def _reject_long_path(parts: tuple[str, ...], field: str, *, room_for_name: bool = False) -> None:
    """Refuse a library path the system cannot be handed whole. `room_for_name`
    is for a new folder, which must still take a file of the longest name."""
    size = _utf8_size(str(_library_dir().joinpath(*parts)))
    if room_for_name:
        size += 1 + MAX_SEGMENT_BYTES
    if size >= PATH_MAX_BYTES:
        raise HTTPException(
            422,
            f"{field} is too deep: with the library folder"
            f"{' and room for a file name' if room_for_name else ''} it comes to {size} "
            f"bytes, and a path can be at most {PATH_MAX_BYTES - 1}",
        )


# Windows device names, with any extension ("NUL.pdf" too). Refused for new
# names on every host, but not existing ones, which must be renameable away.
_WINDOWS_DEVICE_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"}
    | {f"{port}{n}" for port in ("COM", "LPT") for n in "0123456789\u00b9\u00b2\u00b3"}
)


def _reject_device_name(part: str, field: str) -> None:
    stem = part.split(".", 1)[0].rstrip(" ").upper()
    if stem in _WINDOWS_DEVICE_NAMES:
        raise HTTPException(
            422,
            f"{field} segment {part!r} is a name Windows reserves for a device ({stem}), "
            "so it cannot hold a score there. Choose another name.",
        )


def _library_dir():
    """The library root, read at call time: tests repoint config.LIBRARY_DIR."""
    return LIBRARY_DIR


def _require_library():
    """The library root, or 503 if it isn't there (likely an unmounted volume)."""
    root = _library_dir()
    if not root.is_dir():
        raise HTTPException(
            503,
            "the library folder is not there, so there is nothing to reorganise. "
            "This is usually a drive or volume that did not mount - see "
            "docs/deployment.md. Nothing has been changed.",
        )
    return root


def _existing_folder_depth(parts: tuple[str, ...]) -> int:
    """How many leading segments of `parts` are already folders in the library
    (is_dir, since on Windows a device name stats as existing)."""
    path = _library_dir()
    for depth, part in enumerate(parts):
        path = path / part
        if not _is_dir(path):
            return depth
    return len(parts)


def _is_dir(path: Path) -> bool:
    # A name this filesystem cannot hold (ENAMETOOLONG) is not there.
    try:
        return path.is_dir()
    except OSError:
        return False


def _check_new_filename(parts: tuple[str, ...], name: str) -> None:
    """Apply the new-name rules to a destination file name, unless that file is
    already there (a replace, or a case-only rename)."""
    try:
        there = _library_dir().joinpath(*parts, name).is_file()
    except OSError:
        there = False
    if not there:
        _reject_device_name(name, "filename")
        _reject_long_new_name(name, "filename")


def _safe_parts(
    folder: str,
    field: str = "folder",
    *,
    existing: bool = False,
    kept_name: str | None = None,
    room_for_name: bool = True,
) -> tuple[str, ...]:
    """Split a client-supplied folder into segments, or refuse it (never sanitise).
    `existing` (a rename's source) skips the new-name rules; otherwise they apply
    from the first segment not yet a folder, except a last one equal to `kept_name`."""
    # Not stripped, which would disarm _reject_trailing. "" is the library root.
    raw = (folder or "").replace("\\", "/")
    # "a:b" isn't absolute; the segment rule refuses its ':'.
    if raw.startswith("/") or re.match(r"^[A-Za-z]:/", raw):
        raise HTTPException(422, f"{field} must be inside the library, not an absolute path")
    parts = tuple(p for p in raw.split("/") if p)
    for part in parts:
        if not _VALID_SEGMENT.match(part):
            raise HTTPException(
                422,
                f"{field} segment {part!r} is not a usable folder name - no separators, no "
                "'..', no control characters, and none of : < > \" | ? *",
            )
        _reject_trailing(part, field)
        _reject_overlong_name(part, field)
    if not existing:
        depth = _existing_folder_depth(parts)
        new = parts[depth:]
        if new and room_for_name:
            _reject_long_path(parts, field, room_for_name=True)
        if new and kept_name is not None and new[-1] == kept_name:
            new = new[:-1]
        for part in new:
            _reject_device_name(part, field)
            _reject_long_new_name(part, field)
    # After _reject_trailing: Windows would put ".fermata-trash." in the trash.
    # Without case for a destination, as on Windows and macOS.
    first = parts[0] if parts else ""
    into_trash = (first if existing else first.casefold()) == scanner.TRASH_DIR_NAME
    # The spelling misses a symlink, so a destination is also judged by where
    # it resolves, dangling links included.
    if not existing and not into_trash:
        into_trash = _is_trash_on_disk(_library_dir().joinpath(*parts))
    if into_trash:
        raise _trash_refused()
    return parts


def _trash_refused() -> HTTPException:
    return HTTPException(
        422,
        f"{scanner.TRASH_DIR_NAME} is Fermata's trash folder, not a place to put scores. "
        "Delete a score to send it there, and restore it to bring it back.",
    )


def _safe_filename(name: str) -> str:
    """A file name, refused unless its extension is in FILE_TYPES (another would
    hide the file from the scanner). New-name rules are _check_new_filename's."""
    # Not stripped, for the reason _safe_parts gives.
    cleaned = name or ""
    if not cleaned or not _VALID_SEGMENT.match(cleaned):
        raise HTTPException(
            422,
            "filename is not a usable file name - no folders, no '..', no control "
            "characters, and none of : < > \" | ? * (a ':' is not part of a name on "
            "Windows at all; it opens a hidden data stream on the file before it)",
        )
    _reject_trailing(cleaned, "filename")
    _reject_overlong_name(cleaned, "filename")
    suffix = Path(cleaned).suffix.lower()
    if suffix not in FILE_TYPES:
        raise HTTPException(
            422,
            f"filename must keep a score file extension ({', '.join(sorted(FILE_TYPES))}); "
            f"{suffix or 'no extension'} is not one Fermata can read",
        )
    return cleaned


def _resolve_in_library(rel: str) -> Path:
    """The absolute path for a library-relative one, refused unless it resolves
    inside the library (so a symlink out is refused)."""
    return _resolve_and_check(rel)[0]


def _resolve_and_check(rel: str) -> tuple[Path, Path]:
    """_resolve_in_library's check, returning (path as named, resolved path)."""
    root = _library_dir()
    candidate = root.joinpath(*PurePosixPath(rel).parts)
    try:
        resolved = Path(os.path.realpath(candidate))
        root_resolved = Path(os.path.realpath(root))
    except OSError as exc:  # pragma: no cover - realpath on a sane path
        raise HTTPException(
            422, f"that path cannot be used: {oserrors.describe(exc, root)}") from None
    if resolved != root_resolved and not resolved.is_relative_to(root_resolved):
        raise HTTPException(
            422,
            "that would put the file outside your library folder, which Fermata will not "
            "do. Nothing has been changed.",
        )
    return candidate, resolved


def _is_trash_on_disk(path: Path) -> bool:
    """Whether `path` resolves to the trash folder or inside it. Needn't exist,
    so a link to a trash folder not yet made still counts."""
    root = Path(os.path.realpath(_library_dir()))
    trash = scanner.trash_dir(_library_dir())
    try:
        first = Path(os.path.realpath(path)).relative_to(root).parts[:1]
    except ValueError:
        return False
    if not first:
        return False
    return first[0].casefold() == scanner.TRASH_DIR_NAME or _same_file(root / first[0], trash)


class WriteTarget(NamedTuple):
    path: Path
    """As named: what a rename writes to."""
    resolved: Path
    """Where the name leads: what a write through links reaches."""
    taken: bool
    """Anything there, a link that leads nowhere included."""


def resolve_write_target(
    rel: str, *, into_trash: bool = False, source: bool = False
) -> WriteTarget:
    """Where a write to `rel` lands, refused if it resolves outside the library
    or on the wrong side of the trash (inside only with `into_trash`). Every write
    of a person's file goes through this; `source` checks a file being moved."""
    named, resolved = _resolve_and_check(rel)
    in_trash = _is_trash_on_disk(resolved)
    if source and in_trash != into_trash:
        side = "inside" if in_trash else "outside"
        raise HTTPException(
            409,
            f"{rel} leads {side} Fermata's trash folder through a link, so the file there "
            "is not this score's. Fermata will not move or remove it. Nothing has been "
            "changed.",
        )
    if in_trash and not into_trash:
        raise _trash_refused()
    if into_trash and not in_trash:
        raise HTTPException(
            422,
            f"{rel} leads out of Fermata's trash folder through a link, so Fermata will "
            "not put a deleted score's file there. Nothing has been changed.",
        )
    return WriteTarget(named, resolved, os.path.lexists(named))


def _source_file(row) -> Path:
    """The score's file, checked to be on its side of the trash."""
    rel = row["path"]
    trashed = row["deleted_at"] is not None and scanner.in_trash(rel)
    return resolve_write_target(rel, into_trash=trashed, source=True).path


def _destination_for(row, folder: str | None, filename: str | None) -> str:
    """Where this score's file would end up, as a library-relative path."""
    current = PurePosixPath(row["path"])
    parts = (
        _safe_parts(folder, room_for_name=False) if folder is not None
        else current.parent.parts
    )
    name = _safe_filename(filename) if filename is not None else current.name
    if parts and parts[0] == "":  # PurePosixPath('a.pdf').parent is '.', not ''
        parts = ()
    parts = tuple(p for p in parts if p not in ("", "."))
    if filename is not None:
        _check_new_filename(parts, name)
    _reject_long_path((*parts, name), "folder" if folder is not None else "filename")
    return "/".join([*parts, name])


def _location_fields(rel: str) -> tuple[str | None, str | None]:
    """The collection and series for a path, re-derived after a move. Title and
    composer don't follow: they may have been corrected by hand."""
    meta = parse_path(rel)
    return meta.collection, meta.series


def _same_file(a: Path, b: Path) -> bool:
    """Whether two paths are one file on disk (two spellings, on a case-insensitive
    filesystem). False if either is missing."""
    try:
        return a.exists() and b.exists() and os.path.samefile(a, b)
    except OSError:
        return False


def _fs_refused(exc: OSError) -> HTTPException:
    """A filesystem refusal as a 422 carrying what the filesystem said."""
    return HTTPException(
        422, f"your filesystem would not accept that path: "
        f"{oserrors.describe(exc, _library_dir())}")


def _move_file_on_disk(src: Path, dest: Path) -> None:
    """Move one file, creating the folders above it, never overwriting (not
    os.replace). shutil.move is the EXDEV fallback only, as a copy overwrites."""
    if os.path.lexists(dest) and not _same_file(src, dest):
        raise HTTPException(409, f"there is already a file at {dest}")
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise _fs_refused(exc) from None
    try:
        src.rename(dest)
        return
    except FileExistsError:
        # Windows refuses an existing destination; POSIX replaces it silently,
        # hence the check above.
        raise HTTPException(409, f"there is already a file at {dest}") from None
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise _fs_refused(exc) from None
    # A nested mount. Re-checked, as the copy below would overwrite.
    if os.path.lexists(dest) and not _same_file(src, dest):
        raise HTTPException(409, f"there is already a file at {dest}")
    try:
        shutil.move(str(src), str(dest))
    except OSError as exc:
        raise _fs_refused(exc) from None


_MOVE_CHANGED_ADVICE = "Scan the library so Fermata re-reads it, then move the score again."

# Scans skip the trash, so "scan and try again" can't help a restore.
_RESTORE_CHANGED_ADVICE = (
    "The file in the trash is not the one this score was deleted with - check it: put the "
    "original back in the trash folder and restore again, or, if this score is not worth "
    "keeping, delete it for good."
)


def _relink_moved_file(conn, row, dest_rel: str, advice: str = _MOVE_CHANGED_ADVICE) -> None:
    """Point the score row at its moved file, or 409 if the hash no longer
    matches (the file changed between listing and moving)."""
    dest = _resolve_in_library(dest_rel)
    moved_hash = scanner.hash_file(dest)
    if moved_hash != row["hash"]:
        raise HTTPException(
            409,
            "the file's contents are not the ones Fermata recorded for this score, so it "
            "stopped rather than attach this score's practice history and transcription to "
            f"different music. Nothing was changed. {advice}",
        )
    stat = dest.stat()
    _repoint_row(conn, row["id"], dest_rel, stat.st_size, stat.st_mtime)


def _repoint_row(conn, score_id: int, dest_rel: str, size=None, mtime=None) -> None:
    """Set a score's path and derived collection/series; `size` and `mtime`
    are omitted for a missing score, keeping the last true ones."""
    collection, series = _location_fields(dest_rel)
    fields = {"path": dest_rel, "collection": collection, "series": series}
    if size is not None:
        fields["size"], fields["mtime"] = size, mtime
    sets = ", ".join(f"{k} = ?" for k in fields)
    conn.execute(f"UPDATE scores SET {sets} WHERE id = ?", [*fields.values(), score_id])


def _plan_line(row, dest_rel: str, status: str, reason: str | None = None) -> dict:
    return {
        "score_id": row["id"],
        "title": row["title"],
        "from_path": row["path"],
        "to_path": dest_rel,
        "status": status,
        "reason": reason,
    }


def _plan_move(conn, row, dest_rel: str, claimed: set[str]) -> dict:
    """One line of a move plan. `claimed` holds earlier lines' destinations, so
    two same-named files moving to one folder are blocked."""
    if row["deleted_at"] is not None:
        # First: only a restore may take a file out of the trash.
        return _plan_line(
            row,
            dest_rel,
            "blocked",
            "that score is in the trash. Put it back from there first, and then move it.",
        )
    if dest_rel == row["path"]:
        return _plan_line(row, dest_rel, "unchanged")
    if row["missing_since"] is not None:
        return _plan_line(
            row,
            dest_rel,
            "blocked",
            "Fermata cannot find this score's file, so there is nothing to move. Put the "
            "file back and scan, or delete the score if it is really gone.",
        )
    source = _source_file(row)
    if not source.is_file():
        return _plan_line(
            row,
            dest_rel,
            "blocked",
            "this score's file is not where Fermata last saw it - scan the library and "
            "try again.",
        )
    if dest_rel in claimed:
        return _plan_line(
            row,
            dest_rel,
            "blocked",
            "another score in this same move would be put at that exact path, and Fermata "
            "will not overwrite one of your files with another. Rename one of them first.",
        )
    taken = conn.execute(
        "SELECT id, title FROM scores WHERE path = ? AND id != ?", (dest_rel, row["id"])
    ).fetchone()
    if taken is not None:
        return _plan_line(
            row, dest_rel, "blocked", f"{taken['title']} is already at that path"
        )
    # _same_file lets a case-only rename work on case-insensitive filesystems,
    # where the file in the way is this score's own.
    target = resolve_write_target(dest_rel)
    if target.taken and not _same_file(source, target.path):
        return _plan_line(
            row, dest_rel, "blocked", "there is already a file at that path"
        )
    claimed.add(dest_rel)
    return _plan_line(row, dest_rel, "move")


def _apply_plan(conn, plan: list[dict]) -> None:
    """Carry out every 'move' line, or none: any blocked line refuses the batch,
    and a failure part way puts back the moves made (the caller rolls back rows)."""
    blocked = [line for line in plan if line["status"] == "blocked"]
    if blocked:
        raise HTTPException(
            409,
            "nothing was moved. "
            + " ".join(f"{line['title']}: {line['reason']}" for line in blocked),
        )
    done: list[tuple[Path, Path]] = []
    try:
        for line in plan:
            if line["status"] != "move":
                continue
            row = _score_row(conn, line["score_id"])
            source = _source_file(row)
            dest = resolve_write_target(line["to_path"]).path
            _move_file_on_disk(source, dest)
            done.append((source, dest))
            _relink_moved_file(conn, row, line["to_path"])
    except Exception:
        for source, dest in reversed(done):
            try:
                dest.rename(source)
            except OSError:  # pragma: no cover - the filesystem refusing twice
                log.error(
                    "couldn't put %s back at %s after a failed move - the file is at the "
                    "new path and the database has been rolled back, so a scan will "
                    "re-link it",
                    dest,
                    source,
                )
        raise


def _free_path(rel: str, conn=None, exclude_id: int | None = None) -> str:
    """`rel`, or the first numbered variant nothing occupies, on disk or in the
    database (a missing score names a path with no file)."""
    stem, suffix = PurePosixPath(rel).stem, PurePosixPath(rel).suffix
    candidate = PurePosixPath(rel)

    def taken(path: str) -> bool:
        # lexists: a link that leads nowhere is not a free name.
        if os.path.lexists(_resolve_in_library(path)):
            return True
        if conn is None:
            return False
        row = conn.execute(
            "SELECT id FROM scores WHERE path = ? AND id IS NOT ?", (path, exclude_id)
        ).fetchone()
        return row is not None

    for attempt in range(1, 1000):
        if not taken(str(candidate)):
            return str(candidate)
        candidate = candidate.with_name(f"{stem} ({attempt}){suffix}")
    raise HTTPException(409, f"nothing could be put back at {rel} - a thousand names were taken")


def _tidy_trash_folder(rel: str) -> None:
    """Remove a per-score trash folder if empty; failure is ignored."""
    parts = PurePosixPath(rel).parts
    if len(parts) < 2 or parts[0] != scanner.TRASH_DIR_NAME:
        return
    try:
        _resolve_in_library("/".join(parts[:2])).rmdir()
    except OSError:
        pass


def with_stranded_file(reason: str, exc: BaseException) -> str:
    """`reason`, plus where the file is if the failed delete behind `exc`
    couldn't put it back."""
    stranded = getattr(exc, "fermata_stranded", None)
    if stranded is None:
        return reason
    trash_rel, home = stranded
    return (
        f"{reason.rstrip('.')}. Its file couldn't be put back: it is at {trash_rel}, "
        f"while the score still names {home}."
    )


def _attached_counts(conn, score_id: int) -> dict:
    """How much of the person's work hangs off this score, returned with a delete."""
    one = lambda sql: conn.execute(sql, (score_id,)).fetchone()[0]
    return {
        "practice_sessions": one(
            "SELECT COUNT(*) FROM practice_sessions WHERE score_id = ?"
        ),
        "goals": one("SELECT COUNT(*) FROM practice_goals WHERE score_id = ?"),
        "tags": one("SELECT COUNT(*) FROM score_tags WHERE score_id = ?"),
        "transcriptions": one("SELECT COUNT(*) FROM transcriptions WHERE score_id = ?"),
    }


def _trash_row(conn, row) -> dict:
    """Move one live score's file to the trash and mark its row deleted, ending
    the caller's transaction; a failure before that puts the file back.
    Returns DELETE /api/scores/{id}'s receipt."""
    score_id = row["id"]
    kept = _attached_counts(conn, score_id)
    name = PurePosixPath(row["path"]).name
    # The score id in the path keeps two same-named deletions apart.
    trash_rel = f"{scanner.TRASH_DIR_NAME}/{score_id}/{name}"
    trash_rel = _free_path(trash_rel, conn, exclude_id=score_id)
    source = _source_file(row)
    dest = resolve_write_target(trash_rel, into_trash=True).path
    file_moved = source.is_file()
    if file_moved:
        _move_file_on_disk(source, dest)
    try:
        # With no file to move, missing_since is kept, so a restore still flags it.
        conn.execute(
            """UPDATE scores
                  SET path = ?, deleted_from = ?, deleted_at = datetime('now'),
                      missing_since = ?
                WHERE id = ?""",
            (
                trash_rel,
                row["path"],
                None if file_moved else (row["missing_since"] or _now(conn)),
                score_id,
            ),
        )
        # The library shrank on purpose: lower the loss guard's mark.
        scanner.record_deliberate_shrink(conn)
        # Inside the guard: a full disk shows up here and must put the file back.
        conn.commit()
    except Exception as exc:
        # The row rolls back, so the file goes back to the path it names.
        if file_moved:
            try:
                _move_file_on_disk(dest, source)
                _tidy_trash_folder(trash_rel)
            except Exception:
                log.error(
                    "couldn't put %s back at %s after a failed delete - the file is in "
                    "the trash folder and the score row still names its old path",
                    dest,
                    source,
                )
                # Carried on the error so a caller can say where the file is.
                exc.fermata_stranded = (trash_rel, row["path"])
        raise
    return {
        "deleted": score_id,
        "title": row["title"],
        "deleted_from": row["path"],
        "trashed_to": trash_rel if file_moved else None,
        "file_moved": file_moved,
        "practice_sessions_kept": kept["practice_sessions"],
        "goals_kept": kept["goals"],
        "tags_kept": kept["tags"],
        "transcriptions_kept": kept["transcriptions"],
    }
