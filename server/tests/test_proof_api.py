"""The proof queue's per-bar statuses. defective_bars: eight 4/4 bars; 1, 3, 5, 7 over
the meter, 2 and 6 under (3 and 7 both), 4 and 8 add up."""

import json
import re
import shutil

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fermata import api, db, library_ops, proof
from fermata.routes._common import _with_tags

from conftest import ENGRAVED_DIR

WHOLE_REST_BAR = ('<measure number="0"><note><rest/><duration>1920</duration>'
                  '<voice>1</voice><type>whole</type></note></measure>')
QUARTER_REST = '<note><rest/><duration>480</duration><voice>1</voice><type>quarter</type></note>'


def _app(library_dir, monkeypatch):
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", library_dir)
    app = FastAPI()

    # Stands in for the auth middleware: the request names its user.
    @app.middleware("http")
    async def as_user(request, call_next):
        request.state.fermata_username = request.headers.get("x-test-user")
        return await call_next(request)

    app.include_router(api.router)
    return TestClient(app)


@pytest.fixture
def client(app_env, monkeypatch):
    return _app(ENGRAVED_DIR, monkeypatch)


@pytest.fixture
def score(client, insert_score):
    """defective_bars, transcribed."""
    def _make(name="defective_bars"):
        conn = db.connect()
        score_id = insert_score(conn, f"{name}.pdf")
        resp = client.post(f"/api/scores/{score_id}/transcribe")
        assert resp.status_code == 200, resp.text
        return score_id
    return _make


def _proof(client, score_id):
    resp = client.get(f"/api/scores/{score_id}/proof")
    assert resp.status_code == 200, resp.text
    return resp.json()


def _statuses(state):
    return {b["bar"]: b["status"] for b in state["bars"]}


def _bars_with(state, status):
    return [b["bar"] for b in state["bars"] if b["status"] == status]


def _answer(client, score_id, user=None, **body):
    headers = {"x-test-user": user} if user else {}
    return client.patch(f"/api/scores/{score_id}/proof", json=body, headers=headers)


def _content(client, score_id):
    return client.get(f"/api/scores/{score_id}/transcription").json()["content"]


def _save(client, score_id, content, user=None):
    headers = {"x-test-user": user} if user else {}
    resp = client.put(f"/api/scores/{score_id}/transcription", json={"content": content},
                      headers=headers)
    assert resp.status_code == 200, resp.text
    return resp


def _edit_measure(xml, number, change):
    start = xml.index(f'<measure number="{number}"')
    end = xml.index("</measure>", start) + len("</measure>")
    return xml[:start] + change(xml[start:end]) + xml[end:]


def _add_quarter_rest(measure):
    return measure.replace("</measure>", QUARTER_REST + "</measure>")


def _change_a_fret(measure):
    return re.sub(r"<fret>(\d+)</fret>", lambda m: f"<fret>{int(m.group(1)) + 1}</fret>",
                  measure, count=1)


def _drop_the_last_note(measure):
    last = measure.rindex("<note")
    return measure[:last] + measure[measure.index("</note>", last) + len("</note>"):]


def _insert_after(xml, number, new_measure):
    end = xml.index("</measure>", xml.index(f'<measure number="{number}"')) + len("</measure>")
    return xml[:end] + new_measure + xml[end:]


# Lining bars up across a change.


@pytest.mark.parametrize("old, new, mapping, unchanged", [
    # One bar changed among identical ones: everything else stays in place.
    ("ABBBB", "ABCBB", {0: 0, 1: 1, 2: 2, 3: 3, 4: 4}, {0, 1, 3, 4}),
    # A bar inserted: the bars after it move along with their statuses.
    ("ABCD", "ABXCD", {0: 0, 1: 1, 3: 2, 4: 3}, {0, 1, 3, 4}),
    # A bar deleted.
    ("ABCD", "ACD", {0: 0, 1: 2, 2: 3}, {0, 1, 2}),
    # A deletion and an insertion in different places.
    ("ABCDE", "ACDXE", {0: 0, 1: 2, 2: 3, 4: 4}, {0, 1, 2, 4}),
    # Nothing in common: paired by position, none unchanged.
    ("ABC", "XYZW", {0: 0, 1: 1, 2: 2}, set()),
])
def test_bars_are_lined_up_by_content_and_position(old, new, mapping, unchanged):
    assert proof.align(list(old), list(new)) == (mapping, unchanged)


# What extraction seeds, and the shape of the state.


def test_a_score_without_a_transcription_has_no_proof_state(client, insert_score):
    score_id = insert_score(db.connect(), "defective_bars.pdf")
    resp = client.get(f"/api/scores/{score_id}/proof")
    assert resp.status_code == 404
    assert resp.json()["detail"] == "no transcription for this score"
    assert client.get("/api/scores/999999/proof").status_code == 404
    assert _answer(client, score_id, status="confirmed", bars=[1]).status_code == 404


def test_extraction_marks_every_bar_with_an_issue_to_check(client, score):
    score_id = score()
    state = _proof(client, score_id)

    assert state["source"] == "extracted"
    assert state["issues_recorded"] is True and state["bars_readable"] is True
    assert state["bars_total"] == 8 and state["bars_with_issues"] == 6
    assert _bars_with(state, "to_check") == [1, 2, 3, 5, 6, 7]
    assert _bars_with(state, "unchecked") == [4, 8]
    assert state["counts"] == {"unchecked": 2, "to_check": 6, "fixed": 0, "confirmed": 0,
                               "checked": 0}

    bar3 = state["bars"][2]
    assert bar3["origin"] == "extraction" and bar3["reviewed_by"] is None
    assert bar3["extracted_bar"] == 3 and bar3["adds_up"] is False
    assert [(i["kind"], i["voice"]) for i in bar3["issues"]] == [
        ("bar_overfull", 2), ("voice_padded", 1)]
    assert bar3["region"]["bar"] == 3 and bar3["region"]["page"] == 1
    clean = state["bars"][3]
    assert clean["origin"] is None and clean["issues"] == [] and clean["adds_up"] is True

    groups = {g["pattern_key"]: g for g in state["groups"]}
    assert set(groups) == {"bar_overfull:4/4:5", "bar_short:4/4:3", "voice_padded:4/4:3"}
    assert groups["bar_overfull:4/4:5"]["bars"] == [1, 3, 5, 7]
    assert groups["bar_overfull:4/4:5"]["open_bars"] == [1, 3, 5, 7]
    assert groups["bar_short:4/4:3"]["example"]["found_beats"] == 3.0
    assert state["groups"][0]["pattern_key"] == "bar_overfull:4/4:5", "largest group first"


def test_the_transcription_carries_its_records_and_regions(client, score):
    score_id = score()
    fetched = client.get(f"/api/scores/{score_id}/transcription").json()
    assert [i["bar"] for i in fetched["bar_issues"]] == [1, 2, 3, 3, 5, 6, 7, 7]
    assert [r["bar"] for r in fetched["bar_regions"]] == list(range(1, 9))
    # A hand edit stores no records of its own: they describe the extraction.
    edited = _save(client, score_id, _content(client, score_id)).json()
    assert edited["bar_issues"] is None and edited["bar_regions"] is None


def test_harmonic_records_are_stored_and_served_whole():
    """Each harmonic kind with every field it uses survives the stored form
    and the response model; a field either one did not know would be lost."""
    from fermata.api_models import BarIssueOut

    records = [
        {"bar": 2, "measure_index": 1, "kind": "harmonic_unplaced", "string": 3,
         "cause": "bracket_empty", "pattern_key": "harmonic_unplaced:bracket_empty"},
        {"bar": 4, "measure_index": 3, "kind": "harmonic_marker_unread", "marker": "diamond",
         "marker_box": [149.0, 113.0, 196.8, 118.3], "pattern_key": "harmonic_marker_unread"},
    ]
    stored = proof.stored_records({"bar_issues": proof.pack_records("bar_issues", records)},
                                  "bar_issues")
    assert stored == records
    assert [BarIssueOut.model_validate(r).model_dump(mode="json") for r in stored] == records


# A person's answers.


def test_an_answer_records_who_and_when_and_a_note(client, score):
    score_id = score()
    resp = _answer(client, score_id, user="alice", status="confirmed", bars=[1, 4],
                   note="  matches the page  ")
    assert resp.status_code == 200, resp.text
    state = resp.json()
    for bar in (1, 4):
        entry = state["bars"][bar - 1]
        assert entry["status"] == "confirmed"
        assert entry["origin"] == "person" and entry["reviewed_by"] == "alice"
        assert entry["note"] == "matches the page" and entry["updated_at"]
    assert state["counts"]["confirmed"] == 2 and state["counts"]["checked"] == 2
    assert state["counts"]["to_check"] == 5 and state["counts"]["unchecked"] == 1
    assert (state.pop("answered_bars"), state.pop("skipped_bars"), state.pop("skipped")) == (
        [1, 4], [], 0)
    assert _proof(client, score_id) == state, "the answer is what a reload returns"


def test_a_note_is_kept_when_omitted_replaced_when_given_and_cleared_when_empty(client, score):
    score_id = score()
    _answer(client, score_id, status="confirmed", bars=[2], note="first look")
    state = _answer(client, score_id, status="fixed", bars=[2]).json()
    assert state["bars"][1]["note"] == "first look"
    state = _answer(client, score_id, status="fixed", bars=[2], note="second").json()
    assert state["bars"][1]["note"] == "second"
    state = _answer(client, score_id, status="fixed", bars=[2], note="").json()
    assert state["bars"][1]["note"] is None


def test_a_group_answer_reaches_only_bars_with_nothing_else_to_check(client, score):
    """Bars 3 and 7 are overfull in one voice and padded in the other: an
    answer about the overfull voices must not close the padded ones."""
    score_id = score()
    groups = {g["pattern_key"]: g for g in _proof(client, score_id)["groups"]}
    assert groups["bar_overfull:4/4:5"]["answerable_bars"] == [1, 5]
    assert groups["voice_padded:4/4:3"]["answerable_bars"] == []

    state = _answer(client, score_id, status="confirmed", pattern_key="bar_overfull:4/4:5").json()
    assert state["answered_bars"] == [1, 5]
    assert state["skipped_bars"] == [3, 7] and state["skipped"] == 2
    assert _bars_with(state, "confirmed") == [1, 5]
    assert _bars_with(state, "to_check") == [2, 3, 6, 7]
    groups = {g["pattern_key"]: g for g in state["groups"]}
    assert groups["bar_overfull:4/4:5"]["open_bars"] == [3, 7]
    assert groups["voice_padded:4/4:3"]["open_bars"] == [3, 7]
    assert groups["bar_short:4/4:3"]["answerable_bars"] == [2, 6]


def test_a_group_answer_for_a_whole_staff_kind_leaves_bars_with_other_issues(client, score):
    """harmonics_dense: answering the degraded group settles only the bars where that
    is the only question (bar 1 also lost a beat)."""
    score_id = score("harmonics_dense")
    state = _answer(client, score_id, status="confirmed", pattern_key="rhythm_degraded").json()
    assert state["answered_bars"] == [2, 3, 4]
    assert state["skipped_bars"] == [1]
    assert _statuses(state)[1] == "to_check"


def test_a_group_answer_passes_over_bars_already_settled(client, score):
    score_id = score()
    _answer(client, score_id, status="fixed", bars=[1])
    state = _answer(client, score_id, status="confirmed", pattern_key="bar_overfull:4/4:5").json()
    assert state["answered_bars"] == [5]
    assert _statuses(state)[1] == "fixed"


def test_a_bar_can_be_put_back_to_check_or_unchecked(client, score):
    score_id = score()
    _answer(client, score_id, status="confirmed", bars=[1, 8])
    state = _answer(client, score_id, status="to_check", bars=[8]).json()
    assert _statuses(state)[8] == "to_check"
    state = _answer(client, score_id, status="unchecked", bars=[1]).json()
    assert _statuses(state)[1] == "unchecked"


@pytest.mark.parametrize("body", [
    {"status": "confirmed"},
    {"status": "confirmed", "bars": [1], "pattern_key": "bar_overfull:4/4:5"},
    {"status": "confirmed", "bars": []},
    {"status": "confirmed", "bars": [1, 1]},
    {"status": "confirmed", "bars": [9]},
    {"status": "confirmed", "bars": [0]},
    {"status": "confirmed", "bars": [True]},
    {"status": "confirmed", "bars": ["1"]},
    {"status": "confirmed", "bars": [1.0]},
    {"status": "approved", "bars": [1]},
    {"status": "confirmed", "bar": [1]},
    {"status": "confirmed", "bars": [1], "note": "x" * (proof.MAX_NOTE_CHARS + 1)},
    {"status": "confirmed", "pattern_key": "bar_short:4/4:2"},
    {"status": "confirmed", "pattern_key": ""},
    {"bars": [1]},
])
def test_an_answer_that_is_not_exactly_right_is_refused_and_writes_nothing(client, score, body):
    score_id = score()
    before = _proof(client, score_id)
    resp = _answer(client, score_id, **body)
    assert resp.status_code == 422, resp.text
    assert _proof(client, score_id) == before


def test_an_answer_made_on_a_transcription_since_changed_is_refused(client, score):
    score_id = score()
    loaded = _proof(client, score_id)["transcription_updated_at"]
    assert _answer(client, score_id, status="confirmed", bars=[1],
                   expected_transcription_updated_at=loaded).status_code == 200
    _save(client, score_id, _content(client, score_id))
    before = _proof(client, score_id)

    resp = _answer(client, score_id, status="confirmed", bars=[2],
                   expected_transcription_updated_at=loaded)
    assert resp.status_code == 409
    detail = resp.json()["detail"]
    assert detail["error"] == "stale_proof"
    assert detail["source"] == "edited"
    assert detail["updated_at"] == before["transcription_updated_at"]
    assert _proof(client, score_id) == before


def test_a_score_in_the_trash_can_be_read_but_not_answered_for(client, score):
    score_id = score()
    conn = db.connect()
    conn.execute("UPDATE scores SET deleted_at = datetime('now') WHERE id = ?", (score_id,))
    conn.commit()
    assert client.get(f"/api/scores/{score_id}/proof").status_code == 200
    resp = _answer(client, score_id, status="confirmed", bars=[1])
    assert resp.status_code == 409
    assert "in the trash" in resp.json()["detail"]


# A hand edit, and throwing it away.


def test_an_edit_that_makes_a_bar_add_up_marks_it_fixed(client, score):
    score_id = score()
    _answer(client, score_id, status="confirmed", bars=[4])
    fixed = _edit_measure(_content(client, score_id), 2, _add_quarter_rest)
    _save(client, score_id, fixed, user="bob")

    state = _proof(client, score_id)
    assert state["source"] == "edited"
    bar2 = state["bars"][1]
    assert bar2["status"] == "fixed" and bar2["adds_up"] is True
    assert bar2["origin"] == "edit" and bar2["reviewed_by"] == "bob"
    assert bar2["issues"][0]["kind"] == "bar_short", "the extraction's reading is still shown"
    statuses = _statuses(state)
    assert statuses[4] == "confirmed", "an unchanged bar keeps its status"
    assert statuses[6] == "to_check", "bar 6 reads the same as bar 2 did, and was not edited"


def test_an_edit_to_a_confirmed_bar_puts_it_back_to_check(client, score):
    score_id = score()
    _answer(client, score_id, status="confirmed", bars=[1, 8])
    _save(client, score_id, _edit_measure(_content(client, score_id), 8, _change_a_fret))
    state = _proof(client, score_id)
    assert _statuses(state)[8] == "to_check"
    assert state["bars"][7]["origin"] == "edit"
    assert _statuses(state)[1] == "confirmed"


def test_an_edit_that_breaks_a_bar_puts_it_to_check(client, score):
    score_id = score()
    _save(client, score_id, _edit_measure(_content(client, score_id), 4, _drop_the_last_note))
    bar4 = _proof(client, score_id)["bars"][3]
    assert bar4["status"] == "to_check" and bar4["adds_up"] is False
    assert bar4["origin"] == "edit" and bar4["issues"] == []


def test_a_fixed_bar_stays_fixed_only_while_it_adds_up(client, score):
    score_id = score()
    content = _edit_measure(_content(client, score_id), 2, _add_quarter_rest)
    _save(client, score_id, content)
    content = _edit_measure(content, 2, _change_a_fret)
    _save(client, score_id, content)
    assert _statuses(_proof(client, score_id))[2] == "fixed"
    _save(client, score_id, _edit_measure(content, 2, _drop_the_last_note))
    assert _statuses(_proof(client, score_id))[2] == "to_check"


def test_a_person_s_fixed_is_lost_when_its_content_changes(client, score):
    """tab_only bar 3 adds up, so arithmetic can't vouch for it: marked fixed, it is to
    check again after a further edit and after the edit is thrown away."""
    score_id = score("tab_only")
    content = _edit_measure(_content(client, score_id), 3, _change_a_fret)
    _save(client, score_id, content)
    _answer(client, score_id, status="fixed", bars=[3])
    _save(client, score_id, _edit_measure(content, 3, _change_a_fret))
    assert _statuses(_proof(client, score_id))[3] == "to_check"
    _answer(client, score_id, status="fixed", bars=[3])
    client.delete(f"/api/scores/{score_id}/transcription")
    bar3 = _proof(client, score_id)["bars"][2]
    assert bar3["adds_up"] is True and bar3["status"] == "to_check"


def test_throwing_an_edit_away_takes_back_a_fix_given_on_it(client, score):
    """A fret changed in bar 3 and the bar marked fixed by hand: reverting
    puts the wrong fret back, so the bar is to check, not fixed."""
    score_id = score()
    _save(client, score_id, _edit_measure(_content(client, score_id), 3, _change_a_fret))
    _answer(client, score_id, status="fixed", bars=[3])
    assert client.delete(f"/api/scores/{score_id}/transcription").status_code == 200
    # Read off the stored row before any read of the proof state, which would repair it.
    extracted = db.connect().execute(
        "SELECT updated_at FROM transcriptions WHERE score_id = ?", (score_id,)).fetchone()[0]
    stored = db.connect().execute(
        "SELECT status, origin, transcription_stamp FROM bar_reviews WHERE score_id = ? "
        "AND bar = 3", (score_id,)).fetchone()
    assert tuple(stored) == ("to_check", "edit", f"extracted {extracted}")
    bar3 = _proof(client, score_id)["bars"][2]
    assert bar3["status"] == "to_check" and bar3["origin"] == "edit"


def test_throwing_away_an_edit_that_inserted_a_bar_moves_statuses_back(client, score):
    """With a bar inserted after bar 4, bars 5 and 8 are confirmed as 6 and 9;
    reverting brings both verdicts back to 5 and 8."""
    score_id = score()
    _save(client, score_id, _insert_after(_content(client, score_id), 4, WHOLE_REST_BAR))
    _answer(client, score_id, status="confirmed", bars=[6, 9])
    assert client.delete(f"/api/scores/{score_id}/transcription").status_code == 200
    state = _proof(client, score_id)
    assert state["bars_total"] == 8
    assert _bars_with(state, "confirmed") == [5, 8]
    assert _statuses(state)[6] == "to_check", "bar 6 is still the short bar it was"
    assert db.connect().execute("SELECT MAX(bar) FROM bar_reviews").fetchone()[0] == 8


def test_a_meter_changed_in_one_bar_changes_the_bars_it_governs(client, score):
    """The fingerprint carries the attributes in force, so a meter changed
    in bar 1 reaches every bar after it that sets none of its own."""
    score_id = score()
    _answer(client, score_id, status="confirmed", bars=[4, 8])
    content = _edit_measure(_content(client, score_id), 1,
                            lambda m: m.replace("<beats>4</beats>", "<beats>3</beats>", 1))
    _save(client, score_id, content)
    state = _proof(client, score_id)
    assert _statuses(state)[4] == "to_check" and _statuses(state)[8] == "to_check"
    assert state["bars"][3]["adds_up"] is False


def test_a_meter_set_part_way_reaches_only_the_bars_from_there(client, score):
    score_id = score()
    _answer(client, score_id, status="confirmed", bars=[4, 8])
    attrs = "<attributes><time><beats>3</beats><beat-type>4</beat-type></time></attributes>"
    _save(client, score_id, _edit_measure(_content(client, score_id), 5,
                                          lambda m: m.replace(">", ">" + attrs, 1)))
    statuses = _statuses(_proof(client, score_id))
    assert statuses[4] == "confirmed" and statuses[8] == "to_check"


def test_a_meter_changed_and_changed_back_leaves_its_bars_to_check(client, score):
    """The verdicts were withdrawn when the content changed; putting it back
    does not give them again."""
    score_id = score()
    _answer(client, score_id, status="confirmed", bars=[4, 8])
    original = _content(client, score_id)
    _save(client, score_id, _edit_measure(
        original, 1, lambda m: m.replace("<beats>4</beats>", "<beats>3</beats>", 1)))
    _save(client, score_id, original)
    statuses = _statuses(_proof(client, score_id))
    assert statuses[4] == "to_check" and statuses[8] == "to_check"


def _delete_measure(xml, number):
    start = xml.index(f'<measure number="{number}"')
    end = xml.index("</measure>", start) + len("</measure>")
    return xml[:start] + xml[end:]


def test_a_status_follows_its_bar_when_a_bar_before_it_is_deleted_and_restored(client, score):
    score_id = score()
    _answer(client, score_id, status="confirmed", bars=[4, 8])
    _save(client, score_id, _delete_measure(_content(client, score_id), 5))
    state = _proof(client, score_id)
    assert state["bars_total"] == 7
    assert _statuses(state)[4] == "confirmed" and _statuses(state)[7] == "confirmed"
    assert state["bars"][4]["extracted_bar"] == 6
    client.delete(f"/api/scores/{score_id}/transcription")
    state = _proof(client, score_id)
    assert _bars_with(state, "confirmed") == [4, 8]
    assert _statuses(state)[5] == "to_check", "the deleted overfull bar is back, to check"


def test_a_confirmed_bar_edited_and_reverted_stays_to_check(client, score):
    score_id = score()
    _answer(client, score_id, status="confirmed", bars=[4])
    _save(client, score_id, _edit_measure(_content(client, score_id), 4, _change_a_fret))
    assert _statuses(_proof(client, score_id))[4] == "to_check"
    client.delete(f"/api/scores/{score_id}/transcription")
    assert _statuses(_proof(client, score_id))[4] == "to_check"


def test_adding_up_does_not_fix_a_bar_whose_issue_is_not_arithmetic(client, score):
    """tab_only's bars add up but are to check (durations from spacing); editing one
    leaves that open and mustn't shift a status onto an identical neighbour."""
    score_id = score("tab_only")
    _answer(client, score_id, status="confirmed", bars=[4, 12])
    _save(client, score_id, _edit_measure(_content(client, score_id), 3, _change_a_fret))
    state = _proof(client, score_id)
    bar3 = state["bars"][2]
    assert bar3["adds_up"] is True
    assert bar3["status"] == "to_check"
    assert [i["kind"] for i in bar3["issues"]] == ["rhythm_from_spacing"]
    assert _bars_with(state, "confirmed") == [4, 12]
    assert [b["extracted_bar"] for b in state["bars"]] == list(range(1, 13))


def test_a_status_follows_its_bar_when_a_bar_is_inserted_before_it(client, score):
    score_id = score()
    _answer(client, score_id, status="confirmed", bars=[5, 8])
    _save(client, score_id, _insert_after(_content(client, score_id), 4, WHOLE_REST_BAR))
    state = _proof(client, score_id)
    assert state["bars_total"] == 9
    statuses = _statuses(state)
    assert statuses[5] == "unchecked", "the inserted bar has no status of its own"
    assert state["bars"][4]["extracted_bar"] is None and state["bars"][4]["region"] is None
    assert statuses[6] == "confirmed" and statuses[9] == "confirmed"
    assert statuses[7] == "to_check", "old bar 6, still to check"
    moved = state["bars"][5]
    assert moved["extracted_bar"] == 5
    assert [i["bar"] for i in moved["issues"]] == [6], "issues are renumbered with their bar"
    assert moved["region"]["bar"] == 6


def test_throwing_an_edit_away_undoes_what_it_fixed(client, score):
    score_id = score()
    _answer(client, score_id, status="confirmed", bars=[1])
    _save(client, score_id, _edit_measure(_content(client, score_id), 2, _add_quarter_rest))
    assert _statuses(_proof(client, score_id))[2] == "fixed"

    resp = client.delete(f"/api/scores/{score_id}/transcription")
    assert resp.status_code == 200
    state = _proof(client, score_id)
    assert state["source"] == "extracted"
    assert _statuses(state)[2] == "to_check"
    assert state["bars"][1]["adds_up"] is False
    assert _statuses(state)[1] == "confirmed"


def test_an_alphatex_edit_cannot_be_followed_bar_by_bar(client, score):
    score_id = score()
    _answer(client, score_id, status="confirmed", bars=[1, 4])
    _save(client, score_id, '\\title "x"\n.\n:4 0.1 |')
    state = _proof(client, score_id)
    assert state["bars_readable"] is False
    assert state["bars_total"] == 8, "the extraction's numbering stands in"
    assert _statuses(state)[1] == "to_check" and _statuses(state)[4] == "to_check"


# Transcribing again.


@pytest.fixture
def own_library(app_env, tmp_path, monkeypatch, insert_score):
    """A library this test may change underneath a score: `piece.pdf` starts
    as defective_bars."""
    root = tmp_path / "own-library"
    root.mkdir()
    shutil.copy(ENGRAVED_DIR / "defective_bars.pdf", root / "piece.pdf")
    client = _app(root, monkeypatch)
    score_id = insert_score(db.connect(), "piece.pdf")
    assert client.post(f"/api/scores/{score_id}/transcribe").status_code == 200
    return client, root, score_id


def test_re_transcribing_the_same_page_keeps_every_status(own_library):
    client, _root, score_id = own_library
    _answer(client, score_id, user="alice", status="confirmed", bars=[1, 8], note="ok")
    _answer(client, score_id, status="fixed", bars=[2])
    before = _proof(client, score_id)
    assert client.post(f"/api/scores/{score_id}/transcribe").status_code == 200
    after = _proof(client, score_id)
    assert _statuses(after) == _statuses(before)
    assert after["bars"][0]["reviewed_by"] == "alice" and after["bars"][0]["note"] == "ok"


def _strip_records(score_id):
    """Make the stored extraction look like one written before issue records
    and regions existed."""
    conn = db.connect()
    row = conn.execute("SELECT confidence FROM transcriptions WHERE score_id = ? AND "
                       "source = 'extracted'", (score_id,)).fetchone()
    blob = json.loads(row["confidence"])
    del blob["bar_issues"], blob["bar_regions"]
    conn.execute("UPDATE transcriptions SET confidence = ?, updated_at = '2099-01-01 00:00:00' "
                 "WHERE score_id = ? AND "
                 "source = 'extracted'", (json.dumps(blob), score_id))
    conn.commit()


def test_re_transcribing_an_extraction_without_regions_matches_by_position(own_library):
    """An extraction stored before regions were has none to match on; the
    same bar number with the same content is still the same bar."""
    client, _root, score_id = own_library
    _strip_records(score_id)
    _answer(client, score_id, status="confirmed", bars=[1, 4, 8])
    assert client.post(f"/api/scores/{score_id}/transcribe").status_code == 200
    state = _proof(client, score_id)
    assert _bars_with(state, "confirmed") == [1, 4, 8]
    assert _bars_with(state, "to_check") == [2, 3, 5, 6, 7]


def test_two_extractions_in_one_second_are_told_apart(own_library):
    """An answer made on the first must be refused once the second is
    stored, however quickly it follows."""
    client, _root, score_id = own_library
    first = _proof(client, score_id)["transcription_updated_at"]
    assert client.post(f"/api/scores/{score_id}/transcribe").status_code == 200
    second = _proof(client, score_id)["transcription_updated_at"]
    assert second > first
    resp = _answer(client, score_id, status="confirmed", bars=[1],
                   expected_transcription_updated_at=first)
    assert resp.status_code == 409


def test_re_transcribing_keeps_statuses_when_an_extractor_measures_regions_differently(
        own_library):
    """The same page and the same content, but every stored region a point
    off - an extractor that pads its crops differently. Not one bar moved."""
    client, _root, score_id = own_library
    _answer(client, score_id, status="confirmed", bars=[1, 4, 8])
    conn = db.connect()
    row = conn.execute("SELECT confidence FROM transcriptions WHERE score_id = ? AND "
                       "source = 'extracted'", (score_id,)).fetchone()
    blob = json.loads(row["confidence"])
    for region in blob["bar_regions"]:
        region[3] += 1.0
    conn.execute("UPDATE transcriptions SET confidence = ?, updated_at = '2098-06-01 00:00:00.001' "
                 "WHERE score_id = ? AND source = 'extracted'", (json.dumps(blob), score_id))
    conn.execute("UPDATE bar_reviews SET transcription_stamp = 'extracted 2098-06-01 00:00:00.001'")
    conn.commit()
    assert _bars_with(_proof(client, score_id), "confirmed") == [1, 4, 8]
    assert client.post(f"/api/scores/{score_id}/transcribe").status_code == 200
    assert _bars_with(_proof(client, score_id), "confirmed") == [1, 4, 8]


def test_a_shifted_bar_is_matched_by_overlap_not_to_its_twin_on_another_system(own_library):
    """defective_bars' bar 6 reads exactly as bar 2, a system down; with regions
    shifted, bar 2's verdict must land on bar 2."""
    client, _root, score_id = own_library
    bars = proof.read_bars(_content(client, score_id), "musicxml")
    assert bars[1].fingerprint == bars[5].fingerprint
    regions = {b["bar"]: b["region"] for b in _proof(client, score_id)["bars"]}
    assert regions[2]["y0"] != regions[6]["y0"], "the twins are on different systems"
    _answer(client, score_id, status="confirmed", bars=[2])
    conn = db.connect()
    row = conn.execute("SELECT confidence FROM transcriptions WHERE score_id = ? AND "
                       "source = 'extracted'", (score_id,)).fetchone()
    blob = json.loads(row["confidence"])
    for region in blob["bar_regions"]:
        region[2] += 2.0
        region[4] += 2.0
    conn.execute("UPDATE transcriptions SET confidence = ?, updated_at = '2098-06-01 00:00:00.001' "
                 "WHERE score_id = ? AND source = 'extracted'", (json.dumps(blob), score_id))
    conn.execute("UPDATE bar_reviews SET transcription_stamp = 'extracted 2098-06-01 00:00:00.001'")
    conn.commit()
    assert client.post(f"/api/scores/{score_id}/transcribe").status_code == 200
    assert _bars_with(_proof(client, score_id), "confirmed") == [2]


def test_a_bar_renumbered_by_a_new_extraction_is_found_where_it_was(own_library):
    """The stored extraction's bar 3 is the new one's bar 2, a point off; the overlap
    finds it where the number can't."""
    client, _root, score_id = own_library
    conn = db.connect()
    row = conn.execute("SELECT content, confidence FROM transcriptions WHERE score_id = ? AND "
                       "source = 'extracted'", (score_id,)).fetchone()
    content = row["content"].replace('<measure number="1"', WHOLE_REST_BAR + '<measure number="1"', 1)
    blob = json.loads(row["confidence"])
    blob["bar_regions"] = [[1, 2, 10.0, 10.0, 90.0, 90.0]] + [
        [bar + 1, page, x0, y0 + 1.0, x1, y1] for bar, page, x0, y0, x1, y1 in blob["bar_regions"]]
    conn.execute("UPDATE transcriptions SET content = ?, confidence = ?, "
                 "updated_at = '2098-06-01 00:00:00.001' WHERE score_id = ? AND "
                 "source = 'extracted'", (content, json.dumps(blob), score_id))
    conn.commit()
    _answer(client, score_id, status="confirmed", bars=[3])
    assert client.post(f"/api/scores/{score_id}/transcribe").status_code == 200
    assert _bars_with(_proof(client, score_id), "confirmed") == [2]


def test_re_transcribing_a_different_page_starts_again(own_library):
    client, root, score_id = own_library
    _answer(client, score_id, status="confirmed", bars=[1, 4, 8])
    shutil.copy(ENGRAVED_DIR / "tuplet_and_tie.pdf", root / "piece.pdf")
    assert client.post(f"/api/scores/{score_id}/transcribe").status_code == 200
    state = _proof(client, score_id)
    assert _bars_with(state, "to_check") == [1, 5], "the new extraction's issues, seeded"
    assert _bars_with(state, "confirmed") == []


def test_re_transcribing_behind_a_hand_edit_keeps_every_given_status(own_library):
    """Nothing the reader sees changed, so given statuses stand; only bars the
    extraction marked follow its new issues."""
    client, root, score_id = own_library
    _save(client, score_id, _edit_measure(_content(client, score_id), 2, _add_quarter_rest))
    _answer(client, score_id, status="confirmed", bars=[1])
    shutil.copy(ENGRAVED_DIR / "tuplet_and_tie.pdf", root / "piece.pdf")
    assert client.post(f"/api/scores/{score_id}/transcribe").status_code == 200
    state = _proof(client, score_id)
    assert state["source"] == "edited"
    assert _statuses(state)[1] == "confirmed" and _statuses(state)[2] == "fixed"
    assert _bars_with(state, "to_check") == [5], "the new extraction's other issue bar"


# Statuses the rules didn't move, and extractions from before the records.


def _edit_behind_our_back(score_id, change):
    """What an older release's save does: new content and a new updated_at,
    and not one status moved."""
    conn = db.connect()
    row = conn.execute("SELECT content FROM transcriptions WHERE score_id = ?",
                       (score_id,)).fetchone()
    conn.execute(
        "INSERT INTO transcriptions(score_id, format, content, source, updated_at) "
        "VALUES (?, 'musicxml', ?, 'edited', '2099-01-01 00:00:00')",
        (score_id, change(row["content"])))
    conn.commit()


def test_statuses_left_behind_by_another_writer_are_reconciled_before_they_count(
        client, score):
    """Bar 1's content changed behind the statuses' back, bar 4's didn't; the library
    leaves them out until reading the proof state reconciles them."""
    score_id = score()
    _answer(client, score_id, status="confirmed", bars=[1, 4])
    _edit_behind_our_back(score_id, lambda xml: _edit_measure(xml, 1, _change_a_fret))

    card = client.get(f"/api/scores/{score_id}").json()
    assert (card["bars_to_check"], card["bars_checked"]) == (0, 0)

    state = _proof(client, score_id)
    assert _statuses(state)[1] == "to_check" and _statuses(state)[4] == "confirmed"
    card = client.get(f"/api/scores/{score_id}").json()
    assert (card["bars_to_check"], card["bars_checked"]) == (
        state["counts"]["to_check"], state["counts"]["checked"]) == (6, 1)


def test_startup_reconciles_every_score_left_behind(client, score):
    score_id = score()
    _answer(client, score_id, status="confirmed", bars=[1, 4])
    _edit_behind_our_back(score_id, lambda xml: _edit_measure(xml, 4, _drop_the_last_note))
    assert proof.repair_stale() == 1
    stored = dict(db.connect().execute(
        "SELECT bar, status FROM bar_reviews WHERE score_id = ? AND bar IN (1, 4)",
        (score_id,)).fetchall())
    assert stored == {1: "confirmed", 4: "to_check"}, "bar 4 changed, bar 1 did not"
    card = client.get(f"/api/scores/{score_id}").json()
    assert (card["bars_to_check"], card["bars_checked"]) == (6, 1)
    assert proof.repair_stale() == 0, "nothing left to reconcile"


def test_a_verdict_with_no_fingerprint_to_check_it_against_does_not_survive_a_repair(
        client, score):
    """Content another writer replaced with something whose bars cannot be
    read has nothing to compare, so a verdict cannot be shown to still hold."""
    score_id = score()
    _answer(client, score_id, status="confirmed", bars=[1, 4])
    _edit_behind_our_back(score_id, lambda xml: "<score-partwise")
    assert proof.repair_stale() == 1
    statuses = _statuses(_proof(client, score_id))
    assert statuses[1] == "to_check" and statuses[4] == "to_check"


def test_statuses_of_a_score_with_no_transcription_are_not_counted(client, score):
    score_id = score()
    _answer(client, score_id, status="confirmed", bars=[1])
    conn = db.connect()
    conn.execute("DELETE FROM transcriptions WHERE score_id = ?", (score_id,))
    conn.commit()
    card = client.get(f"/api/scores/{score_id}").json()
    assert (card["bars_to_check"], card["bars_checked"]) == (0, 0)
    proof.repair_stale()
    assert conn.execute("SELECT COUNT(*) FROM bar_reviews").fetchone()[0] == 0


def test_every_status_carries_the_version_it_was_brought_up_to_date_with(client, score):
    score_id = score()
    _answer(client, score_id, status="confirmed", bars=[1])
    _save(client, score_id, _edit_measure(_content(client, score_id), 2, _add_quarter_rest))
    shown = _proof(client, score_id)
    stamps = {r[0] for r in db.connect().execute(
        "SELECT transcription_stamp FROM bar_reviews WHERE score_id = ?", (score_id,))}
    assert stamps == {f"edited {shown['transcription_updated_at']}"}


def test_a_document_with_no_part_has_no_bars_to_follow():
    """Read as no bars at all, it would take every status with it."""
    assert proof.read_bars(
        '<score-partwise version="4.0"><part-list/></score-partwise>', "musicxml") is None
    assert proof.read_bars("<not-xml", "musicxml") is None


def _doc(*measures):
    return ('<score-partwise version="4.0"><part-list><score-part id="P1">'
            '<part-name>G</part-name></score-part></part-list><part id="P1">'
            + "".join(measures) + "</part></score-partwise>")


_OPENING = ('<attributes><divisions>1</divisions><time><beats>2</beats>'
            '<beat-type>4</beat-type></time></attributes>')


def test_layout_attribute_order_and_numbering_do_not_change_a_fingerprint(client, score):
    """No indentation, reordered attributes or renumbered bars and notes don't change a
    bar; any other attribute is content."""
    score_id = score()
    xml = _content(client, score_id)
    compact = re.sub(r">\s+<", "><", xml)
    assert proof.read_bars(compact, "musicxml") == proof.read_bars(xml, "musicxml")

    body = '><rest/><duration>2</duration><voice>1</voice></note>'
    one = _doc('<measure number="1">' + _OPENING
               + '<note id="a" print-object="yes" default-x="5"' + body + "</measure>")
    other = _doc('<measure number="7">' + _OPENING
                 + '<note default-x="5" print-object="yes" id="b"' + body + "</measure>")
    assert proof.read_bars(one, "musicxml") == proof.read_bars(other, "musicxml")
    moved = other.replace('default-x="5"', 'default-x="6"')
    assert proof.read_bars(moved, "musicxml") != proof.read_bars(one, "musicxml")
    assert proof.read_bars(one, "musicxml")[0].adds_up is True


def test_a_meter_counts_from_where_it_is_set_and_each_voice_is_summed_alone():
    full = '<note><rest/><duration>2</duration><voice>1</voice></note>'
    short = '<note><rest/><duration>1</duration><voice>2</voice></note>'
    chord = '<note><chord/><pitch><step>C</step><octave>4</octave></pitch><duration>9</duration><voice>1</voice></note>'
    bars = proof.read_bars(_doc(
        f'<measure number="1">{_OPENING}{full}{chord}</measure>',
        f'<measure number="2">{full}<backup><duration>2</duration></backup>{short}</measure>',
    ), "musicxml")
    assert [b.adds_up for b in bars] == [True, False]


def test_an_extraction_from_before_the_records_has_none_to_show(client, score):
    score_id = score()
    conn = db.connect()
    row = conn.execute("SELECT confidence FROM transcriptions WHERE score_id = ?",
                       (score_id,)).fetchone()
    blob = json.loads(row["confidence"])
    del blob["bar_issues"], blob["bar_regions"]
    conn.execute("UPDATE transcriptions SET confidence = ?, updated_at = '2099-01-01 00:00:00' "
                 "WHERE score_id = ?",
                 (json.dumps(blob), score_id))
    conn.execute("DELETE FROM bar_reviews WHERE score_id = ?", (score_id,))
    conn.commit()
    state = _proof(client, score_id)
    assert state["issues_recorded"] is False and state["bars_total"] == 8
    assert state["counts"]["unchecked"] == 8 and state["groups"] == []
    assert all(b["region"] is None for b in state["bars"])
    fetched = client.get(f"/api/scores/{score_id}/transcription").json()
    assert fetched["bar_issues"] is None and fetched["bar_regions"] is None


def test_records_that_are_not_what_extraction_writes_are_not_passed_on(client, score):
    score_id = score()
    conn = db.connect()
    row = conn.execute("SELECT confidence FROM transcriptions WHERE score_id = ?",
                       (score_id,)).fetchone()
    blob = json.loads(row["confidence"])
    blob["bar_issues"][0][1] = "not_a_kind"
    blob["bar_regions"][0][1] = "one"
    conn.execute("UPDATE transcriptions SET confidence = ?, updated_at = '2099-01-01 00:00:00' "
                 "WHERE score_id = ?",
                 (json.dumps(blob), score_id))
    conn.commit()
    fetched = client.get(f"/api/scores/{score_id}/transcription")
    assert fetched.status_code == 200
    assert fetched.json()["bar_issues"] is None and fetched.json()["bar_regions"] is None
    assert _proof(client, score_id)["issues_recorded"] is False


# The library card.


def test_the_library_list_counts_bars_to_check_and_checked(client, score, insert_score):
    score_id = score()
    other = insert_score(db.connect(), "notation_and_tab.pdf", title="Other")
    by_id = {s["id"]: s for s in client.get("/api/scores").json()}
    assert (by_id[score_id]["bars_to_check"], by_id[score_id]["bars_checked"]) == (6, 0)
    assert (by_id[other]["bars_to_check"], by_id[other]["bars_checked"]) == (0, 0)
    _answer(client, score_id, status="confirmed", pattern_key="bar_short:4/4:3")
    one = client.get(f"/api/scores/{score_id}").json()
    assert (one["bars_to_check"], one["bars_checked"]) == (4, 2)


def test_the_queue_lists_pieces_with_bars_to_check_most_first(client, score, insert_score):
    many = score("defective_bars")
    few = score("tuplet_and_tie")
    untouched = insert_score(db.connect(), "notation_and_tab.pdf", title="Not yet")
    few_left = _proof(client, few)["counts"]["to_check"]
    assert 0 < few_left < 6

    queue = client.get("/api/proof").json()
    assert [p["id"] for p in queue["pieces"]] == [many, few]
    assert (queue["pieces"][0]["bars_to_check"], queue["pieces"][0]["bars_checked"]) == (6, 0)
    assert [u["id"] for u in queue["untranscribed"]] == [untouched]
    assert queue["pieces_to_check"] == 2
    assert queue["bars_to_check"] == 6 + few_left
    assert (queue["bars_checked"], queue["pieces_checked"]) == (0, 0)

    # Answered, a piece moves down the queue, and off it once nothing is left.
    # With one bar left on each, the two share a title and keep their order.
    _answer(client, many, status="confirmed", bars=[1, 2, 3, 5, 6])
    queue = client.get("/api/proof").json()
    expected = [few, many] if few_left > 1 else [many, few]
    assert [p["id"] for p in queue["pieces"]] == expected
    assert queue["pieces"][expected.index(many)]["bars_checked"] == 5
    _answer(client, many, status="fixed", bars=[7])
    queue = client.get("/api/proof").json()
    assert [p["id"] for p in queue["pieces"]] == [few]
    assert (queue["bars_checked"], queue["pieces_checked"]) == (6, 1)
    assert queue["bars_to_check"] == few_left


def test_the_queue_leaves_out_the_trash_and_missing_files(client, score, insert_score):
    trashed = score("defective_bars")
    lost = score("tuplet_and_tie")
    kept = score("tab_only")
    _answer(client, lost, status="confirmed", bars=[1])
    conn = db.connect()
    conn.execute("UPDATE scores SET deleted_at = '2026-01-01 00:00:00' WHERE id = ?", (trashed,))
    # A missing file is left out whether or not it was transcribed.
    conn.execute("UPDATE scores SET missing_since = '2026-01-01 00:00:00' WHERE id = ?", (lost,))
    gone = insert_score(conn, "gone.pdf", title="Gone")
    conn.execute("UPDATE scores SET missing_since = '2026-01-01 00:00:00' WHERE id = ?", (gone,))
    there = insert_score(conn, "there.pdf", title="There")
    conn.commit()
    queue = client.get("/api/proof").json()
    kept_left = _proof(client, kept)["counts"]["to_check"]
    assert kept_left > 0
    assert [p["id"] for p in queue["pieces"]] == [kept]
    assert [u["id"] for u in queue["untranscribed"]] == [there]
    assert (queue["pieces_to_check"], queue["bars_to_check"]) == (1, kept_left)
    # Nothing checked on the missing one counts either.
    assert queue["bars_checked"] == 0


def test_marking_a_score_display_only_drops_its_transcription_and_leaves_the_queue(
    client, score
):
    marked = score("defective_bars")
    edit = client.put(f"/api/scores/{marked}/transcription",
                      json={"content": '\\title "mine"\n.\n:4 0.1 |'})
    assert edit.status_code == 200, edit.text
    # A hand edit is not thrown away unasked.
    refused = client.patch(f"/api/scores/{marked}", json={"display_only": True})
    assert refused.status_code == 409
    assert refused.json()["detail"]["error"] == "has_edited_transcription"
    assert client.get(f"/api/scores/{marked}").json()["has_transcription"]

    out = client.patch(f"/api/scores/{marked}",
                       json={"display_only": True, "discard_edits": True}).json()
    assert (out["display_only"], out["has_transcription"], out["bars_to_check"]) == (True, False, 0)
    conn = db.connect()
    for table in ("transcriptions", "bar_reviews"):
        assert not conn.execute(f"SELECT 1 FROM {table} WHERE score_id = ?", (marked,)).fetchone()
    queue = client.get("/api/proof").json()
    assert marked not in [p["id"] for p in queue["pieces"] + queue["untranscribed"]]

    # Clearing the mark transcribes nothing by itself.
    cleared = client.patch(f"/api/scores/{marked}", json={"display_only": False}).json()
    assert (cleared["display_only"], cleared["has_transcription"]) == (False, False)


def test_the_library_list_reads_statuses_without_reading_any_transcription(client, score):
    """The counts come from one aggregate over bar_reviews; the list never
    loads a transcription's content or its stored figures to show them."""
    for name in ("defective_bars", "tuplet_and_tie", "tab_only"):
        score(name)
    conn = db.connect()
    rows = conn.execute("SELECT * FROM scores").fetchall()
    statements = []
    conn.set_trace_callback(statements.append)
    try:
        _with_tags(conn, rows)
    finally:
        conn.set_trace_callback(None)
    assert len([s for s in statements if "bar_reviews" in s]) == 1
    assert not [s for s in statements if "content" in s or "confidence" in s]


# The table.


def test_an_existing_database_gains_the_table_on_startup(app_env):
    conn = db.connect()
    conn.execute("DROP TABLE bar_reviews")
    conn.commit()
    db.init_db()
    names = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master")}
    assert {"bar_reviews", "idx_bar_reviews_counts"} <= names
    assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION


def test_purging_a_score_takes_its_bar_statuses_with_it(client, score):
    score_id = score()
    conn = db.connect()
    assert conn.execute("SELECT COUNT(*) FROM bar_reviews WHERE score_id = ?",
                        (score_id,)).fetchone()[0] == 6
    conn.execute("DELETE FROM scores WHERE id = ?", (score_id,))
    conn.commit()
    assert conn.execute("SELECT COUNT(*) FROM bar_reviews").fetchone()[0] == 0


# Caches belong to one database: these two run in order on two databases with
# score 1 at the same stamp and different content.


def _same_stamp_edit(score_id, change):
    conn = db.connect()
    row = conn.execute("SELECT content FROM transcriptions WHERE score_id = ?",
                       (score_id,)).fetchone()
    conn.execute(
        "INSERT INTO transcriptions(score_id, format, content, source, updated_at) "
        "VALUES (?, 'musicxml', ?, 'edited', '2099-01-01 00:00:00')",
        (score_id, change(row["content"])))
    conn.commit()


def test_a_first_database_reads_its_own_edit(client, score):
    score_id = score()
    assert score_id == 1
    _answer(client, score_id, status="confirmed", bars=[1, 4])
    _same_stamp_edit(score_id, lambda xml: _edit_measure(xml, 1, _change_a_fret))
    statuses = _statuses(_proof(client, score_id))
    assert (statuses[1], statuses[4]) == ("to_check", "confirmed")


def test_a_second_database_with_the_same_ids_reads_its_own_edit_too(client, score):
    score_id = score()
    assert score_id == 1
    _answer(client, score_id, status="confirmed", bars=[1, 4])
    _same_stamp_edit(score_id, lambda xml: _edit_measure(xml, 4, _drop_the_last_note))
    statuses = _statuses(_proof(client, score_id))
    assert (statuses[1], statuses[4]) == ("confirmed", "to_check")


def test_cached_versions_are_keyed_by_database(app_env, tmp_path, monkeypatch):
    """The fixture forgets between tests; a server whose database path
    changes must not need it to."""
    version = proof.Version("edited", "2099-01-01 00:00:00", [])
    proof.remember(1, version)
    assert proof._versions.get(proof._version_key(1, "edited", "2099-01-01 00:00:00"))
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "another.db")
    assert proof._versions.get(proof._version_key(1, "edited", "2099-01-01 00:00:00")) is None
