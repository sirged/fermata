import logging
import sys
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import HTMLResponse

from . import authproxy, config, proof, requestguard, scanner, serving
from .api import router, sweep_stale_upload_files
from .authproxy import RemoteUserAuthMiddleware
from .config import WEB_DIST, ensure_dirs
from .db import init_db
from .requestguard import RequestGuardMiddleware
from .serving import (
    BuildFiles,
    BuildManifest,
    CacheControlMiddleware,
    CompressionMiddleware,
    SecurityHeadersMiddleware,
)


log = logging.getLogger("fermata.startup")


def configure_logging() -> None:
    """Give the `fermata` loggers (not the root) a handler under uvicorn, which
    configures only its own; skipped when logging is already configured."""
    logger = logging.getLogger("fermata")
    if logger.handlers or logging.getLogger().handlers:
        return
    try:
        from uvicorn.logging import DefaultFormatter

        formatter = DefaultFormatter("%(levelprefix)s %(message)s")
    except ImportError:  # pragma: no cover - uvicorn is a dependency
        formatter = logging.Formatter("%(levelname)s: %(message)s")
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(formatter)
    logger.addHandler(handler)
    logger.propagate = False
    # Follows --log-level when uvicorn is the one running us.
    if logger.level == logging.NOTSET:
        uvicorn_error = logging.getLogger("uvicorn.error")
        configured = logging.getLogger("uvicorn").handlers
        logger.setLevel(uvicorn_error.getEffectiveLevel() if configured else logging.INFO)


configure_logging()


def _start_mcp_server(app: FastAPI):
    """Start the MCP server (#31) if FERMATA_MCP is on; return its Listener or None.
    Imported only then, so the protocol library is optional."""
    if not config.MCP_ENABLED:
        return None
    try:
        from . import mcp_server
    except ModuleNotFoundError as exc:
        # A readable sentence rather than a bare ModuleNotFoundError traceback.
        raise RuntimeError(
            f"Fermata cannot start: FERMATA_MCP is on, but {exc.name!r} is not installed. "
            "The Model Context Protocol server is an optional extra - install it with "
            "`pip install -e \"server[mcp]\"` (the container image already includes it), or "
            "unset FERMATA_MCP to turn the feature off. See docs/deployment.md's 'The Model "
            "Context Protocol server' section.\n"
            "\n"
            "Nothing has been changed. Your sheet music and your practice history are both "
            "as they were."
        ) from exc

    return mcp_server.start(
        app.openapi(),
        host=config.MCP_HOST,
        port=config.MCP_PORT,
        api_base_url=config.MCP_API_URL,
    )


def _repair_stale_statuses():
    """proof.repair_stale, on its own thread - never a reason to stop."""
    try:
        proof.repair_stale()
    except Exception:
        log.exception("couldn't bring the bar statuses up to date with their transcriptions")


@asynccontextmanager
async def lifespan(app: FastAPI):
    mcp_listener = None
    try:
        ensure_dirs()
        # Parsed here, not at import, so errors get the readable message below.
        config.load_auth_trusted_networks()
        requestguard.load_settings()
        # Fatal checks run before init_db, so a dangerous launch never opens
        # the database. See authproxy.py.
        authproxy.check_proxy_header_safety()
        authproxy.check_trusted_proxies_are_not_everyone()
        config.load_mcp_settings()
        # Before _start_mcp_server, so a refused combination never listens.
        authproxy.check_mcp_is_not_configured_behind_proxy_auth()
        init_db()
        mcp_listener = _start_mcp_server(app)
    except RuntimeError as exc:
        # Logged before uvicorn's traceback: an operator who sees a stack trace
        # first may roll back the image, which loses practice history.
        log.error("%s", exc)
        raise
    # Only warns, so it runs after the fatal checks.
    authproxy.check_auth_configuration_sanity()
    # In the background, since reading a score's proof repairs it anyway; on
    # app.state so tests can wait for it.
    app.state.proof_repair = threading.Thread(
        target=_repair_stale_statuses, name="fermata-proof-repair", daemon=True)
    app.state.proof_repair.start()
    # A walk of the whole library, so in the background (large network
    # mounts). On app.state so tests can wait for it.
    app.state.upload_sweep = threading.Thread(
        target=sweep_stale_upload_files, args=(config.LIBRARY_DIR,),
        name="fermata-upload-sweep", daemon=True,
    )
    app.state.upload_sweep.start()
    scanner.start_scan()
    try:
        yield
    finally:
        if mcp_listener is not None:
            mcp_listener.stop()


# /docs loads Swagger UI from the CDN at an exact version, checked by SRI.
# Bump both together: the hashes are of that release's files.
SWAGGER_UI = "https://cdn.jsdelivr.net/npm/swagger-ui-dist@5.34.1/"
SWAGGER_UI_SRI = {
    "swagger-ui-bundle.js": "sha384-XFYN47VzPiDY6qPtxYKg0nqUeW/upo20xf1j2SUE7gT/i35FJB4cuS/71Iegzk8Z",
    "swagger-ui.css": "sha384-4c3vsE5f+trhFyHrFrLM1fFGUn531NIaC7dcqEWIJdoRQJ5CkJbSuSCwXLpaS1KF",
}

app = FastAPI(title="Fermata", lifespan=lifespan, docs_url=None, redoc_url=None)


def _docs_page() -> tuple[bytes, str]:
    """The /docs page with SRI on Swagger UI's files, and a CSP that allows
    only those files and the page's own inline script."""
    html = get_swagger_ui_html(
        openapi_url=app.openapi_url,
        title=f"{app.title} - Swagger UI",
        swagger_js_url=SWAGGER_UI + "swagger-ui-bundle.js",
        swagger_css_url=SWAGGER_UI + "swagger-ui.css",
        swagger_favicon_url="/favicon-32.png",
    ).body.decode()
    for name, digest in SWAGGER_UI_SRI.items():
        quoted = f'"{SWAGGER_UI}{name}"'
        if html.count(quoted) != 1:
            raise RuntimeError(f"the Swagger UI page no longer links {name} once")
        html = html.replace(quoted, f'{quoted} integrity="{digest}" crossorigin="anonymous"')
    policy = serving.csp(
        script_src=f"{SWAGGER_UI}swagger-ui-bundle.js {serving.inline_script_hashes(html)}",
        style_src=f"'self' 'unsafe-inline' {SWAGGER_UI}swagger-ui.css",
    )
    return html.encode(), policy


_DOCS_HTML, _DOCS_CSP = _docs_page()


@app.get("/docs", include_in_schema=False)
def swagger_ui() -> HTMLResponse:
    return HTMLResponse(_DOCS_HTML, headers={"Content-Security-Policy": _DOCS_CSP})


# Covers every request, static files and /docs included (see authproxy.py).
app.add_middleware(RemoteUserAuthMiddleware)
# Outside the auth check so its 401s are marked not to be stored. See
# serving.py.
app.add_middleware(CacheControlMiddleware)
app.add_middleware(CompressionMiddleware)
# Added last so it runs first: a forged cross-site request is refused before
# anything else looks at it. See requestguard.py.
app.add_middleware(RequestGuardMiddleware)
# Outermost, so the guard's refusals carry the headers too.
app.add_middleware(SecurityHeadersMiddleware)
# An unhandled exception's 500 is sent from outside every middleware above, so
# it gets its Cache-Control here.
app.add_exception_handler(Exception, serving.server_error)
app.include_router(router)
serving.register_media_types()


def mount_spa(app: FastAPI, dist: Path) -> None:
    """Serve the built web app from `dist`, with index.html for its routes."""
    manifest = BuildManifest(dist)
    app.mount("/assets", BuildFiles(directory=dist / "assets", manifest=manifest), name="assets")
    # Used for its answer(), which sends compressed copies and answers
    # If-None-Match, so a revalidated soundfont is a 304 without a read.
    files = BuildFiles(directory=dist, manifest=manifest)

    @app.get("/{full_path:path}")
    @app.head("/{full_path:path}")
    def spa(full_path: str, request: Request):
        # An unknown API path is a client bug or a version mismatch, and the
        # app shell's 200 text/html would read as success to a JSON client.
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(404, "not found")
        candidate = dist / full_path
        shell = dist / "index.html"
        if full_path and candidate.is_file() and candidate.resolve().is_relative_to(dist.resolve()):
            if candidate.resolve() != shell.resolve():
                return files.answer(candidate, candidate.stat(), request.scope)
        # Only routes fall through to the app shell; a missing asset is a plain 404,
        # not HTML that a font or soundfont loader would fail to parse.
        elif Path(full_path).suffix:
            raise HTTPException(404, "not found")
        found = shell.stat()
        response = files.answer(shell, found, request.scope)
        # On its 304 too, which would otherwise replace the cached policy.
        response.headers["content-security-policy"] = serving.shell_csp(shell, found)
        return response


if WEB_DIST and Path(WEB_DIST).is_dir():
    mount_spa(app, Path(WEB_DIST))
