"""The transcription endpoints, against engraved fixtures; the end-to-end tests at the
bottom skip without the library."""
import json
import os
import time

import pytest
from fastapi import HTTPException

from fermata import api, api_models, config, db, library_ops
from fermata.routes import instruments as instrument_routes
from fermata.routes import scores as score_routes
from fermata.routes import transcription as transcription_routes

# Passes save_transcription's XSD check (#188) when FERMATA_MUSICXML_XSD is set:
# part-list is required, so a bare `<score-partwise/>` wouldn't.
MINIMAL_VALID_MUSICXML = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<score-partwise version="4.0">'
    '<part-list><score-part id="P1"><part-name>Music</part-name></score-part></part-list>'
    '<part id="P1"><measure number="1"/></part>'
    "</score-partwise>"
)


def test_edited_transcription_survives_re_extraction(app_env, extractable_pdf, monkeypatch, insert_score):
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", extractable_pdf.parent)
    conn = db.connect()
    score_id = insert_score(conn, extractable_pdf.name)

    first = transcription_routes.transcribe(score_id, body=None)
    assert first["source"] == "extracted"
    assert first["bars"] > 0
    assert first["notes"] > 0

    edited_content = '\\title "hand edited"\n.\n:4 0.1 |'
    edited = transcription_routes.save_transcription(score_id, api_models.TranscriptionEditIn(content=edited_content))
    assert edited["source"] == "edited"
    assert edited["content"] == edited_content

    current = transcription_routes.get_transcription(score_id)
    assert current["source"] == "edited"
    assert current["content"] == edited_content

    # Re-extracting updates the extracted row only, never the edited one.
    second = transcription_routes.transcribe(score_id, body=None)
    assert second["source"] == "extracted"

    still_current = transcription_routes.get_transcription(score_id)
    assert still_current["source"] == "edited"
    assert still_current["content"] == edited_content

    rows = conn.execute(
        "SELECT source FROM transcriptions WHERE score_id = ? ORDER BY source", (score_id,)
    ).fetchall()
    assert {r["source"] for r in rows} == {"edited", "extracted"}


def test_how_the_meter_key_and_tuning_were_obtained_survives_a_reload(
    app_env, extractable_pdf, monkeypatch, insert_score
):
    """Whether meter, key and tuning were read or assumed is stored, so GET
    returns what POST did."""
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", extractable_pdf.parent)
    conn = db.connect()
    score_id = insert_score(conn, extractable_pdf.name)

    posted = transcription_routes.transcribe(score_id, body=None)
    # the fixture's meter and key are decoded, so "read" is the true answer
    assert posted["time_signature_source"] == "glyph-decoded"
    assert posted["time_signature"] == [4, 4]
    assert posted["key_signature_source"] == "glyph-decoded"
    # no printed tuning, so the standard strings and nothing unread (#80)
    assert posted["tuning_label"] is None
    assert posted["tuning"] == ["E2", "A2", "D3", "G3", "B3", "E4"]
    assert posted["tuning_unread"] == []
    # and recorded as assumed (#80)
    assert posted["tuning_source"] == "assumed standard"

    fetched = transcription_routes.get_transcription(score_id)
    for key in (
        "time_signature",
        "time_signature_source",
        "key_fifths",
        "key_signature_source",
        "tuning",
        "tuning_label",
        "tuning_source",
        "tuning_unread",
    ):
        assert fetched[key] == posted[key], key

    # A hand edit measures nothing, so these are "not recorded": a client merging
    # this response mustn't keep provenance for replaced content.
    edited = transcription_routes.save_transcription(
        score_id, api_models.TranscriptionEditIn(content='\\title "hand edited"\n.\n:4 0.1 |')
    )
    for key in (
        "time_signature",
        "time_signature_source",
        "tuning",
        "tuning_label",
        "tuning_source",
        "tuning_unread",
    ):
        assert edited[key] is None, key


def test_an_assigned_instruments_tuning_is_used_over_the_page_and_survives_reload(
    app_env, engraved, monkeypatch, insert_score
):
    """An assigned DADGAD instrument wins over the drop_d fixture's printed
    "Drop D", and the tuning source survives a reload."""
    drop_d = engraved("drop_d")
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", drop_d.parent)
    conn = db.connect()
    score_id = insert_score(conn, drop_d.name)

    instrument = instrument_routes.create_instrument(api_models.InstrumentIn(
        name="My DADGAD guitar",
        fretted=True,
        string_count=6,
        string_pitches=["D2", "A2", "D3", "G3", "A3", "D4"],
        fret_count=22,
    ))
    conn.execute("UPDATE scores SET instrument_id = ? WHERE id = ?",
                 (instrument["id"], score_id))
    conn.commit()

    posted = transcription_routes.transcribe(score_id, body=None)
    assert posted["tuning"] == ["D2", "A2", "D3", "G3", "A3", "D4"]
    assert posted["tuning_source"] == "instrument"
    # the printed Drop D name isn't adopted
    assert posted["tuning_label"] is None

    fetched = transcription_routes.get_transcription(score_id)
    assert fetched["tuning"] == posted["tuning"]
    assert fetched["tuning_source"] == "instrument"


def test_choosing_an_instrument_keeps_the_transcription_until_it_is_transcribed_again(
    app_env, engraved, monkeypatch, insert_score
):
    """Choosing an instrument keeps the stored transcription; the next transcribe
    uses it, and clearing it gives back what the page alone gave."""
    drop_d = engraved("drop_d")
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", drop_d.parent)
    conn = db.connect()
    score_id = insert_score(conn, drop_d.name)
    first = transcription_routes.transcribe(score_id, body=None)
    assert first["tuning_source"] == "label"

    dadgad = ["D2", "A2", "D3", "G3", "A3", "D4"]
    instrument = instrument_routes.create_instrument(api_models.InstrumentIn(
        name="DADGAD guitar", fretted=True, string_count=6, string_pitches=dadgad, fret_count=22,
    ))
    patched = score_routes.patch_score(
        score_id, api_models.ScorePatch(instrument_id=instrument["id"]))
    assert patched["instrument_id"] == instrument["id"]
    assert score_routes.get_score(score_id)["instrument_id"] == instrument["id"]

    kept = transcription_routes.get_transcription(score_id)
    assert (kept["content"], kept["tuning_source"]) == (first["content"], "label")

    again = transcription_routes.transcribe(score_id, body=None)
    assert (again["tuning"], again["tuning_source"]) == (dadgad, "instrument")

    score_routes.patch_score(score_id, api_models.ScorePatch(instrument_id=None))
    assert score_routes.get_score(score_id)["instrument_id"] is None
    back = transcription_routes.transcribe(score_id, body=None)
    assert back["content"] == first["content"]
    assert back["tuning_source"] == "label"


def test_get_transcription_404_when_none_exists(app_env, insert_score):
    conn = db.connect()
    score_id = insert_score(conn, "nope.pdf")
    with pytest.raises(HTTPException) as exc_info:
        transcription_routes.get_transcription(score_id)
    assert exc_info.value.status_code == 404


def test_a_repeat_get_is_a_304_until_the_transcription_changes(app_env, insert_score):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    app = FastAPI()
    app.include_router(api.router)
    client = TestClient(app)
    score_id = insert_score(db.connect(), "etag.pdf")
    url = f"/api/scores/{score_id}/transcription"
    client.put(url, json={"content": ":4 0.0 |"})

    first = client.get(url)
    etag = first.headers["etag"]
    again = client.get(url, headers={"If-None-Match": etag})
    assert again.status_code == 304 and again.content == b""

    client.put(url, json={"content": ":4 1.0 |"})
    after = client.get(url, headers={"If-None-Match": etag})
    assert after.status_code == 200
    assert after.headers["etag"] != etag and after.json()["content"] == ":4 1.0 |"


def test_has_transcription_flag_is_batched_and_accurate(app_env, extractable_pdf, monkeypatch, insert_score):
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", extractable_pdf.parent)
    conn = db.connect()
    score_id = insert_score(conn, extractable_pdf.name)

    before = score_routes.get_score(score_id)
    assert before["has_transcription"] is False

    transcription_routes.transcribe(score_id, body=None)

    after = score_routes.get_score(score_id)
    assert after["has_transcription"] is True

    listed = {row["id"]: row["has_transcription"] for row in score_routes.list_scores()}
    assert listed[score_id] is True


def test_transcribe_rejects_non_extractable_pdf(app_env, non_extractable_pdf, monkeypatch, insert_score):
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", non_extractable_pdf.parent)
    conn = db.connect()
    score_id = insert_score(conn, non_extractable_pdf.name)
    with pytest.raises(HTTPException) as exc_info:
        transcription_routes.transcribe(score_id, body=None)
    assert exc_info.value.status_code == 422


def test_transcription_analysis_endpoint(app_env, score_a_pdf, monkeypatch, insert_score):
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", score_a_pdf.parent)
    conn = db.connect()
    score_id = insert_score(conn, score_a_pdf.name)
    analysis = transcription_routes.get_transcription_analysis(score_id)
    assert analysis["extractable"] is True
    assert analysis["tab_staff_count"] >= 5


@pytest.mark.parametrize(
    "time_signature",
    [
        (0, 4),  # numerator below 1
        (33, 4),  # numerator above 32
        (4, 0),  # zero denominator
        (4, 3),  # denominator not a power of two
        (4, 6),  # denominator not a power of two
    ],
)
def test_transcribe_rejects_invalid_time_signature(
    app_env, extractable_pdf, monkeypatch, insert_score, time_signature
):
    """An invalid meter is refused before it reaches \\ts, which alphaTab rejects."""
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", extractable_pdf.parent)
    conn = db.connect()
    score_id = insert_score(conn, extractable_pdf.name)
    with pytest.raises(HTTPException) as exc_info:
        transcription_routes.transcribe(score_id, body=api_models.TranscribeIn(time_signature=time_signature))
    assert exc_info.value.status_code == 422


def test_transcribe_accepts_valid_time_signature(app_env, engraved, monkeypatch, insert_score):
    """A supplied meter is used where none is printed (tab_only)."""
    tab_only = engraved("tab_only")
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", tab_only.parent)
    conn = db.connect()
    score_id = insert_score(conn, tab_only.name)
    result = transcription_routes.transcribe(score_id, body=api_models.TranscribeIn(time_signature=(6, 8)))
    assert result["source"] == "extracted"
    assert result["time_signature"] == [6, 8]
    assert result["time_signature_source"] == "manual override"


def test_a_supplied_time_signature_does_not_replace_one_read_off_the_page(
        app_env, extractable_pdf, monkeypatch, insert_score):
    """A meter the page prints wins over a supplied one."""
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", extractable_pdf.parent)
    conn = db.connect()
    score_id = insert_score(conn, extractable_pdf.name)
    result = transcription_routes.transcribe(score_id, body=api_models.TranscribeIn(time_signature=(6, 8)))
    assert result["time_signature"] == [4, 4]
    assert result["time_signature_source"] == "glyph-decoded"
    assert any("supplied time signature 6/8 was not used" in w for w in result["warnings"])


def test_delete_transcription_reverts_to_extracted(app_env, extractable_pdf, monkeypatch, insert_score):
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", extractable_pdf.parent)
    conn = db.connect()
    score_id = insert_score(conn, extractable_pdf.name)

    transcription_routes.transcribe(score_id, body=None)
    edited_content = '\\title "hand edited"\n.\n:4 0.1 |'
    transcription_routes.save_transcription(score_id, api_models.TranscriptionEditIn(content=edited_content))

    current = transcription_routes.get_transcription(score_id)
    assert current["source"] == "edited"

    # Deleting the edit reverts to the extracted row, which stays.
    after_delete = transcription_routes.delete_transcription(score_id)
    assert after_delete["source"] == "extracted"

    reverted = transcription_routes.get_transcription(score_id)
    assert reverted["source"] == "extracted"
    assert reverted["content"] != edited_content

    rows = conn.execute(
        "SELECT source FROM transcriptions WHERE score_id = ?", (score_id,)
    ).fetchall()
    assert {r["source"] for r in rows} == {"extracted"}

    # a second delete is a no-op, not an error
    again = transcription_routes.delete_transcription(score_id)
    assert again["source"] == "extracted"


def test_delete_transcription_404_when_none_exists(app_env, insert_score):
    conn = db.connect()
    score_id = insert_score(conn, "nope.pdf")
    with pytest.raises(HTTPException) as exc_info:
        transcription_routes.delete_transcription(score_id)
    assert exc_info.value.status_code == 404

    with pytest.raises(HTTPException) as exc_info2:
        transcription_routes.delete_transcription(score_id)
    assert exc_info2.value.status_code == 404


# The stored format


def test_extraction_is_stored_as_musicxml(app_env, extractable_pdf, monkeypatch, insert_score):
    """The row carries its own format, so the reader doesn't assume one."""
    import xml.etree.ElementTree as ET

    monkeypatch.setattr(library_ops, "LIBRARY_DIR", extractable_pdf.parent)
    conn = db.connect()
    score_id = insert_score(conn, extractable_pdf.name)

    result = transcription_routes.transcribe(score_id, body=None)
    assert result["format"] == "musicxml"
    root = ET.fromstring(result["content"])
    assert root.tag == "score-partwise"
    assert root.get("version") == "4.0"
    assert result["key_signature_source"] == "glyph-decoded"

    fetched = transcription_routes.get_transcription(score_id)
    assert fetched["format"] == "musicxml"
    assert fetched["content"] == result["content"]


def test_an_alphatex_edit_is_stored_and_returned_as_alphatex(
    app_env, extractable_pdf, monkeypatch, insert_score
):
    """The renderer dispatches on the row's format, so an edit keeps its own."""
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", extractable_pdf.parent)
    conn = db.connect()
    score_id = insert_score(conn, extractable_pdf.name)
    transcription_routes.transcribe(score_id, body=None)

    tex = '\title "hand edited"\n.\n:4 0.1 |'
    edited = transcription_routes.save_transcription(score_id, api_models.TranscriptionEditIn(content=tex))
    assert edited["format"] == "alphatex"
    assert transcription_routes.get_transcription(score_id)["format"] == "alphatex"
    # the extracted row underneath is untouched and still MusicXML
    row = conn.execute(
        "SELECT format FROM transcriptions WHERE score_id = ? AND source = 'extracted'",
        (score_id,),
    ).fetchone()
    assert row["format"] == "musicxml"


def test_an_edit_format_is_sniffed_when_the_client_does_not_say(app_env, insert_score):
    """With no `format`, it is sniffed from the content."""
    conn = db.connect()
    score_id = insert_score(conn, "x.pdf")
    saved = transcription_routes.save_transcription(
        score_id, api_models.TranscriptionEditIn(content=MINIMAL_VALID_MUSICXML))
    assert saved["format"] == "musicxml"
    tex = ":4 0.1 |"
    saved = transcription_routes.save_transcription(score_id, api_models.TranscriptionEditIn(content=tex))
    assert saved["format"] == "alphatex"


def test_an_explicit_edit_format_wins_over_the_sniff(app_env, insert_score):
    """A stated format wins over the sniff. The reverse direction is in
    test_pasting_alphatex_over_a_musicxml_row_stores_it_as_alphatex."""
    conn = db.connect()
    score_id = insert_score(conn, "x.pdf")
    saved = transcription_routes.save_transcription(
        score_id, api_models.TranscriptionEditIn(content="<not actually xml", format="alphatex"))
    assert saved["format"] == "alphatex"


def test_an_unknown_edit_format_is_rejected(app_env, insert_score):
    conn = db.connect()
    score_id = insert_score(conn, "x.pdf")
    with pytest.raises(HTTPException) as exc_info:
        transcription_routes.save_transcription(
            score_id, api_models.TranscriptionEditIn(content=":4 0.1 |", format="lilypond"))
    assert exc_info.value.status_code == 422


# Two people editing the same score at once (#267). datetime('now') has one-second
# resolution, so updated_at comes from _edit_stamp.


def _put(score_id, content, expected=None):
    """One save: the content and the updated_at the client loaded, or None for no precondition."""
    return transcription_routes.save_transcription(
        score_id,
        api_models.TranscriptionEditIn(content=content, expected_updated_at=expected),
    )


def test_a_client_can_save_over_and_over_by_echoing_what_it_last_got_back(
    app_env, insert_score
):
    """Each save echoes the value the previous save returned, not the one loaded."""
    conn = db.connect()
    score_id = insert_score(conn, "x.pdf")

    # the first save: no row yet, so no precondition
    first = _put(score_id, ':4 0.1 |')
    loaded = transcription_routes.get_transcription(score_id)
    assert loaded["updated_at"] == first["updated_at"]

    second = _put(score_id, ':4 0.3 |', expected=first["updated_at"])
    assert second["content"] == ':4 0.3 |'
    third = _put(score_id, ':4 0.5 |', expected=second["updated_at"])
    assert third["content"] == ':4 0.5 |'
    assert transcription_routes.get_transcription(score_id)["content"] == ':4 0.5 |'


def test_two_saves_inside_one_second_both_land(app_env, insert_score):
    """Three saves inside one second each move updated_at forward (_edit_stamp)."""
    conn = db.connect()
    score_id = insert_score(conn, "x.pdf")
    started = time.monotonic()
    first = _put(score_id, ':4 0.1 |')
    second = _put(score_id, ':4 0.3 |', expected=first["updated_at"])
    third = _put(score_id, ':4 0.5 |', expected=second["updated_at"])
    assert time.monotonic() - started < 1.0, "the three saves did not land inside one second"

    assert first["updated_at"] != second["updated_at"] != third["updated_at"]
    assert first["updated_at"] < second["updated_at"] < third["updated_at"]
    assert transcription_routes.get_transcription(score_id)["content"] == ':4 0.5 |'


def test_a_stale_second_save_inside_the_same_second_is_still_refused(app_env, insert_score):
    """A stale value written less than a second ago is still refused; nothing
    sleeps, because sub-second handling is what's tested."""
    conn = db.connect()
    score_id = insert_score(conn, "x.pdf")
    seed = _put(score_id, ':4 0.1 |')
    both_loaded = seed["updated_at"]

    a_saved = _put(score_id, ':4 0.3 |', expected=both_loaded)
    assert a_saved["updated_at"] != both_loaded, (
        "a save inside the same second left updated_at unchanged, so no "
        "precondition built on it can refuse anything")

    with pytest.raises(HTTPException) as exc_info:
        _put(score_id, ':4 0.5 |', expected=both_loaded)
    assert exc_info.value.status_code == 409
    assert transcription_routes.get_transcription(score_id)["content"] == ':4 0.3 |'


def test_a_save_holding_a_value_someone_else_replaced_is_refused(app_env, insert_score):
    """A and B both load, A saves, B saves what it loaded: B gets 409, A's content stands."""
    conn = db.connect()
    score_id = insert_score(conn, "x.pdf")
    _put(score_id, '\\title "seed"\n.\n:4 0.1 |')

    a_loaded = transcription_routes.get_transcription(score_id)
    b_loaded = transcription_routes.get_transcription(score_id)
    assert a_loaded["updated_at"] == b_loaded["updated_at"], "both clients loaded the same row"

    a_saved = _put(score_id, '\\title "A"\n.\n:4 0.3 |', expected=a_loaded["updated_at"])
    assert a_saved["source"] == "edited"

    with pytest.raises(HTTPException) as exc_info:
        _put(score_id, '\\title "B"\n.\n:4 0.5 |', expected=b_loaded["updated_at"])
    assert exc_info.value.status_code == 409

    # Nothing was written, not even the stamp, which would break A's next save.
    current = transcription_routes.get_transcription(score_id)
    assert current["content"] == '\\title "A"\n.\n:4 0.3 |'
    assert current["updated_at"] == a_saved["updated_at"]

    # and A can still save on top of its own row
    again = _put(score_id, '\\title "A again"\n.\n:4 0.7 |', expected=a_saved["updated_at"])
    assert again["content"] == '\\title "A again"\n.\n:4 0.7 |'


def test_the_refusal_names_what_is_stored_now(app_env, insert_score):
    """The 409 body names the current updated_at and source, so the client can offer a real reload."""
    conn = db.connect()
    score_id = insert_score(conn, "x.pdf")
    seed = _put(score_id, ':4 0.1 |')
    winner = _put(score_id, ':4 0.3 |', expected=seed["updated_at"])

    with pytest.raises(HTTPException) as exc_info:
        _put(score_id, ':4 0.5 |', expected=seed["updated_at"])
    detail = exc_info.value.detail
    assert detail["error"] == "stale_transcription"
    assert detail["updated_at"] == winner["updated_at"]
    assert detail["source"] == "edited"
    assert isinstance(detail["message"], str) and detail["message"]


def test_two_concurrent_saves_holding_the_same_stamp_do_not_both_land(app_env, insert_score):
    """Exactly one of two overlapping same-stamp PUTs lands, over 5 rounds. Two
    TestClients because db.connect() caches a connection per thread."""
    import threading

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    app = FastAPI()
    app.include_router(api.router)
    # two clients, one app, one database: the request path a second tab takes
    client_a = TestClient(app)
    client_b = TestClient(app)

    conn = db.connect()
    score_id = insert_score(conn, "race.pdf")
    url = f"/api/scores/{score_id}/transcription"
    # seed an edited row: a save with no precondition is never refused
    client_a.put(url, json={"content": ":4 0.0 |"})

    for round_number in range(5):
        stamp = client_a.get(url).json()["updated_at"]
        barrier = threading.Barrier(2)
        responses = {}

        def _race(client, key, content):
            barrier.wait()
            responses[key] = client.put(
                url, json={"content": content, "expected_updated_at": stamp}
            )

        content_a = f":4 1.{round_number} |"
        content_b = f":4 2.{round_number} |"
        threads = [
            threading.Thread(target=_race, args=(client_a, "a", content_a)),
            threading.Thread(target=_race, args=(client_b, "b", content_b)),
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        statuses = sorted(r.status_code for r in responses.values())
        assert statuses == [200, 409], (
            f"round {round_number}: expected exactly one 200 and one 409, got "
            f"{[(k, r.status_code) for k, r in responses.items()]}"
        )
        winner_key = next(k for k, r in responses.items() if r.status_code == 200)
        loser_key = "b" if winner_key == "a" else "a"
        winner_content = content_a if winner_key == "a" else content_b
        winner_body = responses[winner_key].json()

        # the row holds the winner's content and stamp: the loser never wrote
        stored = client_a.get(url).json()
        assert stored["content"] == winner_content
        assert stored["updated_at"] == winner_body["updated_at"]

        # the 409 names the stamp the winner just wrote
        loser_detail = responses[loser_key].json()["detail"]
        assert loser_detail["updated_at"] == winner_body["updated_at"]
        assert loser_detail["source"] == "edited"


def test_a_save_holding_a_value_for_an_edit_that_was_reverted_is_refused(
    app_env, extractable_pdf, monkeypatch, insert_score
):
    """Refused rather than resurrected; the 409's null updated_at and source tell
    "reverted" from "someone else saved"."""
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", extractable_pdf.parent)
    conn = db.connect()
    score_id = insert_score(conn, extractable_pdf.name)
    transcription_routes.transcribe(score_id, body=None)  # an extraction to revert back TO

    edited = _put(score_id, ':4 0.1 |')
    transcription_routes.delete_transcription(score_id)

    with pytest.raises(HTTPException) as exc_info:
        _put(score_id, ':4 0.3 |', expected=edited["updated_at"])
    assert exc_info.value.status_code == 409
    assert exc_info.value.detail["updated_at"] is None
    assert exc_info.value.detail["source"] is None
    # still reverted: no edited row came back
    assert transcription_routes.get_transcription(score_id)["source"] == "extracted"


def test_a_save_with_no_precondition_still_overwrites_an_existing_edit(app_env, insert_score):
    """No precondition (an older client) overwrites whatever is stored, as
    save_transcription's docstring promises."""
    conn = db.connect()
    score_id = insert_score(conn, "x.pdf")
    _put(score_id, ':4 0.1 |')
    _put(score_id, ':4 0.3 |')  # no expected_updated_at anywhere in this test

    saved = _put(score_id, ':4 0.5 |')
    assert saved["content"] == ':4 0.5 |'
    assert transcription_routes.get_transcription(score_id)["content"] == ':4 0.5 |'
    # the model default is what lets an old client's body parse
    assert api_models.TranscriptionEditIn(content="x").expected_updated_at is None


def test_a_matching_precondition_saves_and_hands_back_the_new_value(app_env, insert_score):
    """A matching save returns the new value, which the next save echoes."""
    conn = db.connect()
    score_id = insert_score(conn, "x.pdf")
    first = _put(score_id, ':4 0.1 |')
    second = _put(score_id, ':4 0.3 |', expected=first["updated_at"])
    assert second["updated_at"] != first["updated_at"]
    assert second["updated_at"] == transcription_routes.get_transcription(score_id)["updated_at"]


def test_a_precondition_never_reaches_the_extracted_row(
    app_env, extractable_pdf, monkeypatch, insert_score
):
    """With only an extraction there's no edited row, so a precondition is
    refused, a save without one lands, and the extracted row's stamp never moves."""
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", extractable_pdf.parent)
    conn = db.connect()
    score_id = insert_score(conn, extractable_pdf.name)
    extracted = transcription_routes.transcribe(score_id, body=None)
    assert extracted["source"] == "extracted"

    with pytest.raises(HTTPException) as exc_info:
        _put(score_id, ':4 0.1 |', expected=extracted["updated_at"])
    assert exc_info.value.status_code == 409

    saved = _put(score_id, ':4 0.1 |')
    assert saved["source"] == "edited"
    still = conn.execute(
        "SELECT updated_at FROM transcriptions WHERE score_id = ? AND source = 'extracted'",
        (score_id,),
    ).fetchone()
    assert still["updated_at"] == extracted["updated_at"]


def test_a_stamp_written_by_the_old_code_can_still_be_echoed_back(app_env, insert_score):
    """An older release's whole-second stamp echoes back fine, and the next
    stamp sorts after it ('...:17.004' > '...:17')."""
    conn = db.connect()
    score_id = insert_score(conn, "x.pdf")
    conn.execute(
        """INSERT INTO transcriptions(score_id, format, content, source, updated_at)
           VALUES (?, 'alphatex', ':4 0.1 |', 'edited', '2026-01-01 12:00:00')""",
        (score_id,),
    )
    conn.commit()

    saved = _put(score_id, ':4 0.3 |', expected="2026-01-01 12:00:00")
    assert saved["content"] == ':4 0.3 |'
    assert saved["updated_at"] > "2026-01-01 12:00:00"

    with pytest.raises(HTTPException) as exc_info:
        _put(score_id, ':4 0.5 |', expected="2026-01-01 12:00:00")
    assert exc_info.value.status_code == 409


def test_a_write_always_moves_the_stamp_forward_even_when_the_clock_does_not(
    app_env, insert_score
):
    """A row stamped in the future (clock stepped back, restored backup) still
    gets a greater stamp on the next write."""
    conn = db.connect()
    score_id = insert_score(conn, "x.pdf")
    future = "2099-01-01 12:00:00.000"
    conn.execute(
        """INSERT INTO transcriptions(score_id, format, content, source, updated_at)
           VALUES (?, 'alphatex', ':4 0.1 |', 'edited', ?)""",
        (score_id, future),
    )
    conn.commit()

    saved = _put(score_id, ':4 0.3 |', expected=future)
    assert saved["updated_at"] > future
    # and the client can save straight on top of what it was handed
    again = _put(score_id, ':4 0.5 |', expected=saved["updated_at"])
    assert again["updated_at"] > saved["updated_at"]


# Server-side MusicXML validation of a hand edit (#188). The schema isn't in the repo,
# so the 422 test skips without FERMATA_MUSICXML_XSD.

# Octave 10 is outside the schema's 0-9 (Rule 11) in an otherwise valid
# document, so only the octave fails validation.
INVALID_MUSICXML_OUT_OF_RANGE_OCTAVE = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<score-partwise version="4.0">'
    '<part-list><score-part id="P1"><part-name>Music</part-name></score-part></part-list>'
    '<part id="P1"><measure number="1">'
    "<note><pitch><step>C</step><octave>10</octave></pitch>"
    "<duration>4</duration><type>quarter</type></note>"
    "</measure></part>"
    "</score-partwise>"
)


def test_an_invalid_musicxml_edit_is_rejected_when_a_schema_is_configured(
    app_env, insert_score, monkeypatch
):
    """With a schema configured, an out-of-range octave is refused with 422 and nothing stored."""
    path = os.environ.get("FERMATA_MUSICXML_XSD")
    if not path or not os.path.isfile(path):
        pytest.skip("FERMATA_MUSICXML_XSD not set to a musicxml.xsd")
    conn = db.connect()
    score_id = insert_score(conn, "x.pdf")

    with pytest.raises(HTTPException) as exc_info:
        transcription_routes.save_transcription(
            score_id, api_models.TranscriptionEditIn(content=INVALID_MUSICXML_OUT_OF_RANGE_OCTAVE))
    assert exc_info.value.status_code == 422

    row = conn.execute(
        "SELECT * FROM transcriptions WHERE score_id = ? AND source = 'edited'", (score_id,)
    ).fetchone()
    assert row is None


def test_a_valid_musicxml_edit_is_stored_when_a_schema_is_configured(app_env, insert_score):
    """With a schema configured, a valid edit is still stored."""
    path = os.environ.get("FERMATA_MUSICXML_XSD")
    if not path or not os.path.isfile(path):
        pytest.skip("FERMATA_MUSICXML_XSD not set to a musicxml.xsd")
    conn = db.connect()
    score_id = insert_score(conn, "x.pdf")

    saved = transcription_routes.save_transcription(
        score_id, api_models.TranscriptionEditIn(content=MINIMAL_VALID_MUSICXML))
    assert saved["format"] == "musicxml"
    row = conn.execute(
        "SELECT * FROM transcriptions WHERE score_id = ? AND source = 'edited'", (score_id,)
    ).fetchone()
    assert row is not None


def test_an_invalid_musicxml_edit_is_accepted_when_no_schema_is_configured(
    app_env, insert_score, monkeypatch
):
    """With no schema configured there's no validation: the same body is stored."""
    monkeypatch.setattr(config, "MUSICXML_XSD", "")
    conn = db.connect()
    score_id = insert_score(conn, "x.pdf")

    saved = transcription_routes.save_transcription(
        score_id, api_models.TranscriptionEditIn(content=INVALID_MUSICXML_OUT_OF_RANGE_OCTAVE))
    assert saved["format"] == "musicxml"
    row = conn.execute(
        "SELECT * FROM transcriptions WHERE score_id = ? AND source = 'edited'", (score_id,)
    ).fetchone()
    assert row is not None
    assert row["content"] == INVALID_MUSICXML_OUT_OF_RANGE_OCTAVE


def test_an_alphatex_edit_is_unaffected_by_the_schema_check(app_env, insert_score):
    """Only MusicXML goes through the XSD, so alphaTex saves whatever this run's schema setting."""
    conn = db.connect()
    score_id = insert_score(conn, "x.pdf")
    saved = transcription_routes.save_transcription(
        score_id, api_models.TranscriptionEditIn(content=":4 0.1 |", format="alphatex"))
    assert saved["format"] == "alphatex"


def test_pasting_alphatex_over_a_musicxml_row_stores_it_as_alphatex(
    app_env, extractable_pdf, monkeypatch, insert_score
):
    """An edit's format comes from what was typed, not the row it replaces; the
    viewer dispatches on it."""
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", extractable_pdf.parent)
    conn = db.connect()
    score_id = insert_score(conn, extractable_pdf.name)

    extracted = transcription_routes.transcribe(score_id, body=None)
    assert extracted["format"] == "musicxml"

    tex = '\title "hand edited"\n.\n:4 0.1 |'
    saved = transcription_routes.save_transcription(score_id, api_models.TranscriptionEditIn(content=tex))
    assert saved["format"] == "alphatex"
    assert transcription_routes.get_transcription(score_id)["format"] == "alphatex"

    # and the reverse: MusicXML pasted over an alphatex row
    saved = transcription_routes.save_transcription(
        score_id, api_models.TranscriptionEditIn(content=MINIMAL_VALID_MUSICXML))
    assert saved["format"] == "musicxml"


@pytest.mark.parametrize("content,expected", [
    ('<?xml version="1.0"?><score-partwise/>', "musicxml"),
    ("<score-partwise version=\"4.0\"/>", "musicxml"),
    ("<!DOCTYPE score-partwise><score-partwise/>", "musicxml"),
    ("<!-- a comment first --><score-partwise/>", "musicxml"),
    ("\n\n  <score-partwise/>", "musicxml"),
    ('\title "x"\n.\n:4 0.1 |', "alphatex"),
    (":4 0.1 |", "alphatex"),
    ("\tempo 88\n.\n:8 3.4{d} |", "alphatex"),
])
def test_edit_format_is_read_off_the_content(content, expected):
    """No alphaTex form begins with '<', so the leading character settles it."""
    assert transcription_routes._sniff_transcription_format(content) == expected


# Rule 8 conformance survives a reload


BAR_KEYS = ("bars_overfull", "bars_short", "bars_defective", "bars_measured",
            "bars_padded", "bars_unread", "notes_no_stem", "staves_no_stem",
            # mirrors _BAR_KEYS in routes/transcription.py, so each reload path is exercised
            "dots_unassigned", "dots_unassigned_no_candidate",
            "dots_unassigned_eliminated", "staves_dots_unassigned",
            "repeats_unread", "endings_unread", "endings_truncated",
            "form_marks_unanchored", "endings_incomplete",
            "unison_digits_shared",
            "coincident_unsplit_pairs", "staves_coincident_unsplit",
            "nav_marks_unanchored", "nav_marks_unresolved",
            "systems_unread",
            # staves_spacing_rhythm / staves_degraded_rhythm (#117): otherwise only
            # in rhythm_provenance, which is never stored
            "staves_spacing_rhythm", "staves_degraded_rhythm",
            # meter_digits_unreadable (#129)
            "meter_digits_unreadable",
            # tie_ends_unpaired (#81)
            "tie_ends_unpaired")
# Which bars, and how much silence: figures that exist only as data (the prose caps
# its bar list; `inferred_rest_quarters` must equal the `<forward>` durations).
BAR_DETAIL_KEYS = ("padded_bars", "unread_bars", "inferred_rest_quarters",
                   "spacing_bars", "degraded_bars",
                   "repeats_unread_bars", "endings_unread_bars",
                   "endings_truncated_bars", "form_marks_unanchored_bars",
                   "nav_marks_unresolved_bars",
                   # pages, not bars: an unread system has no bar numbers (#152)
                   "systems_unread_pages",
                   # (#81)
                   "tie_ends_unpaired_bars")


def test_bar_conformance_survives_a_reload(app_env, engraved, monkeypatch, insert_score):
    """Bar figures survive a reload, on a score whose bars don't add up (on a clean
    one, zeros look like success)."""
    pdf = engraved("defective_bars")
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", pdf.parent)
    conn = db.connect()
    score_id = insert_score(conn, pdf.name)

    posted = transcription_routes.transcribe(score_id, body=None)
    fetched = transcription_routes.get_transcription(score_id)

    for key in BAR_KEYS:
        assert posted[key] == fetched[key], key
    assert fetched["bars_measured"] > 0
    assert fetched["bars_overfull"] > 0, "this fixture has bars over their meter"
    assert fetched["bars_short"] > 0, "...and bars under it"
    assert fetched["bars_padded"] > 0, "...and bars filled out with inferred silence"
    for key in BAR_DETAIL_KEYS:
        assert posted[key] == fetched[key], key
    assert fetched["padded_bars"] and all(
        isinstance(n, int) for n in fetched["padded_bars"])
    assert len(fetched["padded_bars"]) == fetched["bars_padded"]
    assert fetched["unread_bars"] == []
    assert fetched["inferred_rest_quarters"] > 0
    # the prose names the same bars as the data
    padded_warning = next(w for w in fetched["warnings"]
                          if "deduced from the time signature" in w)
    named = padded_warning.split("The bars are: ")[1].split(".")[0]
    assert [int(n) for n in named.split(", ")] == fetched["padded_bars"]
    # defective never exceeds bars measured; overfull + short may
    assert fetched["bars_defective"] <= fetched["bars_measured"]
    assert max(fetched["bars_overfull"], fetched["bars_short"]) <= fetched["bars_defective"]
    assert fetched["warnings"] == posted["warnings"]


def test_which_bars_were_not_read_from_glyphs_survives_a_reload(
        app_env, engraved, monkeypatch, insert_score):
    """`spacing_bars` survives a reload on tab_only, where all twelve bars came
    from spacing, so the list isn't all-empty."""
    pdf = engraved("tab_only")
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", pdf.parent)
    conn = db.connect()
    score_id = insert_score(conn, pdf.name)

    posted = transcription_routes.transcribe(score_id, body=None)
    fetched = transcription_routes.get_transcription(score_id)

    assert posted["spacing_bars"] == list(range(1, 13))
    assert fetched["spacing_bars"] == posted["spacing_bars"]
    assert fetched["degraded_bars"] == []
    # The count as a literal (#117): a posted == fetched loop can't catch an
    # unwritten field, which compares None == None (#146).
    assert posted["staves_spacing_rhythm"] == 2, posted["staves_spacing_rhythm"]
    assert fetched["staves_spacing_rhythm"] == 2
    assert fetched["staves_degraded_rhythm"] == 0
    assert fetched["notes_no_stem"] == 0, "no notation staff here to read a stem off"
    assert fetched["staves_no_stem"] == 0
    assert fetched["dots_unassigned"] == 0, "no notation staff here to read a dot off either"
    assert fetched["dots_unassigned_no_candidate"] == 0
    assert fetched["dots_unassigned_eliminated"] == 0
    assert fetched["staves_dots_unassigned"] == 0


def test_a_coincident_unsplit_pair_survives_a_reload(app_env, score_o_pdf, monkeypatch,
                                                     insert_score):
    """Non-zero on score_o (15 pairs), so a dropped field can't pass as zeros."""
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", score_o_pdf.parent)
    conn = db.connect()
    score_id = insert_score(conn, score_o_pdf.name)

    posted = transcription_routes.transcribe(score_id, body=None)
    fetched = transcription_routes.get_transcription(score_id)

    assert posted["coincident_unsplit_pairs"] == 15
    assert posted["staves_coincident_unsplit"] == 4
    assert fetched["coincident_unsplit_pairs"] == posted["coincident_unsplit_pairs"]
    assert fetched["staves_coincident_unsplit"] == posted["staves_coincident_unsplit"]


def test_a_shared_unison_digit_survives_a_reload(app_env, engraved, monkeypatch, insert_score):
    """unison_digits_shared reaches the stored blob, asserted as a literal: a posted ==
    fetched loop would compare None == None for an unwritten field."""
    pdf = engraved("unison_in_chord")
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", pdf.parent)
    conn = db.connect()
    score_id = insert_score(conn, pdf.name)

    posted = transcription_routes.transcribe(score_id, body=None)
    fetched = transcription_routes.get_transcription(score_id)

    assert posted["unison_digits_shared"] == 32
    assert fetched["unison_digits_shared"] == 32


def test_an_incompletely_read_staff_survives_a_reload(app_env, engraved, monkeypatch,
                                                      insert_score):
    """`staves_degraded_rhythm` survives a reload on harmonics_dense, where it's
    non-zero; `rhythm_provenance` is never stored."""
    pdf = engraved("harmonics_dense")
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", pdf.parent)
    conn = db.connect()
    score_id = insert_score(conn, pdf.name)

    posted = transcription_routes.transcribe(score_id, body=None)
    fetched = transcription_routes.get_transcription(score_id)

    assert posted["staves_degraded_rhythm"] == 1, posted["staves_degraded_rhythm"]
    assert fetched["staves_degraded_rhythm"] == 1
    assert fetched["degraded_bars"] == [1, 2, 3, 4]
    assert fetched["staves_spacing_rhythm"] == 0


def test_a_refused_meter_digit_survives_a_reload(app_env, engraved, monkeypatch, insert_score):
    """meter_digits_unreadable as a literal, on the one fixture where it's
    non-zero; the meter it qualifies must actually decline."""
    pdf = engraved("unmapped_meter_digit")
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", pdf.parent)
    conn = db.connect()
    score_id = insert_score(conn, pdf.name)

    posted = transcription_routes.transcribe(score_id, body=None)
    fetched = transcription_routes.get_transcription(score_id)

    assert posted["meter_digits_unreadable"] == 1, posted["meter_digits_unreadable"]
    assert fetched["meter_digits_unreadable"] == 1
    # the refusal itself: no confident partial meter
    assert fetched["time_signature"] != [1, 8], "the mis-read issue #129 is about"
    assert fetched["time_signature_source"].startswith("not detected")
    assert any("unrecognised glyph sits among the time-signature digits" in w
               for w in fetched["warnings"]), fetched["warnings"]


def test_an_unpaired_tie_end_survives_a_reload(app_env, score_p_pdf, monkeypatch,
                                               insert_score):
    """`tie_ends_unpaired` as a literal non-zero; no committed fixture has a
    half-matched tie, so this uses score_p."""
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", score_p_pdf.parent)
    conn = db.connect()
    score_id = insert_score(conn, score_p_pdf.name)

    posted = transcription_routes.transcribe(score_id, body=None)
    fetched = transcription_routes.get_transcription(score_id)

    assert posted["tie_ends_unpaired"] == 4, posted["tie_ends_unpaired"]
    assert fetched["tie_ends_unpaired"] == 4
    assert fetched["tie_ends_unpaired_bars"] == [19, 22, 24, 28]
    # written ties are in the file itself, with no counter
    assert fetched["content"].count("<tied ") == 12, "six ties, two ends each"
    assert fetched["content"].count("<tie ") == 12
    assert fetched["content"].count("<harmonic") == 18
    assert fetched["content"].count("<natural />") == 18
    assert any("end(s) of a tie were found in the engraving" in w
               for w in fetched["warnings"]), fetched["warnings"]


def test_every_bar_key_reaches_the_stored_blob(extractable_pdf):
    """Every _STORED_KEYS entry is an ExtractionResult field and is in a real extraction's blob."""
    from dataclasses import fields

    from fermata import tabextract

    result_fields = {f.name for f in fields(tabextract.ExtractionResult)}
    assert not set(transcription_routes._STORED_KEYS) - result_fields
    assert set(transcription_routes._BAR_KEYS) <= set(transcription_routes._STORED_KEYS)

    blob = transcription_routes._confidence_blob(tabextract.extract(extractable_pdf))
    assert set(blob) == {"warnings", "confidence", *transcription_routes._STORED_KEYS}
    json.dumps(blob)


def test_a_row_stored_before_the_bar_figures_reports_them_unrecorded(app_env, insert_score):
    """A row from before the figures were stored reads them as None: zero would
    claim every bar was measured and added up."""
    conn = db.connect()
    score_id = insert_score(conn, "legacy.pdf")
    conn.execute(
        """INSERT INTO transcriptions(score_id, format, content, source, confidence, updated_at)
           VALUES (?, 'alphatex', ':4 0.1 |', 'extracted', ?, datetime('now'))""",
        (score_id, json.dumps({"warnings": ["something was odd"], "confidence": {"rhythm": "low"}})),
    )
    conn.commit()

    fetched = transcription_routes.get_transcription(score_id)
    assert fetched["warnings"] == ["something was odd"]
    for key in BAR_KEYS + BAR_DETAIL_KEYS:
        assert key in fetched, key
        assert fetched[key] is None, key


def test_an_edit_states_that_nothing_measured_it(app_env, extractable_pdf, monkeypatch, insert_score):
    """A hand edit sets every figure to None rather than omitting it, so a client
    merging the response doesn't keep pre-edit figures."""
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", extractable_pdf.parent)
    conn = db.connect()
    score_id = insert_score(conn, extractable_pdf.name)

    extracted = transcription_routes.transcribe(score_id, body=None)
    assert extracted["bars_measured"] > 0
    assert extracted["warnings"]

    edited = transcription_routes.save_transcription(
        score_id, api_models.TranscriptionEditIn(content=":4 0.1 |", format="alphatex")
    )
    for state in (edited, transcription_routes.get_transcription(score_id)):
        assert state["source"] == "edited"
        assert state["warnings"] == []
        for key in BAR_KEYS + BAR_DETAIL_KEYS:
            assert key in state, key
            assert state[key] is None, key

    # reverting restores the extracted row and its figures
    transcription_routes.delete_transcription(score_id)
    reverted = transcription_routes.get_transcription(score_id)
    assert reverted["bars_measured"] == extracted["bars_measured"]
    assert reverted["bars_defective"] == extracted["bars_defective"]


def test_a_corrupt_blob_does_not_yield_a_bar_count(app_env, insert_score):
    """Non-numeric values in the blob read as unrecorded."""
    conn = db.connect()
    score_id = insert_score(conn, "odd.pdf")
    conn.execute(
        """INSERT INTO transcriptions(score_id, format, content, source, confidence, updated_at)
           VALUES (?, 'alphatex', ':4 0.1 |', 'extracted', ?, datetime('now'))""",
        (
            score_id,
            json.dumps(
                {
                    "warnings": "not a list",
                    "bars_measured": "twelve",
                    "bars_defective": None,
                    "bars_overfull": True,
                    "bars_short": 2,
                    "padded_bars": [1, "two", 3],
                    "unread_bars": [4, 5],
                    "inferred_rest_quarters": "a lot",
                }
            ),
        ),
    )
    conn.commit()

    fetched = transcription_routes.get_transcription(score_id)
    assert fetched["warnings"] == []
    assert fetched["bars_measured"] is None
    assert fetched["bars_defective"] is None
    assert fetched["bars_overfull"] is None, "a bool is not a bar count"
    assert fetched["bars_short"] == 2
    assert fetched["padded_bars"] is None, "a list with a string in it is not bar numbers"
    assert fetched["unread_bars"] == [4, 5]
    assert fetched["inferred_rest_quarters"] is None, "a quarter count is a number"


# End to end on real engraving (needs FERMATA_TEST_LIBRARY)


def test_the_api_transcribes_a_real_engraved_score(
    app_env, score_a_pdf, monkeypatch, insert_score
):
    """A real Finale export through the Maestro fingerprint, which no committed
    fixture can reach, stored and read back."""
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", score_a_pdf.parent)
    conn = db.connect()
    score_id = insert_score(conn, score_a_pdf.name)

    posted = transcription_routes.transcribe(score_id, body=None)
    assert posted["source"] == "extracted"
    assert posted["format"] == "musicxml"
    assert posted["bars"] > 0
    assert posted["notes"] > 0
    assert posted["key_signature_source"] == "glyph-decoded"
    assert posted["bars_measured"] == posted["bars"]

    fetched = transcription_routes.get_transcription(score_id)
    assert fetched["content"] == posted["content"]
    assert fetched["warnings"] == posted["warnings"]


def test_floored_note_durations_survive_the_api_round_trip(
    app_env, score_h_pdf, monkeypatch, insert_score
):
    """A non-zero `notes_no_stem` survives a reload; no committed fixture produces one."""
    pdf = score_h_pdf
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", pdf.parent)
    conn = db.connect()
    score_id = insert_score(conn, pdf.name)

    posted = transcription_routes.transcribe(score_id, body=None)
    assert posted["notes_no_stem"] == 73
    assert posted["staves_no_stem"] == 4

    fetched = transcription_routes.get_transcription(score_id)
    assert fetched["notes_no_stem"] == posted["notes_no_stem"]
    assert fetched["staves_no_stem"] == posted["staves_no_stem"]
    assert fetched["notes_no_stem"] > 0, "the whole point: this must not be the zero case"
    assert fetched["warnings"] == posted["warnings"]


def test_unassigned_dots_survive_the_api_round_trip(
    app_env, score_k_pdf, monkeypatch, insert_score
):
    """Non-zero dot counts (8 no-candidate on score_k) survive a reload; no committed
    fixture produces them through the API."""
    pdf = score_k_pdf
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", pdf.parent)
    conn = db.connect()
    score_id = insert_score(conn, pdf.name)

    posted = transcription_routes.transcribe(score_id, body=None)
    assert posted["dots_unassigned"] == 8
    assert posted["dots_unassigned_no_candidate"] == 8
    assert posted["dots_unassigned_eliminated"] == 0
    assert posted["staves_dots_unassigned"] == 4

    fetched = transcription_routes.get_transcription(score_id)
    assert fetched["dots_unassigned"] == posted["dots_unassigned"]
    assert fetched["dots_unassigned_no_candidate"] == posted["dots_unassigned_no_candidate"]
    assert fetched["dots_unassigned_eliminated"] == posted["dots_unassigned_eliminated"]
    assert fetched["staves_dots_unassigned"] == posted["staves_dots_unassigned"]
    assert fetched["dots_unassigned"] > 0, "the whole point: this must not be the zero case"
    assert fetched["warnings"] == posted["warnings"]
    assert any("no stem this decoder could find" in w for w in fetched["warnings"])


def test_repeat_and_volta_disclosures_survive_the_api_round_trip(
    app_env, score_z_pdf, monkeypatch, insert_score
):
    """score_z's thick double barline has no repeat dots nearby, so the repeat is
    disclosed as unread."""
    pdf = score_z_pdf
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", pdf.parent)
    conn = db.connect()
    score_id = insert_score(conn, pdf.name)

    posted = transcription_routes.transcribe(score_id, body=None)
    assert posted["repeats_unread"] == 1
    assert posted["repeats_unread_bars"] == [8]
    assert posted["endings_unread"] == 0
    assert posted["endings_truncated"] == 0
    assert posted["form_marks_unanchored"] == 0
    assert posted["endings_incomplete"] == 0

    fetched = transcription_routes.get_transcription(score_id)
    for key in ("repeats_unread", "endings_unread", "endings_truncated",
                "form_marks_unanchored", "endings_incomplete"):
        assert fetched[key] == posted[key], key
    for key in ("repeats_unread_bars", "endings_unread_bars",
                "endings_truncated_bars", "form_marks_unanchored_bars"):
        assert fetched[key] == posted[key], key
    assert fetched["repeats_unread"] > 0, "the whole point: this must not be the zero case"
    assert fetched["repeats_unread_bars"] == [8]
    assert fetched["warnings"] == posted["warnings"]
    assert any("could not be resolved to a clean forward/backward" in w
               for w in fetched["warnings"])


def test_a_lost_system_survives_the_api_round_trip(
    app_env, score_ac_pdf, monkeypatch, insert_score
):
    """A non-zero `systems_unread` survives a reload; score_ac loses one system on
    page 1 to a 7-line group."""
    pdf = score_ac_pdf
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", pdf.parent)
    conn = db.connect()
    score_id = insert_score(conn, pdf.name)

    posted = transcription_routes.transcribe(score_id, body=None)
    assert posted["systems_unread"] == 1
    assert posted["systems_unread_pages"] == [1]

    fetched = transcription_routes.get_transcription(score_id)
    for key in ("systems_unread", "systems_unread_pages"):
        assert fetched[key] == posted[key], key
        assert fetched[key] is not None, key
    assert fetched["systems_unread"] > 0, (
        "the whole point: this must not be the zero case")
    # and the prose half of the same disclosure
    assert any("systems_unread=1" in w for w in fetched["warnings"]), \
        fetched["warnings"]
    # a lost system caps the structure claim: the form may span bars not in the file
    assert fetched["confidence"]["confidence"]["structure"].startswith("low"), \
        fetched["confidence"]["confidence"]


def test_navigation_disclosures_survive_the_api_round_trip(
    app_env, score_af_pdf, monkeypatch, insert_score
):
    """score_af's "To Coda" has no coda on the page, so it is written as words only."""
    pdf = score_af_pdf
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", pdf.parent)
    conn = db.connect()
    score_id = insert_score(conn, pdf.name)

    posted = transcription_routes.transcribe(score_id, body=None)
    assert posted["nav_marks_unresolved"] == 1
    assert len(posted["nav_marks_unresolved_bars"]) == 1
    assert posted["nav_marks_unanchored"] == 0

    fetched = transcription_routes.get_transcription(score_id)
    for key in ("nav_marks_unresolved", "nav_marks_unanchored",
                "nav_marks_unresolved_bars"):
        assert fetched[key] == posted[key], key
    assert fetched["nav_marks_unresolved"] > 0, (
        "the whole point: this must not be the zero case")
    assert any("naming a jump this transcription holds no target for" in w
               for w in fetched["warnings"])


def test_an_extractor_crash_is_a_server_error_with_a_plain_message(
        app_env, extractable_pdf, monkeypatch, insert_score):
    """A crash inside the extractor is a 500 in plain words, not a 422 that
    calls the PDF unreadable and quotes the exception. Nothing is stored."""
    from fermata import tabextract

    def explode(*_args, **_kwargs):
        raise KeyError("staff")

    monkeypatch.setattr(library_ops, "LIBRARY_DIR", extractable_pdf.parent)
    monkeypatch.setattr(tabextract.pipeline, "_extract", explode)
    conn = db.connect()
    score_id = insert_score(conn, extractable_pdf.name)
    with pytest.raises(HTTPException) as exc_info:
        transcription_routes.transcribe(score_id, body=None)
    assert exc_info.value.status_code == 500
    assert exc_info.value.detail == tabextract.CRASHED_REASON
    assert conn.execute(
        "SELECT COUNT(*) FROM transcriptions WHERE score_id = ?", (score_id,)
    ).fetchone()[0] == 0


def test_defective_bars_and_dropped_counts_survive_storage(app_env, engraved, monkeypatch,
                                                           insert_score):
    """Which bars do not add up, and how many noteheads and digits were left
    out, are stored and read back as data - not only as warning prose."""
    pdf = engraved("double_dotted_in_chord")
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", pdf.parent)
    conn = db.connect()
    score_id = insert_score(conn, pdf.name)
    posted = transcription_routes.transcribe(score_id, body=None)
    fetched = transcription_routes.get_transcription(score_id)
    for body in (posted, fetched):
        assert body["defective_bars"] == [1, 2, 3, 4, 5, 6, 7, 8]
        assert len(body["defective_bars"]) == body["bars_defective"]
        assert body["noteheads_unmatched"] == 8
        assert body["digits_unassigned"] == 1
