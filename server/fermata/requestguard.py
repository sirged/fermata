"""Refuses state-changing requests a browser says came from another site
(Sec-Fetch-Site, else Origin), and requests to a host name not allowed (DNS
rebinding). A request with neither header passes: this isn't authentication."""

import logging
import os
import socket
from ipaddress import ip_address
from urllib.parse import urlsplit

from starlette.datastructures import Headers
from starlette.responses import JSONResponse

from . import authproxy

log = logging.getLogger("fermata.requestguard")

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
_DEFAULT_PORTS = {"http": 80, "https": 443}

TRUSTED_ORIGINS_RAW = os.environ.get("FERMATA_TRUSTED_ORIGINS", "")
ALLOWED_HOSTS_RAW = os.environ.get("FERMATA_ALLOWED_HOSTS", "")

# Parsed by load_settings() from main.py's lifespan rather than here, so a typo
# is reported as a readable startup error instead of an import traceback.
TRUSTED_ORIGINS: frozenset[tuple[str, str, int]] = frozenset()
ALLOWED_HOSTS: tuple[str, ...] = ()
MACHINE_NAMES: frozenset[str] = frozenset()

# No public DNS name can end in these, so an attacker cannot rebind one.
_LAN_SUFFIXES = (".local", ".lan", ".home.arpa", ".internal", ".localhost")

CROSS_SITE_MESSAGE = (
    "Fermata refused this change because the browser says it came from another "
    "website. If you reach Fermata through an address it cannot see (some reverse "
    "proxies hide it), add that address to FERMATA_TRUSTED_ORIGINS - see "
    "docs/deployment.md."
)
HOST_MESSAGE = (
    "Fermata refused this request because it was addressed to a host name that is "
    "not in FERMATA_ALLOWED_HOSTS. To reach Fermata by this name, add it there - see "
    "docs/deployment.md."
)


def _origin(value: str | None) -> tuple[str, str, int] | None:
    """(scheme, host, port) for a serialised origin, or None if it is not one.
    `null` is None on purpose: the caller treats it as cross-site."""
    if not value:
        return None
    try:
        parts = urlsplit(value.strip())
        port = parts.port
    except ValueError:
        return None
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").rstrip(".")
    if scheme not in _DEFAULT_PORTS or not host or parts.path not in ("", "/"):
        return None
    if parts.query or parts.fragment or parts.username or parts.password:
        return None
    return scheme, host, port if port is not None else _DEFAULT_PORTS[scheme]


def _host_port(value: str | None, scheme: str) -> tuple[str, int] | None:
    """(host, port) for a Host-style `name[:port]`, defaulting the port by scheme."""
    # Anything URL-shaped is refused rather than parsed: "a@b" would otherwise
    # read as host b.
    if not value or any(c in value for c in "@/?#\\"):
        return None
    try:
        parts = urlsplit("//" + value.strip())
        port = parts.port
    except ValueError:
        return None
    host = (parts.hostname or "").rstrip(".")
    if not host:
        return None
    return host, port if port is not None else _DEFAULT_PORTS[scheme]


def _is_ip(name: str) -> bool:
    try:
        ip_address(name)
    except ValueError:
        return False
    return True


def parse_trusted_origins(raw: str) -> frozenset[tuple[str, str, int]]:
    origins = set()
    for token in raw.replace(",", " ").split():
        parsed = _origin(token)
        if parsed is None:
            raise RuntimeError(
                f"FERMATA_TRUSTED_ORIGINS entry {token!r} is not an origin. Write each one "
                "as the browser's address bar shows it, scheme and all, with no path - for "
                "example https://music.example.com or http://192.168.1.20:8080. See "
                "docs/deployment.md."
            )
        origins.add(parsed)
    return frozenset(origins)


def parse_allowed_hosts(raw: str) -> tuple[str, ...]:
    hosts = []
    for token in raw.replace(",", " ").split():
        parsed = _host_port(token.lstrip("."), "http")
        if parsed is None:
            raise RuntimeError(
                f"FERMATA_ALLOWED_HOSTS entry {token!r} is not a host name. Write just the "
                "name, such as music.example.com, or .example.com for that domain and every "
                "name under it. See docs/deployment.md."
            )
        name = parsed[0]
        hosts.append("." + name if token.startswith(".") else name)
    return tuple(hosts)


def machine_names() -> frozenset[str]:
    """This machine's host name, its FQDN and `<name>.local`, lower-cased."""
    names = set()
    for name in (socket.gethostname(), socket.getfqdn()):
        name = name.strip().rstrip(".").lower()
        if name:
            names.add(name)
            names.add(name.split(".")[0] + ".local")
    return frozenset(names)


def load_settings() -> None:
    """Parse both settings. Called once from main.py's lifespan."""
    global TRUSTED_ORIGINS, ALLOWED_HOSTS, MACHINE_NAMES
    TRUSTED_ORIGINS = parse_trusted_origins(TRUSTED_ORIGINS_RAW)
    ALLOWED_HOSTS = parse_allowed_hosts(ALLOWED_HOSTS_RAW)
    MACHINE_NAMES = machine_names()


def request_host(scope, headers: Headers) -> str | None:
    """The address the browser sent this request to. X-Forwarded-Host counts
    only from a FERMATA_TRUSTED_PROXIES peer; its last value is that proxy's."""
    client = scope.get("client")
    peer = client[0] if client else None
    forwarded = ",".join(headers.getlist("x-forwarded-host"))
    if forwarded and authproxy.is_trusted_proxy(peer):
        values = [v.strip() for v in forwarded.split(",") if v.strip()]
        if values:
            return values[-1]
    return headers.get("host")


def host_allowed(host: str | None) -> bool:
    """Whether a request addressed to `host` may be answered. An IP or localhost
    can't be rebound, so always passes; unset FERMATA_ALLOWED_HOSTS also allows
    machine, single-label and LAN-suffix names (a container can't see its host's)."""
    if not host:
        return True
    parsed = _host_port(host, "http")
    if parsed is None:
        return False
    name = parsed[0]
    if name == "localhost" or _is_ip(name):
        return True
    if not ALLOWED_HOSTS:
        return (
            "." not in name or name in MACHINE_NAMES or name.endswith(_LAN_SUFFIXES)
        )
    for entry in ALLOWED_HOSTS:
        if entry.startswith("."):
            if name == entry[1:] or name.endswith(entry):
                return True
        elif name == entry:
            return True
    return False


def is_cross_site(method: str, headers: Headers, host: str | None) -> bool:
    """Whether this is a state-changing request a browser sent from elsewhere."""
    if method.upper() in SAFE_METHODS:
        return False
    origin_header = headers.get("origin")
    origin = _origin(origin_header)
    if origin is not None and origin in TRUSTED_ORIGINS:
        return False
    site = headers.get("sec-fetch-site")
    if site is not None:
        # "none" is the person's own navigation; "same-site" is refused, since a
        # sibling subdomain is a different application that could be compromised.
        return site.strip().lower() not in ("same-origin", "none")
    if origin_header is None:
        return False
    if origin is None:
        return True
    target = _host_port(host, origin[0])
    return target != origin[1:]


# Set here because this runs outside serving.CacheControlMiddleware, and a
# kept refusal would outlast the setting that caused it.
_NOT_STORED = {"Cache-Control": "no-store"}


class RequestGuardMiddleware:
    """Pure ASGI, so a refusal never reads the request body it is refusing."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        host = request_host(scope, headers)
        method = scope["method"]
        path = scope.get("path", "")
        if not host_allowed(host):
            log.warning(
                "refused %s %s: host %r is not in FERMATA_ALLOWED_HOSTS; add it there to "
                "reach Fermata by that name", method, path, host
            )
            await JSONResponse(
                {"detail": HOST_MESSAGE}, status_code=403, headers=_NOT_STORED
            )(scope, receive, send)
            return
        if is_cross_site(method, headers, host):
            log.warning(
                "refused %s %s: cross-site request (Origin %r, Sec-Fetch-Site %r, host %r)",
                method, path, headers.get("origin"), headers.get("sec-fetch-site"), host,
            )
            await JSONResponse(
                {"detail": CROSS_SITE_MESSAGE}, status_code=403, headers=_NOT_STORED
            )(scope, receive, send)
            return
        await self.app(scope, receive, send)
