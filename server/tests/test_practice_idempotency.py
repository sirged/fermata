"""Logging a session once: a retried POST with the same `client_key` finds the session
it made. Over real HTTP: the lookup is in the request layer."""

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from fermata import db
from fermata.main import app
from fermata.routes.practice import REPLAYED_HEADER

TODAY = date.today().isoformat()
KEY = "0f8c2e1a-5b7d-4c3e-9a61-2d4f8b0c7e13"


@pytest.fixture
def client(app_env, monkeypatch):
    monkeypatch.setattr("fermata.main.scanner.start_scan", lambda: False)
    monkeypatch.setattr("fermata.main.init_db", lambda: None)
    with TestClient(app) as c:
        yield c


@pytest.fixture
def score(client):
    conn = db.connect()
    cur = conn.execute(
        """INSERT INTO scores(title, path, file_type, hash, size, mtime)
           VALUES ('score_a', 'Uploads/score_a.pdf', 'pdf', 'aa11', 1, 0.0)"""
    )
    conn.commit()
    return cur.lastrowid


def _rows(key=None):
    conn = db.connect()
    if key is None:
        return conn.execute("SELECT * FROM practice_sessions ORDER BY id").fetchall()
    return conn.execute(
        "SELECT * FROM practice_sessions WHERE client_key = ? ORDER BY id", (key,)
    ).fetchall()


def _general(client, **body):
    return client.post(
        "/api/practice/sessions",
        json={"activity": "technique", "seconds": 600, "local_date": TODAY, **body},
    )


def test_a_repeat_with_the_same_key_returns_the_first_session_and_logs_once(client):
    first = _general(client, client_key=KEY)
    assert first.status_code == 200, first.text
    assert REPLAYED_HEADER not in first.headers
    assert first.json()["client_key"] == KEY

    again = _general(client, client_key=KEY)
    assert again.status_code == 200, again.text
    assert again.json() == first.json()
    assert again.headers[REPLAYED_HEADER] == "true"
    assert len(_rows()) == 1


def test_the_per_score_route_replays_in_its_own_shape(client, score):
    body = {"seconds": 900, "local_date": TODAY, "client_key": KEY}
    first = client.post(f"/api/scores/{score}/practice", json=body)
    assert first.status_code == 200, first.text
    again = client.post(f"/api/scores/{score}/practice", json=body)
    assert again.status_code == 200, again.text
    assert again.headers[REPLAYED_HEADER] == "true"
    assert again.json()["session"]["id"] == first.json()["session"]["id"]
    # The totals beside it count the practice once.
    assert again.json()["practice_seconds"] == 900
    assert again.json()["session_count"] == 1
    assert len(_rows()) == 1


def test_the_key_sent_to_the_other_route_is_a_different_request(client, score):
    """The route is part of the fingerprint: the same practice posted to the
    general route under the per-score route's key is not a retry of it."""
    first = client.post(
        f"/api/scores/{score}/practice",
        json={"seconds": 900, "local_date": TODAY, "client_key": KEY},
    )
    assert first.status_code == 200, first.text
    again = client.post(
        "/api/practice/sessions",
        json={"seconds": 900, "score_id": score, "local_date": TODAY, "client_key": KEY},
    )
    assert again.status_code == 422, again.text
    assert "different request" in again.json()["detail"]
    assert len(_rows()) == 1


def test_a_replay_against_another_score_is_refused(client, score):
    """A score in the path other than the key's (here a missing one) is a
    different request, not a 200 with somebody else's totals."""
    body = {"seconds": 900, "local_date": TODAY, "client_key": KEY}
    assert client.post(f"/api/scores/{score}/practice", json=body).status_code == 200
    res = client.post("/api/scores/99999/practice", json=body)
    assert res.status_code == 422, res.text
    assert REPLAYED_HEADER not in res.headers
    assert len(_rows()) == 1


def test_a_different_key_logs_a_second_session(client):
    first = _general(client, client_key=KEY)
    second = _general(client, client_key=KEY + "-b")
    assert second.status_code == 200, second.text
    assert REPLAYED_HEADER not in second.headers
    assert second.json()["id"] != first.json()["id"]
    assert len(_rows()) == 2


def test_no_key_at_all_logs_every_time(client):
    _general(client)
    _general(client)
    rows = _rows()
    assert len(rows) == 2
    assert [r["client_key"] for r in rows] == [None, None]


def test_the_same_key_from_another_owner_is_a_different_key(client):
    """Unique per owner, not across the instance. Another owner's row with the
    key is neither returned nor a reason to refuse."""
    conn = db.connect()
    other = conn.execute(
        """INSERT INTO practice_sessions(owner, activity, started_at, seconds, client_key)
           VALUES ('someone-else', 'technique', datetime('now'), 60, ?)""",
        (KEY,),
    ).lastrowid
    conn.commit()

    res = _general(client, client_key=KEY)
    assert res.status_code == 200, res.text
    assert REPLAYED_HEADER not in res.headers
    assert res.json()["id"] != other
    assert res.json()["owner"] == db.DEFAULT_OWNER
    assert res.json()["seconds"] == 600
    rows = _rows(KEY)
    assert sorted(r["owner"] for r in rows) == sorted([db.DEFAULT_OWNER, "someone-else"])
    # The other owner's session is exactly as it was.
    assert next(r for r in rows if r["id"] == other)["seconds"] == 60


def test_the_same_key_with_a_different_body_is_refused(client):
    """A 422: a different body under the same key isn't a retry. Nothing from
    it is written."""
    first = _general(client, client_key=KEY, note="scales")
    again = client.post(
        "/api/practice/sessions",
        json={"activity": "chords", "seconds": 1200, "note": "other practice", "client_key": KEY},
    )
    assert again.status_code == 422, again.text
    assert "different request" in again.json()["detail"]
    assert REPLAYED_HEADER not in again.headers
    rows = _rows()
    assert len(rows) == 1
    assert rows[0]["activity"] == "technique"
    assert rows[0]["seconds"] == 600
    assert rows[0]["note"] == "scales"
    assert rows[0]["client_fingerprint"] == first.json()["client_fingerprint"]


def test_a_field_left_out_and_the_same_field_sent_as_its_default_are_one_request(client):
    first = _general(client, client_key=KEY)
    again = _general(client, client_key=KEY, note=None, mode=None)
    assert again.status_code == 200, again.text
    assert again.headers[REPLAYED_HEADER] == "true"
    assert again.json()["id"] == first.json()["id"]
    assert len(first.json()["client_fingerprint"]) == 64


def test_a_key_restored_without_a_fingerprint_is_matched_on_the_key(client):
    """Restored from an archive written before fingerprints: a key and no fingerprint."""
    conn = db.connect()
    stored = conn.execute(
        """INSERT INTO practice_sessions(owner, activity, started_at, seconds, client_key)
           VALUES (?, 'technique', datetime('now'), 60, ?)""",
        (db.DEFAULT_OWNER, KEY),
    ).lastrowid
    conn.commit()
    res = _general(client, client_key=KEY)
    assert res.status_code == 200, res.text
    assert res.json()["id"] == stored
    assert len(_rows()) == 1


def test_a_retry_after_the_session_was_edited_finds_it_as_it_is_now(client):
    """The session may be trimmed before the retry arrives; the retry must
    neither be refused nor undo the trim."""
    first = _general(client, client_key=KEY)
    trimmed = client.patch(f"/api/practice/sessions/{first.json()['id']}", json={"seconds": 300})
    assert trimmed.status_code == 200, trimmed.text

    again = _general(client, client_key=KEY)
    assert again.status_code == 200, again.text
    assert again.json()["id"] == first.json()["id"]
    assert again.json()["seconds"] == 300
    assert len(_rows()) == 1


def test_a_retry_still_finds_its_session_after_the_score_went_to_the_trash(client, score):
    """The lookup comes before a fresh session's checks, so a stored write isn't
    refused because of what happened since."""
    body = {"seconds": 900, "local_date": TODAY, "client_key": KEY}
    first = client.post(f"/api/scores/{score}/practice", json=body)
    conn = db.connect()
    conn.execute("UPDATE scores SET deleted_at = datetime('now') WHERE id = ?", (score,))
    conn.commit()
    # A fresh session against it is refused...
    fresh = client.post(f"/api/scores/{score}/practice", json={**body, "client_key": "other"})
    assert fresh.status_code == 409
    # ...the retry is answered with what it stored.
    again = client.post(f"/api/scores/{score}/practice", json=body)
    assert again.status_code == 200, again.text
    assert again.json()["session"]["id"] == first.json()["session"]["id"]
    assert len(_rows()) == 1


def _tombstones():
    return db.connect().execute(
        "SELECT owner, client_key FROM practice_session_tombstones ORDER BY client_key"
    ).fetchall()


def test_a_deleted_session_is_not_logged_again_by_a_retry_of_its_key(client):
    """A device that held the request back while offline sends it after the
    session was deleted by hand: the deletion stands."""
    first = _general(client, client_key=KEY)
    assert client.delete(f"/api/practice/sessions/{first.json()['id']}").status_code == 200
    assert [tuple(r) for r in _tombstones()] == [("local", KEY)]

    again = _general(client, client_key=KEY)
    assert again.status_code == 410, again.text
    assert "deleted" in again.json()["detail"]
    assert _rows() == []
    # Whatever the body: the key is spent.
    other = _general(client, client_key=KEY, seconds=1200)
    assert other.status_code == 410, other.text
    assert _rows() == []


def test_a_deleted_key_is_refused_on_the_per_score_route_too(client, score):
    body = {"seconds": 900, "local_date": TODAY, "client_key": KEY}
    first = client.post(f"/api/scores/{score}/practice", json=body)
    assert first.status_code == 200, first.text
    session_id = first.json()["session"]["id"]
    assert client.delete(f"/api/practice/sessions/{session_id}").status_code == 200
    again = client.post(f"/api/scores/{score}/practice", json=body)
    assert again.status_code == 410, again.text
    assert _rows() == []


def test_deleting_a_session_logged_without_a_key_leaves_no_tombstone(client):
    first = _general(client)
    assert client.delete(f"/api/practice/sessions/{first.json()['id']}").status_code == 200
    assert _tombstones() == []
    # And a new key is not affected by any deletion.
    fresh = _general(client, client_key=KEY)
    assert fresh.status_code == 200, fresh.text


# A patch that says what it expects to find.


def _patch(client, session_id, **body):
    return client.patch(f"/api/practice/sessions/{session_id}", json=body)


def test_a_patch_whose_expectation_holds_is_applied(client):
    session = _general(client, client_key=KEY, rating=2, note="first note").json()
    res = _patch(
        client,
        session["id"],
        rating=5,
        note="corrected note",
        expected={"rating": [2], "note": ["first note"]},
    )
    assert res.status_code == 200, res.text
    assert (res.json()["rating"], res.json()["note"]) == (5, "corrected note")
    # The precondition is not a field of the session.
    assert "expected" not in res.json()


def test_a_patch_arriving_twice_succeeds_twice(client):
    session = _general(client, client_key=KEY).json()
    body = {"seconds": 900, "expected": {"seconds": [600]}}
    assert _patch(client, session["id"], **body).status_code == 200
    again = _patch(client, session["id"], **body)
    assert again.status_code == 200, again.text
    assert again.json()["seconds"] == 900


def test_a_patch_over_a_change_made_elsewhere_is_refused_and_changes_nothing(client):
    session = _general(client, client_key=KEY, rating=2).json()
    # Edited on another device meanwhile.
    assert _patch(client, session["id"], rating=3, seconds=1500).status_code == 200
    res = _patch(
        client,
        session["id"],
        rating=5,
        seconds=900,
        expected={"rating": [2], "seconds": [600]},
    )
    assert res.status_code == 409, res.text
    assert "changed" in res.json()["detail"]
    row = _rows()[0]
    assert (row["rating"], row["seconds"]) == (3, 1500)


def test_an_expectation_may_list_every_value_a_lost_patch_could_have_left(client):
    session = _general(client, client_key=KEY).json()
    # A patch to 900 whose answer was lost; the next one cannot know whether
    # it landed, so it lists both.
    assert _patch(client, session["id"], seconds=900).status_code == 200
    res = _patch(client, session["id"], seconds=1020, expected={"seconds": [600, 900]})
    assert res.status_code == 200, res.text
    assert res.json()["seconds"] == 1020


@pytest.mark.parametrize(
    "expected",
    [
        {"client_key": ["x"]},
        {"owner": ["local"]},
        {"rating": []},
        {"rating": list(range(1, 22))},
        {"rating": [1.5]},
        {"rating": 2},
    ],
)
def test_a_malformed_expectation_is_refused_and_nothing_is_changed(client, expected):
    session = _general(client, client_key=KEY, rating=2).json()
    res = _patch(client, session["id"], rating=4, expected=expected)
    assert res.status_code == 422, res.text
    assert _rows()[0]["rating"] == 2


@pytest.mark.parametrize(
    "bad",
    ["", "x" * 101, "has space", "semi;colon", "slash/key", "naïve", 42, "ends\n", "\nstarts"],
)
def test_a_malformed_key_is_refused_and_nothing_is_written(client, bad):
    res = _general(client, client_key=bad)
    assert res.status_code == 422, res.text
    assert _rows() == []


def test_the_key_is_not_something_a_patch_can_change(client):
    """It names the request that created the session; a patch is not that."""
    first = _general(client, client_key=KEY)
    res = client.patch(
        f"/api/practice/sessions/{first.json()['id']}", json={"client_key": "changed"}
    )
    assert res.status_code == 200, res.text
    assert res.json()["client_key"] == KEY


def test_the_database_holds_one_key_per_owner(client):
    """The unique index backs up the lookup for a writer that skips the route."""
    _general(client, client_key=KEY)
    conn = db.connect()
    with pytest.raises(Exception, match="UNIQUE"):
        conn.execute(
            """INSERT INTO practice_sessions(owner, activity, started_at, seconds, client_key)
               VALUES (?, 'technique', datetime('now'), 60, ?)""",
            (db.DEFAULT_OWNER, KEY),
        )
    conn.rollback()


def test_the_key_rule_holds_the_whole_value():
    """`$` alone lets a trailing newline through, and import checks archived
    keys with this function directly."""
    from fermata import practice

    assert practice.check_client_key("fine-key_1.2:3") == "fine-key_1.2:3"
    for bad in ("ends\n", "\nstarts", "mid\ndle", "", "x" * 101):
        with pytest.raises(ValueError):
            practice.check_client_key(bad)


def _columns(conn) -> set[str]:
    return {r["name"] for r in conn.execute("PRAGMA table_info(practice_sessions)")}


def _indexes(conn) -> dict[str, list[str]]:
    return {
        row["name"]: [r["name"] for r in conn.execute(f"PRAGMA index_info({row['name']})")]
        for row in conn.execute("PRAGMA index_list(practice_sessions)")
    }


def test_an_existing_database_gains_the_column_and_its_index(app_env):
    """A practice_sessions without client_key gains the column through
    COLUMN_ADDITIONS and the unique index after it, row intact, no version bump."""
    conn = db.connect()
    conn.execute("PRAGMA foreign_keys=OFF")
    conn.execute("DROP INDEX IF EXISTS idx_practice_client_key")
    conn.execute("ALTER TABLE practice_sessions DROP COLUMN client_key")
    conn.execute("ALTER TABLE practice_sessions DROP COLUMN client_fingerprint")
    conn.execute(
        """INSERT INTO practice_sessions(owner, activity, started_at, seconds)
           VALUES ('local', 'technique', datetime('now'), 900)"""
    )
    conn.commit()
    conn.execute("PRAGMA foreign_keys=ON")
    assert "client_key" not in _columns(conn)

    db.init_db()

    assert {"client_key", "client_fingerprint"} <= _columns(conn)
    assert _indexes(conn)["idx_practice_client_key"] == ["owner", "client_key"]
    row = conn.execute("SELECT * FROM practice_sessions").fetchone()
    assert row["seconds"] == 900
    assert row["client_key"] is None
    assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION == 5


def test_repeated_startups_leave_the_column_and_index_as_they_are(app_env):
    conn = db.connect()
    before = (_columns(conn), _indexes(conn))
    for _ in range(3):
        db.init_db()
    assert (_columns(conn), _indexes(conn)) == before
    assert "idx_practice_client_key" in before[1]


def test_a_patch_arriving_twice_is_compared_as_the_server_keeps_it(client):
    """A note sent with spaces round it is stored trimmed; the same patch
    arriving again is still the same patch, not a change made elsewhere."""
    session = _general(client, client_key=KEY, note="first").json()
    body = {"note": "  practised slowly  ", "expected": {"note": ["first"]}}
    first = _patch(client, session["id"], **body)
    assert first.status_code == 200, first.text
    assert first.json()["note"] == "practised slowly"
    again = _patch(client, session["id"], **body)
    assert again.status_code == 200, again.text
    assert _rows()[0]["note"] == "practised slowly"


def _tombstone(key, days_ago):
    conn = db.connect()
    conn.execute(
        """INSERT INTO practice_session_tombstones(owner, client_key, deleted_at)
           VALUES ('local', ?, datetime('now', ?))""",
        (key, f"-{days_ago} days"),
    )
    conn.commit()


def test_a_deleted_key_is_kept_for_the_window_a_create_may_name_and_then_let_go(client):
    """Kept 402 days (the backdating window, the day ahead, and one more), so a create
    outliving its key names a day the server refuses anyway."""
    _tombstone("kept-401-days", 401)
    _tombstone("kept-402-days", 401.9)
    _tombstone("gone-403-days", 403)
    first = _general(client, client_key=KEY)
    assert client.delete(f"/api/practice/sessions/{first.json()['id']}").status_code == 200
    assert [r["client_key"] for r in _tombstones()] == sorted([KEY, "kept-401-days", "kept-402-days"])
    assert _general(client, client_key="kept-402-days").status_code == 410

    # A session under a key let go names a day at least 402 back, past the 400
    # a create may name: refused for that day.
    latest_day = (date.today() - timedelta(days=402)).isoformat()
    late = _general(client, client_key="gone-403-days", local_date=latest_day)
    assert late.status_code == 422, late.text
    assert _rows("gone-403-days") == []
    # Under a key let go, a create is judged like any other.
    assert _general(client, client_key="gone-403-days").status_code == 200
