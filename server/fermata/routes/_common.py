"""Helpers shared by the route modules; lookups plain modules need too are in rows.py."""

from datetime import timedelta
from typing import Annotated

from fastapi import HTTPException, Path as PathParam

from .. import practice, proof, scanner
from ..api_models import SQLITE_MAX_INTEGER
from ..db import DEFAULT_OWNER
from ..rows import _score_row, _server_today

# The /docs tag names, declared once so routes and /docs agree.
TAG_SYSTEM = "system"
TAG_AUTH = "auth"
TAG_SETTINGS = "settings"
TAG_INSTRUMENTS = "instruments"
TAG_LIBRARY = "library"
TAG_PRACTICE = "practice"
TAG_TRANSCRIPTION = "transcription"
TAG_SCAN = "scan"
TAG_PORTABILITY = "portability"
TAG_TRAINER = "trainer"
TAG_SETLISTS = "setlists"

# A row id in a path, bounded so an id no row can have is refused early.
RowId = Annotated[int, PathParam(ge=1, le=SQLITE_MAX_INTEGER)]


# Reads still answer for a trashed score (the trash view is built from them);
# writes that mean "work on this piece" go through this and get a 409.
def _live_score_row(conn, score_id: int, doing: str):
    """The score row, refusing if it is in the trash. `doing` completes the
    sentence "<title> is in the trash, so Fermata will not <doing>"."""
    row = _score_row(conn, score_id)
    if row["deleted_at"] is not None:
        raise HTTPException(
            409,
            f"{row['title']} is in the trash, so Fermata will not {doing}. Put it back "
            "from the trash first - everything already on it is still there.",
        )
    return row


def _username(request) -> str | None:
    """The username a trusted reverse proxy vouched for on this request, or
    None (also when a handler is called directly). Recorded, never acted on."""
    return getattr(getattr(request, "state", None), "fermata_username", None)


def _with_tags(conn, rows):
    ids = [r["id"] for r in rows]
    tag_map: dict[int, list[str]] = {i: [] for i in ids}
    practice_map: dict[int, dict] = {}
    transcribed_ids: set[int] = set()
    proof_counts = proof.library_counts(conn, ids)
    if ids:
        placeholders = ",".join("?" * len(ids))
        for r in conn.execute(
            f"""SELECT st.score_id, t.name FROM score_tags st
                JOIN tags t ON t.id = st.tag_id
                WHERE st.score_id IN ({placeholders}) ORDER BY t.name""",
            ids,
        ):
            tag_map[r["score_id"]].append(r["name"])
        # The practice day, not a UTC timestamp, which would misdate an evening
        # west of Greenwich. YYYY-MM-DD compares chronologically as text.
        for r in conn.execute(
            f"""SELECT p.score_id, SUM(p.seconds) AS practice_seconds,
                       MAX({practice.LOCAL_DATE_SQL}) AS last_practiced
                FROM practice_sessions p
                WHERE p.owner = ? AND p.score_id IN ({placeholders})
                GROUP BY p.score_id""",
            [DEFAULT_OWNER, *ids],
        ):
            practice_map[r["score_id"]] = {
                "practice_seconds": r["practice_seconds"],
                "last_practiced": r["last_practiced"],
            }
        for r in conn.execute(
            f"""SELECT DISTINCT score_id FROM transcriptions WHERE score_id IN ({placeholders})""",
            ids,
        ):
            transcribed_ids.add(r["score_id"])
    out = []
    for r in rows:
        d = dict(r)
        d["favorite"] = bool(d["favorite"])
        d["display_only"] = bool(d["display_only"])
        d["tags"] = tag_map.get(r["id"], [])
        d["has_transcription"] = r["id"] in transcribed_ids
        d["bars_to_check"], d["bars_checked"] = proof_counts.get(r["id"], (0, 0))
        d.update(practice_map.get(r["id"], {"practice_seconds": 0, "last_practiced": None}))
        out.append(d)
    return out


def _prune_unused_tags(conn) -> None:
    """Drop tags no score carries any more, trashed scores included. Called
    wherever a tag link goes away."""
    conn.execute("DELETE FROM tags WHERE id NOT IN (SELECT tag_id FROM score_tags)")


def _today(today: str | None):
    """The client's date if given (the server's UTC date isn't the practiser's), else
    the server's; a date outside the practice-day window is a 422."""
    if not today:
        return _server_today()
    try:
        day = practice.parse_day(today, "today")
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
    server_day = _server_today()
    earliest = server_day - timedelta(days=practice.MAX_BACKDATE_DAYS)
    latest = server_day + timedelta(days=practice.MAX_FUTURE_DAYS)
    if not earliest <= day <= latest:
        raise HTTPException(
            422,
            f"today must be between {earliest.isoformat()} and {latest.isoformat()} - "
            "no practice this instance could hold falls outside that",
        )
    return day


def _session_row(conn, session_id: int):
    row = conn.execute(
        "SELECT * FROM practice_sessions WHERE id = ? AND owner = ?",
        (session_id, DEFAULT_OWNER),
    ).fetchone()
    if not row:
        raise HTTPException(404, "practice session not found")
    return row


def _busy(exc: scanner.LibraryBusy) -> HTTPException:
    """409 for a request that conflicts with a scan or change in flight (see
    scanner.hold_library_still); it will succeed unchanged in a moment."""
    return HTTPException(409, str(exc))


def _trainer_preset_row(conn, preset_id: int):
    row = conn.execute(
        "SELECT * FROM trainer_scope_presets WHERE id = ? AND owner = ?",
        (preset_id, DEFAULT_OWNER),
    ).fetchone()
    if not row:
        raise HTTPException(404, "preset not found")
    return row
