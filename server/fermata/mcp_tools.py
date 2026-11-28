"""The MCP server's tool list, derived from the OpenAPI document (#31). Imports
neither the protocol library nor `fermata.api`. A GET in neither READ_TOOLS nor
NOT_EXPOSED fails a test by name until decided."""

from __future__ import annotations

import copy
from dataclasses import dataclass
from urllib.parse import quote

# Only the REST API; the SPA catch-all `/{full_path}` is excluded.
API_PREFIX = "/api/"

# Tool name to OpenAPI operation id (derived from handler name and path, so a
# rename fails check_tool_mapping).
READ_TOOLS: dict[str, str] = {
    "list_scores": "list_scores_api_scores_get",
    "get_score": "get_score_api_scores__score_id__get",
    "get_score_transcription": "get_transcription_api_scores__score_id__transcription_get",
    "get_score_transcription_analysis": (
        "get_transcription_analysis_api_scores__score_id__transcription_analysis_get"
    ),
    # A read: its one write is proof.repair bringing stale statuses up to date,
    # which changes no verdict a person gave.
    "get_score_proof": "get_proof_api_scores__score_id__proof_get",
    "get_score_practice": "get_practice_api_scores__score_id__practice_get",
    "get_score_practice_progress": (
        "score_practice_progress_api_scores__score_id__practice_progress_get"
    ),
    "list_practice_sessions": "list_sessions_api_practice_sessions_get",
    "get_practice_summary": "practice_summary_api_practice_summary_get",
    "get_practice_history": "practice_history_api_practice_history_get",
    "list_goals": "list_goals_api_practice_goals_get",
    "get_current_goal": "current_goal_api_practice_goals_current_get",
    "list_trainer_attempts": "list_trainer_attempts_api_trainer_attempts_get",
    "list_trainer_chord_attempts": "list_trainer_chord_attempts_api_trainer_chord_attempts_get",
    # #236's drill scopes, so a session's `preset_id` can be resolved.
    "list_trainer_presets": "list_trainer_presets_api_trainer_presets_get",
}

# Every other GET under /api, with why it isn't a tool. unclassified_read_operations
# requires each GET to be in one of the two maps.
NOT_EXPOSED: dict[str, str] = {
    "health_api_health_get": "liveness, not library or practice data",
    "get_version_api_version_get": "build identity, not library or practice data",
    "get_me_api_me_get": (
        "identity is inert (issue #31 leaves it that way) - a tool here would report "
        "nothing a caller could act on"
    ),
    "get_settings_api_settings_get": "deployment configuration, not library or practice data",
    "list_instruments_api_instruments_get": "instrument setup is not in the first tool set",
    "list_instrument_presets_api_instruments_presets_get": (
        "instrument setup is not in the first tool set"
    ),
    "get_instrument_api_instruments__instrument_id__get": (
        "instrument setup is not in the first tool set"
    ),
    "get_instrument_limits_api_instruments_limits_get": (
        "instrument setup is not in the first tool set"
    ),
    "list_collections_api_collections_get": "library organisation view, not in the first tool set",
    "list_tags_api_tags_get": "library organisation view, not in the first tool set",
    "list_duplicates_api_duplicates_get": "library maintenance view, not in the first tool set",
    "list_trash_api_trash_get": "library maintenance view, not in the first tool set",
    "list_folders_api_library_folders_get": (
        "library organisation view, not in the first tool set"
    ),
    "list_setlists_api_setlists_get": "setlists are not in the first tool set",
    "get_setlist_api_setlists__setlist_id__get": "setlists are not in the first tool set",
    "list_score_setlists_api_scores__score_id__setlists_get": (
        "setlists are not in the first tool set"
    ),
    "get_scan_status_api_scan_status_get": "background job state, not in the first tool set",
    "get_transcribe_batch_status_api_transcribe_batch_status_get": (
        "background job state, not in the first tool set"
    ),
    "export_library_api_export_get": (
        "the whole library as one archive download - a bulk file transfer, not a read tool"
    ),
    "get_file_api_scores__score_id__file_get": "serves the score file itself, not JSON",
    "get_thumb_api_scores__score_id__thumb_get": "serves a thumbnail image, not JSON",
    "get_proof_queue_api_proof_get": (
        "the library-wide queue a screen draws, from the per-score counts list_scores "
        "already carries"
    ),
    "practice_review_api_practice_review_get": (
        "answers 'what should I practise next', which is a step past the history and "
        "summaries this first tool set covers"
    ),
}


class ToolMappingError(Exception):
    """Raised when READ_TOOLS and the OpenAPI document disagree; the message
    names the tool and operation id."""


@dataclass(frozen=True)
class ToolSpec:
    """One tool, fully derived from one OpenAPI operation."""

    name: str
    operation_id: str
    method: str
    path: str
    """The OpenAPI path template, e.g. `/api/scores/{score_id}`."""
    summary: str
    description: str
    input_schema: dict
    path_params: tuple[str, ...]
    query_params: tuple[str, ...]

    @property
    def trace(self) -> dict[str, str]:
        """The operation id, method and path template, carried in `_meta` so a
        client can trace the tool to its route (#31)."""
        return {"operationId": self.operation_id, "method": self.method.upper(), "path": self.path}


def _operations(document: dict) -> dict[str, tuple[str, str, dict]]:
    """Index the document's `/api` operations by operation id, as
    `{operation_id: (method, path, operation)}`."""
    found: dict[str, tuple[str, str, dict]] = {}
    for path, item in (document.get("paths") or {}).items():
        if not path.startswith(API_PREFIX):
            continue
        for method, operation in item.items():
            if not isinstance(operation, dict):
                continue
            operation_id = operation.get("operationId")
            if operation_id:
                found[operation_id] = (method.lower(), path, operation)
    return found


def check_tool_mapping(document: dict) -> None:
    """Raise ToolMappingError naming the first tool whose operation is missing
    from the document or isn't a GET."""
    operations = _operations(document)
    for name, operation_id in READ_TOOLS.items():
        if operation_id not in operations:
            raise ToolMappingError(
                f"tool {name!r} maps to operation id {operation_id!r}, which is not in the "
                "OpenAPI document - the route was renamed, moved or removed. Update "
                "READ_TOOLS in fermata/mcp_tools.py to match, or drop the tool."
            )
        method, path, _ = operations[operation_id]
        if method != "get":
            raise ToolMappingError(
                f"tool {name!r} maps to {method.upper()} {path} - this server exposes read "
                "tools only (issue #31's no-gos), so a tool may only wrap a GET."
            )


def unclassified_read_operations(document: dict) -> list[str]:
    """Readable `/api` operations that are neither tools nor in NOT_EXPOSED,
    as `"GET /api/... (operation_id)"` strings."""
    stray = []
    for operation_id, (method, path, _) in sorted(_operations(document).items(), key=lambda e: e[1][1]):
        if method != "get":
            continue
        if operation_id in READ_TOOLS.values() or operation_id in NOT_EXPOSED:
            continue
        stray.append(f"{method.upper()} {path} ({operation_id})")
    return stray


def _input_schema(operation: dict) -> tuple[dict, tuple[str, ...], tuple[str, ...]]:
    """An operation's parameters as a JSON Schema object (deep-copied), plus the path
    and query parameter names in declaration order."""
    properties: dict[str, dict] = {}
    required: list[str] = []
    path_params: list[str] = []
    query_params: list[str] = []
    for parameter in operation.get("parameters") or []:
        name = parameter.get("name")
        location = parameter.get("in")
        if not name or location not in ("path", "query"):
            # The server sends no headers or cookies on a caller's behalf.
            continue
        schema = copy.deepcopy(parameter.get("schema") or {})
        if parameter.get("description") and "description" not in schema:
            schema["description"] = parameter["description"]
        properties[name] = schema
        if parameter.get("required"):
            required.append(name)
        (path_params if location == "path" else query_params).append(name)
    input_schema = {
        "type": "object",
        "properties": properties,
        "required": required,
        # Refuse undeclared arguments, so nothing extra reaches the URL.
        "additionalProperties": False,
    }
    return input_schema, tuple(path_params), tuple(query_params)


def build_tools(document: dict) -> list[ToolSpec]:
    """The whole tool list; raises ToolMappingError rather than serving a shorter one."""
    check_tool_mapping(document)
    operations = _operations(document)
    tools = []
    for name, operation_id in READ_TOOLS.items():
        method, path, operation = operations[operation_id]
        input_schema, path_params, query_params = _input_schema(operation)
        summary = (operation.get("summary") or "").strip()
        description = (operation.get("description") or "").strip()
        tools.append(
            ToolSpec(
                name=name,
                operation_id=operation_id,
                method=method,
                path=path,
                summary=summary,
                description=description,
                input_schema=input_schema,
                path_params=path_params,
                query_params=query_params,
            )
        )
    return tools


def tool_description(spec: ToolSpec) -> str:
    """The route line, then the route's own description."""
    head = f"Reads {spec.method.upper()} {spec.path}."
    body = spec.description or spec.summary
    return f"{head}\n\n{body}".strip()


def plan_request(spec: ToolSpec, arguments: dict) -> tuple[str, dict[str, str]]:
    """Turn a tool call's arguments into a path and query mapping; ValueError names a
    bad argument. Path values are fully percent-encoded and never `.` or `..`, so the
    request always reaches the route the tool names."""
    declared = set(spec.path_params) | set(spec.query_params)
    for key in arguments:
        if key not in declared:
            raise ValueError(
                f"tool {spec.name!r} has no argument {key!r} - "
                f"{spec.method.upper()} {spec.path} declares {sorted(declared)}"
            )
    for key in spec.input_schema["required"]:
        if key not in arguments:
            raise ValueError(f"tool {spec.name!r} requires argument {key!r}")

    values = {key: _checked(spec, key, value) for key, value in arguments.items()}
    path = spec.path
    for key in spec.path_params:
        text = _as_text(values[key])
        # quote() leaves dots alone, and the client would resolve the segment.
        if text in (".", ".."):
            raise ValueError(f"tool {spec.name!r} argument {key!r} cannot be {text!r}")
        path = path.replace("{" + key + "}", quote(text, safe=""))

    query = {
        key: _as_text(values[key]) for key in spec.query_params if values.get(key) is not None
    }
    return path, query


def _checked(spec: ToolSpec, key: str, value):
    """`value` as an int where the route declares an integer; the protocol
    library does not check arguments against the input schema."""
    schema = spec.input_schema["properties"][key]
    types = {schema.get("type")} | {s.get("type") for s in schema.get("anyOf", ())}
    if value is None or "integer" not in types:
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().lstrip("-").isdigit():
        return int(value)
    raise ValueError(f"tool {spec.name!r} argument {key!r} must be an integer")


def _as_text(value) -> str:
    """A JSON argument as a query/path string; bools become `true`/`false`,
    the spelling FastAPI parses."""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)
