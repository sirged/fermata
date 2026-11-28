"""Library search beyond the title (tags and keys), and the setlists a score is in. A
key is stored as `fifths`; search finds it by "2 sharps" or a key name."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fermata import api, api_models, db
from fermata.routes import scores as score_routes


@pytest.fixture
def client(app_env):
    app = FastAPI()
    app.include_router(api.router)
    return TestClient(app)


def _found(search: str) -> set[int]:
    return {s["id"] for s in score_routes.list_scores(search=search)}


# --------------------------------------------------------------------- tags


def test_search_finds_a_score_by_a_tag_it_carries(app_env, insert_score):
    conn = db.connect()
    tagged = insert_score(conn, "a.pdf", title="Morning Piece")
    other = insert_score(conn, "b.pdf", title="Evening Piece")
    score_routes.patch_score(tagged, api_models.ScorePatch(tags=["fingerstyle", "recital"]))
    score_routes.patch_score(other, api_models.ScorePatch(tags=["warm-up"]))

    assert _found("fingerstyle") == {tagged}
    # Part of a tag is enough, the same as part of a title.
    assert _found("recit") == {tagged}
    assert _found("warm") == {other}


def test_a_score_matching_on_several_tags_is_listed_once(app_env, insert_score):
    conn = db.connect()
    tagged = insert_score(conn, "a.pdf", title="Study")
    score_routes.patch_score(tagged, api_models.ScorePatch(tags=["slow air", "slow study"]))

    rows = score_routes.list_scores(search="slow")
    assert [r["id"] for r in rows] == [tagged]


def test_a_tag_search_still_narrows_with_the_other_filters(app_env, insert_score):
    conn = db.connect()
    a = insert_score(conn, "a.pdf", title="One")
    b = insert_score(conn, "b.pdf", title="Two")
    score_routes.patch_score(a, api_models.ScorePatch(tags=["recital"], favorite=True))
    score_routes.patch_score(b, api_models.ScorePatch(tags=["recital"]))

    ids = {s["id"] for s in score_routes.list_scores(search="recital", favorite=True)}
    assert ids == {a}


# --------------------------------------------------------------------- keys


@pytest.mark.parametrize(
    "search, fifths",
    [
        ("2 sharps", 2),
        ("1 flat", -1),
        ("3 flats", -3),
        ("no key signature", 0),
        ("D major", 2),
        ("b minor", 2),
        ("Bb major", -2),
        ("F#m", 3),
        # Written short with a capital tonic: an accidental, a minor "m", or both.
        ("Bb", -2),
        ("Eb", -3),
        ("F#", 6),
        ("Dm", -1),
        ("Gm", -2),
        ("Em", 1),
        ("Bbm", -5),
        ("B flat minor", -5),
        ("e minor", 1),
        ("C major", 0),
    ],
)
def test_search_finds_a_score_by_its_key_signature(app_env, insert_score, search, fifths):
    conn = db.connect()
    keyed = insert_score(conn, "a.pdf", title="Keyed")
    other = insert_score(conn, "b.pdf", title="Elsewhere")
    unset = insert_score(conn, "c.pdf", title="Unset")
    score_routes.patch_score(keyed, api_models.ScorePatch(key=fifths))
    score_routes.patch_score(other, api_models.ScorePatch(key=fifths + 1 if fifths < 7 else -7))

    found = _found(search)
    assert keyed in found
    assert other not in found
    assert unset not in found


@pytest.mark.parametrize("search", ["e", "a", "c", "C", "B", "am", "em", "bb", "eb", "f#", "sharps"])
def test_a_bare_letter_or_short_word_is_not_read_as_a_key(app_env, insert_score, search):
    """A letter or short lower-case form starts a word far more often than it names a
    key, so it mustn't bring in every score in that signature."""
    conn = db.connect()
    # A title none of the searches can match as text.
    keyed = insert_score(conn, "a.pdf", title="Hymn")
    for fifths in range(-7, 8):
        score_routes.patch_score(keyed, api_models.ScorePatch(key=fifths))
        assert keyed not in _found(search), (search, fifths)


def test_a_key_with_no_signature_in_range_finds_nothing_by_key(app_env, insert_score):
    conn = db.connect()
    keyed = insert_score(conn, "a.pdf", title="Untitled")
    score_routes.patch_score(keyed, api_models.ScorePatch(key=7))
    # D sharp major would need nine sharps: no key signature has that many.
    assert _found("D# major") == set()


def test_a_key_search_still_finds_titles_with_those_words(app_env, insert_score):
    conn = db.connect()
    titled = insert_score(conn, "a.pdf", title="Prelude in D major")
    keyed = insert_score(conn, "b.pdf", title="Untitled")
    score_routes.patch_score(keyed, api_models.ScorePatch(key=2))
    assert _found("D major") == {titled, keyed}


def test_search_over_http_finds_a_tag(client, insert_score):
    conn = db.connect()
    tagged = insert_score(conn, "a.pdf", title="Morning Piece")
    score_routes.patch_score(tagged, api_models.ScorePatch(tags=["fingerstyle"]))
    res = client.get("/api/scores", params={"search": "fingerstyle"})
    assert res.status_code == 200
    assert [s["id"] for s in res.json()] == [tagged]


# ------------------------------------------------------- a score's setlists


def test_a_score_lists_the_setlists_it_is_in_by_name(client, insert_score):
    conn = db.connect()
    piece = insert_score(conn, "a.pdf", title="Piece")
    other = insert_score(conn, "b.pdf", title="Other")
    spring = client.post("/api/setlists", json={"name": "Spring recital"}).json()
    autumn = client.post("/api/setlists", json={"name": "autumn gig"}).json()
    elsewhere = client.post("/api/setlists", json={"name": "Elsewhere"}).json()
    for setlist in (spring, autumn):
        client.post(f"/api/setlists/{setlist['id']}/scores", json={"score_id": piece})
    client.post(f"/api/setlists/{spring['id']}/scores", json={"score_id": other})
    client.post(f"/api/setlists/{elsewhere['id']}/scores", json={"score_id": other})

    res = client.get(f"/api/scores/{piece}/setlists")
    assert res.status_code == 200
    body = res.json()
    # By name, ignoring case, and each with how many scores it holds.
    assert [s["name"] for s in body] == ["autumn gig", "Spring recital"]
    assert [s["score_count"] for s in body] == [1, 2]


def test_a_score_in_no_setlist_lists_none(client, insert_score):
    conn = db.connect()
    piece = insert_score(conn, "a.pdf", title="Piece")
    client.post("/api/setlists", json={"name": "Empty"})
    assert client.get(f"/api/scores/{piece}/setlists").json() == []


def test_a_score_in_the_trash_still_lists_its_setlists(client, insert_score):
    conn = db.connect()
    piece = insert_score(conn, "a.pdf", title="Piece")
    gig = client.post("/api/setlists", json={"name": "Gig"}).json()
    client.post(f"/api/setlists/{gig['id']}/scores", json={"score_id": piece})
    conn.execute("UPDATE scores SET deleted_at = datetime('now') WHERE id = ?", (piece,))
    conn.commit()
    assert [s["name"] for s in client.get(f"/api/scores/{piece}/setlists").json()] == ["Gig"]


def test_an_unknown_score_has_no_setlists_to_list(client):
    assert client.get("/api/scores/999999/setlists").status_code == 404
