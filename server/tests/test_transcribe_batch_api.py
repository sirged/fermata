"""Bulk transcription: one background pass over many scores, with an outcome for
every one."""
import shutil
import threading
import time

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from fermata import api, api_models, db, library_ops, scanner, tabextract, thumbs, transcribe_batch
from fermata.routes import instruments as instrument_routes
from fermata.routes import scores as score_routes
from fermata.routes import transcription as transcription_routes


@pytest.fixture(autouse=True)
def _reset_batch_state():
    """transcribe_batch._state is module-level, so reset it around every test."""
    transcribe_batch._state.update(
        running=False, total=0, processed=0, transcribed=0, already_transcribed=0,
        non_extractable=0, errored=0, with_defective_bars=0, reconvert=False,
        results=[], started_at=None, finished_at=None,
    )
    yield
    transcribe_batch._state.update(running=False)


@pytest.fixture
def library(app_env, tmp_path, monkeypatch):
    """A throwaway library a real scan walks; scanner and library_ops bind LIBRARY_DIR by value."""
    root = tmp_path / "library"
    monkeypatch.setattr(scanner, "LIBRARY_DIR", root)
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", root)
    monkeypatch.setattr(thumbs, "CACHE_DIR", tmp_path / "config" / "cache")
    return root


@pytest.fixture
def client(library):
    app = FastAPI()
    app.include_router(api.router)
    return TestClient(app)


def _wait_for_batch(timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while transcribe_batch.batch_status()["running"]:
        if time.monotonic() > deadline:
            raise AssertionError("the bulk transcription pass did not finish")
        time.sleep(0.02)


def _wait_for_scan(timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while scanner.scan_status()["scanning"]:
        if time.monotonic() > deadline:
            raise AssertionError("the scan did not finish")
        time.sleep(0.02)


def _wait_for_scan_chain_decision(timeout: float = 10.0) -> dict:
    """Wait until the scan chain's hook has decided about a bulk pass:
    `transcribe_batch_started` leaving None."""
    deadline = time.monotonic() + timeout
    while True:
        status = scanner.scan_status()
        if not status["scanning"] and status["transcribe_batch_started"] is not None:
            return status
        if time.monotonic() > deadline:
            raise AssertionError(
                f"the scan's chain never finished deciding about a bulk pass: {status}"
            )
        time.sleep(0.02)


def _outcomes_by_title(status: dict) -> dict:
    return {line["title"]: line for line in status["results"]}


# Honest per-score outcomes over a mixed batch.


def test_a_mixed_batch_reports_the_correct_outcome_for_every_score(
    app_env, extractable_pdf, non_extractable_pdf, monkeypatch, insert_score, tmp_path
):
    # `path` is UNIQUE, so each score gets its own copy in a scratch library
    # (which the "missing" case must leave without a file).
    lib = tmp_path / "mixed_library"
    lib.mkdir()
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", lib)
    conn = db.connect()

    def _copy(src, name):
        dest = lib / name
        dest.write_bytes(src.read_bytes())
        return name

    fresh_id = insert_score(conn, _copy(extractable_pdf, "fresh.pdf"), "Fresh")
    already_id = insert_score(conn, _copy(extractable_pdf, "already.pdf"), "Already transcribed")
    transcription_routes.transcribe(already_id, body=None)
    edited_id = insert_score(conn, _copy(extractable_pdf, "edited.pdf"), "Hand edited")
    transcription_routes.transcribe(edited_id, body=None)
    transcription_routes.save_transcription(
        edited_id, api_models.TranscriptionEditIn(content='\\title "hand edited"\n.\n:4 0.1 |')
    )
    bad_id = insert_score(conn, _copy(non_extractable_pdf, "bad.pdf"), "Not extractable")
    missing_id = insert_score(conn, "nowhere.pdf", "File missing")

    transcribe_batch._run_batch(
        transcription_routes._batch_process_one, [fresh_id, already_id, edited_id, bad_id, missing_id], False
    )
    status = transcribe_batch.batch_status()

    assert status["total"] == 5
    assert status["processed"] == 5
    assert status["transcribed"] == 1
    assert status["already_transcribed"] == 2
    assert status["non_extractable"] == 1
    assert status["errored"] == 1

    by_title = _outcomes_by_title(status)
    assert by_title["Fresh"]["outcome"] == "transcribed"
    assert by_title["Fresh"]["reason"] is None
    assert by_title["Fresh"]["bars_measured"] > 0

    assert by_title["Already transcribed"]["outcome"] == "already_transcribed"
    assert "reconvert" in by_title["Already transcribed"]["reason"]

    assert by_title["Hand edited"]["outcome"] == "already_transcribed"
    assert "never overwrites" in by_title["Hand edited"]["reason"]

    assert by_title["Not extractable"]["outcome"] == "non_extractable"
    assert by_title["Not extractable"]["reason"]  # the extractor's own reason, non-empty

    assert by_title["File missing"]["outcome"] == "errored"
    assert by_title["File missing"]["reason"] == "file missing from library"

    # Nobody was skipped without a place in the results.
    assert {line["score_id"] for line in status["results"]} == {
        fresh_id, already_id, edited_id, bad_id, missing_id
    }

    # Only the transcribed score gained a stored row.
    assert transcription_routes.get_transcription(fresh_id)["source"] == "extracted"
    with pytest.raises(HTTPException) as exc_info:
        transcription_routes.get_transcription(missing_id)
    assert exc_info.value.status_code == 404


def test_an_unrecognised_score_id_gets_its_own_errored_outcome(app_env):
    transcribe_batch._run_batch(transcription_routes._batch_process_one, [999999], False)
    status = transcribe_batch.batch_status()
    assert status["results"] == [
        {
            "score_id": 999999, "title": None, "outcome": "errored",
            "reason": "score not found", "bars_defective": None, "bars_measured": None,
        }
    ]


def test_a_killed_job_leaves_finished_work_intact_and_a_fresh_pass_resumes(
    app_env, extractable_pdf, monkeypatch, insert_score, tmp_path
):
    """No job state is persisted, so resuming is a fresh pass; it leaves finished scores
    untouched."""
    lib = tmp_path / "resume_library"
    lib.mkdir()
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", lib)
    conn = db.connect()

    def _copy(name):
        dest = lib / name
        dest.write_bytes(extractable_pdf.read_bytes())
        return name

    ids = [insert_score(conn, _copy(f"score{i}.pdf"), f"Score {i}") for i in range(4)]

    # The "kill": a pass reaching only the first two ids. Each committed row is complete.
    transcribe_batch._run_batch(transcription_routes._batch_process_one, ids[:2], False)
    first_pass = transcribe_batch.batch_status()
    assert first_pass["transcribed"] == 2
    first_updated_at = {
        score_id: transcription_routes.get_transcription(score_id)["updated_at"] for score_id in ids[:2]
    }

    # The "restart": the full selection again; only the unreached two are transcribed.
    transcribe_batch._run_batch(transcription_routes._batch_process_one, ids, False)
    resumed = transcribe_batch.batch_status()
    assert resumed["total"] == 4
    by_id = {line["score_id"]: line for line in resumed["results"]}
    assert by_id[ids[0]]["outcome"] == "already_transcribed"
    assert by_id[ids[1]]["outcome"] == "already_transcribed"
    assert by_id[ids[2]]["outcome"] == "transcribed"
    assert by_id[ids[3]]["outcome"] == "transcribed"

    # The first pass's rows weren't rewritten.
    for score_id in ids[:2]:
        assert transcription_routes.get_transcription(score_id)["updated_at"] == first_updated_at[score_id]
    for score_id in ids[2:]:
        assert transcription_routes.get_transcription(score_id)["source"] == "extracted"


# Edited transcriptions are never overwritten; reconvert replaces only the extracted row.


def test_edited_transcription_survives_a_bulk_run_through_the_api(
    app_env, extractable_pdf, monkeypatch, insert_score
):
    """Checked through the routes before and after, with reconvert on."""
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", extractable_pdf.parent)
    conn = db.connect()
    score_id = insert_score(conn, extractable_pdf.name)

    transcription_routes.transcribe(score_id, body=None)
    edited_content = '\\title "hand edited"\n.\n:4 0.1 |'
    transcription_routes.save_transcription(score_id, api_models.TranscriptionEditIn(content=edited_content))

    before = transcription_routes.get_transcription(score_id)
    assert before["source"] == "edited"
    assert before["content"] == edited_content

    # Even with reconvert=True, an edited row is untouched.
    transcribe_batch._run_batch(transcription_routes._batch_process_one, [score_id], True)
    status = transcribe_batch.batch_status()
    assert status["results"][0]["outcome"] == "already_transcribed"
    assert "never overwrites" in status["results"][0]["reason"]

    after = transcription_routes.get_transcription(score_id)
    assert after["source"] == "edited"
    assert after["content"] == edited_content

    rows = conn.execute(
        "SELECT source, content FROM transcriptions WHERE score_id = ? ORDER BY source",
        (score_id,),
    ).fetchall()
    assert {r["source"] for r in rows} == {"edited", "extracted"}
    edited_row = next(r for r in rows if r["source"] == "edited")
    assert edited_row["content"] == edited_content


def test_reconvert_replaces_the_extracted_row_but_not_edited(
    app_env, extractable_pdf, monkeypatch, insert_score
):
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", extractable_pdf.parent)
    conn = db.connect()
    plain_id = insert_score(conn, extractable_pdf.name, "Plain")
    transcription_routes.transcribe(plain_id, body=None)
    first_updated_at = transcription_routes.get_transcription(plain_id)["updated_at"]

    # Without reconvert, a second pass leaves it alone and says why.
    transcribe_batch._run_batch(transcription_routes._batch_process_one, [plain_id], False)
    assert transcribe_batch.batch_status()["results"][0]["outcome"] == "already_transcribed"
    assert transcription_routes.get_transcription(plain_id)["updated_at"] == first_updated_at

    # With reconvert, the extracted row is re-written.
    transcribe_batch._run_batch(transcription_routes._batch_process_one, [plain_id], True)
    status = transcribe_batch.batch_status()
    assert status["results"][0]["outcome"] == "transcribed"
    assert status["reconvert"] is True
    assert transcription_routes.get_transcription(plain_id)["source"] == "extracted"


def test_an_extractor_crash_is_errored_not_non_extractable(
    app_env, extractable_pdf, monkeypatch, insert_score
):
    """An extractor crash says nothing about whether the PDF holds tab, so it's an error."""
    from fermata import tabextract

    def explode(*_args, **_kwargs):
        raise IndexError("list index out of range")

    monkeypatch.setattr(library_ops, "LIBRARY_DIR", extractable_pdf.parent)
    monkeypatch.setattr(tabextract.pipeline, "_extract", explode)
    conn = db.connect()
    score_id = insert_score(conn, extractable_pdf.name)
    transcribe_batch._run_batch(transcription_routes._batch_process_one, [score_id], False)
    status = transcribe_batch.batch_status()
    assert (status["errored"], status["non_extractable"]) == (1, 0)
    assert status["results"][0]["outcome"] == "errored"
    assert status["results"][0]["reason"] == tabextract.CRASHED_REASON


def test_a_score_whose_processing_raises_is_logged_with_a_plain_reason(app_env, caplog):
    def explode(_score_id, _reconvert):
        raise RuntimeError("internal detail nobody should read")

    with caplog.at_level("ERROR", logger="fermata.transcribe_batch"):
        transcribe_batch._run_batch(explode, [7], False)
    line = transcribe_batch.batch_status()["results"][0]
    assert line["outcome"] == "errored"
    assert line["reason"] == transcribe_batch.UNEXPECTED_ERROR_REASON
    logged = [r for r in caplog.records if r.name == "fermata.transcribe_batch"]
    assert logged and logged[0].exc_info is not None


def test_a_bulk_pass_uses_the_assigned_instruments_tuning(
    app_env, engraved, monkeypatch, insert_score
):
    """The bulk pass uses the assigned instrument; drop_d prints "Drop D", which would otherwise
    win."""
    drop_d = engraved("drop_d")
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", drop_d.parent)
    conn = db.connect()
    score_id = insert_score(conn, drop_d.name)
    dadgad = ["D2", "A2", "D3", "G3", "A3", "D4"]
    instrument = instrument_routes.create_instrument(api_models.InstrumentIn(
        name="DADGAD guitar", fretted=True, string_count=6,
        string_pitches=dadgad, fret_count=22,
    ))
    conn.execute("UPDATE scores SET instrument_id = ? WHERE id = ?",
                 (instrument["id"], score_id))
    conn.commit()

    single = transcription_routes.transcribe(score_id, body=None)
    assert (single["tuning"], single["tuning_source"]) == (dadgad, "instrument")

    transcribe_batch._run_batch(transcription_routes._batch_process_one, [score_id], True)
    assert transcribe_batch.batch_status()["results"][0]["outcome"] == "transcribed"
    stored = transcription_routes.get_transcription(score_id)
    assert stored["tuning"] == dadgad
    assert stored["tuning_source"] == "instrument"
    assert stored["tuning_label"] is None


@pytest.mark.parametrize(
    ("fixture", "pitches"),
    [
        # Prints "Drop D"; assigned DADGAD.
        ("drop_d", ["D2", "A2", "D3", "G3", "A3", "D4"]),
        # Prints "DADGAD"; assigned open G.
        ("dadgad", ["D2", "G2", "D3", "G3", "B3", "D4"]),
    ],
)
def test_a_bulk_pass_stores_exactly_what_a_single_run_does_for_a_retuned_score(
    client, library, engraved, insert_score, fixture, pitches
):
    """For a retuned instrument, a bulk reconvert stores exactly what a single run did
    (the page alone gives something else)."""
    library.mkdir(parents=True, exist_ok=True)
    shutil.copy(engraved(fixture), library / f"{fixture}.pdf")
    conn = db.connect()
    score_id = insert_score(conn, f"{fixture}.pdf")
    instrument = client.post("/api/instruments", json={
        "name": "Retuned guitar", "fretted": True, "string_count": 6,
        "string_pitches": pitches, "fret_count": 22,
    }).json()
    assert client.patch(
        f"/api/scores/{score_id}", json={"instrument_id": instrument["id"]}
    ).status_code == 200

    assert client.post(f"/api/scores/{score_id}/transcribe").status_code == 200
    single = client.get(f"/api/scores/{score_id}/transcription").json()
    assert (single["tuning"], single["tuning_source"]) == (pitches, "instrument")

    started = client.post(
        "/api/transcribe/batch", json={"score_ids": [score_id], "reconvert": True}
    ).json()
    assert started["started"] is True
    _wait_for_batch()
    assert transcribe_batch.batch_status()["results"][0]["outcome"] == "transcribed"
    bulk = client.get(f"/api/scores/{score_id}/transcription").json()

    page_only = tabextract.extract(library / f"{fixture}.pdf").musicxml
    assert page_only != single["content"], "the instrument made no difference to compare"
    assert bulk["content"] == single["content"]
    for key in ("format", "source", "tuning", "tuning_source", "tuning_label", "tuning_unread",
                "warnings", "time_signature", "time_signature_source", "bars_measured",
                "bars_defective"):
        assert bulk[key] == single[key], key


def test_a_bulk_reconvert_keeps_a_time_signature_the_person_supplied(
    client, library, engraved, insert_score
):
    """tab_only prints no meter; a bulk reconvert reuses a supplied 3/4 rather than assuming 4/4."""
    library.mkdir(parents=True, exist_ok=True)
    shutil.copy(engraved("tab_only"), library / "tab_only.pdf")
    conn = db.connect()
    score_id = insert_score(conn, "tab_only.pdf")
    assert client.post(
        f"/api/scores/{score_id}/transcribe", json={"time_signature": [3, 4]}
    ).status_code == 200
    single = client.get(f"/api/scores/{score_id}/transcription").json()
    assert (single["time_signature"], single["time_signature_source"]) == (
        [3, 4], "manual override")

    client.post("/api/transcribe/batch", json={"score_ids": [score_id], "reconvert": True})
    _wait_for_batch()
    bulk = client.get(f"/api/scores/{score_id}/transcription").json()
    assert (bulk["time_signature"], bulk["time_signature_source"]) == (
        [3, 4], "manual override")
    assert bulk["content"] == single["content"]


def test_a_bulk_reconvert_reads_the_page_again_when_nothing_was_supplied(
    client, library, engraved, insert_score
):
    """Only a supplied meter is carried over; an assumed one is assumed again."""
    library.mkdir(parents=True, exist_ok=True)
    shutil.copy(engraved("tab_only"), library / "tab_only.pdf")
    conn = db.connect()
    score_id = insert_score(conn, "tab_only.pdf")
    client.post(f"/api/scores/{score_id}/transcribe")
    client.post("/api/transcribe/batch", json={"score_ids": [score_id], "reconvert": True})
    _wait_for_batch()
    bulk = client.get(f"/api/scores/{score_id}/transcription").json()
    assert bulk["time_signature_source"] == "not detected (assumed 4/4)"


# Explicit score_ids are honoured exactly, never silently filtered.


def test_explicit_score_ids_report_a_non_pdf_and_a_deleted_score_honestly(
    app_env, extractable_pdf, monkeypatch, insert_score
):
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", extractable_pdf.parent)
    conn = db.connect()
    cur = conn.execute(
        """INSERT INTO scores(title, path, file_type, hash, size, mtime)
           VALUES ('Sheet music XML', 'x.musicxml', 'musicxml', 'h', 1, 0.0)"""
    )
    conn.commit()
    musicxml_id = cur.lastrowid

    deleted_id = insert_score(conn, extractable_pdf.name, "Deleted score")
    conn.execute("UPDATE scores SET deleted_at = datetime('now') WHERE id = ?", (deleted_id,))
    conn.commit()

    body = api_models.TranscribeBatchIn(score_ids=[musicxml_id, deleted_id])
    result = transcription_routes.start_transcribe_batch(body)
    assert result["started"] is True
    _wait_for_batch()
    status = transcribe_batch.batch_status()

    by_id = {line["score_id"]: line for line in status["results"]}
    assert by_id[musicxml_id]["outcome"] == "errored"
    assert "pdf" in by_id[musicxml_id]["reason"]
    assert by_id[deleted_id]["outcome"] == "errored"
    assert "trash" in by_id[deleted_id]["reason"]


def test_a_display_only_score_is_refused_alone_and_reported_in_bulk(
    app_env, extractable_pdf, monkeypatch, insert_score
):
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", extractable_pdf.parent)
    conn = db.connect()
    score_id = insert_score(conn, extractable_pdf.name, "Method book")
    score_routes.patch_score(score_id, api_models.ScorePatch(display_only=True))

    with pytest.raises(HTTPException) as refused:
        transcription_routes.transcribe(score_id, body=None)
    assert refused.value.status_code == 409

    # The scan's automatic pass goes through the same per-score step.
    transcribe_batch._run_batch(transcription_routes._batch_process_one, [score_id], False)
    status = transcribe_batch.batch_status()
    assert (status["display_only"], status["errored"]) == (1, 0)
    assert status["results"][0]["outcome"] == "display_only"
    assert not conn.execute(
        "SELECT 1 FROM transcriptions WHERE score_id = ?", (score_id,)).fetchone()

    # Marked while already extracting: the result isn't stored either.
    from fermata import tabextract
    real_extract = tabextract.pipeline._extract

    def mark_then_extract(*args, **kwargs):
        score_routes.patch_score(score_id, api_models.ScorePatch(display_only=True))
        return real_extract(*args, **kwargs)

    monkeypatch.setattr(tabextract.pipeline, "_extract", mark_then_extract)
    score_routes.patch_score(score_id, api_models.ScorePatch(display_only=False))
    with pytest.raises(HTTPException) as refused:
        transcription_routes.transcribe(score_id, body=None)
    assert refused.value.status_code == 409
    score_routes.patch_score(score_id, api_models.ScorePatch(display_only=False))
    transcribe_batch._run_batch(transcription_routes._batch_process_one, [score_id], False)
    assert transcribe_batch.batch_status()["results"][0]["outcome"] == "display_only"
    assert not conn.execute(
        "SELECT 1 FROM transcriptions WHERE score_id = ?", (score_id,)).fetchone()


def test_score_ids_and_collection_together_is_rejected(app_env):
    body = api_models.TranscribeBatchIn(score_ids=[1], collection="Alpha")
    with pytest.raises(HTTPException) as exc_info:
        transcription_routes.start_transcribe_batch(body)
    assert exc_info.value.status_code == 422


def test_collection_selects_only_that_folders_eligible_scores(
    app_env, extractable_pdf, monkeypatch, insert_score, tmp_path
):
    lib = tmp_path / "collection_library"
    lib.mkdir()
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", lib)
    conn = db.connect()

    def _copy(name):
        dest = lib / name
        dest.write_bytes(extractable_pdf.read_bytes())
        return name

    conn.execute(
        """UPDATE scores SET collection = 'Alpha' WHERE id = ?""",
        (insert_score(conn, _copy("in_alpha.pdf"), "In Alpha"),),
    )
    conn.commit()
    outside_id = insert_score(conn, _copy("outside_alpha.pdf"), "Outside Alpha")

    result = transcription_routes.start_transcribe_batch(api_models.TranscribeBatchIn(collection="Alpha"))
    assert result["started"] is True
    _wait_for_batch()
    status = transcribe_batch.batch_status()
    assert status["total"] == 1
    assert status["results"][0]["score_id"] != outside_id
    assert status["results"][0]["outcome"] == "transcribed"


# The scan-interaction matrix.


def test_a_scan_runs_while_a_bulk_transcription_pass_is_in_progress(
    library, extractable_pdf, monkeypatch
):
    """A scan started during a bulk pass isn't refused, and neither corrupts the other."""
    import shutil

    (library / "one.pdf").write_bytes(extractable_pdf.read_bytes())
    shutil.copy(extractable_pdf, library / "two.pdf")
    scanner._scan()
    conn = db.connect()
    ids = [r["id"] for r in conn.execute("SELECT id FROM scores ORDER BY path")]
    assert len(ids) == 2

    # Slow the batch so the scan really overlaps it.
    def slow_process_one(score_id, reconvert):
        time.sleep(0.15)
        return transcription_routes._batch_process_one(score_id, reconvert)

    started = transcribe_batch.start_batch(slow_process_one, ids, False)
    assert started is True

    try:
        scan_started = scanner.start_scan()
        assert scan_started is True  # NOT refused by the bulk pass running
    finally:
        # Always waited out: both daemon threads read LIBRARY_DIR bindings that
        # monkeypatch reverts when the test ends.
        _wait_for_scan()
        _wait_for_batch()

    status = transcribe_batch.batch_status()
    assert status["total"] == 2
    assert status["processed"] == 2
    assert status["transcribed"] == 2
    assert not scanner.scan_status()["refused"]
    # The batch never touches missing_since, so both files are still present.
    rows = {r["path"]: dict(r) for r in conn.execute("SELECT * FROM scores")}
    assert rows["one.pdf"]["missing_since"] is None
    assert rows["two.pdf"]["missing_since"] is None


def test_a_bulk_transcription_pass_runs_while_a_scan_is_in_progress(
    library, extractable_pdf, monkeypatch
):
    """The other direction: a running scan doesn't block a bulk pass."""
    import os
    import shutil

    (library / "one.pdf").write_bytes(extractable_pdf.read_bytes())
    shutil.copy(extractable_pdf, library / "two.pdf")
    scanner._scan()
    conn = db.connect()
    ids = [r["id"] for r in conn.execute("SELECT id FROM scores ORDER BY path")]
    assert len(ids) == 2

    # Slow hashing and bump every mtime (defeating the unchanged-file shortcut) so
    # the scan is still running when checked, even on a loaded runner.
    real_hash_file = scanner.hash_file

    def slow_hash_file(path):
        time.sleep(0.2)
        return real_hash_file(path)

    monkeypatch.setattr(scanner, "hash_file", slow_hash_file)
    future = time.time() + 3600
    for name in ("one.pdf", "two.pdf"):
        os.utime(library / name, (future, future))

    # Only start_scan() sets _state["scanning"], so use it rather than a bare thread.
    scan_started = scanner.start_scan()
    assert scan_started is True
    try:
        time.sleep(0.1)  # let the scan actually get going before the batch starts
        assert scanner.scan_status()["scanning"] is True

        started = transcribe_batch.start_batch(transcription_routes._batch_process_one, ids, False)
        assert started is True  # NOT refused by the scan running

        _wait_for_batch()
    finally:
        _wait_for_scan()

    status = transcribe_batch.batch_status()
    assert status["total"] == 2
    assert status["transcribed"] == 2
    assert not scanner.scan_status()["refused"]


# A second batch refuses while one is already running.


def test_a_second_batch_refuses_while_one_is_running(app_env, extractable_pdf, monkeypatch, insert_score):
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", extractable_pdf.parent)
    conn = db.connect()
    score_id = insert_score(conn, extractable_pdf.name)

    release = threading.Event()

    def blocking_process_one(sid, reconvert):
        release.wait(timeout=10)
        return transcription_routes._batch_process_one(sid, reconvert)

    first_started = transcribe_batch.start_batch(blocking_process_one, [score_id], False)
    assert first_started is True

    second_started = transcribe_batch.start_batch(transcription_routes._batch_process_one, [score_id], False)
    assert second_started is False

    release.set()
    _wait_for_batch()
    assert transcribe_batch.batch_status()["processed"] == 1


# The scan-triggered hook (#190): a freshly scanned library transcribes itself, and says so.


def test_a_scan_that_adds_scores_starts_one_pass_over_exactly_those_ids(
    library, extractable_pdf, non_extractable_pdf, monkeypatch
):
    """At the end of a scan chain, one bulk pass starts over exactly the ids it added."""
    import shutil

    shutil.copy(extractable_pdf, library / "good.pdf")
    shutil.copy(non_extractable_pdf, library / "bad.pdf")

    calls = []
    real_start_batch = transcribe_batch.start_batch

    def recording_start_batch(process_one, score_ids, reconvert=False):
        calls.append(list(score_ids))
        return real_start_batch(process_one, score_ids, reconvert)

    monkeypatch.setattr(transcribe_batch, "start_batch", recording_start_batch)

    scan_started = scanner.start_scan()
    assert scan_started is True
    status = _wait_for_scan_chain_decision()
    _wait_for_batch()

    assert len(calls) == 1, f"expected exactly one bulk pass, got {len(calls)}: {calls}"
    conn = db.connect()
    ids = {r["id"] for r in conn.execute("SELECT id FROM scores")}
    assert len(ids) == 2
    assert set(calls[0]) == ids

    batch = transcribe_batch.batch_status()
    assert batch["total"] == 2
    assert batch["transcribed"] == 1
    assert batch["non_extractable"] == 1

    good_id = conn.execute("SELECT id FROM scores WHERE path='good.pdf'").fetchone()["id"]
    bad_id = conn.execute("SELECT id FROM scores WHERE path='bad.pdf'").fetchone()["id"]
    assert conn.execute(
        "SELECT COUNT(*) FROM transcriptions WHERE score_id=?", (good_id,)
    ).fetchone()[0] == 1
    assert conn.execute(
        "SELECT COUNT(*) FROM transcriptions WHERE score_id=?", (bad_id,)
    ).fetchone()[0] == 0

    # Said in the scan's status: the startup scan runs unattended.
    assert status["transcribe_batch_started"] is True
    assert "2" in status["transcribe_batch_note"]


def test_a_scan_queues_only_the_pdfs_it_added(library, extractable_pdf, monkeypatch):
    """Only PDFs can be transcribed, so the scan doesn't queue MusicXML or Guitar Pro files."""
    import shutil

    from conftest import ENGRAVED_DIR

    shutil.copy(extractable_pdf, library / "tab.pdf")
    shutil.copy(ENGRAVED_DIR / "notation_and_tab.musicxml", library / "sheet.musicxml")
    (library / "song.gp").write_bytes(b"a guitar pro file")

    calls = []
    real_start_batch = transcribe_batch.start_batch

    def recording_start_batch(process_one, score_ids, reconvert=False):
        calls.append(list(score_ids))
        return real_start_batch(process_one, score_ids, reconvert)

    monkeypatch.setattr(transcribe_batch, "start_batch", recording_start_batch)

    assert scanner.start_scan() is True
    status = _wait_for_scan_chain_decision()
    _wait_for_batch()

    conn = db.connect()
    types = {r["path"]: (r["id"], r["file_type"])
             for r in conn.execute("SELECT id, path, file_type FROM scores")}
    assert {t for _i, t in types.values()} == {"pdf", "musicxml", "gp"}
    assert calls == [[types["tab.pdf"][0]]]

    batch = transcribe_batch.batch_status()
    assert (batch["total"], batch["transcribed"], batch["errored"]) == (1, 1, 0)
    assert "1 newly scanned" in status["transcribe_batch_note"]


def test_a_scan_that_adds_a_score_does_not_interrupt_a_bulk_pass_already_running_by_hand(
    library, extractable_pdf, monkeypatch
):
    """A hand-started pass wins: the hook is refused like a second manual call, and the scan
    says so."""
    import shutil

    shutil.copy(extractable_pdf, library / "existing.pdf")
    scanner._scan()
    conn = db.connect()
    existing_id = conn.execute(
        "SELECT id FROM scores WHERE path='existing.pdf'"
    ).fetchone()["id"]

    release = threading.Event()

    def blocking_process_one(score_id, reconvert):
        release.wait(timeout=10)
        return transcription_routes._batch_process_one(score_id, reconvert)

    hand_started = transcribe_batch.start_batch(blocking_process_one, [existing_id], False)
    assert hand_started is True

    try:
        shutil.copy(extractable_pdf, library / "fresh.pdf")
        scan_started = scanner.start_scan()
        assert scan_started is True
        status = _wait_for_scan_chain_decision()

        assert status["transcribe_batch_started"] is False, status
        assert status["transcribe_batch_note"]
        assert "already running" in status["transcribe_batch_note"]

        # The hand-started pass still has just its own score.
        running = transcribe_batch.batch_status()
        assert running["running"] is True
        assert running["total"] == 1
    finally:
        release.set()
        _wait_for_batch()

    # No queue (#190): the scanned score really wasn't transcribed.
    fresh_id = conn.execute("SELECT id FROM scores WHERE path='fresh.pdf'").fetchone()["id"]
    assert conn.execute(
        "SELECT COUNT(*) FROM transcriptions WHERE score_id=?", (fresh_id,)
    ).fetchone()[0] == 0


def test_a_chained_rescan_starts_one_bulk_pass_over_the_union_of_every_id_the_chain_added(
    library, extractable_pdf, monkeypatch
):
    """hash_file is slowed so the second start_scan() is declined and joins the chain."""
    import shutil

    shutil.copy(extractable_pdf, library / "one.pdf")

    calls = []
    real_start_batch = transcribe_batch.start_batch

    def recording_start_batch(process_one, score_ids, reconvert=False):
        calls.append(list(score_ids))
        return real_start_batch(process_one, score_ids, reconvert)

    monkeypatch.setattr(transcribe_batch, "start_batch", recording_start_batch)

    real_hash_file = scanner.hash_file

    def slow_hash_file(path):
        time.sleep(0.3)
        return real_hash_file(path)

    monkeypatch.setattr(scanner, "hash_file", slow_hash_file)

    scan_started = scanner.start_scan()
    assert scan_started is True
    time.sleep(0.1)  # let it start hashing one.pdf
    assert scanner.scan_status()["scanning"] is True

    # A second file lands mid-pass; its scan request is declined, as the listing was already taken.
    shutil.copy(extractable_pdf, library / "two.pdf")
    second_call_started = scanner.start_scan()
    assert second_call_started is False

    _wait_for_scan_chain_decision()
    _wait_for_batch()

    assert len(calls) == 1, (
        f"expected one bulk pass for the whole chain, got {len(calls)}: {calls}"
    )
    conn = db.connect()
    ids = {r["id"] for r in conn.execute("SELECT id FROM scores")}
    assert len(ids) == 2
    assert set(calls[0]) == ids

    batch = transcribe_batch.batch_status()
    assert batch["total"] == 2
    assert batch["transcribed"] == 2


def test_an_upload_starts_exactly_one_bulk_pass_over_exactly_the_uploaded_scores_id(
    client, library, extractable_pdf, monkeypatch
):
    """An upload triggers a scan, so the same hook covers it; checked through the real endpoint."""
    calls = []
    real_start_batch = transcribe_batch.start_batch

    def recording_start_batch(process_one, score_ids, reconvert=False):
        calls.append(list(score_ids))
        return real_start_batch(process_one, score_ids, reconvert)

    monkeypatch.setattr(transcribe_batch, "start_batch", recording_start_batch)

    res = client.post(
        "/api/upload?folder=Uploads",
        files={"file": ("fresh.pdf", extractable_pdf.read_bytes(), "application/pdf")},
    )
    assert res.status_code == 200

    _wait_for_scan_chain_decision()
    _wait_for_batch()

    conn = db.connect()
    uploaded_id = conn.execute(
        "SELECT id FROM scores WHERE path='Uploads/fresh.pdf'"
    ).fetchone()["id"]

    assert len(calls) == 1, f"expected exactly one bulk pass, got {len(calls)}: {calls}"
    assert calls[0] == [uploaded_id]

    status = transcribe_batch.batch_status()
    assert status["total"] == 1
    assert status["transcribed"] == 1


def test_a_scan_landing_right_after_the_chain_decision_does_not_lose_the_chains_ids(
    library, extractable_pdf, monkeypatch
):
    """The chain's decision and the clearing of `_chain_added_ids` happen under one
    lock. Pinned synchronously: racing threads wouldn't hit the gap (the GIL)."""
    import shutil

    shutil.copy(extractable_pdf, library / "one.pdf")

    calls = []
    real_start_batch = transcribe_batch.start_batch

    def recording_start_batch(process_one, score_ids, reconvert=False):
        calls.append(list(score_ids))
        return real_start_batch(process_one, score_ids, reconvert)

    monkeypatch.setattr(transcribe_batch, "start_batch", recording_start_batch)

    real_finish = scanner._finish_scan_chain
    intruder_started = []
    fired = False

    def intruding_finish(ids, generation):
        # Fire once: the intruder's own chain finishes through this wrapper too.
        nonlocal fired
        if not fired:
            fired = True
            intruder_started.append(scanner.start_scan())
        return real_finish(ids, generation)

    monkeypatch.setattr(scanner, "_finish_scan_chain", intruding_finish)

    scan_started = scanner.start_scan()
    assert scan_started is True
    _wait_for_scan()
    _wait_for_scan()
    _wait_for_batch()

    assert intruder_started == [True], "the intruding scan never actually ran"
    assert len(calls) == 1, f"expected exactly one bulk pass, got {len(calls)}: {calls}"
    conn = db.connect()
    one_id = conn.execute("SELECT id FROM scores WHERE path='one.pdf'").fetchone()["id"]
    assert calls[0] == [one_id]

    status = scanner.scan_status()
    assert status["transcribe_batch_started"] is None, (
        f"chain A's stale write clobbered chain B's own status: {status}"
    )
    assert status["transcribe_batch_note"] is None, (
        f"chain A's stale write clobbered chain B's own status: {status}"
    )


def test_a_scan_that_adds_one_score_does_not_transcribe_a_pre_existing_untranscribed_one(
    library, extractable_pdf, monkeypatch
):
    """The hook gets only the ids this chain added, not every untranscribed score."""
    import shutil

    pre_existing_path = "pre-existing.pdf"
    shutil.copy(extractable_pdf, library / pre_existing_path)
    scanner._scan()
    conn = db.connect()
    pre_existing_id = conn.execute(
        "SELECT id FROM scores WHERE path=?", (pre_existing_path,)
    ).fetchone()["id"]

    calls = []
    real_start_batch = transcribe_batch.start_batch

    def recording_start_batch(process_one, score_ids, reconvert=False):
        calls.append(list(score_ids))
        return real_start_batch(process_one, score_ids, reconvert)

    monkeypatch.setattr(transcribe_batch, "start_batch", recording_start_batch)

    shutil.copy(extractable_pdf, library / "fresh.pdf")
    scan_started = scanner.start_scan()
    assert scan_started is True
    _wait_for_scan_chain_decision()
    _wait_for_batch()

    assert len(calls) == 1, f"expected exactly one bulk pass, got {len(calls)}: {calls}"
    fresh_id = conn.execute("SELECT id FROM scores WHERE path='fresh.pdf'").fetchone()["id"]
    assert calls[0] == [fresh_id], (
        f"expected the pass to run over exactly the added id, got {calls[0]} - "
        f"the pre-existing score's id was {pre_existing_id}"
    )

    # The pre-existing score stays untranscribed.
    assert conn.execute(
        "SELECT COUNT(*) FROM transcriptions WHERE score_id=?", (pre_existing_id,)
    ).fetchone()[0] == 0


def test_the_chain_never_reconverts_a_score_transcribed_out_of_band_before_it_finishes(
    library, extractable_pdf, monkeypatch
):
    """The hook passes reconvert=False, so a score transcribed by hand mid-chain isn't
    replaced."""
    import shutil

    shutil.copy(extractable_pdf, library / "one.pdf")

    real_hash_file = scanner.hash_file

    def slow_hash_file(path):
        time.sleep(0.3)
        return real_hash_file(path)

    monkeypatch.setattr(scanner, "hash_file", slow_hash_file)

    scan_started = scanner.start_scan()
    assert scan_started is True
    time.sleep(0.1)  # let it start hashing one.pdf
    assert scanner.scan_status()["scanning"] is True

    shutil.copy(extractable_pdf, library / "two.pdf")
    second_call_started = scanner.start_scan()
    assert second_call_started is False  # merges into the same chain

    # one.pdf waits in _chain_added_ids while the second pass runs; poll for its row.
    conn = db.connect()
    deadline = time.monotonic() + 5.0
    one_id = None
    while one_id is None:
        row = conn.execute("SELECT id FROM scores WHERE path='one.pdf'").fetchone()
        if row:
            one_id = row["id"]
            break
        if time.monotonic() > deadline:
            raise AssertionError("one.pdf's row never appeared")
        time.sleep(0.02)
    # Transcribed by hand while the chain is still on its second pass.
    transcription_routes.transcribe(one_id, body=None)
    hand_made = transcription_routes.get_transcription(one_id)
    assert hand_made["source"] == "extracted"

    _wait_for_scan_chain_decision()
    _wait_for_batch()

    status = transcribe_batch.batch_status()
    two_id = conn.execute("SELECT id FROM scores WHERE path='two.pdf'").fetchone()["id"]
    by_id = {line["score_id"]: line for line in status["results"]}
    assert set(by_id) == {one_id, two_id}, by_id
    # Already transcribed, not redone: the reconvert=False claim.
    assert by_id[one_id]["outcome"] == "already_transcribed", by_id[one_id]
    assert by_id[two_id]["outcome"] == "transcribed", by_id[two_id]

    # And the content survived, not just the label.
    still = transcription_routes.get_transcription(one_id)
    assert still["source"] == "extracted"
    assert still["updated_at"] == hand_made["updated_at"]
    assert still["content"] == hand_made["content"]


def test_a_chain_with_no_hook_registered_still_clears_its_own_ids(
    library, extractable_pdf, monkeypatch
):
    """With no hook registered, the chain still consumes its ids, so a later chain doesn't
    inherit them."""
    import shutil

    monkeypatch.setattr(scanner, "_transcribe_process_one", None)
    shutil.copy(extractable_pdf, library / "one.pdf")

    scan_started = scanner.start_scan()
    assert scan_started is True
    # With no hook, transcribe_batch_started stays None, so wait for the scan only.
    _wait_for_scan()

    assert scanner._chain_added_ids == []
    assert transcribe_batch.batch_status()["running"] is False
    status = scanner.scan_status()
    assert status["transcribe_batch_started"] is None
    assert status["transcribe_batch_note"] is None


def test_a_plain_start_scan_landing_right_after_a_chain_continues_does_not_lose_the_chains_ids(
    library, extractable_pdf, monkeypatch
):
    """An ordinary start_scan() landing after the lock releases must not reset
    `_chain_added_ids` before the continuation."""
    import shutil

    shutil.copy(extractable_pdf, library / "one.pdf")

    calls = []
    real_start_batch = transcribe_batch.start_batch

    def recording_start_batch(process_one, score_ids, reconvert=False):
        calls.append(list(score_ids))
        return real_start_batch(process_one, score_ids, reconvert)

    monkeypatch.setattr(transcribe_batch, "start_batch", recording_start_batch)

    real_hash_file = scanner.hash_file

    def slow_hash_file(path):
        time.sleep(0.3)
        return real_hash_file(path)

    monkeypatch.setattr(scanner, "hash_file", slow_hash_file)

    intruder_started = []
    fired = False

    def intruding_hook(continuing):
        nonlocal fired
        if continuing and not fired:
            fired = True
            # An ordinary start_scan() the moment the deciding lock releases.
            intruder_started.append(scanner.start_scan())

    monkeypatch.setattr(scanner, "_after_chain_decided", intruding_hook)

    scan_started = scanner.start_scan()
    assert scan_started is True
    time.sleep(0.1)  # let it start hashing one.pdf
    assert scanner.scan_status()["scanning"] is True

    shutil.copy(extractable_pdf, library / "two.pdf")
    second_call_started = scanner.start_scan()
    assert second_call_started is False  # the chain will continue

    _wait_for_scan()
    _wait_for_batch()

    assert fired, "the hook never fired for the continuing branch"
    # `scanning` is already True from the same lock that decided to continue, so it's refused.
    assert intruder_started == [False], (
        f"the intruding start_scan() was not refused: {intruder_started}"
    )

    assert len(calls) == 1, f"expected exactly one bulk pass, got {len(calls)}: {calls}"
    conn = db.connect()
    one_id = conn.execute("SELECT id FROM scores WHERE path='one.pdf'").fetchone()["id"]
    two_id = conn.execute("SELECT id FROM scores WHERE path='two.pdf'").fetchone()["id"]
    assert set(calls[0]) == {one_id, two_id}, (
        f"expected the union {{one_id, two_id}}, got {calls[0]}"
    )


def test_a_mutation_landing_right_after_a_chain_continues_does_not_lose_the_chains_ids(
    library, extractable_pdf, monkeypatch
):
    """A move or delete landing in the same gap can't begin: `scanning` is already True."""
    import shutil

    shutil.copy(extractable_pdf, library / "one.pdf")

    calls = []
    real_start_batch = transcribe_batch.start_batch

    def recording_start_batch(process_one, score_ids, reconvert=False):
        calls.append(list(score_ids))
        return real_start_batch(process_one, score_ids, reconvert)

    monkeypatch.setattr(transcribe_batch, "start_batch", recording_start_batch)

    real_hash_file = scanner.hash_file

    def slow_hash_file(path):
        time.sleep(0.3)
        return real_hash_file(path)

    monkeypatch.setattr(scanner, "hash_file", slow_hash_file)

    mutation_started = []
    mutation_cm = {}
    fired = False

    def intruding_hook(continuing):
        nonlocal fired
        if continuing and not fired:
            fired = True
            try:
                cm = scanner.hold_library_still()
                cm.__enter__()
            except scanner.LibraryBusy:
                mutation_started.append(False)
            else:
                mutation_started.append(True)
                mutation_cm["cm"] = cm

    monkeypatch.setattr(scanner, "_after_chain_decided", intruding_hook)

    scan_started = scanner.start_scan()
    assert scan_started is True
    time.sleep(0.1)
    assert scanner.scan_status()["scanning"] is True

    shutil.copy(extractable_pdf, library / "two.pdf")
    second_call_started = scanner.start_scan()
    assert second_call_started is False

    try:
        _wait_for_scan()
        _wait_for_batch()
    finally:
        # If the mutation got in (the bug) it's still held; exit it so its follow-up
        # scan runs and `_mutating` isn't left stuck for later tests.
        cm = mutation_cm.get("cm")
        if cm is not None:
            cm.__exit__(None, None, None)
            _wait_for_scan()
            _wait_for_batch()

    assert fired, "the hook never fired for the continuing branch"
    # hold_library_still refuses before setting `_mutating`.
    assert mutation_started == [False], (
        f"the intruding mutation was not refused: {mutation_started}"
    )

    assert len(calls) == 1, f"expected exactly one bulk pass, got {len(calls)}: {calls}"
    conn = db.connect()
    one_id = conn.execute("SELECT id FROM scores WHERE path='one.pdf'").fetchone()["id"]
    two_id = conn.execute("SELECT id FROM scores WHERE path='two.pdf'").fetchone()["id"]
    assert set(calls[0]) == {one_id, two_id}, (
        f"expected the union {{one_id, two_id}}, got {calls[0]}"
    )


def test_a_newer_chain_accepted_after_start_batch_returns_does_not_have_its_status_clobbered(
    library, extractable_pdf, monkeypatch
):
    """A newer chain accepted between start_batch returning and the older chain's
    status write keeps its own None status (the generation check)."""
    import shutil

    shutil.copy(extractable_pdf, library / "one.pdf")

    def intruding_hook(ids):
        with scanner._state_lock:
            scanner._begin_scan_locked(_continuing_chain=False)
            scanner._state["scanning"] = False

    monkeypatch.setattr(scanner, "_before_finish_writes_status", intruding_hook)

    scan_started = scanner.start_scan()
    assert scan_started is True
    _wait_for_scan()
    _wait_for_batch()

    status = scanner.scan_status()
    assert status["transcribe_batch_started"] is None, (
        f"the older chain's write clobbered the newer chain's status: {status}"
    )
    assert status["transcribe_batch_note"] is None, (
        f"the older chain's write clobbered the newer chain's status: {status}"
    )
