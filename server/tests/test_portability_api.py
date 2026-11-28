"""Export and import: a lossless round trip, and an import that applies wholly or not
at all."""

import io
import json
import re
import sqlite3
import struct

import zipfile
import zlib
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fermata import api, db, instruments, library_ops, names, portability, practice, scanner
from fermata import trainer as trainer_module

FIXTURE = b"<score-file-bytes-standing-in-for-a-pdf>"
OTHER_FIXTURE = b"<a-second-score-entirely>"


@pytest.fixture
def library(app_env, tmp_path, monkeypatch):
    """A throwaway library; library_ops and scanner bind LIBRARY_DIR by value, so both are
    repointed."""
    root = tmp_path / "library"
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", root)
    monkeypatch.setattr(scanner, "LIBRARY_DIR", root)
    return root


@pytest.fixture
def client(library):
    app = FastAPI()
    app.include_router(api.router)
    return TestClient(app)


@pytest.fixture
def add_score(library):
    """Put a real file in the library with a score row hashed from its bytes."""

    def _add(rel: str, content: bytes = FIXTURE, title: str | None = None) -> int:
        path = library / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        stat = path.stat()
        conn = db.connect()
        parts = rel.split("/")
        cur = conn.execute(
            """INSERT INTO scores(title, collection, path, file_type, hash, size, mtime)
               VALUES (?, ?, ?, 'pdf', ?, ?, ?)""",
            (
                title or parts[-1].rsplit(".", 1)[0],
                parts[0] if len(parts) > 1 else None,
                rel,
                scanner.hash_file(path),
                stat.st_size,
                stat.st_mtime,
            ),
        )
        conn.commit()
        return cur.lastrowid

    return _add


def _zip_of(resp) -> zipfile.ZipFile:
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"] == "application/zip"
    return zipfile.ZipFile(io.BytesIO(resp.content))


def _switch_to_a_fresh_environment(monkeypatch, tmp_path, name: str):
    """Point config, db and the by-value LIBRARY_DIR bindings at a fresh empty root
    (a round trip needs a second environment)."""
    from fermata import config

    root = tmp_path / name
    (root / "library").mkdir(parents=True)
    monkeypatch.setattr(config, "LIBRARY_DIR", root / "library")
    monkeypatch.setattr(config, "CONFIG_DIR", root / "config")
    monkeypatch.setattr(config, "CACHE_DIR", root / "config" / "cache")
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", root / "library")
    monkeypatch.setattr(scanner, "LIBRARY_DIR", root / "library")
    monkeypatch.setattr(db, "DB_PATH", root / "config" / "fermata.db")
    (root / "config").mkdir(parents=True, exist_ok=True)
    db._local.conn = None
    db.init_db()


def _by_title(scores: list[dict]) -> dict[str, dict]:
    return {s["title"]: s for s in scores}


def test_export_import_round_trip_is_lossless(client, library, add_score, tmp_path, monkeypatch):
    # Source library with one of everything #32/#58 name.
    prelude_id = add_score("Classical/Prelude.pdf", content=FIXTURE, title="Prelude")
    etude_id = add_score("Classical/Etude.pdf", content=OTHER_FIXTURE, title="Etude")
    doomed_id = add_score("Inbox/Doomed.pdf", content=b"<gone but not forgotten>", title="Doomed")

    instrument = client.post(
        "/api/instruments",
        json={
            "name": "Parlour guitar",
            "string_count": 6,
            "string_pitches": ["E2", "A2", "D3", "G3", "B3", "E4"],
            "fretted": True,
            "fret_count": 19,
            "capo": 2,
            "reference_pitch": 442.0,
        },
    ).json()
    client.patch(
        f"/api/scores/{prelude_id}",
        json={"favorite": True, "instrument_id": instrument["id"], "tags": ["warm-up", "recital"]},
    )
    client.patch(f"/api/scores/{etude_id}", json={"tags": ["recital"]})

    conn = db.connect()
    conn.execute(
        """INSERT INTO transcriptions(score_id, format, content, source, confidence)
           VALUES (?, 'alphatex', ?, 'edited', ?)""",
        (prelude_id, '\\title "Prelude"\n.\n:4 0.1 |', json.dumps({"bars_overfull": 0})),
    )
    conn.commit()

    # Sessions across activities, plus one against no score, whose score_id must stay null.
    client.post(
        f"/api/scores/{prelude_id}/practice",
        json={"seconds": 900, "tempo_bpm": 88, "target_tempo_bpm": 112, "mode": "section",
              "rating": 4, "note": "bar 12 still rushes"},
    )
    client.post(
        f"/api/scores/{etude_id}/practice",
        json={"seconds": 600, "mode": "run_through", "rating": 3},
    )
    client.post(
        "/api/practice/sessions",
        json={"seconds": 300, "activity": "ear_training", "note": "interval drill"},
    )

    client.post(
        "/api/practice/goals",
        json={"scope": "score", "score_id": prelude_id, "target_days": 3,
              "intent": "clean at full tempo"},
    )

    client.put("/api/settings", json={"staff_theme": "noir", "week_starts_on": "sunday"})

    # A hand-arranged setlist (#6) including a score about to be trashed.
    setlist = client.post("/api/setlists", json={"name": "Recital order"}).json()
    for member in (prelude_id, etude_id, doomed_id):
        added = client.post(f"/api/setlists/{setlist['id']}/scores", json={"score_id": member})
        assert added.status_code == 200, added.text
    # Reorder so the stored order isn't the insertion order.
    reordered = client.put(
        f"/api/setlists/{setlist['id']}/order",
        json={"score_ids": [etude_id, doomed_id, prelude_id]},
    )
    assert reordered.status_code == 200, reordered.text

    # Trashed with practice attached; include_trash defaults to true.
    delete_result = client.delete(f"/api/scores/{doomed_id}")
    assert delete_result.status_code == 200, delete_result.text

    expected_scores = _by_title(client.get("/api/scores").json())
    expected_trash = _by_title(client.get("/api/trash").json())
    expected_sessions = sorted(
        client.get("/api/practice/sessions").json()["sessions"],
        key=lambda s: (s["seconds"], s["note"] or ""),
    )
    expected_goals = client.get("/api/practice/goals").json()["goals"]
    expected_settings = client.get("/api/settings").json()
    expected_instruments = client.get("/api/instruments").json()
    expected_transcription = client.get(f"/api/scores/{prelude_id}/transcription").json()

    export_resp = client.get("/api/export")
    archive = export_resp.content

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    assert client.get("/api/scores").json() == []

    import_resp = client.post(
        "/api/import",
        params={"dry_run": "false"},
        files={"file": ("export.zip", archive, "application/zip")},
    )
    assert import_resp.status_code == 200, import_resp.text
    summary = import_resp.json()
    assert summary["dry_run"] is False
    assert summary["scores_imported"] == 3
    assert summary["scores_trashed_imported"] == 1
    assert summary["files_written"] == 3
    assert summary["transcriptions_imported"] == 1
    assert summary["practice_sessions_imported"] == 3
    assert summary["practice_goals_imported"] == 1
    assert summary["instruments_imported"] == 1
    assert summary["tags_imported"] == 2
    assert summary["setlists_imported"] == 1
    assert summary["setlist_scores_imported"] == 3

    actual_scores = _by_title(client.get("/api/scores").json())
    actual_trash = _by_title(client.get("/api/trash").json())

    for title in ("Prelude", "Etude"):
        exp, act = expected_scores[title], actual_scores[title]
        for field in (
            "title", "composer", "collection", "series", "source", "path",
            "file_type", "content_kind", "pages", "favorite", "hash", "size",
            "last_page", "missing_since", "deleted_at", "deleted_from",
            "tags", "practice_seconds", "last_practiced",
        ):
            assert act[field] == exp[field], f"{title}.{field}: {act[field]!r} != {exp[field]!r}"

    doomed_exp, doomed_act = expected_trash["Doomed"], actual_trash["Doomed"]
    for field in ("title", "deleted_from", "tags", "hash", "size"):
        assert doomed_act[field] == doomed_exp[field]
    assert doomed_act["deleted_at"] is not None
    trashed_path = tmp_path / "target" / "library" / doomed_act["path"]
    assert trashed_path.read_bytes() == b"<gone but not forgotten>"

    # Both ends get fresh ids on the target; the link must survive the remap.
    assert len(expected_instruments) == 1
    actual_instruments = client.get("/api/instruments").json()
    assert len(actual_instruments) == 1
    for field in ("name", "kind", "fretted", "string_count", "string_pitches",
                   "fret_count", "capo", "reference_pitch"):
        assert actual_instruments[0][field] == expected_instruments[0][field]
    assert actual_scores["Prelude"]["instrument_id"] is not None

    actual_transcription = client.get(
        f"/api/scores/{actual_scores['Prelude']['id']}/transcription"
    ).json()
    for field in ("format", "content", "source"):
        assert actual_transcription[field] == expected_transcription[field]

    actual_sessions = sorted(
        client.get("/api/practice/sessions").json()["sessions"],
        key=lambda s: (s["seconds"], s["note"] or ""),
    )
    assert len(actual_sessions) == len(expected_sessions) == 3
    for exp, act in zip(expected_sessions, actual_sessions, strict=True):
        for field in ("activity", "mode", "started_at", "local_date", "seconds",
                       "tempo_bpm", "target_tempo_bpm", "rating", "note"):
            assert act[field] == exp[field], f"session {field}: {act[field]!r} != {exp[field]!r}"

    actual_goals = client.get("/api/practice/goals").json()["goals"]
    assert len(actual_goals) == len(expected_goals) == 1
    for field in ("period", "period_start", "period_end", "target_days",
                  "target_minutes", "scope", "activity", "intent", "reflection",
                  "realistic"):
        assert actual_goals[0][field] == expected_goals[0][field]

    assert client.get("/api/settings").json() == expected_settings

    actual_setlists = client.get("/api/setlists").json()
    assert len(actual_setlists) == 1
    assert actual_setlists[0]["name"] == "Recital order"
    # The trashed member still counts: it is still in the setlist.
    assert actual_setlists[0]["score_count"] == 3
    actual_setlist = client.get(f"/api/setlists/{actual_setlists[0]['id']}").json()
    assert [m["score"]["title"] for m in actual_setlist["scores"]] == ["Etude", "Doomed", "Prelude"]
    assert [m["position"] for m in actual_setlist["scores"]] == [1, 2, 3]
    # The trashed member comes back marked, not dropped (#6).
    doomed_member = next(
        m for m in actual_setlist["scores"] if m["score"]["title"] == "Doomed"
    )
    assert doomed_member["score"]["deleted_at"] is not None
    # Members point at target-side ids, not source ones.
    target_score_ids = {s["id"] for s in client.get("/api/scores").json()} | {
        s["id"] for s in client.get("/api/trash").json()
    }
    assert all(m["score"]["id"] in target_score_ids for m in actual_setlist["scores"])


def test_each_scores_instrument_survives_a_round_trip_by_value(
    client, library, add_score, engraved, tmp_path, monkeypatch
):
    """The target already has an instrument, so keeping archive ids would point wrong."""
    standard = ["E2", "A2", "D3", "G3", "B3", "E4"]
    dadgad = ["D2", "A2", "D3", "G3", "A3", "D4"]

    def instrument(name, pitches):
        return client.post("/api/instruments", json={
            "name": name, "fretted": True, "string_count": len(pitches),
            "string_pitches": pitches, "fret_count": 22,
        }).json()

    retuned_id = add_score(
        "Guitar/Retuned.pdf", content=engraved("drop_d").read_bytes(), title="Retuned")
    plain_id = add_score("Guitar/Plain.pdf", content=OTHER_FIXTURE, title="Plain")
    add_score("Guitar/Unassigned.pdf", content=FIXTURE, title="Unassigned")
    standard_row = instrument("Standard guitar", standard)
    dadgad_row = instrument("DADGAD guitar", dadgad)
    for score_id, row in ((retuned_id, dadgad_row), (plain_id, standard_row)):
        assert client.patch(
            f"/api/scores/{score_id}", json={"instrument_id": row["id"]}
        ).status_code == 200
    before = client.post(f"/api/scores/{retuned_id}/transcribe").json()
    assert before["tuning_source"] == "instrument"
    archive = client.get("/api/export").content

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    instrument("Already here", ["G4", "C4", "E4", "A4"])
    imported = client.post(
        "/api/import", params={"dry_run": "false"},
        files={"file": ("export.zip", archive, "application/zip")},
    )
    assert imported.status_code == 200, imported.text

    scores = _by_title(client.get("/api/scores").json())

    def instrument_of(title):
        instrument_id = scores[title]["instrument_id"]
        if instrument_id is None:
            return None
        found = client.get(f"/api/instruments/{instrument_id}").json()
        return found["name"], found["string_pitches"]

    assert instrument_of("Retuned") == ("DADGAD guitar", dadgad)
    assert instrument_of("Plain") == ("Standard guitar", standard)
    assert instrument_of("Unassigned") is None
    assert scores["Retuned"]["instrument_id"] != dadgad_row["id"], "no renumbering to test"

    after = client.post(f"/api/scores/{scores['Retuned']['id']}/transcribe").json()
    assert (after["tuning"], after["tuning_source"]) == (dadgad, "instrument")
    assert after["content"] == before["content"]


# Expected tables come from the schema, so one left out of the export is caught (#243).
def test_export_table_names_matches_every_table_the_schema_creates(client):
    """Read from sqlite_master after init_db, not from the schema text."""
    conn = db.connect()
    try:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
    finally:
        conn.close()
    live_tables = {row[0] for row in rows}
    # Sanity floor: a catalog read that saw too few tables would pass for the wrong reason.
    assert len(live_tables) >= 14
    assert live_tables == set(portability.EXPORT_TABLE_NAMES)


# #243: drill history rides the same round trip as practice_sessions.


def test_export_import_round_trip_carries_trainer_attempts(client, tmp_path, monkeypatch):
    """Attempts point at the right imported session: a decoy comes first and the
    target already has one, so a raw source session_id would land on the wrong row."""
    decoy_session = client.post(
        "/api/practice/sessions", json={"seconds": 60, "activity": "ear_training"}
    ).json()
    real_session = client.post(
        "/api/practice/sessions", json={"seconds": 120, "activity": "fretboard"}
    ).json()
    assert real_session["id"] != decoy_session["id"]

    attempt1 = client.post(
        "/api/trainer/attempts",
        json={
            "session_id": real_session["id"],
            "drill": "fret_to_note",
            "direction": "position_to_note",
            "target_string": 6,
            "target_fret": 3,
            "target_note": "G",
            "given_note": "G",
        },
    ).json()
    attempt2 = client.post(
        "/api/trainer/attempts",
        json={
            "session_id": real_session["id"],
            "drill": "fret_to_note",
            "direction": "position_to_note",
            "target_string": 1,
            "target_fret": 0,
            "target_note": "E",
            "given_note": "F",
        },
    ).json()
    chord_attempt = client.post(
        "/api/trainer/chord-attempts",
        json={
            "session_id": real_session["id"],
            "drill": "chord_flashcards",
            "direction": "shape_to_name",
            "target_root": "C",
            "target_quality": "major",
            "target_shape": [
                {"string": 5, "fret": 3},
                {"string": 4, "fret": 2},
                {"string": 3, "fret": 0},
                {"string": 2, "fret": 1},
                {"string": 1, "fret": 0},
            ],
            "given_root": "C",
            "given_quality": "major",
        },
    ).json()
    assert chord_attempt["correct"] is True

    manifest = json.loads(_zip_of(client.get("/api/export")).read("manifest.json"))
    assert [r["id"] for r in manifest["tables"]["trainer_attempts"]] == [
        attempt1["id"], attempt2["id"],
    ]
    assert len(manifest["tables"]["trainer_chord_attempts"]) == 1

    archive = client.get("/api/export").content

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    # A session already in the target, so imported ids can't coincide with the source's.
    preexisting = client.post(
        "/api/practice/sessions", json={"seconds": 999, "activity": "ear_training"}
    ).json()

    import_resp = client.post(
        "/api/import", params={"dry_run": "false"},
        files={"file": ("export.zip", archive, "application/zip")},
    )
    assert import_resp.status_code == 200, import_resp.text
    summary = import_resp.json()
    assert summary["trainer_attempts_imported"] == 2
    assert summary["trainer_chord_attempts_imported"] == 1

    target_sessions = client.get("/api/practice/sessions").json()["sessions"]
    imported_real_session = next(
        s for s in target_sessions if s["seconds"] == 120 and s["activity"] == "fretboard"
    )
    assert imported_real_session["id"] != preexisting["id"]
    assert imported_real_session["id"] != real_session["id"]  # a fresh id, not the source's

    new_attempts = sorted(
        client.get("/api/trainer/attempts").json()["attempts"], key=lambda a: a["target_note"]
    )
    assert [a["target_note"] for a in new_attempts] == ["E", "G"]
    for a in new_attempts:
        assert a["session_id"] == imported_real_session["id"]
        assert a["session_id"] != preexisting["id"]

    new_chord_attempts = client.get("/api/trainer/chord-attempts").json()["attempts"]
    assert len(new_chord_attempts) == 1
    assert new_chord_attempts[0]["target_root"] == "C"
    assert new_chord_attempts[0]["target_quality"] == "major"
    assert new_chord_attempts[0]["correct"] is True
    assert new_chord_attempts[0]["session_id"] == imported_real_session["id"]


def test_import_accepts_an_archive_from_before_the_trainer_tables_existed(
    client, add_score, tmp_path, monkeypatch
):
    """An archive without the drill-attempt tables imports; any other difference in
    the `tables` keys is refused."""
    add_score("Prelude.pdf", title="Prelude")
    manifest = json.loads(
        _zip_of(client.get("/api/export?include_files=false")).read("manifest.json")
    )
    assert set(manifest["tables"]) == set(portability.EXPORT_TABLE_NAMES)
    del manifest["tables"]["trainer_attempts"]
    del manifest["tables"]["trainer_chord_attempts"]
    archive = _bytes_of_zip({"manifest.json": json.dumps(manifest).encode()})

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    resp = client.post(
        "/api/import", params={"dry_run": "false"},
        files={"file": ("legacy-ten-table.zip", archive, "application/zip")},
    )
    assert resp.status_code == 200, resp.text
    summary = resp.json()
    assert summary["trainer_attempts_imported"] == 0
    assert summary["trainer_chord_attempts_imported"] == 0
    assert client.get("/api/scores").json()[0]["title"] == "Prelude"
    assert client.get("/api/trainer/attempts").json()["total"] == 0
    assert client.get("/api/trainer/chord-attempts").json()["total"] == 0


# #236: named drill scopes and their strings ride the round trip, and
# practice_sessions.preset_id follows the id remap.


def test_export_import_round_trip_carries_presets_their_strings_and_the_sessions_reference(
    client, tmp_path, monkeypatch
):
    """Presets keep their string sets and the session names the right imported preset;
    the target already holds rows, so a raw source id would land on the wrong one."""
    decoy = client.post(
        "/api/trainer/presets",
        json={"name": "Open position", "start_fret": 0, "end_fret": 3, "strings": [6, 5, 4]},
    ).json()
    real = client.post(
        "/api/trainer/presets",
        json={
            "name": "Fifth position",
            "start_fret": 5,
            "end_fret": 9,
            "strings": [1, 2, 3],
            "key_root": "G",
            "key_quality": "minor",
        },
    ).json()
    assert real["id"] != decoy["id"]
    session = client.post(
        "/api/practice/sessions",
        json={"seconds": 120, "activity": "fretboard", "preset_id": real["id"]},
    ).json()
    assert session["preset_id"] == real["id"]

    manifest = json.loads(_zip_of(client.get("/api/export")).read("manifest.json"))
    assert [r["id"] for r in manifest["tables"]["trainer_scope_presets"]] == [
        decoy["id"], real["id"],
    ]
    # One row per string, never a list in a column.
    assert len(manifest["tables"]["trainer_scope_preset_strings"]) == 6

    archive = client.get("/api/export").content

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    preexisting = client.post(
        "/api/trainer/presets",
        json={"name": "Already here", "start_fret": 0, "end_fret": 12, "strings": [6]},
    ).json()
    client.post("/api/practice/sessions", json={"seconds": 999, "activity": "ear_training"})

    import_resp = client.post(
        "/api/import", params={"dry_run": "false"},
        files={"file": ("export.zip", archive, "application/zip")},
    )
    assert import_resp.status_code == 200, import_resp.text
    summary = import_resp.json()
    assert summary["trainer_presets_imported"] == 2
    assert summary["trainer_preset_strings_imported"] == 6

    by_name = {p["name"]: p for p in client.get("/api/trainer/presets").json()}
    assert set(by_name) == {"Already here", "Open position", "Fifth position"}
    assert by_name["Open position"]["strings"] == [4, 5, 6]
    assert by_name["Fifth position"]["strings"] == [1, 2, 3]
    assert by_name["Fifth position"]["start_fret"] == 5
    assert by_name["Fifth position"]["end_fret"] == 9
    assert by_name["Fifth position"]["key_root"] == "G"
    assert by_name["Fifth position"]["key_quality"] == "minor"
    # Fresh ids, and the session names the right one.
    imported_real = by_name["Fifth position"]
    assert imported_real["id"] not in {real["id"], preexisting["id"]}
    imported_session = next(
        s
        for s in client.get("/api/practice/sessions").json()["sessions"]
        if s["seconds"] == 120
    )
    assert imported_session["preset_id"] == imported_real["id"]
    assert imported_session["preset_id"] != by_name["Open position"]["id"]
    assert imported_session["preset_id"] != preexisting["id"]


def test_import_accepts_an_archive_from_before_named_scopes_existed(
    client, add_score, tmp_path, monkeypatch
):
    """An archive from before named scopes (no preset tables, no preset_id column) still imports."""
    add_score("Prelude.pdf", title="Prelude")
    client.post("/api/practice/sessions", json={"seconds": 300, "activity": "fretboard"})
    manifest = json.loads(
        _zip_of(client.get("/api/export?include_files=false")).read("manifest.json")
    )
    assert set(manifest["tables"]) == set(portability.EXPORT_TABLE_NAMES)
    del manifest["tables"]["trainer_scope_presets"]
    del manifest["tables"]["trainer_scope_preset_strings"]
    for row in manifest["tables"]["practice_sessions"]:
        del row["preset_id"]
    archive = _bytes_of_zip({"manifest.json": json.dumps(manifest).encode()})

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    resp = client.post(
        "/api/import", params={"dry_run": "false"},
        files={"file": ("legacy-twelve-table.zip", archive, "application/zip")},
    )
    assert resp.status_code == 200, resp.text
    summary = resp.json()
    assert summary["trainer_presets_imported"] == 0
    assert summary["trainer_preset_strings_imported"] == 0
    assert summary["practice_sessions_imported"] == 1
    assert client.get("/api/scores").json()[0]["title"] == "Prelude"
    assert client.get("/api/trainer/presets").json() == []
    # The restored session names no scope.
    restored = client.get("/api/practice/sessions").json()["sessions"]
    assert [s["seconds"] for s in restored] == [300]
    assert [s["preset_id"] for s in restored] == [None]


def test_an_archive_naming_a_preset_it_does_not_carry_is_refused_before_anything_is_written(
    client, add_score
):
    """A session naming a preset the archive lacks is refused, like any dangling reference."""
    add_score("Prelude.pdf", title="Prelude")
    preset = client.post(
        "/api/trainer/presets",
        json={"name": "Fifth position", "start_fret": 5, "end_fret": 9, "strings": [1, 2]},
    ).json()
    client.post(
        "/api/practice/sessions",
        json={"seconds": 120, "activity": "fretboard", "preset_id": preset["id"]},
    )
    manifest = json.loads(
        _zip_of(client.get("/api/export?include_files=false")).read("manifest.json")
    )
    manifest["tables"]["trainer_scope_presets"] = []
    manifest["tables"]["trainer_scope_preset_strings"] = []
    archive = _bytes_of_zip({"manifest.json": json.dumps(manifest).encode()})

    resp = client.post(
        "/api/import", params={"dry_run": "false"},
        files={"file": ("broken.zip", archive, "application/zip")},
    )
    assert resp.status_code == 422, resp.text
    assert "preset" in resp.json()["detail"]


# #260: a same-named preset is renamed rather than refusing the archive. Only this
# collision gets that (see the comment above EXPORT_TABLE_NAMES); others still 409.


def test_import_renames_a_preset_that_collides_with_one_already_in_the_target_library(
    client, tmp_path, monkeypatch
):
    """The colliding preset imports under a derived name with its strings, and the session
    points at that copy. Dry run reports the same rename."""
    real = client.post(
        "/api/trainer/presets",
        json={"name": "Fifth position", "start_fret": 5, "end_fret": 9, "strings": [1, 2, 3]},
    ).json()
    client.post(
        "/api/practice/sessions",
        json={"seconds": 120, "activity": "fretboard", "preset_id": real["id"]},
    )
    archive = client.get("/api/export").content

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    preexisting = client.post(
        "/api/trainer/presets",
        json={"name": "Fifth position", "start_fret": 0, "end_fret": 12, "strings": [6]},
    ).json()

    expected_rename = [{"from": "Fifth position", "to": "Fifth position (imported)"}]

    preview = client.post(
        "/api/import", files={"file": ("export.zip", archive, "application/zip")}
    )
    assert preview.status_code == 200, preview.text
    preview_body = preview.json()
    assert preview_body["dry_run"] is True
    assert preview_body["trainer_scope_presets_renamed"] == expected_rename

    applied = client.post(
        "/api/import", params={"dry_run": "false"},
        files={"file": ("export.zip", archive, "application/zip")},
    )
    assert applied.status_code == 200, applied.text
    applied_body = applied.json()
    assert applied_body["dry_run"] is False
    assert applied_body["trainer_scope_presets_renamed"] == expected_rename

    by_name = {p["name"]: p for p in client.get("/api/trainer/presets").json()}
    assert set(by_name) == {"Fifth position", "Fifth position (imported)"}
    imported = by_name["Fifth position (imported)"]
    assert imported["strings"] == [1, 2, 3]
    assert imported["start_fret"] == 5
    assert imported["end_fret"] == 9
    assert by_name["Fifth position"]["id"] == preexisting["id"]
    assert by_name["Fifth position"]["strings"] == [6]

    imported_session = next(
        s for s in client.get("/api/practice/sessions").json()["sessions"]
        if s["seconds"] == 120
    )
    assert imported_session["preset_id"] == imported["id"]
    assert imported_session["preset_id"] != preexisting["id"]


def test_a_second_import_of_the_same_archive_derives_imported_2(client, tmp_path, monkeypatch):
    """Renames re-read the library each call, so a second import skips the first's "(imported)"."""
    client.post(
        "/api/trainer/presets",
        json={"name": "Fifth position", "start_fret": 5, "end_fret": 9, "strings": [1, 2, 3]},
    )
    archive = client.get("/api/export").content

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    client.post(
        "/api/trainer/presets",
        json={"name": "Fifth position", "start_fret": 0, "end_fret": 12, "strings": [6]},
    )

    first = client.post(
        "/api/import", params={"dry_run": "false"},
        files={"file": ("export.zip", archive, "application/zip")},
    )
    assert first.status_code == 200, first.text
    assert first.json()["trainer_scope_presets_renamed"] == [
        {"from": "Fifth position", "to": "Fifth position (imported)"}
    ]

    second = client.post(
        "/api/import", params={"dry_run": "false"},
        files={"file": ("export.zip", archive, "application/zip")},
    )
    assert second.status_code == 200, second.text
    assert second.json()["trainer_scope_presets_renamed"] == [
        {"from": "Fifth position", "to": "Fifth position (imported 2)"}
    ]
    names = {p["name"] for p in client.get("/api/trainer/presets").json()}
    assert names == {
        "Fifth position", "Fifth position (imported)", "Fifth position (imported 2)",
    }


def test_a_collision_differing_only_in_case_is_renamed(client, tmp_path, monkeypatch):
    """The unique index is `(owner, name COLLATE NOCASE)`, so the rename check ignores case too."""
    client.post(
        "/api/trainer/presets",
        json={"name": "fifth position", "start_fret": 5, "end_fret": 9, "strings": [1, 2, 3]},
    )
    archive = client.get("/api/export").content

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    client.post(
        "/api/trainer/presets",
        json={"name": "FIFTH POSITION", "start_fret": 0, "end_fret": 12, "strings": [6]},
    )

    resp = client.post(
        "/api/import", params={"dry_run": "false"},
        files={"file": ("export.zip", archive, "application/zip")},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["trainer_scope_presets_renamed"] == [
        {"from": "fifth position", "to": "fifth position (imported)"}
    ]
    names = sorted(p["name"] for p in client.get("/api/trainer/presets").json())
    assert names == ["FIFTH POSITION", "fifth position (imported)"]


def test_two_identically_named_presets_within_one_archive_do_not_500(
    client, tmp_path, monkeypatch
):
    """Two same-named presets in one archive (hand-edited; the API can't make them)
    both import."""
    client.post(
        "/api/trainer/presets",
        json={"name": "Alpha", "start_fret": 0, "end_fret": 4, "strings": [6, 5]},
    )
    manifest = json.loads(_zip_of(client.get("/api/export")).read("manifest.json"))
    presets = manifest["tables"]["trainer_scope_presets"]
    strings = manifest["tables"]["trainer_scope_preset_strings"]
    assert len(presets) == 1
    original_id = presets[0]["id"]
    dup = dict(presets[0])
    dup["id"] = original_id + 1000
    presets.append(dup)
    for row in list(strings):
        if row["preset_id"] == original_id:
            strings.append({**row, "preset_id": dup["id"]})
    archive = _bytes_of_zip({"manifest.json": json.dumps(manifest).encode()})

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    resp = client.post(
        "/api/import", params={"dry_run": "false"},
        files={"file": ("dup-name.zip", archive, "application/zip")},
    )
    assert resp.status_code == 200, resp.text
    summary = resp.json()
    assert summary["trainer_presets_imported"] == 2
    assert summary["trainer_scope_presets_renamed"] == [
        {"from": "Alpha", "to": "Alpha (imported)"}
    ]
    names = sorted(p["name"] for p in client.get("/api/trainer/presets").json())
    assert names == ["Alpha", "Alpha (imported)"]


def test_a_preset_row_whose_name_is_not_a_string_is_refused_by_the_normaliser(
    client, tmp_path, monkeypatch
):
    """A preset name that is null, missing or not a string is a 422 in both modes."""
    client.post(
        "/api/trainer/presets",
        json={"name": "Untouched", "start_fret": 0, "end_fret": 4, "strings": [6]},
    )
    manifest = json.loads(_zip_of(client.get("/api/export")).read("manifest.json"))
    template = manifest["tables"]["trainer_scope_presets"][0]

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")

    shapes = {
        "null": {**template, "name": None},
        "missing": {k: v for k, v in template.items() if k != "name"},
        "integer": {**template, "name": 42},
    }
    for shape, bad_row in shapes.items():
        bad_manifest = json.loads(json.dumps(manifest))  # deep copy - each shape is independent
        bad_manifest["tables"]["trainer_scope_presets"] = [bad_row]
        archive = _bytes_of_zip({"manifest.json": json.dumps(bad_manifest).encode()})

        preview = client.post(
            "/api/import", files={"file": (f"{shape}.zip", archive, "application/zip")},
        )
        assert preview.status_code == 422, f"{shape} dry run: {preview.text}"
        assert "needs a name" in preview.text, preview.text
        assert "trainer_scope_presets row 0" in preview.text, preview.text

        applied = client.post(
            "/api/import", params={"dry_run": "false"},
            files={"file": (f"{shape}.zip", archive, "application/zip")},
        )
        assert applied.status_code == 422, f"{shape} applied: {applied.text}"
        assert "needs a name" in applied.text, applied.text

    assert client.get("/api/trainer/presets").json() == []


def test_a_cap_length_colliding_preset_name_is_trimmed_to_fit(client, tmp_path, monkeypatch):
    """A derived name still fits MAX_PRESET_NAME_CHARS, on a first and a second import."""
    long_name = "A" * trainer_module.MAX_PRESET_NAME_CHARS
    assert len(long_name) == 200
    client.post(
        "/api/trainer/presets",
        json={"name": long_name, "start_fret": 5, "end_fret": 9, "strings": [1, 2, 3]},
    )
    archive = client.get("/api/export").content

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    client.post(
        "/api/trainer/presets",
        json={"name": long_name, "start_fret": 0, "end_fret": 12, "strings": [6]},
    )

    first = client.post(
        "/api/import", params={"dry_run": "false"},
        files={"file": ("long.zip", archive, "application/zip")},
    )
    assert first.status_code == 200, first.text
    renamed = first.json()["trainer_scope_presets_renamed"]
    assert len(renamed) == 1
    assert renamed[0]["from"] == long_name
    assert len(renamed[0]["to"]) <= trainer_module.MAX_PRESET_NAME_CHARS
    assert renamed[0]["to"].endswith("(imported)")

    names = {p["name"] for p in client.get("/api/trainer/presets").json()}
    assert long_name in names
    assert renamed[0]["to"] in names
    assert all(len(n) <= trainer_module.MAX_PRESET_NAME_CHARS for n in names)

    second = client.post(
        "/api/import", params={"dry_run": "false"},
        files={"file": ("long.zip", archive, "application/zip")},
    )
    assert second.status_code == 200, second.text
    second_renamed = second.json()["trainer_scope_presets_renamed"]
    assert len(second_renamed) == 1
    assert second_renamed[0]["from"] == long_name
    assert second_renamed[0]["to"] != renamed[0]["to"]
    assert len(second_renamed[0]["to"]) <= trainer_module.MAX_PRESET_NAME_CHARS
    names_after = {p["name"] for p in client.get("/api/trainer/presets").json()}
    assert len(names_after) == 3
    assert all(len(n) <= trainer_module.MAX_PRESET_NAME_CHARS for n in names_after)


def test_a_unicode_collision_nocase_would_not_actually_raise_on_is_not_renamed(
    client, tmp_path, monkeypatch
):
    """The index uses SQLite's ASCII-only NOCASE, not casefold(): 'Straße' and 'STRASSE' don't
    collide there, so aren't renamed; 'Fifth' and 'FIFTH' still are."""
    client.post(
        "/api/trainer/presets",
        json={"name": "STRASSE", "start_fret": 5, "end_fret": 9, "strings": [1, 2, 3]},
    )
    client.post(
        "/api/trainer/presets",
        json={"name": "Fifth", "start_fret": 0, "end_fret": 4, "strings": [1]},
    )
    archive = client.get("/api/export").content

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    client.post(
        "/api/trainer/presets",
        json={"name": "Straße", "start_fret": 0, "end_fret": 12, "strings": [6]},
    )
    client.post(
        "/api/trainer/presets",
        json={"name": "FIFTH", "start_fret": 0, "end_fret": 4, "strings": [2]},
    )

    resp = client.post(
        "/api/import", params={"dry_run": "false"},
        files={"file": ("export.zip", archive, "application/zip")},
    )
    assert resp.status_code == 200, resp.text
    renamed = resp.json()["trainer_scope_presets_renamed"]
    assert renamed == [{"from": "Fifth", "to": "Fifth (imported)"}]
    names = sorted(p["name"] for p in client.get("/api/trainer/presets").json())
    assert names == ["FIFTH", "Fifth (imported)", "STRASSE", "Straße"]


# #268: archived presets go through trainer.normalise_preset, as POST does, before
# #260's collision check, which then uses the cleaned name.


def test_a_5000_character_preset_name_is_refused_in_both_modes(client, tmp_path, monkeypatch):
    """A name over the route's own length cap is refused in both modes."""
    client.post(
        "/api/trainer/presets",
        json={"name": "seed", "start_fret": 0, "end_fret": 4, "strings": [6]},
    )
    manifest = json.loads(_zip_of(client.get("/api/export")).read("manifest.json"))
    manifest["tables"]["trainer_scope_presets"][0]["name"] = "N" * 5000

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    archive = _bytes_of_zip({"manifest.json": json.dumps(manifest).encode()})

    preview = client.post(
        "/api/import", files={"file": ("evil.zip", archive, "application/zip")},
    )
    assert preview.status_code == 422, preview.text
    assert "trainer_scope_presets row 0" in preview.text, preview.text
    assert "200 characters" in preview.text, preview.text

    applied = client.post(
        "/api/import", params={"dry_run": "false"},
        files={"file": ("evil.zip", archive, "application/zip")},
    )
    assert applied.status_code == 422, applied.text
    assert client.get("/api/trainer/presets").json() == []


def test_a_whitespace_padded_preset_name_imports_cleaned_and_collides_per_260(
    client, tmp_path, monkeypatch
):
    """A padded name is cleaned first, then collides and is renamed with reason
    "collision". The padding is hand-written: POST cleans names on the way in."""
    client.post(
        "/api/trainer/presets",
        json={"name": "Fifth position", "start_fret": 5, "end_fret": 9, "strings": [1, 2, 3]},
    )
    manifest = json.loads(_zip_of(client.get("/api/export")).read("manifest.json"))
    manifest["tables"]["trainer_scope_presets"][0]["name"] = "  Fifth position  "

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    client.post(
        "/api/trainer/presets",
        json={"name": "Fifth position", "start_fret": 0, "end_fret": 12, "strings": [6]},
    )
    archive = _bytes_of_zip({"manifest.json": json.dumps(manifest).encode()})

    preview = client.post(
        "/api/import", files={"file": ("export.zip", archive, "application/zip")},
    )
    assert preview.status_code == 200, preview.text
    expected = [
        {
            "from": "  Fifth position  ",
            "to": "Fifth position (imported)",
            "reason": "collision",
        }
    ]
    assert preview.json()["trainer_scope_presets_renamed"] == expected

    applied = client.post(
        "/api/import", params={"dry_run": "false"},
        files={"file": ("export.zip", archive, "application/zip")},
    )
    assert applied.status_code == 200, applied.text
    assert applied.json()["trainer_scope_presets_renamed"] == expected

    names = sorted(p["name"] for p in client.get("/api/trainer/presets").json())
    assert names == ["Fifth position", "Fifth position (imported)"]


def test_a_whitespace_padded_preset_name_that_does_not_collide_is_reported_cleaned(
    client, tmp_path, monkeypatch
):
    """A cleaned name that doesn't collide is still reported, with reason "cleaned"."""
    client.post(
        "/api/trainer/presets",
        json={"name": "Open position", "start_fret": 0, "end_fret": 4, "strings": [6]},
    )
    manifest = json.loads(_zip_of(client.get("/api/export")).read("manifest.json"))
    manifest["tables"]["trainer_scope_presets"][0]["name"] = "  Open position  "

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    archive = _bytes_of_zip({"manifest.json": json.dumps(manifest).encode()})

    resp = client.post(
        "/api/import", params={"dry_run": "false"},
        files={"file": ("export.zip", archive, "application/zip")},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["trainer_scope_presets_renamed"] == [
        {"from": "  Open position  ", "to": "Open position", "reason": "cleaned"}
    ]
    names = [p["name"] for p in client.get("/api/trainer/presets").json()]
    assert names == ["Open position"]


def test_a_preset_fret_outside_bounds_is_refused(client, tmp_path, monkeypatch):
    """A fret outside MIN_FRET/MAX_FRET, which only a hand-edited archive can carry, is refused."""
    client.post(
        "/api/trainer/presets",
        json={"name": "Valid", "start_fret": 0, "end_fret": 4, "strings": [6]},
    )
    manifest = json.loads(_zip_of(client.get("/api/export")).read("manifest.json"))
    manifest["tables"]["trainer_scope_presets"][0]["end_fret"] = 37

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    archive = _bytes_of_zip({"manifest.json": json.dumps(manifest).encode()})

    for dry_run in (True, False):
        resp = client.post(
            "/api/import", params={"dry_run": str(dry_run).lower()},
            files={"file": ("evil.zip", archive, "application/zip")},
        )
        assert resp.status_code == 422, f"dry_run={dry_run}: {resp.text}"
        assert "trainer_scope_presets row 0" in resp.text, resp.text
        assert "between 0 and 36" in resp.text, resp.text
    assert client.get("/api/trainer/presets").json() == []


def test_a_preset_with_an_empty_string_set_is_refused(client, tmp_path, monkeypatch):
    """A preset with no string rows is refused; "every string" is spelled by naming each one."""
    client.post(
        "/api/trainer/presets",
        json={"name": "Valid", "start_fret": 0, "end_fret": 4, "strings": [6]},
    )
    manifest = json.loads(_zip_of(client.get("/api/export")).read("manifest.json"))
    manifest["tables"]["trainer_scope_preset_strings"] = []

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    archive = _bytes_of_zip({"manifest.json": json.dumps(manifest).encode()})

    for dry_run in (True, False):
        resp = client.post(
            "/api/import", params={"dry_run": str(dry_run).lower()},
            files={"file": ("evil.zip", archive, "application/zip")},
        )
        assert resp.status_code == 422, f"dry_run={dry_run}: {resp.text}"
        assert "at least one string" in resp.text, resp.text
    assert client.get("/api/trainer/presets").json() == []


def test_an_archived_duplicate_string_row_is_deduplicated_the_same_as_post(
    client, tmp_path, monkeypatch
):
    """A duplicate (preset_id, string_number) row is deduplicated as POST does, not a
    409 from the UNIQUE index that the dry run didn't predict."""
    client.post(
        "/api/trainer/presets",
        json={"name": "Doubled strings", "start_fret": 0, "end_fret": 4, "strings": [1, 3]},
    )
    manifest = json.loads(_zip_of(client.get("/api/export")).read("manifest.json"))
    string_rows = manifest["tables"]["trainer_scope_preset_strings"]
    assert sorted(r["string_number"] for r in string_rows) == [1, 3]
    preset_id = string_rows[0]["preset_id"]
    assert all(r["preset_id"] == preset_id for r in string_rows)
    # The archive now carries strings [1, 1, 3] for this preset.
    doubled_row = dict(next(r for r in string_rows if r["string_number"] == 1))
    string_rows.append(doubled_row)

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    archive = _bytes_of_zip({"manifest.json": json.dumps(manifest).encode()})

    preview = client.post(
        "/api/import", files={"file": ("export.zip", archive, "application/zip")},
    )
    assert preview.status_code == 200, preview.text
    assert preview.json()["trainer_scope_presets_renamed"] == []

    applied = client.post(
        "/api/import", params={"dry_run": "false"},
        files={"file": ("export.zip", archive, "application/zip")},
    )
    assert applied.status_code == 200, applied.text
    assert applied.json()["trainer_scope_presets_renamed"] == []

    imported = client.get("/api/trainer/presets").json()
    assert len(imported) == 1
    assert imported[0]["strings"] == [1, 3]

    # POST given the same duplicated list stores the same set.
    posted = client.post(
        "/api/trainer/presets",
        json={"name": "Doubled via post", "start_fret": 0, "end_fret": 4, "strings": [1, 1, 3]},
    )
    assert posted.status_code == 200, posted.text
    assert posted.json()["strings"] == [1, 3]


def test_a_preset_string_number_outside_bounds_is_refused(client, tmp_path, monkeypatch):
    """A string number outside 1..24, which only a hand-edited archive can carry, is refused."""
    client.post(
        "/api/trainer/presets",
        json={"name": "Valid", "start_fret": 0, "end_fret": 4, "strings": [6]},
    )
    manifest = json.loads(_zip_of(client.get("/api/export")).read("manifest.json"))
    manifest["tables"]["trainer_scope_preset_strings"][0]["string_number"] = 25

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    archive = _bytes_of_zip({"manifest.json": json.dumps(manifest).encode()})

    for dry_run in (True, False):
        resp = client.post(
            "/api/import", params={"dry_run": str(dry_run).lower()},
            files={"file": ("evil.zip", archive, "application/zip")},
        )
        assert resp.status_code == 422, f"dry_run={dry_run}: {resp.text}"
        assert "between 1 and 24" in resp.text, resp.text
    assert client.get("/api/trainer/presets").json() == []


def test_export_can_leave_the_trash_out(client, add_score):
    live_id = add_score("Keeper.pdf", title="Keeper")
    trashed_id = add_score("Doomed.pdf", title="Doomed")
    client.delete(f"/api/scores/{trashed_id}")

    with_trash = json.loads(_zip_of(client.get("/api/export")).read("manifest.json"))
    assert len(with_trash["tables"]["scores"]) == 2

    without_trash = json.loads(
        _zip_of(client.get("/api/export?include_trash=false")).read("manifest.json")
    )
    scores = without_trash["tables"]["scores"]
    assert [s["title"] for s in scores] == ["Keeper"]
    # What happens to rows hanging off an excluded score is the next test.
    assert live_id  # sanity: fixture actually returned something


def test_export_leaving_out_trash_detaches_its_sessions_rather_than_dropping_them(
    client, add_score
):
    trashed_id = add_score("Doomed.pdf", title="Doomed")
    client.post(f"/api/scores/{trashed_id}/practice", json={"seconds": 400})
    client.delete(f"/api/scores/{trashed_id}")

    manifest = json.loads(
        _zip_of(client.get("/api/export?include_trash=false")).read("manifest.json")
    )
    assert manifest["tables"]["scores"] == []
    sessions = manifest["tables"]["practice_sessions"]
    assert len(sessions) == 1
    assert sessions[0]["seconds"] == 400
    assert sessions[0]["score_id"] is None


def test_export_without_files_still_carries_every_row_but_no_bytes(client, add_score):
    add_score("Prelude.pdf", title="Prelude")
    zf = _zip_of(client.get("/api/export?include_files=false"))
    manifest = json.loads(zf.read("manifest.json"))
    assert manifest["tables"]["scores"][0]["file_included"] is False
    assert not any(name.startswith("files/") for name in zf.namelist())


def test_dry_run_import_writes_nothing(client, add_score, tmp_path, monkeypatch):
    add_score("Prelude.pdf", title="Prelude")
    archive = client.get("/api/export").content

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    preview = client.post(
        "/api/import", files={"file": ("export.zip", archive, "application/zip")}
    )
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["dry_run"] is True
    assert body["scores_imported"] == 1
    assert body["files_written"] == 1

    assert client.get("/api/scores").json() == []
    # The library root always lists itself, even empty, so check it holds no scores.
    folders = client.get("/api/library/folders").json()
    assert all(f["score_count"] == 0 for f in folders)


# Rejection: a malformed or incompatible archive changes nothing at all.


def _bytes_of_zip(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


def _corrupt_one_crc_byte(archive: bytes, member: str) -> bytes:
    """Flip one byte of `member`'s CRC-32 in the central directory, so reading it
    raises BadZipFile (APPNOTE.TXT 4.3.12)."""
    sig = b"PK\x01\x02"
    buf = bytearray(archive)
    idx = 0
    while True:
        idx = buf.find(sig, idx)
        if idx == -1:
            raise AssertionError(f"{member!r} not found in central directory")
        name_len = struct.unpack_from("<H", buf, idx + 28)[0]
        name = bytes(buf[idx + 46 : idx + 46 + name_len])
        if name == member.encode():
            crc_offset = idx + 16
            buf[crc_offset] ^= 0xFF
            return bytes(buf)
        idx += len(sig)


def test_import_rejects_a_zip_with_no_manifest(client):
    archive = _bytes_of_zip({"nothing.txt": b"not an export"})
    resp = client.post(
        "/api/import", params={"dry_run": "false"},
        files={"file": ("bad.zip", archive, "application/zip")},
    )
    assert resp.status_code == 422
    assert "manifest.json" in resp.json()["detail"]


def test_import_rejects_a_non_zip_file(client):
    resp = client.post(
        "/api/import", params={"dry_run": "false"},
        files={"file": ("bad.zip", b"not a zip at all", "application/zip")},
    )
    assert resp.status_code == 422


def test_import_rejects_the_wrong_schema_version_and_changes_nothing(client, add_score):
    add_score("Prelude.pdf", title="Prelude")
    manifest = json.loads(_zip_of(client.get("/api/export")).read("manifest.json"))
    manifest["schema_version"] = manifest["schema_version"] + 1
    archive = _bytes_of_zip({"manifest.json": json.dumps(manifest).encode()})

    resp = client.post(
        "/api/import", params={"dry_run": "false"},
        files={"file": ("wrong-version.zip", archive, "application/zip")},
    )
    assert resp.status_code == 422
    assert "schema version" in resp.json()["detail"]
    # Still the one score the fixture put there.
    assert len(client.get("/api/scores").json()) == 1


def test_import_rejects_a_corrupted_file_and_writes_nothing(client, add_score, tmp_path, monkeypatch):
    """A file whose bytes don't match the archive's recorded hash is a 422 and nothing imports."""
    add_score("Prelude.pdf", title="Prelude")
    zf = _zip_of(client.get("/api/export"))
    manifest_bytes = zf.read("manifest.json")
    names = [n for n in zf.namelist() if n.startswith("files/")]
    assert len(names) == 1

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as out:
        out.writestr("manifest.json", manifest_bytes)
        out.writestr(names[0], b"these are not the bytes that were exported")
    corrupted = buf.getvalue()

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    resp = client.post(
        "/api/import", params={"dry_run": "false"},
        files={"file": ("corrupt.zip", corrupted, "application/zip")},
    )
    assert resp.status_code == 422
    assert "hash" in resp.json()["detail"] or "corrupt" in resp.json()["detail"]
    assert client.get("/api/scores").json() == []


def _corrupt_deflate_stream(archive: bytes, member: str) -> bytes:
    """Flip a byte inside `member`'s compressed data so reading it raises zlib.error;
    many positions only break the CRC, so this walks the stream until one raises."""
    cd_sig = b"PK"
    idx = 0
    while True:
        idx = archive.find(cd_sig, idx)
        assert idx != -1, f"{member!r} not found in central directory"
        name_len = struct.unpack_from("<H", archive, idx + 28)[0]
        if archive[idx + 46 : idx + 46 + name_len] == member.encode():
            method = struct.unpack_from("<H", archive, idx + 10)[0]
            csize = struct.unpack_from("<I", archive, idx + 20)[0]
            local = struct.unpack_from("<I", archive, idx + 42)[0]
            break
        idx += len(cd_sig)
    assert method == zipfile.ZIP_DEFLATED, f"{member!r} is stored, not deflated"
    assert archive[local : local + 4] == b"PK"
    lname, lextra = struct.unpack_from("<HH", archive, local + 26)
    start = local + 30 + lname + lextra
    for k in range(csize):
        buf = bytearray(archive)
        buf[start + k] ^= 0xFF
        try:
            zipfile.ZipFile(io.BytesIO(bytes(buf))).read(member)
        except zlib.error:
            return bytes(buf)
        except zipfile.BadZipFile:
            continue
    raise AssertionError(f"no byte of {member!r}'s deflate stream raises zlib.error")


@pytest.mark.parametrize("which", ["manifest", "score-file"])
def test_import_rejects_a_corrupted_deflate_stream_in_both_modes(
    client, add_score, tmp_path, monkeypatch, which
):
    """zlib.error from a corrupt deflate stream is a 422 too, at each `zf.read()` site."""
    add_score("Prelude.pdf", title="Prelude")
    archive = client.get("/api/export").content
    if which == "manifest":
        member = "manifest.json"
    else:
        names = [n for n in zipfile.ZipFile(io.BytesIO(archive)).namelist() if n.startswith("files/")]
        assert len(names) == 1
        member = names[0]
    corrupted = _corrupt_deflate_stream(archive, member)

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")

    for dry_run in ("true", "false"):
        res = client.post(
            "/api/import", params={"dry_run": dry_run},
            files={"file": ("corrupt.zip", corrupted, "application/zip")},
        )
        assert res.status_code == 422, (dry_run, res.text)
        assert member in res.json()["detail"]
    assert client.get("/api/scores").json() == []


def test_import_rejects_a_corrupted_manifest_crc_in_both_modes(
    client, add_score, tmp_path, monkeypatch
):
    """A bad manifest CRC raises BadZipFile, not KeyError, and must still be a 422."""
    add_score("Prelude.pdf", title="Prelude")
    archive = client.get("/api/export").content
    corrupted = _corrupt_one_crc_byte(archive, "manifest.json")

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")

    dry = client.post(
        "/api/import", params={"dry_run": "true"},
        files={"file": ("corrupt.zip", corrupted, "application/zip")},
    )
    assert dry.status_code == 422, dry.text
    assert "manifest.json" in dry.json()["detail"]

    applied = client.post(
        "/api/import", params={"dry_run": "false"},
        files={"file": ("corrupt.zip", corrupted, "application/zip")},
    )
    assert applied.status_code == 422, applied.text
    assert "manifest.json" in applied.json()["detail"]
    assert client.get("/api/scores").json() == []


@pytest.mark.parametrize("limit", ["MANIFEST_LIMIT", "ARCHIVED_FILE_LIMIT", "ARCHIVE_TOTAL_LIMIT"])
def test_import_refuses_a_member_that_unpacks_past_its_cap(
    client, add_score, tmp_path, monkeypatch, limit
):
    """A zip bomb is refused before it inflates into memory."""
    add_score("Prelude.pdf", title="Prelude")
    archive = client.get("/api/export").content
    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    monkeypatch.setattr(portability, limit, 16)

    res = client.post(
        "/api/import", params={"dry_run": "true"},
        files={"file": ("bomb.zip", archive, "application/zip")},
    )

    assert res.status_code == 422, res.text
    assert "more than Fermata will import" in res.json()["detail"]


def test_import_rejects_a_corrupted_score_file_crc_in_both_modes(
    client, add_score, tmp_path, monkeypatch
):
    """The same for a score file under `files/`, the other `zf.read()` site."""
    add_score("Prelude.pdf", title="Prelude")
    archive = client.get("/api/export").content
    names = [n for n in zipfile.ZipFile(io.BytesIO(archive)).namelist() if n.startswith("files/")]
    assert len(names) == 1
    corrupted = _corrupt_one_crc_byte(archive, names[0])

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")

    dry = client.post(
        "/api/import", params={"dry_run": "true"},
        files={"file": ("corrupt.zip", corrupted, "application/zip")},
    )
    assert dry.status_code == 422, dry.text
    assert names[0] in dry.json()["detail"]

    applied = client.post(
        "/api/import", params={"dry_run": "false"},
        files={"file": ("corrupt.zip", corrupted, "application/zip")},
    )
    assert applied.status_code == 422, applied.text
    assert names[0] in applied.json()["detail"]
    # Refused before write_tx() opens: nothing inserted, not merely rolled back.
    assert client.get("/api/scores").json() == []


def test_import_is_transactional_on_a_collision_in_the_target_library(
    client, add_score, tmp_path, monkeypatch
):
    """A collision only found while writing rolls the whole import back and answers 409."""
    score_id = add_score("Prelude.pdf", title="Prelude")
    client.post(
        "/api/practice/goals",
        json={"scope": "score", "score_id": score_id, "target_days": 2, "intent": "bar 34"},
    )
    archive = client.get("/api/export").content

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")

    def collide(conn):
        raise sqlite3.IntegrityError(
            "UNIQUE constraint failed: practice_goals.owner, practice_goals.period_start"
        )

    monkeypatch.setattr(scanner, "record_deliberate_shrink", collide)
    refused = client.post(
        "/api/import", params={"dry_run": "false"},
        files={"file": ("export.zip", archive, "application/zip")},
    )
    assert refused.status_code == 409, refused.text
    detail = refused.json()["detail"]
    assert "Nothing has been imported" in detail
    assert "UNIQUE" not in detail and "practice_goals" not in detail
    # Rolled back: nothing inserted or written before the collision is left.
    assert client.get("/api/scores").json() == []
    assert client.get("/api/practice/goals").json()["goals"] == []
    assert [p for p in (tmp_path / "target" / "library").rglob("*") if p.is_file()] == []


def test_importing_the_same_archive_twice_is_refused_the_second_time(
    client, add_score, tmp_path, monkeypatch
):
    """A second import would double every score and session, so it is refused, in the preview
    too."""
    score_id = add_score("Prelude.pdf", title="Prelude")
    client.post(f"/api/scores/{score_id}/practice", json={"seconds": 600})
    client.post("/api/practice/sessions", json={"activity": "technique", "seconds": 300})
    archive = client.get("/api/export").content

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    first = client.post(
        "/api/import", params={"dry_run": "false"},
        files={"file": ("export.zip", archive, "application/zip")},
    )
    assert first.status_code == 200, first.text
    assert first.json()["refused_because"] is None
    week = client.get("/api/practice/summary").json()["week_seconds"]
    assert week == 900

    preview = client.post(
        "/api/import", files={"file": ("export.zip", archive, "application/zip")}
    )
    assert preview.status_code == 200, preview.text
    second = client.post(
        "/api/import", params={"dry_run": "false"},
        files={"file": ("export.zip", archive, "application/zip")},
    )
    assert second.status_code == 409, second.text
    detail = second.json()["detail"]
    # The preview gives the same reason, as what would happen.
    previewed = preview.json()["refused_because"]
    assert previewed.split(" Importing it would be refused")[0] == detail.split(
        " Nothing has been imported"
    )[0]
    assert "would be refused" in previewed and "Nothing has been imported" in detail
    assert "2 of its practice sessions and 1 of its scores" in detail
    assert "imported here before" in detail
    assert client.get("/api/practice/summary").json()["week_seconds"] == week
    assert len(client.get("/api/scores").json()) == 1


def test_an_overlapping_archive_of_the_same_library_is_refused(
    client, add_score, tmp_path, monkeypatch
):
    """A later export shares an earlier one's sessions, so importing both would count them twice."""
    client.post("/api/practice/sessions", json={"activity": "technique", "seconds": 300})
    earlier = client.get("/api/export").content
    client.post("/api/practice/sessions", json={"activity": "chords", "seconds": 120})
    later = client.get("/api/export").content

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    first = client.post(
        "/api/import", params={"dry_run": "false"},
        files={"file": ("earlier.zip", earlier, "application/zip")},
    )
    assert first.status_code == 200, first.text
    second = client.post(
        "/api/import", params={"dry_run": "false"},
        files={"file": ("later.zip", later, "application/zip")},
    )
    assert second.status_code == 409, second.text
    assert "1 of its practice sessions" in second.json()["detail"]
    assert client.get("/api/practice/sessions").json()["total"] == 1


def test_a_library_scanned_from_the_same_folder_is_not_taken_for_an_earlier_import(
    client, add_score, tmp_path, monkeypatch
):
    """Same hashes from a scan of the same files aren't an earlier import: each score was added
    here."""
    add_score("Prelude.pdf", title="Prelude")
    archive = client.get("/api/export?include_files=false").content
    manifest = json.loads(_zip_of(client.get("/api/export")).read("manifest.json"))
    file_hash = manifest["tables"]["scores"][0]["hash"]

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    conn = db.connect()
    conn.execute(
        """INSERT INTO scores(title, path, file_type, hash, size, mtime, added_at)
           VALUES ('Prelude', 'Scanned/Prelude.pdf', 'pdf', ?, 1, 0.0, '2001-01-01 00:00:00')""",
        (file_hash,),
    )
    conn.commit()
    preview = client.post(
        "/api/import", files={"file": ("export.zip", archive, "application/zip")}
    )
    assert preview.status_code == 200, preview.text
    assert preview.json()["refused_because"] is None


# #275: older-schema archives import. No release wrote a manifest below 5, so they
# are derived from a real export by `_as_written_by_schema`.


# Columns a manifest at that version couldn't carry: missing_since came with 4,
# deleted_at/deleted_from with 5, and the rest after 5 without a bump.
_ABSENT_BELOW_5 = {
    "scores": ("deleted_at", "deleted_from", "key", "tempo", "difficulty", "metadata_source"),
    "practice_sessions": ("preset_id", "client_key", "client_fingerprint"),
}
_ABSENT_BELOW_4 = {"scores": ("missing_since",)}


def _as_written_by_schema(manifest: dict, version: int) -> dict:
    """A real export reduced to what a Fermata at `version` could write."""
    out = json.loads(json.dumps(manifest))
    out["schema_version"] = version
    absent = dict(_ABSENT_BELOW_5)
    if version < 4:
        for table, columns in _ABSENT_BELOW_4.items():
            absent[table] = absent.get(table, ()) + columns
    if version < 5:
        for table, columns in absent.items():
            for row in out["tables"][table]:
                for column in columns:
                    row.pop(column, None)
        for table in portability.LEGACY_OPTIONAL_TABLES:
            out["tables"].pop(table, None)
    return out


def _archive_of(manifest: dict) -> bytes:
    return _bytes_of_zip({"manifest.json": json.dumps(manifest).encode()})


def _exported_manifest(client) -> dict:
    return json.loads(
        _zip_of(client.get("/api/export?include_files=false")).read("manifest.json")
    )


def test_an_archive_from_the_schema_before_this_one_imports(
    client, add_score, tmp_path, monkeypatch
):
    """A manifest stamped 4 imports, with missing columns taking their schema defaults."""
    score_id = add_score("Prelude.pdf", title="Prelude")
    # Hand-edit so metadata_source reads 'user' (#298); a v4 archive can't carry it.
    assert client.patch(f"/api/scores/{score_id}", json={"title": "Prelude, edited"}).status_code == 200
    client.post("/api/practice/sessions", json={"seconds": 300, "activity": "fretboard"})
    older = _as_written_by_schema(_exported_manifest(client), 4)
    assert "deleted_at" not in older["tables"]["scores"][0]
    assert "metadata_source" not in older["tables"]["scores"][0]
    assert "preset_id" not in older["tables"]["practice_sessions"][0]

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    resp = client.post(
        "/api/import", params={"dry_run": "false"},
        files={"file": ("v4.zip", _archive_of(older), "application/zip")},
    )
    assert resp.status_code == 200, resp.text
    summary = resp.json()
    assert summary["schema_version_read"] == 4
    assert summary["schema_version"] == db.SCHEMA_VERSION
    assert summary["scores_imported"] == 1
    assert summary["scores_trashed_imported"] == 0
    assert summary["practice_sessions_imported"] == 1
    assert summary["trainer_presets_imported"] == 0

    scores = client.get("/api/scores").json()
    assert [s["title"] for s in scores] == ["Prelude, edited"]
    # A v4 archive can't claim provenance, so metadata_source takes the default 'scan' (#298).
    assert [s["metadata_source"] for s in scores] == ["scan"]
    restored = client.get("/api/practice/sessions").json()["sessions"]
    assert [s["seconds"] for s in restored] == [300]
    # NULL already means "practised under no named scope".
    assert [s["preset_id"] for s in restored] == [None]


def test_a_dry_run_of_an_older_archive_reports_the_version_it_read(client, add_score):
    """The dry run reports `schema_version_read` as the applied import does."""
    add_score("Prelude.pdf", title="Prelude")
    older = _as_written_by_schema(_exported_manifest(client), 4)

    resp = client.post(
        "/api/import", params={"dry_run": "true"},
        files={"file": ("v4.zip", _archive_of(older), "application/zip")},
    )
    assert resp.status_code == 200, resp.text
    summary = resp.json()
    assert summary["dry_run"] is True
    assert summary["schema_version_read"] == 4
    assert summary["schema_version"] == db.SCHEMA_VERSION
    # A dry run writes nothing: still only the fixture's score.
    assert len(client.get("/api/scores").json()) == 1


def test_the_oldest_accepted_schema_version_still_imports(
    client, add_score, tmp_path, monkeypatch
):
    """OLDEST_IMPORTABLE_SCHEMA_VERSION is accepted; the next test checks one below it."""
    add_score("Prelude.pdf", title="Prelude")
    oldest = portability.OLDEST_IMPORTABLE_SCHEMA_VERSION
    older = _as_written_by_schema(_exported_manifest(client), oldest)
    assert "missing_since" not in older["tables"]["scores"][0]

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    resp = client.post(
        "/api/import", params={"dry_run": "false"},
        files={"file": ("oldest.zip", _archive_of(older), "application/zip")},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["schema_version_read"] == oldest
    assert len(client.get("/api/scores").json()) == 1


def test_an_archive_from_before_the_practice_repair_is_refused_and_changes_nothing(
    client, add_score
):
    """Below the floor an archive may hold practice naming a gone score, which MIGRATIONS step 3
    repairs and import can't, so it's refused with a message saying so."""
    add_score("Prelude.pdf", title="Prelude")
    too_old = _as_written_by_schema(
        _exported_manifest(client), portability.OLDEST_IMPORTABLE_SCHEMA_VERSION - 1
    )

    resp = client.post(
        "/api/import", params={"dry_run": "false"},
        files={"file": ("too-old.zip", _archive_of(too_old), "application/zip")},
    )
    assert resp.status_code == 422, resp.text
    detail = resp.json()["detail"]
    assert str(portability.OLDEST_IMPORTABLE_SCHEMA_VERSION) in detail
    assert "practice" in detail
    assert len(client.get("/api/scores").json()) == 1


def test_an_archive_from_a_newer_fermata_is_refused_and_says_to_upgrade(client, add_score):
    """A newer archive may carry columns and meanings this code doesn't know."""
    add_score("Prelude.pdf", title="Prelude")
    manifest = _exported_manifest(client)
    manifest["schema_version"] = db.SCHEMA_VERSION + 1

    resp = client.post(
        "/api/import", params={"dry_run": "false"},
        files={"file": ("newer.zip", _archive_of(manifest), "application/zip")},
    )
    assert resp.status_code == 422, resp.text
    detail = resp.json()["detail"]
    assert "newer Fermata" in detail
    assert "upgrade first" in detail
    assert len(client.get("/api/scores").json()) == 1


def test_an_archive_carrying_a_column_this_fermata_doesnt_know_is_refused_by_name(
    client, add_score
):
    """An unknown column is named before writing, not left as an OperationalError mid-write_tx()."""
    add_score("Prelude.pdf", title="Prelude")
    older = _as_written_by_schema(_exported_manifest(client), 4)
    older["tables"]["scores"][0]["binding_colour"] = "green"

    resp = client.post(
        "/api/import", params={"dry_run": "false"},
        files={"file": ("stray-column.zip", _archive_of(older), "application/zip")},
    )
    assert resp.status_code == 422, resp.text
    detail = resp.json()["detail"]
    assert "binding_colour" in detail
    assert "scores" in detail
    assert "may be from a newer version" in detail
    assert len(client.get("/api/scores").json()) == 1


def test_an_archive_carrying_a_table_this_fermata_doesnt_know_is_refused_by_name(
    client, add_score
):
    """An unknown key under `tables` is refused and named."""
    add_score("Prelude.pdf", title="Prelude")
    older = _as_written_by_schema(_exported_manifest(client), 4)
    older["tables"]["practice_diaries"] = []

    resp = client.post(
        "/api/import", params={"dry_run": "false"},
        files={"file": ("stray-table.zip", _archive_of(older), "application/zip")},
    )
    assert resp.status_code == 422, resp.text
    assert "practice_diaries" in resp.json()["detail"]
    assert "may be from a newer version" in resp.json()["detail"]
    assert len(client.get("/api/scores").json()) == 1


# #286: every table with a normaliser runs it on import, as its POST route does:
# a refused row is a 422 with nothing applied, a cleaned row is counted in `cleaned`.


def _target_library_is_untouched(client):
    """Every table this feature writes is still empty, read through the API."""
    assert client.get("/api/scores").json() == []
    assert client.get("/api/instruments").json() == []
    assert client.get("/api/practice/sessions").json()["sessions"] == []
    assert client.get("/api/practice/goals").json()["goals"] == []
    assert client.get("/api/trainer/attempts").json()["attempts"] == []
    assert client.get("/api/trainer/chord-attempts").json()["attempts"] == []
    assert client.get("/api/trainer/presets").json() == []
    assert client.get("/api/tags").json() == []
    assert client.get("/api/setlists").json() == []


def _refused_in_both_modes(client, manifest, *fragments):
    """Dry run and applied import both refuse, with identical answers carrying each fragment."""
    archive = _bytes_of_zip({"manifest.json": json.dumps(manifest).encode()})
    answers = []
    for dry_run in (True, False):
        resp = client.post(
            "/api/import", params={"dry_run": str(dry_run).lower()},
            files={"file": ("hand-edited.zip", archive, "application/zip")},
        )
        assert resp.status_code == 422, f"dry_run={dry_run}: {resp.text}"
        for fragment in fragments:
            assert fragment in resp.text, f"dry_run={dry_run}: {resp.text}"
        answers.append((resp.status_code, resp.json()))
    assert answers[0] == answers[1]
    _target_library_is_untouched(client)


def _imported_in_both_modes(client, manifest, expected_cleaned):
    """Both modes import and report the same `cleaned` map; returns the applied body."""
    archive = _bytes_of_zip({"manifest.json": json.dumps(manifest).encode()})
    preview = client.post(
        "/api/import", files={"file": ("hand-edited.zip", archive, "application/zip")},
    )
    assert preview.status_code == 200, preview.text
    assert preview.json()["cleaned"] == expected_cleaned
    _target_library_is_untouched(client)

    applied = client.post(
        "/api/import", params={"dry_run": "false"},
        files={"file": ("hand-edited.zip", archive, "application/zip")},
    )
    assert applied.status_code == 200, applied.text
    assert applied.json()["cleaned"] == expected_cleaned
    return applied.json()


def _an_instrument(client):
    resp = client.post(
        "/api/instruments",
        json={
            "name": "Parlour guitar",
            "string_count": 6,
            "string_pitches": ["E2", "A2", "D3", "G3", "B3", "E4"],
            "fretted": True,
            "fret_count": 19,
            "capo": 2,
            "reference_pitch": 442.0,
        },
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _a_chord_attempt(client, **overrides):
    body = {
        "drill": "chord_flashcards",
        "direction": "shape_to_name",
        "target_root": "C",
        "target_quality": "major",
        "target_shape": [
            {"string": 5, "fret": 3},
            {"string": 4, "fret": 2},
            {"string": 3, "fret": 0},
            {"string": 2, "fret": 1},
            {"string": 1, "fret": 0},
        ],
        "given_root": "C",
        "given_quality": "major",
    }
    body.update(overrides)
    resp = client.post("/api/trainer/chord-attempts", json=body)
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_an_archived_instrument_with_too_few_string_pitches_is_refused(
    client, tmp_path, monkeypatch
):
    """A tuning with no pitches for a six-string instrument is refused; its neck couldn't be
    drawn."""
    _an_instrument(client)
    manifest = json.loads(_zip_of(client.get("/api/export")).read("manifest.json"))
    # The column holds JSON text, which is what the manifest carries.
    manifest["tables"]["instruments"][0]["string_pitches"] = "[]"

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    _refused_in_both_modes(
        client, manifest, "instruments row 0", "0 string pitch(es) were given"
    )


def test_an_archived_instrument_with_a_wrong_type_field_names_it_in_the_reason(
    client, tmp_path, monkeypatch
):
    """A wrong-typed field gets a plain reason, not Python's comparison error."""
    _an_instrument(client)
    manifest = json.loads(_zip_of(client.get("/api/export")).read("manifest.json"))
    manifest["tables"]["instruments"][0]["string_count"] = "6"

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    _refused_in_both_modes(
        client, manifest, "instruments row 0", "string_count must be a whole number"
    )


def test_an_archived_instrument_is_imported_with_its_name_and_pitches_cleaned(
    client, tmp_path, monkeypatch
):
    """Padded names and lowercase pitches are tidied as POST would, and the row counted as
    cleaned."""
    _an_instrument(client)
    manifest = json.loads(_zip_of(client.get("/api/export")).read("manifest.json"))
    row = manifest["tables"]["instruments"][0]
    row["name"] = "  Parlour   guitar  "
    row["string_pitches"] = json.dumps(["e2", "a2", "d3", "g3", "b3", "e4"])

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    _imported_in_both_modes(client, manifest, {"instruments": 1})

    imported = client.get("/api/instruments").json()
    assert len(imported) == 1
    assert imported[0]["name"] == "Parlour guitar"
    assert imported[0]["string_pitches"] == ["E2", "A2", "D3", "G3", "B3", "E4"]


def test_a_stored_capo_on_the_last_fret_still_exports_and_imports(client, tmp_path, monkeypatch):
    """A capo on the last fret, refused now but held by older libraries, imports as stored."""
    created = _an_instrument(client)
    conn = db.connect()
    conn.execute("UPDATE instruments SET capo = fret_count WHERE id = ?", (created["id"],))
    conn.commit()
    # Editing it still has to move the capo off the last fret.
    body = {k: created[k] for k in ("name", "string_count", "string_pitches", "fretted", "fret_count", "reference_pitch")}
    assert client.put(f"/api/instruments/{created['id']}", json={**body, "capo": 19}).status_code == 422
    manifest = json.loads(_zip_of(client.get("/api/export")).read("manifest.json"))
    assert manifest["tables"]["instruments"][0]["capo"] == 19

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    _imported_in_both_modes(client, manifest, {})
    imported = client.get("/api/instruments").json()
    assert [(i["fret_count"], i["capo"]) for i in imported] == [(19, 19)]


def test_an_archived_setlist_name_the_routes_would_refuse_is_refused(
    client, tmp_path, monkeypatch
):
    """A blank or over-long setlist name is refused, as names.clean_name does for the routes."""
    created = client.post("/api/setlists", json={"name": "Recital order"})
    assert created.status_code == 200, created.text
    manifest = json.loads(_zip_of(client.get("/api/export")).read("manifest.json"))
    manifest["tables"]["setlists"][0]["name"] = "   "

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    _refused_in_both_modes(client, manifest, "setlists row 0", "a setlist needs a name")
    manifest["tables"]["setlists"][0]["name"] = "n" * 201
    _refused_in_both_modes(client, manifest, "setlists row 0", "at most 200 characters")


def test_an_archived_setlist_name_is_imported_with_its_whitespace_collapsed(
    client, tmp_path, monkeypatch
):
    """Doubled and padding spaces are collapsed as the route would, and the row counted."""
    created = client.post("/api/setlists", json={"name": "Recital order"})
    assert created.status_code == 200, created.text
    manifest = json.loads(_zip_of(client.get("/api/export")).read("manifest.json"))
    manifest["tables"]["setlists"][0]["name"] = "  Recital   order  "

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    _imported_in_both_modes(client, manifest, {"setlists": 1})

    setlists = client.get("/api/setlists").json()
    assert [s["name"] for s in setlists] == ["Recital order"]


def test_an_archived_session_with_a_negative_duration_is_refused(
    client, tmp_path, monkeypatch
):
    """Negative seconds, which POST refuses, are refused on import too."""
    client.post("/api/practice/sessions", json={"seconds": 600, "activity": "technique"})
    manifest = json.loads(_zip_of(client.get("/api/export")).read("manifest.json"))
    manifest["tables"]["practice_sessions"][0]["seconds"] = -30

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    _refused_in_both_modes(
        client, manifest, "practice_sessions row 0", "seconds must be between 1 and 86400"
    )


def test_a_sessions_idempotency_key_travels_through_export_and_import(
    client, tmp_path, monkeypatch
):
    """A restored session keeps its key, so a retry of the original request still finds it."""
    key = "5e0b7c4d-1f2a-4e3b-8c9d-0a1b2c3d4e5f"
    logged = client.post(
        "/api/practice/sessions",
        json={"seconds": 600, "activity": "technique", "client_key": key},
    )
    assert logged.status_code == 200, logged.text
    client.post("/api/practice/sessions", json={"seconds": 300, "activity": "chords"})
    manifest = json.loads(_zip_of(client.get("/api/export")).read("manifest.json"))
    assert sorted(
        r["client_key"] or "" for r in manifest["tables"]["practice_sessions"]
    ) == ["", key]

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    _imported_in_both_modes(client, manifest, {})
    restored = client.get("/api/practice/sessions").json()["sessions"]
    assert sorted(s["client_key"] or "" for s in restored) == ["", key]

    # The fingerprint came too: the same request replays, a different one is refused.
    assert {s["client_fingerprint"] for s in restored if s["client_key"]} == {
        logged.json()["client_fingerprint"]
    }
    retry = client.post(
        "/api/practice/sessions",
        json={"seconds": 600, "activity": "technique", "client_key": key},
    )
    assert retry.status_code == 200, retry.text
    assert retry.headers["Idempotent-Replayed"] == "true"
    other = client.post(
        "/api/practice/sessions",
        json={"seconds": 900, "activity": "technique", "client_key": key},
    )
    assert other.status_code == 422, other.text
    assert client.get("/api/practice/sessions").json()["total"] == 2


def test_an_archive_whose_sessions_share_a_key_is_refused(client, tmp_path, monkeypatch):
    """Refused in validation, before the unique index could stop the apply part way."""
    for seconds in (600, 300):
        client.post(
            "/api/practice/sessions",
            json={"seconds": seconds, "activity": "technique", "client_key": f"k-{seconds}"},
        )
    manifest = json.loads(_zip_of(client.get("/api/export")).read("manifest.json"))
    manifest["tables"]["practice_sessions"][1]["client_key"] = "k-600"

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    _refused_in_both_modes(
        client, manifest, "practice_sessions row 1", "also on an earlier session"
    )


def test_an_archived_session_with_a_malformed_key_is_refused(client, tmp_path, monkeypatch):
    client.post(
        "/api/practice/sessions",
        json={"seconds": 600, "activity": "technique", "client_key": "fine"},
    )
    manifest = json.loads(_zip_of(client.get("/api/export")).read("manifest.json"))
    manifest["tables"]["practice_sessions"][0]["client_key"] = "not fine"

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    _refused_in_both_modes(client, manifest, "practice_sessions row 0", "client_key may hold")


@pytest.mark.parametrize(
    "edit, reason",
    [
        ({"client_fingerprint": "not-a-digest"}, "SHA-256 hex digest"),
        ({"client_fingerprint": "A" * 64}, "SHA-256 hex digest"),
        ({"client_key": None}, "only kept beside a client_key"),
        ({"client_key": "trailing\n"}, "client_key may hold"),
    ],
)
def test_an_archived_session_with_a_broken_key_or_fingerprint_is_refused(
    client, tmp_path, monkeypatch, edit, reason
):
    client.post(
        "/api/practice/sessions",
        json={"seconds": 600, "activity": "technique", "client_key": "fine"},
    )
    manifest = json.loads(_zip_of(client.get("/api/export")).read("manifest.json"))
    manifest["tables"]["practice_sessions"][0].update(edit)

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    _refused_in_both_modes(client, manifest, "practice_sessions row 0", reason)


def test_an_archive_holding_a_key_this_library_has_is_a_repeat_import(
    client, tmp_path, monkeypatch
):
    """Matched by key even after the session here was edited, which the
    timestamp-and-length match alone would miss."""
    key = "shared-key"
    client.post(
        "/api/practice/sessions",
        json={"seconds": 600, "activity": "technique", "client_key": key},
    )
    archive = client.get("/api/export").content

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    first = client.post(
        "/api/import", params={"dry_run": "false"},
        files={"file": ("export.zip", archive, "application/zip")},
    )
    assert first.status_code == 200, first.text
    here = client.get("/api/practice/sessions").json()["sessions"][0]
    assert client.patch(
        f"/api/practice/sessions/{here['id']}", json={"seconds": 120}
    ).status_code == 200

    second = client.post(
        "/api/import", params={"dry_run": "false"},
        files={"file": ("export.zip", archive, "application/zip")},
    )
    assert second.status_code == 409, second.text
    assert "1 of its practice sessions" in second.json()["detail"]
    assert client.get("/api/practice/sessions").json()["total"] == 1


def test_an_archived_session_note_is_imported_trimmed_and_counted(
    client, tmp_path, monkeypatch
):
    """A padded note is trimmed (a note of only whitespace becomes NULL): cleaned, not refused."""
    client.post(
        "/api/practice/sessions",
        json={"seconds": 600, "activity": "technique", "note": "bar 12 still rushes"},
    )
    manifest = json.loads(_zip_of(client.get("/api/export")).read("manifest.json"))
    manifest["tables"]["practice_sessions"][0]["note"] = "   bar 12 still rushes   "

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    _imported_in_both_modes(client, manifest, {"practice_sessions": 1})

    sessions = client.get("/api/practice/sessions").json()["sessions"]
    assert len(sessions) == 1
    assert sessions[0]["note"] == "bar 12 still rushes"
    assert sessions[0]["seconds"] == 600


def test_an_archived_session_dated_into_the_future_is_still_refused(
    client, tmp_path, monkeypatch
):
    """Import lifts only the backdating floor (`max_backdate_days=None`), not the
    future bound; `check_day_window=False` would lift both."""
    client.post("/api/practice/sessions", json={"seconds": 600, "activity": "technique"})
    manifest = json.loads(_zip_of(client.get("/api/export")).read("manifest.json"))
    manifest["tables"]["practice_sessions"][0]["local_date"] = "2099-01-01"

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    _refused_in_both_modes(
        client, manifest, "practice_sessions row 0", "local_date is in the future"
    )


def test_an_archived_session_older_than_the_backdating_window_still_imports(
    client, tmp_path, monkeypatch
):
    """The backdating window bounds what may be claimed now, so an archive skips it;
    otherwise old backups couldn't be restored. Not counted as cleaned."""
    client.post("/api/practice/sessions", json={"seconds": 600, "activity": "technique"})
    manifest = json.loads(_zip_of(client.get("/api/export")).read("manifest.json"))
    manifest["tables"]["practice_sessions"][0]["local_date"] = "2019-04-01"

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    _imported_in_both_modes(client, manifest, {})

    sessions = client.get("/api/practice/sessions").json()["sessions"]
    assert [s["local_date"] for s in sessions] == ["2019-04-01"]


def test_an_archived_goal_with_no_target_at_all_is_refused(client, tmp_path, monkeypatch):
    """A goal needs days or minutes, or it can be neither met nor missed."""
    resp = client.post("/api/practice/goals", json={"target_days": 3})
    assert resp.status_code == 200, resp.text
    manifest = json.loads(_zip_of(client.get("/api/export")).read("manifest.json"))
    manifest["tables"]["practice_goals"][0]["target_days"] = None
    manifest["tables"]["practice_goals"][0]["target_minutes"] = None

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    _refused_in_both_modes(client, manifest, "practice_goals row 0", "a goal needs a target")


def test_an_archived_goals_period_end_is_recomputed_from_its_own_start(
    client, tmp_path, monkeypatch
):
    """`period_end` may end a period early, never late; a later end is corrected and counted."""
    resp = client.post("/api/practice/goals", json={"target_days": 3})
    assert resp.status_code == 200, resp.text
    manifest = json.loads(_zip_of(client.get("/api/export")).read("manifest.json"))
    goal_row = manifest["tables"]["practice_goals"][0]
    real_end = goal_row["period_end"]
    goal_row["period_end"] = "2099-12-31"

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    _imported_in_both_modes(client, manifest, {"practice_goals": 1})

    goals = client.get("/api/practice/goals").json()["goals"]
    assert len(goals) == 1
    assert goals[0]["period_end"] == real_end


def test_an_archived_goal_for_a_clipped_week_keeps_its_early_end(
    client, tmp_path, monkeypatch
):
    """A week after a week-start change can be short; restored as full it would overlap the next
    goal."""
    monday = date.today() - timedelta(days=date.today().weekday() + 14)
    resp = client.post(
        "/api/practice/goals",
        json={
            "period_start": monday.isoformat(),
            "period_end": (monday + timedelta(days=5)).isoformat(),
            "target_days": 3,
        },
    )
    assert resp.status_code == 200, resp.text
    manifest = json.loads(_zip_of(client.get("/api/export")).read("manifest.json"))

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    _imported_in_both_modes(client, manifest, {})

    goals = client.get("/api/practice/goals").json()["goals"]
    assert [(g["period_start"], g["period_end"]) for g in goals] == [
        (monday.isoformat(), (monday + timedelta(days=5)).isoformat())
    ]


def test_an_archived_goal_sharing_days_with_one_here_is_refused(client, tmp_path, monkeypatch):
    """A Monday-start goal beside a Sunday-start one shares six days, so it's refused as POST
    would."""
    monday = date.today() - timedelta(days=date.today().weekday() + 14)
    resp = client.post(
        "/api/practice/goals", json={"period_start": monday.isoformat(), "target_days": 3}
    )
    assert resp.status_code == 200, resp.text
    archive = client.get("/api/export").content

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    sunday = (monday - timedelta(days=1)).isoformat()
    resp = client.post("/api/practice/goals", json={"period_start": sunday, "target_days": 2})
    assert resp.status_code == 200, resp.text

    # The preview says what the import would refuse.
    preview = client.post(
        "/api/import", files={"file": ("export.zip", archive, "application/zip")}
    )
    assert preview.status_code == 200, preview.text
    refused = client.post(
        "/api/import", params={"dry_run": "false"},
        files={"file": ("export.zip", archive, "application/zip")},
    )
    assert refused.status_code == 409, refused.text
    detail = refused.json()["detail"]
    # The same reason, as what would happen.
    previewed = preview.json()["refused_because"]
    assert previewed.split(" Importing it would be refused")[0] == detail.split(
        " Nothing has been imported"
    )[0]
    assert "would be refused" in previewed and "Nothing has been imported" in detail
    assert monday.isoformat() in detail and sunday in detail
    assert "no two goals may share a day" in detail
    goals = client.get("/api/practice/goals").json()["goals"]
    assert [g["period_start"] for g in goals] == [sunday]


def test_an_archive_whose_own_goals_share_a_day_is_refused(client, tmp_path, monkeypatch):
    monday = date.today() - timedelta(days=date.today().weekday() + 14)
    resp = client.post(
        "/api/practice/goals", json={"period_start": monday.isoformat(), "target_days": 3}
    )
    assert resp.status_code == 200, resp.text
    manifest = json.loads(_zip_of(client.get("/api/export")).read("manifest.json"))
    second = dict(manifest["tables"]["practice_goals"][0])
    second["id"] += 1
    second["period_start"] = (monday + timedelta(days=3)).isoformat()
    manifest["tables"]["practice_goals"].append(second)

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    _refused_in_both_modes(
        client, manifest, "practice_goals row 1", "shares days with another goal"
    )


def test_an_archived_attempt_at_a_fret_outside_the_bounds_is_refused(
    client, tmp_path, monkeypatch
):
    """A fret no accepted instrument has, which POST refuses, is refused on import."""
    client.post(
        "/api/trainer/attempts",
        json={
            "drill": "fret_to_note", "direction": "position_to_note",
            "target_string": 6, "target_fret": 3, "target_note": "G", "given_note": "G",
        },
    )
    manifest = json.loads(_zip_of(client.get("/api/export")).read("manifest.json"))
    manifest["tables"]["trainer_attempts"][0]["target_fret"] = 99

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    _refused_in_both_modes(
        client, manifest, "trainer_attempts row 0", "target_fret must be between 0 and 36"
    )


def test_an_archived_attempts_verdict_is_recomputed_from_the_notes_it_records(
    client, tmp_path, monkeypatch
):
    """`correct` is never taken from a caller, so a hand-edited verdict is recomputed and
    counted."""
    client.post(
        "/api/trainer/attempts",
        json={
            "drill": "fret_to_note", "direction": "position_to_note",
            "target_string": 1, "target_fret": 0, "target_note": "E", "given_note": "F",
        },
    )
    manifest = json.loads(_zip_of(client.get("/api/export")).read("manifest.json"))
    assert manifest["tables"]["trainer_attempts"][0]["correct"] == 0
    manifest["tables"]["trainer_attempts"][0]["correct"] = 1

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    _imported_in_both_modes(client, manifest, {"trainer_attempts": 1})

    attempts = client.get("/api/trainer/attempts").json()["attempts"]
    assert len(attempts) == 1
    assert attempts[0]["target_note"] == "E" and attempts[0]["given_note"] == "F"
    assert attempts[0]["correct"] is False


def test_an_archived_chord_attempt_with_a_shape_outside_the_bounds_is_refused(
    client, tmp_path, monkeypatch
):
    """Every position in a fingering is held to the single-position bounds."""
    _a_chord_attempt(client)
    manifest = json.loads(_zip_of(client.get("/api/export")).read("manifest.json"))
    row = manifest["tables"]["trainer_chord_attempts"][0]
    shape = json.loads(row["target_shape"])
    shape[0]["fret"] = 99
    row["target_shape"] = json.dumps(shape)

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    _refused_in_both_modes(
        client, manifest,
        "trainer_chord_attempts row 0", "target_shape fret must be between 0 and 36",
    )


def test_an_archived_chord_attempts_verdict_is_recomputed_from_its_tone_sets(
    client, tmp_path, monkeypatch
):
    """`correct` compares tone sets and is recomputed, not carried from the archive."""
    attempt = _a_chord_attempt(client, given_root="A", given_quality="minor")
    assert attempt["correct"] is False
    manifest = json.loads(_zip_of(client.get("/api/export")).read("manifest.json"))
    manifest["tables"]["trainer_chord_attempts"][0]["correct"] = 1

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    _imported_in_both_modes(client, manifest, {"trainer_chord_attempts": 1})

    attempts = client.get("/api/trainer/chord-attempts").json()["attempts"]
    assert len(attempts) == 1
    assert attempts[0]["correct"] is False
    assert attempts[0]["given_root"] == "A" and attempts[0]["given_quality"] == "minor"


def test_a_real_export_of_every_validated_table_round_trips_with_nothing_cleaned(
    client, add_score, tmp_path, monkeypatch
):
    """A real export of every validated table imports with `cleaned` empty in both modes and
    every value unchanged: normalising Fermata's own archive is a no-op."""
    score_id = add_score("Classical/Prelude.pdf", title="Prelude")
    _an_instrument(client)
    client.post("/api/setlists", json={"name": "Recital order"})
    client.post(
        "/api/trainer/presets",
        json={"name": "Fifth position", "start_fret": 5, "end_fret": 9, "strings": [1, 2, 3]},
    )
    session = client.post(
        f"/api/scores/{score_id}/practice",
        json={"seconds": 900, "tempo_bpm": 88, "mode": "section", "rating": 4,
              "note": "bar 12 still rushes"},
    ).json()["session"]
    client.post(
        "/api/practice/goals",
        json={"scope": "score", "score_id": score_id, "target_days": 3,
              "intent": "clean at full tempo"},
    )
    client.post(
        "/api/trainer/attempts",
        json={
            "session_id": session["id"], "drill": "fret_to_note",
            "direction": "position_to_note", "target_string": 6, "target_fret": 3,
            "target_note": "G", "given_note": "G",
        },
    )
    _a_chord_attempt(client, session_id=session["id"])

    expected_instruments = client.get("/api/instruments").json()
    expected_sessions = client.get("/api/practice/sessions").json()["sessions"]
    expected_goals = client.get("/api/practice/goals").json()["goals"]
    expected_attempts = client.get("/api/trainer/attempts").json()["attempts"]
    expected_chords = client.get("/api/trainer/chord-attempts").json()["attempts"]
    expected_setlists = [s["name"] for s in client.get("/api/setlists").json()]
    archive = client.get("/api/export").content

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    preview = client.post(
        "/api/import", files={"file": ("export.zip", archive, "application/zip")},
    )
    assert preview.status_code == 200, preview.text
    assert preview.json()["cleaned"] == {}

    applied = client.post(
        "/api/import", params={"dry_run": "false"},
        files={"file": ("export.zip", archive, "application/zip")},
    )
    assert applied.status_code == 200, applied.text
    assert applied.json()["cleaned"] == {}

    def _without_ids(rows, *drop):
        return [
            {k: v for k, v in row.items() if k not in ("id", "session_id", "score_id", *drop)}
            for row in rows
        ]

    assert _without_ids(client.get("/api/instruments").json()) == _without_ids(
        expected_instruments
    )
    assert _without_ids(
        client.get("/api/practice/sessions").json()["sessions"]
    ) == _without_ids(expected_sessions)
    assert _without_ids(client.get("/api/practice/goals").json()["goals"]) == _without_ids(
        expected_goals
    )
    assert _without_ids(
        client.get("/api/trainer/attempts").json()["attempts"], "created_at"
    ) == _without_ids(expected_attempts, "created_at")
    assert _without_ids(
        client.get("/api/trainer/chord-attempts").json()["attempts"], "created_at"
    ) == _without_ids(expected_chords, "created_at")
    assert [s["name"] for s in client.get("/api/setlists").json()] == expected_setlists


def test_one_definition_per_rule_and_both_the_route_and_import_run_it(
    client, tmp_path, monkeypatch
):
    """Each rule has one definition (checked by source), and both its POST route and
    import call it (checked by spies)."""
    package = Path(api.__file__).resolve().parent
    sources = {p: p.read_text(encoding="utf-8") for p in package.rglob("*.py")}
    rules = (
        (instruments, "normalise"),
        (practice, "normalise_session"),
        (practice, "normalise_goal"),
        (trainer_module, "normalise_attempt"),
        (trainer_module, "normalise_chord_attempt"),
        (trainer_module, "normalise_preset"),
        # A setlist's only rule is the shared name rule.
        (names, "clean_name"),
    )
    for module, name in rules:
        definitions = sum(
            len(re.findall(rf"^def {name}\(", text, re.MULTILINE))
            for text in sources.values()
        )
        assert definitions == 1, f"{name} is defined {definitions} times, not once"
        # Defined in the module the route imports it from, not re-exported.
        assert re.search(
            rf"^def {name}\(", sources[Path(module.__file__).resolve()], re.MULTILINE
        ), f"{name} is not defined in {Path(module.__file__).name}"

    _an_instrument(client)
    client.post("/api/setlists", json={"name": "Recital order"})
    client.post(
        "/api/trainer/presets",
        json={"name": "Fifth position", "start_fret": 5, "end_fret": 9, "strings": [1, 2, 3]},
    )
    client.post("/api/practice/sessions", json={"seconds": 600, "activity": "technique"})
    client.post("/api/practice/goals", json={"target_days": 3})
    client.post(
        "/api/trainer/attempts",
        json={
            "drill": "fret_to_note", "direction": "position_to_note",
            "target_string": 6, "target_fret": 3, "target_note": "G", "given_note": "G",
        },
    )
    _a_chord_attempt(client)
    archive = client.get("/api/export").content

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")

    callers: dict[str, set[str]] = {name: set() for _, name in rules}
    phase = {"who": "route"}

    def _spy(module, name):
        real = getattr(module, name)

        def wrapper(*args, **kwargs):
            callers[name].add(phase["who"])
            return real(*args, **kwargs)

        monkeypatch.setattr(module, name, wrapper)

    for module, name in rules:
        _spy(module, name)

    _an_instrument(client)
    client.post("/api/setlists", json={"name": "Encores"})
    client.post(
        "/api/trainer/presets",
        json={"name": "Ninth position", "start_fret": 9, "end_fret": 12, "strings": [1]},
    )
    client.post("/api/practice/sessions", json={"seconds": 600, "activity": "technique"})
    # A different week from the archive's goal, which would otherwise share a day.
    earlier = date.today() - timedelta(days=date.today().weekday() + 14)
    client.post(
        "/api/practice/goals", json={"period_start": earlier.isoformat(), "target_days": 3}
    )
    client.post(
        "/api/trainer/attempts",
        json={
            "drill": "fret_to_note", "direction": "position_to_note",
            "target_string": 6, "target_fret": 3, "target_note": "G", "given_note": "G",
        },
    )
    _a_chord_attempt(client)

    # The same rules, reached through import.
    phase["who"] = "import"
    resp = client.post(
        "/api/import", files={"file": ("export.zip", archive, "application/zip")},
    )
    assert resp.status_code == 200, resp.text

    for _, name in rules:
        assert callers[name] == {"route", "import"}, f"{name}: only {sorted(callers[name])}"


@pytest.mark.parametrize(
    "path",
    [
        "a" * 300 + "/Prelude.pdf",
        "Inbox/" + "a" * 300 + ".pdf",
        "/".join(["b" * 250] * 17) + "/x.pdf",
    ],
)
def test_import_refuses_a_score_path_too_long_for_the_filesystem(
    client, add_score, tmp_path, monkeypatch, path
):
    add_score("Prelude.pdf", title="Prelude")
    manifest = _exported_manifest(client)
    manifest["tables"]["scores"][0]["path"] = path
    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")

    res = client.post(
        "/api/import",
        params={"dry_run": "false"},
        files={"file": ("long.zip", _archive_of(manifest), "application/zip")},
    )

    assert res.status_code == 422, res.text
    assert "longer than any" in res.json()["detail"] or "too deep" in res.json()["detail"]
    assert client.get("/api/scores").json() == []


def test_import_refuses_a_score_hash_that_is_not_a_content_hash(
    client, add_score, tmp_path, monkeypatch
):
    """Unchecked against a file, the hash could name any .png on disk as the thumbnail."""
    add_score("Prelude.pdf", title="Prelude")
    manifest = _exported_manifest(client)
    manifest["tables"]["scores"][0]["hash"] = str(tmp_path / "outside")
    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")

    res = client.post(
        "/api/import",
        params={"dry_run": "false"},
        files={"file": ("hash.zip", _archive_of(manifest), "application/zip")},
    )

    assert res.status_code == 422, res.text
    assert client.get("/api/scores").json() == []


def _with_score_path(archive: bytes, path: str) -> bytes:
    """`archive` with its one score row moved to `path`, files kept."""
    zf = zipfile.ZipFile(io.BytesIO(archive))
    entries = {name: zf.read(name) for name in zf.namelist()}
    manifest = json.loads(entries["manifest.json"])
    [row] = manifest["tables"]["scores"]
    row["path"] = path
    entries["manifest.json"] = json.dumps(manifest).encode()
    return _bytes_of_zip(entries)


def test_import_restores_a_name_the_source_library_already_held(
    client, add_score, tmp_path, monkeypatch
):
    """Over the new-name limit (lowered here; ext4 caps a name at 255 bytes) but already in the
    source library."""
    monkeypatch.setattr(library_ops, "MAX_SEGMENT_BYTES", 60)
    folder = "\u6f22" * 30
    add_score("Prelude.pdf", title="Prelude")
    archive = _with_score_path(client.get("/api/export").content, f"{folder}/Prelude.pdf")
    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")

    res = client.post(
        "/api/import",
        params={"dry_run": "false"},
        files={"file": ("long.zip", archive, "application/zip")},
    )

    assert res.status_code == 200, res.text
    assert (tmp_path / "target" / "library" / folder / "Prelude.pdf").read_bytes() == FIXTURE


@pytest.mark.parametrize(
    "path",
    [
        "\u6f22" * 100 + ".pdf",
        "Inbox/" + "\u6f22" * 100 + ".pdf",
        "Inbox/Deeper/" + "\u6f22" * 100 + ".pdf",
        # The folder made before the one that fails is removed too.
        "Inbox/" + "\u6f22" * 100 + "/Prelude.pdf",
    ],
)
def test_import_of_a_name_this_filesystem_cannot_hold_is_a_422_that_leaves_nothing(
    client, add_score, tmp_path, monkeypatch, path
):
    add_score("Prelude.pdf", title="Prelude")
    archive = _with_score_path(client.get("/api/export").content, path)
    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")

    res = client.post(
        "/api/import",
        params={"dry_run": "false"},
        files={"file": ("long.zip", archive, "application/zip")},
    )

    assert res.status_code == 422, res.text
    assert "would not accept" in res.json()["detail"]
    assert client.get("/api/scores").json() == []
    # No file, and no folder made on the way to one.
    assert list((tmp_path / "target" / "library").rglob("*")) == []


def _import_with_score_path(client, tmp_path, monkeypatch, *, path, deleted, before=None):
    """Import a manifest whose one score has `path`, into a fresh library `before` may prepare."""
    score_id = client.get("/api/scores").json()[0]["id"]
    if deleted:
        assert client.delete(f"/api/scores/{score_id}").status_code == 200
    manifest = _exported_manifest(client)
    [row] = manifest["tables"]["scores"]
    assert (row["deleted_at"] is not None) == deleted
    row["path"] = path
    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    if before is not None:
        before(tmp_path / "target" / "library")
    return client.post(
        "/api/import",
        params={"dry_run": "false"},
        files={"file": ("trash.zip", _archive_of(manifest), "application/zip")},
    )


@pytest.mark.parametrize(
    "path, deleted",
    [
        # Another spelling of the trash folder, live or trashed.
        (".Fermata-Trash/Prelude.pdf", False),
        (".FERMATA-TRASH/1/Prelude.pdf", True),
        # A score that is not in the trash, filed inside it.
        (".fermata-trash/1/Prelude.pdf", False),
    ],
)
def test_import_refuses_a_score_path_in_the_trash_unless_it_was_trashed(
    client, add_score, tmp_path, monkeypatch, path, deleted
):
    add_score("Prelude.pdf", title="Prelude")

    res = _import_with_score_path(client, tmp_path, monkeypatch, path=path, deleted=deleted)

    assert res.status_code == 422, res.text
    assert "trash folder" in res.json()["detail"]
    assert client.get("/api/scores").json() == []
    assert client.get("/api/trash").json() == []


def test_import_refuses_a_live_score_whose_folder_links_to_the_trash(
    client, add_score, tmp_path, monkeypatch
):
    add_score("Prelude.pdf", title="Prelude")

    def link_bin_to_the_trash(library):
        (library / scanner.TRASH_DIR_NAME).mkdir()
        (library / "Bin").symlink_to(library / scanner.TRASH_DIR_NAME, target_is_directory=True)

    res = _import_with_score_path(
        client, tmp_path, monkeypatch, path="Bin/Prelude.pdf", deleted=False,
        before=link_bin_to_the_trash,
    )

    assert res.status_code == 422, res.text
    assert "trash folder" in res.json()["detail"]
    assert client.get("/api/scores").json() == []


def test_import_refuses_a_live_score_whose_folder_is_a_dangling_link_into_the_trash(
    client, add_score, tmp_path, monkeypatch
):
    add_score("Prelude.pdf", title="Prelude")

    def link_bin_to_a_trash_not_made_yet(library):
        (library / "Bin").symlink_to(library / scanner.TRASH_DIR_NAME, target_is_directory=True)

    res = _import_with_score_path(
        client, tmp_path, monkeypatch, path="Bin/Prelude.pdf", deleted=False,
        before=link_bin_to_a_trash_not_made_yet,
    )

    assert res.status_code == 422, res.text
    assert "trash folder" in res.json()["detail"]
    assert not (tmp_path / "target" / "library" / scanner.TRASH_DIR_NAME).exists()


def test_import_still_restores_a_trashed_score_into_the_trash(
    client, add_score, tmp_path, monkeypatch
):
    add_score("Prelude.pdf", title="Prelude")

    res = _import_with_score_path(
        client, tmp_path, monkeypatch, path=".fermata-trash/1/Prelude.pdf", deleted=True
    )

    assert res.status_code == 200, res.text
    assert res.json()["scores_trashed_imported"] == 1
    assert [s["path"] for s in client.get("/api/trash").json()] == [
        ".fermata-trash/1/Prelude.pdf"
    ]


@pytest.mark.parametrize(
    "path, expected",
    [
        ("a:b/Prelude.pdf", "is not a usable name"),
        ("C:Prelude.pdf", "is not a usable file name"),
        ("C:/Music/Prelude.pdf", "outside the library"),
    ],
)
def test_import_calls_a_colon_without_a_separator_a_bad_name_not_an_outside_path(
    client, add_score, path, expected
):
    add_score("Prelude.pdf", title="Prelude")
    manifest = _exported_manifest(client)
    manifest["tables"]["scores"][0]["path"] = path

    res = client.post(
        "/api/import",
        files={"file": ("colon.zip", _archive_of(manifest), "application/zip")},
    )

    assert res.status_code == 422, res.text
    assert expected in res.json()["detail"]


@pytest.mark.parametrize(
    "link_to, made",
    [
        # Before anything was ever deleted, so the trash is not there yet.
        (".fermata-trash/Prelude.pdf", None),
        (".fermata-trash/7/Prelude.pdf", ".fermata-trash/7"),
    ],
)
@pytest.mark.parametrize("dry_run", ["true", "false"])
def test_import_refuses_a_live_score_whose_file_name_links_into_the_trash(
    client, add_score, tmp_path, monkeypatch, link_to, made, dry_run
):
    add_score("Scores/Prelude.pdf", title="Prelude")
    archive = client.get("/api/export").content
    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    target = tmp_path / "target" / "library"
    if made:
        (target / made).mkdir(parents=True)
    (target / "Scores").mkdir()
    (target / "Scores" / "Prelude.pdf").symlink_to(target / link_to)

    res = client.post(
        "/api/import",
        params={"dry_run": dry_run},
        files={"file": ("export.zip", archive, "application/zip")},
    )

    assert res.status_code == 422, res.text
    assert "trash folder" in res.json()["detail"]
    assert not (target / link_to).exists()
    assert client.get("/api/scores").json() == []


def test_every_write_of_a_persons_file_goes_through_one_check(
    client, library, add_score, tmp_path, monkeypatch
):
    """Upload, move, bulk move, folder rename, delete, restore and import all
    ask library_ops.resolve_write_target where they are about to write."""
    monkeypatch.setattr(scanner, "start_scan", lambda *a, **k: True)
    real = library_ops.resolve_write_target
    asked = []

    def recording(rel, **kwargs):
        asked.append(rel)
        return real(rel, **kwargs)

    monkeypatch.setattr(library_ops, "resolve_write_target", recording)
    one = add_score("Inbox/One.pdf", content=b"one")
    two = add_score("Inbox/Two.pdf", content=b"two")

    def ok(res):
        assert res.status_code == 200, res.text

    ok(client.post(
        "/api/upload",
        params={"folder": "Uploads"},
        files={"file": ("study.gp", b"uploaded", "application/octet-stream")},
    ))
    ok(client.post(f"/api/scores/{one}/move", json={"folder": "Classical"}))
    ok(client.post(
        "/api/library/move", json={"score_ids": [two], "folder": "Shelf", "dry_run": False}
    ))
    ok(client.post(
        "/api/library/folders/rename",
        json={"from_path": "Shelf", "to_path": "Shelf2", "dry_run": False},
    ))
    ok(client.delete(f"/api/scores/{one}"))
    ok(client.post(f"/api/trash/{one}/restore"))
    written_by_the_library = set(asked)
    archive = client.get("/api/export").content
    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    asked.clear()
    ok(client.post(
        "/api/import",
        params={"dry_run": "false"},
        files={"file": ("export.zip", archive, "application/zip")},
    ))

    assert {
        "Uploads/study.gp",
        "Classical/One.pdf",
        "Shelf/Two.pdf",
        "Shelf2",
        f"{scanner.TRASH_DIR_NAME}/{one}/One.pdf",
    } <= written_by_the_library
    assert set(asked) == {"Classical/One.pdf", "Shelf2/Two.pdf"}


@pytest.mark.parametrize("dry_run", ["true", "false"])
def test_import_refuses_a_trashed_score_whose_trash_folder_links_out(
    client, add_score, tmp_path, monkeypatch, dry_run
):
    score_id = add_score("Shelf/Prelude.pdf", title="Prelude")
    assert client.delete(f"/api/scores/{score_id}").status_code == 200
    archive = client.get("/api/export").content
    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    target = tmp_path / "target" / "library"
    (target / "Shelf").mkdir()
    (target / scanner.TRASH_DIR_NAME).mkdir()
    (target / scanner.TRASH_DIR_NAME / str(score_id)).symlink_to(
        target / "Shelf", target_is_directory=True
    )

    res = client.post(
        "/api/import",
        params={"dry_run": dry_run},
        files={"file": ("export.zip", archive, "application/zip")},
    )

    assert res.status_code == 422, res.text
    assert "outside Fermata's trash folder" in res.json()["detail"]
    assert list((target / "Shelf").iterdir()) == []


def test_import_will_not_write_through_a_link_made_after_its_check(
    client, add_score, tmp_path, monkeypatch
):
    add_score("Prelude.pdf", title="Prelude")
    archive = client.get("/api/export").content
    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    target = tmp_path / "target" / "library"
    real = library_ops.resolve_write_target

    def then_a_link_appears(rel, **kwargs):
        found = real(rel, **kwargs)
        found.path.symlink_to(target / "Elsewhere.pdf")
        return found

    monkeypatch.setattr(library_ops, "resolve_write_target", then_a_link_appears)

    res = client.post(
        "/api/import",
        params={"dry_run": "false"},
        files={"file": ("export.zip", archive, "application/zip")},
    )

    assert res.status_code == 409, res.text
    assert not (target / "Elsewhere.pdf").exists()
    assert (target / "Prelude.pdf").is_symlink()


# Bar statuses from checking a transcription ride on their score.


_SHOWN_AT = "2026-11-01 10:00:00.000"


def _review(conn, score_id, bar, status, **extra):
    """A bar status as proof.py writes one, storing an extraction for the score if it has none."""
    row = {"bar_hash": "f" * 24, "origin": "person", "reviewed_by": "alice",
           "note": None, **extra}
    conn.execute(
        "INSERT OR IGNORE INTO transcriptions(score_id, format, content, source, updated_at) "
        "VALUES (?, 'musicxml', '<score-partwise/>', 'extracted', ?)", (score_id, _SHOWN_AT))
    conn.execute(
        "INSERT INTO bar_reviews(score_id, owner, bar, status, bar_hash, origin, reviewed_by,"
        " note, transcription_stamp) VALUES (?, 'local', ?, ?, ?, ?, ?, ?, ?)",
        (score_id, bar, status, row["bar_hash"], row["origin"], row["reviewed_by"],
         row["note"], f"extracted {_SHOWN_AT}"))
    conn.commit()


def test_export_import_round_trip_carries_bar_statuses_onto_the_new_score(
    client, add_score, tmp_path, monkeypatch
):
    """The target already has a score, so a kept source id would land on the wrong one.
    A score the archive marks display only gets neither its transcription nor its statuses."""
    decoy = add_score("Decoy.pdf", content=OTHER_FIXTURE, title="Decoy")
    prelude = add_score("Prelude.pdf", title="Prelude")
    conn = db.connect()
    _review(conn, prelude, 3, "confirmed", note="matches the page")
    _review(conn, prelude, 7, "fixed", origin="edit", reviewed_by=None)
    manifest = json.loads(_zip_of(client.get("/api/export")).read("manifest.json"))
    assert [(r["bar"], r["status"]) for r in manifest["tables"]["bar_reviews"]] == [
        (3, "confirmed"), (7, "fixed")]
    _review(conn, decoy, 1, "confirmed")
    exported = _zip_of(client.get("/api/export"))
    entries = {name: exported.read(name) for name in exported.namelist()}
    manifest = json.loads(entries["manifest.json"])
    for row in manifest["tables"]["scores"]:
        row["display_only"] = int(row["id"] == decoy)
    entries["manifest.json"] = json.dumps(manifest).encode()
    archive = _bytes_of_zip(entries)

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    add_score("Already/Here.pdf", content=b"<already-here>", title="Already here")
    resp = client.post("/api/import", params={"dry_run": "false"},
                       files={"file": ("export.zip", archive, "application/zip")})
    assert resp.status_code == 200, resp.text
    summary = resp.json()
    assert (summary["bar_reviews_imported"], summary["transcriptions_imported"]) == (2, 1)
    assert summary["cleaned"] == {"transcriptions": 1, "bar_reviews": 1}

    new_id = _by_title(client.get("/api/scores").json())["Prelude"]["id"]
    rows = [dict(r) for r in db.connect().execute(
        "SELECT score_id, bar, status, origin, reviewed_by, note FROM bar_reviews ORDER BY bar")]
    assert rows == [
        {"score_id": new_id, "bar": 3, "status": "confirmed", "origin": "person",
         "reviewed_by": "alice", "note": "matches the page"},
        {"score_id": new_id, "bar": 7, "status": "fixed", "origin": "edit",
         "reviewed_by": None, "note": None},
    ]
    assert _by_title(client.get("/api/scores").json())["Prelude"]["bars_checked"] == 2


def test_an_export_leaving_a_score_out_leaves_its_bar_statuses_out(client, add_score):
    kept = add_score("Kept.pdf", title="Kept")
    trashed = add_score("Gone.pdf", content=OTHER_FIXTURE, title="Gone")
    conn = db.connect()
    _review(conn, kept, 1, "confirmed")
    _review(conn, trashed, 1, "confirmed")
    conn.execute("UPDATE scores SET deleted_at = datetime('now') WHERE id = ?", (trashed,))
    conn.commit()
    manifest = json.loads(
        _zip_of(client.get("/api/export?include_trash=false")).read("manifest.json"))
    assert [r["score_id"] for r in manifest["tables"]["bar_reviews"]] == [kept]


def test_import_accepts_an_archive_from_before_bar_statuses_existed(
    client, add_score, tmp_path, monkeypatch
):
    add_score("Prelude.pdf", title="Prelude")
    manifest = json.loads(
        _zip_of(client.get("/api/export?include_files=false")).read("manifest.json"))
    del manifest["tables"]["bar_reviews"]
    archive = _bytes_of_zip({"manifest.json": json.dumps(manifest).encode()})
    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    resp = client.post("/api/import", params={"dry_run": "false"},
                       files={"file": ("older.zip", archive, "application/zip")})
    assert resp.status_code == 200, resp.text
    assert resp.json()["bar_reviews_imported"] == 0


@pytest.mark.parametrize("change, reason", [
    ({"status": "approved"}, "status must be one of"),
    ({"bar": 0}, "bar must be a whole number from 1"),
    ({"bar": True}, "bar must be a whole number from 1"),
    ({"origin": "somebody"}, "origin must be one of"),
    ({"note": "x" * 501}, "note is longer than"),
    ({"updated_at": None}, "updated_at must be a timestamp"),
])
def test_an_archived_bar_status_no_route_would_write_is_refused(
    client, add_score, tmp_path, monkeypatch, change, reason
):
    prelude = add_score("Prelude.pdf", title="Prelude")
    _review(db.connect(), prelude, 3, "confirmed")
    manifest = json.loads(_zip_of(client.get("/api/export")).read("manifest.json"))
    manifest["tables"]["bar_reviews"][0].update(change)
    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    _refused_in_both_modes(client, manifest, "bar_reviews row 0", reason)


def test_an_archive_giving_one_bar_two_statuses_is_refused(
    client, add_score, tmp_path, monkeypatch
):
    prelude = add_score("Prelude.pdf", title="Prelude")
    _review(db.connect(), prelude, 3, "confirmed")
    manifest = json.loads(_zip_of(client.get("/api/export")).read("manifest.json"))
    manifest["tables"]["bar_reviews"].append(
        {**manifest["tables"]["bar_reviews"][0], "status": "fixed"})
    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    _refused_in_both_modes(client, manifest, "bar_reviews row 1", "same bar a status")


def test_an_archived_bar_status_for_a_score_it_does_not_carry_is_refused(
    client, add_score, tmp_path, monkeypatch
):
    prelude = add_score("Prelude.pdf", title="Prelude")
    _review(db.connect(), prelude, 3, "confirmed")
    manifest = json.loads(_zip_of(client.get("/api/export")).read("manifest.json"))
    manifest["tables"]["bar_reviews"][0]["score_id"] = 424242
    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    _refused_in_both_modes(client, manifest, "bar status for a score that is not in the archive")


# The keys of hand-deleted sessions travel too, so a restored library refuses a
# held-back request for one as the original did.

_DELETED_KEY = "6d1f0a2c-8e47-4b9d-a3c5-1e2f3a4b5c6d"


def _log_and_delete_a_keyed_session(client):
    body = {"activity": "technique", "seconds": 600, "client_key": _DELETED_KEY}
    logged = client.post("/api/practice/sessions", json=body)
    assert logged.status_code == 200, logged.text
    assert client.delete(f"/api/practice/sessions/{logged.json()['id']}").status_code == 200
    return body


def test_export_import_round_trip_carries_the_keys_of_deleted_sessions(
    client, tmp_path, monkeypatch
):
    body = _log_and_delete_a_keyed_session(client)
    manifest = _exported_manifest(client)
    assert [row["client_key"] for row in manifest["tables"]["practice_session_tombstones"]] == [
        _DELETED_KEY
    ]

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    resp = client.post(
        "/api/import", params={"dry_run": "false"},
        files={"file": ("tombstones.zip", _archive_of(manifest), "application/zip")},
    )
    assert resp.status_code == 200, resp.text
    again = client.post("/api/practice/sessions", json=body)
    assert again.status_code == 410, again.text
    assert client.get("/api/practice/sessions").json()["sessions"] == []


def test_import_accepts_an_archive_from_before_deleted_keys_were_kept(
    client, tmp_path, monkeypatch
):
    manifest = _exported_manifest(client)
    del manifest["tables"]["practice_session_tombstones"]
    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    resp = client.post(
        "/api/import", params={"dry_run": "false"},
        files={"file": ("before-tombstones.zip", _archive_of(manifest), "application/zip")},
    )
    assert resp.status_code == 200, resp.text


@pytest.mark.parametrize(
    "row",
    [
        {"owner": "local", "client_key": "", "deleted_at": "2026-01-01 10:00:00"},
        {"owner": "local", "client_key": 42, "deleted_at": "2026-01-01 10:00:00"},
        {"owner": "local", "client_key": _DELETED_KEY},
    ],
)
def test_an_archived_deleted_key_that_is_malformed_is_refused(
    client, tmp_path, monkeypatch, row
):
    manifest = _exported_manifest(client)
    manifest["tables"]["practice_session_tombstones"] = [row]
    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    _refused_in_both_modes(client, manifest, "practice_session_tombstones")
