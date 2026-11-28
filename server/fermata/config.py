import ipaddress
import os
from pathlib import Path

LIBRARY_DIR = Path(os.environ.get("FERMATA_LIBRARY", "./library")).resolve()
CONFIG_DIR = Path(os.environ.get("FERMATA_CONFIG", "./config")).resolve()
WEB_DIST = os.environ.get("FERMATA_WEB_DIST", "")

# A MusicXML 4.0 schema to validate hand edits against (#188); empty skips it.
# Its xs:imports must resolve locally: the server won't fetch remote URLs.
MUSICXML_XSD = os.environ.get("FERMATA_MUSICXML_XSD", "")

CACHE_DIR = CONFIG_DIR / "cache"
DB_PATH = CONFIG_DIR / "fermata.db"

# Reverse-proxy authentication (#16), off while AUTH_HEADER is empty. With it
# set and no FERMATA_TRUSTED_PROXIES, every request fails closed.
AUTH_HEADER = os.environ.get("FERMATA_AUTH_HEADER", "").strip()
AUTH_TRUSTED_PROXIES_RAW = os.environ.get("FERMATA_TRUSTED_PROXIES", "")


def parse_trusted_proxies(raw: str) -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
    """Parse a comma/whitespace-separated list of IPs and CIDR ranges into
    networks; raises RuntimeError naming a bad token."""
    networks = []
    for token in raw.replace(",", " ").split():
        try:
            network = ipaddress.ip_network(token, strict=False)
        except ValueError as exc:
            raise RuntimeError(
                f"FERMATA_TRUSTED_PROXIES entry {token!r} is not a valid IP address or CIDR "
                "range. See docs/deployment.md's 'Reverse proxy authentication' section."
            ) from exc
        # "192.168.1.10/24" would silently trust the subnet when one proxy was meant.
        if "/" in token and network.network_address != ipaddress.ip_interface(token).ip:
            address = token.split("/")[0]
            whole = "/128" if network.version == 6 else "/32"
            raise RuntimeError(
                f"FERMATA_TRUSTED_PROXIES entry {token!r} has host bits set. For just that "
                f"proxy write {address} or {address}{whole}; for the whole range write "
                f"{network.with_prefixlen}. See docs/deployment.md's 'Reverse proxy "
                "authentication' section."
            )
        networks.append(network)
    return networks


# Parsed from main.py's lifespan, not at import, where an error would read only
# "Error loading ASGI app".
AUTH_TRUSTED_NETWORKS: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []


def load_auth_trusted_networks() -> None:
    """Parse FERMATA_TRUSTED_PROXIES into AUTH_TRUSTED_NETWORKS."""
    global AUTH_TRUSTED_NETWORKS
    AUTH_TRUSTED_NETWORKS = parse_trusted_proxies(AUTH_TRUSTED_PROXIES_RAW)


# The MCP server (#31), off unless FERMATA_MCP is true: it opens a second,
# unauthenticated listener. The settings below are inert while it is off.
MCP_ENABLED = os.environ.get("FERMATA_MCP", "").strip().lower() in {"1", "true", "yes", "on"}

# Loopback by default; publishing it means setting 0.0.0.0 and mapping the port.
MCP_HOST = os.environ.get("FERMATA_MCP_HOST", "127.0.0.1").strip() or "127.0.0.1"
MCP_PORT_RAW = os.environ.get("FERMATA_MCP_PORT", "8765")

# The MCP server calls the REST API over HTTP. The app can't know uvicorn's
# port; the default is the Dockerfile's.
MCP_API_URL = os.environ.get("FERMATA_MCP_API_URL", "http://127.0.0.1:8080").rstrip("/")

# Parsed by load_mcp_settings(), as AUTH_TRUSTED_NETWORKS is.
MCP_PORT = 0


def load_mcp_settings() -> None:
    """Parse FERMATA_MCP_PORT into MCP_PORT, even with the feature off; a bad
    value raises RuntimeError only when it is on."""
    global MCP_PORT
    try:
        port = int(MCP_PORT_RAW)
    except ValueError as exc:
        if not MCP_ENABLED:
            return
        raise RuntimeError(
            f"FERMATA_MCP_PORT is {MCP_PORT_RAW!r}, which is not a port number. See "
            "docs/deployment.md's 'The Model Context Protocol server' section."
        ) from exc
    if not 1 <= port <= 65535:
        if not MCP_ENABLED:
            return
        raise RuntimeError(
            f"FERMATA_MCP_PORT is {port}, which is not a port number between 1 and 65535. "
            "See docs/deployment.md's 'The Model Context Protocol server' section."
        )
    MCP_PORT = port


# File extensions the scanner picks up, mapped to the type the UI picks a viewer by.
FILE_TYPES = {
    ".pdf": "pdf",
    ".musicxml": "musicxml",
    ".mxl": "musicxml",
    ".gp": "gp",
    ".gp3": "gp",
    ".gp4": "gp",
    ".gp5": "gp",
    ".gpx": "gp",
}


def ensure_dirs() -> None:
    """Create the config folder; raise RuntimeError if the library folder is
    missing, which is usually a mount that didn't appear (#95)."""
    if not LIBRARY_DIR.is_dir():
        what = "is a file, not a folder" if LIBRARY_DIR.exists() else "is not there"
        raise RuntimeError(
            f"Fermata cannot start: its library folder {LIBRARY_DIR} {what}.\n"
            "\n"
            "Fermata will not create this folder, on purpose. A library folder that is "
            "missing is usually a mount that did not appear - a renamed host folder, a "
            "drive that did not come back, a container that started before its volume was "
            "ready. Creating an empty one in that situation would look like a library with "
            "nothing in it, and your index would be reconciled down to match.\n"
            "\n"
            "Check that the folder exists and is readable by the user Fermata runs as. In "
            "Docker that is the volume mapped to /data/library; see docs/deployment.md. "
            "Running from source, FERMATA_LIBRARY names it.\n"
            "\n"
            "Nothing has been changed. Your sheet music and your practice history are both "
            "as they were."
        )
    # RuntimeError, so main.py's lifespan says it in a sentence.
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise RuntimeError(
            f"Fermata cannot start: it cannot create its config folder {CONFIG_DIR} "
            f"or the cache inside it ({exc.strerror or exc}).\n"
            "\n"
            "Fermata needs write access to the config folder - it keeps your library "
            "index, your practice history and your settings there. Check that the folder "
            "is not mounted read-only, and that the user Fermata runs as can write to it. "
            "In Docker that is the volume mapped to /data/config; see docs/deployment.md. "
            "Running from source, FERMATA_CONFIG names it.\n"
            "\n"
            "Nothing has been changed. Your sheet music and your practice history are both "
            "as they were."
        ) from exc
