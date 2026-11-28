"""The Model Context Protocol server: its gating flag, the tool list generated from the
OpenAPI document, and a real client (skips without the optional [mcp] extra)."""

import asyncio
import copy
import dataclasses
import http.client
import json
import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path
import time

import pytest

from fermata import mcp_tools
from fermata.main import app as full_app


SERVER_ROOT = Path(__file__).resolve().parent.parent
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "engraved"
STARTUP_TIMEOUT = 40.0

FLAG = "FERMATA_MCP"


def _needs_the_mcp_extra():
    """Skip a flag-on test without the optional extra, since that server
    refuses to start."""
    pytest.importorskip(
        "mcp",
        reason="the optional [mcp] extra is not installed (pip install -e '.[dev,mcp]')",
    )

# Cleared from a spawned server's environment so an exported value in the
# developer's shell can't sway a test.
FEATURE_ENV = (
    FLAG,
    "FERMATA_MCP_HOST",
    "FERMATA_MCP_PORT",
    "FERMATA_MCP_API_URL",
    # With reverse-proxy auth on, startup refuses the flag, so an ambient
    # value would turn every spawn into a test of that refusal.
    "FERMATA_AUTH_HEADER",
    "FERMATA_TRUSTED_PROXIES",
)


def _free_port() -> int:
    """A free port from binding zero. A small race before the server binds it,
    accepted as in test_live_server_proxy_headers.py."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _get(port: int, path: str):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request("GET", path)
        resp = conn.getresponse()
        return resp.status, resp.read()
    finally:
        conn.close()


def _wait_until_serving(port: int, timeout: float = STARTUP_TIMEOUT) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            status, _ = _get(port, "/api/health")
            if status == 200:
                return True
        except (ConnectionRefusedError, OSError, TimeoutError):
            pass
        time.sleep(0.2)
    return False


def _accepts_a_connection(port: int, timeout: float = 1.0) -> bool:
    """Whether anything listens: a TCP connect, not an HTTP request."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout):
            return True
    except OSError:
        return False


def _spawn(tmp_path: Path, port: int, env_overrides: dict, seed_score: bool = False):
    library = tmp_path / "library"
    library.mkdir(parents=True, exist_ok=True)
    if seed_score:
        # Not empty, so the equality assertions can see a difference.
        shutil.copy(FIXTURES / "dadgad.pdf", library / "mcp_fixture_score.pdf")
    env = dict(os.environ)
    for name in FEATURE_ENV:
        env.pop(name, None)
    env.pop("FORWARDED_ALLOW_IPS", None)
    env.update({
        "FERMATA_LIBRARY": str(library),
        "FERMATA_CONFIG": str(tmp_path / "config"),
        "PYTHONPATH": str(SERVER_ROOT),
    })
    env.update(env_overrides)
    return subprocess.Popen(
        [
            sys.executable, "-m", "uvicorn", "fermata.main:app",
            "--host", "127.0.0.1", "--port", str(port), "--no-proxy-headers",
        ],
        cwd=str(SERVER_ROOT), env=env,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )


def _terminate(proc: subprocess.Popen) -> str:
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
    try:
        return proc.stdout.read() or ""
    except Exception:
        return ""


def _python(snippet: str, env_overrides: dict | None = None) -> subprocess.CompletedProcess:
    """Run a snippet in a fresh interpreter: this process has already imported
    fermata and the protocol library."""
    env = dict(os.environ)
    for name in FEATURE_ENV:
        env.pop(name, None)
    env["PYTHONPATH"] = str(SERVER_ROOT)
    env.update(env_overrides or {})
    return subprocess.run(
        [sys.executable, "-c", snippet],
        cwd=str(SERVER_ROOT), env=env, capture_output=True, text=True, timeout=180,
    )


@pytest.fixture(scope="module")
def openapi_document():
    return full_app.openapi()


def test_the_feature_is_off_unless_the_flag_says_otherwise():
    """Off in a fresh interpreter with the variable absent."""
    off = _python("from fermata import config; print(config.MCP_ENABLED)")
    assert off.returncode == 0, off.stderr
    assert off.stdout.strip() == "False", off.stdout

    on = _python("from fermata import config; print(config.MCP_ENABLED)", {FLAG: "1"})
    assert on.returncode == 0, on.stderr
    assert on.stdout.strip() == "True", (
        f"{FLAG}=1 did not turn the feature on - the flag is the only switch this feature "
        "has, so this failing means it has no switch at all"
    )


def test_importing_the_application_does_not_import_the_protocol_library():
    """Otherwise the optional dependency would be a required one."""
    result = _python(
        "import sys; import fermata.main; "
        "print('LOADED' if any(m == 'mcp' or m.startswith('mcp.') for m in sys.modules) else 'ABSENT')"
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip().splitlines()[-1] == "ABSENT", (
        "importing fermata.main imported the protocol library - the import in "
        "main._start_mcp_server has escaped the `if config.MCP_ENABLED` it belongs inside:\n"
        + result.stdout
    )


def test_the_application_imports_with_the_protocol_library_absent():
    """Simulated by making the import fail; the blocker is shown to work first."""
    snippet = (
        "import sys\n"
        "class Absent:\n"
        "    def find_spec(self, name, path=None, target=None):\n"
        "        if name == 'mcp' or name.startswith('mcp.'):\n"
        "            raise ModuleNotFoundError(f'No module named {name!r}', name=name)\n"
        "        return None\n"
        "sys.meta_path.insert(0, Absent())\n"
        "try:\n"
        "    import mcp\n"
        "except ImportError:\n"
        "    pass\n"
        "else:\n"
        "    print('BLOCKER-INERT'); raise SystemExit(2)\n"
        "import fermata.main\n"
        "from fermata import mcp_tools\n"
        "print(len(mcp_tools.build_tools(fermata.main.app.openapi())))\n"
        "print('IMPORTED')\n"
    )
    result = _python(snippet)
    assert result.returncode == 0, result.stdout + result.stderr
    lines = result.stdout.strip().splitlines()
    assert lines[-1] == "IMPORTED", result.stdout
    # The tool table builds without the protocol library, so group 2 runs anyway.
    assert lines[-2] == str(len(mcp_tools.READ_TOOLS)), result.stdout


def test_the_flag_on_without_the_extra_says_so_instead_of_a_traceback():
    """The flag on without the extra fails with a sentence through the lifespan, not a
    bare traceback."""
    snippet = (
        "import sys\n"
        "class Absent:\n"
        "    def find_spec(self, name, path=None, target=None):\n"
        "        if name == 'mcp' or name.startswith('mcp.'):\n"
        "            raise ModuleNotFoundError(f'No module named {name!r}', name=name)\n"
        "        return None\n"
        "sys.meta_path.insert(0, Absent())\n"
        "from fermata import config, main\n"
        "config.MCP_ENABLED = True\n"
        "config.MCP_PORT = 1\n"
        "try:\n"
        "    main._start_mcp_server(main.app)\n"
        "except RuntimeError as exc:\n"
        "    print('RUNTIMEERROR')\n"
        "    print(exc)\n"
        "except ModuleNotFoundError:\n"
        "    print('RAW-TRACEBACK-ESCAPED')\n"
        "    raise SystemExit(3)\n"
        "else:\n"
        "    print('NOTHING-RAISED')\n"
        "    raise SystemExit(4)\n"
    )
    result = _python(snippet)
    assert result.returncode == 0, result.stdout + result.stderr
    # `in`, not startswith: importing fermata prints a deprecation warning first.
    assert "RUNTIMEERROR" in result.stdout, result.stdout
    assert "'mcp' is not installed" in result.stdout, result.stdout
    assert 'server[mcp]' in result.stdout, result.stdout


def test_the_feature_and_reverse_proxy_auth_are_refused_together(tmp_path):
    """The tools read the API as an anonymous loopback client, so proxy auth would 401
    every one; startup refuses."""
    api_port = _free_port()
    mcp_port = _free_port()
    proc = _spawn(
        tmp_path, api_port,
        {
            FLAG: "1",
            "FERMATA_MCP_PORT": str(mcp_port),
            "FERMATA_MCP_API_URL": f"http://127.0.0.1:{api_port}",
            "FERMATA_AUTH_HEADER": "X-Remote-User",
            "FERMATA_TRUSTED_PROXIES": "203.0.113.9/32",
        },
    )
    try:
        proc.wait(timeout=30)
    except subprocess.TimeoutExpired:
        pytest.fail(
            "the server started with both the protocol server and reverse-proxy auth on - "
            "every tool would answer 401 while advertising itself as working:\n"
            + _terminate(proc)
        )
    finally:
        output = _terminate(proc)
    # Both named, so the log says which two settings to choose between.
    assert FLAG in output, output
    assert "FERMATA_AUTH_HEADER" in output, output
    assert not _accepts_a_connection(mcp_port), "a listener was opened before the refusal"
    assert not _accepts_a_connection(api_port), "the API is still serving after that refusal"


def test_reverse_proxy_auth_alone_still_starts(tmp_path):
    api_port = _free_port()
    proc = _spawn(
        tmp_path, api_port,
        {"FERMATA_AUTH_HEADER": "X-Remote-User", "FERMATA_TRUSTED_PROXIES": "203.0.113.9/32"},
    )
    try:
        assert _wait_until_serving(api_port), (
            "reverse-proxy auth alone stopped the server:\n" + _terminate(proc)
        )
    finally:
        _terminate(proc)


def test_nothing_listens_with_the_flag_off(tmp_path):
    """With the flag unset, the API answers and the port a flag-on run would
    bind is refused."""
    api_port = _free_port()
    mcp_port = _free_port()
    proc = _spawn(tmp_path, api_port, {"FERMATA_MCP_PORT": str(mcp_port)})
    try:
        assert _wait_until_serving(api_port), "server never became healthy:\n" + _terminate(proc)
        assert not _accepts_a_connection(mcp_port), (
            f"something is listening on {mcp_port} with {FLAG} unset - the feature is not "
            "off by default"
        )
    finally:
        _terminate(proc)


def test_the_listener_is_there_with_the_flag_on(tmp_path):
    """The counterpart: with the flag set, that port is bound."""
    _needs_the_mcp_extra()
    api_port = _free_port()
    mcp_port = _free_port()
    proc = _spawn(
        tmp_path, api_port,
        {
            FLAG: "1",
            "FERMATA_MCP_PORT": str(mcp_port),
            "FERMATA_MCP_API_URL": f"http://127.0.0.1:{api_port}",
        },
    )
    try:
        assert _wait_until_serving(api_port), "server never became healthy:\n" + _terminate(proc)
        assert _accepts_a_connection(mcp_port), (
            f"{FLAG}=1 but nothing is listening on {mcp_port}:\n" + _terminate(proc)
        )
    finally:
        _terminate(proc)


def test_a_port_already_taken_stops_the_server_loudly(tmp_path):
    """A port held by this test makes the server exit, not run without it."""
    _needs_the_mcp_extra()
    api_port = _free_port()
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as squatter:
        squatter.bind(("127.0.0.1", 0))
        squatter.listen(1)
        taken = squatter.getsockname()[1]
        proc = _spawn(
            tmp_path, api_port,
            {
                FLAG: "1",
                "FERMATA_MCP_PORT": str(taken),
                "FERMATA_MCP_API_URL": f"http://127.0.0.1:{api_port}",
            },
        )
        try:
            # It must exit: API up with the protocol port dead is what this prevents.
            proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            pytest.fail(
                "the server kept running even though the protocol server could not bind:\n"
                + _terminate(proc)
            )
        finally:
            output = _terminate(proc)
    assert not _accepts_a_connection(api_port), "the API is still serving after that failure"
    assert str(taken) in output, output
    assert "Model Context Protocol server" in output, output


def test_an_unusable_port_setting_is_harmless_while_the_flag_is_off(tmp_path):
    """A nonsense FERMATA_MCP_PORT doesn't stop a flag-off server starting."""
    api_port = _free_port()
    proc = _spawn(tmp_path, api_port, {"FERMATA_MCP_PORT": "not-a-port"})
    try:
        assert _wait_until_serving(api_port), (
            "a bad FERMATA_MCP_PORT stopped a server that never turned the feature on:\n"
            + _terminate(proc)
        )
    finally:
        _terminate(proc)


def test_the_documented_defaults_are_the_real_ones():
    """The defaults in docs/deployment.md's settings table."""
    result = _python(
        "from fermata import config; "
        "print(config.MCP_HOST, config.MCP_PORT_RAW, config.MCP_API_URL)"
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "127.0.0.1 8765 http://127.0.0.1:8080"


def test_turning_the_flag_on_changes_the_rest_contract_not_at_all(tmp_path):
    """Flag off and flag on serve byte-identical OpenAPI documents."""
    _needs_the_mcp_extra()
    off_port, on_port, mcp_port = _free_port(), _free_port(), _free_port()
    off = _spawn(tmp_path / "off", off_port, {})
    on = _spawn(
        tmp_path / "on", on_port,
        {
            FLAG: "1",
            "FERMATA_MCP_PORT": str(mcp_port),
            "FERMATA_MCP_API_URL": f"http://127.0.0.1:{on_port}",
        },
    )
    try:
        assert _wait_until_serving(off_port), _terminate(off)
        assert _wait_until_serving(on_port), _terminate(on)
        _, off_doc = _get(off_port, "/openapi.json")
        _, on_doc = _get(on_port, "/openapi.json")
        assert off_doc == on_doc, (
            "the served OpenAPI document differs with the feature on - this feature is "
            "supposed to read the contract, not add to it"
        )
        # As a count too, so a failure reports what moved.
        operations = [
            (method, path)
            for path, item in json.loads(off_doc)["paths"].items()
            for method in item
        ]
        assert len(operations) == len(
            [
                (method, path)
                for path, item in json.loads(on_doc)["paths"].items()
                for method in item
            ]
        )
    finally:
        _terminate(off)
        _terminate(on)


def test_every_tool_maps_to_a_read_operation_in_the_document(openapi_document):
    mcp_tools.check_tool_mapping(openapi_document)
    tools = mcp_tools.build_tools(openapi_document)
    assert len(tools) == len(mcp_tools.READ_TOOLS)
    assert all(tool.method == "get" for tool in tools)


def test_every_readable_route_is_either_a_tool_or_recorded_as_not_exposed(openapi_document):
    """A GET added under routes/ and left unclassified fails, naming it."""
    stray = mcp_tools.unclassified_read_operations(openapi_document)
    assert stray == [], (
        "these readable routes are neither exposed as tools nor recorded in NOT_EXPOSED "
        "with a reason - add each to READ_TOOLS or to NOT_EXPOSED in "
        "fermata/mcp_tools.py:\n  " + "\n  ".join(stray)
    )


def test_renaming_a_route_fails_the_tool_check_naming_it(openapi_document):
    """An operation id changed in a copy of the document fails, naming the tool."""
    document = copy.deepcopy(openapi_document)
    scores = document["paths"]["/api/scores"]["get"]
    assert scores["operationId"] == mcp_tools.READ_TOOLS["list_scores"]
    scores["operationId"] = "list_scores_api_library_get"

    with pytest.raises(mcp_tools.ToolMappingError) as raised:
        mcp_tools.check_tool_mapping(document)
    message = str(raised.value)
    assert "list_scores" in message and mcp_tools.READ_TOOLS["list_scores"] in message, message


def test_adding_a_route_fails_the_census_naming_it(openapi_document):
    document = copy.deepcopy(openapi_document)
    document["paths"]["/api/practice/streaks"] = {
        "get": {"operationId": "list_streaks_api_practice_streaks_get", "responses": {}}
    }
    stray = mcp_tools.unclassified_read_operations(document)
    assert stray == ["GET /api/practice/streaks (list_streaks_api_practice_streaks_get)"], stray


def test_dropping_a_tools_mapping_fails_the_census_naming_it(openapi_document, monkeypatch):
    """A tool removed from READ_TOOLS leaves its route unclassified, and the
    census names it."""
    shortened = dict(mcp_tools.READ_TOOLS)
    dropped = shortened.pop("get_practice_summary")
    monkeypatch.setattr(mcp_tools, "READ_TOOLS", shortened)

    stray = mcp_tools.unclassified_read_operations(openapi_document)
    assert stray == [f"GET /api/practice/summary ({dropped})"], stray


def test_tool_names_and_operation_ids_are_one_to_one(openapi_document):
    """No two tools share a route, and nothing is both exposed and not."""
    ids = list(mcp_tools.READ_TOOLS.values())
    assert len(set(ids)) == len(ids), "two tools name the same operation id"
    overlap = set(ids) & set(mcp_tools.NOT_EXPOSED)
    assert overlap == set(), f"operation ids both exposed and excluded: {sorted(overlap)}"

    from_document = {tool.operation_id: tool.name for tool in mcp_tools.build_tools(openapi_document)}
    assert len(from_document) == len(mcp_tools.READ_TOOLS)


def test_input_schemas_are_generated_from_the_document(openapi_document):
    """Each tool's schema properties are exactly its operation's path and query
    parameters."""
    operations = {
        operation["operationId"]: operation
        for path, item in openapi_document["paths"].items()
        if path.startswith("/api/")
        for operation in item.values()
        if isinstance(operation, dict) and operation.get("operationId")
    }
    for tool in mcp_tools.build_tools(openapi_document):
        declared = {
            parameter["name"]
            for parameter in operations[tool.operation_id].get("parameters") or []
            if parameter.get("in") in ("path", "query")
        }
        assert set(tool.input_schema["properties"]) == declared, tool.name
        assert tool.input_schema["additionalProperties"] is False


def test_the_scores_tool_schema_carries_the_routes_own_filters(openapi_document):
    """The library tool offers the search and filters `GET /api/scores` documents."""
    tools = {tool.name: tool for tool in mcp_tools.build_tools(openapi_document)}
    scores = tools["list_scores"]
    assert set(scores.input_schema["properties"]) >= {
        "search", "collection", "kind", "tag", "favorite", "practiced",
    }
    assert scores.input_schema["required"] == []
    assert tools["get_score"].input_schema["required"] == ["score_id"]
    assert scores.trace == {
        "operationId": mcp_tools.READ_TOOLS["list_scores"],
        "method": "GET",
        "path": "/api/scores",
    }


def test_a_write_route_cannot_be_made_into_a_tool(openapi_document, monkeypatch):
    """A tool pointed at a POST stops the server building at all."""
    monkeypatch.setattr(
        mcp_tools, "READ_TOOLS", {"log_practice": "log_practice_api_scores__score_id__practice_post"}
    )
    with pytest.raises(mcp_tools.ToolMappingError) as raised:
        mcp_tools.build_tools(openapi_document)
    assert "read tools only" in str(raised.value)
    assert "POST" in str(raised.value)


def test_an_undeclared_argument_is_refused_by_name(openapi_document):
    tools = {tool.name: tool for tool in mcp_tools.build_tools(openapi_document)}
    with pytest.raises(ValueError) as raised:
        mcp_tools.plan_request(tools["list_scores"], {"limit": 5})
    assert "'limit'" in str(raised.value)


def test_a_missing_required_argument_is_refused_by_name(openapi_document):
    tools = {tool.name: tool for tool in mcp_tools.build_tools(openapi_document)}
    with pytest.raises(ValueError) as raised:
        mcp_tools.plan_request(tools["get_score"], {})
    assert "'score_id'" in str(raised.value)


def test_a_path_argument_cannot_walk_out_of_its_route(openapi_document):
    """A path value with slashes or dot segments is percent-encoded into one
    segment."""
    tools = {tool.name: tool for tool in mcp_tools.build_tools(openapi_document)}
    for value in ("..", "1/../../api/export", 1.5, True):
        with pytest.raises(ValueError, match="'score_id'"):
            mcp_tools.plan_request(tools["get_score"], {"score_id": value})
    assert mcp_tools.plan_request(tools["get_score"], {"score_id": "7"}) == ("/api/scores/7", {})
    # A string path value: slashes are encoded, dot segments refused.
    spec = dataclasses.replace(
        tools["get_score"], input_schema={"properties": {"score_id": {"type": "string"}},
                                          "required": ["score_id"]})
    path, _ = mcp_tools.plan_request(spec, {"score_id": "1/../../api/export"})
    assert path == "/api/scores/1%2F..%2F..%2Fapi%2Fexport"
    with pytest.raises(ValueError, match="'score_id'"):
        mcp_tools.plan_request(spec, {"score_id": ".."})


def test_the_listener_refuses_a_rebound_host_on_any_address():
    """The protocol library checks Host only when bound to loopback."""
    _needs_the_mcp_extra()
    from fastapi.testclient import TestClient
    from starlette.responses import PlainTextResponse

    from fermata import mcp_server

    client = TestClient(mcp_server._refuse_unknown_hosts(PlainTextResponse("ok")))
    assert client.get("/mcp", headers={"Host": "rebind.example:8765"}).status_code == 403
    assert client.get("/mcp", headers={"Host": "192.168.1.20:8765"}).status_code == 200


def test_a_boolean_argument_is_spelled_the_way_the_route_reads_it(openapi_document):
    tools = {tool.name: tool for tool in mcp_tools.build_tools(openapi_document)}
    _, query = mcp_tools.plan_request(tools["list_scores"], {"favorite": True, "search": "etude"})
    assert query == {"favorite": "true", "search": "etude"}


@pytest.fixture(scope="module")
def live_server(tmp_path_factory):
    """One real Fermata with the feature on, shared by the tests below."""
    _needs_the_mcp_extra()
    tmp_path = tmp_path_factory.mktemp("mcp_live")
    api_port = _free_port()
    mcp_port = _free_port()
    proc = _spawn(
        tmp_path, api_port,
        {
            FLAG: "1",
            "FERMATA_MCP_PORT": str(mcp_port),
            "FERMATA_MCP_API_URL": f"http://127.0.0.1:{api_port}",
        },
        seed_score=True,
    )
    if not _wait_until_serving(api_port):
        pytest.fail("server never became healthy:\n" + _terminate(proc))
    # The startup scan runs in the background; wait for something in the library.
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        status, body = _get(api_port, "/api/scores")
        if status == 200 and json.loads(body):
            break
        time.sleep(0.2)
    try:
        yield api_port, mcp_port
    finally:
        _terminate(proc)


def _through_the_client(mcp_port: int, action):
    """Connect the protocol's own client (`mcp.client.Client`) to the listener
    and run `action`."""
    from mcp.client import Client

    async def run():
        async with Client(f"http://127.0.0.1:{mcp_port}/mcp") as client:
            return await action(client)

    return asyncio.run(run())


def _tool_json(result):
    assert not result.is_error, result.content[0].text
    return json.loads(result.content[0].text)


def test_a_client_lists_exactly_the_generated_tools(live_server):
    api_port, mcp_port = live_server

    async def action(client):
        return (await client.list_tools()).tools

    tools = _through_the_client(mcp_port, action)
    assert len(tools) == len(mcp_tools.READ_TOOLS), [tool.name for tool in tools]
    assert {tool.name for tool in tools} == set(mcp_tools.READ_TOOLS)

    # Every tool traces to an operation in the document this server serves,
    # fetched over HTTP.
    _, raw = _get(api_port, "/openapi.json")
    served = {
        operation["operationId"]
        for item in json.loads(raw)["paths"].values()
        for operation in item.values()
        if isinstance(operation, dict) and operation.get("operationId")
    }
    for tool in tools:
        trace = (tool.meta or {})["fermata"]
        assert trace["operationId"] in served, tool.name
        assert trace["operationId"] == mcp_tools.READ_TOOLS[tool.name]
        assert trace["method"] == "GET"
        assert tool.annotations.read_only_hint is True


def test_the_library_tool_returns_the_same_json_as_the_route(live_server):
    """The tool's answer and the route's answer for the same parameters are the
    same JSON."""
    api_port, mcp_port = live_server

    async def action(client):
        return (
            await client.call_tool("list_scores", {}),
            await client.call_tool("list_scores", {"search": "dadgad"}),
            await client.call_tool("list_scores", {"search": "nothing-matches-this"}),
        )

    everything, matching, empty = _through_the_client(mcp_port, action)

    _, raw_all = _get(api_port, "/api/scores")
    assert _tool_json(everything) == json.loads(raw_all)
    assert json.loads(raw_all), "the seeded library was never scanned - the equality above is vacuous"

    _, raw_search = _get(api_port, "/api/scores?search=dadgad")
    assert _tool_json(matching) == json.loads(raw_search)
    assert len(json.loads(raw_search)) == 1, "the search filter reached the route"

    assert _tool_json(empty) == []


def test_a_score_tool_reaches_its_path_parameter(live_server):
    api_port, mcp_port = live_server
    _, raw_all = _get(api_port, "/api/scores")
    score_id = json.loads(raw_all)[0]["id"]

    async def action(client):
        return (
            await client.call_tool("get_score", {"score_id": score_id}),
            await client.call_tool("get_score_practice_progress", {"score_id": score_id}),
        )

    score, progress = _through_the_client(mcp_port, action)
    _, raw_score = _get(api_port, f"/api/scores/{score_id}")
    _, raw_progress = _get(api_port, f"/api/scores/{score_id}/practice/progress")
    assert _tool_json(score) == json.loads(raw_score)
    assert _tool_json(progress) == json.loads(raw_progress)


def test_the_practice_tools_match_their_routes(live_server):
    api_port, mcp_port = live_server

    async def action(client):
        return (
            await client.call_tool("get_practice_summary", {}),
            await client.call_tool("get_practice_history", {}),
            await client.call_tool("list_goals", {}),
            await client.call_tool("list_trainer_attempts", {}),
        )

    summary, history, goals, attempts = _through_the_client(mcp_port, action)
    for result, path in (
        (summary, "/api/practice/summary"),
        (history, "/api/practice/history"),
        (goals, "/api/practice/goals"),
        (attempts, "/api/trainer/attempts"),
    ):
        _, raw = _get(api_port, path)
        assert _tool_json(result) == json.loads(raw), path


def test_a_write_route_is_neither_offered_nor_callable(live_server):
    """No tool wraps a write route, and asking for one by name is refused."""
    _, mcp_port = live_server

    async def action(client):
        listed = (await client.list_tools()).tools
        return listed, await client.call_tool("log_practice", {"score_id": 1, "seconds": 60})

    tools, refused = _through_the_client(mcp_port, action)
    assert "log_practice" not in {tool.name for tool in tools}
    assert refused.is_error
    assert "log_practice" in refused.content[0].text


def test_an_argument_the_route_never_declared_is_refused_over_the_wire(live_server):
    """The undeclared-argument refusal, over the real transport."""
    _, mcp_port = live_server

    async def action(client):
        return await client.call_tool("list_scores", {"order_by": "title; drop table scores"})

    result = _through_the_client(mcp_port, action)
    assert result.is_error
    assert "order_by" in result.content[0].text
