"""Export the library as one zip archive, and import one (format: docs/api.md).

Rows are checked by the POST routes' normalisers and all inserted as new."""

import hashlib
import io
import itertools
import json
import re
import zipfile
import zlib
from pathlib import PurePosixPath

from fastapi import HTTPException

from . import instruments, library_ops, names, practice, proof, scanner, trainer, version as version_info
from .api_models import MAX_SETLIST_NAME_CHARS
from .content_hash import is_content_hash
from .wording import plural
from .ziplimits import MiB, TooLarge, read_capped
from .db import DEFAULT_OWNER, SCHEMA_VERSION, connect
from .library_ops import (
    _VALID_SEGMENT,
    _free_path,
    _fs_refused,
    _make_parents,
    _is_trash_on_disk,
    _library_dir,
    _reject_long_path,
    _reject_overlong_name,
    _reject_trailing,
    _safe_filename,
)
from .rows import (
    _ATTEMPT_COLUMNS,
    _CHORD_ATTEMPT_COLUMNS,
    _GOAL_INPUT_FIELDS,
    _SESSION_COLUMNS,
    _now,
    _server_today,
)

# Checked on import, so an arbitrary zip is refused with a clear message.
EXPORT_FORMAT = "fermata-export"
EXPORT_MANIFEST_NAME = "manifest.json"
EXPORT_FILES_DIR = "files"

# Every table this feature carries; a manifest with other keys is refused
# (except LEGACY_OPTIONAL_TABLES). _apply_import decides the insert order.
EXPORT_TABLE_NAMES = (
    "instruments",
    "tags",
    "scores",
    "score_tags",
    "transcriptions",
    # Bar statuses ride on their score, as transcriptions do.
    "bar_reviews",
    "practice_sessions",
    "practice_goals",
    "settings",
    # Rows for scores left out are dropped, as for score_tags.
    "setlists",
    "setlist_scores",
    # Keyed by session only, so not filtered by score.
    "trainer_attempts",
    "trainer_chord_attempts",
    # Named drill scopes; preset_id and the strings' preset_id are remapped.
    "trainer_scope_presets",
    "trainer_scope_preset_strings",
    # Keys of sessions deleted by hand, so a retried create stays refused.
    "practice_session_tombstones",
)

# Tables added after archives were already written: a manifest missing one
# imports it as empty. Every other name must match exactly.
LEGACY_OPTIONAL_TABLES = (
    "trainer_attempts",
    "trainer_chord_attempts",
    "trainer_scope_presets",
    "trainer_scope_preset_strings",
    "bar_reviews",
    "practice_session_tombstones",
)

# Not below 3: migration 3 nulls practice rows whose score is gone, which a
# pre-3 archive may hold. A NOT NULL column without a default would raise this.
OLDEST_IMPORTABLE_SCHEMA_VERSION = 3

# Manifest keys that aren't columns, exempt from the column check.
MANIFEST_NON_COLUMN_KEYS = {"scores": frozenset({"file_included"})}


def _dump_table(conn, sql: str, params=()) -> list[dict]:
    """Every row a query returns, as plain dicts."""
    return [dict(row) for row in conn.execute(sql, params)]


def _build_export_manifest(conn, *, include_trash: bool) -> dict:
    """Every exported table, read for the manifest. `file_included` is checked
    on disk here, so the manifest and `files/` can't disagree."""
    root = _library_dir()
    scores = _dump_table(
        conn,
        "SELECT * FROM scores" + ("" if include_trash else " WHERE deleted_at IS NULL")
        + " ORDER BY id",
    )
    score_ids = {row["id"] for row in scores}
    for row in scores:
        path = root / row["path"] if root.is_dir() else None
        row["file_included"] = bool(path and path.is_file())

    score_tags = [
        dict(row)
        for row in conn.execute("SELECT * FROM score_tags ORDER BY score_id, tag_id")
        if row["score_id"] in score_ids
    ]
    transcriptions = [
        dict(row)
        for row in conn.execute("SELECT * FROM transcriptions ORDER BY id")
        if row["score_id"] in score_ids
    ]
    bar_reviews = [
        dict(row)
        for row in conn.execute(
            "SELECT * FROM bar_reviews WHERE owner = ? ORDER BY score_id, bar", (DEFAULT_OWNER,))
        if row["score_id"] in score_ids
    ]

    # A session or goal about a score left out keeps its row but loses the
    # reference, as destroying the score would (ON DELETE SET NULL).
    practice_sessions = _dump_table(
        conn, "SELECT * FROM practice_sessions WHERE owner = ? ORDER BY id", (DEFAULT_OWNER,)
    )
    practice_goals = _dump_table(
        conn, "SELECT * FROM practice_goals WHERE owner = ? ORDER BY id", (DEFAULT_OWNER,)
    )
    for row in (*practice_sessions, *practice_goals):
        if row["score_id"] is not None and row["score_id"] not in score_ids:
            row["score_id"] = None

    # Membership rows travel only for scores in this export, as score_tags do.
    setlists = _dump_table(
        conn, "SELECT * FROM setlists WHERE owner = ? ORDER BY id", (DEFAULT_OWNER,)
    )
    setlist_scores = [
        dict(row)
        for row in conn.execute(
            "SELECT * FROM setlist_scores ORDER BY setlist_id, position"
        )
        if row["score_id"] in score_ids
    ]

    # Attempts reference only session_id, and every session travels.
    trainer_attempts = _dump_table(
        conn, "SELECT * FROM trainer_attempts WHERE owner = ? ORDER BY id", (DEFAULT_OWNER,)
    )
    trainer_chord_attempts = _dump_table(
        conn,
        "SELECT * FROM trainer_chord_attempts WHERE owner = ? ORDER BY id",
        (DEFAULT_OWNER,),
    )

    # The string filter can't drop anything (presets are filtered by owner
    # alone, as their strings are); it states the invariant.
    trainer_scope_presets = _dump_table(
        conn,
        "SELECT * FROM trainer_scope_presets WHERE owner = ? ORDER BY id",
        (DEFAULT_OWNER,),
    )
    preset_ids = {row["id"] for row in trainer_scope_presets}
    trainer_scope_preset_strings = [
        dict(row)
        for row in conn.execute(
            "SELECT * FROM trainer_scope_preset_strings ORDER BY preset_id, string_number"
        )
        if row["preset_id"] in preset_ids
    ]

    return {
        "format": EXPORT_FORMAT,
        "schema_version": SCHEMA_VERSION,
        "fermata_version": version_info.version(),
        "exported_at": _now(conn),
        "owner": DEFAULT_OWNER,
        "include_trash": include_trash,
        "tables": {
            "instruments": _dump_table(
                conn, "SELECT * FROM instruments WHERE owner = ? ORDER BY id", (DEFAULT_OWNER,)
            ),
            "tags": _dump_table(conn, "SELECT * FROM tags ORDER BY id"),
            "scores": scores,
            "score_tags": score_tags,
            "transcriptions": transcriptions,
            "bar_reviews": bar_reviews,
            "practice_sessions": practice_sessions,
            "practice_goals": practice_goals,
            "settings": _dump_table(conn, "SELECT * FROM settings ORDER BY owner, key"),
            "setlists": setlists,
            "setlist_scores": setlist_scores,
            "trainer_attempts": trainer_attempts,
            "trainer_chord_attempts": trainer_chord_attempts,
            "trainer_scope_presets": trainer_scope_presets,
            "trainer_scope_preset_strings": trainer_scope_preset_strings,
            "practice_session_tombstones": _dump_table(
                conn,
                "SELECT * FROM practice_session_tombstones WHERE owner = ? ORDER BY client_key",
                (DEFAULT_OWNER,),
            ),
        },
    }


def _write_export_archive(conn, *, include_trash: bool, include_files: bool):
    """The export archive's bytes and the file name to offer them under - see
    GET /api/export for what the two flags decide."""
    manifest = _build_export_manifest(conn, include_trash=include_trash)
    root = _library_dir()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        if include_files:
            written_hashes: set[str] = set()
            for row in manifest["tables"]["scores"]:
                if not row["file_included"] or row["hash"] in written_hashes:
                    continue
                suffix = PurePosixPath(row["path"]).suffix.lower()
                zf.write(root / row["path"], f"{EXPORT_FILES_DIR}/{row['hash']}{suffix}")
                written_hashes.add(row["hash"])
        else:
            # Said outright, so a reader of the archive doesn't take a left-out
            # file for one missing from the library.
            for row in manifest["tables"]["scores"]:
                row["file_included"] = False
        zf.writestr(EXPORT_MANIFEST_NAME, json.dumps(manifest, indent=2))
    filename = "fermata-export-" + re.sub(r"[^0-9A-Za-z]+", "", manifest["exported_at"]) + ".zip"
    return buf.getvalue(), filename


def _validate_import_score_path(path, *, deleted: bool = False) -> None:
    """Refuse an archived score path that isn't safe inside the library (422).
    Unlike `_safe_parts`, a score exported from the trash (`deleted`) may name
    scanner.TRASH_DIR_NAME exactly; nothing else may name it or link into it."""
    if not isinstance(path, str) or not path:
        raise HTTPException(422, "the archive names a score with no path")
    normalised = path.replace("\\", "/")
    # Only a drive plus separator is absolute; the segment rule refuses other ':'.
    if normalised.startswith("/") or re.match(r"^[A-Za-z]:/", normalised):
        raise HTTPException(
            422, f"the archive names a score path outside the library: {path!r}"
        )
    parts = PurePosixPath(normalised).parts
    if not parts:
        raise HTTPException(422, "the archive names a score with no path")
    for part in parts[:-1]:
        if not _VALID_SEGMENT.match(part):
            raise HTTPException(
                422, f"the archive's score path segment {part!r} is not a usable name"
            )
        _reject_trailing(part, "archived score path")
        _reject_overlong_name(part, "archived score path")
    folders = parts[:-1]
    _safe_filename(parts[-1])
    _reject_long_path(parts, "archived score path")
    # Without case: on Windows and macOS any spelling is the trash folder, but
    # the trash routes only recognise the exact one.
    in_trash = bool(folders) and folders[0].casefold() == scanner.TRASH_DIR_NAME
    # Judged on disk too, so a link either way is refused here and in a dry run.
    on_disk = _is_trash_on_disk(_library_dir().joinpath(*parts))
    if in_trash and deleted and folders[0] == scanner.TRASH_DIR_NAME and not on_disk:
        raise HTTPException(
            422,
            f"the archive's trashed score {path!r} would be written outside Fermata's trash "
            "folder, through a link in this library. Nothing has been imported.",
        )
    if in_trash:
        allowed = deleted and folders[0] == scanner.TRASH_DIR_NAME
    else:
        allowed = not on_disk
    if not allowed:
        raise HTTPException(
            422,
            f"the archive puts score {path!r} in Fermata's trash folder. Only a score that "
            f"was in the trash when it was exported goes there, under {scanner.TRASH_DIR_NAME} "
            "exactly.",
        )


def _live_columns(conn, table: str) -> set[str]:
    """The columns this database actually has on `table`."""
    return {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}


# What import unpacks into memory: far above a real library (a few hundred
# MB), well below what a zip bomb inflates to.
MANIFEST_LIMIT = 128 * MiB
ARCHIVED_FILE_LIMIT = 512 * MiB
ARCHIVE_TOTAL_LIMIT = 2048 * MiB


def _too_large(what: str, limit: int) -> HTTPException:
    return HTTPException(
        422, f"{what} more than {limit // MiB} MB, more than Fermata will import. Nothing "
        "has been imported."
    )


def _read_and_validate_manifest(zf: zipfile.ZipFile, conn) -> dict:
    """Check everything that can be checked without writing; `conn` is only read."""
    manifest = _read_manifest(zf)
    version = _check_version(manifest)
    tables = _check_tables(manifest)
    _check_columns(conn, tables)
    _check_references(tables, version)

    cleaned_counts: dict[str, int] = {}
    _drop_display_only_transcriptions(tables, cleaned_counts)
    _clean_presets(manifest, tables, cleaned_counts)
    for table_name, clean in _ROW_RULES:
        seen: set = set()
        for index, row in enumerate(tables[table_name]):
            try:
                values = clean(row, index, seen)
            except (ValueError, TypeError) as exc:
                _refuse_row(table_name, index, exc)
            _store_cleaned(table_name, row, values, cleaned_counts)
        if table_name == "practice_goals":
            _check_goals_do_not_overlap(tables["practice_goals"])
    manifest["_cleaned_counts"] = cleaned_counts
    return manifest


def _read_manifest(zf: zipfile.ZipFile) -> dict:
    try:
        raw = read_capped(zf, EXPORT_MANIFEST_NAME, MANIFEST_LIMIT)
    except TooLarge as exc:
        raise _too_large(f"the archive's {exc.name} unpacks to", exc.limit) from None
    except KeyError:
        raise HTTPException(
            422, f"the archive has no {EXPORT_MANIFEST_NAME} - this is not a Fermata export"
        ) from None
    except (zipfile.BadZipFile, zlib.error):
        raise HTTPException(
            422, f"the archive's {EXPORT_MANIFEST_NAME} couldn't be read - the archive is "
            "corrupt. Nothing has been imported."
        ) from None
    try:
        manifest = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise HTTPException(
            422, f"the archive's {EXPORT_MANIFEST_NAME} is not valid JSON: {exc}"
        ) from None
    if not isinstance(manifest, dict):
        raise HTTPException(422, f"the archive's {EXPORT_MANIFEST_NAME} is not a JSON object")
    if manifest.get("format") != EXPORT_FORMAT:
        raise HTTPException(
            422, "this archive was not produced by Fermata's own export (no recognised format "
            "marker) - Fermata will not guess at what a foreign zip's contents mean"
        )
    return manifest


def _check_version(manifest: dict) -> int:
    version = manifest.get("schema_version")
    if not isinstance(version, int) or isinstance(version, bool):
        raise HTTPException(422, "the archive's schema_version is missing or not a whole number")
    # A newer archive may hold meanings this code doesn't know.
    if version > SCHEMA_VERSION:
        raise HTTPException(
            422,
            f"this archive is at schema version {version}, but this Fermata understands "
            f"{SCHEMA_VERSION} - this archive was written by a newer Fermata; upgrade first, "
            "then import it again. Nothing has been changed.",
        )
    if version < OLDEST_IMPORTABLE_SCHEMA_VERSION:
        raise HTTPException(
            422,
            f"this archive is at schema version {version}, and this Fermata can only read "
            f"archives from version {OLDEST_IMPORTABLE_SCHEMA_VERSION} onwards. Versions "
            "below that are the far side of a change that had to repair practice rows as it "
            "went, and import cannot make that repair on an archive - restore it with a "
            "Fermata that reads it, let that one bring the database up to date, and export "
            "again. Nothing has been changed.",
        )
    return version


def _check_tables(manifest: dict) -> dict:
    tables = manifest.get("tables")
    # A missing LEGACY_OPTIONAL_TABLES key becomes an empty list.
    if not isinstance(tables, dict):
        raise HTTPException(
            422,
            "the archive's manifest does not carry exactly the tables Fermata's export "
            f"writes ({', '.join(EXPORT_TABLE_NAMES)})",
        )
    provided = set(tables)
    required = set(EXPORT_TABLE_NAMES) - set(LEGACY_OPTIONAL_TABLES)
    gone = sorted(provided - set(EXPORT_TABLE_NAMES))
    if gone:
        raise HTTPException(
            422,
            f"the archive carries a table this version of Fermata doesn't know ({', '.join(gone)}) "
            "- it may be from a newer version - so it cannot be imported here. Nothing has "
            "been changed.",
        )
    if not required <= provided:
        raise HTTPException(
            422,
            "the archive's manifest does not carry exactly the tables Fermata's export "
            f"writes ({', '.join(EXPORT_TABLE_NAMES)})",
        )
    for name in LEGACY_OPTIONAL_TABLES:
        tables.setdefault(name, [])
    for name in EXPORT_TABLE_NAMES:
        if not isinstance(tables[name], list) or not all(isinstance(r, dict) for r in tables[name]):
            raise HTTPException(422, f"the archive's {name!r} table is not a list of objects")
    return tables


def _check_columns(conn, tables: dict) -> None:
    """Refuse a key that isn't a column here, which _insert_row would fail on
    mid-write. A column the archive lacks takes its default."""
    for name in EXPORT_TABLE_NAMES:
        rows = tables[name]
        if not rows:
            continue
        here = _live_columns(conn, name) | MANIFEST_NON_COLUMN_KEYS.get(name, frozenset())
        carried: set[str] = set()
        for row in rows:
            carried |= set(row)
        unknown = sorted(carried - here)
        if unknown:
            raise HTTPException(
                422,
                f"the archive's {name!r} table carries {plural(len(unknown), 'column')} this "
                f"version of Fermata doesn't know ({', '.join(unknown)}) - it may be from a newer "
                "version - so it cannot be imported here. Nothing has been changed.",
            )


def _require_id(row, table_name: str) -> int:
    """A row's `id`, refused unless it is a real int, before write_tx() opens."""
    rid = row.get("id")
    if not isinstance(rid, int) or isinstance(rid, bool):
        raise HTTPException(
            422, f"a row in the archive's {table_name!r} table has no numeric id"
        )
    return rid


def _ids(tables: dict, table_name: str) -> set[int]:
    return {_require_id(row, table_name) for row in tables[table_name]}


def _refuse_dangling(tables: dict, table_name: str, key: str, known: set, what: str,
                     nullable: bool = False) -> None:
    for row in tables[table_name]:
        value = row.get(key)
        if (value is not None or not nullable) and value not in known:
            raise HTTPException(422, what)


def _check_references(tables: dict, version: int) -> None:
    """Refuse a row naming an id that isn't also in the archive."""
    instrument_ids = _ids(tables, "instruments")
    tag_ids = _ids(tables, "tags")
    for row in tables["tags"]:
        if not isinstance(row.get("name"), str) or not row["name"]:
            raise HTTPException(422, "a row in the archive's 'tags' table has no name")
    score_ids = _ids(tables, "scores")
    for row in tables["scores"]:
        _check_score_row(row, version, instrument_ids)
    for row in tables["score_tags"]:
        if row.get("score_id") not in score_ids or row.get("tag_id") not in tag_ids:
            raise HTTPException(
                422, "the archive's score_tags table names a score or tag that is not in the "
                "archive"
            )
    _refuse_dangling(tables, "transcriptions", "score_id", score_ids,
                     "the archive has a transcription for a score that is not in the archive")
    _refuse_dangling(tables, "bar_reviews", "score_id", score_ids,
                     "the archive has a bar status for a score that is not in the archive")
    for table_name in ("practice_sessions", "practice_goals"):
        _refuse_dangling(
            tables, table_name, "score_id", score_ids,
            f"the archive's {table_name} table names a score that is not in the archive",
            nullable=True)
    # The two trainer attempt tables reference a session (`session_id`).
    session_ids = _ids(tables, "practice_sessions")
    for table_name in ("trainer_attempts", "trainer_chord_attempts"):
        _refuse_dangling(
            tables, table_name, "session_id", session_ids,
            f"the archive's {table_name} table names a practice session that is not in the "
            "archive", nullable=True)
    _check_keyed_rows(tables)
    setlist_ids = _ids(tables, "setlists")
    _refuse_dangling(
        tables, "setlist_scores", "setlist_id", setlist_ids,
        "the archive's setlist_scores table names a setlist that is not in the archive")
    _refuse_dangling(
        tables, "setlist_scores", "score_id", score_ids,
        "the archive's setlist_scores table names a score that is not in the archive")
    preset_ids = _ids(tables, "trainer_scope_presets")
    _refuse_dangling(
        tables, "trainer_scope_preset_strings", "preset_id", preset_ids,
        "the archive's trainer_scope_preset_strings table names a preset that is not in the "
        "archive")
    _refuse_dangling(
        tables, "practice_sessions", "preset_id", preset_ids,
        "the archive's practice_sessions table names a preset that is not in the archive",
        nullable=True)


def _check_score_row(row: dict, version: int, instrument_ids: set[int]) -> None:
    # `deleted_at` arrived with schema 5; from then on its absence means a
    # hand-edited manifest.
    if version >= 5 and "deleted_at" not in row:
        raise HTTPException(
            422, f"score {row.get('path')!r} in the archive is missing 'deleted_at'"
        )
    _validate_import_score_path(row.get("path"), deleted=row.get("deleted_at") is not None)
    if not is_content_hash(row.get("hash")):
        raise HTTPException(
            422, f"score {row.get('path')!r} in the archive has no valid hash"
        )
    iid = row.get("instrument_id")
    if iid is not None and iid not in instrument_ids:
        raise HTTPException(
            422,
            f"score {row['path']!r} in the archive names instrument {iid!r}, which is not "
            "in the archive",
        )


def _check_keyed_rows(tables: dict) -> None:
    for row in tables["settings"]:
        if not isinstance(row.get("key"), str) or not row["key"] or "value" not in row:
            raise HTTPException(422, "the archive's settings table has a malformed row")
    for row in tables["practice_session_tombstones"]:
        for key in ("client_key", "deleted_at"):
            if not isinstance(row.get(key), str) or not row[key]:
                raise HTTPException(
                    422, "the archive's practice_session_tombstones table has a malformed row"
                )


# Callers catch TypeError too: the routes have pydantic settle types first, an
# archive doesn't.
def _refuse_row(table_name: str, index: int, reason) -> None:
    raise HTTPException(
        422, f"the archive's {table_name} row {index} is invalid: {reason}"
    ) from None


def _drop_display_only_transcriptions(tables: dict, cleaned_counts: dict) -> None:
    """Leave out transcriptions and bar statuses of display-only scores (a
    hand-edited archive), counted in `cleaned`."""
    marked = {row["id"] for row in tables["scores"] if row.get("display_only")}
    if not marked:
        return
    for table_name in ("transcriptions", "bar_reviews"):
        kept = [row for row in tables[table_name] if row["score_id"] not in marked]
        if len(kept) != len(tables[table_name]):
            cleaned_counts[table_name] = (
                cleaned_counts.get(table_name, 0) + len(tables[table_name]) - len(kept))
            tables[table_name] = kept


def _store_cleaned(table_name: str, row: dict, values: dict, cleaned_counts: dict) -> None:
    """Write the normaliser's values into the row; count it in `cleaned` only if
    a value it carried changed (a key it lacked doesn't count)."""
    changed = False
    for key, value in values.items():
        if key in row and row[key] != value:
            changed = True
        row[key] = value
    if changed:
        cleaned_counts[table_name] = cleaned_counts.get(table_name, 0) + 1


def _archived_json(row: dict, key: str):
    """A JSON text column, decoded; a non-string passes through for the normaliser."""
    value = row.get(key)
    if not isinstance(value, str):
        return value
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        raise ValueError(f"{key} is not readable JSON") from None


def _clean_presets(manifest: dict, tables: dict, cleaned_counts: dict) -> None:
    """Clean every archived preset as POST /api/trainer/presets does. Tidied
    names are rewritten in place (originals in manifest["_preset_name_originals"]);
    deduplicated string sets go to manifest["_preset_strings_cleaned"]."""
    preset_strings_by_id: dict[int, list] = {}
    for row in tables["trainer_scope_preset_strings"]:
        preset_strings_by_id.setdefault(row.get("preset_id"), []).append(
            row.get("string_number")
        )
    original_preset_names: dict[int, str] = {}
    preset_strings_cleaned: dict[int, list[int]] = {}
    for index, row in enumerate(tables["trainer_scope_presets"]):
        try:
            cleaned = trainer.normalise_preset(
                name=row.get("name"),
                start_fret=row.get("start_fret"),
                end_fret=row.get("end_fret"),
                strings=preset_strings_by_id.get(row["id"], []),
                key_root=row.get("key_root"),
                key_quality=row.get("key_quality"),
            )
        except (ValueError, TypeError) as exc:
            _refuse_row("trainer_scope_presets", index, exc)
        cleaned_name = cleaned["preset"]["name"]
        if cleaned_name != row.get("name"):
            original_preset_names[row["id"]] = row["name"]
            row["name"] = cleaned_name
            # Also counted in `cleaned`, so it covers every validated table.
            cleaned_counts["trainer_scope_presets"] = (
                cleaned_counts.get("trainer_scope_presets", 0) + 1
            )
        preset_strings_cleaned[row["id"]] = cleaned["strings"]
    manifest["_preset_name_originals"] = original_preset_names
    manifest["_preset_strings_cleaned"] = preset_strings_cleaned


# Per-table cleaners, each calling its POST route's normaliser. Each takes
# (row, index, seen), `seen` per table, and returns values or raises.


def _clean_instrument(row: dict, index: int, seen: set) -> dict:
    values = instruments.normalise(
        kind=row.get("kind"),
        name=row.get("name"),
        fretted=row.get("fretted"),
        string_count=row.get("string_count"),
        string_pitches=_archived_json(row, "string_pitches"),
        fret_count=row.get("fret_count"),
        capo=row.get("capo"),
        reference_pitch=row.get("reference_pitch"),
        allow_last_fret_capo=True,
    )
    # Back to the stored shapes: pitches as JSON text, `fretted` as 0/1.
    values["string_pitches"] = json.dumps(values["string_pitches"])
    values["fretted"] = int(values["fretted"])
    return values


def _clean_session(row: dict, index: int, seen: set) -> dict:
    """Clean an archived session as patch_session treats a stored row: no
    backdating floor, and a 'piece' session may lack its score. Two archived
    rows may not share a client_key."""
    values = practice.normalise_session(
        recorded_on=_server_today(),
        allow_missing_score=practice.is_orphaned(row.get("activity"), row.get("score_id")),
        max_backdate_days=None,
        **{key: row.get(key) for key in _SESSION_COLUMNS},
    )
    client_key = practice.check_client_key(row.get("client_key"))
    practice.check_client_fingerprint(row.get("client_fingerprint"), client_key)
    if client_key is not None:
        if client_key in seen:
            raise ValueError("its client_key is also on an earlier session in the archive")
        seen.add(client_key)
    return values


def _clean_review(row: dict, index: int, seen: set) -> dict:
    """A bar status, by proof.py's rules; one status per bar of a score."""
    values = proof.normalise_review(
        **{key: row.get(key) for key in (
            "bar", "status", "origin", "bar_hash", "reviewed_by", "note",
            "updated_at", "transcription_stamp")})
    if (row["score_id"], values["bar"]) in seen:
        raise ValueError("another row gives the same bar a status")
    seen.add((row["score_id"], values["bar"]))
    return values


def _clean_setlist(row: dict, index: int, seen: set) -> dict:
    """A setlist's only rule is its name, cleaned as both setlist routes clean it."""
    return {"name": names.clean_name(
        row.get("name"), what="a setlist", max_chars=MAX_SETLIST_NAME_CHARS)}


def _clean_goal(row: dict, index: int, seen: set) -> dict:
    """`allow_missing_score` as for a session, as patch_goal grants it."""
    return practice.normalise_goal(
        allow_missing_score=(row.get("scope") == "score" and row.get("score_id") is None),
        **{
            **{key: row.get(key) for key in _GOAL_INPUT_FIELDS},
            # practice.archived_period_end keeps a clipped week's early end.
            "period_end": practice.archived_period_end(
                row.get("period_start"), row.get("period_end"), row.get("period")
            ),
        },
    )


def _check_goals_do_not_overlap(goals: list[dict]) -> None:
    """No two of the archive's own goals may share a day (set_goal's rule)."""
    in_order = sorted(enumerate(goals), key=lambda pair: pair[1]["period_start"])
    for (_, earlier), (index, later) in itertools.pairwise(in_order):
        if later["period_start"] <= earlier["period_end"]:
            _refuse_row(
                "practice_goals",
                index,
                f"its period {later['period_start']} to {later['period_end']} shares days "
                f"with another goal in the archive, {earlier['period_start']} to "
                f"{earlier['period_end']}",
            )


# `session_id` is remapped by _apply_import; `correct` is computed, not input.
def _clean_attempt(row: dict, index: int, seen: set) -> dict:
    return trainer.normalise_attempt(
        **{key: row.get(key) for key in _ATTEMPT_COLUMNS if key not in ("session_id", "correct")}
    )


def _clean_chord_attempt(row: dict, index: int, seen: set) -> dict:
    fields = {
        key: row.get(key)
        for key in _CHORD_ATTEMPT_COLUMNS
        if key not in ("session_id", "correct")
    }
    # Stored as JSON text; the normaliser takes the decoded values.
    for key in ("target_shape", "given_shape", "given_notes"):
        fields[key] = _archived_json(row, key)
    return trainer.normalise_chord_attempt(**fields)


# In this order, so the first problem reported stays the same.
_ROW_RULES = (
    ("instruments", _clean_instrument),
    ("practice_sessions", _clean_session),
    ("bar_reviews", _clean_review),
    ("setlists", _clean_setlist),
    ("practice_goals", _clean_goal),
    ("trainer_attempts", _clean_attempt),
    ("trainer_chord_attempts", _clean_chord_attempt),
)


def _referenced_files(manifest: dict) -> list[tuple[str, str]]:
    """(hash, extension) of each distinct file the manifest's scores include."""
    seen: set[str] = set()
    out: list[tuple[str, str]] = []
    for row in manifest["tables"]["scores"]:
        if not row.get("file_included"):
            continue
        h = row["hash"]
        if h in seen:
            continue
        seen.add(h)
        out.append((h, PurePosixPath(row["path"]).suffix.lower()))
    return out


def _read_archived_files(zf: zipfile.ZipFile, manifest: dict) -> dict[str, bytes]:
    """Every score file the archive carries, by hash, each checked against it."""
    file_bytes: dict[str, bytes] = {}
    total = 0
    for file_hash, suffix in _referenced_files(manifest):
        name = f"{EXPORT_FILES_DIR}/{file_hash}{suffix}"
        try:
            data = read_capped(zf, name, min(ARCHIVED_FILE_LIMIT, ARCHIVE_TOTAL_LIMIT - total))
        except TooLarge as exc:
            if exc.limit < ARCHIVED_FILE_LIMIT:
                raise _too_large("the archive's files unpack to", ARCHIVE_TOTAL_LIMIT) from None
            raise _too_large(f"the archive's {exc.name} unpacks to", exc.limit) from None
        except KeyError:
            raise HTTPException(
                422, f"the archive is missing the file it names for {name}"
            ) from None
        except (zipfile.BadZipFile, zlib.error):
            raise HTTPException(
                422, f"the archive's {name} couldn't be read - the archive is corrupt. "
                "Nothing has been imported."
            ) from None
        # Checked before anything is on disk, so scanner.hash_file can't be used.
        if hashlib.sha1(data).hexdigest() != file_hash:
            raise HTTPException(
                422,
                f"the file at {name} in the archive does not match the hash the archive "
                "itself records for it - the archive is corrupt. Nothing has been imported.",
            )
        file_bytes[file_hash] = data
        total += len(data)
    return file_bytes


def _dry_run_report(manifest: dict, file_bytes: dict[str, bytes]) -> dict:
    """What importing this validated archive would do, writing nothing."""
    tables = manifest["tables"]
    # Reads only, so the preview reports the same renames and refusal as apply.
    _, presets_renamed = _derive_preset_renames(
        connect(), tables["trainer_scope_presets"], manifest.get("_preset_name_originals")
    )
    refused_because = _apply_refusal(connect(), tables, dry_run=True)
    return {
        "dry_run": True,
        "schema_version": SCHEMA_VERSION,
        "schema_version_read": manifest["schema_version"],
        "exported_at": manifest["exported_at"],
        "fermata_version": manifest.get("fermata_version") or "unknown",
        "scores_imported": len(tables["scores"]),
        "scores_trashed_imported": sum(
            1 for row in tables["scores"] if row.get("deleted_at") is not None
        ),
        "files_written": len(file_bytes),
        "transcriptions_imported": len(tables["transcriptions"]),
        "bar_reviews_imported": len(tables["bar_reviews"]),
        "tags_imported": len(tables["tags"]),
        "tags_reused": 0,
        "score_tags_imported": len(tables["score_tags"]),
        "instruments_imported": len(tables["instruments"]),
        "practice_sessions_imported": len(tables["practice_sessions"]),
        "practice_goals_imported": len(tables["practice_goals"]),
        "settings_imported": len(tables["settings"]),
        "setlists_imported": len(tables["setlists"]),
        "setlist_scores_imported": len(tables["setlist_scores"]),
        "trainer_attempts_imported": len(tables["trainer_attempts"]),
        "trainer_chord_attempts_imported": len(tables["trainer_chord_attempts"]),
        "trainer_presets_imported": len(tables["trainer_scope_presets"]),
        "trainer_preset_strings_imported": len(tables["trainer_scope_preset_strings"]),
        "trainer_scope_presets_renamed": presets_renamed,
        "cleaned": manifest.get("_cleaned_counts", {}),
        "refused_because": refused_because,
    }


def _insert_row(
    conn, table: str, row: dict, *, overrides: dict | None = None, exclude: tuple[str, ...] = ()
) -> int:
    """Insert one archived row into `table` under a fresh id, every column as
    archived except `exclude` and `overrides` (remapped keys, `owner`)."""
    data = {k: v for k, v in row.items() if k != "id" and k not in exclude}
    if overrides:
        data.update(overrides)
    columns = ", ".join(data.keys())
    placeholders = ", ".join("?" for _ in data)
    cur = conn.execute(
        f"INSERT INTO {table}({columns}) VALUES ({placeholders})", list(data.values())
    )
    return cur.lastrowid


def _ascii_fold(name: str) -> str:
    """Fold ASCII A-Z only, as COLLATE NOCASE does. str.casefold() also folds
    'ß' to 'ss', which would predict collisions the unique index never raises."""
    return "".join(chr(ord(ch) + 32) if "A" <= ch <= "Z" else ch for ch in name)


def _fit_preset_name(base: str, suffix: str) -> str:
    """`base + suffix`, with `base` trimmed to fit trainer.MAX_PRESET_NAME_CHARS."""
    limit = max(trainer.MAX_PRESET_NAME_CHARS - len(suffix), 0)
    return base[:limit] + suffix


def _derive_preset_renames(
    conn, presets: list[dict], original_names: dict[int, str] | None = None
) -> tuple[dict[int, str], list[dict]]:
    """Pick a free name for each archived preset: a taken one (as COLLATE NOCASE
    compares) becomes "<name> (imported)", "(imported 2)" and so on. Read-only.
    Returns ({archive id: name used}, rename entries)."""
    original_names = original_names or {}
    taken = {
        _ascii_fold(row["name"])
        for row in conn.execute(
            "SELECT name FROM trainer_scope_presets WHERE owner = ?", (DEFAULT_OWNER,)
        )
    }
    names: dict[int, str] = {}
    renamed: list[dict] = []
    for row in presets:
        original = row.get("name")
        if not isinstance(original, str):
            names[row["id"]] = original
            continue
        candidate = original
        collided = False
        if _ascii_fold(candidate) in taken:
            attempt = 1
            while True:
                suffix = " (imported)" if attempt == 1 else f" (imported {attempt})"
                candidate = _fit_preset_name(original, suffix)
                if _ascii_fold(candidate) not in taken:
                    break
                attempt += 1
            collided = True
        taken.add(_ascii_fold(candidate))
        names[row["id"]] = candidate
        as_archived = original_names.get(row["id"])
        if collided:
            entry = {"from": as_archived if as_archived is not None else original, "to": candidate}
            if as_archived is not None:
                entry["reason"] = "collision"
            renamed.append(entry)
        elif as_archived is not None:
            renamed.append({"from": as_archived, "to": candidate, "reason": "cleaned"})
    return names, renamed


def _goal_overlap_reason(conn, goals: list[dict]) -> str | None:
    """Why an archived goal would share a day with one here, or None."""
    for row in goals:
        clash = practice.overlapping_goal(
            conn, DEFAULT_OWNER, row["period_start"], row["period_end"]
        )
        if clash is not None:
            return (
                f"the archive has a goal for {row['period_start']} to {row['period_end']}, "
                f"which shares days with the goal this library already has for "
                f"{clash['period_start']} to {clash['period_end']} - no two goals may share "
                "a day."
            )
    return None


def _repeat_import_reason(conn, tables: dict) -> str | None:
    """Why this archive looks already imported here, or None. Refused rather
    than skipped, since skipping could revive rows deleted here on purpose."""
    sessions_here = {
        (r["started_at"], r["seconds"], r["local_date"], r["activity"])
        for r in conn.execute(
            "SELECT started_at, seconds, local_date, activity FROM practice_sessions"
            " WHERE owner = ?",
            (DEFAULT_OWNER,),
        )
    }
    # A client key names one session for good, whatever was edited since.
    keys_here = {
        r["client_key"]
        for r in conn.execute(
            "SELECT client_key FROM practice_sessions WHERE owner = ? AND client_key IS NOT NULL",
            (DEFAULT_OWNER,),
        )
    }
    sessions = sum(
        1
        for r in tables["practice_sessions"]
        if (r.get("started_at"), r.get("seconds"), r.get("local_date"), r.get("activity"))
        in sessions_here
        or r.get("client_key") in keys_here
    )
    scores_here = {
        (r["hash"], r["added_at"]) for r in conn.execute("SELECT hash, added_at FROM scores")
    }
    scores = sum(
        1 for r in tables["scores"] if (r.get("hash"), r.get("added_at")) in scores_here
    )
    if not sessions and not scores:
        return None
    held = [
        f"{n} of its {noun}"
        for n, noun in ((sessions, "practice sessions"), (scores, "scores"))
        if n
    ]
    return (
        f"this library already holds {' and '.join(held)} - this archive, or another "
        "export of the same library, has been imported here before. Importing it again "
        "would add a second copy of each and count that practice twice."
    )


def _apply_refusal(conn, tables: dict, *, dry_run: bool) -> str | None:
    """Why applying this archive here is refused, or None; worded conditionally
    for the dry run."""
    reason = _repeat_import_reason(conn, tables) or _goal_overlap_reason(
        conn, tables["practice_goals"]
    )
    if reason is None:
        return None
    outcome = (
        "Importing it would be refused, and nothing would be written."
        if dry_run
        else "Nothing has been imported."
    )
    return (
        f"{reason[0].upper()}{reason[1:]} {outcome} "
        "To restore a backup exactly, import it into an empty library."
    )


def _apply_import(conn, manifest: dict, file_bytes: dict[str, bytes], written_paths: list) -> dict:
    """Write a validated archive into this library, inside the caller's write_tx().
    Each folder and file made is appended to `written_paths` for undoing."""
    tables = manifest["tables"]
    # Before anything is written, so a refusal leaves no file to undo.
    refusal = _apply_refusal(conn, tables, dry_run=False)
    if refusal is not None:
        raise HTTPException(409, refusal)

    instrument_id_map: dict[int, int] = {}
    for row in tables["instruments"]:
        instrument_id_map[row["id"]] = _insert_row(
            conn, "instruments", row, overrides={"owner": DEFAULT_OWNER}
        )

    tag_id_map: dict[int, int] = {}
    tags_reused = 0
    for row in tables["tags"]:
        existing = conn.execute(
            "SELECT id FROM tags WHERE name = ?", (row["name"],)
        ).fetchone()
        if existing is not None:
            tag_id_map[row["id"]] = existing["id"]
            tags_reused += 1
        else:
            tag_id_map[row["id"]] = _insert_row(conn, "tags", row)

    score_id_map: dict[int, int] = {}
    files_written = 0
    scores_trashed = 0
    for row in tables["scores"]:
        target_rel = _free_path(row["path"], conn, exclude_id=0)
        instrument_id = row.get("instrument_id")
        new_id = _insert_row(
            conn,
            "scores",
            row,
            exclude=("file_included",),
            overrides={
                "path": target_rel,
                "instrument_id": instrument_id_map.get(instrument_id)
                if instrument_id is not None
                else None,
            },
        )
        score_id_map[row["id"]] = new_id
        # An archive from before schema 5 has no `deleted_at` key.
        if row.get("deleted_at") is not None:
            scores_trashed += 1
        data = file_bytes.get(row["hash"]) if row.get("file_included") else None
        if data is None:
            continue
        # Validation lets a path name the trash only for a score exported from it.
        write = library_ops.resolve_write_target(
            target_rel, into_trash=scanner.in_trash(target_rel)
        )
        dest = write.path
        if write.taken:
            # Something wrote here since _free_path checked: stop, don't overwrite.
            raise HTTPException(409, f"there is already a file at {dest} - import stopped")
        try:
            _make_parents(dest, written_paths)
            # Exclusive, so a file or link that appeared since is refused.
            with open(dest, "xb") as out:
                # Listed at once, so a partial write is removed with the rest.
                written_paths.append(dest)
                out.write(data)
        except FileExistsError:
            raise HTTPException(
                409, f"there is already a file at {dest} - import stopped"
            ) from None
        except OSError as exc:
            raise _fs_refused(exc) from None
        # Re-hash what actually landed, as _relink_moved_file does for a move.
        if scanner.hash_file(dest) != row["hash"]:
            raise HTTPException(
                422,
                f"the file written for {target_rel} does not match the hash the archive "
                "recorded for it - import stopped, nothing else was written.",
            )
        files_written += 1

    for row in tables["score_tags"]:
        conn.execute(
            "INSERT OR IGNORE INTO score_tags(score_id, tag_id) VALUES (?, ?)",
            (score_id_map[row["score_id"]], tag_id_map[row["tag_id"]]),
        )

    for row in tables["transcriptions"]:
        _insert_row(
            conn, "transcriptions", row, overrides={"score_id": score_id_map[row["score_id"]]}
        )
    for row in tables["bar_reviews"]:
        _insert_row(
            conn, "bar_reviews", row,
            overrides={"score_id": score_id_map[row["score_id"]], "owner": DEFAULT_OWNER},
        )

    # Presets before the sessions whose preset_id is remapped to them.
    preset_names, presets_renamed = _derive_preset_renames(
        conn, tables["trainer_scope_presets"], manifest.get("_preset_name_originals")
    )
    preset_id_map: dict[int, int] = {}
    for row in tables["trainer_scope_presets"]:
        preset_id_map[row["id"]] = _insert_row(
            conn,
            "trainer_scope_presets",
            row,
            overrides={"owner": DEFAULT_OWNER, "name": preset_names[row["id"]]},
        )
    # Not the archive's rows, which can repeat a pair and hit the UNIQUE key.
    preset_strings_cleaned = manifest["_preset_strings_cleaned"]
    for old_preset_id, string_numbers in preset_strings_cleaned.items():
        new_preset_id = preset_id_map[old_preset_id]
        conn.executemany(
            "INSERT INTO trainer_scope_preset_strings(preset_id, string_number) VALUES (?, ?)",
            [(new_preset_id, n) for n in string_numbers],
        )

    session_id_map: dict[int, int] = {}
    for row in tables["practice_sessions"]:
        sid = row.get("score_id")
        pid = row.get("preset_id")
        session_id_map[row["id"]] = _insert_row(
            conn,
            "practice_sessions",
            row,
            overrides={
                "owner": DEFAULT_OWNER,
                "score_id": score_id_map.get(sid) if sid is not None else None,
                "preset_id": preset_id_map.get(pid) if pid is not None else None,
            },
        )

    for row in tables["practice_goals"]:
        sid = row.get("score_id")
        _insert_row(
            conn,
            "practice_goals",
            row,
            overrides={
                "owner": DEFAULT_OWNER,
                "score_id": score_id_map.get(sid) if sid is not None else None,
            },
        )

    for row in tables["settings"]:
        conn.execute(
            """INSERT INTO settings(owner, key, value) VALUES (?, ?, ?)
               ON CONFLICT(owner, key) DO UPDATE SET value = excluded.value""",
            (DEFAULT_OWNER, row["key"], row["value"]),
        )

    # A key this library already holds as deleted stays as it is.
    for row in tables["practice_session_tombstones"]:
        conn.execute(
            """INSERT OR IGNORE INTO practice_session_tombstones(owner, client_key, deleted_at)
               VALUES (?, ?, ?)""",
            (DEFAULT_OWNER, row["client_key"], row["deleted_at"]),
        )

    # Both of a membership row's keys are remapped to this import's new rows.
    setlist_id_map: dict[int, int] = {}
    for row in tables["setlists"]:
        setlist_id_map[row["id"]] = _insert_row(
            conn, "setlists", row, overrides={"owner": DEFAULT_OWNER}
        )
    for row in tables["setlist_scores"]:
        _insert_row(
            conn,
            "setlist_scores",
            row,
            overrides={
                "setlist_id": setlist_id_map[row["setlist_id"]],
                "score_id": score_id_map[row["score_id"]],
            },
        )

    # session_id follows the practice_sessions id remap; None stays None.
    for row in tables["trainer_attempts"]:
        sid = row.get("session_id")
        _insert_row(
            conn,
            "trainer_attempts",
            row,
            overrides={
                "owner": DEFAULT_OWNER,
                "session_id": session_id_map.get(sid) if sid is not None else None,
            },
        )
    for row in tables["trainer_chord_attempts"]:
        sid = row.get("session_id")
        _insert_row(
            conn,
            "trainer_chord_attempts",
            row,
            overrides={
                "owner": DEFAULT_OWNER,
                "session_id": session_id_map.get(sid) if sid is not None else None,
            },
        )

    # Despite its name, this just resets the high-water mark to the new size,
    # so a lossy next scan is measured against these scores too.
    scanner.record_deliberate_shrink(conn)

    return {
        "schema_version": SCHEMA_VERSION,
        "schema_version_read": manifest["schema_version"],
        "exported_at": manifest["exported_at"],
        "fermata_version": manifest.get("fermata_version") or "unknown",
        "scores_imported": len(tables["scores"]),
        "scores_trashed_imported": scores_trashed,
        "files_written": files_written,
        "transcriptions_imported": len(tables["transcriptions"]),
        "bar_reviews_imported": len(tables["bar_reviews"]),
        "tags_imported": len(tables["tags"]),
        "tags_reused": tags_reused,
        "score_tags_imported": len(tables["score_tags"]),
        "instruments_imported": len(tables["instruments"]),
        "practice_sessions_imported": len(tables["practice_sessions"]),
        "practice_goals_imported": len(tables["practice_goals"]),
        "settings_imported": len(tables["settings"]),
        "setlists_imported": len(tables["setlists"]),
        "setlist_scores_imported": len(tables["setlist_scores"]),
        "trainer_attempts_imported": len(tables["trainer_attempts"]),
        "trainer_chord_attempts_imported": len(tables["trainer_chord_attempts"]),
        "trainer_presets_imported": len(tables["trainer_scope_presets"]),
        "trainer_preset_strings_imported": len(tables["trainer_scope_preset_strings"]),
        "trainer_scope_presets_renamed": presets_renamed,
        # Counted during validation, so the dry run reports the same map.
        "cleaned": manifest.get("_cleaned_counts", {}),
    }
