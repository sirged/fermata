"""Pins docs/practice-data.md's enumerations and column lists to trainer.py and the
schema; rows are found by backticked column name."""

import re
from pathlib import Path

import pytest

from fermata import trainer
from fermata.routes import practice as practice_routes

DOC_PATH = Path(__file__).resolve().parents[2] / "docs" / "practice-data.md"

_BACKTICK = re.compile(r"`([^`]+)`")


@pytest.fixture(scope="module")
def doc_text():
    return DOC_PATH.read_text(encoding="utf-8")


def _table_rows(doc_text: str, anchor: str) -> list[tuple[str, str]]:
    """(first cell, second cell) for each row of the "| Column | Meaning |" table after
    `anchor`; a combined row ("`from_bar`, `to_bar`") is one pair."""
    start = doc_text.index(anchor)
    header = "| Column | Meaning |"
    header_at = doc_text.index(header, start)
    lines = doc_text[header_at:].splitlines()
    rows = []
    # Skip the header and separator; the table ends at the first non-row line.
    for line in lines[2:]:
        stripped = line.strip()
        if not stripped.startswith("|"):
            break
        cells = [c.strip() for c in stripped.strip("|").split("|")]
        rows.append((cells[0], cells[1] if len(cells) > 1 else ""))
    return rows


def _row_for(rows: list[tuple[str, str]], column_name: str) -> str:
    """The Meaning cell of the row whose first cell names `column_name`."""
    needle = f"`{column_name}`"
    for first_cell, meaning in rows:
        if needle in first_cell:
            return meaning
    raise AssertionError(
        f"no row documents a `{column_name}` column under this table - renamed, "
        "or the table this test reads from changed shape?"
    )


def _documented_column_names(rows: list[tuple[str, str]]) -> set[str]:
    """Every backticked name in every first cell (a row may name several)."""
    names: set[str] = set()
    for first_cell, _ in rows:
        names.update(_BACKTICK.findall(first_cell))
    return names


def _enum_values(meaning_cell: str) -> set[str]:
    """The enumeration values a Meaning cell names: backticked tokens, minus
    file references (they contain '.') and `NULL`, with `'quotes'` stripped."""
    values = set()
    for token in _BACKTICK.findall(meaning_cell):
        if "." in token or token == "NULL":
            continue
        values.add(token.strip("'"))
    return values


# Enumerations against trainer.py.


def test_trainer_attempts_drill_enumeration_matches_trainer_py(doc_text):
    rows = _table_rows(doc_text, "## Trainer attempts")
    documented = _enum_values(_row_for(rows, "drill"))
    assert documented == set(trainer.DRILLS)


def test_trainer_attempts_direction_enumeration_matches_trainer_py(doc_text):
    rows = _table_rows(doc_text, "## Trainer attempts")
    documented = _enum_values(_row_for(rows, "direction"))
    assert documented == set(trainer.DIRECTIONS)


def test_trainer_chord_attempts_drill_enumeration_matches_trainer_py(doc_text):
    rows = _table_rows(doc_text, "## Trainer chord attempts")
    documented = _enum_values(_row_for(rows, "drill"))
    assert documented == set(trainer.CHORD_DRILLS)


def test_trainer_chord_attempts_direction_enumeration_matches_trainer_py(doc_text):
    rows = _table_rows(doc_text, "## Trainer chord attempts")
    documented = _enum_values(_row_for(rows, "direction"))
    assert documented == set(trainer.CHORD_DIRECTIONS)


def test_chord_quality_enumeration_matches_trainer_py(doc_text):
    """This row also names `chord-theory.js` and `trainer.py`, which mustn't
    count as qualities."""
    rows = _table_rows(doc_text, "## Trainer chord attempts")
    documented = _enum_values(_row_for(rows, "target_quality"))
    assert documented == set(trainer.CHORD_QUALITIES)


def test_key_quality_enumeration_matches_trainer_py(doc_text):
    rows = _table_rows(doc_text, "`trainer_scope_presets`:")
    documented = _enum_values(_row_for(rows, "key_quality"))
    assert documented == set(trainer.KEY_QUALITIES)


# Column lists against the schema, read back from a fresh database so a column
# a migration adds counts too.

_TABLE_ANCHORS = {
    "practice_sessions": "## Sessions",
    "practice_goals": "## Goals",
    "trainer_attempts": "## Trainer attempts",
    "trainer_chord_attempts": "## Trainer chord attempts",
    "trainer_scope_presets": "`trainer_scope_presets`:",
    "trainer_scope_preset_strings": "`trainer_scope_preset_strings`, one row per string:",
}


@pytest.mark.parametrize("table_name", sorted(_TABLE_ANCHORS))
def test_documented_columns_match_the_real_table(doc_text, table_name, app_env):
    from fermata import db

    rows = _table_rows(doc_text, _TABLE_ANCHORS[table_name])
    documented = _documented_column_names(rows)

    conn = db.connect()
    try:
        actual = {row[1] for row in conn.execute(f"PRAGMA table_info({table_name})")}
    finally:
        conn.close()
    # PRAGMA table_info returns nothing for a missing table, which would pass.
    assert actual, f"{table_name}: PRAGMA table_info returned no columns - does this table exist?"

    missing_from_doc = actual - documented
    extra_in_doc = documented - actual
    assert not missing_from_doc, (
        f"{table_name}: column(s) {sorted(missing_from_doc)} exist in db.py's schema but are "
        "not documented in docs/practice-data.md"
    )
    assert not extra_in_doc, (
        f"{table_name}: docs/practice-data.md documents column(s) {sorted(extra_in_doc)} that "
        f"{table_name} does not have"
    )


WEB_SRC = Path(__file__).resolve().parents[2] / "web" / "src"


def test_the_summary_is_documented_for_the_page_that_reads_it(doc_text):
    """The doc and the route's description name the one page that reads the
    summary."""
    callers = sorted(
        p.name
        for p in WEB_SRC.rglob("*.svelte")
        if "practiceSummary(" in p.read_text(encoding="utf-8")
    )
    assert callers == ["Practice.svelte"]
    entry = doc_text[doc_text.index("- `GET /api/practice/summary") :].split("\n- ")[0]
    entry = " ".join(entry.split())
    docstring = " ".join(practice_routes.practice_summary.__doc__.split())
    assert "practice page" in entry and "library header" not in entry
    assert "practice page" in docstring and "library header" not in docstring
