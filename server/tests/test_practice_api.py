"""The practice endpoints over real HTTP, since query parameters, upserts and explicit nulls
live in the request layer."""

from datetime import date, timedelta
from itertools import pairwise

import pytest
from fastapi.testclient import TestClient

from fermata import db
from fermata.main import app

# Dates are offsets from a Monday six weeks back (a fixed date would leave the backdating
# window); D(0) to D(6) is the default week.
_TODAY = date.today()
_WEEK_START = _TODAY - timedelta(days=_TODAY.weekday() + 42)


def D(offset: int) -> str:
    return (_WEEK_START + timedelta(days=offset)).isoformat()


MONDAY = D(0)
SUNDAY = D(6)


@pytest.fixture
def client(app_env, monkeypatch, tmp_path):
    """A client whose startup does not scan a library or serve a build."""
    monkeypatch.setattr("fermata.main.scanner.start_scan", lambda: False)
    monkeypatch.setattr("fermata.main.init_db", lambda: None)
    with TestClient(app) as c:
        yield c


@pytest.fixture
def score(client):
    conn = db.connect()
    cur = conn.execute(
        """INSERT INTO scores(title, path, file_type, hash, size, mtime)
           VALUES ('Studio Piece', 'Classical/Studio Piece.pdf', 'pdf', 'deadbeef', 1, 0.0)"""
    )
    conn.commit()
    return cur.lastrowid


@pytest.fixture
def other_score(client):
    # Must sort after "Studio Piece", or the tie-break in
    # test_the_review_states_what_happened_in_each_recent_week flips.
    conn = db.connect()
    cur = conn.execute(
        """INSERT INTO scores(title, path, file_type, hash, size, mtime)
           VALUES ('Third Score', 'Imports/ThirdScore.pdf', 'pdf', 'cafebabe', 1, 0.0)"""
    )
    conn.commit()
    return cur.lastrowid


def log(client, *, day, seconds, score_id=None, **rest):
    body = {"seconds": seconds, "local_date": day, **rest}
    if score_id is not None:
        body["score_id"] = score_id
        body.setdefault("activity", "piece")
    res = client.post("/api/practice/sessions", json=body)
    assert res.status_code == 200, res.text
    return res.json()


def set_goal(client, *, today=MONDAY, **body):
    res = client.post(f"/api/practice/goals?today={today}", json=body)
    assert res.status_code == 200, res.text
    return res.json()


# Logging a session


def test_the_timer_can_still_log_a_bare_session_against_a_score(client, score):
    """The timer's one call works with nothing but a length."""
    res = client.post(f"/api/scores/{score}/practice", json={"seconds": 900})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["practice_seconds"] == 900
    assert body["session_count"] == 1
    assert body["session"]["id"]
    assert body["session"]["activity"] == "piece"
    assert body["session"]["local_date_source"] == "utc_date"


def test_the_timer_can_say_which_day_it_was(client, score):
    res = client.post(
        f"/api/scores/{score}/practice", json={"seconds": 900, "local_date": MONDAY}
    )
    session = res.json()["session"]
    assert session["local_date"] == MONDAY
    assert session["local_date_source"] == "recorded"


def test_a_scores_sessions_list_newest_practice_day_first(client, score):
    """Sorted by practice day, so a session back-dated today doesn't sort above today's."""
    client.post(f"/api/scores/{score}/practice", json={"seconds": 60, "local_date": D(5)})
    client.post(f"/api/scores/{score}/practice", json={"seconds": 120, "local_date": D(0)})
    listed = client.get(f"/api/scores/{score}/practice").json()["sessions"]
    assert [s["local_date"] for s in listed] == [D(5), D(0)]
    logged = client.post(
        f"/api/scores/{score}/practice", json={"seconds": 180, "local_date": D(2)}
    ).json()["sessions"]
    assert [s["local_date"] for s in logged] == [D(5), D(2), D(0)]


def test_a_scores_sessions_and_totals_are_only_its_owners(client, score):
    conn = db.connect()
    conn.execute(
        """INSERT INTO practice_sessions(owner, score_id, activity, started_at, local_date, seconds)
           VALUES ('someone-else', ?, 'piece', datetime('now'), ?, 3600)""",
        (score, D(1)),
    )
    conn.commit()
    client.post(f"/api/scores/{score}/practice", json={"seconds": 600, "local_date": D(1)})
    body = client.get(f"/api/scores/{score}/practice").json()
    assert [s["seconds"] for s in body["sessions"]] == [600]
    assert (body["session_count"], body["practice_seconds"]) == (1, 600)


def test_sessions_can_be_filtered_to_one_named_scope(client):
    """Time per scope is a filter on the session list, as docs/practice-data.md promises."""
    preset = client.post(
        "/api/trainer/presets",
        json={"name": "Low strings", "start_fret": 0, "end_fret": 5, "strings": [5, 6]},
    ).json()
    log(client, day=D(1), seconds=600, activity="fretboard", preset_id=preset["id"])
    log(client, day=D(1), seconds=300, activity="fretboard")
    scoped = client.get(f"/api/practice/sessions?preset_id={preset['id']}").json()
    assert [s["seconds"] for s in scoped["sessions"]] == [600]
    assert scoped["total"] == 1
    assert client.get("/api/practice/sessions?preset_id=0").status_code == 422


def test_rich_detail_survives_a_round_trip(client, score):
    """A field accepted and dropped would look identical from the write side."""
    detail = {
        "seconds": 1500,
        "local_date": MONDAY,
        "activity": "piece",
        "mode": "section",
        "from_bar": 17,
        "to_bar": 32,
        "from_page": 2,
        "to_page": 3,
        "tempo_bpm": 76,
        "target_tempo_bpm": 120,
        "rating": 3,
        "note": "left hand still behind",
    }
    logged = client.post(f"/api/scores/{score}/practice", json=detail).json()["session"]
    stored = client.get(f"/api/scores/{score}/practice").json()["sessions"][0]
    for field, value in detail.items():
        assert stored[field] == value, field
        assert logged[field] == value, field
    assert stored["reached_target"] is False


def test_practice_that_is_not_about_a_piece_needs_no_piece(client):
    session = log(client, day=MONDAY, seconds=600, activity="ear_training")
    assert session["score_id"] is None
    assert session["activity"] == "ear_training"
    listed = client.get("/api/practice/sessions").json()["sessions"]
    assert [s["activity"] for s in listed] == ["ear_training"]


def test_a_session_on_a_piece_that_names_no_piece_is_refused(client):
    res = client.post("/api/practice/sessions", json={"seconds": 600, "activity": "piece"})
    assert res.status_code == 422
    assert "score_id" in res.text


def test_a_session_naming_a_score_that_does_not_exist_is_a_404(client):
    res = client.post(
        "/api/practice/sessions",
        json={"seconds": 600, "activity": "piece", "score_id": 4321},
    )
    assert res.status_code == 404


def test_an_impossible_length_or_rating_is_refused_with_a_reason(client, score):
    for body, expected in (
        ({"seconds": 0}, "seconds"),
        ({"seconds": 90_000}, "seconds"),
        ({"seconds": 600, "rating": 9}, "rating"),
        ({"seconds": 600, "tempo_bpm": 3}, "tempo_bpm"),
        ({"seconds": 600, "to_bar": 32}, "from_bar"),
        ({"seconds": 600, "activity": "vibes"}, "activity"),
        ({"seconds": 600, "mode": "noodling"}, "mode"),
    ):
        res = client.post(f"/api/scores/{score}/practice", json=body)
        assert res.status_code == 422, (body, res.text)
        assert expected in res.text, (body, res.text)


def test_a_session_dated_into_the_future_or_too_far_past_is_refused_by_the_route(client):
    """The route keeps both day-window bounds; only import lifts the backdating floor."""
    future = (date.today() + timedelta(days=30)).isoformat()
    res = client.post(
        "/api/practice/sessions",
        json={"seconds": 600, "activity": "technique", "local_date": future},
    )
    assert res.status_code == 422, res.text
    assert "local_date is in the future" in res.text, res.text

    too_old = (date.today() - timedelta(days=500)).isoformat()
    res = client.post(
        "/api/practice/sessions",
        json={"seconds": 600, "activity": "technique", "local_date": too_old},
    )
    assert res.status_code == 422, res.text
    assert "local_date is more than" in res.text and "days ago" in res.text, res.text


# Adding detail afterwards, and taking it back


def test_detail_can_be_added_to_a_session_already_logged(client, score):
    """The timer stores the length when it stops and detail is added later, so no session waits
    on a form."""
    session = client.post(f"/api/scores/{score}/practice", json={"seconds": 900}).json()[
        "session"
    ]
    res = client.patch(
        f"/api/practice/sessions/{session['id']}",
        json={"rating": 4, "note": "much better", "mode": "run_through"},
    )
    assert res.status_code == 200, res.text
    patched = res.json()
    assert (patched["rating"], patched["note"], patched["mode"]) == (4, "much better", "run_through")
    assert patched["seconds"] == 900


def test_an_explicit_null_clears_a_field_rather_than_being_ignored(client, score):
    """The omit-nulls rule that suits a create would swallow the only way to say "no rating"."""
    session = client.post(
        f"/api/scores/{score}/practice", json={"seconds": 900, "rating": 2, "note": "oops"}
    ).json()["session"]
    patched = client.patch(
        f"/api/practice/sessions/{session['id']}", json={"rating": None}
    ).json()
    assert patched["rating"] is None
    assert patched["note"] == "oops"


def test_a_patch_cannot_reach_a_state_a_fresh_log_would_be_refused(client, score):
    """The whole record is re-checked, so a patch can't build a row the create path refuses."""
    session = client.post(f"/api/scores/{score}/practice", json={"seconds": 900}).json()[
        "session"
    ]
    res = client.patch(f"/api/practice/sessions/{session['id']}", json={"to_bar": 32})
    assert res.status_code == 422
    assert "from_bar" in res.text

    ok = client.patch(
        f"/api/practice/sessions/{session['id']}", json={"from_bar": 17, "to_bar": 32}
    )
    assert ok.status_code == 200
    reversed_range = client.patch(
        f"/api/practice/sessions/{session['id']}", json={"to_bar": 4}
    )
    assert reversed_range.status_code == 422


def test_a_session_can_be_deleted_and_stops_counting(client, score):
    """A timer left running by accident must be removable."""
    session = log(client, day=MONDAY, seconds=7200, score_id=score)
    assert client.delete(f"/api/practice/sessions/{session['id']}").status_code == 200
    assert client.get(f"/api/scores/{score}/practice").json()["practice_seconds"] == 0
    assert client.delete(f"/api/practice/sessions/{session['id']}").status_code == 404


def test_patching_or_deleting_a_session_that_is_not_there_is_a_404(client):
    assert client.patch("/api/practice/sessions/999", json={"rating": 3}).status_code == 404
    assert client.delete("/api/practice/sessions/999").status_code == 404


# Reading the record back


def test_sessions_can_be_read_across_every_piece_and_filtered(client, score, other_score):
    log(client, day=D(0), seconds=600, score_id=score)
    log(client, day=D(2), seconds=1200, score_id=other_score)
    log(client, day=D(3), seconds=900, activity="fretboard")
    log(client, day=D(8), seconds=1800, score_id=score)

    everything = client.get("/api/practice/sessions").json()["sessions"]
    assert [s["local_date"] for s in everything] == [
        D(8), D(3), D(2), D(0),
    ]

    week = client.get(f"/api/practice/sessions?start={MONDAY}&end={SUNDAY}").json()["sessions"]
    assert [s["seconds"] for s in week] == [900, 1200, 600]

    one_piece = client.get(f"/api/practice/sessions?score_id={score}").json()["sessions"]
    assert [s["seconds"] for s in one_piece] == [1800, 600]
    assert {s["score_title"] for s in one_piece} == {"Studio Piece"}

    one_kind = client.get("/api/practice/sessions?activity=fretboard").json()["sessions"]
    assert [s["seconds"] for s in one_kind] == [900]


def test_history_says_where_the_time_went_over_a_long_window(client, score, other_score):
    log(client, day=D(-16), seconds=1800, score_id=score)
    log(client, day=D(2), seconds=3600, score_id=other_score)
    log(client, day=D(2), seconds=600, activity="ear_training")

    res = client.get(f"/api/practice/history?days=90&today={D(6)}")
    assert res.status_code == 200
    body = res.json()
    assert body["start"] == D(6 - 89) and body["end"] == D(6)
    assert len(body["days"]) == 90
    assert body["days_practised"] == 2
    assert body["seconds"] == 6000
    assert [(r["title"], r["seconds"]) for r in body["by_score"]] == [
        ("Third Score", 3600),
        ("Studio Piece", 1800),
    ]
    assert [(r["activity"], r["seconds"]) for r in body["by_activity"]] == [
        ("piece", 5400),
        ("ear_training", 600),
    ]


def test_a_silly_window_is_refused_rather_than_served(client):
    assert client.get("/api/practice/history?days=0").status_code == 422
    assert client.get("/api/practice/history?days=5000").status_code == 422
    assert client.get("/api/practice/sessions?limit=0").status_code == 422
    assert client.get("/api/practice/sessions?activity=vibes").status_code == 422
    assert client.get("/api/practice/sessions?start=17-08-2026").status_code == 422
    assert client.get("/api/practice/review?weeks=0").status_code == 422
    assert client.get("/api/practice/review?weeks=99").status_code == 422
    assert client.get("/api/practice/goals/current?today=nonsense").status_code == 422


# Setting a goal


def test_a_goal_set_without_a_period_is_for_the_week_containing_today(client):
    goal = set_goal(client, today=D(2), target_days=4)
    assert (goal["period_start"], goal["period_end"]) == (MONDAY, SUNDAY)
    assert goal["target_days"] == 4
    assert goal["progress"]["status"] == "running"


def test_the_week_start_preference_decides_which_seven_days_that_is(client):
    """A goal counted over the wrong seven days counts days its owner didn't think were the week."""
    assert client.put("/api/settings", json={"week_starts_on": "sunday"}).status_code == 200
    goal = set_goal(client, today=D(2), target_days=4)
    assert (goal["period_start"], goal["period_end"]) == (D(-1), D(5))

    current = client.get(f"/api/practice/goals/current?today={D(2)}").json()
    assert current["week_starts_on"] == "sunday"
    assert current["week_start"] == D(-1)


def test_changing_the_week_start_does_not_move_a_goal_already_set(client):
    """A goal stores its own dates, so a later preference change can't re-point it."""
    goal = set_goal(client, today=D(2), target_days=4)
    client.put("/api/settings", json={"week_starts_on": "sunday"})
    again = client.get(f"/api/practice/goals/current?today={D(2)}").json()["goal"]
    assert again["id"] == goal["id"]
    assert (again["period_start"], again["period_end"]) == (MONDAY, SUNDAY)


def test_setting_a_goal_again_for_the_same_week_replaces_it(client):
    """One goal per period: setting it again replaces it."""
    first = set_goal(client, target_days=6, target_minutes=600)
    second = set_goal(client, target_days=3, target_minutes=None)
    assert second["id"] == first["id"]
    assert second["target_days"] == 3
    assert second["target_minutes"] is None
    assert len(client.get("/api/practice/goals").json()["goals"]) == 1


def test_a_goal_with_no_target_at_all_is_refused(client):
    res = client.post(f"/api/practice/goals?today={MONDAY}", json={"intent": "practise more"})
    assert res.status_code == 422
    assert "target" in res.text


def test_a_goal_can_be_scoped_to_one_piece_and_names_it(client, score):
    goal = set_goal(client, target_days=3, scope="score", score_id=score)
    assert goal["scope"] == "score"
    assert goal["score_title"] == "Studio Piece"


def test_a_goal_scoped_to_a_score_that_does_not_exist_is_a_404(client):
    res = client.post(
        f"/api/practice/goals?today={MONDAY}",
        json={"target_days": 3, "scope": "score", "score_id": 4321},
    )
    assert res.status_code == 404


def test_no_goal_set_is_an_answer_and_not_an_error(client):
    res = client.get(f"/api/practice/goals/current?today={MONDAY}")
    assert res.status_code == 200
    body = res.json()
    assert body["goal"] is None
    assert (body["week_start"], body["week_end"]) == (MONDAY, SUNDAY)


def test_a_goal_can_be_deleted_without_touching_the_practice(client, score):
    goal = set_goal(client, target_days=3)
    log(client, day=MONDAY, seconds=1800, score_id=score)
    assert client.delete(f"/api/practice/goals/{goal['id']}").status_code == 200
    assert client.get(f"/api/practice/goals/current?today={MONDAY}").json()["goal"] is None
    assert client.get(f"/api/scores/{score}/practice").json()["practice_seconds"] == 1800
    assert client.delete(f"/api/practice/goals/{goal['id']}").status_code == 404


# Standing where the week can still change


def test_progress_is_visible_while_the_period_is_still_running(client, score):
    log(client, day=D(0), seconds=1800, score_id=score)
    log(client, day=D(1), seconds=1800, score_id=score)
    goal = set_goal(client, today=D(2), target_days=4, target_minutes=180)

    progress = goal["progress"]
    assert progress["status"] == "running"
    assert progress["days_practised"] == 2
    assert progress["minutes"] == 60
    assert progress["days_left"] == 5
    assert progress["met"] is False


def test_a_target_can_be_changed_while_the_period_runs(client, score):
    goal = set_goal(client, today=D(2), target_days=6)
    res = client.patch(
        f"/api/practice/goals/{goal['id']}?today={D(2)}", json={"target_days": 3}
    )
    assert res.status_code == 200
    assert res.json()["target_days"] == 3


def test_a_late_entered_session_still_lands_in_the_week_it_happened(client, score):
    """Nothing stores whether a goal was met, so an hour entered late still counts for its day."""
    goal = set_goal(client, today=D(4), target_days=1)
    assert goal["progress"]["days_practised"] == 0
    log(client, day=D(1), seconds=3600, score_id=score)
    after = client.get(f"/api/practice/goals/current?today={D(4)}").json()["goal"]
    assert after["progress"]["days_practised"] == 1
    assert after["progress"]["met"] is True


def test_today_is_the_clients_own_date_not_the_servers(client, score):
    """West of Greenwich the UTC date is already tomorrow while somebody still has their evening."""
    set_goal(client, today=MONDAY, target_days=4)
    running = client.get(f"/api/practice/goals/current?today={SUNDAY}").json()["goal"]
    assert running["progress"]["status"] == "running"
    over = client.get(f"/api/practice/goals/current?today={D(7)}").json()["goal"]
    assert over is None


# The review


def test_the_review_states_what_happened_in_each_recent_week(client, score, other_score):
    log(client, day=D(0), seconds=1800, score_id=score)
    log(client, day=D(1), seconds=1800, score_id=other_score)
    log(client, day=D(-5), seconds=600, score_id=score)  # the week before
    set_goal(client, today=MONDAY, target_days=4, target_minutes=120)

    res = client.get(f"/api/practice/review?weeks=3&today={D(7)}")
    assert res.status_code == 200
    weeks = res.json()["weeks"]
    assert [w["period_start"] for w in weeks] == [D(7), D(0), D(-7)]

    this_week = weeks[1]
    assert this_week["status"] == "past"
    assert this_week["goal"]["progress"]["days_practised"] == 2
    assert this_week["goal"]["progress"]["met_days"] is False
    assert this_week["facts"]["seconds"] == 3600
    assert [r["title"] for r in this_week["by_score"]] == ["Studio Piece", "Third Score"]


def test_a_week_with_no_goal_still_appears_with_its_facts(client, score):
    """A week without a goal is still listed, or the review becomes a list of judged weeks."""
    log(client, day=D(-5), seconds=1800, score_id=score)
    weeks = client.get(f"/api/practice/review?weeks=3&today={D(7)}").json()["weeks"]
    previous = next(w for w in weeks if w["period_start"] == D(-7))
    assert previous["goal"] is None
    assert previous["facts"]["days_practised"] == 1
    assert previous["facts"]["seconds"] == 1800


def test_a_week_with_nothing_in_it_reports_zeroes_and_not_an_absence(client):
    weeks = client.get(f"/api/practice/review?weeks=2&today={D(7)}").json()["weeks"]
    for week in weeks:
        assert week["facts"]["days_practised"] == 0
        assert len(week["facts"]["days"]) == 7
        assert week["facts"]["seconds"] == 0


def test_the_review_never_ranks_one_week_against_another(client, score):
    """No best week and no runs: a good month mustn't become the standard a bad one is held to."""
    for day in (D(-7), D(-6), D(-5), D(0)):
        log(client, day=day, seconds=1800, score_id=score)
    body = client.get(f"/api/practice/review?weeks=4&today={D(7)}").json()
    text = repr(body).lower()
    for word in ("best", "streak", "rank", "worst", "average", "personal"):
        assert word not in text, f"the review mentions {word!r}"


def test_a_reflection_is_stored_and_read_back(client, score):
    """The only question asked is whether the goal was realistic, which says nothing about the
    person."""
    log(client, day=D(0), seconds=1800, score_id=score)
    goal = set_goal(client, today=MONDAY, target_days=4)
    res = client.patch(
        f"/api/practice/goals/{goal['id']}?today={D(7)}",
        json={"reflection": "away for three days", "realistic": "no"},
    )
    assert res.status_code == 200
    assert res.json()["reflection"] == "away for three days"
    assert res.json()["realistic"] == "no"

    reviewed = client.get(f"/api/practice/review?weeks=2&today={D(7)}").json()["weeks"]
    stored = next(w for w in reviewed if w["period_start"] == MONDAY)["goal"]
    assert (stored["reflection"], stored["realistic"]) == ("away for three days", "no")


def test_a_reflection_is_not_a_status(client):
    goal = set_goal(client, target_days=4)
    for bad in ("failed", "met", "maybe", "true"):
        res = client.patch(f"/api/practice/goals/{goal['id']}", json={"realistic": bad})
        assert res.status_code == 422, bad


def test_a_goal_whose_week_ended_is_left_exactly_where_it_was(client, score):
    """Nothing closes, archives, grades or deletes a goal when its period ends."""
    log(client, day=D(0), seconds=1800, score_id=score)
    goal = set_goal(client, today=MONDAY, target_days=4)
    client.patch(
        f"/api/practice/goals/{goal['id']}?today=MONDAY".replace("MONDAY", MONDAY),
        json={"intent": "the awkward middle section"},
    )

    later = client.get(f"/api/practice/goals?today={D(28)}").json()["goals"]
    assert len(later) == 1
    assert later[0]["id"] == goal["id"]
    assert later[0]["intent"] == "the awkward middle section"
    assert later[0]["target_days"] == 4
    assert later[0]["progress"]["status"] == "past"
    assert later[0]["progress"]["days_practised"] == 1
    # A new week's goal sits beside it.
    set_goal(client, today=D(28), target_days=2)
    assert len(client.get(f"/api/practice/goals?today={D(28)}").json()["goals"]) == 2


def test_nothing_in_a_goal_response_carries_a_verdict_on_the_person(client, score):
    """The vocabulary is checked: what the tool says out loud is the difference between
    accountable and shamed."""
    log(client, day=D(0), seconds=600, score_id=score)
    goal = set_goal(client, today=D(7), target_days=5, target_minutes=300)
    text = repr(goal).lower()
    for word in ("fail", "missed", "behind", "should", "only", "streak", "shame"):
        assert word not in text, f"a goal response mentions {word!r}"


def test_a_goals_period_cannot_be_moved_onto_a_different_week(client, score):
    """period_start is the goal's identity; a goal for another week is a new goal."""
    goal = set_goal(client, today=MONDAY, target_days=4)
    client.patch(
        f"/api/practice/goals/{goal['id']}",
        json={"period_start": D(-7), "period_end": D(-1)},
    )
    after = client.get(f"/api/practice/goals/current?today={MONDAY}").json()["goal"]
    assert (after["period_start"], after["period_end"]) == (MONDAY, SUNDAY)


# A preference must not re-slice history


def test_changing_the_week_start_does_not_change_what_a_past_week_reports(client, score):
    """The review reads the dates a goal stores, not today's grid, so a flip changes nothing."""
    for day in (MONDAY, D(1), D(2)):
        log(client, day=day, seconds=1800, score_id=score)
    log(client, day=D(-1), seconds=1800, score_id=score)  # the Sunday before
    goal = set_goal(client, today=MONDAY, target_days=4)

    def reported():
        weeks = client.get(f"/api/practice/review?weeks=4&today={D(9)}").json()["weeks"]
        hosting = [w for w in weeks if w["goal"] and w["goal"]["id"] == goal["id"]]
        assert len(hosting) == 1, "the goal is listed exactly once"
        return hosting[0]

    before = reported()
    assert before["goal"]["progress"]["days_practised"] == 3
    assert before["goal"]["progress"]["met"] is False
    assert (before["period_start"], before["period_end"]) == (MONDAY, SUNDAY)

    client.put("/api/settings", json={"week_starts_on": "sunday"})
    after = reported()
    assert after["goal"]["progress"]["days_practised"] == 3
    assert after["goal"]["progress"]["met"] is False
    assert (after["period_start"], after["period_end"]) == (MONDAY, SUNDAY)


def test_a_past_goal_is_never_reported_as_no_goal_at_all(client, score):
    """After a flip, a week with someone's intent and reflection must not read as "no goal"."""
    log(client, day=MONDAY, seconds=1800, score_id=score)
    goal = set_goal(client, today=MONDAY, target_days=4, intent="the awkward bars")
    client.patch(
        f"/api/practice/goals/{goal['id']}?today={D(9)}",
        json={"reflection": "away for three days", "realistic": "no"},
    )
    client.put("/api/settings", json={"week_starts_on": "sunday"})

    weeks = client.get(f"/api/practice/review?weeks=4&today={D(9)}").json()["weeks"]
    found = [w["goal"] for w in weeks if w["goal"]]
    assert len(found) == 1
    assert found[0]["intent"] == "the awkward bars"
    assert found[0]["reflection"] == "away for three days"


def test_every_day_in_the_window_is_still_reported_after_a_flip(client, score):
    """Every day of the window is in at least one listed period after a flip."""
    client.put("/api/settings", json={"week_starts_on": "monday"})
    set_goal(client, today=MONDAY, target_days=4)
    client.put("/api/settings", json={"week_starts_on": "sunday"})

    weeks = client.get(f"/api/practice/review?weeks=4&today={D(9)}").json()["weeks"]
    covered = set()
    for w in weeks:
        for day in w["facts"]["days"]:
            covered.add(day["date"])
    for offset in range(-14, 10):
        assert D(offset) in covered, f"{D(offset)} is in no listed period"


def test_no_day_is_counted_in_two_weeks_after_a_flip(client, score):
    """Weeks beside an old-grid goal are clipped to the days it doesn't hold, so periods never
    overlap."""
    set_goal(client, today=MONDAY, target_days=3)
    client.put("/api/settings", json={"week_starts_on": "sunday"})
    log(client, day=SUNDAY, seconds=600, score_id=score)
    log(client, day=D(-1), seconds=300, score_id=score)

    weeks = client.get(f"/api/practice/review?weeks=3&today={D(8)}").json()["weeks"]
    spans = [(w["period_start"], w["period_end"]) for w in weeks]
    assert spans[:3] == [(D(7), D(12)), (MONDAY, SUNDAY), (D(-1), D(-1))]
    for later, earlier in pairwise(spans):
        assert date.fromisoformat(earlier[1]) + timedelta(days=1) == date.fromisoformat(
            later[0]
        ), f"{earlier} and {later} are not contiguous"
    days = [d["date"] for w in weeks for d in w["facts"]["days"]]
    assert len(days) == len(set(days)), "a day is listed in two periods"
    assert sum(w["facts"]["seconds"] for w in weeks) == 900


def test_two_goals_cannot_share_a_day(client):
    """Overlapping goals would count the same practice twice; reachable by a flip, so refused."""
    set_goal(client, today=MONDAY, target_days=4)
    res = client.post(
        f"/api/practice/goals?today={MONDAY}",
        json={"period_start": D(-1), "target_days": 2},  # Sunday-start, overlaps by six days
    )
    assert res.status_code == 409
    assert MONDAY in res.text and SUNDAY in res.text
    assert len(client.get(f"/api/practice/goals?today={MONDAY}").json()["goals"]) == 1

    # A period that merely abuts is fine.
    ok = client.post(
        f"/api/practice/goals?today={MONDAY}", json={"period_start": D(7), "target_days": 2}
    )
    assert ok.status_code == 200, ok.text


def test_this_week_after_a_flip_is_the_days_the_old_goal_does_not_hold(client):
    """After switching to Sunday, "this week" is the days the old goal doesn't cover, so a goal
    can be set."""
    old = set_goal(client, today=MONDAY, target_days=3)
    client.patch(
        f"/api/practice/goals/{old['id']}?today={D(8)}",
        json={"reflection": "a busy week", "realistic": "no"},
    )
    client.put("/api/settings", json={"week_starts_on": "sunday"})

    current = client.get(f"/api/practice/goals/current?today={D(8)}").json()
    assert current["goal"] is None
    assert (current["week_start"], current["week_end"]) == (D(7), D(12))
    review = client.get(f"/api/practice/review?weeks=2&today={D(8)}").json()
    assert (review["weeks"][0]["period_start"], review["weeks"][0]["period_end"]) == (
        D(7),
        D(12),
    )

    # What the practice page sends: both dates of the period it shows.
    six_days = client.post(
        f"/api/practice/goals?today={D(8)}",
        json={"period_start": D(7), "period_end": D(12), "target_days": 7},
    )
    assert six_days.status_code == 422, "a six-day period cannot ask for seven days"
    goal = set_goal(
        client, today=D(8), period_start=D(7), period_end=D(12), target_days=6
    )
    assert (goal["period_start"], goal["period_end"]) == (D(7), D(12))
    assert len(goal["progress"]["days"]) == 6

    kept = client.get(f"/api/practice/goals?today={D(8)}").json()["goals"]
    assert [g["reflection"] for g in kept if g["id"] == old["id"]] == ["a busy week"]

    # Leaving period_start out means the same period.
    again = set_goal(client, today=D(9), target_days=2)
    assert (again["id"], again["period_start"], again["period_end"]) == (
        goal["id"],
        D(7),
        D(12),
    )

    # The week after is a whole Sunday week again.
    after = set_goal(client, today=D(15), target_days=2)
    assert (after["period_start"], after["period_end"]) == (D(13), D(19))


def test_a_period_can_end_early_but_never_late(client):
    late = client.post(
        f"/api/practice/goals?today={MONDAY}",
        json={"period_start": MONDAY, "period_end": D(7), "target_days": 2},
    )
    assert late.status_code == 422
    early = client.post(
        f"/api/practice/goals?today={MONDAY}",
        json={"period_start": MONDAY, "period_end": D(-1), "target_days": 2},
    )
    assert early.status_code == 422, "an end before the start is not a period"
    alone = client.post(
        f"/api/practice/goals?today={MONDAY}", json={"period_end": D(3), "target_days": 2}
    )
    assert alone.status_code == 422, "an end alone names no period"
    assert "period_start" in alone.json()["detail"]
    assert client.get(f"/api/practice/goals?today={MONDAY}").json()["goals"] == []


def test_replacing_a_goal_clears_the_reflection_written_about_the_old_one(client, score):
    """The review asks whether a goal was realistic. Answering with words
    written about a different intention is worse than not asking."""
    goal = set_goal(client, today=MONDAY, target_days=4)
    client.patch(
        f"/api/practice/goals/{goal['id']}?today={D(9)}",
        json={"reflection": "too much on", "realistic": "no"},
    )
    replaced = set_goal(client, today=MONDAY, target_days=2)
    assert replaced["id"] == goal["id"]
    assert replaced["reflection"] is None
    assert replaced["realistic"] is None


# Dates a client can send


def test_a_date_at_the_edge_of_the_calendar_is_refused_not_a_crash(client):
    """Date arithmetic at the calendar's edge raises OverflowError, which would be a 500 for a
    typo."""
    for url in (
        "/api/practice/goals/current?today=0001-01-01",
        "/api/practice/review?weeks=52&today=0001-01-01",
        "/api/practice/history?days=366&today=0001-01-01",
        "/api/practice/goals/current?today=9999-12-31",
        "/api/practice/review?weeks=52&today=9999-12-31",
        "/api/practice/history?days=366&today=9999-12-31",
    ):
        assert client.get(url).status_code == 422, url
    for body in ({"period_start": "0001-01-01", "target_days": 2},
                 {"period_start": "9999-12-31", "target_days": 2}):
        assert client.post(f"/api/practice/goals?today={MONDAY}", json=body).status_code == 422


def test_a_today_nowhere_near_the_servers_date_is_refused(client):
    """A well-formed date far from the server's would get a plausible empty week, so it's
    refused."""
    for far in ("2099-01-01", "1975-06-01"):
        for url in (
            f"/api/practice/goals/current?today={far}",
            f"/api/practice/review?weeks=4&today={far}",
            f"/api/practice/history?days=30&today={far}",
            f"/api/practice/goals?today={far}",
        ):
            res = client.get(url)
            assert res.status_code == 422, (url, res.text)
        assert (
            client.post(f"/api/practice/goals?today={far}", json={"target_days": 2}).status_code
            == 422
        )
    # Dates near today, including a week ago, are accepted.
    for near in (MONDAY, D(7), date.today().isoformat()):
        assert client.get(f"/api/practice/goals/current?today={near}").status_code == 200


def test_a_boolean_is_not_a_number_of_days(client):
    """Pydantic's default mode coerces `true` to 1 before any validator runs."""
    res = client.post(f"/api/practice/goals?today={MONDAY}", json={"target_days": True})
    assert res.status_code == 422
    assert client.post(
        "/api/practice/sessions", json={"seconds": True, "activity": "free"}
    ).status_code == 422


def test_a_session_can_still_be_corrected_when_it_is_old(client, score):
    """The backdating bound applies to a new claim, so an old session can still be edited."""
    session = log(client, day=MONDAY, seconds=600, score_id=score)
    ancient = (date.today() - timedelta(days=1000)).isoformat()
    conn = db.connect()
    conn.execute(
        "UPDATE practice_sessions SET local_date = ? WHERE id = ?", (ancient, session["id"])
    )
    conn.commit()

    res = client.patch(f"/api/practice/sessions/{session['id']}", json={"rating": 5})
    assert res.status_code == 200, res.text
    assert res.json()["rating"] == 5
    assert res.json()["local_date"] == ancient
    # Moving the date is a new claim, so it's still bounded.
    moved = client.patch(
        f"/api/practice/sessions/{session['id']}", json={"local_date": ancient}
    )
    assert moved.status_code == 422
    assert "days ago" in moved.text


# Saying what was left out


def test_a_truncated_session_list_says_how_many_there_were(client, score):
    for n in range(5):
        log(client, day=D(n), seconds=600, score_id=score)
    full = client.get("/api/practice/sessions").json()
    assert (full["total"], full["truncated"]) == (5, False)
    capped = client.get("/api/practice/sessions?limit=2").json()
    assert len(capped["sessions"]) == 2
    assert (capped["total"], capped["truncated"]) == (5, True)


def test_a_truncated_by_piece_breakdown_says_how_many_pieces_there_were(client):
    conn = db.connect()
    for n in range(4):
        conn.execute(
            """INSERT INTO scores(title, path, file_type, hash, size, mtime)
               VALUES (?, ?, 'pdf', 'deadbeef', 1, 0.0)""",
            (f"Piece {n}", f"a/{n}.pdf"),
        )
    conn.commit()
    ids = [r["id"] for r in conn.execute("SELECT id FROM scores")]
    for score_id in ids:
        log(client, day=MONDAY, seconds=600, score_id=score_id)

    history = client.get(f"/api/practice/history?days=30&today={D(6)}").json()
    assert history["scores_worked"] == len(ids)
    assert history["by_score_truncated"] is False


# The rest of the app still sees practice the way it did


def test_the_library_still_reports_a_scores_practice_totals(client, score):
    log(client, day=MONDAY, seconds=1800, score_id=score)
    log(client, day=D(1), seconds=600, score_id=score)
    listed = client.get("/api/scores").json()
    assert [s["practice_seconds"] for s in listed] == [2400]
    assert listed[0]["last_practiced"]


def test_the_library_counts_only_its_owners_practice(client, score, other_score):
    """The library card and practice page read the same owner's rows; an unscoped MAX
    would read someone else's practice from today."""
    today = date.today().isoformat()
    long_ago = (date.today() - timedelta(days=60)).isoformat()
    conn = db.connect()
    conn.executemany(
        """INSERT INTO practice_sessions(owner, score_id, activity, started_at, local_date, seconds)
           VALUES ('someone-else', ?, 'piece', datetime('now'), ?, 3600)""",
        [(score, today), (other_score, today)],
    )
    conn.commit()
    log(client, day=long_ago, seconds=600, score_id=other_score)

    listed = {s["id"]: s for s in client.get("/api/scores").json()}
    assert (listed[score]["practice_seconds"], listed[score]["last_practiced"]) == (0, None)
    assert (
        listed[other_score]["practice_seconds"],
        listed[other_score]["last_practiced"],
    ) == (600, long_ago)
    assert client.get("/api/scores?practiced=recent").json() == []
    neglected = {s["id"] for s in client.get("/api/scores?practiced=neglected").json()}
    assert neglected == {score, other_score}


def test_the_recently_practised_and_neglected_views_still_work(client, score, other_score):
    today = date.today().isoformat()
    log(client, day=today, seconds=1800, score_id=score)
    recent = client.get("/api/scores?practiced=recent").json()
    assert [s["id"] for s in recent] == [score]
    neglected = client.get("/api/scores?practiced=neglected").json()
    assert [s["id"] for s in neglected] == [other_score]


def test_the_library_views_go_by_the_practice_day_not_the_timestamp(client, score, other_score):
    """The library goes by the practice day, not the timestamp, so it agrees with the practice
    page."""
    long_ago = (date.today() - timedelta(days=60)).isoformat()
    log(client, day=long_ago, seconds=1800, score_id=score)

    assert client.get("/api/scores?practiced=recent").json() == []
    neglected = {s["id"] for s in client.get("/api/scores?practiced=neglected").json()}
    assert neglected == {score, other_score}
    # The day it reports is that day, not today.
    listed = {s["id"]: s for s in client.get("/api/scores").json()}
    assert listed[score]["last_practiced"] == long_ago


def test_the_library_views_accept_a_today_override_like_the_practice_page(client, score, other_score):
    """`recent` and `neglected` anchor to the caller's `today`, 200 days back, so
    `date('now')` would get both wrong."""
    end = date.today() - timedelta(days=200)
    today = end.isoformat()
    recent_day = (end - timedelta(days=5)).isoformat()
    log(client, day=recent_day, seconds=600, score_id=score)

    recent = {s["id"] for s in client.get(f"/api/scores?practiced=recent&today={today}").json()}
    neglected = {
        s["id"] for s in client.get(f"/api/scores?practiced=neglected&today={today}").json()
    }
    assert recent == {score}
    assert neglected == {other_score}


def test_an_orphaned_session_does_not_empty_the_neglected_view(client, score, other_score):
    """NOT IN against a set holding NULL is never true, so one orphaned session could empty the
    view."""
    log(client, day=MONDAY, seconds=600, score_id=score)
    _delete_score(score)
    neglected = client.get("/api/scores?practiced=neglected").json()
    assert [s["id"] for s in neglected] == [other_score]


def test_every_practice_query_counts_only_this_owner(client, score):
    """Score-scoped totals aren't filtered: a score has no owner column yet."""
    today = date.today().isoformat()
    log(client, day=today, seconds=600, score_id=score)
    conn = db.connect()
    conn.execute(
        """INSERT INTO practice_sessions(owner, score_id, activity, started_at, local_date, seconds)
           VALUES ('someone_else', ?, 'piece', datetime('now'), ?, 9999)""",
        (score, today),
    )
    conn.execute(
        """INSERT INTO practice_goals(owner, period_start, period_end, target_days, scope)
           VALUES ('someone_else', ?, ?, 7, 'all')""",
        (MONDAY, SUNDAY),
    )
    conn.commit()

    assert client.get("/api/practice/summary").json()["week_seconds"] == 600
    history = client.get(f"/api/practice/history?days=30&today={today}").json()
    assert history["seconds"] == 600
    assert client.get("/api/practice/sessions").json()["total"] == 1
    assert client.get(f"/api/practice/goals?today={today}").json()["goals"] == []
    week = client.get(f"/api/practice/review?weeks=1&today={today}").json()["weeks"][0]
    assert week["facts"]["seconds"] == 600
    assert week["goal"] is None


def test_the_weekly_summary_counts_practice_days(client, score):
    """Seven calendar days, so it agrees with the practice page; back-dated sessions outside
    don't count."""
    today = date.today().isoformat()
    log(client, day=today, seconds=1800, score_id=score)
    log(client, day=(date.today() - timedelta(days=30)).isoformat(), seconds=3600, score_id=score)
    summary = client.get("/api/practice/summary").json()
    assert summary["week_seconds"] == 1800
    assert summary["week_sessions"] == 1
    assert [(s["title"], s["practice_seconds"]) for s in summary["top_scores"]] == [
        ("Studio Piece", 1800)
    ]


def test_the_weekly_summary_still_answers(client, score):
    client.post(f"/api/scores/{score}/practice", json={"seconds": 1800})
    summary = client.get("/api/practice/summary").json()
    assert summary["week_seconds"] == 1800
    assert [s["title"] for s in summary["top_scores"]] == ["Studio Piece"]


def test_the_weekly_summary_accepts_a_today_override(client, score):
    """`today` picks the window's end; the days are 200+ back, so `date('now')` sees none."""
    end = date.today() - timedelta(days=200)
    days = [(end - timedelta(days=i)).isoformat() for i in range(8)]  # newest first
    for i, day in enumerate(days):
        log(client, day=day, seconds=100 * (i + 1), score_id=score)

    newest = client.get(f"/api/practice/summary?today={end.isoformat()}").json()
    assert newest["week_sessions"] == 7
    assert newest["week_seconds"] == sum(100 * (i + 1) for i in range(7))  # oldest day excluded

    one_earlier = (end - timedelta(days=1)).isoformat()
    shifted = client.get(f"/api/practice/summary?today={one_earlier}").json()
    assert shifted["week_sessions"] == 7
    assert shifted["week_seconds"] == sum(100 * (i + 1) for i in range(1, 8))  # newest day excluded


def _delete_score(score_id: int) -> None:
    """Remove a score row outright, as a purge does; what matters is the foreign key, not the
    route."""
    conn = db.connect()
    conn.execute("DELETE FROM scores WHERE id = ?", (score_id,))
    conn.commit()


def test_deleting_a_score_keeps_the_practice(client, score, other_score):
    """The hours were spent either way: every session survives, naming no piece."""
    log(client, day=MONDAY, seconds=1800, score_id=score, rating=4, note="better today")
    log(client, day=D(1), seconds=600, score_id=other_score)
    _delete_score(score)

    sessions = client.get("/api/practice/sessions").json()["sessions"]
    assert len(sessions) == 2
    orphan = next(s for s in sessions if s["score_id"] is None)
    assert orphan["seconds"] == 1800
    assert orphan["rating"] == 4
    assert orphan["note"] == "better today"
    assert orphan["local_date"] == MONDAY
    assert orphan["activity"] == "piece"
    assert orphan["score_missing"] is True
    # The other piece is untouched.
    assert next(s for s in sessions if s["score_id"] == other_score)["score_missing"] is False


def test_a_goal_already_reached_stays_reached_when_a_score_is_deleted(client, score):
    """A goal over any practice doesn't become unmet because a file was tidied away."""
    for day in (MONDAY, D(1), D(2)):
        log(client, day=day, seconds=1800, score_id=score)
    goal = set_goal(client, today=D(7), period_start=MONDAY, target_days=3, target_minutes=60)
    assert goal["progress"]["met"] is True

    _delete_score(score)
    after = client.get(f"/api/practice/goals?today={D(7)}").json()["goals"][0]
    assert after["progress"]["met"] is True
    assert after["progress"]["days_practised"] == 3
    assert after["progress"]["minutes"] == 90
    assert after["progress"]["countable"] is True


def test_orphaned_practice_still_appears_everywhere_practice_is_counted(client, score):
    """History, review and a week's facts all keep it, or time is lost to library tidying."""
    log(client, day=MONDAY, seconds=1800, score_id=score)
    _delete_score(score)

    history = client.get(f"/api/practice/history?days=30&today={D(6)}").json()
    assert history["seconds"] == 1800
    assert history["days_practised"] == 1
    # by_score can't name it, so it's counted under its kind of work.
    assert history["by_score"] == []
    assert [(r["activity"], r["seconds"]) for r in history["by_activity"]] == [("piece", 1800)]

    week = client.get(f"/api/practice/review?weeks=1&today={D(6)}").json()["weeks"][0]
    assert week["facts"]["seconds"] == 1800
    assert week["facts"]["days_practised"] == 1


def test_a_goal_about_a_deleted_piece_says_it_cannot_be_counted(client, score):
    """Its sessions can't be tied to the piece any more, so it says so rather than reporting
    zero days."""
    log(client, day=MONDAY, seconds=1800, score_id=score)
    goal = set_goal(
        client, today=D(7), period_start=MONDAY, target_days=1, scope="score", score_id=score
    )
    assert goal["progress"]["met"] is True

    _delete_score(score)
    after = client.get(f"/api/practice/goals?today={D(7)}").json()["goals"][0]
    assert after["id"] == goal["id"]
    assert after["scope"] == "score"
    assert after["score_id"] is None
    assert after["progress"]["countable"] is False
    assert after["progress"]["met"] is None
    assert after["progress"]["met_days"] is None


def test_an_orphaned_session_can_still_be_annotated(client, score):
    """A true record stays editable after its piece is deleted."""
    session = log(client, day=MONDAY, seconds=1800, score_id=score)
    _delete_score(score)
    res = client.patch(
        f"/api/practice/sessions/{session['id']}", json={"note": "the one I gave up on"}
    )
    assert res.status_code == 200, res.text
    assert res.json()["note"] == "the one I gave up on"
    assert res.json()["score_missing"] is True


def test_a_goal_about_a_deleted_piece_can_still_be_reflected_on(client, score):
    log(client, day=MONDAY, seconds=1800, score_id=score)
    goal = set_goal(client, today=MONDAY, target_days=3, scope="score", score_id=score)
    _delete_score(score)
    res = client.patch(
        f"/api/practice/goals/{goal['id']}?today={D(7)}",
        json={"reflection": "gave that piece up", "realistic": "no"},
    )
    assert res.status_code == 200, res.text
    assert res.json()["reflection"] == "gave that piece up"


def test_a_session_on_a_piece_still_cannot_be_created_without_one(client, score):
    """The allowance comes from the stored row: a piece session can't be created without one or
    detached."""
    assert (
        client.post("/api/practice/sessions", json={"seconds": 600, "activity": "piece"}).status_code
        == 422
    )
    session = log(client, day=MONDAY, seconds=600, score_id=score)
    res = client.patch(f"/api/practice/sessions/{session['id']}", json={"score_id": None})
    assert res.status_code == 200, res.text
    assert res.json()["score_id"] == score
    assert res.json()["score_missing"] is False


def test_practice_recorded_before_this_change_is_still_counted(client, score):
    """A row with no recorded day, as every older install has, counts on its UTC day, marked
    inferred."""
    conn = db.connect()
    conn.execute(
        """INSERT INTO practice_sessions(owner, score_id, activity, started_at, seconds, note)
           VALUES (?, ?, 'piece', ? || ' 20:00:00', 1800, 'from before')""",
        (db.DEFAULT_OWNER, score, D(2)),
    )
    conn.commit()

    session = client.get("/api/practice/sessions").json()["sessions"][0]
    assert session["local_date"] == D(2)
    assert session["local_date_source"] == "utc_date"

    week = client.get(f"/api/practice/review?weeks=1&today={D(3)}").json()["weeks"][0]
    assert week["facts"]["days_practised"] == 1
    assert week["facts"]["seconds"] == 1800
