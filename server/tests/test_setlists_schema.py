"""The setlist tables: created fresh, added on the next startup, and with their ON
DELETE actions stored in the file (so an older release purging a score clears them)."""

from fermata import db


def _table_names(conn) -> set[str]:
    return {
        r["name"]
        for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    }


def _on_delete(conn, table: str, column: str) -> str | None:
    for r in conn.execute(f"PRAGMA foreign_key_list({table})"):
        if r["from"] == column:
            return r["on_delete"]
    return None


def test_fresh_install_has_both_setlist_tables(app_env):
    conn = db.connect()
    names = _table_names(conn)
    assert "setlists" in names
    assert "setlist_scores" in names


def test_setlist_scores_foreign_keys_cascade_both_ways(app_env):
    """Both references CASCADE: deleting a setlist or purging a score takes
    the membership rows."""
    conn = db.connect()
    assert _on_delete(conn, "setlist_scores", "setlist_id") == "CASCADE"
    assert _on_delete(conn, "setlist_scores", "score_id") == "CASCADE"


def test_deleting_a_setlist_row_cascades_only_its_membership(app_env, insert_score):
    """A raw DELETE of the setlist row removes only its membership rows."""
    conn = db.connect()
    score_id = insert_score(conn, "piece.pdf")
    setlist_id = conn.execute(
        "INSERT INTO setlists(owner, name) VALUES ('local', 'Set')"
    ).lastrowid
    conn.execute(
        "INSERT INTO setlist_scores(setlist_id, score_id, position) VALUES (?, ?, 1)",
        (setlist_id, score_id),
    )
    conn.commit()

    conn.execute("DELETE FROM setlists WHERE id = ?", (setlist_id,))
    conn.commit()

    assert conn.execute("SELECT COUNT(*) AS n FROM setlist_scores").fetchone()["n"] == 0
    assert conn.execute("SELECT COUNT(*) AS n FROM scores").fetchone()["n"] == 1


def test_purging_a_score_row_cascades_its_membership(app_env, insert_score):
    """A raw DELETE FROM scores (a purge) removes its membership rows through
    the stored cascade, with the foreign keys db.connect() turns on."""
    conn = db.connect()
    score_id = insert_score(conn, "piece.pdf")
    setlist_id = conn.execute(
        "INSERT INTO setlists(owner, name) VALUES ('local', 'Set')"
    ).lastrowid
    conn.execute(
        "INSERT INTO setlist_scores(setlist_id, score_id, position) VALUES (?, ?, 1)",
        (setlist_id, score_id),
    )
    conn.commit()

    conn.execute("DELETE FROM scores WHERE id = ?", (score_id,))
    conn.commit()

    assert conn.execute("SELECT COUNT(*) AS n FROM setlist_scores").fetchone()["n"] == 0
    # The setlist itself is untouched by a score going.
    assert conn.execute("SELECT COUNT(*) AS n FROM setlists").fetchone()["n"] == 1


def test_tables_are_created_on_an_existing_database(app_env):
    """A database without the tables gains them through CREATE TABLE IF NOT
    EXISTS when init_db reruns; simulated by dropping them."""
    conn = db.connect()
    conn.execute("DROP TABLE setlist_scores")
    conn.execute("DROP TABLE setlists")
    conn.commit()
    assert "setlists" not in _table_names(conn)

    db.init_db()

    names = _table_names(conn)
    assert "setlists" in names
    assert "setlist_scores" in names
    # Usable, not just present.
    conn.execute("INSERT INTO setlists(owner, name) VALUES ('local', 'After upgrade')")
    conn.commit()
    assert conn.execute("SELECT name FROM setlists").fetchone()["name"] == "After upgrade"


def test_schema_version_is_unchanged_by_setlists(app_env):
    """Setlists leave the stamp where it was, as decided at SCHEMA_VERSION."""
    conn = db.connect()
    assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION
    assert db.SCHEMA_VERSION == 5
