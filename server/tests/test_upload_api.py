"""Where POST /api/upload may write (the same validator as a move's destination), and
that a replace is all or nothing."""

import errno
import os
import shutil
import sys
import threading
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fermata import api, library_ops, scanner, thumbs
from fermata.routes import library as library_routes


@pytest.fixture
def library(app_env, tmp_path, monkeypatch):
    root = tmp_path / "library"
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", root)
    monkeypatch.setattr(scanner, "LIBRARY_DIR", root)
    monkeypatch.setattr(thumbs, "CACHE_DIR", tmp_path / "config" / "cache")
    return root


@pytest.fixture
def client(library, monkeypatch):
    # The scan an upload starts is not what these tests are about.
    monkeypatch.setattr(scanner, "start_scan", lambda *a, **k: True)
    app = FastAPI()
    app.include_router(api.router)
    return TestClient(app)


def _upload(client, *, folder="Uploads", name="study.gp", content=b"score bytes", replace=False):
    return client.post(
        "/api/upload",
        params={"folder": folder, "replace": "true" if replace else "false"},
        files={"file": (name, content, "application/octet-stream")},
    )


def _everything_under(path):
    return sorted(p.relative_to(path).as_posix() for p in path.rglob("*"))


@pytest.mark.parametrize(
    "folder",
    [
        ".fermata-trash",
        ".fermata-trash/Inbox",
        # The trash folder on a case-insensitive filesystem.
        ".Fermata-Trash",
        # Refused rather than rewritten: dropping a ".." or a leading "/" would
        # save the file somewhere other than where it was asked to go.
        "../../etc",
        "Inbox/../Elsewhere",
        "..",
        "/etc",
        "C:/Users",
        "Inbox\x07",
        "In\nbox",
        "Inbox:stream",
        "What?",
        "Music.",
        "Music ",
        "CON",
        "Scores/nul.d",
        "LPT1",
        "CONIN$",
        # Longer than a filesystem stores.
        "a" * 300,
    ],
)
def test_a_folder_a_move_would_refuse_is_refused_and_nothing_is_written(client, library, folder):
    res = _upload(client, folder=folder)

    assert res.status_code == 422, res.text
    assert _everything_under(library) == []


def _folder_reaching(library, size: int) -> str:
    """Folder names under the per-name limit whose path, with the library
    folder's own, comes to `size` bytes, wherever the test library sits."""
    folder = []
    remaining = size - len(str(library).encode())
    while remaining > 0:
        segment = min(250, remaining - 1) if remaining > 1 else 1
        folder.append("b" * segment)
        remaining -= segment + 1
    return "/".join(folder)


@pytest.mark.parametrize(
    "room",
    [
        # Past PATH_MAX before any file name.
        -50,
        # Room for "study.gp", but not for the temporary file beside it.
        len("/study.gp") + 5,
    ],
)
def test_a_folder_too_deep_for_the_upload_is_refused_and_nothing_is_written(
    client, library, room
):
    folder = _folder_reaching(library, library_ops.PATH_MAX_BYTES - room)

    res = _upload(client, folder=folder)

    assert res.status_code == 422, res.text
    assert "too deep" in res.json()["detail"]
    assert _everything_under(library) == []


def test_an_upload_whose_write_fails_takes_away_the_folders_it_made(
    client, library, monkeypatch
):
    def disk_full(src, dest, *, replacing):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(library_routes, "_write_upload", disk_full)
    (library / "Existing").mkdir()

    res = _upload(client, folder="Existing/New/Deeper")

    assert res.status_code == 422, res.text
    assert _everything_under(library) == ["Existing"]


def test_an_upload_into_a_long_existing_folder_is_saved(client, library, monkeypatch):
    """A name over the new-name limit that the library already holds (here the
    limit is lowered, since ext4 cannot hold one over 255 bytes)."""
    monkeypatch.setattr(library_ops, "MAX_SEGMENT_BYTES", 60)
    folder = "\u6f22" * 30
    (library / folder).mkdir()

    res = _upload(client, folder=folder)

    assert res.status_code == 200, res.text
    assert (library / folder / "study.gp").read_bytes() == b"score bytes"


def test_an_upload_into_a_new_folder_near_path_max_fits_its_real_name(client, library):
    """Room is kept for the name being written, not for the longest one."""
    folder = _folder_reaching(library, library_ops.PATH_MAX_BYTES - 60)
    assert len(str(library / folder).encode()) + 1 + library_ops.MAX_SEGMENT_BYTES >= 4096

    res = _upload(client, folder=folder)

    assert res.status_code == 200, res.text
    assert (library / folder / "study.gp").read_bytes() == b"score bytes"


def test_an_upload_onto_a_link_that_leads_nowhere_is_refused(client, library):
    (library / "Inbox").mkdir()
    (library / "Inbox" / "study.gp").symlink_to(library / "Elsewhere" / "study.gp")

    res = _upload(client, folder="Inbox", replace=True)

    assert res.status_code == 409, res.text
    assert "not there" in res.json()["detail"]
    assert not (library / "Elsewhere").exists()


def test_an_upload_through_a_symlink_to_the_trash_is_refused(client, library):
    trash = library / scanner.TRASH_DIR_NAME
    trash.mkdir()
    (library / "Bin").symlink_to(trash, target_is_directory=True)

    res = _upload(client, folder="Bin/Inbox")

    assert res.status_code == 422, res.text
    assert "Fermata's trash folder" in res.json()["detail"]
    assert list(trash.iterdir()) == []


@pytest.mark.parametrize(
    "link_to, folder",
    [
        # A numbered folder a restore or a purge has since tidied away.
        (f"{scanner.TRASH_DIR_NAME}/99", "Bin/Inbox"),
        # The trash before anything was ever deleted.
        (scanner.TRASH_DIR_NAME, "Bin"),
    ],
)
def test_an_upload_through_a_dangling_link_into_the_trash_is_refused(
    client, library, link_to, folder
):
    if "/" in link_to:
        (library / scanner.TRASH_DIR_NAME).mkdir()
    (library / "Bin").symlink_to(library / link_to, target_is_directory=True)

    res = _upload(client, folder=folder)

    assert res.status_code == 422, res.text
    assert "Fermata's trash folder" in res.json()["detail"]
    assert not (library / link_to).exists()


def test_an_upload_onto_a_file_link_into_the_trash_is_refused(client, library):
    trash = library / scanner.TRASH_DIR_NAME / "12"
    trash.mkdir(parents=True)
    (library / "Inbox").mkdir()
    (library / "Inbox" / "study.gp").symlink_to(trash / "study.gp")

    res = _upload(client, folder="Inbox", replace=True)

    assert res.status_code == 422, res.text
    assert "Fermata's trash folder" in res.json()["detail"]
    assert list(trash.iterdir()) == []


@pytest.mark.parametrize(
    "name",
    ["CON.gp", "nul.pdf", "Com3.musicxml", "a:b.gp", "trailing.gp.", "a|b.gp", "a" * 300 + ".gp"],
)
def test_a_file_name_a_move_would_refuse_is_refused(client, library, name):
    res = _upload(client, name=name)

    assert res.status_code == 422, res.text
    assert _everything_under(library) == []


@pytest.mark.parametrize("name", [b"bad\x01name.gp", b"tab\tname.gp"])
def test_a_file_name_with_a_control_character_is_refused(client, library, name):
    """Built by hand: HTTP clients percent-encode these, but nothing has to."""
    boundary = b"fermata-test-boundary"
    body = (
        b"--" + boundary + b"\r\n"
        b'Content-Disposition: form-data; name="file"; filename="' + name + b'"\r\n'
        b"Content-Type: application/octet-stream\r\n\r\n"
        b"score bytes\r\n"
        b"--" + boundary + b"--\r\n"
    )
    res = client.post(
        "/api/upload?folder=Uploads",
        content=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary.decode()}"},
    )

    assert res.status_code == 422, res.text
    assert "not a usable file name" in res.json()["detail"]
    assert _everything_under(library) == []


def test_an_unsupported_type_keeps_its_own_message(client, library):
    res = _upload(client, name="notes.txt")

    assert res.status_code == 422
    assert "unsupported file type" in res.json()["detail"]


@pytest.mark.parametrize(
    "folder, name, saved",
    [
        ("Uploads", "study.gp", "Uploads/study.gp"),
        ("Collection/Series", "Sample score.pdf", "Collection/Series/Sample score.pdf"),
        ("", "root.gp", "root.gp"),
        ("Inbox/", "trailing slash.gp", "Inbox/trailing slash.gp"),
        # A client that sends the full path the file had on its own machine.
        ("Uploads", "C:\\Users\\me\\Desktop\\desk.gp", "Uploads/desk.gp"),
        ("Uploads", "/home/me/home.gp", "Uploads/home.gp"),
        # Only the whole name is a device; containing one is fine.
        ("Consort", "Nullify.gp", "Consort/Nullify.gp"),
    ],
)
def test_ordinary_uploads_still_land_where_they_were_asked_to(client, library, folder, name, saved):
    res = _upload(client, folder=folder, name=name)

    assert res.status_code == 200, res.text
    assert res.json() == {"saved": saved, "replaced": False}
    assert (library / saved).read_bytes() == b"score bytes"


@pytest.mark.skipif(sys.platform == "win32", reason="needs symlinks")
def test_a_folder_that_leads_out_of_the_library_through_a_symlink_is_refused(
    client, library, tmp_path
):
    outside = tmp_path / "outside"
    outside.mkdir()
    (library / "Shortcut").symlink_to(outside, target_is_directory=True)

    res = _upload(client, folder="Shortcut")

    assert res.status_code == 422, res.text
    assert "outside your library" in res.json()["detail"]
    assert list(outside.iterdir()) == []


@pytest.mark.skipif(sys.platform == "win32", reason="needs symlinks")
def test_a_replace_through_a_symlinked_file_out_of_the_library_is_refused(
    client, library, tmp_path
):
    outside = tmp_path / "elsewhere.gp"
    outside.write_bytes(b"not part of the library")
    (library / "Uploads").mkdir()
    (library / "Uploads" / "study.gp").symlink_to(outside)

    res = _upload(client, replace=True)

    assert res.status_code == 422, res.text
    assert outside.read_bytes() == b"not part of the library"


@pytest.mark.skipif(sys.platform == "win32", reason="needs symlinks")
def test_a_symlink_that_stays_inside_the_library_is_fine(client, library):
    (library / "Real").mkdir()
    (library / "Alias").symlink_to(library / "Real", target_is_directory=True)

    res = _upload(client, folder="Alias")

    assert res.status_code == 200, res.text
    assert (library / "Real" / "study.gp").read_bytes() == b"score bytes"


@pytest.mark.skipif(sys.platform == "win32", reason="needs symlinks")
def test_the_path_written_is_the_path_that_was_checked(client, library, tmp_path, monkeypatch):
    """Resolved once: the symlink is pointed out of the library straight after the
    check, so a write that resolved again would land outside."""
    (library / "Real").mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    alias = library / "Alias"
    alias.symlink_to(library / "Real", target_is_directory=True)
    check = library_ops._resolve_and_check

    def _check_then_retarget(rel):
        result = check(rel)
        alias.unlink()
        alias.symlink_to(outside, target_is_directory=True)
        return result

    monkeypatch.setattr(library_ops, "_resolve_and_check", _check_then_retarget)

    assert _upload(client, folder="Alias").status_code == 200

    assert list(outside.iterdir()) == []
    assert (library / "Real" / "study.gp").read_bytes() == b"score bytes"


# --- replacing is all or nothing ---------------------------------------------


@pytest.fixture
def original(client, library):
    assert _upload(client, content=b"the original score").status_code == 200
    return library / "Uploads" / "study.gp"


def test_a_replace_that_fails_partway_leaves_the_original_whole(
    client, library, original, monkeypatch
):
    def _disk_fills_up(src, dst, *args, **kwargs):
        dst.write(b"half of the new")
        dst.flush()
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(shutil, "copyfileobj", _disk_fills_up)

    res = _upload(client, content=b"the new score, in full", replace=True)

    assert res.status_code == 422
    assert "No space left on device" in res.json()["detail"]
    assert original.read_bytes() == b"the original score"
    # And the partial temporary file is gone, not left beside it.
    assert _everything_under(library) == ["Uploads", "Uploads/study.gp"]


def test_a_fresh_upload_that_fails_partway_leaves_nothing_behind(client, library, monkeypatch):
    def _fails(src, dst, *args, **kwargs):
        dst.write(b"partial")
        raise OSError(errno.EIO, "Input/output error")

    monkeypatch.setattr(shutil, "copyfileobj", _fails)

    res = _upload(client)

    assert res.status_code == 422
    # Not even the folder it made for the file.
    assert _everything_under(library) == []


def test_a_successful_replace_swaps_the_whole_file(client, library, original):
    res = _upload(client, content=b"the new score, in full", replace=True)

    assert res.status_code == 200, res.text
    assert res.json() == {"saved": "Uploads/study.gp", "replaced": True}
    assert original.read_bytes() == b"the new score, in full"
    assert _everything_under(library) == ["Uploads", "Uploads/study.gp"]


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permission bits")
def test_a_replace_keeps_the_files_permissions(client, library, original):
    original.chmod(0o640)

    assert _upload(client, content=b"new", replace=True).status_code == 200

    assert original.stat().st_mode & 0o777 == 0o640


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permission bits")
def test_a_replace_does_not_carry_setuid_or_setgid_over(client, library, original, monkeypatch):
    # Without chown, which on Linux would clear both bits by itself and hide
    # what chmod copied - as on a host without it.
    monkeypatch.delattr(os, "chown")
    original.chmod(0o6750)

    assert _upload(client, content=b"new", replace=True).status_code == 200

    assert original.stat().st_mode & 0o7777 == 0o750


@pytest.mark.skipif(
    sys.platform == "win32" or os.geteuid() == 0, reason="root may write a read-only file"
)
def test_a_read_only_file_is_not_replaced(client, library, original):
    original.chmod(0o444)

    res = _upload(client, content=b"new", replace=True)

    assert res.status_code == 422
    assert "read-only" in res.json()["detail"]
    assert original.read_bytes() == b"the original score"
    assert original.stat().st_mode & 0o777 == 0o444


@pytest.mark.skipif(sys.platform == "win32", reason="needs symlinks")
def test_a_replace_through_a_symlink_in_the_library_writes_to_its_target(client, library):
    (library / "Real").mkdir()
    real = library / "Real" / "study.gp"
    real.write_bytes(b"the original score")
    (library / "Uploads").mkdir()
    link = library / "Uploads" / "study.gp"
    link.symlink_to(real)

    res = _upload(client, content=b"the new score", replace=True)

    assert res.status_code == 200, res.text
    assert res.json() == {"saved": "Uploads/study.gp", "replaced": True}
    assert link.is_symlink()
    assert real.read_bytes() == b"the new score"
    assert sorted(p.name for p in (library / "Real").iterdir()) == ["study.gp"]


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permission bits")
def test_a_new_upload_is_readable_by_others_sharing_the_library(client, library):
    """The temporary file must not keep a private 0600 into the library."""
    previous = os.umask(0o022)
    try:
        assert _upload(client).status_code == 200
    finally:
        os.umask(previous)

    assert (library / "Uploads" / "study.gp").stat().st_mode & 0o777 == 0o644


def test_a_folder_that_is_a_file_is_a_refusal_not_a_crash(client, library):
    (library / "Uploads").write_bytes(b"a file, not a folder")

    res = _upload(client)

    assert res.status_code == 422
    assert (library / "Uploads").read_bytes() == b"a file, not a folder"


# --- what a crash leaves behind ----------------------------------------------


def _leftover(path, age_seconds):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"half an upload")
    then = time.time() - age_seconds
    os.utime(path, (then, then))
    return path


def test_old_unfinished_upload_files_are_swept_and_nothing_else(library):
    stale = _leftover(library / "Uploads" / ".fermata-upload-0123456789abcdef.part", 3600)
    deep = _leftover(library / "A" / "B" / ".fermata-upload-fedcba9876543210.part", 3600)
    # An upload still being written keeps its file's time recent.
    live = _leftover(library / "Uploads" / ".fermata-upload-aaaaaaaaaaaaaaaa.part", 5)
    score = _leftover(library / "Uploads" / "study.gp", 3600)
    other = _leftover(library / "Uploads" / "notes.part", 3600)

    assert library_ops.sweep_stale_upload_files(library) == 2

    assert not stale.exists() and not deep.exists()
    assert live.exists() and score.exists() and other.exists()


@pytest.mark.parametrize(
    "name",
    [
        ".fermata-upload-notes.part",
        ".fermata-upload-0123456789ABCDEF.part",
        ".fermata-upload-0123456789abcde.part",
        ".fermata-upload-0123456789abcdef0.part",
        ".fermata-upload-0123456789abcdef.part.pdf",
    ],
)
def test_the_sweep_leaves_a_look_alike_of_someone_elses_alone(library, name):
    """Only the exact name an upload generates is Fermata's to delete."""
    lookalike = _leftover(library / "Uploads" / name, 3600)

    assert library_ops.sweep_stale_upload_files(library) == 0
    assert lookalike.exists()


@pytest.mark.skipif(sys.platform == "win32", reason="needs symlinks")
def test_the_sweep_does_not_follow_a_symlink_out_of_the_library(library, tmp_path):
    outside = tmp_path / "outside"
    kept = _leftover(outside / ".fermata-upload-0123456789abcdef.part", 3600)
    (library / "Shortcut").symlink_to(outside, target_is_directory=True)

    assert library_ops.sweep_stale_upload_files(library) == 0
    assert kept.exists()


@pytest.mark.skipif(sys.platform == "win32", reason="needs symlinks")
def test_the_sweep_leaves_a_symlink_with_a_temporary_name_alone(library):
    """Only a regular file is ever one of Fermata's own temporary files."""
    target = _leftover(library / "Real" / "study.gp", 3600)
    link = library / "Uploads" / ".fermata-upload-0123456789abcdef.part"
    link.parent.mkdir()
    link.symlink_to(target)
    then = time.time() - 3600
    os.utime(link, (then, then), follow_symlinks=False)

    assert library_ops.sweep_stale_upload_files(library) == 0
    assert link.is_symlink()
    assert target.read_bytes() == b"half an upload"


def test_startup_sweeps_unfinished_upload_files(library, monkeypatch):
    from fermata import main

    stale = _leftover(library / "Uploads" / ".fermata-upload-0123456789abcdef.part", 3600)
    monkeypatch.setattr(main.scanner, "start_scan", lambda: False)
    monkeypatch.setattr(sys, "argv", ["uvicorn", "fermata.main:app", "--no-proxy-headers"])

    with TestClient(main.app):
        main.app.state.upload_sweep.join(timeout=10)

    assert not stale.exists()


def test_startup_does_not_wait_for_the_sweep(library, monkeypatch):
    """The sweep walks the whole library, which on a network mount is slow."""
    from fermata import main

    release = threading.Event()
    monkeypatch.setattr(main, "sweep_stale_upload_files", lambda root: release.wait(30))
    monkeypatch.setattr(main.scanner, "start_scan", lambda: False)
    monkeypatch.setattr(sys, "argv", ["uvicorn", "fermata.main:app", "--no-proxy-headers"])

    try:
        with TestClient(main.app) as client:
            assert client.get("/api/health").status_code == 200
            assert main.app.state.upload_sweep.is_alive()
    finally:
        release.set()
        main.app.state.upload_sweep.join(timeout=10)
