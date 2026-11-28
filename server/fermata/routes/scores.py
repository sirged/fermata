"""Library list routes: search and filter, read and edit one score, serve its file
and thumbnail. File moves, deletes and uploads are in routes/library.py."""

import re
from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse

from .. import practice, serving
from ..api_models import (
    MAX_DIFFICULTY,
    MAX_KEY_FIFTHS,
    MAX_TEMPO_BPM,
    MIN_DIFFICULTY,
    MIN_KEY_FIFTHS,
    MIN_TEMPO_BPM,
    CollectionOut,
    DuplicateGroupOut,
    ScoreOut,
    ScorePatch,
    SetlistOut,
    TagOut,
)
from ..db import DEFAULT_OWNER, connect, write_tx
from ..library_ops import _library_dir
from ..rows import _score_row
from ..thumbs import thumb_path
from ._common import TAG_LIBRARY, RowId, _live_score_row, _prune_unused_tags, _today, _with_tags
from .instruments import _instrument_row
from .setlists import _setlist_summary

router = APIRouter(prefix="/api")

VALID_KINDS = {"notation", "tab", "both", "unknown"}
VALID_PRACTICED = {"recent", "neglected"}
# "yes": has any transcription, extracted or edited; "no": the complement,
# which includes every score a scan found non-extractable.
VALID_TRANSCRIBED = {"yes", "no"}

# The library shows "2 sharps", never a key name (a signature doesn't say the
# mode), but a search for a key name finds its signature.
_SIGNATURE_WORDS = re.compile(r"^([0-7])\s*(sharps?|flats?|♯|♭|#)$")
_NO_SIGNATURE = {"no key signature", "no sharps or flats", "0 sharps", "0 flats"}
# A key name in words, in any case: "d major", "B flat minor", "F# min".
_KEY_IN_WORDS = re.compile(r"^([a-g])\s*(#|♯|b|♭|sharp|flat)?\s*(major|minor|maj|min)$")
# A key name written short, with a capital tonic: "Bb", "F#", "Em", "F#m".
_KEY_WRITTEN_SHORT = re.compile(r"^([A-G])(#|♯|b|♭)?(m)?$")
# Fifths of each major key on a natural, from F (-1) to B (5).
_MAJOR_FIFTHS = {"f": -1, "c": 0, "g": 1, "d": 2, "a": 3, "e": 4, "b": 5}


def _key_from_search(text: str) -> int | None:
    """The `fifths` count a search names, or None. A short form needs a capital and
    an accidental or "m" ("Bb", "Em"): "e" or "am" is too often the start of a word."""
    written = " ".join(text.split())
    lowered = written.lower()
    if lowered in _NO_SIGNATURE:
        return 0
    words = _SIGNATURE_WORDS.match(lowered)
    if words:
        count, sign = int(words[1]), words[2]
        return count if sign.startswith(("sharp", "♯", "#")) else -count
    in_words = _KEY_IN_WORDS.match(lowered)
    if in_words:
        tonic, accidental, mode = in_words.groups()
        minor = mode in ("minor", "min")
    else:
        short = _KEY_WRITTEN_SHORT.match(written)
        if not short or not (short[2] or short[3]):
            return None
        tonic, accidental, minor = short[1].lower(), short[2], bool(short[3])
    fifths = _MAJOR_FIFTHS[tonic]
    if accidental in ("#", "♯", "sharp"):
        fifths += 7
    elif accidental:
        fifths -= 7
    if minor:
        fifths -= 3
    return fifths if MIN_KEY_FIFTHS <= fifths <= MAX_KEY_FIFTHS else None


@router.get("/scores", tags=[TAG_LIBRARY], response_model=list[ScoreOut])
def list_scores(
    search: str = "",
    collection: str = "",
    kind: str = "",
    tag: str = "",
    favorite: bool = False,
    practiced: str = "",
    transcribed: str = "",
    key: Annotated[int | None, Query(ge=MIN_KEY_FIFTHS, le=MAX_KEY_FIFTHS)] = None,
    difficulty: Annotated[int | None, Query(ge=MIN_DIFFICULTY, le=MAX_DIFFICULTY)] = None,
    tempo_min: Annotated[int | None, Query(ge=MIN_TEMPO_BPM, le=MAX_TEMPO_BPM)] = None,
    tempo_max: Annotated[int | None, Query(ge=MIN_TEMPO_BPM, le=MAX_TEMPO_BPM)] = None,
    today: str | None = None,
):
    """The library, filtered and searched; `search` also matches a key ("2 sharps").
    `practiced` is 'recent' (14 days) or 'neglected' (on disk, not in 30), back from
    `today`. `key` is the fifths count (-7..7), `difficulty` 1-5, `tempo_min`/`tempo_max`
    bpm; `transcribed=no` includes PDFs judged non-extractable. Deleted ones are never listed."""
    if practiced and practiced not in VALID_PRACTICED:
        raise HTTPException(422, f"practiced must be one of {sorted(VALID_PRACTICED)}")
    if transcribed and transcribed not in VALID_TRANSCRIBED:
        raise HTTPException(422, f"transcribed must be one of {sorted(VALID_TRANSCRIBED)}")
    conn = connect()
    sql = "SELECT DISTINCT s.* FROM scores s"
    # Unconditional rather than a parameter, so no view built on this can
    # forget it and show a deleted score.
    where, params = ["s.deleted_at IS NULL"], []
    if tag:
        sql += " JOIN score_tags st ON st.score_id = s.id JOIN tags t ON t.id = st.tag_id"
        where.append("t.name = ?")
        params.append(tag)
    if search:
        matches = [
            "s.title LIKE ?",
            "s.composer LIKE ?",
            "s.source LIKE ?",
            "s.series LIKE ?",
            """EXISTS (SELECT 1 FROM score_tags sst JOIN tags stt ON stt.id = sst.tag_id
                       WHERE sst.score_id = s.id AND stt.name LIKE ?)""",
        ]
        params.extend([f"%{search}%"] * len(matches))
        fifths = _key_from_search(search)
        if fifths is not None:
            matches.append("s.key = ?")
            params.append(fifths)
        where.append(f"({' OR '.join(matches)})")
    if collection:
        where.append("s.collection = ?")
        params.append(collection)
    if kind:
        where.append("s.content_kind = ?")
        params.append(kind)
    if transcribed == "yes":
        where.append("EXISTS (SELECT 1 FROM transcriptions t WHERE t.score_id = s.id)")
    elif transcribed == "no":
        where.append("NOT EXISTS (SELECT 1 FROM transcriptions t WHERE t.score_id = s.id)")
    if favorite:
        where.append("s.favorite = 1")
    if key is not None:
        where.append("s.key = ?")
        params.append(key)
    if difficulty is not None:
        where.append("s.difficulty = ?")
        params.append(difficulty)
    if tempo_min is not None:
        where.append("s.tempo >= ?")
        params.append(tempo_min)
    if tempo_max is not None:
        where.append("s.tempo <= ?")
        params.append(tempo_max)
    # Windowed on the practice day, not the UTC timestamp, so this agrees with
    # the practice page and back-dated sessions count on their own day.
    if practiced == "recent":
        recent_cutoff = (_today(today) - timedelta(days=14)).isoformat()
        where.append(
            f"""s.id IN (SELECT p.score_id FROM practice_sessions p
                         WHERE p.owner = ?
                         GROUP BY p.score_id
                         HAVING MAX({practice.LOCAL_DATE_SQL}) >= ?)"""
        )
        params.extend([DEFAULT_OWNER, recent_cutoff])
    elif practiced == "neglected":
        # Missing files can't be practised, so they would head this list for ever.
        where.append("s.missing_since IS NULL")
        where.append(
            # NOT EXISTS, not NOT IN: score-less sessions put NULL in the set,
            # and NOT IN against a NULL is never true, so nothing would match.
            f"""(NOT EXISTS (SELECT 1 FROM practice_sessions p
                             WHERE p.owner = ? AND p.score_id = s.id)
                 OR s.id IN (SELECT p.score_id FROM practice_sessions p
                             WHERE p.owner = ?
                             GROUP BY p.score_id
                             HAVING MAX({practice.LOCAL_DATE_SQL}) < ?))"""
        )
        params.extend(
            [DEFAULT_OWNER, DEFAULT_OWNER, (_today(today) - timedelta(days=30)).isoformat()]
        )
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY s.title COLLATE NOCASE"
    rows = conn.execute(sql, params).fetchall()
    return _with_tags(conn, rows)


@router.get("/duplicates", tags=[TAG_LIBRARY], response_model=list[DuplicateGroupOut])
def list_duplicates():
    """Groups of scores with the same content, among files on disk."""
    conn = connect()
    dupes = conn.execute(
        """SELECT hash, COUNT(*) AS count FROM scores
           WHERE missing_since IS NULL AND deleted_at IS NULL
           GROUP BY hash HAVING COUNT(*) > 1
           ORDER BY count DESC, hash"""
    ).fetchall()
    groups = {d["hash"]: {"hash": d["hash"], "count": d["count"], "scores": []} for d in dupes}
    if not groups:
        return []
    rows = conn.execute(
        f"""SELECT * FROM scores WHERE hash IN ({",".join("?" * len(groups))})
            AND missing_since IS NULL AND deleted_at IS NULL ORDER BY path""",
        list(groups),
    ).fetchall()
    for score in _with_tags(conn, rows):
        groups[score["hash"]]["scores"].append(score)
    return list(groups.values())


@router.get("/collections", tags=[TAG_LIBRARY], response_model=list[CollectionOut])
def list_collections():
    """Every collection: `count` files on disk and `missing` the rest. One with nothing
    left on disk is still listed."""
    conn = connect()
    rows = conn.execute(
        """SELECT collection,
                  SUM(CASE WHEN missing_since IS NULL THEN 1 ELSE 0 END) AS count,
                  SUM(CASE WHEN missing_since IS NULL THEN 0 ELSE 1 END) AS missing
             FROM scores
            WHERE collection IS NOT NULL AND deleted_at IS NULL
         GROUP BY collection ORDER BY collection"""
    ).fetchall()
    return [dict(r) for r in rows]


@router.get("/tags", tags=[TAG_LIBRARY], response_model=list[TagOut])
def list_tags():
    """Every tag in use, and how many scores carry it; tags only on trashed scores are
    left out."""
    conn = connect()
    rows = conn.execute(
        """SELECT t.name, COUNT(s.id) AS count FROM tags t
           JOIN score_tags st ON st.tag_id = t.id
           JOIN scores s ON s.id = st.score_id AND s.deleted_at IS NULL
           GROUP BY t.id ORDER BY t.name"""
    ).fetchall()
    return [dict(r) for r in rows]


@router.get("/scores/{score_id}", tags=[TAG_LIBRARY], response_model=ScoreOut)
def get_score(score_id: RowId):
    """One score, with its tags, transcription flag and practice totals."""
    conn = connect()
    return _with_tags(conn, [_score_row(conn, score_id)])[0]


# Fields where an explicit null means "clear this", unlike the rest, which
# drop nulls (a title can't be cleared).
NULLABLE_PATCH_FIELDS = ("instrument_id", "key", "tempo", "difficulty")


@router.patch("/scores/{score_id}", tags=[TAG_LIBRARY], response_model=ScoreOut)
def patch_score(score_id: RowId, patch: ScorePatch):
    """Change fields on a score. `tags` replaces the set; null clears `instrument_id`,
    `key`, `tempo` or `difficulty`. Setting `display_only` removes transcriptions: a
    `409` if one is a hand edit, unless `discard_edits` is sent."""
    if patch.content_kind is not None and patch.content_kind not in VALID_KINDS:
        raise HTTPException(422, f"content_kind must be one of {sorted(VALID_KINDS)}")
    with write_tx() as conn:
        row = _live_score_row(conn, score_id, "change what it says")
        if patch.display_only and row["file_type"] != "pdf":
            raise HTTPException(422, "Only a PDF can be set not to be transcribed.")
        if patch.display_only and not row["display_only"]:
            _drop_transcription(conn, row, patch.discard_edits)
        # Only a PDF a scan could open has a page count.
        if patch.last_page is not None and row["pages"] and patch.last_page > row["pages"]:
            raise HTTPException(
                422,
                f"last_page {patch.last_page} is past the end of this score, which has "
                f"{row['pages']} page{'s' if row['pages'] != 1 else ''}",
            )
        if patch.instrument_id is not None:
            _instrument_row(conn, patch.instrument_id)
        fields = {
            k: v
            for k, v in patch.model_dump(exclude_none=True).items()
            if k not in ("tags", "discard_edits", *NULLABLE_PATCH_FIELDS)
        }
        for field in NULLABLE_PATCH_FIELDS:
            if field in patch.model_fields_set:
                fields[field] = getattr(patch, field)
        for flag in ("favorite", "display_only"):
            if flag in fields:
                fields[flag] = int(fields[flag])
        # 'user' stops a scan re-reading title and composer from the file;
        # nothing turns it back.
        if "title" in fields or "composer" in fields:
            fields["metadata_source"] = "user"
        if fields:
            sets = ", ".join(f"{k} = ?" for k in fields)
            conn.execute(
                f"UPDATE scores SET {sets} WHERE id = ?", [*fields.values(), score_id]
            )
        if patch.tags is not None:
            conn.execute("DELETE FROM score_tags WHERE score_id = ?", (score_id,))
            for name in {t.strip() for t in patch.tags if t.strip()}:
                conn.execute("INSERT OR IGNORE INTO tags(name) VALUES (?)", (name,))
                conn.execute(
                    """INSERT OR IGNORE INTO score_tags(score_id, tag_id)
                       SELECT ?, id FROM tags WHERE name = ?""",
                    (score_id, name),
                )
            _prune_unused_tags(conn)
    conn = connect()
    return _with_tags(conn, [_score_row(conn, score_id)])[0]


def _drop_transcription(conn, row, discard_edits: bool) -> None:
    """Remove a score's transcriptions and bar statuses as it is marked
    display only. A hand edit goes only when the request says so."""
    edited = conn.execute(
        "SELECT 1 FROM transcriptions WHERE score_id = ? AND source = 'edited'", (row["id"],)
    ).fetchone()
    if edited and not discard_edits:
        raise HTTPException(
            409,
            {
                "error": "has_edited_transcription",
                "message": (
                    f"{row['title']} has your own edits to its transcription. Setting it "
                    "not to be transcribed throws them away."
                ),
            },
        )
    conn.execute("DELETE FROM transcriptions WHERE score_id = ?", (row["id"],))
    conn.execute("DELETE FROM bar_reviews WHERE score_id = ?", (row["id"],))


@router.get("/scores/{score_id}/setlists", tags=[TAG_LIBRARY], response_model=list[SetlistOut])
def list_score_setlists(score_id: RowId):
    """The setlists this score is in, by name, each with its `score_count`.
    Answers for a score in the trash too, which is still a member."""
    conn = connect()
    _score_row(conn, score_id)
    rows = conn.execute(
        """SELECT sl.* FROM setlists sl
             JOIN setlist_scores ss ON ss.setlist_id = sl.id
            WHERE ss.score_id = ? AND sl.owner = ?
         ORDER BY sl.name COLLATE NOCASE, sl.id""",
        (score_id, DEFAULT_OWNER),
    ).fetchall()
    return [_setlist_summary(conn, r) for r in rows]


# By suffix, since file_type calls a compressed .mxl "musicxml" too. Guitar Pro
# has no registered type.
_SCORE_MEDIA_TYPES = {
    ".pdf": "application/pdf",
    ".musicxml": "application/vnd.recordare.musicxml+xml",
    ".mxl": "application/vnd.recordare.musicxml",
}
_OTHER_SCORE_MEDIA_TYPE = "application/octet-stream"


# No response_model: the body is the file. response_class=FileResponse keeps
# /openapi.json from offering application/json too.
@router.get(
    "/scores/{score_id}/file",
    tags=[TAG_LIBRARY],
    response_class=FileResponse,
    responses={
        200: {
            "content": {
                media: {} for media in (*_SCORE_MEDIA_TYPES.values(), _OTHER_SCORE_MEDIA_TYPE)
            }
        }
    },
)
def get_file(score_id: RowId, request: Request):
    """The score's own file under its registered type (Guitar Pro as an octet
    stream); 404 when it isn't where the library last saw it."""
    conn = connect()
    row = _score_row(conn, score_id)
    path = _library_dir() / row["path"]
    if not path.is_file():
        raise HTTPException(404, "file missing from library")
    media = _SCORE_MEDIA_TYPES.get(path.suffix.lower(), _OTHER_SCORE_MEDIA_TYPE)
    # A plain def, so this runs in the thread pool: the first request for a
    # file reads all of it for its hash.
    return serving.file_response(path, request.scope, media_type=media, filename=path.name)


@router.get(
    "/scores/{score_id}/thumb",
    tags=[TAG_LIBRARY],
    response_class=FileResponse,
    responses={200: {"content": {"image/png": {}}}},
)
def get_thumb(score_id: RowId, request: Request):
    """The score's cached first-page thumbnail, or 404 if none has been
    generated."""
    conn = connect()
    row = _score_row(conn, score_id)
    try:
        path = thumb_path(row["hash"])
    except ValueError:
        raise HTTPException(404, "no thumbnail") from None
    if not path.is_file():
        raise HTTPException(404, "no thumbnail")
    return serving.file_response(path, request.scope, media_type="image/png")
