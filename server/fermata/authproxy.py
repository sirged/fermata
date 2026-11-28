"""Reverse-proxy authentication (#16; docs/deployment.md). The user header is
read only when config.AUTH_HEADER is set, the peer is a trusted proxy and it
appears once. Needs uvicorn's --no-proxy-headers, or the peer can be forged."""

import logging
import os
import sys
from ipaddress import IPv6Address, ip_address, ip_network

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from . import config

log = logging.getLogger("fermata.authproxy")

# For Docker's header-less HEALTHCHECK. Matched literally, so under uvicorn's
# `--root-path` it fails closed.
EXEMPT_PATHS = {"/api/health"}


def _normalize_peer(addr):
    """Unwrap an IPv4-mapped IPv6 address so it matches IPv4 networks."""
    if isinstance(addr, IPv6Address) and addr.ipv4_mapped is not None:
        return addr.ipv4_mapped
    return addr


def is_trusted_proxy(peer_ip: str | None) -> bool:
    """Whether `peer_ip` is inside one of config.AUTH_TRUSTED_NETWORKS."""
    if not peer_ip:
        return False
    try:
        addr = ip_address(peer_ip)
    except ValueError:
        return False
    addr = _normalize_peer(addr)
    return any(addr in network for network in config.AUTH_TRUSTED_NETWORKS)


# Never a real proxy's address, so with auth on this is fatal, not a warning.
_TRUST_EVERYONE_NETWORKS = {ip_network("0.0.0.0/0"), ip_network("::/0")}


def check_trusted_proxies_are_not_everyone() -> None:
    """Raise RuntimeError if auth is on and the trusted proxies include
    0.0.0.0/0 or ::/0."""
    if not config.AUTH_HEADER:
        return
    if any(net in _TRUST_EVERYONE_NETWORKS for net in config.AUTH_TRUSTED_NETWORKS):
        raise RuntimeError(
            f"Fermata cannot start: FERMATA_TRUSTED_PROXIES ({config.AUTH_TRUSTED_PROXIES_RAW!r}) "
            "includes 0.0.0.0/0 or ::/0, with reverse-proxy authentication turned on "
            f"(FERMATA_AUTH_HEADER={config.AUTH_HEADER!r}).\n\n"
            "This would trust EVERY direct request's header, from anywhere - the running "
            "server would authenticate any request as whatever username it claims and serve "
            "that identity at /api/me, which is worse than reverse-proxy auth being off "
            "entirely (off, at least, makes no authentication claim at all). No real proxy's "
            "own address is ever 0.0.0.0/0 or ::/0 - this is always a mistake, never an "
            "intentional choice, unlike a genuinely broad subnet.\n\n"
            "Name your actual proxy's address or subnet instead. See docs/deployment.md's "
            "'Reverse proxy authentication' section."
        )


def check_mcp_is_not_configured_behind_proxy_auth() -> None:
    """Raise RuntimeError if the MCP server and reverse-proxy auth are both on:
    it calls the API anonymously over loopback, so every tool would answer 401."""
    if not (config.MCP_ENABLED and config.AUTH_HEADER):
        return
    raise RuntimeError(
        "Fermata cannot start: FERMATA_MCP is on and FERMATA_AUTH_HEADER is set "
        f"({config.AUTH_HEADER!r}), and those two are not supported together in this "
        "release.\n"
        "\n"
        "The Model Context Protocol server reads this API as an anonymous client over "
        "loopback, so with reverse-proxy authentication on, every one of its tools would "
        "answer 401 while still advertising itself as working. Refusing to start says that "
        "now, out loud, instead of leaving you to discover it one empty tool call at a "
        "time.\n"
        "\n"
        "Turn one of them off: unset FERMATA_MCP to keep your login, or unset "
        "FERMATA_AUTH_HEADER to use the tools. See docs/deployment.md's 'The Model Context "
        "Protocol server' section.\n"
        "\n"
        "Nothing has been changed. Your sheet music and your practice history are both as "
        "they were."
    )


def check_auth_configuration_sanity() -> None:
    """Warn when trusted proxies are set without an auth header; never raises."""
    if config.AUTH_TRUSTED_NETWORKS and not config.AUTH_HEADER:
        # The list also decides whose X-Forwarded-Host requestguard believes.
        log.warning(
            "FERMATA_TRUSTED_PROXIES is set (%r) but FERMATA_AUTH_HEADER is not (or is "
            "empty), so reverse-proxy authentication is OFF and every request is served "
            "unauthenticated. If the list is there only so Fermata believes your proxy's "
            "X-Forwarded-Host, that is expected. If you meant to turn authentication on, "
            "check FERMATA_AUTH_HEADER's name - see docs/deployment.md's 'Reverse proxy "
            "authentication' section.",
            config.AUTH_TRUSTED_PROXIES_RAW,
        )


def _proxy_headers_confirmed_off() -> bool:
    """Whether sys.argv shows uvicorn's `--no-proxy-headers` (last flag wins, as
    in click). Under another process manager this can't confirm, so is False."""
    last_seen = None
    for arg in sys.argv:
        if arg in ("--no-proxy-headers", "--proxy-headers"):
            last_seen = arg
    return last_seen == "--no-proxy-headers"


def check_proxy_header_safety() -> None:
    """Raise RuntimeError if auth is on and uvicorn's proxy-header rewriting
    can't be confirmed off."""
    if not config.AUTH_HEADER:
        return
    problems = []
    if not _proxy_headers_confirmed_off():
        problems.append(
            "uvicorn's own X-Forwarded-For trust couldn't be confirmed off (no "
            "--no-proxy-headers seen on this process's own command line, which was: "
            f"{sys.argv!r}). Without it, uvicorn rewrites the request's peer address from "
            "a client-supplied X-Forwarded-For header BEFORE Fermata's own trusted-proxy "
            "check ever runs - which lets anyone who can reach Fermata at all impersonate "
            "your reverse proxy and forge the identity header this feature exists to "
            "protect, no matter how FERMATA_TRUSTED_PROXIES is set."
        )
    forwarded_allow_ips = os.environ.get("FORWARDED_ALLOW_IPS")
    if forwarded_allow_ips:
        problems.append(
            f"the FORWARDED_ALLOW_IPS environment variable is set (to {forwarded_allow_ips!r}) "
            "- this is the exact setting that widens which peer addresses uvicorn will "
            "rewrite scope[\"client\"] for from X-Forwarded-For, and it has no safe value "
            "while reverse-proxy authentication is on."
        )
    if problems:
        raise RuntimeError(
            "Fermata cannot start: FERMATA_AUTH_HEADER is set, turning on reverse-proxy "
            "authentication, but this process's own launch configuration makes that "
            "authentication forgeable.\n\n"
            + "\n\n".join(problems)
            + "\n\nStart uvicorn with --no-proxy-headers (the Dockerfile's CMD and README's "
            "own run command both already do this) and do not set FORWARDED_ALLOW_IPS. See "
            "docs/deployment.md's 'Reverse proxy authentication' section for why."
        )


def _unauthorized(reason: str) -> JSONResponse:
    # The same {"detail": ...} shape as FastAPI's HTTPException.
    return JSONResponse({"detail": reason}, status_code=401)


class RemoteUserAuthMiddleware(BaseHTTPMiddleware):
    """Authenticates every request from the proxy header; added in main.py."""

    async def dispatch(self, request: Request, call_next):
        # Off (the default): a complete no-op.
        if not config.AUTH_HEADER:
            request.state.fermata_username = None
            return await call_next(request)

        if request.url.path in EXEMPT_PATHS:
            request.state.fermata_username = None
            return await call_next(request)

        peer = request.client.host if request.client else None
        if not is_trusted_proxy(peer):
            log.warning(
                "rejected %s %s: request did not come from a trusted proxy (peer=%s) - "
                "see FERMATA_TRUSTED_PROXIES in docs/deployment.md",
                request.method, request.url.path, peer,
            )
            return _unauthorized(
                "this request did not come from a trusted reverse proxy - see "
                "docs/deployment.md's 'Reverse proxy authentication' section"
            )

        # Two copies is a proxy appending or a forgery; Headers.get() would
        # return the first, possibly the client's.
        values = request.headers.getlist(config.AUTH_HEADER)
        if len(values) > 1:
            log.warning(
                "rejected %s %s: %s header sent more than once (%d occurrences) - your "
                "proxy must REPLACE this header, never append to it",
                request.method, request.url.path, config.AUTH_HEADER, len(values),
            )
            return _unauthorized(
                f"the {config.AUTH_HEADER} header was sent more than once - your reverse "
                "proxy must replace it, not append to it"
            )

        username = (values[0] if values else "").strip()
        if not username:
            log.warning(
                "rejected %s %s: trusted proxy %s sent no %s header",
                request.method, request.url.path, peer, config.AUTH_HEADER,
            )
            return _unauthorized(
                f"missing the {config.AUTH_HEADER} header - your reverse proxy must set it "
                "on every request when reverse-proxy authentication is turned on"
            )

        request.state.fermata_username = username
        log.info(
            "authenticated %s %s as %r via proxy %s", request.method, request.url.path,
            username, peer,
        )
        return await call_next(request)
