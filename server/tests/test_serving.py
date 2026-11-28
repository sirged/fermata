"""Compression, validators and cache headers (serving.py), through the same
middleware stack main.py builds, over a throwaway build and library."""

import asyncio
import gzip
import hashlib
import io
import json
import mimetypes
import os
import re
import time
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
import starlette.responses
from fastapi import FastAPI
from fastapi.responses import JSONResponse, Response
from fastapi.testclient import TestClient

from fermata import api, config, db, library_ops, main, requestguard, scanner, serving, thumbs
from fermata.authproxy import RemoteUserAuthMiddleware
from fermata.routes import scores as score_routes
from fermata.requestguard import RequestGuardMiddleware

WEB = Path(__file__).resolve().parents[2] / "web"
GZIP = {"Accept-Encoding": "gzip, deflate, br"}

SHELL = "<!doctype html><title>shell</title><script>var look;</script>" + "<!-- padding -->" * 64
SCRIPT = "".join(f"export const value{i} = {i} * 2;\n" for i in range(8000))
STYLE = "".join(f".rule-{i} {{ color: #16130e; }}\n" for i in range(500))
MUSICXML = (
    '<?xml version="1.0"?><score-partwise version="4.0"><part id="P1">'
    + "<measure><note><pitch><step>C</step><octave>4</octave></pitch></note></measure>" * 200
    + "</part></score-partwise>"
)
PDF = b"%PDF-1.4\n" + os.urandom(200_000)
PNG = b"\x89PNG\r\n\x1a\n" + os.urandom(4_000)
WOFF2 = b"wOF2" + os.urandom(4_000)
# Repetitive like real sample data, so gzip has something to find.
SOUNDFONT = b"RIFF" + bytes(range(256)) * 64


@pytest.fixture
def dist(tmp_path):
    root = tmp_path / "dist"
    files = {
        "index.html": SHELL.encode(),
        "assets/index-abc123.js": SCRIPT.encode(),
        "assets/index-abc123.css": STYLE.encode(),
        "assets/figtree-def456.woff2": WOFF2,
        "font/Bravura.woff2": WOFF2,
        "font/Bravura.svg": ("<svg>" + "<glyph/>" * 200 + "</svg>").encode(),
        "soundfont/sonivox.sf2": SOUNDFONT,
        "soundfont/sonivox.sf3": SOUNDFONT,
        "icon-512.png": PNG,
        "sw.js": SCRIPT.encode(),
        "manifest.webmanifest": (WEB / "public" / "manifest.webmanifest").read_bytes(),
    }
    for rel, content in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(content)
    return root


@pytest.fixture
def library(app_env, tmp_path, monkeypatch):
    root = tmp_path / "library"
    # The file route reads the root through library_ops._library_dir(), the
    # thumbnail route through thumbs.CACHE_DIR, and the scan through scanner.
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", root)
    monkeypatch.setattr(scanner, "LIBRARY_DIR", root)
    monkeypatch.setattr(thumbs, "CACHE_DIR", tmp_path / "config" / "cache")
    return root


def _insert_score(library, rel: str, file_type: str, content: bytes) -> int:
    path = library / rel
    path.write_bytes(content)
    conn = db.connect()
    cur = conn.execute(
        """INSERT INTO scores(title, path, file_type, hash, size, mtime)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (
            rel.rsplit(".", 1)[0],
            rel,
            file_type,
            scanner.hash_file(path),
            len(content),
            path.stat().st_mtime,
        ),
    )
    conn.commit()
    return cur.lastrowid


def _mxl(xml: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("score.musicxml", xml)
    return buf.getvalue()


@pytest.fixture
def scores(library):
    """A PDF with a thumbnail, and a MusicXML file, as real score rows."""
    ids = {}
    for key, rel, file_type, content in (
        ("pdf", "Etude.pdf", "pdf", PDF),
        ("musicxml", "Study.musicxml", "musicxml", MUSICXML.encode()),
    ):
        ids[key] = _insert_score(library, rel, file_type, content)
        if file_type == "pdf":
            file_hash = scanner.hash_file(library / rel)
            thumbs.thumb_path(file_hash).parent.mkdir(parents=True, exist_ok=True)
            thumbs.thumb_path(file_hash).write_bytes(PNG)
    return ids


def _sha1(content: bytes) -> str:
    return hashlib.sha1(content).hexdigest()


@pytest.fixture(autouse=True)
def content_hashes(monkeypatch):
    """A fresh memory of file hashes for each test."""
    fresh = serving._ContentHashes()
    monkeypatch.setattr(serving, "content_hashes", fresh)
    return fresh


@pytest.fixture
def client(app_env, dist):
    app = FastAPI()
    # main.py's order; test_main_installs_the_layers_in_this_order pins it.
    app.add_middleware(serving.CacheControlMiddleware)
    app.add_middleware(serving.CompressionMiddleware)
    app.add_middleware(serving.SecurityHeadersMiddleware)

    @app.get("/api/test-deliberate")
    def deliberate():
        return Response("{}", media_type="application/json",
                        headers={"Cache-Control": "private, max-age=60"})

    @app.get("/api/test-large")
    def large():
        return JSONResponse({"rows": [{"n": i, "label": f"row {i}"} for i in range(20_000)]})

    app.include_router(api.router)
    main.mount_spa(app, dist)
    return TestClient(app)


def test_main_installs_the_layers_in_this_order():
    # Outermost first. The guard still runs before anything else looks at a
    # request; the cache layer sees the auth check's 401s.
    assert [m.cls for m in main.app.user_middleware] == [
        serving.SecurityHeadersMiddleware,
        RequestGuardMiddleware,
        serving.CompressionMiddleware,
        serving.CacheControlMiddleware,
        RemoteUserAuthMiddleware,
    ]


# --- security headers --------------------------------------------------------


@pytest.mark.parametrize("path", ["/", "/index.html", "/assets/index-abc123.js", "/api/health"])
def test_every_answer_carries_the_security_headers(client, path):
    res = client.get(path)

    assert res.headers["x-frame-options"] == "DENY"
    assert res.headers["x-content-type-options"] == "nosniff"
    policy = res.headers["content-security-policy"]
    assert "frame-ancestors 'none'" in policy
    # Only the shell's own inline script may run.
    shell_hash = serving.inline_script_hashes(SHELL)
    assert (shell_hash in policy) == (path in ("/", "/index.html"))
    assert "'unsafe-inline'" not in policy.partition("script-src")[2].partition(";")[0]


# --- compression -------------------------------------------------------------


@pytest.mark.parametrize(
    "path, content, media_type",
    [
        ("/", SHELL.encode(), "text/html"),
        ("/library", SHELL.encode(), "text/html"),
        ("/assets/index-abc123.js", SCRIPT.encode(), "text/javascript"),
        ("/assets/index-abc123.css", STYLE.encode(), "text/css"),
        ("/font/Bravura.svg", None, "image/svg+xml"),
        ("/soundfont/sonivox.sf2", SOUNDFONT, "audio/x-soundfont"),
        ("/manifest.webmanifest", None, "application/manifest+json"),
    ],
)
def test_text_files_in_the_build_are_gzipped(client, path, content, media_type):
    res = client.get(path, headers=GZIP)

    assert res.status_code == 200
    assert res.headers["content-encoding"] == "gzip"
    assert res.headers["content-type"].split(";")[0] == media_type
    assert "accept-encoding" in res.headers["vary"].lower()
    # Ranges and both validators describe the plain file, not these bytes:
    # an If-Range by tag or by date would splice the two together.
    assert "accept-ranges" not in res.headers
    assert res.headers["etag"].startswith('W/"')
    assert "last-modified" not in res.headers
    if content is not None:
        assert res.content == content
        assert res.headers["etag"] == f'W/"{_sha1(content)}-gzip"'


def test_a_plain_answer_keeps_its_strong_validators(client):
    res = client.get("/assets/index-abc123.js", headers={"Accept-Encoding": "identity"})

    assert res.headers["etag"] == f'"{_sha1(SCRIPT.encode())}"'
    assert "last-modified" in res.headers
    assert res.headers["accept-ranges"] == "bytes"


def test_json_from_the_api_is_gzipped(client, scores):
    res = client.get("/api/test-large", headers=GZIP)

    assert res.headers["content-encoding"] == "gzip"
    assert len(res.json()["rows"]) == 20_000

    listing = client.get("/api/scores", headers=GZIP)
    assert listing.headers["content-encoding"] == "gzip"
    assert {s["id"] for s in listing.json()} == set(scores.values())


def test_a_musicxml_score_file_is_sent_as_musicxml_and_gzipped(client, scores):
    res = client.get(f"/api/scores/{scores['musicxml']}/file", headers=GZIP)

    assert res.status_code == 200
    assert res.headers["content-type"] == "application/vnd.recordare.musicxml+xml"
    assert res.headers["content-encoding"] == "gzip"
    assert res.text == MUSICXML


@pytest.mark.parametrize(
    "rel, file_type, media_type",
    [
        ("Study.mxl", "musicxml", "application/vnd.recordare.musicxml"),
        ("Study.gp", "gp", "application/octet-stream"),
    ],
)
def test_a_compressed_or_binary_score_file_is_sent_as_it_is(
    client, library, rel, file_type, media_type
):
    content = _mxl(MUSICXML) if rel.endswith(".mxl") else MUSICXML.encode()
    score_id = _insert_score(library, rel, file_type, content)

    res = client.get(f"/api/scores/{score_id}/file", headers=GZIP)

    assert res.status_code == 200
    assert res.headers["content-type"] == media_type
    assert "content-encoding" not in res.headers
    assert res.content == content


@pytest.mark.parametrize(
    "path, content",
    [
        ("/assets/figtree-def456.woff2", WOFF2),
        ("/font/Bravura.woff2", WOFF2),
        ("/icon-512.png", PNG),
        # Its samples are Vorbis.
        ("/soundfont/sonivox.sf3", SOUNDFONT),
    ],
)
def test_compressed_formats_in_the_build_are_sent_as_they_are(client, path, content):
    res = client.get(path, headers=GZIP)

    assert res.status_code == 200
    assert "content-encoding" not in res.headers
    assert int(res.headers["content-length"]) == len(content)
    assert res.content == content


@pytest.mark.parametrize("which, content", [("file", PDF), ("thumb", PNG)])
def test_pdfs_and_thumbnails_are_sent_as_they_are(client, scores, which, content):
    res = client.get(f"/api/scores/{scores['pdf']}/{which}", headers=GZIP)

    assert res.status_code == 200
    assert "content-encoding" not in res.headers
    assert int(res.headers["content-length"]) == len(content)
    assert res.content == content


def test_a_pdf_range_request_still_gets_exactly_that_range(client, scores):
    url = f"/api/scores/{scores['pdf']}/file"
    full = client.get(url, headers=GZIP)
    assert full.headers["accept-ranges"] == "bytes"

    res = client.get(url, headers={**GZIP, "Range": "bytes=1000-1999"})

    assert res.status_code == 206
    assert res.headers["content-range"] == f"bytes 1000-1999/{len(PDF)}"
    assert "content-encoding" not in res.headers
    assert res.content == PDF[1000:2000]

    # A viewer resuming against the copy it already has.
    resumed = client.get(
        url, headers={**GZIP, "Range": "bytes=5000-", "If-Range": full.headers["etag"]}
    )
    assert resumed.status_code == 206
    assert resumed.content == PDF[5000:]
    # A date can't tell a replacement that kept the file's date: the whole file.
    by_date = client.get(
        url, headers={**GZIP, "Range": "bytes=5000-", "If-Range": full.headers["last-modified"]}
    )
    assert by_date.status_code == 200
    assert by_date.content == PDF


@pytest.mark.parametrize("kind", ["script", "musicxml"])
def test_a_range_of_a_compressible_file_is_the_plain_bytes(client, scores, kind):
    # Gzipping a 206 would send bytes its Content-Range does not describe.
    url, content = {
        "script": ("/assets/index-abc123.js", SCRIPT.encode()),
        "musicxml": (f"/api/scores/{scores['musicxml']}/file", MUSICXML.encode()),
    }[kind]

    res = client.get(url, headers={**GZIP, "Range": "bytes=0-999"})

    assert res.status_code == 206
    assert "content-encoding" not in res.headers
    assert res.headers["content-range"] == f"bytes 0-999/{len(content)}"
    assert res.content == content[:1000]


def test_if_range_with_a_gzipped_copys_tag_gets_the_whole_file(client):
    gzipped = client.get("/assets/index-abc123.js", headers=GZIP)

    res = client.get(
        "/assets/index-abc123.js",
        headers={**GZIP, "Range": "bytes=1000-", "If-Range": gzipped.headers["etag"]},
    )

    assert res.status_code == 200
    assert res.content == SCRIPT.encode()
    # A request with a Range gets the plain file whatever becomes of the
    # range, and the layer that gzips answers made in memory leaves it alone.
    assert "content-encoding" not in res.headers
    assert res.headers["etag"] == f'"{_sha1(SCRIPT.encode())}"'


@pytest.mark.parametrize("accept", ["identity", "gzip;q=0", "gzip;q=0, *", ""])
def test_nothing_is_gzipped_for_a_client_that_did_not_ask(client, accept):
    res = client.get("/assets/index-abc123.js", headers={"Accept-Encoding": accept})

    assert "content-encoding" not in res.headers
    assert res.content == SCRIPT.encode()
    # A shared cache must still not hand this copy to a client that asked.
    assert "accept-encoding" in res.headers["vary"].lower()


def test_a_head_request_describes_the_plain_file(client):
    res = client.head("/assets/index-abc123.js", headers=GZIP)

    assert res.status_code == 200
    assert "content-encoding" not in res.headers
    assert int(res.headers["content-length"]) == len(SCRIPT.encode())


def test_a_small_answer_is_not_worth_compressing(client):
    res = client.get("/api/health", headers=GZIP)

    assert "content-encoding" not in res.headers
    assert res.json()["status"] == "ok"


@pytest.mark.parametrize(
    "header, expected",
    [
        ("gzip", True),
        ("gzip, deflate, br, zstd", True),
        ("br;q=1.0, gzip;q=0.8", True),
        ("*", True),
        ("x-gzip", True),
        ("", False),
        ("identity", False),
        ("br", False),
        ("gzip;q=0", False),
        ("gzip;q=0, *", False),
        ("gzip;q=nonsense", False),
    ],
)
def test_accepts_gzip(header, expected):
    assert serving.accepts_gzip(header) is expected


@pytest.mark.parametrize(
    "header, expected",
    [
        ("gzip, deflate, br, zstd", True),
        ("br", True),
        ("*", True),
        # What a browser sends over plain HTTP to anywhere but localhost.
        ("gzip, deflate", False),
        ("", False),
        ("identity", False),
        ("br;q=0, gzip", False),
        ("br;q=0, *", False),
        ("gzip, *;q=0", False),
    ],
)
def test_accepts_brotli(header, expected):
    assert serving.accepts(header, "br") is expected


# --- the build's compressed copies ------------------------------------------

PRECOMPRESSED = {
    "/": "index.html",
    "/assets/index-abc123.js": "assets/index-abc123.js",
    "/soundfont/sonivox.sf2": "soundfont/sonivox.sf2",
}


def _brotli_stand_in(content: bytes) -> bytes:
    # The server never decodes a copy, only sends it, so these need not be
    # brotli; Python has no brotli of its own to make them with.
    return b"brotli of " + _sha1(content).encode()


def _precompress(dist: Path, rels) -> None:
    """What `npm run build` writes (web/scripts/precompress.mjs): the copies
    beside each file, and the manifest naming the bytes they came from."""
    files = {}
    for rel in rels:
        plain = (dist / rel).read_bytes()
        br, gz = _brotli_stand_in(plain), gzip.compress(plain, compresslevel=9, mtime=0)
        (dist / f"{rel}.br").write_bytes(br)
        (dist / f"{rel}.gz").write_bytes(gz)
        files[rel] = {"sha1": _sha1(plain), "br": _sha1(br), "gz": _sha1(gz)}
    # A new file each build, as Vite empties the build folder first.
    (dist / serving.MANIFEST).unlink(missing_ok=True)
    (dist / serving.MANIFEST).write_text(json.dumps({"files": files}))


@pytest.fixture
def built(dist):
    """The build as `npm run build` leaves it."""
    _precompress(dist, PRECOMPRESSED.values())
    return dist


def _raw(client, url, headers):
    """The response, and its body exactly as sent."""
    with client.stream("GET", url, headers=headers) as res:
        return res, b"".join(res.iter_raw())


@pytest.mark.parametrize("path, rel", PRECOMPRESSED.items())
def test_a_client_that_accepts_brotli_gets_the_brotli_copy(client, built, path, rel):
    plain = (built / rel).read_bytes()

    res, body = _raw(client, path, GZIP)

    assert res.status_code == 200
    assert res.headers["content-encoding"] == "br"
    assert body == (built / f"{rel}.br").read_bytes()
    assert int(res.headers["content-length"]) == len(body)
    assert res.headers["content-type"] == client.get(path, headers={}).headers["content-type"]
    assert "accept-encoding" in res.headers["vary"].lower()
    assert res.headers["etag"] == f'"{_sha1(plain)}-br"'
    # Ranges and Last-Modified describe the file, not these bytes.
    assert "accept-ranges" not in res.headers
    assert "last-modified" not in res.headers
    assert res.headers["cache-control"] == client.get(path).headers["cache-control"]


@pytest.mark.parametrize("path, rel", PRECOMPRESSED.items())
def test_a_client_that_accepts_only_gzip_gets_the_gzip_copy(client, built, path, rel):
    plain = (built / rel).read_bytes()

    res, body = _raw(client, path, {"Accept-Encoding": "gzip, deflate"})

    assert res.headers["content-encoding"] == "gzip"
    assert body == (built / f"{rel}.gz").read_bytes()
    assert gzip.decompress(body) == plain
    assert int(res.headers["content-length"]) == len(body)
    assert res.headers["etag"] == f'"{_sha1(plain)}-gzip"'
    assert "accept-ranges" not in res.headers


@pytest.mark.parametrize(
    "accept, coding",
    [
        ("br", "br"),
        ("*", "br"),
        ("br;q=0, gzip", "gzip"),
        ("x-gzip", "gzip"),
        ("gzip;q=0, br", "br"),
        ("identity", None),
        ("", None),
        ("deflate", None),
        ("gzip;q=0, br;q=0, *", None),
    ],
)
def test_a_copy_goes_only_to_a_client_that_accepts_its_encoding(client, built, accept, coding):
    plain = (built / "assets/index-abc123.js").read_bytes()

    res, body = _raw(client, "/assets/index-abc123.js", {"Accept-Encoding": accept})

    assert res.headers.get("content-encoding") == coding
    if coding is None:
        assert body == plain
        assert res.headers["etag"] == f'"{_sha1(plain)}"'


def test_brotli_alone_with_no_brotli_copy_gets_the_file_as_it_is(client, built):
    res, body = _raw(client, "/assets/index-abc123.css", {"Accept-Encoding": "br"})

    assert "content-encoding" not in res.headers
    assert body == STYLE.encode()


@pytest.mark.parametrize("path, rel", PRECOMPRESSED.items())
def test_a_range_is_never_served_from_a_copy(client, built, path, rel):
    plain = (built / rel).read_bytes()

    res, body = _raw(client, path, {**GZIP, "Range": "bytes=0-99"})

    assert res.status_code == 206
    assert "content-encoding" not in res.headers
    assert res.headers["content-range"] == f"bytes 0-99/{len(plain)}"
    assert body == plain[:100]


def test_a_range_whose_if_range_fails_gets_the_plain_file(client, built):
    res, body = _raw(
        client, "/assets/index-abc123.js",
        {**GZIP, "Range": "bytes=0-99", "If-Range": '"something else"'},
    )

    assert res.status_code == 200
    assert "content-encoding" not in res.headers
    assert body == SCRIPT.encode()


@pytest.mark.parametrize("path, rel", PRECOMPRESSED.items())
def test_a_head_describes_the_file_not_a_copy(client, built, path, rel):
    res = client.head(path, headers=GZIP)

    assert "content-encoding" not in res.headers
    assert int(res.headers["content-length"]) == (built / rel).stat().st_size


@pytest.mark.parametrize("how", ["older", "newer", "same size and time"])
def test_a_file_replaced_after_the_build_never_gets_the_old_files_copies(client, built, how):
    # Whatever the modification time says (kept on copy, synced back, edited after the
    # build), the copies hold old bytes.
    soundfont = built / "soundfont/sonivox.sf2"
    first = client.get("/soundfont/sonivox.sf2", headers=GZIP)
    assert first.headers["content-encoding"] == "br"
    own = bytes(reversed(SOUNDFONT))
    if how == "same size and time":
        _replace_keeping_size_and_time(soundfont, own, renamed=True)
    else:
        before = soundfont.stat().st_mtime_ns
        moved = before + (-(10**10) if how == "older" else 10**10)
        soundfont.write_bytes(own)
        os.utime(soundfont, ns=(moved, moved))

    res = client.get(
        "/soundfont/sonivox.sf2", headers={**GZIP, "If-None-Match": first.headers["etag"]}
    )

    assert res.status_code == 200
    assert res.headers["content-encoding"] == "gzip"
    assert res.headers["etag"] == f'W/"{_sha1(own)}-gzip"'
    assert res.content == own


def test_copies_are_matched_to_their_file_by_content_not_by_time(client, built):
    # A copy step that does not keep times can leave a copy older than its file.
    script = built / "assets/index-abc123.js"
    later = script.stat().st_mtime_ns + 10**10
    os.utime(script, ns=(later, later))

    res, body = _raw(client, "/assets/index-abc123.js", GZIP)

    assert res.headers["content-encoding"] == "br"
    assert body == (built / "assets/index-abc123.js.br").read_bytes()


@pytest.mark.parametrize("left", ["the same size", "another size"])
def test_a_copy_another_build_left_is_not_sent(client, built, left):
    # A deploy caught half done: new file and manifest, the old build's copy not yet
    # replaced. Two builds' copies often share a size.
    br = built / "assets/index-abc123.js.br"
    stale = (
        _brotli_stand_in(b"an earlier build of this file")
        if left == "the same size"
        else b"left by some other build"
    )
    assert (len(stale) == br.stat().st_size) == (left == "the same size")
    br.write_bytes(stale)

    res, body = _raw(client, "/assets/index-abc123.js", GZIP)

    assert res.headers["content-encoding"] == "gzip"
    assert body == (built / "assets/index-abc123.js.gz").read_bytes()


@pytest.mark.parametrize(
    "manifest, content",
    [
        ("missing", None),
        ("not JSON", "{"),
        ("not an object", "[1, 2]"),
        ("its files not an object", '{"files": [1, 2]}'),
    ],
)
def test_without_a_manifest_to_read_no_copy_is_sent(client, built, manifest, content):
    path = built / serving.MANIFEST
    if content is None:
        path.unlink()
    else:
        path.write_text(content)

    res = client.get("/assets/index-abc123.js", headers=GZIP)

    assert res.headers["content-encoding"] == "gzip"
    assert res.headers["etag"] == f'W/"{_sha1(SCRIPT.encode())}-gzip"'
    assert res.content == SCRIPT.encode()


def test_a_rebuild_while_the_server_runs_is_sent_from_its_own_copies(client, built):
    client.get("/assets/index-abc123.js", headers=GZIP)
    rebuilt = SCRIPT + "export const later = 2;\n"
    (built / "assets/index-abc123.js").write_text(rebuilt)
    _precompress(built, PRECOMPRESSED.values())

    res, body = _raw(client, "/assets/index-abc123.js", GZIP)

    assert res.headers["content-encoding"] == "br"
    assert res.headers["etag"] == f'"{_sha1(rebuilt.encode())}-br"'
    assert body == _brotli_stand_in(rebuilt.encode())


@pytest.mark.parametrize("path", ["/assets/index-abc123.js.br", "/index.html.gz",
                                  "/soundfont/sonivox.sf2.br", f"/{serving.MANIFEST}"])
def test_a_copy_is_not_a_file_of_its_own(client, built, path):
    # Sent as itself it would claim its original's type and no encoding.
    assert client.get(path, headers=GZIP).status_code == 404


def test_a_score_file_is_never_taken_for_a_copy(client, library, scores):
    # A library may hold anything beside a score; only the build's copies count.
    (library / "Study.musicxml.br").write_bytes(b"not a copy of anything")
    (library / "Study.musicxml.gz").write_bytes(b"not a copy of anything")

    res = client.get(f"/api/scores/{scores['musicxml']}/file", headers=GZIP)

    assert res.headers["content-encoding"] == "gzip"
    assert res.text == MUSICXML


@pytest.mark.parametrize("path", PRECOMPRESSED)
@pytest.mark.parametrize("accept", ["br", "gzip", "identity"])
def test_a_copys_304_repeats_the_etag_and_vary_of_its_200(client, built, path, accept):
    first, _ = _not_modified_matches_its_200(client, path, accept)

    assert first.headers.get("content-encoding") == (None if accept == "identity" else accept)


def test_each_encoding_has_a_tag_of_its_own(client, built):
    url = "/assets/index-abc123.js"
    tags = {
        accept: client.get(url, headers={"Accept-Encoding": accept}).headers["etag"]
        for accept in ("br", "gzip", "identity")
    }
    assert len(set(tags.values())) == 3

    # Holding the gzip copy is not holding the brotli one.
    res = client.get(url, headers={"Accept-Encoding": "br", "If-None-Match": tags["gzip"]})
    assert res.status_code == 200
    assert res.headers["content-encoding"] == "br"


def test_a_gzip_copys_tag_still_matches_gzip_made_as_it_is_sent(client, built):
    # A build that has lost its copies gzips as it sends, under a weak tag
    # that names the same content's gzip.
    url = "/assets/index-abc123.js"
    copy = client.get(url, headers={"Accept-Encoding": "gzip"}).headers["etag"]
    for suffix in (".br", ".gz"):
        os.remove(built / f"assets/index-abc123.js{suffix}")

    res = client.get(url, headers={"Accept-Encoding": "gzip", "If-None-Match": copy})

    assert res.status_code == 304
    assert res.headers["etag"] == "W/" + copy


def test_the_build_precompresses_exactly_what_the_server_compresses():
    script = (WEB / "scripts" / "precompress.mjs").read_text(encoding="utf-8")
    listed = re.search(r"EXTENSIONS = \[(.*?)\]", script, re.S).group(1)
    extensions = set(re.findall(r'"(\.[a-z0-9]+)"', listed))
    serving.register_media_types()
    # What a build holds, and the other types a build could.
    candidates = {".html", ".js", ".mjs", ".css", ".json", ".svg", ".xml", ".webmanifest",
                  ".otf", ".ttf", ".woff", ".woff2", ".eot", ".sf2", ".sf3", ".png", ".txt"}

    compressible = {
        ext for ext in candidates
        if mimetypes.guess_type("x" + ext)[0] in serving.COMPRESSIBLE_TYPES
    }

    assert extensions == compressible
    assert re.search(r"MINIMUM_SIZE = (\d+);", script).group(1) == str(serving.MINIMUM_SIZE)
    assert re.search(r'MANIFEST = "([^"]+)";', script).group(1) == serving.MANIFEST


# --- cache headers -----------------------------------------------------------


@pytest.mark.parametrize(
    "path, policy",
    [
        ("/assets/index-abc123.js", serving.IMMUTABLE),
        ("/assets/index-abc123.css", serving.IMMUTABLE),
        ("/assets/figtree-def456.woff2", serving.IMMUTABLE),
        ("/", "no-cache"),
        ("/library", "no-cache"),
        ("/index.html", "no-cache"),
        ("/sw.js", "no-cache"),
        ("/manifest.webmanifest", "no-cache"),
        ("/font/Bravura.woff2", "no-cache"),
        ("/soundfont/sonivox.sf2", "no-cache"),
        ("/icon-512.png", "no-cache"),
        ("/api/health", "no-store"),
        ("/api/scores", "no-store"),
        # Errors are never kept, whatever the path.
        ("/api/no-such-thing", "no-store"),
        ("/assets/index-gone.js", "no-store"),
        ("/missing.woff2", "no-store"),
    ],
)
def test_each_kind_of_url_gets_its_cache_policy(client, path, policy):
    assert client.get(path, headers=GZIP).headers["cache-control"] == policy


def test_hashed_assets_are_cached_for_a_year():
    assert serving.IMMUTABLE == "public, max-age=31536000, immutable"


@pytest.mark.parametrize("which", ["file", "thumb"])
def test_file_backed_api_answers_revalidate_instead_of_downloading_again(
    client, scores, which
):
    url = f"/api/scores/{scores['pdf']}/{which}"
    first = client.get(url, headers=GZIP)
    assert first.headers["cache-control"] == "no-cache"

    again = client.get(url, headers={**GZIP, "If-None-Match": first.headers["etag"]})

    assert again.status_code == 304
    assert again.content == b""
    assert again.headers["etag"] == first.headers["etag"]
    assert again.headers["cache-control"] == "no-cache"


@pytest.mark.parametrize(
    "path, policy",
    [
        ("/assets/index-abc123.js", serving.IMMUTABLE),
        ("/", "no-cache"),
        ("/soundfont/sonivox.sf2", "no-cache"),
        ("/font/Bravura.woff2", "no-cache"),
    ],
)
def test_a_revalidated_build_file_is_a_304_with_its_policy(client, path, policy):
    # Whatever ETag the browser holds, gzipped (weak) or not.
    first = client.get(path, headers=GZIP)

    again = client.get(path, headers={**GZIP, "If-None-Match": first.headers["etag"]})

    assert again.status_code == 304
    assert again.content == b""
    assert again.headers["cache-control"] == policy


def _not_modified_matches_its_200(client, url, accept):
    first = client.get(url, headers={"Accept-Encoding": accept})
    again = client.get(
        url, headers={"Accept-Encoding": accept, "If-None-Match": first.headers["etag"]}
    )

    assert again.status_code == 304
    for name in ("etag", "vary", "cache-control", "last-modified"):
        assert again.headers.get(name) == first.headers.get(name), name
    for name in ("content-type", "content-length", "content-encoding", "accept-ranges"):
        assert name not in again.headers, name
    return first, again


@pytest.mark.parametrize(
    "path",
    ["/assets/index-abc123.js", "/", "/soundfont/sonivox.sf2", "/font/Bravura.woff2",
     "/icon-512.png"],
)
@pytest.mark.parametrize("accept", ["gzip", "identity"])
def test_a_build_files_304_repeats_the_etag_and_vary_of_its_200(client, path, accept):
    _not_modified_matches_its_200(client, path, accept)


@pytest.mark.parametrize("kind", ["musicxml", "pdf"])
@pytest.mark.parametrize("accept", ["gzip", "identity"])
def test_a_score_files_304_repeats_the_etag_and_vary_of_its_200(client, scores, kind, accept):
    first, _ = _not_modified_matches_its_200(
        client, f"/api/scores/{scores[kind]}/file", accept
    )

    assert first.headers["etag"].startswith("W/") == (kind == "musicxml" and accept == "gzip")


@pytest.mark.parametrize("kind", ["musicxml", "pdf"])
def test_a_range_with_a_matching_if_none_match_is_a_304(client, scores, kind):
    # The tag a client reading ranges holds: a range's, which is the file's.
    url = f"/api/scores/{scores[kind]}/file"
    first = client.get(url, headers={**GZIP, "Range": "bytes=0-9"})
    assert first.status_code == 206

    res = client.get(
        url, headers={**GZIP, "Range": "bytes=0-99", "If-None-Match": first.headers["etag"]}
    )

    assert res.status_code == 304
    assert res.headers["etag"] == first.headers["etag"]
    assert "content-range" not in res.headers


def test_a_gzipped_copys_tag_does_not_stand_for_the_plain_bytes(client, scores):
    # Each encoding's bytes have a tag of their own, and a range is always of
    # the plain file, so holding the gzipped copy says nothing about them.
    url = f"/api/scores/{scores['musicxml']}/file"
    gzipped = client.get(url, headers=GZIP)
    assert gzipped.headers["etag"] == f'W/"{_sha1(MUSICXML.encode())}-gzip"'

    res = client.get(
        url, headers={**GZIP, "Range": "bytes=0-99", "If-None-Match": gzipped.headers["etag"]}
    )

    assert res.status_code == 206
    assert res.headers["etag"] == f'"{_sha1(MUSICXML.encode())}"'
    assert res.content == MUSICXML.encode()[:100]


@pytest.fixture
def opened_files(monkeypatch):
    """Every file FileResponse opens to send."""
    opened = []
    real = starlette.responses.anyio.open_file

    def recording(path, *args, **kwargs):
        opened.append(Path(path).name)
        return real(path, *args, **kwargs)

    monkeypatch.setattr(starlette.responses.anyio, "open_file", recording)
    return opened


@pytest.fixture
def hashed(monkeypatch):
    """Every file read for its content hash."""
    read = []
    real = serving.hash_file

    def recording(path):
        read.append(Path(path).name)
        return real(path)

    monkeypatch.setattr(serving, "hash_file", recording)
    return read


@pytest.fixture
def settled(monkeypatch):
    """Every file counts as long unchanged. A test's files were all written a
    moment ago, and a hash read that soon after a change is read again."""
    monkeypatch.setattr(serving, "_SETTLED_NS", -(10**30))


@pytest.mark.parametrize(
    "which, kind", [("file", "musicxml"), ("file", "pdf"), ("thumb", "pdf")]
)
@pytest.mark.parametrize(
    "byte_range",
    [
        "bytes=0-9,20-29",
        # Unsatisfiable, so a 416 if the range were looked at first.
        "bytes=99999999-",
    ],
)
def test_if_none_match_is_answered_before_any_range_and_reads_nothing(
    client, scores, opened_files, settled, hashed, which, kind, byte_range
):
    url = f"/api/scores/{scores[kind]}/{which}"
    first = client.get(url, headers={**GZIP, "Range": "bytes=0-9"})
    opened_files.clear()
    hashed.clear()

    res = client.get(
        url, headers={**GZIP, "Range": byte_range, "If-None-Match": first.headers["etag"]}
    )

    assert res.status_code == 304
    assert res.content == b""
    for name in ("etag", "vary", "cache-control", "last-modified"):
        assert res.headers.get(name) == first.headers.get(name), name
    assert "content-range" not in res.headers
    assert opened_files == []
    assert hashed == []


def _replace_keeping_size_and_time(path: Path, content: bytes, *, renamed: bool) -> None:
    """What rsync -t (a new file renamed into place) or cp -p (the same file
    written over) does: new bytes, with the old size and modification time."""
    before = path.stat()
    assert len(content) == before.st_size
    if renamed:
        fresh = path.with_name(path.name + ".part")
        fresh.write_bytes(content)
        os.utime(fresh, ns=(before.st_atime_ns, before.st_mtime_ns))
        os.replace(fresh, path)
    else:
        path.write_bytes(content)
        os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
    after = path.stat()
    assert (after.st_size, after.st_mtime_ns) == (before.st_size, before.st_mtime_ns)


REPLACED = pytest.mark.parametrize("renamed", [False, True], ids=["written-over", "renamed-in"])


@REPLACED
@pytest.mark.parametrize("accept", ["gzip", "identity"])
def test_a_rebuilt_file_is_sent_again_though_its_size_and_time_are_kept(
    client, dist, accept, renamed
):
    shell = dist / "index.html"
    first = client.get("/", headers={"Accept-Encoding": accept})
    rebuilt = SHELL.replace("shell", "SHELL")
    _replace_keeping_size_and_time(shell, rebuilt.encode(), renamed=renamed)

    again = client.get(
        "/", headers={"Accept-Encoding": accept, "If-None-Match": first.headers["etag"]}
    )

    assert again.status_code == 200
    assert again.headers["etag"] != first.headers["etag"]
    assert again.text == rebuilt


@REPLACED
@pytest.mark.parametrize("which", ["file", "thumb"])
def test_a_replaced_score_file_or_thumbnail_is_sent_again_though_its_size_and_time_are_kept(
    client, library, scores, which, renamed
):
    url = f"/api/scores/{scores['pdf']}/{which}"
    path = library / "Etude.pdf" if which == "file" else thumbs.thumb_path(_sha1(PDF))
    first = client.get(url, headers=GZIP)
    old = path.read_bytes()
    new = old[:-16] + os.urandom(16)
    _replace_keeping_size_and_time(path, new, renamed=renamed)

    again = client.get(url, headers={**GZIP, "If-None-Match": first.headers["etag"]})

    assert again.status_code == 200
    assert again.headers["etag"] == f'"{_sha1(new)}"'
    assert again.content == new


def test_a_score_files_etag_is_the_hash_its_row_keeps(client, scores):
    res = client.get(f"/api/scores/{scores['pdf']}/file", headers=GZIP)
    row = db.connect().execute("SELECT hash FROM scores WHERE id = ?", (scores["pdf"],)).fetchone()

    assert res.headers["etag"] == f'"{row["hash"]}"'
    assert serving.hash_file is scanner.hash_file


def test_a_thumbnails_etag_is_a_hash_of_its_own_bytes(client, scores):
    res = client.get(f"/api/scores/{scores['pdf']}/thumb", headers=GZIP)

    assert res.headers["etag"] == f'"{_sha1(PNG)}"'


@REPLACED
def test_a_score_replaced_while_the_server_was_stopped_is_sent_again(
    client, library, scores, monkeypatch, renamed
):
    # Its size and time kept, so its row still vouches for the old bytes and
    # only reading the file can tell.
    url = f"/api/scores/{scores['pdf']}/file"
    first = client.get(url, headers=GZIP)
    new = PDF[:-16] + os.urandom(16)
    _replace_keeping_size_and_time(library / "Etude.pdf", new, renamed=renamed)
    # A new run of the server, which remembers no hashes.
    monkeypatch.setattr(serving, "content_hashes", serving._ContentHashes())

    again = client.get(url, headers={**GZIP, "If-None-Match": first.headers["etag"]})

    assert again.status_code == 200
    assert again.headers["etag"] == f'"{_sha1(new)}"'
    assert again.content == new


def test_a_score_file_is_read_for_its_hash_once_in_a_run(client, scores, settled, hashed):
    for _ in range(3):
        client.get(f"/api/scores/{scores['pdf']}/file", headers=GZIP)

    assert hashed == ["Etude.pdf"]


def test_a_score_file_is_hashed_off_the_event_loop(client, scores, monkeypatch):
    # A score can be many megabytes, and reading it on the loop would hold up
    # every other request.
    on_the_loop = []
    real = serving.hash_file

    def recording(path):
        try:
            asyncio.get_running_loop()
            on_the_loop.append(True)
        except RuntimeError:
            on_the_loop.append(False)
        return real(path)

    monkeypatch.setattr(serving, "hash_file", recording)

    client.get(f"/api/scores/{scores['pdf']}/file", headers=GZIP)

    assert on_the_loop == [False]


def test_a_file_long_unchanged_is_read_for_its_hash_once(client, settled, hashed):
    for _ in range(3):
        client.get("/assets/index-abc123.js", headers=GZIP)

    assert hashed == ["index-abc123.js"]


def test_a_file_renamed_into_place_after_it_was_hashed_is_hashed_again(
    client, dist, settled, hashed
):
    first = client.get("/", headers={"Accept-Encoding": "identity"})
    rebuilt = SHELL.replace("shell", "SHELL")
    _replace_keeping_size_and_time(dist / "index.html", rebuilt.encode(), renamed=True)

    again = client.get("/", headers={"Accept-Encoding": "identity"})

    assert hashed == ["index.html", "index.html"]
    assert again.headers["etag"] == f'"{_sha1(rebuilt.encode())}"'
    assert again.headers["etag"] != first.headers["etag"]


def test_a_change_inside_one_tick_of_the_clock_is_not_missed(tmp_path, content_hashes):
    path = tmp_path / "score.musicxml"
    path.write_bytes(b"one")
    # Taken once and used for both: a second write inside the same tick of
    # the file system's clock leaves every field of the stat as it was.
    looked = path.stat()
    assert content_hashes.of(path, looked) == _sha1(b"one")

    path.write_bytes(b"two")

    assert content_hashes.of(path, looked) == _sha1(b"two")


def test_a_file_written_over_long_after_it_was_hashed_is_hashed_again(
    tmp_path, content_hashes, hashed, monkeypatch
):
    path = tmp_path / "index.html"
    path.write_bytes(SHELL.encode())
    looked = path.stat()
    # Read ten seconds after its last change, so the hash has settled.
    monkeypatch.setattr(serving, "_now_ns", lambda: looked.st_ctime_ns + 10 * 10**9)
    assert content_hashes.of(path, looked) == _sha1(SHELL.encode())

    rebuilt = SHELL.replace("shell", "SHELL").encode()
    path.write_bytes(rebuilt)
    # Written over in place with its size and time put back, it keeps its
    # inode too: only the change time says its bytes are new.
    written_over = SimpleNamespace(
        st_dev=looked.st_dev, st_ino=looked.st_ino, st_size=looked.st_size,
        st_mtime_ns=looked.st_mtime_ns, st_ctime_ns=looked.st_ctime_ns + 1,
    )

    assert content_hashes.of(path, written_over) == _sha1(rebuilt)
    assert hashed == ["index.html", "index.html"]


@pytest.mark.parametrize("path", ["/assets/index-abc123.js", "/", "/soundfont/sonivox.sf2"])
def test_a_build_file_and_its_copies_are_hashed_off_the_event_loop(
    client, built, monkeypatch, path
):
    on_the_loop = []
    real = serving.hash_file

    def recording(file):
        try:
            asyncio.get_running_loop()
            on_the_loop.append(True)
        except RuntimeError:
            on_the_loop.append(False)
        return real(file)

    monkeypatch.setattr(serving, "hash_file", recording)

    res = client.get(path, headers=GZIP)

    assert res.headers["content-encoding"] == "br"
    # The file, then its copy.
    assert on_the_loop == [False, False]


def test_every_spelling_of_a_path_shares_one_hash(dist, content_hashes, settled, hashed):
    spellings = [
        dist / "index.html",
        dist / "assets" / ".." / "index.html",
        f"{dist}//index.html",
        f"{dist}/./index.html",
    ]

    for spelling in spellings:
        assert content_hashes.of(spelling, os.stat(spelling)) == _sha1(SHELL.encode())

    assert hashed == ["index.html"]


def test_a_change_time_in_the_future_costs_a_read_only_until_the_file_has_kept_still(
    tmp_path, content_hashes, hashed, monkeypatch
):
    # A network mount whose clock runs an hour ahead: every change time looks
    # recent, so it alone would never let the hash settle.
    path = tmp_path / "sonivox.sf2"
    path.write_bytes(SOUNDFONT)
    real = os.stat(path)
    start = time.time_ns()
    ahead = SimpleNamespace(
        st_dev=real.st_dev, st_ino=real.st_ino, st_size=real.st_size,
        st_mtime_ns=real.st_mtime_ns, st_ctime_ns=start + 3600 * 10**9,
    )
    clock = [start]
    monkeypatch.setattr(serving, "_now_ns", lambda: clock[0])

    for seconds in (0, 0.5, 1.0, 2.5, 3.0, 10.0, 60.0):
        clock[0] = start + int(seconds * 10**9)
        assert content_hashes.of(path, ahead) == _sha1(SOUNDFONT)

    # Read on each look for two seconds of this server's own clock, then not.
    assert len(hashed) == 4


def test_a_route_that_chose_its_own_cache_policy_keeps_it(client):
    res = client.get("/api/test-deliberate")

    assert res.headers["cache-control"] == "private, max-age=60"


# --- the manifest, and what must not change --------------------------------


def test_the_manifest_is_served_as_a_manifest(client):
    res = client.get("/manifest.webmanifest", headers=GZIP)

    assert res.status_code == 200
    assert res.headers["content-type"] == "application/manifest+json"
    manifest = res.json()
    assert manifest["display"] == "standalone"
    assert manifest["start_url"] == "/"
    assert manifest["name"] and manifest["short_name"]
    assert re.fullmatch(r"#[0-9a-f]{6}", manifest["theme_color"])
    assert re.fullmatch(r"#[0-9a-f]{6}", manifest["background_color"])
    sizes = {icon["sizes"] for icon in manifest["icons"]}
    assert {"192x192", "512x512"} <= sizes
    for icon in manifest["icons"]:
        assert (WEB / "public" / icon["src"].lstrip("/")).is_file(), icon["src"]


def test_the_app_shell_links_the_manifest():
    page = (WEB / "index.html").read_text(encoding="utf-8")
    manifest = json.loads((WEB / "public" / "manifest.webmanifest").read_text(encoding="utf-8"))

    assert '<link rel="manifest" href="/manifest.webmanifest" />' in page
    assert f'<meta name="theme-color" content="{manifest["theme_color"]}" />' in page


@pytest.mark.parametrize("method", ["GET", "HEAD"])
@pytest.mark.parametrize("path", ["/api/no-such-thing", "/api"])
def test_an_unknown_api_path_is_still_a_json_404(client, method, path):
    res = client.request(method, path, headers=GZIP)

    assert res.status_code == 404
    assert res.headers["content-type"] == "application/json"
    if method == "GET":
        assert res.json() == {"detail": "not found"}


# --- refusals from outside the cache layer --------------------------------


def test_the_request_guards_refusals_are_not_stored(app_env, monkeypatch):
    client = TestClient(main.app)

    cross_site = client.post("/api/scan", headers={"Origin": "http://evil.example"})
    assert cross_site.status_code == 403
    assert cross_site.headers["cache-control"] == "no-store"

    monkeypatch.setattr(requestguard, "ALLOWED_HOSTS", ("music.example.com",))
    wrong_host = client.get("/api/health", headers={"Host": "elsewhere.example.com"})
    assert wrong_host.status_code == 403
    assert wrong_host.headers["cache-control"] == "no-store"


def test_the_auth_checks_refusals_are_not_stored(app_env, monkeypatch):
    # No trusted proxy is configured, so every request is refused.
    monkeypatch.setattr(config, "AUTH_HEADER", "X-Remote-User")

    res = TestClient(main.app).get("/api/scores")

    assert res.status_code == 401
    assert res.headers["cache-control"] == "no-store"


def test_an_unhandled_error_is_not_stored_and_says_what_it_always_said(
    app_env, monkeypatch
):
    def broken():
        raise RuntimeError("a bug")

    monkeypatch.setattr(score_routes, "connect", broken)

    res = TestClient(main.app, raise_server_exceptions=False).get("/api/scores")

    assert res.status_code == 500
    assert res.headers["cache-control"] == "no-store"
    assert res.headers["content-type"] == "text/plain; charset=utf-8"
    assert res.text == "Internal Server Error"


def test_every_score_media_type_names_a_file_type_the_library_holds():
    assert set(score_routes._SCORE_MEDIA_TYPES) <= set(config.FILE_TYPES)
