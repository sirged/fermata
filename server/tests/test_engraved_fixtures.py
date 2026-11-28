"""Extraction from scores engraved from the repo's MusicXML (engrave_fixtures.py),
checked against that MusicXML."""
import collections
import os
import re
import xml.etree.ElementTree as ET

import pymupdf as fitz
import pytest

from fermata import glyph_rhythm, musicxml, tabextract

from conftest import ENGRAVED_DIR, clear_glyph_caches
from test_tabextract import _load_musicxml_with_alphatab, emitted_bars, emitted_tuning


# Reading a transcription back out of what was emitted

def emitted_meters(musicxml):
    """The meter in force in each measure of the emitted MusicXML."""
    meters = []
    current = None
    for measure in ET.fromstring(musicxml).findall("./part/measure"):
        time = measure.find("./attributes/time")
        if time is not None:
            current = (int(time.findtext("beats")), int(time.findtext("beat-type")))
        meters.append(current)
    return meters


def source_meters(name):
    """The meter each measure of the fixture's source MusicXML asks for; an
    invisible `<time>` counts."""
    meters = []
    current = None
    for measure in ET.parse(ENGRAVED_DIR / f"{name}.musicxml").getroot().findall(
            "./part/measure"):
        time = measure.find("./attributes/time")
        if time is not None:
            current = (int(time.findtext("beats")), int(time.findtext("beat-type")))
        meters.append(current)
    return meters


TYPE_QUARTERS = {"whole": 4.0, "half": 2.0, "quarter": 1.0, "eighth": 0.5,
                 "16th": 0.25, "32nd": 0.125}


def source_beats(name):
    """[[quarters, ...] per measure] from the source MusicXML's notation staff.
    Chord members don't start a beat; the tab staff (same notes again) is skipped."""
    root = ET.parse(ENGRAVED_DIR / f"{name}.musicxml").getroot()
    out = []
    for measure in root.findall("./part/measure"):
        beats = []
        for note in measure.findall("note"):
            if note.findtext("staff", "1") != "1":
                continue
            if note.find("chord") is not None:
                continue
            quarters = TYPE_QUARTERS[note.findtext("type")]
            # Each dot adds half the one before: 1.5, 1.75, 1.875 (#111).
            quarters *= 2 - 0.5 ** len(note.findall("dot"))
            mod = note.find("time-modification")
            if mod is not None:
                quarters = quarters * int(mod.findtext("normal-notes")) / int(
                    mod.findtext("actual-notes"))
            beats.append(quarters)
        out.append(beats)
    return out


# Notation over tablature: the ordinary case, against ground truth


def test_an_engraved_score_is_read_from_its_own_glyphs(engraved):
    """A free engraver's output reaches the glyph decoder, not the spacing heuristic."""
    result = tabextract.extract(engraved("notation_and_tab"))
    assert result.extractable
    assert result.reason is None
    assert result.pages_processed == 2
    assert result.tab_staff_count == 2
    assert result.standard_staff_count == 2
    assert result.rhythm_provenance == {tabextract.PROV_GLYPHS: 2}
    assert "own engraving" in result.confidence["rhythm"]
    assert not any("inferred from horizontal spacing" in w for w in result.warnings)


def test_every_duration_matches_the_score_it_was_engraved_from(engraved):
    """Ground truth, not self-consistency: bars that add up can still be wrong music."""
    result = tabextract.extract(engraved("notation_and_tab"))
    extracted = [[q for q, _notes in voices[0]] for voices in emitted_bars(result.musicxml)]
    assert extracted == source_beats("notation_and_tab")


def test_the_frets_read_off_the_page_are_the_ones_engraved(engraved):
    """The part uses an octave clef, so a source E4 sounds E3: 4th string, 2nd fret."""
    result = tabextract.extract(engraved("notation_and_tab"))
    bars = emitted_bars(result.musicxml)
    assert [notes for _q, notes in bars[0][0]] == [[(2, 4)], [(4, 4)], [(0, 3)], [(2, 3)]]
    # the whole-note chord: three noteheads on no stem
    assert bars[3][0] == [(4.0, [(3, 2), (2, 3), (0, 4)])]
    # the second page repeats the first: nothing lost or doubled across pages
    assert bars[4:] == bars[:4]


def test_the_time_and_key_signatures_are_decoded_through_an_octave_clef(engraved):
    """The fixture is in D major (`2`) under an octave clef, which has its own
    codepoint and must be classified as a clef: meter and key are found right of it."""
    result = tabextract.extract(engraved("notation_and_tab"))
    assert result.time_signature == (4, 4)
    assert result.time_signature_source == "glyph-decoded"
    assert result.key_fifths == 2
    assert result.key_signature_source == "glyph-decoded"
    assert "high" in result.confidence["key_signature"]

    # Check the category, not the codepoint: every glyph carries its codepoint
    # whether the decoder understood it or not.
    page = fitz.open(engraved("notation_and_tab"))[0]
    classified = {(e.code, e.category) for e in glyph_rhythm.extract_glyph_events(page).events}
    assert (0xE052, "clef") in classified, "gClef8vb, recognised as a clef"
    assert not any(code == 0xE050 for code, _cat in classified), \
        "and no plain treble clef in a guitar part"


def test_a_dotted_note_and_a_beam_survive_into_the_transcription(engraved):
    result = tabextract.extract(engraved("notation_and_tab"))
    assert "<dot />" in result.musicxml
    bars = emitted_bars(result.musicxml)
    assert bars[1][0][0][0] == 3.0, "a dotted half is three quarters"
    # four beamed sixteenths, decoded from the beam and not from spacing
    assert [q for q, _n in bars[2][0][:4]] == [0.25] * 4


def _chord_of_first_bar(pdf):
    """The first bar's noteheads, smallest y first, before the beat model
    recombines chords (which hides per-notehead dot counts)."""
    page = fitz.open(pdf)[0]
    staff = next(s for s in tabextract.staves._detect_staves(page)[0] if s.kind == "standard")
    notes, stats = glyph_rhythm.decode_note_events(
        page, staff.top, staff.bottom, staff.x0, staff.x1, staff.line_ys, staff.spacing)
    first_bar_end = min(n.x for n in notes if n.base_units == 1.0)  # the filler quarter
    return sorted((n for n in notes if not n.is_rest and n.x < first_bar_end),
                  key=lambda n: n.y), stats


def test_a_stacked_chords_dot_does_not_bind_to_the_nearest_notehead(engraved):
    """A chord member shifted left of the stem (G4 a second below A4) still
    reaches its dot in the chord's shared dot column; no member gets two."""
    chord, stats = _chord_of_first_bar(engraved("stacked_dotted_chord"))
    assert len(chord) == 3, "the chord's three noteheads, first bar only"
    top, middle, bottom = chord  # smallest y first: A4, G4, E4
    assert top.dotted == 1, "A4 takes its own dot and no borrowed one"
    assert middle.dotted == 1, "G4's dot, reached from the column it is set in"
    assert bottom.dotted == 1, "E4's dot was never in question"
    assert stats["dots_unassigned"] == 0, "nothing left over once the column is right"
    assert stats["dots_unassigned_no_candidate"] == 0
    assert stats["dots_unassigned_eliminated"] == 0

    result = tabextract.extract(engraved("stacked_dotted_chord"))
    assert emitted_bars(result.musicxml)[0][0] == [
        (3.0, [(2, 3), (5, 4), (7, 5)]), (1.0, [(2, 4)])
    ], "a dotted half chord and the quarter that fills the bar"
    assert (result.bars_overfull, result.bars_short, result.bars_defective) == (0, 0, 0)


def test_a_double_dotted_note_keeps_both_of_its_dots(engraved):
    """The second dot is out of reach of the notehead, so it is found beside the
    first (glyph_rhythm.dots._dot_runs). Even bars hold a single-dotted control."""
    result = tabextract.extract(engraved("double_dotted_note"))
    bars = emitted_bars(result.musicxml)
    assert [q for q, _n in bars[0][0]] == [3.5, 0.5], "double-dotted half, then an eighth"
    assert [q for q, _n in bars[1][0]] == [3.0, 1.0], "the control: still ONE dot"
    assert [[q for q, _n in b[0]] for b in bars] == [[3.5, 0.5], [3.0, 1.0]] * 4
    assert source_beats("double_dotted_note")[:2] == [[3.5, 0.5], [3.0, 1.0]], \
        "...which is what was engraved"
    assert any(len(note.findall("dot")) == 2
               for note in ET.fromstring(result.musicxml).iter("note"))
    assert (result.bars_overfull, result.bars_short, result.bars_defective) == (0, 0, 0)
    assert result.dots_unassigned == 0


def test_both_members_of_a_dotted_seconds_interval_keep_their_dots(engraved):
    """A seconds interval shifts one head off the column; both stem directions
    are covered, and both members keep their dot."""
    chord, stats = _chord_of_first_bar(engraved("seconds_interval_dots"))
    assert len(chord) == 2
    assert [n.dotted for n in chord] == [1, 1], "one dot each, not one and none"
    assert stats["dots_unassigned"] == 0

    result = tabextract.extract(engraved("seconds_interval_dots"))
    bars = emitted_bars(result.musicxml)
    assert [q for q, _n in bars[0][0]] == [3.0, 1.0], "a dotted half chord, then a quarter"
    assert [q for q, _n in bars[1][0]] == [3.0, 1.0], "the same the other way up"
    assert bars[0][0][0][1] == [(0, 5), (3, 6)], "both members, as one chord"
    assert (result.bars_overfull, result.bars_short, result.bars_defective) == (0, 0, 0)
    assert result.dots_unassigned == 0


def test_a_double_dot_is_not_taken_by_the_note_stacked_over_it(engraved):
    """A double dot level with a neighbouring voice's notehead goes to the note on
    its left. Bar sums aren't asserted: the voice model merges these voices."""
    page = fitz.open(engraved("double_dotted_in_chord"))[0]
    staff = next(s for s in tabextract.staves._detect_staves(page)[0] if s.kind == "standard")
    notes, stats = glyph_rhythm.decode_note_events(
        page, staff.top, staff.bottom, staff.x0, staff.x1, staff.line_ys, staff.spacing)
    halves = [n for n in notes if n.category == "notehead_half"]
    assert halves, "the double-dotted note of each bar"
    assert {n.dotted for n in halves} == {2}, "both marks, on the note that owns them"
    quarters = [n for n in notes if n.category == "notehead_filled"]
    assert {n.dotted for n in quarters} == {0}, "and none on the voice stacked over it"
    assert stats["dots_unassigned"] == 0


def test_the_bars_of_a_correct_score_all_add_up(engraved):
    result = tabextract.extract(engraved("notation_and_tab"))
    assert result.bars == 8
    assert result.bars_measured == 8
    assert (result.bars_overfull, result.bars_short, result.bars_defective) == (0, 0, 0)
    for bar in emitted_bars(result.musicxml):
        for voice in bar:
            assert sum(q for q, _n in voice) == 4.0, bar


def test_the_musicxml_holds_every_note(engraved):
    result = tabextract.extract(engraved("notation_and_tab"))
    root = ET.fromstring(result.musicxml)
    assert len(root.findall("./part/measure")) == result.bars
    pitched = [n for n in root.findall("./part/measure/note") if n.find("rest") is None]
    assert len(pitched) == result.notes == 30
    assert root.findtext("./part/measure/attributes/key/fifths") == "2"


def test_the_emitted_musicxml_loads_with_alphatab(engraved):
    """It has to load with the player's importer, not merely be well-formed."""
    result = tabextract.extract(engraved("notation_and_tab"))
    parsed = _load_musicxml_with_alphatab(result.musicxml)
    assert parsed["bars"] == result.bars
    assert parsed["notes"] == result.notes
    assert parsed["dottedBeats"] > 0


# A SMuFL font is recognised by what it draws


def test_a_smufl_font_is_recognised_from_the_codepoints_it_draws(engraved):
    """Not by name: an embedded subset has its glyph names stripped and glyph
    order minted per file."""
    doc = fitz.open(engraved("notation_and_tab"))
    page = doc[0]
    trace = page.get_texttrace()
    assert glyph_rhythm.events._smufl_music_fonts(doc, page, trace) == {"Leland"}
    # the text fonts on the same page are not music fonts
    drawn = {s.get("font", "").split("+")[-1] for s in trace}
    assert "Edwin-Roman" in drawn or "FreeSans" in drawn


def _fake_smufl_page(codes, name="Mystery", embedded=True, gid_offset=None):
    """A page drawing `codes` in one font, with control over whether a font
    program is embedded and whether the mapping is the synthetic identity."""

    class _Doc:
        def extract_font(self, _xref):
            return b"a font program" if embedded else b""

    class _Page:
        parent = _Doc()

        def get_fonts(self, full=False):
            return [(1, "ttf" if embedded else "n/a", "Type0", name, "F1", "Identity-H", 0)]

        def get_texttrace(self):
            chars = []
            for i, code in enumerate(codes):
                gid = code - 0xE000 if gid_offset == "identity" else i + 1
                chars.append((code, gid, (0.0, 0.0), (float(i), 0.0, float(i) + 1, 1.0)))
            return [{"font": name, "chars": chars}]

    page = _Page()
    return page.parent, page, page.get_texttrace()


def test_a_codepoint_is_a_claim_the_producer_wrote_not_a_credential():
    """A ToUnicode codepoint is only the producer's claim; see _smufl_music_fonts."""
    noteheads = [0xE0A4] * 6

    # the honest case: embedded, real mapping, noteheads among the glyphs
    assert glyph_rhythm.events._smufl_music_fonts(*_fake_smufl_page(noteheads)) == {"Mystery"}

    # 1. no font program in the PDF: a substitute isn't the calibrated font
    assert glyph_rhythm.events._smufl_music_fonts(
        *_fake_smufl_page(noteheads, embedded=False)) == set()

    # 2. the synthetic identity mapping a producer emits when it had no cmap
    #    to read: `U+E000 + glyph id` lands on this table's keys by arithmetic
    assert glyph_rhythm.events._smufl_music_fonts(
        *_fake_smufl_page(noteheads, gid_offset="identity")) == set()

    # 3. no noteheads. ASCII under the identity mapping lands only on clefs.
    clefs_and_meters = [0xE050, 0xE052, 0xE062, 0xE084, 0xE084, 0xE08A]
    assert all(glyph_rhythm.smufl_unknown_kind(c) != "notehead" for c in clefs_and_meters)
    assert glyph_rhythm.events._smufl_music_fonts(*_fake_smufl_page(clefs_and_meters)) == set()

    # and it still takes several recognised codepoints, not one or two
    assert glyph_rhythm.events._smufl_music_fonts(*_fake_smufl_page([0xE0A4] * 3)) == set()


def test_a_font_using_the_private_use_area_for_something_else_is_not_music():
    """Codepoints in SMuFL's range must be calibrated music symbols (Opus draws at U+F0xx)."""
    assert glyph_rhythm.events._smufl_music_fonts(
        *_fake_smufl_page([0xF0CF] * 40, name="Opus")) == set()


def test_a_page_whose_music_font_is_a_text_font_is_refused(engraved):
    """A whole PDF whose ToUnicode CMap claims letters A-H are music glyphs."""
    result = tabextract.extract(engraved("fake_music_font"))
    assert result.rhythm_provenance == {tabextract.PROV_SPACING: 1}
    assert result.confidence["rhythm"].startswith("low")
    assert result.time_signature_source.startswith("not detected")
    assert result.key_signature_source.startswith("not detected")
    assert any("no readable music-font note glyphs" in w for w in result.warnings)

    doc = fitz.open(engraved("fake_music_font"))
    page = doc[0]
    trace = page.get_texttrace()
    assert glyph_rhythm.events._smufl_music_fonts(doc, page, trace) == set()
    # the claim really is in the file, or this fixture would prove nothing
    claimed = {c[0] for span in trace for c in span["chars"]}
    assert claimed & set(glyph_rhythm.SMUFL_CODE_MAP), claimed


def test_a_music_font_may_also_draw_text_and_that_text_is_not_a_glyph_event():
    """Codepoints outside SMuFL's range are ignored (so they don't inflate the
    unknown ratio); unrecognised ones inside it, the optional block included, are reported."""
    clear_glyph_caches()
    _doc, page, _trace = _fake_smufl_page([
        0xE0A4, 0xE0A4, 0xE0A4, 0xE0A4,   # enough noteheads to qualify the font
        ord("A"), ord("3"),               # ...plus text, which is not a symbol
        0xE0D9,                           # ...a diamond notehead, deliberately uncalibrated
        0xF500,                           # ...and something from SMuFL's optional block
    ], name="Leland")
    glyphs = glyph_rhythm.extract_glyph_events(page)
    assert [e.code for e in glyphs.events] == [0xE0A4] * 4 + [0xE0D9, 0xF500]
    assert [e.calibration_key for e in glyphs.unknown] == ["U+E0D9", "U+F500"]
    assert all(e.smufl for e in glyphs.events)


def test_the_engraved_vocabulary_is_fully_calibrated(engraved):
    """Zero unknown glyphs: an unknown glyph where a flag attaches decodes as a
    wrong duration while every other signal looks healthy."""
    doc = fitz.open(engraved("notation_and_tab"))
    for page in doc:
        staves, _anomalies = tabextract.staves._detect_staves(page)
        standard = [s for s in staves if s.kind == "standard"]
        assert standard
        for staff in standard:
            _notes, stats = glyph_rhythm.decode_note_events(
                page, staff.top, staff.bottom, staff.x0, staff.x1,
                staff.line_ys, staff.spacing)
            assert stats["unknown_glyphs"] == 0, stats["unknown_gid_or_name_sample"]
            assert stats["unknown_at_flag_position"] == 0
            assert stats["stem_count"] > 0, "stems are vector strokes, not glyphs"
            assert stats["note_events"] > 0


# Staff lines broken at every barline


def _lines_pdf(path, rows, width=612.0, height=792.0, digits=()):
    """A page of horizontal rules, {y: [(x0, x1), ...]}, plus optional fret digits."""
    doc = fitz.open()
    page = doc.new_page(width=width, height=height)
    for y, spans in rows.items():
        for x0, x1 in spans:
            page.draw_line((x0, y), (x1, y), width=0.5)
    for text, x, y in digits:
        page.insert_text((x, y), text, fontsize=7, fontname="helv")
    doc.save(path)
    doc.close()
    return path


def test_abutting_furniture_below_a_staff_is_not_welded_into_a_line(tmp_path):
    """A repeat bracket of two abutting strokes (as Finale draws) below a tab staff
    isn't joined into a seventh line: a joined run needs siblings at its extent."""
    staff = {180.0 + i * 7.4: [(60.0, 300.0), (300.0, 560.0)] for i in range(6)}
    bracket_y = 180.0 + 5 * 7.4 + 10.0     # inside the 15pt cluster gap
    rows = dict(staff)
    rows[bracket_y] = [(375.0, 478.8), (478.8, 572.9)]   # abutting, 0.0pt gap
    pdf = _lines_pdf(tmp_path / "volta_weld.pdf", rows)

    page = fitz.open(pdf)[0]
    kept = tabextract.staves._long_horizontal_segments(page)
    assert len(kept) == 6, kept
    assert all(abs(x1 - x0 - 500.0) < 1.0 for _y, x0, x1 in kept), kept
    assert not any(abs(y - bracket_y) < 0.05 for y, _x0, _x1 in kept), (
        "the repeat bracket was welded into a staff line")

    staves, anomalies = tabextract.staves._detect_staves(page)
    assert [s.kind for s in staves] == ["tab"]
    assert anomalies == [], "and the tab staff was not discarded as a 7-line group"


def test_the_evidence_a_joined_run_needs_is_four_siblings_at_its_own_extent(tmp_path):
    """Both thresholds bite: one row has a single companion at its extent, one is
    nearly staff-wide but outside the match tolerance."""
    rows = {180.0 + i * 7.4: [(60.0, 300.0), (300.0, 560.0)] for i in range(6)}
    # a pair of furniture rows sharing one extent: one sibling each, not four
    for y in (180.0 + 5 * 7.4 + 8.0, 180.0 + 5 * 7.4 + 12.0):
        rows[y] = [(375.0, 478.8), (478.8, 572.9)]
    # and one nearly as wide as the staff, but not within the match tolerance
    rows[180.0 - 10.0] = [(100.0, 300.0), (300.0, 520.0)]
    pdf = _lines_pdf(tmp_path / "near_miss.pdf", rows)

    page = fitz.open(pdf)[0]
    kept = tabextract.staves._long_horizontal_segments(page)
    assert len(kept) == 6, kept
    assert all((round(x0), round(x1)) == (60, 560) for _y, x0, x1 in kept), kept
    staves, anomalies = tabextract.staves._detect_staves(page)
    assert [s.kind for s in staves] == ["tab"], "the staff survived all three"
    assert anomalies == []


def test_a_discarded_staff_sized_group_says_music_is_missing(tmp_path):
    """A discarded staff-sized group warns that music is missing and lowers fret
    confidence: losing bars can make the defective-bar count look better."""
    rows = {180.0 + i * 7.4: [(60.0, 560.0)] for i in range(6)}
    rows[180.0 + 6 * 7.4] = [(60.0, 560.0)]   # a seventh line: not a staff any more
    rows[400.0] = [(60.0, 560.0)]             # ...and a lone rule elsewhere
    for i in range(6):
        rows[500.0 + i * 7.4] = [(60.0, 560.0)]   # a real tab staff, so there IS a result
    pdf = _lines_pdf(tmp_path / "discarded.pdf", rows,
                     digits=[("3", 100.0, 505.0), ("5", 200.0, 512.4)])

    _staves, anomalies = tabextract.staves._detect_staves(fitz.open(pdf)[0])
    assert sorted(a["line_count"] for a in anomalies) == [1, 7]

    result = tabextract.extract(pdf)
    missing = [w for w in result.warnings if "MISSING from this transcription" in w]
    assert len(missing) == 1, result.warnings
    assert "1 of the ignored group(s) had at least 5 lines" in missing[0]
    assert any("line counts: [1, 7]" in w for w in result.warnings)
    assert result.confidence["frets"].startswith("medium"), (
        "a whole system's digits may be absent, which is a claim about the frets")

    # the same page without the stray groups keeps the plain high claim
    clean = _lines_pdf(tmp_path / "clean.pdf",
                       {500.0 + i * 7.4: [(60.0, 560.0)] for i in range(6)},
                       digits=[("3", 100.0, 505.0), ("5", 200.0, 512.4)])
    clean_result = tabextract.extract(clean)
    assert clean_result.extractable
    assert clean_result.confidence["frets"].startswith("high")
    assert not any("ignored" in w for w in clean_result.warnings)


def test_a_page_cropped_to_its_content_keeps_its_staff_lines(tmp_path):
    """A staff line as wide as a cropped page is kept; only rules on the page
    boundary are furniture."""
    rows = {180.0 + i * 7.4: [(0.0, 300.0), (300.0, 612.0)] for i in range(6)}
    rows[0.0] = [(0.0, 612.0)]        # the page's own top edge
    rows[792.0] = [(0.0, 612.0)]      # ...and its bottom
    pdf = _lines_pdf(tmp_path / "cropped.pdf", rows)

    page = fitz.open(pdf)[0]
    kept = tabextract.staves._long_horizontal_segments(page)
    assert len(kept) == 6, kept
    assert all(abs(x0) < 0.01 and abs(x1 - 612.0) < 0.01 for _y, x0, x1 in kept), kept

    staves, anomalies = tabextract.staves._detect_staves(page)
    assert [s.kind for s in staves] == ["tab"]
    assert anomalies == [], "the page-edge rules are not staff groups"


def test_a_staff_line_drawn_in_pieces_is_still_one_staff(engraved):
    """MuseScore draws a staff line as one abutting piece per measure; the pieces are joined."""
    page = fitz.open(engraved("tab_only"))[0]
    pieces = 0
    for drawing in glyph_rhythm.page_drawings(page):
        for item in drawing.get("items", []):
            if item[0] == "l" and abs(item[1].y - item[2].y) < 0.08:
                pieces += 1
    joined = tabextract.staves._long_horizontal_segments(page)
    assert pieces > len(joined) * 2, (
        f"{pieces} horizontal strokes joined into {len(joined)} lines - this fixture "
        "is supposed to be drawn a measure at a time")

    staves, anomalies = tabextract.staves._detect_staves(page)
    assert [s.kind for s in staves] == ["tab", "tab"]
    assert anomalies == [], "the page-edge rules are not staff groups"
    for staff in staves:
        assert staff.x1 - staff.x0 > page.rect.width * 0.5


# A staff size the cluster window measured in points could not survive


# One eight-bar figure at four staff sizes, and the systems each must yield. Below
# ~3.2mm the inter-staff gap falls under a 15pt window (#86).
STAFF_SIZE_STAVES = {
    "staff_size_7_0mm": 6,   # ten systems over two pages
    "staff_size_4_0mm": 3,
    "staff_size_2_5mm": 2,
    "staff_size_1_8mm": 1,   # all thirty-two bars on one page-wide system
}


@pytest.mark.parametrize("name", list(STAFF_SIZE_STAVES))
def test_a_small_staff_size_still_separates_notation_from_tab(name, engraved):
    """The two large sizes guard against a window that fixes small staves by
    breaking large ones."""
    expected = STAFF_SIZE_STAVES[name]
    doc = fitz.open(engraved(name))
    kinds = []
    anomalies = []
    for page in doc:
        staves, anom = tabextract.staves._detect_staves(page)
        kinds += [s.kind for s in staves]
        anomalies += anom
    assert not anomalies, f"a staff-line group was discarded: {anomalies}"
    assert kinds.count("standard") == expected
    assert kinds.count("tab") == expected
    assert kinds.count("standard") == kinds.count("tab") > 0, kinds

    # ...and the score reads, not merely detects
    result = tabextract.extract(engraved(name))
    assert result.extractable, result.reason
    assert result.tab_staff_count == result.standard_staff_count == expected
    assert result.reason is None


def test_the_cluster_window_scales_with_the_engraving_and_is_clamped():
    """Large engraving clamps to the fixed 15pt; small engraving scales with line
    spacing; interleaved systems and too few lines keep the fixed value."""
    W = tabextract.STAFF_CLUSTER_WINDOW_DEFAULT_PT
    K = tabextract.STAFF_CLUSTER_WINDOW_SPACES
    # a normal-sized staff (lines 8pt apart): 2.5 spacings exceeds 15, clamped
    assert tabextract.staves._staff_cluster_window([100.0 + i * 8.0 for i in range(6)]) == W
    # a small engraving (lines 2pt apart): the window scales down with it
    small = [100.0 + i * 2.0 for i in range(6)]
    assert tabextract.staves._staff_cluster_window(small) == pytest.approx(K * 2.0)
    assert tabextract.staves._staff_cluster_window(small) < W
    # two 6-line staves ruled 1.7pt apart and interleaved: the window measures the
    # 7.7pt spacing, not the offset (#152); the x-split separates them
    interleaved = sorted([100.0 + i * 7.7 for i in range(6)]
                         + [101.7 + i * 7.7 for i in range(6)])
    assert tabextract.staves._staff_cluster_window(interleaved) == W
    # fewer than four gaps - no staff to measure - falls back to the fixed value
    assert tabextract.staves._staff_cluster_window([100.0, 105.0]) == W


def test_a_page_whose_groups_were_all_discarded_says_so_not_notation_only(tmp_path):
    """Refused as discarded, naming its page (2, so it has to be counted), in both
    analyze() and extract()."""
    pdf = tmp_path / "merged.pdf"
    doc = fitz.open()
    notation_page = doc.new_page(width=612.0, height=792.0)
    for i in range(5):
        notation_page.draw_line((60.0, 200.0 + i * 6.0), (560.0, 200.0 + i * 6.0), width=0.5)
    merged_page = doc.new_page(width=612.0, height=792.0)
    for i in range(11):
        merged_page.draw_line((60.0, 200.0 + i * 7.4), (560.0, 200.0 + i * 7.4), width=0.5)
    doc.save(pdf)
    doc.close()
    _staves, anomalies = tabextract.staves._detect_staves(fitz.open(pdf)[1])
    assert [a["line_count"] for a in anomalies] == [11], "one over-count group, nothing else"

    result = tabextract.extract(pdf)
    assert result.extractable is False
    assert "standard-notation only" not in result.reason
    assert "discarded" in result.reason
    assert "(page(s) 2)" in result.reason
    assert result.systems_unread == 1
    assert result.systems_unread_pages == [2]

    info = tabextract.analyze(pdf)
    assert info["extractable"] is False
    assert info["reason"] == result.reason

    # ...while a genuinely notation-only page keeps the notation-only reason
    plain = _lines_pdf(tmp_path / "notation.pdf",
                       {200.0 + i * 6.0: [(60.0, 560.0)] for i in range(5)})
    plain_result = tabextract.extract(plain)
    assert plain_result.extractable is False
    assert "standard-notation only" in plain_result.reason
    assert plain_result.systems_unread == 0


# Every rest value and every flag hook


def test_every_rest_value_is_read_from_the_glyph_that_spells_it(engraved):
    """SMuFL spells the half and whole rest with separate codepoints, so the
    value is read, not guessed."""
    result = tabextract.extract(engraved("rests_and_flags"))
    assert result.extractable
    rests = [(q, notes) for bar in emitted_bars(result.musicxml)
             for voice in bar for q, notes in voice if not notes]
    assert sorted({q for q, _n in rests}) == [0.125, 0.25, 0.5, 1.0, 2.0, 4.0], rests


def test_the_rest_the_engraving_names_is_the_rest_its_position_says(engraved):
    """The positional half/whole rule (the only one Maestro and Opus allow)
    agrees with rests whose value SMuFL names in the codepoint."""
    doc = fitz.open(engraved("rests_and_flags"))
    named = {"rest_whole": 4.0, "rest_half": 2.0}
    checked = collections.Counter()
    try:
        for page in doc:
            staves, _anomalies = tabextract.staves._detect_staves(page)
            standard = [s for s in staves if s.kind == "standard"]
            glyphs = glyph_rhythm.extract_glyph_events(page)
            for staff in standard:
                pad = (staff.bottom - staff.top) * 1.6
                for ev in glyphs.events:
                    if ev.category not in named:
                        continue
                    if not staff.top - pad <= ev.yc <= staff.bottom + pad:
                        continue
                    assert ev.ink_measured, "the rule needs the ink, not the metrics box"
                    base, decided = glyph_rhythm.half_or_whole_rest(
                        ev.yc, staff.line_ys, staff.spacing)
                    assert decided, (ev.category, ev.yc, staff.line_ys)
                    assert base == named[ev.category], (
                        f"the engraving says {ev.category} ({named[ev.category]} quarters), "
                        f"its position on the staff says {base}")
                    checked[ev.category] += 1
    finally:
        doc.close()
    # ...and both readings really were exercised, in both directions
    assert checked == {"rest_whole": 1, "rest_half": 1}, checked


def test_a_flagged_thirty_second_is_not_read_as_a_quarter(engraved):
    """An unbeamed filled note is shortened only by its flag glyph."""
    result = tabextract.extract(engraved("rests_and_flags"))
    bars = emitted_bars(result.musicxml)
    thirty_seconds = bars[4][0][:8]
    assert [q for q, _n in thirty_seconds] == [0.125] * 8
    assert sum(q for q, _n in bars[4][0]) == 4.0
    # the flagged sixteenths in bar 2, likewise unbeamed
    assert [q for q, _n in bars[1][0]] == [0.5, 0.5, 0.25, 0.25, 0.25, 0.25, 2.0]


def test_the_rest_fixture_matches_the_score_it_was_engraved_from(engraved):
    result = tabextract.extract(engraved("rests_and_flags"))
    extracted = [[q for q, _notes in voices[0]] for voices in emitted_bars(result.musicxml)]
    assert extracted == source_beats("rests_and_flags")
    assert (result.bars_overfull, result.bars_short, result.bars_defective) == (0, 0, 0)


def test_a_thirty_second_under_a_beam_is_not_read_as_a_sixteenth(engraved):
    """A third beam stroke sits outside beam_y_tol of the stem tip but still
    counts. Literal durations, not bar totals, which two errors can cancel."""
    result = tabextract.extract(engraved("thirty_second_beams"))
    bars = [[q for q, _n in voices[0]] for voices in emitted_bars(result.musicxml)]

    # a dotted eighth and two 32nds filling one beat
    assert bars[0] == [0.75, 0.125, 0.125, 1.0, 2.0]
    # two 32nds under a beam of their own
    assert bars[1] == [0.125, 0.125, 0.25, 0.5, 1.0, 2.0]
    # four of them, so the count isn't a two-note accident
    assert bars[2] == [0.125, 0.125, 0.125, 0.125, 0.5, 1.0, 2.0]

    assert bars == source_beats("thirty_second_beams")
    assert (result.bars_overfull, result.bars_short, result.bars_defective) == (0, 0, 0)


def test_the_flagged_thirty_seconds_beside_them_were_never_wrong(engraved):
    """Control: bar 4's adjacent 32nds in separate beam groups are flagged, and
    read right, so the beam count and not adjacency decides."""
    result = tabextract.extract(engraved("thirty_second_beams"))
    bars = [[q for q, _n in voices[0]] for voices in emitted_bars(result.musicxml)]
    assert bars[3] == [0.5, 0.25, 0.125, 0.125, 0.125, 0.125, 0.25, 0.5, 2.0]

    # ...and no beam is drawn over them: the flags carry the reading
    doc = fitz.open(engraved("thirty_second_beams"))
    page = doc[0]
    flags = [e for e in glyph_rhythm.extract_glyph_events(page).events
             if e.category == "flag32"]
    assert len(flags) == 4, "one per 32nd in bar 4, on both staves"


def test_engraved_rests_are_never_reported_as_inferred_silence(engraved):
    """Negative control for Rule 14: printed rests are never marked as inferred
    silence or replaced by `<forward>`."""
    result = tabextract.extract(engraved("rests_and_flags"))
    rests = [(q, notes) for bar in emitted_bars(result.musicxml)
             for voice in bar for q, notes in voice if not notes]
    assert len(rests) == 14, rests
    assert result.bars_padded == 0
    assert result.padded_bars == []
    assert result.inferred_rest_quarters == 0.0
    assert result.bars_unread == 0
    assert "<forward>" not in result.musicxml
    assert not any("deduced from the time signature" in w for w in result.warnings)
    # every rest is a real rest element
    root = ET.fromstring(result.musicxml)
    written = [n for n in root.findall("./part/measure/note")
               if n.find("rest") is not None]
    assert len(written) == 14
    assert result.confidence["rhythm"].startswith("high")
    assert "bar(s)" not in result.confidence["rhythm"], "nothing to qualify it with"


def test_a_repeat_with_ending_brackets_leaves_its_staves_alone(engraved):
    """A bracket close under a staff disturbs neither the staff nor its group.
    This engraver leaves a gap in the bracket, so it doesn't reproduce the weld."""
    pdf = engraved("volta")
    doc = fitz.open(pdf)
    for page in doc:
        staves, anomalies = tabextract.staves._detect_staves(page)
        assert [s.kind for s in staves] == ["standard", "tab", "standard", "tab"]
        assert anomalies == [], "no group was discarded"

    result = tabextract.extract(pdf)
    assert result.tab_staff_count == 2
    assert result.rhythm_provenance == {tabextract.PROV_GLYPHS: 2}
    # The repeat's thick-thin barline is two close strokes, merged by
    # _detect_barlines (BARLINE_STROKE_MERGE_SPACES), so no phantom ninth bar.
    bars = emitted_bars(result.musicxml)
    assert len(bars) == 8
    assert [len(v[0]) for v in bars] == [4, 4, 4, 4, 4, 4, 4, 4]
    assert result.bars_unread == 0
    assert result.unread_bars == []
    assert (result.bars_overfull, result.bars_short, result.bars_defective) == (0, 0, 0)
    assert "<forward>" not in result.musicxml
    assert not any("hold nothing that was read" in w for w in result.warnings)
    assert result.confidence["rhythm"] == (
        "high - decoded directly from the notehead/stem/flag/beam/dot glyphs "
        "in the score's own engraving")


def _barline_structure(musicxml_text):
    """{measure_number: {location: {bar_style, repeat, ending}}} from the emitted
    <barline> elements (profile Rule 15)."""
    out = {}
    for measure in ET.fromstring(musicxml_text).findall("./part/measure"):
        num = int(measure.get("number"))
        for bl in measure.findall("barline"):
            loc = bl.get("location")
            rec = {}
            bar_style = bl.findtext("bar-style")
            if bar_style:
                rec["bar_style"] = bar_style
            ending = bl.find("ending")
            if ending is not None:
                rec["ending"] = (ending.get("number"), ending.get("type"))
            repeat = bl.find("repeat")
            if repeat is not None:
                rec["repeat"] = repeat.get("direction")
            out.setdefault(num, {})[loc] = rec
    return out


def test_volta_pdf_emits_exactly_the_barlines_its_own_source_declares(engraved):
    """Against the literal structure of fixture_volta in engrave_fixtures.py, so
    a barline in the wrong place fails even when totals agree."""
    pdf = engraved("volta")
    result = tabextract.extract(pdf)
    assert result.extractable
    assert result.bars == 8, "the fixture's own source declares 8 measures"
    assert _barline_structure(result.musicxml) == {
        4: {
            "left": {"ending": ("1", "start")},
            "right": {"bar_style": "light-heavy", "ending": ("1", "stop"),
                      "repeat": "backward"},
        },
        5: {
            "left": {"ending": ("2", "start")},
            "right": {"ending": ("2", "stop")},
        },
    }
    # Reading repeat structure moves no Rule 8 figure (#134 Rule 15).
    assert (result.bars_overfull, result.bars_short, result.bars_defective,
            result.bars_padded, result.inferred_rest_quarters, result.notes) == (
        0, 0, 0, 0, 0.0, 32)
    assert result.repeats_unread == 0
    assert result.endings_unread == 0
    assert result.endings_truncated == 0
    assert result.form_marks_unanchored == 0


def test_repeat_structure_pdf_emits_exactly_the_barlines_its_own_source_declares(engraved):
    """Forward repeat, three endings (one two bars long), a `discontinue` ending,
    a mid-score double barline and a final one."""
    pdf = engraved("repeat_structure")
    result = tabextract.extract(pdf)
    assert result.extractable
    assert result.bars == 8, "the fixture's own source declares 8 measures"
    assert _barline_structure(result.musicxml) == {
        1: {"left": {"bar_style": "heavy-light", "repeat": "forward"}},
        3: {
            "left": {"ending": ("1", "start")},
            "right": {"bar_style": "light-heavy", "ending": ("1", "stop"),
                      "repeat": "backward"},
        },
        4: {"left": {"ending": ("2", "start")}},
        5: {"right": {"ending": ("2", "discontinue")}},
        6: {"right": {"bar_style": "light-light"}},
        7: {
            "left": {"ending": ("3", "start")},
            "right": {"ending": ("3", "stop")},
        },
        8: {"right": {"bar_style": "light-heavy"}},
    }
    assert (result.bars_overfull, result.bars_short, result.bars_defective,
            result.bars_padded, result.inferred_rest_quarters, result.notes) == (
        0, 0, 0, 0, 0.0, 32)
    assert result.repeats_unread == 0
    assert result.endings_unread == 0
    assert result.endings_truncated == 0
    assert result.form_marks_unanchored == 0
    assert result.endings_incomplete == 0
    assert result.confidence["structure"] == (
        "high - repeat barlines, volta brackets and navigation marks read directly from the "
        "score's own engraving")


def test_repeat_structure_pdf_plays_in_the_order_the_repeats_and_endings_say(engraved):
    """Loaded with the player's alphaTab importer, the repeats and three endings
    play in the order the score says."""
    pdf = engraved("repeat_structure")
    result = tabextract.extract(pdf)
    loaded = _load_musicxml_with_alphatab(result.musicxml, repeats=True)
    assert loaded["tickLookup"] == [1, 2, 3, 1, 2, 4, 5, 6, 7, 8]
    repeats = loaded["repeats"]
    assert repeats[0]["isRepeatStart"] is True
    assert repeats[2]["isRepeatEnd"] is True
    assert repeats[2]["repeatCount"] == 2
    # alternateEndings is alphaTab's own bitmask (bit n-1 set means ending n):
    # ending 1 on bar 3, ending 2 on bars 4-5, ending 3 on bar 7.
    assert repeats[2]["alternateEndings"] == 1
    assert repeats[3]["alternateEndings"] == 2
    assert repeats[4]["alternateEndings"] == 2
    assert repeats[6]["alternateEndings"] == 4


def test_a_discontinued_ending_abutting_the_next_ones_hook_still_reads_discontinue(engraved):
    """Ending 1 has no closing hook right before ending 2's opening hook at the same
    barline: the neighbour's hook mustn't count as ending 1's own."""
    pdf = engraved("adjacent_endings")
    result = tabextract.extract(pdf)
    assert result.extractable
    assert result.bars == 8, "the fixture's own source declares 8 measures"
    assert _barline_structure(result.musicxml) == {
        1: {"left": {"bar_style": "heavy-light", "repeat": "forward"}},
        3: {
            "left": {"ending": ("1", "start")},
            "right": {"ending": ("1", "discontinue")},
        },
        4: {
            "left": {"ending": ("2", "start")},
            "right": {"bar_style": "light-heavy", "ending": ("2", "stop"),
                      "repeat": "backward"},
        },
        6: {
            "left": {"ending": ("3", "start")},
            "right": {"ending": ("3", "stop")},
        },
        8: {"right": {"bar_style": "light-heavy"}},
    }
    assert (result.bars_overfull, result.bars_short, result.bars_defective,
            result.bars_padded, result.inferred_rest_quarters, result.notes) == (
        0, 0, 0, 0, 0.0, 32)
    assert result.repeats_unread == 0
    assert result.endings_unread == 0
    assert result.endings_truncated == 0
    assert result.form_marks_unanchored == 0
    assert result.endings_incomplete == 0

    loaded = _load_musicxml_with_alphatab(result.musicxml, repeats=True)
    assert loaded["tickLookup"] == [1, 2, 3, 1, 2, 4, 5, 6, 7, 8]


# Navigation marks (issue #134 phase 2, Rule 16)


def _navigation_structure(musicxml_text):
    """{measure_number: [(where, symbol_or_words, sound_dict)]} from the <direction>s;
    `where` is "before" or "after" the notes. The opening tempo is skipped."""
    out = {}
    for measure in ET.fromstring(musicxml_text).findall("./part/measure"):
        num = int(measure.get("number"))
        children = list(measure)
        note_positions = [i for i, el in enumerate(children)
                          if el.tag in ("note", "forward")]
        first_note = note_positions[0] if note_positions else len(children)
        for i, el in enumerate(children):
            if el.tag != "direction":
                continue
            dtype = el.find("direction-type")
            if dtype is None or dtype.find("metronome") is not None:
                continue
            what = dtype.find("words")
            what = what.text if what is not None else dtype[0].tag
            sound = el.find("sound")
            attrs = dict(sound.attrib) if sound is not None else None
            where = "before" if i < first_note else "after"
            out.setdefault(num, []).append((where, what, attrs))
    return out


def test_navigation_pdf_binds_every_mark_to_the_bar_it_is_engraved_over(engraved):
    """Every mark lands on its source bar with its <sound>; the segno arrives by SMuFL
    codepoint here, not the library's Finale glyph ID."""
    pdf = engraved("navigation")
    result = tabextract.extract(pdf)
    assert result.extractable
    assert result.bars == 8, "the fixture's own source declares 8 measures"
    assert _navigation_structure(result.musicxml) == {
        1: [("before", "segno", {"segno": "segno"})],
        2: [("after", "To Coda", {"tocoda": "coda"})],
        4: [("after", "D.S. al Coda", {"dalsegno": "segno"})],
        6: [("before", "coda", {"coda": "coda"})],
        7: [("after", "Fine", {"fine": "yes"})],
        8: [("after", "D.C. al Fine", {"dacapo": "yes"})],
    }
    # No repeat or volta here: the two features read independently.
    assert _barline_structure(result.musicxml) == {
        8: {"right": {"bar_style": "light-heavy"}},
    }
    # A navigation mark carries no duration, so no Rule 8 figure moves (#134).
    assert (result.bars_overfull, result.bars_short, result.bars_defective,
            result.bars_padded, result.inferred_rest_quarters, result.notes) == (
        0, 0, 0, 0, 0.0, 32)
    assert result.nav_marks_unanchored == 0
    assert result.nav_marks_unresolved == 0
    assert result.nav_marks_unresolved_bars == []
    assert result.confidence["structure"] == (
        "high - repeat barlines, volta brackets and navigation marks read directly from the "
        "score's own engraving")


def test_navigation_pdf_is_correct_musicxml_that_alphatab_reads_as_plain_jumps(engraved):
    """alphaTab 1.9's importer reads the nested `<sound>` but not "al Coda"/"al Fine"
    in `<words>`, so it plays plain jumps; the web player reads the words."""
    pdf = engraved("navigation")
    result = tabextract.extract(pdf)
    loaded = _load_musicxml_with_alphatab(result.musicxml, repeats=True)
    assert loaded["tickLookup"] == [1, 2, 3, 4, 1, 2, 3, 4, 5, 6, 7, 8]

    hoisted = re.sub(
        r"(<direction[^>]*>.*?)(\s*<sound [^/]*/>)(\s*</direction>)",
        lambda m: m.group(1) + m.group(3) + m.group(2),
        result.musicxml, flags=re.S)
    assert hoisted != result.musicxml
    played = _load_musicxml_with_alphatab(hoisted, repeats=True)
    assert played["tickLookup"] == loaded["tickLookup"], (
        "the measure-level form reads the same plain jumps as the nested one")


# An unrecognised notehead, at a density no ratio can see


def test_an_unrecognised_notehead_is_reported_however_few_there_are(engraved):
    """Uncalibrated diamond noteheads degrade the decode even when the unknown
    ratio is under its threshold, as on this dense system."""
    result = tabextract.extract(engraved("harmonics_dense"))
    assert result.extractable
    # the system carrying the two harmonics is degraded; the other is not
    assert result.rhythm_provenance == {tabextract.PROV_GLYPHS_DEGRADED: 1,
                                        tabextract.PROV_GLYPHS: 1}
    assert not result.confidence["rhythm"].startswith("high")
    assert any("not been calibrated" in w for w in result.warnings)
    assert any("U+E0DB" in w for w in result.warnings), (
        "the unrecognised codepoint is named, so it can be calibrated later")
    # All 96 notes are read. Bar 1 loses a beat: one digit couldn't be assigned
    # to a string, so the padding is marked and the bar reported short.
    assert result.notes == 96, "nothing was dropped - this is a missing beat, not a note"
    assert (result.bars_overfull, result.bars_short, result.bars_defective) == (0, 1, 1)
    assert result.bars_padded == 1
    assert result.padded_bars == [1]
    assert result.inferred_rest_quarters == 0.5, "one eighth note of it"
    assert any("deduced from the time signature" in w for w in result.warnings)
    # the confidence states the defect though one bar in eight is under the threshold
    assert "1 of 8 bar(s) do not add up" in result.confidence["rhythm"]

    doc = fitz.open(engraved("harmonics_dense"))
    degraded = 0
    for page in doc:
        for staff in tabextract.staves._detect_staves(page)[0]:
            if staff.kind != "standard":
                continue
            _notes, stats = glyph_rhythm.decode_note_events(
                page, staff.top, staff.bottom, staff.x0, staff.x1,
                staff.line_ys, staff.spacing)
            if not stats["unknown_noteheads"]:
                continue
            degraded += 1
            assert stats["unknown_ratio"] < tabextract.rhythm._UNKNOWN_RATIO_WARN, (
                "if the ratio could see this, the gate would not be needed")
            assert stats["unknown_at_flag_position"] == 0
    assert degraded == 1


def test_a_bracket_round_a_fret_that_cannot_sound_a_harmonic_writes_a_plain_note(engraved):
    """Bracketed 2s (a Finale harmonic mark MuseScore can't engrave) can't sound a
    harmonic, so they are written plain (Rule 19) and nothing else changes."""
    marked = tabextract.extract(engraved("harmonic_brackets"))
    plain = tabextract.extract(engraved("notation_and_tab"))

    # The brackets are read: each encloses a digit on its page.
    doc = fitz.open(engraved("harmonic_brackets"))
    enclosed = 0
    for page in doc:
        staves, _anomalies = tabextract.staves._detect_staves(page)
        tabs = [st for st in staves if st.kind == "tab"]
        tokens = tabextract.frets._extract_digit_tokens(page)
        by_staff, _unmatched = tabextract.frets._assign_tokens_to_tab_staves(tokens, tabs)
        marks = tabextract.frets._harmonic_bracket_marks(page)
        for index, toks in by_staff.items():
            enclosed += tabextract.frets._mark_harmonic_digits(toks, tabs[index], marks)
            assert {t.text for t in toks if t.harmonic} <= {"2"}
    assert enclosed == 4

    assert marked.musicxml.count("<harmonic") == 0
    assert "<notehead>" not in marked.musicxml
    for field in ("bars", "beats", "notes", "bars_overfull", "bars_short",
                  "bars_defective", "bars_padded", "inferred_rest_quarters"):
        assert getattr(marked, field) == getattr(plain, field), field
    assert marked.warnings == plain.warnings
    assert emitted_bars(marked.musicxml) == emitted_bars(plain.musicxml)


def test_a_bracketed_touch_fret_decides_the_kind_of_harmonic(engraved):
    """Bracketed touch frets by Rule 19: 12, 7, 5 natural; 17, 14 artificial. Plain
    frets stay plain and no duration figure moves."""
    marked = tabextract.extract(engraved("harmonic_kinds"))
    plain = tabextract.extract(engraved("notation_and_tab"))

    root = ET.fromstring(marked.musicxml)
    harmonics = [
        (note.get("id"),
         note.findtext("notations/technical/string"),
         note.findtext("notations/technical/fret"),
         [child.tag for child in note.find("notations/technical/harmonic")],
         note.findtext("notehead"),
         note.findtext("pitch/step") + note.findtext("pitch/octave"))
        for note in root.findall(".//note")
        if note.find("notations/technical/harmonic") is not None
    ]
    assert harmonics == [
        ("n1-1-0-0", "4", "12", ["natural"], "diamond", "D4"),
        ("n2-1-1-0", "3", "7", ["natural"], "diamond", "D4"),
        ("n4-1-0-1", "3", "5", ["natural"], "diamond", "C4"),
        ("n5-1-0-0", "4", "17", ["artificial"], "diamond", "G4"),
        ("n7-1-5-0", "4", "14", ["artificial"], "diamond", "E4"),
    ], harmonics
    stop = root.find("./part/measure[@number='7']/note[@id='n7-1-4-0']")
    assert (stop.findtext("notations/technical/string"),
            stop.findtext("notations/technical/fret")) == ("4", "2")
    assert stop.find("notations/technical/harmonic") is None
    chord = root.findall("./part/measure[@number='4']/note")
    assert [n.find("notations/technical/harmonic") is None for n in chord] == \
        [True, False, True], "only the bracketed member of the chord"

    for field in ("bars", "beats", "notes", "bars_overfull", "bars_short",
                  "bars_defective", "bars_padded", "inferred_rest_quarters"):
        assert getattr(marked, field) == getattr(plain, field), field

    def rhythm(xml):
        return [[[(quarters, len(notes)) for quarters, notes in voice] for voice in bar]
                for bar in emitted_bars(xml)]
    assert rhythm(marked.musicxml) == rhythm(plain.musicxml)


def test_expression_marks_are_not_read_as_incomprehension():
    """An accent, fermata, dynamic or repeat dot says nothing about duration, so it
    doesn't count as unread; an unknown flag does."""
    assert glyph_rhythm.smufl_unknown_kind(0xE0DB) == "notehead"
    assert glyph_rhythm.smufl_unknown_kind(0xE244) == "duration"       # a flag
    assert glyph_rhythm.smufl_unknown_kind(0xE4E9) == "duration"       # a rest
    assert glyph_rhythm.smufl_unknown_kind(0xE4A0) == "furniture"      # accent
    assert glyph_rhythm.smufl_unknown_kind(0xE4C0) == "furniture"      # fermata
    assert glyph_rhythm.smufl_unknown_kind(0xE520) == "furniture"      # dynamic
    assert glyph_rhythm.smufl_unknown_kind(0xE044) == "furniture"      # repeat dots
    # a codepoint in a block this decoder has no opinion about counts as
    # duration-bearing, which is the fail-safe direction
    assert glyph_rhythm.smufl_unknown_kind(0xF500) == "duration"


def test_furniture_alone_does_not_degrade_a_clean_decode():
    clear_glyph_caches()
    # SMUFL_CODE_MAP maps 0xE044 to "repeat_dot" (see DOT_LIKE_CATS), so only the
    # accent and the fermata are unread.
    _doc, page, _trace = _fake_smufl_page(
        [0xE0A4] * 8 + [0xE4A0, 0xE4C0, 0xE044], name="Leland")
    glyphs = glyph_rhythm.extract_glyph_events(page)
    assert len(glyphs.unknown) == 2, "they are still seen"
    kinds = {glyph_rhythm.smufl_unknown_kind(e.code) for e in glyphs.unknown}
    assert kinds == {"furniture"}
    repeat_dot = next(e for e in glyphs.events if e.code == 0xE044)
    assert repeat_dot.category == "repeat_dot"


def test_a_second_font_supplying_one_glyph_is_still_accounted_for():
    """A single harmonic notehead drawn in a fallback font (Bravura on a Leland
    page) is reported, though that font draws too little to qualify alone."""
    clear_glyph_caches()

    class _Doc:
        def extract_font(self, _xref):
            return b"a font program"

    class _Page:
        parent = _Doc()

        def get_fonts(self, full=False):
            return [(1, "ttf", "Type0", "Leland", "F1", "Identity-H", 0),
                    (2, "ttf", "Type0", "Bravura", "F2", "Identity-H", 0)]

        def get_texttrace(self):
            return [
                {"font": "Leland",
                 "chars": [(0xE0A4, i + 1, (0.0, 0.0), (float(i), 0.0, float(i) + 1, 1.0))
                           for i in range(8)]},
                # one glyph only, from the fallback font: a real harmonic
                {"font": "Bravura", "chars": [(0xE0E2, 1, (0.0, 0.0), (9.0, 0.0, 10.0, 1.0))]},
            ]

    glyphs = glyph_rhythm.extract_glyph_events(_Page())
    assert [e.code for e in glyphs.unknown] == [0xE0E2]
    assert glyph_rhythm.smufl_unknown_kind(0xE0E2) == "notehead"


# Tablature with no notation staff beside it


def test_tablature_alone_falls_back_to_spacing_and_says_which(engraved):
    """A stemless tab staff has no rhythm: durations come from spacing, at low
    confidence, with the reason named."""
    result = tabextract.extract(engraved("tab_only"))
    assert result.extractable
    assert result.tab_staff_count == 2
    assert result.standard_staff_count == 0
    assert result.bars == 12
    assert result.notes == 48
    assert result.rhythm_provenance == {tabextract.PROV_SPACING: 2}
    assert result.confidence["rhythm"].startswith("low")
    assert any("own system" in w for w in result.warnings)
    assert any("inferred from horizontal spacing" in w for w in result.warnings)
    assert result.time_signature_source.startswith("not detected")
    # which bars came from spacing, as data, one entry per emitted bar
    assert result.spacing_bars == list(range(1, 13))
    assert result.degraded_bars == []


def test_a_degraded_system_names_the_bars_it_produced(engraved):
    """A staff read from the engraving with something left unread names its bars."""
    result = tabextract.extract(engraved("harmonics_dense"))
    assert result.rhythm_provenance == {tabextract.PROV_GLYPHS_DEGRADED: 1,
                                        tabextract.PROV_GLYPHS: 1}
    assert result.degraded_bars == [1, 2, 3, 4]
    assert result.spacing_bars == []
    named = next(w for w in result.warnings
                 if "1 staff system(s) were read from the engraved" in w)
    assert "The bars they produced are: 1, 2, 3, 4." in named


def test_a_final_system_too_short_to_detect_is_read(engraved):
    """A final system an engraver didn't stretch is still a staff
    (SHORT_STAFF_LEN_RATIO); this fixture is the only cover."""
    assert len(source_beats("tab_only_short_last_system")) == 8
    result = tabextract.extract(engraved("tab_only_short_last_system"))
    assert result.extractable
    assert result.bars == 8, "every bar engraved, including the short system's two"
    assert result.tab_staff_count == 2, "the short second system is a staff"
    assert result.notes == 32
    # nothing lost, so the counter says zero (#152)
    assert result.systems_unread == 0
    assert result.systems_unread_pages == []


# Two voices in one bar


def test_two_voices_in_one_bar_are_separated_by_their_stems(engraved):
    """Stems-up quarters over stems-down eighths: each voice holds exactly 4/4."""
    result = tabextract.extract(engraved("two_voices"))
    assert result.extractable
    assert result.bars == 8
    assert result.notes == 96, "4 quarters + 8 eighths, eight times over"
    assert (result.bars_overfull, result.bars_short, result.bars_defective) == (0, 0, 0)

    bars = emitted_bars(result.musicxml)
    assert all(len(voices) == 2 for voices in bars), bars
    for upper, lower in bars:
        assert [q for q, _n in upper] == [1.0] * 4
        assert [q for q, _n in lower] == [0.5] * 8
    assert any("concurrent voices" in w for w in result.warnings)


def test_the_second_voice_really_sounds_at_the_same_time(engraved):
    """More sounding voices than bars means the second voice loaded as concurrent."""
    result = tabextract.extract(engraved("two_voices"))
    parsed = _load_musicxml_with_alphatab(result.musicxml)
    assert parsed["voices"] > parsed["bars"], parsed


# A unison shared by two voices (issue #116)


def test_a_unison_shared_by_two_voices_splits_across_their_stems(engraved):
    """A unison on every beat is one glyph stamped twice, once per stem; one copy
    binds to each stem."""
    result = tabextract.extract(engraved("unison_voices"))
    assert result.extractable
    assert result.bars == 8
    assert result.notes == 96, "4 quarters + 8 eighths, eight times over"
    assert result.beats == 96
    assert (result.bars_overfull, result.bars_short, result.bars_defective) == (0, 0, 0)

    bars = emitted_bars(result.musicxml)
    assert all(len(voices) == 2 for voices in bars), bars
    for upper, lower in bars:
        assert [q for q, _n in upper] == [1.0] * 4
        assert [q for q, _n in lower] == [0.5] * 8


def test_a_unison_shared_by_two_voices_is_overfull_without_the_stem_split(engraved, monkeypatch):
    """With only the best-ranked stem per notehead, every bar goes overfull."""
    real_rank_stems = glyph_rhythm.stems._rank_stems
    for module in (glyph_rhythm.stems, glyph_rhythm.notes):
        monkeypatch.setattr(module, "_rank_stems",
                            lambda *a, **k: real_rank_stems(*a, **k)[:1])
    result = tabextract.extract(engraved("unison_voices"))
    assert result.extractable
    assert result.bars == 8
    assert result.beats == 64
    assert (result.bars_overfull, result.bars_short, result.bars_defective) == (8, 0, 8)


# A unison that is one member of a chord (issue #137)


def test_a_unison_inside_a_chord_sounds_in_both_voices(engraved):
    """The upper chord shares its lower member with the lower voice's eighth: three
    noteheads, two tab digits. Both voices come back whole."""
    result = tabextract.extract(engraved("unison_in_chord"))
    assert result.extractable
    assert result.bars == 8
    assert result.beats == 96, "4 chords + 8 eighths, eight times over"
    assert result.notes == 128, "the chord is two notes, so 8 + 8 a bar"
    assert (result.bars_overfull, result.bars_short, result.bars_defective) == (0, 0, 0)
    # the 32 recovered notes are an inference (no printed digit), so disclosed
    assert result.unison_digits_shared == 32, "4 shared beats a bar, eight bars"
    assert any("coincident notehead at the same position" in w for w in result.warnings)

    bars = emitted_bars(result.musicxml)
    assert all(len(voices) == 2 for voices in bars), bars
    for upper, lower in bars:
        assert [q for q, _n in upper] == [1.0] * 4
        assert [q for q, _n in lower] == [0.5] * 8
        assert all(len(n) == 2 for _q, n in upper), "every chord keeps both members"
        assert all(len(n) == 1 for _q, n in lower)
        for (_uq, chord), (_lq, alone) in zip(upper, lower[::2]):
            assert alone[0] in chord, (
                "the shared beat's lower voice plays the chord's own lower "
                "string, not a string of its own")


def test_a_unison_inside_a_chord_loses_a_voice_without_the_shared_digit(engraved, monkeypatch):
    """Without sharing the digit, the lower voice loses every shared beat: all 8
    bars short, none overfull, so the stem split alone looks resolved."""
    monkeypatch.setattr(
        tabextract.beats, "_share_unison_digits",
        lambda heads, digits, _taken, _per_group: (max(0, len(heads) - len(digits)), 0))
    result = tabextract.extract(engraved("unison_in_chord"))
    assert result.extractable
    assert result.bars == 8
    assert result.beats == 64
    assert result.notes == 96
    assert (result.bars_overfull, result.bars_short, result.bars_defective) == (0, 8, 8)
    assert result.unison_digits_shared == 0


# Three voices in one bar (issue #133)


def test_three_voices_are_separated_and_every_voice_sums_to_the_meter(engraved):
    """Melody, eighth-note arpeggio and a whole-note bass all attack on beat one;
    each of the three voices sums to the meter (Rule 8)."""
    result = tabextract.extract(engraved("three_voices"))
    assert result.extractable
    assert result.bars == 8
    assert result.notes == 104, "4 quarters + 8 eighths + 1 whole, eight times over"
    assert (result.bars_overfull, result.bars_short, result.bars_defective) == (0, 0, 0)

    bars = emitted_bars(result.musicxml)
    assert all(len(voices) == 3 for voices in bars), bars
    for melody, arpeggio, bass in bars:
        assert [q for q, _n in melody] == [1.0] * 4
        assert [q for q, _n in arpeggio] == [0.5] * 8
        assert [q for q, _n in bass] == [4.0]
        for voice in (melody, arpeggio, bass):
            assert sum(q for q, _n in voice) == 4.0, (melody, arpeggio, bass)


def test_the_third_voice_really_sounds_at_the_same_time_as_the_first_two(engraved):
    """Three times as many sounding voices as bars: all three loaded as concurrent."""
    result = tabextract.extract(engraved("three_voices"))
    parsed = _load_musicxml_with_alphatab(result.musicxml)
    assert parsed["voices"] == 3 * parsed["bars"], parsed


def test_a_ceiling_of_two_voices_loses_the_third_below(engraved, monkeypatch):
    """With the ceiling at two, the bass folds into the arpeggio's voice: every bar overfull."""
    monkeypatch.setattr(tabextract.voices, "_MAX_VOICES", 2)
    result = tabextract.extract(engraved("three_voices"))
    assert result.extractable
    assert result.bars == 8
    assert (result.bars_overfull, result.bars_short, result.bars_defective) == (8, 0, 8)
    bars = emitted_bars(result.musicxml)
    assert all(len(voices) == 2 for voices in bars), bars


# Tuplets and ties: known gaps, pinned as gaps


def test_a_triplet_is_not_shortened_and_its_bar_is_reported_overfull(engraved):
    """Tuplets aren't detected, so a triplet bar must report itself overfull; the
    blanket tuplet caveat appears on every score and proves nothing."""
    result = tabextract.extract(engraved("tuplet_and_tie"))
    assert result.extractable
    assert result.bars == 8
    assert result.bars_overfull == 2, "the two triplet bars, and only those"
    assert result.bars_short == 0
    assert result.bars_defective == 2
    assert any("hold more than their time signature" in w for w in result.warnings)

    bars = emitted_bars(result.musicxml)
    triplet_bar = bars[0][0]
    assert [q for q, _n in triplet_bar] == [0.5, 0.5, 0.5, 1.0, 2.0]
    assert sum(q for q, _n in triplet_bar) == 4.5, "half a quarter over the meter"
    # the bars that do add up still do
    assert sum(q for q, _n in bars[3][0]) == 4.0


def test_a_tie_across_a_barline_is_seen_by_the_decoder(engraved):
    """A tie (a vector curve) is flagged at both ends. The fixture's second tie spans a
    system break and isn't matched: a known limit, pinned."""
    doc = fitz.open(engraved("tuplet_and_tie"))
    per_staff = []
    for page in doc:
        for staff in tabextract.staves._detect_staves(page)[0]:
            if staff.kind != "standard":
                continue
            notes, stats = glyph_rhythm.decode_note_events(
                page, staff.top, staff.bottom, staff.x0, staff.x1,
                staff.line_ys, staff.spacing)
            per_staff.append((sum(1 for n in notes if n.tied_next),
                              sum(1 for n in notes if n.tied_prev),
                              stats["curve_count"]))

    assert len(per_staff) == 2, "two systems"
    assert per_staff[0][:2] == (1, 1), (
        "the tie inside the first system is matched at both of its ends")
    assert per_staff[1][:2] == (0, 0), "the one split across the break is not"
    assert all(curves > 0 for _next, _prev, curves in per_staff), (
        "the split tie's partial curves are still found on both staves")


def test_a_tie_is_written_at_both_ends_and_leaves_the_beats_alone(engraved):
    """A tie leaves the beats alone and is written as both `<tie>` (sound) and
    `<tied>` (the mark alphaTab reads); see docs/musicxml-tab-profile.md, Rule 18."""
    result = tabextract.extract(engraved("tuplet_and_tie"))
    bars = emitted_bars(result.musicxml)
    for index in (1, 2, 5, 6):
        assert sum(q for q, _n in bars[index][0]) == 4.0, (
            f"bar {index + 1} is one of the tied pair and still adds up")

    phrase = [[(2.0, [(2, 4)]), (2.0, [(0, 3)])], [[(2.0, [(0, 3)]), (2.0, [(2, 3)])]]]
    assert bars[1] == [phrase[0]], bars[1]
    assert bars[2] == phrase[1], bars[2]
    measures = ET.fromstring(result.musicxml).findall("./part/measure")
    held = [(m.get("number"), n.findtext("notations/technical/fret"))
            for m in measures for n in m.findall("note")
            if n.find("tie[@type='stop']") is not None]
    assert held == [("3", "0")], "one tie, its destination the open third string in bar 3"
    # The split tie isn't written: the repeated phrase comes out as two struck notes.
    assert bars[5] == [phrase[0]], bars[5]
    assert bars[6] == phrase[1], bars[6]

    root = ET.fromstring(result.musicxml)
    measures = root.findall("./part/measure")
    assert len(measures[1].findall("./note/tie[@type='start']")) == 1
    assert len(measures[2].findall("./note/tie[@type='stop']")) == 1
    assert len(measures[1].findall("./note/notations/tied[@type='start']")) == 1
    assert len(measures[2].findall("./note/notations/tied[@type='stop']")) == 1
    assert len(root.findall(".//tie")) == 2, "one tie in the whole score"
    assert len(root.findall(".//tied")) == 2

    # alphaTab matches an unnumbered <tied> on pitch alone and drops a tie whose
    # ends disagree, so both carry the same pitch, string and fret.
    first = measures[1].findall("./note")[-1]
    second = measures[2].findall("./note")[0]
    for path in ("pitch/step", "pitch/octave",
                 "notations/technical/string", "notations/technical/fret"):
        assert first.find(path).text == second.find(path).text, path

    assert result.tie_ends_unpaired == 0, (
        "the split tie is not matched by the decoder at either end, so there "
        "is no half of one here to erase")
    assert any("across a system break" in w for w in result.warnings)


# A non-standard tuning and a tempo, both read out of the page's text


def test_a_named_non_standard_tuning_and_tempo_are_read_from_the_page(engraved):
    """The tuning from the words printed above the first bar, the tempo from the metronome mark."""
    result = tabextract.extract(engraved("drop_d"))
    assert result.extractable
    assert result.tuning_label == "Drop D"
    assert result.tuning == tabextract.DROP_D_TUNING
    assert result.tuning != tabextract.DEFAULT_TUNING
    assert result.tempo == 88
    assert ET.fromstring(result.musicxml).find(".//direction/sound").get("tempo") == "88"
    assert emitted_tuning(result.musicxml) == tabextract.DROP_D_TUNING


def test_the_dropped_string_changes_the_pitch_that_sounds(engraved):
    """The open 6th string is written as D2, not E2."""
    result = tabextract.extract(engraved("drop_d"))
    root = ET.fromstring(result.musicxml)
    tunings = root.findall("./part/measure/attributes/staff-details/staff-tuning")
    assert len(tunings) == 6
    lowest = tunings[0]
    assert lowest.findtext("tuning-step") == "D"
    assert lowest.findtext("tuning-octave") == "2"


def test_a_non_standard_tuning_that_is_not_drop_d_is_read_from_its_name(engraved):
    """DADGAD read from its printed name, with no "Drop D" on the page."""
    result = tabextract.extract(engraved("dadgad"))
    assert result.extractable
    assert result.tuning_label == "DADGAD"
    assert result.tuning == ["D2", "A2", "D3", "G3", "A3", "D4"]
    assert result.tuning != tabextract.DEFAULT_TUNING
    # A recognised name is a label, not a reading of the strings (#80).
    assert result.tuning_source == tabextract.TUNING_FROM_LABEL
    assert result.confidence["tuning"].startswith("medium")
    assert emitted_tuning(result.musicxml) == result.tuning


def test_the_dadgad_tuning_changes_the_pitches_that_sound_not_only_the_label(engraved):
    """The open 6th string sounds D2 on both the staff-tuning and the note."""
    result = tabextract.extract(engraved("dadgad"))
    root = ET.fromstring(result.musicxml)

    tunings = root.findall("./part/measure/attributes/staff-details/staff-tuning")
    assert len(tunings) == 6
    # string 6 (line 1) D2 and string 2 (line 5) A3: the strings the notes use
    assert (tunings[0].findtext("tuning-step"), tunings[0].findtext("tuning-octave")) == ("D", "2")
    assert (tunings[4].findtext("tuning-step"), tunings[4].findtext("tuning-octave")) == ("A", "3")

    # The first note is the open 6th string: D2 in DADGAD, E2 in standard tuning.
    first = root.find("./part/measure/note")
    assert first.findtext("./notations/technical/string") == "6"
    assert first.findtext("./notations/technical/fret") == "0"
    assert first.findtext("./pitch/step") == "D"
    assert first.findtext("./pitch/octave") == "2"


def test_no_instrument_and_no_name_is_assumed_standard_and_says_so(engraved):
    """With no printed tuning name and no instrument, standard tuning is recorded as assumed."""
    result = tabextract.extract(engraved("notation_and_tab"))
    assert result.extractable
    assert result.tuning == tabextract.DEFAULT_TUNING
    assert result.tuning_label is None
    assert result.tuning_source == tabextract.TUNING_ASSUMED_STANDARD
    assert result.confidence["tuning"].startswith("low")
    assert "assumed" in result.confidence["tuning"]


def test_an_assigned_instrument_tuning_overrides_the_page_and_sounds_the_frets(engraved):
    """A DADGAD instrument on the drop_d fixture wins over the printed name, and
    the disagreement is reported."""
    dadgad = ["D2", "A2", "D3", "G3", "A3", "D4"]
    result = tabextract.extract(engraved("drop_d"), instrument_tuning=dadgad)
    assert result.extractable
    assert result.tuning == dadgad
    assert result.tuning_source == tabextract.TUNING_FROM_INSTRUMENT
    assert result.confidence["tuning"].startswith("high")
    # The instrument won, but the page's own name is not silently dropped.
    assert any("instrument" in w and "Drop D" in w for w in result.warnings)


def test_an_instrument_with_the_wrong_string_count_is_reported_not_applied(engraved):
    """A seven-string instrument isn't applied to a six-line tab staff; the conflict is reported."""
    seven = ["B1", "E2", "A2", "D3", "G3", "B3", "E4"]
    result = tabextract.extract(engraved("notation_and_tab"), instrument_tuning=seven)
    assert result.extractable
    assert result.tuning == tabextract.DEFAULT_TUNING
    assert result.tuning_source == tabextract.TUNING_ASSUMED_STANDARD
    assert any("7-string" in w and "6 lines" in w for w in result.warnings)


# Bars that genuinely do not add up


def test_bars_wrong_in_each_direction_are_counted_and_reported(engraved):
    """A 4/4 bar holding five quarters and one holding three are both counted."""
    result = tabextract.extract(engraved("defective_bars"))
    assert result.extractable
    assert result.bars == 8
    assert result.bars_measured == 8
    assert result.bars_overfull == 4
    # includes bars whose short voice is padded; see
    # test_a_short_voice_beside_an_overfull_one_is_reported_short
    assert result.bars_short == 4
    assert result.bars_defective == 6
    assert result.bars_defective <= result.bars_measured
    assert max(result.bars_overfull, result.bars_short) <= result.bars_defective
    assert any("hold more than their time signature" in w for w in result.warnings)
    assert any("hold less than their time signature" in w for w in result.warnings)
    assert not result.confidence["rhythm"].startswith("high")

    bars = emitted_bars(result.musicxml)
    assert sum(q for q, _n in bars[0][0]) == 5.0, "the overfull bar is emitted as engraved"
    assert sum(q for q, _n in bars[1][0]) == 3.0, "and the short one is not padded out"


def test_a_short_voice_beside_an_overfull_one_is_reported_short(engraved):
    """Five quarters over three in one bar: the short voice's padding is marked, so
    the bar is wrong in both directions."""
    result = tabextract.extract(engraved("defective_bars"))

    # Read back with its `<forward>`, the short voice spans the full meter.
    both = emitted_bars(result.musicxml)[2]
    assert len(both) == 2, both
    lengths = sorted(sum(q for q, _n in voice) for voice in both)
    assert lengths == [4.0, 5.0], both

    # The padding is a <forward>, not a rest, so in the MusicXML the short voice
    # sums to three quarters and fails Rule 8 for any consumer.
    root = ET.fromstring(result.musicxml)
    measure = root.findall("./part/measure")[2]
    sums = {}
    for note in measure.findall("note"):
        if note.find("chord") is not None:
            continue
        voice = note.findtext("voice")
        sums[voice] = sums.get(voice, 0) + int(note.findtext("duration"))
    assert sorted(sums.values()) == [3 * musicxml.DIVISIONS, 5 * musicxml.DIVISIONS], sums
    forwards = measure.findall("forward")
    assert len(forwards) == 1, ET.tostring(measure, encoding="unicode")
    assert int(forwards[0].findtext("duration")) == musicxml.DIVISIONS
    assert "deduced from the time signature" in forwards[0].findtext("footnote")
    # ...and it says which voice it belongs to, or it could not be attributed
    assert forwards[0].findtext("voice") == min(sums, key=lambda v: sums[v])

    # wrong in both directions at once, counted once as defective
    assert 3 in result.padded_bars, result.padded_bars
    assert result.bars_overfull >= 1 and result.bars_short >= 1
    assert result.bars_defective <= result.bars_overfull + result.bars_short
    assert any("deduced from the time signature" in w for w in result.warnings)
    assert any("concurrent voices" in w for w in result.warnings)
    # the warning names the bars, not just the total
    padded_warning = next(w for w in result.warnings
                          if "deduced from the time signature" in w)
    named = padded_warning.split("The bars are: ")[1].split(".")[0]
    assert 3 in [int(n) for n in named.split(", ")], padded_warning


# What extraction must refuse


def test_notation_without_tablature_is_refused_with_its_reason(engraved):
    """Fingering numbers on a notation staff aren't fret numbers."""
    pdf = engraved("notation_only")
    info = tabextract.analyze(pdf)
    assert info["extractable"] is False
    assert info["vector"] is True
    assert info["tab_staff_count"] == 0
    assert info["standard_staff_count"] > 0

    result = tabextract.extract(pdf)
    assert result.extractable is False
    assert result.musicxml is None
    assert "standard-notation only" in result.reason


def test_a_rasterised_score_is_refused_as_a_scan(engraved):
    """The same engraving flattened to an image."""
    pdf = engraved("raster_scan")
    info = tabextract.analyze(pdf)
    assert info["extractable"] is False
    assert info["vector"] is False
    assert "raster" in info["reason"]

    result = tabextract.extract(pdf)
    assert result.extractable is False
    assert "raster" in result.reason
    assert result.musicxml is None


# Reading the printed meter, and barring each bar in its own


def test_a_meter_behind_a_key_signature_is_still_read(engraved):
    """Clef, four sharps and the meter put the digits ~10.5 staff spaces in. In
    3/4, so a missed meter misplaces every barline."""
    result = tabextract.extract(engraved("four_sharps_in_three_four"))
    assert result.time_signature == (3, 4)
    assert result.time_signature_source == "glyph-decoded"
    assert result.confidence["time_signature"].startswith("high")
    # the key is read from the same glyph run; the meter bounds it on the right
    assert result.key_fifths == 4
    assert result.key_signature_source == "glyph-decoded"
    # and the score is barred in it
    assert emitted_meters(result.musicxml) == source_meters("four_sharps_in_three_four")
    assert (result.bars, result.bars_defective, result.bars_unread) == (8, 0, 0)
    for bar in emitted_bars(result.musicxml):
        for voice in bar:
            assert sum(q for q, _n in voice) == 3.0, bar


def test_a_supplied_meter_is_only_a_fallback_for_one_that_cannot_be_read(engraved):
    """A supplied time signature is used only where the page's own can't be read."""
    read = tabextract.extract(engraved("four_sharps_in_three_four"))
    supplied = tabextract.extract(engraved("four_sharps_in_three_four"), time_signature=(4, 4))
    assert supplied.time_signature == read.time_signature == (3, 4)
    assert supplied.time_signature_source == "glyph-decoded"
    assert (supplied.bars, supplied.bars_defective) == (read.bars, read.bars_defective) == (8, 0)
    assert supplied.musicxml.split("<encoding-date>")[1] == read.musicxml.split(
        "<encoding-date>")[1]
    assert any("supplied time signature 4/4 was not used" in w for w in supplied.warnings)
    assert not any("supplied time signature" in w for w in read.warnings)

    # where nothing is printed, the supplied meter is used and no 4/4 is assumed
    meterless = tabextract.extract(engraved("tab_only"), time_signature=(3, 4))
    assert meterless.time_signature == (3, 4)
    assert meterless.time_signature_source == "manual override"
    assert emitted_meters(meterless.musicxml)[0] == (3, 4)
    assert not any("time signature not detected" in w for w in meterless.warnings)


def test_a_two_digit_numerator_assembles_correctly(engraved):
    """12/8 through the full PDF pipeline: a lost '1' would leave a plausible wrong '2'."""
    result = tabextract.extract(engraved("multidigit_meter"))
    assert result.time_signature == (12, 8)
    assert result.time_signature_source == "glyph-decoded"
    assert result.confidence["time_signature"].startswith("high")
    assert emitted_meters(result.musicxml) == source_meters("multidigit_meter")
    assert (result.bars, result.bars_defective, result.bars_unread) == (8, 0, 0)
    for bar in emitted_bars(result.musicxml):
        for voice in bar:
            assert sum(q for q, _n in voice) == 6.0, bar


def test_a_meter_with_an_uncalibrated_digit_glyph_is_refused_not_assembled(engraved):
    """The '2' is remapped to an uncategorised codepoint: the meter is refused, not
    assembled as 1/8 from the digits left, and every surface says so."""
    result = tabextract.extract(engraved("unmapped_meter_digit"))

    assert result.time_signature != (1, 8), (
        "a meter assembled from only the digits that WERE recognised - the "
        "confident wrong answer issue #129 is about")
    assert result.time_signature_source == "not detected (assumed 4/4)"
    assert not result.confidence["time_signature"].startswith("high")
    assert result.meter_digits_unreadable == 1
    reason = next(w for w in result.warnings
                  if "unrecognised glyph sits among the time-signature digits" in w)
    assert "U+E09E" in reason, reason
    assert "Leland" in reason, reason

    # the refusal fires on the unreadable glyph, not on multi-digit meters
    clean = tabextract.extract(engraved("multidigit_meter"))
    assert clean.time_signature == (12, 8)
    assert clean.meter_digits_unreadable == 0


def test_a_meter_read_later_is_not_backdated_over_an_unread_opening(engraved):
    """The opening meter is invisible and a 3/4 is printed later: the 3/4 isn't
    backdated to the opening."""
    result = tabextract.extract(engraved("hidden_opening_meter"))
    # the 3/4 does not become the score's opening meter...
    assert result.time_signature == (4, 4)
    assert result.time_signature_source == "not detected (assumed 4/4)"
    # ...and an assumed meter is not reported as a read one
    assert result.confidence["time_signature"].startswith("low")
    # bars before it in the assumed 4/4, after it in the read 3/4, as the source asks
    assert emitted_meters(result.musicxml) == source_meters("hidden_opening_meter")
    assert emitted_meters(result.musicxml) == [(4, 4)] * 4 + [(3, 4)] * 4
    assert (result.bars, result.bars_defective) == (8, 0)
    # the reader is told both that the opening wasn't read and that the meter changes
    assert any("the meter printed at the start of this score was not read" in w
               for w in result.warnings), result.warnings
    assert any("changes time signature part-way through" in w
               for w in result.warnings), result.warnings


def test_the_unread_opening_warning_is_quiet_when_the_default_agrees(engraved):
    """When the only meter read is 4/4, the assumed 4/4 agrees and there is no
    discrepancy to warn about."""
    result = tabextract.extract(engraved("hidden_opening_meter_matches_the_default"))
    assert result.time_signature == (4, 4)
    assert set(emitted_meters(result.musicxml)) == {(4, 4)}
    assert not any("the meter printed at the start of this score was not read" in w
                   for w in result.warnings), result.warnings
    assert not any("changes time signature" in w for w in result.warnings), result.warnings
    # and no warning quotes time_signature_source's parenthetical into a sentence
    assert not any("(not detected (assumed" in w for w in result.warnings), result.warnings


def test_a_meter_printed_part_way_along_a_system_starts_where_it_is_printed(engraved):
    """The meter is resolved per bar, not per system: the 2/4 bars hold half
    what the 4/4 ones do, so a system-wide budget can't come out conformant."""
    result = tabextract.extract(engraved("mid_system_meter_change"))
    assert result.time_signature == (4, 4)
    assert emitted_meters(result.musicxml) == source_meters("mid_system_meter_change")
    assert emitted_meters(result.musicxml) == [(4, 4)] * 2 + [(2, 4)] * 2 + [(4, 4)] * 4
    # The change must be inside the first system; a re-engraving that moved the
    # break would silently void the fixture.
    page = fitz.open(engraved("mid_system_meter_change"))[0]
    staves, _ = tabextract.staves._detect_staves(page)
    tops = sorted(s.top for s in staves if s.kind == "standard")
    changes = [entry for entry in tabextract.meter._build_time_signature_timeline(
        [(0, page, [s for s in staves if s.kind == "tab"],
          [s for s in staves if s.kind == "standard"])])[0]
        if entry[2] != tabextract.meter._SYSTEM_START_X]
    assert [entry[3] for entry in changes[:1]] == [(2, 4)]
    assert changes[0][1] == tops[0], "read from the first system, not the second"
    # nothing measured against the wrong budget, so nothing defective or padded
    assert (result.bars, result.bars_defective, result.bars_padded) == (8, 0, 0)
    assert result.inferred_rest_quarters == 0
    for bar, (num, den) in zip(emitted_bars(result.musicxml),
                               emitted_meters(result.musicxml)):
        for voice in bar:
            assert sum(q for q, _n in voice) == num * 4.0 / den, bar


def test_a_key_change_at_the_same_mid_system_barline_does_not_hide_the_meter(engraved):
    """Four sharps after a mid-system barline put the numerator 5.77 staff spaces
    past it, beyond a flat 5.0-space reach."""
    result = tabextract.extract(engraved("mid_system_key_and_meter_change"))
    assert emitted_meters(result.musicxml) == source_meters("mid_system_key_and_meter_change")
    assert emitted_meters(result.musicxml) == [(4, 4)] * 2 + [(3, 4)] * 6
    assert (result.bars, result.bars_defective) == (8, 0)
    for bar, (num, den) in zip(emitted_bars(result.musicxml),
                               emitted_meters(result.musicxml)):
        for voice in bar:
            assert sum(q for q, _n in voice) == num * 4.0 / den, bar


@pytest.mark.parametrize("name", ("notation_and_tab", "rests_and_flags", "two_voices",
                                  "tuplet_and_tie", "volta", "defective_bars",
                                  "thirty_second_beams"))
def test_no_meter_change_is_invented_where_none_is_printed(name, engraved):
    """Digit glyphs also spell tuplet and ending numbers (`tuplet_and_tie`,
    `volta`), so the mid-system reader looks only just past a barline."""
    result = tabextract.extract(engraved(name))
    assert set(emitted_meters(result.musicxml)) == {(4, 4)}, name
    assert not any("changes time signature" in w for w in result.warnings), result.warnings


# The fixtures themselves


ENGRAVED_NAMES = (
    "notation_and_tab", "rests_and_flags", "tab_only", "tab_only_short_last_system",
    "two_voices", "unison_voices", "unison_in_chord", "three_voices", "tuplet_and_tie",
    "drop_d", "dadgad", "defective_bars", "volta",
    "harmonics_dense", "notation_only", "four_sharps_in_three_four",
    "hidden_opening_meter", "hidden_opening_meter_matches_the_default",
    "mid_system_meter_change", "mid_system_key_and_meter_change",
    "multidigit_meter",
    "repeat_structure", "adjacent_endings", "navigation",
    "stacked_dotted_chord", "double_dotted_note", "seconds_interval_dots",
    "double_dotted_in_chord",
    # the first three-stroke beam (#113)
    "thirty_second_beams",
    # one score at four staff sizes (#86)
    "staff_size_7_0mm", "staff_size_4_0mm", "staff_size_2_5mm", "staff_size_1_8mm",
)
SYNTHESISED_NAMES = (
    "raster_scan", "fake_music_font",
    # multidigit_meter with one meter digit unmapped: no engraver or library
    # score produces it (engrave_fixtures.unmap_a_meter_digit)
    "unmapped_meter_digit",
    # notation_and_tab with four fret numbers bracketed as harmonics, which
    # MuseScore can't engrave (engrave_fixtures.bracket_some_fret_numbers)
    "harmonic_brackets",
    # the same page with harmonic touch frets bracketed
    # (engrave_fixtures.rewrite_and_bracket_fret_numbers)
    "harmonic_kinds",
)


@pytest.mark.parametrize("name", ENGRAVED_NAMES + SYNTHESISED_NAMES)
def test_every_engraved_fixture_is_committed(name, engraved):
    """A missing fixture fails here instead of turning other tests into skips."""
    assert engraved(name).stat().st_size > 0


@pytest.mark.parametrize("name", ENGRAVED_NAMES + SYNTHESISED_NAMES)
def test_every_fixture_says_which_tool_made_it(name, engraved):
    """Assertions measure coordinates, which depend on the engraver's version."""
    import importlib.util
    from pathlib import Path

    script = Path(__file__).resolve().parents[1] / "tools" / "tab_extract" / "engrave_fixtures.py"
    spec = importlib.util.spec_from_file_location("engrave_fixtures", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    creator = fitz.open(engraved(name)).metadata["creator"]
    expected = (module.SYNTHESISED_CREATOR if name in SYNTHESISED_NAMES
                else module.ENGRAVER_CREATOR)
    assert creator == expected, f"{name}.pdf was made by {creator!r}"


@pytest.mark.parametrize("name", ENGRAVED_NAMES)
def test_every_engraved_fixture_keeps_the_musicxml_it_came_from(name):
    source = ENGRAVED_DIR / f"{name}.musicxml"
    assert source.is_file(), source
    root = ET.parse(source).getroot()
    assert root.tag == "score-partwise"
    assert root.findall("./part/measure")


def test_a_missing_engraved_fixture_fails_rather_than_skipping():
    """An explicit except, not pytest.raises: pytest.raises would let a
    pytest.skip through, and this test would skip instead of failing."""
    from conftest import engraved_pdf

    try:
        engraved_pdf("no_such_fixture")
    except AssertionError as exc:
        assert "engrave_fixtures.py" in str(exc), "and says how to get it back"
    except BaseException as exc:  # noqa: BLE001 - pytest.skip lands here too
        raise AssertionError(
            f"a missing fixture must fail the suite, not raise {type(exc).__name__}"
        ) from None
    else:
        raise AssertionError("a missing fixture was reported as present")


class _FakeReporter:
    """Enough of pytest's terminal reporter to see what the summary wrote."""

    def __init__(self):
        self.stats = {}
        self.lines = []

    def write_sep(self, _char, text, **_kw):
        self.lines.append(text)


@pytest.fixture
def _reset_skip_counters(monkeypatch):
    """Clear every `*_skips` list on conftest (module state shared across the
    run), and assert the two the summary reads today were found by that convention."""
    import conftest

    found = set()
    for name in dir(conftest):
        if name.endswith("_skips") and isinstance(getattr(conftest, name), list):
            monkeypatch.setattr(conftest, name, [])
            found.add(name)

    known = {"_library_skips", "_node_modules_skips"}
    assert known <= found, (
        f"expected skip counters {sorted(known - found)} were not discovered by the "
        "'*_skips list' convention this fixture relies on - renamed, retyped (e.g. a "
        "set instead of a list), or removed from conftest without updating this "
        "fixture's assumption"
    )


def test_the_summary_says_how_many_tests_skipped_for_want_of_a_library(
        monkeypatch, tmp_path, _reset_skip_counters):
    """The count comes from a counter the library fixtures bump as they skip, not
    from skip-reason text."""
    import conftest

    monkeypatch.delenv("FERMATA_TEST_LIBRARY", raising=False)

    # nothing skipped and no library configured: no claim either way
    reporter = _FakeReporter()
    conftest.pytest_terminal_summary(reporter, 0, None)
    assert reporter.lines == []

    # a library fixture skipping feeds the count, whatever its wording
    for reason in ("no library here", "a differently worded reason"):
        with pytest.raises(BaseException):
            conftest.skip_without_library(reason)
    assert len(conftest._library_skips) == 2

    reporter = _FakeReporter()
    conftest.pytest_terminal_summary(reporter, 0, None)
    assert len(reporter.lines) == 1
    assert "2 test(s) skipped for want of a sheet music library" in reporter.lines[0]

    # a real library present and nothing skipped for want of one: say so
    monkeypatch.setattr(conftest, "_library_skips", [])
    monkeypatch.setattr(conftest, "_census_skips", [])
    monkeypatch.setenv("FERMATA_TEST_LIBRARY", str(tmp_path))
    reporter = _FakeReporter()
    conftest.pytest_terminal_summary(reporter, 0, None)
    assert reporter.lines == ["real-library tests all ran (FERMATA_TEST_LIBRARY is set)"]

    # ...but not when the census-only checks were left out
    monkeypatch.setattr(conftest, "_census_skips", [1])
    reporter = _FakeReporter()
    conftest.pytest_terminal_summary(reporter, 0, None)
    assert "except 1 census-only check" in reporter.lines[0]
    monkeypatch.setattr(conftest, "_census_skips", [])

    # ...and a path that isn't a library doesn't earn the reassuring line
    monkeypatch.setenv("FERMATA_TEST_LIBRARY", str(tmp_path / "nope"))
    reporter = _FakeReporter()
    conftest.pytest_terminal_summary(reporter, 0, None)
    assert reporter.lines == []


def test_the_summary_says_how_many_tests_skipped_for_want_of_node_modules(
        monkeypatch, _reset_skip_counters):
    """The same count for `web/node_modules`, which skips when `npm ci` hasn't run in web/."""
    import conftest

    monkeypatch.delenv("FERMATA_TEST_LIBRARY", raising=False)

    # nothing skipped: no claim either way
    reporter = _FakeReporter()
    conftest.pytest_terminal_summary(reporter, 0, None)
    assert reporter.lines == []

    # counted by calling the helper, whatever its wording
    for reason in ("node not available", "alphaTab.mjs not found"):
        with pytest.raises(BaseException):
            conftest.skip_without_node_modules(reason)
    assert len(conftest._node_modules_skips) == 2

    reporter = _FakeReporter()
    conftest.pytest_terminal_summary(reporter, 0, None)
    assert len(reporter.lines) == 1
    assert "2 test(s) skipped for want of web/node_modules" in reporter.lines[0]


def test_the_summary_says_one_test_skipped_for_want_of_node_modules(
        monkeypatch, _reset_skip_counters):
    """The count of one, so a hook mishandling a single skip can't pass."""
    import conftest

    monkeypatch.delenv("FERMATA_TEST_LIBRARY", raising=False)

    with pytest.raises(BaseException):
        conftest.skip_without_node_modules("alphaTab.mjs not found")
    assert conftest._library_skips == []
    assert len(conftest._node_modules_skips) == 1

    reporter = _FakeReporter()
    conftest.pytest_terminal_summary(reporter, 0, None)
    assert len(reporter.lines) == 1
    assert "1 test(s) skipped for want of web/node_modules" in reporter.lines[0]


def test_the_committed_musicxml_still_matches_its_generator():
    import importlib.util
    from pathlib import Path

    script = Path(__file__).resolve().parents[1] / "tools" / "tab_extract" / "engrave_fixtures.py"
    spec = importlib.util.spec_from_file_location("engrave_fixtures", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    drifted = module.write_musicxml(check_only=True)
    assert drifted == [], drifted


def test_the_committed_transcription_still_matches_what_the_extractor_reads(engraved):
    """The committed transcription is what the browser suite reads as the extractor's
    output; the engraving source doesn't conform to Rule 9, so it can't stand in."""
    import importlib.util
    from pathlib import Path

    script = Path(__file__).resolve().parents[1] / "tools" / "tab_extract" / "engrave_fixtures.py"
    spec = importlib.util.spec_from_file_location("engrave_fixtures", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for name in module.TRANSCRIPTION_FIXTURES:
        engraved(name)  # fails loudly (not a skip) if the PDF is missing
    drifted = module.write_transcriptions(check_only=True)
    assert drifted == [], drifted


def test_the_committed_transcriptions_validate_against_xsd():
    """Skipped without a local FERMATA_MUSICXML_XSD: the schema's imports name remote
    URLs."""
    import importlib.util
    from pathlib import Path

    path = os.environ.get("FERMATA_MUSICXML_XSD")
    if not path or not os.path.isfile(path):
        pytest.skip("FERMATA_MUSICXML_XSD not set to a musicxml.xsd")
    lxml_etree = pytest.importorskip("lxml.etree")

    script = Path(__file__).resolve().parents[1] / "tools" / "tab_extract" / "engrave_fixtures.py"
    spec = importlib.util.spec_from_file_location("engrave_fixtures", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    schema = lxml_etree.XMLSchema(lxml_etree.parse(path))
    checked = 0
    for name in module.TRANSCRIPTION_FIXTURES:
        transcription = ENGRAVED_DIR / f"{name}.transcription.musicxml"
        assert transcription.is_file(), transcription
        doc = lxml_etree.parse(str(transcription))
        if not schema.validate(doc):
            errors = "; ".join(f"line {e.line}: {e.message}" for e in schema.error_log)
            pytest.fail(f"{transcription.name} failed MusicXML 4.0 validation: {errors}")
        checked += 1
    assert checked > 0


# Rule 17: note identifiers, pinned across every committed engraved fixture

_NCNAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]*$")


def test_every_engraved_fixtures_note_id_is_unique_and_a_valid_ncname():
    """Rule 17 through the full pipeline, on every committed fixture PDF, so a
    new fixture is covered without being listed."""
    checked = 0
    total_notes = 0
    for pdf in sorted(ENGRAVED_DIR.glob("*.pdf")):
        result = tabextract.extract(pdf)
        if not result.extractable or not result.musicxml:
            continue
        root = ET.fromstring(result.musicxml)
        ids = [n.get("id") for n in root.findall("./part/measure/note")]
        assert ids, f"{pdf.name}: extractable but wrote no <note> ids"
        assert all(ids), f"{pdf.name}: a <note> is missing its id"
        for note_id in ids:
            assert _NCNAME_RE.match(note_id), f"{pdf.name}: {note_id!r} is not a valid NCName"
        duplicates = [i for i in set(ids) if ids.count(i) > 1]
        assert not duplicates, f"{pdf.name}: duplicate note id(s) {duplicates}"
        checked += 1
        total_notes += len(ids)
    # a floor, not a pin: which fixtures extract cleanly can change
    assert checked >= 20, "fewer engraved fixtures were checked than expected"
    assert total_notes > 0


# Rule 9: every sounding note carries <string> and <fret>


def test_every_engraved_fixtures_sounding_note_carries_string_and_fret():
    """Rule 9 through the full pipeline on every committed fixture PDF."""
    checked = 0
    total_sounding = 0
    stringless = []
    for pdf in sorted(ENGRAVED_DIR.glob("*.pdf")):
        result = tabextract.extract(pdf)
        if not result.extractable or not result.musicxml:
            continue
        root = ET.fromstring(result.musicxml)
        for note in root.findall("./part/measure/note"):
            if note.find("rest") is not None:
                continue
            total_sounding += 1
            technical = note.find("notations/technical")
            string_el = technical.find("string") if technical is not None else None
            fret_el = technical.find("fret") if technical is not None else None
            if string_el is None or fret_el is None:
                stringless.append((pdf.name, note.get("id")))
        checked += 1
    assert stringless == [], f"TAB-staff note(s) with no <string>/<fret>: {stringless[:10]}"
    assert checked >= 20, "fewer engraved fixtures were checked than expected"
    assert total_sounding > 0


# Which bars are wrong, and what was left out, as data


def _bars_failing_rule_8(musicxml_text):
    """Measure numbers whose voices don't sum to the meter, from the emitted file alone."""
    root = ET.fromstring(musicxml_text)
    divisions = None
    meter = None
    failing = []
    for measure in root.findall("./part/measure"):
        attributes = measure.find("attributes")
        if attributes is not None:
            divisions = int(attributes.findtext("divisions") or divisions)
            time = attributes.find("time")
            if time is not None:
                meter = (int(time.findtext("beats")), int(time.findtext("beat-type")))
        budget = divisions * 4 * meter[0] // meter[1]
        sums = collections.Counter()
        for note in measure.findall("note"):
            if note.find("chord") is None:
                sums[note.findtext("voice")] += int(note.findtext("duration"))
        if any(total != budget for total in sums.values()):
            failing.append(int(measure.get("number")))
    return failing


@pytest.mark.parametrize("name", ("defective_bars", "tuplet_and_tie", "double_dotted_in_chord",
                                  "notation_and_tab"))
def test_the_defective_bars_are_named_and_match_the_file(name, engraved):
    """`defective_bars` lists the bars a MusicXML tool finds wrong in the emitted file."""
    result = tabextract.extract(engraved(name))
    assert len(result.defective_bars) == result.bars_defective
    assert result.defective_bars == _bars_failing_rule_8(result.musicxml)


def test_noteheads_and_digits_left_out_are_counted_as_data(engraved):
    """The count fields agree with the warning prose."""
    result = tabextract.extract(engraved("stacked_dotted_chord"))
    assert result.noteheads_unmatched == 16
    assert any(w.startswith("16 notehead(s) read from the engraved notation matched no fret")
               for w in result.warnings)
    assert result.digits_unassigned == 1
    assert any(w.startswith("1 digit token(s) near a tab staff") for w in result.warnings)
    # each is a chord member whose digit went to a neighbour and no note is
    # missing, so fret confidence stays high
    assert result.notes == 32
    assert result.confidence["frets"].startswith("high")
