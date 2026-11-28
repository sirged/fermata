"""Windows device names (CON, AUX, NUL.pdf, ...) are refused as new names only; ones a
library already holds stay usable."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fermata import api, db, library_ops, scanner
from test_portability_api import _switch_to_a_fresh_environment


@pytest.fixture
def library(app_env, tmp_path, monkeypatch):
    root = tmp_path / "library"
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", root)
    monkeypatch.setattr(scanner, "LIBRARY_DIR", root)
    return root


@pytest.fixture
def client(library):
    app = FastAPI()
    app.include_router(api.router)
    return TestClient(app)


def _add_score(library, rel: str, content: bytes = b"score bytes") -> int:
    path = library / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    stat = path.stat()
    conn = db.connect()
    cur = conn.execute(
        """INSERT INTO scores(title, path, file_type, hash, size, mtime)
           VALUES (?, ?, 'pdf', ?, ?, ?)""",
        (path.stem, rel, scanner.hash_file(path), stat.st_size, stat.st_mtime),
    )
    conn.commit()
    return cur.lastrowid


def test_an_existing_device_named_folder_can_be_renamed_away(client, library):
    score_id = _add_score(library, "Aux/part.pdf")

    res = client.post(
        "/api/library/folders/rename",
        json={"from_path": "Aux", "to_path": "Auxiliary", "dry_run": False},
    )

    assert res.status_code == 200, res.text
    assert (library / "Auxiliary" / "part.pdf").is_file()
    assert client.get(f"/api/scores/{score_id}").json()["path"] == "Auxiliary/part.pdf"


def test_an_archive_holding_a_device_named_file_restores(client, library, tmp_path, monkeypatch):
    _add_score(library, "Parts/aux.pdf", b"the aux part")
    archive = client.get("/api/export").content
    _switch_to_a_fresh_environment(monkeypatch, tmp_path, "target")

    res = client.post(
        "/api/import",
        params={"dry_run": "false"},
        files={"file": ("export.zip", archive, "application/zip")},
    )

    assert res.status_code == 200, res.text
    assert res.json()["scores_imported"] == 1
    assert (tmp_path / "target" / "library" / "Parts" / "aux.pdf").read_bytes() == b"the aux part"


@pytest.mark.parametrize(
    "method, path, body",
    [
        ("POST", "/api/library/folders", {"path": "Aux"}),
        ("POST", "/api/library/folders", {"path": "Scores/CONOUT$"}),
        (
            "POST",
            "/api/library/folders/rename",
            {"from_path": "Inbox", "to_path": "NUL", "dry_run": False},
        ),
        ("POST", "/api/scores/{id}/move", {"folder": "CON"}),
        ("POST", "/api/scores/{id}/move", {"filename": "CONIN$.pdf"}),
        ("POST", "/api/library/move", {"score_ids": ["{id}"], "folder": "LPT1", "dry_run": False}),
    ],
)
def test_a_new_device_name_is_still_refused(client, library, method, path, body):
    score_id = _add_score(library, "Inbox/study.pdf")
    path = path.replace("{id}", str(score_id))
    if "score_ids" in body:
        body = {**body, "score_ids": [score_id]}

    res = client.request(method, path, json=body)

    assert res.status_code == 422, res.text
    assert "reserves for a device" in res.json()["detail"]
    assert (library / "Inbox" / "study.pdf").is_file()


# A destination through an existing `Aux` is fine: only a new name is checked.


def _upload(client, folder, name="study.gp", replace=False):
    return client.post(
        "/api/upload",
        params={"folder": folder, "replace": "true" if replace else "false"},
        files={"file": (name, b"uploaded bytes", "application/octet-stream")},
    )


def test_renaming_a_folder_inside_an_existing_aux(client, library, monkeypatch):
    monkeypatch.setattr(scanner, "start_scan", lambda *a, **k: True)
    _add_score(library, "Aux/Old/part.pdf")

    res = client.post(
        "/api/library/folders/rename",
        json={"from_path": "Aux/Old", "to_path": "Aux/New", "dry_run": False},
    )

    assert res.status_code == 200, res.text
    assert (library / "Aux" / "New" / "part.pdf").is_file()


def test_moving_an_aux_folder_under_the_name_it_has(client, library, monkeypatch):
    """The same as a file moved without renaming it: no new name is made."""
    monkeypatch.setattr(scanner, "start_scan", lambda *a, **k: True)
    _add_score(library, "Old/Aux/part.pdf")
    (library / "New").mkdir()

    res = client.post(
        "/api/library/folders/rename",
        json={"from_path": "Old/Aux", "to_path": "New/Aux", "dry_run": False},
    )

    assert res.status_code == 200, res.text
    assert (library / "New" / "Aux" / "part.pdf").is_file()


def test_moving_a_folder_to_a_new_device_name_is_still_refused(client, library):
    (library / "Old" / "Aux").mkdir(parents=True)

    res = client.post(
        "/api/library/folders/rename",
        json={"from_path": "Old/Aux", "to_path": "New/Nul", "dry_run": False},
    )

    assert res.status_code == 422
    assert (library / "Old" / "Aux").is_dir()


def test_creating_a_folder_inside_an_existing_aux(client, library):
    (library / "Aux").mkdir()

    res = client.post("/api/library/folders", json={"path": "Aux/Sub"})

    assert res.status_code == 200, res.text
    assert (library / "Aux" / "Sub").is_dir()


def test_uploading_into_an_existing_aux(client, library, monkeypatch):
    monkeypatch.setattr(scanner, "start_scan", lambda *a, **k: True)
    (library / "Aux").mkdir()

    res = _upload(client, "Aux")

    assert res.status_code == 200, res.text
    assert (library / "Aux" / "study.gp").read_bytes() == b"uploaded bytes"


def test_renaming_a_score_inside_an_existing_aux(client, library):
    score_id = _add_score(library, "Aux/part.pdf")

    res = client.post(
        f"/api/scores/{score_id}/move", json={"folder": "Aux", "filename": "renamed.pdf"}
    )

    assert res.status_code == 200, res.text
    assert (library / "Aux" / "renamed.pdf").is_file()


def test_replacing_an_existing_aux_file(client, library, monkeypatch):
    monkeypatch.setattr(scanner, "start_scan", lambda *a, **k: True)
    (library / "Parts").mkdir()
    (library / "Parts" / "aux.pdf").write_bytes(b"the original")

    res = _upload(client, "Parts", name="aux.pdf", replace=True)

    assert res.status_code == 200, res.text
    assert (library / "Parts" / "aux.pdf").read_bytes() == b"uploaded bytes"


def test_a_brand_new_aux_is_still_refused(client, library):
    assert _upload(client, "Aux").status_code == 422
    assert _upload(client, "Parts", name="aux.pdf").status_code == 422
    # Below a folder that exists, the first new segment is still checked.
    (library / "Scores").mkdir()
    assert _upload(client, "Scores/Aux/Sub").status_code == 422
    assert not (library / "Aux").exists()
    assert list((library / "Scores").iterdir()) == []
