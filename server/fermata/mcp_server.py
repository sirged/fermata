"""The Model Context Protocol server (#31): a second listener, off unless
`FERMATA_MCP` is set, whose tools make GETs to the REST API and return the body
unchanged. It never touches the database. See docs/deployment.md."""

from __future__ import annotations

import json
import logging
import threading
import time

import httpx
import uvicorn
from mcp import types
from mcp.server.lowlevel import Server
from starlette.datastructures import Headers
from starlette.responses import JSONResponse

from . import mcp_tools, requestguard
from .mcp_tools import ToolSpec
from .version import version as fermata_version


log = logging.getLogger("fermata.mcp")

# Generous: a large library or long history can be slow the first time.
API_TIMEOUT_SECONDS = 30.0

# A port already in use shows up as uvicorn's thread exiting; this turns it
# into a startup error naming the port.
BIND_TIMEOUT_SECONDS = 10.0


def _text_result(text: str, *, is_error: bool = False) -> types.CallToolResult:
    return types.CallToolResult(content=[types.TextContent(type="text", text=text)], isError=is_error)


def build_server(document: dict, api_base_url: str) -> Server:
    """A protocol server whose tools are generated from `document`."""
    specs: list[ToolSpec] = mcp_tools.build_tools(document)
    by_name = {spec.name: spec for spec in specs}
    base = api_base_url.rstrip("/")

    tools = [
        types.Tool(
            name=spec.name,
            description=mcp_tools.tool_description(spec),
            inputSchema=spec.input_schema,
            # `_meta` names the OpenAPI operation, so a client can check the
            # tool against `/openapi.json`.
            annotations=types.ToolAnnotations(readOnlyHint=True, destructiveHint=False),
            _meta={"fermata": spec.trace},
        )
        for spec in specs
    ]

    async def on_list_tools(ctx, params) -> types.ListToolsResult:
        return types.ListToolsResult(tools=tools)

    async def on_call_tool(ctx, params: types.CallToolRequestParams) -> types.CallToolResult:
        spec = by_name.get(params.name)
        if spec is None:
            # Named, so a caller with a stale list learns which.
            return _text_result(
                f"no tool named {params.name!r} - this server offers {sorted(by_name)}",
                is_error=True,
            )
        try:
            path, query = mcp_tools.plan_request(spec, params.arguments or {})
        except ValueError as exc:
            return _text_result(str(exc), is_error=True)

        url = f"{base}{path}"
        try:
            async with httpx.AsyncClient(timeout=API_TIMEOUT_SECONDS) as client:
                response = await client.get(url, params=query)
        except httpx.HTTPError as exc:
            # Almost always FERMATA_MCP_API_URL naming the wrong port.
            return _text_result(
                f"couldn't reach the REST API at {url}: {exc} - check FERMATA_MCP_API_URL "
                "names the host and port this instance actually serves on.",
                is_error=True,
            )

        if response.status_code >= 400:
            return _text_result(
                f"{spec.method.upper()} {path} returned {response.status_code}: {response.text}",
                is_error=True,
            )
        # The body verbatim; a test asserts it equals a plain HTTP request's.
        return _text_result(response.text)

    return Server(
        "fermata",
        version=fermata_version(),
        title="Fermata",
        instructions=(
            "Read-only tools over Fermata's documented REST API. Every tool wraps one "
            "documented route and returns its JSON response unchanged; the route each tool "
            "reads is named in the tool's description and in its _meta.fermata entry."
        ),
        on_list_tools=on_list_tools,
        on_call_tool=on_call_tool,
    )


class Listener:
    """A running protocol server, and the handle used to stop it."""

    def __init__(self, server: uvicorn.Server, thread: threading.Thread, host: str, port: int):
        self._server = server
        self._thread = thread
        self.host = host
        self.port = port

    def stop(self, timeout: float = 10.0) -> None:
        self._server.should_exit = True
        self._thread.join(timeout=timeout)
        if self._thread.is_alive():
            # The thread is a daemon, so it can't hold the process open.
            log.warning("the Model Context Protocol listener did not stop within %ss", timeout)


def _refuse_unknown_hosts(app):
    """The API's DNS-rebinding rule (requestguard.host_allowed) on this port
    too: the protocol library checks Host only when bound to loopback."""

    async def guarded(scope, receive, send):
        if scope["type"] == "http":
            host = Headers(scope=scope).get("host")
            if not requestguard.host_allowed(host):
                log.warning("refused a Model Context Protocol request to host %r", host)
                response = JSONResponse({"detail": requestguard.HOST_MESSAGE}, status_code=403)
                await response(scope, receive, send)
                return
        await app(scope, receive, send)

    return guarded


def start(document: dict, *, host: str, port: int, api_base_url: str) -> Listener:
    """Build the server and listen on host:port; RuntimeError if it doesn't bind."""
    server = build_server(document, api_base_url)
    app = _refuse_unknown_hosts(server.streamable_http_app(streamable_http_path="/mcp", host=host))
    runner = uvicorn.Server(
        uvicorn.Config(app, host=host, port=port, log_level="info", access_log=False)
    )
    thread = threading.Thread(target=runner.run, name="fermata-mcp", daemon=True)
    thread.start()

    deadline = time.monotonic() + BIND_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        if runner.started:
            log.info(
                "Model Context Protocol server listening on http://%s:%s/mcp, reading the REST "
                "API at %s", host, port, api_base_url,
            )
            return Listener(runner, thread, host, port)
        if not thread.is_alive():
            break
        time.sleep(0.05)

    runner.should_exit = True
    raise RuntimeError(
        f"Fermata cannot start: FERMATA_MCP is on, but the Model Context Protocol server "
        f"couldn't listen on {host}:{port}. Either something else already has that port - "
        "set FERMATA_MCP_PORT to a free one - or FERMATA_MCP_HOST names an address this "
        f"machine does not have ({host!r}); inside a container that is usually 0.0.0.0 or "
        "127.0.0.1 and nothing else. Unsetting FERMATA_MCP turns the feature off. See "
        "docs/deployment.md's 'The Model Context Protocol server' section.\n"
        "\n"
        "Nothing has been changed. Your sheet music and your practice history are both as "
        "they were."
    )


def describe_tools(document: dict) -> str:
    """The tool list as JSON, for `python -m fermata.mcp_server`, without
    starting the server."""
    return json.dumps(
        [
            {
                "name": spec.name,
                "operationId": spec.operation_id,
                "route": f"{spec.method.upper()} {spec.path}",
                "inputSchema": spec.input_schema,
            }
            for spec in mcp_tools.build_tools(document)
        ],
        indent=2,
    )


if __name__ == "__main__":  # pragma: no cover - an operator's convenience
    from .main import app

    print(describe_tools(app.openapi()))
