import hashlib
import logging
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from . import oserrors, transcribe_batch
from .config import FILE_TYPES, LIBRARY_DIR
from .content_hash import hash_file
from .db import DEFAULT_OWNER, connect
from .metadata import musicxml_info, parse_path
from .thumbs import generate_pdf_thumb, pdf_info, remove_thumb
from .wording import plural

# Scans run unattended (one on every boot), so what they decide is logged.
log = logging.getLogger("fermata.scanner")

_state = {
    "scanning": False,
    "total": 0,
    "processed": 0,
    "added": 0,
    "updated": 0,
    # Rows this pass marked missing; nothing deletes a row on a walk's say-so.
    "missing": 0,
    # Files back at their old path; a hash relink counts as an update.
    "restored": 0,
    # Marked missing and added in one pass: moves the relink couldn't match.
    "unmatched_moves": 0,
    # `refused_reason` is shown as is; `unmatched_paths` is capped
    # (`unmatched_count` is the total); POST /scan/acknowledge takes the token.
    "refused": False,
    "refused_reason": None,
    "unmatched_paths": [],
    "unmatched_count": 0,
    "acknowledge_token": None,
    "errors": 0,
    "last_error": None,
    "started_at": None,
    "finished_at": None,
    # Whether the chain's last pass started its bulk transcription (#190); None
    # until then, reset by every pass.
    "transcribe_batch_started": None,
    "transcribe_batch_note": None,
}
_state_lock = threading.Lock()

# Rows the whole chain of passes added, for one bulk transcription at its end
# (#190). Kept outside `_state`, which each pass resets.
_chain_added_ids: list[int] = []

# Bumped per chain, so _finish_scan_chain's late status write can tell a newer
# chain has started (#190).
_scan_generation = 0

# Inside the library root so a delete is a rename on one filesystem (#56).
TRASH_DIR_NAME = ".fermata-trash"

# True while a move, rename, delete or restore is being applied. A scan works
# from a directory listing taken at its start, so one landing mid-scan would mark
# a present file missing: only one of these runs at a time (#56).
_mutating = False

# Set when start_scan() is declined, so one more pass runs afterwards (#110).
# A flag, not a queue: that pass sees everything that arrived meanwhile.
_rescan_pending = False


class LibraryBusy(RuntimeError):
    """Something else is reconciling the library; raised rather than waited out."""


@contextmanager
def hold_library_still():
    """Hold the library still for one change; raises LibraryBusy if it is busy.
    start_scan declines while this is held. See `_mutating`."""
    global _mutating
    with _state_lock:
        if _state["scanning"]:
            raise LibraryBusy(
                "a library scan is running, so Fermata will not move or delete anything "
                "just now - a scan decides what to write from a listing taken when it "
                "started, and a file moving underneath it would read as a file that went "
                "missing. Wait for the scan to finish and try again."
            )
        if _mutating:
            raise LibraryBusy(
                "another change to the library is being applied right now. Wait for it to "
                "finish and try again."
            )
        _mutating = True
    try:
        yield
    finally:
        with _state_lock:
            _mutating = False
        # A scan declined meanwhile (an upload mid-move, say) runs now.
        _run_pending_rescan()


def trash_dir(root: Path | None = None) -> Path:
    """The trash folder for a library root (default LIBRARY_DIR, read at call time)."""
    return (root if root is not None else LIBRARY_DIR) / TRASH_DIR_NAME


def in_trash(rel: str) -> bool:
    """Is this library-relative path inside the trash folder?"""
    parts = Path(rel.replace("\\", "/")).parts
    return bool(parts) and parts[0] == TRASH_DIR_NAME


def _library_files(root: Path) -> list[Path]:
    """Every score file in the library, trash excluded (so a relink can't revive a deleted score)."""
    return [
        p
        for p in root.rglob("*")
        if p.is_file()
        and p.suffix.lower() in FILE_TYPES
        and not in_trash(p.relative_to(root).as_posix())
    ]


# A broken mount fabricates absences, so a scan refuses when what remains is at
# most LOSS_FRACTION of the high-water mark (not the current count, so a
# flapping mount can't shrink it step by step). Off below LOSS_FLOOR scores.
LOSS_FRACTION = 0.5
LOSS_FLOOR = 10

# The most scores ever present at once, in the settings table; routes/settings.py
# hides it, since it isn't in SETTINGS_DEFAULTS.
HIGH_WATER_KEY = "library_high_water"

# How many unmatched paths a refusal lists; `unmatched_count` has the total.
UNMATCHED_SAMPLE = 20


def scan_status() -> dict:
    with _state_lock:
        return dict(_state)


def _read_high_water(conn) -> int:
    row = conn.execute(
        "SELECT value FROM settings WHERE owner = ? AND key = ?",
        (DEFAULT_OWNER, HIGH_WATER_KEY),
    ).fetchone()
    if row is None:
        return 0
    try:
        return int(row["value"])
    except (TypeError, ValueError):
        # Fail open (no mark yet) rather than block startup over a counter.
        return 0


def _write_high_water(conn, value: int) -> None:
    conn.execute(
        """INSERT INTO settings(owner, key, value) VALUES (?, ?, ?)
           ON CONFLICT(owner, key) DO UPDATE SET value = excluded.value""",
        (DEFAULT_OWNER, HIGH_WATER_KEY, str(value)),
    )


def _acknowledge_token(unmatched_paths) -> str:
    """A stable name for this set of unmatched paths, so an acknowledgement can't
    be replayed against a different loss."""
    joined = "\n".join(sorted(unmatched_paths))
    return hashlib.sha1(joined.encode("utf-8", "surrogatepass")).hexdigest()


def _implausible(found: int, believed_present: int, unmatched: int, high_water: int):
    """Why this walk isn't believable, phrased for a person, or None. `unmatched`
    counts paths believed present that aren't on disk now."""
    if unmatched == 0:
        return None
    if found == 0 and believed_present > 0:
        return (
            f"the library folder {LIBRARY_DIR} contains no readable score files at all, "
            f"but Fermata has {plural(believed_present, 'score')} on record there. That is what an "
            "unmounted drive or a missing bind mount looks like, not what an emptied "
            "library looks like, so NOTHING HAS BEEN CHANGED - not one row was added, "
            "updated or marked. Your practice history, tags and transcriptions are "
            "untouched. Check the folder is mounted and readable, then scan again. If you "
            "really did empty your library on purpose, confirm this message and Fermata "
            "will accept it."
        )
    remaining = believed_present - unmatched
    if high_water >= LOSS_FLOOR and remaining <= high_water * LOSS_FRACTION:
        return (
            f"this scan can account for {remaining} of the {plural(high_water, 'score')} this "
            f"library held when it was last complete, and {unmatched} more would be marked "
            f"missing in this pass alone. Half or more of {LIBRARY_DIR} is unaccounted for, "
            "which is more often part of a folder not being readable than a library that "
            "shed most of itself. So NOTHING HAS BEEN CHANGED - not one row was added, "
            "updated or marked. Your practice history, tags and transcriptions are "
            "untouched.\n"
            "\n"
            "Some of those files may simply have MOVED, which Fermata can match up again by "
            "content - but it will not do that, or anything else, until you say so, because "
            "this many paths changing at once is also exactly what a mount problem looks "
            "like. If you reorganised or pruned your library on purpose, confirm this "
            "message: Fermata will then match every file it can back to its own score, mark "
            "the rest as missing rather than deleting anything, and take the smaller library "
            "as the new normal so it stops asking."
        )
    return None


def _refuse(reason: str, unmatched_paths=(), token: str | None = None) -> None:
    """Record in the polled state and the log that this scan changed nothing, and why."""
    paths = sorted(unmatched_paths)
    with _state_lock:
        _state["refused"] = True
        _state["refused_reason"] = reason
        _state["unmatched_paths"] = paths[:UNMATCHED_SAMPLE]
        _state["unmatched_count"] = len(paths)
        _state["acknowledge_token"] = token
    log.error(
        "scan did not reconcile the library and changed nothing: %s%s",
        reason,
        (" First few not found: " + ", ".join(paths[:5])) if paths else "",
    )


def _scan(acknowledge: str | None = None) -> None:
    """One pass: decide whether the walk is believable before writing anything."""
    conn = connect()
    with _state_lock:
        _state.update(
            total=0,
            processed=0,
            added=0,
            updated=0,
            missing=0,
            restored=0,
            unmatched_moves=0,
            refused=False,
            refused_reason=None,
            unmatched_paths=[],
            unmatched_count=0,
            acknowledge_token=None,
            errors=0,
            last_error=None,
            transcribe_batch_started=None,
            transcribe_batch_note=None,
        )

    # The library can go away while running, and rglob over a missing path
    # returns nothing rather than raising, which would look like an empty library.
    if not LIBRARY_DIR.is_dir():
        _refuse(
            f"the library folder {LIBRARY_DIR} is not there, or is not a folder. Nothing "
            "has been changed. This is a mount or configuration problem rather than "
            "anything about your scores - see docs/deployment.md."
        )
        return

    files = _library_files(LIBRARY_DIR)
    # Fixed for the whole scan: tells a removed row (safe to relink on a hash
    # match) from one whose file just hasn't been visited yet.
    disk_paths = {p.relative_to(LIBRARY_DIR).as_posix() for p in files}
    with _state_lock:
        _state["total"] = len(files)

    # Decide (reads only). Deleted scores are left out: their files are in the
    # skipped trash, so each would look like a vanished file (#56).
    rows = conn.execute(
        "SELECT id, path, missing_since FROM scores WHERE deleted_at IS NULL"
    ).fetchall()
    believed_present = [r for r in rows if r["missing_since"] is None]
    unmatched = [r for r in believed_present if r["path"] not in disk_paths]
    high_water = _read_high_water(conn)

    unmatched_paths = [r["path"] for r in unmatched]
    token = _acknowledge_token(unmatched_paths)
    reason = _implausible(
        len(files), len(believed_present), len(unmatched), high_water
    )
    acknowledged = reason is not None and acknowledge is not None and acknowledge == token
    if reason is not None and not acknowledged:
        _refuse(reason, unmatched_paths, token)
        return
    if acknowledged:
        log.warning(
            "scan proceeding on an acknowledged reconciliation: %s not found "
            "at their previous locations and this was confirmed. Files that only moved will "
            "be matched back to their own score by content; the rest will be marked "
            "missing, not deleted.",
            plural(len(unmatched_paths), "path"),
        )

    # --- Write. ---
    seen_paths = set()
    for path in files:
        rel = path.relative_to(LIBRARY_DIR).as_posix()
        try:
            _scan_file(conn, path, rel, seen_paths, disk_paths)
        except OSError as exc:
            # A file can vanish or lock between listing and reading it; skipping
            # keeps the rest of the scan (and the reconciliation below) running.
            with _state_lock:
                _state["errors"] += 1
                _state["last_error"] = f"{rel}: {oserrors.describe(exc, LIBRARY_DIR)}"
        with _state_lock:
            _state["processed"] += 1

    _mark_absent(conn, seen_paths, len(believed_present))
    _record_high_water(conn, high_water, reset=acknowledged)
    conn.commit()


def _mark_absent(conn, seen_paths: set, were_present: int) -> None:
    """Mark rows whose file this pass didn't visit as missing; never delete them (#95).
    Uses `seen_paths`, not the guard's set, which still holds rows the relink just moved."""
    unseen = [
        row
        for row in conn.execute(
            "SELECT id, path FROM scores WHERE missing_since IS NULL AND deleted_at IS NULL"
        ).fetchall()
        if row["path"] not in seen_paths
    ]
    for row in unseen:
        # Only unmarked rows are stamped, so an existing mark keeps its date.
        conn.execute(
            "UPDATE scores SET missing_since = datetime('now') WHERE id = ?", (row["id"],)
        )
    if not unseen:
        return

    with _state_lock:
        _state["missing"] = len(unseen)
        added = _state["added"]
        _state["unmatched_moves"] = min(len(unseen), added)

    # Logged with sample paths so a person can tell which part went (#95).
    sample = ", ".join(row["path"] for row in unseen[:5])
    log.warning(
        "scan marked %s of %s missing: their files are no longer where they were "
        "in %s. Nothing has been deleted - practice history, tags and transcriptions are "
        "still attached, and a scan that finds the files again will restore them. First "
        "few: %s%s",
        len(unseen),
        plural(were_present, "score"),
        LIBRARY_DIR,
        sample,
        " ..." if len(unseen) > 5 else "",
    )
    if added:
        log.warning(
            "%s of those went missing in the same pass that added %s, so some "
            "files have most likely moved in a way Fermata couldn't match to their "
            "existing scores - the practice history and tags are on the score marked "
            "missing, not on the new one. The Duplicates view is the place to see which.",
            min(len(unseen), added),
            plural(added, "new score"),
        )


def record_deliberate_shrink(conn) -> int:
    """Reset the high-water mark to the current size after a deliberate deletion
    (#56); returns the new mark."""
    present = conn.execute(
        "SELECT COUNT(*) FROM scores WHERE missing_since IS NULL AND deleted_at IS NULL"
    ).fetchone()[0]
    _write_high_water(conn, present)
    return present


def _record_high_water(conn, previous: int, reset: bool) -> None:
    """Update the high-water mark: it only rises, unless `reset` (an acknowledgement)."""
    present = conn.execute(
        "SELECT COUNT(*) FROM scores WHERE missing_since IS NULL AND deleted_at IS NULL"
    ).fetchone()[0]
    _write_high_water(conn, present if reset else max(previous, present))


def _scanned_source_and_kind(
    rel: str, file_type: str, pdf_title: str | None, pdf_creator: str | None
) -> tuple[str | None, str]:
    """The `source` and `content_kind` a scan files for these bytes at `rel`."""
    meta = parse_path(rel, pdf_title, pdf_creator)
    # Semantic files always support both display modes.
    return meta.source, "both" if file_type == "musicxml" else meta.content_kind


def _scan_file(conn, path, rel: str, seen_paths: set, disk_paths: set) -> None:
    seen_paths.add(rel)
    stat = path.stat()
    row = conn.execute(
        "SELECT id, size, mtime, missing_since, metadata_source, hash, pages FROM scores"
        " WHERE path = ?",
        (rel,),
    ).fetchone()
    if row and row["missing_since"] is not None:
        # Back at its old path: cleared before the unchanged-file shortcut,
        # which would return with the row still marked missing.
        conn.execute(
            "UPDATE scores SET missing_since = NULL WHERE id = ?", (row["id"],)
        )
        conn.commit()
        with _state_lock:
            _state["restored"] += 1
    if row and row["size"] == stat.st_size and row["mtime"] == stat.st_mtime:
        # The thumbnail cache can be wiped, so an unchanged PDF still gets a
        # thumbnail when it has none.
        if FILE_TYPES[path.suffix.lower()] == "pdf":
            thumb = generate_pdf_thumb(path, row["hash"])
            # Retry an unread page count, unless the thumbnail just failed
            # (an unreadable PDF would only fail again).
            if not row["pages"] and thumb is not None:
                pages = pdf_info(path)[0]
                if pages:
                    conn.execute("UPDATE scores SET pages = ? WHERE id = ?", (pages, row["id"]))
                    conn.commit()
        return

    file_type = FILE_TYPES[path.suffix.lower()]
    file_hash = hash_file(path)
    pages, pdf_title, pdf_creator = (None, None, None)
    if file_type == "pdf":
        pages, pdf_title, pdf_creator = pdf_info(path)
        generate_pdf_thumb(path, file_hash)
    meta = parse_path(rel, pdf_title, pdf_creator)
    meta.source, meta.content_kind = _scanned_source_and_kind(
        rel, file_type, pdf_title, pdf_creator
    )
    if file_type == "musicxml":
        xml_title, xml_composer = musicxml_info(path)
        if xml_title:
            meta.title = xml_title
        if xml_composer:
            meta.composer = xml_composer

    replaced_hash = None
    if row:
        if row["hash"] != file_hash:
            replaced_hash = row["hash"]
        # title/composer follow the bytes only while metadata is from scans
        # (#298); content_kind and source may have been set by hand, so stay.
        if row["metadata_source"] == "scan":
            conn.execute(
                """UPDATE scores SET hash=?, size=?, mtime=?, pages=?,
                   title=?, composer=? WHERE id=?""",
                (
                    file_hash,
                    stat.st_size,
                    stat.st_mtime,
                    pages,
                    meta.title,
                    meta.composer,
                    row["id"],
                ),
            )
        else:
            conn.execute(
                """UPDATE scores SET hash=?, size=?, mtime=?, pages=? WHERE id=?""",
                (file_hash, stat.st_size, stat.st_mtime, pages, row["id"]),
            )
        with _state_lock:
            _state["updated"] += 1
    else:
        # Relink the one row with this hash whose old path is gone, so its history
        # stays attached. A deleted row never qualifies: restoring is a person's call (#56).
        candidates = [
            r
            for r in conn.execute(
                "SELECT id, path, missing_since, metadata_source, file_type, source,"
                " content_kind FROM scores WHERE hash = ? AND deleted_at IS NULL",
                (file_hash,),
            ).fetchall()
            if r["path"] not in disk_paths
        ]
        if len(candidates) == 1:
            old = candidates[0]
            old_id = old["id"]
            # An update, not a restore: a content match is a guess. source and
            # content_kind are re-derived only if a scan would have filed them so.
            old_source, old_kind = _scanned_source_and_kind(
                old["path"], old["file_type"], pdf_title, pdf_creator
            )
            source = meta.source if old["source"] == old_source else old["source"]
            content_kind = (
                meta.content_kind if old["content_kind"] == old_kind else old["content_kind"]
            )
            if old["metadata_source"] == "scan":
                conn.execute(
                    """UPDATE scores SET title=?, composer=?, collection=?, series=?,
                       source=?, path=?, file_type=?, content_kind=?, pages=?, hash=?,
                       size=?, mtime=?, missing_since=NULL
                       WHERE id=?""",
                    (
                        meta.title,
                        meta.composer,
                        meta.collection,
                        meta.series,
                        source,
                        rel,
                        file_type,
                        content_kind,
                        pages,
                        file_hash,
                        stat.st_size,
                        stat.st_mtime,
                        old_id,
                    ),
                )
            else:
                conn.execute(
                    """UPDATE scores SET collection=?, series=?, source=?, path=?,
                       file_type=?, content_kind=?, pages=?, hash=?, size=?, mtime=?,
                       missing_since=NULL
                       WHERE id=?""",
                    (
                        meta.collection,
                        meta.series,
                        source,
                        rel,
                        file_type,
                        content_kind,
                        pages,
                        file_hash,
                        stat.st_size,
                        stat.st_mtime,
                        old_id,
                    ),
                )
            with _state_lock:
                _state["updated"] += 1
        else:
            cur = conn.execute(
                """INSERT INTO scores
                   (title, composer, collection, series, source, path,
                    file_type, content_kind, pages, hash, size, mtime)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    meta.title,
                    meta.composer,
                    meta.collection,
                    meta.series,
                    meta.source,
                    rel,
                    file_type,
                    meta.content_kind,
                    pages,
                    file_hash,
                    stat.st_size,
                    stat.st_mtime,
                ),
            )
            with _state_lock:
                _state["added"] += 1
                # Only new PDFs are queued for the bulk pass (#190).
                if file_type == "pdf":
                    _chain_added_ids.append(cur.lastrowid)
    conn.commit()
    # Thumbnails are cached per hash; drop the old one unless another row shares it.
    if replaced_hash is not None and conn.execute(
        "SELECT 1 FROM scores WHERE hash = ?", (replaced_hash,)
    ).fetchone() is None:
        remove_thumb(replaced_hash)


def start_scan(acknowledge: str | None = None) -> bool:
    """Begin a new scan chain in the background; False if a scan or mutation is running.
    `acknowledge` is a refusal's token; it stands the guard down only for that evidence."""
    global _rescan_pending
    with _state_lock:
        if _state["scanning"] or _mutating:
            # Recorded so whatever asked still gets a scan once this ends.
            _rescan_pending = True
            return False
        _begin_scan_locked(_continuing_chain=False)
    _spawn_scan_thread(acknowledge)
    return True


def _begin_scan_locked(_continuing_chain: bool) -> None:
    """Mark a scan as running; caller holds `_state_lock`. A new chain resets the ids (#190)."""
    global _chain_added_ids, _scan_generation
    _state["scanning"] = True
    _state["started_at"] = time.time()
    _state["finished_at"] = None
    if not _continuing_chain:
        _chain_added_ids = []
        _scan_generation += 1


def _spawn_scan_thread(acknowledge: str | None) -> None:
    """Run one scan pass in a background thread, then settle the chain."""

    def run():
        try:
            _scan(acknowledge)
        except Exception as exc:
            log.exception("a scan pass stopped")
            text = oserrors.describe(exc, LIBRARY_DIR) if isinstance(exc, OSError) else str(exc)
            with _state_lock:
                _state["errors"] += 1
                _state["last_error"] = text
        _decide_and_settle_chain()

    threading.Thread(target=run, name="fermata-scan", daemon=True).start()


def _decide_and_settle_chain() -> None:
    """Continue the chain or end it under one lock, so a start_scan() in between
    can't reset a running chain's ids (#190)."""
    global _rescan_pending, _chain_added_ids
    with _state_lock:
        _state["finished_at"] = time.time()
        if _rescan_pending:
            _rescan_pending = False
            continuing = True
            ids = None
            generation = None
            _begin_scan_locked(_continuing_chain=True)
        else:
            continuing = False
            ids = _chain_added_ids
            generation = _scan_generation
            _chain_added_ids = []
            _state["scanning"] = False
    _after_chain_decided(continuing)
    if continuing:
        # A continuation never replays an acknowledge token.
        _spawn_scan_thread(acknowledge=None)
    else:
        _finish_scan_chain(ids, generation)


def _after_chain_decided(continuing: bool) -> None:
    """Test seam right after the chain is decided; a no-op in production."""


def _run_pending_rescan() -> bool:
    """Start the scan declined while a mutation held the library, if any. Never
    replays an acknowledge token: that consent named one set of missing files."""
    global _rescan_pending
    with _state_lock:
        if not _rescan_pending:
            return False
        _rescan_pending = False
    start_scan()
    return True


# Set by routes/transcription.py (importing it here would be circular); None
# means a scan starts no bulk pass.
_transcribe_process_one = None


def register_transcribe_hook(process_one) -> None:
    """Register `process_one(score_id, reconvert) -> dict` for the bulk pass a
    scan's chain starts over what it added (#190)."""
    global _transcribe_process_one
    _transcribe_process_one = process_one


def _finish_scan_chain(ids: list[int], generation: int) -> None:
    """Start one bulk transcription pass over every id the chain added (#190).
    A pass already running isn't queued, only noted in the scan status."""
    if not ids or _transcribe_process_one is None:
        return
    started = transcribe_batch.start_batch(_transcribe_process_one, ids)
    _before_finish_writes_status(ids)
    with _state_lock:
        if _scan_generation != generation:
            # A newer chain owns the status now.
            return
        _state["transcribe_batch_started"] = started
        _state["transcribe_batch_note"] = (
            f"started transcribing {plural(len(ids), 'newly scanned score')} in the background"
            if started
            else "did not start transcribing the newly scanned scores because a bulk "
            "transcription pass was already running - start one by hand from the "
            "library view to pick them up"
        )


def _before_finish_writes_status(ids: list[int]) -> None:
    """Test seam before the status write; a no-op in production."""
