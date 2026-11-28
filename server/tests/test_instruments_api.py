import re
import unicodedata
from pathlib import Path

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from fermata import api, api_models, db, instruments, musicxml, names
from fermata.routes import instruments as instrument_routes
from fermata.routes import scores as score_routes


@pytest.fixture
def client(app_env):
    """The router alone on a throwaway database, for validation that lives in
    the HTTP layer (path parameter bounds aren't applied on a direct call)."""
    app = FastAPI()
    app.include_router(api.router)
    return TestClient(app)

GUITAR = {
    "name": "My guitar",
    "fretted": True,
    "string_count": 6,
    "string_pitches": ["E2", "A2", "D3", "G3", "B3", "E4"],
    "fret_count": 22,
}

VIOLIN = {
    "name": "My violin",
    "fretted": False,
    "string_count": 4,
    "string_pitches": ["G3", "D4", "A4", "E5"],
}


def make(**overrides) -> api_models.InstrumentIn:
    return api_models.InstrumentIn(**{**GUITAR, **overrides})


def make_unfretted(**overrides) -> api_models.InstrumentIn:
    return api_models.InstrumentIn(**{**VIOLIN, **overrides})


# ---------------------------------------------------------------- presets


def test_presets_load():
    keys = [p["key"] for p in instruments.presets()]
    assert keys == [
        "guitar-standard",
        "guitar-drop-d",
        "guitar-dadgad",
        "guitar-open-g",
        "guitar-seven-string",
        "bass-four-string",
        "bass-five-string",
        "ukulele",
        "violin",
        "viola",
        "cello",
    ]
    assert instrument_routes.list_instrument_presets() == instruments.presets()


def test_every_presets_string_count_matches_its_pitches():
    for preset in instruments.presets():
        assert preset["string_count"] == len(preset["string_pitches"]), preset["key"]


def test_unfretted_presets_carry_no_fretted_only_fields():
    unfretted = [p for p in instruments.presets() if not p["fretted"]]
    assert [p["key"] for p in unfretted] == ["violin", "viola", "cello"]
    for preset in unfretted:
        assert preset["fret_count"] is None
        assert preset["capo"] is None


def test_every_preset_is_a_definition_the_api_accepts(app_env):
    """A picked preset is submitted back verbatim, so each must validate."""
    for preset in instruments.presets():
        saved = instrument_routes.create_instrument(
            api_models.InstrumentIn(
                name=preset["name"],
                fretted=preset["fretted"],
                string_count=preset["string_count"],
                string_pitches=preset["string_pitches"],
                fret_count=preset["fret_count"],
                capo=preset["capo"],
                reference_pitch=preset["reference_pitch"],
            )
        )
        assert saved["string_pitches"] == preset["string_pitches"]
        assert saved["strings"] == preset["strings"]


def test_the_reentrant_ukulele_preset_is_not_rejected_for_its_order(app_env):
    """String order is physical, not ascending pitch: a ukulele's string 4 is
    above its string 3."""
    uke = next(p for p in instruments.presets() if p["key"] == "ukulele")
    assert uke["string_pitches"] == ["G4", "C4", "E4", "A4"]
    saved = instrument_routes.create_instrument(
        api_models.InstrumentIn(
            name="Ukulele", fretted=True, string_count=4,
            string_pitches=uke["string_pitches"], fret_count=12,
        )
    )
    assert [s["number"] for s in saved["strings"]] == [4, 3, 2, 1]
    assert saved["strings"][0]["midi"] > saved["strings"][1]["midi"]


# ---------------------------------------------------------------- frequencies


def test_standard_tuning_frequencies_at_a440(app_env):
    saved = instrument_routes.create_instrument(make())
    by_pitch = {s["pitch"]: round(s["frequency"], 3) for s in saved["strings"]}
    assert by_pitch == {
        "E2": 82.407,
        "A2": 110.0,
        "D3": 146.832,
        "G3": 195.998,
        "B3": 246.942,
        "E4": 329.628,
    }


def test_frequencies_are_sent_unrounded(app_env):
    """The browser formats frequencies; rounding here too would disagree (at
    300 Hz, MIDI 22 is 19.8650..., 19.87 rounded twice, 19.86 once)."""
    saved = instrument_routes.create_instrument(make())
    low_e = next(s for s in saved["strings"] if s["pitch"] == "E2")
    assert low_e["frequency"] != round(low_e["frequency"], 3)
    assert low_e["frequency"] == instruments.frequency(40, 440.0)


def test_the_reference_pitch_moves_every_string(app_env):
    saved = instrument_routes.create_instrument(make(reference_pitch=415.0))
    by_pitch = {s["pitch"]: s["frequency"] for s in saved["strings"]}
    # A415: concert A lands on 103.75 (415/4) and low E follows it down from 82.407.
    assert by_pitch["A2"] == pytest.approx(103.75, abs=0.001)
    assert by_pitch["E2"] == pytest.approx(77.725, abs=0.001)


# ---------------------------------------------------------------- capo
# The sounding pitch includes the capo; the stored tuning stays open, as <staff-tuning>.


def test_a_capo_does_not_change_what_is_stored(app_env):
    saved = instrument_routes.create_instrument(make(capo=5))
    assert saved["string_pitches"] == GUITAR["string_pitches"]
    conn = db.connect()
    row = conn.execute(
        "SELECT string_pitches, capo FROM instruments WHERE id = ?", (saved["id"],)
    ).fetchone()
    assert row["capo"] == 5
    assert "E2" in row["string_pitches"]


def test_a_capo_raises_every_sounding_pitch(app_env):
    saved = instrument_routes.create_instrument(make(capo=5))
    assert [s["sounding_pitch"] for s in saved["strings"]] == [
        "A2", "D3", "G3", "C4", "E4", "A4",
    ]
    assert [s["sounding_midi"] for s in saved["strings"]] == [45, 50, 55, 60, 64, 69]
    # nominal is untouched
    assert [s["pitch"] for s in saved["strings"]] == GUITAR["string_pitches"]
    assert [s["midi"] for s in saved["strings"]] == [40, 45, 50, 55, 59, 64]


def test_the_capo_moves_the_sounding_frequency_not_the_nominal_one(app_env):
    saved = instrument_routes.create_instrument(make(capo=5))
    low = saved["strings"][0]
    assert low["frequency"] == pytest.approx(82.407, abs=0.001)
    assert low["sounding_frequency"] == pytest.approx(110.0, abs=0.001)


def test_a_capo_of_zero_leaves_the_two_pitches_identical(app_env):
    saved = instrument_routes.create_instrument(make())
    for s in saved["strings"]:
        assert s["sounding_pitch"] == s["pitch"]
        assert s["sounding_midi"] == s["midi"]
        assert s["sounding_frequency"] == s["frequency"]


def test_a_capo_at_five_is_distinguishable_from_no_capo(app_env):
    """Both used to report string 6 as E2 at 82.407 Hz."""
    plain = instrument_routes.create_instrument(make(name="Plain"))
    capoed = instrument_routes.create_instrument(make(name="Capoed", capo=5))
    assert plain["strings"][0]["sounding_frequency"] != capoed["strings"][0]["sounding_frequency"]


def test_a_capo_that_pushes_a_string_off_the_top_is_rejected(app_env):
    """0 <= capo < fret_count isn't enough: G9 is MIDI's top note, so any capo
    takes it past what the synthesiser can sound."""
    with pytest.raises(HTTPException) as exc_info:
        instrument_routes.create_instrument(
            make(string_count=1, string_pitches=["G9"], fret_count=24, capo=23)
        )
    assert exc_info.value.status_code == 422
    assert "capo" in exc_info.value.detail
    assert "sounds outside" in exc_info.value.detail


def test_the_same_string_without_a_capo_is_accepted(app_env):
    """The bound above must be about the capo, not about G9 being unusable."""
    saved = instrument_routes.create_instrument(make(string_count=1, string_pitches=["G9"], fret_count=24))
    assert saved["strings"][0]["sounding_midi"] == 127


def test_a_capo_of_zero_on_an_unfretted_instrument_is_accepted(app_env):
    """Zero means no capo; a client that always sends the field isn't claiming
    a violin has one."""
    saved = instrument_routes.create_instrument(make_unfretted(capo=0))
    assert saved["capo"] is None
    assert saved["fretted"] is False


def test_string_numbers_run_opposite_to_list_order(app_env):
    saved = instrument_routes.create_instrument(make())
    assert [(s["number"], s["pitch"]) for s in saved["strings"]] == [
        (6, "E2"), (5, "A2"), (4, "D3"), (3, "G3"), (2, "B3"), (1, "E4"),
    ]


# ---------------------------------------------------------------- create/read


def test_create_then_read_back(app_env):
    created = instrument_routes.create_instrument(make())
    assert created["name"] == "My guitar"
    assert created["fretted"] is True
    assert created["string_pitches"] == GUITAR["string_pitches"]
    assert created["fret_count"] == 22
    assert created["capo"] == 0
    assert created["reference_pitch"] == 440.0
    assert instrument_routes.get_instrument(created["id"]) == created
    assert instrument_routes.list_instruments() == [created]


def test_owner_defaults_to_the_single_instance_owner(app_env):
    created = instrument_routes.create_instrument(make())
    conn = db.connect()
    row = conn.execute(
        "SELECT owner FROM instruments WHERE id = ?", (created["id"],)
    ).fetchone()
    assert row["owner"] == db.DEFAULT_OWNER == "local"
    assert created["owner"] == "local"


def test_an_unfretted_instrument_stores_no_fret_fields(app_env):
    created = instrument_routes.create_instrument(make_unfretted())
    assert created["fretted"] is False
    assert created["fret_count"] is None
    assert created["capo"] is None
    assert [s["pitch"] for s in created["strings"]] == ["G3", "D4", "A4", "E5"]


def test_reading_an_instrument_that_does_not_exist(app_env):
    with pytest.raises(HTTPException) as exc_info:
        instrument_routes.get_instrument(999)
    assert exc_info.value.status_code == 404


# ---------------------------------------------------------------- validation


def test_too_few_string_pitches_for_the_string_count_is_rejected(app_env):
    with pytest.raises(HTTPException) as exc_info:
        instrument_routes.create_instrument(make(string_count=6, string_pitches=["E2", "A2", "D3"]))
    assert exc_info.value.status_code == 422
    assert "3 string pitch" in exc_info.value.detail
    assert instrument_routes.list_instruments() == []


def test_too_many_string_pitches_for_the_string_count_is_rejected(app_env):
    with pytest.raises(HTTPException) as exc_info:
        instrument_routes.create_instrument(
            make(string_count=4, string_pitches=["E1", "A1", "D2", "G2", "C3"])
        )
    assert exc_info.value.status_code == 422


def test_a_fret_count_on_an_unfretted_instrument_is_rejected(app_env):
    with pytest.raises(HTTPException) as exc_info:
        instrument_routes.create_instrument(make_unfretted(fret_count=19))
    assert exc_info.value.status_code == 422
    assert "fret_count" in exc_info.value.detail
    assert instrument_routes.list_instruments() == []


def test_a_capo_on_an_unfretted_instrument_is_rejected(app_env):
    with pytest.raises(HTTPException) as exc_info:
        instrument_routes.create_instrument(make_unfretted(capo=2))
    assert exc_info.value.status_code == 422
    assert "capo" in exc_info.value.detail


def test_a_fretted_instrument_needs_a_fret_count(app_env):
    with pytest.raises(HTTPException) as exc_info:
        instrument_routes.create_instrument(make(fret_count=None))
    assert exc_info.value.status_code == 422


def test_a_capo_past_the_last_fret_is_rejected(app_env):
    with pytest.raises(HTTPException) as exc_info:
        instrument_routes.create_instrument(make(fret_count=12, capo=13))
    assert exc_info.value.status_code == 422


def test_a_capo_on_the_last_fret_is_rejected(app_env):
    """It leaves only the open strings."""
    with pytest.raises(HTTPException) as exc_info:
        instrument_routes.create_instrument(make(fret_count=12, capo=12))
    assert exc_info.value.status_code == 422
    assert "below the last fret" in exc_info.value.detail
    assert instrument_routes.create_instrument(make(fret_count=12, capo=11))["capo"] == 11


@pytest.mark.parametrize("fret_count", [0, instruments.MAX_FRETS + 1])
def test_fret_counts_outside_the_bounds_are_rejected(app_env, fret_count):
    with pytest.raises(HTTPException) as exc_info:
        instrument_routes.create_instrument(make(fret_count=fret_count))
    assert exc_info.value.status_code == 422


def test_a_string_count_of_zero_is_rejected(app_env):
    with pytest.raises(HTTPException) as exc_info:
        instrument_routes.create_instrument(make(string_count=0, string_pitches=[]))
    assert exc_info.value.status_code == 422


def test_more_strings_than_any_instrument_has_is_rejected(app_env):
    count = instruments.MAX_STRINGS + 1
    with pytest.raises(HTTPException) as exc_info:
        instrument_routes.create_instrument(make(string_count=count, string_pitches=["E2"] * count))
    assert exc_info.value.status_code == 422


@pytest.mark.parametrize("pitch", ["", "H2", "E", "E2x", "Ebb"])
def test_a_string_pitch_that_is_not_a_pitch_name_is_rejected(app_env, pitch):
    with pytest.raises(HTTPException) as exc_info:
        instrument_routes.create_instrument(
            make(string_count=2, string_pitches=[pitch, "A2"], fret_count=12)
        )
    assert exc_info.value.status_code == 422


def test_a_string_outside_the_playable_range_is_rejected(app_env):
    """MIDI stops at 127; a string the synthesiser can't sound can't be checked by ear."""
    with pytest.raises(HTTPException) as exc_info:
        instrument_routes.create_instrument(make(string_count=1, string_pitches=["C12"], fret_count=12))
    assert exc_info.value.status_code == 422


@pytest.mark.parametrize("pitch", ["C-1", "B-1"])
def test_a_string_below_what_musicxml_can_write_is_rejected(app_env, pitch):
    """MIDI reaches C-1, but MusicXML's `octave` starts at 0."""
    with pytest.raises(HTTPException) as exc_info:
        instrument_routes.create_instrument(make(string_count=1, string_pitches=[pitch], fret_count=12))
    assert exc_info.value.status_code == 422


def test_c0_is_the_lowest_string_accepted(app_env):
    saved = instrument_routes.create_instrument(make(string_count=1, string_pitches=["C0"], fret_count=12))
    assert saved["strings"][0]["midi"] == instruments.MIN_MIDI == 12


def test_the_accepted_range_is_exactly_what_musicxml_can_write(app_env):
    """MIN_MIDI/MAX_MIDI are derived from musicxml.MIN_OCTAVE."""
    assert musicxml.is_representable(instruments.MIN_MIDI)
    assert not musicxml.is_representable(instruments.MIN_MIDI - 1)
    assert musicxml.is_representable(instruments.MAX_MIDI)
    # The ceiling is MIDI's, not MusicXML's: 128 would still be writable.
    assert instruments.MAX_MIDI == 127


@pytest.mark.parametrize("hz", [0, 100.0, 1000.0])
def test_a_reference_pitch_outside_the_bounds_is_rejected(app_env, hz):
    with pytest.raises(HTTPException) as exc_info:
        instrument_routes.create_instrument(make(reference_pitch=hz))
    assert exc_info.value.status_code == 422


def test_a_blank_name_is_rejected(app_env):
    with pytest.raises(HTTPException) as exc_info:
        instrument_routes.create_instrument(make(name=" \x00\u200b "))
    assert exc_info.value.status_code == 422
    assert exc_info.value.detail == "an instrument needs a name"


def test_a_name_is_stored_cleaned(app_env):
    """By the shared rule in test_names.py."""
    created = instrument_routes.create_instrument(make(name="  Parlour\u00a0 guitar\x00  "))
    assert created["name"] == "Parlour guitar"


def test_the_length_limit_applies_to_what_is_actually_stored(app_env):
    """Controls are removed before counting; a name still over the limit is
    refused, not cut."""
    created = instrument_routes.create_instrument(make(name="G" * instruments.MAX_NAME_CHARS + "\x00\x00"))
    assert len(created["name"]) == instruments.MAX_NAME_CHARS
    with pytest.raises(HTTPException) as exc_info:
        instrument_routes.create_instrument(make(name="G" * (instruments.MAX_NAME_CHARS + 1)))
    assert exc_info.value.status_code == 422
    assert exc_info.value.detail == "an instrument name can be at most 80 characters"


# ---------------------------------------------------------------- update


def test_update_replaces_the_definition(app_env):
    created = instrument_routes.create_instrument(make())
    updated = instrument_routes.update_instrument(
        created["id"],
        api_models.InstrumentIn(
            name="Dropped D",
            fretted=True,
            string_count=6,
            string_pitches=["D2", "A2", "D3", "G3", "B3", "E4"],
            fret_count=20,
            capo=2,
        ),
    )
    assert updated["id"] == created["id"]
    assert updated["name"] == "Dropped D"
    assert updated["string_pitches"][0] == "D2"
    assert updated["fret_count"] == 20
    assert updated["capo"] == 2
    assert instrument_routes.get_instrument(created["id"]) == updated
    assert len(instrument_routes.list_instruments()) == 1


def test_update_switching_to_unfretted_clears_the_fret_fields(app_env):
    created = instrument_routes.create_instrument(make())
    updated = instrument_routes.update_instrument(
        created["id"],
        api_models.InstrumentIn(
            name="Fretless", fretted=False, string_count=4,
            string_pitches=["E1", "A1", "D2", "G2"],
        ),
    )
    assert updated["fretted"] is False
    assert updated["fret_count"] is None
    assert updated["capo"] is None


def test_update_applies_the_same_rules_as_create(app_env):
    created = instrument_routes.create_instrument(make())
    with pytest.raises(HTTPException) as exc_info:
        instrument_routes.update_instrument(created["id"], make(string_count=6, string_pitches=["E2"]))
    assert exc_info.value.status_code == 422
    # Rejected outright, not half-applied.
    assert instrument_routes.get_instrument(created["id"])["string_pitches"] == GUITAR["string_pitches"]


def test_update_leaves_a_fret_count_behind_when_switching_to_unfretted(app_env):
    """The usual way: pick a fretted preset, switch to unfretted, keep the fret count."""
    created = instrument_routes.create_instrument(make())
    with pytest.raises(HTTPException) as exc_info:
        instrument_routes.update_instrument(created["id"], make(fretted=False))
    assert exc_info.value.status_code == 422
    assert instrument_routes.get_instrument(created["id"])["fretted"] is True


def test_updating_an_instrument_that_does_not_exist(app_env):
    with pytest.raises(HTTPException) as exc_info:
        instrument_routes.update_instrument(999, make())
    assert exc_info.value.status_code == 404


def test_update_keeps_created_at(app_env):
    created = instrument_routes.create_instrument(make())
    updated = instrument_routes.update_instrument(created["id"], make(name="Renamed"))
    assert updated["created_at"] == created["created_at"]


# ---------------------------------------------------------------- delete


def test_delete_removes_it(app_env):
    created = instrument_routes.create_instrument(make())
    assert instrument_routes.delete_instrument(created["id"]) == {
        "deleted": created["id"],
        "scores_unlinked": 0,
    }
    assert instrument_routes.list_instruments() == []
    with pytest.raises(HTTPException) as exc_info:
        instrument_routes.get_instrument(created["id"])
    assert exc_info.value.status_code == 404


def test_deleting_it_twice_is_a_404_the_second_time(app_env):
    created = instrument_routes.create_instrument(make())
    instrument_routes.delete_instrument(created["id"])
    with pytest.raises(HTTPException) as exc_info:
        instrument_routes.delete_instrument(created["id"])
    assert exc_info.value.status_code == 404


def test_delete_leaves_the_others_alone(app_env):
    first = instrument_routes.create_instrument(make(name="A guitar"))
    second = instrument_routes.create_instrument(make(name="B guitar"))
    instrument_routes.delete_instrument(first["id"])
    assert [i["id"] for i in instrument_routes.list_instruments()] == [second["id"]]


def test_an_id_is_never_reused_after_a_delete(app_env):
    """AUTOINCREMENT, so an id held outside the database (an open tab, a
    backup's scores.instrument_id) never names a different instrument."""
    first = instrument_routes.create_instrument(make(name="First"))
    second = instrument_routes.create_instrument(make(name="Second"))
    instrument_routes.delete_instrument(second["id"])
    third = instrument_routes.create_instrument(make(name="Third"))
    assert third["id"] not in (first["id"], second["id"])
    assert third["id"] > second["id"]


# ------------------------------------------------- ids the database cannot hold


def test_an_id_wider_than_sqlite_can_hold_is_refused_not_a_500(client):
    """SQLite's INTEGER is 64-bit and the driver raises OverflowError on
    anything wider."""
    huge = str(2**64)
    for method, path in [
        ("GET", f"/api/instruments/{huge}"),
        ("DELETE", f"/api/instruments/{huge}"),
        ("GET", f"/api/scores/{huge}"),
    ]:
        response = client.request(method, path)
        assert response.status_code == 422, (method, path, response.status_code)


def test_an_oversized_id_in_a_request_body_is_refused(client):
    response = client.patch("/api/scores/1", json={"instrument_id": 2**64})
    assert response.status_code == 422


def test_a_zero_or_negative_id_is_refused(client):
    assert client.get("/api/instruments/0").status_code == 422
    assert client.get("/api/instruments/-1").status_code == 422


def test_an_ordinary_missing_id_is_still_a_404(client):
    assert client.get("/api/instruments/999").status_code == 404


# ------------------------------------------------------------ the limits


def test_the_limits_served_are_the_constants_a_save_is_checked_against(client):
    served = client.get("/api/instruments/limits").json()
    assert served == instruments.limits()
    assert (served["min_strings"], served["max_strings"]) == (
        instruments.MIN_STRINGS, instruments.MAX_STRINGS)
    assert (served["min_frets"], served["max_frets"]) == (
        instruments.MIN_FRETS, instruments.MAX_FRETS)
    assert (served["min_reference_hz"], served["max_reference_hz"]) == (
        instruments.MIN_REFERENCE_HZ, instruments.MAX_REFERENCE_HZ)
    assert served["default_reference_hz"] == instruments.DEFAULT_REFERENCE_HZ
    assert served["max_name_chars"] == instruments.MAX_NAME_CHARS
    assert (served["min_midi"], served["max_midi"]) == (instruments.MIN_MIDI, instruments.MAX_MIDI)


def test_a_save_at_each_served_bound_is_accepted_and_one_past_it_is_refused(client):
    """Bounds read from the response, so a client is held to what it's handed."""
    limits = client.get("/api/instruments/limits").json()

    def status(**overrides):
        return client.post("/api/instruments", json={**GUITAR, **overrides}).status_code

    def strings(pitches):
        return {"string_count": len(pitches), "string_pitches": pitches}

    most = ["E2"] * limits["max_strings"]
    assert status(**strings(most)) == 200
    assert status(**strings(most + ["E2"])) == 422
    assert status(**strings(["E2"] * limits["min_strings"])) == 200

    for frets, expected in (
        (limits["max_frets"], 200), (limits["max_frets"] + 1, 422),
        (limits["min_frets"], 200), (limits["min_frets"] - 1, 422),
    ):
        assert status(fret_count=frets, capo=0) == expected, frets

    for hz, expected in (
        (limits["max_reference_hz"], 200), (limits["max_reference_hz"] + 0.5, 422),
        (limits["min_reference_hz"], 200), (limits["min_reference_hz"] - 0.5, 422),
    ):
        assert status(reference_pitch=hz) == expected, hz

    assert status(name="n" * limits["max_name_chars"]) == 200
    assert status(name="n" * (limits["max_name_chars"] + 1)) == 422

    lowest = instruments.spell_midi(limits["min_midi"])
    highest = instruments.spell_midi(limits["max_midi"])
    assert status(**strings([lowest, highest])) == 200
    assert status(**strings([instruments.spell_midi(limits["min_midi"] - 1)])) == 422
    assert status(**strings([instruments.spell_midi(limits["max_midi"] + 1)])) == 422


@pytest.mark.parametrize(
    "name",
    ["E2", "e2", "F#2", "Gbb3", "C##4", "B-1", "G9", "E", "H2", "E2.5", "E#b2", "#E2",
     "E\u0662", "E2x", " E2 ", "\tE2\n", "E2\n\n", "Eb10", "",
     # Whitespace to Python's str.strip but not JavaScript's trim, or the other
     # way round; neither is allowed around a name.
     "E2\u001c", "E2\u001f", "E2\u0085", "\u0085E2", "E2\ufeff", "\ufeffE2", "E2\u00a0"],
)
def test_the_served_pitch_grammar_is_the_one_a_save_parses_with(client, name):
    """The editor checks raw strings against this pattern untrimmed, so it must accept
    exactly what a save does: no non-ASCII digits, and fullmatch (ECMAScript `$`)."""
    limits = instruments.limits()
    pattern = re.compile(limits["pitch_pattern"])
    try:
        midi = musicxml.tuning_midi(name)
    except ValueError:
        midi = None
    assert bool(pattern.fullmatch(name)) is (midi is not None)
    in_range = midi is not None and limits["min_midi"] <= midi <= limits["max_midi"]
    saved = client.post("/api/instruments", json={
        **GUITAR, "string_count": 1, "string_pitches": [name]}).status_code
    assert saved == (200 if in_range else 422)


def test_the_served_pitch_groups_name_what_each_group_holds():
    limits = instruments.limits()
    m = re.compile(limits["pitch_pattern"]).fullmatch(" Gbb3 ")
    assert dict(zip(limits["pitch_groups"], m.groups(), strict=True)) == {
        "step": "G", "accidentals": "bb", "octave": "3"}


def test_the_served_name_pattern_names_exactly_what_a_name_loses():
    """Python's re can't read \\p{Cf}, so the pattern is checked by what it
    names against every code point names.clean_name drops."""
    pattern = instruments.limits()["name_ignored_pattern"]
    assert pattern == "[\\x00-\\x1f\\x7f-\\x9f\\p{Cf}\\p{Cs}]"
    named = set(range(0x00, 0x20)) | set(range(0x7F, 0xA0))
    dropped = set()
    for cp in range(0x110000):
        ch = chr(cp)
        if unicodedata.category(ch) in ("Cf", "Cs"):
            named.add(cp)
        if names.clean_name(f"a{ch}b", what="a thing", max_chars=3) == "ab":
            dropped.add(cp)
    assert dropped == named


# ------------------------------------------------- a score's instrument


def test_a_score_can_reference_an_instrument(app_env, insert_score):
    conn = db.connect()
    score_id = insert_score(conn, "a.pdf")
    guitar = instrument_routes.create_instrument(make())
    patched = score_routes.patch_score(score_id, api_models.ScorePatch(instrument_id=guitar["id"]))
    assert patched["instrument_id"] == guitar["id"]
    assert score_routes.get_score(score_id)["instrument_id"] == guitar["id"]


def test_a_score_cannot_reference_an_instrument_that_does_not_exist(app_env, insert_score):
    conn = db.connect()
    score_id = insert_score(conn, "a.pdf")
    with pytest.raises(HTTPException) as exc_info:
        score_routes.patch_score(score_id, api_models.ScorePatch(instrument_id=999))
    assert exc_info.value.status_code == 404


def test_a_scores_instrument_can_be_cleared(app_env, insert_score):
    conn = db.connect()
    score_id = insert_score(conn, "a.pdf")
    guitar = instrument_routes.create_instrument(make())
    score_routes.patch_score(score_id, api_models.ScorePatch(instrument_id=guitar["id"]))
    cleared = score_routes.patch_score(score_id, api_models.ScorePatch(instrument_id=None))
    assert cleared["instrument_id"] is None


def test_patching_something_else_leaves_the_instrument_alone(app_env, insert_score):
    conn = db.connect()
    score_id = insert_score(conn, "a.pdf")
    guitar = instrument_routes.create_instrument(make())
    score_routes.patch_score(score_id, api_models.ScorePatch(instrument_id=guitar["id"]))
    patched = score_routes.patch_score(score_id, api_models.ScorePatch(title="Renamed"))
    assert patched["title"] == "Renamed"
    assert patched["instrument_id"] == guitar["id"]


def test_deleting_an_instrument_leaves_its_scores_in_place(app_env, insert_score):
    """The reference is dropped; the score stays."""
    conn = db.connect()
    score_id = insert_score(conn, "a.pdf")
    guitar = instrument_routes.create_instrument(make())
    score_routes.patch_score(score_id, api_models.ScorePatch(instrument_id=guitar["id"]))
    result = instrument_routes.delete_instrument(guitar["id"])
    # Reported, since those scores were written for it.
    assert result["scores_unlinked"] == 1
    score = score_routes.get_score(score_id)
    assert score["instrument_id"] is None


def _editor_source() -> str:
    return (
        Path(__file__).resolve().parents[2] / "web" / "src" / "lib" / "pitch.js"
    ).read_text(encoding="utf-8")


# Every numeric constant web/src/lib/pitch.js mirrors from this module, both ways:
# pitch.js may export no other.
MIRRORED_CONSTANTS = [
    "DEFAULT_REFERENCE_HZ",
    "MIN_MIDI",
    "MAX_MIDI",
    "REFERENCE_MIDI",
]


def test_the_constants_the_editor_mirrors_match_the_ones_here():
    """pitch.js keeps these for the trainers' local pitch arithmetic; a regex over the
    source catches a bound edited on one side only."""
    found = dict(re.findall(r"export const ([A-Z][A-Z0-9_]*) = ([\d.]+);", _editor_source()))
    assert set(found) == set(MIRRORED_CONSTANTS), (
        "the editor's numeric constants and MIRRORED_CONSTANTS have diverged"
    )
    for name in MIRRORED_CONSTANTS:
        assert float(found[name]) == float(getattr(instruments, name)), name


def test_the_editors_local_pitch_grammar_is_the_servers():
    """pitch.js's local grammar (for the trainers) is the same text as the
    served one."""
    source = _editor_source()
    literal = re.search(r"^const PITCH_NAME = /(.*)/;$", source, re.MULTILINE)
    assert literal, "could not find PITCH_NAME in pitch.js"
    assert literal.group(1) == musicxml.PITCH_NAME_PATTERN
    groups = re.search(r"^const PITCH_GROUPS = \[([^\]]*)\];$", source, re.MULTILINE)
    assert groups, "could not find PITCH_GROUPS in pitch.js"
    assert tuple(re.findall(r'"([^"]+)"', groups.group(1))) == musicxml.PITCH_NAME_GROUPS


def test_the_editors_pitch_spelling_matches_the_servers():
    """pitch.js's twelve pitch-class names match spell_pitch with no key
    signature, for every MIDI note."""
    match = re.search(r"PITCH_CLASS_NAMES = \[([^\]]*)\]", _editor_source())
    assert match, "could not find PITCH_CLASS_NAMES in instruments.svelte.js"
    names = re.findall(r'"([^"]+)"', match.group(1))
    assert len(names) == 12
    for midi in range(0, 128):
        octave = midi // 12 - 1
        assert f"{names[midi % 12]}{octave}" == instruments.spell_midi(midi), midi


def _instrument_foreign_key(conn):
    return next(
        (
            dict(r)
            for r in conn.execute("PRAGMA foreign_key_list(scores)")
            if r["from"] == "instrument_id"
        ),
        None,
    )


def test_the_instrument_column_is_added_to_a_database_that_predates_it(app_env):
    """CREATE TABLE IF NOT EXISTS doesn't touch an existing table, so the column is
    added explicitly. Asserts the FOREIGN KEY, which table_info's name doesn't show."""
    conn = db.connect()
    conn.execute("ALTER TABLE scores DROP COLUMN instrument_id")
    conn.commit()
    assert "instrument_id" not in {r["name"] for r in conn.execute("PRAGMA table_info(scores)")}
    assert _instrument_foreign_key(conn) is None

    db.init_db()

    assert "instrument_id" in {r["name"] for r in conn.execute("PRAGMA table_info(scores)")}
    key = _instrument_foreign_key(conn)
    assert key is not None, "the column came back without its foreign key"
    assert key["table"] == "instruments"
    assert key["to"] == "id"
    assert key["on_delete"] == "SET NULL"


def test_a_dangling_instrument_id_is_refused_by_the_database(app_env, insert_score):
    import sqlite3

    conn = db.connect()
    score_id = insert_score(conn, "a.pdf")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE scores SET instrument_id = 9999 WHERE id = ?", (score_id,))


def test_a_column_present_without_its_foreign_key_stops_startup(app_env):
    """SQLite can't add a constraint to an existing column, so startup can't
    repair it and refuses."""
    conn = db.connect()
    conn.execute("ALTER TABLE scores DROP COLUMN instrument_id")
    conn.execute("ALTER TABLE scores ADD COLUMN instrument_id TEXT")
    conn.commit()
    with pytest.raises(RuntimeError) as exc_info:
        db.init_db()
    message = str(exc_info.value)
    assert "missing the link" in message
    # The message must say it isn't the user's fault, invite a report, and name
    # the backup before anything that loses data.
    assert "cannot happen through normal use" in message
    assert "report it to the maintainer" in message
    assert message.index("backup") < message.index("PERMANENTLY DISCARDS")
    assert "sheet music is not affected" in message


def test_the_schema_version_is_stamped(app_env):
    conn = db.connect()
    # A literal on purpose: reading only db.SCHEMA_VERSION would agree with anything.
    assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION == 5


def test_a_database_from_a_newer_release_stops_startup(app_env):
    """Writing blind to a newer schema is how a downgrade loses data."""
    conn = db.connect()
    conn.execute(f"PRAGMA user_version = {db.SCHEMA_VERSION + 1}")
    conn.commit()
    with pytest.raises(RuntimeError) as exc_info:
        db.init_db()
    assert "newer release" in str(exc_info.value)


def test_a_database_from_a_newer_release_is_not_written_to_at_all(app_env, tmp_path, monkeypatch):
    """The refusal comes before the schema script: executescript() commits as
    it goes."""
    fresh = tmp_path / "from_the_future.db"
    monkeypatch.setattr(db, "DB_PATH", fresh)
    db._local.conn = None
    conn = db.connect()
    conn.execute(f"PRAGMA user_version = {db.SCHEMA_VERSION + 1}")
    conn.commit()

    with pytest.raises(RuntimeError):
        db.init_db()

    tables = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master")}
    assert tables == set(), f"the refused startup still created {sorted(tables)}"


def test_running_init_db_again_changes_nothing(app_env):
    """It runs on every startup."""
    conn = db.connect()
    before = conn.execute("SELECT sql FROM sqlite_master ORDER BY name").fetchall()
    db.init_db()
    db.init_db()
    after = conn.execute("SELECT sql FROM sqlite_master ORDER BY name").fetchall()
    assert [r["sql"] for r in before] == [r["sql"] for r in after]


# ---------------------------------------------------------------- kind


def test_kind_defaults_to_string(app_env):
    created = instrument_routes.create_instrument(make())
    assert created["kind"] == "string"


def test_every_preset_is_a_string_instrument(app_env):
    assert {p["kind"] for p in instruments.presets()} == {"string"}


def test_an_unimplemented_kind_is_rejected(app_env):
    """`fretted: False` means an unfretted string instrument; `kind` is what a
    piano would use."""
    with pytest.raises(HTTPException) as exc_info:
        instrument_routes.create_instrument(make(kind="keyboard"))
    assert exc_info.value.status_code == 422
    assert "kind" in exc_info.value.detail


# ------------------------------------------------- stored spelling


@pytest.mark.parametrize(
    "typed,stored",
    [
        ("e2", "E2"),
        ("f#2", "F#2"),
        ("eb3", "Eb3"),
        (" g3 ", "G3"),
    ],
)
def test_a_pitch_is_stored_in_one_spelling(app_env, typed, stored):
    """"e2" is stored as "E2", so comparisons by name (presets,
    tabextract.DEFAULT_TUNING) match."""
    created = instrument_routes.create_instrument(
        make(string_count=1, string_pitches=[typed], fret_count=12)
    )
    assert created["string_pitches"] == [stored]
    assert created["strings"][0]["pitch"] == stored


def test_the_choice_of_accidental_is_kept_as_written(app_env):
    """Eb and D# are the same pitch but a real distinction: canonical case,
    not canonical spelling."""
    flat = instrument_routes.create_instrument(
        make(name="Flat", string_count=1, string_pitches=["Eb3"], fret_count=12)
    )
    sharp = instrument_routes.create_instrument(
        make(name="Sharp", string_count=1, string_pitches=["D#3"], fret_count=12)
    )
    assert flat["string_pitches"] == ["Eb3"]
    assert sharp["string_pitches"] == ["D#3"]
    assert flat["strings"][0]["midi"] == sharp["strings"][0]["midi"]
