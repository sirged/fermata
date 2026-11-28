import logging
import sqlite3
import threading
from contextlib import contextmanager

from .config import DB_PATH

_local = threading.local()

log = logging.getLogger("fermata.db")

# The only owner until real accounts exist; named so its uses can be found.
DEFAULT_OWNER = "local"

# Shared by SCHEMA and migration 2. `local_date` is the practiser's own day
# (started_at is UTC; NULL reads as date(started_at)). score_id and preset_id
# are SET NULL on delete because the practice still happened.
_PRACTICE_SESSIONS_COLUMNS = """(
    id INTEGER PRIMARY KEY,
    owner TEXT NOT NULL DEFAULT 'local',
    score_id INTEGER REFERENCES scores(id) ON DELETE SET NULL,
    activity TEXT NOT NULL DEFAULT 'piece',
    mode TEXT,
    started_at TEXT NOT NULL,
    local_date TEXT,
    seconds INTEGER NOT NULL,
    from_bar INTEGER,
    to_bar INTEGER,
    from_page INTEGER,
    to_page INTEGER,
    tempo_bpm INTEGER,
    target_tempo_bpm INTEGER,
    rating INTEGER,
    note TEXT,
    preset_id INTEGER REFERENCES trainer_scope_presets(id) ON DELETE SET NULL,
    client_key TEXT,
    client_fingerprint TEXT
)"""

# idx_practice_day's expression must match practice.LOCAL_DATE_SQL character for
# character, or the planner ignores it.
_PRACTICE_SESSIONS_INDEXES = (
    "CREATE INDEX IF NOT EXISTS idx_practice_score ON practice_sessions(score_id)",
    "CREATE INDEX IF NOT EXISTS idx_practice_day ON practice_sessions"
    "(owner, COALESCE(local_date, date(started_at)))",
    "CREATE INDEX IF NOT EXISTS idx_practice_started ON practice_sessions(started_at)",
    "CREATE INDEX IF NOT EXISTS idx_practice_activity ON practice_sessions(owner, activity)",
)

# Progress is counted from practice_sessions when asked. The period is two
# inclusive dates, so a week-start change doesn't move it.
_PRACTICE_GOALS_COLUMNS = """(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner TEXT NOT NULL DEFAULT 'local',
    period TEXT NOT NULL DEFAULT 'week',
    period_start TEXT NOT NULL,
    period_end TEXT NOT NULL,
    target_days INTEGER,
    target_minutes INTEGER,
    scope TEXT NOT NULL DEFAULT 'all',
    score_id INTEGER REFERENCES scores(id) ON DELETE SET NULL,
    activity TEXT,
    intent TEXT,
    reflection TEXT,
    realistic TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
)"""

_PRACTICE_GOALS_INDEXES = (
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_practice_goals_period"
    " ON practice_goals(owner, period_start)",
)

# Keys of sessions deleted by hand, so a retried create gets 410; kept for the
# backdate window plus a day.
_PRACTICE_SESSION_TOMBSTONES_COLUMNS = """(
    owner TEXT NOT NULL DEFAULT 'local',
    client_key TEXT NOT NULL,
    deleted_at TEXT NOT NULL,
    PRIMARY KEY (owner, client_key)
)"""

# A named drill scope shared by both drills (#236). key_root/key_quality are
# NULL together, meaning every note.
_TRAINER_SCOPE_PRESETS_COLUMNS = """(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner TEXT NOT NULL DEFAULT 'local',
    name TEXT NOT NULL,
    start_fret INTEGER NOT NULL,
    end_fret INTEGER NOT NULL,
    key_root TEXT,
    key_quality TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
)"""

# A preset's strings, one row each; order carries no meaning.
_TRAINER_SCOPE_PRESET_STRINGS_COLUMNS = """(
    preset_id INTEGER NOT NULL REFERENCES trainer_scope_presets(id) ON DELETE CASCADE,
    string_number INTEGER NOT NULL,
    PRIMARY KEY (preset_id, string_number)
)"""

_TRAINER_PRESET_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS trainer_scope_presets "
    + _TRAINER_SCOPE_PRESETS_COLUMNS + ";\n"
    + "CREATE UNIQUE INDEX IF NOT EXISTS idx_trainer_presets_name"
    " ON trainer_scope_presets(owner, name COLLATE NOCASE);\n"
    + "CREATE TABLE IF NOT EXISTS trainer_scope_preset_strings "
    + _TRAINER_SCOPE_PRESET_STRINGS_COLUMNS + ";\n"
)

_PRACTICE_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS practice_sessions " + _PRACTICE_SESSIONS_COLUMNS + ";\n"
    + "".join(f"{statement};\n" for statement in _PRACTICE_SESSIONS_INDEXES)
    + "CREATE TABLE IF NOT EXISTS practice_goals " + _PRACTICE_GOALS_COLUMNS + ";\n"
    + "".join(f"{statement};\n" for statement in _PRACTICE_GOALS_INDEXES)
    + "CREATE TABLE IF NOT EXISTS practice_session_tombstones "
    + _PRACTICE_SESSION_TOMBSTONES_COLUMNS + ";\n"
)

# One row per fretboard drill question (#32, #27). `direction` says which of the
# target_/given_ string-fret pairs is set; given_note is worked out by the client.
_TRAINER_ATTEMPTS_COLUMNS = """(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner TEXT NOT NULL DEFAULT 'local',
    session_id INTEGER REFERENCES practice_sessions(id) ON DELETE SET NULL,
    drill TEXT NOT NULL,
    direction TEXT NOT NULL,
    target_string INTEGER,
    target_fret INTEGER,
    target_note TEXT NOT NULL,
    given_string INTEGER,
    given_fret INTEGER,
    given_note TEXT NOT NULL,
    correct INTEGER NOT NULL,
    response_ms INTEGER,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
)"""

_TRAINER_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS trainer_attempts " + _TRAINER_ATTEMPTS_COLUMNS + ";\n"
    + "CREATE INDEX IF NOT EXISTS idx_trainer_attempts_owner_drill"
    " ON trainer_attempts(owner, drill, created_at);\n"
    + "CREATE INDEX IF NOT EXISTS idx_trainer_attempts_session"
    " ON trainer_attempts(session_id);\n"
    # For "which positions get missed".
    + "CREATE INDEX IF NOT EXISTS idx_trainer_attempts_target"
    " ON trainer_attempts(owner, drill, target_string, target_fret);\n"
)

# One row per chord drill question (#28). target_shape and given_shape are JSON
# [{string, fret}], each NULL in the other direction.
_TRAINER_CHORD_ATTEMPTS_COLUMNS = """(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner TEXT NOT NULL DEFAULT 'local',
    session_id INTEGER REFERENCES practice_sessions(id) ON DELETE SET NULL,
    drill TEXT NOT NULL,
    direction TEXT NOT NULL,
    target_root TEXT NOT NULL,
    target_quality TEXT NOT NULL,
    target_shape TEXT,
    given_root TEXT,
    given_quality TEXT,
    given_notes TEXT,
    given_shape TEXT,
    correct INTEGER NOT NULL,
    response_ms INTEGER,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
)"""

_TRAINER_CHORD_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS trainer_chord_attempts "
    + _TRAINER_CHORD_ATTEMPTS_COLUMNS + ";\n"
    + "CREATE INDEX IF NOT EXISTS idx_trainer_chord_attempts_owner_drill"
    " ON trainer_chord_attempts(owner, drill, created_at);\n"
    + "CREATE INDEX IF NOT EXISTS idx_trainer_chord_attempts_session"
    " ON trainer_chord_attempts(session_id);\n"
    # Leads with the chord asked; `correct` is filtered from the index rows.
    + "CREATE INDEX IF NOT EXISTS idx_trainer_chord_attempts_target"
    " ON trainer_chord_attempts(owner, drill, target_root, target_quality);\n"
)


# A column added here also goes in COLUMN_ADDITIONS (#94). instrument_id is only
# there: instruments is created later in SCHEMA. `key` is a fifths count (-7..7);
# deleted_from is where a restore from the trash returns the file (#56).
_SCORES_COLUMNS = """(
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    composer TEXT,
    collection TEXT,
    series TEXT,
    source TEXT,
    path TEXT NOT NULL UNIQUE,
    file_type TEXT NOT NULL,
    content_kind TEXT NOT NULL DEFAULT 'unknown',
    pages INTEGER,
    favorite INTEGER NOT NULL DEFAULT 0,
    hash TEXT NOT NULL,
    size INTEGER NOT NULL,
    mtime REAL NOT NULL,
    last_page INTEGER NOT NULL DEFAULT 1,
    missing_since TEXT,
    deleted_at TEXT,
    deleted_from TEXT,
    added_at TEXT NOT NULL DEFAULT (datetime('now')),
    key INTEGER,
    tempo INTEGER,
    difficulty INTEGER,
    metadata_source TEXT NOT NULL DEFAULT 'scan',
    display_only INTEGER NOT NULL DEFAULT 0
)"""

SCHEMA = (
    "CREATE TABLE IF NOT EXISTS scores " + _SCORES_COLUMNS + ";\n"
) + """
CREATE INDEX IF NOT EXISTS idx_scores_collection ON scores(collection);
CREATE INDEX IF NOT EXISTS idx_scores_title ON scores(title);
-- Duplicates and the scanner's relink look rows up by content.
CREATE INDEX IF NOT EXISTS idx_scores_hash ON scores(hash);

CREATE TABLE IF NOT EXISTS tags (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE
);

-- Cascades with the score: a tag link says nothing once its score is gone.
CREATE TABLE IF NOT EXISTS score_tags (
    score_id INTEGER NOT NULL REFERENCES scores(id) ON DELETE CASCADE,
    tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    PRIMARY KEY (score_id, tag_id)
);

-- One extracted row and at most one edited row per score, told apart by
-- `source`, so a re-extraction never touches an edit.
-- Cascades with the score: notation with no score can't be titled or opened,
-- and NULL links would escape the unique index. The work is protected by the
-- scanner keeping the row of a missing file (scores.missing_since); the
-- cascade fires only when a person purges a score.
CREATE TABLE IF NOT EXISTS transcriptions (
    id INTEGER PRIMARY KEY,
    score_id INTEGER NOT NULL REFERENCES scores(id) ON DELETE CASCADE,
    format TEXT NOT NULL DEFAULT 'alphatex',
    content TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'extracted',
    confidence TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_transcriptions_score_source ON transcriptions(score_id, source);
-- Covers the library's stamp lookup without reading each row's content.
CREATE INDEX IF NOT EXISTS idx_transcriptions_score_source_updated
    ON transcriptions(score_id, source, updated_at);

-- Bar-by-bar proof status (rules in fermata/proof.py). No row means unchecked.
-- `bar_hash` is the bar content the status was set against;
-- `transcription_stamp` the transcription version the row is current with;
-- `origin` is 'person', 'extraction' or 'edit'; `reviewed_by` a proxy-vouched
-- username. Keyed by score, not by transcription row.
CREATE TABLE IF NOT EXISTS bar_reviews (
    score_id INTEGER NOT NULL REFERENCES scores(id) ON DELETE CASCADE,
    owner TEXT NOT NULL DEFAULT 'local',
    bar INTEGER NOT NULL,
    status TEXT NOT NULL,
    bar_hash TEXT,
    origin TEXT NOT NULL,
    reviewed_by TEXT,
    note TEXT,
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    transcription_stamp TEXT,
    PRIMARY KEY (score_id, owner, bar)
);
-- The library list counts bars by status per score from this index alone.
CREATE INDEX IF NOT EXISTS idx_bar_reviews_counts
    ON bar_reviews(owner, score_id, transcription_stamp, status);

-- Key/value, so a new preference needs no migration. `owner` is always
-- DEFAULT_OWNER today; it is here so accounts arrive as a data migration.
CREATE TABLE IF NOT EXISTS settings (
    owner TEXT NOT NULL DEFAULT 'local',
    key TEXT NOT NULL,
    value TEXT NOT NULL,
    PRIMARY KEY (owner, key)
);

-- An instrument in one tuning: the same guitar in standard and in dropped D is
-- two rows. fret_count and capo are refused on an unfretted row.
-- `string_pitches`: JSON array of pitch names, highest string number first.
-- `reference_pitch`: Hz. `kind` is only 'string' today; fretted=0 means an
-- unfretted string instrument, not "not a string instrument".
-- AUTOINCREMENT so a deleted instrument's id is never handed to a new one.
CREATE TABLE IF NOT EXISTS instruments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner TEXT NOT NULL DEFAULT 'local',
    kind TEXT NOT NULL DEFAULT 'string',
    name TEXT NOT NULL,
    fretted INTEGER NOT NULL DEFAULT 1,
    string_count INTEGER NOT NULL,
    string_pitches TEXT NOT NULL,
    fret_count INTEGER,
    capo INTEGER,
    reference_pitch REAL NOT NULL DEFAULT 440.0,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_instruments_owner ON instruments(owner);

-- An ordered collection of scores (#6). AUTOINCREMENT so a deleted setlist's id
-- is never reused by another.
CREATE TABLE IF NOT EXISTS setlists (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner TEXT NOT NULL DEFAULT 'local',
    name TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_setlists_owner ON setlists(owner);

-- Membership and order. A score is in a given setlist at most once.
-- `position` is the order; it has no unique constraint so a reorder can rewrite
-- it row by row. Both links cascade: a row with no setlist or no score says
-- nothing. A trashed score keeps its rows (it is soft-deleted); they go when it
-- is purged.
CREATE TABLE IF NOT EXISTS setlist_scores (
    setlist_id INTEGER NOT NULL REFERENCES setlists(id) ON DELETE CASCADE,
    score_id INTEGER NOT NULL REFERENCES scores(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    added_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (setlist_id, score_id)
);
CREATE INDEX IF NOT EXISTS idx_setlist_scores_order ON setlist_scores(setlist_id, position);
""" + _TRAINER_PRESET_SCHEMA + _PRACTICE_SCHEMA + _TRAINER_SCHEMA + _TRAINER_CHORD_SCHEMA

# Stamped into PRAGMA user_version; a newer stamp makes an older release refuse
# to start. Bump it whenever an older release running on the new database would
# do harm, not only when a change needs a MIGRATIONS step.
SCHEMA_VERSION = 5

# Columns for upgraded installs, which CREATE TABLE IF NOT EXISTS leaves alone.
# Runs every startup, so ADD COLUMN only; anything else goes in MIGRATIONS.
# SQLite needs an added foreign-key column to default to NULL.
COLUMN_ADDITIONS = {
    "scores": {
        "instrument_id": "INTEGER REFERENCES instruments(id) ON DELETE SET NULL",
        "missing_since": "TEXT",
        "deleted_at": "TEXT",
        "deleted_from": "TEXT",
        "key": "INTEGER",
        "tempo": "INTEGER",
        "difficulty": "INTEGER",
        # #298: whether title/composer still describe the bytes at `path`.
        "metadata_source": "TEXT NOT NULL DEFAULT 'scan'",
        # A PDF that is only ever shown, never transcribed.
        "display_only": "INTEGER NOT NULL DEFAULT 0",
    },
    "practice_sessions": {
        "preset_id": "INTEGER REFERENCES trainer_scope_presets(id) ON DELETE SET NULL",
        "client_key": "TEXT",
        "client_fingerprint": "TEXT",
    },
}

# Indexes over COLUMN_ADDITIONS columns, which don't exist yet when SCHEMA runs
# on an upgraded database.
ADDED_COLUMN_INDEXES = (
    # SQLite never treats two NULLs as equal here, so keyless sessions are free.
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_practice_client_key"
    " ON practice_sessions(owner, client_key)",
)


def _migrate_to_2_any_practice(conn) -> None:
    """Make practice_sessions.score_id nullable, rebuilding the table (SQLite
    can't relax a NOT NULL in place)."""
    info = conn.execute("PRAGMA table_info(practice_sessions)").fetchall()
    if not info:
        return
    score_id = next((row for row in info if row["name"] == "score_id"), None)
    if score_id is None or not score_id["notnull"]:
        return

    conn.execute("CREATE TABLE practice_sessions_rebuilt " + _PRACTICE_SESSIONS_COLUMNS)
    # Named columns, never SELECT *: the old table's column order is unknown.
    conn.execute(
        """INSERT INTO practice_sessions_rebuilt
               (id, owner, score_id, activity, started_at, seconds, note)
           SELECT id, ?, score_id, 'piece', started_at, seconds, note
             FROM practice_sessions""",
        (DEFAULT_OWNER,),
    )
    conn.execute("DROP TABLE practice_sessions")
    conn.execute("ALTER TABLE practice_sessions_rebuilt RENAME TO practice_sessions")
    # The old indexes went with it; SCHEMA, run next, recreates them.


def _table_exists(conn, table: str) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
        ).fetchone()
        is not None
    )


def _on_delete_action(conn, table: str, column: str) -> str | None:
    """The column's ON DELETE action, or None if it has no foreign key."""
    for row in conn.execute(f"PRAGMA foreign_key_list({table})"):
        if row["from"] == column:
            return row["on_delete"]
    return None


def _rebuild_carrying_rows(conn, table: str, columns: str) -> None:
    """Rebuild one table from `columns`, copying the columns both have by name.
    Needs foreign keys off, or a dangling score_id would fail startup every boot."""
    temp = f"{table}_rebuilt"
    conn.execute(f"CREATE TABLE {temp} {columns}")
    old = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
    carried = [
        row["name"]
        for row in conn.execute(f"PRAGMA table_info({temp})")
        if row["name"] in old
    ]
    names = ", ".join(carried)
    conn.execute(f"INSERT INTO {temp} ({names}) SELECT {names} FROM {table}")
    conn.execute(f"DROP TABLE {table}")
    conn.execute(f"ALTER TABLE {temp} RENAME TO {table}")


def _repair_dangling_practice_references(conn) -> int:
    """Set a practice row's score_id to NULL when the score is gone (only a hand
    edit with foreign keys off makes one); each repair is logged."""
    repaired = 0
    for table in ("practice_sessions", "practice_goals"):
        if not _table_exists(conn, table):
            # Fresh install: SCHEMA hasn't created it yet.
            continue
        cur = conn.execute(
            f"""UPDATE {table} SET score_id = NULL
                 WHERE score_id IS NOT NULL
                   AND score_id NOT IN (SELECT id FROM scores)"""
        )
        if cur.rowcount > 0:
            repaired += cur.rowcount
            log.warning(
                "%s row(s) in %s referred to a score that is no longer in the database, "
                "which normal use cannot produce - most likely the file was edited by "
                "hand with foreign keys off. The practice itself is kept; those rows now "
                "record practice with no piece named, which is what deleting the score "
                "through Fermata would have done.",
                cur.rowcount,
                table,
            )
    return repaired


def _migrate_to_3_keep_practice_when_a_score_goes(conn) -> None:
    """Make both practice tables' score_id ON DELETE SET NULL instead of CASCADE."""
    for table, columns in (
        ("practice_sessions", _PRACTICE_SESSIONS_COLUMNS),
        ("practice_goals", _PRACTICE_GOALS_COLUMNS),
    ):
        info = conn.execute(f"PRAGMA table_info({table})").fetchall()
        if not info:
            continue  # SCHEMA is about to create it in its current shape
        if _on_delete_action(conn, table, "score_id") == "SET NULL":
            continue  # already carries the reference this step is here to fix
        _rebuild_carrying_rows(conn, table, columns)


# Each step brings the database to its key's version. They run before SCHEMA and
# COLUMN_ADDITIONS, and each first checks whether its work is already there.
MIGRATIONS = {
    2: _migrate_to_2_any_practice,
    3: _migrate_to_3_keep_practice_when_a_score_goes,
}


def connect() -> sqlite3.Connection:
    conn = getattr(_local, "conn", None)
    if conn is None:
        conn = sqlite3.connect(DB_PATH, timeout=30)
        conn.row_factory = sqlite3.Row
        try:
            # WAL writes the database header, so this is where a read-only
            # file (a :ro volume, a changed container user) first shows up.
            conn.execute("PRAGMA journal_mode=WAL")
        except sqlite3.OperationalError as exc:
            raise RuntimeError(
                f"Fermata cannot start: its database at {DB_PATH} cannot be written to "
                f"({exc}).\n"
                "\n"
                "Fermata needs write access to the config folder - it keeps your library "
                "index, your practice history and your settings there. Check that the "
                "folder is not mounted read-only, and that the user Fermata runs as owns "
                "it. In Docker that is the volume mapped to /data/config; see "
                "docs/deployment.md.\n"
                "\n"
                "Your sheet music is not affected: Fermata has not started, so nothing has "
                "touched your library folder."
            ) from None
        conn.execute("PRAGMA foreign_keys=ON")
        _local.conn = conn
    return conn


def _add_missing_columns(conn) -> None:
    for table, columns in COLUMN_ADDITIONS.items():
        present = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
        keyed = {row["from"] for row in conn.execute(f"PRAGMA foreign_key_list({table})")}
        for column, definition in columns.items():
            if column not in present:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
            elif "REFERENCES" in definition.upper() and column not in keyed:
                # Present but with no foreign key, so ON DELETE SET NULL can't
                # fire. SQLite can't add a constraint to an existing column.
                raise RuntimeError(
                    f"Fermata cannot start: the '{column}' column of the '{table}' table is "
                    "missing the link that keeps it pointing at real rows.\n"
                    "\n"
                    "This cannot happen through normal use or through any upgrade - if you "
                    "have not edited the database by hand, it is a bug in Fermata. Please "
                    "report it to the maintainer, with the lines above "
                    "and the version you upgraded from.\n"
                    "\n"
                    "Your sheet music is not affected either way; only the database in the "
                    "config folder is. If you have a backup of that folder, restoring it is "
                    "the safe way back - see the Backups section of docs/deployment.md.\n"
                    "\n"
                    f"(If you are comfortable with SQLite: rebuilding '{table}' with the "
                    "definition in db.SCHEMA, carrying the existing rows across, repairs this "
                    f"with nothing lost. Dropping the '{column}' column also lets Fermata "
                    "start, but it PERMANENTLY DISCARDS which instrument each score was for, "
                    "for every score - so take a copy of the config folder first.)"
                )


def _check_schema_version(conn) -> None:
    stored = conn.execute("PRAGMA user_version").fetchone()[0]
    if stored > SCHEMA_VERSION:
        # Written by a newer release; writing to it blind can lose data.
        raise RuntimeError(
            f"this database is at schema version {stored}, but this version of Fermata "
            f"understands {SCHEMA_VERSION}. It was written by a newer release - upgrade, "
            "or restore a backup taken before it."
        )


def _stored_version(conn) -> int:
    return conn.execute("PRAGMA user_version").fetchone()[0]


def _run_migrations(conn) -> None:
    """Apply every pending MIGRATIONS step in one transaction, stamping each."""
    if not any(version > _stored_version(conn) for version in MIGRATIONS):
        return
    # Off so a rebuild can copy a dangling row (repaired below); the pragma is a
    # no-op inside a transaction, so it comes before BEGIN.
    conn.execute("PRAGMA foreign_keys=OFF")
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            # Re-read inside the lock: another instance may have applied these.
            _check_schema_version(conn)
            stored = _stored_version(conn)
            for version in sorted(MIGRATIONS):
                if version <= stored:
                    continue
                MIGRATIONS[version](conn)
                conn.execute(f"PRAGMA user_version = {version}")
            _repair_dangling_practice_references(conn)
            _report_remaining_violations(conn)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
    finally:
        conn.execute("PRAGMA foreign_keys=ON")


def _report_remaining_violations(conn) -> None:
    """Log, but don't refuse, any foreign-key violation left after a migration."""
    violations = conn.execute("PRAGMA foreign_key_check").fetchall()
    if not violations:
        return
    tables = sorted({row[0] for row in violations})
    log.warning(
        "after the schema upgrade, %s reference(s) in %s still point at rows that are "
        "not there. Fermata will start and your practice history is intact, but this is "
        "not a state normal use produces - please report it, with the version you "
        "upgraded from.",
        len(violations),
        ", ".join(tables),
    )


def init_db() -> None:
    conn = connect()
    # Before anything writes: executescript() commits as it goes.
    _check_schema_version(conn)
    # Before SCHEMA: its indexes name practice_sessions columns that exist only
    # after migration 2, and CREATE INDEX IF NOT EXISTS would fail on them.
    _run_migrations(conn)
    try:
        conn.executescript(SCHEMA)
    except sqlite3.OperationalError as exc:
        # The stamp and the tables disagree (a hand-edited user_version or a
        # restored mismatched file), so migrations were skipped.
        raise RuntimeError(
            f"Fermata cannot start: its database says it is at schema version "
            f"{_stored_version(conn)}, but its tables are not the ones that version has "
            f"({exc}).\n"
            "\n"
            "This cannot happen through normal use or through any upgrade. It means the "
            "recorded version and the actual tables have come apart - by a hand-edited "
            "PRAGMA user_version, or by restoring a database file over a different one.\n"
            "\n"
            "Restoring your config folder from a backup is the reliable way back - see "
            "the Backups section of docs/deployment.md. Your sheet music is not affected; "
            "only the database in the config folder is.\n"
            "\n"
            "Whether or not you have a backup, please report it to the maintainer, with "
            "the lines above and the version you upgraded from."
        ) from None
    conn.commit()
    # Take the write lock before reading, so two processes starting at once
    # don't both try to add the same column ("duplicate column name").
    conn.execute("BEGIN IMMEDIATE")
    try:
        # Checked again inside the lock: a newer release may have re-stamped it.
        _check_schema_version(conn)
        _add_missing_columns(conn)
        for statement in ADDED_COLUMN_INDEXES:
            conn.execute(statement)
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        conn.commit()
    except Exception:
        conn.rollback()
        raise


@contextmanager
def tx():
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise


@contextmanager
def write_tx():
    """A transaction holding the write lock from the start, for a change that reads
    first (tx() begins only at the first write)."""
    conn = connect()
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
