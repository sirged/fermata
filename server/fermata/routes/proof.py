"""Proof routes: checking a transcription bar by bar against its page; the rules
are in fermata/proof.py."""

from fastapi import APIRouter, HTTPException, Request

from .. import proof
from ..api_models import ProofAnswerIn, ProofAnswerOut, ProofOut, ProofQueueOut
from ..db import connect, write_tx
from ..rows import _score_row
from ..wording import plural
from ._common import TAG_TRANSCRIPTION, RowId, _live_score_row, _username

router = APIRouter(prefix="/api")

_NO_TRANSCRIPTION = "no transcription for this score"


@router.get("/proof", tags=[TAG_TRANSCRIPTION], response_model=ProofQueueOut)
def get_proof_queue():
    """The proof queue: pieces with bars still to check, most first, and PDFs with no
    transcription yet. Trashed, missing and display-only scores are left out."""
    conn = connect()
    transcribed = conn.execute(
        """SELECT s.id, s.title, s.composer, s.collection FROM scores s
           WHERE s.deleted_at IS NULL AND s.missing_since IS NULL AND s.display_only = 0
             AND EXISTS (SELECT 1 FROM transcriptions t WHERE t.score_id = s.id)"""
    ).fetchall()
    counts = proof.library_counts(conn, [r["id"] for r in transcribed])
    pieces = []
    bars_checked = pieces_checked = 0
    for r in transcribed:
        to_check, checked = counts.get(r["id"], (0, 0))
        bars_checked += checked
        if to_check:
            pieces.append({**dict(r), "bars_to_check": to_check, "bars_checked": checked})
        elif checked:
            pieces_checked += 1
    pieces.sort(key=lambda p: (-p["bars_to_check"], p["title"].casefold(), p["id"]))
    untranscribed = [
        dict(r)
        for r in conn.execute(
            """SELECT s.id, s.title, s.composer FROM scores s
               WHERE s.deleted_at IS NULL AND s.missing_since IS NULL AND s.file_type = 'pdf'
                 AND s.display_only = 0
                 AND NOT EXISTS (SELECT 1 FROM transcriptions t WHERE t.score_id = s.id)
               ORDER BY s.title COLLATE NOCASE, s.id"""
        )
    ]
    return {
        "pieces": pieces,
        "untranscribed": untranscribed,
        "pieces_to_check": len(pieces),
        "bars_to_check": sum(p["bars_to_check"] for p in pieces),
        "bars_checked": bars_checked,
        "pieces_checked": pieces_checked,
    }


@router.get("/scores/{score_id}/proof", tags=[TAG_TRANSCRIPTION], response_model=ProofOut)
def get_proof(score_id: RowId):
    """Every bar of the shown transcription with its status, issues and page region;
    `groups` gathers bars sharing a `pattern_key` for one answer. 404 with no
    transcription."""
    conn = connect()
    _score_row(conn, score_id)
    view = proof.load(conn, score_id)
    if view is None:
        raise HTTPException(404, _NO_TRANSCRIPTION)
    if proof.needs_repair(conn, score_id, view):
        with write_tx() as wconn:
            proof.repair(wconn, score_id)
        view = proof.load(conn, score_id)
    return proof.proof_state(conn, score_id, view)


def _refuse_stale_answer(shown) -> None:
    raise HTTPException(
        409,
        {
            "error": "stale_proof",
            "message": (
                "This score's transcription changed after you loaded its bars, so "
                "this answer was not recorded."
            ),
            "updated_at": shown.updated_at,
            "source": shown.source,
        },
    )


@router.patch(
    "/scores/{score_id}/proof",
    tags=[TAG_TRANSCRIPTION],
    response_model=ProofAnswerOut,
    responses={
        409: {
            "description": (
                "`expected_transcription_updated_at` does not name the transcription "
                "shown now - it was edited, reverted or transcribed again after this "
                "client loaded its bars. Nothing was written. `detail` carries "
                "`updated_at` and `source` for what is shown now. Also answered for a "
                "score in the trash."
            )
        }
    },
)
def answer_proof(score_id: RowId, body: ProofAnswerIn, request: Request):
    """Set the status of the bars `bars` names, or of a `pattern_key` group's open bars
    (one with another issue is skipped). 422 for a bad selection, 404 with no
    transcription, 409 for a stale `expected_transcription_updated_at` or a trashed
    score; a refusal writes nothing."""
    note_given = "note" in body.model_fields_set
    note = body.note.strip() if body.note is not None else None
    prepared = proof.prepare(connect(), score_id)
    with write_tx() as conn:
        _live_score_row(conn, score_id, "record a check of its transcription")
        view = proof.load(conn, score_id, prepared)
        if view is None:
            raise HTTPException(404, _NO_TRANSCRIPTION)
        if (body.expected_transcription_updated_at is not None
                and body.expected_transcription_updated_at != view.shown.updated_at):
            _refuse_stale_answer(view.shown)
        if proof.needs_repair(conn, score_id, view):
            proof.repair(conn, score_id)
        skipped = []
        if body.pattern_key is not None:
            if not any(r["pattern_key"] == body.pattern_key
                       for records in view.issues.values() for r in records):
                raise HTTPException(
                    422, f"no bar of this transcription has an issue with pattern_key "
                         f"{body.pattern_key!r}")
            bars, skipped = proof.group_bars(view, proof.statuses_of(conn, score_id),
                                             body.pattern_key)
        else:
            outside = [bar for bar in body.bars if bar > view.total]
            if outside:
                raise HTTPException(
                    422, f"bar {outside[0]} is not in this transcription, which has "
                         f"{plural(view.total, 'bar')}")
            bars = body.bars
        proof.set_statuses(conn, score_id, view, bars, body.status, note,
                           _username(request), note_given)
    # The answer was checked against this content, so its bars needn't be
    # read again.
    state = proof.proof_state(connect(), score_id, view)
    return {**state, "answered_bars": list(bars), "skipped_bars": skipped,
            "skipped": len(skipped)}
