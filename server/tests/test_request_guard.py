"""Cross-site request refusal and the host allowlist, through the real app. The test
that starts the lifespan sets the raw strings, since load_settings() overwrites them."""

import ipaddress
import sys

import pytest
from fastapi.testclient import TestClient

from fermata import config, library_ops, main, requestguard, scanner

EVIL = "http://evil.example"


@pytest.fixture
def library(app_env, tmp_path, monkeypatch):
    root = tmp_path / "library"
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", root)
    monkeypatch.setattr(scanner, "LIBRARY_DIR", root)
    return root


@pytest.fixture
def scans(monkeypatch):
    """Records scan requests instead of running them, so a refused POST /api/scan
    can be told apart from one that ran."""
    calls = []

    def _start(*args, **kwargs):
        calls.append(args)
        return True

    monkeypatch.setattr(scanner, "start_scan", _start)
    return calls


def _client(peer=("testclient", 50000)):
    return TestClient(main.app, client=peer)


def _upload(client, content: bytes, headers=None, replace=True):
    return client.post(
        f"/api/upload?folder=Inbox&replace={'true' if replace else 'false'}",
        files={"file": ("study.gp", content, "application/octet-stream")},
        headers=headers or {},
    )


@pytest.fixture
def stored(library, scans):
    path = library / "Inbox" / "study.gp"
    path.parent.mkdir()
    path.write_bytes(b"the original bytes")
    return path


# --- cross-site requests are refused -----------------------------------------


@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": EVIL},
        {"Origin": EVIL, "Sec-Fetch-Site": "cross-site"},
        {"Sec-Fetch-Site": "cross-site"},
        # A sibling subdomain is a different application.
        {"Origin": "http://other.testserver", "Sec-Fetch-Site": "same-site"},
        # Sandboxed frames send a literal "null", which a forged request can choose.
        {"Origin": "null"},
        # Same host name, different port: a different origin.
        {"Origin": "http://testserver:8081"},
    ],
)
def test_a_cross_site_replace_upload_is_refused_and_the_file_is_untouched(stored, scans, headers):
    res = _upload(_client(), b"bytes from another site", headers)

    assert res.status_code == 403
    assert res.headers["content-type"] == "application/json"
    assert "another website" in res.json()["detail"]
    assert stored.read_bytes() == b"the original bytes"
    assert scans == []


@pytest.mark.parametrize(
    "method, path",
    [
        ("POST", "/api/scan"),
        ("POST", "/api/import?dry_run=false"),
        ("POST", "/api/scores/1/move"),
        ("PATCH", "/api/scores/1"),
        ("PUT", "/api/settings"),
        ("DELETE", "/api/scores/1"),
        # Not an API route, and still refused.
        ("POST", "/library"),
    ],
)
def test_every_unsafe_method_is_refused_cross_site(library, scans, method, path):
    res = _client().request(method, path, headers={"Origin": EVIL})

    assert res.status_code == 403
    assert scans == []


def test_reading_is_not_refused_cross_site(library):
    # Reads are left to the browser's same-origin policy.
    res = _client().get("/api/scores", headers={"Origin": EVIL, "Sec-Fetch-Site": "cross-site"})

    assert res.status_code == 200


# --- the app's own pages, and non-browser clients, still work ----------------


@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "http://testserver"},
        {"Origin": "http://TestServer"},
        {"Origin": "http://testserver", "Sec-Fetch-Site": "same-origin"},
        # Sec-Fetch-Site wins over Origin, which keeps a Host-rewriting proxy
        # working over HTTPS.
        {"Origin": "https://music.example.com", "Sec-Fetch-Site": "same-origin"},
        # Typed into the address bar or opened from a bookmark.
        {"Sec-Fetch-Site": "none"},
        # The default port is implied by the scheme on both sides.
        {"Origin": "http://testserver:80"},
    ],
)
def test_a_same_origin_replace_upload_goes_through(stored, scans, headers):
    res = _upload(_client(), b"new bytes", headers)

    assert res.status_code == 200, res.text
    assert stored.read_bytes() == b"new bytes"
    assert scans, "the upload did not start its scan"


def test_a_request_with_no_origin_and_no_fetch_metadata_goes_through(stored, scans):
    """curl, scripts and the Model Context Protocol server send neither header."""
    res = _upload(_client(), b"from a script")

    assert res.status_code == 200, res.text
    assert stored.read_bytes() == b"from a script"
    assert _client().post("/api/scan").status_code == 200


def test_a_trusted_origin_may_send_changes(stored, scans, monkeypatch):
    monkeypatch.setattr(
        requestguard, "TRUSTED_ORIGINS", requestguard.parse_trusted_origins("http://evil.example/")
    )

    for headers in ({"Origin": EVIL}, {"Origin": EVIL, "Sec-Fetch-Site": "cross-site"}):
        res = _upload(_client(), b"allowed", headers)
        assert res.status_code == 200, res.text

    other = _upload(_client(), b"refused", {"Origin": "http://evil.example:8080"})
    assert other.status_code == 403


# --- behind a reverse proxy ---------------------------------------------------

PROXY = ("10.0.0.2", 40000)
PUBLIC = {"Host": "fermata:8080", "X-Forwarded-Host": "music.example.com"}


@pytest.fixture
def trusted_proxy(monkeypatch):
    monkeypatch.setattr(config, "AUTH_TRUSTED_NETWORKS", [ipaddress.ip_network("10.0.0.2/32")])
    # A public name has to be listed, as the deployment doc says.
    monkeypatch.setattr(requestguard, "ALLOWED_HOSTS", ("music.example.com",))


def test_behind_a_trusted_proxy_the_forwarded_host_is_compared(stored, scans, trusted_proxy):
    headers = {**PUBLIC, "Origin": "https://music.example.com"}

    res = _upload(_client(PROXY), b"via the proxy", headers)

    assert res.status_code == 200, res.text
    assert stored.read_bytes() == b"via the proxy"


def test_behind_a_trusted_proxy_a_different_origin_is_still_refused(stored, scans, trusted_proxy):
    res = _upload(_client(PROXY), b"forged", {**PUBLIC, "Origin": EVIL})

    assert res.status_code == 403
    assert stored.read_bytes() == b"the original bytes"


def test_the_last_forwarded_host_is_the_one_the_proxy_wrote(stored, scans, trusted_proxy):
    headers = {
        "Host": "fermata:8080",
        "X-Forwarded-Host": "evil.example, music.example.com",
        "Origin": EVIL,
    }

    assert _upload(_client(PROXY), b"forged", headers).status_code == 403


def test_a_forwarded_host_from_an_untrusted_peer_is_ignored(stored, scans, trusted_proxy):
    """Otherwise any client could name the host its own Origin is compared with."""
    headers = {"Host": "fermata:8080", "X-Forwarded-Host": "evil.example", "Origin": EVIL}

    res = _upload(_client(("192.168.1.50", 40000)), b"forged", headers)

    assert res.status_code == 403
    assert stored.read_bytes() == b"the original bytes"


# --- the host allowlist ------------------------------------------------------


@pytest.mark.parametrize(
    "host, allowed",
    [
        ("rebound.example:8080", False),
        ("stand.example.com", False),
        ("music-pc.example.org", True),
        ("music-pc.local:8080", True),
        ("nas:8080", True),
        ("stand.home.arpa", True),
        ("192.168.1.20:8080", True),
    ],
)
def test_unset_allows_only_lan_and_the_machines_own_names(library, monkeypatch, host, allowed):
    assert requestguard.ALLOWED_HOSTS == ()
    monkeypatch.setattr(requestguard, "MACHINE_NAMES", frozenset({"music-pc.example.org"}))

    res = _client().post("/api/scan/acknowledge", headers={"Host": host}, json={"token": "x"})

    assert (res.status_code != 403) == allowed, res.text


@pytest.mark.parametrize(
    "host, allowed",
    [
        ("music.example.com", True),
        ("MUSIC.example.com:8080", True),
        ("music.example.com.", True),
        ("lan.home.arpa", True),
        ("stand.lan.home.arpa", True),
        # A rebinding attack always carries the attacker's own name.
        ("rebound.example", False),
        ("example.com", False),
        ("music.example.com.evil.example", False),
        ("evil.example@music.example.com", False),
        # A literal address can't be rebound; the health check and the Model
        # Context Protocol server use one.
        ("192.168.1.20:8080", True),
        ("127.0.0.1:8080", True),
        ("[::1]:8080", True),
        ("localhost:8080", True),
    ],
)
def test_the_host_allowlist(library, monkeypatch, host, allowed):
    monkeypatch.setattr(
        requestguard,
        "ALLOWED_HOSTS",
        requestguard.parse_allowed_hosts("music.example.com, .lan.home.arpa"),
    )

    res = _client().get("/api/health", headers={"Host": host})

    assert res.status_code == (200 if allowed else 403), res.text
    if not allowed:
        assert "FERMATA_ALLOWED_HOSTS" in res.json()["detail"]


def test_the_host_allowlist_reads_the_forwarded_host_only_from_a_trusted_proxy(
    library, monkeypatch, trusted_proxy
):
    assert _client(PROXY).get("/api/health", headers=PUBLIC).status_code == 200
    # From anyone else the header is just text the client chose.
    untrusted = _client(("192.168.1.50", 40000)).get(
        "/api/health", headers={"Host": "rebound.example", "X-Forwarded-Host": "music.example.com"}
    )
    assert untrusted.status_code == 403


# --- settings ----------------------------------------------------------------


@pytest.mark.parametrize(
    "raw", ["music.example.com", "ftp://music.example.com", "https://music.example.com/app", "null"]
)
def test_a_trusted_origin_that_is_not_an_origin_is_a_startup_error(raw):
    with pytest.raises(RuntimeError, match="FERMATA_TRUSTED_ORIGINS"):
        requestguard.parse_trusted_origins(raw)


@pytest.mark.parametrize("raw", ["https://music.example.com", "music.example.com/app", "a@b"])
def test_an_allowed_host_that_is_not_a_host_name_is_a_startup_error(raw):
    with pytest.raises(RuntimeError, match="FERMATA_ALLOWED_HOSTS"):
        requestguard.parse_allowed_hosts(raw)


def test_the_settings_are_parsed_at_startup(app_env, monkeypatch):
    monkeypatch.setattr(main.scanner, "start_scan", lambda: False)
    monkeypatch.setattr(sys, "argv", ["uvicorn", "fermata.main:app", "--no-proxy-headers"])
    # Through monkeypatch so the startup can't leak parsed values into later tests.
    monkeypatch.setattr(requestguard, "TRUSTED_ORIGINS", requestguard.TRUSTED_ORIGINS)
    monkeypatch.setattr(requestguard, "ALLOWED_HOSTS", requestguard.ALLOWED_HOSTS)
    monkeypatch.setattr(requestguard, "TRUSTED_ORIGINS_RAW", "music.example.com")

    with pytest.raises(RuntimeError, match="music.example.com"):
        with TestClient(main.app):
            pass

    monkeypatch.setattr(requestguard, "TRUSTED_ORIGINS_RAW", "https://music.example.com")
    monkeypatch.setattr(requestguard, "ALLOWED_HOSTS_RAW", "music.example.com")
    with TestClient(main.app) as client:
        assert requestguard.TRUSTED_ORIGINS == {("https", "music.example.com", 443)}
        assert requestguard.ALLOWED_HOSTS == ("music.example.com",)
        assert client.get("/api/health", headers={"Host": "rebound.example"}).status_code == 403
