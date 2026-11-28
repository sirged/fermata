"""What a scan may conclude from a walk of the library: an absence is a mark, never a
delete. Uses .gp files unless a test is about PDFs; any bytes do."""

import logging
import os
import shutil
import sqlite3
import time
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fermata import api, config, db, library_ops, scanner, thumbs


@pytest.fixture
def library(app_env, tmp_path, monkeypatch):
    """A throwaway library the scanner walks; scanner and thumbs bind their paths by value, so
    both are redirected."""
    root = tmp_path / "library"
    monkeypatch.setattr(scanner, "LIBRARY_DIR", root)
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", root)
    monkeypatch.setattr(thumbs, "CACHE_DIR", tmp_path / "config" / "cache")
    return root


@pytest.fixture
def client(library):
    """The router alone against the same throwaway library and database."""
    app = FastAPI()
    app.include_router(api.router)
    return TestClient(app)


def _wait_for_scan(timeout: float = 10.0) -> None:
    """Wait out a scan started through an endpoint (start_scan runs on a thread)."""
    deadline = time.monotonic() + timeout
    while scanner.scan_status()["scanning"]:
        if time.monotonic() > deadline:
            raise AssertionError("the scan did not finish")
        time.sleep(0.02)


def put(root, rel: str, content: bytes = b"a score") -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)


def rows(conn=None):
    conn = conn or db.connect()
    return {
        r["path"]: dict(r) for r in conn.execute("SELECT * FROM scores")
    }


def attach_irreplaceable_work(score_id: int, tag: str = "wedding") -> None:
    """Attach practice, a goal, a tag and an edited transcription: work no rescan can recreate."""
    conn = db.connect()
    conn.execute(
        """INSERT INTO practice_sessions(score_id, activity, started_at, local_date, seconds, note)
           VALUES (?, 'piece', datetime('now', '-1 day'), date('now', '-1 day'), 2400, 'felt rough')""",
        (score_id,),
    )
    conn.execute(
        """INSERT INTO practice_goals(period_start, period_end, target_days, scope, score_id, intent)
           VALUES (?, ?, 5, 'score', ?, 'get it to tempo')""",
        (f"2026-01-{score_id:02d}", f"2026-01-{score_id + 6:02d}", score_id),
    )
    conn.execute("INSERT OR IGNORE INTO tags(name) VALUES (?)", (tag,))
    conn.execute(
        """INSERT OR IGNORE INTO score_tags(score_id, tag_id)
           SELECT ?, id FROM tags WHERE name = ?""",
        (score_id, tag),
    )
    conn.execute(
        """INSERT INTO transcriptions(score_id, format, content, source)
           VALUES (?, 'alphatex', 'three hours of hand correction', 'edited')""",
        (score_id,),
    )
    conn.commit()


def irreplaceable_counts() -> dict:
    conn = db.connect()
    return {
        "sessions_about_a_piece": conn.execute(
            "SELECT COUNT(*) FROM practice_sessions WHERE score_id IS NOT NULL"
        ).fetchone()[0],
        "goals_about_a_piece": conn.execute(
            "SELECT COUNT(*) FROM practice_goals WHERE score_id IS NOT NULL"
        ).fetchone()[0],
        "tag_links": conn.execute("SELECT COUNT(*) FROM score_tags").fetchone()[0],
        "edited_transcriptions": conn.execute(
            "SELECT COUNT(*) FROM transcriptions WHERE source = 'edited'"
        ).fetchone()[0],
    }


def test_an_empty_library_with_scores_on_record_changes_nothing(library):
    """A scan that sees an empty folder (a missing bind mount) over scores on record changes
    nothing."""
    put(library, "Classical/Studio Piece.gp")
    put(library, "Classical/Prelude.gp", b"another score")
    scanner._scan()
    before = rows()
    assert len(before) == 2
    for row in before.values():
        attach_irreplaceable_work(row["id"])
    work = irreplaceable_counts()
    assert work == {
        "sessions_about_a_piece": 2,
        "goals_about_a_piece": 2,
        "tag_links": 2,
        "edited_transcriptions": 2,
    }

    for path in library.rglob("*.gp"):
        path.unlink()
    scanner._scan()

    status = scanner.scan_status()
    assert status["refused"] is True
    assert "no readable score files at all" in status["refused_reason"]
    assert str(library) in status["refused_reason"]
    assert rows() == before
    assert irreplaceable_counts() == work
    assert status["missing"] == 0


def test_a_genuinely_empty_library_on_a_first_run_is_not_a_fault(library):
    scanner._scan()
    status = scanner.scan_status()
    assert status["refused"] is False
    assert status["refused_reason"] is None
    assert status["total"] == 0
    assert rows() == {}


def test_a_library_folder_that_is_not_there_stops_the_scan_rather_than_emptying_it(
    library, monkeypatch
):
    """rglob over a missing path returns nothing rather than raising, so it needs an explicit
    check."""
    put(library, "Classical/Studio Piece.gp")
    scanner._scan()
    before = rows()
    assert len(before) == 1

    monkeypatch.setattr(scanner, "LIBRARY_DIR", library / "gone")
    scanner._scan()

    status = scanner.scan_status()
    assert status["refused"] is True
    assert "is not there, or is not a folder" in status["refused_reason"]
    assert rows() == before


def test_a_vanished_file_is_marked_missing_and_keeps_everything_hanging_off_it(library):
    """The row survives with missing_since set and its practice, tags and transcription still
    attached."""
    for n in range(4):
        put(library, f"Classical/Study {n}.gp", f"score {n}".encode())
    scanner._scan()
    gone_id = rows()["Classical/Study 0.gp"]["id"]
    attach_irreplaceable_work(gone_id)
    work = irreplaceable_counts()

    (library / "Classical" / "Study 0.gp").unlink()
    scanner._scan()

    status = scanner.scan_status()
    assert status["refused"] is False
    assert status["missing"] == 1
    after = rows()
    assert len(after) == 4, "the row must survive its file"
    assert after["Classical/Study 0.gp"]["id"] == gone_id
    assert after["Classical/Study 0.gp"]["missing_since"] is not None
    assert after["Classical/Study 1.gp"]["missing_since"] is None
    assert irreplaceable_counts() == work


def test_the_missing_mark_says_when_and_is_not_refreshed_by_later_scans(library):
    for n in range(4):
        put(library, f"Classical/Study {n}.gp", f"score {n}".encode())
    scanner._scan()
    (library / "Classical" / "Study 0.gp").unlink()
    scanner._scan()
    first = rows()["Classical/Study 0.gp"]["missing_since"]
    assert first is not None

    db.connect().execute(
        "UPDATE scores SET missing_since = '2020-01-01 00:00:00' WHERE path = ?",
        ("Classical/Study 0.gp",),
    )
    db.connect().commit()
    scanner._scan()

    assert rows()["Classical/Study 0.gp"]["missing_since"] == "2020-01-01 00:00:00"
    assert scanner.scan_status()["missing"] == 0


def test_nothing_in_the_scanner_deletes_a_score_row():
    """No scanner code path deletes a score row (three tables cascade from scores)."""
    source = (
        __import__("pathlib").Path(scanner.__file__).read_text(encoding="utf-8").upper()
    )
    assert "DELETE FROM SCORES" not in source


def test_a_file_that_comes_back_untouched_stops_being_missing(library):
    """_scan_file short-circuits on unchanged size and mtime, so the mark must clear before that
    shortcut."""
    for n in range(4):
        put(library, f"Classical/Study {n}.gp", f"score {n}".encode())
    scanner._scan()
    target = library / "Classical" / "Study 0.gp"
    content, stat = target.read_bytes(), target.stat()

    target.unlink()
    scanner._scan()
    assert rows()["Classical/Study 0.gp"]["missing_since"] is not None

    # Restored byte-for-byte with its mtime, as a remount presents it.
    target.write_bytes(content)
    import os

    os.utime(target, (stat.st_atime, stat.st_mtime))
    scanner._scan()

    row = rows()["Classical/Study 0.gp"]
    assert row["missing_since"] is None
    assert scanner.scan_status()["restored"] == 1


def test_a_file_that_comes_back_under_another_name_stops_being_missing(library):
    """A content-hash relink clears the mark but isn't counted as restored: matching on bytes is
    a guess about identity."""
    for n in range(4):
        put(library, f"Classical/Study {n}.gp", f"score {n}".encode())
    scanner._scan()
    original = rows()["Classical/Study 0.gp"]
    content = (library / "Classical" / "Study 0.gp").read_bytes()
    attach_irreplaceable_work(original["id"])
    work = irreplaceable_counts()

    (library / "Classical" / "Study 0.gp").unlink()
    scanner._scan()
    assert rows()["Classical/Study 0.gp"]["missing_since"] is not None

    put(library, "Baroque/Study 0.gp", content)
    scanner._scan()

    after = rows()
    assert "Classical/Study 0.gp" not in after
    assert after["Baroque/Study 0.gp"]["id"] == original["id"]
    assert after["Baroque/Study 0.gp"]["missing_since"] is None
    assert scanner.scan_status()["restored"] == 0, "a content-hash relink is not a remount"
    assert scanner.scan_status()["updated"] == 1
    assert irreplaceable_counts() == work


# Same-path content replacement (#298): title and composer follow new bytes,
# unless metadata_source is 'user'.


def _musicxml(title: str, composer: str) -> bytes:
    """Minimal MusicXML with a title and composer; .gp can't serve, as its metadata comes only
    from the path."""
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="3.1">
  <work><work-title>{title}</work-title></work>
  <identification>
    <creator type="composer">{composer}</creator>
  </identification>
  <part-list><score-part id="P1"><part-name>Music</part-name></score-part></part-list>
  <part id="P1"><measure number="1"><note><rest/><duration>4</duration></note></measure></part>
</score-partwise>
""".encode()


def test_a_same_path_replacement_updates_title_and_composer_from_the_new_bytes(library):
    put(library, "Classical/Piece.musicxml", _musicxml("Sound Waves", "A. Composer"))
    scanner._scan()
    before = rows()["Classical/Piece.musicxml"]
    assert (before["title"], before["composer"]) == ("Sound Waves", "A. Composer")
    assert before["metadata_source"] == "scan"

    put(library, "Classical/Piece.musicxml", _musicxml("Night Drive", "B. Writer"))
    scanner._scan()

    after = rows()["Classical/Piece.musicxml"]
    assert after["id"] == before["id"]
    assert (after["title"], after["composer"]) == ("Night Drive", "B. Writer")


def test_a_hand_edited_title_survives_a_same_path_replacement(client, library):
    put(library, "Classical/Piece.musicxml", _musicxml("Sound Waves", "A. Composer"))
    scanner._scan()
    score_id = rows()["Classical/Piece.musicxml"]["id"]

    resp = client.patch(f"/api/scores/{score_id}", json={"title": "My Own Title"})
    assert resp.status_code == 200
    edited = rows()["Classical/Piece.musicxml"]
    assert edited["title"] == "My Own Title"
    assert edited["metadata_source"] == "user"

    put(library, "Classical/Piece.musicxml", _musicxml("Night Drive", "B. Writer"))
    scanner._scan()

    after = rows()["Classical/Piece.musicxml"]
    assert after["id"] == score_id
    assert after["title"] == "My Own Title", "a hand-edited title must survive a rescan"
    # The whole row freezes once metadata_source is 'user', not just the edited field.
    assert after["composer"] == "A. Composer"


def test_a_hand_edited_composer_freezes_the_title_too(client, library):
    put(library, "Classical/Piece.musicxml", _musicxml("Sound Waves", "A. Composer"))
    scanner._scan()
    score_id = rows()["Classical/Piece.musicxml"]["id"]

    resp = client.patch(f"/api/scores/{score_id}", json={"composer": "My Own Composer"})
    assert resp.status_code == 200
    edited = rows()["Classical/Piece.musicxml"]
    assert edited["composer"] == "My Own Composer"
    assert edited["metadata_source"] == "user"

    put(library, "Classical/Piece.musicxml", _musicxml("Night Drive", "B. Writer"))
    scanner._scan()

    after = rows()["Classical/Piece.musicxml"]
    assert after["composer"] == "My Own Composer", "a hand-edited composer must survive a rescan"
    assert after["title"] == "Sound Waves", "title was never hand-edited, but freezes too"


def test_a_hand_edited_title_survives_a_rename_that_relinks_by_content(client, library):
    """The content-hash relink honours metadata_source too, and leaves it reading 'user'."""
    put(library, "Classical/Piece.musicxml", _musicxml("Sound Waves", "A. Composer"))
    scanner._scan()
    score_id = rows()["Classical/Piece.musicxml"]["id"]

    resp = client.patch(f"/api/scores/{score_id}", json={"title": "My Own Title"})
    assert resp.status_code == 200

    (library / "Classical" / "Piece.musicxml").rename(
        library / "Classical" / "Renamed.musicxml"
    )
    scanner._scan()

    after = rows()["Classical/Renamed.musicxml"]
    assert after["id"] == score_id
    assert after["title"] == "My Own Title", "a hand-edited title must survive a relink"
    assert after["metadata_source"] == "user", "must not come unstuck from a relink either"


def test_a_hand_set_kind_and_source_survive_a_move_made_outside_the_app(client, library):
    """content_kind and source aren't covered by metadata_source, so editing them alone leaves
    it 'scan'."""
    put(library, "Classical/Piece (Shop).gp", b"hand-set kind")
    scanner._scan()
    before = rows()["Classical/Piece (Shop).gp"]
    assert (before["source"], before["content_kind"]) == ("Shop", "unknown")

    resp = client.patch(
        f"/api/scores/{before['id']}", json={"content_kind": "notation", "source": "Hand"}
    )
    assert resp.status_code == 200, resp.text

    (library / "Moved").mkdir()
    (library / "Classical" / "Piece (Shop).gp").rename(library / "Moved" / "Piece (Shop).gp")
    scanner._scan()

    after = rows()["Moved/Piece (Shop).gp"]
    assert after["id"] == before["id"]
    assert after["content_kind"] == "notation"
    assert after["source"] == "Hand"
    assert after["collection"] == "Moved"


def test_a_scanned_kind_and_source_still_follow_a_rename_made_outside_the_app(library):
    """Untouched values are re-read from the new name: "Piece TAB (Shop).gp" files as tab from
    Shop."""
    put(library, "Classical/Piece.gp", b"scanned kind")
    scanner._scan()
    before = rows()["Classical/Piece.gp"]
    assert (before["source"], before["content_kind"]) == (None, "unknown")

    (library / "Classical" / "Piece.gp").rename(library / "Classical" / "Piece TAB (Shop).gp")
    scanner._scan()

    after = rows()["Classical/Piece TAB (Shop).gp"]
    assert after["id"] == before["id"]
    assert (after["source"], after["content_kind"]) == ("Shop", "tab")


def test_a_kind_read_from_the_pdf_creator_is_not_mistaken_for_a_hand_edit(library):
    """A Finale PDF scans as "both"; the old kind must be worked out with the PDF's metadata,
    not the path alone."""
    path = library / "Classical" / "Piece.pdf"
    path.parent.mkdir(parents=True)
    doc = thumbs.fitz.open()
    doc.new_page()
    doc.set_metadata({"creator": "Finale 27"})
    doc.save(path)
    doc.close()
    scanner._scan()
    before = rows()["Classical/Piece.pdf"]
    assert before["content_kind"] == "both"

    path.rename(library / "Classical" / "Piece TAB.pdf")
    scanner._scan()

    after = rows()["Classical/Piece TAB.pdf"]
    assert after["id"] == before["id"]
    assert after["content_kind"] == "tab"


def test_losing_more_than_half_the_library_in_one_pass_changes_nothing(library):
    """A partly readable folder is more likely than a library that halved itself."""
    for n in range(12):
        put(library, f"Classical/Study {n}.gp", f"score {n}".encode())
    scanner._scan()
    before = rows()
    assert len(before) == 12

    for n in range(7):
        (library / "Classical" / f"Study {n}.gp").unlink()
    scanner._scan()

    status = scanner.scan_status()
    assert status["refused"] is True
    assert "account for 5 of the 12 scores" in status["refused_reason"]
    assert "7 more would be marked missing" in status["refused_reason"]
    assert status["missing"] == 0
    assert rows() == before


def test_losing_less_than_half_the_library_is_believed(library):
    for n in range(12):
        put(library, f"Classical/Study {n}.gp", f"score {n}".encode())
    scanner._scan()

    for n in range(5):
        (library / "Classical" / f"Study {n}.gp").unlink()
    scanner._scan()

    status = scanner.scan_status()
    assert status["refused"] is False
    assert status["missing"] == 5
    marked = [r for r in rows().values() if r["missing_since"] is not None]
    assert len(marked) == 5


def test_exactly_half_is_on_the_refusing_side_of_the_line(library):
    """Half of twelve is refused: the comparison is >=."""
    for n in range(12):
        put(library, f"Classical/Study {n}.gp", f"score {n}".encode())
    scanner._scan()
    before = rows()

    for n in range(6):
        (library / "Classical" / f"Study {n}.gp").unlink()
    scanner._scan()

    assert scanner.scan_status()["refused"] is True
    assert rows() == before


def test_a_proportion_of_a_tiny_library_is_not_evidence_of_anything(library):
    """Below the floor only the zero-files test applies: three of four going is ordinary."""
    for n in range(4):
        put(library, f"Classical/Study {n}.gp", f"score {n}".encode())
    scanner._scan()

    for n in range(3):
        (library / "Classical" / f"Study {n}.gp").unlink()
    scanner._scan()

    status = scanner.scan_status()
    assert status["refused"] is False
    assert status["missing"] == 3
    assert len(rows()) == 4


def test_rows_already_missing_do_not_dilute_the_proportion(library):
    """Rows already marked missing don't buy permission to lose the rest."""
    for n in range(24):
        put(library, f"Classical/Study {n:02d}.gp", f"score {n}".encode())
    scanner._scan()
    # Four already missing from an earlier pass, under the line.
    for n in range(4):
        (library / "Classical" / f"Study {n:02d}.gp").unlink()
    scanner._scan()
    assert scanner.scan_status()["refused"] is False
    assert scanner.scan_status()["missing"] == 4

    for n in range(4, 14):
        (library / "Classical" / f"Study {n:02d}.gp").unlink()
    scanner._scan()

    status = scanner.scan_status()
    assert status["refused"] is True
    assert "account for 10 of the 24 scores" in status["refused_reason"]


def test_a_library_that_drains_slowly_below_the_floor_is_marked_and_not_refused(
    library,
):
    """Below the floor a library can drain a step at a time unrefused; each step is only a mark."""
    for n in range(6):
        put(library, f"Classical/Study {n}.gp", f"score {n}".encode())
    scanner._scan()
    for n in range(6):
        attach_irreplaceable_work(rows()[f"Classical/Study {n}.gp"]["id"], tag=f"t{n}")
    work = irreplaceable_counts()

    for n in range(5):
        (library / "Classical" / f"Study {n}.gp").unlink()
        scanner._scan()
        assert scanner.scan_status()["refused"] is False

    assert len(rows()) == 6
    assert sum(1 for r in rows().values() if r["missing_since"]) == 5
    assert irreplaceable_counts() == work

    # Zero files with scores on record is refused, floor or no floor.
    (library / "Classical" / "Study 5.gp").unlink()
    scanner._scan()
    assert scanner.scan_status()["refused"] is True
    assert sum(1 for r in rows().values() if r["missing_since"]) == 5


def test_a_mount_that_lands_on_the_wrong_folder_is_refused(library):
    """A mount on a different full folder: every stored path absent, every file new. The
    guard decides before any row is touched."""
    for n in range(12):
        put(library, f"Classical/Study {n:02d}.gp", f"score {n}".encode())
    scanner._scan()
    before = rows()
    assert len(before) == 12

    for path in library.rglob("*.gp"):
        path.unlink()
    for n in range(13):
        put(library, f"Someone Elses Music/Thing {n:02d}.gp", f"unrelated {n}".encode())
    scanner._scan()

    status = scanner.scan_status()
    assert status["refused"] is True
    assert "account for 0 of the 12 scores" in status["refused_reason"]
    # A refusal is a no-op, including for the files it did see.
    assert rows() == before
    assert (status["added"], status["updated"], status["missing"]) == (0, 0, 0)


def test_a_refused_scan_adds_nothing_even_though_it_saw_new_files(library):
    """A refusal is the no-op its message claims: no inserts, updates or relinks either."""
    for n in range(12):
        put(library, f"Classical/Study {n:02d}.gp", f"score {n}".encode())
    scanner._scan()
    before = rows()

    # Six of twelve go (over the line) while two new files arrive.
    for n in range(6):
        (library / "Classical" / f"Study {n:02d}.gp").unlink()
    put(library, "Classical/Brand New.gp", b"never seen before")
    put(library, "Classical/Also New.gp", b"nor this")
    scanner._scan()

    status = scanner.scan_status()
    assert status["refused"] is True
    assert (status["added"], status["updated"], status["missing"]) == (0, 0, 0)
    assert rows() == before, "a refused scan wrote something"


def test_a_whole_library_re_export_is_refused_rather_than_doubled(library):
    """Every file edited and moved in one pass is refused before anything is written, not
    doubled."""
    for n in range(12):
        put(library, f"Classical/Study {n:02d}.gp", f"score {n}".encode())
    scanner._scan()
    before = rows()

    for path in sorted(library.rglob("*.gp")):
        path.unlink()
    for n in range(12):
        put(library, f"Exports/Study {n:02d}.gp", f"score {n} re-engraved".encode())
    scanner._scan()

    assert scanner.scan_status()["refused"] is True
    assert rows() == before
    assert len(rows()) == 12, "no doubling"


def test_a_refusal_can_be_acknowledged_and_then_stops_refusing(library):
    """Without acknowledgement a refusal recomputes identically every pass, so it would be
    permanent."""
    for n in range(20):
        put(library, f"Classical/Study {n:02d}.gp", f"score {n}".encode())
    scanner._scan()
    for n in range(20):
        attach_irreplaceable_work(rows()[f"Classical/Study {n:02d}.gp"]["id"], tag=f"t{n}")
    work = irreplaceable_counts()

    for n in range(15):
        (library / "Classical" / f"Study {n:02d}.gp").unlink()
    scanner._scan()
    refused = scanner.scan_status()
    assert refused["refused"] is True
    assert refused["acknowledge_token"]
    assert refused["unmatched_count"] == 15
    assert len(refused["unmatched_paths"]) == 15

    scanner._scan()
    assert scanner.scan_status()["refused"] is True

    scanner._scan(acknowledge=refused["acknowledge_token"])
    acknowledged = scanner.scan_status()
    assert acknowledged["refused"] is False
    assert acknowledged["missing"] == 15
    assert len(rows()) == 20, "acknowledging marks; it never deletes"
    assert irreplaceable_counts() == work

    scanner._scan()
    assert scanner.scan_status()["refused"] is False
    assert scanner.scan_status()["missing"] == 0


def test_an_acknowledgement_for_different_evidence_does_not_apply(library):
    """The token names the exact unmatched paths, so stale consent doesn't apply."""
    for n in range(20):
        put(library, f"Classical/Study {n:02d}.gp", f"score {n}".encode())
    scanner._scan()
    for n in range(11):
        (library / "Classical" / f"Study {n:02d}.gp").unlink()
    scanner._scan()
    stale = scanner.scan_status()["acknowledge_token"]
    assert stale

    for n in range(11, 13):
        (library / "Classical" / f"Study {n:02d}.gp").unlink()
    before = rows()
    scanner._scan(acknowledge=stale)

    status = scanner.scan_status()
    assert status["refused"] is True
    assert status["acknowledge_token"] != stale
    assert rows() == before
    scanner._scan(acknowledge=status["acknowledge_token"])
    assert scanner.scan_status()["refused"] is False
    assert scanner.scan_status()["missing"] == 13


def test_a_token_is_the_same_across_restarts_for_the_same_evidence(library):
    """Startup scans repeat a refusal, so the token must be stable to be acted on."""
    for n in range(20):
        put(library, f"Classical/Study {n:02d}.gp", f"score {n}".encode())
    scanner._scan()
    for n in range(15):
        (library / "Classical" / f"Study {n:02d}.gp").unlink()
    scanner._scan()
    first = scanner.scan_status()["acknowledge_token"]
    scanner._scan()
    assert scanner.scan_status()["acknowledge_token"] == first


def test_the_endpoints_carry_a_refusal_and_take_the_acknowledgement(client, library):
    for n in range(20):
        put(library, f"Classical/Study {n:02d}.gp", f"score {n}".encode())
    scanner._scan()
    for n in range(15):
        (library / "Classical" / f"Study {n:02d}.gp").unlink()
    scanner._scan()

    status = client.get("/api/scan/status").json()
    assert status["refused"] is True
    assert status["unmatched_count"] == 15
    assert "confirm this message" in status["refused_reason"]

    wrong = client.post("/api/scan/acknowledge", json={"token": "0" * 40})
    assert wrong.status_code == 409
    assert "different set of missing files" in wrong.json()["detail"]

    accepted = client.post(
        "/api/scan/acknowledge", json={"token": status["acknowledge_token"]}
    )
    assert accepted.status_code == 200
    _wait_for_scan()
    assert scanner.scan_status()["refused"] is False
    assert scanner.scan_status()["missing"] == 15


def test_acknowledging_when_nothing_was_refused_is_a_conflict(client, library):
    put(library, "Classical/Studio Piece.gp")
    scanner._scan()
    assert scanner.scan_status()["refused"] is False
    res = client.post("/api/scan/acknowledge", json={"token": "0" * 40})
    assert res.status_code == 409
    assert "no refused scan" in res.json()["detail"]


def test_losing_the_library_a_half_at_a_time_is_refused_on_the_second_pass(library):
    """Measured against the high-water mark, so 24 can't go 12, 6, 3, 1 a pass at a time."""
    for n in range(24):
        put(library, f"Classical/Study {n:02d}.gp", f"score {n}".encode())
    scanner._scan()

    for n in range(11):
        (library / "Classical" / f"Study {n:02d}.gp").unlink()
    scanner._scan()
    assert scanner.scan_status()["refused"] is False
    assert scanner.scan_status()["missing"] == 11

    # Six of the thirteen left: under half of the remainder, over half cumulatively.
    for n in range(11, 17):
        (library / "Classical" / f"Study {n:02d}.gp").unlink()
    scanner._scan()

    status = scanner.scan_status()
    assert status["refused"] is True
    assert "account for 7 of the 24 scores" in status["refused_reason"]
    assert status["missing"] == 0
    assert sum(1 for r in rows().values() if r["missing_since"]) == 11


def test_acknowledging_a_smaller_library_stops_it_being_asked_about_again(library):
    """Acknowledging lowers the high-water mark, or the cumulative test would trip on every
    later scan."""
    for n in range(24):
        put(library, f"Classical/Study {n:02d}.gp", f"score {n}".encode())
    scanner._scan()
    for n in range(18):
        (library / "Classical" / f"Study {n:02d}.gp").unlink()
    scanner._scan()
    token = scanner.scan_status()["acknowledge_token"]
    scanner._scan(acknowledge=token)
    assert scanner.scan_status()["missing"] == 18

    # A further ordinary loss isn't judged against the library before the pruning was accepted.
    (library / "Classical" / "Study 18.gp").unlink()
    scanner._scan()
    assert scanner.scan_status()["refused"] is False
    assert scanner.scan_status()["missing"] == 1


def test_an_acknowledged_pruning_is_not_asked_about_again_at_any_size(library):
    """Above the floor, rows confirmed absent don't count against later scans."""
    for n in range(40):
        put(library, f"Classical/Study {n:02d}.gp", f"score {n}".encode())
    scanner._scan()
    for n in range(30):
        (library / "Classical" / f"Study {n:02d}.gp").unlink()
    scanner._scan()
    token = scanner.scan_status()["acknowledge_token"]
    assert token
    scanner._scan(acknowledge=token)
    assert scanner.scan_status()["missing"] == 30

    # Ten left and the mark still above the floor: each further loss is accepted.
    for n in range(30, 33):
        (library / "Classical" / f"Study {n:02d}.gp").unlink()
        scanner._scan()
        status = scanner.scan_status()
        assert status["refused"] is False, status["refused_reason"]
        assert status["missing"] == 1


def test_a_library_that_is_already_mostly_marked_is_not_refused_every_scan(library):
    """Once the marks are made, a scan that changes nothing doesn't keep refusing."""
    for n in range(20):
        put(library, f"Classical/Study {n:02d}.gp", f"score {n}".encode())
    scanner._scan()
    for n in range(15):
        (library / "Classical" / f"Study {n:02d}.gp").unlink()
    scanner._scan()
    scanner._scan(acknowledge=scanner.scan_status()["acknowledge_token"])
    assert sum(1 for r in rows().values() if r["missing_since"]) == 15

    for _ in range(3):
        scanner._scan()
        status = scanner.scan_status()
        assert status["refused"] is False, status["refused_reason"]
        assert status["missing"] == 0
        assert status["refused_reason"] is None


def test_the_guard_is_quiet_whenever_a_pass_would_change_nothing():
    """A scan can't reach this state (an acknowledgement lowers the high-water mark),
    so it's tested at the function."""
    assert scanner._implausible(found=5, believed_present=5, unmatched=0, high_water=200) is None
    assert scanner._implausible(found=0, believed_present=0, unmatched=0, high_water=200) is None
    assert scanner._implausible(found=99, believed_present=100, unmatched=1, high_water=100) is None
    # The same figures with something to mark do refuse.
    assert scanner._implausible(found=5, believed_present=5, unmatched=1, high_water=200) is not None


def test_the_guard_below_its_floor_only_refuses_an_empty_library():
    """Below the floor only an empty library is refused."""
    assert scanner._implausible(found=1, believed_present=4, unmatched=3, high_water=4) is None
    assert scanner._implausible(found=0, believed_present=4, unmatched=4, high_water=4) is not None
    # One above the floor, the same proportion refuses.
    assert scanner._implausible(found=3, believed_present=12, unmatched=9, high_water=12) is not None


def test_the_high_water_mark_is_not_a_user_setting(client, library):
    """Kept in settings to outlive restarts, but neither readable nor writable as a setting."""
    for n in range(4):
        put(library, f"Classical/Study {n}.gp", f"score {n}".encode())
    scanner._scan()
    stored = db.connect().execute(
        "SELECT value FROM settings WHERE key = ?", (scanner.HIGH_WATER_KEY,)
    ).fetchone()
    assert stored["value"] == "4"

    assert scanner.HIGH_WATER_KEY not in client.get("/api/settings").json()
    rejected = client.put("/api/settings", json={scanner.HIGH_WATER_KEY: "1"})
    assert rejected.status_code == 422


def test_a_file_edited_and_moved_in_the_same_pass_loses_nothing(library):
    """The hash changed so no relink matches; the old row is marked and keeps its work."""
    for n in range(4):
        put(library, f"Classical/Study {n}.gp", f"score {n}".encode())
    scanner._scan()
    edited_id = rows()["Classical/Study 0.gp"]["id"]
    attach_irreplaceable_work(edited_id)
    work = irreplaceable_counts()

    (library / "Classical" / "Study 0.gp").unlink()
    put(library, "Baroque/Study Zero.gp", b"score 0 with a correction")
    scanner._scan()

    assert scanner.scan_status()["refused"] is False
    after = rows()
    # Not known to be the same piece, so both rows are kept.
    assert after["Classical/Study 0.gp"]["id"] == edited_id
    assert after["Classical/Study 0.gp"]["missing_since"] is not None
    assert after["Baroque/Study Zero.gp"]["missing_since"] is None
    assert irreplaceable_counts() == work


def test_duplicate_content_that_moves_together_loses_nothing(library):
    """Two copies moving together give two relink candidates, so both are marked."""
    same = b"the very same arrangement"
    put(library, "Classical/Prelude.gp", same)
    put(library, "Classical/Prelude copy.gp", same)
    for n in range(2):
        put(library, f"Classical/Study {n}.gp", f"score {n}".encode())
    scanner._scan()
    before = rows()
    for path in ("Classical/Prelude.gp", "Classical/Prelude copy.gp"):
        attach_irreplaceable_work(before[path]["id"], tag=f"tag for {path}")
    work = irreplaceable_counts()
    assert work["edited_transcriptions"] == 2

    (library / "Classical").rename(library / "Baroque")
    scanner._scan()

    assert scanner.scan_status()["refused"] is False
    after = rows()
    for path in ("Classical/Prelude.gp", "Classical/Prelude copy.gp"):
        assert after[path]["id"] == before[path]["id"]
        assert after[path]["missing_since"] is not None
    assert irreplaceable_counts() == work


def test_a_scan_that_marks_scores_missing_says_so_at_warning_level(library, caplog):
    """The log is the only record of a startup scan, so it names the counts and some paths."""
    for n in range(12):
        put(library, f"Classical/Study {n}.gp", f"score {n}".encode())
    scanner._scan()

    for n in range(5):
        (library / "Classical" / f"Study {n}.gp").unlink()
    with caplog.at_level(logging.WARNING, logger="fermata.scanner"):
        scanner._scan()

    warnings = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert len(warnings) == 1
    message = warnings[0].getMessage()
    assert "marked 5 of 12 scores missing" in message
    assert "Nothing has been deleted" in message
    assert "Classical/Study 0.gp" in message


def test_a_quiet_scan_does_not_cry_wolf(library, caplog):
    """A scan that took nothing away logs no warning."""
    for n in range(4):
        put(library, f"Classical/Study {n}.gp", f"score {n}".encode())
    with caplog.at_level(logging.WARNING, logger="fermata.scanner"):
        scanner._scan()
    assert [r for r in caplog.records if r.levelno >= logging.WARNING] == []


def test_a_refused_scan_is_an_error_in_the_log_as_well_as_a_flag(library, caplog):
    for n in range(4):
        put(library, f"Classical/Study {n}.gp", f"score {n}".encode())
    scanner._scan()
    for n in range(4):
        (library / "Classical" / f"Study {n}.gp").unlink()
    with caplog.at_level(logging.ERROR, logger="fermata.scanner"):
        scanner._scan()

    errors = [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert len(errors) == 1
    assert "did not reconcile the library" in errors[0].getMessage()


def test_the_scan_status_endpoint_carries_the_refusal(client, library):
    put(library, "Classical/Studio Piece.gp")
    scanner._scan()
    (library / "Classical" / "Studio Piece.gp").unlink()
    scanner._scan()

    body = client.get("/api/scan/status").json()
    assert body["refused"] is True
    assert "no readable score files at all" in body["refused_reason"]


def test_a_missing_score_still_appears_in_the_library_and_answers_to_its_id(
    client, library
):
    """Nothing filters on missing_since in the library list; the row is listed, flagged, with
    its work."""
    for n in range(4):
        put(library, f"Classical/Study {n}.gp", f"score {n}".encode())
    scanner._scan()
    gone_id = rows()["Classical/Study 0.gp"]["id"]
    attach_irreplaceable_work(gone_id)
    (library / "Classical" / "Study 0.gp").unlink()
    scanner._scan()

    listed = client.get("/api/scores").json()
    assert len(listed) == 4
    entry = next(s for s in listed if s["id"] == gone_id)
    assert entry["missing_since"] is not None
    assert entry["tags"] == ["wedding"]
    assert entry["practice_seconds"] == 2400
    assert entry["has_transcription"] is True

    one = client.get(f"/api/scores/{gone_id}").json()
    assert one["missing_since"] == entry["missing_since"]
    # The file 404s; the score doesn't.
    assert client.get(f"/api/scores/{gone_id}/file").status_code == 404
    assert client.get(f"/api/scores/{gone_id}").status_code == 200


def test_the_library_views_still_answer_with_missing_scores_present(client, library):
    """A missing score is left out of the neglected view only; it stays in the list and its
    collection counts it as missing."""
    for n in range(4):
        put(library, f"Classical/Study {n}.gp", f"score {n}".encode())
    scanner._scan()
    practised_id = rows()["Classical/Study 1.gp"]["id"]
    attach_irreplaceable_work(practised_id)
    (library / "Classical" / "Study 0.gp").unlink()
    scanner._scan()

    # A missing score can't be practised, so it would head this list for ever.
    neglected = client.get("/api/scores?practiced=neglected").json()
    assert {s["path"] for s in neglected} == {
        "Classical/Study 2.gp",
        "Classical/Study 3.gp",
    }
    assert "Classical/Study 0.gp" in {s["path"] for s in client.get("/api/scores").json()}
    assert client.get("/api/collections").json() == [
        {"collection": "Classical", "count": 3, "missing": 1}
    ]
    assert client.get("/api/tags").json() == [{"name": "wedding", "count": 1}]


def test_the_duplicates_view_counts_files_and_not_marks(client, library):
    """The view is about files on disk, so a marked row isn't counted as a copy."""
    same = b"the very same arrangement"
    put(library, "Classical/Prelude.gp", same)
    put(library, "Classical/Prelude copy.gp", same)
    put(library, "Classical/Study.gp", b"something else")
    scanner._scan()
    assert [g["count"] for g in client.get("/api/duplicates").json()] == [2]

    (library / "Classical").rename(library / "Baroque")
    scanner._scan()

    groups = client.get("/api/duplicates").json()
    assert [g["count"] for g in groups] == [2], "a marked row is not a copy of anything"
    assert {s["path"] for s in groups[0]["scores"]} == {
        "Baroque/Prelude.gp",
        "Baroque/Prelude copy.gp",
    }
    # Every row is still there: two marked, two new, and Study.
    assert len(rows()) == 5


def test_a_ghost_collection_is_shown_as_empty_rather_than_as_full(client, library):
    """A collection left with only marked rows is listed with a count of 0 (it takes
    duplicate content to leave one)."""
    same = b"the very same arrangement"
    put(library, "Classical/Prelude.gp", same)
    put(library, "Classical/Prelude copy.gp", same)
    put(library, "Classical/Study.gp", b"something else")
    scanner._scan()
    assert client.get("/api/collections").json() == [
        {"collection": "Classical", "count": 3, "missing": 0}
    ]

    (library / "Classical").rename(library / "Baroque")
    scanner._scan()

    assert client.get("/api/collections").json() == [
        # Study relinked with the folder; the two copies couldn't be told apart.
        {"collection": "Baroque", "count": 3, "missing": 0},
        {"collection": "Classical", "count": 0, "missing": 2},
    ]


def test_a_pass_that_both_marks_and_adds_says_the_history_is_on_the_other_row(
    library, caplog
):
    """Marks plus inserts mean moves the relink couldn't match; the history stays on the old
    rows."""
    same = b"the very same arrangement"
    put(library, "Classical/Prelude.gp", same)
    put(library, "Classical/Prelude copy.gp", same)
    put(library, "Classical/Study.gp", b"something else")
    scanner._scan()

    (library / "Classical").rename(library / "Baroque")
    with caplog.at_level(logging.WARNING, logger="fermata.scanner"):
        scanner._scan()

    status = scanner.scan_status()
    assert status["missing"] == 2 and status["added"] == 2
    assert status["unmatched_moves"] == 2
    messages = " ".join(r.getMessage() for r in caplog.records)
    assert "couldn't match to their existing scores" in messages
    assert "not on the new one" in messages


def _one_page_pdf(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = thumbs.fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), path.name)
    doc.save(path)
    doc.close()


def test_a_wiped_thumbnail_cache_is_refilled_by_the_next_scan(client, library, tmp_path):
    """The unchanged-file shortcut must refill a wiped cache, or /thumb 404s for good."""
    _one_page_pdf(library / "Classical" / "Study.pdf")
    scanner._scan()
    score = client.get("/api/scores").json()[0]
    assert client.get(f"/api/scores/{score['id']}/thumb").status_code == 200

    shutil.rmtree(tmp_path / "config" / "cache" / "thumbs")
    assert client.get(f"/api/scores/{score['id']}/thumb").status_code == 404
    scanner._scan()

    assert client.get(f"/api/scores/{score['id']}/thumb").status_code == 200
    # The file was unchanged, so it isn't counted as an update.
    assert scanner.scan_status()["updated"] == 0


def test_a_thumbnail_render_that_failed_is_tried_again_and_leaves_no_partial_file(
    library, monkeypatch
):
    """A half-written thumbnail doesn't count as cached."""
    _one_page_pdf(library / "Classical" / "Study.pdf")
    real_save = thumbs.fitz.Pixmap.save

    def half_written(self, filename, *args, **kwargs):
        Path(filename).write_bytes(b"\x89PNG-truncated")
        raise RuntimeError("disk full")

    monkeypatch.setattr(thumbs.fitz.Pixmap, "save", half_written)
    scanner._scan()
    score_hash = rows()["Classical/Study.pdf"]["hash"]
    assert not thumbs.thumb_path(score_hash).exists()
    assert list(thumbs.thumb_path(score_hash).parent.iterdir()) == []

    monkeypatch.setattr(thumbs.fitz.Pixmap, "save", real_save)
    scanner._scan()

    out = thumbs.thumb_path(score_hash)
    assert out.read_bytes().startswith(b"\x89PNG\r\n")


def test_a_page_count_that_could_not_be_read_is_read_again_by_the_next_scan(
    library, monkeypatch
):
    _one_page_pdf(library / "Classical" / "Study.pdf")
    real_info = scanner.pdf_info
    monkeypatch.setattr(scanner, "pdf_info", lambda path: (0, None, None))
    scanner._scan()
    assert rows()["Classical/Study.pdf"]["pages"] == 0

    monkeypatch.setattr(scanner, "pdf_info", real_info)
    scanner._scan()

    assert rows()["Classical/Study.pdf"]["pages"] == 1
    # The file was unchanged, so it isn't counted as an update.
    assert scanner.scan_status()["updated"] == 0


def test_an_unreadable_pdf_is_opened_once_by_a_scan_of_it_unchanged(library, monkeypatch):
    path = library / "Classical" / "Broken.pdf"
    put(library, "Classical/Broken.pdf", b"not a PDF at all")
    scanner._scan()
    assert rows()["Classical/Broken.pdf"]["pages"] == 0
    real_open = thumbs.fitz.open
    opened = []

    def counting(*args, **kwargs):
        opened.append(args[0] if args else None)
        return real_open(*args, **kwargs)

    monkeypatch.setattr(thumbs.fitz, "open", counting)
    scanner._scan()

    assert opened == [path]


def _pdf_saying(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = thumbs.fitz.open()
    doc.new_page().insert_text((72, 72), text)
    doc.save(path)
    doc.close()


def _replace_with_pdf_saying(path: Path, text: str) -> None:
    before = path.stat().st_mtime
    _pdf_saying(path, text)
    os.utime(path, (before + 10, before + 10))


def test_replacing_a_file_at_the_same_path_drops_the_old_thumbnail(library):
    path = library / "Classical" / "Study.pdf"
    _pdf_saying(path, "first edition")
    scanner._scan()
    old_hash = rows()["Classical/Study.pdf"]["hash"]
    assert thumbs.thumb_path(old_hash).exists()

    _replace_with_pdf_saying(path, "second edition")
    scanner._scan()

    new_hash = rows()["Classical/Study.pdf"]["hash"]
    assert new_hash != old_hash
    assert thumbs.thumb_path(new_hash).exists()
    assert not thumbs.thumb_path(old_hash).exists()


def test_a_replaced_files_thumbnail_is_kept_while_a_copy_still_has_that_hash(library):
    path = library / "Classical" / "Study.pdf"
    _pdf_saying(path, "first edition")
    shutil.copyfile(path, library / "Archive.pdf")
    scanner._scan()
    old_hash = rows()["Classical/Study.pdf"]["hash"]
    assert rows()["Archive.pdf"]["hash"] == old_hash

    _replace_with_pdf_saying(path, "second edition")
    scanner._scan()

    assert rows()["Classical/Study.pdf"]["hash"] != old_hash
    assert thumbs.thumb_path(old_hash).exists()


def test_a_thumbnail_folder_that_cannot_be_made_is_not_a_scan_error(library, tmp_path):
    """Every PDF asks for its thumbnail on every scan, so a cache that cannot
    be written must cost the thumbnails and nothing else."""
    _one_page_pdf(library / "Classical" / "Study.pdf")
    cache = tmp_path / "config" / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    (cache / "thumbs").write_bytes(b"a file where the folder should be")

    scanner._scan()
    assert scanner.scan_status()["errors"] == 0
    assert "Classical/Study.pdf" in rows()

    scanner._scan()
    assert scanner.scan_status()["errors"] == 0


def test_a_missing_library_folder_is_refused_rather_than_created(tmp_path, monkeypatch):
    """ensure_dirs doesn't create the library: an empty one is the evidence an empty-looking
    scan is made of."""
    absent = tmp_path / "library"
    monkeypatch.setattr(config, "LIBRARY_DIR", absent)
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path / "config")
    monkeypatch.setattr(config, "CACHE_DIR", tmp_path / "config" / "cache")

    with pytest.raises(RuntimeError) as raised:
        config.ensure_dirs()

    assert "is not there" in str(raised.value)
    assert str(absent) in str(raised.value)
    assert not absent.exists(), "the folder must not have been created"


def test_a_library_path_that_is_a_file_is_refused_and_says_which_it_is(
    tmp_path, monkeypatch
):
    """A typo'd FERMATA_LIBRARY, or a volume mounted onto the wrong target."""
    not_a_folder = tmp_path / "library"
    not_a_folder.write_text("not a folder")
    monkeypatch.setattr(config, "LIBRARY_DIR", not_a_folder)
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path / "config")
    monkeypatch.setattr(config, "CACHE_DIR", tmp_path / "config" / "cache")

    with pytest.raises(RuntimeError) as raised:
        config.ensure_dirs()
    assert "is a file, not a folder" in str(raised.value)


def test_an_upload_will_not_recreate_the_library_folder_either(client, library, monkeypatch):
    """mkdir(parents=True) would create the root on its way to the subfolder."""
    gone = library.parent / "unmounted"
    monkeypatch.setattr(library_ops, "LIBRARY_DIR", gone)

    res = client.post(
        "/api/upload?folder=Uploads",
        files={"file": ("thing.gp", b"a score", "application/octet-stream")},
    )

    assert res.status_code == 503
    assert "is not there" in res.json()["detail"]
    assert not gone.exists(), "the upload created the library folder"


# Refuse-or-replace on an upload that collides with an existing file (#293).


def _upload(client, name: str, content: bytes, *, folder: str = "Uploads", replace: bool = False):
    return client.post(
        f"/api/upload?folder={folder}&replace={'true' if replace else 'false'}",
        files={"file": (name, content, "application/octet-stream")},
    )


def test_uploading_the_same_name_twice_is_refused_with_409_naming_the_path(client, library):
    first = _upload(client, "collide.gp", b"the first bytes")
    assert first.status_code == 200
    body = first.json()
    assert body["saved"] == "Uploads/collide.gp"
    assert body["replaced"] is False

    second = _upload(client, "collide.gp", b"a second set of bytes")

    assert second.status_code == 409
    assert "Uploads/collide.gp" in second.json()["detail"]
    # Unchanged: the refusal is checked before anything is opened for writing.
    assert (library / "Uploads" / "collide.gp").read_bytes() == b"the first bytes"


def test_replace_true_overwrites_and_the_receipt_says_so(client, library):
    _upload(client, "collide-replace.gp", b"original bytes")
    # Every upload starts a scan; drain it so the replace can't get a 409 of its own.
    _wait_for_scan()

    replaced = _upload(client, "collide-replace.gp", b"replacement bytes", replace=True)

    assert replaced.status_code == 200
    body = replaced.json()
    assert body["saved"] == "Uploads/collide-replace.gp"
    assert body["replaced"] is True
    assert (library / "Uploads" / "collide-replace.gp").read_bytes() == b"replacement bytes"


def test_a_fresh_upload_is_not_held_against_a_running_scan(client, library, monkeypatch):
    """An upload only writes at a path the client named, so it can't invalidate a scan's listing."""
    monkeypatch.setitem(scanner._state, "scanning", True)

    res = _upload(client, "fresh-during-scan.gp", b"bytes")

    assert res.status_code == 200
    assert res.json() == {"saved": "Uploads/fresh-during-scan.gp", "replaced": False}


def test_a_replace_is_also_not_held_against_a_running_scan(client, library, monkeypatch):
    """A replace also writes only at the path the request named, so it isn't held either."""
    _upload(client, "collide-during-scan.gp", b"original bytes")
    _wait_for_scan()
    monkeypatch.setitem(scanner._state, "scanning", True)

    res = _upload(client, "collide-during-scan.gp", b"new bytes", replace=True)

    assert res.status_code == 200
    assert res.json() == {"saved": "Uploads/collide-during-scan.gp", "replaced": True}
    assert (library / "Uploads" / "collide-during-scan.gp").read_bytes() == b"new bytes"


def test_the_config_folder_is_still_ours_to_create(tmp_path, monkeypatch):
    """The config folder is Fermata's own storage, so unlike the library it is created."""
    library = tmp_path / "library"
    library.mkdir()
    monkeypatch.setattr(config, "LIBRARY_DIR", library)
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path / "config")
    monkeypatch.setattr(config, "CACHE_DIR", tmp_path / "config" / "cache")

    config.ensure_dirs()

    assert (tmp_path / "config").is_dir()
    assert (tmp_path / "config" / "cache").is_dir()


def _previous_release_database(path, monkeypatch):
    """A version-3 database from the real init_db with missing_since removed, not a
    hand-written schema that could drift from the previous release."""
    previous_schema = db.SCHEMA.replace("    missing_since TEXT,\n", "")
    assert previous_schema != db.SCHEMA, "the column is no longer in SCHEMA as spelled here"
    previous_additions = {
        table: {
            column: definition
            for column, definition in columns.items()
            if column != "missing_since"
        }
        for table, columns in db.COLUMN_ADDITIONS.items()
    }
    monkeypatch.setattr(db, "SCHEMA", previous_schema)
    monkeypatch.setattr(db, "COLUMN_ADDITIONS", previous_additions)
    monkeypatch.setattr(db, "SCHEMA_VERSION", 3)
    monkeypatch.setattr(db, "DB_PATH", path)
    db._local.conn = None
    db.init_db()
    conn = db.connect()
    assert "missing_since" not in {
        r["name"] for r in conn.execute("PRAGMA table_info(scores)")
    }
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 3
    return conn


def test_an_existing_database_with_real_rows_gains_the_column_and_keeps_everything(
    tmp_path, monkeypatch
):
    """Rows in every table hanging off a score survive the upgrade to the current schema."""
    path = tmp_path / "existing.db"
    conn = _previous_release_database(path, monkeypatch)
    conn.execute(
        """INSERT INTO scores(id, title, path, file_type, hash, size, mtime, favorite, last_page)
           VALUES (1, 'Studio Piece', 'Classical/Studio Piece.pdf', 'pdf', 'abc', 11, 1.5, 1, 4)"""
    )
    conn.execute(
        """INSERT INTO scores(id, title, path, file_type, hash, size, mtime)
           VALUES (2, 'Prelude', 'Classical/Prelude.pdf', 'pdf', 'def', 22, 2.5)"""
    )
    conn.execute(
        """INSERT INTO practice_sessions(id, score_id, activity, started_at, local_date, seconds, note)
           VALUES (7, 1, 'piece', '2026-08-01T19:00:00', '2026-08-01', 2400, 'felt rough')"""
    )
    conn.execute(
        """INSERT INTO practice_goals(id, period_start, period_end, target_days, scope, score_id, intent)
           VALUES (3, '2026-07-27', '2026-08-02', 5, 'score', 1, 'get it to tempo')"""
    )
    conn.execute("INSERT INTO tags(id, name) VALUES (5, 'wedding')")
    conn.execute("INSERT INTO score_tags(score_id, tag_id) VALUES (1, 5)")
    conn.execute(
        """INSERT INTO transcriptions(id, score_id, format, content, source)
           VALUES (9, 1, 'alphatex', 'three hours of hand correction', 'edited')"""
    )
    conn.commit()
    db._local.conn = None

    monkeypatch.undo()
    monkeypatch.setattr(db, "DB_PATH", path)
    db._local.conn = None
    db.init_db()
    conn = db.connect()

    scores = {r["path"]: dict(r) for r in conn.execute("SELECT * FROM scores")}
    assert set(scores) == {"Classical/Studio Piece.pdf", "Classical/Prelude.pdf"}
    study = scores["Classical/Studio Piece.pdf"]
    # NULL is right for older rows: that scanner deleted absent rows, so all were present.
    assert study["missing_since"] is None
    assert (study["id"], study["hash"], study["size"], study["mtime"]) == (1, "abc", 11, 1.5)
    assert (study["favorite"], study["last_page"]) == (1, 4)
    session = conn.execute("SELECT * FROM practice_sessions WHERE id = 7").fetchone()
    assert (session["score_id"], session["seconds"], session["note"]) == (
        1,
        2400,
        "felt rough",
    )
    assert conn.execute("SELECT * FROM practice_goals WHERE id = 3").fetchone()["score_id"] == 1
    assert conn.execute("SELECT COUNT(*) FROM score_tags").fetchone()[0] == 1
    transcription = conn.execute("SELECT * FROM transcriptions WHERE id = 9").fetchone()
    assert transcription["content"] == "three hours of hand correction"
    db._local.conn = None


def test_an_upgraded_database_ends_up_with_the_same_scores_table_as_a_fresh_one(
    tmp_path, monkeypatch
):
    """Both run _add_missing_columns, so this can't see schema-text drift; the next test
    does."""

    # By name, not position: ADD COLUMN only appends, so an upgraded table orders
    # columns differently. Nothing reads a score row positionally.
    def shape(conn):
        return {
            "columns": {
                r["name"]: (r["type"].upper(), r["notnull"], r["dflt_value"], r["pk"])
                for r in conn.execute("PRAGMA table_info(scores)")
            },
            "indexes": {
                row["name"]: [
                    r["name"] for r in conn.execute(f"PRAGMA index_info({row['name']})")
                ]
                for row in conn.execute("PRAGMA index_list(scores)")
            },
            "foreign_keys": sorted(
                (r["table"], r["from"], r["to"], r["on_delete"])
                for r in conn.execute("PRAGMA foreign_key_list(scores)")
            ),
        }

    upgraded_path = tmp_path / "upgraded.db"
    _previous_release_database(upgraded_path, monkeypatch)
    db._local.conn = None
    monkeypatch.undo()
    monkeypatch.setattr(db, "DB_PATH", upgraded_path)
    db._local.conn = None
    db.init_db()
    upgraded = shape(db.connect())
    upgraded_version = db.connect().execute("PRAGMA user_version").fetchone()[0]

    db._local.conn = None
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "fresh.db")
    db._local.conn = None
    db.init_db()
    fresh = shape(db.connect())
    fresh_version = db.connect().execute("PRAGMA user_version").fetchone()[0]
    db._local.conn = None

    assert upgraded == fresh
    assert fresh["columns"]["missing_since"] == ("TEXT", 0, None, 0)
    # Both paths stamp the version that makes an older release refuse this database.
    assert upgraded_version == fresh_version == db.SCHEMA_VERSION


# Columns COLUMN_ADDITIONS may add that a fresh CREATE TABLE lacks. instrument_id
# references instruments, which is created later in the script (see db._SCORES_COLUMNS).
_NOT_IN_THE_SCHEMA_TEXT = {"scores": {"instrument_id"}}


def test_a_fresh_install_gets_every_added_column_from_the_schema_text_alone(
    tmp_path, monkeypatch
):
    """A rebuild uses the schema text, so a column only in COLUMN_ADDITIONS would be
    dropped."""

    def shape(conn, table):
        return {
            r["name"]: (r["type"].upper(), r["notnull"], r["dflt_value"])
            for r in conn.execute(f"PRAGMA table_info({table})")
        }

    # Schema text only, not init_db, so nothing patches the table up.
    schema_only = sqlite3.connect(tmp_path / "schema-only.db")
    schema_only.row_factory = sqlite3.Row
    schema_only.executescript(db.SCHEMA)

    monkeypatch.setattr(db, "DB_PATH", tmp_path / "normal.db")
    db._local.conn = None
    db.init_db()
    normal = db.connect()
    try:
        for table, additions in db.COLUMN_ADDITIONS.items():
            exempt = _NOT_IN_THE_SCHEMA_TEXT.get(table, set())
            from_schema = shape(schema_only, table)
            after_start = shape(normal, table)
            assert from_schema, f"db.SCHEMA does not create the {table} table at all"
            missing = set(after_start) - exempt - set(from_schema)
            assert not missing, (
                f"{sorted(missing)} reach the '{table}' table only through "
                "COLUMN_ADDITIONS, so a fresh install's CREATE TABLE does not have "
                "them and any rebuild from the schema text would drop them - see the "
                "comment over db._SCORES_COLUMNS"
            )
            # And the other direction, so a column can't be renamed in the schema text.
            assert set(from_schema) == set(after_start) - exempt
            for column in from_schema:
                assert from_schema[column] == after_start[column], (
                    f"the '{column}' column of '{table}' is not the same column in "
                    "db.SCHEMA as it is after a normal start"
                )
            # Each exemption must be a real addition that is really absent from the schema.
            for column in exempt:
                assert column in additions
                assert column not in from_schema
    finally:
        db._local.conn = None
        schema_only.close()


def test_the_release_before_this_one_refuses_to_open_this_database(tmp_path, monkeypatch):
    """The previous release would read every marked row as present, find no file and
    delete them with their history."""
    path = tmp_path / "written_by_this_release.db"
    monkeypatch.setattr(db, "DB_PATH", path)
    db._local.conn = None
    db.init_db()
    assert db.connect().execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION
    db._local.conn = None

    monkeypatch.setattr(db, "SCHEMA_VERSION", 3)
    db._local.conn = None
    with pytest.raises(RuntimeError) as raised:
        db.init_db()
    assert "written by a newer release" in str(raised.value)
    db._local.conn = None


def test_startup_says_what_is_wrong_before_the_traceback(tmp_path, monkeypatch, caplog):
    """Uvicorn prints a traceback for anything raised in lifespan, so a readable line is logged
    first."""
    from fermata import main

    absent = tmp_path / "library"
    monkeypatch.setattr(config, "LIBRARY_DIR", absent)
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path / "config")
    monkeypatch.setattr(config, "CACHE_DIR", tmp_path / "config" / "cache")

    with caplog.at_level(logging.ERROR, logger="fermata.startup"):
        with pytest.raises(RuntimeError):
            with TestClient(main.app):
                pass

    logged = [r.getMessage() for r in caplog.records if r.name == "fermata.startup"]
    assert len(logged) == 1
    assert "library folder" in logged[0]
    assert "will not create this folder" in logged[0]
    assert str(absent) in logged[0]


def test_the_cascades_are_what_this_change_decided_they_should_be(app_env):
    """Practice outlives its score row; tags and transcriptions don't (NULLs are distinct
    in a unique index, so SET NULL would pile up unreachable rows)."""
    conn = db.connect()
    actions = {}
    for table in ("practice_sessions", "practice_goals", "score_tags", "transcriptions"):
        for row in conn.execute(f"PRAGMA foreign_key_list({table})"):
            if row["table"] == "scores":
                actions[table] = row["on_delete"]
    assert actions == {
        "practice_sessions": "SET NULL",
        "practice_goals": "SET NULL",
        "score_tags": "CASCADE",
        "transcriptions": "CASCADE",
    }


def test_a_deliberate_deletion_is_the_only_thing_left_that_reaches_the_cascade(app_env):
    """Purging from trash is the only path that deletes a score row; this checks the constraint
    directly."""
    conn = db.connect()
    conn.execute(
        """INSERT INTO scores(id, title, path, file_type, hash, size, mtime)
           VALUES (1, 'Studio Piece', 'Classical/Studio Piece.pdf', 'pdf', 'abc', 1, 0.0)"""
    )
    conn.execute(
        """INSERT INTO practice_sessions(id, score_id, activity, started_at, seconds)
           VALUES (7, 1, 'piece', '2026-08-01T19:00:00', 2400)"""
    )
    conn.execute("INSERT INTO tags(id, name) VALUES (5, 'wedding')")
    conn.execute("INSERT INTO score_tags(score_id, tag_id) VALUES (1, 5)")
    conn.execute(
        """INSERT INTO transcriptions(id, score_id, content, source)
           VALUES (9, 1, 'hand corrected', 'edited')"""
    )
    conn.commit()

    conn.execute("DELETE FROM scores WHERE id = 1")
    conn.commit()

    # The practice is kept, and stops naming a piece.
    session = conn.execute("SELECT * FROM practice_sessions WHERE id = 7").fetchone()
    assert session is not None
    assert session["score_id"] is None
    assert session["seconds"] == 2400
    # The association and the notation go, because neither says anything alone.
    assert conn.execute("SELECT COUNT(*) FROM score_tags").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM transcriptions").fetchone()[0] == 0


def test_the_missing_column_is_an_add_column_and_the_version_still_moved(app_env):
    """missing_since is a COLUMN_ADDITIONS column, yet SCHEMA_VERSION moved past MIGRATIONS as
    the downgrade guard."""
    assert db.COLUMN_ADDITIONS["scores"]["missing_since"] == "TEXT"
    assert db.SCHEMA_VERSION > max(db.MIGRATIONS), (
        "the version was bumped without a migration step on purpose; see SCHEMA_VERSION"
    )
    conn = db.connect()
    keyed = {r["from"] for r in conn.execute("PRAGMA foreign_key_list(scores)")}
    assert "missing_since" not in keyed
    column = next(
        r for r in conn.execute("PRAGMA table_info(scores)") if r["name"] == "missing_since"
    )
    assert (column["notnull"], column["dflt_value"]) == (0, None)


def test_the_scan_survives_a_file_that_cannot_be_read_and_still_reconciles(library):
    """One unreadable file doesn't stop the pass, so the marks aren't left half-applied."""
    for n in range(4):
        put(library, f"Classical/Study {n}.gp", f"score {n}".encode())
    scanner._scan()
    (library / "Classical" / "Study 0.gp").unlink()

    real_stat = scanner.hash_file

    def explode(path):
        if path.name == "Study 1.gp":
            raise OSError("locked by something else")
        return real_stat(path)

    import unittest.mock

    with unittest.mock.patch.object(scanner, "hash_file", explode):
        db.connect().execute("UPDATE scores SET size = -1")
        db.connect().commit()
        scanner._scan()

    status = scanner.scan_status()
    assert status["errors"] == 1
    assert "locked by something else" in status["last_error"]
    # The file that really went is marked.
    assert status["missing"] == 1
    assert rows()["Classical/Study 0.gp"]["missing_since"] is not None
    # The file that couldn't be read was seen, so it isn't marked.
    assert rows()["Classical/Study 1.gp"]["missing_since"] is None


# A declined start_scan() must not be the last anybody hears of it (#110).


def test_a_scan_declined_while_one_is_running_gets_a_follow_up_by_itself(
    library, monkeypatch
):
    """A file landing mid-scan is indexed. _library_files runs for real, only slowed, so
    this reproduces the race."""
    real_library_files = scanner._library_files

    def slow_library_files(root):
        listing = real_library_files(root)
        time.sleep(0.3)
        return listing

    monkeypatch.setattr(scanner, "_library_files", slow_library_files)

    put(library, "Uploads/already-there.gp")
    assert scanner.start_scan() is True

    # Wait until that scan is past its listing and in the delay.
    deadline = time.monotonic() + 5
    while scanner.scan_status()["started_at"] is None:
        if time.monotonic() > deadline:
            raise AssertionError("the first scan never started")
        time.sleep(0.01)
    time.sleep(0.05)
    assert scanner.scan_status()["scanning"] is True

    # An upload in that window asks for a scan as routes.library.upload does, and is declined.
    put(library, "Uploads/new-upload.gp")
    assert scanner.start_scan() is False

    # Not asserted: the row being absent after the first scan; the follow-up can
    # start inside the same poll, so only "it appears soon" is reliable.
    deadline = time.monotonic() + 5
    while "Uploads/new-upload.gp" not in rows():
        if time.monotonic() > deadline:
            raise AssertionError(
                "the declined scan request was silently dropped - nothing ever "
                "revisited the new file"
            )
        time.sleep(0.02)
    assert rows()["Uploads/new-upload.gp"]["missing_since"] is None


def test_a_scan_declined_by_a_mutation_gets_a_follow_up_once_it_lifts(library):
    """A scan declined by hold_library_still is run once the hold lifts."""
    put(library, "Uploads/already-there.gp")
    scanner._scan()

    with scanner.hold_library_still():
        put(library, "Uploads/new-upload.gp")
        assert scanner.start_scan() is False

    deadline = time.monotonic() + 5
    while "Uploads/new-upload.gp" not in rows():
        if time.monotonic() > deadline:
            raise AssertionError(
                "the scan declined during the mutation was silently dropped"
            )
        time.sleep(0.02)
    assert rows()["Uploads/new-upload.gp"]["missing_since"] is None


def test_a_score_row_written_before_the_column_existed_is_treated_as_present(
    library,
):
    """A row with NULL missing_since, as an upgraded database is full of, is treated as present."""
    conn = db.connect()
    conn.execute(
        """INSERT INTO scores(title, path, file_type, hash, size, mtime)
           VALUES ('Studio Piece', 'Classical/Studio Piece.gp', 'gp', 'abc', 1, 0.0)"""
    )
    conn.commit()
    put(library, "Classical/Studio Piece.gp")
    scanner._scan()

    row = rows()["Classical/Studio Piece.gp"]
    assert row["missing_since"] is None
    # Its stats were stale, so it was updated, not added or restored.
    assert scanner.scan_status()["updated"] == 1
    assert scanner.scan_status()["restored"] == 0


def test_sqlite_treats_nulls_as_distinct_in_the_unique_indexes_the_cascade_decision_rests_on(
    app_env,
):
    """SQLite treats NULLs as distinct in a unique index, which is why those two cascades stay."""
    conn = db.connect()
    conn.execute("CREATE TABLE probe (a INTEGER, b INTEGER, UNIQUE (a, b))")
    conn.execute("INSERT INTO probe VALUES (NULL, 1)")
    conn.execute("INSERT INTO probe VALUES (NULL, 1)")
    conn.commit()
    assert conn.execute("SELECT COUNT(*) FROM probe").fetchone()[0] == 2
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO probe VALUES (1, 1)")
        conn.execute("INSERT INTO probe VALUES (1, 1)")
    conn.rollback()
