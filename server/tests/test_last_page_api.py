"""PATCH /api/scores/{id} only stores a last_page the score could have."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fermata import api, db


@pytest.fixture
def client(app_env):
    app = FastAPI()
    app.include_router(api.router)
    return TestClient(app)


def _score(pages):
    conn = db.connect()
    cur = conn.execute(
        """INSERT INTO scores(title, path, file_type, pages, hash, size, mtime)
           VALUES ('Study', ?, 'pdf', ?, 'deadbeef', 1, 0.0)""",
        (f"Inbox/study-{pages}.pdf", pages),
    )
    conn.commit()
    return cur.lastrowid


def _patch(client, score_id, value):
    return client.patch(f"/api/scores/{score_id}", json={"last_page": value})


def _stored(client, score_id):
    return client.get(f"/api/scores/{score_id}").json()["last_page"]


@pytest.mark.parametrize("value", [1, 4, 12])
def test_a_page_inside_the_score_is_stored(client, value):
    score_id = _score(pages=12)

    res = _patch(client, score_id, value)

    assert res.status_code == 200, res.text
    assert _stored(client, score_id) == value


@pytest.mark.parametrize(
    "value",
    [
        -5,
        0,
        13,
        999999,
        # Wider than SQLite's INTEGER, which reached the driver as a 500.
        10**30,
        # Not a page number, even where Python would coerce one.
        True,
        "3",
        2.5,
    ],
)
def test_a_page_the_score_does_not_have_is_a_422_and_nothing_changes(client, value):
    score_id = _score(pages=12)
    assert _patch(client, score_id, 5).status_code == 200

    res = _patch(client, score_id, value)

    assert res.status_code == 422, res.text
    assert _stored(client, score_id) == 5


def test_past_the_end_says_how_many_pages_there_are(client):
    score_id = _score(pages=1)

    res = _patch(client, score_id, 2)

    assert res.status_code == 422
    assert "has 1 page" in res.json()["detail"]


def test_without_a_known_page_count_only_the_lower_bound_applies(client):
    """MusicXML, Guitar Pro, and a PDF a scan could not open have no count."""
    score_id = _score(pages=None)

    assert _patch(client, score_id, 40).status_code == 200
    assert _stored(client, score_id) == 40
    assert _patch(client, score_id, 0).status_code == 422
    assert _patch(client, score_id, 10**30).status_code == 422


def test_other_fields_still_patch_alongside_it(client):
    score_id = _score(pages=3)

    res = client.patch(f"/api/scores/{score_id}", json={"favorite": True, "last_page": 3})

    assert res.status_code == 200, res.text
    assert res.json()["favorite"] is True
    assert res.json()["last_page"] == 3
