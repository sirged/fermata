"""Practice: sessions (what happened), goals (what was intended), the reviews
built from them, and how one piece is going."""

from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Response

from .. import practice
from ..api_models import (
    SQLITE_MAX_INTEGER,
    CurrentGoalOut,
    GoalDeleteOut,
    GoalIn,
    GoalListOut,
    GoalOut,
    GoalPatch,
    LogPracticeOut,
    PracticeHistoryOut,
    PracticeIn,
    PracticeReviewOut,
    PracticeSessionOut,
    PracticeSummaryOut,
    ScorePracticeOut,
    ScoreProgressOut,
    SessionDeleteOut,
    SessionIn,
    SessionListOut,
    SessionPatch,
)
from ..db import DEFAULT_OWNER, connect, write_tx
from ..rows import _GOAL_INPUT_FIELDS, _SESSION_COLUMNS, _score_row, _server_today
from ._common import (
    TAG_PRACTICE,
    RowId,
    _live_score_row,
    _session_row,
    _today,
    _trainer_preset_row,
)
from .settings import get_settings

router = APIRouter(prefix="/api")


# --- Practice sessions and goals; the rules live in fermata/practice.py ---


def _week_starts_on() -> str:
    return get_settings()["week_starts_on"]


def _practice_totals(conn, score_id: int):
    # Scoped to the owner like every other practice query.
    row = conn.execute(
        f"""SELECT COUNT(*) AS session_count, COALESCE(SUM(p.seconds), 0) AS practice_seconds,
                   MAX({practice.LOCAL_DATE_SQL}) AS last_practiced
            FROM practice_sessions p WHERE p.owner = ? AND p.score_id = ?""",
        (DEFAULT_OWNER, score_id),
    ).fetchone()
    return dict(row)


def _normalise_session(
    conn, fields: dict, allow_missing_score: bool = False, check_day_window: bool = True
) -> dict:
    if fields.get("score_id") is not None:
        _live_score_row(conn, fields["score_id"], "log practice against it")
    if fields.get("preset_id") is not None:
        # Checked here so a missing preset is a 404, not an IntegrityError 500.
        _trainer_preset_row(conn, fields["preset_id"])
    try:
        return practice.normalise_session(
            recorded_on=_server_today(),
            allow_missing_score=allow_missing_score,
            check_day_window=check_day_window,
            **fields,
        )
    except ValueError as e:
        raise HTTPException(422, str(e)) from None


def _insert_session(conn, values: dict, key=None):
    """Store a session and return the row (from the INSERT, so a concurrent delete
    can't make it a 404). `key` is (client_key, fingerprint) or None."""
    client_key, fingerprint = key or (None, None)
    columns = ", ".join(_SESSION_COLUMNS)
    placeholders = ", ".join("?" * len(_SESSION_COLUMNS))
    return conn.execute(
        f"""INSERT INTO practice_sessions(owner, started_at, client_key, client_fingerprint,
                                          {columns})
            VALUES (?, datetime('now'), ?, ?, {placeholders})
            RETURNING *""",
        [DEFAULT_OWNER, client_key, fingerprint, *(values[c] for c in _SESSION_COLUMNS)],
    ).fetchone()


# Set on the answer to a POST whose idempotency key was already stored, so a
# client can tell a replay from a fresh write without comparing rows.
REPLAYED_HEADER = "Idempotent-Replayed"


def _request_key(body, route: str, path_score_id: int | None = None):
    """The request's (client_key, fingerprint), or None without a key. The
    fingerprint covers the route and the whole body."""
    if body.client_key is None:
        return None
    return body.client_key, practice.request_fingerprint(
        route, path_score_id, body.model_dump(exclude={"client_key"})
    )


def _session_for_key(conn, key, response: Response):
    """The session this owner already created with this key, or None; 422 for a key
    used on another request, 410 for a deleted one. Checked before the request is,
    so a retry finds its session even if the request would now be refused."""
    if key is None:
        return None
    client_key, fingerprint = key
    row = conn.execute(
        "SELECT * FROM practice_sessions WHERE owner = ? AND client_key = ?",
        (DEFAULT_OWNER, client_key),
    ).fetchone()
    if row is None:
        # Logging it again would undo the deletion.
        deleted = conn.execute(
            "SELECT 1 FROM practice_session_tombstones WHERE owner = ? AND client_key = ?",
            (DEFAULT_OWNER, client_key),
        ).fetchone()
        if deleted is not None:
            raise HTTPException(
                410,
                "the session logged under this client_key has since been deleted - sending "
                "it again does not bring it back, and new practice needs a new key",
            )
        return None
    # Archives from before fingerprints restore a key without one.
    stored = row["client_fingerprint"]
    if stored is not None and stored != fingerprint:
        raise HTTPException(
            422,
            "this client_key was already used for a different request - a retry has to "
            "send the same body to the same address, and new practice needs a new key",
        )
    response.headers[REPLAYED_HEADER] = "true"
    return row


@router.post(
    "/scores/{score_id}/practice", tags=[TAG_PRACTICE], response_model=LogPracticeOut
)
def log_practice(score_id: RowId, body: PracticeIn, response: Response):
    """Log a practice session against this score, returned with its recent sessions
    and totals. A repeated `client_key` returns the stored session (422 if reused on
    another request)."""
    with write_tx() as conn:
        key = _request_key(body, "score", score_id)
        existing = _session_for_key(conn, key, response)
        if existing is not None:
            session = practice.session_dict(existing)
        else:
            _live_score_row(conn, score_id, "log practice against it")
            fields = body.model_dump(exclude={"client_key"})
            fields["score_id"] = score_id
            values = _normalise_session(conn, fields)
            # The stored row, which carries the id and the attributed day.
            session = practice.session_dict(_insert_session(conn, values, key))
        totals = {
            "sessions": [
                practice.session_dict(r) for r in _recent_sessions(conn, score_id)
            ],
            **_practice_totals(conn, score_id),
        }
    return {"session": session, **totals}


def _recent_sessions(conn, score_id: int):
    # Newest practice day first; started_at alone would put a back-dated
    # session above today's.
    return conn.execute(
        f"""SELECT * FROM practice_sessions p WHERE p.owner = ? AND p.score_id = ?
        ORDER BY {practice.LOCAL_DATE_SQL} DESC, p.started_at DESC, p.id DESC LIMIT 50""",
        (DEFAULT_OWNER, score_id),
    ).fetchall()


@router.get(
    "/scores/{score_id}/practice", tags=[TAG_PRACTICE], response_model=ScorePracticeOut
)
def get_practice(score_id: RowId):
    """This score's recent sessions (up to 50) and its all-time totals."""
    conn = connect()
    _score_row(conn, score_id)
    return {
        "sessions": [practice.session_dict(r) for r in _recent_sessions(conn, score_id)],
        **_practice_totals(conn, score_id),
    }


@router.post("/practice/sessions", tags=[TAG_PRACTICE], response_model=PracticeSessionOut)
def log_session(body: SessionIn, response: Response):
    """Log practice, against a piece or not: `score_id` is required only for 'piece'.
    A repeated `client_key` returns the stored session (422 if reused on another request)."""
    with write_tx() as conn:
        key = _request_key(body, "sessions")
        existing = _session_for_key(conn, key, response)
        if existing is not None:
            return practice.session_dict(existing)
        values = _normalise_session(conn, body.model_dump(exclude={"client_key"}))
        return practice.session_dict(_insert_session(conn, values, key))


# How long a deleted session's key is kept: the whole window a new session's
# day may fall in, plus one.
TOMBSTONE_KEEP_DAYS = practice.MAX_BACKDATE_DAYS + practice.MAX_FUTURE_DAYS + 1


def _refuse_if_changed_elsewhere(row, patch: SessionPatch, values: dict) -> None:
    """409 when a field named in `expected` holds a value its sender never had there,
    unless it already holds what this patch writes."""
    written = patch.model_fields_set - {"expected"}
    for name, seen in (patch.expected or {}).items():
        stored = row[name]
        if stored in seen:
            continue
        if name in written and stored == values[name]:
            continue
        raise HTTPException(
            409,
            f"this session's {name} has changed since this client last saw it, so the "
            "patch was not applied - read the session again before changing it",
        )


@router.patch(
    "/practice/sessions/{session_id}", tags=[TAG_PRACTICE], response_model=PracticeSessionOut
)
def patch_session(session_id: RowId, patch: SessionPatch):
    """Add or correct detail on a logged session; an explicit null clears a field. The
    merged record is re-validated, the day's age only if `local_date` changes. A field
    `expected` names that holds none of its values, and not the value being written,
    is a 409 with nothing changed."""
    with write_tx() as conn:
        row = _session_row(conn, session_id)
        # Rebuilt whole: `to_bar` alone means nothing without `from_bar`.
        fields = {c: row[c] for c in _SESSION_COLUMNS}
        for name in patch.model_fields_set - {"expected"}:
            fields[name] = getattr(patch, name)
        # Granted from the stored row, so a patch can't create that state.
        values = _normalise_session(
            conn,
            fields,
            allow_missing_score=practice.is_orphaned(row["activity"], row["score_id"]),
            # Re-checking a stored old date would make old sessions uneditable.
            check_day_window="local_date" in patch.model_fields_set,
        )
        _refuse_if_changed_elsewhere(row, patch, values)
        assignments = ", ".join(f"{c} = ?" for c in _SESSION_COLUMNS)
        updated = conn.execute(
            f"""UPDATE practice_sessions SET {assignments}
                 WHERE id = ? AND owner = ? RETURNING *""",
            [*(values[c] for c in _SESSION_COLUMNS), session_id, DEFAULT_OWNER],
        ).fetchone()
        return practice.session_dict(updated)


@router.delete(
    "/practice/sessions/{session_id}", tags=[TAG_PRACTICE], response_model=SessionDeleteOut
)
def delete_session(session_id: RowId):
    """Remove a session that shouldn't be in the record; a create resent under its
    `client_key` is then a 410."""
    with write_tx() as conn:
        row = _session_row(conn, session_id)
        if row["client_key"] is not None:
            # So a retry of the request that made it can't make it again.
            conn.execute(
                """INSERT OR IGNORE INTO practice_session_tombstones(owner, client_key, deleted_at)
                   VALUES (?, ?, datetime('now'))""",
                (DEFAULT_OWNER, row["client_key"]),
            )
        # A tombstone older than any day a create may name is no longer needed.
        conn.execute(
            """DELETE FROM practice_session_tombstones
                WHERE owner = ? AND deleted_at < datetime('now', ?)""",
            (DEFAULT_OWNER, f"-{TOMBSTONE_KEEP_DAYS} days"),
        )
        conn.execute(
            "DELETE FROM practice_sessions WHERE id = ? AND owner = ?",
            (session_id, DEFAULT_OWNER),
        )
    return {"deleted": session_id}


@router.get("/practice/sessions", tags=[TAG_PRACTICE], response_model=SessionListOut)
def list_sessions(
    start: str = "",
    end: str = "",
    score_id: Annotated[int | None, Query(ge=1, le=SQLITE_MAX_INTEGER)] = None,
    activity: str = "",
    limit: int = practice.DEFAULT_SESSION_LIMIT,
    preset_id: Annotated[int | None, Query(ge=1, le=SQLITE_MAX_INTEGER)] = None,
):
    """Sessions across all practice, newest day first, filtered by day, score,
    activity or `preset_id` (a named drill scope)."""
    if not 1 <= limit <= practice.MAX_SESSION_LIMIT:
        raise HTTPException(422, f"limit must be between 1 and {practice.MAX_SESSION_LIMIT}")
    if activity and activity not in practice.ACTIVITIES:
        raise HTTPException(422, f"activity must be one of {sorted(practice.ACTIVITIES)}")
    where = ["p.owner = ?"]
    params: list = [DEFAULT_OWNER]
    for value, field, comparison in ((start, "start", ">="), (end, "end", "<=")):
        if value:
            try:
                day = practice.parse_day(value, field)
            except ValueError as e:
                raise HTTPException(422, str(e)) from None
            where.append(f"{practice.LOCAL_DATE_SQL} {comparison} ?")
            params.append(day.isoformat())
    if score_id is not None:
        where.append("p.score_id = ?")
        params.append(score_id)
    if activity:
        where.append("p.activity = ?")
        params.append(activity)
    if preset_id is not None:
        where.append("p.preset_id = ?")
        params.append(preset_id)
    conn = connect()
    filters = " AND ".join(where)
    rows = conn.execute(
        f"""SELECT p.*, s.title AS score_title,
                   s.deleted_at IS NOT NULL AS score_deleted
              FROM practice_sessions p LEFT JOIN scores s ON s.id = p.score_id
             WHERE {filters}
          ORDER BY {practice.LOCAL_DATE_SQL} DESC, p.started_at DESC, p.id DESC
             LIMIT ?""",
        [*params, limit],
    ).fetchall()
    # The total matched, so a list cut at the limit doesn't read as complete.
    total = conn.execute(
        f"SELECT COUNT(*) AS n FROM practice_sessions p WHERE {filters}", params
    ).fetchone()["n"]
    return {
        "sessions": [practice.session_dict(r) for r in rows],
        "total": total,
        "truncated": total > len(rows),
    }


@router.get("/practice/summary", tags=[TAG_PRACTICE], response_model=PracticeSummaryOut)
def practice_summary(today: str | None = None):
    """The last seven practice days (`today` and the six before), for the practice
    page's "Last 7 days" section."""
    end = _today(today)
    start = (end - timedelta(days=6)).isoformat()
    end_s = end.isoformat()
    conn = connect()
    # Scoped to the owner like every other practice query.
    week = conn.execute(
        f"""SELECT COALESCE(SUM(p.seconds), 0) AS total_seconds, COUNT(*) AS session_count
            FROM practice_sessions p
            WHERE p.owner = ? AND {practice.LOCAL_DATE_SQL} BETWEEN ? AND ?""",
        (DEFAULT_OWNER, start, end_s),
    ).fetchone()
    # A deleted score is still counted (the hours were spent, and the totals
    # must add up to week_seconds) but flagged, so a client doesn't link to it.
    top = conn.execute(
        f"""SELECT s.id, s.title, SUM(p.seconds) AS practice_seconds,
                   s.deleted_at IS NOT NULL AS deleted
            FROM practice_sessions p JOIN scores s ON s.id = p.score_id
            WHERE p.owner = ? AND {practice.LOCAL_DATE_SQL} BETWEEN ? AND ?
            GROUP BY p.score_id ORDER BY practice_seconds DESC LIMIT 5""",
        (DEFAULT_OWNER, start, end_s),
    ).fetchall()
    return {
        "week_seconds": week["total_seconds"],
        "week_sessions": week["session_count"],
        "top_scores": [{**dict(r), "deleted": bool(r["deleted"])} for r in top],
    }


@router.get("/practice/history", tags=[TAG_PRACTICE], response_model=PracticeHistoryOut)
def practice_history(days: int = practice.DEFAULT_HISTORY_DAYS, today: str | None = None):
    """Where the time went over up to three months: by day, piece and kind of work."""
    if not 1 <= days <= practice.MAX_HISTORY_DAYS:
        raise HTTPException(422, f"days must be between 1 and {practice.MAX_HISTORY_DAYS}")
    end = _today(today)
    start = end - timedelta(days=days - 1)
    conn = connect()
    return {
        "start": start.isoformat(),
        "end": end.isoformat(),
        **practice.period_facts(conn, start.isoformat(), end.isoformat()),
        **practice.time_spent(conn, start.isoformat(), end.isoformat()),
    }

_GOAL_COLUMNS = _GOAL_INPUT_FIELDS


def _goal_row(conn, goal_id: int):
    row = conn.execute(
        "SELECT * FROM practice_goals WHERE id = ? AND owner = ?",
        (goal_id, DEFAULT_OWNER),
    ).fetchone()
    if not row:
        raise HTTPException(404, "goal not found")
    return row


def _normalise_goal(conn, fields: dict, allow_missing_score: bool = False) -> dict:
    if fields.get("score_id") is not None:
        _live_score_row(conn, fields["score_id"], "set a goal about it")
    try:
        return practice.normalise_goal(allow_missing_score=allow_missing_score, **fields)
    except ValueError as e:
        raise HTTPException(422, str(e)) from None


@router.post("/practice/goals", tags=[TAG_PRACTICE], response_model=GoalOut)
def set_goal(body: GoalIn, today: str | None = None):
    """Set a goal for a period, replacing any for the same period. One overlapping
    another goal's days is a 409."""
    day = _today(today)
    fields = body.model_dump()
    starts_on = _week_starts_on()
    if not fields.get("period_start") and fields.get("period_end"):
        # An end alone names no period.
        raise HTTPException(
            422,
            "period_end needs period_start as well - leave both out to set the goal "
            "for the period containing today",
        )
    with write_tx() as conn:
        if not fields.get("period_start"):
            # Clipped to the goals around it, so the first week after a
            # week-start change isn't a guaranteed 409.
            this_week = practice.current_period(conn, DEFAULT_OWNER, day, starts_on)
            fields["period_start"] = this_week["period_start"]
            fields["period_end"] = this_week["period_end"]
        values = _normalise_goal(conn, fields)
        # The unique index covers an identical period; an overlap appears once the
        # week-start setting changes.
        clash = practice.overlapping_goal(
            conn,
            DEFAULT_OWNER,
            values["period_start"],
            values["period_end"],
            ignore_start=values["period_start"],
        )
        if clash is not None:
            raise HTTPException(
                409,
                f"a goal is already set for {clash['period_start']} to {clash['period_end']}, "
                f"which shares days with {values['period_start']} to {values['period_end']}. "
                "Set this one for days that goal does not cover - "
                "GET /api/practice/goals/current names the days this week still has free.",
            )
        # Same period: replace the targets and drop the reflection, which was
        # written about the old intention.
        columns = ", ".join(_GOAL_COLUMNS)
        placeholders = ", ".join("?" * len(_GOAL_COLUMNS))
        updates = ", ".join(f"{c} = excluded.{c}" for c in _GOAL_COLUMNS if c != "period_start")
        row = conn.execute(
            f"""INSERT INTO practice_goals(owner, {columns})
                VALUES (?, {placeholders})
                ON CONFLICT(owner, period_start) DO UPDATE SET
                    {updates}, reflection = NULL, realistic = NULL,
                    updated_at = datetime('now')
                RETURNING *""",
            [DEFAULT_OWNER, *(values[c] for c in _GOAL_COLUMNS)],
        ).fetchone()
        # Read back inside the transaction, so a concurrent delete can't turn
        # this write into a 404.
        return practice.goal_dict(conn, row, day)


# Before the {goal_id} routes, which FastAPI would otherwise match first.
@router.get("/practice/goals/current", tags=[TAG_PRACTICE], response_model=CurrentGoalOut)
def current_goal(today: str | None = None):
    """The goal covering today, or null, and the period a goal set now would be for."""
    day = _today(today)
    conn = connect()
    row = conn.execute(
        """SELECT * FROM practice_goals
            WHERE owner = ? AND period_start <= ? AND period_end >= ?
         ORDER BY period_start DESC LIMIT 1""",
        (DEFAULT_OWNER, day.isoformat(), day.isoformat()),
    ).fetchone()
    starts_on = _week_starts_on()
    week = practice.current_period(conn, DEFAULT_OWNER, day, starts_on)
    return {
        "goal": practice.goal_dict(conn, row, day) if row else None,
        "today": day.isoformat(),
        # Clipped after a week-start change, so it can be shorter than seven
        # days.
        "week_starts_on": starts_on,
        "week_start": week["period_start"],
        "week_end": week["period_end"],
    }


@router.get("/practice/goals", tags=[TAG_PRACTICE], response_model=GoalListOut)
def list_goals(limit: int = practice.MAX_REVIEW_WEEKS, today: str | None = None):
    """Recent goals, most recent period first, each with its progress."""
    day = _today(today)
    if not 1 <= limit <= practice.MAX_REVIEW_WEEKS:
        raise HTTPException(422, f"limit must be between 1 and {practice.MAX_REVIEW_WEEKS}")
    conn = connect()
    rows = conn.execute(
        """SELECT * FROM practice_goals WHERE owner = ?
        ORDER BY period_start DESC LIMIT ?""",
        (DEFAULT_OWNER, limit),
    ).fetchall()
    return {"goals": [practice.goal_dict(conn, r, day) for r in rows]}


@router.patch("/practice/goals/{goal_id}", tags=[TAG_PRACTICE], response_model=GoalOut)
def patch_goal(goal_id: RowId, patch: GoalPatch, today: str | None = None):
    """Change a goal's targets, or record a reflection; `period_start` can't change."""
    day = _today(today)
    with write_tx() as conn:
        row = _goal_row(conn, goal_id)
        fields = {c: row[c] for c in _GOAL_INPUT_FIELDS}
        for name in patch.model_fields_set:
            if name in fields:
                fields[name] = getattr(patch, name)
        # A goal whose piece was deleted can't be counted, but its reflection
        # can still be written.
        values = _normalise_goal(
            conn,
            fields,
            allow_missing_score=row["scope"] == "score" and row["score_id"] is None,
        )
        try:
            reflection = practice.normalise_reflection(
                reflection=patch.reflection
                if "reflection" in patch.model_fields_set
                else row["reflection"],
                realistic=patch.realistic
                if "realistic" in patch.model_fields_set
                else row["realistic"],
            )
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        assignments = ", ".join(f"{c} = ?" for c in _GOAL_COLUMNS if c != "period_start")
        updated = conn.execute(
            f"""UPDATE practice_goals
                   SET {assignments}, reflection = ?, realistic = ?,
                       updated_at = datetime('now')
                 WHERE id = ? AND owner = ? RETURNING *""",
            [
                *(values[c] for c in _GOAL_COLUMNS if c != "period_start"),
                reflection["reflection"],
                reflection["realistic"],
                goal_id,
                DEFAULT_OWNER,
            ],
        ).fetchone()
        return practice.goal_dict(conn, updated, day)


@router.delete(
    "/practice/goals/{goal_id}", tags=[TAG_PRACTICE], response_model=GoalDeleteOut
)
def delete_goal(goal_id: RowId):
    """Delete a goal; the practice in its period is untouched."""
    with write_tx() as conn:
        _goal_row(conn, goal_id)
        conn.execute(
            "DELETE FROM practice_goals WHERE id = ? AND owner = ?", (goal_id, DEFAULT_OWNER)
        )
    return {"deleted": goal_id}


@router.get("/practice/review", tags=[TAG_PRACTICE], response_model=PracticeReviewOut)
def practice_review(weeks: int = practice.DEFAULT_REVIEW_WEEKS, today: str | None = None):
    """Recent weeks, each with what happened in it and its goal, met or not."""
    if not 1 <= weeks <= practice.MAX_REVIEW_WEEKS:
        raise HTTPException(422, f"weeks must be between 1 and {practice.MAX_REVIEW_WEEKS}")
    day = _today(today)
    starts_on = _week_starts_on()
    conn = connect()
    out = []
    for period in practice.review_periods(conn, DEFAULT_OWNER, day, weeks, starts_on):
        start, end, row = period["period_start"], period["period_end"], period["goal"]
        # Unscoped even when the goal names one piece; reused as the goal's
        # progress when the goal counts everything.
        facts = practice.period_facts(conn, start, end)
        goal = None
        if row is not None:
            goal = practice.goal_dict(
                conn, row, day, facts=facts if row["scope"] == "all" else None
            )
        out.append(
            {
                "period": "week",
                "period_start": start,
                "period_end": end,
                "status": "running" if start <= day.isoformat() <= end else "past",
                "goal": goal,
                "facts": facts,
                **practice.time_spent(conn, start, end),
            }
        )
    return {"today": day.isoformat(), "week_starts_on": starts_on, "weeks": out}


# --- How one piece is going: every figure computed here (docs/practice-data.md) ---


@router.get(
    "/scores/{score_id}/practice/progress",
    tags=[TAG_PRACTICE],
    response_model=ScoreProgressOut,
)
def score_practice_progress(
    score_id: RowId,
    days: int = practice.DEFAULT_HISTORY_DAYS,
    today: str | None = None,
    limit: int = practice.DEFAULT_SCORE_SESSION_LIMIT,
):
    """How one piece is going: its whole record, the window day by day, tempos, modes,
    ratings, recent sessions and goals. A piece in the trash answers in full."""
    if not 1 <= days <= practice.MAX_HISTORY_DAYS:
        raise HTTPException(422, f"days must be between 1 and {practice.MAX_HISTORY_DAYS}")
    if not 1 <= limit <= practice.MAX_SCORE_SESSION_LIMIT:
        raise HTTPException(
            422, f"limit must be between 1 and {practice.MAX_SCORE_SESSION_LIMIT}"
        )
    end = _today(today)
    start = end - timedelta(days=days - 1)
    first, last = start.isoformat(), end.isoformat()
    conn = connect()
    # Not _live_score_row: a deleted piece's practice is still reported.
    row = _score_row(conn, score_id)
    all_time = practice.score_all_time(conn, score_id)
    listed = practice.score_sessions(conn, score_id, first, last, limit=limit)
    return {
        "score_id": score_id,
        "title": row["title"],
        "deleted": row["deleted_at"] is not None,
        # Over the whole record, not the window.
        "practised": all_time["sessions"] > 0,
        "start": first,
        "end": last,
        "grouped_by": practice.GROUPED_BY,
        "all_time": all_time,
        "window": practice.period_facts(conn, first, last, scope="score", score_id=score_id),
        "tempo": practice.tempo_progression(conn, score_id, first, last),
        "modes": practice.mode_totals(conn, score_id, first, last),
        "ratings": practice.rating_counts(conn, score_id, first, last),
        "goals": practice.score_goals(conn, score_id, first, last, end),
        "sessions": listed["sessions"],
        "session_total": listed["total"],
        "sessions_truncated": listed["truncated"],
    }
