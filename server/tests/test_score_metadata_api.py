"""Key, tempo and difficulty as queryable score columns. The 422 tests go over HTTP:
Query()/Field() bounds are only checked at the request layer."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fermata import api, api_models, db, library_ops
from fermata.routes import scores as score_routes
from fermata.routes import transcription as transcription_routes


@pytest.fixture
def client(app_env):
    """The router alone, without main.py's lifespan or static mount."""
    app = FastAPI()
    app.include_router(api.router)
    return TestClient(app)


def _scores_columns(conn) -> set[str]:
    return {r["name"] for r in conn.execute("PRAGMA table_info(scores)")}


# Migration


def test_a_fresh_database_has_all_three_columns_and_they_start_null(app_env, insert_score):
    conn = db.connect()
    assert {"key", "tempo", "difficulty"} <= _scores_columns(conn)
    score_id = insert_score(conn, "a.pdf")
    row = conn.execute(
        "SELECT key, tempo, difficulty FROM scores WHERE id = ?", (score_id,)
    ).fetchone()
    assert (row["key"], row["tempo"], row["difficulty"]) == (None, None, None)


def test_the_three_columns_are_added_to_a_database_that_predates_them(app_env, insert_score):
    """CREATE TABLE IF NOT EXISTS skips an existing table, so simulate an upgrade by
    dropping the columns and re-running init_db."""
    conn = db.connect()
    score_id = insert_score(conn, "a.pdf")
    for column in ("key", "tempo", "difficulty"):
        conn.execute(f"ALTER TABLE scores DROP COLUMN {column}")
    conn.commit()
    assert not {"key", "tempo", "difficulty"} & _scores_columns(conn)

    db.init_db()

    assert {"key", "tempo", "difficulty"} <= _scores_columns(conn)
    row = conn.execute(
        "SELECT key, tempo, difficulty FROM scores WHERE id = ?", (score_id,)
    ).fetchone()
    assert (row["key"], row["tempo"], row["difficulty"]) == (None, None, None)


# PATCH


def test_patch_sets_key_tempo_and_difficulty(app_env, insert_score):
    conn = db.connect()
    score_id = insert_score(conn, "a.pdf")
    patched = score_routes.patch_score(
        score_id, api_models.ScorePatch(key=2, tempo=120, difficulty=3)
    )
    assert (patched["key"], patched["tempo"], patched["difficulty"]) == (2, 120, 3)
    assert (
        score_routes.get_score(score_id)["key"],
        score_routes.get_score(score_id)["tempo"],
        score_routes.get_score(score_id)["difficulty"],
    ) == (2, 120, 3)


def test_patch_clears_key_tempo_and_difficulty_explicitly(app_env, insert_score):
    """An explicit null clears (see NULLABLE_PATCH_FIELDS); omission leaves alone."""
    conn = db.connect()
    score_id = insert_score(conn, "a.pdf")
    score_routes.patch_score(score_id, api_models.ScorePatch(key=2, tempo=120, difficulty=3))
    cleared = score_routes.patch_score(
        score_id, api_models.ScorePatch(key=None, tempo=None, difficulty=None)
    )
    assert (cleared["key"], cleared["tempo"], cleared["difficulty"]) == (None, None, None)


def test_patching_something_else_leaves_key_tempo_and_difficulty_alone(app_env, insert_score):
    conn = db.connect()
    score_id = insert_score(conn, "a.pdf")
    score_routes.patch_score(score_id, api_models.ScorePatch(key=2, tempo=120, difficulty=3))
    patched = score_routes.patch_score(score_id, api_models.ScorePatch(title="Renamed"))
    assert patched["title"] == "Renamed"
    assert (patched["key"], patched["tempo"], patched["difficulty"]) == (2, 120, 3)


def test_a_zero_key_is_a_settable_value_not_an_omission(app_env, insert_score):
    """0 fifths is a real value, not an omission."""
    conn = db.connect()
    score_id = insert_score(conn, "a.pdf")
    patched = score_routes.patch_score(score_id, api_models.ScorePatch(key=0))
    assert patched["key"] == 0


@pytest.mark.parametrize("bad", [-8, 8])
def test_a_key_outside_the_fifths_range_is_a_422(client, insert_score, bad):
    conn = db.connect()
    score_id = insert_score(conn, "a.pdf")
    response = client.patch(f"/api/scores/{score_id}", json={"key": bad})
    assert response.status_code == 422


@pytest.mark.parametrize("bad", [19, 401])
def test_a_tempo_outside_the_bpm_range_is_a_422(client, insert_score, bad):
    conn = db.connect()
    score_id = insert_score(conn, "a.pdf")
    response = client.patch(f"/api/scores/{score_id}", json={"tempo": bad})
    assert response.status_code == 422


@pytest.mark.parametrize("bad", [0, 6])
def test_a_difficulty_outside_the_1_to_5_range_is_a_422(client, insert_score, bad):
    conn = db.connect()
    score_id = insert_score(conn, "a.pdf")
    response = client.patch(f"/api/scores/{score_id}", json={"difficulty": bad})
    assert response.status_code == 422


def test_a_non_integer_key_is_a_422(client, insert_score):
    conn = db.connect()
    score_id = insert_score(conn, "a.pdf")
    response = client.patch(f"/api/scores/{score_id}", json={"key": 2.5})
    assert response.status_code == 422


def test_a_bool_is_not_silently_taken_as_a_difficulty(client, insert_score):
    """Pydantic would coerce `true` to 1 for a plain int; StrictInt refuses it."""
    conn = db.connect()
    score_id = insert_score(conn, "a.pdf")
    response = client.patch(f"/api/scores/{score_id}", json={"difficulty": True})
    assert response.status_code == 422


# GET filters


def test_the_key_filter_narrows_to_an_exact_match(app_env, insert_score):
    conn = db.connect()
    a = insert_score(conn, "a.pdf")
    b = insert_score(conn, "b.pdf")
    score_routes.patch_score(a, api_models.ScorePatch(key=2))
    score_routes.patch_score(b, api_models.ScorePatch(key=-3))
    ids = {s["id"] for s in score_routes.list_scores(key=2)}
    assert ids == {a}


def test_the_difficulty_filter_narrows_to_an_exact_match(app_env, insert_score):
    conn = db.connect()
    a = insert_score(conn, "a.pdf")
    b = insert_score(conn, "b.pdf")
    score_routes.patch_score(a, api_models.ScorePatch(difficulty=5))
    score_routes.patch_score(b, api_models.ScorePatch(difficulty=1))
    ids = {s["id"] for s in score_routes.list_scores(difficulty=5)}
    assert ids == {a}


def test_the_tempo_filter_bounds_by_min_and_max(app_env, insert_score):
    conn = db.connect()
    slow = insert_score(conn, "slow.pdf")
    mid = insert_score(conn, "mid.pdf")
    fast = insert_score(conn, "fast.pdf")
    score_routes.patch_score(slow, api_models.ScorePatch(tempo=60))
    score_routes.patch_score(mid, api_models.ScorePatch(tempo=120))
    score_routes.patch_score(fast, api_models.ScorePatch(tempo=200))

    assert {s["id"] for s in score_routes.list_scores(tempo_min=100)} == {mid, fast}
    assert {s["id"] for s in score_routes.list_scores(tempo_max=150)} == {slow, mid}
    assert {s["id"] for s in score_routes.list_scores(tempo_min=100, tempo_max=150)} == {mid}


def test_a_zero_key_filter_is_not_dropped_as_though_it_were_unset(app_env, insert_score):
    conn = db.connect()
    a = insert_score(conn, "a.pdf")
    b = insert_score(conn, "b.pdf")
    score_routes.patch_score(a, api_models.ScorePatch(key=0))
    score_routes.patch_score(b, api_models.ScorePatch(key=2))
    assert {s["id"] for s in score_routes.list_scores(key=0)} == {a}


def test_key_and_difficulty_filters_compose_with_favorite(app_env, insert_score):
    conn = db.connect()
    a = insert_score(conn, "a.pdf")
    b = insert_score(conn, "b.pdf")
    score_routes.patch_score(a, api_models.ScorePatch(key=2, difficulty=3, favorite=True))
    score_routes.patch_score(b, api_models.ScorePatch(key=2, difficulty=3, favorite=False))
    ids = {s["id"] for s in score_routes.list_scores(key=2, difficulty=3, favorite=True)}
    assert ids == {a}


def test_a_score_with_no_key_set_is_excluded_from_a_key_filter(app_env, insert_score):
    conn = db.connect()
    a = insert_score(conn, "a.pdf")
    insert_score(conn, "b.pdf")
    score_routes.patch_score(a, api_models.ScorePatch(key=2))
    assert {s["id"] for s in score_routes.list_scores(key=2)} == {a}
    assert score_routes.list_scores(key=-5) == []


@pytest.mark.parametrize("bad", [-8, 8])
def test_a_key_filter_outside_the_fifths_range_is_a_422(client, bad):
    response = client.get(f"/api/scores?key={bad}")
    assert response.status_code == 422


@pytest.mark.parametrize("bad", [0, 6])
def test_a_difficulty_filter_outside_the_range_is_a_422(client, bad):
    response = client.get(f"/api/scores?difficulty={bad}")
    assert response.status_code == 422


@pytest.mark.parametrize("bad", [19, 401])
def test_a_tempo_min_filter_outside_the_bpm_range_is_a_422(client, bad):
    response = client.get(f"/api/scores?tempo_min={bad}")
    assert response.status_code == 422


# Opportunistic key fill (#8)


def test_transcribing_fills_a_null_key_from_a_glyph_decoded_signature(
    app_env, extractable_pdf, monkeypatch, insert_score
):
    """notation_and_tab.pdf decodes to key_fifths=2."""
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", extractable_pdf.parent)
    conn = db.connect()
    score_id = insert_score(conn, extractable_pdf.name)
    assert score_routes.get_score(score_id)["key"] is None

    result = transcription_routes.transcribe(score_id, body=None)
    assert result["key_fifths"] == 2
    assert result["key_signature_source"] == "glyph-decoded"

    assert score_routes.get_score(score_id)["key"] == 2


def test_transcribing_never_overwrites_a_hand_set_key(
    app_env, extractable_pdf, monkeypatch, insert_score
):
    """A key already set (by hand or an earlier transcription) is never overwritten."""
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", extractable_pdf.parent)
    conn = db.connect()
    score_id = insert_score(conn, extractable_pdf.name)
    score_routes.patch_score(score_id, api_models.ScorePatch(key=-5))

    result = transcription_routes.transcribe(score_id, body=None)
    assert result["key_fifths"] == 2  # the decoder still reads 2 off the page

    assert score_routes.get_score(score_id)["key"] == -5


def test_a_key_that_was_not_actually_decoded_is_never_copied(
    app_env, engraved, monkeypatch, insert_score
):
    """tab_only.pdf has no standard staff, so its key is assumed, not decoded, and
    copying that would claim "no sharps or flats" falsely."""
    fixture = engraved("tab_only")
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", fixture.parent)
    conn = db.connect()
    score_id = insert_score(conn, fixture.name)

    result = transcription_routes.transcribe(score_id, body=None)
    assert result["key_signature_source"] != "glyph-decoded"

    assert score_routes.get_score(score_id)["key"] is None


def test_transcribing_never_writes_tempo_or_difficulty(
    app_env, extractable_pdf, monkeypatch, insert_score
):
    """Neither is inferred (the decoder's tempo carries no confidence), and a
    hand-set difficulty survives a rescan."""
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", extractable_pdf.parent)
    conn = db.connect()
    score_id = insert_score(conn, extractable_pdf.name)
    score_routes.patch_score(score_id, api_models.ScorePatch(difficulty=4))

    transcription_routes.transcribe(score_id, body=None)
    transcription_routes.transcribe(score_id, body=None)  # a second pass, i.e. a rescan

    after = score_routes.get_score(score_id)
    assert after["tempo"] is None
    assert after["difficulty"] == 4
