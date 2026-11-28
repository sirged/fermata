"""Trainer routes: drill attempt results and named drill scopes; the rules are in
fermata/trainer.py."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query

from .. import practice, trainer
from ..api_models import (
    SQLITE_MAX_INTEGER,
    TrainerAttemptIn,
    TrainerAttemptListOut,
    TrainerAttemptOut,
    TrainerChordAttemptIn,
    TrainerChordAttemptListOut,
    TrainerChordAttemptOut,
    TrainerPresetDeleteOut,
    TrainerPresetIn,
    TrainerPresetOut,
)
from ..db import DEFAULT_OWNER, connect, write_tx
from ..rows import _ATTEMPT_COLUMNS, _CHORD_ATTEMPT_COLUMNS
from ._common import TAG_TRAINER, RowId, _session_row, _trainer_preset_row

router = APIRouter(prefix="/api")


# --- Trainer: per-attempt fretboard drill results ---


@router.post("/trainer/attempts", tags=[TAG_TRAINER], response_model=TrainerAttemptOut)
def log_trainer_attempt(body: TrainerAttemptIn):
    """Record one fretboard drill question; `correct` is computed here, never taken
    from the request."""
    with write_tx() as conn:
        if body.session_id is not None:
            _session_row(conn, body.session_id)
        try:
            values = trainer.normalise_attempt(**{
                k: v for k, v in body.model_dump().items() if k != "session_id"
            })
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        values["session_id"] = body.session_id
        columns = ", ".join(_ATTEMPT_COLUMNS)
        placeholders = ", ".join("?" * len(_ATTEMPT_COLUMNS))
        row = conn.execute(
            f"""INSERT INTO trainer_attempts(owner, {columns})
                VALUES (?, {placeholders})
                RETURNING *""",
            [DEFAULT_OWNER, *(values[c] for c in _ATTEMPT_COLUMNS)],
        ).fetchone()
        return trainer.attempt_dict(row)


@router.get("/trainer/attempts", tags=[TAG_TRAINER], response_model=TrainerAttemptListOut)
def list_trainer_attempts(
    drill: str = "",
    direction: str = "",
    correct: bool | None = None,
    session_id: Annotated[int | None, Query(ge=1, le=SQLITE_MAX_INTEGER)] = None,
    limit: int = practice.DEFAULT_SESSION_LIMIT,
):
    """Every fretboard drill question, newest first, filterable by drill, direction,
    correctness or session."""
    if not 1 <= limit <= practice.MAX_SESSION_LIMIT:
        raise HTTPException(422, f"limit must be between 1 and {practice.MAX_SESSION_LIMIT}")
    if drill and drill not in trainer.DRILLS:
        raise HTTPException(422, f"drill must be one of {list(trainer.DRILLS)}")
    if direction and direction not in trainer.DIRECTIONS:
        raise HTTPException(422, f"direction must be one of {list(trainer.DIRECTIONS)}")
    where = ["owner = ?"]
    params: list = [DEFAULT_OWNER]
    if drill:
        where.append("drill = ?")
        params.append(drill)
    if direction:
        where.append("direction = ?")
        params.append(direction)
    if correct is not None:
        where.append("correct = ?")
        params.append(1 if correct else 0)
    if session_id is not None:
        where.append("session_id = ?")
        params.append(session_id)
    filters = " AND ".join(where)
    conn = connect()
    rows = conn.execute(
        f"""SELECT * FROM trainer_attempts WHERE {filters}
             ORDER BY created_at DESC, id DESC LIMIT ?""",
        [*params, limit],
    ).fetchall()
    total = conn.execute(
        f"SELECT COUNT(*) AS n FROM trainer_attempts WHERE {filters}", params
    ).fetchone()["n"]
    return {
        "attempts": [trainer.attempt_dict(r) for r in rows],
        "total": total,
        "truncated": total > len(rows),
    }


# --- Trainer: per-attempt chord flash card results ---


@router.post("/trainer/chord-attempts", tags=[TAG_TRAINER], response_model=TrainerChordAttemptOut)
def log_trainer_chord_attempt(body: TrainerChordAttemptIn):
    """Record one chord flash card question; `correct` (same notes) is computed here,
    never taken from the request."""
    with write_tx() as conn:
        if body.session_id is not None:
            _session_row(conn, body.session_id)
        try:
            values = trainer.normalise_chord_attempt(**{
                k: v for k, v in body.model_dump().items() if k != "session_id"
            })
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        values["session_id"] = body.session_id
        columns = ", ".join(_CHORD_ATTEMPT_COLUMNS)
        placeholders = ", ".join("?" * len(_CHORD_ATTEMPT_COLUMNS))
        row = conn.execute(
            f"""INSERT INTO trainer_chord_attempts(owner, {columns})
                VALUES (?, {placeholders})
                RETURNING *""",
            [DEFAULT_OWNER, *(values[c] for c in _CHORD_ATTEMPT_COLUMNS)],
        ).fetchone()
        return trainer.chord_attempt_dict(row)


@router.get("/trainer/chord-attempts", tags=[TAG_TRAINER], response_model=TrainerChordAttemptListOut)
def list_trainer_chord_attempts(
    drill: str = "",
    direction: str = "",
    correct: bool | None = None,
    root: str = "",
    quality: str = "",
    session_id: Annotated[int | None, Query(ge=1, le=SQLITE_MAX_INTEGER)] = None,
    limit: int = practice.DEFAULT_SESSION_LIMIT,
):
    """Every chord flash card question, newest first, filterable by drill, direction,
    correctness, the chord asked or session."""
    if not 1 <= limit <= practice.MAX_SESSION_LIMIT:
        raise HTTPException(422, f"limit must be between 1 and {practice.MAX_SESSION_LIMIT}")
    if drill and drill not in trainer.CHORD_DRILLS:
        raise HTTPException(422, f"drill must be one of {list(trainer.CHORD_DRILLS)}")
    if direction and direction not in trainer.CHORD_DIRECTIONS:
        raise HTTPException(422, f"direction must be one of {list(trainer.CHORD_DIRECTIONS)}")
    if root and root not in trainer.PITCH_CLASSES:
        raise HTTPException(422, f"root must be one of {list(trainer.PITCH_CLASSES)}")
    if quality and quality not in trainer.CHORD_QUALITIES:
        raise HTTPException(422, f"quality must be one of {list(trainer.CHORD_QUALITIES)}")
    where = ["owner = ?"]
    params: list = [DEFAULT_OWNER]
    if drill:
        where.append("drill = ?")
        params.append(drill)
    if direction:
        where.append("direction = ?")
        params.append(direction)
    if correct is not None:
        where.append("correct = ?")
        params.append(1 if correct else 0)
    if root:
        where.append("target_root = ?")
        params.append(root)
    if quality:
        where.append("target_quality = ?")
        params.append(quality)
    if session_id is not None:
        where.append("session_id = ?")
        params.append(session_id)
    filters = " AND ".join(where)
    conn = connect()
    rows = conn.execute(
        f"""SELECT * FROM trainer_chord_attempts WHERE {filters}
             ORDER BY created_at DESC, id DESC LIMIT ?""",
        [*params, limit],
    ).fetchall()
    total = conn.execute(
        f"SELECT COUNT(*) AS n FROM trainer_chord_attempts WHERE {filters}", params
    ).fetchone()["n"]
    return {
        "attempts": [trainer.chord_attempt_dict(r) for r in rows],
        "total": total,
        "truncated": total > len(rows),
    }


# --- Named drill scopes; no update route: save under a new name, delete the old ---


def _trainer_preset_strings(conn, preset_id: int) -> list[int]:
    return [
        r["string_number"]
        for r in conn.execute(
            "SELECT string_number FROM trainer_scope_preset_strings "
            "WHERE preset_id = ? ORDER BY string_number",
            (preset_id,),
        )
    ]


def _trainer_preset_dict(conn, row) -> dict:
    return trainer.preset_dict(row, _trainer_preset_strings(conn, row["id"]))


@router.get("/trainer/presets", tags=[TAG_TRAINER], response_model=list[TrainerPresetOut])
def list_trainer_presets():
    """Every named drill scope, newest first, with its strings."""
    conn = connect()
    rows = conn.execute(
        "SELECT * FROM trainer_scope_presets WHERE owner = ? ORDER BY created_at DESC, id DESC",
        (DEFAULT_OWNER,),
    ).fetchall()
    return [_trainer_preset_dict(conn, r) for r in rows]


@router.post("/trainer/presets", tags=[TAG_TRAINER], response_model=TrainerPresetOut)
def create_trainer_preset(body: TrainerPresetIn):
    """Save a drill scope under a name; a name already in use, ignoring case, is a 409."""
    try:
        values = trainer.normalise_preset(**body.model_dump())
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
    preset = values["preset"]
    with write_tx() as conn:
        clash = conn.execute(
            "SELECT id FROM trainer_scope_presets WHERE owner = ? AND name = ? COLLATE NOCASE",
            (DEFAULT_OWNER, preset["name"]),
        ).fetchone()
        if clash:
            raise HTTPException(409, f"there is already a preset called {preset['name']}")
        columns = ", ".join(preset)
        placeholders = ", ".join("?" * len(preset))
        row = conn.execute(
            f"""INSERT INTO trainer_scope_presets(owner, {columns})
                VALUES (?, {placeholders}) RETURNING *""",
            [DEFAULT_OWNER, *preset.values()],
        ).fetchone()
        conn.executemany(
            "INSERT INTO trainer_scope_preset_strings(preset_id, string_number) VALUES (?, ?)",
            [(row["id"], n) for n in values["strings"]],
        )
        return _trainer_preset_dict(conn, row)


@router.delete(
    "/trainer/presets/{preset_id}", tags=[TAG_TRAINER], response_model=TrainerPresetDeleteOut
)
def delete_trainer_preset(preset_id: RowId):
    """Delete a named scope and its string set. The practice logged under it
    is kept, losing only the reference; `sessions_kept` counts it."""
    with write_tx() as conn:
        _trainer_preset_row(conn, preset_id)
        kept = conn.execute(
            "SELECT COUNT(*) AS n FROM practice_sessions WHERE preset_id = ? AND owner = ?",
            (preset_id, DEFAULT_OWNER),
        ).fetchone()["n"]
        conn.execute(
            "DELETE FROM trainer_scope_presets WHERE id = ? AND owner = ?",
            (preset_id, DEFAULT_OWNER),
        )
    return {"deleted": preset_id, "sessions_kept": kept}
