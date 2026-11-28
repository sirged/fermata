"""A folder rename may not take the trash folder as its source, under any
spelling the filesystem treats as the same folder."""

import sys

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fermata import api, library_ops, scanner


@pytest.fixture
def library(app_env, tmp_path, monkeypatch):
    root = tmp_path / "library"
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", root)
    monkeypatch.setattr(scanner, "LIBRARY_DIR", root)
    trash = root / scanner.TRASH_DIR_NAME
    trash.mkdir()
    (trash / "deleted.pdf").write_bytes(b"a deleted score")
    return root


@pytest.fixture
def client(library):
    app = FastAPI()
    app.include_router(api.router)
    return TestClient(app)


def _rename(client, from_path):
    return client.post(
        "/api/library/folders/rename",
        json={"from_path": from_path, "to_path": "Elsewhere", "dry_run": False},
    )


def test_the_trash_folder_cannot_be_renamed(client, library):
    assert _rename(client, scanner.TRASH_DIR_NAME).status_code == 422
    assert (library / scanner.TRASH_DIR_NAME / "deleted.pdf").is_file()


@pytest.mark.skipif(sys.platform == "win32", reason="needs symlinks")
def test_another_spelling_of_the_trash_folder_cannot_be_renamed(client, library):
    """A symlink stands in for a case-insensitive filesystem: a second name
    the filesystem resolves to the same folder."""
    (library / ".Fermata-Trash").symlink_to(
        library / scanner.TRASH_DIR_NAME, target_is_directory=True
    )

    res = _rename(client, ".Fermata-Trash")

    assert res.status_code == 422, res.text
    assert "trash" in res.json()["detail"]
    assert (library / scanner.TRASH_DIR_NAME / "deleted.pdf").is_file()
    assert not (library / "Elsewhere").exists()


def test_an_ordinary_folder_still_renames(client, library, monkeypatch):
    monkeypatch.setattr(scanner, "start_scan", lambda *a, **k: True)
    (library / "Inbox").mkdir()

    assert _rename(client, "Inbox").status_code == 200
    assert (library / "Elsewhere").is_dir()
