"""A real uvicorn over a real socket: with proxy headers on, a client-sent
X-Forwarded-For could forge a trusted peer, so only `--no-proxy-headers` may start."""

import http.client
import os
import socket
import subprocess
import sys
import time
from pathlib import Path


SERVER_ROOT = Path(__file__).resolve().parents[1]  # server/
STARTUP_TIMEOUT = 20.0


def _free_port() -> int:
    """An ephemeral TCP port: bind, read it back, release. Something else could
    take it before uvicorn does; accepted, as in web/playwright.config.js."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _get(port: int, path: str, headers: list[tuple[str, str]] | None = None):
    """A raw GET over http.client, whose `putheader` sends repeated headers as
    separate wire lines without collapsing them."""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.putrequest("GET", path, skip_accept_encoding=True)
        for name, value in headers or []:
            conn.putheader(name, value)
        conn.endheaders()
        resp = conn.getresponse()
        body = resp.read()
        return resp.status, body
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


def _spawn_uvicorn(tmp_path, port: int, extra_args: list[str], env_overrides: dict[str, str]):
    """Start `python -m uvicorn fermata.main:app` on a throwaway library and
    config under tmp_path."""
    library = tmp_path / "library"
    library.mkdir()
    config_dir = tmp_path / "config"
    env = dict(os.environ)
    env.pop("FORWARDED_ALLOW_IPS", None)  # keep the ambient environment out
    env.update({
        "FERMATA_LIBRARY": str(library),
        "FERMATA_CONFIG": str(config_dir),
        "PYTHONPATH": str(SERVER_ROOT),
    })
    env.update(env_overrides)
    return subprocess.Popen(
        [
            sys.executable, "-m", "uvicorn", "fermata.main:app",
            "--host", "127.0.0.1", "--port", str(port),
            *extra_args,
        ],
        cwd=str(SERVER_ROOT), env=env,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )


def _terminate(proc: subprocess.Popen) -> str:
    """Stop the process and return its output (the evidence for why it exited)."""
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
    try:
        return proc.stdout.read() or ""
    except Exception:
        return ""


def test_xff_forgery_does_not_bypass_auth_when_proxy_headers_are_off(tmp_path):
    """With `--no-proxy-headers`, a forged X-Forwarded-For naming a trusted
    address doesn't change the peer."""
    port = _free_port()
    proc = _spawn_uvicorn(
        tmp_path, port,
        extra_args=["--no-proxy-headers"],
        env_overrides={
            "FERMATA_AUTH_HEADER": "X-Remote-User",
            # Never this test's peer (it connects from loopback), so a 200
            # would mean uvicorn took the peer from X-Forwarded-For.
            "FERMATA_TRUSTED_PROXIES": "203.0.113.9/32",
        },
    )
    try:
        assert _wait_until_serving(port), (
            "server did not become healthy in time:\n" + _terminate(proc)
        )

        # Baseline: the header alone, from untrusted loopback, is refused.
        status, body = _get(port, "/api/me", headers=[("X-Remote-User", "eve")])
        assert status == 401, body

        # The forged X-Forwarded-For names the trusted address; still refused.
        status, body = _get(
            port, "/api/me",
            headers=[("X-Remote-User", "eve"), ("X-Forwarded-For", "203.0.113.9")],
        )
        assert status == 401, (
            f"XFF forgery bypassed reverse-proxy auth: got {status} {body!r} - "
            "uvicorn's own X-Forwarded-For handling is rewriting the peer address "
            "despite --no-proxy-headers"
        )
    finally:
        _terminate(proc)


def test_server_refuses_to_start_without_confirming_proxy_headers_off(tmp_path):
    """Without --no-proxy-headers and with auth on, the server refuses to start."""
    port = _free_port()
    proc = _spawn_uvicorn(
        tmp_path, port,
        extra_args=[],  # --no-proxy-headers deliberately omitted
        env_overrides={
            "FERMATA_AUTH_HEADER": "X-Remote-User",
            "FERMATA_TRUSTED_PROXIES": "203.0.113.9/32",
        },
    )
    try:
        became_healthy = _wait_until_serving(port, timeout=10.0)
        output = _terminate(proc)
        assert not became_healthy, (
            "server became healthy without --no-proxy-headers while reverse-proxy "
            "auth was on - the startup guard did not fire:\n" + output
        )
        assert "no-proxy-headers" in output, (
            "server exited, but not for the reason this test expects - full output:\n"
            + output
        )
    finally:
        _terminate(proc)
