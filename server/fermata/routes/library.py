"""The library's files: scanning, uploading, and moving, renaming, deleting
and restoring scores. The file operations themselves are in library_ops.py."""

import logging
import os
import sqlite3
from pathlib import Path, PurePosixPath

from fastapi import APIRouter, HTTPException, UploadFile

from .. import library_ops, oserrors, scanner
from ..api_models import (
    FolderCreateOut,
    FolderIn,
    FolderOut,
    FolderRenameIn,
    FolderRenameOut,
    LibraryMoveIn,
    LibraryMoveOut,
    LibraryTrashIn,
    LibraryTrashOut,
    ScanAcknowledgement,
    ScanStatusOut,
    ScanTriggerOut,
    ScoreDeleteOut,
    ScoreMoveIn,
    ScoreMoveOut,
    ScoreOut,
    ScorePurgeOut,
    ScoreRestoreOut,
    UploadOut,
)
from ..config import FILE_TYPES
from ..db import connect, write_tx
from ..library_ops import (
    _RESTORE_CHANGED_ADVICE,
    _apply_plan,
    _attached_counts,
    _check_new_filename,
    _destination_for,
    _free_path,
    _fs_refused,
    _is_trash_on_disk,
    _library_dir,
    _plan_line,
    _plan_move,
    _reject_long_path,
    _relink_moved_file,
    _repoint_row,
    _require_library,
    _resolve_in_library,
    _safe_filename,
    _safe_parts,
    _same_file,
    _tidy_trash_folder,
    _trash_row,
    _write_upload,
)
from ..rows import _now, _score_row
from ..thumbs import remove_thumb
from ._common import TAG_LIBRARY, TAG_SCAN, RowId, _busy, _prune_unused_tags, _with_tags

router = APIRouter(prefix="/api")
log = logging.getLogger("fermata.api")


@router.post("/scan", tags=[TAG_SCAN], response_model=ScanTriggerOut)
def trigger_scan():
    """Start a library scan if one is not already running, and return the
    status left behind by whichever pass is now current."""
    started = scanner.start_scan()
    return {"started": started, **scanner.scan_status()}


@router.get("/scan/status", tags=[TAG_SCAN], response_model=ScanStatusOut)
def get_scan_status():
    """Where the most recent (or currently running) scan stands."""
    return scanner.scan_status()


@router.post("/scan/acknowledge", tags=[TAG_SCAN], response_model=ScanTriggerOut)
def acknowledge_scan(body: ScanAcknowledgement):
    """Confirm that a refused scan was meant, and run it. If the library changed
    since, the scan refuses again with the new figures."""
    status = scanner.scan_status()
    if not status["refused"] or not status["acknowledge_token"]:
        raise HTTPException(409, "there is no refused scan to acknowledge")
    if body.token != status["acknowledge_token"]:
        raise HTTPException(
            409,
            "that acknowledgement is for a different set of missing files than the one "
            "Fermata is now looking at - re-read the current scan status and confirm that",
        )
    started = scanner.start_scan(acknowledge=body.token)
    return {"started": started, **scanner.scan_status()}


@router.post("/upload", tags=[TAG_LIBRARY], response_model=UploadOut)
def upload(file: UploadFile, folder: str = "Uploads", replace: bool = False):
    """Save a file into the library under `folder` (created if needed) and scan for
    it. Names follow a move's rules (`422` otherwise). An existing file is a `409`
    unless `replace=true`; it is only replaced once the new bytes are fully written."""
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in FILE_TYPES:
        raise HTTPException(422, f"unsupported file type {suffix!r}")
    # Some clients send the whole path the file had on their own machine.
    name = _safe_filename((file.filename or "").replace("\\", "/").rsplit("/", 1)[-1])
    parts = _safe_parts(folder, room_for_name=False)
    _check_new_filename(parts, name)
    # The bytes go to a temporary file beside it first, which needs room too.
    for written in (name, library_ops.UPLOAD_TEMP_NAME_SAMPLE):
        _reject_long_path((*parts, written), "folder")
    # Never create the root: a missing one is usually an unmounted drive.
    library = _library_dir()
    if not library.is_dir():
        raise HTTPException(
            503,
            "the library folder is not there, so there is nowhere to put "
            "this file. Fermata does not create it - a missing library folder is usually a "
            "drive or volume that did not mount, and creating an empty one would hide "
            "that. See docs/deployment.md.",
        )
    rel = "/".join([*parts, name])
    # Written through any symlink, so a link stays a link.
    write = library_ops.resolve_write_target(rel)
    target, existed = write.resolved, write.taken
    if existed and not target.exists():
        raise HTTPException(
            409,
            f"{rel} is a link to something that is not there, so Fermata will not write "
            "through it. Remove the link or choose a different name.",
        )
    if existed and not replace:
        raise HTTPException(
            409,
            f"there is already a file at {rel} - resend the upload with replace=true to "
            "replace it, or choose a different name",
        )
    # The rename below would replace a read-only file without asking, where
    # writing into it would have been refused.
    if existed and not os.access(target, os.W_OK):
        raise HTTPException(
            422,
            f"the file at {rel} is read-only, so Fermata will not replace it. Make it "
            "writable first, or choose a different name.",
        )
    # Folders are created only now, and removed again if the write fails, so a
    # refused upload leaves no trace.
    made: list[Path] = []
    try:
        library_ops._make_parents(target, made)
        _write_upload(file.file, target, replacing=existed)
    except BaseException as exc:
        library_ops._undo_writes(made)
        if isinstance(exc, OSError):
            raise _fs_refused(exc) from None
        raise
    scanner.start_scan()
    return {"saved": rel, "replaced": existed}


# Caps the move dialog's folder list for deep trees.
MAX_FOLDER_DEPTH = 8


@router.post("/scores/{score_id}/move", tags=[TAG_LIBRARY], response_model=ScoreMoveOut)
def move_score(score_id: RowId, body: ScoreMoveIn):
    """Move or rename one score's file within the library, keeping its row and history.
    The title is left alone; `collection` and `series` follow the path. `filename`
    must keep a readable extension; `dry_run` only answers with the plan."""
    _require_library()
    if body.folder is None and body.filename is None:
        raise HTTPException(422, "give a folder to move into, a filename to rename to, or both")
    try:
        with scanner.hold_library_still():
            with write_tx() as conn:
                row = _score_row(conn, score_id)
                dest_rel = _destination_for(row, body.folder, body.filename)
                _resolve_in_library(dest_rel)
                plan = [_plan_move(conn, row, dest_rel, set())]
                if not body.dry_run:
                    _apply_plan(conn, plan)
    except scanner.LibraryBusy as exc:
        raise _busy(exc) from None
    conn = connect()
    return {
        "dry_run": body.dry_run,
        "applied": not body.dry_run,
        "moves": plan,
        "score": _with_tags(conn, [_score_row(conn, score_id)])[0],
    }


@router.get("/library/folders", tags=[TAG_LIBRARY], response_model=list[FolderOut])
def list_folders():
    """Every folder on disk in the library, empty ones included; dot-folders are left out."""
    root = _require_library()
    conn = connect()
    counts: dict[str, int] = {}
    for r in conn.execute("SELECT path FROM scores WHERE deleted_at IS NULL"):
        parent = PurePosixPath(r["path"]).parent
        key = "" if str(parent) == "." else str(parent)
        counts[key] = counts.get(key, 0) + 1
    folders = [
        {
            "path": "",
            "name": "Library root",
            "depth": 0,
            "score_count": counts.get("", 0),
        }
    ]
    for path in sorted(root.rglob("*")):
        if not path.is_dir():
            continue
        rel = path.relative_to(root).as_posix()
        parts = PurePosixPath(rel).parts
        if len(parts) > MAX_FOLDER_DEPTH or any(p.startswith(".") for p in parts):
            continue
        folders.append(
            {
                "path": rel,
                "name": parts[-1],
                "depth": len(parts),
                "score_count": counts.get(rel, 0),
            }
        )
    return folders


@router.post("/library/folders", tags=[TAG_LIBRARY], response_model=FolderCreateOut)
def create_folder(body: FolderIn):
    """Create a folder in the library; one that already exists is not an error."""
    _require_library()
    parts = _safe_parts(body.path, "path")
    if not parts:
        raise HTTPException(422, "give a folder name")
    rel = "/".join(parts)
    target = _resolve_in_library(rel)
    existed = target.is_dir()
    if target.exists() and not existed:
        raise HTTPException(409, f"{rel} is a file, not a folder")
    try:
        target.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        # Filesystems refuse names the segment rules can't predict (Windows'
        # CON, NUL, trailing dots) or are full or read-only: say what it said.
        raise HTTPException(
            422, "your filesystem would not take that folder name: "
            f"{oserrors.describe(exc, _library_dir())}") from None
    return {"created": rel, "existed": existed}


@router.post("/library/move", tags=[TAG_LIBRARY], response_model=LibraryMoveOut)
def move_scores(body: LibraryMoveIn):
    """Move several scores into one folder, keeping their file names. A dry run unless
    `dry_run` is false; if any line is blocked, nothing moves."""
    _require_library()
    parts = _safe_parts(body.folder, room_for_name=False)
    folder = "/".join(parts)
    try:
        with scanner.hold_library_still():
            with write_tx() as conn:
                plan: list[dict] = []
                claimed: set[str] = set()
                for score_id in body.score_ids:
                    row = _score_row(conn, score_id)
                    dest_rel = "/".join([*parts, PurePosixPath(row["path"]).name])
                    _reject_long_path(PurePosixPath(dest_rel).parts, "folder")
                    _resolve_in_library(dest_rel)
                    plan.append(_plan_move(conn, row, dest_rel, claimed))
                if not body.dry_run:
                    _apply_plan(conn, plan)
    except scanner.LibraryBusy as exc:
        raise _busy(exc) from None
    return {
        "dry_run": body.dry_run,
        "applied": not body.dry_run,
        "folder": folder,
        "moves": plan,
        "moved": sum(1 for line in plan if line["status"] == "move"),
        "unchanged": sum(1 for line in plan if line["status"] == "unchanged"),
        "blocked": sum(1 for line in plan if line["status"] == "blocked"),
    }


@router.post("/library/folders/rename", tags=[TAG_LIBRARY], response_model=FolderRenameOut)
def rename_folder(body: FolderRenameIn):
    """Rename or move a folder with everything in it, re-pointing its scores. A dry run
    unless `dry_run` is false."""
    _require_library()
    from_parts = _safe_parts(body.from_path, "from_path", existing=True)
    to_parts = _safe_parts(
        body.to_path, "to_path", kept_name=from_parts[-1] if from_parts else None
    )
    if not from_parts or not to_parts:
        raise HTTPException(422, "give both the folder to rename and its new path")
    from_rel, to_rel = "/".join(from_parts), "/".join(to_parts)
    if to_rel == from_rel:
        raise HTTPException(422, "the new path is the same as the old one")
    if to_parts[: len(from_parts)] == from_parts:
        raise HTTPException(422, "a folder cannot be moved inside itself")
    source = _resolve_in_library(from_rel)
    if not library_ops._is_dir(source):
        raise HTTPException(404, f"there is no folder {from_rel} in your library")
    # Asked of the filesystem: on Windows and macOS ".Fermata-Trash" or a symlink
    # would reach the real trash.
    if _is_trash_on_disk(source):
        raise HTTPException(
            422,
            f"{from_rel} is Fermata's trash folder, which is not renamed by hand. Delete "
            "and restore scores to move them in and out of it.",
        )
    # On a case-insensitive filesystem a capitalisation fix renames a folder
    # onto itself; ask the filesystem whether the target is the same directory.
    write = library_ops.resolve_write_target(to_rel)
    dest = write.path
    if write.taken and not _same_file(source, dest):
        raise HTTPException(409, f"{to_rel} already exists")
    prefix = from_rel + "/"
    try:
        with scanner.hold_library_still():
            with write_tx() as conn:
                # `_` is a LIKE wildcard, so escape it; startswith() decides.
                pattern = prefix.replace("\\", r"\\").replace("%", r"\%").replace("_", r"\_")
                rows = [
                    r
                    for r in conn.execute(
                        "SELECT * FROM scores WHERE deleted_at IS NULL"
                        " AND path LIKE ? ESCAPE '\\' ORDER BY path",
                        (pattern + "%",),
                    ).fetchall()
                    if r["path"].startswith(prefix)
                ]
                plan = []
                for r in rows:
                    dest_rel = to_rel + "/" + r["path"][len(prefix):]
                    # Checked before anything moves: a renamed folder can take
                    # the deepest score in it past PATH_MAX.
                    _reject_long_path(PurePosixPath(dest_rel).parts, "to_path")
                    # A missing score's row can hold the path (UNIQUE) with no file there.
                    taken = conn.execute(
                        "SELECT title FROM scores WHERE path = ? AND id != ?",
                        (dest_rel, r["id"]),
                    ).fetchone()
                    plan.append(
                        _plan_line(
                            r,
                            dest_rel,
                            "blocked" if taken else "move",
                            f"{taken['title']} is already at that path" if taken else None,
                        )
                    )
                blocked = [line for line in plan if line["status"] == "blocked"]
                if blocked:
                    raise HTTPException(
                        409,
                        "nothing was moved. "
                        + " ".join(f"{line['title']}: {line['reason']}" for line in blocked),
                    )
                if not body.dry_run:
                    dest = library_ops.resolve_write_target(to_rel).path
                    try:
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        source.rename(dest)
                    except OSError as exc:
                        raise _fs_refused(exc) from None
                    try:
                        for line in plan:
                            row = _score_row(conn, line["score_id"])
                            if row["missing_since"] is not None:
                                # A missing file still follows the rename;
                                # there's nothing to hash, so just re-point.
                                _repoint_row(conn, row["id"], line["to_path"])
                            else:
                                _relink_moved_file(conn, row, line["to_path"])
                    except Exception as exc:
                        dest.rename(source)
                        if isinstance(exc, OSError):
                            raise _fs_refused(exc) from None
                        raise
    except scanner.LibraryBusy as exc:
        raise _busy(exc) from None
    return {
        "dry_run": body.dry_run,
        "applied": not body.dry_run,
        "from_path": from_rel,
        "to_path": to_rel,
        "moves": plan,
        "moved": len(plan),
    }


@router.delete("/scores/{score_id}", tags=[TAG_LIBRARY], response_model=ScoreDeleteOut)
def delete_score(score_id: RowId):
    """Move a score to the trash, keeping its history; nothing is destroyed. POST
    /api/trash/{id}/restore puts it back; DELETE /api/trash/{id} destroys it."""
    _require_library()
    try:
        with scanner.hold_library_still():
            with write_tx() as conn:
                row = _score_row(conn, score_id)
                if row["deleted_at"] is not None:
                    raise HTTPException(409, "that score is already in the trash")
                receipt = _trash_row(conn, row)
    except scanner.LibraryBusy as exc:
        raise _busy(exc) from None
    except (HTTPException, OSError, sqlite3.Error) as exc:
        # Reworded only when the file was left in the trash, the one failure a
        # person has to put right.
        if getattr(exc, "fermata_stranded", None) is None:
            raise
        status = exc.status_code if isinstance(exc, HTTPException) else 500
        raise HTTPException(status, _trash_failure_reason(exc)) from exc
    return receipt


def _is_lock_timeout(exc: sqlite3.Error) -> bool:
    """Did SQLite give up waiting for another writer's lock?"""
    name = getattr(exc, "sqlite_errorname", "") or ""
    return name.startswith(("SQLITE_BUSY", "SQLITE_LOCKED")) or "locked" in str(exc)


def _trash_failure_reason(exc: Exception) -> str:
    """Why trashing one score failed, and where its file is if it could not
    be put back."""
    if isinstance(exc, HTTPException):
        reason = str(exc.detail)
    elif isinstance(exc, OSError):
        # The filesystem refused even a stat (a permission error, say).
        reason = f"the file couldn't be reached: {oserrors.describe(exc, _library_dir())}"
    else:
        reason = f"the database refused it: {exc}"
    return library_ops.with_stranded_file(reason, exc)


def _trash_line(score_id: int) -> dict:
    """Trash one score of a batch in its own transaction; a lock timeout is raised,
    so the batch can stop asking."""
    line = {"score_id": score_id, "title": None, "reason": None, "receipt": None}
    try:
        with write_tx() as conn:
            row = conn.execute("SELECT * FROM scores WHERE id = ?", (score_id,)).fetchone()
            if row is None:
                return {**line, "status": "not_found", "reason": "score not found"}
            line["title"] = row["title"]
            if row["deleted_at"] is not None:
                return {**line, "status": "already_in_trash", "reason": "already in the trash"}
            receipt = _trash_row(conn, row)
    except (HTTPException, OSError, sqlite3.Error) as exc:
        if isinstance(exc, sqlite3.Error) and _is_lock_timeout(exc):
            raise
        # Fails this score only; earlier ones are committed.
        return {**line, "status": "failed", "reason": _trash_failure_reason(exc)}
    return {**line, "status": "trashed", "receipt": receipt}


@router.post("/library/trash", tags=[TAG_LIBRARY], response_model=LibraryTrashOut)
def trash_scores(body: LibraryTrashIn):
    """Move several scores to the trash, each on its own, with a line per id. A
    running scan is a 409 before anything is touched; resending the ids retries
    only what is left."""
    _require_library()
    results = []
    try:
        with scanner.hold_library_still():
            locked = None
            # One line per score, in the order asked, even if an id repeats.
            for score_id in dict.fromkeys(body.score_ids):
                if locked is None:
                    try:
                        results.append(_trash_line(score_id))
                        continue
                    except sqlite3.Error as exc:
                        locked = exc
                        reason = library_ops.with_stranded_file(
                            f"the database stayed locked by something else ({exc}), so "
                            "this and the rest of the selection were not tried - try again "
                            "in a moment",
                            exc,
                        )
                else:
                    reason = "not tried, because the database was locked - try again in a moment"
                results.append(
                    {
                        "score_id": score_id,
                        "status": "failed",
                        "title": None,
                        "reason": reason,
                        "receipt": None,
                    }
                )
    except scanner.LibraryBusy as exc:
        raise _busy(exc) from None
    return {
        "results": results,
        "trashed": sum(1 for line in results if line["status"] == "trashed"),
        "failed": sum(1 for line in results if line["status"] == "failed"),
    }


def _deleted_row(conn, score_id: int):
    row = _score_row(conn, score_id)
    if row["deleted_at"] is None:
        raise HTTPException(404, "that score is not in the trash")
    return row


@router.get("/trash", tags=[TAG_LIBRARY], response_model=list[ScoreOut])
def list_trash():
    """Scores in the trash, most recently deleted first."""
    conn = connect()
    rows = conn.execute(
        "SELECT * FROM scores WHERE deleted_at IS NOT NULL ORDER BY deleted_at DESC, id DESC"
    ).fetchall()
    return _with_tags(conn, rows)


@router.post("/trash/{score_id}/restore", tags=[TAG_LIBRARY], response_model=ScoreRestoreOut)
def restore_score(score_id: RowId):
    """Put a deleted score back where it came from, or beside it under a numbered
    name if the path is taken. With no file in the trash it comes back marked missing."""
    _require_library()
    try:
        with scanner.hold_library_still():
            with write_tx() as conn:
                row = _deleted_row(conn, score_id)
                came_from = row["deleted_from"] or row["path"]
                target = _free_path(came_from, conn, exclude_id=score_id)
                # Refused before the move: a folder replaced by a link into the
                # trash would put the file back in it.
                write = library_ops.resolve_write_target(target)
                source = library_ops._source_file(row)
                file_restored = source.is_file()
                conn.execute(
                    "UPDATE scores SET deleted_at = NULL, deleted_from = NULL WHERE id = ?",
                    (score_id,),
                )
                if not file_restored:
                    _repoint_row(conn, score_id, target)
                    conn.execute(
                        "UPDATE scores SET missing_since = ? WHERE id = ? "
                        "AND missing_since IS NULL",
                        (_now(conn), score_id),
                    )
                else:
                    # Through the module, so every file move uses one binding.
                    library_ops._move_file_on_disk(source, write.path)
                    # write_tx rolls back only the database, so move the file back too.
                    try:
                        _relink_moved_file(conn, row, target, _RESTORE_CHANGED_ADVICE)
                    except Exception:
                        try:
                            _resolve_in_library(target).rename(source)
                        except OSError:  # pragma: no cover - refused twice
                            log.error(
                                "couldn't put %s back in the trash at %s after a refused "
                                "restore - the file is at the new path and the database has "
                                "been rolled back",
                                target,
                                row["path"],
                            )
                        raise
                    _tidy_trash_folder(row["path"])
    except scanner.LibraryBusy as exc:
        raise _busy(exc) from None
    conn = connect()
    return {
        "restored": score_id,
        "restored_from": came_from,
        "restored_to": target,
        "file_restored": file_restored,
        "score": _with_tags(conn, [_score_row(conn, score_id)])[0],
    }


@router.delete("/trash/{score_id}", tags=[TAG_LIBRARY], response_model=ScorePurgeOut)
def purge_score(score_id: RowId):
    """Destroy a score in the trash: its file, row, tags and transcriptions. Practice
    sessions and goals that named it are kept, with no piece named."""
    _require_library()
    try:
        with scanner.hold_library_still():
            with write_tx() as conn:
                row = _deleted_row(conn, score_id)
                counts = _attached_counts(conn, score_id)
                removed = None
                # Unlink only a file in Fermata's own trash folder, by name and
                # on disk: this step can't be undone.
                in_trash = scanner.in_trash(row["path"])
                path = library_ops._source_file(row) if in_trash else None
                if path is not None and path.is_file():
                    path.unlink()
                    removed = row["path"]
                    _tidy_trash_folder(row["path"])
                conn.execute("DELETE FROM scores WHERE id = ?", (score_id,))
                # The delete cascaded to its tag links.
                _prune_unused_tags(conn)
                scanner.record_deliberate_shrink(conn)
                title = row["title"]
                # Thumbnails are cached per hash, so a copy elsewhere in the
                # library (or the trash) still needs this one.
                thumb_unused = (
                    conn.execute(
                        "SELECT 1 FROM scores WHERE hash = ?", (row["hash"],)
                    ).fetchone()
                    is None
                )
            # After the commit, so a rollback can't leave a row without its
            # thumbnail.
            if thumb_unused:
                remove_thumb(row["hash"])
    except scanner.LibraryBusy as exc:
        raise _busy(exc) from None
    return {
        "deleted": score_id,
        "title": title,
        "file_deleted": removed,
        "tags_destroyed": counts["tags"],
        "transcriptions_destroyed": counts["transcriptions"],
        "practice_sessions_kept": counts["practice_sessions"],
        "goals_kept": counts["goals"],
    }
