"""How conftest finds the real-library fixtures: by content, never by path."""

import hashlib
import re

import pytest

import conftest


@pytest.fixture
def fake_library(tmp_path, monkeypatch):
    """A throwaway library holding one fixture under an unrelated name and folder, with
    conftest's table and index pointed at it."""
    data = b"%PDF-1.7 a score that only its bytes identify\n"
    root = tmp_path / "library"
    (root / "Some Folder" / "Deeper").mkdir(parents=True)
    target = root / "Some Folder" / "Deeper" / "renamed by its owner.pdf"
    target.write_bytes(data)
    monkeypatch.setattr(conftest, "_FIXTURE_DIGESTS", {
        "score_a": (len(data), hashlib.sha256(data).hexdigest()),
    })
    monkeypatch.setattr(conftest, "_library_indexes", {})
    monkeypatch.setenv("FERMATA_TEST_LIBRARY", str(root))
    return root, target, data


def test_a_fixture_is_found_by_its_content_wherever_it_sits(fake_library):
    _root, target, _data = fake_library
    assert conftest._fixture_path("score_a") == target


def test_a_file_of_the_same_size_but_other_content_is_not_the_fixture(fake_library):
    _root, target, data = fake_library
    target.write_bytes(bytes(reversed(data)))
    assert conftest._fixture_path("score_a") is None


def test_the_library_is_hashed_once_per_root(fake_library):
    root, target, _data = fake_library
    assert conftest._fixture_path("score_a") == target
    target.unlink()
    # The cached index still answers; a fresh walk would have found nothing.
    assert conftest._fixture_path("score_a") == target
    assert list(conftest._library_indexes) == [root]


def test_the_committed_table_holds_only_sizes_and_digests():
    """The table is published with the repository, so it must not carry a
    path or a file name: every entry is a byte count and a SHA-256."""
    assert conftest._FIXTURE_DIGESTS
    for label, entry in conftest._FIXTURE_DIGESTS.items():
        size, digest = entry
        assert isinstance(size, int) and size > 0, label
        assert re.fullmatch(r"[0-9a-f]{64}", digest), label


def test_a_fixture_missing_from_a_set_library_says_which_file_to_look_for(fake_library):
    """A library is configured but the file is not in it: the reason names
    the size and digest prefix it is matched on, not "not set"."""
    _root, target, data = fake_library
    target.unlink()
    reason = conftest._missing_fixture_reason("score_a")
    assert "not set" not in reason
    assert f"{len(data)} bytes" in reason
    assert hashlib.sha256(data).hexdigest()[:16] in reason
    assert f"-size {len(data)}c" in reason


def test_a_fixture_skipped_for_want_of_any_library_says_so(monkeypatch):
    monkeypatch.delenv("FERMATA_TEST_LIBRARY", raising=False)
    reason = conftest._missing_fixture_reason("score_a")
    assert reason.startswith("FERMATA_TEST_LIBRARY not set")
    assert "bytes" not in reason


def test_a_library_setting_that_is_not_a_folder_is_not_called_unset(tmp_path, monkeypatch):
    absent = tmp_path / "no such library"
    monkeypatch.setenv("FERMATA_TEST_LIBRARY", str(absent))
    reason = conftest._missing_fixture_reason("score_a")
    assert "not set" not in reason
    assert f"is set to {str(absent)!r}, which is not a folder" in reason


def test_the_find_hint_quotes_a_library_path_with_spaces(fake_library, tmp_path, monkeypatch):
    _root, _target, data = fake_library
    spaced = tmp_path / "my library"
    spaced.mkdir()
    monkeypatch.setenv("FERMATA_TEST_LIBRARY", str(spaced))
    reason = conftest._missing_fixture_reason("score_a")
    assert f"`find '{spaced}' -size {len(data)}c`" in reason
