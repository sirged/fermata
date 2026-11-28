"""Moving, renaming, deleting and reorganising scores, through the API."""

import errno
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fermata import api, api_models, db, library_ops, scanner, thumbs
from fermata.routes import library as library_routes

FIXTURE = b"<score-file-bytes-standing-in-for-a-pdf>"


@pytest.fixture
def library(app_env, tmp_path, monkeypatch):
    """A throwaway library; library_ops and scanner bind LIBRARY_DIR by value, so both are
    repointed."""
    root = tmp_path / "library"
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", root)
    monkeypatch.setattr(scanner, "LIBRARY_DIR", root)
    monkeypatch.setattr(thumbs, "CACHE_DIR", tmp_path / "config" / "cache")
    return root


@pytest.fixture
def client(library):
    app = FastAPI()
    app.include_router(api.router)
    return TestClient(app)


@pytest.fixture
def add_score(library):
    """Put a real file in the library with a score row carrying its real hash (insert_score
    doesn't)."""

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


def _wait_for_scan(timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while scanner.scan_status()["scanning"]:
        if time.monotonic() > deadline:
            raise AssertionError("the scan did not finish")
        time.sleep(0.02)


def paths(client) -> set[str]:
    return {s["path"] for s in client.get("/api/scores").json()}


def test_moving_a_score_moves_the_file_and_the_row_follows_it(client, library, add_score):
    score_id = add_score("Inbox/Studio Piece.pdf")

    res = client.post(f"/api/scores/{score_id}/move", json={"folder": "Classical/Beta"})
    assert res.status_code == 200, res.text
    body = res.json()

    assert body["applied"] is True
    assert body["dry_run"] is False
    assert [(m["from_path"], m["to_path"], m["status"]) for m in body["moves"]] == [
        ("Inbox/Studio Piece.pdf", "Classical/Beta/Studio Piece.pdf", "move")
    ]
    # Both ends checked: "the new one exists" is also true of a copy.
    assert (library / "Classical/Beta/Studio Piece.pdf").read_bytes() == FIXTURE
    assert not (library / "Inbox/Studio Piece.pdf").exists()
    # The same row, not a new one with the same title.
    assert body["score"]["id"] == score_id
    assert body["score"]["path"] == "Classical/Beta/Studio Piece.pdf"
    assert client.get(f"/api/scores/{score_id}").json()["path"] == (
        "Classical/Beta/Studio Piece.pdf"
    )


def test_everything_hanging_off_a_moved_score_survives_the_move(client, library, add_score):
    """Everything a person attached to a score is read back through the API after a move."""
    score_id = add_score("Inbox/Prelude.pdf", title="Prelude")

    instrument = client.post(
        "/api/instruments",
        json={
            "name": "Parlour guitar",
            "string_count": 6,
            "string_pitches": ["E2", "A2", "D3", "G3", "B3", "E4"],
            "fretted": True,
            "fret_count": 19,
            "capo": 2,
        },
    ).json()
    client.patch(
        f"/api/scores/{score_id}",
        json={
            "favorite": True,
            "last_page": 7,
            "tags": ["wedding", "warm-up"],
            "instrument_id": instrument["id"],
            "composer": "Gamma-Delta",
        },
    )
    logged = client.post(
        f"/api/scores/{score_id}/practice",
        json={"seconds": 2400, "note": "felt rough", "tempo_bpm": 92, "local_date": "2026-08-01"},
    ).json()["session"]
    goal = client.post(
        "/api/practice/goals",
        json={"scope": "score", "score_id": score_id, "target_days": 5, "intent": "to tempo"},
    ).json()
    client.put(
        f"/api/scores/{score_id}/transcription",
        json={"content": '\\title "Prelude"\n.\n:4 0.1 |'},
    )

    moved = client.post(
        f"/api/scores/{score_id}/move",
        json={"folder": "Classical/Gamma-Delta", "filename": "Prelude No 1.pdf"},
    )
    assert moved.status_code == 200, moved.text

    after = client.get(f"/api/scores/{score_id}").json()
    assert after["path"] == "Classical/Gamma-Delta/Prelude No 1.pdf"
    assert after["favorite"] is True
    assert after["last_page"] == 7
    assert sorted(after["tags"]) == ["warm-up", "wedding"]
    assert after["instrument_id"] == instrument["id"]
    assert after["has_transcription"] is True
    assert after["practice_seconds"] == 2400
    assert after["last_practiced"] == "2026-08-01"

    practice = client.get(f"/api/scores/{score_id}/practice").json()
    assert practice["session_count"] == 1
    session = practice["sessions"][0]
    assert session["id"] == logged["id"]
    assert (session["seconds"], session["note"], session["tempo_bpm"]) == (
        2400,
        "felt rough",
        92,
    )
    assert session["local_date"] == "2026-08-01"

    goals = client.get("/api/practice/goals").json()["goals"]
    assert [g["id"] for g in goals] == [goal["id"]]
    assert goals[0]["score_id"] == score_id
    assert goals[0]["intent"] == "to tempo"
    assert goals[0]["progress"]["countable"] is True

    transcription = client.get(f"/api/scores/{score_id}/transcription").json()
    assert transcription["content"] == '\\title "Prelude"\n.\n:4 0.1 |'
    assert transcription["source"] == "edited"

    assert (library / "Classical/Gamma-Delta/Prelude No 1.pdf").read_bytes() == FIXTURE
    assert not (library / "Inbox/Prelude.pdf").exists()


def test_a_move_re_derives_where_a_score_is_but_not_what_it_is(client, library, add_score):
    """`collection` and `series` follow the folders; the piece's own facts don't (see
    _location_fields)."""
    score_id = add_score("Inbox/Study.pdf", title="Study")
    client.patch(
        f"/api/scores/{score_id}",
        json={"title": "Sample Piece", "composer": "Test Composer", "source": "Sample Source"},
    )

    client.post(f"/api/scores/{score_id}/move", json={"folder": "Classical/Composer/Etudes"})
    after = client.get(f"/api/scores/{score_id}").json()

    assert after["collection"] == "Classical"
    assert after["series"] == "Etudes"
    # Hand-corrected fields aren't re-derived from the path.
    assert after["title"] == "Sample Piece"
    assert after["composer"] == "Test Composer"
    assert after["source"] == "Sample Source"


def test_renaming_a_score_renames_the_file_and_leaves_it_where_it_is(
    client, library, add_score
):
    score_id = add_score("Classical/sample-study.pdf")

    res = client.post(f"/api/scores/{score_id}/move", json={"filename": "Renamed Sample.pdf"})

    assert res.json()["score"]["path"] == "Classical/Renamed Sample.pdf"
    assert (library / "Classical/Renamed Sample.pdf").is_file()
    assert not (library / "Classical/sample-study.pdf").exists()


def test_a_rename_must_keep_an_extension_fermata_can_read(client, add_score):
    """A rename to an extension the scanner ignores would lose the score from the library."""
    score_id = add_score("Classical/Study.pdf")

    res = client.post(f"/api/scores/{score_id}/move", json={"filename": "Study.txt"})

    assert res.status_code == 422
    assert "extension" in res.json()["detail"]
    assert client.get(f"/api/scores/{score_id}").json()["path"] == "Classical/Study.pdf"


def test_a_dry_run_move_says_what_would_happen_and_does_none_of_it(
    client, library, add_score
):
    score_id = add_score("Inbox/Study.pdf")

    body = client.post(
        f"/api/scores/{score_id}/move", json={"folder": "Classical", "dry_run": True}
    ).json()

    assert body["dry_run"] is True and body["applied"] is False
    assert body["moves"][0]["to_path"] == "Classical/Study.pdf"
    assert (library / "Inbox/Study.pdf").is_file()
    assert not (library / "Classical").exists()
    assert body["score"]["path"] == "Inbox/Study.pdf"


def test_a_move_that_would_land_on_an_existing_file_is_refused(client, library, add_score):
    """Even a file Fermata doesn't know about is never overwritten."""
    score_id = add_score("Inbox/Study.pdf")
    (library / "Classical").mkdir()
    (library / "Classical/Study.pdf").write_bytes(b"something else entirely")

    res = client.post(f"/api/scores/{score_id}/move", json={"folder": "Classical"})

    assert res.status_code == 409
    assert (library / "Classical/Study.pdf").read_bytes() == b"something else entirely"
    assert (library / "Inbox/Study.pdf").read_bytes() == FIXTURE
    assert client.get(f"/api/scores/{score_id}").json()["path"] == "Inbox/Study.pdf"


@pytest.mark.parametrize(
    ("folder", "expected"),
    [
        ("../outside", "is not a usable folder name"),
        ("Classical/../../outside", "is not a usable folder name"),
        ("/etc", "not an absolute path"),
        ("C:/Windows", "not an absolute path"),
        (".fermata-trash", "Fermata's trash folder"),
        (".fermata-trash/12", "Fermata's trash folder"),
    ],
)
def test_a_move_out_of_the_library_folder_is_refused(
    client, library, add_score, folder, expected
):
    """The trash counts as outside. The message is asserted because two guards overlap
    (_safe_parts and _resolve_in_library)."""
    score_id = add_score("Inbox/Study.pdf")
    outside = library.parent / "outside"

    res = client.post(f"/api/scores/{score_id}/move", json={"folder": folder})

    assert res.status_code == 422, res.text
    assert expected in res.json()["detail"]
    assert not outside.exists()
    assert (library / "Inbox/Study.pdf").read_bytes() == FIXTURE
    assert client.get(f"/api/scores/{score_id}").json()["path"] == "Inbox/Study.pdf"


@pytest.mark.parametrize("folder", ["a:b", "C:", "Scores/C:Music"])
def test_a_colon_without_a_separator_is_refused_as_a_bad_name_not_an_absolute_path(
    client, library, folder
):
    res = client.post("/api/library/folders", json={"path": folder})

    assert res.status_code == 422, res.text
    assert "absolute" not in res.json()["detail"]
    assert "none of : < >" in res.json()["detail"]
    assert list(library.iterdir()) == []


_LONG = "a" * 300


def _too_deep(library) -> str:
    """Folder names under the per-name limit whose full path is past PATH_MAX wherever the
    library sits."""
    parts = []
    while len(str(library.joinpath(*parts)).encode()) <= library_ops.PATH_MAX_BYTES + 50:
        parts.append("b" * 250)
    return "/".join(parts)


@pytest.mark.parametrize(
    "path, body",
    [
        ("/api/library/folders", {"path": _LONG}),
        ("/api/library/folders", {"path": "é" * 150}),
        ("/api/scores/{id}/move", {"folder": _LONG}),
        ("/api/scores/{id}/move", {"folder": "{deep}"}),
        ("/api/scores/{id}/move", {"filename": _LONG + ".pdf"}),
        ("/api/library/move", {"score_ids": ["{id}"], "folder": _LONG, "dry_run": False}),
        ("/api/library/folders/rename", {"from_path": "Inbox", "to_path": _LONG}),
        ("/api/library/folders/rename", {"from_path": "a" * 256, "to_path": "Elsewhere"}),
    ],
)
def test_a_name_too_long_for_the_filesystem_is_a_422(client, library, add_score, path, body):
    score_id = add_score("Inbox/Study.pdf")
    path = path.replace("{id}", str(score_id))
    if "score_ids" in body:
        body = {**body, "score_ids": [score_id]}
    body = {k: _too_deep(library) if v == "{deep}" else v for k, v in body.items()}

    res = client.post(path, json=body)

    assert res.status_code == 422, res.text
    assert "bytes" in res.json()["detail"] or "longer than any" in res.json()["detail"]
    assert sorted(p.name for p in library.iterdir()) == ["Inbox"]
    assert client.get(f"/api/scores/{score_id}").json()["path"] == "Inbox/Study.pdf"


def test_an_existing_folder_is_held_only_to_the_longest_name_ntfs_stores(
    client, library
):
    """300 bytes of UTF-8 is too long for a new name, but an NTFS library can hold it: 404, not
    422."""
    name = "\u6f22" * 100

    res = client.post(
        "/api/library/folders/rename", json={"from_path": name, "to_path": "Elsewhere"}
    )

    assert res.status_code == 404, res.text


# Over the new-name limit once it's lowered to 60 bytes, so the tests can make the
# folder (ext4 and tmpfs refuse names over 255 bytes that NTFS stores).
_KANJI = "\u6f22" * 30


@pytest.fixture
def long_existing_folder(library, monkeypatch):
    monkeypatch.setattr(library_ops, "MAX_SEGMENT_BYTES", 60)
    (library / _KANJI).mkdir()
    return library / _KANJI


def test_a_long_existing_folder_is_a_destination_like_any_other(
    client, library, add_score, long_existing_folder
):
    score_id = add_score("Inbox/Study.pdf")

    moved = client.post(f"/api/scores/{score_id}/move", json={"folder": _KANJI})
    assert moved.status_code == 200, moved.text
    made = client.post("/api/library/folders", json={"path": f"{_KANJI}/Sub"})
    assert made.status_code == 200, made.text

    assert (long_existing_folder / "Study.pdf").read_bytes() == FIXTURE


def test_a_long_folder_moved_under_the_name_it_has_is_not_a_new_name(
    client, library, add_score, long_existing_folder, monkeypatch
):
    monkeypatch.setattr(scanner, "start_scan", lambda *a, **k: True)
    add_score(f"{_KANJI}/Study.pdf")
    (library / "Shelf").mkdir()

    res = client.post(
        "/api/library/folders/rename",
        json={"from_path": _KANJI, "to_path": f"Shelf/{_KANJI}", "dry_run": False},
    )

    assert res.status_code == 200, res.text
    assert (library / "Shelf" / _KANJI / "Study.pdf").is_file()


def test_a_new_folder_is_still_held_to_the_new_name_limit(
    client, library, long_existing_folder
):
    res = client.post("/api/library/folders", json={"path": f"Shelf/{_KANJI}"})

    assert res.status_code == 422, res.text
    assert "bytes" in res.json()["detail"]
    assert not (library / "Shelf").exists()


def test_a_name_this_filesystem_cannot_hold_is_refused_not_a_500(client, library):
    """Under NTFS's limit but over ext4's, so the existence stat raises ENAMETOOLONG."""
    res = client.post("/api/library/folders", json={"path": "\u6f22" * 100})

    assert res.status_code == 422, res.text
    assert "bytes" in res.json()["detail"]


def _rel_of_length(library, prefix: str, total: int, suffix: str = ".pdf") -> str:
    """A library path under `prefix` whose absolute path is `total` bytes."""
    rel = [prefix]
    remaining = total - len(str(library / prefix).encode())
    while remaining > 200:
        segment = min(250, remaining - 100)
        rel.append("b" * segment)
        remaining -= segment + 1
    rel.append("c" * (remaining - 1 - len(suffix)) + suffix)
    return "/".join(rel)


def test_renaming_a_folder_past_path_max_for_its_deepest_score_is_a_422(
    client, library, add_score
):
    rel = _rel_of_length(library, "t", library_ops.PATH_MAX_BYTES - 50)
    score_id = add_score(rel)

    res = client.post(
        "/api/library/folders/rename",
        json={"from_path": "t", "to_path": "u" * 200, "dry_run": False},
    )

    assert res.status_code == 422, res.text
    assert "too deep" in res.json()["detail"]
    assert (library / rel).read_bytes() == FIXTURE
    assert client.get(f"/api/scores/{score_id}").json()["path"] == rel


def test_a_new_folder_near_path_max_takes_a_file_whose_real_name_fits(
    client, library, add_score
):
    """Room is kept for the name being written, not for the longest one."""
    folder = _rel_of_length(library, "Deep", library_ops.PATH_MAX_BYTES - 16).rsplit("/", 1)[0]
    room = library_ops.PATH_MAX_BYTES - len(str(library / folder).encode())
    assert len("/Study.pdf") < room <= 1 + library_ops.MAX_SEGMENT_BYTES
    score_id = add_score("Inbox/Study.pdf")

    res = client.post(f"/api/scores/{score_id}/move", json={"folder": folder})

    assert res.status_code == 200, res.text
    assert (library / folder / "Study.pdf").read_bytes() == FIXTURE


def test_a_restore_through_a_folder_now_linked_into_the_trash_is_refused(
    client, library, add_score
):
    score_id = add_score("Inbox/Study.pdf")
    assert client.delete(f"/api/scores/{score_id}").status_code == 200
    trashed = library / client.get(f"/api/scores/{score_id}").json()["path"]
    (library / "Inbox").rmdir()
    numbered = library / scanner.TRASH_DIR_NAME / "77"
    (library / "Inbox").symlink_to(numbered, target_is_directory=True)

    res = client.post(f"/api/trash/{score_id}/restore")

    assert res.status_code == 422, res.text
    assert "trash folder" in res.json()["detail"]
    assert trashed.read_bytes() == FIXTURE
    assert not numbered.exists()
    assert client.get(f"/api/scores/{score_id}").json()["deleted_at"] is not None


@pytest.fixture
def trashed_folder_linked_to_a_live_one(client, library, add_score):
    """A live Shelf/Prelude.pdf and a trashed score with the same bytes whose trash
    folder is now a link to Shelf."""
    live = add_score("Shelf/Prelude.pdf")
    trashed = add_score("Inbox/Prelude.pdf")
    assert client.delete(f"/api/scores/{trashed}").status_code == 200
    numbered = library / scanner.TRASH_DIR_NAME / str(trashed)
    (numbered / "Prelude.pdf").unlink()
    numbered.rmdir()
    numbered.symlink_to(library / "Shelf", target_is_directory=True)
    return live, trashed


def test_a_purge_through_a_trash_folder_linked_out_destroys_nothing(
    client, library, trashed_folder_linked_to_a_live_one
):
    live, trashed = trashed_folder_linked_to_a_live_one

    res = client.delete(f"/api/trash/{trashed}")

    assert res.status_code == 409, res.text
    assert "trash folder" in res.json()["detail"]
    assert (library / "Shelf/Prelude.pdf").read_bytes() == FIXTURE
    assert client.get(f"/api/scores/{trashed}").json()["deleted_at"] is not None


def test_a_restore_through_a_trash_folder_linked_out_takes_nothing(
    client, library, trashed_folder_linked_to_a_live_one
):
    live, trashed = trashed_folder_linked_to_a_live_one

    res = client.post(f"/api/trash/{trashed}/restore")

    assert res.status_code == 409, res.text
    assert (library / "Shelf/Prelude.pdf").read_bytes() == FIXTURE
    assert not (library / "Inbox/Prelude.pdf").exists()
    assert client.get(f"/api/scores/{live}").json()["path"] == "Shelf/Prelude.pdf"


@pytest.fixture
def live_folder_linked_into_the_trash(client, library, add_score):
    """A trashed Prelude.pdf and a live score whose folder is now a link to its trash folder."""
    trashed = add_score("Inbox/Prelude.pdf")
    live = add_score("Shelf/Prelude.pdf")
    assert client.delete(f"/api/scores/{trashed}").status_code == 200
    (library / "Shelf/Prelude.pdf").unlink()
    (library / "Shelf").rmdir()
    numbered = library / scanner.TRASH_DIR_NAME / str(trashed)
    (library / "Shelf").symlink_to(numbered, target_is_directory=True)
    return live, numbered / "Prelude.pdf"


@pytest.mark.parametrize(
    "method, path, body",
    [
        ("POST", "/api/scores/{id}/move", {"folder": "Classical"}),
        ("POST", "/api/library/move", {"score_ids": ["{id}"], "folder": "Classical",
                                       "dry_run": False}),
        ("DELETE", "/api/scores/{id}", None),
    ],
)
def test_a_live_score_whose_folder_links_into_the_trash_carries_nothing_out(
    client, library, live_folder_linked_into_the_trash, method, path, body
):
    live, trashed_file = live_folder_linked_into_the_trash
    if body and "score_ids" in body:
        body = {**body, "score_ids": [live]}

    res = client.request(method, path.replace("{id}", str(live)), json=body)

    assert res.status_code == 409, res.text
    assert "trash folder" in res.json()["detail"]
    assert trashed_file.read_bytes() == FIXTURE
    assert not (library / "Classical").exists()
    assert client.get(f"/api/scores/{live}").json()["deleted_at"] is None


def test_free_path_passes_over_a_link_that_leads_nowhere(library):
    (library / "Prelude.pdf").symlink_to(library / "Elsewhere" / "Prelude.pdf")

    assert library_ops._free_path("Prelude.pdf") == "Prelude (1).pdf"


def test_a_name_at_the_length_limit_is_accepted(client, library):
    name = "é" * 127 + "a"

    res = client.post("/api/library/folders", json={"path": name})

    assert len(name.encode()) == library_ops.MAX_SEGMENT_BYTES
    assert res.status_code == 200, res.text
    assert (library / name).is_dir()


@pytest.mark.parametrize(
    "path, body",
    [
        ("/api/scores/{id}/move", {"folder": "Bin"}),
        ("/api/library/folders", {"path": "Bin/New"}),
    ],
)
def test_a_dangling_link_into_the_trash_is_refused_as_a_destination(
    client, library, add_score, path, body
):
    """The numbered folder it named was tidied away after a restore."""
    score_id = add_score("Inbox/Study.pdf")
    (library / scanner.TRASH_DIR_NAME).mkdir()
    (library / "Bin").symlink_to(
        library / scanner.TRASH_DIR_NAME / "99", target_is_directory=True
    )

    res = client.post(path.replace("{id}", str(score_id)), json=body)

    assert res.status_code == 422, res.text
    assert "Fermata's trash folder" in res.json()["detail"]
    assert list((library / scanner.TRASH_DIR_NAME).iterdir()) == []
    assert (library / "Inbox/Study.pdf").read_bytes() == FIXTURE


@pytest.mark.parametrize(
    "path, body",
    [
        ("/api/scores/{id}/move", {"folder": "Bin"}),
        ("/api/scores/{id}/move", {"folder": "Bin/12"}),
        ("/api/library/move", {"score_ids": ["{id}"], "folder": "Bin", "dry_run": False}),
        ("/api/library/folders", {"path": "Bin/New"}),
        ("/api/library/folders/rename", {"from_path": "Inbox", "to_path": "Bin/Inbox",
                                         "dry_run": False}),
    ],
)
def test_a_symlink_to_the_trash_is_refused_as_a_destination(
    client, library, add_score, path, body
):
    score_id = add_score("Inbox/Study.pdf")
    trash = library / scanner.TRASH_DIR_NAME
    trash.mkdir()
    (library / "Bin").symlink_to(trash, target_is_directory=True)
    path = path.replace("{id}", str(score_id))
    if "score_ids" in body:
        body = {**body, "score_ids": [score_id]}

    res = client.post(path, json=body)

    assert res.status_code == 422, res.text
    assert "Fermata's trash folder" in res.json()["detail"]
    assert list(trash.iterdir()) == []
    assert (library / "Inbox/Study.pdf").read_bytes() == FIXTURE
    assert client.get(f"/api/scores/{score_id}").json()["path"] == "Inbox/Study.pdf"


def test_the_containment_check_refuses_an_escaping_path_on_its_own(library):
    """Called directly since _safe_parts hides it; works on the resolved path, so it
    also catches an escape through a symlink."""
    from fastapi import HTTPException

    (library / "Inside").mkdir()
    assert library_ops._resolve_in_library("Inside/Study.pdf") == library / "Inside" / "Study.pdf"

    for escaping in ("../outside/Study.pdf", "Inside/../../outside/Study.pdf"):
        with pytest.raises(HTTPException) as exc_info:
            library_ops._resolve_in_library(escaping)
        assert exc_info.value.status_code == 422
        assert "outside your library folder" in exc_info.value.detail


def test_moving_a_file_on_disk_never_overwrites_what_is_already_there(library):
    """For a file appearing between planning and moving; unreachable through the API,
    and the reason os.replace isn't used."""
    from fastapi import HTTPException

    (library / "a.pdf").write_bytes(b"the one being moved")
    (library / "b.pdf").write_bytes(b"the one already there")

    with pytest.raises(HTTPException) as exc_info:
        library_ops._move_file_on_disk(library / "a.pdf", library / "b.pdf")

    assert exc_info.value.status_code == 409
    assert (library / "b.pdf").read_bytes() == b"the one already there"
    assert (library / "a.pdf").read_bytes() == b"the one being moved"


def test_a_file_that_changed_under_the_move_does_not_take_the_history_with_it(
    client, library, add_score, monkeypatch
):
    """The row only follows a file whose content still matches its hash; here the file
    changes as it's moved, as a sync client would."""
    score_id = add_score("Inbox/Study.pdf")
    real_move = library_ops._move_file_on_disk

    def swap_then_move(src, dest):
        real_move(src, dest)
        dest.write_bytes(b"completely different music")

    monkeypatch.setattr(library_ops, "_move_file_on_disk", swap_then_move)

    res = client.post(f"/api/scores/{score_id}/move", json={"folder": "Classical"})

    assert res.status_code == 409
    assert "different music" in res.json()["detail"]
    # The row keeps its old path and the file is put back.
    assert client.get(f"/api/scores/{score_id}").json()["path"] == "Inbox/Study.pdf"
    assert (library / "Inbox/Study.pdf").is_file()
    assert not (library / "Classical/Study.pdf").exists()


def test_a_score_whose_file_is_missing_cannot_be_moved(client, add_score):
    score_id = add_score("Inbox/Study.pdf")
    conn = db.connect()
    conn.execute(
        "UPDATE scores SET missing_since = datetime('now') WHERE id = ?", (score_id,)
    )
    conn.commit()

    res = client.post(f"/api/scores/{score_id}/move", json={"folder": "Classical"})

    assert res.status_code == 409
    assert "cannot find this score's file" in res.json()["detail"]


def test_a_move_with_neither_a_folder_nor_a_filename_is_refused(client, add_score):
    score_id = add_score("Inbox/Study.pdf")
    res = client.post(f"/api/scores/{score_id}/move", json={})
    assert res.status_code == 422


def test_a_move_is_refused_while_a_scan_is_running(client, add_score, monkeypatch):
    """A scan's listing is taken when it starts, so a file moving under it reads as missing."""
    score_id = add_score("Inbox/Study.pdf")
    monkeypatch.setitem(scanner._state, "scanning", True)

    res = client.post(f"/api/scores/{score_id}/move", json={"folder": "Classical"})

    assert res.status_code == 409
    assert "scan is running" in res.json()["detail"]
    assert client.get(f"/api/scores/{score_id}").json()["path"] == "Inbox/Study.pdf"


def test_a_scan_will_not_start_while_the_library_is_being_changed(client, add_score):
    """A scan starting mid-move would list the file at neither end."""
    add_score("Inbox/Study.pdf")

    with scanner.hold_library_still():
        assert scanner.start_scan() is False
        assert client.post("/api/scan").json()["started"] is False

    # The hold queues one follow-up scan for what it declined (#110).
    deadline = time.monotonic() + 5
    while scanner.scan_status()["finished_at"] is None:
        if time.monotonic() > deadline:
            raise AssertionError("the follow-up scan queued by the exclusion never ran")
        time.sleep(0.02)
    _wait_for_scan()


def test_a_second_change_is_refused_while_one_is_being_applied(client, add_score):
    score_id = add_score("Inbox/Study.pdf")

    with scanner.hold_library_still():
        res = client.post(f"/api/scores/{score_id}/move", json={"folder": "Classical"})

    assert res.status_code == 409
    assert "another change" in res.json()["detail"]


def test_the_next_scan_leaves_a_moved_score_exactly_as_the_move_left_it(
    client, library, add_score
):
    """The move re-points the row itself, so the next real scan has nothing to reconcile."""
    score_id = add_score("Inbox/Study.pdf")
    add_score("Inbox/Other.pdf", content=b"a different score entirely")
    client.post(f"/api/scores/{score_id}/move", json={"folder": "Classical/Beta"})

    scanner._scan()

    status = scanner.scan_status()
    assert (status["missing"], status["added"], status["refused"]) == (0, 0, False)
    assert paths(client) == {"Classical/Beta/Study.pdf", "Inbox/Other.pdf"}
    assert client.get(f"/api/scores/{score_id}").json()["missing_since"] is None


def test_a_batch_move_is_a_dry_run_unless_it_is_told_otherwise(client, library, add_score):
    """A client that never sends `dry_run` gets the plan, not the reorganisation."""
    first = add_score("Inbox/One.pdf", content=b"one")
    second = add_score("Inbox/Two.pdf", content=b"two")

    body = client.post(
        "/api/library/move", json={"score_ids": [first, second], "folder": "Classical"}
    ).json()

    assert body["dry_run"] is True and body["applied"] is False
    assert (body["moved"], body["blocked"], body["unchanged"]) == (2, 0, 0)
    assert {m["to_path"] for m in body["moves"]} == {
        "Classical/One.pdf",
        "Classical/Two.pdf",
    }
    assert (library / "Inbox/One.pdf").is_file()
    assert not (library / "Classical").exists()


def test_a_batch_move_applied_moves_every_one_of_them(client, library, add_score):
    first = add_score("Inbox/One.pdf", content=b"one")
    second = add_score("Inbox/Two.pdf", content=b"two")

    body = client.post(
        "/api/library/move",
        json={"score_ids": [first, second], "folder": "Classical", "dry_run": False},
    ).json()

    assert body["applied"] is True and body["moved"] == 2
    assert paths(client) == {"Classical/One.pdf", "Classical/Two.pdf"}
    assert (library / "Classical/One.pdf").read_bytes() == b"one"
    assert (library / "Classical/Two.pdf").read_bytes() == b"two"
    assert not (library / "Inbox/One.pdf").exists()


@pytest.mark.parametrize("bad", [2**64, api_models.SQLITE_MAX_INTEGER + 1, 0, -1, True, "3"])
def test_an_id_no_row_can_have_refuses_the_batch_move_before_anything_moves(
    client, library, add_score, bad
):
    score_id = add_score("Inbox/One.pdf")

    res = client.post(
        "/api/library/move",
        json={"score_ids": [score_id, bad], "folder": "Classical", "dry_run": False},
    )

    assert res.status_code == 422, res.text
    assert paths(client) == {"Inbox/One.pdf"}
    assert (library / "Inbox/One.pdf").is_file()


def test_a_batch_with_one_blocked_line_moves_nothing_at_all(client, library, add_score):
    """Half a reorganisation is worse than none: the person can't tell which half happened."""
    first = add_score("Inbox/One.pdf", content=b"one")
    second = add_score("Inbox/Two.pdf", content=b"two")
    (library / "Classical").mkdir()
    (library / "Classical/Two.pdf").write_bytes(b"already here")

    res = client.post(
        "/api/library/move",
        json={"score_ids": [first, second], "folder": "Classical", "dry_run": False},
    )

    assert res.status_code == 409
    assert "already a file at that path" in res.json()["detail"]
    # Including the one with nothing wrong with it.
    assert paths(client) == {"Inbox/One.pdf", "Inbox/Two.pdf"}
    assert (library / "Inbox/One.pdf").read_bytes() == b"one"
    assert (library / "Classical/Two.pdf").read_bytes() == b"already here"


def test_two_scores_that_would_collide_are_both_reported_rather_than_one_lost(
    client, library, add_score
):
    """Two same-named files from different folders moved into one: the second must not land on
    the first."""
    first = add_score("Alpha/Prelude.pdf", content=b"alpha")
    second = add_score("Other/Prelude.pdf", content=b"other")

    body = client.post(
        "/api/library/move", json={"score_ids": [first, second], "folder": "Favourites"}
    ).json()

    statuses = {m["score_id"]: m["status"] for m in body["moves"]}
    assert statuses[second] == "blocked"
    assert body["blocked"] == 1
    reason = next(m["reason"] for m in body["moves"] if m["score_id"] == second)
    assert "another score in this same move" in reason


def test_a_folder_can_be_created_and_moved_into(client, library, add_score):
    score_id = add_score("Inbox/Study.pdf")

    created = client.post("/api/library/folders", json={"path": "Wedding/Processional"})
    assert created.status_code == 200, created.text
    assert created.json() == {"created": "Wedding/Processional", "existed": False}
    assert (library / "Wedding/Processional").is_dir()

    # Listed while still empty, which is the point of making one.
    folders = client.get("/api/library/folders").json()
    by_path = {f["path"]: f for f in folders}
    assert by_path["Wedding/Processional"]["score_count"] == 0
    assert by_path["Wedding/Processional"]["depth"] == 2
    assert by_path["Inbox"]["score_count"] == 1
    assert by_path[""]["name"] == "Library root"

    client.post(
        "/api/library/move",
        json={"score_ids": [score_id], "folder": "Wedding/Processional", "dry_run": False},
    )
    assert client.get(f"/api/scores/{score_id}").json()["path"] == (
        "Wedding/Processional/Study.pdf"
    )
    assert client.get("/api/library/folders").json()
    assert {f["path"]: f["score_count"] for f in client.get("/api/library/folders").json()}[
        "Wedding/Processional"
    ] == 1


def test_creating_a_folder_that_is_already_there_is_not_an_error(client, library):
    (library / "Classical").mkdir()
    res = client.post("/api/library/folders", json={"path": "Classical"})
    assert res.json() == {"created": "Classical", "existed": True}


def test_the_trash_folder_is_not_offered_as_a_destination(client, library, add_score):
    score_id = add_score("Inbox/Study.pdf")
    client.delete(f"/api/scores/{score_id}")

    assert (library / scanner.TRASH_DIR_NAME).is_dir()
    assert all(
        not f["path"].startswith(scanner.TRASH_DIR_NAME)
        for f in client.get("/api/library/folders").json()
    )


def test_renaming_a_folder_takes_its_scores_with_it(client, library, add_score):
    first = add_score("Imports/One.pdf", content=b"one")
    second = add_score("Imports/Series/Two.pdf", content=b"two")
    client.post(f"/api/scores/{first}/practice", json={"seconds": 900})

    preview = client.post(
        "/api/library/folders/rename",
        json={"from_path": "Imports", "to_path": "Arrangements"},
    ).json()
    assert preview["dry_run"] is True and preview["applied"] is False
    assert {m["to_path"] for m in preview["moves"]} == {
        "Arrangements/One.pdf",
        "Arrangements/Series/Two.pdf",
    }
    assert (library / "Imports/One.pdf").is_file()

    applied = client.post(
        "/api/library/folders/rename",
        json={"from_path": "Imports", "to_path": "Arrangements", "dry_run": False},
    ).json()
    assert applied["applied"] is True and applied["moved"] == 2

    assert paths(client) == {"Arrangements/One.pdf", "Arrangements/Series/Two.pdf"}
    assert (library / "Arrangements/Series/Two.pdf").read_bytes() == b"two"
    assert not (library / "Imports").exists()
    # Same ids, and the practice is still on the one that has it.
    assert client.get(f"/api/scores/{first}").json()["practice_seconds"] == 900
    assert client.get(f"/api/scores/{second}").json()["id"] == second
    # The sidebar's collection follows the folder, at every depth.
    assert {c["collection"] for c in client.get("/api/collections").json()} == {
        "Arrangements"
    }


def test_renaming_a_folder_whose_name_holds_sql_wildcards_still_finds_its_scores(
    client, library, add_score
):
    """`_` and `%` are LIKE wildcards and `_` is the house style for an apostrophe
    (metadata._clean_stem); unescaped, the rename would re-point no score."""
    first = add_score("Sailor_s Song/One.pdf", content=b"one")
    second = add_score("Sailor_s Song/Deeper/Two.pdf", content=b"two")

    body = client.post(
        "/api/library/folders/rename",
        json={"from_path": "Sailor_s Song", "to_path": "Sailor's Song", "dry_run": False},
    ).json()

    assert body["moved"] == 2, body
    assert paths(client) == {"Sailor's Song/One.pdf", "Sailor's Song/Deeper/Two.pdf"}
    assert (library / "Sailor's Song/Deeper/Two.pdf").read_bytes() == b"two"
    assert client.get(f"/api/scores/{first}").json()["collection"] == "Sailor's Song"
    assert client.get(f"/api/scores/{second}").json()["id"] == second

    # And `%`, the other wildcard.
    add_score("100% Guitar/Three.pdf", content=b"three")
    percent = client.post(
        "/api/library/folders/rename",
        json={"from_path": "100% Guitar", "to_path": "All Guitar", "dry_run": False},
    ).json()
    assert percent["moved"] == 1, percent
    assert (library / "All Guitar/Three.pdf").read_bytes() == b"three"


def test_a_folder_rename_only_moves_the_folder_it_names(client, library, add_score):
    """SQLite's LIKE ignores ASCII case, so a Python prefix filter keeps `imports` out of a
    rename of `Imports`."""
    mine = add_score("Imports/One.pdf", content=b"one")
    conn = db.connect()
    # Marked missing so it needs no file; also the only way to have both on a case-insensitive
    # filesystem.
    other = conn.execute(
        """INSERT INTO scores(title, collection, path, file_type, hash, size, mtime,
                              missing_since)
           VALUES ('Other', 'imports', 'imports/Other.pdf', 'pdf', 'otherhash', 3, 0.0,
                   datetime('now'))"""
    ).lastrowid
    conn.commit()

    body = client.post(
        "/api/library/folders/rename",
        json={"from_path": "Imports", "to_path": "Arrangements", "dry_run": False},
    ).json()

    assert body["moved"] == 1, body
    assert client.get(f"/api/scores/{mine}").json()["path"] == "Arrangements/One.pdf"
    assert client.get(f"/api/scores/{other}").json()["path"] == "imports/Other.pdf"


def test_renaming_a_folder_carries_a_score_whose_file_is_missing_along_with_it(
    client, library, add_score
):
    """A missing file still follows the rename, without the content check (nothing to hash)."""
    present = add_score("Imports/One.pdf", content=b"one")
    absent = add_score("Imports/Gone.pdf", content=b"gone")
    (library / "Imports/Gone.pdf").unlink()
    conn = db.connect()
    conn.execute("UPDATE scores SET missing_since = datetime('now') WHERE id = ?", (absent,))
    conn.commit()

    res = client.post(
        "/api/library/folders/rename",
        json={"from_path": "Imports", "to_path": "Arrangements", "dry_run": False},
    )

    assert res.status_code == 200, res.text
    assert res.json()["moved"] == 2
    assert client.get(f"/api/scores/{present}").json()["path"] == "Arrangements/One.pdf"
    gone = client.get(f"/api/scores/{absent}").json()
    assert gone["path"] == "Arrangements/Gone.pdf"
    # Still missing, and its last known size isn't overwritten.
    assert gone["missing_since"] is not None
    assert gone["size"] == len(b"gone")
    assert gone["collection"] == "Arrangements"


def test_the_trash_does_not_fill_up_with_empty_folders(client, library, add_score):
    """Empty numbered trash folders are tidied, so nobody is tempted to clear the trash by hand."""
    restored = add_score("Inbox/One.pdf", content=b"one")
    destroyed = add_score("Inbox/Two.pdf", content=b"two")

    client.delete(f"/api/scores/{restored}")
    client.delete(f"/api/scores/{destroyed}")
    trash = library / scanner.TRASH_DIR_NAME
    assert {p.name for p in trash.iterdir()} == {str(restored), str(destroyed)}

    client.post(f"/api/trash/{restored}/restore")
    client.delete(f"/api/trash/{destroyed}")

    assert list(trash.iterdir()) == []


def test_a_folder_cannot_be_renamed_into_itself_or_onto_something(client, library, add_score):
    add_score("Imports/One.pdf")
    (library / "Taken").mkdir()

    inside = client.post(
        "/api/library/folders/rename",
        json={"from_path": "Imports", "to_path": "Imports/Deeper", "dry_run": False},
    )
    assert inside.status_code == 422
    assert "inside itself" in inside.json()["detail"]

    onto = client.post(
        "/api/library/folders/rename",
        json={"from_path": "Imports", "to_path": "Taken", "dry_run": False},
    )
    assert onto.status_code == 409
    assert (library / "Imports/One.pdf").is_file()


def test_renaming_a_folder_that_is_not_there_is_a_404(client):
    res = client.post(
        "/api/library/folders/rename",
        json={"from_path": "Nowhere", "to_path": "Somewhere", "dry_run": False},
    )
    assert res.status_code == 404


# Deleting: a move to the trash, and the second, separate step that destroys.


def test_deleting_a_score_moves_its_file_to_the_trash_and_keeps_the_row(
    client, library, add_score
):
    score_id = add_score("Inbox/Study.pdf")
    client.post(f"/api/scores/{score_id}/practice", json={"seconds": 1800, "note": "slow"})
    client.patch(f"/api/scores/{score_id}", json={"tags": ["wedding"]})

    res = client.delete(f"/api/scores/{score_id}")
    assert res.status_code == 200, res.text
    body = res.json()

    assert body["deleted"] == score_id
    assert body["deleted_from"] == "Inbox/Study.pdf"
    assert body["trashed_to"].startswith(f"{scanner.TRASH_DIR_NAME}/{score_id}/")
    assert body["practice_sessions_kept"] == 1
    assert body["tags_kept"] == 1

    # The file moved out of the library proper and is still on disk.
    assert not (library / "Inbox/Study.pdf").exists()
    assert (library / body["trashed_to"]).read_bytes() == FIXTURE
    # The row still answers to its id, with its practice.
    row = client.get(f"/api/scores/{score_id}").json()
    assert row["deleted_at"] is not None
    assert row["deleted_from"] == "Inbox/Study.pdf"
    assert row["practice_seconds"] == 1800
    assert client.get(f"/api/scores/{score_id}/practice").json()["sessions"][0]["note"] == (
        "slow"
    )


def test_a_deleted_score_leaves_every_library_view_and_appears_in_the_trash(
    client, add_score
):
    kept = add_score("Classical/Kept.pdf", content=b"kept")
    doomed = add_score("Classical/Doomed.pdf", content=b"doomed")
    client.patch(f"/api/scores/{doomed}", json={"tags": ["dross"]})

    client.delete(f"/api/scores/{doomed}")

    assert paths(client) == {"Classical/Kept.pdf"}
    assert [s["id"] for s in client.get("/api/trash").json()] == [doomed]
    assert [(c["collection"], c["count"]) for c in client.get("/api/collections").json()] == [
        ("Classical", 1)
    ]
    assert "dross" not in {t["name"] for t in client.get("/api/tags").json()}
    assert client.get(f"/api/scores/{kept}").json()["deleted_at"] is None


def _tag_table() -> list[str]:
    return [r["name"] for r in db.connect().execute("SELECT name FROM tags ORDER BY name")]


def test_a_tag_removed_from_its_last_score_is_gone(client, add_score):
    score_id = add_score("Classical/Study.pdf")
    client.patch(f"/api/scores/{score_id}", json={"tags": ["temp", "keep"]})

    client.patch(f"/api/scores/{score_id}", json={"tags": ["keep"]})

    assert client.get("/api/tags").json() == [{"name": "keep", "count": 1}]
    assert _tag_table() == ["keep"]


def test_a_tag_only_on_trashed_scores_leaves_the_sidebar_and_comes_back_on_restore(
    client, add_score
):
    score_id = add_score("Classical/Study.pdf")
    client.patch(f"/api/scores/{score_id}", json={"tags": ["dross"]})
    client.delete(f"/api/scores/{score_id}")

    assert client.get("/api/tags").json() == []
    # Still on the score, so a restore brings it back.
    assert client.get("/api/trash").json()[0]["tags"] == ["dross"]

    client.post(f"/api/trash/{score_id}/restore")
    assert client.get("/api/tags").json() == [{"name": "dross", "count": 1}]


def test_destroying_a_scores_last_use_of_a_tag_removes_the_tag(client, add_score):
    doomed = add_score("Inbox/One.pdf", content=b"one")
    other = add_score("Inbox/Two.pdf", content=b"two")
    client.patch(f"/api/scores/{doomed}", json={"tags": ["solo", "shared"]})
    client.patch(f"/api/scores/{other}", json={"tags": ["shared"]})
    client.delete(f"/api/scores/{doomed}")

    client.delete(f"/api/trash/{doomed}")

    assert _tag_table() == ["shared"]
    assert client.get("/api/tags").json() == [{"name": "shared", "count": 1}]


def test_two_identical_scores_stop_being_duplicates_when_one_is_deleted(client, add_score):
    first = add_score("Alpha/Prelude.pdf")
    add_score("Copies/Prelude.pdf")
    assert len(client.get("/api/duplicates").json()) == 1

    client.delete(f"/api/scores/{first}")

    assert client.get("/api/duplicates").json() == []


def test_a_scan_does_not_bring_a_deleted_score_back(client, library, add_score):
    """A fresh copy of a trashed score's content becomes its own score, not the deleted row."""
    score_id = add_score("Inbox/Study.pdf")
    client.delete(f"/api/scores/{score_id}")

    (library / "Elsewhere").mkdir()
    (library / "Elsewhere/Study.pdf").write_bytes(FIXTURE)
    scanner._scan()

    deleted = client.get(f"/api/scores/{score_id}").json()
    assert deleted["deleted_at"] is not None
    assert deleted["path"].startswith(scanner.TRASH_DIR_NAME)
    assert paths(client) == {"Elsewhere/Study.pdf"}
    assert [s["id"] for s in client.get("/api/scores").json()] != [score_id]


def test_a_scan_does_not_take_anything_in_the_trash_for_a_score(client, library, add_score):
    """scanner._library_files skips the trash, so a stray file there doesn't become a new score."""
    add_score("Inbox/Kept.pdf", content=b"kept")
    trash = library / scanner.TRASH_DIR_NAME / "stray"
    trash.mkdir(parents=True)
    (trash / "Left behind.pdf").write_bytes(b"not a score any more")

    scanner._scan()

    assert paths(client) == {"Inbox/Kept.pdf"}
    assert scanner.scan_status()["total"] == 1
    assert all(
        not s["path"].startswith(scanner.TRASH_DIR_NAME)
        for s in client.get("/api/scores").json()
    )


def test_a_scan_does_not_mark_a_deleted_score_missing_or_refuse_over_it(
    client, library, add_score
):
    """The scan skips the trash, so a deleted score isn't counted as present and then missing."""
    doomed = add_score("Inbox/Doomed.pdf", content=b"doomed")
    add_score("Inbox/Kept.pdf", content=b"kept")
    client.delete(f"/api/scores/{doomed}")

    scanner._scan()

    status = scanner.scan_status()
    assert (status["missing"], status["refused"], status["added"]) == (0, False, 0)
    assert client.get(f"/api/scores/{doomed}").json()["missing_since"] is None


def test_deleting_most_of_a_library_does_not_make_the_next_lost_file_a_refusal(
    client, library, add_score
):
    """record_deliberate_shrink lowers the high-water mark on delete."""
    ids = [add_score(f"Inbox/Score {n}.pdf", content=f"score {n}".encode()) for n in range(12)]
    scanner._scan()
    assert scanner.scan_status()["refused"] is False

    for score_id in ids[:9]:
        assert client.delete(f"/api/scores/{score_id}").status_code == 200

    # One of the three left genuinely goes missing.
    (library / "Inbox/Score 9.pdf").unlink()
    scanner._scan()

    status = scanner.scan_status()
    assert status["refused"] is False, status["refused_reason"]
    assert status["missing"] == 1


def test_a_deleted_score_can_be_restored_with_everything_still_on_it(
    client, library, add_score
):
    score_id = add_score("Inbox/Study.pdf")
    client.post(f"/api/scores/{score_id}/practice", json={"seconds": 3600, "note": "good"})
    client.patch(f"/api/scores/{score_id}", json={"tags": ["wedding"], "last_page": 4})
    client.delete(f"/api/scores/{score_id}")

    res = client.post(f"/api/trash/{score_id}/restore")
    assert res.status_code == 200, res.text
    body = res.json()

    assert body["restored"] == score_id
    assert body["restored_from"] == "Inbox/Study.pdf"
    assert body["restored_to"] == "Inbox/Study.pdf"
    assert (library / "Inbox/Study.pdf").read_bytes() == FIXTURE
    assert not any((library / scanner.TRASH_DIR_NAME).rglob("*.pdf"))

    restored = client.get(f"/api/scores/{score_id}").json()
    assert restored["deleted_at"] is None and restored["deleted_from"] is None
    assert restored["path"] == "Inbox/Study.pdf"
    assert restored["practice_seconds"] == 3600
    assert restored["tags"] == ["wedding"]
    assert restored["last_page"] == 4
    assert paths(client) == {"Inbox/Study.pdf"}
    assert client.get("/api/trash").json() == []


def test_restoring_onto_a_taken_path_lands_beside_it_rather_than_over_it(
    client, library, add_score
):
    score_id = add_score("Inbox/Study.pdf")
    client.delete(f"/api/scores/{score_id}")
    (library / "Inbox").mkdir(exist_ok=True)
    (library / "Inbox/Study.pdf").write_bytes(b"something else took the name")

    body = client.post(f"/api/trash/{score_id}/restore").json()

    assert body["restored_from"] == "Inbox/Study.pdf"
    assert body["restored_to"] == "Inbox/Study (1).pdf"
    assert (library / "Inbox/Study.pdf").read_bytes() == b"something else took the name"
    assert (library / "Inbox/Study (1).pdf").read_bytes() == FIXTURE


def test_restoring_onto_a_path_a_missing_score_still_claims_lands_beside_it(
    client, library, add_score
):
    """scores.path is UNIQUE and a missing score holds a path with no file, so the restore lands
    beside it."""
    doomed = add_score("Inbox/Study.pdf", content=b"the deleted one")
    client.delete(f"/api/scores/{doomed}")
    # The freed path is reused by a score that then loses its file: free on disk, taken in the
    # database.
    other = add_score("Inbox/Study.pdf", content=b"a different arrangement")
    (library / "Inbox/Study.pdf").unlink()
    conn = db.connect()
    conn.execute("UPDATE scores SET missing_since = datetime('now') WHERE id = ?", (other,))
    conn.commit()

    res = client.post(f"/api/trash/{doomed}/restore")

    assert res.status_code == 200, res.text
    assert res.json()["restored_to"] == "Inbox/Study (1).pdf"
    assert (library / "Inbox/Study (1).pdf").read_bytes() == b"the deleted one"
    # The other score is untouched, still marked missing.
    assert client.get(f"/api/scores/{other}").json()["path"] == "Inbox/Study.pdf"


def test_a_folder_rename_onto_a_path_another_score_claims_is_refused(
    client, library, add_score
):
    """The same UNIQUE collision on a folder rename is a blocked line and refuses the batch, not
    a 500."""
    add_score("Imports/One.pdf", content=b"one")
    blocker = add_score("Arrangements/One.pdf", content=b"another one")
    (library / "Arrangements/One.pdf").unlink()
    (library / "Arrangements").rmdir()
    conn = db.connect()
    conn.execute("UPDATE scores SET missing_since = datetime('now') WHERE id = ?", (blocker,))
    conn.commit()

    res = client.post(
        "/api/library/folders/rename",
        json={"from_path": "Imports", "to_path": "Arrangements", "dry_run": False},
    )

    assert res.status_code == 409, res.text
    assert "already at that path" in res.json()["detail"]
    assert (library / "Imports/One.pdf").read_bytes() == b"one"
    assert paths(client) == {"Imports/One.pdf", "Arrangements/One.pdf"}


def test_a_folder_name_the_filesystem_refuses_is_a_422_not_a_500(client, monkeypatch):
    """Whatever the filesystem refuses (reserved names, full disk, read-only mount) is a 422."""

    def refuse(*args, **kwargs):
        raise OSError(22, "Invalid argument")

    monkeypatch.setattr("pathlib.Path.mkdir", refuse)

    res = client.post("/api/library/folders", json={"path": "Nope"})

    assert res.status_code == 422
    assert "would not take that folder name" in res.json()["detail"]


def test_a_refused_restore_puts_the_file_back_in_the_trash(client, library, add_score):
    """write_tx rolls back only the database; left in the library, the next scan would
    file it as a new score without the history."""
    score_id = add_score("Inbox/Study.pdf")
    client.post(f"/api/scores/{score_id}/practice", json={"seconds": 1500})
    trashed = client.delete(f"/api/scores/{score_id}").json()
    trash_file = library / trashed["trashed_to"]
    # Something rewrites the trashed file: a sync client, a hand edit.
    trash_file.write_bytes(b"different music entirely")

    res = client.post(f"/api/trash/{score_id}/restore")

    assert res.status_code == 409
    detail = res.json()["detail"]
    assert "different music" in detail
    # Scans skip the trash, so "scan and try again" can't help here.
    assert "Scan the library" not in detail
    assert "file in the trash is not the one this score was deleted with" in detail
    assert "delete it for good" in detail
    # The file is back in the trash byte for byte, not left in the library.
    assert trash_file.read_bytes() == b"different music entirely"
    assert not (library / "Inbox/Study.pdf").exists()
    # The row is unchanged: in the trash, at the trashed file, with its practice.
    row = client.get(f"/api/scores/{score_id}").json()
    assert row["path"] == trashed["trashed_to"]
    assert row["deleted_at"] is not None
    assert row["deleted_from"] == "Inbox/Study.pdf"
    assert row["practice_seconds"] == 1500
    assert [s["id"] for s in client.get("/api/trash").json()] == [score_id]

    # Put the score's own bytes back and the restore works.
    trash_file.write_bytes(FIXTURE)
    restored = client.post(f"/api/trash/{score_id}/restore")
    assert restored.status_code == 200, restored.text
    assert restored.json()["restored_to"] == "Inbox/Study.pdf"
    assert client.get(f"/api/scores/{score_id}").json()["practice_seconds"] == 1500


def test_deleting_a_score_whose_file_is_already_gone_says_no_file_was_moved(
    client, library, add_score
):
    """A score whose file is gone is still deleted, and the response doesn't claim a file moved."""
    score_id = add_score("Inbox/Study.pdf")
    # A second score keeps the scan below from reading as an emptied library.
    other = add_score("Inbox/Other.pdf", content=b"other")
    client.patch(f"/api/scores/{score_id}", json={"tags": ["keep me"]})
    client.post(f"/api/scores/{score_id}/practice", json={"seconds": 900})
    (library / "Inbox/Study.pdf").unlink()
    # Scanned first so missing_since is real; the delete must keep it, not stamp now.
    scanner._scan()
    marked_at = client.get(f"/api/scores/{score_id}").json()["missing_since"]
    assert marked_at is not None

    body = client.delete(f"/api/scores/{score_id}").json()

    assert body["file_moved"] is False
    assert body["trashed_to"] is None
    # Carried literally, not re-stamped or cleared.
    assert client.get(f"/api/scores/{score_id}").json()["missing_since"] == marked_at
    assert body["deleted_from"] == "Inbox/Study.pdf"
    assert body["practice_sessions_kept"] == 1
    assert body["tags_kept"] == 1
    # In the trash with no file there, and the other score untouched.
    assert paths(client) == {"Inbox/Other.pdf"}
    assert client.get(f"/api/scores/{other}").json()["deleted_at"] is None
    assert [s["id"] for s in client.get("/api/trash").json()] == [score_id]
    assert not any((library / scanner.TRASH_DIR_NAME).rglob("*.pdf"))


def test_such_a_score_still_comes_back_out_of_the_trash_marked_missing(
    client, library, add_score
):
    """It restores flagged missing with everything attached, and the file coming back
    recovers it (also covers a trash folder emptied by hand)."""
    score_id = add_score("Inbox/Study.pdf")
    client.post(f"/api/scores/{score_id}/practice", json={"seconds": 900})
    (library / "Inbox/Study.pdf").unlink()
    client.delete(f"/api/scores/{score_id}")

    res = client.post(f"/api/trash/{score_id}/restore")
    assert res.status_code == 200, res.text
    body = res.json()

    assert body["file_restored"] is False
    assert body["restored_to"] == "Inbox/Study.pdf"
    row = client.get(f"/api/scores/{score_id}").json()
    assert row["deleted_at"] is None and row["deleted_from"] is None
    assert row["missing_since"] is not None
    assert row["practice_seconds"] == 900
    assert paths(client) == {"Inbox/Study.pdf"}
    assert client.get("/api/trash").json() == []

    # Putting the file back and scanning recovers it.
    (library / "Inbox/Study.pdf").write_bytes(FIXTURE)
    scanner._scan()
    assert client.get(f"/api/scores/{score_id}").json()["missing_since"] is None


def test_the_trash_folder_cannot_be_reached_by_a_trailing_dot(client, library, add_score):
    """Windows strips a trailing dot, so ".fermata-trash." would land inside the trash."""
    score_id = add_score("Inbox/Study.pdf")

    res = client.post(f"/api/scores/{score_id}/move", json={"folder": ".fermata-trash."})

    assert res.status_code == 422, res.text
    assert "space or a dot" in res.json()["detail"]
    assert (library / "Inbox/Study.pdf").read_bytes() == FIXTURE
    assert not (library / scanner.TRASH_DIR_NAME).exists()


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("folder", "Classical."),
        ("folder", "Classical "),
        ("folder", "Deep/Nested."),
        ("filename", "Study.pdf."),
        ("filename", "Study.pdf "),
    ],
)
def test_a_name_the_filesystem_would_silently_rename_is_refused(
    client, library, add_score, field, value
):
    """A trailing dot or space makes the recorded path and the path on disk differ."""
    score_id = add_score("Inbox/Study.pdf")

    res = client.post(f"/api/scores/{score_id}/move", json={field: value})

    assert res.status_code == 422, res.text
    assert "space or a dot" in res.json()["detail"]
    assert client.get(f"/api/scores/{score_id}").json()["path"] == "Inbox/Study.pdf"


def test_a_filename_that_opens_a_data_stream_is_refused(client, library, add_score):
    """On NTFS "evil:stream.pdf" is a hidden data stream on a file called "evil"; the music
    would be lost."""
    score_id = add_score("Inbox/Study.pdf")

    res = client.post(f"/api/scores/{score_id}/move", json={"filename": "evil:stream.pdf"})

    assert res.status_code == 422, res.text
    # Which guard refused matters: on ext4 (CI) ':' is ordinary and nothing else would refuse it.
    assert "hidden data stream" in res.json()["detail"]
    assert client.get(f"/api/scores/{score_id}").json()["path"] == "Inbox/Study.pdf"
    assert (library / "Inbox/Study.pdf").read_bytes() == FIXTURE
    assert not (library / "Inbox" / "evil").exists()
    assert [p.name for p in (library / "Inbox").iterdir()] == ["Study.pdf"]


@pytest.mark.parametrize("bad", ['a<b.pdf', 'a>b.pdf', 'a"b.pdf', "a|b.pdf", "a?b.pdf", "a*b.pdf"])
def test_the_other_characters_windows_will_not_take_are_refused(client, add_score, bad):
    """Refused up front rather than a 500 on Windows and an uncopyable name on Linux."""
    score_id = add_score("Inbox/Study.pdf")

    res = client.post(f"/api/scores/{score_id}/move", json={"filename": bad})

    assert res.status_code == 422, res.text
    # The segment rule's message: on ext4 (CI) nothing else would refuse these.
    assert "is not a usable file name" in res.json()["detail"]
    assert client.get(f"/api/scores/{score_id}").json()["path"] == "Inbox/Study.pdf"


def test_a_filesystem_refusing_a_move_is_a_422_not_a_500(
    client, library, add_score, monkeypatch
):
    """A filesystem refusing a move is a 422, at both calls: `dest.parent.mkdir` and the rename."""
    score_id = add_score("Inbox/Study.pdf")
    real_rename, real_mkdir = Path.rename, Path.mkdir

    def refuse(self, target):
        raise OSError(errno.EACCES, "Access is denied", str(self), str(target))

    def refuse_mkdir(self, *a, **kw):
        raise OSError(errno.ENAMETOOLONG, "File name too long")

    # The mkdir arm: the move never reaches the rename at all.
    monkeypatch.setattr(Path, "mkdir", refuse_mkdir)
    res = client.post(f"/api/scores/{score_id}/move", json={"folder": "Classical"})
    assert res.status_code == 422, res.text
    assert "would not accept that path" in res.json()["detail"]
    monkeypatch.setattr(Path, "mkdir", real_mkdir)
    assert (library / "Inbox/Study.pdf").read_bytes() == FIXTURE
    assert client.get(f"/api/scores/{score_id}").json()["path"] == "Inbox/Study.pdf"

    # The rename arm: the directory is made, and moving into it is refused.
    monkeypatch.setattr(Path, "rename", refuse)
    res = client.post(f"/api/scores/{score_id}/move", json={"folder": "Classical"})

    assert res.status_code == 422, res.text
    assert "would not accept that path" in res.json()["detail"]
    # Library-relative paths only: the answer doesn't show the host's layout.
    assert "Inbox/Study.pdf" in res.json()["detail"]
    assert str(library) not in res.json()["detail"]
    monkeypatch.setattr(Path, "rename", real_rename)
    # Nothing moved, and the score is still usable afterwards.
    assert (library / "Inbox/Study.pdf").read_bytes() == FIXTURE
    assert client.get(f"/api/scores/{score_id}").json()["path"] == "Inbox/Study.pdf"
    assert client.post(
        f"/api/scores/{score_id}/move", json={"folder": "Classical"}
    ).status_code == 200


def test_the_cross_device_fallback_cannot_overwrite_what_appeared_in_the_gap(
    client, library, add_score, monkeypatch
):
    """shutil.move overwrites, so the cross-device fallback answers only EXDEV; here the
    destination appears between the check and the rename."""
    score_id = add_score("Inbox/Study.pdf")
    (library / "Classical").mkdir()

    def appear_then_exdev(self, target):
        Path(target).write_bytes(b"somebody else's file")
        raise OSError(errno.EXDEV, "Invalid cross-device link")

    monkeypatch.setattr(Path, "rename", appear_then_exdev)
    res = client.post(f"/api/scores/{score_id}/move", json={"folder": "Classical"})

    assert res.status_code == 409, res.text
    assert (library / "Classical/Study.pdf").read_bytes() == b"somebody else's file"
    assert (library / "Inbox/Study.pdf").read_bytes() == FIXTURE
    assert client.get(f"/api/scores/{score_id}").json()["path"] == "Inbox/Study.pdf"


def test_a_score_can_be_renamed_to_a_different_capitalisation(client, library, add_score):
    """On NTFS "Toccata.pdf" and "toccata.pdf" are one file, so a case-only rename moves it onto
    itself."""
    score_id = add_score("Classical/Toccata.pdf")

    res = client.post(f"/api/scores/{score_id}/move", json={"filename": "toccata.pdf"})

    assert res.status_code == 200, res.text
    assert res.json()["score"]["path"] == "Classical/toccata.pdf"
    assert (library / "Classical/toccata.pdf").read_bytes() == FIXTURE
    assert client.get(f"/api/scores/{score_id}").json()["id"] == score_id


def test_a_folder_can_be_renamed_to_a_different_capitalisation(client, library, add_score):
    """The same for a folder, and its scores come with it."""
    score_id = add_score("Inbox/Study.pdf")

    # The preview passes the same check first.
    preview = client.post(
        "/api/library/folders/rename", json={"from_path": "Inbox", "to_path": "inbox"}
    )
    assert preview.status_code == 200, preview.text

    res = client.post(
        "/api/library/folders/rename",
        json={"from_path": "Inbox", "to_path": "inbox", "dry_run": False},
    )

    assert res.status_code == 200, res.text
    assert client.get(f"/api/scores/{score_id}").json()["path"] == "inbox/Study.pdf"
    assert (library / "inbox/Study.pdf").read_bytes() == FIXTURE
    assert paths(client) == {"inbox/Study.pdf"}


def test_renaming_a_folder_onto_a_different_folder_is_still_refused(client, library, add_score):
    """Asking the filesystem, not comparing lowercased strings, so a genuinely different folder
    still blocks."""
    add_score("Inbox/Study.pdf")
    keep = add_score("Archive/Old.pdf")

    res = client.post(
        "/api/library/folders/rename",
        json={"from_path": "Inbox", "to_path": "Archive", "dry_run": False},
    )

    assert res.status_code == 409, res.text
    assert "already exists" in res.json()["detail"]
    # Neither folder moved.
    assert paths(client) == {"Inbox/Study.pdf", "Archive/Old.pdf"}
    assert client.get(f"/api/scores/{keep}").json()["path"] == "Archive/Old.pdf"
    assert (library / "Archive/Old.pdf").read_bytes() == FIXTURE


def test_a_file_is_only_in_its_own_way_when_it_really_is_its_own_file(library):
    """_same_file asks the filesystem, not the path text."""
    (library / "a.pdf").write_bytes(b"one")
    (library / "b.pdf").write_bytes(b"two")

    assert library_ops._same_file(library / "a.pdf", library / "a.pdf") is True
    assert library_ops._same_file(library / "a.pdf", library / "b.pdf") is False
    # A missing file isn't "the same file".
    assert library_ops._same_file(library / "a.pdf", library / "gone.pdf") is False


# What a deleted score may still be asked for.


def test_a_deleted_score_refuses_every_write_that_means_working_on_it(
    client, library, add_score
):
    """Working on a deleted score is a 409 naming the fix (routes._common._live_score_row)."""
    score_id = add_score("Inbox/Study.pdf")
    client.delete(f"/api/scores/{score_id}")

    refused = {
        "patch": client.patch(f"/api/scores/{score_id}", json={"title": "Renamed"}),
        "practice on the score path": client.post(
            f"/api/scores/{score_id}/practice", json={"seconds": 600}
        ),
        "practice on the general path": client.post(
            "/api/practice/sessions", json={"seconds": 600, "score_id": score_id}
        ),
        "a goal about it": client.post(
            "/api/practice/goals",
            json={"scope": "score", "score_id": score_id, "target_days": 3},
        ),
        "transcribe": client.post(f"/api/scores/{score_id}/transcribe"),
        "save a transcription": client.put(
            f"/api/scores/{score_id}/transcription", json={"content": '\\title "x"\n.\n:4 0.1 |'}
        ),
        "throw a transcription away": client.delete(f"/api/scores/{score_id}/transcription"),
    }
    for what, res in refused.items():
        assert res.status_code == 409, f"{what}: {res.status_code} {res.text}"
        assert "in the trash" in res.json()["detail"], what

    assert client.get(f"/api/scores/{score_id}").json()["title"] == "Study"
    assert client.get(f"/api/scores/{score_id}/practice").json()["session_count"] == 0
    assert client.get("/api/practice/goals").json()["goals"] == []


def test_a_deleted_score_can_still_be_read_and_looked_at(client, library, add_score):
    """Reading stays allowed: the trash view is built from these, and you may look before
    destroying."""
    score_id = add_score("Inbox/Study.pdf")
    client.put(
        f"/api/scores/{score_id}/transcription", json={"content": '\\title "kept"\n.\n:4 0.1 |'}
    )
    client.post(f"/api/scores/{score_id}/practice", json={"seconds": 1200})
    client.delete(f"/api/scores/{score_id}")

    assert client.get(f"/api/scores/{score_id}").status_code == 200
    assert client.get(f"/api/scores/{score_id}/practice").json()["practice_seconds"] == 1200
    transcription = client.get(f"/api/scores/{score_id}/transcription")
    assert transcription.status_code == 200
    assert transcription.json()["content"] == '\\title "kept"\n.\n:4 0.1 |'
    served = client.get(f"/api/scores/{score_id}/file")
    assert served.status_code == 200
    assert served.content == FIXTURE


def test_a_deleted_score_still_counts_in_the_practice_figures_and_says_it_is_deleted(
    client, library, add_score
):
    """The hours stay counted and the piece named, with a `deleted` flag so clients don't link
    to it."""
    kept = add_score("Inbox/Kept.pdf", content=b"kept")
    doomed = add_score("Inbox/Doomed.pdf", content=b"doomed")
    client.post(f"/api/scores/{kept}/practice", json={"seconds": 600})
    client.post(f"/api/scores/{doomed}/practice", json={"seconds": 1800})
    client.delete(f"/api/scores/{doomed}")

    summary = client.get("/api/practice/summary").json()
    by_id = {row["id"]: row for row in summary["top_scores"]}
    assert by_id[doomed]["practice_seconds"] == 1800
    assert by_id[doomed]["deleted"] is True
    assert by_id[kept]["deleted"] is False
    # The totals still add up, which is why the row isn't dropped.
    assert summary["week_seconds"] == 2400
    assert sum(r["practice_seconds"] for r in summary["top_scores"]) == 2400

    history = client.get("/api/practice/history").json()
    by_score = {row["score_id"]: row for row in history["by_score"]}
    assert by_score[doomed]["seconds"] == 1800
    assert by_score[doomed]["deleted"] is True
    assert by_score[kept]["deleted"] is False

    # The sessions list names the score too.
    sessions = client.get("/api/practice/sessions").json()["sessions"]
    by_session = {s["score_id"]: s for s in sessions}
    assert by_session[doomed]["score_deleted"] is True
    assert by_session[doomed]["score_title"] is not None  # still named, still counted
    assert by_session[doomed]["seconds"] == 1800
    assert by_session[kept]["score_deleted"] is False
    # Not score_missing: the row is still there.
    assert by_session[doomed]["score_missing"] is False


def test_an_upload_is_not_held_against_a_change_and_the_scan_it_starts_is(
    client, library, add_score
):
    """An upload only creates a file at an unclaimed path, so a hold doesn't refuse it; its scan
    is declined."""
    with scanner.hold_library_still():
        res = client.post(
            "/api/upload?folder=Uploads",
            files={"file": ("new.pdf", b"%PDF-1.4 arriving mid-move", "application/pdf")},
        )
        assert res.status_code == 200, res.text
        assert res.json()["saved"].endswith("new.pdf")
        # The scan the upload asked for was declined.
        assert scanner.scan_status()["scanning"] is False

    assert (library / "Uploads/new.pdf").is_file()
    # Leaving the hold queues one follow-up scan; drain it so the next test isn't hit (#278).
    _wait_for_scan()


def test_a_score_that_is_not_in_the_trash_cannot_be_restored_or_destroyed(
    client, add_score
):
    score_id = add_score("Inbox/Study.pdf")

    assert client.post(f"/api/trash/{score_id}/restore").status_code == 404
    # Destroying only acts on something already deleted: always the second of two steps.
    assert client.delete(f"/api/trash/{score_id}").status_code == 404
    assert client.get(f"/api/scores/{score_id}").json()["deleted_at"] is None


def test_a_scan_left_running_by_one_test_does_not_leak_into_the_next(
    client, monkeypatch
):
    """First half of the #278 pin: leave a slow follow-up scan running on purpose."""
    entered = threading.Event()

    def slow_scan(acknowledge=None):
        entered.set()
        time.sleep(1.0)

    monkeypatch.setattr(scanner, "_scan", slow_scan)
    with scanner.hold_library_still():
        res = client.post(
            "/api/upload?folder=Uploads",
            files={"file": ("leaked.pdf", b"%PDF-1.4 leaked follow-up scan", "application/pdf")},
        )
        assert res.status_code == 200, res.text
    if not entered.wait(timeout=5.0):
        raise AssertionError("the follow-up scan this upload queued never started")
    assert scanner.scan_status()["scanning"] is True
    # Not drained, on purpose (#278).


def test_restore_after_a_leaked_scan_still_gets_a_404_not_a_409(client, add_score):
    """Second half: runs after the one above, and the autouse scanner fixture's reset makes it a
    404, not 409."""
    score_id = add_score("Inbox/Study.pdf")
    assert client.post(f"/api/trash/{score_id}/restore").status_code == 404


def test_a_score_in_the_trash_cannot_be_moved_back_out_by_a_move(client, library, add_score):
    """A move would take the trashed file out while the row stays deleted; only restore does
    that."""
    score_id = add_score("Inbox/Study.pdf")
    trashed = client.delete(f"/api/scores/{score_id}").json()

    previewed = client.post(
        f"/api/scores/{score_id}/move", json={"folder": "Classical", "dry_run": True}
    ).json()
    assert previewed["moves"][0]["status"] == "blocked"
    assert "in the trash" in previewed["moves"][0]["reason"]

    single = client.post(f"/api/scores/{score_id}/move", json={"folder": "Classical"})
    assert single.status_code == 409
    assert "in the trash" in single.json()["detail"]

    batch = client.post(
        "/api/library/move",
        json={"score_ids": [score_id], "folder": "Classical", "dry_run": False},
    )
    assert batch.status_code == 409
    assert "in the trash" in batch.json()["detail"]

    # Still in the trash, file and row.
    assert (library / trashed["trashed_to"]).is_file()
    assert not (library / "Classical/Study.pdf").exists()
    assert [s["id"] for s in client.get("/api/trash").json()] == [score_id]


def test_deleting_a_score_twice_is_refused_rather_than_moving_it_again(client, add_score):
    score_id = add_score("Inbox/Study.pdf")
    client.delete(f"/api/scores/{score_id}")

    res = client.delete(f"/api/scores/{score_id}")

    assert res.status_code == 409
    assert "already in the trash" in res.json()["detail"]


def test_destroying_a_score_from_the_trash_removes_the_file_and_the_row(
    client, library, add_score
):
    score_id = add_score("Inbox/Study.pdf")
    client.patch(f"/api/scores/{score_id}", json={"tags": ["dross"]})
    client.put(f"/api/scores/{score_id}/transcription", json={"content": '\\title "x"\n.\n:4 0.1 |'})
    logged = client.post(f"/api/scores/{score_id}/practice", json={"seconds": 1200}).json()
    trashed = client.delete(f"/api/scores/{score_id}").json()

    res = client.delete(f"/api/trash/{score_id}")
    assert res.status_code == 200, res.text
    body = res.json()

    # What it destroyed, counted before the delete ran.
    assert body["deleted"] == score_id
    assert body["file_deleted"] == trashed["trashed_to"]
    assert body["tags_destroyed"] == 1
    assert body["transcriptions_destroyed"] == 1
    # And what it kept.
    assert body["practice_sessions_kept"] == 1

    assert not (library / trashed["trashed_to"]).exists()
    assert client.get(f"/api/scores/{score_id}").status_code == 404
    assert client.get("/api/trash").json() == []
    # The session survives with no piece named (ON DELETE SET NULL).
    sessions = client.get("/api/practice/sessions").json()["sessions"]
    kept = [s for s in sessions if s["id"] == logged["session"]["id"]]
    assert len(kept) == 1
    assert kept[0]["seconds"] == 1200
    assert kept[0]["score_id"] is None


def _cache_a_thumb(client, score_id: int) -> Path:
    """Stand in for the scanner's render: the cache is keyed by the row's hash."""
    out = thumbs.thumb_path(client.get(f"/api/scores/{score_id}").json()["hash"])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(b"\x89PNG\r\n")
    return out


def test_destroying_a_score_removes_its_cached_thumbnail(client, add_score):
    score_id = add_score("Inbox/Study.pdf")
    thumb = _cache_a_thumb(client, score_id)
    client.delete(f"/api/scores/{score_id}")

    assert client.delete(f"/api/trash/{score_id}").status_code == 200

    assert not thumb.exists()


def test_destroying_one_copy_keeps_the_thumbnail_the_other_copy_shares(client, add_score):
    doomed = add_score("Inbox/Study.pdf")
    kept = add_score("Copies/Study.pdf")
    thumb = _cache_a_thumb(client, doomed)
    client.delete(f"/api/scores/{doomed}")

    assert client.delete(f"/api/trash/{doomed}").status_code == 200

    assert thumb.exists()
    assert client.get(f"/api/scores/{kept}/thumb").status_code == 200


def test_a_hash_shaped_like_a_path_names_no_thumbnail(client, add_score, tmp_path):
    """A row's hash only names a file in the thumbnail cache, even one an older import let
    through."""
    outside = tmp_path / "outside.png"
    outside.write_bytes(b"\x89PNG\r\n")
    score_id = add_score("Inbox/Study.pdf")
    conn = db.connect()
    conn.execute("UPDATE scores SET hash = ? WHERE id = ?", (str(outside)[:-4], score_id))
    conn.commit()

    assert client.get(f"/api/scores/{score_id}/thumb").status_code == 404
    client.delete(f"/api/scores/{score_id}")
    assert client.delete(f"/api/trash/{score_id}").status_code == 200
    assert outside.exists()


def test_deleting_is_refused_while_a_scan_is_running(client, library, add_score, monkeypatch):
    score_id = add_score("Inbox/Study.pdf")
    monkeypatch.setitem(scanner._state, "scanning", True)

    res = client.delete(f"/api/scores/{score_id}")

    assert res.status_code == 409
    assert (library / "Inbox/Study.pdf").is_file()
    assert client.get(f"/api/scores/{score_id}").json()["deleted_at"] is None


# Trashing several at once: one request, a line per score.


def test_trashing_several_scores_answers_with_one_receipt_per_score(client, library, add_score):
    one = add_score("Inbox/One.pdf", content=b"one")
    two = add_score("Inbox/Two.pdf", content=b"two")
    client.patch(f"/api/scores/{two}", json={"tags": ["kept"]})

    res = client.post("/api/library/trash", json={"score_ids": [one, two]})

    assert res.status_code == 200, res.text
    body = res.json()
    assert (body["trashed"], body["failed"]) == (2, 0)
    assert [(r["score_id"], r["status"]) for r in body["results"]] == [
        (one, "trashed"),
        (two, "trashed"),
    ]
    # Each receipt is the one the single delete gives.
    receipt = body["results"][1]["receipt"]
    assert receipt["deleted"] == two
    assert receipt["deleted_from"] == "Inbox/Two.pdf"
    assert receipt["tags_kept"] == 1
    assert (library / receipt["trashed_to"]).is_file()
    assert paths(client) == set()
    assert {s["id"] for s in client.get("/api/trash").json()} == {one, two}


def test_one_score_failing_leaves_the_others_trashed_and_a_retry_finishes_the_job(
    client, library, add_score
):
    """A problem part way keeps and reports what already happened; resending leaves only the
    one that didn't go."""
    first = add_score("Inbox/One.pdf", content=b"one")
    blocked = add_score("Inbox/Two.pdf", content=b"two")
    last = add_score("Inbox/Three.pdf", content=b"three")
    # A plain file where the score's trash folder has to go: the move fails.
    (library / scanner.TRASH_DIR_NAME).mkdir()
    (library / scanner.TRASH_DIR_NAME / str(blocked)).write_bytes(b"in the way")

    body = client.post("/api/library/trash", json={"score_ids": [first, blocked, last]}).json()

    assert [(r["score_id"], r["status"]) for r in body["results"]] == [
        (first, "trashed"),
        (blocked, "failed"),
        (last, "trashed"),
    ]
    assert (body["trashed"], body["failed"]) == (2, 1)
    failure = body["results"][1]
    assert failure["title"] == "Two"
    assert failure["reason"]
    assert failure["receipt"] is None
    # The failed one is untouched, file and row.
    assert (library / "Inbox/Two.pdf").read_bytes() == b"two"
    assert paths(client) == {"Inbox/Two.pdf"}

    (library / scanner.TRASH_DIR_NAME / str(blocked)).unlink()
    retry = client.post("/api/library/trash", json={"score_ids": [first, blocked, last]}).json()

    assert [(r["score_id"], r["status"]) for r in retry["results"]] == [
        (first, "already_in_trash"),
        (blocked, "trashed"),
        (last, "already_in_trash"),
    ]
    assert (retry["trashed"], retry["failed"]) == (1, 0)
    assert paths(client) == set()


def test_trashing_several_names_an_id_that_is_not_there_and_counts_a_repeat_once(
    client, add_score
):
    score_id = add_score("Inbox/One.pdf")

    body = client.post(
        "/api/library/trash", json={"score_ids": [score_id, 999999, score_id]}
    ).json()

    assert [(r["score_id"], r["status"], r["title"]) for r in body["results"]] == [
        (score_id, "trashed", "One"),
        (999999, "not_found", None),
    ]
    assert (body["trashed"], body["failed"]) == (1, 0)


def test_trashing_several_is_refused_whole_while_a_scan_is_running(
    client, library, add_score, monkeypatch
):
    one = add_score("Inbox/One.pdf", content=b"one")
    two = add_score("Inbox/Two.pdf", content=b"two")
    monkeypatch.setitem(scanner._state, "scanning", True)

    res = client.post("/api/library/trash", json={"score_ids": [one, two]})

    assert res.status_code == 409
    assert paths(client) == {"Inbox/One.pdf", "Inbox/Two.pdf"}
    assert (library / "Inbox/One.pdf").is_file()


def test_trashing_several_needs_at_least_one_id(client):
    assert client.post("/api/library/trash", json={"score_ids": []}).status_code == 422


@pytest.mark.parametrize("bad", [2**64, api_models.SQLITE_MAX_INTEGER + 1, 0, -1, True, "3"])
def test_an_id_no_row_can_have_refuses_the_batch_before_anything_moves(
    client, library, add_score, bad
):
    """Checked up front: an id SQLite can't hold would otherwise stop the batch after others
    were trashed."""
    score_id = add_score("Inbox/One.pdf")

    res = client.post("/api/library/trash", json={"score_ids": [score_id, bad]})

    assert res.status_code == 422, res.text
    assert paths(client) == {"Inbox/One.pdf"}
    assert (library / "Inbox/One.pdf").is_file()


def test_a_database_failure_on_one_score_is_that_scores_line_and_leaves_its_file(
    client, library, add_score, monkeypatch
):
    one = add_score("Inbox/One.pdf", content=b"one")
    failing = add_score("Inbox/Two.pdf", content=b"two")
    three = add_score("Inbox/Three.pdf", content=b"three")
    real_shrink = scanner.record_deliberate_shrink
    calls = []

    def full_on_the_second(conn):
        calls.append(1)
        if len(calls) == 2:
            raise sqlite3.OperationalError("database or disk is full")
        return real_shrink(conn)

    monkeypatch.setattr(scanner, "record_deliberate_shrink", full_on_the_second)

    res = client.post("/api/library/trash", json={"score_ids": [one, failing, three]})

    assert res.status_code == 200, res.text
    body = res.json()
    assert [(r["score_id"], r["status"]) for r in body["results"]] == [
        (one, "trashed"),
        (failing, "failed"),
        (three, "trashed"),
    ]
    assert "disk is full" in body["results"][1]["reason"]
    # Its row was rolled back, so its file went back to the path the row names.
    assert (library / "Inbox/Two.pdf").read_bytes() == b"two"
    assert paths(client) == {"Inbox/Two.pdf"}
    assert not (library / scanner.TRASH_DIR_NAME / str(failing)).exists()


class _CommitFails:
    """A connection whose commit fails, the way a full disk makes it fail."""

    def __init__(self, conn):
        self._conn = conn

    def __getattr__(self, name):
        return getattr(self._conn, name)

    def commit(self):
        raise sqlite3.OperationalError("database or disk is full")


def _fail_write_tx(monkeypatch, nth: int, at: str) -> list:
    """Make the nth write transaction from now raise at "begin" (a lock held past its timeout) or at
    "commit" (a full disk); the rest are real. Returns the list the calls are counted in."""
    real = library_routes.write_tx
    calls = []

    @contextmanager
    def stand_in():
        calls.append(1)
        if len(calls) != nth:
            with real() as conn:
                yield conn
            return
        if at == "begin":
            raise sqlite3.OperationalError("database is locked")
        conn = db.connect()
        conn.execute("BEGIN IMMEDIATE")
        try:
            wrapped = _CommitFails(conn)
            yield wrapped
            # Through the wrapper, so the commit raises wherever it happens.
            wrapped.commit()
        except Exception:
            conn.rollback()
            raise

    monkeypatch.setattr(library_routes, "write_tx", stand_in)
    return calls


def test_a_commit_that_fails_after_the_move_puts_the_file_back(
    client, library, add_score, monkeypatch
):
    one = add_score("Inbox/One.pdf", content=b"one")
    full = add_score("Inbox/Two.pdf", content=b"two")
    _fail_write_tx(monkeypatch, 2, at="commit")

    body = client.post("/api/library/trash", json={"score_ids": [one, full]}).json()

    assert [(r["score_id"], r["status"]) for r in body["results"]] == [
        (one, "trashed"),
        (full, "failed"),
    ]
    assert "disk is full" in body["results"][1]["reason"]
    assert (library / "Inbox/Two.pdf").read_bytes() == b"two"
    assert not (library / scanner.TRASH_DIR_NAME / str(full)).exists()
    row = client.get(f"/api/scores/{full}").json()
    assert (row["path"], row["deleted_at"]) == ("Inbox/Two.pdf", None)

    # So a retry trashes the file too, rather than a row with nothing behind it.
    retry = client.post("/api/library/trash", json={"score_ids": [full]}).json()
    assert retry["results"][0]["status"] == "trashed"
    assert retry["results"][0]["receipt"]["file_moved"] is True


def test_a_file_that_could_not_be_put_back_is_named_where_it_now_is(
    client, library, add_score, monkeypatch
):
    score_id = add_score("Inbox/Two.pdf", content=b"two")
    _fail_write_tx(monkeypatch, 1, at="commit")
    real_move = library_ops._move_file_on_disk
    moves = []

    def only_the_first(src, dest):
        moves.append(dest)
        if len(moves) > 1:
            raise OSError(errno.EACCES, "Permission denied")
        real_move(src, dest)

    monkeypatch.setattr(library_ops, "_move_file_on_disk", only_the_first)

    body = client.post("/api/library/trash", json={"score_ids": [score_id]}).json()

    [line] = body["results"]
    trash_rel = f"{scanner.TRASH_DIR_NAME}/{score_id}/Two.pdf"
    assert line["status"] == "failed"
    assert "disk is full" in line["reason"]
    assert trash_rel in line["reason"]
    assert "Inbox/Two.pdf" in line["reason"]
    assert (library / trash_rel).read_bytes() == b"two"


def test_a_single_delete_that_strands_its_file_says_where_it_is(
    client, library, add_score, monkeypatch
):
    score_id = add_score("Inbox/Two.pdf", content=b"two")
    _fail_write_tx(monkeypatch, 1, at="commit")
    real_move = library_ops._move_file_on_disk
    moves = []

    def only_the_first(src, dest):
        moves.append(dest)
        if len(moves) > 1:
            raise OSError(errno.EACCES, "Permission denied")
        real_move(src, dest)

    monkeypatch.setattr(library_ops, "_move_file_on_disk", only_the_first)

    res = client.delete(f"/api/scores/{score_id}")

    trash_rel = f"{scanner.TRASH_DIR_NAME}/{score_id}/Two.pdf"
    assert res.status_code == 500
    detail = res.json()["detail"]
    assert "disk is full" in detail
    assert trash_rel in detail and "Inbox/Two.pdf" in detail
    assert (library / trash_rel).read_bytes() == b"two"


def test_a_failed_delete_puts_the_file_back_across_filesystems(
    client, library, add_score, monkeypatch
):
    """The trash can be on another filesystem (a bind mount in the library), where a plain
    rename back is refused."""
    score_id = add_score("Inbox/Two.pdf", content=b"two")

    def cross_device(self, target):
        raise OSError(errno.EXDEV, "Invalid cross-device link")

    monkeypatch.setattr(Path, "rename", cross_device)
    _fail_write_tx(monkeypatch, 1, at="commit")

    body = client.post("/api/library/trash", json={"score_ids": [score_id]}).json()

    assert body["results"][0]["status"] == "failed"
    assert (library / "Inbox/Two.pdf").read_bytes() == b"two"
    # And no empty per-score folder is left in the trash.
    assert not (library / scanner.TRASH_DIR_NAME / str(score_id)).exists()


def test_a_database_locked_past_its_timeout_stops_the_batch_rather_than_waiting_per_score(
    client, library, add_score, monkeypatch
):
    one = add_score("Inbox/One.pdf", content=b"one")
    two = add_score("Inbox/Two.pdf", content=b"two")
    three = add_score("Inbox/Three.pdf", content=b"three")
    calls = _fail_write_tx(monkeypatch, 2, at="begin")

    body = client.post("/api/library/trash", json={"score_ids": [one, two, three]}).json()

    assert [(r["score_id"], r["status"]) for r in body["results"]] == [
        (one, "trashed"),
        (two, "failed"),
        (three, "failed"),
    ]
    assert "locked" in body["results"][1]["reason"]
    assert "not tried" in body["results"][2]["reason"]
    # The third never waited on the lock.
    assert len(calls) == 2
    assert paths(client) == {"Inbox/Two.pdf", "Inbox/Three.pdf"}


def test_move_delete_and_restore_all_move_the_file_through_one_function(
    client, library, add_score, monkeypatch
):
    """Move, trash and restore all go through library_ops._move_file_on_disk; no route holds its
    own binding."""
    score_id = add_score("Inbox/Study.pdf")
    real_move = library_ops._move_file_on_disk
    moved_to = []

    def recording_move(src, dest):
        moved_to.append(dest.relative_to(library).as_posix())
        real_move(src, dest)

    monkeypatch.setattr(library_ops, "_move_file_on_disk", recording_move)

    assert client.post(
        f"/api/scores/{score_id}/move", json={"folder": "Classical"}
    ).status_code == 200
    assert client.delete(f"/api/scores/{score_id}").status_code == 200
    assert client.post(f"/api/trash/{score_id}/restore").status_code == 200

    assert len(moved_to) == 3
    assert moved_to[0] == "Classical/Study.pdf"
    assert moved_to[1].startswith(".fermata-trash/")
    assert moved_to[2] == "Classical/Study.pdf"
    assert (library / "Classical/Study.pdf").is_file()
