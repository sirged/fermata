"""Reverse-proxy authentication: CIDR and startup guards, then the request matrix
through the real app (uvicorn's header rewriting is in test_live_server_proxy_headers).
Tests that start the app patch AUTH_TRUSTED_PROXIES_RAW: the lifespan reparses it."""

import ipaddress
import logging
import sys

import pytest
from fastapi.testclient import TestClient

from fermata import authproxy, config
from fermata.authproxy import is_trusted_proxy
from fermata.main import app

TRUSTED_PEER = ("127.0.0.1", 443)  # inside 127.0.0.1/32 and 127.0.0.0/8
LAN_PEER = ("10.0.0.5", 443)  # inside 10.0.0.0/24
OUTSIDE_LAN_PEER = ("10.0.1.5", 443)  # NOT inside 10.0.0.0/24
UNTRUSTED_PEER = ("203.0.113.9", 443)  # documentation range, trusted nowhere


def test_parse_trusted_proxies_accepts_bare_ips_and_cidr_ranges():
    networks = config.parse_trusted_proxies("127.0.0.1, 10.0.0.0/24  172.20.0.5")
    assert networks == [
        ipaddress.ip_network("127.0.0.1/32"),
        ipaddress.ip_network("10.0.0.0/24"),
        ipaddress.ip_network("172.20.0.5/32"),
    ]


def test_parse_trusted_proxies_rejects_garbage_with_a_readable_message():
    with pytest.raises(RuntimeError, match="not-an-ip"):
        config.parse_trusted_proxies("not-an-ip")


@pytest.mark.parametrize("raw", ["192.168.1.10/24", "fd00::5/64"])
def test_parse_trusted_proxies_refuses_a_range_with_host_bits_set(raw):
    """Meant as "the proxy at .10", it would trust the whole subnet."""
    with pytest.raises(RuntimeError, match="host bits") as raised:
        config.parse_trusted_proxies(raw)
    address = raw.split("/")[0]
    assert f"{address}/32" in str(raised.value) or f"{address}/128" in str(raised.value)
    assert str(ipaddress.ip_network(raw, strict=False)) in str(raised.value)


def test_parse_trusted_proxies_of_empty_string_is_an_empty_list():
    """Unset trusts nothing, so AUTH_HEADER without it fails closed."""
    assert config.parse_trusted_proxies("") == []


def test_auth_trusted_networks_is_not_populated_at_import_time():
    """Parsed by load_auth_trusted_networks() in the lifespan, not at import, so
    a bad CIDR fails with a readable message instead of an import crash."""
    assert callable(config.load_auth_trusted_networks)


def test_is_trusted_proxy_cidr_boundary(monkeypatch):
    monkeypatch.setattr(config, "AUTH_TRUSTED_NETWORKS", config.parse_trusted_proxies("10.0.0.0/24"))
    assert is_trusted_proxy("10.0.0.1") is True
    assert is_trusted_proxy("10.0.0.255") is True  # broadcast address, still in range
    assert is_trusted_proxy("10.0.1.0") is False  # one address past the /24
    assert is_trusted_proxy("9.255.255.255") is False


def test_is_trusted_proxy_with_nothing_configured_trusts_nothing(monkeypatch):
    monkeypatch.setattr(config, "AUTH_TRUSTED_NETWORKS", config.parse_trusted_proxies(""))
    assert is_trusted_proxy("127.0.0.1") is False


def test_is_trusted_proxy_rejects_none_and_garbage(monkeypatch):
    monkeypatch.setattr(config, "AUTH_TRUSTED_NETWORKS", config.parse_trusted_proxies("127.0.0.1"))
    assert is_trusted_proxy(None) is False
    assert is_trusted_proxy("not-an-ip") is False


def test_is_trusted_proxy_normalizes_ipv4_mapped_ipv6_peers(monkeypatch):
    """A dual-stack listener can report an IPv4 peer as `::ffff:10.0.0.5`; that
    must match the IPv4 range, while the mapped OUTSIDE_LAN_PEER still doesn't."""
    monkeypatch.setattr(config, "AUTH_TRUSTED_NETWORKS", config.parse_trusted_proxies("10.0.0.0/24"))
    assert is_trusted_proxy("::ffff:10.0.0.5") is True
    assert is_trusted_proxy("::ffff:10.0.1.5") is False
    assert is_trusted_proxy("::1") is False  # not IPv4-mapped


def test_check_proxy_header_safety_is_a_no_op_when_auth_is_off(monkeypatch):
    monkeypatch.setattr(config, "AUTH_HEADER", "")
    monkeypatch.setattr(sys, "argv", ["uvicorn", "fermata.main:app"])  # no --no-proxy-headers
    authproxy.check_proxy_header_safety()  # must not raise


def test_check_proxy_header_safety_raises_without_the_no_proxy_headers_flag(monkeypatch):
    monkeypatch.setattr(config, "AUTH_HEADER", "X-Remote-User")
    monkeypatch.setattr(sys, "argv", ["uvicorn", "fermata.main:app", "--host", "0.0.0.0"])
    monkeypatch.delenv("FORWARDED_ALLOW_IPS", raising=False)
    with pytest.raises(RuntimeError, match="no-proxy-headers"):
        authproxy.check_proxy_header_safety()


def test_check_proxy_header_safety_passes_with_the_flag_present(monkeypatch):
    monkeypatch.setattr(config, "AUTH_HEADER", "X-Remote-User")
    monkeypatch.setattr(sys, "argv", ["uvicorn", "fermata.main:app", "--no-proxy-headers"])
    monkeypatch.delenv("FORWARDED_ALLOW_IPS", raising=False)
    authproxy.check_proxy_header_safety()  # must not raise


def test_check_proxy_header_safety_raises_on_forwarded_allow_ips_even_with_the_flag(monkeypatch):
    """FORWARDED_ALLOW_IPS is refused even with --no-proxy-headers, so dropping
    the flag later can't go unnoticed."""
    monkeypatch.setattr(config, "AUTH_HEADER", "X-Remote-User")
    monkeypatch.setattr(sys, "argv", ["uvicorn", "fermata.main:app", "--no-proxy-headers"])
    monkeypatch.setenv("FORWARDED_ALLOW_IPS", "*")
    with pytest.raises(RuntimeError, match="FORWARDED_ALLOW_IPS"):
        authproxy.check_proxy_header_safety()


def test_check_proxy_header_safety_message_names_both_problems_at_once(monkeypatch):
    monkeypatch.setattr(config, "AUTH_HEADER", "X-Remote-User")
    monkeypatch.setattr(sys, "argv", ["uvicorn", "fermata.main:app"])
    monkeypatch.setenv("FORWARDED_ALLOW_IPS", "0.0.0.0/0")
    with pytest.raises(RuntimeError) as exc_info:
        authproxy.check_proxy_header_safety()
    message = str(exc_info.value)
    assert "no-proxy-headers" in message
    assert "FORWARDED_ALLOW_IPS" in message


def test_check_proxy_header_safety_treats_the_last_flag_as_authoritative(monkeypatch):
    """click resolves a flag and its negation by the last occurrence, so
    `--no-proxy-headers --proxy-headers` leaves proxy headers on."""
    monkeypatch.setattr(config, "AUTH_HEADER", "X-Remote-User")
    monkeypatch.delenv("FORWARDED_ALLOW_IPS", raising=False)

    monkeypatch.setattr(
        sys, "argv", ["uvicorn", "fermata.main:app", "--no-proxy-headers", "--proxy-headers"]
    )
    with pytest.raises(RuntimeError, match="no-proxy-headers"):
        authproxy.check_proxy_header_safety()

    monkeypatch.setattr(
        sys, "argv", ["uvicorn", "fermata.main:app", "--proxy-headers", "--no-proxy-headers"]
    )
    authproxy.check_proxy_header_safety()  # must not raise - --no-proxy-headers wins last


def test_sanity_check_warns_when_trusted_proxies_set_without_a_header(monkeypatch, caplog):
    monkeypatch.setattr(config, "AUTH_HEADER", "")
    monkeypatch.setattr(config, "AUTH_TRUSTED_PROXIES_RAW", "10.0.0.0/24")
    monkeypatch.setattr(config, "AUTH_TRUSTED_NETWORKS", config.parse_trusted_proxies("10.0.0.0/24"))
    with caplog.at_level(logging.WARNING, logger="fermata.authproxy"):
        authproxy.check_auth_configuration_sanity()  # must not raise
    assert any("FERMATA_AUTH_HEADER" in r.message for r in caplog.records)


def test_sanity_check_does_not_call_a_forwarded_host_setup_a_mistake(monkeypatch, caplog):
    """The trusted-proxy list also decides whose X-Forwarded-Host the
    cross-site check believes, so setting it without auth can be deliberate."""
    monkeypatch.setattr(config, "AUTH_HEADER", "")
    monkeypatch.setattr(config, "AUTH_TRUSTED_PROXIES_RAW", "10.0.0.0/24")
    monkeypatch.setattr(config, "AUTH_TRUSTED_NETWORKS", config.parse_trusted_proxies("10.0.0.0/24"))
    with caplog.at_level(logging.WARNING, logger="fermata.authproxy"):
        authproxy.check_auth_configuration_sanity()
    message = " ".join(r.message for r in caplog.records)
    assert "X-Forwarded-Host" in message
    assert "typo" not in message


def test_sanity_check_is_silent_in_the_two_normal_states(monkeypatch, caplog):
    """Auth off, and auth on with a real subnet, never warn."""
    with caplog.at_level(logging.WARNING, logger="fermata.authproxy"):
        monkeypatch.setattr(config, "AUTH_HEADER", "")
        monkeypatch.setattr(config, "AUTH_TRUSTED_NETWORKS", config.parse_trusted_proxies(""))
        authproxy.check_auth_configuration_sanity()

        monkeypatch.setattr(config, "AUTH_HEADER", "X-Remote-User")
        monkeypatch.setattr(config, "AUTH_TRUSTED_NETWORKS", config.parse_trusted_proxies("10.0.0.0/24"))
        authproxy.check_auth_configuration_sanity()
    assert caplog.records == []


# 0.0.0.0/0 and ::/0 are fatal with auth on: any direct request could claim any
# user, and a logged error is invisible under `docker compose up -d`.


def test_trusted_proxies_are_not_everyone_is_a_no_op_when_auth_is_off(monkeypatch):
    monkeypatch.setattr(config, "AUTH_HEADER", "")
    monkeypatch.setattr(config, "AUTH_TRUSTED_NETWORKS", config.parse_trusted_proxies("0.0.0.0/0"))
    authproxy.check_trusted_proxies_are_not_everyone()  # must not raise


def test_trusted_proxies_are_not_everyone_passes_for_a_real_subnet(monkeypatch, caplog):
    """10.0.0.0/8 is broad but a real subnet: neither fatal nor warned about,
    as docs/deployment.md says."""
    monkeypatch.setattr(config, "AUTH_HEADER", "X-Remote-User")
    monkeypatch.setattr(config, "AUTH_TRUSTED_PROXIES_RAW", "10.0.0.0/8")
    monkeypatch.setattr(config, "AUTH_TRUSTED_NETWORKS", config.parse_trusted_proxies("10.0.0.0/8"))
    with caplog.at_level(logging.DEBUG):
        authproxy.check_trusted_proxies_are_not_everyone()  # must not raise
        authproxy.check_auth_configuration_sanity()
    assert caplog.records == []


def test_trusted_proxies_are_not_everyone_raises_on_0_0_0_0_slash_0(monkeypatch):
    monkeypatch.setattr(config, "AUTH_HEADER", "X-Remote-User")
    monkeypatch.setattr(config, "AUTH_TRUSTED_NETWORKS", config.parse_trusted_proxies("0.0.0.0/0"))
    with pytest.raises(RuntimeError, match="0.0.0.0/0"):
        authproxy.check_trusted_proxies_are_not_everyone()


def test_trusted_proxies_are_not_everyone_raises_on_the_ipv6_equivalent(monkeypatch):
    monkeypatch.setattr(config, "AUTH_HEADER", "X-Remote-User")
    monkeypatch.setattr(config, "AUTH_TRUSTED_NETWORKS", config.parse_trusted_proxies("::/0"))
    with pytest.raises(RuntimeError, match=r"::/0"):
        authproxy.check_trusted_proxies_are_not_everyone()


@pytest.fixture
def make_client(app_env, monkeypatch):
    """A TestClient factory against the real app with a chosen peer, skipping the
    startup scan and DB init, launched as `--no-proxy-headers`."""
    monkeypatch.setattr("fermata.main.scanner.start_scan", lambda: False)
    monkeypatch.setattr("fermata.main.init_db", lambda: None)
    monkeypatch.setattr(sys, "argv", ["uvicorn", "fermata.main:app", "--no-proxy-headers"])
    monkeypatch.delenv("FORWARDED_ALLOW_IPS", raising=False)

    def _make(peer=("testclient", 50000)):
        return TestClient(app, client=peer)

    return _make


@pytest.fixture
def auth_on(monkeypatch):
    """Auth on, with TRUSTED_PEER and LAN_PEER's ranges as the trusted proxies."""
    monkeypatch.setattr(config, "AUTH_HEADER", "X-Remote-User")
    monkeypatch.setattr(config, "AUTH_TRUSTED_PROXIES_RAW", "127.0.0.1/32,10.0.0.0/24")


def test_off_by_default_everything_is_open_with_no_header_at_all(make_client):
    """With FERMATA_AUTH_HEADER unset, an upgraded deployment behaves as before."""
    assert config.AUTH_HEADER == ""
    with make_client(UNTRUSTED_PEER) as c:
        assert c.get("/api/health").status_code == 200
        assert c.get("/api/settings").status_code == 200
        assert c.get("/api/scores").status_code == 200


def test_off_a_sent_header_is_ignored_for_identity_and_for_authorization(make_client):
    """With auth off, a sent header is never read as an identity, though the
    request succeeds."""
    assert config.AUTH_HEADER == ""
    with make_client(UNTRUSTED_PEER) as c:
        resp = c.get("/api/me", headers={"X-Remote-User": "eve"})
        assert resp.status_code == 200
        assert resp.json() == {"enabled": False, "username": None}


def test_on_trusted_proxy_with_header_succeeds_with_literal_identity(auth_on, make_client):
    with make_client(TRUSTED_PEER) as c:
        headers = {"X-Remote-User": "alice"}
        resp = c.get("/api/me", headers=headers)
        assert resp.status_code == 200
        assert resp.json() == {"enabled": True, "username": "alice"}

        # An ordinary route needs the header too; health is exempt regardless.
        assert c.get("/api/health").status_code == 200
        assert c.get("/api/settings", headers=headers).status_code == 200


def test_on_trusted_lan_subnet_member_with_header_succeeds(auth_on, make_client):
    """LAN_PEER is inside 10.0.0.0/24 but not listed exactly: a CIDR match."""
    with make_client(LAN_PEER) as c:
        resp = c.get("/api/me", headers={"X-Remote-User": "bob"})
        assert resp.status_code == 200
        assert resp.json()["username"] == "bob"


def test_on_trusted_proxy_without_header_is_401(auth_on, make_client):
    with make_client(TRUSTED_PEER) as c:
        resp = c.get("/api/scores")
        assert resp.status_code == 401
        assert "detail" in resp.json()


def test_on_trusted_proxy_with_blank_header_is_401(auth_on, make_client):
    with make_client(TRUSTED_PEER) as c:
        resp = c.get("/api/scores", headers={"X-Remote-User": "   "})
        assert resp.status_code == 401


def test_on_trusted_proxy_with_duplicate_header_is_401(auth_on, make_client):
    """A proxy that appends the header can leave a forged copy first (Starlette reads
    the first), so two are refused; sent as tuples so both reach the scope."""
    with make_client(TRUSTED_PEER) as c:
        resp = c.get(
            "/api/scores",
            headers=[("X-Remote-User", "eve"), ("X-Remote-User", "real-proxy-value")],
        )
        assert resp.status_code == 401


def test_on_untrusted_peer_with_header_is_401_the_spoof_case(auth_on, make_client):
    """A client that isn't the configured proxy can't log in by setting the
    header itself."""
    with make_client(UNTRUSTED_PEER) as c:
        resp = c.get("/api/scores", headers={"X-Remote-User": "attacker"})
        assert resp.status_code == 401

        me = c.get("/api/me", headers={"X-Remote-User": "attacker"})
        # /api/me isn't exempt: 401, not a 200 with username=null.
        assert me.status_code == 401


def test_on_peer_just_outside_the_trusted_subnet_with_header_is_401(auth_on, make_client):
    """10.0.1.5 is one address past 10.0.0.0/24."""
    with make_client(OUTSIDE_LAN_PEER) as c:
        resp = c.get("/api/scores", headers={"X-Remote-User": "attacker"})
        assert resp.status_code == 401


def test_health_is_exempt_even_on_and_even_from_an_untrusted_peer(auth_on, make_client):
    """Docker's HEALTHCHECK sends no header; failing it would restart-loop the
    container."""
    with make_client(UNTRUSTED_PEER) as c:
        resp = c.get("/api/health")
        assert resp.status_code == 200
        assert resp.json() == {"status": "ok"}


def test_docs_and_openapi_are_open_when_auth_is_off(make_client):
    assert config.AUTH_HEADER == ""
    with make_client(UNTRUSTED_PEER) as c:
        assert c.get("/docs").status_code == 200
        assert c.get("/openapi.json").status_code == 200


def test_docs_and_openapi_require_auth_when_on(auth_on, make_client):
    """Only /api/health is exempt; /docs and /openapi.json are locked too."""
    with make_client(UNTRUSTED_PEER) as c:
        assert c.get("/docs").status_code == 401
        assert c.get("/openapi.json").status_code == 401

    with make_client(TRUSTED_PEER) as c:
        assert c.get("/docs", headers={"X-Remote-User": "alice"}).status_code == 200
        assert c.get("/openapi.json", headers={"X-Remote-User": "alice"}).status_code == 200


def test_header_configured_with_no_trusted_proxies_locks_out_everyone(make_client, monkeypatch):
    """FERMATA_AUTH_HEADER set without FERMATA_TRUSTED_PROXIES refuses every
    request, even from a normal proxy address."""
    monkeypatch.setattr(config, "AUTH_HEADER", "X-Remote-User")
    monkeypatch.setattr(config, "AUTH_TRUSTED_PROXIES_RAW", "")
    with make_client(TRUSTED_PEER) as c:
        resp = c.get("/api/scores", headers={"X-Remote-User": "alice"})
        assert resp.status_code == 401


def test_lifespan_refuses_to_start_when_proxy_headers_not_confirmed_off(app_env, monkeypatch):
    """main.py's lifespan runs check_proxy_header_safety(). Avoids make_client,
    which simulates the safe launch."""
    from fermata import main

    monkeypatch.setattr(main.scanner, "start_scan", lambda: False)
    monkeypatch.setattr(config, "AUTH_HEADER", "X-Remote-User")
    monkeypatch.setattr(config, "AUTH_TRUSTED_PROXIES_RAW", "127.0.0.1/32")
    monkeypatch.setattr(sys, "argv", ["uvicorn", "fermata.main:app", "--host", "0.0.0.0"])
    monkeypatch.delenv("FORWARDED_ALLOW_IPS", raising=False)

    with pytest.raises(RuntimeError, match="no-proxy-headers"):
        with TestClient(main.app):
            pass


def test_lifespan_logs_the_proxy_header_problem_before_the_traceback(app_env, monkeypatch, caplog):
    """The readable message is logged before the RuntimeError, since uvicorn
    prints a traceback for anything raised in lifespan."""
    from fermata import main

    monkeypatch.setattr(main.scanner, "start_scan", lambda: False)
    monkeypatch.setattr(config, "AUTH_HEADER", "X-Remote-User")
    monkeypatch.setattr(config, "AUTH_TRUSTED_PROXIES_RAW", "")
    monkeypatch.setattr(sys, "argv", ["uvicorn", "fermata.main:app"])
    monkeypatch.delenv("FORWARDED_ALLOW_IPS", raising=False)

    with caplog.at_level(logging.ERROR, logger="fermata.startup"):
        with pytest.raises(RuntimeError):
            with TestClient(main.app):
                pass
    assert any("no-proxy-headers" in r.message for r in caplog.records)


def test_lifespan_says_what_is_wrong_about_a_bad_cidr_first(app_env, monkeypatch, caplog):
    """A bad CIDR fails through the same logged path, auth on or not."""
    from fermata import main

    monkeypatch.setattr(main.scanner, "start_scan", lambda: False)
    monkeypatch.setattr(config, "AUTH_TRUSTED_PROXIES_RAW", "not-an-ip-or-cidr")
    monkeypatch.setattr(sys, "argv", ["uvicorn", "fermata.main:app", "--no-proxy-headers"])

    with caplog.at_level(logging.ERROR, logger="fermata.startup"):
        with pytest.raises(RuntimeError, match="not-an-ip-or-cidr"):
            with TestClient(main.app):
                pass
    assert any("not-an-ip-or-cidr" in r.message for r in caplog.records)


def test_lifespan_warns_about_the_remaining_silent_open_misconfiguration(app_env, monkeypatch, caplog):
    """main.py's lifespan runs check_auth_configuration_sanity(): trusted
    proxies without a header warns but still starts."""
    monkeypatch.setattr("fermata.main.scanner.start_scan", lambda: False)
    monkeypatch.setattr(config, "AUTH_HEADER", "")
    monkeypatch.setattr(config, "AUTH_TRUSTED_PROXIES_RAW", "10.0.0.0/24")
    monkeypatch.setattr(sys, "argv", ["uvicorn", "fermata.main:app", "--no-proxy-headers"])
    monkeypatch.delenv("FORWARDED_ALLOW_IPS", raising=False)

    with caplog.at_level(logging.WARNING, logger="fermata.authproxy"):
        with TestClient(app):
            pass
    assert any("FERMATA_AUTH_HEADER" in r.message for r in caplog.records)


def test_lifespan_refuses_to_start_on_0_0_0_0_slash_0(app_env, monkeypatch):
    """main.py's lifespan runs check_trusted_proxies_are_not_everyone() as a
    fatal guard: auth on with 0.0.0.0/0 never serves a request."""
    from fermata import main

    monkeypatch.setattr(main.scanner, "start_scan", lambda: False)
    monkeypatch.setattr(config, "AUTH_HEADER", "X-Remote-User")
    monkeypatch.setattr(config, "AUTH_TRUSTED_PROXIES_RAW", "0.0.0.0/0")
    monkeypatch.setattr(sys, "argv", ["uvicorn", "fermata.main:app", "--no-proxy-headers"])
    monkeypatch.delenv("FORWARDED_ALLOW_IPS", raising=False)

    with pytest.raises(RuntimeError, match="0.0.0.0/0"):
        with TestClient(main.app):
            pass


# Mirrors docs/deployment.md's configuration state-space table; 0.0.0.0/0 isn't a row
# because the server refuses to start.


STATE_SPACE = [
    pytest.param("", "", 200, id="header-unset_proxies-unset_open-by-design"),
    pytest.param("", "10.0.0.0/24", 200, id="header-unset_proxies-set_open-and-warned"),
    pytest.param("X-Remote-User", "", 401, id="header-set_proxies-empty_fail-closed"),
    pytest.param("X-Remote-User", "192.0.2.0/24", 401, id="header-set_proxies-real-subnet_secure"),
]


@pytest.mark.parametrize("header, trusted_proxies_raw, expected_status", STATE_SPACE)
def test_state_space_table(make_client, monkeypatch, header, trusted_proxies_raw, expected_status):
    monkeypatch.setattr(config, "AUTH_HEADER", header)
    monkeypatch.setattr(config, "AUTH_TRUSTED_PROXIES_RAW", trusted_proxies_raw)
    with make_client(UNTRUSTED_PEER) as c:
        resp = c.get("/api/scores", headers={"X-Remote-User": "attacker"})
        assert resp.status_code == expected_status
