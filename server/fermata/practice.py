"""Practice: sessions (what was done) and goals (what was meant; whether one
was met is counted from sessions on every read). Day counts use `local_date`,
the practiser's own day; see docs/practice-data.md."""

import hashlib
import json
import re
from datetime import date, timedelta

from .db import DEFAULT_OWNER

# One column rather than a table per kind, so trainers share history and goals.
# Only 'piece' requires a score.
ACTIVITIES = (
    "piece",
    "technique",
    "sight_reading",
    "ear_training",
    "fretboard",
    "chords",
    "improvisation",
    "theory",
    "free",
    "other",
)
DEFAULT_ACTIVITY = "piece"

# How the work was approached; recorded, never inferred from a bar range.
MODES = ("section", "run_through")

GOAL_SCOPES = ("all", "score", "activity")

# Only 'week' so far.
GOAL_PERIODS = ("week",)
PERIOD_DAYS = {"week": 7}

REALISTIC_ANSWERS = ("yes", "no")

WEEK_STARTS = ("monday", "sunday")
DEFAULT_WEEK_START = "monday"

MAX_SESSION_SECONDS = 86_400
MIN_RATING = 1
MAX_RATING = 5
# Wide enough for any playing, narrow enough to catch a units mistake.
MIN_TEMPO_BPM = 20
MAX_TEMPO_BPM = 400
MAX_BAR = 100_000
MAX_PAGE = 10_000
MAX_NOTE_CHARS = 2_000
# As api_models.SQLITE_MAX_INTEGER; restated, as this imports nothing from HTTP.
MAX_ROW_ID = 2**63 - 1
MAX_INTENT_CHARS = 200
MAX_REFLECTION_CHARS = 2_000
# A client's idempotency key: `._:-` plus letters and digits covers a UUID, a
# hex string and a ULID.
MAX_CLIENT_KEY_CHARS = 100
CLIENT_KEY_PATTERN = r"^[A-Za-z0-9._:-]+$"
_CLIENT_KEY = re.compile(r"[A-Za-z0-9._:-]+")
_FINGERPRINT = re.compile(r"[0-9a-f]{64}")

MIN_TARGET_MINUTES = 1
MAX_TARGET_MINUTES = 7 * 24 * 60

# How far a practice day may sit from the day it is recorded on; routes/_common.py
# applies the same window to a client's `today`.
MAX_BACKDATE_DAYS = 400
MAX_FUTURE_DAYS = 1

DEFAULT_REVIEW_WEEKS = 8
MAX_REVIEW_WEEKS = 52

DEFAULT_HISTORY_DAYS = 90
MAX_HISTORY_DAYS = 366

DEFAULT_SESSION_LIMIT = 100
MAX_SESSION_LIMIT = 1_000

# Caps on one piece's sessions and goals returned with its progress; both
# report truncation.
DEFAULT_SCORE_SESSION_LIMIT = 200
MAX_SCORE_SESSION_LIMIT = 1_000
MAX_SCORE_GOALS = 52

# The day column every aggregate groups by, named on each response.
GROUPED_BY = "local_date"

# The day a session belongs to, in SQL. The COALESCE attributes rows from
# before local_date existed; leaving it out drops them from every day count.
LOCAL_DATE_SQL = "COALESCE(p.local_date, date(p.started_at))"


# Keeps date arithmetic clear of date.min/max, whose OverflowError would be a 500.
MIN_DAY = date(1900, 1, 1)
MAX_DAY = date(2200, 1, 1)


def parse_day(value, field: str = "date") -> date:
    """A YYYY-MM-DD string as a date, or a ValueError naming the field. Stricter
    than date.fromisoformat, whose other forms no BETWEEN on stored days matches."""
    text = str(value or "").strip()
    if len(text) != 10 or text[4] != "-" or text[7] != "-":
        raise ValueError(f"{field} must be a date written YYYY-MM-DD")
    try:
        day = date.fromisoformat(text)
    except ValueError:
        raise ValueError(f"{field} must be a date written YYYY-MM-DD") from None
    if not MIN_DAY <= day <= MAX_DAY:
        raise ValueError(
            f"{field} must be between {MIN_DAY.isoformat()} and {MAX_DAY.isoformat()}"
        )
    return day


def week_start(day: date, starts_on: str = DEFAULT_WEEK_START) -> date:
    """The first day of the week `day` falls in, per the `starts_on` preference."""
    if starts_on not in WEEK_STARTS:
        raise ValueError(f"week start must be one of {sorted(WEEK_STARTS)}")
    # weekday() is 0 for Monday; for a Sunday start, Sunday is offset 0.
    offset = day.weekday() if starts_on == "monday" else (day.weekday() + 1) % 7
    return day - timedelta(days=offset)


def period_bounds(start: date, period: str = "week") -> tuple[date, date]:
    """The inclusive first and last day of a period beginning on `start`."""
    if period not in GOAL_PERIODS:
        raise ValueError(f"period must be one of {sorted(GOAL_PERIODS)}")
    return start, start + timedelta(days=PERIOD_DAYS[period] - 1)


def days_between(start: date, end: date) -> list[date]:
    return [start + timedelta(days=n) for n in range((end - start).days + 1)]


def _optional_int(value, field: str, low: int, high: int) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{field} must be a whole number")
    if not low <= value <= high:
        raise ValueError(f"{field} must be between {low} and {high}")
    return value


def _optional_text(value, field: str, limit: int) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        # Stored as NULL, so "nothing written" has one value.
        return None
    if len(text) > limit:
        raise ValueError(f"{field} must be at most {limit} characters")
    return text


def _range(low_value, high_value, low_field: str, high_field: str, ceiling: int):
    low = _optional_int(low_value, low_field, 1, ceiling)
    high = _optional_int(high_value, high_field, 1, ceiling)
    if high is not None and low is None:
        raise ValueError(f"{high_field} needs {low_field} as well")
    if low is not None and high is not None and high < low:
        raise ValueError(f"{high_field} cannot be before {low_field}")
    return low, high


def check_client_key(value) -> str | None:
    """A session's idempotency key, or a ValueError. The request model applies
    the same rule; import calls this directly."""
    if value is None:
        return None
    if not isinstance(value, str) or not value:
        raise ValueError("client_key must be text")
    if len(value) > MAX_CLIENT_KEY_CHARS:
        raise ValueError(f"client_key must be at most {MAX_CLIENT_KEY_CHARS} characters")
    if not _CLIENT_KEY.fullmatch(value):
        raise ValueError("client_key may hold only letters, digits and . _ : -")
    return value


def request_fingerprint(route: str, path_score_id, body: dict) -> str:
    """SHA-256 of the route, path score id and body (defaults filled in), so a
    repeat with the same key counts as a retry only if it's the same request."""
    canonical = json.dumps(
        {"route": route, "path_score_id": path_score_id, "body": body},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def check_client_fingerprint(value, client_key) -> str | None:
    """An archived session's fingerprint, or a ValueError. Only ever beside a
    key, and only ever the hex digest request_fingerprint writes."""
    if value is None:
        return None
    if client_key is None:
        raise ValueError("client_fingerprint is only kept beside a client_key")
    if not isinstance(value, str) or not _FINGERPRINT.fullmatch(value):
        raise ValueError("client_fingerprint must be a SHA-256 hex digest")
    return value


def normalise_session(
    *,
    score_id,
    activity,
    mode,
    seconds,
    local_date,
    recorded_on,
    from_bar=None,
    to_bar=None,
    from_page=None,
    to_page=None,
    tempo_bpm=None,
    target_tempo_bpm=None,
    rating=None,
    note=None,
    preset_id=None,
    allow_missing_score=False,
    check_day_window=True,
    max_backdate_days=MAX_BACKDATE_DAYS,
) -> dict:
    """Check a session and return the values to store, or raise ValueError with
    a message for a person. `recorded_on` is the server's today;
    `max_backdate_days=None` lifts only the backdating floor (import)."""
    activity = activity or DEFAULT_ACTIVITY
    if activity not in ACTIVITIES:
        raise ValueError(f"activity must be one of {sorted(ACTIVITIES)}")

    if mode is not None and mode not in MODES:
        raise ValueError(f"mode must be one of {sorted(MODES)}")

    if isinstance(seconds, bool) or not isinstance(seconds, int):
        raise ValueError("seconds must be a whole number")
    if not 0 < seconds <= MAX_SESSION_SECONDS:
        raise ValueError(f"seconds must be between 1 and {MAX_SESSION_SECONDS}")

    if activity == DEFAULT_ACTIVITY and score_id is None and not allow_missing_score:
        # Other activities may have no piece; this one is defined by having one.
        raise ValueError("a session on a piece needs a score_id")

    day = None
    if local_date is not None:
        day = parse_day(local_date, "local_date")
        if check_day_window:
            if day > recorded_on + timedelta(days=MAX_FUTURE_DAYS):
                raise ValueError("local_date is in the future")
            if (
                max_backdate_days is not None
                and day < recorded_on - timedelta(days=max_backdate_days)
            ):
                raise ValueError(f"local_date is more than {max_backdate_days} days ago")

    from_bar, to_bar = _range(from_bar, to_bar, "from_bar", "to_bar", MAX_BAR)
    from_page, to_page = _range(from_page, to_page, "from_page", "to_page", MAX_PAGE)

    return {
        "score_id": score_id,
        "activity": activity,
        "mode": mode,
        "seconds": seconds,
        "local_date": day.isoformat() if day else None,
        "from_bar": from_bar,
        "to_bar": to_bar,
        "from_page": from_page,
        "to_page": to_page,
        "tempo_bpm": _optional_int(tempo_bpm, "tempo_bpm", MIN_TEMPO_BPM, MAX_TEMPO_BPM),
        "target_tempo_bpm": _optional_int(
            target_tempo_bpm, "target_tempo_bpm", MIN_TEMPO_BPM, MAX_TEMPO_BPM
        ),
        "rating": _optional_int(rating, "rating", MIN_RATING, MAX_RATING),
        "note": _optional_text(note, "note", MAX_NOTE_CHARS),
        # #236: whether the preset exists is routes.practice._normalise_session's.
        "preset_id": _optional_int(preset_id, "preset_id", 1, MAX_ROW_ID),
    }


def normalise_goal(
    *,
    period,
    period_start,
    target_days,
    target_minutes,
    scope,
    score_id,
    activity,
    intent,
    period_end=None,
    allow_missing_score=False,
) -> dict:
    """Check a goal and return the values to store. At least one target is
    required; `period_end` may end the period early (a clipped week), never late."""
    period = period or "week"
    if period not in GOAL_PERIODS:
        raise ValueError(f"period must be one of {sorted(GOAL_PERIODS)}")
    start, end = period_bounds(parse_day(period_start, "period_start"), period)
    if period_end is not None:
        shortened = parse_day(period_end, "period_end")
        if not start <= shortened <= end:
            raise ValueError(
                f"period_end must be between {start.isoformat()} and {end.isoformat()}"
            )
        end = shortened

    length = (end - start).days + 1
    days = _optional_int(target_days, "target_days", 1, length)
    minutes = _optional_int(
        target_minutes, "target_minutes", MIN_TARGET_MINUTES, MAX_TARGET_MINUTES
    )
    if days is None and minutes is None:
        raise ValueError("a goal needs a target: days of practice, minutes, or both")

    scope = scope or "all"
    if scope not in GOAL_SCOPES:
        raise ValueError(f"scope must be one of {sorted(GOAL_SCOPES)}")
    # Only the id its scope uses, so it can't name a piece while counting everything.
    if scope == "score":
        if score_id is None and not allow_missing_score:
            raise ValueError("a goal for one piece needs a score_id")
        activity = None
    elif scope == "activity":
        if activity not in ACTIVITIES:
            raise ValueError(f"activity must be one of {sorted(ACTIVITIES)}")
        score_id = None
    else:
        score_id = None
        activity = None

    return {
        "period": period,
        "period_start": start.isoformat(),
        "period_end": end.isoformat(),
        "target_days": days,
        "target_minutes": minutes,
        "scope": scope,
        "score_id": score_id,
        "activity": activity,
        "intent": _optional_text(intent, "intent", MAX_INTENT_CHARS),
    }


def archived_period_end(period_start, period_end, period="week"):
    """A stored period_end inside its period (a clipped week's), or None to
    derive it again."""
    try:
        start, end = period_bounds(parse_day(period_start, "period_start"), period or "week")
        stored = parse_day(period_end, "period_end")
    except (ValueError, TypeError):
        return None
    return stored.isoformat() if start <= stored <= end else None


def normalise_reflection(*, reflection, realistic) -> dict:
    """The person's own account of a period, as stored. 'no' for `realistic`
    means the goal was too big, not a verdict."""
    if realistic is not None and realistic not in REALISTIC_ANSWERS:
        raise ValueError(f"realistic must be one of {sorted(REALISTIC_ANSWERS)}")
    return {
        "reflection": _optional_text(reflection, "reflection", MAX_REFLECTION_CHARS),
        "realistic": realistic,
    }


def overlapping_goal(conn, owner: str, start: str, end: str, ignore_start: str | None = None):
    """A stored goal sharing a day with [start, end], if any; a week-start change
    offsets the grid, so equal starts aren't enough. `ignore_start` is skipped."""
    sql = """SELECT * FROM practice_goals
              WHERE owner = ? AND period_start <= ? AND period_end >= ?"""
    params = [owner, end, start]
    if ignore_start is not None:
        sql += " AND period_start != ?"
        params.append(ignore_start)
    return conn.execute(sql + " ORDER BY period_start LIMIT 1", params).fetchone()


def _goals_touching(conn, owner: str, start: date, end: date) -> list:
    """Every goal sharing a day with [start, end], latest period first."""
    return conn.execute(
        """SELECT * FROM practice_goals
            WHERE owner = ? AND period_end >= ? AND period_start <= ?
         ORDER BY period_start DESC""",
        (owner, start.isoformat(), end.isoformat()),
    ).fetchall()


def _covering(goals, day: date):
    stamp = day.isoformat()
    for goal in goals:
        if goal["period_start"] <= stamp <= goal["period_end"]:
            return goal
    return None


def _open_week(day: date, starts_on: str, goals) -> tuple[date, date]:
    """The canonical week containing `day` (which no goal covers), clipped to
    the goals on either side."""
    start = week_start(day, starts_on)
    end = start + timedelta(days=PERIOD_DAYS["week"] - 1)
    for goal in goals:
        goal_start, goal_end = parse_day(goal["period_start"]), parse_day(goal["period_end"])
        if start <= goal_end < day:
            start = goal_end + timedelta(days=1)
        if day < goal_start <= end:
            end = goal_start - timedelta(days=1)
    return start, end


def current_period(conn, owner: str, today: date, starts_on: str) -> dict:
    """The period `today` falls in, what "this week" means everywhere: the goal
    covering today, else the canonical week clipped to the goals around it."""
    grid_start = week_start(today, starts_on)
    goals = _goals_touching(
        conn, owner, grid_start, grid_start + timedelta(days=PERIOD_DAYS["week"] - 1)
    )
    goal = _covering(goals, today)
    if goal is not None:
        start, end = parse_day(goal["period_start"]), parse_day(goal["period_end"])
    else:
        start, end = _open_week(today, starts_on, goals)
    return {"period_start": start.isoformat(), "period_end": end.isoformat(), "goal": goal}


def review_periods(conn, owner: str, today: date, weeks: int, starts_on: str) -> list[dict]:
    """The periods a review covers, most recent first. A goal gives its own
    stored period, so a later week-start change can't re-slice history."""
    grid_start = week_start(today, starts_on)
    grid_end = grid_start + timedelta(days=PERIOD_DAYS["week"] - 1)
    earliest = grid_start - timedelta(days=7 * (weeks - 1))
    window_end = parse_day(current_period(conn, owner, today, starts_on)["period_end"])
    goals = _goals_touching(conn, owner, earliest, max(window_end, grid_end))

    periods = []
    cursor = window_end
    # Each step moves back at least a day, so this ends; the bound is a backstop.
    while cursor >= earliest and len(periods) <= weeks * PERIOD_DAYS["week"]:
        goal = _covering(goals, cursor)
        if goal is not None:
            start, end = parse_day(goal["period_start"]), parse_day(goal["period_end"])
        else:
            start, end = _open_week(cursor, starts_on, goals)
            end = min(end, cursor)
        periods.append(
            {
                "period_start": start.isoformat(),
                "period_end": end.isoformat(),
                "goal": goal,
            }
        )
        cursor = start - timedelta(days=1)
    return periods


def _scope_filter(scope: str, score_id, activity, params: list) -> str:
    """The extra WHERE this goal's scope adds, appending its parameters."""
    if scope == "score":
        params.append(score_id)
        return " AND p.score_id = ?"
    if scope == "activity":
        params.append(activity)
        return " AND p.activity = ?"
    return ""


def is_orphaned(activity, score_id) -> bool:
    """Whether this session is on a piece no longer in the library: a 'piece'
    session with a NULL score_id, which only a deletion leaves."""
    return activity == DEFAULT_ACTIVITY and score_id is None


def session_dict(row) -> dict:
    """One session as the API presents it, with the derived `local_date_source`,
    `reached_target` and `score_missing`."""
    d = dict(row)
    recorded = d.get("local_date")
    d["local_date"] = recorded or (d["started_at"] or "")[:10]
    d["local_date_source"] = "recorded" if recorded else "utc_date"
    tempo, target = d.get("tempo_bpm"), d.get("target_tempo_bpm")
    d["reached_target"] = None if tempo is None or target is None else tempo >= target
    d["score_missing"] = is_orphaned(d.get("activity"), d.get("score_id"))
    return d


def day_totals(conn, owner: str, start: str, end: str, extra: str = "", params=()) -> dict:
    """Seconds and session count per practice day, for the days that have any.
    `inferred` counts sessions whose day came from their UTC timestamp."""
    sql = f"""SELECT {LOCAL_DATE_SQL} AS day,
                     SUM(p.seconds) AS seconds, COUNT(*) AS sessions,
                     SUM(CASE WHEN p.local_date IS NULL THEN 1 ELSE 0 END) AS inferred
                FROM practice_sessions p
               WHERE p.owner = ? AND {LOCAL_DATE_SQL} BETWEEN ? AND ?{extra}
            GROUP BY day ORDER BY day"""
    rows = conn.execute(sql, [owner, start, end, *params]).fetchall()
    return {
        r["day"]: {
            "seconds": r["seconds"],
            "sessions": r["sessions"],
            "inferred": r["inferred"],
        }
        for r in rows
    }


def period_facts(
    conn,
    start: str,
    end: str,
    *,
    owner: str = DEFAULT_OWNER,
    scope: str = "all",
    score_id=None,
    activity=None,
) -> dict:
    """What happened between two days, stated and not judged. Every day in the
    period is listed, zero-practice days included."""
    params: list = []
    extra = _scope_filter(scope, score_id, activity, params)
    totals = day_totals(conn, owner, start, end, extra, params)
    days = [
        {
            "date": day.isoformat(),
            "seconds": totals.get(day.isoformat(), {}).get("seconds", 0),
            "sessions": totals.get(day.isoformat(), {}).get("sessions", 0),
            "inferred": totals.get(day.isoformat(), {}).get("inferred", 0),
        }
        for day in days_between(parse_day(start), parse_day(end))
    ]
    seconds = sum(d["seconds"] for d in days)
    return {
        "days": days,
        "seconds": seconds,
        # Floored, so this can never claim a minute that was not practised.
        "minutes": seconds // 60,
        "days_practised": sum(1 for d in days if d["sessions"]),
        "sessions": sum(d["sessions"] for d in days),
        # Sessions whose day was taken from the UTC timestamp, not recorded.
        "sessions_inferred": sum(d["inferred"] for d in days),
    }


def _period_status(goal, today: date) -> tuple[str, int]:
    """Where the period sits relative to today ('upcoming', 'running', 'past'),
    and the days left, counting today."""
    start = parse_day(goal["period_start"])
    end = parse_day(goal["period_end"])
    if today < start:
        return "upcoming", (end - start).days + 1
    if today > end:
        return "past", 0
    return "running", (end - today).days + 1


def goal_progress(conn, goal, today: date, facts: dict | None = None) -> dict:
    """Where a goal stands: counts and targets, no verdict. For a goal on a
    deleted piece `countable` is False and the met fields None, not a shortfall."""
    status, days_left = _period_status(goal, today)
    countable = not (goal["scope"] == "score" and goal["score_id"] is None)
    if not countable:
        return {
            "days": [
                {"date": day.isoformat(), "seconds": 0, "sessions": 0}
                for day in days_between(
                    parse_day(goal["period_start"]), parse_day(goal["period_end"])
                )
            ],
            "seconds": 0,
            "minutes": 0,
            "days_practised": 0,
            "sessions": 0,
            "status": status,
            "days_left": days_left,
            "countable": False,
            # None, not False: there is no answer. The zeros keep the shape.
            "met_days": None,
            "met_minutes": None,
            "met": None,
        }
    # The review passes its week facts, only for scope='all', where they're equal.
    if facts is None:
        facts = period_facts(
            conn,
            goal["period_start"],
            goal["period_end"],
            owner=goal["owner"],
            scope=goal["scope"],
            score_id=goal["score_id"],
            activity=goal["activity"],
        )
    target_days = goal["target_days"]
    target_minutes = goal["target_minutes"]
    met_days = None if target_days is None else facts["days_practised"] >= target_days
    met_minutes = None if target_minutes is None else facts["minutes"] >= target_minutes
    return {
        **facts,
        "status": status,
        "days_left": days_left,
        "countable": True,
        "met_days": met_days,
        "met_minutes": met_minutes,
        # True only when every target that was set has been reached.
        "met": all(m for m in (met_days, met_minutes) if m is not None)
        and any(m is not None for m in (met_days, met_minutes)),
    }


def goal_dict(conn, row, today: date, facts: dict | None = None) -> dict:
    """A goal with its progress attached, and its piece named if it has one."""
    d = dict(row)
    d["score_title"] = None
    if d["score_id"] is not None:
        title = conn.execute(
            "SELECT title FROM scores WHERE id = ?", (d["score_id"],)
        ).fetchone()
        d["score_title"] = title["title"] if title else None
    d["progress"] = goal_progress(conn, row, today, facts=facts)
    return d


def time_spent(
    conn, start: str, end: str, *, owner: str = DEFAULT_OWNER, limit: int = 20
) -> dict:
    """Where the time went between two days, by piece and by kind of work.
    Sessions with no score count in `by_activity` only."""
    # Deleted scores stay listed, flagged `deleted`, so the breakdown still
    # adds up to the total (#56).
    by_score = conn.execute(
        f"""SELECT p.score_id, s.title,
                   SUM(p.seconds) AS seconds, COUNT(*) AS sessions,
                   MAX({LOCAL_DATE_SQL}) AS last_practised,
                   s.deleted_at IS NOT NULL AS deleted
              FROM practice_sessions p JOIN scores s ON s.id = p.score_id
             WHERE p.owner = ? AND {LOCAL_DATE_SQL} BETWEEN ? AND ?
          GROUP BY p.score_id ORDER BY seconds DESC, s.title LIMIT ?""",
        (owner, start, end, limit),
    ).fetchall()
    # Pieces worked on, not pieces listed, so a truncated list says so.
    scores_worked = conn.execute(
        f"""SELECT COUNT(DISTINCT p.score_id) AS n FROM practice_sessions p
             WHERE p.owner = ? AND p.score_id IS NOT NULL
               AND {LOCAL_DATE_SQL} BETWEEN ? AND ?""",
        (owner, start, end),
    ).fetchone()["n"]
    by_activity = conn.execute(
        f"""SELECT p.activity, SUM(p.seconds) AS seconds, COUNT(*) AS sessions
              FROM practice_sessions p
             WHERE p.owner = ? AND {LOCAL_DATE_SQL} BETWEEN ? AND ?
          GROUP BY p.activity ORDER BY seconds DESC, p.activity""",
        (owner, start, end),
    ).fetchall()
    return {
        "by_score": [{**dict(r), "deleted": bool(r["deleted"])} for r in by_score],
        "by_activity": [dict(r) for r in by_activity],
        "scores_worked": scores_worked,
        "by_score_truncated": scores_worked > len(by_score),
    }


# One piece (#57). No streaks, fitted tempo line or average rating, by design
# (docs/practice-data.md).


def score_all_time(conn, score_id: int, *, owner: str = DEFAULT_OWNER) -> dict:
    """Everything ever practised on one piece, ignoring any window."""
    row = conn.execute(
        f"""SELECT COUNT(*) AS sessions,
                   COALESCE(SUM(p.seconds), 0) AS seconds,
                   MIN({LOCAL_DATE_SQL}) AS first_practised,
                   MAX({LOCAL_DATE_SQL}) AS last_practised,
                   COALESCE(SUM(CASE WHEN p.local_date IS NULL THEN 1 ELSE 0 END), 0)
                       AS sessions_inferred
              FROM practice_sessions p
             WHERE p.owner = ? AND p.score_id = ?""",
        (owner, score_id),
    ).fetchone()
    seconds = row["seconds"]
    return {
        "sessions": row["sessions"],
        "seconds": seconds,
        # Floored, like every minute figure here.
        "minutes": seconds // 60,
        "first_practised": row["first_practised"],
        "last_practised": row["last_practised"],
        "sessions_inferred": row["sessions_inferred"],
    }


def tempo_progression(
    conn, score_id: int, start: str, end: str, *, owner: str = DEFAULT_OWNER
) -> dict:
    """The tempo each session on this piece was practised at, oldest first; no
    trend. `axis_low`/`axis_high` are chart bounds, not a personal best."""
    rows = conn.execute(
        f"""SELECT p.id AS session_id, {LOCAL_DATE_SQL} AS date,
                   p.tempo_bpm, p.target_tempo_bpm, p.mode
              FROM practice_sessions p
             WHERE p.owner = ? AND p.score_id = ? AND p.tempo_bpm IS NOT NULL
               AND {LOCAL_DATE_SQL} BETWEEN ? AND ?
          ORDER BY date, p.started_at, p.id""",
        (owner, score_id, start, end),
    ).fetchall()
    points = []
    for r in rows:
        tempo, target = r["tempo_bpm"], r["target_tempo_bpm"]
        points.append(
            {
                "session_id": r["session_id"],
                "date": r["date"],
                "tempo_bpm": tempo,
                "target_tempo_bpm": target,
                # Derived as in session_dict; None when there's no target.
                "reached_target": None if target is None else tempo >= target,
                "mode": r["mode"],
            }
        )
    without_tempo = conn.execute(
        f"""SELECT COUNT(*) AS n FROM practice_sessions p
             WHERE p.owner = ? AND p.score_id = ? AND p.tempo_bpm IS NULL
               AND {LOCAL_DATE_SQL} BETWEEN ? AND ?""",
        (owner, score_id, start, end),
    ).fetchone()["n"]
    numbers = [p["tempo_bpm"] for p in points]
    numbers += [p["target_tempo_bpm"] for p in points if p["target_tempo_bpm"] is not None]
    # The latest target set, not the highest: that is what's being aimed at.
    latest_target = next(
        (p["target_tempo_bpm"] for p in reversed(points) if p["target_tempo_bpm"] is not None),
        None,
    )
    return {
        "points": points,
        "count": len(points),
        "sessions_without_tempo": without_tempo,
        "axis_low": min(numbers) if numbers else None,
        "axis_high": max(numbers) if numbers else None,
        "latest_target": latest_target,
        "comparable": len(points) > 1,
    }


def mode_totals(
    conn, score_id: int, start: str, end: str, *, owner: str = DEFAULT_OWNER
) -> list[dict]:
    """This piece's time by mode (#32); sessions with no mode come back null."""
    rows = conn.execute(
        f"""SELECT p.mode, SUM(p.seconds) AS seconds, COUNT(*) AS sessions
              FROM practice_sessions p
             WHERE p.owner = ? AND p.score_id = ? AND {LOCAL_DATE_SQL} BETWEEN ? AND ?
          GROUP BY p.mode
          ORDER BY seconds DESC, p.mode IS NULL, p.mode""",
        (owner, score_id, start, end),
    ).fetchall()
    return [dict(r) for r in rows]


def rating_counts(
    conn, score_id: int, start: str, end: str, *, owner: str = DEFAULT_OWNER
) -> dict:
    """How many sessions on this piece got each 1-5 rating (every one listed)
    and how many got none. Counts, never a mean."""
    rows = conn.execute(
        f"""SELECT p.rating, COUNT(*) AS sessions
              FROM practice_sessions p
             WHERE p.owner = ? AND p.score_id = ? AND {LOCAL_DATE_SQL} BETWEEN ? AND ?
          GROUP BY p.rating""",
        (owner, score_id, start, end),
    ).fetchall()
    counted = {r["rating"]: r["sessions"] for r in rows}
    return {
        "counts": [
            {"rating": rating, "sessions": counted.get(rating, 0)}
            for rating in range(MIN_RATING, MAX_RATING + 1)
        ],
        "rated": sum(n for rating, n in counted.items() if rating is not None),
        "unrated": counted.get(None, 0),
    }


def score_goals(
    conn,
    score_id: int,
    start: str,
    end: str,
    today: date,
    *,
    owner: str = DEFAULT_OWNER,
    limit: int = MAX_SCORE_GOALS,
) -> list[dict]:
    """Score-scoped goals for this piece touching the window, newest first,
    with progress."""
    rows = conn.execute(
        """SELECT * FROM practice_goals
            WHERE owner = ? AND scope = 'score' AND score_id = ?
              AND period_end >= ? AND period_start <= ?
         ORDER BY period_start DESC LIMIT ?""",
        (owner, score_id, start, end, limit),
    ).fetchall()
    return [goal_dict(conn, r, today) for r in rows]


def score_sessions(
    conn,
    score_id: int,
    start: str,
    end: str,
    *,
    owner: str = DEFAULT_OWNER,
    limit: int = DEFAULT_SCORE_SESSION_LIMIT,
) -> dict:
    """This piece's sessions in the window, newest first, with `total` and
    `truncated` so a capped list says so."""
    rows = conn.execute(
        f"""SELECT * FROM practice_sessions p
             WHERE p.owner = ? AND p.score_id = ? AND {LOCAL_DATE_SQL} BETWEEN ? AND ?
          ORDER BY {LOCAL_DATE_SQL} DESC, p.started_at DESC, p.id DESC
             LIMIT ?""",
        (owner, score_id, start, end, limit),
    ).fetchall()
    total = conn.execute(
        f"""SELECT COUNT(*) AS n FROM practice_sessions p
             WHERE p.owner = ? AND p.score_id = ? AND {LOCAL_DATE_SQL} BETWEEN ? AND ?""",
        (owner, score_id, start, end),
    ).fetchone()["n"]
    return {
        "sessions": [session_dict(r) for r in rows],
        "total": total,
        "truncated": total > len(rows),
    }
