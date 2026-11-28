"""Shared fixtures for the transcription tests. Engraved fixtures are committed and
never skip; real-library fixtures are found by content hash and skip without one."""

import hashlib
import os
import shlex
import shutil
import time
from pathlib import Path

import pytest

ENGRAVED_DIR = Path(__file__).resolve().parent / "fixtures" / "engraved"

# Real-library fixtures by content (size in bytes, SHA-256), never by path:
# library folder and file names aren't this project's to publish.
_FIXTURE_DIGESTS = {
    "score_a": (
        203428, "ec6da4694f74df1775acdb186e713028c882ea58ab35c336d99c2297d149ef14"),
    "score_b": (
        61355, "bd3a6d4411c6cbee2c540f3007d7407c104ee98cce45ec3de6ed37e5764419e7"),
    "score_c": (
        2052527, "66fcdb794ef797623c58b3ec4098c3d4a13cd7a367489b8a2e6492c8ed25d0fe"),
    # Two-voice writing with a melody note on a stem-down chord's beat; an Opus
    # engraving, so it also exercises that font's side bearing.
    "score_d": (
        175423, "13e6e7c43df5577db64cd4c9923a42f259a9112233a18ac3579692fd398f3136"),
    # Anacrusis cases (#174): score_e a two-eighth pickup; score_f a one-beat pickup
    # and a short bar 19; score_g not a pickup (bar 1 short in one voice).
    "score_e": (
        141864, "397dbc8dbb12d28f0cc017412efd97646654e8838ab6b47467f40ce33757c1d5"),
    "score_f": (
        168441, "6a34f92953ce3e4bce02878a344d0663326f65eff6f921781e22fded3b990f37"),
    "score_g": (
        138547, "453b62aa903818cf7d1e046d9d66bc4bfbf2bef0f1a9bc37476ed779e1171fad"),
    # Filled noteheads whose stems the vector pass never sees; no committed
    # fixture has that, and it floors a notehead's duration at a quarter.
    "score_h": (
        138771, "b33354d230ce08ac6b13f1b5e074d6d85923830174b9437681c8a6d012002e7e"),
    # Meter changes part-way along compressed systems, a stem within reach of
    # the next meter's digits.
    "score_i": (
        313431, "efe131e8743785eed325a0fb17d46e2cc857c5bfc607a8979519ec08dc8c40b6"),
    # A mid-system meter change behind a three-flat key change at the same
    # barline, 6.18 staff spaces past it.
    "score_j": (
        272891, "861c586e54e5d4d21901fa392d107295b0796c9ad751da8d189b7da4317f7bcf"),
    # A courtesy key and meter at the end of a system, about 7 staff spaces
    # past its last barline: must not start the change a system early.
    "score_k": (
        207487, "ff9bbcf9cb28d6f351db9be4f7a86c76733e473b4f040b1d446fcdc426caace5"),
    # A five-note chord with pushed-down dots over a head with its own dot
    # (#111/#112); see glyph_rhythm.dots._pushed_down_pairs.
    "score_l": (
        193159, "6669981ba864a24db5b6ea0eb08c84e72d27a05082b31a2ce46f9949328d494e"),
    # A chord whose five members share one dot column (#160).
    "chord_shared_dot_column_a": (
        160936, "48746288bf2390e048abb5b4b75372ea52d155cf48179d07d428ca15efcd7ffe"),
    "chord_shared_dot_column_b": (
        309812, "ba17e70496f018a9b314c6ca354af4fd989a25f5ef9c172f7ffbf06b2b09707f"),
    # A pushed-down dot cascade, four dots over unevenly spaced members (#160).
    # Page index 2 isolates it.
    "pushed_down_cascade": (
        255747, "0ffda95c199f76cb011d2d162bd2e0c638644a5f96aefc7f1ac8cccc8445a8ef"),
    # Two-voice unisons a guitarist checked against the page (#116): one note
    # per voice must survive, in both.
    "score_m": (
        240040, "36f19e3ee9ff6c357f9df105f6c1003b1a2385a714ee53e3ebd447a467ee9c89"),
    "score_n": (
        145030, "ca432e0581b2869ceedd3e1ae6c14d659a05c1eeb7fa38035a5f494d773440cf"),
    # Coincident duplicate pairs with only one candidate stem between them
    # (#116), so coincident_unsplit_pairs is non-zero.
    "score_o": (
        398664, "79cb1c4fe9efaee5b1853aaafd6ced6cb26e30d19574730f17923e7b2ade83e5"),
    # Writes 6 ties, leaves 4 tie ends unpaired (#81) and marks 19 harmonics:
    # the only fixture where tie_ends_unpaired is non-zero.
    "score_p": (
        216689, "a7914b4a3065720972a9030849315c8f0222151e441a62d1c71ff49a6cc3c6d8"),
    # Bar 18: an open string in unison with the other voice's two-note chord
    # top, whose lower member must still get its digit (#210).
    "top_member_unison": (
        313323, "2ccc783ac7bf053639f6ca5d9975975a464dcce1884653c263f1beaa4026735e"),
    # 12 onsets where the coincident duplicate is one member of a three-head
    # chord (#116, #137).
    "score_q": (
        358982, "5f953b93adec305ee832ed90b6ed106695fe20e2d71bd185dc5013d065b0b9ae"),
    # 34 onsets where the coincident copy is a chord's top member, which #137
    # must leave as it found them (#141).
    "score_r": (
        147686, "b1197c660e2fa2e7a9a6c6e3852218556fbd3c86d61def3a8aa61424cfb17e93"),
    # Forward repeat, two endings (one closed, one open) and a phantom measure
    # around bar 9 (#134).
    "score_s": (
        178354, "901e4d38382df64ca8b18e2370f84153792b7fd6c57814a42005b87ddd8bf5a3"),
    # Ending 1 opens and closes within one bar and ending 2 opens on the next
    # (#134, system-start volta anchoring).
    "score_t": (
        151996, "ac9fa9b5a756b7aca417458148e1dfff134fe067cb7e46c36bdb7c243f98e937"),
    # Two systems side by side per band, ruled 0.6pt apart so their lines
    # interleave (#87, #152).
    "score_u": (
        164936, "4a9d58b77bcf2d14ed1e4d4615dc00ea0564660cd8d61b5ce7724e2168e9b0db"),
    # A "2." bracket with no "1.": endings_incomplete=1 and every other
    # structure figure 0, so structure confidence must read it (#134).
    "score_v": (
        184998, "abf59cdc9278de3c7c106c16676c5b5a1a77c0825966bee6a753f84e0145772c"),
    # Two numbered segnos (bars 16, 32) and two numbered D.S. jumps (#167).
    "score_w": (
        335676, "ca7ebf4d82c9a6d8bdbe45d94015e77e2c9281ef2cc1ee6a919ed58e4a6b9799"),
    # Segno "2" on the higher system and "1" lower: the id comes from the
    # printed digit, not appearance order (#167).
    "score_x": (
        259807, "63132a804d3bad8b8bd7a985e46bdad0e4bc43b3cb128f6fcbf755bd09ee9a8c"),
    # Numbered codas drawn as a digit before the sign, plus a "To Coda 1 & 2"
    # that is disclosed (#167).
    "score_y": (
        213085, "d2b7e05679f5f2682293eb39c3fb77fdc7b130af6522edac4033677c965266db"),
    # Two thick strokes with no repeat dots; _bar_style_for_shape returns None
    # for 2+ thick strokes, so the barline group must not be dropped (#134).
    "score_z": (
        167713, "464fbfb574a922d7dc21943cb4c8f7b26bbf01a25fb740818e1e295be7fd569a"),
    # Coda systems engraved right of the last full system (#152). Shape 1: short
    # coda staff lines (134.5pt on a 612pt page); 18 bars.
    "score_aa": (
        131700, "8cf82cc9dc5d699bc9f2034a6f3fa7ba15c49221b432c7da0682dda4a4ffc417"),
    # Shape 1 with a D.C.; the page prints 37 bars.
    "score_ab": (
        203475, "2915cdbf50eb042c84e8485951c8424b37c7d736c46e8950a5de9cf39754509f"),
    # Shape 2: both systems ruled 1.5-1.7pt apart, inside the 15.0pt cluster
    # gap; the page prints 35 bars.
    "score_ad": (
        196016, "96da8551c1dfab7683389d4518487d8c9b20211d155a23afd7f780201b3f88ca"),
    # A band read as a 7-line group (a stray full-width rule 14.3pt under the
    # tab staff), still lost after #152: systems_unread is non-zero.
    "score_ac": (
        239615, "d9c1f92a7d86b569548f09eff2457ed6e9b4b784a1f8b588d8c68dbfec165b9f"),
    # A 10-line and a 12-line group on one band, both lost (#153); the page
    # prints 58 bars.
    "score_ae": (
        373827, "7ccda83e8c42bc5c7eab3567519010a289d9ff245324bd9d7c3eff054b9013d8"),
    # A "To Coda" with no coda sign or label: nav_marks_unresolved is 1 and
    # every other structure figure 0 (#134).
    "score_af": (
        175020, "4202c20262704ea9805d4b5aee30bf06c8ecd147956438c9517c65db5c6f1432"),
    # "To Coda (sign)" with the glyph inside the instruction's own text line
    # (#134).
    "score_ag": (
        171128, "b5b43e59251b6e0032742806d38e0157b256ec81804e1ec25cd3a872743b5b1c"),
    # Every embedded font renamed generically, the Maestro subset included, so
    # it can only be found by fingerprint (#154).
    "score_ah": (
        442858, "313e8d126ffc23e60cee9b153e2ca5e078b1e306fb594cd307c7ca318544d930"),
    # Bar 16: a whole-measure rest in the melody over a tab arpeggio that
    # fills the 3/4 bar; reads as two voices of 3.0 (#180).
    "score_ai": (
        1424879, "c336a172d7141d0ba9332f4d454bcf3fdb11e804e73b26210d07a2f338affbf2"),
}

# Skips for want of a library are counted as they happen, not matched on the
# skip reason afterwards, which would stop counting a skip worded differently.
_library_skips = []
_census_skips = []


def skip_without_library(reason: str):
    _library_skips.append(reason)
    pytest.skip(reason)


# Skips for want of `node` or web/node_modules are counted the same way (#134).
_node_modules_skips = []


def skip_without_node_modules(reason: str):
    _node_modules_skips.append(reason)
    pytest.skip(reason)


def clear_glyph_caches():
    """Drop glyph_rhythm's per-page caches, for tests that change calibration."""
    from fermata.glyph_rhythm import events

    events._GLYPH_EVENTS_CACHE.clear()
    events._DRAWINGS_CACHE.clear()


def engraved_pdf(name: str) -> Path:
    """One committed engraved fixture; missing fails rather than skips."""
    path = ENGRAVED_DIR / f"{name}.pdf"
    if not path.is_file():
        raise AssertionError(
            f"engraved fixture {name}.pdf is missing from {ENGRAVED_DIR} - it is "
            "committed on purpose; regenerate with "
            "server/tools/tab_extract/engrave_fixtures.py"
        )
    return path


@pytest.fixture
def engraved():
    return engraved_pdf


@pytest.fixture
def extractable_pdf() -> Path:
    """A committed notation-over-tab score, for tests that need any extractable PDF."""
    return engraved_pdf("notation_and_tab")


@pytest.fixture
def non_extractable_pdf() -> Path:
    return engraved_pdf("notation_only")


def pytest_terminal_summary(terminalreporter, exitstatus, config):
    """Report how many tests skipped for want of a library or web/node_modules."""
    if not _library_skips:
        if _library_root() is not None and _census_skips:
            terminalreporter.write_sep(
                "=",
                f"real-library tests ran, except {len(_census_skips)} census-only check(s) "
                "(FERMATA_TEST_CENSUS is not set)",
                yellow=True)
        elif _library_root() is not None:
            terminalreporter.write_sep(
                "=", "real-library tests all ran (FERMATA_TEST_LIBRARY is set)", green=True)
    else:
        terminalreporter.write_sep(
            "=",
            f"{len(_library_skips)} test(s) skipped for want of a sheet music library - this "
            "run did NOT exercise extraction against real engraved scores; set "
            "FERMATA_TEST_LIBRARY to a library root to run them",
            yellow=True,
            bold=True,
        )
    if _node_modules_skips:
        terminalreporter.write_sep(
            "=",
            f"{len(_node_modules_skips)} test(s) skipped for want of web/node_modules - this run "
            "did NOT verify against the real alphaTab importer/player (parsing, MusicXML "
            "loading, or playback order); run `npm ci` in web/ to run them",
            yellow=True,
            bold=True,
        )


def _library_root() -> Path | None:
    root = os.environ.get("FERMATA_TEST_LIBRARY")
    if not root:
        return None
    p = Path(root)
    return p if p.is_dir() else None


# Per library root, for the session: finding a fixture means hashing files.
_library_indexes: dict[Path, dict[str, Path]] = {}


def _library_index(root: Path) -> dict[str, Path]:
    """SHA-256 -> path for files under `root` whose size matches a fixture's, walked in
    sorted order so identical copies resolve the same."""
    index = _library_indexes.get(root)
    if index is not None:
        return index
    sizes = {size for size, _ in _FIXTURE_DIGESTS.values()}
    index = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        for filename in sorted(filenames):
            path = Path(dirpath) / filename
            try:
                if path.stat().st_size not in sizes:
                    continue
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
            except OSError:
                continue
            index.setdefault(digest, path)
    _library_indexes[root] = index
    return index


def _fixture_path(name: str) -> Path | None:
    root = _library_root()
    if root is None:
        return None
    _size, digest = _FIXTURE_DIGESTS[name]
    return _library_index(root).get(digest)


def _no_library_reason() -> str:
    """Why there's no library: unset, or set to something that isn't a folder."""
    raw = os.environ.get("FERMATA_TEST_LIBRARY")
    if not raw:
        return "FERMATA_TEST_LIBRARY not set"
    return f"FERMATA_TEST_LIBRARY is set to {raw!r}, which is not a folder"


def _missing_fixture_reason(name: str) -> str:
    """Why a named fixture is skipped, with the size and digest it's matched on."""
    root = _library_root()
    if root is None:
        return f"{_no_library_reason()} (the '{name}' fixture needs a library)"
    size, digest = _FIXTURE_DIGESTS[name]
    return (f"the '{name}' fixture was not found under FERMATA_TEST_LIBRARY ({root}): "
            f"no file of {size} bytes has sha256 {digest[:16]}...; "
            f"`find {shlex.quote(str(root))} -size {size}c` lists files of that size")


def _check_fixture_path_keys() -> None:
    """Every quoted key this file passes to `_fixture_path` is a table key, and every
    table key is used: without a library, a typo would just skip."""
    import re

    src = Path(__file__).read_text(encoding="utf-8")
    used = set(re.findall(r"""_fixture_path\(\s*["']([^"']+)["']\s*\)""", src, re.S))
    valid = set(_FIXTURE_DIGESTS)
    assert used == valid, (
        f"guard coverage drifted: unused keys {sorted(valid - used)}, "
        f"unknown keys {sorted(used - valid)}"
    )


_check_fixture_path_keys()


@pytest.fixture
def score_a_pdf() -> Path:
    p = _fixture_path("score_a")
    if p is None:
        skip_without_library(_missing_fixture_reason("score_a"))
    return p


@pytest.fixture
def score_b_pdf() -> Path:
    p = _fixture_path("score_b")
    if p is None:
        skip_without_library(_missing_fixture_reason("score_b"))
    return p


@pytest.fixture
def score_c_pdf() -> Path:
    p = _fixture_path("score_c")
    if p is None:
        skip_without_library(_missing_fixture_reason("score_c"))
    return p


@pytest.fixture
def score_d_pdf() -> Path:
    p = _fixture_path("score_d")
    if p is None:
        skip_without_library(_missing_fixture_reason("score_d"))
    return p


@pytest.fixture
def score_e_pdf() -> Path:
    p = _fixture_path("score_e")
    if p is None:
        skip_without_library(_missing_fixture_reason("score_e"))
    return p


@pytest.fixture
def score_f_pdf() -> Path:
    p = _fixture_path("score_f")
    if p is None:
        skip_without_library(_missing_fixture_reason("score_f"))
    return p


@pytest.fixture
def score_g_pdf() -> Path:
    p = _fixture_path("score_g")
    if p is None:
        skip_without_library(_missing_fixture_reason("score_g"))
    return p


@pytest.fixture
def score_h_pdf() -> Path:
    p = _fixture_path("score_h")
    if p is None:
        skip_without_library(
            _missing_fixture_reason("score_h"))
    return p


@pytest.fixture
def score_p_pdf() -> Path:
    p = _fixture_path("score_p")
    if p is None:
        skip_without_library(
            _missing_fixture_reason("score_p"))
    return p


@pytest.fixture
def score_i_pdf() -> Path:
    p = _fixture_path("score_i")
    if p is None:
        skip_without_library(
            _missing_fixture_reason("score_i"))
    return p


@pytest.fixture
def score_j_pdf() -> Path:
    p = _fixture_path("score_j")
    if p is None:
        skip_without_library(
            _missing_fixture_reason("score_j"))
    return p


@pytest.fixture
def score_k_pdf() -> Path:
    p = _fixture_path("score_k")
    if p is None:
        skip_without_library(
            _missing_fixture_reason("score_k"))
    return p


@pytest.fixture
def score_l_pdf() -> Path:
    p = _fixture_path("score_l")
    if p is None:
        skip_without_library(
            _missing_fixture_reason("score_l"))
    return p


@pytest.fixture
def chord_shared_dot_column_a_pdf() -> Path:
    p = _fixture_path("chord_shared_dot_column_a")
    if p is None:
        skip_without_library(
            _missing_fixture_reason("chord_shared_dot_column_a"))
    return p


@pytest.fixture
def chord_shared_dot_column_b_pdf() -> Path:
    p = _fixture_path("chord_shared_dot_column_b")
    if p is None:
        skip_without_library(
            _missing_fixture_reason("chord_shared_dot_column_b"))
    return p


@pytest.fixture
def pushed_down_cascade_pdf() -> Path:
    p = _fixture_path("pushed_down_cascade")
    if p is None:
        skip_without_library(
            _missing_fixture_reason("pushed_down_cascade"))
    return p


@pytest.fixture
def score_m_pdf() -> Path:
    p = _fixture_path("score_m")
    if p is None:
        skip_without_library(
            _missing_fixture_reason("score_m"))
    return p


@pytest.fixture
def score_n_pdf() -> Path:
    p = _fixture_path("score_n")
    if p is None:
        skip_without_library(
            _missing_fixture_reason("score_n"))
    return p


@pytest.fixture
def score_o_pdf() -> Path:
    p = _fixture_path("score_o")
    if p is None:
        skip_without_library(_missing_fixture_reason("score_o"))
    return p


@pytest.fixture
def score_q_pdf() -> Path:
    p = _fixture_path("score_q")
    if p is None:
        skip_without_library(
            _missing_fixture_reason("score_q"))
    return p


@pytest.fixture
def score_r_pdf() -> Path:
    p = _fixture_path("score_r")
    if p is None:
        skip_without_library(
            _missing_fixture_reason("score_r"))
    return p


@pytest.fixture
def top_member_unison_pdf() -> Path:
    p = _fixture_path("top_member_unison")
    if p is None:
        skip_without_library(
            _missing_fixture_reason("top_member_unison"))
    return p


@pytest.fixture
def score_s_pdf() -> Path:
    p = _fixture_path("score_s")
    if p is None:
        skip_without_library(
            _missing_fixture_reason("score_s"))
    return p


@pytest.fixture
def score_t_pdf() -> Path:
    p = _fixture_path("score_t")
    if p is None:
        skip_without_library(_missing_fixture_reason("score_t"))
    return p


@pytest.fixture
def score_u_pdf() -> Path:
    p = _fixture_path("score_u")
    if p is None:
        skip_without_library(
            _missing_fixture_reason("score_u"))
    return p


@pytest.fixture
def score_v_pdf() -> Path:
    p = _fixture_path("score_v")
    if p is None:
        skip_without_library(
            _missing_fixture_reason("score_v"))
    return p


@pytest.fixture
def score_w_pdf() -> Path:
    p = _fixture_path("score_w")
    if p is None:
        skip_without_library(
            _missing_fixture_reason("score_w"))
    return p


@pytest.fixture
def score_x_pdf() -> Path:
    p = _fixture_path("score_x")
    if p is None:
        skip_without_library(
            _missing_fixture_reason("score_x"))
    return p


@pytest.fixture
def score_y_pdf() -> Path:
    p = _fixture_path("score_y")
    if p is None:
        skip_without_library(
            _missing_fixture_reason("score_y"))
    return p


@pytest.fixture
def score_z_pdf() -> Path:
    p = _fixture_path("score_z")
    if p is None:
        skip_without_library(
            _missing_fixture_reason("score_z"))
    return p


@pytest.fixture
def score_aa_pdf() -> Path:
    p = _fixture_path("score_aa")
    if p is None:
        skip_without_library(_missing_fixture_reason("score_aa"))
    return p


@pytest.fixture
def score_ab_pdf() -> Path:
    p = _fixture_path("score_ab")
    if p is None:
        skip_without_library(
            _missing_fixture_reason("score_ab"))
    return p


@pytest.fixture
def score_ac_pdf() -> Path:
    p = _fixture_path("score_ac")
    if p is None:
        skip_without_library(_missing_fixture_reason("score_ac"))
    return p


@pytest.fixture
def score_ad_pdf() -> Path:
    p = _fixture_path("score_ad")
    if p is None:
        skip_without_library(
            _missing_fixture_reason("score_ad"))
    return p


@pytest.fixture
def score_ae_pdf() -> Path:
    p = _fixture_path("score_ae")
    if p is None:
        skip_without_library(
            _missing_fixture_reason("score_ae"))
    return p


@pytest.fixture
def score_af_pdf() -> Path:
    p = _fixture_path("score_af")
    if p is None:
        skip_without_library(
            _missing_fixture_reason("score_af"))
    return p


@pytest.fixture
def score_ag_pdf() -> Path:
    p = _fixture_path("score_ag")
    if p is None:
        skip_without_library(
            _missing_fixture_reason("score_ag"))
    return p


@pytest.fixture
def score_ah_pdf() -> Path:
    p = _fixture_path("score_ah")
    if p is None:
        skip_without_library(
            _missing_fixture_reason("score_ah"))
    return p


@pytest.fixture
def score_ai_pdf() -> Path:
    p = _fixture_path("score_ai")
    if p is None:
        skip_without_library(
            _missing_fixture_reason("score_ai"))
    return p


@pytest.fixture
def library_root() -> Path:
    """The configured library root, for tests that scan every PDF in it."""
    root = _library_root()
    if root is None:
        skip_without_library(_no_library_reason())
    return root


@pytest.fixture
def release_census(library_root) -> None:
    """Gate for whole-library release-census passes. Asks for the library first,
    so a run without one counts the skip as a library skip."""
    if os.environ.get("FERMATA_TEST_CENSUS") != "1":
        _census_skips.append(1)
        pytest.skip("release census only - set FERMATA_TEST_CENSUS=1 to run it")


@pytest.fixture(scope="session")
def _template_db(tmp_path_factory) -> Path:
    """A database with the schema already built. A fresh init_db() is about
    0.25 s of fsyncs, so each test copies this file instead."""
    from fermata import db

    path = tmp_path_factory.mktemp("template-db") / "fermata_template.db"
    saved_path, saved_conn = db.DB_PATH, getattr(db._local, "conn", None)
    db.DB_PATH, db._local.conn = path, None
    try:
        db.init_db()
        db._local.conn.close()
    finally:
        db.DB_PATH, db._local.conn = saved_path, saved_conn
    return path


@pytest.fixture
def app_env(tmp_path, monkeypatch, _template_db):
    """A throwaway database and config/library folders under tmp_path for one test."""
    from fermata import config, db, proof

    library = tmp_path / "library"
    library.mkdir()
    monkeypatch.setattr(config, "LIBRARY_DIR", library)
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path / "config")
    monkeypatch.setattr(config, "CACHE_DIR", tmp_path / "config" / "cache")
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "fermata_test.db")
    shutil.copyfile(_template_db, db.DB_PATH)
    db._local.conn = None
    # Each test has its own database, so drop the proof queue's cached reads.
    proof.clear_caches()
    # Only checks the copied schema, so it stays the same path the app runs.
    db.init_db()
    yield
    db._local.conn = None
    proof.clear_caches()


@pytest.fixture(autouse=True)
def _scanner_idle_between_tests():
    """Wait out any scan a test left running, then reset scanner._state to idle. No
    fixtures: one depending on monkeypatch tears down before monkeypatch undoes a
    faked scan, so it would wait on the fake."""
    yield
    _drain_and_reset_scanner()


def _drain_and_reset_scanner(timeout: float = 5.0) -> None:
    """Wait up to `timeout` seconds for a running scan, then reset scanner._state.
    Raises naming the test that left it."""
    from fermata import scanner

    # Reset in `finally` so a timeout still hands the next test a clean state.
    deadline = time.monotonic() + timeout
    try:
        while scanner.scan_status()["scanning"]:
            if time.monotonic() > deadline:
                raise AssertionError(
                    f"{_current_test_id()} left a library scan running "
                    "and it did not finish in time - the next test would have "
                    "inherited it"
                )
            time.sleep(0.02)
    finally:
        _reset_scanner_state(scanner)


def _reset_scanner_state(scanner) -> None:
    with scanner._state_lock:
        scanner._state.update(
            scanning=False,
            total=0,
            processed=0,
            added=0,
            updated=0,
            missing=0,
            restored=0,
            unmatched_moves=0,
            refused=False,
            refused_reason=None,
            unmatched_paths=[],
            unmatched_count=0,
            acknowledge_token=None,
            errors=0,
            last_error=None,
            started_at=None,
            finished_at=None,
            transcribe_batch_started=None,
            transcribe_batch_note=None,
        )
    scanner._mutating = False
    scanner._rescan_pending = False


def _current_test_id() -> str:
    """The nodeid pytest is running, from PYTEST_CURRENT_TEST, so the autouse
    fixture needn't take `request`."""
    current = os.environ.get("PYTEST_CURRENT_TEST", "")
    return current.split(" ", 1)[0] if current else "a test"


@pytest.fixture
def insert_score():
    def _insert(conn, rel_path: str, title: str = "Test Score") -> int:
        cur = conn.execute(
            """INSERT INTO scores(title, path, file_type, hash, size, mtime)
               VALUES (?, ?, 'pdf', 'deadbeef', 1, 0.0)""",
            (title, rel_path),
        )
        conn.commit()
        return cur.lastrowid

    return _insert
