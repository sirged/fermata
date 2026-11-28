"""Whether the OpenAPI document is valid, complete (summary, description, tag and
success schema per route), matched by real responses, and lossless on the wire."""

import re
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from openapi_spec_validator import validate as validate_openapi

import fastapi.routing as fastapi_routing
from fermata import api, api_models, library_ops
from fermata.routes import transcription as transcription_routes
from fermata.main import app as full_app

# The routes that answer with bytes (a FileResponse or a zip): documented by a
# real content type instead of a JSON schema.
_BINARY_ROUTES = {
    ("GET", "/api/scores/{score_id}/file"),
    ("GET", "/api/scores/{score_id}/thumb"),
    ("GET", "/api/export"),
}


def _assert_wire_carries_every_raw_key(raw, wire, route: str, path: str = ""):
    """Every key in `raw` (the handler's return) is at the same path in `wire` (the JSON
    sent), recursively. Key presence only; the models check types."""
    if isinstance(raw, dict):
        assert isinstance(wire, dict), (
            f"{route}: at '{path or '(root)'}' the raw return was a dict but the wire "
            f"response was {type(wire).__name__} - response_model changed the shape, "
            "not just dropped a field"
        )
        for key, raw_value in raw.items():
            assert key in wire, (
                f"{route}: field '{path}{key}' is on the handler's raw return but missing "
                "from the wire JSON - grow its response model in api_models.py to include it"
            )
            _assert_wire_carries_every_raw_key(raw_value, wire[key], route, f"{path}{key}.")
    elif isinstance(raw, (list, tuple)):
        if not isinstance(wire, list):
            return  # a type mismatch is the model checks' to catch
        for i, (raw_item, wire_item) in enumerate(zip(raw, wire, strict=False)):
            _assert_wire_carries_every_raw_key(raw_item, wire_item, route, f"{path}[{i}].")


class _DriftGuardedClient:
    """A TestClient whose JSON requests are checked by _assert_wire_carries_every_raw_key,
    from one `_captured` entry per request."""

    def __init__(self, inner: TestClient, captured: list):
        self._inner = inner
        self._captured = captured

    def _call(self, method: str, url: str, **kwargs):
        before = len(self._captured)
        resp = getattr(self._inner, method)(url, **kwargs)
        new_raws = self._captured[before:]
        content_type = resp.headers.get("content-type", "")
        if new_raws and content_type.startswith("application/json"):
            _assert_wire_carries_every_raw_key(
                new_raws[-1], resp.json(), f"{method.upper()} {url}"
            )
        return resp

    def get(self, url, **kw):
        return self._call("get", url, **kw)

    def post(self, url, **kw):
        return self._call("post", url, **kw)

    def put(self, url, **kw):
        return self._call("put", url, **kw)

    def patch(self, url, **kw):
        return self._call("patch", url, **kw)

    def delete(self, url, **kw):
        return self._call("delete", url, **kw)


@pytest.fixture
def client(app_env, monkeypatch):
    """The router alone on a throwaway database, wrapped in _DriftGuardedClient.
    Schema assertions use `full_app` instead."""
    app = FastAPI()
    app.include_router(api.router)

    captured: list = []
    original = fastapi_routing.run_endpoint_function

    async def spy(*, dependant, values, is_coroutine):
        result = await original(dependant=dependant, values=values, is_coroutine=is_coroutine)
        captured.append(result)
        return result

    monkeypatch.setattr(fastapi_routing, "run_endpoint_function", spy)
    return _DriftGuardedClient(TestClient(app), captured)


@pytest.fixture
def openapi_schema():
    return full_app.openapi()


def test_openapi_document_validates_against_the_spec(openapi_schema):
    """validate_openapi raises on the first problem; there's no assertion to write."""
    validate_openapi(openapi_schema)


def test_openapi_json_is_actually_served(app_env, monkeypatch):
    monkeypatch.setattr("fermata.main.scanner.start_scan", lambda: False)
    monkeypatch.setattr("fermata.main.init_db", lambda: None)
    with TestClient(full_app) as c:
        resp = c.get("/openapi.json")
        assert resp.status_code == 200
        assert resp.json()["paths"]


def test_docs_page_renders(app_env, monkeypatch):
    """GET /docs returns a Swagger UI page, not merely not-404."""
    monkeypatch.setattr("fermata.main.scanner.start_scan", lambda: False)
    monkeypatch.setattr("fermata.main.init_db", lambda: None)
    with TestClient(full_app) as c:
        resp = c.get("/docs")
        assert resp.status_code == 200
        assert "text/html" in resp.headers["content-type"]
        assert "swagger-ui" in resp.text.lower()
        assert full_app.title in resp.text
        # An exact Swagger UI release, checked by SRI, and nothing else may run.
        assert resp.text.count('integrity="sha384-') == 2
        assert "swagger-ui-dist@5." in resp.text
        assert "'unsafe-inline'" not in resp.headers["content-security-policy"].split(";")[1]


def _operations(schema):
    for path, methods in schema["paths"].items():
        for method, op in methods.items():
            if method.upper() not in ("GET", "POST", "PUT", "PATCH", "DELETE"):
                continue  # not an operation object (e.g. "parameters")
            yield method.upper(), path, op


def test_every_route_is_documented(openapi_schema):
    """A route without a docstring, tag or response_model fails, naming the
    route and what's missing."""
    problems = []
    for method, path, op in _operations(openapi_schema):
        route = f"{method} {path}"
        if not op.get("summary"):
            problems.append(f"{route}: no summary (add response_model/tags and check the route is spelled with a docstring)")
        if not op.get("description"):
            problems.append(f"{route}: no docstring - add one to the handler function")
        if not op.get("tags"):
            problems.append(f"{route}: no tags=[...] on the route decorator")
        responses = op.get("responses", {})
        ok_response = responses.get("200") or responses.get("201") or next(
            (v for k, v in responses.items() if k.startswith("2")), None
        )
        if ok_response is None:
            problems.append(f"{route}: no 2xx response documented at all")
            continue
        content = ok_response.get("content", {})
        if (method, path) in _BINARY_ROUTES:
            if not content:
                problems.append(
                    f"{route}: binary route declared no content type - add responses={{200: "
                    f"{{'content': {{'<mime-type>': {{}}}}}}}} to the decorator"
                )
        else:
            # response_model=None still emits `{"schema": {}}`, so require a
            # non-empty schema, not just the key.
            schema_present = any(media.get("schema") for media in content.values())
            if not schema_present:
                problems.append(
                    f"{route}: no response schema - add response_model=<Model> to the route "
                    "decorator (see fermata/api_models.py)"
                )
    assert not problems, "undocumented route(s):\n" + "\n".join(problems)


def test_every_route_has_exactly_the_expected_operation_count(openapi_schema):
    """Update the number in the same commit that adds or removes a route."""
    count = sum(1 for _ in _operations(openapi_schema))
    assert count == 77


def test_binary_routes_do_not_advertise_a_json_content_type(openapi_schema):
    """Without `response_class=FileResponse`, FastAPI also advertises
    application/json; only the real content types may appear."""
    for method, path in _BINARY_ROUTES:
        content = openapi_schema["paths"][path][method.lower()]["responses"]["200"]["content"]
        assert "application/json" not in content, (
            f"{method} {path} advertises application/json - add "
            "response_class=FileResponse to its decorator"
        )
        assert content, f"{method} {path} advertises no content type at all"


def test_system_and_settings_responses_match_their_models(client):
    api_models.HealthOut.model_validate(client.get("/api/health").json())
    api_models.VersionOut.model_validate(client.get("/api/version").json())
    api_models.MeOut.model_validate(client.get("/api/me").json())
    api_models.SettingsOut.model_validate(client.get("/api/settings").json())
    api_models.SettingsOut.model_validate(
        client.put("/api/settings", json={"staff_theme": "noir"}).json()
    )


def test_instrument_responses_match_their_models(client):
    api_models.InstrumentPresetOut.model_validate(
        client.get("/api/instruments/presets").json()[0]
    )
    api_models.InstrumentLimitsOut.model_validate(client.get("/api/instruments/limits").json())
    body = {
        "name": "Test guitar",
        "string_count": 6,
        "string_pitches": ["E2", "A2", "D3", "G3", "B3", "E4"],
        "fretted": True,
        "fret_count": 22,
        "capo": 0,
    }
    created = client.post("/api/instruments", json=body)
    instrument = api_models.InstrumentOut.model_validate(created.json())

    for item in client.get("/api/instruments").json():
        api_models.InstrumentOut.model_validate(item)
    api_models.InstrumentOut.model_validate(
        client.get(f"/api/instruments/{instrument.id}").json()
    )
    api_models.InstrumentOut.model_validate(
        client.put(f"/api/instruments/{instrument.id}", json=body).json()
    )
    api_models.InstrumentDeleteOut.model_validate(
        client.delete(f"/api/instruments/{instrument.id}").json()
    )


def test_library_responses_match_their_models(client, insert_score):
    from fermata import db

    conn = db.connect()
    score_id = insert_score(conn, "Some Piece.pdf", title="Some Piece")
    conn.execute("INSERT INTO tags(name) VALUES ('warm-up')")
    conn.execute(
        "INSERT INTO score_tags(score_id, tag_id) SELECT ?, id FROM tags WHERE name = 'warm-up'",
        (score_id,),
    )
    conn.commit()

    for item in client.get("/api/scores").json():
        api_models.ScoreOut.model_validate(item)
    api_models.ScoreOut.model_validate(client.get(f"/api/scores/{score_id}").json())
    api_models.ScoreOut.model_validate(
        client.patch(f"/api/scores/{score_id}", json={"favorite": True}).json()
    )
    for item in client.get("/api/collections").json():
        api_models.CollectionOut.model_validate(item)
    for item in client.get("/api/tags").json():
        api_models.TagOut.model_validate(item)
    for group in client.get("/api/duplicates").json():
        api_models.DuplicateGroupOut.model_validate(group)


def test_library_management_responses_match_their_models(client, app_env, monkeypatch, tmp_path):
    """Every library-management route through the drift-guarded client, on a real file:
    the move checks the file's content, so a stub row would be refused."""
    from fermata import config, db, scanner

    root = config.LIBRARY_DIR
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", root)
    monkeypatch.setattr(scanner, "LIBRARY_DIR", root)
    (root / "Inbox").mkdir(parents=True, exist_ok=True)
    score_file = root / "Inbox" / "Study.pdf"
    score_file.write_bytes(b"a score file")
    stat = score_file.stat()

    conn = db.connect()
    score_id = conn.execute(
        """INSERT INTO scores(title, collection, path, file_type, hash, size, mtime)
           VALUES ('Study', 'Inbox', 'Inbox/Study.pdf', 'pdf', ?, ?, ?)""",
        (scanner.hash_file(score_file), stat.st_size, stat.st_mtime),
    ).lastrowid
    conn.commit()

    for item in client.get("/api/library/folders").json():
        api_models.FolderOut.model_validate(item)
    api_models.FolderCreateOut.model_validate(
        client.post("/api/library/folders", json={"path": "Classical"}).json()
    )
    api_models.ScoreMoveOut.model_validate(
        client.post(f"/api/scores/{score_id}/move", json={"folder": "Classical"}).json()
    )
    api_models.LibraryMoveOut.model_validate(
        client.post(
            "/api/library/move", json={"score_ids": [score_id], "folder": "Classical/Beta"}
        ).json()
    )
    api_models.FolderRenameOut.model_validate(
        client.post(
            "/api/library/folders/rename",
            json={"from_path": "Classical", "to_path": "Romantic", "dry_run": False},
        ).json()
    )
    api_models.ScoreDeleteOut.model_validate(client.delete(f"/api/scores/{score_id}").json())
    for item in client.get("/api/trash").json():
        api_models.ScoreOut.model_validate(item)
    api_models.ScoreRestoreOut.model_validate(
        client.post(f"/api/trash/{score_id}/restore").json()
    )
    # A trashed line carries a receipt and a missing id doesn't; both go through.
    api_models.LibraryTrashOut.model_validate(
        client.post("/api/library/trash", json={"score_ids": [score_id, 999999]}).json()
    )
    api_models.ScorePurgeOut.model_validate(client.delete(f"/api/trash/{score_id}").json())


def test_practice_responses_match_their_models(client, insert_score):
    from fermata import db

    conn = db.connect()
    score_id = insert_score(conn, "Practice Piece.pdf", title="Practice Piece")
    conn.commit()

    logged = client.post(f"/api/scores/{score_id}/practice", json={"seconds": 600})
    api_models.LogPracticeOut.model_validate(logged.json())
    api_models.ScorePracticeOut.model_validate(
        client.get(f"/api/scores/{score_id}/practice").json()
    )

    session = api_models.PracticeSessionOut.model_validate(
        client.post("/api/practice/sessions", json={"seconds": 300, "activity": "free"}).json()
    )
    api_models.PracticeSessionOut.model_validate(
        client.patch(
            f"/api/practice/sessions/{session.id}", json={"rating": 4}
        ).json()
    )
    # A session, tempo, mode, rating and goal are present, so the nested
    # objects under `progress` aren't empty for the drift guard.
    detailed = client.post(
        f"/api/scores/{score_id}/practice",
        json={"seconds": 900, "tempo_bpm": 90, "target_tempo_bpm": 120, "mode": "section", "rating": 4},
    )
    assert detailed.status_code == 200, detailed.text
    scoped = client.post(
        "/api/practice/goals",
        json={"scope": "score", "score_id": score_id, "target_days": 2, "intent": "bar 34"},
    )
    assert scoped.status_code == 200, scoped.text
    api_models.ScoreProgressOut.model_validate(
        client.get(f"/api/scores/{score_id}/practice/progress").json()
    )
    client.delete(f"/api/practice/goals/{scoped.json()['id']}")

    api_models.SessionListOut.model_validate(client.get("/api/practice/sessions").json())
    api_models.PracticeSummaryOut.model_validate(client.get("/api/practice/summary").json())
    api_models.PracticeHistoryOut.model_validate(client.get("/api/practice/history").json())
    api_models.SessionDeleteOut.model_validate(
        client.delete(f"/api/practice/sessions/{session.id}").json()
    )

    goal = api_models.GoalOut.model_validate(
        client.post("/api/practice/goals", json={"target_days": 3}).json()
    )
    api_models.CurrentGoalOut.model_validate(client.get("/api/practice/goals/current").json())
    api_models.GoalListOut.model_validate(client.get("/api/practice/goals").json())
    api_models.GoalOut.model_validate(
        client.patch(f"/api/practice/goals/{goal.id}", json={"target_days": 5}).json()
    )
    api_models.PracticeReviewOut.model_validate(client.get("/api/practice/review").json())
    api_models.GoalDeleteOut.model_validate(
        client.delete(f"/api/practice/goals/{goal.id}").json()
    )


def test_a_goal_about_a_deleted_score_still_validates(client, insert_score):
    """For an uncountable goal the handler omits `sessions_inferred` and `inferred`; the
    wire carries them as null. Checked on the raw JSON."""
    from fermata import db

    conn = db.connect()
    score_id = insert_score(conn, "Deleted Piece.pdf", title="Deleted Piece")
    conn.commit()
    goal = client.post(
        "/api/practice/goals", json={"scope": "score", "score_id": score_id, "target_days": 3}
    ).json()
    conn.execute("DELETE FROM scores WHERE id = ?", (score_id,))
    conn.commit()

    wire = client.get("/api/practice/goals").json()["goals"][0]
    progress = wire["progress"]
    assert progress["countable"] is False
    assert "sessions_inferred" in progress and progress["sessions_inferred"] is None
    for day in progress["days"]:
        assert "inferred" in day and day["inferred"] is None

    validated = api_models.GoalOut.model_validate(wire)
    assert validated.progress.countable is False
    assert validated.progress.sessions_inferred is None
    assert all(day.inferred is None for day in validated.progress.days)
    assert goal["id"] == validated.id


def test_setlist_responses_match_their_models(client, insert_score):
    """The eight setlist routes, with a real member so nested fields aren't empty."""
    from fermata import db

    conn = db.connect()
    first = insert_score(conn, "Setlist One.pdf", title="Setlist One")
    second = insert_score(conn, "Setlist Two.pdf", title="Setlist Two")
    conn.commit()

    created = api_models.SetlistOut.model_validate(
        client.post("/api/setlists", json={"name": "Friday gig"}).json()
    )
    for item in client.get("/api/setlists").json():
        api_models.SetlistOut.model_validate(item)

    client.post(f"/api/setlists/{created.id}/scores", json={"score_id": first})
    api_models.SetlistDetailOut.model_validate(
        client.post(f"/api/setlists/{created.id}/scores", json={"score_id": second}).json()
    )
    api_models.SetlistDetailOut.model_validate(
        client.get(f"/api/setlists/{created.id}").json()
    )
    api_models.SetlistDetailOut.model_validate(
        client.put(
            f"/api/setlists/{created.id}/order", json={"score_ids": [second, first]}
        ).json()
    )
    api_models.SetlistDetailOut.model_validate(
        client.patch(f"/api/setlists/{created.id}", json={"name": "Saturday gig"}).json()
    )
    api_models.SetlistDetailOut.model_validate(
        client.delete(f"/api/setlists/{created.id}/scores/{first}").json()
    )
    api_models.SetlistDeleteOut.model_validate(
        client.delete(f"/api/setlists/{created.id}").json()
    )


def test_transcription_responses_match_their_models(client, insert_score, extractable_pdf, monkeypatch):
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", extractable_pdf.parent)
    from fermata import db

    conn = db.connect()
    score_id = insert_score(conn, extractable_pdf.name)
    conn.commit()

    api_models.TranscriptionAnalysisOut.model_validate(
        client.get(f"/api/scores/{score_id}/transcription/analysis").json()
    )
    extracted = client.post(f"/api/scores/{score_id}/transcribe")
    api_models.TranscribeResultOut.model_validate(extracted.json())
    api_models.TranscriptionOut.model_validate(
        client.get(f"/api/scores/{score_id}/transcription").json()
    )
    edited = client.put(
        f"/api/scores/{score_id}/transcription", json={"content": '\\title "x"\n.\n:4 0.1 |'}
    )
    api_models.TranscriptionOut.model_validate(edited.json())
    api_models.TranscriptionOut.model_validate(
        client.delete(f"/api/scores/{score_id}/transcription").json()
    )


def test_proof_responses_match_their_models(client, insert_score, extractable_pdf, monkeypatch):
    """defective_bars, not the clean fixture, so there are issue records,
    groups and regions to walk."""
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", extractable_pdf.parent)
    from fermata import db

    conn = db.connect()
    score_id = insert_score(conn, "defective_bars.pdf")
    conn.commit()
    client.post(f"/api/scores/{score_id}/transcribe")
    state = api_models.ProofOut.model_validate(
        client.get(f"/api/scores/{score_id}/proof").json())
    assert state.groups and state.bars[0].issues and state.bars[0].region
    api_models.ProofAnswerOut.model_validate(
        client.patch(f"/api/scores/{score_id}/proof",
                     json={"status": "confirmed", "pattern_key": state.groups[0].pattern_key,
                           "note": "checked"}).json())
    api_models.TranscriptionOut.model_validate(
        client.get(f"/api/scores/{score_id}/transcription").json())
    queue = api_models.ProofQueueOut.model_validate(client.get("/api/proof").json())
    assert queue.pieces and queue.pieces[0].id == score_id


def test_transcription_model_stays_in_sync_with_api_pys_bar_key_tuples():
    """TranscriptionOut can't import the key tuples (a circular import), so its fields
    are a hand-kept mirror; FastAPI drops fields not on the model silently."""
    expected = {
        *transcription_routes._BAR_KEYS,
        *transcription_routes._BAR_LIST_KEYS,
        *transcription_routes._BAR_AMOUNT_KEYS,
        *transcription_routes._PROVENANCE_KEYS,
        *transcription_routes._BAR_RECORD_KEYS,
    }
    # The raw row columns plus `warnings`, not from the tuples above.
    non_mirrored = {
        "id", "score_id", "format", "content", "source", "confidence",
        "created_at", "updated_at", "warnings",
    }
    actual = set(api_models.TranscriptionOut.model_fields) - non_mirrored
    missing = expected - actual
    extra = actual - expected
    assert not missing, f"api_models.TranscriptionOut is missing field(s) for: {sorted(missing)}"
    assert not extra, f"api_models.TranscriptionOut has field(s) no longer in routes/transcription.py's tuples: {sorted(extra)}"


def test_the_transcription_save_documents_its_precondition_and_its_refusal(openapi_schema):
    """`expected_updated_at` is described on the request body, and the 409 for a
    mismatch is in `responses`."""
    put = openapi_schema["paths"]["/api/scores/{score_id}/transcription"]["put"]

    ref = put["requestBody"]["content"]["application/json"]["schema"]["$ref"]
    name = ref.rsplit("/", 1)[-1]
    body = openapi_schema["components"]["schemas"][name]
    assert "expected_updated_at" in body["properties"], (
        f"{name} does not carry expected_updated_at - #267's precondition is "
        "not in the published contract")
    field = body["properties"]["expected_updated_at"]
    assert field.get("description"), "expected_updated_at is undocumented in the schema"
    assert "409" in field["description"], (
        "expected_updated_at's description does not say what happens when it "
        "does not match")
    # Optional, so clients written before #267 still validate.
    assert "expected_updated_at" not in body.get("required", [])

    assert "409" in put["responses"], (
        "PUT /scores/{id}/transcription answers 409 for a stale precondition "
        "and does not document it")
    described = put["responses"]["409"].get("description", "")
    assert "expected_updated_at" in described and "Nothing was written" in described


def test_trainer_responses_match_their_models(client):
    """The two fretboard-drill attempt routes, through the drift-guarded client."""
    logged = client.post(
        "/api/trainer/attempts",
        json={
            "drill": "fret_to_note",
            "direction": "position_to_note",
            "target_string": 6,
            "target_fret": 3,
            "target_note": "G",
            "given_note": "G",
        },
    )
    assert logged.status_code == 200, logged.text
    api_models.TrainerAttemptOut.model_validate(logged.json())

    api_models.TrainerAttemptListOut.model_validate(
        client.get("/api/trainer/attempts").json()
    )


def test_transcribe_batch_responses_match_their_models(
    client, insert_score, extractable_pdf, monkeypatch
):
    """POST /transcribe/batch and GET /transcribe/batch/status, through the
    drift-guarded client."""
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", extractable_pdf.parent)
    from fermata import db

    conn = db.connect()
    score_id = insert_score(conn, extractable_pdf.name)
    conn.commit()

    triggered = client.post("/api/transcribe/batch", json={"score_ids": [score_id]})
    api_models.TranscribeBatchTriggerOut.model_validate(triggered.json())

    import time as _time

    deadline = _time.monotonic() + 10
    while True:
        status = client.get("/api/transcribe/batch/status")
        api_models.TranscribeBatchStatusOut.model_validate(status.json())
        if not status.json()["running"]:
            break
        if _time.monotonic() > deadline:
            raise AssertionError("the bulk transcription pass did not finish")
        _time.sleep(0.02)
    assert status.json()["results"][0]["outcome"] == "transcribed"


def test_scan_and_upload_responses_match_their_models(client, monkeypatch):
    from fermata import config, scanner

    monkeypatch.setattr(scanner, "start_scan", lambda **kw: True)
    api_models.ScanStatusOut.model_validate(client.get("/api/scan/status").json())
    api_models.ScanTriggerOut.model_validate(client.post("/api/scan").json())

    # library_ops bound LIBRARY_DIR at import, so repoint it to app_env's folder.
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", config.LIBRARY_DIR)
    uploaded = client.post(
        "/api/upload?folder=Uploads",
        files={"file": ("thing.pdf", b"%PDF-1.4 not a real pdf", "application/pdf")},
    )
    assert uploaded.status_code == 200
    api_models.UploadOut.model_validate(uploaded.json())


def test_response_validation_actually_rejects_a_bad_response():
    """A route using the same `response_model=HealthOut` idiom, returning a body
    HealthOut forbids, fails rather than serving it."""
    from fastapi import APIRouter, FastAPI
    from fastapi.testclient import TestClient

    probe = APIRouter()

    @probe.get("/probe/health", response_model=api_models.HealthOut)
    def broken_health():
        return {"status": None}

    app = FastAPI()
    app.include_router(probe)
    probe_client = TestClient(app)

    with pytest.raises(Exception) as exc_info:
        probe_client.get("/probe/health")
    assert "ResponseValidationError" in type(exc_info.value).__name__


def test_fermata_api_exports_only_the_router_and_the_upload_sweep():
    """A helper imported into fermata.api would be a second binding: patching it there
    would change nothing a route looks up."""
    public = {name for name in vars(api) if not name.startswith("_")}
    assert public == {"APIRouter", "router", "sweep_stale_upload_files"}

    patching = re.compile(r"setattr\(\s*api\s*[,.]")
    here = Path(__file__).resolve()
    offenders = [
        f"{path.name}:{number}"
        for path in sorted(here.parent.glob("*.py"))
        if path != here
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if patching.search(line)
    ]
    assert not offenders, f"tests patching a name through fermata.api: {offenders}"
