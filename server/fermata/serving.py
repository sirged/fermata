"""How responses leave the server: compression, ETags, Cache-Control and
security headers. Fermata is often reached with nothing in front of it, so
nothing else does this (policy: docs/deployment.md)."""

import base64
import hashlib
import json
import mimetypes
import os
import re
import stat
import threading
import time
import zlib
from collections import OrderedDict
from email.utils import formatdate, parsedate
from typing import NamedTuple

import anyio
import anyio.to_thread
from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException
from starlette.responses import FileResponse, PlainTextResponse, Response, StreamingResponse
from starlette.staticfiles import StaticFiles

# The digest the scanner stores for a score, so a score file's ETag equals its
# row's hash whenever the row is up to date with the file.
from .scanner import hash_file

IMMUTABLE = "public, max-age=31536000, immutable"
REVALIDATE = "no-cache"
NO_STORE = "no-store"

COMPRESSIBLE_TYPES = frozenset({
    "text/html",
    "text/css",
    "text/javascript",
    "application/javascript",
    "application/json",
    "application/manifest+json",
    "image/svg+xml",
    "text/xml",
    "application/xml",
    # Uncompressed MusicXML. A .mxl (application/vnd.recordare.musicxml) is a
    # zip already.
    "application/vnd.recordare.musicxml+xml",
    # Bare sfnt fonts. woff and woff2 are compressed already.
    "font/otf",
    "font/ttf",
    # An sf2's samples are raw PCM; gzip roughly halves the file.
    "audio/x-soundfont",
})

# Pinned: the guess comes from the host's mime.types or the Windows registry
# (which can call .js text/plain), and Python's table lacks fonts and sf2.
_MEDIA_TYPES = {
    ".js": "text/javascript",
    ".mjs": "text/javascript",
    ".css": "text/css",
    ".svg": "image/svg+xml",
    ".webmanifest": "application/manifest+json",
    ".otf": "font/otf",
    ".ttf": "font/ttf",
    ".woff2": "font/woff2",
    ".sf2": "audio/x-soundfont",
    # Vorbis samples, compressed already, so not the sf2 type.
    ".sf3": "application/octet-stream",
}

# The copies `npm run build` writes beside a build file (web/scripts/
# precompress.mjs), best first, and the manifest it writes at the build's top.
PRECOMPRESSED = (("br", ".br"), ("gzip", ".gz"))
MANIFEST = "precompressed.json"

# Below this an answer is sent as it is: gzip would save less than it costs.
MINIMUM_SIZE = 512
GZIP_LEVEL = 6

# Large chunks are compressed off the event loop so one big JSON answer does
# not stall every other request.
_THREAD_MINIMUM = 128 * 1024
_READ_SIZE = 256 * 1024


def register_media_types() -> None:
    for suffix, media_type in _MEDIA_TYPES.items():
        mimetypes.add_type(media_type, suffix)


def accepts(accept_encoding: str, coding: str) -> bool:
    weights = {}
    for item in accept_encoding.split(","):
        name, *params = item.split(";")
        weight = 1.0
        for param in params:
            key, _, value = param.partition("=")
            if key.strip().lower() == "q":
                try:
                    weight = float(value)
                except ValueError:
                    weight = 0.0
        weights[name.strip().lower()] = weight
    fallback = weights.get("*", 0.0)
    if coding == "gzip":
        fallback = weights.get("x-gzip", fallback)
    return weights.get(coding, fallback) > 0


def accepts_gzip(accept_encoding: str) -> bool:
    return accepts(accept_encoding, "gzip")


def is_compressible(headers: Headers) -> bool:
    if "content-encoding" in headers:
        return False
    return _media_type_of(headers.get("content-type", "")) in COMPRESSIBLE_TYPES


def _media_type_of(content_type: str | None) -> str:
    return (content_type or "").partition(";")[0].strip().lower()


def cache_policy(path: str, status: int, headers: Headers) -> str:
    # A cached error outlives whatever caused it, and a cached 401 or redirect
    # sends someone round in circles after the fault is fixed.
    if not (200 <= status < 300 or status == 304):
        return NO_STORE
    if path == "/api" or path.startswith("/api/"):
        return REVALIDATE if "etag" in headers else NO_STORE
    if path.startswith("/assets/"):
        return IMMUTABLE
    return REVALIDATE


async def server_error(request, exc) -> Response:
    """Starlette's 500 body, with the headers the middlewares can't add: its
    error layer sits outside them all."""
    return PlainTextResponse(
        "Internal Server Error", status_code=500,
        headers={"Cache-Control": NO_STORE, **SECURITY_HEADERS,
                 "Content-Security-Policy": DEFAULT_CSP},
    )


# --- security headers --------------------------------------------------------

SECURITY_HEADERS = {
    "x-frame-options": "DENY",
    "x-content-type-options": "nosniff",
    "referrer-policy": "no-referrer",
    "cross-origin-opener-policy": "same-origin",
    "cross-origin-resource-policy": "same-origin",
    "permissions-policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
}


def csp(script_src: str = "'self'", style_src: str = "'self' 'unsafe-inline'") -> str:
    # PDF.js and alphaTab start workers from blob: and same-origin URLs, and
    # alphaTab plays through a blob: audio element.
    return "; ".join((
        "default-src 'self'",
        f"script-src {script_src}",
        "worker-src 'self' blob:",
        f"style-src {style_src}",
        "img-src 'self' data: blob:",
        "font-src 'self' data:",
        "media-src 'self' blob:",
        "connect-src 'self' blob: data:",
        "object-src 'none'",
        "base-uri 'none'",
        "form-action 'self'",
        "frame-ancestors 'none'",
    ))


DEFAULT_CSP = csp()
_INLINE_SCRIPT = re.compile(r"<script\b(?![^>]*\bsrc\s*=)[^>]*>(.*?)</script>", re.S | re.I)


def inline_script_hashes(html: str) -> str:
    """CSP sources for each inline <script> in `html`."""
    return " ".join(
        "'sha256-" + base64.b64encode(hashlib.sha256(body.encode()).digest()).decode() + "'"
        for body in _INLINE_SCRIPT.findall(html)
    )


_shell_csp: tuple[tuple, str] = ((), DEFAULT_CSP)


def shell_csp(path, stat_result) -> str:
    """The app shell's CSP, read again when the file changes (a rebuild)."""
    global _shell_csp
    identity = (stat_result.st_ino, stat_result.st_size, stat_result.st_mtime_ns)
    known, policy = _shell_csp
    if known != identity:
        with open(path, encoding="utf-8") as shell:
            policy = csp(script_src=f"'self' {inline_script_hashes(shell.read())}".strip())
        _shell_csp = (identity, policy)
    return policy


class SecurityHeadersMiddleware:
    """Sets SECURITY_HEADERS and DEFAULT_CSP on every response that has not
    chosen its own."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in SECURITY_HEADERS.items():
                    headers.setdefault(name, value)
                headers.setdefault("content-security-policy", DEFAULT_CSP)
            await send(message)

        await self.app(scope, receive, send_with_headers)


# --- content hashes ----------------------------------------------------------


# Longer than any file system clock's tick; FAT's is two seconds.
_SETTLED_NS = 2_000_000_000


def _now_ns() -> int:
    return time.time_ns()


class _Hashed(NamedTuple):
    identity: tuple
    digest: str
    # When this server first saw the file with this identity.
    first_seen: int
    settled: bool


def _settled(now: int, ctime_ns: int, first_seen: int) -> bool:
    return now - ctime_ns > _SETTLED_NS or now - first_seen > _SETTLED_NS


class _ContentHashes:
    """Each file's content hash, keyed by inode, against its (size, mtime, ctime).
    A second write in the same clock tick keeps that identity, so a hash read
    within a tick of a change is re-read until the file has settled."""

    def __init__(self, capacity: int = 16384):
        self._capacity = capacity
        self._lock = threading.Lock()
        self._known: OrderedDict[object, _Hashed] = OrderedDict()

    def of(self, path, stat_result) -> str:
        # Some Windows file systems have no file index to report.
        key = (
            (stat_result.st_dev, stat_result.st_ino)
            if stat_result.st_ino
            else os.path.realpath(path)
        )
        identity = (stat_result.st_size, stat_result.st_mtime_ns, stat_result.st_ctime_ns)
        now = _now_ns()
        with self._lock:
            entry = self._known.get(key)
            if entry is not None and entry.identity == identity:
                self._known.move_to_end(key)
                if entry.settled:
                    return entry.digest
                first_seen = entry.first_seen
            else:
                first_seen = now
        digest = hash_file(path)
        settled = _settled(now, stat_result.st_ctime_ns, first_seen)
        with self._lock:
            self._known[key] = _Hashed(identity, digest, first_seen, settled)
            self._known.move_to_end(key)
            while len(self._known) > self._capacity:
                self._known.popitem(last=False)
        return digest


content_hashes = _ContentHashes()


# --- files -------------------------------------------------------------------


def etag_matches(if_none_match: str | None, etag: str) -> bool:
    return if_none_match is not None and _etag_matches(if_none_match, etag)


def _etag_matches(if_none_match: str, etag: str) -> bool:
    # If-None-Match compares weakly: W/"x" and "x" are the same tag to it.
    if if_none_match.strip() == "*":
        return True
    tag = etag.removeprefix("W/")
    return any(t.strip().removeprefix("W/") == tag for t in if_none_match.split(","))


def _is_not_modified(request: Headers, etag: str, last_modified: str | None) -> bool:
    if_none_match = request.get("if-none-match")
    if if_none_match is not None:
        return _etag_matches(if_none_match, etag)
    since = parsedate(request.get("if-modified-since", ""))
    modified = parsedate(last_modified or "")
    return since is not None and modified is not None and since >= modified


class BuildManifest:
    """What `npm run build` compressed: the SHA-1 of each file and its copies,
    matched by content so a file replaced since the build never gets an old copy."""

    def __init__(self, root):
        self.root = os.path.realpath(root)
        self.path = os.path.join(self.root, MANIFEST)
        self._lock = threading.Lock()
        self._loaded = (None, {})

    def _files(self) -> dict:
        # A read in the same tick as a rebuild names the old content; the
        # rebuilt file then just goes without its copy.
        try:
            found = os.stat(self.path)
        except OSError:
            return {}
        identity = (found.st_ino, found.st_size, found.st_mtime_ns, found.st_ctime_ns)
        with self._lock:
            loaded, files = self._loaded
        if loaded == identity:
            return files
        try:
            with open(self.path, encoding="utf-8") as manifest:
                files = json.load(manifest)["files"]
        except (OSError, ValueError, KeyError, TypeError):
            files = {}
        if not isinstance(files, dict):
            files = {}
        with self._lock:
            self._loaded = (identity, files)
        return files

    def copy_of(self, path, digest: str, accept_encoding: str):
        """The best accepted copy made from bytes with this digest, as
        (coding, (copy path, its stat)), or (None, None)."""
        name = os.path.realpath(path)
        entry = self._files().get(os.path.relpath(name, self.root).replace(os.sep, "/"))
        if not isinstance(entry, dict) or entry.get("sha1") != digest:
            return None, None
        for coding, suffix in PRECOMPRESSED:
            if not accepts(accept_encoding, coding):
                continue
            try:
                copy_stat = os.stat(name + suffix)
            except OSError:
                continue
            # Two builds' copies of one file can share a size, so only their
            # bytes tell which build left this one.
            if stat.S_ISREG(copy_stat.st_mode) and (
                content_hashes.of(name + suffix, copy_stat) == entry.get(suffix[1:])
            ):
                return coding, (name + suffix, copy_stat)
        return None, None

    def owns(self, path) -> bool:
        """Whether `path` is the manifest or one of the copies. Sent as a file,
        a copy would be labelled with its original's type and no encoding."""
        name = os.path.realpath(path)
        return name == self.path or any(
            name.endswith(suffix) and os.path.isfile(name.removesuffix(suffix))
            for _, suffix in PRECOMPRESSED
        )


class _FileResponse(FileResponse):
    def _should_use_range(self, http_if_range: str) -> bool:
        # By content only: a file replaced with cp -p keeps its date, and a
        # range of it would be spliced onto the old bytes.
        return http_if_range == self.headers.get("etag")


def file_response(
    path,
    scope,
    *,
    stat_result=None,
    media_type=None,
    filename=None,
    manifest: BuildManifest | None = None,
    status_code=200,
) -> Response:
    """The answer for a file: a precompressed copy (only via a build's
    `manifest`), gzip on the fly, the file as it is, or a 304. The first call
    reads the whole file for its hash, so run it in the thread pool."""
    if stat_result is None:
        stat_result = os.stat(path)
    if status_code != 200:
        return FileResponse(
            path, status_code=status_code, stat_result=stat_result,
            media_type=media_type, filename=filename,
        )
    request = Headers(scope=scope)
    plain_type = media_type or mimetypes.guess_type(filename or os.fspath(path))[0]
    compressible = _media_type_of(plain_type) in COMPRESSIBLE_TYPES
    digest = content_hashes.of(path, stat_result)

    coding = copy = None
    # A range counts the file's own bytes, and a HEAD describes them.
    if compressible and scope["method"] != "HEAD" and "range" not in request:
        accept = request.get("accept-encoding", "")
        if manifest is not None:
            coding, copy = manifest.copy_of(path, digest, accept)
        if coding is None and accepts(accept, "gzip") and stat_result.st_size >= MINIMUM_SIZE:
            coding = "gzip"
    if coding is None:
        etag = f'"{digest}"'
    elif copy is not None:
        etag = f'"{digest}-{coding}"'
    else:
        # Weak: these bytes depend on the zlib this server runs with.
        etag = f'W/"{digest}-gzip"'

    headers = {"etag": etag}
    if compressible:
        headers["vary"] = "Accept-Encoding"
    # Only on the file's own bytes: on a compressed answer, an If-Range by date
    # would splice the two.
    last_modified = formatdate(stat_result.st_mtime, usegmt=True) if coding is None else None
    if _is_not_modified(request, etag, last_modified):
        if last_modified is not None:
            headers["last-modified"] = last_modified
        return Response(status_code=304, headers=headers)

    if coding is not None:
        headers["content-encoding"] = coding
    source, source_stat = copy or (path, stat_result)
    response = _FileResponse(
        source, stat_result=source_stat, media_type=plain_type,
        filename=filename, headers=headers,
    )
    if coding is None:
        return response
    del response.headers["accept-ranges"]
    del response.headers["last-modified"]
    if copy is not None:
        return response
    # gzip made as the file is read: FileResponse's headers, but not its
    # length, which is the file's.
    del response.headers["content-length"]
    return StreamingResponse(_gzipped(path), headers=dict(response.headers))


async def _gzipped(path):
    compressor = zlib.compressobj(GZIP_LEVEL, zlib.DEFLATED, 16 + zlib.MAX_WBITS)
    async with await anyio.open_file(path, "rb") as file:
        while chunk := await file.read(_READ_SIZE):
            if body := await _deflate(compressor, chunk, zlib.Z_NO_FLUSH):
                yield body
    yield compressor.flush(zlib.Z_FINISH)


async def _deflate(compressor, chunk: bytes, mode: int) -> bytes:
    def run():
        return compressor.compress(chunk) + compressor.flush(mode)

    if len(chunk) >= _THREAD_MINIMUM:
        return await anyio.to_thread.run_sync(run)
    return run()


class _InThreadPool:
    """An answer worked out in the thread pool when it is sent."""

    def __init__(self, work):
        self.work = work

    async def __call__(self, scope, receive, send):
        response = await anyio.to_thread.run_sync(self.work)
        await response(scope, receive, send)


class BuildFiles(StaticFiles):
    """StaticFiles answered by file_response, so the build's compressed copies
    are used and its 304s carry the ETag and Vary of the 200 they stand for."""

    def __init__(self, *, manifest: BuildManifest, **kwargs):
        super().__init__(**kwargs)
        self.manifest = manifest

    def answer(self, full_path, stat_result, scope, status_code=200) -> Response:
        """The answer for a build file, worked out on the calling thread."""
        if self.manifest.owns(full_path):
            raise HTTPException(404)
        return file_response(
            full_path, scope, stat_result=stat_result, status_code=status_code,
            manifest=self.manifest,
        )

    def file_response(self, full_path, stat_result, scope, status_code=200):
        # StaticFiles calls this on the event loop.
        return _InThreadPool(lambda: self.answer(full_path, stat_result, scope, status_code))


# --- middleware --------------------------------------------------------------


class CacheControlMiddleware:
    """Gives every response a Cache-Control (see cache_policy) unless the route
    chose its own."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope["path"]

        async def send_with_policy(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                if "cache-control" not in headers:
                    headers["cache-control"] = cache_policy(path, message["status"], headers)
            await send(message)

        await self.app(scope, receive, send_with_policy)


class CompressionMiddleware:
    """gzip for in-memory answers of a COMPRESSIBLE_TYPES type. A strong ETag
    marks a file_response answer, which is left as it is."""

    def __init__(self, app, minimum_size: int = MINIMUM_SIZE, level: int = GZIP_LEVEL):
        self.app = app
        self.minimum_size = minimum_size
        self.level = level

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request = Headers(scope=scope)
        # A HEAD has no body to compress.
        wanted = scope["method"] != "HEAD" and accepts_gzip(request.get("accept-encoding", ""))
        await self.app(scope, receive, _Sender(send, wanted, self.minimum_size, self.level))


class _Sender:
    def __init__(self, send, wanted, minimum_size, level):
        self.send = send
        self.wanted = wanted
        self.minimum_size = minimum_size
        self.level = level
        # Held back until the body shows whether it is worth compressing.
        self.start = None
        self.buffer = bytearray()
        self.compressor = None
        self.passthrough = False

    async def __call__(self, message):
        kind = message["type"]
        if kind == "http.response.start":
            await self._on_start(message)
        elif self.passthrough or kind != "http.response.body":
            await self._flush_held()
            await self.send(message)
        elif self.compressor is not None:
            more = message.get("more_body", False)
            mode = zlib.Z_SYNC_FLUSH if more else zlib.Z_FINISH
            # A sync flush per chunk so a streamed answer arrives as it is sent.
            body = await _deflate(self.compressor, message.get("body", b""), mode)
            await self.send({"type": "http.response.body", "body": body, "more_body": more})
        else:
            await self._on_first_body(message)

    async def _on_start(self, message):
        headers = MutableHeaders(scope=message)
        # A strong ETag names these exact bytes; a weak one survives gzip.
        strong = not headers.get("etag", "W/").startswith("W/")
        if message["status"] != 200 or strong or not is_compressible(headers):
            self.passthrough = True
            await self.send(message)
            return
        headers.add_vary_header("Accept-Encoding")
        length = headers.get("content-length")
        if not self.wanted or (length is not None and int(length) < self.minimum_size):
            self.passthrough = True
            await self.send(message)
            return
        self.start = message

    async def _on_first_body(self, message):
        self.buffer += message.get("body", b"")
        more = message.get("more_body", False)
        if more and len(self.buffer) < self.minimum_size:
            return
        if len(self.buffer) < self.minimum_size:
            self.passthrough = True
            await self._flush_held(more_body=False)
            return
        headers = MutableHeaders(scope=self.start)
        headers["content-encoding"] = "gzip"
        del headers["content-length"]
        self.compressor = zlib.compressobj(self.level, zlib.DEFLATED, 16 + zlib.MAX_WBITS)
        mode = zlib.Z_SYNC_FLUSH if more else zlib.Z_FINISH
        body = await _deflate(self.compressor, bytes(self.buffer), mode)
        self.buffer = bytearray()
        if not more:
            headers["content-length"] = str(len(body))
        start, self.start = self.start, None
        await self.send(start)
        await self.send({"type": "http.response.body", "body": body, "more_body": more})

    async def _flush_held(self, more_body: bool = True):
        if self.start is None:
            return
        start, self.start = self.start, None
        await self.send(start)
        if self.buffer or not more_body:
            body, self.buffer = bytes(self.buffer), bytearray()
            await self.send({"type": "http.response.body", "body": body, "more_body": more_body})
