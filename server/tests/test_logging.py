"""Fermata's own log lines reach the console under a real uvicorn, once each (pytest's
log capture would hide how the two logging setups combine)."""

import importlib.util
import logging
import os
import subprocess
import sys
import urllib.request
from pathlib import Path

import pytest

from test_live_server_proxy_headers import _free_port, _wait_until_serving

SERVER_ROOT = Path(__file__).resolve().parents[1]


def _run(tmp_path, env_overrides, request=None):
    """Start uvicorn, optionally make one request, stop it, and return its
    port and everything it printed."""
    library = tmp_path / "library"
    library.mkdir()
    port = _free_port()
    env = dict(os.environ)
    env.pop("FORWARDED_ALLOW_IPS", None)
    env.update({
        "FERMATA_LIBRARY": str(library),
        "FERMATA_CONFIG": str(tmp_path / "config"),
        "PYTHONPATH": str(SERVER_ROOT),
    })
    env.update(env_overrides)
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "fermata.main:app", "--host", "127.0.0.1",
         "--port", str(port), "--no-proxy-headers"],
        cwd=str(SERVER_ROOT), env=env,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    try:
        assert _wait_until_serving(port), "the server did not start"
        if request:
            request(port)
    finally:
        # Read after exit, so every line written is there.
        proc.terminate()
        try:
            output, _ = proc.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            output, _ = proc.communicate(timeout=5)
    return port, output


def _lines(output, needle):
    return [line for line in output.splitlines() if needle in line]


def test_an_info_line_from_fermata_is_printed_once(tmp_path):
    def authenticated_request(port):
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/me", headers={"X-Remote-User": "practiser"}
        )
        with urllib.request.urlopen(req, timeout=5) as res:
            assert res.status == 200

    _, output = _run(
        tmp_path,
        {"FERMATA_AUTH_HEADER": "X-Remote-User", "FERMATA_TRUSTED_PROXIES": "127.0.0.1"},
        authenticated_request,
    )

    info = _lines(output, "authenticated GET /api/me as 'practiser'")
    assert len(info) == 1, output
    assert info[0].startswith("INFO:"), output
    # uvicorn's own lines are neither lost nor doubled.
    assert len(_lines(output, "Application startup complete")) == 1, output
    assert len(_lines(output, '"GET /api/me HTTP/1.1" 200')) == 1, output


@pytest.mark.skipif(
    importlib.util.find_spec("mcp") is None, reason="the optional Model Context Protocol extra"
)
def test_the_protocol_server_says_where_it_is_listening(tmp_path):
    """Its uvicorn reapplies uvicorn's logging setup and prints its own startup
    lines, so only the main server's are counted."""
    port, output = _run(
        tmp_path,
        {"FERMATA_MCP": "1", "FERMATA_MCP_PORT": str(_free_port())},
    )

    listening = _lines(output, "Model Context Protocol server listening on")
    assert len(listening) == 1, output
    assert len(_lines(output, f"Uvicorn running on http://127.0.0.1:{port} ")) == 1, output


def test_logging_someone_else_configured_is_left_alone(monkeypatch):
    """Under pytest the root logger already has handlers, which is the same
    signal --log-config or a host program gives."""
    from fermata import main

    fermata_logger = logging.getLogger("fermata")
    assert logging.getLogger().handlers
    monkeypatch.setattr(fermata_logger, "handlers", [])

    main.configure_logging()

    assert fermata_logger.handlers == []
    assert fermata_logger.propagate is True
