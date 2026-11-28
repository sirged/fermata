"""Export and import: everything Fermata knows as one archive, and restoring
one. The format and the import rules are in fermata/portability.py."""

import logging
import sqlite3
import zipfile
from pathlib import Path

from fastapi import APIRouter, HTTPException, UploadFile
from fastapi.responses import Response

from .. import scanner
from ..api_models import ImportOut
from ..db import connect, write_tx
from ..library_ops import _require_library, _undo_writes
from ..portability import (
    _apply_import,
    _dry_run_report,
    _read_and_validate_manifest,
    _read_archived_files,
    _write_export_archive,
)
from ._common import TAG_PORTABILITY, _busy

router = APIRouter(prefix="/api")
log = logging.getLogger("fermata.api")


# No response_model: the body is zip bytes. response_class=Response keeps
# /openapi.json from offering application/json too.
@router.get(
    "/export",
    tags=[TAG_PORTABILITY],
    response_class=Response,
    responses={200: {"content": {"application/zip": {}}}},
)
def export_library(include_trash: bool = True, include_files: bool = True):
    """Everything Fermata knows as one zip: `manifest.json` holds every table's rows,
    `files/` each score file once by content hash. `include_trash` and
    `include_files` (both default true) can leave those out."""
    content, filename = _write_export_archive(
        connect(), include_trash=include_trash, include_files=include_files
    )
    return Response(
        content=content,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/import", tags=[TAG_PORTABILITY], response_model=ImportOut)
def import_library(file: UploadFile, dry_run: bool = True):
    """Add every row of a `GET /api/export` archive to this library, never replacing,
    so import into an empty one; overlapping rows are a 409. `dry_run` (default true)
    validates it all and writes nothing. A rejected import changes nothing."""
    try:
        zf = zipfile.ZipFile(file.file)
    except zipfile.BadZipFile:
        raise HTTPException(422, "that is not a valid zip archive") from None
    manifest = _read_and_validate_manifest(zf, connect())

    file_bytes = _read_archived_files(zf, manifest)

    if dry_run:
        return _dry_run_report(manifest, file_bytes)

    _require_library()
    written_paths: list[Path] = []
    try:
        with scanner.hold_library_still():
            with write_tx() as conn:
                result = _apply_import(conn, manifest, file_bytes, written_paths)
    except scanner.LibraryBusy as exc:
        raise _busy(exc) from None
    except sqlite3.IntegrityError as exc:
        # A collision validation couldn't foresee; write_tx rolled back the
        # database, this undoes the files.
        _undo_writes(written_paths)
        # SQLite's wording names constraints, not anything a person can act on.
        log.warning("import refused on a uniqueness collision: %s", exc)
        raise HTTPException(
            409,
            "the archive couldn't be applied - a row in it duplicates one already in this "
            "library, and the two cannot both be kept. Nothing has been imported. Importing "
            "into an empty library restores a backup exactly.",
        ) from None
    except Exception:
        _undo_writes(written_paths)
        raise
    return {"dry_run": False, **result}
