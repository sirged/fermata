"""The player's own instrument definitions. The rules for what a definition
may say live in fermata/instruments.py; these routes store and serve them."""

import json

from fastapi import APIRouter, HTTPException

from .. import instruments
from ..api_models import (
    InstrumentDeleteOut,
    InstrumentIn,
    InstrumentLimitsOut,
    InstrumentOut,
    InstrumentPresetOut,
)
from ..db import DEFAULT_OWNER, connect, write_tx
from ._common import TAG_INSTRUMENTS, RowId

router = APIRouter(prefix="/api")


def _instrument_dict(row) -> dict:
    d = dict(row)
    d["fretted"] = bool(d["fretted"])
    d["string_pitches"] = json.loads(d["string_pitches"])
    # Derived, not stored, so a client never computes them for a saved
    # instrument. Unrounded: one place decides how a frequency is written.
    d["strings"] = instruments.string_details(
        d["string_pitches"], d["reference_pitch"], d["capo"]
    )
    return d


def _instrument_row(conn, instrument_id: int):
    row = conn.execute(
        "SELECT * FROM instruments WHERE id = ? AND owner = ?",
        (instrument_id, DEFAULT_OWNER),
    ).fetchone()
    if not row:
        raise HTTPException(404, "instrument not found")
    return row


def _normalise_instrument(body: InstrumentIn) -> dict:
    try:
        return instruments.normalise(
            kind=body.kind,
            name=body.name,
            fretted=body.fretted,
            string_count=body.string_count,
            string_pitches=body.string_pitches,
            fret_count=body.fret_count,
            capo=body.capo,
            reference_pitch=body.reference_pitch,
        )
    except ValueError as e:
        raise HTTPException(422, str(e)) from None


@router.get("/instruments", tags=[TAG_INSTRUMENTS], response_model=list[InstrumentOut])
def list_instruments():
    """Every instrument the player has defined, in name order."""
    conn = connect()
    rows = conn.execute(
        "SELECT * FROM instruments WHERE owner = ? ORDER BY name COLLATE NOCASE, id",
        (DEFAULT_OWNER,),
    ).fetchall()
    return [_instrument_dict(r) for r in rows]


# Before /instruments/{instrument_id}, which FastAPI would otherwise match
# first and answer with a 422.
@router.get(
    "/instruments/presets", tags=[TAG_INSTRUMENTS], response_model=list[InstrumentPresetOut]
)
def list_instrument_presets():
    """Built-in tunings a player can start a definition from."""
    return instruments.presets()


@router.get(
    "/instruments/limits", tags=[TAG_INSTRUMENTS], response_model=InstrumentLimitsOut
)
def get_instrument_limits():
    """The bounds an instrument definition is checked against on save (a save outside
    them is a 422)."""
    return instruments.limits()


@router.post("/instruments", tags=[TAG_INSTRUMENTS], response_model=InstrumentOut)
def create_instrument(body: InstrumentIn):
    """Save a new instrument definition."""
    fields = _normalise_instrument(body)
    with write_tx() as conn:
        cur = conn.execute(
            """INSERT INTO instruments(owner, kind, name, fretted, string_count, string_pitches,
                                       fret_count, capo, reference_pitch)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                DEFAULT_OWNER,
                fields["kind"],
                fields["name"],
                int(fields["fretted"]),
                fields["string_count"],
                json.dumps(fields["string_pitches"]),
                fields["fret_count"],
                fields["capo"],
                fields["reference_pitch"],
            ),
        )
        instrument_id = cur.lastrowid
    return get_instrument(instrument_id)


@router.get("/instruments/{instrument_id}", tags=[TAG_INSTRUMENTS], response_model=InstrumentOut)
def get_instrument(instrument_id: RowId):
    """One instrument definition."""
    conn = connect()
    return _instrument_dict(_instrument_row(conn, instrument_id))


@router.put("/instruments/{instrument_id}", tags=[TAG_INSTRUMENTS], response_model=InstrumentOut)
def update_instrument(instrument_id: RowId, body: InstrumentIn):
    """Replace a definition in place; scores pointing at it are not revalidated."""
    fields = _normalise_instrument(body)
    with write_tx() as conn:
        _instrument_row(conn, instrument_id)
        conn.execute(
            """UPDATE instruments SET kind = ?, name = ?, fretted = ?, string_count = ?,
                   string_pitches = ?, fret_count = ?, capo = ?, reference_pitch = ?,
                   updated_at = datetime('now')
               WHERE id = ? AND owner = ?""",
            (
                fields["kind"],
                fields["name"],
                int(fields["fretted"]),
                fields["string_count"],
                json.dumps(fields["string_pitches"]),
                fields["fret_count"],
                fields["capo"],
                fields["reference_pitch"],
                instrument_id,
                DEFAULT_OWNER,
            ),
        )
    return get_instrument(instrument_id)


@router.delete(
    "/instruments/{instrument_id}", tags=[TAG_INSTRUMENTS], response_model=InstrumentDeleteOut
)
def delete_instrument(instrument_id: RowId):
    """Delete an instrument; scores that named it stay, naming none."""
    with write_tx() as conn:
        _instrument_row(conn, instrument_id)
        unlinked = conn.execute(
            "SELECT COUNT(*) AS n FROM scores WHERE instrument_id = ?", (instrument_id,)
        ).fetchone()["n"]
        conn.execute(
            "DELETE FROM instruments WHERE id = ? AND owner = ?",
            (instrument_id, DEFAULT_OWNER),
        )
    return {"deleted": instrument_id, "scores_unlinked": unlinked}
