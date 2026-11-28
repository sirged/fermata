"""Pins docs/api.md's prose (identifiers, status codes, tool count, archive contents)
to the code; test_api_docs.py pins the route table. Sections are found by heading."""

import ast
import importlib
import re
from pathlib import Path

import pytest

from fermata import mcp_tools, practice
from fermata.db import SCHEMA_VERSION
from fermata.main import app as full_app

DOC_PATH = Path(__file__).resolve().parents[2] / "docs" / "api.md"
PACKAGE = Path(__file__).resolve().parents[2] / "server" / "fermata"
# The route modules and the plain modules their handlers call into.
HTTP_SOURCES = (
    PACKAGE / "api.py",
    PACKAGE / "library_ops.py",
    PACKAGE / "portability.py",
    PACKAGE / "rows.py",
    *sorted((PACKAGE / "routes").glob("*.py")),
)
PRACTICE_PY = Path(__file__).resolve().parents[2] / "server" / "fermata" / "practice.py"

_BACKTICK = re.compile(r"`([^`\n]+)`")
_FENCE = re.compile(r"```.*?```", re.S)
_HEADING = re.compile(r"^(#{2,3}) (.+)$", re.M)
_ROUTE = re.compile(r"^(GET|POST|PUT|PATCH|DELETE) (/\S+)$")
_STATUS_CODE = re.compile(r"^[1-5]\d\d$")


@pytest.fixture(scope="module")
def doc_text():
    return DOC_PATH.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def openapi_schema():
    return full_app.openapi()


@pytest.fixture(scope="module")
def http_source_texts():
    return tuple(path.read_text(encoding="utf-8") for path in HTTP_SOURCES)


@pytest.fixture(scope="module")
def practice_py_text():
    return PRACTICE_PY.read_text(encoding="utf-8")


def _headings(text: str) -> list[tuple[int, int, str]]:
    return [(m.start(), len(m.group(1)), m.group(2)) for m in _HEADING.finditer(text)]


def _section(doc_text: str, heading_text: str) -> str:
    """The lines under the heading reading exactly `heading_text`, up to the
    next heading at the same level or shallower. Fails unless found exactly once."""
    headings = _headings(doc_text)
    matches = [i for i, (_, _, text) in enumerate(headings) if text == heading_text]
    assert len(matches) == 1, (
        f"docs/api.md: heading {heading_text!r} not found exactly once "
        f"({len(matches)} matches) - renamed, removed, or duplicated?"
    )
    idx = matches[0]
    start_pos, level, _ = headings[idx]
    start_pos = doc_text.index("\n", start_pos) + 1
    end_pos = len(doc_text)
    for pos, lvl, _ in headings[idx + 1 :]:
        if lvl <= level:
            end_pos = pos
            break
    return doc_text[start_pos:end_pos]


# Checked together so a renamed heading is reported once, not as a fixture error.
_ANCHORED_HEADINGS = [
    "Where the contract actually lives",
    "What to expect between releases",
    "The endpoints that write to your files",
    "What a deleted score may still be asked for",
    "Two people editing the same score",
    "Transcribing many scores at once",
    "Checking a transcription bar by bar",
    "Getting everything in and out",
    "The fretboard drills",
    "Logging a session once",
    "Setlists",
    "Who else reads this contract",
]


def test_every_anchored_heading_is_present(doc_text):
    missing = []
    for heading in _ANCHORED_HEADINGS:
        try:
            _section(doc_text, heading)
        except AssertionError as exc:
            missing.append(str(exc))
    assert not missing, "\n".join(missing)


def test_every_top_level_heading_is_anchored(doc_text):
    """A new `##` heading must join _ANCHORED_HEADINGS, so no section ships
    unchecked. `###` subsections aren't required."""
    top_level = {text for _, level, text in _headings(doc_text) if level == 2}
    unanchored = top_level - set(_ANCHORED_HEADINGS)
    assert not unanchored, (
        f"docs/api.md has `##` heading(s) {sorted(unanchored)} that "
        "_ANCHORED_HEADINGS does not cover - add each to that list (and, "
        "if it names checkable fields, params or codes, a test for it)"
    )


def _schema_ref_name(schema_obj: dict) -> str | None:
    if "$ref" in schema_obj:
        return schema_obj["$ref"].rsplit("/", 1)[-1]
    if "items" in schema_obj and isinstance(schema_obj["items"], dict):
        return _schema_ref_name(schema_obj["items"])
    return None


def _all_field_names(components: dict, model_name: str, seen: set | None = None) -> set:
    """Every property name reachable from `model_name`, through nested $refs,
    allOf/anyOf/oneOf and array items."""
    seen = seen if seen is not None else set()
    if model_name in seen:
        return set()
    seen.add(model_name)
    schema = components.get("schemas", {}).get(model_name)
    if schema is None:
        return set()

    names: set = set()

    def _walk(node):
        if not isinstance(node, dict):
            return
        ref = node.get("$ref")
        if ref:
            names.update(_all_field_names(components, ref.rsplit("/", 1)[-1], seen))
            return
        for combinator in ("allOf", "anyOf", "oneOf"):
            for sub in node.get(combinator, []):
                _walk(sub)
        for prop_name, prop_schema in node.get("properties", {}).items():
            names.add(prop_name)
            _walk(prop_schema)
        items = node.get("items")
        if items:
            _walk(items)

    _walk(schema)
    return names


def _path_matches(doc_path: str, real_path: str) -> bool:
    """Any two `{...}` segments match; every other segment must match exactly."""
    doc_parts = doc_path.strip("/").split("/")
    real_parts = real_path.strip("/").split("/")
    if len(doc_parts) != len(real_parts):
        return False
    for d, r in zip(doc_parts, real_parts, strict=True):
        d_is_param = d.startswith("{") and d.endswith("}")
        r_is_param = r.startswith("{") and r.endswith("}")
        if d_is_param != r_is_param:
            return False
        if not d_is_param and d != r:
            return False
    return True


def _op(schema: dict, method: str, path: str) -> dict:
    paths = schema["paths"]
    candidates = [p for p in paths if _path_matches(path, p)]
    assert candidates, f"docs/api.md names route {method} {path}, which is not in app.openapi()"
    assert len(candidates) == 1, (
        f"docs/api.md names route {method} {path}, which matches more than one real "
        f"route: {candidates}"
    )
    real_path = candidates[0]
    assert method.lower() in paths[real_path], (
        f"docs/api.md names route {method} {path}, which app.openapi() does not answer to that method"
    )
    return paths[real_path][method.lower()]


def _response_fields(schema: dict, method: str, path: str) -> set:
    op = _op(schema, method, path)
    fields: set = set()
    for status, resp in op.get("responses", {}).items():
        if not status.startswith("2"):
            continue
        media = resp.get("content", {}).get("application/json")
        if not media:
            continue
        ref_name = _schema_ref_name(media.get("schema", {}))
        if ref_name:
            fields |= _all_field_names(schema["components"], ref_name)
    return fields


def _request_fields(schema: dict, method: str, path: str) -> set:
    op = _op(schema, method, path)
    body = op.get("requestBody")
    if not body:
        return set()
    media = body.get("content", {}).get("application/json")
    if not media:
        return set()
    ref_name = _schema_ref_name(media.get("schema", {}))
    if not ref_name:
        return set()
    return _all_field_names(schema["components"], ref_name)


def _param_names(schema: dict, method: str, path: str) -> set:
    op = _op(schema, method, path)
    return {p["name"] for p in op.get("parameters", [])}


def _route_universe(schema: dict, routes: list[tuple[str, str]]) -> set:
    """Every field, request field and parameter name any of `routes` know about."""
    universe: set = set()
    for method, path in routes:
        universe |= _response_fields(schema, method, path)
        universe |= _request_fields(schema, method, path)
        universe |= _param_names(schema, method, path)
    return universe


def _backticked_tokens(section_text: str) -> list[str]:
    """Every backticked token in `section_text`, fenced code blocks stripped
    (single backticks don't pair up across a fence)."""
    return _BACKTICK.findall(_FENCE.sub("", section_text))


# Backticked words that are neither a field, a parameter nor a route.
_ALLOWLIST = {
    "If-Match",  # HTTP header convention name, not a field
    "COLLATE NOCASE",  # SQL clause
    "WHERE",  # SQL keyword, mentioned bare
    "GET",  # HTTP verb, mentioned bare ("the matching `GET`s")
    "null",  # JSON literal
    "detail",  # FastAPI's own HTTPException envelope key, not a model field
    "tables",  # the export manifest's own JSON key - checked directly below
    "from",  # keys of an ImportOut.trainer_scope_presets_renamed entry,
    "to",  # checked against _derive_preset_renames's source below
    "reason",
    "{from, to}",  # illustrative shape notation
    "(imported 2)",
    "(imported 3)",
    "<name> (imported)",
    "STRASSE",  # collation example - a proper noun, not an identifier
    "trainer_scope_presets row 3",  # illustrative row reference in an error message
    "POST",  # HTTP verb, mentioned bare
    "e2",  # illustrative pitch spelling
    "E2",
    "{}",  # illustrative empty `cleaned` map
    "the archive's practice_sessions row 3 is invalid: ...",  # illustrative message
    "fifths",  # MusicXML's own attribute name, not one of ours
    # ".." and ".fermata-trash" are left out: _is_code_or_file_ref covers them.
    "YYYY-MM-DD HH:MM:SS.mmm",  # has a space, so _is_code_or_file_ref won't
    "Straße",  # collation example (a proper noun), paired with STRASSE above
    "SCHEMA_VERSION",  # db.SCHEMA_VERSION, imported below so a rename fails loudly
    "TranscriptionOut",  # bare model name; its fields are checked below
    "'local'",  # illustrative value of the `owner` field
    "response_model",  # FastAPI's decorator kwarg
}

# Entries for tokens a not-yet-merged change adds, keyed by that change. Used
# like _ALLOWLIST but exempt from test_no_dead_allowlist_entries.
_PENDING_ALLOWLIST: dict[str, set[str]] = {
    # Empty: nothing is waiting to merge.
}


def _pending_allowlist_tokens() -> set:
    tokens: set = set()
    for issue_tokens in _PENDING_ALLOWLIST.values():
        tokens |= issue_tokens
    return tokens


def test_redundant_allowlist_entries_are_already_classified():
    """`..` and `.fermata-trash` stay out of _ALLOWLIST because
    _is_code_or_file_ref already covers them."""
    for token in ("..", ".fermata-trash"):
        assert token not in _ALLOWLIST, (
            f"{token!r} is back in _ALLOWLIST, but _is_code_or_file_ref "
            "already classifies it - remove the redundant entry"
        )
        assert _is_code_or_file_ref(token), (
            f"{token!r} is no longer classified as a code/file reference by "
            "_is_code_or_file_ref - it must go back into _ALLOWLIST"
        )


def test_no_dead_allowlist_entries(doc_text):
    """Every _ALLOWLIST entry matches a backticked token in docs/api.md.
    _PENDING_ALLOWLIST is exempt."""
    all_tokens = set(_backticked_tokens(doc_text))
    dead = sorted(token for token in _ALLOWLIST if token not in all_tokens)
    assert not dead, (
        f"_ALLOWLIST entries {dead} match no backticked token anywhere in "
        "docs/api.md - remove them, or, if they cover a not-yet-merged PR's "
        "prose, move them into _PENDING_ALLOWLIST instead"
    )


def _is_route_mention(token: str) -> bool:
    return bool(_ROUTE.match(token))


def _is_code_or_file_ref(token: str) -> bool:
    """A token with '.', '(' or '/' and no spaces reads as a code or file reference;
    a nested field like `score.deleted_at` passes here unverified."""
    if " " in token:
        return False
    if "(" in token or "." in token or "/" in token:
        return True
    # A leading underscore is a private name, never an API field.
    return token.startswith("_")


def _check_module_function(token: str) -> bool:
    """`instruments.normalise` is real when `fermata.<module>` defines it. Runs before
    _check_table_column (`instruments` is also a table); False when not handled."""
    if "." not in token or " " in token:
        return False
    module_name, _, attr = token.partition(".")
    if "." in attr:
        return False  # e.g. fastapi.routing.run_endpoint_function
    try:
        module = importlib.import_module(f"fermata.{module_name}")
    except ImportError:
        return False
    return hasattr(module, attr)


def _strip_suffix(token: str) -> str:
    """`score_deleted: true` -> `score_deleted`; `transcribed=yes` -> `transcribed`."""
    for sep in (":", "="):
        if sep in token:
            return token.split(sep, 1)[0].strip()
    return token


def _check_table_column(token: str, export_tables: tuple, app_env) -> bool:
    """`trainer_scope_presets.name` is real when `name` is a column of that
    export table (PRAGMA table_info on a fresh database). False when not handled."""
    if "." not in token or " " in token:
        return False
    table, _, column = token.partition(".")
    if table not in export_tables:
        return False
    from fermata import db

    # Not closed: db.connect() caches one connection per thread and this may
    # run several times in one test. app_env's teardown resets it.
    conn = db.connect()
    columns = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
    assert columns, f"{table}: PRAGMA table_info returned no columns - table missing?"
    assert column in columns, (
        f"docs/api.md names `{token}`, but {table} has no column {column!r} "
        f"(columns: {sorted(columns)})"
    )
    return True


def _check_quoted_message(token: str, *sources: str) -> bool:
    """A fragment with a space found verbatim as a string literal in `sources` quotes
    a real server message. False when not handled."""
    if " " not in token:
        return False
    return any(token in _message_literals(src) for src in sources)


_MESSAGE_LITERALS_CACHE: dict = {}


def _message_literals(src: str) -> frozenset:
    """Every string literal a module carries as code, from the parsed tree, so
    a comment or docstring quoting a message can't vouch for it."""
    cached = _MESSAGE_LITERALS_CACHE.get(src)
    if cached is not None:
        return cached
    tree = ast.parse(src)
    docstring_nodes: set = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)
            ):
                docstring_nodes.add(id(body[0].value))
    literals = frozenset(
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in docstring_nodes
    )
    _MESSAGE_LITERALS_CACHE[src] = literals
    return literals


def _real_route_paths() -> set:
    """Every (method, path) the app serves, from `full_app.routes`: app.openapi()
    leaves out FastAPI's built-in `GET /docs` and `GET /openapi.json`."""
    paths: set = set()
    for route in full_app.routes:
        path = getattr(route, "path", None)
        methods = getattr(route, "methods", None)
        if not path or not methods:
            continue
        for method in methods:
            paths.add((method, path))
    return paths


def _route_mention_is_real(token: str, schema: dict) -> bool:
    """A `GET /some/path` token is real when it matches a path served for that method,
    described or built-in. A boolean, so the caller can name the section."""
    m = _ROUTE.match(token)
    if not m:
        return False
    method, path = m.group(1), m.group(2)
    for real_path, ops in schema.get("paths", {}).items():
        if method.lower() in ops and _path_matches(path, real_path):
            return True
    for real_method, real_path in _real_route_paths():
        if real_method == method and _path_matches(path, real_path):
            return True
    return False


def _check_model_dot_field(token: str, components: dict) -> bool:
    """`ImportOut.trainer_scope_presets_renamed` is real when `field` is a
    property of that OpenAPI component. False when not handled."""
    if "." not in token or " " in token:
        return False
    model, _, field = token.partition(".")
    if model not in components.get("schemas", {}):
        return False
    props = components["schemas"][model].get("properties", {})
    assert field in props, (
        f"docs/api.md names `{token}`, but {model} has no field {field!r} "
        f"(fields: {sorted(props)})"
    )
    return True


def _assert_tokens_known(
    section_name: str,
    tokens: list[str],
    universe: set,
    schema: dict,
    export_tables: tuple,
    app_env,
    message_sources: tuple = (),
):
    unknown = []
    pending = _pending_allowlist_tokens()
    for raw in tokens:
        if raw in _ALLOWLIST or raw in pending:
            continue
        if _is_route_mention(raw):
            assert _route_mention_is_real(raw, schema), (
                f"docs/api.md, section {section_name!r}: route {raw!r} does not "
                "match any real route in app.openapi() or on the running app "
                "(full_app.routes) - misspelled, or removed?"
            )
            continue
        # Before table.column: `instruments` is both a module and an export table.
        if _check_module_function(raw):
            continue
        if _check_table_column(raw, export_tables, app_env):
            continue
        if _check_model_dot_field(raw, schema["components"]):
            continue
        if _check_quoted_message(raw, *message_sources):
            continue
        if _is_code_or_file_ref(raw):
            continue
        if _STATUS_CODE.match(raw):
            continue  # checked separately, by name, below
        identifier = _strip_suffix(raw)
        if identifier in universe or identifier in _ALLOWLIST or identifier in pending:
            continue
        unknown.append(raw)
    assert not unknown, (
        f"docs/api.md, section {section_name!r}: backticked identifier(s) "
        f"{unknown} match none of this section's routes' response fields, "
        "request fields or query parameters - misspelled, renamed in code, "
        "or missing from this test's allow-list?"
    )


def test_module_function_reference_beats_table_column_check(openapi_schema, app_env):
    """`instruments.normalise` passes though `instruments` is also an export
    table; `instruments.nonexistent` still fails."""
    from fermata.portability import EXPORT_TABLE_NAMES

    assert "instruments" in EXPORT_TABLE_NAMES
    _assert_tokens_known(
        "synthetic: module-function beats table-column",
        ["instruments.normalise"],
        set(),
        openapi_schema,
        EXPORT_TABLE_NAMES,
        app_env,
    )
    with pytest.raises(AssertionError):
        _assert_tokens_known(
            "synthetic: module-function beats table-column",
            ["instruments.nonexistent"],
            set(),
            openapi_schema,
            EXPORT_TABLE_NAMES,
            app_env,
        )


# Shorthand route mentions docs/api.md uses for a GET spelled out nearby.
_BARE_PATH_ROUTE_HINTS: dict[str, tuple[str, str]] = {
    "practice/summary": ("GET", "/api/practice/summary"),
    "practice/history": ("GET", "/api/practice/history"),
    "practice/sessions": ("GET", "/api/practice/sessions"),
}


def _routes_named_in(section_text: str) -> list[tuple[str, str]]:
    routes = []
    for token in _backticked_tokens(section_text):
        m = _ROUTE.match(token)
        if m:
            routes.append((m.group(1), m.group(2)))
        elif token in _BARE_PATH_ROUTE_HINTS:
            routes.append(_BARE_PATH_ROUTE_HINTS[token])
    return routes


def test_contract_overview_prose_routes_and_terms_resolve_against_the_real_app(
    doc_text, openapi_schema
):
    """`GET /docs` and `GET /openapi.json` aren't in app.openapi(), so they're
    resolved against full_app.routes; a misspelled one still fails."""
    section_name = "Where the contract actually lives"
    section = _section(doc_text, section_name)
    _assert_tokens_known(section_name, _backticked_tokens(section), set(), openapi_schema, (), None)


def test_release_expectations_prose_matches_the_response_model(doc_text, openapi_schema):
    section_name = "What to expect between releases"
    section = _section(doc_text, section_name)
    routes = _routes_named_in(section)
    universe = _route_universe(openapi_schema, routes)
    # Prose names these as TranscriptionOut fields, not through a route.
    universe = universe | _all_field_names(openapi_schema["components"], "TranscriptionOut")
    # `owner` and `sessions_inferred` (nested under GoalOut.progress).
    universe = universe | _all_field_names(openapi_schema["components"], "GoalOut")
    _assert_tokens_known(section_name, _backticked_tokens(section), universe, openapi_schema, (), None)


def test_write_endpoints_prose_matches_the_response_models(doc_text, openapi_schema):
    section_name = "The endpoints that write to your files"
    section = _section(doc_text, section_name)
    routes = _routes_named_in(section)
    universe = _route_universe(openapi_schema, routes)
    # `key_fifths` refers to a transcription's own field.
    universe = universe | _all_field_names(openapi_schema["components"], "TranscriptionOut")
    _assert_tokens_known(
        section_name,
        _backticked_tokens(section),
        universe,
        openapi_schema,
        (),
        None,
    )


def test_deleted_score_prose_matches_the_response_models(doc_text, openapi_schema):
    section_name = "What a deleted score may still be asked for"
    section = _section(doc_text, section_name)
    routes = _routes_named_in(section)
    # ScoreDeleteOut/ScoreRestoreOut fields; their routes are named in the parent section.
    routes = routes + [("DELETE", "/api/scores/{score_id}"), ("POST", "/api/trash/{score_id}/restore")]
    universe = _route_universe(openapi_schema, routes)
    _assert_tokens_known(section_name, _backticked_tokens(section), universe, openapi_schema, (), None)


def test_transcription_precondition_prose_matches_the_response_model(doc_text, openapi_schema):
    section_name = "Two people editing the same score"
    section = _section(doc_text, section_name)
    routes = _routes_named_in(section)
    universe = _route_universe(openapi_schema, routes)
    _assert_tokens_known(section_name, _backticked_tokens(section), universe, openapi_schema, (), None)


def test_batch_transcription_prose_matches_the_response_model(doc_text, openapi_schema):
    section_name = "Transcribing many scores at once"
    section = _section(doc_text, section_name)
    routes = _routes_named_in(section)
    universe = _route_universe(openapi_schema, routes)
    # `transcriptions` names the table this writes to.
    from fermata.portability import EXPORT_TABLE_NAMES

    assert "transcriptions" in EXPORT_TABLE_NAMES
    universe = universe | {"transcriptions"}
    _assert_tokens_known(section_name, _backticked_tokens(section), universe, openapi_schema, (), None)


def test_proof_queue_prose_matches_the_response_model(doc_text, openapi_schema):
    """Issue kinds, statuses and origins named as values, and the library list's
    two counts as fields, each checked against the code that defines them."""
    from fermata import proof
    from fermata.tabextract.issues import IssueKind

    section_name = "Checking a transcription bar by bar"
    section = _section(doc_text, section_name)
    routes = _routes_named_in(section)
    universe = _route_universe(openapi_schema, routes)
    values = ({str(k) for k in IssueKind} | set(proof.STATUSES)
              | {str(o) for o in proof.ReviewOrigin})
    # Every kind is named, so the list cannot fall behind the enum.
    for kind in IssueKind:
        assert f"`{kind}`" in section, f"docs/api.md does not name the issue kind {kind}"
    _assert_tokens_known(section_name, _backticked_tokens(section), universe | values,
                         openapi_schema, (), None)


def test_import_export_prose_matches_the_response_model(
    doc_text, openapi_schema, app_env, http_source_texts, practice_py_text
):
    section_name = "Getting everything in and out"
    section = _section(doc_text, section_name)
    # The prose says the schema version is distinct from the release string.
    assert isinstance(SCHEMA_VERSION, int)
    routes = _routes_named_in(section)
    universe = _route_universe(openapi_schema, routes)
    from fermata.portability import EXPORT_TABLE_NAMES

    universe = universe | set(EXPORT_TABLE_NAMES)
    # `preset_id` refers to PracticeSessionOut's field.
    universe = universe | _all_field_names(openapi_schema["components"], "PracticeSessionOut")
    # `target_fret` and `correct` are trainer attempt fields.
    universe = universe | _all_field_names(openapi_schema["components"], "TrainerAttemptOut")
    universe = universe | _all_field_names(openapi_schema["components"], "TrainerChordAttemptOut")
    # `local_date is in the future` is matched by _check_quoted_message.
    _assert_tokens_known(
        section_name,
        _backticked_tokens(section),
        universe,
        openapi_schema,
        EXPORT_TABLE_NAMES,
        app_env,
        message_sources=(*http_source_texts, practice_py_text),
    )


def test_fretboard_drills_prose_matches_the_response_model(doc_text, openapi_schema):
    section_name = "The fretboard drills"
    section = _section(doc_text, section_name)
    routes = _routes_named_in(section)
    universe = _route_universe(openapi_schema, routes)
    # `fretboard` and `chords` are `activity` values, not fields.
    assert "fretboard" in practice.ACTIVITIES
    assert "chords" in practice.ACTIVITIES
    universe = universe | {"fretboard", "chords"}
    _assert_tokens_known(section_name, _backticked_tokens(section), universe, openapi_schema, (), None)


def test_logging_once_prose_matches_the_response_model(doc_text, openapi_schema):
    section_name = "Logging a session once"
    section = _section(doc_text, section_name)
    routes = _routes_named_in(section)
    universe = _route_universe(openapi_schema, routes)
    # The replay header is pinned to the constant the routes set.
    from fermata.routes import practice as practice_routes

    universe = universe | {practice_routes.REPLAYED_HEADER}
    assert "client_key" in universe
    _assert_tokens_known(section_name, _backticked_tokens(section), universe, openapi_schema, (), None)


def test_setlists_prose_matches_the_response_model(doc_text, openapi_schema):
    section_name = "Setlists"
    section = _section(doc_text, section_name)
    routes = _routes_named_in(section)
    universe = _route_universe(openapi_schema, routes)
    # `include_trash=false` is GET /api/export's parameter.
    universe = universe | _param_names(openapi_schema, "GET", "/api/export")
    _assert_tokens_known(section_name, _backticked_tokens(section), universe, openapi_schema, (), None)


# Status codes named next to a route. Most 409s aren't in `responses=`, so only the
# transcription save's is checked against app.openapi(); for 422, only the route.


def test_transcription_put_documents_its_409(doc_text, openapi_schema):
    section = _section(doc_text, "Two people editing the same score")
    assert "`409`" in section, (
        "docs/api.md's concurrent-edit section no longer names `409` - the precondition's "
        "refusal is undocumented in prose"
    )
    op = _op(openapi_schema, "PUT", "/api/scores/{score_id}/transcription")
    assert "409" in op.get("responses", {}), (
        "PUT /api/scores/{score_id}/transcription no longer declares a 409 "
        "response in its OpenAPI responses, but docs/api.md still describes one"
    )


def test_batch_selection_422_route_still_exists(doc_text, openapi_schema):
    section = _section(doc_text, "Transcribing many scores at once")
    assert "`422`" in section
    op = _op(openapi_schema, "POST", "/api/transcribe/batch")
    assert "422" in op.get("responses", {})


def test_single_transcription_documents_its_500(doc_text, openapi_schema):
    """The single-transcription 500 is raised in the handler, not declared in
    `responses=`, so the handler's source is read."""
    import inspect

    from fermata.routes import transcription

    section = _section(doc_text, "Transcribing many scores at once")
    assert "`POST /api/scores/{score_id}/transcribe`" in section
    assert "`500`" in section, (
        "docs/api.md's batch section no longer names the `500` a single "
        "transcription answers when the extractor fails"
    )
    _op(openapi_schema, "POST", "/api/scores/{score_id}/transcribe")
    source = inspect.getsource(transcription.transcribe)
    assert "result.crashed" in source and "HTTPException(500" in source, (
        "transcribe() no longer answers an extractor crash with a 500, but "
        "docs/api.md still says it does"
    )


_NUMBER_WORDS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20,
}


def test_mcp_tool_count_matches_read_tools(doc_text):
    section = _section(doc_text, "Who else reads this contract")
    match = re.search(r"each of its (\w+) read-only tools", section)
    assert match, (
        "docs/api.md's MCP section no longer has a sentence shaped "
        "\"each of its <count> read-only tools\" - the tool-count claim this "
        "test pins has moved or been reworded"
    )
    word = match.group(1)
    if word.isdigit():
        documented_count = int(word)
    else:
        assert word in _NUMBER_WORDS, (
            f"docs/api.md names the tool count as {word!r}, which this test's "
            "number-word table does not know - spell it as a digit, or add the "
            "word to _NUMBER_WORDS"
        )
        documented_count = _NUMBER_WORDS[word]
    assert documented_count == len(mcp_tools.READ_TOOLS), (
        f"docs/api.md says {word!r} read-only tools; mcp_tools.READ_TOOLS has "
        f"{len(mcp_tools.READ_TOOLS)}"
    )


# Each export table and the phrase, or documented group, that names it in the
# `GET /api/export` row. Hand-kept because the doc groups some tables.
_TABLE_DOC_PHRASES = {
    "scores": "score row",
    "transcriptions": "transcription",
    "bar_reviews": "the status of each of its bars",
    "practice_sessions": "practice session",
    "practice_goals": "goal",
    "tags": "tag",
    "score_tags": "which tags are on which score",
    "instruments": "instrument",
    "settings": "setting",
    "setlists": "setlist (with its ordered membership)",
    "setlist_scores": "setlist (with its ordered membership)",
    "trainer_attempts": "both fretboard-drill attempt tables (fret positions and chords)",
    "trainer_chord_attempts": "both fretboard-drill attempt tables (fret positions and chords)",
    "trainer_scope_presets": "named drill scope",
    "trainer_scope_preset_strings": "named drill scope",
    "practice_session_tombstones": "keys of sessions deleted by hand",
}


def test_archive_contents_names_every_export_table(doc_text):
    from fermata.portability import EXPORT_TABLE_NAMES

    missing_from_map = set(EXPORT_TABLE_NAMES) - set(_TABLE_DOC_PHRASES)
    assert not missing_from_map, (
        f"EXPORT_TABLE_NAMES grew {sorted(missing_from_map)} since this test's "
        "_TABLE_DOC_PHRASES was last updated - name it, or the group it "
        "belongs to, in docs/api.md's `GET /api/export` row, then add it here"
    )
    extra_in_map = set(_TABLE_DOC_PHRASES) - set(EXPORT_TABLE_NAMES)
    assert not extra_in_map, (
        f"_TABLE_DOC_PHRASES names table(s) {sorted(extra_in_map)} that "
        "EXPORT_TABLE_NAMES no longer has"
    )

    section = _section(doc_text, "Getting everything in and out")
    row_match = re.search(r"\| `GET /api/export` \| (.+) \|", section)
    assert row_match, (
        "docs/api.md's `GET /api/export` table row is missing or reshaped - "
        "this test reads the archive's contents from it"
    )
    row_text = row_match.group(1)
    missing_phrases = [
        f"{table!r} (phrase {phrase!r})"
        for table, phrase in _TABLE_DOC_PHRASES.items()
        if phrase not in row_text
    ]
    assert not missing_phrases, (
        "docs/api.md's `GET /api/export` row no longer names every "
        f"EXPORT_TABLE_NAMES entry: {missing_phrases}"
    )


# The renames vocabulary is a free-form dict on the wire, so it's pinned against the
# literals _derive_preset_renames writes, from the AST without the docstring.


def _function_node(module_texts, func_name: str):
    """The FunctionDef named `func_name` in any of `module_texts`, or None."""
    for module_text in module_texts:
        for node in ast.walk(ast.parse(module_text)):
            if isinstance(node, ast.FunctionDef) and node.name == func_name:
                return node
    return None


def _string_constants_excluding_docstring(func_node) -> set:
    """Every string constant inside `func_node`, excluding its own docstring."""
    docstring_node = None
    if (
        func_node.body
        and isinstance(func_node.body[0], ast.Expr)
        and isinstance(func_node.body[0].value, ast.Constant)
        and isinstance(func_node.body[0].value.value, str)
    ):
        docstring_node = func_node.body[0].value
    literals: set = set()
    for node in ast.walk(func_node):
        if node is docstring_node:
            continue
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            literals.add(node.value)
    return literals


def test_import_renames_reason_vocabulary_matches_the_source(doc_text, http_source_texts):
    section = _section(doc_text, "Getting everything in and out")
    for word in ("cleaned", "collision"):
        # The backticked pair wraps across lines, hence \s*.
        assert re.search(rf'`reason:\s*"{word}"`', section), (
            f"docs/api.md's import section no longer documents reason: {word!r}"
        )
    func_node = _function_node(http_source_texts, "_derive_preset_renames")
    assert func_node, "_derive_preset_renames not found - renamed or moved?"
    literals = _string_constants_excluding_docstring(func_node)
    for literal in ("reason", "cleaned", "collision", "from", "to"):
        assert literal in literals, (
            f"docs/api.md documents the import-rename key/value {literal!r}, but "
            "_derive_preset_renames's own CODE (its docstring does not "
            "count) no longer contains it"
        )


def test_stale_transcription_example_matches_the_source(doc_text, http_source_texts):
    """The fenced JSON example in "Two people editing the same score" matches
    `_refuse_stale_edit`'s literal dict: the exact keys and error string."""
    section = _section(doc_text, "Two people editing the same score")
    fence_match = re.search(r"```json\n(.*?)\n\s*```", section, re.S)
    assert fence_match, "docs/api.md's concurrent-edit section no longer has its fenced JSON example"
    example = fence_match.group(1)
    for key in ('"error"', '"message"', '"updated_at"', '"source"', '"stale_transcription"'):
        assert key in example, f"docs/api.md's concurrent-edit JSON example no longer has {key}"

    func_node = _function_node(http_source_texts, "_refuse_stale_edit")
    assert func_node, "_refuse_stale_edit not found - renamed or moved?"
    literals = _string_constants_excluding_docstring(func_node)
    for key in ("error", "message", "updated_at", "source", "stale_transcription"):
        assert key in literals, (
            f"docs/api.md's concurrent-edit JSON example names {key!r}, but "
            "_refuse_stale_edit's own CODE (its docstring does not count) "
            "no longer contains it"
        )
