"""The per-bar issue records an extraction emits (tabextract/issues.py)."""

import collections

import pytest

from fermata import musicxml as mxl
from fermata import tabextract
from fermata.tabextract import issues
from fermata.tabextract.conformance import _bar_conformance, _resolve_ties
from fermata.tabextract.issues import IssueKind

from conftest import ENGRAVED_DIR

ALL_ENGRAVED = sorted(p.stem for p in ENGRAVED_DIR.glob("*.pdf"))


def _by_bar(result):
    out = collections.defaultdict(list)
    for record in result.bar_issues:
        out[record["bar"]].append(record)
    return out


def _bars_of(result, *kinds):
    return sorted({r["bar"] for r in result.bar_issues if r["kind"] in kinds})


# What the engraved fixtures produce


def test_each_wrong_bar_gets_a_record_per_voice_with_the_numbers_to_ask_about(engraved):
    """Each voice that doesn't add up is one record, with the meter and the expected
    and found lengths in quarters and beats (defective_bars, 4/4)."""
    result = tabextract.extract(engraved("defective_bars"))
    bars = _by_bar(result)

    assert bars[1] == [{
        "bar": 1, "measure_index": 0, "kind": "bar_overfull", "voice": 1,
        "time_signature": [4, 4], "expected_quarters": 4.0, "found_quarters": 5.0,
        "expected_beats": 4.0, "found_beats": 5.0, "pattern_key": "bar_overfull:4/4:5",
    }]
    assert [r["kind"] for r in bars[2]] == ["bar_short"]
    assert bars[2][0]["found_beats"] == 3.0 and bars[2][0]["pattern_key"] == "bar_short:4/4:3"

    # Bar 3's short voice was padded, so it's the padded kind, with the amount.
    both = {r["voice"]: r for r in bars[3]}
    assert both[2]["kind"] == "bar_overfull" and both[2]["found_quarters"] == 5.0
    assert both[1]["kind"] == "voice_padded"
    assert both[1]["found_quarters"] == 3.0 and both[1]["padded_quarters"] == 1.0
    assert both[1]["pattern_key"] == "voice_padded:4/4:3"

    assert 4 not in bars and 8 not in bars, "bars that add up have no record"


def test_identical_misreadings_share_a_pattern_key(engraved):
    """One cause gives one key: tuplet_and_tie's two triplet bars both read 4.5 of 4."""
    result = tabextract.extract(engraved("tuplet_and_tie"))
    keys = collections.Counter(r["pattern_key"] for r in result.bar_issues)
    assert keys == {"bar_overfull:4/4:4.5": 2}
    assert _bars_of(result, "bar_overfull") == result.defective_bars == [1, 5]


def test_bars_read_from_note_spacing_say_so(engraved):
    result = tabextract.extract(engraved("tab_only"))
    assert _bars_of(result, "rhythm_from_spacing") == result.spacing_bars
    assert result.spacing_bars == list(range(1, result.bars + 1))


def test_bars_off_a_degraded_staff_say_so(engraved):
    """harmonics_dense: uncalibrated noteheads degrade the staff, and the bar whose
    voice lost an eighth is padded."""
    result = tabextract.extract(engraved("harmonics_dense"))
    assert _bars_of(result, "rhythm_degraded") == result.degraded_bars != []
    assert _bars_of(result, "voice_padded") == result.padded_bars == [1]


def test_a_correct_score_has_no_records_and_a_region_for_every_bar(engraved):
    result = tabextract.extract(engraved("notation_and_tab"))
    assert result.bar_issues == []
    assert [r["bar"] for r in result.bar_regions] == list(range(1, result.bars + 1))
    pages = {r["page"] for r in result.bar_regions}
    assert pages == {1, 2}, "a two-page fixture has bars on both pages"
    for region in result.bar_regions:
        assert region["x0"] < region["x1"] and region["y0"] < region["y1"]
    # Bars along one system share its top and bottom and run left to right.
    first_system = [r for r in result.bar_regions if r["y0"] == result.bar_regions[0]["y0"]]
    assert len(first_system) > 1
    assert all(a["x1"] == b["x0"] for a, b in zip(first_system, first_system[1:]))


@pytest.mark.parametrize("name", ALL_ENGRAVED)
def test_every_record_agrees_with_the_figure_it_locates(name, engraved):
    """On every fixture the records name the same bars as the headline figures."""
    result = tabextract.extract(engraved(name))
    if not result.extractable:
        assert result.bar_issues == [] and result.bar_regions == []
        return
    _assert_records_agree(result)


@pytest.mark.usefixtures("release_census")
def test_every_record_agrees_with_its_figure_across_the_library(library_root):
    """The same agreement across a real library, where the kinds no fixture reaches
    actually occur."""
    seen = collections.Counter()
    for pdf in sorted(library_root.rglob("*.pdf")):
        result = tabextract.extract(pdf)
        if not result.extractable:
            continue
        _assert_records_agree(result)
        seen.update(r["kind"] for r in result.bar_issues)
    for kind in ("tie_unmatched", "dot_unattached", "stem_missing", "pickup_assumed",
                 "voice_padded", "bar_overfull", "bar_short"):
        assert seen[kind], f"no score in the library produced a {kind} record"


def _assert_records_agree(result):
    assert _bars_of(result, "bar_overfull", "bar_short", "voice_padded") == result.defective_bars
    assert _bars_of(result, "pickup_assumed") == result.anacrusis_bars
    assert set(result.padded_bars) <= set(_bars_of(result, "voice_padded", "pickup_assumed"))
    assert _bars_of(result, "bar_unread") == sorted(result.unread_bars)
    assert _bars_of(result, "rhythm_from_spacing") == result.spacing_bars
    assert _bars_of(result, "rhythm_degraded") == result.degraded_bars
    assert len([r for r in result.bar_issues if r["kind"] == "tie_unmatched"]) == (
        result.tie_ends_unpaired)
    assert _bars_of(result, "volta_truncated") == sorted(set(result.endings_truncated_bars))
    assert _bars_of(result, "volta_unread") == sorted(set(result.endings_unread_bars))
    assert _bars_of(result, "repeat_unread") == sorted(set(result.repeats_unread_bars))
    assert _bars_of(result, "navigation_unresolved") == sorted(
        set(result.nav_marks_unresolved_bars))
    assert sum(r["count"] for r in result.bar_issues if r["kind"] == "dot_unattached") == (
        result.dots_unassigned)
    assert sum(r["count"] for r in result.bar_issues if r["kind"] == "stem_missing") == (
        result.notes_no_stem)
    assert [r["bar"] for r in result.bar_regions] == list(range(1, result.bars + 1))
    for record in result.bar_issues:
        assert 1 <= record["bar"] <= result.bars
        assert record["measure_index"] == record["bar"] - 1
        assert record["kind"] in {str(k) for k in IssueKind}
        assert record["pattern_key"].split(":")[0] == record["kind"]


# The kinds no fixture reaches, from the facts the stages hand over


def _note(string, fret, **marks):
    return mxl.MarkedNote(string, fret, **marks)


def test_an_erased_tie_end_is_reported_with_its_voice_string_and_fret():
    """_resolve_ties reports the erased tie ends' notes, not only their bars."""
    measures = [
        ([(4, 0, [_note(3, 5, tie_start=True)]), (4, 0, [_note(2, 1)]),
          (2, 0, [_note(1, 0)])], (4, 4)),
        ([(1, 0, [_note(3, 7, tie_stop=True)])], (4, 4)),
    ]
    report = _resolve_ties(measures)
    assert report.unpaired == 2
    assert report.ends == ((1, 1, 3, 5, "start"), (2, 1, 3, 7, "stop"))

    records = issues.bar_issues(
        measures=measures, conformance=_bar_conformance(measures), unread_bars=[],
        prov_bars={}, tallies={}, marks=[], tie_ends=report.ends, repeats_unread_bars=[],
        endings_unread_bars=[], endings_truncated_bars=[], nav_unresolved_bars=[],
        tuning=tabextract.DEFAULT_TUNING, fifths=0,
        spacing_provenance="spacing", degraded_provenance="degraded")
    ties = [r for r in records if r["kind"] == "tie_unmatched"]
    assert ties == [
        {"bar": 1, "measure_index": 0, "kind": "tie_unmatched", "voice": 1, "string": 3,
         "fret": 5, "tie_end": "start", "pattern_key": "tie_unmatched:start"},
        {"bar": 2, "measure_index": 1, "kind": "tie_unmatched", "voice": 1, "string": 3,
         "fret": 7, "tie_end": "stop", "pattern_key": "tie_unmatched:stop"},
    ]


def test_marks_and_tallies_become_records_on_their_bars():
    """Decode marks and _read_bar tallies become per-bar records, counted per bar and cause."""
    measures = [([(4, 0, [_note(1, 0)])] * 4, (4, 4))] * 3
    records = issues.bar_issues(
        measures=measures, conformance=_bar_conformance(measures), unread_bars=[],
        prov_bars={}, tallies={2: collections.Counter(notes_missing=2, unmatched_columns=1)},
        marks=[(1, IssueKind.STEM_MISSING, {}), (1, IssueKind.STEM_MISSING, {}),
               (3, IssueKind.DOT_UNATTACHED, {"count": 1, "dot_cause": "no_candidate"}),
               (3, IssueKind.DOT_UNATTACHED, {"count": 2, "dot_cause": "no_candidate"}),
               (3, IssueKind.DIGIT_UNASSIGNED, {"digit": "3"})],
        tie_ends=(), repeats_unread_bars=[], endings_unread_bars=[],
        endings_truncated_bars=[2], nav_unresolved_bars=[], tuning=tabextract.DEFAULT_TUNING,
        fifths=0, spacing_provenance="spacing", degraded_provenance="degraded")
    by = {(r["bar"], r["kind"]): r for r in records}
    assert by[(1, "stem_missing")]["count"] == 2
    assert by[(2, "notes_missing")]["count"] == 2
    assert by[(2, "fret_unmatched")]["count"] == 1
    assert by[(2, "volta_truncated")]["pattern_key"] == "volta_truncated"
    assert by[(3, "dot_unattached")] == {
        "bar": 3, "measure_index": 2, "kind": "dot_unattached", "count": 3,
        "dot_cause": "no_candidate", "pattern_key": "dot_unattached:no_candidate"}
    assert by[(3, "digit_unassigned")]["pattern_key"] == "digit_unassigned:3"


def test_a_fret_no_guitar_has_is_a_record_and_says_whether_it_was_written():
    measures = [([(1, 0, [_note(1, 57)]), ], (4, 4)), ([(1, 0, [_note(1, 99)])], (4, 4))]
    records = issues.bar_issues(
        measures=measures, conformance=_bar_conformance(measures), unread_bars=[],
        prov_bars={}, tallies={}, marks=[], tie_ends=(), repeats_unread_bars=[],
        endings_unread_bars=[], endings_truncated_bars=[], nav_unresolved_bars=[],
        tuning=tabextract.DEFAULT_TUNING, fifths=0,
        spacing_provenance="spacing", degraded_provenance="degraded")
    frets = [(r["bar"], r["fret"], r["written"]) for r in records
             if r["kind"] == "fret_beyond_neck"]
    assert frets == [(1, 57, True), (2, 99, False)]
    assert mxl.unrepresentable_notes(measures, tabextract.DEFAULT_TUNING) == 1


def test_a_harmonic_touched_past_the_neck_is_not_a_fret_past_it():
    """A bracketed 26 is touched over the sound hole, not fretted; a plain 26
    is still a fret no guitar has."""
    measures = [([(1, 0, [_note(1, 26, harmonic=mxl.HARMONIC_ARTIFICIAL)])], (4, 4)),
                ([(1, 0, [_note(1, 26)])], (4, 4))]
    records = issues.bar_issues(
        measures=measures, conformance=_bar_conformance(measures), unread_bars=[],
        prov_bars={}, tallies={}, marks=[], tie_ends=(), repeats_unread_bars=[],
        endings_unread_bars=[], endings_truncated_bars=[], nav_unresolved_bars=[],
        tuning=tabextract.DEFAULT_TUNING, fifths=0,
        spacing_provenance="spacing", degraded_provenance="degraded")
    assert [(r["bar"], r["fret"]) for r in records if r["kind"] == "fret_beyond_neck"] == [
        (2, 26)]


def test_a_position_on_a_staff_falls_in_the_bar_its_columns_would():
    bounds = [10.0, 100.0, 200.0, 300.0]
    assert issues.bar_at(bounds, 5, 50.0) == 5
    assert issues.bar_at(bounds, 5, 100.0) == 6, "a boundary opens the bar after it"
    assert issues.bar_at(bounds, 5, 5.0) == 5, "left of the staff: its first bar"
    assert issues.bar_at(bounds, 5, 350.0) == 7, "right of it: its last"


class _Staff:
    def __init__(self, top, bottom, x0, x1, spacing):
        self.top, self.bottom, self.x0, self.x1, self.spacing = top, bottom, x0, x1, spacing


class _Token:
    def __init__(self, text, x0, yc):
        self.text, self.x0, self.yc = text, x0, yc


def test_only_a_digit_just_off_a_read_staff_is_put_in_a_bar():
    """A digit within a line spacing of the fret band is put in its bar; one farther
    out, a printed bar number or a triplet's "3" is page furniture."""
    from fermata.tabextract import pipeline

    staff = _Staff(top=100.0, bottom=137.5, x0=10.0, x1=310.0, spacing=7.5)
    grid = (staff, [10.0, 110.0, 210.0, 310.0], 5, 30.0)
    just_above = 100.0 - 7.5 * 0.75 - 3.0
    just_below = 137.5 + 7.5 * 0.75 + 7.0
    run = pipeline._Extraction(doc=None, pdf_path=None)
    pipeline._locate_unassigned_digits(run, [
        _Token("7", 150.0, just_above),                  # just above: bar 6
        _Token("0", 250.0, just_below),                  # just below: bar 7
        _Token("9", 150.0, 100.0 - 7.5 * 0.75 - 20.0),   # well above: furniture
        _Token("12", 12.0, just_above),                  # bar number, ahead of the music
        _Token("5", 40.0, just_above),                   # bar number over the first column
        _Token("4", 40.0, just_above),                   # a pickup-numbered edition's
        _Token("3", 150.0, just_above),                  # a triplet above
        _Token("3", 250.0, just_below),                  # and one below
        _Token("2", 400.0, just_above),                  # outside every staff
    ], [grid])
    assert run.bar_marks == [
        (6, IssueKind.DIGIT_UNASSIGNED, {"digit": "7"}),
        (7, IssueKind.DIGIT_UNASSIGNED, {"digit": "0"}),
    ]


def test_a_bar_region_reaches_past_the_staff_lines_by_the_padding(engraved):
    """The crop reaches a ledger note above the notation and the lowest tab string."""
    import pymupdf as fitz

    from fermata.tabextract import staves

    result = tabextract.extract(engraved("notation_and_tab"))
    page = fitz.open(engraved("notation_and_tab"))[0]
    found = sorted(staves._detect_staves(page)[0], key=lambda s: s.reading_order)
    notation, tab = found[0], found[1]
    assert (notation.kind, tab.kind) == ("standard", "tab")
    first = result.bar_regions[0]
    assert first["y0"] == round(notation.top - notation.spacing * issues.REGION_PAD_ABOVE, 1)
    assert first["y1"] == round(tab.bottom + tab.spacing * issues.REGION_PAD_BELOW, 1)


def test_stemless_heads_and_stray_dots_are_put_in_the_bars_they_sit_in(engraved, monkeypatch):
    """No committed engraving loses a stem or strands a dot, so this injects them into a
    real decode at known noteheads and checks the bars named."""
    from fermata import glyph_rhythm

    plain = tabextract.extract(engraved("notation_and_tab"))
    region = {r["bar"]: r for r in plain.bar_regions}
    real = glyph_rhythm.decode_note_events
    picked = {}

    def decode(page, *args, **kwargs):
        notes, stats = real(page, *args, **kwargs)
        if not picked:
            heads = [n for n in notes if not n.is_rest]
            for bar in (2, 3):
                picked[bar] = next(n.x for n in heads
                                   if region[bar]["x0"] < n.x < region[bar]["x1"])
            stats = {**stats,
                     "no_stem_noteheads": stats["no_stem_noteheads"] + 1,
                     "no_stem_at": [picked[2]],
                     "dots_unassigned": stats["dots_unassigned"] + 2,
                     "dots_unassigned_no_candidate": stats["dots_unassigned_no_candidate"] + 2,
                     "dots_unassigned_at": [(picked[3] + 4.0, 2, "no_candidate")]}
        return notes, stats

    monkeypatch.setattr(glyph_rhythm, "decode_note_events", decode)
    result = tabextract.extract(engraved("notation_and_tab"))
    records = [(r["bar"], r["kind"], r.get("count"), r.get("dot_cause"))
               for r in result.bar_issues]
    assert (2, "stem_missing", 1, None) in records
    assert (3, "dot_unattached", 2, "no_candidate") in records
    assert result.notes_no_stem == 1 and result.dots_unassigned == 2
    _assert_records_agree(result)


# Harmonic signs not read into a note


def _records(measures, marks=()):
    return issues.bar_issues(
        measures=measures, conformance=_bar_conformance(measures), unread_bars=[],
        prov_bars={}, tallies={}, marks=list(marks), tie_ends=(), repeats_unread_bars=[],
        endings_unread_bars=[], endings_truncated_bars=[], nav_unresolved_bars=[],
        tuning=tabextract.DEFAULT_TUNING, fifths=0,
        spacing_provenance="spacing", degraded_provenance="degraded")


def test_a_harmonic_marker_is_asked_about_only_in_a_bar_with_no_harmonic_note():
    """A marker over a bar with a harmonic note is done; elsewhere each marker text is
    one record, boxed round every copy."""
    measures = [([(1, 0, [_note(3, 12, harmonic=mxl.HARMONIC_NATURAL)])], (4, 4)),
                ([(1, 0, [_note(3, 12)])], (4, 4))]

    def marker(bar, text, box):
        return (bar, IssueKind.HARMONIC_MARKER_UNREAD, {"marker": text, "marker_box": box})

    records = _records(measures, [
        marker(1, "nat. harm.", [10, 5, 40, 9]),
        marker(2, "diamond", [50, 20, 55, 24]), marker(2, "diamond", [60, 18, 65, 22]),
        marker(2, "h.XII", [50, 2, 70, 6])])
    assert [(r["bar"], r["marker"], r["marker_box"]) for r in records
            if r["kind"] == "harmonic_marker_unread"] == [
        (2, "diamond", [50, 18, 65, 24]), (2, "h.XII", [50, 2, 70, 6])]


def test_harmonic_text_starting_a_line_is_a_marker_and_prose_is_not():
    import pymupdf as fitz

    from fermata.tabextract import harmonic_signs

    page = fitz.open().new_page()
    for y, text in enumerate(["nat. harm.", "h.XII", "harm ∂", "A.H.",
                              "harmonic at 12th fret", "harmony", "Let the harmonic ring",
                              "Harmonics: let every note ring into the next bar",
                              "A. H. Lastname", "H.I.",
                              "- Bar 10 - The harmonic is written an octave below."]):
        page.insert_text((72, 72 + 20 * y), text)
    # A marker set over two lines, as the library prints some.
    for x, lines in ((300, ("art.", "harm.")), (400, ("harm.", "VII")),
                     (480, ("harmonic at", "12th fret"))):
        for y, text in enumerate(lines):
            page.insert_text((x, 72 + 13 * y), text)
    markers = harmonic_signs.read_markers(page)
    assert [m.text for m in markers] == [
        "nat. harm.", "art. harm.", "harm. VII", "harmonic at 12th fret",
        "h.XII", "harm", "A.H.", "harmonic at 12th fret"]
    assert [(m.kind, m.fret) for m in markers[:5]] == [
        ("natural", None), ("artificial", None), (None, 7), (None, 12), (None, 12)]


def test_a_bracket_pair_round_no_harmonic_fret_is_put_in_its_bar():
    """A bracket pair round a harmonic fret (one token or two) is that note's; a pair
    round nothing is asked about."""
    from fermata.tabextract import frets, harmonic_signs, pipeline
    from fermata.tabextract.staves import _Staff as Staff

    staff = Staff("tab", [100.0 + 6 * i for i in range(6)], 10.0, 310.0)

    def pair(x, y):
        return [("‹", (x, y - 6, x + 4, y + 6)), ("›", (x + 12, y - 6, x + 16, y + 6))]

    read = frets._DigitToken("12", (114.0, 109.0, 124.0, 115.0), "Arial", 9.4)
    read.harmonic = True
    # A fret printed as two tokens carries the brackets on its halves.
    first = frets._DigitToken("2", (264.0, 115.0, 268.0, 121.0), "Arial", 9.4)
    second = frets._DigitToken("6", (269.0, 115.0, 273.0, 121.0), "Arial", 9.4)
    first.opened, second.closed = True, True
    marks = pair(110.0, 112.0) + pair(210.0, 124.0) + pair(260.0, 118.0)
    empty = harmonic_signs.empty_bracket_pairs([read, first, second], staff, marks)
    assert empty == [(210.0, 5)]

    run = pipeline._Extraction(doc=None, pdf_path=None)
    pipeline._locate_harmonic_signs(run, [(staff, [10.0, 160.0, 310.0], 3, 20.0)], {},
                                    {id(staff): empty})
    assert run.bar_marks == [(4, IssueKind.HARMONIC_UNPLACED, {
        "string": 5, "cause": "bracket_empty"})]


def test_a_diamond_no_note_takes_up_is_asked_about(engraved):
    """harmonics_dense's two diamonds over open strings, in a bar with no harmonic."""
    dense = tabextract.extract(engraved("harmonics_dense")).bar_issues
    assert [(r["bar"], r["marker"]) for r in dense
            if r["kind"] == "harmonic_marker_unread"] == [(1, "diamond")]
