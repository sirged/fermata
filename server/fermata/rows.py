"""Row lookups and column lists shared by the routes and the modules behind
them, so neither layer imports the other."""

from datetime import datetime, timezone

from fastapi import HTTPException


def _score_row(conn, score_id: int):
    row = conn.execute("SELECT * FROM scores WHERE id = ?", (score_id,)).fetchone()
    if not row:
        raise HTTPException(404, "score not found")
    return row


def _server_today():
    """Today in UTC, matching started_at. Endpoints accept `today` to override
    it (routes._common._today)."""
    return datetime.now(timezone.utc).date()


def _now(conn) -> str:
    """The current UTC time from SQLite, so it has the same text format as
    DEFAULT timestamps; dates here are compared as text."""
    return conn.execute("SELECT datetime('now')").fetchone()[0]


# The practice_sessions columns a session is written with, by the practice
# routes and by import alike.
_SESSION_COLUMNS = (
    "score_id",
    "activity",
    "mode",
    "seconds",
    "local_date",
    "from_bar",
    "to_bar",
    "from_page",
    "to_page",
    "tempo_bpm",
    "target_tempo_bpm",
    "rating",
    "note",
    "preset_id",
)


# What a caller may state about a goal (practice.normalise_goal's inputs);
# period_end may only end the period early.
_GOAL_INPUT_FIELDS = (
    "period",
    "period_start",
    "period_end",
    "target_days",
    "target_minutes",
    "scope",
    "score_id",
    "activity",
    "intent",
)


# The trainer_attempts and trainer_chord_attempts columns an attempt is
# written with, by the trainer routes and by import alike.
_ATTEMPT_COLUMNS = (
    "session_id",
    "drill",
    "direction",
    "target_string",
    "target_fret",
    "target_note",
    "given_string",
    "given_fret",
    "given_note",
    "correct",
    "response_ms",
)


_CHORD_ATTEMPT_COLUMNS = (
    "session_id",
    "drill",
    "direction",
    "target_root",
    "target_quality",
    "target_shape",
    "given_root",
    "given_quality",
    "given_notes",
    "given_shape",
    "correct",
    "response_ms",
)
