"""The proof queue: per-bar review statuses for a score's shown transcription,
kept true as it changes (rules: docs/api.md, "Checking a transcription bar by bar")."""

from __future__ import annotations

import collections
import difflib
import enum
import hashlib
import json
import logging
import re
import threading
from typing import NamedTuple

from lxml import etree

from . import db
from .db import DEFAULT_OWNER, connect, write_tx
from .tabextract.issues import ARITHMETIC_KINDS, IssueKind, pattern_key

log = logging.getLogger("fermata.proof")


class ReviewStatus(enum.StrEnum):
    UNCHECKED = "unchecked"
    TO_CHECK = "to_check"
    FIXED = "fixed"
    CONFIRMED = "confirmed"


UNCHECKED, TO_CHECK, FIXED, CONFIRMED = (str(s) for s in ReviewStatus)
STATUSES = tuple(str(s) for s in ReviewStatus)
CHECKED = (FIXED, CONFIRMED)
# Statuses a question is still open in, which a group answer may settle.
OPEN = (TO_CHECK, UNCHECKED)


class ReviewOrigin(enum.StrEnum):
    """What moved a bar to its status: a person, an extraction, or an edit."""
    PERSON = "person"
    EXTRACTION = "extraction"
    EDIT = "edit"


ORIGIN_PERSON, ORIGIN_EXTRACTION, ORIGIN_EDIT = (str(o) for o in ReviewOrigin)

MAX_NOTE_CHARS = 500

_ARITHMETIC = {str(kind) for kind in ARITHMETIC_KINDS}


class Bar(NamedTuple):
    """One measure: a fingerprint of it and the attributes in force, and whether
    every voice adds up to the meter (None with no meter or no note)."""
    fingerprint: str
    adds_up: bool | None


# A note's id carries its measure number, so it is stripped, or inserting a
# bar would change every bar after it.
_ID_ATTRIBUTE = re.compile(rb' id="[^"]*"')
# Note starts in a measure's canonical bytes, where `<note>` can't nest.
_NOTE_START = re.compile(rb"<note[ >]")
_DURATION = re.compile(rb"<duration>\s*([0-9.]+)\s*</duration>")
_VOICE = re.compile(rb"<voice>\s*([^<]*?)\s*</voice>")

# Parsed bars by content digest: the longest transcriptions are several
# megabytes and rarely change between reads.
_CACHE_SIZE = 32
_cache: collections.OrderedDict = collections.OrderedDict()
_cache_lock = threading.Lock()


def _number(text):
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def read_bars(content, fmt) -> list[Bar] | None:
    """The bars of a MusicXML transcription, or None (alphaTex, bad XML, no part).
    Fingerprints skip numbers and note ids but cover the attributes in force."""
    if fmt != "musicxml" or not content:
        return None
    data = content.encode("utf-8")
    key = hashlib.sha256(data).digest()
    with _cache_lock:
        if key in _cache:
            _cache.move_to_end(key)
            return _cache[key]
    parser = etree.XMLParser(remove_blank_text=True, remove_comments=True, remove_pis=True,
                             resolve_entities=False, no_network=True)
    try:
        root = etree.fromstring(data, parser)
    except (etree.XMLSyntaxError, ValueError):
        return None
    part = root.find("part")
    bars = _measures(part, data) if part is not None else None
    with _cache_lock:
        _cache[key] = bars
        while len(_cache) > _CACHE_SIZE:
            _cache.popitem(last=False)
    return bars


def _c14n(element) -> bytes:
    return etree.tostring(element, method="c14n", exclusive=True, with_comments=False)


class _Context(NamedTuple):
    """The attributes in force where a measure starts, with a digest for the cache."""
    in_force: dict
    divisions: float | None
    meter: tuple | None
    digest: bytes


_START = _Context({}, None, None, hashlib.sha1(b"").digest())

def _measure_spans(data) -> list[bytes]:
    """Each measure's raw bytes, start tag to end tag, to recognise one read
    before. Split on end tags: a pattern match over megabytes is far slower."""
    spans = []
    for piece in data.split(b"</measure>")[:-1]:
        start = max(piece.rfind(b"<measure "), piece.rfind(b"<measure>"))
        if start < 0:
            return []
        spans.append(piece[start:])
    return spans

# Measures already read, by (context digest, raw bytes digest): an edit
# changes a bar or two and the rest of the document is found here.
_MEASURE_CACHE_SIZE = 50_000
_measure_cache: collections.OrderedDict = collections.OrderedDict()


def _measures(part, data) -> list[Bar]:
    elements = list(part.iterchildren("measure"))
    spans = _measure_spans(data)
    # Paired by position only while the counts agree; a comment or CDATA that
    # confuses the split costs the reuse, not the reading.
    if len(spans) != len(elements):
        spans = None
    bars = []
    context = _START
    for i, measure in enumerate(elements):
        key = (context.digest, hashlib.sha1(spans[i]).digest()) if spans else None
        with _cache_lock:
            hit = _measure_cache.get(key) if key else None
        if hit is None:
            hit = _measure(measure, context)
            if key:
                with _cache_lock:
                    _measure_cache[key] = hit
                    while len(_measure_cache) > _MEASURE_CACHE_SIZE:
                        _measure_cache.popitem(last=False)
        bar, context = hit
        bars.append(bar)
    return bars


def _measure(measure, context):
    """One measure's Bar, and the context the next measure starts in."""
    inherited = b"".join(context.in_force[tag] for tag in sorted(context.in_force))
    after = context
    for attributes in measure.iterchildren("attributes"):
        in_force, divisions, meter = dict(after.in_force), after.divisions, after.meter
        for child in attributes:
            in_force[child.tag] = _c14n(child)
        d = _number(attributes.findtext("divisions"))
        if d:
            divisions = d
        time = attributes.find("time")
        if time is not None:
            beats, beat_type = (_number(time.findtext("beats")),
                                _number(time.findtext("beat-type")))
            meter = (beats, beat_type) if beats and beat_type else None
        digest = hashlib.sha1(b"".join(in_force[tag] for tag in sorted(in_force))).digest()
        after = _Context(in_force, divisions, meter, digest)
    measure.attrib.pop("number", None)
    own = _ID_ATTRIBUTE.sub(b"", _c14n(measure))
    # Summed off the canonical bytes: a few patterns per note are several times
    # cheaper than walking each note's children.
    sums = {}
    for chunk in _NOTE_START.split(own)[1:]:
        body = chunk[:chunk.find(b"</note>")]
        if b"<chord>" in body or b"<grace" in body:
            continue
        duration = _DURATION.search(body)
        if duration is None:
            continue
        voice = _VOICE.search(body)
        key = voice.group(1) if voice else b"1"
        sums[key] = sums.get(key, 0.0) + float(duration.group(1))
    adds_up = None
    if after.divisions and after.meter and sums:
        length = after.divisions * 4 * after.meter[0] / after.meter[1]
        adds_up = all(abs(total - length) < 1e-6 for total in sums.values())
    digest = hashlib.sha256(inherited + b"\0" + own).hexdigest()
    return Bar(digest[:24], adds_up), after


def align(old: list[str], new: list[str]):
    """({new: old}, {unchanged new}) 0-based bar indices. Shared ends match in place
    first: tab repeats, and a diff over identical bars would pair neighbours."""
    n, m = len(old), len(new)
    prefix = 0
    while prefix < min(n, m) and old[prefix] == new[prefix]:
        prefix += 1
    suffix = 0
    while suffix < min(n, m) - prefix and old[n - 1 - suffix] == new[m - 1 - suffix]:
        suffix += 1
    mapping = {k: k for k in range(prefix)}
    mapping.update({m - 1 - k: n - 1 - k for k in range(suffix)})
    unchanged = set(mapping)
    matcher = difflib.SequenceMatcher(a=old[prefix:n - suffix], b=new[prefix:m - suffix],
                                      autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                mapping[prefix + j1 + k] = prefix + i1 + k
                unchanged.add(prefix + j1 + k)
        elif tag == "replace":
            for k in range(min(i2 - i1, j2 - j1)):
                mapping[prefix + j1 + k] = prefix + i1 + k
    return mapping, unchanged


_ROW_FIELDS = ("status", "bar_hash", "origin", "reviewed_by", "note", "updated_at")


def _rows(conn, score_id) -> dict:
    return {r["bar"]: {k: r[k] for k in _ROW_FIELDS + ("transcription_stamp",)}
            for r in conn.execute(
                "SELECT * FROM bar_reviews WHERE score_id = ? AND owner = ? ORDER BY bar",
                (score_id, DEFAULT_OWNER))}


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


_KINDS = {str(k) for k in IssueKind}
_ISSUE_FIELDS = {
    "bar": _is_int, "measure_index": _is_int, "kind": lambda v: v in _KINDS,
    "pattern_key": lambda v: isinstance(v, str), "voice": _is_int,
    "time_signature": lambda v: isinstance(v, list) and len(v) == 2 and all(map(_is_int, v)),
    "expected_quarters": _is_number, "found_quarters": _is_number,
    "expected_beats": _is_number, "found_beats": _is_number, "padded_quarters": _is_number,
    "count": _is_int, "string": _is_int, "fret": _is_int,
    "written": lambda v: isinstance(v, bool),
    "tie_end": lambda v: v in ("start", "stop"),
    "dot_cause": lambda v: v in ("no_candidate", "eliminated"),
    "digit": lambda v: isinstance(v, str),
    "cause": lambda v: v == "bracket_empty",
    "marker": lambda v: isinstance(v, str),
    "marker_box": lambda v: isinstance(v, list) and len(v) == 4 and all(map(_is_number, v)),
}
_ISSUE_REQUIRED = ("bar", "measure_index", "kind", "pattern_key")
_REGION_KEYS = ("bar", "page", "x0", "y0", "x1", "y1")
# Recomputed on the way out rather than stored: they follow from the rest.
_DERIVED = ("measure_index", "pattern_key", "expected_quarters", "expected_beats",
            "found_beats")


def _valid(record):
    return (all(k in record for k in _ISSUE_REQUIRED)
            and all(k in _ISSUE_FIELDS and _ISSUE_FIELDS[k](v) for k, v in record.items()))


def pack_records(key, records):
    """The compact stored form of `bar_issues` or `bar_regions`, derived fields
    dropped; stored_records reverses it."""
    if key == "bar_regions":
        return [[r[k] for k in _REGION_KEYS] for r in records]
    packed = []
    for record in records:
        extras = {k: v for k, v in record.items() if k not in ("bar", "kind", *_DERIVED)}
        packed.append([record["bar"], record["kind"], extras] if extras
                      else [record["bar"], record["kind"]])
    return packed


def _unpack_issue(item):
    if not isinstance(item, list) or len(item) not in (2, 3) or (
            len(item) == 3 and not isinstance(item[2], dict)):
        return None
    bar, kind = item[0], item[1]
    extras = item[2] if len(item) == 3 else {}
    if not _is_int(bar) or kind not in _KINDS or any(k in extras for k in _DERIVED):
        return None
    record = {"bar": bar, "measure_index": bar - 1, "kind": kind, **extras}
    ts = record.get("time_signature")
    if isinstance(ts, list) and len(ts) == 2 and all(map(_is_int, ts)) and ts[1] > 0:
        record["expected_quarters"] = ts[0] * 4.0 / ts[1]
        for side in ("expected", "found"):
            quarters = record.get(f"{side}_quarters")
            if _is_number(quarters):
                record[f"{side}_beats"] = quarters * ts[1] / 4
    try:
        record["pattern_key"] = pattern_key(record)
    except (KeyError, TypeError, ValueError):
        return None
    return record


def stored_records(blob, key):
    """A confidence blob's `key` records, unpacked, or None if absent or malformed."""
    value = blob.get(key) if isinstance(blob, dict) else None
    if not isinstance(value, list):
        return None
    if key == "bar_regions":
        if not all(isinstance(r, list) and len(r) == len(_REGION_KEYS)
                   and _is_int(r[0]) and _is_int(r[1]) and all(map(_is_number, r[2:]))
                   for r in value):
            return None
        return [dict(zip(_REGION_KEYS, r)) for r in value]
    records = [_unpack_issue(item) for item in value]
    if not all(r is not None and _valid(r) for r in records):
        return None
    return records


def _blob(row):
    if row is None or not row["confidence"]:
        return {}
    try:
        blob = json.loads(row["confidence"])
    except (TypeError, ValueError):
        return {}
    return blob if isinstance(blob, dict) else {}


class Version(NamedTuple):
    """One stored transcription row, read. (source, updated_at) names its content:
    both writers stamp to the millisecond, always forward."""
    source: str
    updated_at: str
    bars: list[Bar] | None
    issues: list | None = None
    regions: list | None = None

    @property
    def stamp(self) -> str:
        return f"{self.source} {self.updated_at}"


def read_version(row) -> Version:
    blob = _blob(row) if row["source"] == "extracted" else {}
    return Version(row["source"], row["updated_at"], read_bars(row["content"], row["format"]),
                   stored_records(blob, "bar_issues"), stored_records(blob, "bar_regions"))


# Versions already read. The database is in the key: ids and stamps are unique
# only within one.
_versions: collections.OrderedDict = collections.OrderedDict()


def _version_key(score_id, source, updated_at):
    return (str(db.DB_PATH), score_id, source, updated_at)


def remember(score_id, version):
    """Keep a version just committed, so the next prepare() needn't read it."""
    with _cache_lock:
        _versions[_version_key(score_id, version.source, version.updated_at)] = version
        while len(_versions) > _CACHE_SIZE:
            _versions.popitem(last=False)


def clear_caches():
    """Forget everything read so far, for a switch to another database."""
    with _cache_lock:
        _versions.clear()
        _cache.clear()
        _measure_cache.clear()


def prepare(conn, score_id) -> dict:
    """{source: Version}, read before a write takes its lock to keep it short."""
    return versions(conn, score_id)


def versions(conn, score_id, prepared=None) -> dict:
    """{source: Version} as stored now, reusing a prepared or an earlier one
    whose updated_at has not moved and reading the rest."""
    out = {}
    for row in conn.execute(
            "SELECT source, updated_at FROM transcriptions WHERE score_id = ?", (score_id,)):
        key = _version_key(score_id, row["source"], row["updated_at"])
        ready = (prepared or {}).get(row["source"])
        if ready is not None and ready.updated_at == row["updated_at"]:
            out[row["source"]] = ready
            continue
        with _cache_lock:
            ready = _versions.get(key)
        if ready is None:
            ready = read_version(conn.execute(
                "SELECT * FROM transcriptions WHERE score_id = ? AND source = ?",
                (score_id, row["source"])).fetchone())
            # Only what is committed: a version read inside a transaction
            # may yet be rolled back, and its stamp written again.
            if not conn.in_transaction:
                with _cache_lock:
                    _versions[key] = ready
                    while len(_versions) > _CACHE_SIZE:
                        _versions.popitem(last=False)
        out[row["source"]] = ready
    return out


class _View(NamedTuple):
    """The shown transcription's bars, with the extraction's issue records
    and regions carried onto them."""
    shown: Version
    bars: list[Bar] | None
    total: int
    origin: dict            # shown bar number -> extraction bar number
    issues: dict            # shown bar number -> [record]
    regions: dict           # shown bar number -> region
    issues_recorded: bool

    @property
    def stamp(self) -> str:
        return self.shown.stamp


def _view(found: dict) -> _View | None:
    extracted = found.get("extracted")
    shown = found.get("edited") or extracted
    if shown is None:
        return None
    issues = extracted.issues if extracted is not None else None
    regions = extracted.regions if extracted is not None else None
    shown_bars, extracted_bars = shown.bars, extracted.bars if extracted is not None else None
    if shown_bars is not None:
        total = len(shown_bars)
    elif extracted_bars is not None:
        total = len(extracted_bars)
    else:
        total = max([r["bar"] for r in regions or ()] or [0])
    if extracted is None:
        origin = {}
    elif extracted is shown or shown_bars is None or extracted_bars is None:
        # Nothing to align: the extraction's own numbering is the only one.
        origin = {n: n for n in range(1, total + 1)}
    else:
        mapping, _unchanged = align([b.fingerprint for b in extracted_bars],
                                    [b.fingerprint for b in shown_bars])
        origin = {j + 1: i + 1 for j, i in mapping.items()}
    by_extracted_bar = {}
    for record in issues or ():
        by_extracted_bar.setdefault(record["bar"], []).append(record)
    region_of = {r["bar"]: r for r in regions or ()}
    carried_issues, carried_regions = {}, {}
    for bar, source in origin.items():
        if source in by_extracted_bar:
            carried_issues[bar] = [
                {**r, "bar": bar, "measure_index": bar - 1} for r in by_extracted_bar[source]]
        if source in region_of:
            carried_regions[bar] = {**region_of[source], "bar": bar}
    return _View(shown, shown_bars, total, origin, carried_issues, carried_regions,
                 issues is not None)


def load(conn, score_id, prepared=None):
    """The shown transcription's bars with the extraction's records carried onto
    them, or None with no transcription."""
    return _view(versions(conn, score_id, prepared))


def _write_rows(conn, score_id, rows, before, stamp):
    """Store `rows` over `before` (both bar -> row), writing only what
    changed, and stamp every row of the score with `stamp`."""
    gone = [bar for bar in before if bar not in rows]
    if gone:
        conn.executemany("DELETE FROM bar_reviews WHERE score_id = ? AND owner = ? AND bar = ?",
                         [(score_id, DEFAULT_OWNER, bar) for bar in gone])
    changed = [(bar, r) for bar, r in sorted(rows.items())
               if bar not in before or any(before[bar][k] != r[k] for k in _ROW_FIELDS)]
    if changed:
        conn.executemany(
            "INSERT OR REPLACE INTO bar_reviews(score_id, owner, bar, status, bar_hash, origin, "
            "reviewed_by, note, updated_at, transcription_stamp) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [(score_id, DEFAULT_OWNER, bar, r["status"], r["bar_hash"], r["origin"],
              r["reviewed_by"], r["note"], r["updated_at"], stamp) for bar, r in changed])
    conn.execute(
        "UPDATE bar_reviews SET transcription_stamp = ? WHERE score_id = ? AND owner = ? "
        "AND transcription_stamp IS NOT ?", (stamp, score_id, DEFAULT_OWNER, stamp))


def _now(conn):
    return conn.execute("SELECT datetime('now')").fetchone()[0]


def _fingerprint(view, bar):
    return view.bars[bar - 1].fingerprint if view.bars and bar <= len(view.bars) else None


def _row(status, bar_hash, origin, who, note, now):
    return {"status": status, "bar_hash": bar_hash, "origin": origin, "reviewed_by": who,
            "note": note, "updated_at": now}


def _reseed(conn, score_id, rows, before, view):
    """Make the extraction-seeded rows match the issue records, then store.
    Rows a person or an edit set are left alone; no row outlives its bar."""
    now = _now(conn)
    rows = {bar: r for bar, r in rows.items() if 1 <= bar <= view.total}
    for bar in list(rows):
        r = rows[bar]
        if (r["origin"] == ORIGIN_EXTRACTION and r["status"] == TO_CHECK
                and bar not in view.issues):
            del rows[bar]
    for bar in view.issues:
        if bar not in rows and 1 <= bar <= view.total:
            rows[bar] = _row(TO_CHECK, _fingerprint(view, bar), ORIGIN_EXTRACTION, None, None,
                             now)
    _write_rows(conn, score_id, rows, before, view.stamp)


def _clear(conn, score_id):
    conn.execute("DELETE FROM bar_reviews WHERE score_id = ? AND owner = ?",
                 (score_id, DEFAULT_OWNER))


def after_extraction(conn, score_id, previous, prepared=None):
    """Bring the statuses up to date with an extraction just stored, inside the
    caller's transaction. `previous` is the replaced extraction's Version, or None."""
    view = load(conn, score_id, prepared)
    before = _rows(conn, score_id)
    rows = dict(before)
    if view.shown.source == "extracted":
        old_regions = {r["bar"]: r for r in (previous.regions if previous else None) or ()}
        old_bars = (previous.bars if previous else None) or []
        kept = {}
        for bar, r in before.items():
            if r["origin"] == ORIGIN_EXTRACTION and r["status"] == TO_CHECK:
                continue
            if bar > len(old_bars):
                continue
            target = _same_bar(view, bar, old_bars[bar - 1].fingerprint, old_regions.get(bar),
                               taken=kept)
            if target is not None:
                kept[target] = r
        rows = kept
    _reseed(conn, score_id, rows, before, view)


def _same_bar(view, old_bar, fingerprint, old_region, taken):
    """The new bar with the same content as an old one: same region, then most
    overlap on its page, then same number; else None."""
    new_bars = view.bars or []
    candidates = [bar for bar in range(1, len(new_bars) + 1)
                  if new_bars[bar - 1].fingerprint == fingerprint and bar not in taken]
    if old_region is not None:
        keys = ("page", "x0", "y0", "x1", "y1")
        for bar in candidates:
            region = view.regions.get(bar)
            if region is not None and all(region[k] == old_region[k] for k in keys):
                return bar
        # Most shared area, so a repeat of the phrase on another system loses.
        best, best_overlap = None, 0.0
        for bar in candidates:
            region = view.regions.get(bar)
            if region is None or region["page"] != old_region["page"]:
                continue
            across = min(region["x1"], old_region["x1"]) - max(region["x0"], old_region["x0"])
            down = min(region["y1"], old_region["y1"]) - max(region["y0"], old_region["y0"])
            if across > 0 and down > 0 and across * down > best_overlap:
                best, best_overlap = bar, across * down
        if best is not None:
            return best
    return old_bar if old_bar in candidates else None


def after_content_change(conn, score_id, old, who, prepared=None):
    """Update the statuses after a hand edit is saved or discarded, in the caller's
    transaction. Without bars on both sides (alphaTex), every bar has changed."""
    view = load(conn, score_id, prepared)
    if view is None:
        _clear(conn, score_id)
        return
    before = _rows(conn, score_id)
    old_bars = old.bars if old is not None else None
    if old_bars is not None and view.bars is not None:
        mapping, unchanged = align([b.fingerprint for b in old_bars],
                                   [b.fingerprint for b in view.bars])
    else:
        mapping = {j: j for j in range(view.total)}
        unchanged = set()
    now = _now(conn)
    rows = {}
    for j in range(view.total):
        bar = j + 1
        row = before.get(mapping[j] + 1) if j in mapping else None
        if j in unchanged:
            if row is not None:
                rows[bar] = row
            continue
        adds_up = view.bars[j].adds_up if view.bars is not None else None
        status = row["status"] if row is not None else UNCHECKED
        kinds = {r["kind"] for r in view.issues.get(bar, ())}
        fingerprint = _fingerprint(view, bar)
        if kinds and kinds <= _ARITHMETIC and adds_up is True:
            new_status = FIXED
        elif status in CHECKED or (adds_up is False and status != TO_CHECK):
            new_status = TO_CHECK
        else:
            if row is not None:
                rows[bar] = {**row, "bar_hash": fingerprint}
            continue
        rows[bar] = _row(new_status, fingerprint, ORIGIN_EDIT, who,
                         row["note"] if row is not None else None, now)
    _reseed(conn, score_id, rows, before, view)


def repair(conn, score_id):
    """Reconcile statuses with a transcription changed by another route, inside
    the caller's transaction: a checked bar not known unchanged goes to check."""
    view = load(conn, score_id)
    if view is None:
        _clear(conn, score_id)
        return
    before = _rows(conn, score_id)
    now = _now(conn)
    rows = {}
    for bar, r in before.items():
        current = _fingerprint(view, bar)
        if r["status"] in CHECKED and (r["bar_hash"] is None or current is None
                                       or r["bar_hash"] != current):
            rows[bar] = _row(TO_CHECK, current, ORIGIN_EDIT, None, r["note"], now)
        else:
            rows[bar] = r
    _reseed(conn, score_id, rows, before, view)


def needs_repair(conn, score_id, view) -> bool:
    return conn.execute(
        "SELECT 1 FROM bar_reviews WHERE score_id = ? AND owner = ? "
        "AND transcription_stamp IS NOT ? LIMIT 1",
        (score_id, DEFAULT_OWNER, view.stamp if view is not None else None)).fetchone() is not None


def repair_stale() -> int:
    """Repair every score whose rows carry a stale stamp; returns how many.
    Run at startup: an older release can change transcriptions without moving a status."""
    conn = connect()
    stale = [r[0] for r in conn.execute(
        f"""SELECT DISTINCT r.score_id FROM bar_reviews r
            LEFT JOIN ({_shown_stamps()}) s ON s.score_id = r.score_id
            WHERE r.owner = ? AND (s.stamp IS NULL OR r.transcription_stamp IS NOT s.stamp)""",
        (DEFAULT_OWNER,))]
    for score_id in stale:
        with write_tx() as wconn:
            repair(wconn, score_id)
    if stale:
        log.info("brought the bar statuses of %d score(s) up to date with their "
                 "transcriptions", len(stale))
    return len(stale)


def normalise_review(*, bar, status, origin, bar_hash, reviewed_by, note, updated_at,
                     transcription_stamp):
    """One imported bar status as this module writes it; raises ValueError."""
    if not _is_int(bar) or bar < 1:
        raise ValueError("bar must be a whole number from 1")
    if status not in STATUSES:
        raise ValueError(f"status must be one of {', '.join(STATUSES)}")
    if origin not in {str(o) for o in ReviewOrigin}:
        raise ValueError(f"origin must be one of {', '.join(str(o) for o in ReviewOrigin)}")
    for name, value in (("bar_hash", bar_hash), ("reviewed_by", reviewed_by),
                        ("transcription_stamp", transcription_stamp)):
        if value is not None and not isinstance(value, str):
            raise ValueError(f"{name} must be text")
    if note is not None:
        if not isinstance(note, str):
            raise ValueError("note must be text")
        note = note.strip() or None
        if note is not None and len(note) > MAX_NOTE_CHARS:
            raise ValueError(f"note is longer than {MAX_NOTE_CHARS} characters")
    if not isinstance(updated_at, str) or not updated_at:
        raise ValueError("updated_at must be a timestamp")
    return {"bar": bar, "status": status, "origin": origin, "bar_hash": bar_hash,
            "reviewed_by": reviewed_by, "note": note, "updated_at": updated_at,
            "transcription_stamp": transcription_stamp}


def set_statuses(conn, score_id, view, bars, status, note, who, note_given):
    """Store a person's answer for `bars`, inside the caller's transaction.
    `note` replaces the stored note only when `note_given`; empty clears it."""
    before = _rows(conn, score_id)
    rows = dict(before)
    now = _now(conn)
    for bar in bars:
        previous = before.get(bar)
        rows[bar] = _row(status, _fingerprint(view, bar), ORIGIN_PERSON, who,
                         (note or None) if note_given else (
                             previous["note"] if previous else None), now)
    _write_rows(conn, score_id, rows, before, view.stamp)


def group_bars(view, statuses, pattern_key):
    """(answered, skipped) open bars for a group answer to `pattern_key`.
    A bar is answered only if every issue on it shares the key."""
    answered, skipped = [], []
    for bar, records in sorted(view.issues.items()):
        if statuses.get(bar, UNCHECKED) not in OPEN:
            continue
        keys = {r["pattern_key"] for r in records}
        if pattern_key not in keys:
            continue
        (answered if keys == {pattern_key} else skipped).append(bar)
    return answered, skipped


def statuses_of(conn, score_id) -> dict:
    return {bar: r["status"] for bar, r in _rows(conn, score_id).items()}


def proof_state(conn, score_id, view=None) -> dict | None:
    """The proof queue for one score, or None when it has no transcription.
    `view` is a load() of it already in hand."""
    view = view or load(conn, score_id)
    if view is None:
        return None
    rows = _rows(conn, score_id)
    bars = []
    counts = dict.fromkeys(STATUSES, 0)
    groups = {}
    for bar in range(1, view.total + 1):
        row = rows.get(bar)
        status = row["status"] if row is not None else UNCHECKED
        counts[status] += 1
        records = view.issues.get(bar, [])
        keys = {r["pattern_key"] for r in records}
        for record in records:
            key = record["pattern_key"]
            group = groups.setdefault(key, {
                "pattern_key": key, "kind": record["kind"], "issues": 0,
                "bars": [], "open_bars": [], "answerable_bars": [], "example": record})
            group["issues"] += 1
            if bar not in group["bars"]:
                group["bars"].append(bar)
                if status == TO_CHECK:
                    group["open_bars"].append(bar)
                if status in OPEN and keys == {key}:
                    group["answerable_bars"].append(bar)
        bars.append({
            "bar": bar, "measure_index": bar - 1, "status": status,
            "origin": row["origin"] if row is not None else None,
            "reviewed_by": row["reviewed_by"] if row is not None else None,
            "note": row["note"] if row is not None else None,
            "updated_at": row["updated_at"] if row is not None else None,
            "extracted_bar": view.origin.get(bar),
            "adds_up": view.bars[bar - 1].adds_up if view.bars else None,
            "region": view.regions.get(bar),
            "issues": records,
        })
    counts["checked"] = counts[FIXED] + counts[CONFIRMED]
    return {
        "score_id": score_id,
        "source": view.shown.source,
        "transcription_updated_at": view.shown.updated_at,
        "issues_recorded": view.issues_recorded,
        "bars_readable": view.bars is not None,
        "bars_total": view.total,
        "bars_with_issues": len(view.issues),
        "counts": counts,
        "bars": bars,
        "groups": sorted(groups.values(),
                         key=lambda g: (-len(g["bars"]), g["pattern_key"])),
    }


def _shown_stamps(where=""):
    """SQL for each score's shown stamp (edit, else extraction), loading no content."""
    return f"""
        SELECT score_id, COALESCE(
                   MAX(CASE WHEN source = 'edited' THEN source || ' ' || updated_at END),
                   MAX(CASE WHEN source = 'extracted' THEN source || ' ' || updated_at END)
               ) AS stamp
        FROM transcriptions {where} GROUP BY score_id"""


def library_counts(conn, score_ids) -> dict:
    """{score_id: (bars to check, bars checked)}; rows with a stale stamp are
    left out until repair()."""
    if not score_ids:
        return {}
    placeholders = ",".join("?" * len(score_ids))
    return {
        r["score_id"]: (r["to_check"], r["checked"])
        for r in conn.execute(
            f"""SELECT r.score_id,
                       SUM(r.status = 'to_check') AS to_check,
                       SUM(r.status IN ('fixed', 'confirmed')) AS checked
                FROM bar_reviews r
                JOIN ({_shown_stamps(f"WHERE score_id IN ({placeholders})")}) s
                  ON s.score_id = r.score_id AND s.stamp = r.transcription_stamp
                WHERE r.owner = ? AND r.score_id IN ({placeholders})
                GROUP BY r.score_id""",
            [*score_ids, DEFAULT_OWNER, *score_ids])
    }
