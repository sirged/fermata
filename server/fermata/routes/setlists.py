"""Setlists: ordered collections of scores a player works through."""

from fastapi import APIRouter, HTTPException

from .. import names
from ..api_models import (
    MAX_SETLIST_NAME_CHARS,
    SetlistAddIn,
    SetlistDeleteOut,
    SetlistDetailOut,
    SetlistIn,
    SetlistOrderIn,
    SetlistOut,
    SetlistPatch,
)
from ..db import DEFAULT_OWNER, connect, write_tx
from ._common import TAG_SETLISTS, RowId, _live_score_row, _with_tags

router = APIRouter(prefix="/api")


# A trashed score stays a member but can't be added; a purged one leaves by cascade.


def _setlist_name(name: str) -> str:
    try:
        return names.clean_name(name, what="a setlist", max_chars=MAX_SETLIST_NAME_CHARS)
    except ValueError as e:
        raise HTTPException(422, str(e)) from None


def _setlist_row(conn, setlist_id: int):
    row = conn.execute(
        "SELECT * FROM setlists WHERE id = ? AND owner = ?", (setlist_id, DEFAULT_OWNER)
    ).fetchone()
    if not row:
        raise HTTPException(404, "setlist not found")
    return row


def _setlist_member_ids(conn, setlist_id: int) -> list[int]:
    """The setlist's member score ids in stored order."""
    return [
        r["score_id"]
        for r in conn.execute(
            "SELECT score_id FROM setlist_scores WHERE setlist_id = ? ORDER BY position, score_id",
            (setlist_id,),
        )
    ]


def _setlist_members(conn, setlist_id: int) -> list[dict]:
    """The ordered members, trashed ones included, each a `position` and the whole
    score (`position` stays off the score dict, which response_model would strip)."""
    member_rows = conn.execute(
        "SELECT score_id, position FROM setlist_scores WHERE setlist_id = ? "
        "ORDER BY position, score_id",
        (setlist_id,),
    ).fetchall()
    if not member_rows:
        return []
    ids = [r["score_id"] for r in member_rows]
    placeholders = ",".join("?" * len(ids))
    by_id = {
        r["id"]: r
        for r in conn.execute(f"SELECT * FROM scores WHERE id IN ({placeholders})", ids)
    }
    # In member order: _with_tags returns a list aligned to its input.
    ordered = [by_id[i] for i in ids]
    scored = _with_tags(conn, ordered)
    return [
        {"position": m["position"], "score": s}
        for m, s in zip(member_rows, scored, strict=True)
    ]


def _setlist_dict(conn, setlist_id: int) -> dict:
    row = _setlist_row(conn, setlist_id)
    d = dict(row)
    d["scores"] = _setlist_members(conn, setlist_id)
    return d


def _setlist_summary(conn, row) -> dict:
    d = dict(row)
    d["score_count"] = conn.execute(
        "SELECT COUNT(*) AS n FROM setlist_scores WHERE setlist_id = ?", (row["id"],)
    ).fetchone()["n"]
    return d


def _touch_setlist(conn, setlist_id: int) -> None:
    conn.execute(
        "UPDATE setlists SET updated_at = datetime('now') WHERE id = ?", (setlist_id,)
    )


@router.get("/setlists", tags=[TAG_SETLISTS], response_model=list[SetlistOut])
def list_setlists():
    """Every setlist, most recently created first, each with the number of
    scores it holds. The ordered scores are on the detail endpoint."""
    conn = connect()
    rows = conn.execute(
        """SELECT s.*, COUNT(m.setlist_id) AS score_count FROM setlists s
           LEFT JOIN setlist_scores m ON m.setlist_id = s.id
           WHERE s.owner = ? GROUP BY s.id ORDER BY s.created_at DESC, s.id DESC""",
        (DEFAULT_OWNER,),
    ).fetchall()
    return [dict(r) for r in rows]


@router.post("/setlists", tags=[TAG_SETLISTS], response_model=SetlistOut)
def create_setlist(body: SetlistIn):
    """Make a new, empty setlist with the given name. Names needn't be
    unique."""
    name = _setlist_name(body.name)
    with write_tx() as conn:
        cur = conn.execute(
            "INSERT INTO setlists(owner, name) VALUES (?, ?)", (DEFAULT_OWNER, name)
        )
        setlist_id = cur.lastrowid
        summary = _setlist_summary(conn, _setlist_row(conn, setlist_id))
    return summary


@router.get("/setlists/{setlist_id}", tags=[TAG_SETLISTS], response_model=SetlistDetailOut)
def get_setlist(setlist_id: RowId):
    """One setlist and its scores, in order. A member whose score is in the
    trash is still here, marked by its `score.deleted_at`."""
    conn = connect()
    return _setlist_dict(conn, setlist_id)


@router.patch("/setlists/{setlist_id}", tags=[TAG_SETLISTS], response_model=SetlistDetailOut)
def rename_setlist(setlist_id: RowId, patch: SetlistPatch):
    """Rename a setlist. Returns the setlist with its scores, as GET does."""
    name = _setlist_name(patch.name)
    with write_tx() as conn:
        _setlist_row(conn, setlist_id)
        conn.execute(
            "UPDATE setlists SET name = ?, updated_at = datetime('now') WHERE id = ? AND owner = ?",
            (name, setlist_id, DEFAULT_OWNER),
        )
        detail = _setlist_dict(conn, setlist_id)
    return detail


@router.delete("/setlists/{setlist_id}", tags=[TAG_SETLISTS], response_model=SetlistDeleteOut)
def delete_setlist(setlist_id: RowId):
    """Delete a setlist; its scores stay in the library and any other setlist."""
    with write_tx() as conn:
        _setlist_row(conn, setlist_id)
        untouched = conn.execute(
            "SELECT COUNT(*) AS n FROM setlist_scores WHERE setlist_id = ?", (setlist_id,)
        ).fetchone()["n"]
        # The membership rows go by cascade.
        conn.execute(
            "DELETE FROM setlists WHERE id = ? AND owner = ?", (setlist_id, DEFAULT_OWNER)
        )
    return {"deleted": setlist_id, "scores_untouched": untouched}


@router.post(
    "/setlists/{setlist_id}/scores", tags=[TAG_SETLISTS], response_model=SetlistDetailOut
)
def add_setlist_score(setlist_id: RowId, body: SetlistAddIn):
    """Add a score at the end of a setlist; 409 if it is already there or in the trash."""
    with write_tx() as conn:
        _setlist_row(conn, setlist_id)
        # 404 if the score doesn't exist, 409 if it is in the trash.
        _live_score_row(conn, body.score_id, "add a score that is in the trash to a setlist")
        already = conn.execute(
            "SELECT 1 FROM setlist_scores WHERE setlist_id = ? AND score_id = ?",
            (setlist_id, body.score_id),
        ).fetchone()
        if already:
            raise HTTPException(409, "that score is already in this setlist")
        next_position = conn.execute(
            "SELECT COALESCE(MAX(position), 0) + 1 AS p FROM setlist_scores WHERE setlist_id = ?",
            (setlist_id,),
        ).fetchone()["p"]
        conn.execute(
            "INSERT INTO setlist_scores(setlist_id, score_id, position) VALUES (?, ?, ?)",
            (setlist_id, body.score_id, next_position),
        )
        _touch_setlist(conn, setlist_id)
        detail = _setlist_dict(conn, setlist_id)
    return detail


@router.delete(
    "/setlists/{setlist_id}/scores/{score_id}",
    tags=[TAG_SETLISTS],
    response_model=SetlistDetailOut,
)
def remove_setlist_score(setlist_id: RowId, score_id: RowId):
    """Remove a score from a setlist (the score itself stays); 404 if it isn't a member."""
    with write_tx() as conn:
        _setlist_row(conn, setlist_id)
        cur = conn.execute(
            "DELETE FROM setlist_scores WHERE setlist_id = ? AND score_id = ?",
            (setlist_id, score_id),
        )
        if cur.rowcount == 0:
            raise HTTPException(404, "that score is not in this setlist")
        _touch_setlist(conn, setlist_id)
        detail = _setlist_dict(conn, setlist_id)
    return detail


@router.put("/setlists/{setlist_id}/order", tags=[TAG_SETLISTS], response_model=SetlistDetailOut)
def reorder_setlist(setlist_id: RowId, body: SetlistOrderIn):
    """Set a setlist's order: `score_ids` must be exactly the current members (trashed
    ones included), each once; anything else is a 422."""
    with write_tx() as conn:
        _setlist_row(conn, setlist_id)
        current = _setlist_member_ids(conn, setlist_id)
        wanted = list(body.score_ids)
        if len(set(wanted)) != len(wanted):
            raise HTTPException(422, "the order lists a score more than once")
        if set(wanted) != set(current):
            raise HTTPException(
                422,
                "the order must be exactly the scores currently in this setlist - it is "
                f"missing or adds scores (setlist has {len(current)} scores, order lists "
                f"{len(wanted)})",
            )
        # 1-based. position has no unique constraint, so one-at-a-time writes
        # can't collide.
        for index, score_id in enumerate(wanted, start=1):
            conn.execute(
                "UPDATE setlist_scores SET position = ? WHERE setlist_id = ? AND score_id = ?",
                (index, setlist_id, score_id),
            )
        _touch_setlist(conn, setlist_id)
        detail = _setlist_dict(conn, setlist_id)
    return detail
