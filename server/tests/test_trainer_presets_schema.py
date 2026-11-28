"""The named-scope tables: created fresh, added on the next startup, idempotent, and
with their ON DELETE actions stored in the file."""

import pytest

from fermata import db


def _table_names(conn) -> set[str]:
    return {
        r["name"]
        for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    }


def _columns(conn, table: str) -> set[str]:
    return {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}


def _on_delete(conn, table: str, column: str) -> str | None:
    for r in conn.execute(f"PRAGMA foreign_key_list({table})"):
        if r["from"] == column:
            return r["on_delete"]
    return None


def _a_session(conn, preset_id=None) -> int:
    return conn.execute(
        """INSERT INTO practice_sessions(owner, activity, started_at, seconds, preset_id)
           VALUES ('local', 'fretboard', datetime('now'), 600, ?)""",
        (preset_id,),
    ).lastrowid


def _a_preset(conn, name="Fifth position", strings=(1, 2)) -> int:
    preset_id = conn.execute(
        """INSERT INTO trainer_scope_presets(owner, name, start_fret, end_fret)
           VALUES ('local', ?, 5, 9)""",
        (name,),
    ).lastrowid
    conn.executemany(
        "INSERT INTO trainer_scope_preset_strings(preset_id, string_number) VALUES (?, ?)",
        [(preset_id, n) for n in strings],
    )
    return preset_id


def test_fresh_install_has_both_preset_tables_and_the_session_column(app_env):
    conn = db.connect()
    names = _table_names(conn)
    assert "trainer_scope_presets" in names
    assert "trainer_scope_preset_strings" in names
    assert "preset_id" in _columns(conn, "practice_sessions")


def test_a_name_is_unique_per_owner(app_env):
    """The unique index under create_trainer_preset's 409 check, for rows
    written another way."""
    conn = db.connect()
    _a_preset(conn, name="Fifth position")
    conn.commit()
    with pytest.raises(Exception) as caught:
        _a_preset(conn, name="Fifth position")
    assert "UNIQUE" in str(caught.value).upper()
    conn.rollback()
    # Case-insensitive, like the API's clash check.
    with pytest.raises(Exception) as caught:
        _a_preset(conn, name="fifth POSITION")
    assert "UNIQUE" in str(caught.value).upper()
    conn.rollback()


def test_a_string_is_in_a_preset_at_most_once(app_env):
    conn = db.connect()
    preset_id = _a_preset(conn, strings=(1,))
    conn.commit()
    with pytest.raises(Exception) as caught:
        conn.execute(
            "INSERT INTO trainer_scope_preset_strings(preset_id, string_number) VALUES (?, 1)",
            (preset_id,),
        )
    assert "UNIQUE" in str(caught.value).upper()
    conn.rollback()


def test_the_two_foreign_keys_are_the_actions_the_feature_depends_on(app_env):
    """The string set CASCADEs (it means nothing without the preset); the
    session SET NULLs (the practice still happened)."""
    conn = db.connect()
    assert _on_delete(conn, "trainer_scope_preset_strings", "preset_id") == "CASCADE"
    assert _on_delete(conn, "practice_sessions", "preset_id") == "SET NULL"


def test_deleting_a_preset_row_takes_its_strings_and_spares_the_practice(app_env):
    """With foreign keys on (db.connect() sets them), a raw DELETE removes the
    string set and clears the session's reference, keeping the session."""
    conn = db.connect()
    preset_id = _a_preset(conn)
    session_id = _a_session(conn, preset_id)
    conn.commit()

    conn.execute("DELETE FROM trainer_scope_presets WHERE id = ?", (preset_id,))
    conn.commit()

    assert (
        conn.execute("SELECT COUNT(*) AS n FROM trainer_scope_preset_strings").fetchone()["n"]
        == 0
    )
    row = conn.execute(
        "SELECT * FROM practice_sessions WHERE id = ?", (session_id,)
    ).fetchone()
    assert row is not None
    assert row["preset_id"] is None
    assert row["seconds"] == 600
    assert row["activity"] == "fretboard"


def test_tables_and_column_are_created_on_an_existing_database(app_env):
    """Tables arrive through CREATE TABLE IF NOT EXISTS, the column through
    COLUMN_ADDITIONS; simulated by dropping them and rerunning init_db."""
    conn = db.connect()
    conn.execute("DROP TABLE trainer_scope_preset_strings")
    conn.execute("DROP TABLE trainer_scope_presets")
    # A practice_sessions with no preset_id, carrying a row, as an older install has.
    conn.execute("PRAGMA foreign_keys=OFF")
    conn.execute(
        """CREATE TABLE old_sessions (
               id INTEGER PRIMARY KEY,
               owner TEXT NOT NULL DEFAULT 'local',
               score_id INTEGER REFERENCES scores(id) ON DELETE SET NULL,
               activity TEXT NOT NULL DEFAULT 'piece',
               mode TEXT, started_at TEXT NOT NULL, local_date TEXT,
               seconds INTEGER NOT NULL, from_bar INTEGER, to_bar INTEGER,
               from_page INTEGER, to_page INTEGER, tempo_bpm INTEGER,
               target_tempo_bpm INTEGER, rating INTEGER, note TEXT
           )"""
    )
    conn.execute(
        """INSERT INTO old_sessions(owner, activity, started_at, seconds, note)
           VALUES ('local', 'fretboard', datetime('now'), 900, 'Fret to note. Frets 0-5.')"""
    )
    conn.execute("DROP TABLE practice_sessions")
    conn.execute("ALTER TABLE old_sessions RENAME TO practice_sessions")
    conn.commit()
    conn.execute("PRAGMA foreign_keys=ON")
    assert "trainer_scope_presets" not in _table_names(conn)
    assert "preset_id" not in _columns(conn, "practice_sessions")

    db.init_db()

    names = _table_names(conn)
    assert "trainer_scope_presets" in names
    assert "trainer_scope_preset_strings" in names
    assert "preset_id" in _columns(conn, "practice_sessions")
    # The old row gets NULL: nothing predates named scopes.
    old = conn.execute("SELECT * FROM practice_sessions").fetchone()
    assert old["seconds"] == 900
    assert old["preset_id"] is None
    # Usable, not merely present.
    preset_id = _a_preset(conn)
    new_id = _a_session(conn, preset_id)
    conn.commit()
    stored = conn.execute(
        "SELECT preset_id FROM practice_sessions WHERE id = ?", (new_id,)
    ).fetchone()
    assert stored["preset_id"] == preset_id


def test_the_added_column_survives_repeated_startups_unchanged(app_env):
    """COLUMN_ADDITIONS runs on every startup, so rerunning it must not touch
    the column or its rows."""
    conn = db.connect()
    preset_id = _a_preset(conn)
    session_id = _a_session(conn, preset_id)
    conn.commit()
    before = _columns(conn, "practice_sessions")

    for _ in range(3):
        db.init_db()

    assert _columns(conn, "practice_sessions") == before
    assert (
        conn.execute(
            "SELECT COUNT(*) AS n FROM pragma_table_info('practice_sessions') "
            "WHERE name = 'preset_id'"
        ).fetchone()["n"]
        == 1
    )
    row = conn.execute(
        "SELECT * FROM practice_sessions WHERE id = ?", (session_id,)
    ).fetchone()
    assert row["preset_id"] == preset_id
    assert row["seconds"] == 600
    # The foreign key still holds after the repeats.
    assert _on_delete(conn, "practice_sessions", "preset_id") == "SET NULL"


def test_schema_version_is_unchanged_by_named_scopes(app_env):
    """Named scopes leave the stamp where it was, as decided at SCHEMA_VERSION."""
    conn = db.connect()
    assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION
    assert db.SCHEMA_VERSION == 5
