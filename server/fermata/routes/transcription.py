"""Transcription routes: extract tablature from a PDF, read it back with its
disclosures, save or revert a hand edit, and transcribe many scores at once."""

import hashlib
import json
import os
from datetime import datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Body, HTTPException, Request, Response
from lxml import etree as lxml_etree

from .. import config, proof, scanner, serving, transcribe_batch
from ..api_models import (
    TranscribeBatchIn,
    TranscribeBatchStatusOut,
    TranscribeBatchTriggerOut,
    TranscribeIn,
    TranscribeResultOut,
    TranscriptionAnalysisOut,
    TranscriptionEditIn,
    TranscriptionOut,
)
from ..db import DEFAULT_OWNER, connect, write_tx
from ..glyph_rhythm import VALID_TS_DENOMINATORS
from ..library_ops import _library_dir
from ..tabextract import analyze as analyze_pdf, extract as extract_pdf
from ..rows import _score_row
from ._common import TAG_TRANSCRIPTION, RowId, _live_score_row, _username

_BOOT = os.urandom(8).hex()

router = APIRouter(prefix="/api")

# The format a new extraction is stored in. Rows carry their own format, so
# changing this doesn't invalidate stored ones.
TRANSCRIPTION_FORMAT = "musicxml"
VALID_TRANSCRIPTION_FORMATS = {"musicxml", "alphatex"}


def _transcription_row(conn, score_id: int):
    """The edited transcription if there is one, else the extracted one."""
    return conn.execute(
        """SELECT * FROM transcriptions WHERE score_id = ?
           ORDER BY CASE source WHEN 'edited' THEN 0 ELSE 1 END LIMIT 1""",
        (score_id,),
    ).fetchone()


# Always present on a response, None when not recorded (None is not zero), so a
# client merging a PUT over its copy can't keep pre-edit figures. A figure not
# named in one of these tuples reaches nobody.
_BAR_KEYS = ("bars_overfull", "bars_short", "bars_defective", "bars_measured",
             "bars_padded", "bars_unread",
             # First-bar pickups excused from Rule 8.
             "bars_anacrusis", "notes_no_stem", "staves_no_stem",
             # A staff where no stem was found at all, a stronger fact than
             # `staves_no_stem` (a filled head missing its own stem).
             "staves_stemless",
             "dots_unassigned", "dots_unassigned_no_candidate",
             "dots_unassigned_eliminated", "staves_dots_unassigned",
             # Repeat barlines and voltas read only partly, so left out of the
             # MusicXML (Rule 15).
             "repeats_unread", "endings_unread", "endings_truncated",
             "form_marks_unanchored", "endings_incomplete",
             # Notes given the fret number printed for a coincident notehead,
             # the reading of a unison shared between two voices.
             "unison_digits_shared",
             # A shared unison whose second stem wasn't found, so the two
             # copies couldn't be told apart.
             "coincident_unsplit_pairs", "staves_coincident_unsplit",
             # Navigation marks read but not written in full (Rule 16).
             "nav_marks_unanchored", "nav_marks_unresolved",
             # `rhythm_provenance` isn't stored, so these counts stand in for it.
             "staves_spacing_rhythm", "staves_degraded_rhythm",
             # Printed time signatures refused for an unreadable glyph among
             # the digits; `time_signature_source` can't say this.
             "meter_digits_unreadable",
             # Tie ends whose other end wasn't found: the second note is
             # re-struck rather than held, which the file can't show.
             "tie_ends_unpaired",
             # Systems never read: absent music. Every other figure covers
             # only the systems that were read.
             "systems_unread",
             # Noteheads matched to no fret number, and digits near a tab
             # staff placed on no string.
             "noteheads_unmatched", "digits_unassigned")

# Which bars, as lists of bar numbers (the warning prose caps its lists).
# `inferred_rest_quarters` is in quarter notes and can be fractional.
_BAR_LIST_KEYS = ("padded_bars", "unread_bars",
                   # The bars behind `bars_defective`.
                   "defective_bars",
                   # The bars behind `bars_anacrusis`.
                   "anacrusis_bars",
                   "spacing_bars", "degraded_bars",
                   # The bars behind the repeat/volta counts above.
                   "repeats_unread_bars", "endings_unread_bars",
                   "endings_truncated_bars", "form_marks_unanchored_bars",
                   # Bars whose navigation target the score doesn't draw.
                   # `nav_marks_unanchored` has no bar to name, so no list.
                   "nav_marks_unresolved_bars",
                   # The bar holding the unmatched end, which across a system
                   # break may be where the phrase resumes.
                   "tie_ends_unpaired_bars",
                   # Pages, not bars: an unread system has no bar numbers.
                   "systems_unread_pages")
_BAR_AMOUNT_KEYS = ("inferred_rest_quarters",)

# Per-bar issue records and page regions, the basis of proof.py.
_BAR_RECORD_KEYS = ("bar_issues", "bar_regions")


def _stored_count(value):
    """A stored bar count, or None. bool is excluded, though it is an int."""
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _stored_bar_list(value):
    """A stored list of bar numbers, or None unless every element is one."""
    if not isinstance(value, list):
        return None
    return value if all(_stored_count(n) is not None for n in value) else None


def _stored_amount(value):
    """A stored quarter-note count as a float, or None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)

# Whether meter, key and tuning were read or assumed. None means not recorded,
# not "standard tuning" or "no key signature".
_PROVENANCE_KEYS = (
    "time_signature",
    "time_signature_source",
    "key_fifths",
    "key_signature_source",
    "tuning",
    "tuning_label",
    # "instrument", "label" or "assumed standard" (tabextract's TUNING_*).
    "tuning_source",
    # Tuning instructions seen but not applied; while any exist the tuning isn't "read".
    "tuning_unread",
)


def _transcription_dict(row) -> dict:
    d = dict(row)
    blob = None
    if d.get("confidence"):
        try:
            blob = json.loads(d["confidence"])
        except (TypeError, ValueError):
            blob = None  # leave the column as the raw text it turned out to be
        else:
            d["confidence"] = blob
    stored = blob if isinstance(blob, dict) else {}

    warnings = stored.get("warnings")
    d["warnings"] = warnings if isinstance(warnings, list) else []
    for key in _BAR_KEYS:
        d[key] = _stored_count(stored.get(key))
    for key in _BAR_LIST_KEYS:
        d[key] = _stored_bar_list(stored.get(key))
    for key in _BAR_AMOUNT_KEYS:
        d[key] = _stored_amount(stored.get(key))
    for key in _PROVENANCE_KEYS:
        d[key] = stored.get(key)
    for key in _BAR_RECORD_KEYS:
        d[key] = proof.stored_records(stored, key)
    return d


@router.get(
    "/scores/{score_id}/transcription", tags=[TAG_TRANSCRIPTION], response_model=TranscriptionOut
)
def get_transcription(score_id: RowId, request: Request = None, response: Response = None):
    """The score's transcription (a hand edit if any, else the extraction) with its
    disclosures. A matching `If-None-Match` gets `304` with no body."""
    conn = connect()
    _score_row(conn, score_id)
    stamp = conn.execute(
        """SELECT id, source, updated_at FROM transcriptions WHERE score_id = ?
           ORDER BY CASE source WHEN 'edited' THEN 0 ELSE 1 END LIMIT 1""",
        (score_id,),
    ).fetchone()
    if not stamp:
        raise HTTPException(404, "no transcription for this score")
    # Weak, so gzip may still apply. _BOOT ties the tag to this server run, since
    # an upgrade changes the code that builds the body.
    digest = hashlib.sha1("|".join(map(str, (*stamp, _BOOT))).encode()).hexdigest()[:20]
    etag = f'W/"t{digest}"'
    # Both are None when a test calls this directly.
    if request is not None and serving.etag_matches(request.headers.get("if-none-match"), etag):
        return Response(status_code=304, headers={"ETag": etag})
    if response is not None:
        response.headers["ETag"] = etag
    return _transcription_dict(_transcription_row(conn, score_id))


@router.get(
    "/scores/{score_id}/transcription/analysis",
    tags=[TAG_TRANSCRIPTION],
    response_model=TranscriptionAnalysisOut,
)
def get_transcription_analysis(score_id: RowId):
    """Cheap triage of whether this score is worth extracting: whether its PDF
    is vector, and how many tab and standard staves it has."""
    conn = connect()
    row = _score_row(conn, score_id)
    if row["file_type"] != "pdf":
        return {
            "extractable": False,
            "reason": "transcription is only supported for pdf scores",
            "vector": False,
            "tab_staff_count": 0,
            "standard_staff_count": 0,
            "page_count": 0,
        }
    path = _library_dir() / row["path"]
    if not path.is_file():
        raise HTTPException(404, "file missing from library")
    return analyze_pdf(path)


def _validate_time_signature(ts: tuple[int, int]) -> None:
    """422 for a time signature the renderer couldn't draw."""
    num, den = ts
    if not 1 <= num <= 32:
        raise HTTPException(422, "time_signature numerator must be between 1 and 32")
    if den not in VALID_TS_DENOMINATORS:
        raise HTTPException(
            422, f"time_signature denominator must be one of {sorted(VALID_TS_DENOMINATORS)}")


@router.post(
    "/scores/{score_id}/transcribe",
    tags=[TAG_TRANSCRIPTION],
    response_model=TranscribeResultOut,
)
def transcribe(score_id: RowId, body: Annotated[TranscribeIn | None, Body()] = None):
    """Extract tablature from this score's PDF and store it, replacing any previous
    extraction but never a hand edit. A bad time signature or non-extractable PDF is
    a 422, a display-only score a 409, and an extractor crash a 500 (nothing saved)."""
    conn = connect()
    row = _live_score_row(conn, score_id, "extract a transcription from it")
    if row["file_type"] != "pdf":
        raise HTTPException(422, "transcription is only supported for pdf scores")
    _refuse_display_only(row)
    path = _library_dir() / row["path"]
    if not path.is_file():
        raise HTTPException(404, "file missing from library")

    ts = tuple(body.time_signature) if body and body.time_signature else None
    if ts is not None:
        _validate_time_signature(ts)

    result = extract_pdf(path, time_signature=ts,
                         instrument_tuning=_assigned_instrument_tuning(conn, row))
    if result.crashed:
        # The extractor failed, not the PDF; the traceback is already logged.
        raise HTTPException(500, result.reason)
    if not result.extractable:
        raise HTTPException(422, result.reason or "pdf is not extractable")
    stored = _store_extraction_result(score_id, result)
    if stored is None:
        raise HTTPException(409, _display_only_reason(row))
    return stored


def _display_only_reason(row) -> str:
    return f"{row['title']} is set not to be transcribed."


def _refuse_display_only(row) -> None:
    """409 for a score marked display only: it is never given a transcription."""
    if row["display_only"]:
        raise HTTPException(409, _display_only_reason(row))


def _assigned_instrument_tuning(conn, row) -> list[str] | None:
    """The tuning of the instrument this score is assigned, or None (also for a
    dangling instrument_id)."""
    if row["instrument_id"] is None:
        return None
    inst = conn.execute(
        "SELECT string_pitches FROM instruments WHERE id = ? AND owner = ?",
        (row["instrument_id"], DEFAULT_OWNER),
    ).fetchone()
    if inst is None:
        return None
    try:
        pitches = json.loads(inst["string_pitches"])
    except (TypeError, ValueError):
        return None
    if isinstance(pitches, list) and pitches:
        return [str(p) for p in pitches]
    return None


# Every figure the stored blob holds beside the warnings and confidence lines;
# TranscriptionOut mirrors it (test_api_docs pins the two).
_STORED_KEYS = (_BAR_KEYS + _BAR_LIST_KEYS + _BAR_AMOUNT_KEYS + _PROVENANCE_KEYS
                + _BAR_RECORD_KEYS)


def _confidence_blob(result) -> dict:
    """The stored confidence blob for an ExtractionResult: its warnings and
    confidence lines, and every _STORED_KEYS attribute as JSON-ready data."""
    blob = {"warnings": result.warnings, "confidence": result.confidence}
    for key in _STORED_KEYS:
        value = getattr(result, key)
        blob[key] = list(value) if isinstance(value, tuple) else value
    for key in _BAR_RECORD_KEYS:
        blob[key] = proof.pack_records(key, blob[key])
    return blob


def _store_extraction_result(score_id: int, result) -> dict:
    """Store an ExtractionResult as the extracted transcription and return
    transcribe()'s response, or None (nothing stored) if the score is display only."""
    # Stored because the warning prose can't recover them: a polyphonic bar can be
    # both overfull and short, so only `defective` counts each wrong bar once.
    blob = _confidence_blob(result)
    confidence_json = json.dumps(blob)
    # Read before the lock, so the lock is held for the comparison alone.
    prepared = proof.prepare(connect(), score_id)
    new_bars = proof.read_bars(result.musicxml, TRANSCRIPTION_FORMAT)
    new_issues = proof.stored_records(blob, "bar_issues")
    new_regions = proof.stored_records(blob, "bar_regions")
    # write_tx: which bar statuses survive depends on the extraction being
    # replaced (proof.after_extraction), and that read mustn't race a write.
    with write_tx() as tx_conn:
        # Re-read: the score may have been marked while it was being extracted.
        marked = tx_conn.execute(
            "SELECT display_only FROM scores WHERE id = ?", (score_id,)).fetchone()
        if marked and marked[0]:
            return None
        found = proof.versions(tx_conn, score_id, prepared)
        previous = found.get("extracted")
        stamp = _edit_stamp(tx_conn, previous.updated_at if previous is not None else None)
        tx_conn.execute(
            """INSERT INTO transcriptions(score_id, format, content, source, confidence, updated_at)
               VALUES (?, ?, ?, 'extracted', ?, ?)
               ON CONFLICT(score_id, source) DO UPDATE SET
                   format = excluded.format, content = excluded.content,
                   confidence = excluded.confidence, updated_at = excluded.updated_at""",
            (score_id, TRANSCRIPTION_FORMAT, result.musicxml, confidence_json, stamp),
        )
        # Fill an unset key only when it was read off the page, not the 0-fifths fallback.
        if result.key_fifths is not None and result.key_signature_source == "glyph-decoded":
            tx_conn.execute(
                "UPDATE scores SET key = ? WHERE id = ? AND key IS NULL",
                (result.key_fifths, score_id),
            )
        stored = proof.Version("extracted", stamp, new_bars, new_issues, new_regions)
        proof.after_extraction(tx_conn, score_id, previous, {**found, "extracted": stored})
    proof.remember(score_id, stored)

    conn = connect()
    saved = conn.execute(
        "SELECT * FROM transcriptions WHERE score_id = ? AND source = 'extracted'", (score_id,)
    ).fetchone()
    # Warnings and stored figures are read back from the row, so this response
    # and a later GET agree; the four below exist only on this response.
    d = _transcription_dict(saved)
    d["bars"] = result.bars
    d["beats"] = result.beats
    d["notes"] = result.notes
    d["tempo"] = result.tempo
    return d


def _sniff_transcription_format(content: str) -> str:
    """An edit's format from its content: MusicXML begins with '<', alphaTex never does."""
    return "musicxml" if content.lstrip().startswith("<") else "alphatex"


# Keyed by path so a monkeypatched config.MUSICXML_XSD invalidates it; parsing
# the schema is too slow to repeat on every save.
_musicxml_schema_cache: tuple[str, "lxml_etree.XMLSchema"] | None = None


def _musicxml_schema():
    """The parsed MusicXML 4.0 schema at config.MUSICXML_XSD, or None. Read from disk
    only: the schema names a remote URL that must not be fetched."""
    global _musicxml_schema_cache
    path = config.MUSICXML_XSD
    if not path or not os.path.isfile(path):
        return None
    if _musicxml_schema_cache is None or _musicxml_schema_cache[0] != path:
        _musicxml_schema_cache = (path, lxml_etree.XMLSchema(lxml_etree.parse(path)))
    return _musicxml_schema_cache[1]


def _validate_musicxml_edit(content: str) -> None:
    """422 for a malformed MusicXML edit, or one the configured schema rejects."""
    schema = _musicxml_schema()
    if schema is None:
        return
    try:
        doc = lxml_etree.fromstring(content.encode("utf-8"))
    except lxml_etree.XMLSyntaxError as exc:
        raise HTTPException(422, f"transcription is not well-formed XML: {exc}") from None
    if not schema.validate(doc):
        errors = "; ".join(f"line {e.line}: {e.message}" for e in schema.error_log)
        raise HTTPException(
            422, f"transcription does not validate against the MusicXML 4.0 schema: {errors}")


# Milliseconds, not datetime('now'): at one-second resolution a stale save in
# the same second would pass the precondition.
_EDIT_STAMP_SQL = "strftime('%Y-%m-%d %H:%M:%f', 'now')"


def _edit_stamp(conn, previous: str | None) -> str:
    """A stamp strictly greater than the row's current one, even if the clock steps back."""
    stamp = conn.execute(f"SELECT {_EDIT_STAMP_SQL}").fetchone()[0]
    if previous is None or stamp > previous:
        return stamp
    try:
        fmt = "%Y-%m-%d %H:%M:%S.%f" if "." in previous else "%Y-%m-%d %H:%M:%S"
        when = datetime.strptime(previous, fmt) + timedelta(milliseconds=1)
    except ValueError:
        # Not a stamp we wrote; the clock's value is the only honest answer.
        return stamp
    return f"{when:%Y-%m-%d %H:%M:%S}.{when.microsecond // 1000:03d}"


def _refuse_stale_edit(row) -> None:
    """409, naming what is actually stored, and writing nothing."""
    raise HTTPException(
        409,
        {
            "error": "stale_transcription",
            "message": (
                "This score's transcription changed somewhere else after you "
                "loaded it, so this save was not written."
            ),
            "updated_at": row["updated_at"] if row is not None else None,
            "source": row["source"] if row is not None else None,
        },
    )


@router.put(
    "/scores/{score_id}/transcription",
    tags=[TAG_TRANSCRIPTION],
    response_model=TranscriptionOut,
    responses={
        409: {
            "description": (
                "The stored edit is not the one `expected_updated_at` named - it "
                "changed, or was reverted, after this client loaded it. Nothing "
                "was written. `detail` carries `updated_at` and `source` for what "
                "is stored now (both null when the edited row is gone), so a "
                "client can offer to load it."
            )
        }
    },
)
def save_transcription(score_id: RowId, body: TranscriptionEditIn, request: Request = None):
    """Save a hand edit, replacing any earlier edit but never the extraction.
    Without `format`, content starting with `<` is MusicXML (schema-checked when
    configured; 422 if invalid). A stale `expected_updated_at` is a 409 with nothing
    written; the response's `updated_at` is the precondition for the next save."""
    fmt = body.format or _sniff_transcription_format(body.content)
    if fmt not in VALID_TRANSCRIPTION_FORMATS:
        raise HTTPException(
            422, f"format must be one of {sorted(VALID_TRANSCRIPTION_FORMATS)}")
    if fmt == "musicxml":
        _validate_musicxml_edit(body.content)
    # Outside the lock: reading a large score's bars is most of the cost.
    prepared = proof.prepare(connect(), score_id)
    new_bars = proof.read_bars(body.content, fmt)
    # write_tx, not tx: the precondition is checked then written, and tx()
    # only takes the write lock at the first DML statement.
    with write_tx() as conn:
        _refuse_display_only(_live_score_row(conn, score_id, "save a transcription for it"))
        current = conn.execute(
            "SELECT source, updated_at FROM transcriptions WHERE score_id = ? AND source = 'edited'",
            (score_id,),
        ).fetchone()
        if body.expected_updated_at is not None and (
            current is None or current["updated_at"] != body.expected_updated_at
        ):
            _refuse_stale_edit(current)
        found = proof.versions(conn, score_id, prepared)
        stamp = _edit_stamp(conn, current["updated_at"] if current is not None else None)
        conn.execute(
            """INSERT INTO transcriptions(score_id, format, content, source, updated_at)
               VALUES (?, ?, ?, 'edited', ?)
               ON CONFLICT(score_id, source) DO UPDATE SET
                   format = excluded.format, content = excluded.content,
                   updated_at = excluded.updated_at""",
            (score_id, fmt, body.content, stamp),
        )
        saved = proof.Version("edited", stamp, new_bars)
        proof.after_content_change(
            conn, score_id, found.get("edited") or found.get("extracted"), _username(request),
            {**found, "edited": saved})
    proof.remember(score_id, saved)
    conn = connect()
    row = conn.execute(
        "SELECT * FROM transcriptions WHERE score_id = ? AND source = 'edited'", (score_id,)
    ).fetchone()
    return _transcription_dict(row)


@router.delete(
    "/scores/{score_id}/transcription", tags=[TAG_TRANSCRIPTION], response_model=TranscriptionOut
)
def delete_transcription(score_id: RowId, request: Request = None):
    """Discard a hand edit, reverting to the extraction. Returns what remains, or 404
    if there's none; an edit already gone is not an error."""
    prepared = proof.prepare(connect(), score_id)
    # write_tx: the edit is read before it is deleted, to move the statuses.
    with write_tx() as conn:
        _live_score_row(conn, score_id, "throw away its hand-corrected transcription")
        found = proof.versions(conn, score_id, prepared)
        conn.execute(
            "DELETE FROM transcriptions WHERE score_id = ? AND source = 'edited'", (score_id,)
        )
        if "edited" in found:
            proof.after_content_change(conn, score_id, found.pop("edited"), _username(request),
                                       found)
    conn = connect()
    row = _transcription_row(conn, score_id)
    if not row:
        raise HTTPException(404, "no transcription for this score")
    return _transcription_dict(row)


# --- Bulk transcription: one background pass, polled like the scan ---


def _batch_process_one(score_id: int, reconvert: bool) -> dict:
    """One score's outcome for POST /transcribe/batch; a refusal is an outcome, not a
    raise. The row is read fresh, since a scan may have changed it."""
    conn = connect()
    row = conn.execute("SELECT * FROM scores WHERE id = ?", (score_id,)).fetchone()
    if not row:
        return {
            "score_id": score_id, "title": None, "outcome": "errored",
            "reason": "score not found", "bars_defective": None, "bars_measured": None,
        }
    title = row["title"]
    if row["deleted_at"] is not None:
        return {
            "score_id": score_id, "title": title, "outcome": "errored",
            "reason": f"{title} is in the trash, so bulk transcription skipped it",
            "bars_defective": None, "bars_measured": None,
        }
    if row["file_type"] != "pdf":
        return {
            "score_id": score_id, "title": title, "outcome": "errored",
            "reason": "transcription is only supported for pdf scores",
            "bars_defective": None, "bars_measured": None,
        }

    if row["display_only"]:
        return {
            "score_id": score_id, "title": title, "outcome": "display_only",
            "reason": _display_only_reason(row), "bars_defective": None, "bars_measured": None,
        }

    # An edited transcription is never overwritten, `reconvert` or not.
    sources = {
        r["source"]
        for r in conn.execute(
            "SELECT source FROM transcriptions WHERE score_id = ?", (score_id,)
        )
    }
    if "edited" in sources:
        return {
            "score_id": score_id, "title": title, "outcome": "already_transcribed",
            "reason": "has a hand-edited transcription, which bulk transcription never "
                      "overwrites",
            "bars_defective": None, "bars_measured": None,
        }
    if "extracted" in sources and not reconvert:
        return {
            "score_id": score_id, "title": title, "outcome": "already_transcribed",
            "reason": "already has an extracted transcription - pass reconvert to redo it",
            "bars_defective": None, "bars_measured": None,
        }

    path = _library_dir() / row["path"]
    if not path.is_file():
        return {
            "score_id": score_id, "title": title, "outcome": "errored",
            "reason": "file missing from library", "bars_defective": None, "bars_measured": None,
        }

    result = extract_pdf(path, time_signature=_supplied_time_signature(conn, score_id),
                         instrument_tuning=_assigned_instrument_tuning(conn, row))
    if result.crashed:
        return {
            "score_id": score_id, "title": title, "outcome": "errored",
            "reason": result.reason, "bars_defective": None, "bars_measured": None,
        }
    if not result.extractable:
        return {
            "score_id": score_id, "title": title, "outcome": "non_extractable",
            "reason": result.reason or "pdf is not extractable",
            "bars_defective": None, "bars_measured": None,
        }

    stored = _store_extraction_result(score_id, result)
    if stored is None:
        return {
            "score_id": score_id, "title": title, "outcome": "display_only",
            "reason": _display_only_reason(row), "bars_defective": None, "bars_measured": None,
        }
    return {
        "score_id": score_id, "title": title, "outcome": "transcribed", "reason": None,
        "bars_defective": stored.get("bars_defective"), "bars_measured": stored.get("bars_measured"),
    }


def _supplied_time_signature(conn, score_id: int) -> tuple[int, int] | None:
    """The time signature a person supplied for the stored extraction, or None, so a
    reconvert keeps it."""
    row = conn.execute(
        "SELECT confidence FROM transcriptions WHERE score_id = ? AND source = 'extracted'",
        (score_id,),
    ).fetchone()
    if row is None or not row["confidence"]:
        return None
    try:
        blob = json.loads(row["confidence"])
    except (TypeError, ValueError):
        return None
    if not isinstance(blob, dict) or blob.get("time_signature_source") != "manual override":
        return None
    ts = blob.get("time_signature")
    if not (isinstance(ts, list) and len(ts) == 2
            and all(isinstance(n, int) and not isinstance(n, bool) for n in ts)):
        return None
    try:
        _validate_time_signature((ts[0], ts[1]))
    except HTTPException:
        return None
    return ts[0], ts[1]


# The scan starts a bulk pass over the scores it added. scanner.py can't
# import this module (circular), so the callback is registered here.
scanner.register_transcribe_hook(_batch_process_one)


@router.post(
    "/transcribe/batch", tags=[TAG_TRANSCRIPTION], response_model=TranscribeBatchTriggerOut
)
def start_transcribe_batch(body: TranscribeBatchIn):
    """Start transcribing many scores in one background pass; poll GET
    /transcribe/batch/status. Every score gets an outcome with a reason; an edit is
    never replaced. `started: false` only while a batch is already running."""
    if body.score_ids and body.collection is not None:
        raise HTTPException(422, "give score_ids or collection, not both")
    conn = connect()
    if body.score_ids:
        # Not filtered: every id given gets its own outcome.
        score_ids = list(dict.fromkeys(body.score_ids))
    else:
        where, params = ["deleted_at IS NULL", "file_type = 'pdf'"], []
        if body.collection is not None:
            where.append("collection = ?")
            params.append(body.collection)
        rows = conn.execute(
            f"SELECT id FROM scores WHERE {' AND '.join(where)} ORDER BY id", params
        ).fetchall()
        score_ids = [r["id"] for r in rows]
    started = transcribe_batch.start_batch(_batch_process_one, score_ids, body.reconvert)
    return {"started": started, **transcribe_batch.batch_status()}


@router.get(
    "/transcribe/batch/status", tags=[TAG_TRANSCRIPTION], response_model=TranscribeBatchStatusOut
)
def get_transcribe_batch_status():
    """Where the latest bulk transcription pass stands, with each score's
    outcome so far."""
    return transcribe_batch.batch_status()
