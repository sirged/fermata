"""A config folder Fermata cannot write to is refused in a sentence, like
every other startup misconfiguration, rather than as a raw OSError."""

import logging
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fermata import config, db

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def config_in_the_way(tmp_path, monkeypatch):
    """A config path whose parent is a file: a real mkdir OSError that holds even when
    the tests run as root."""
    library = tmp_path / "library"
    library.mkdir()
    blocker = tmp_path / "not-a-folder"
    blocker.write_text("")
    config_dir = blocker / "config"
    monkeypatch.setattr(config, "LIBRARY_DIR", library)
    monkeypatch.setattr(config, "CONFIG_DIR", config_dir)
    monkeypatch.setattr(config, "CACHE_DIR", config_dir / "cache")
    return config_dir


def test_a_config_folder_that_cannot_be_created_is_refused_in_words(config_in_the_way):
    with pytest.raises(RuntimeError) as raised:
        config.ensure_dirs()
    message = str(raised.value)
    assert message.startswith("Fermata cannot start")
    assert str(config_in_the_way) in message
    assert "/data/config" in message
    assert isinstance(raised.value.__cause__, OSError)


def test_a_permission_error_on_the_cache_folder_is_refused_in_words(tmp_path, monkeypatch):
    """The reported case: the config folder exists but its owner is someone
    else, so creating the cache inside it is refused by the OS."""
    library = tmp_path / "library"
    library.mkdir()
    monkeypatch.setattr(config, "LIBRARY_DIR", library)
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path / "config")
    monkeypatch.setattr(config, "CACHE_DIR", tmp_path / "config" / "cache")
    real_mkdir = Path.mkdir

    def refuse_cache(self, *args, **kwargs):
        if self.name == "cache":
            raise PermissionError(13, "Permission denied", str(self))
        return real_mkdir(self, *args, **kwargs)

    monkeypatch.setattr(Path, "mkdir", refuse_cache)
    with pytest.raises(RuntimeError, match="Permission denied"):
        config.ensure_dirs()


def test_startup_logs_the_config_folder_problem_before_the_traceback(
        config_in_the_way, monkeypatch, caplog):
    from fermata import main

    monkeypatch.setattr(main.scanner, "start_scan", lambda: False)
    with caplog.at_level(logging.ERROR, logger="fermata.startup"):
        with pytest.raises(RuntimeError):
            with TestClient(main.app):
                pass
    logged = [r.getMessage() for r in caplog.records if r.name == "fermata.startup"]
    assert len(logged) == 1
    assert "config folder" in logged[0]


def test_an_unwritable_database_names_the_volume_compose_actually_mounts(
        tmp_path, monkeypatch):
    """The message's volume must be the one docker-compose.yml mounts for config."""
    assert "./config:/data/config" in (REPO / "docker-compose.yml").read_text()

    class ReadOnly:
        row_factory = None

        def execute(self, sql):
            raise sqlite3.OperationalError("attempt to write a readonly database")

    monkeypatch.setattr(db, "DB_PATH", tmp_path / "fermata.db")
    monkeypatch.setattr(db.sqlite3, "connect", lambda *a, **k: ReadOnly())
    monkeypatch.setattr(db._local, "conn", None, raising=False)
    with pytest.raises(RuntimeError) as raised:
        db.connect()
    assert "volume mapped to /data/config" in str(raised.value)
