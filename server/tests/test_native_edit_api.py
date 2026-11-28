"""Editing a native MusicXML score: no extracted row under the edit, the library file
never written, and DELETE then answers 404."""

import hashlib
import io
import json
import zipfile

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fermata import api, db, library_ops, scanner

# A minimal part-wise document in the emitter's shape.
NATIVE_MUSICXML = """<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="4.0">
  <part-list>
    <score-part id="P1"><part-name>Guitar</part-name></score-part>
  </part-list>
  <part id="P1">
    <measure number="1">
      <attributes>
        <divisions>480</divisions>
        <key><fifths>0</fifths></key>
        <time><beats>4</beats><beat-type>4</beat-type></time>
        <clef><sign>TAB</sign><line>5</line></clef>
      </attributes>
      <note id="n1-1-0-0">
        <pitch><step>E</step><octave>4</octave></pitch>
        <duration>1920</duration>
        <voice>1</voice>
        <type>whole</type>
        <notations><technical><string>1</string><fret>0</fret></technical></notations>
      </note>
    </measure>
  </part>
</score-partwise>
"""

# The one note moved to fret 5, as an editor fret change produces.
EDITED_MUSICXML = NATIVE_MUSICXML.replace("<fret>0</fret>", "<fret>5</fret>")


@pytest.fixture
def library(app_env, tmp_path, monkeypatch):
    """A throwaway library. library_ops and scanner bind LIBRARY_DIR at import, so
    both are repointed too."""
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
def add_native_score(library):
    """A real MusicXML file in the library with a 'musicxml' score row over it."""

    def _add(rel: str = "Uploads/etude.musicxml", content: str = NATIVE_MUSICXML) -> int:
        path = library / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        # write_bytes, not write_text: on Windows write_text turns \n into \r\n, so
        # the bytes wouldn't match the constant.
        path.write_bytes(content.encode("utf-8"))
        stat = path.stat()
        conn = db.connect()
        parts = rel.split("/")
        cur = conn.execute(
            """INSERT INTO scores(title, collection, path, file_type, hash, size, mtime)
               VALUES (?, ?, ?, 'musicxml', ?, ?, ?)""",
            (
                parts[-1].rsplit(".", 1)[0],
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


def _sha256(path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _switch_to_a_fresh_environment(monkeypatch, tmp_path, name: str):
    """Point config, db and both LIBRARY_DIR bindings at a new empty root, the import
    target: `app_env` gives only one environment per process."""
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


def test_edit_saves_for_a_musicxml_score_with_no_extraction_under_it(
    client, library, add_native_score
):
    score_id = add_native_score()
    path = library / "Uploads/etude.musicxml"
    before = _sha256(path)

    assert client.get(f"/api/scores/{score_id}/transcription").status_code == 404

    resp = client.put(
        f"/api/scores/{score_id}/transcription", json={"content": EDITED_MUSICXML}
    )
    assert resp.status_code == 200, resp.text
    saved = resp.json()
    # An edit: transcribe() writes 'extracted' and refuses non-PDF scores.
    assert saved["source"] == "edited"
    assert saved["format"] == "musicxml"

    read_back = client.get(f"/api/scores/{score_id}/transcription").json()
    assert read_back["source"] == "edited"
    assert "<fret>5</fret>" in read_back["content"]

    # Only the edit row, so revert has nothing to fall back to.
    rows = db.connect().execute(
        "SELECT source FROM transcriptions WHERE score_id = ?", (score_id,)
    ).fetchall()
    assert [r["source"] for r in rows] == ["edited"]

    assert _sha256(path) == before
    assert path.read_bytes() == NATIVE_MUSICXML.encode("utf-8")


def test_revert_removes_the_edit_and_404s_with_no_extraction_left(
    client, library, add_native_score
):
    score_id = add_native_score()
    path = library / "Uploads/etude.musicxml"
    before = _sha256(path)
    client.put(f"/api/scores/{score_id}/transcription", json={"content": EDITED_MUSICXML})

    # 404 is success here: the edit is gone and no extraction is under it.
    resp = client.delete(f"/api/scores/{score_id}/transcription")
    assert resp.status_code == 404
    assert resp.json()["detail"] == "no transcription for this score"

    assert client.get(f"/api/scores/{score_id}/transcription").status_code == 404
    assert db.connect().execute(
        "SELECT COUNT(*) AS n FROM transcriptions WHERE score_id = ?", (score_id,)
    ).fetchone()["n"] == 0

    assert _sha256(path) == before
    assert path.read_bytes() == NATIVE_MUSICXML.encode("utf-8")


def test_a_native_scores_edit_survives_an_export_and_import(
    client, library, add_native_score, tmp_path, monkeypatch
):
    score_id = add_native_score()
    client.put(f"/api/scores/{score_id}/transcription", json={"content": EDITED_MUSICXML})
    expected = client.get(f"/api/scores/{score_id}/transcription").json()
    assert expected["source"] == "edited"

    export_resp = client.get("/api/export")
    assert export_resp.status_code == 200, export_resp.text
    archive = export_resp.content
    # The row is in the archive's manifest, not re-derived at import.
    with zipfile.ZipFile(io.BytesIO(archive)) as zf:
        manifest = json.loads(zf.read("manifest.json"))
    carried = [
        t for t in manifest["tables"]["transcriptions"] if t["source"] == "edited"
    ]
    assert len(carried) == 1
    assert carried[0]["format"] == "musicxml"
    assert "<fret>5</fret>" in carried[0]["content"]

    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")
    assert client.get("/api/scores").json() == []

    # The route defaults to a dry run.
    import_resp = client.post(
        "/api/import",
        params={"dry_run": "false"},
        files={"file": ("export.zip", archive, "application/zip")},
    )
    assert import_resp.status_code == 200, import_resp.text
    summary = import_resp.json()
    assert summary["dry_run"] is False
    assert summary["transcriptions_imported"] == 1

    scores = client.get("/api/scores").json()
    assert len(scores) == 1
    imported = scores[0]
    assert imported["file_type"] == "musicxml"
    assert imported["has_transcription"] is True

    actual = client.get(f"/api/scores/{imported['id']}/transcription").json()
    assert actual["source"] == "edited"
    assert actual["format"] == "musicxml"
    assert actual["content"] == expected["content"]
    assert "<fret>5</fret>" in actual["content"]

    # The archive carries the original file and the edit separately.
    landed = client.get(f"/api/scores/{imported['id']}/file")
    assert landed.status_code == 200
    assert landed.content.decode("utf-8") == NATIVE_MUSICXML
