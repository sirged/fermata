import collections
import json
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

import pymupdf as fitz
import pytest

from fermata import glyph_rhythm
from fermata import musicxml
from fermata import tabextract

from conftest import clear_glyph_caches, skip_without_node_modules


def _bar_quarters(beats) -> float:
    """The longest voice in a bar, in quarter notes (voices sound together, so not
    their sum); inferred silence counts."""
    return max(tabextract.conformance._voice_quarters(beats), default=0.0)


def _overfull_bars(measures) -> tuple[int, int]:
    """(overfull, counted) from _bar_conformance."""
    bars = tabextract.conformance._bar_conformance(measures)
    return bars.overfull, bars.counted


def emitted_meters(musicxml_text):
    """The meter in force in each measure, read from the emitted MusicXML, which is
    what a consumer reads."""
    import xml.etree.ElementTree as ET
    meters = []
    current = None
    for measure in ET.fromstring(musicxml_text).findall("./part/measure"):
        time = measure.find("./attributes/time")
        if time is not None:
            current = (int(time.findtext("beats")), int(time.findtext("beat-type")))
        meters.append(current)
    return meters


def emitted_bars(musicxml_text):
    """[[(quarters, [(fret, string)]) per beat] per voice per bar] from the MusicXML;
    a `<forward>` reads as a beat with no notes."""
    bars = []
    divisions = None
    for measure in ET.fromstring(musicxml_text).findall("./part/measure"):
        found = measure.findtext("./attributes/divisions")
        if found:
            divisions = int(found)
        voices = {}
        for el in measure:
            if el.tag not in ("note", "forward"):
                continue
            beats = voices.setdefault(el.findtext("voice"), [])
            if el.tag == "note" and el.find("chord") is not None:
                beats[-1][1].append(_fret_string(el))
                continue
            quarters = int(el.findtext("duration")) / divisions
            notes = [] if el.tag == "forward" or el.find("rest") is not None else [
                _fret_string(el)]
            beats.append((quarters, notes))
        bars.append(list(voices.values()))
    return bars


def _fret_string(note):
    technical = note.find("./notations/technical")
    return int(technical.findtext("fret")), int(technical.findtext("string"))


def emitted_tuning(musicxml_text):
    """The tuning the emitted MusicXML declares, lowest string first."""
    details = ET.fromstring(musicxml_text).find("./part/measure/attributes/staff-details")
    tunings = sorted(details.findall("staff-tuning"), key=lambda t: int(t.get("line")))
    out = []
    for t in tunings:
        alter = {"1": "#", "-1": "b"}.get(t.findtext("tuning-alter") or "", "")
        out.append(f"{t.findtext('tuning-step')}{alter}{t.findtext('tuning-octave')}")
    return out


def _load_musicxml_with_alphatab(xml: str, onsets: bool = False,
                                 repeats: bool = False, ties: bool = False) -> dict:
    """Load `xml` with the web player's alphaTab importer; skips without node or alphaTab.
    `ties=True` adds `noteOns`, the only proof a tie's second note isn't struck."""
    if shutil.which("node") is None:
        skip_without_node_modules("node not available")
    repo_root = Path(__file__).resolve().parents[2]
    alphatab = repo_root / "web" / "node_modules" / "@coderline" / "alphatab" / "dist" / "alphaTab.mjs"
    if not alphatab.is_file():
        skip_without_node_modules("alphaTab.mjs not found - run `npm ci` in web/ first")
    script = Path(__file__).resolve().parents[1] / "tools" / "tab_extract" / "verify_musicxml.mjs"

    with tempfile.NamedTemporaryFile("w", suffix=".musicxml", delete=False,
                                     encoding="utf-8") as f:
        f.write(xml)
        xml_path = f.name
    try:
        args = ["node", str(script), str(alphatab)]
        if onsets:
            args.append("--onsets")
        if repeats:
            args.append("--repeats")
        if ties:
            args.append("--ties")
        proc = subprocess.run(args + [xml_path], capture_output=True, text=True, timeout=60)
    finally:
        Path(xml_path).unlink(missing_ok=True)

    parsed = json.loads(proc.stdout.strip().splitlines()[-1])
    assert parsed.get("ok"), f"MusicXML failed to load: {parsed.get('error')}"
    return parsed


def _make_tab_pdf(path, pages):
    """Build a minimal PDF with one 6-line tab staff per page. Each page dict has
    `notes` [(x, string, fret_text)], `barline_xs`, and optional staff geometry."""
    doc = fitz.open()
    for spec in pages:
        staff_x0 = spec.get("staff_x0", 50)
        staff_x1 = spec.get("staff_x1", 350)
        staff_top = spec.get("staff_top", 50)
        spacing = spec.get("spacing", 10)
        page = doc.new_page(width=600, height=200)
        ys = [staff_top + i * spacing for i in range(6)]
        for y in ys:
            page.draw_line((staff_x0, y), (staff_x1, y))
        for x in spec.get("barline_xs", [staff_x0, staff_x1]):
            page.draw_line((x, staff_top - 10), (x, ys[-1] + 10))
        for x, string, fret in spec.get("notes", []):
            page.insert_text((x, ys[string - 1] + 3), fret, fontsize=7)
    doc.save(path)
    doc.close()
    return path


def test_finale_tab_pdf_extracts_notes_and_bars(score_a_pdf):
    result = tabextract.extract(score_a_pdf, time_signature=(3, 4))
    assert result.extractable
    assert result.reason is None
    # Staff counts are summed across the 2 pages, so floors.
    assert result.tab_staff_count >= 5
    assert result.standard_staff_count >= 5
    # Page 1 alone gives 185 notes in 24 bars; floors for the 2-page total.
    assert result.bars >= 24
    assert result.notes >= 185
    assert result.pages_processed == 2
    assert result.tuning_label == "Drop D"
    assert result.tuning == ["D2", "A2", "D3", "G3", "B3", "E4"]
    assert result.time_signature == (3, 4)
    # The printed meter is read and wins; an override is only a fallback.
    assert result.time_signature_source == "glyph-decoded"
    assert result.tempo == 88
    assert emitted_tuning(result.musicxml) == result.tuning
    assert emitted_meters(result.musicxml)[0] == (3, 4)
    # Rhythm is glyph-decoded here, so the spacing-inference warning must be absent.
    assert not any("inferred from horizontal spacing" in w for w in result.warnings)
    # Pin the duration source, not the adjective: merged voices cap this file's claim.
    assert result.rhythm_provenance == {tabextract.PROV_GLYPHS: 10}
    assert "own engraving" in result.confidence["rhythm"]


def test_finale_tab_pdf_analyze(score_a_pdf):
    info = tabextract.analyze(score_a_pdf)
    assert info["extractable"] is True
    assert info["vector"] is True
    assert info["tab_staff_count"] >= 5
    assert info["standard_staff_count"] >= 5
    assert info["page_count"] == 2


def test_glyph_decoded_time_signature_and_dots_without_override(score_a_pdf):
    """The engraved 3/4 and dotted durations are read from the glyphs, with no override."""
    result = tabextract.extract(score_a_pdf)
    assert result.extractable
    assert result.time_signature == (3, 4)
    assert result.time_signature_source == "glyph-decoded"
    assert not any("time signature not detected" in w for w in result.warnings)
    assert "<dot />" in result.musicxml


def test_glyph_decoded_musicxml_loads_with_dotted_beats(score_a_pdf):
    """The output loads in alphaTab with dotted beats, the first note on the Drop D
    high E (MIDI 64, not the mirrored low string) and two voices."""
    result = tabextract.extract(score_a_pdf)
    assert result.extractable
    parsed = _load_musicxml_with_alphatab(result.musicxml)
    assert parsed["bars"] == result.bars
    assert parsed["notes"] == result.notes
    assert parsed["dottedBeats"] > 0
    assert parsed["firstNoteMidi"] == 64
    assert parsed["voices"] > parsed["bars"], parsed


def _measure_voice_quarters(xml: str, number: int) -> dict:
    """{voice: quarter notes} for one emitted measure, chord members counted
    once because they sound with the note they hang off."""
    import xml.etree.ElementTree as ET

    root = ET.fromstring(xml)
    for part in root.findall("part"):
        for m in part.findall("measure"):
            if int(m.get("number")) != number:
                continue
            divisions = None
            for attrs in part.iter("attributes"):
                d = attrs.findtext("divisions")
                if d:
                    divisions = int(d)
                    break
            out = collections.defaultdict(float)
            for note in m.findall("note"):
                if note.find("chord") is not None:
                    continue
                out[(note.findtext("voice") or "1").strip()] += (
                    int(note.findtext("duration") or 0) / divisions)
            return dict(out)
    raise AssertionError(f"measure {number} is not in the emitted score")


def test_a_melody_over_a_chord_stays_a_separate_voice(score_d_pdf):
    """A melody note beside a chord's stem stays its own voice rather than folding
    into the chord."""
    result = tabextract.extract(score_d_pdf)
    assert result.extractable
    assert result.time_signature == (2, 2)
    for bar in (7, 11, 12, 13, 14):
        voices = _measure_voice_quarters(result.musicxml, bar)
        assert len(voices) == 2, f"bar {bar} lost a voice: {voices}"
        assert voices["1"] == 4.0, f"bar {bar} voice 1: {voices}"


def test_a_genuine_unison_survives_as_two_notes_in_two_voices(score_m_pdf):
    """A unison shared by two voices (adjacent noteheads, opposed stems) keeps both notes."""
    result = tabextract.extract(score_m_pdf)
    assert result.extractable
    assert result.bars == 39
    assert result.bars_defective == 38
    assert result.notes == 403


def test_two_voice_unison_emits_one_note_per_voice_not_two_in_one(score_n_pdf):
    """A false unison signature gives each stem its own note, never a doubled chord."""
    result = tabextract.extract(score_n_pdf)
    assert result.extractable
    assert result.bars == 42
    assert result.bars_defective == 0
    assert result.notes == 308
    for bar in emitted_bars(result.musicxml):
        for voice in bar:
            for _q, notes in voice:
                assert len(notes) == len(set(notes)), (
                    f"a chord doubled the same note instead of splitting across voices: "
                    f"{notes}")


def test_a_coincident_pair_with_no_second_stem_is_disclosed_not_silently_doubled(score_o_pdf):
    """A coincident pair that can't be split across stems is counted, not hidden; 10
    of the 15 are onset-guard rejections."""
    result = tabextract.extract(score_o_pdf)
    assert result.extractable
    assert result.coincident_unsplit_pairs == 15
    assert result.staves_coincident_unsplit == 4
    assert any("coincident duplicate notehead pair" in w for w in result.warnings)


def _onset_columns(heads_by_group, digits):
    """Run one onset through _match_onset_columns: (x, y) heads per stem group and
    (string, fret) digits in; ({group index: digits}, missing, shared) out."""
    groups = []
    for positions in heads_by_group:
        members = [glyph_rhythm.NoteEvent(x, y, 1.0, 0, 0, False, "notehead_filled",
                                          notehead_kind="notehead_filled")
                   for x, y in positions]
        groups.append(tabextract.voices._StemGroup(members))
    col = {"x": groups[0].x, "xc": groups[0].x, "notes": list(digits)}
    per_group, missing, shared, _spare = tabextract.beats._match_onset_columns(
        groups, [col], [col["xc"]], [False], 6.0, 3.0)
    return {i: per_group[id(g)] for i, g in enumerate(groups)}, missing, shared


def test_a_unison_inside_a_chord_is_given_the_digit_its_twin_got():
    """A coincident copy of a chord member is given the chord's digit for that position."""
    per_group, missing, shared = _onset_columns(
        [[(100.0, 90.0), (100.0, 100.0)], [(100.0, 100.0)]],
        [(2, "1"), (3, "00")])
    assert per_group[0] == [(2, "1"), (3, "00")], "the chord keeps both its own"
    assert per_group[1] == [(3, "00")], "and the lower voice sounds the shared string"
    assert missing == 0
    assert shared == 1, "and the inference is counted, not silent"


def test_a_coincident_pair_alone_at_an_onset_is_not_given_a_second_note():
    """A pair alone at an onset (one notehead, one digit) stays one note: the
    opposed-stem signature alone is unreliable."""
    per_group, missing, shared = _onset_columns(
        [[(100.0, 100.0)], [(100.0, 100.0)]], [(3, "00")])
    assert per_group[0] == [(3, "00")]
    assert per_group[1] == [], "no evidence of a second sounding note"
    assert missing == 1, "and the notehead with no fret number is still counted"
    assert shared == 0


def test_a_coincident_pair_that_stayed_in_one_voice_is_not_doubled_into_it():
    """A coincident pair left in one stem group isn't given the same digit twice."""
    per_group, missing, shared = _onset_columns(
        [[(100.0, 90.0), (100.0, 100.0), (100.0, 100.0)]],
        [(2, "1"), (3, "00")])
    assert per_group[0] == [(2, "1"), (3, "00")], "one note per sounding string"
    assert missing == 1
    assert shared == 0


def test_a_chord_the_tab_never_fully_named_is_not_patched_from_a_twin():
    """A chord short of a digit for a position with no twin leaves that notehead without one."""
    per_group, missing, shared = _onset_columns(
        [[(100.0, 80.0), (100.0, 90.0), (100.0, 100.0)], [(100.0, 100.0)]],
        [(1, "5"), (2, "1")])
    assert missing == 2
    assert shared == 0
    assert per_group[1] == []


def test_a_top_member_unison_frees_its_second_digit_for_the_starved_lower_note():
    """A top-member unison collapses onto one digit, freeing the second for the
    starved lower note: two heads at one position are one pitch."""
    per_group, missing, shared = _onset_columns(
        [[(100.0, 90.0)], [(100.0, 90.0), (100.0, 110.0)]],
        [(2, "0"), (6, "2")])
    assert per_group[0] == [(2, "0")], "the upper voice sounds the shared string"
    assert per_group[1] == [(2, "0"), (6, "2")], \
        "and the lower voice keeps its whole chord, lower note and all"
    assert missing == 0
    assert shared == 1, "the doubled unison copy is the one inference, disclosed"


def test_a_top_member_duplicate_in_one_voice_is_left_starved_not_recovered():
    """A top-member duplicate within one voice shares nothing: with no second stem
    the extra copy is spurious and the lower head stays without a fret."""
    per_group, missing, shared = _onset_columns(
        [[(100.0, 90.0), (100.0, 90.0)], [(100.0, 110.0)]],
        [(2, "0"), (6, "2")])
    assert per_group[0] == [(2, "0"), (6, "2")], "the doubled voice keeps both digits"
    assert per_group[1] == [], "the other voice's lower head is not fabricated a note"
    assert missing == 1
    assert shared == 0


def test_a_chord_unison_stops_costing_the_third_voice_its_note(score_q_pdf):
    """The shared unison digit recovers the lower voice's note on twelve chord beats;
    bar 13's overfull reading is a harmonic, not this defect."""
    result = tabextract.extract(score_q_pdf)
    assert result.extractable
    assert result.bars == 78
    assert result.notes == 914
    assert result.bars_overfull == 7             # #140: bar 13
    assert result.bars_short == 19               # #140: bar 13
    assert result.bars_defective == 22           # #112
    # The recovered notes are an inference (no number was printed), so disclosed.
    assert result.unison_digits_shared == 12
    assert any("coincident notehead at the same position" in w for w in result.warnings)


def test_a_harmonic_is_not_read_as_a_whole_note(score_q_pdf):
    """A harmonic's hollow head is floored and disclosed, not read as a whole note;
    only the grace-note flag flicked into it tells them apart."""
    page = fitz.open(score_q_pdf)[0]
    staff = next(s for s in tabextract.staves._detect_staves(page)[0]
                 if s.kind == "standard" and abs(s.top - 464.9) < 1.0)
    notes, stats = glyph_rhythm.decode_note_events(
        page, staff.top, staff.bottom, staff.x0, staff.x1, staff.line_ys, staff.spacing)
    heads = [n for n in notes if not n.is_rest and n.notehead_kind == "notehead_whole"]
    assert len(heads) == 1, "the one hollow head on this staff"
    harmonic = heads[0]
    assert abs(harmonic.x - 465.1) < 1.5 and abs(harmonic.y - 459.7) < 1.5
    assert harmonic.base_units == 1.0, "the harmonic is floored, not read as a whole note"
    assert stats["no_stem_noteheads"] >= 1, "and it is disclosed, not asserted silently"

    # End to end: bar 13 stops printing a whole note; the two real ones stay.
    result = tabextract.extract(score_q_pdf)
    bars = emitted_bars(result.musicxml)
    bar13 = [beat for voice in bars[12] for beat in voice]
    assert (4.0, [(5, 1)]) not in bar13, "no whole note is emitted for the harmonic"
    assert (1.0, [(5, 1)]) in bar13, "it is a floored quarter instead"
    assert sum(1 for bar in bars for voice in bar for q, _n in voice if q == 4.0) == 2
    assert result.bars_overfull == 7


def test_a_deep_chords_pushed_down_dots_all_find_their_own_note(score_l_pdf):
    """Every member of a five-note chord gets its own dot, though a displaced seconds
    pair's dots are pushed down. Read off decode_note_events, not the beat model."""
    page = fitz.open(score_l_pdf)[1]
    staff = next(s for s in tabextract.staves._detect_staves(page)[0]
                 if s.kind == "standard" and abs(s.top - 66.6) < 1.0)
    notes, stats = glyph_rhythm.decode_note_events(
        page, staff.top, staff.bottom, staff.x0, staff.x1, staff.line_ys, staff.spacing)
    # The window reaches left of the column: one head is displaced a notehead width.
    chord = sorted((n for n in notes if not n.is_rest and 455 <= n.x <= 470),
                   key=lambda n: n.y)
    assert len(chord) == 5, "the five noteheads of the chord, one frame"
    assert [n.dotted for n in chord] == [1, 1, 1, 1, 1], \
        "five printed dots, one to each member"
    assert stats["dots_unassigned_eliminated"] <= 1, \
        "and this staff's only remaining orphan is the three-in-a-row cascade"


def _chord_in_box(page, x_lo, x_hi, y_lo, y_hi):
    """The noteheads in the box (top to bottom) and decode stats, from the staff that
    reads the most: two staff records can be ruled a fraction of a space apart."""
    best = None
    for staff in tabextract.staves._detect_staves(page)[0]:
        if staff.kind != "standard":
            continue
        notes, stats = glyph_rhythm.decode_note_events(
            page, staff.top, staff.bottom, staff.x0, staff.x1,
            staff.line_ys, staff.spacing)
        heads = sorted(
            (n for n in notes if not n.is_rest
             and x_lo <= n.x <= x_hi and y_lo <= n.y <= y_hi),
            key=lambda n: n.y)
        if best is None or len(heads) > len(best[0]):
            best = (heads, stats)
    return best


def test_a_five_member_chord_shares_its_dot_column_a(chord_shared_dot_column_a_pdf):
    """Every member of a chord gets its dot from one shared column, beyond the reach
    of the undisplaced members' own edge (glyph_rhythm.dots._reach_anchors)."""
    page = fitz.open(chord_shared_dot_column_a_pdf)[0]
    heads, _stats = _chord_in_box(page, 524, 542, 652, 680)
    assert len(heads) == 5, "the five noteheads of the chord, one frame"
    assert [n.dotted for n in heads] == [1, 1, 1, 1, 1], \
        "five printed dots, one to each member - not the 2 the pair fix read"


def test_a_five_member_chord_shares_its_dot_column_b(chord_shared_dot_column_b_pdf):
    """The second library instance of a shared dot column: a row of five-note chords."""
    page = fitz.open(chord_shared_dot_column_b_pdf)[0]
    heads, _stats = _chord_in_box(page, 149, 166, 118, 154)
    assert len(heads) == 5, "the five noteheads of the first chord, one frame"
    assert [n.dotted for n in heads] == [1, 1, 1, 1, 1], \
        "five printed dots, one to each member - not the 2 the pair fix read"


def test_a_pushed_down_cascade_gives_each_member_its_own_dot(pushed_down_cascade_pdf):
    """A pushed-down dot cascade gives each of its four dotted members one dot.
    Page index 2 is page 3."""
    page = fitz.open(pushed_down_cascade_pdf)[2]
    heads, stats = _chord_in_box(page, 470, 485, 662, 692)
    dotted = [n for n in heads if n.dotted]
    assert len(dotted) == 4, "the four dotted members of the chord"
    assert stats["dots_unassigned"] == 0, \
        "no dot of this staff is left orphaned - the cascade's last is bound"


def test_a_top_member_copy_that_borrows_a_stem_is_left_exactly_as_it_was(score_r_pdf):
    """Coincident copies sharing ONE stem (score_r's arpeggios) get no top-member
    recovery: the output is what the stem binding alone gives."""
    result = tabextract.extract(score_r_pdf)
    assert result.extractable
    assert result.unison_digits_shared == 0
    assert result.bars == 32
    assert result.notes == 312
    assert (result.bars_overfull, result.bars_short, result.bars_defective) == (1, 1, 1)


def test_a_top_member_cross_voice_unison_recovers_the_starved_lower_note(
        top_member_unison_pdf):
    """A cross-voice top-member unison recovers the lower voice's starved 2.6
    (tabextract.voices._share_top_member_unison), disclosed as a shared digit."""
    result = tabextract.extract(top_member_unison_pdf)
    assert result.extractable
    assert result.unison_digits_shared == 1
    assert result.notes == 699
    assert _has_chord(result.musicxml, [(0, 2), (2, 6)]), \
        "the lower voice's chord recovers its starved sixth-string note (2.6)"


def _has_chord(musicxml_text, notes):
    return any(sorted(beat_notes) == notes
               for bar in emitted_bars(musicxml_text) for voice in bar
               for _q, beat_notes in voice)


def test_the_top_member_recovery_is_what_restores_the_starved_note(
        top_member_unison_pdf, monkeypatch):
    """Without the top-member recovery the 2.6 is lost and nothing is shared."""
    monkeypatch.setattr(
        tabextract.voices, "_share_top_member_unison",
        lambda heads, digits, starved_heads, _per_group: (len(starved_heads), 0))
    result = tabextract.extract(top_member_unison_pdf)
    assert result.extractable
    assert result.unison_digits_shared == 0
    assert result.notes == 698
    assert not _has_chord(result.musicxml, [(0, 2), (2, 6)])


def test_notation_only_pdf_has_no_tab_staves(score_b_pdf):
    info = tabextract.analyze(score_b_pdf)
    assert info["extractable"] is False
    assert info["vector"] is True
    assert info["tab_staff_count"] == 0
    assert info["standard_staff_count"] > 0

    result = tabextract.extract(score_b_pdf)
    assert result.extractable is False
    assert result.musicxml is None
    assert "standard-notation only" in result.reason


def test_raster_pdf_is_not_extractable(score_c_pdf):
    info = tabextract.analyze(score_c_pdf)
    assert info["extractable"] is False
    assert info["vector"] is False
    assert "raster" in info["reason"]

    result = tabextract.extract(score_c_pdf)
    assert result.extractable is False
    assert "raster" in result.reason


def test_malformed_pdf_never_raises(tmp_path):
    bogus = tmp_path / "not_a_pdf.pdf"
    bogus.write_bytes(b"this is not a pdf file, just garbage bytes")
    info = tabextract.analyze(bogus)
    assert info["extractable"] is False
    assert info["reason"]
    result = tabextract.extract(bogus)
    assert result.extractable is False
    assert result.reason


def test_missing_pdf_never_raises(tmp_path):
    missing = tmp_path / "does_not_exist.pdf"
    info = tabextract.analyze(missing)
    assert info["extractable"] is False
    result = tabextract.extract(missing)
    assert result.extractable is False


def test_measure_quarter_length_scales_by_denominator():
    """The denominator scales the numerator: 6/8 and 3/4 both budget 3 quarters."""
    assert tabextract.meter._measure_quarter_length((4, 4)) == 4.0
    assert tabextract.meter._measure_quarter_length((3, 4)) == 3.0
    assert tabextract.meter._measure_quarter_length((6, 8)) == 3.0
    assert tabextract.meter._measure_quarter_length((9, 8)) == 4.5


def test_six_eight_and_three_four_extract_identically(engraved):
    """6/8 and 3/4 produce the same bars. A tab-only score prints no meter, so the
    supplied one is used."""
    three_four = tabextract.extract(engraved("tab_only"), time_signature=(3, 4))
    six_eight = tabextract.extract(engraved("tab_only"), time_signature=(6, 8))
    assert three_four.time_signature_source == six_eight.time_signature_source == (
        "manual override")
    assert six_eight.extractable
    assert six_eight.bars == three_four.bars
    assert six_eight.notes == three_four.notes
    assert emitted_bars(six_eight.musicxml) == emitted_bars(three_four.musicxml)


def test_hostile_title_survives_into_the_musicxml():
    """A title with quotes, a backslash or markup comes back out unchanged."""
    hostile_title = 'she said "hi"\\bye <b>&</b>'
    xml = musicxml.build(hostile_title, None, tabextract.DEFAULT_TUNING, (4, 4),
                         [([(4, 0, [(1, 3)])], (4, 4))])
    assert ET.fromstring(xml).findtext("./work/work-title") == hostile_title


def test_rest_only_bar_is_emitted_not_skipped(tmp_path):
    """A bar with no digits still emits a rest beat, so later bar numbers match the PDF."""
    pdf = _make_tab_pdf(
        tmp_path / "rest_bar.pdf",
        [
            {
                "notes": [(70, 1, "3"), (270, 5, "5")],
                "barline_xs": [50, 150, 250, 350],  # 3 measures; middle one empty
            }
        ],
    )
    result = tabextract.extract(pdf, time_signature=(4, 4))
    assert result.extractable
    assert result.bars == 3
    bars = emitted_bars(result.musicxml)
    assert len(bars) == 3
    assert any((3, 1) in notes for _q, notes in bars[0][0])
    assert bars[1] == [[(4.0, [])]]
    assert any((5, 5) in notes for _q, notes in bars[2][0])

    # The bar is reported as unread: its rests add up, so Rule 8 can't flag it. It is
    # a marked rest, not `<forward>`, so consumers enumerating <note> still see it.
    assert result.bars_unread == 1
    assert result.unread_bars == [2]
    assert result.bars_defective == 0, "a bar of rests does add up"
    assert result.bars_padded == 0
    assert "<forward>" not in result.musicxml
    unread = next(w for w in result.warnings if "hold nothing that was read" in w)
    assert "1 of 3 bar(s)" in unread
    assert "The bars are: 2." in unread


def test_last_column_duration_uses_barline_not_average_gap():
    """The last column's duration runs to the barline, not the mean of earlier gaps."""
    columns = [{"x": 0.0}, {"x": 1.0}, {"x": 2.0}]
    durations = tabextract.beats._infer_measure_rhythm(columns, measure_quarter_len=10.0, bar_end_x=10.0)
    # gaps: 1.0, 1.0, (10.0 - 2.0) = 8.0, total 10.0 -> proportional shares.
    assert durations == pytest.approx([1.0, 1.0, 8.0])


def test_tab_staff_count_is_summed_across_pages(tmp_path):
    """Staff counts are totals across the document, in analyze() and extract() alike."""
    pdf = _make_tab_pdf(
        tmp_path / "two_pages.pdf",
        [
            {"notes": [(70, 1, "3")], "barline_xs": [50, 150]},
            {"notes": [(70, 1, "4")], "barline_xs": [50, 150]},
        ],
    )
    info = tabextract.analyze(pdf)
    assert info["tab_staff_count"] == 2
    result = tabextract.extract(pdf, time_signature=(4, 4))
    assert result.tab_staff_count == 2
    assert result.pages_processed == 2


def test_digit_merge_rejects_impossible_frets():
    """Adjacent digits aren't merged into a fret past any real guitar's range."""
    staff = tabextract.staves._Staff("tab", [50, 60, 70, 80, 90, 100], 50, 350)

    def tok(text, x0, yc, width=5.0):
        return tabextract.frets._DigitToken(text, (x0, yc - 3, x0 + width, yc + 3), "Helvetica", 7)

    impossible = [tok("5", 100.0, 50), tok("9", 101.5, 50)]
    merged, rejected, suspicious = tabextract.frets._merge_multidigit(impossible, staff)
    assert rejected == 1
    assert suspicious == 0
    assert [n[2] for n in merged] == ["5", "9"]

    valid = [tok("2", 100.0, 50), tok("4", 101.5, 50)]
    merged2, rejected2, suspicious2 = tabextract.frets._merge_multidigit(valid, staff)
    assert rejected2 == 0
    assert suspicious2 == 0
    assert [n[2] for n in merged2] == ["24"]

    # A bracketed number is a touch point and may lie past the last fret.
    touch = [tok("2", 100.0, 50), tok("6", 101.5, 50)]
    touch[0].opened, touch[1].closed = True, True
    merged3, rejected3, _ = tabextract.frets._merge_multidigit(touch, staff)
    assert rejected3 == 0
    assert [(n[2], n[4]) for n in merged3] == [("26", True)]


def test_digit_merge_flags_suspicious_native_two_digit_span():
    """A native two-digit span past the fret ceiling is kept and counted as suspicious:
    an already-single span can't be split back into two notes."""
    staff = tabextract.staves._Staff("tab", [50, 60, 70, 80, 90, 100], 50, 350)

    def tok(text, x0, yc, width=8.0):
        return tabextract.frets._DigitToken(text, (x0, yc - 3, x0 + width, yc + 3), "Helvetica", 7)

    native_high = [tok("26", 100.0, 50)]
    merged, rejected, suspicious = tabextract.frets._merge_multidigit(native_high, staff)
    assert rejected == 0
    assert suspicious == 1
    assert [n[2] for n in merged] == ["26"]

    native_valid = [tok("12", 100.0, 50)]
    merged2, rejected2, suspicious2 = tabextract.frets._merge_multidigit(native_valid, staff)
    assert rejected2 == 0
    assert suspicious2 == 0
    assert [n[2] for n in merged2] == ["12"]

    bracketed = tok("26", 100.0, 50)
    bracketed.harmonic = True
    assert tabextract.frets._merge_multidigit([bracketed], staff)[2] == 0


def test_tab_staff_found_but_no_digits_is_not_extractable(tmp_path):
    """Staves with no readable fret digits (e.g. outlined text) aren't an empty success."""
    pdf = _make_tab_pdf(tmp_path / "no_digits.pdf", [{"notes": [], "barline_xs": [50, 150]}])
    info = tabextract.analyze(pdf)
    assert info["extractable"] is True  # staff lines alone look extractable
    result = tabextract.extract(pdf)
    assert result.extractable is False
    assert result.bars == 0
    assert result.notes == 0
    assert "no fret-number digits" in result.reason


def _staff(kind, top, spacing=5.125, x0=50.0, x1=550.0):
    n = 6 if kind == "tab" else 5
    return tabextract.staves._Staff(kind, [top + i * spacing for i in range(n)], x0, x1)


def test_tab_staff_pairs_with_the_notation_staff_in_its_own_system():
    """The ordinary score+tab layout: notation above, its tab below."""
    std = _staff("standard", 100.0)
    tab = _staff("tab", 100.0 + 4 * 5.125 + 27.0)
    pairs, reasons = tabextract.staves._pair_standard_staves([std, tab])
    assert pairs[id(tab)] is std
    assert id(tab) not in reasons


def test_tab_staff_does_not_pair_across_systems():
    """A tab-only system doesn't read a notation-only system's rhythm above it."""
    std = _staff("standard", 100.0)          # notation-only system
    tab = _staff("tab", 400.0)               # tab-only system, far below
    pairs, reasons = tabextract.staves._pair_standard_staves([std, tab])
    assert id(tab) not in pairs
    assert "own system" in reasons[id(tab)]


def test_tab_staff_does_not_pair_with_a_different_instruments_column():
    """A notation staff that doesn't span the tab staff's extent isn't paired with it."""
    std = _staff("standard", 100.0, x0=50.0, x1=250.0)
    tab = _staff("tab", 100.0 + 4 * 5.125 + 27.0, x0=350.0, x1=550.0)
    pairs, reasons = tabextract.staves._pair_standard_staves([std, tab])
    assert id(tab) not in pairs
    assert id(tab) in reasons


def test_one_notation_staff_is_read_by_only_one_tab_staff():
    """Two tab staves (lead and bass) can't both read one notation staff."""
    std = _staff("standard", 100.0)
    tab_a = _staff("tab", 100.0 + 4 * 5.125 + 27.0)
    tab_b = _staff("tab", 100.0 + 4 * 5.125 + 27.0 + 5 * 5.125 + 12.0)
    pairs, reasons = tabextract.staves._pair_standard_staves([std, tab_a, tab_b])
    claimed = [t for t in (tab_a, tab_b) if id(t) in pairs]
    assert len(claimed) == 1, "a notation staff must not be read twice"
    assert claimed[0] is tab_a, "the nearer tab staff gets the notation staff"
    assert id(tab_b) in reasons
    assert "already read" in reasons[id(tab_b)] or "own system" in reasons[id(tab_b)]


def test_ambiguous_pairing_returns_no_notation_staff():
    """Two equally plausible notation staves is a guess: neither is paired."""
    gap = 27.0
    tab_top = 200.0
    std_a = _staff("standard", tab_top - 4 * 5.125 - gap)
    std_b = _staff("standard", tab_top - 4 * 5.125 - gap - 6.0)
    tab = _staff("tab", tab_top)
    pairs, reasons = tabextract.staves._pair_standard_staves([std_a, std_b, tab])
    assert id(tab) not in pairs
    assert "guess" in reasons[id(tab)]


def _note_event(x, code, dots=0, rest=False, y=100.0, stem=None, stem_id=None,
                kind="notehead_filled", flags=0):
    """One decoded glyph event. Noteheads sharing a `stem_id` are a chord on one stem;
    `flags` counts flag hooks or beam levels, each halving the base."""
    base = {1: 4.0, 2: 2.0, 4: 1.0, 8: 0.5, 16: 0.25}[code] * (2 ** flags)
    key = stem_id if stem_id is not None else (None if stem is None else (stem, round(x, 1)))
    ev = glyph_rhythm.NoteEvent(
        x, y, base, flags, dots, rest,
        "rest_quarter" if rest else kind,
        notehead_kind=None if rest else kind,
        stem_key=key,
    )
    ev.stem_dir = stem
    return ev


def _cols(*xs):
    return [{"x": x, "xc": x + 2.0, "notes": [(1, "3")]} for x in xs]


def _col(x, *notes):
    return {"x": x, "xc": x + 2.0, "notes": list(notes)}


def _measure_full(cols, events, budget=None, x_tol=12.0, spacing=5.125):
    """(voices, unmatched_columns, unmatched_glyph_notes, unison_digits_shared)."""
    events = sorted(events, key=lambda n: n.x)
    return tabextract.beats._build_measure_beats_glyph(
        cols, 90.0, 600.0, events, [n.x for n in events],
        x_tol=x_tol, notation_spacing=spacing, budget=budget)


def _measure(cols, events, budget=None, x_tol=12.0, spacing=5.125):
    """_measure_full's first three values (all but unison_digits_shared)."""
    return _measure_full(cols, events, budget, x_tol, spacing)[:3]


def _inferred_quarters(voices):
    """Quarter notes of silence marked as inferred on the beats themselves, which is
    what conformance and the emitters read (not a total the builder returns)."""
    return sum(tabextract.beats._beat_quarters(code, dots)
               for voice in voices for code, dots, notes in voice
               if musicxml.is_inferred_rest(notes))


def test_second_voice_rest_under_a_note_is_not_an_extra_beat():
    """A voice-2 rest under a voice-1 note is the same beat, not an extra one."""
    cols = _cols(100.0, 120.0, 140.0)
    events = [
        _note_event(102.0, 4), _note_event(122.0, 4), _note_event(142.0, 4),
        _note_event(102.3, 4, rest=True, y=118.0),  # voice 2 rest, same onset
    ]
    voices, unmatched_cols, unmatched_notes = _measure(cols, events)
    assert len(voices) == 1, voices
    beats = voices[0]
    assert len(beats) == 3, beats
    assert all(notes for _, _, notes in beats), "no phantom rest beat"


def test_simultaneous_rests_in_two_voices_collapse_to_one_beat():
    cols = _cols(140.0)
    events = [
        _note_event(100.0, 4, rest=True, y=100.0),
        _note_event(100.4, 4, rest=True, y=118.0),
        _note_event(142.0, 4),
    ]
    voices, _, _ = _measure(cols, events)
    assert len(voices) == 1, voices
    rests = [b for b in voices[0] if not b[2]]
    assert len(rests) == 1, voices


def test_a_genuinely_separate_rest_is_still_its_own_beat():
    """The dedupe must not swallow a real rest that sits on its own onset."""
    cols = _cols(100.0)
    events = [_note_event(102.0, 4), _note_event(140.0, 4, rest=True)]
    voices, _, _ = _measure(cols, events)
    assert len(voices) == 1
    assert [bool(n) for _, _, n in voices[0]] == [True, False]


def _quarters(beats):
    return sum(tabextract.beats._beat_quarters(code, dots) for code, dots, _n in beats)


def test_stem_direction_splits_a_bar_into_concurrent_voices():
    """Stem direction splits a melody over an accompaniment into two 3/4 voices."""
    xs_mel = [100.0, 140.0, 180.0]
    xs_bass = [100.0, 120.0, 140.0, 160.0, 180.0, 200.0]
    events = [_note_event(x, 4, y=60.0, stem="up") for x in xs_mel]
    events += [_note_event(x, 8, y=120.0, stem="down") for x in xs_bass]
    cols = [_col(100.0, (1, "7"), (5, "3")), _col(120.0, (4, "5")),
            _col(140.0, (1, "7"), (2, "3")), _col(160.0, (3, "5")),
            _col(180.0, (1, "7"), (2, "5")), _col(200.0, (2, "7"))]
    voices, _, unmatched_notes = _measure(cols, events, budget=3.0)

    assert len(voices) == 2, voices
    assert unmatched_notes == 0
    assert _quarters(voices[0]) == 3.0
    assert _quarters(voices[1]) == 3.0
    assert _inferred_quarters(voices) == 0.0, "both voices already account for the bar"
    # The upper voice is the melody: three quarters, each one note.
    assert [(c, d) for c, d, _n in voices[0]] == [(4, 0)] * 3
    assert [(c, d) for c, d, _n in voices[1]] == [(8, 0)] * 6


def test_a_shared_onset_splits_its_tab_digits_by_pitch_between_the_voices():
    """A shared onset's digits split between voices by pitch against string order."""
    events = [
        _note_event(100.0, 4, y=60.0, stem="up"),     # melody, high
        _note_event(100.0, 8, y=120.0, stem="down"),  # bass, low
    ]
    cols = [_col(100.0, (1, "7"), (5, "3"))]
    voices, _, _ = _measure(cols, events, budget=3.0)
    assert len(voices) == 2
    assert voices[0][0][2] == [(1, "7")], "the melody takes the high string"
    assert voices[1][0][2] == [(5, "3")], "the bass takes the low string"


def test_a_chord_on_one_stem_stays_one_beat_in_one_voice():
    """Several noteheads on one stem are one beat, however many digits it has."""
    events = [
        _note_event(100.0, 4, y=60.0, stem="down", stem_id="A"),
        _note_event(100.0, 4, y=70.0, stem="down", stem_id="A"),
        _note_event(100.0, 4, y=80.0, stem="down", stem_id="A"),
    ]
    cols = [_col(100.0, (1, "7"), (2, "8"), (3, "5"))]
    voices, unmatched_cols, unmatched_notes = _measure(cols, events, budget=3.0)
    assert len(voices) == 1, "a chord is not two voices"
    assert len(voices[0]) == 1, voices
    assert voices[0][0][2] == [(1, "7"), (2, "8"), (3, "5")]
    assert unmatched_cols == 0 and unmatched_notes == 0


def test_a_chord_takes_the_duration_of_the_notehead_that_saw_the_stem():
    """Only the notehead at the stem's end sees the flag; the inner ones mustn't outvote it."""
    events = [
        # the notehead at the stem's end: a quarter head with one beam level
        _note_event(100.0, 8, y=60.0, stem="up", stem_id="A", flags=1),
        _note_event(100.0, 4, y=70.0, stem="up", stem_id="A"),
        _note_event(100.0, 4, y=80.0, stem="up", stem_id="A"),
    ]
    cols = [_col(100.0, (1, "7"), (2, "8"), (3, "5"))]
    voices, _, _ = _measure(cols, events)
    assert [(c, d) for c, d, _n in voices[0]] == [(8, 0)]


def test_a_chord_with_no_stem_found_is_not_mistaken_for_two_voices():
    """An onset with no stem found is a chord, not split into two voices by pitch."""
    events = [_note_event(100.0, 4, y=y) for y in (60.0, 70.0, 80.0, 95.0)]
    cols = [_col(100.0, (2, "5"), (3, "5"), (4, "5"), (5, "8"))]
    voices, _, _ = _measure(cols, events, budget=4.0)
    assert len(voices) == 1, voices
    assert len(voices[0]) == 1, "one chord, one beat"
    assert len(voices[0][0][2]) == 4


def test_two_stems_the_same_way_up_at_one_onset_are_one_chord():
    """One chord whose stem came through the vector pass as two strokes."""
    events = [
        _note_event(100.0, 4, y=60.0, stem="down", stem_id="A"),
        _note_event(100.0, 4, y=75.0, stem="down", stem_id="B"),
    ]
    cols = [_col(100.0, (1, "7"), (3, "5"))]
    voices, _, _ = _measure(cols, events, budget=3.0)
    assert len(voices) == 1, voices
    assert len(voices[0]) == 1


def test_a_monophonic_bar_stays_one_voice_when_its_stems_flip():
    """Stems flipping around the middle line don't split a melody into two voices."""
    events = [
        _note_event(100.0, 4, y=60.0, stem="down"),
        _note_event(140.0, 4, y=130.0, stem="up"),
        _note_event(180.0, 4, y=55.0, stem="down"),
    ]
    cols = [_col(100.0, (1, "5")), _col(140.0, (5, "3")), _col(180.0, (1, "7"))]
    voices, _, _ = _measure(cols, events, budget=3.0)
    assert len(voices) == 1, voices
    assert len(voices[0]) == 3
    assert _inferred_quarters(voices) == 0.0, "a monophonic bar is never padded"


def test_a_whole_note_with_no_stem_joins_the_voice_below_the_melody():
    """A whole note has no stem, so it joins by position relative to the stemmed voice."""
    events = [_note_event(x, 4, y=60.0, stem="up") for x in (100.0, 140.0, 180.0, 220.0)]
    events.append(_note_event(100.0, 1, y=130.0, kind="notehead_whole"))
    cols = [_col(100.0, (1, "7"), (6, "3")), _col(140.0, (1, "8")),
            _col(180.0, (1, "9")), _col(220.0, (1, "10"))]
    voices, _, _ = _measure(cols, events, budget=4.0)
    assert len(voices) == 2, voices
    assert _quarters(voices[0]) == 4.0
    assert _quarters(voices[1]) == 4.0
    assert voices[1][0][2] == [(6, "3")], "the whole note is the lower voice"


def test_a_silent_voice_is_padded_with_rests_so_it_fills_the_bar():
    """Without padding every voice but the busiest reads short and drifts."""
    events = [_note_event(100.0, 4, y=60.0, stem="up")]
    events += [_note_event(x, 4, y=130.0, stem="down") for x in (100.0, 140.0, 180.0)]
    cols = [_col(100.0, (1, "7"), (5, "3")), _col(140.0, (5, "5")), _col(180.0, (5, "7"))]
    voices, _, _ = _measure(cols, events, budget=3.0)
    assert len(voices) == 2
    assert _quarters(voices[0]) == 3.0
    assert _quarters(voices[1]) == 3.0
    assert _inferred_quarters(voices) == 2.0, "the upper voice was silent for two of three beats"
    # The note, then the inferred silence spelled as one half rest.
    assert voices[0] == [(4, 0, [(1, "7")]), (2, 0, [])], voices[0]


def test_every_padding_rest_is_marked_as_inferred_not_just_counted():
    """The inferred mark is on the beats, which conformance and both emitters read."""
    events = [_note_event(100.0, 4, y=60.0, stem="up")]
    events += [_note_event(x, 4, y=130.0, stem="down") for x in (100.0, 140.0, 180.0)]
    cols = [_col(100.0, (1, "7"), (5, "3")), _col(140.0, (5, "5")), _col(180.0, (5, "7"))]
    voices, _, _ = _measure(cols, events, budget=3.0)

    marked = [(c, d) for v in voices for c, d, n in v if musicxml.is_inferred_rest(n)]
    assert marked == [(2, 0)], voices
    # Notes that were read carry no mark, and nor would an engraved rest.
    assert not any(musicxml.is_inferred_rest(n) for v in voices for _c, _d, n in v if n)

    # The bar still reports short: the padding mustn't count towards its length.
    counts = tabextract.conformance._bar_conformance([(voices, (3, 4))])
    assert counts.short == 1, counts
    assert counts.defective == 1, counts
    assert counts.padded == 1 and counts.padded_bars == (1,), counts
    assert counts.inferred_quarters == 2.0, counts


def test_a_voice_that_enters_late_is_padded_at_the_front():
    events = [_note_event(180.0, 4, y=60.0, stem="up")]
    events += [_note_event(x, 4, y=130.0, stem="down") for x in (100.0, 140.0, 180.0)]
    cols = [_col(100.0, (5, "3")), _col(140.0, (5, "5")),
            _col(180.0, (1, "7"), (5, "7"))]
    voices, _, _ = _measure(cols, events, budget=3.0)
    assert len(voices) == 2
    assert _quarters(voices[0]) == 3.0
    assert voices[0][0][2] == [], "silence first"
    assert voices[0][-1][2] == [(1, "7")], "then the note it enters on"
    # The leading silence is kept so the note enters on beat three, not beat one.
    assert musicxml.is_inferred_rest(voices[0][0][2]), "and it is marked as inferred"


def test_rest_beats_for_fills_a_meter_exactly():
    assert tabextract.beats._rest_beats_for(3.0) == [(2, 0, []), (4, 0, [])]
    assert tabextract.beats._rest_beats_for(4.0) == [(1, 0, [])]
    assert tabextract.beats._rest_beats_for(1.5) == [(4, 0, []), (8, 0, [])]


def test_rest_beats_are_only_marked_inferred_when_asked():
    """An inferred rest compares equal to a plain one, so assert the mark directly."""
    plain = tabextract.beats._rest_beats_for(3.0)
    assert not any(musicxml.is_inferred_rest(n) for _c, _d, n in plain)

    marked = tabextract.beats._rest_beats_for(3.0, inferred=True)
    assert marked == plain, "same rests, spelled the same way"
    assert all(musicxml.is_inferred_rest(n) for _c, _d, n in marked)


def test_an_empty_bar_is_filled_with_rests_that_add_up():
    """3/4's 3.0 quarters is spelled half + quarter, not a whole rest that overfills."""
    rests = tabextract.beats._rest_beats_for(3.0)
    assert [(code, dots) for code, dots, _n in rests] == [(2, 0), (4, 0)]
    xml = musicxml.build("T", None, tabextract.DEFAULT_TUNING, (3, 4), [(rests, (3, 4))])
    assert emitted_bars(xml) == [[[(2.0, []), (1.0, [])]]]


def test_concurrent_voices_are_emitted_as_separate_voices():
    """Concurrent voices in a bar are written as separate MusicXML voices,
    and a monophonic bar emits no second voice."""
    measures = [
        ([[(4, 0, [(1, "7")])] * 3, [(8, 0, [(5, "3")])] * 6], (3, 4)),
        ([[(4, 0, [(1, "7")])] * 3], (3, 4)),
    ]
    bars = emitted_bars(musicxml.build("T", None, tabextract.DEFAULT_TUNING, (3, 4), measures))
    assert [len(bar) for bar in bars] == [2, 1]
    assert [sum(q for q, _n in voice) for voice in bars[0]] == [3.0, 3.0]


def test_an_onset_short_of_digits_does_not_eat_the_next_onsets_column():
    """A second column for an onset must sit beside the first, not take the next onset's.
    (Engravers do offset a bass digit a few points right in one chord.)"""
    events = [
        _note_event(100.0, 4, y=60.0, stem="up"),
        _note_event(100.0, 4, y=120.0, stem="down"),
        _note_event(110.0, 4, y=122.0, stem="down"),
    ]
    cols = [_col(100.0, (1, "7")), _col(110.0, (5, "3"))]
    voices, _, unmatched_notes = _measure(cols, events, budget=3.0)
    lower = [b for b in voices[1] if b[2]]
    assert lower == [(4, 0, [(5, "3")])], voices
    assert voices[1].index(lower[0]) == 1, voices[1]
    assert unmatched_notes == 1, "the notehead with no digit is reported, not hidden"


def test_one_stem_shared_across_two_onsets_is_not_one_chord():
    """Noteheads threaded onto one stem at two onsets aren't one chord."""
    events = [
        _note_event(100.0, 4, y=60.0, stem="up", stem_id="A"),
        _note_event(106.0, 4, y=80.0, stem="up", stem_id="A"),
        _note_event(140.0, 4, y=62.0, stem="up"),
    ]
    cols = [_col(100.0, (2, "5")), _col(106.0, (5, "3")), _col(140.0, (5, "7"))]
    voices, _, _ = _measure(cols, events, budget=3.0)
    assert len(voices) == 1, voices
    assert len(voices[0]) == 3, "three onsets, three beats"
    assert _bar_quarters(voices) == 3.0


def test_a_rest_matching_no_onset_is_dropped_not_added_to_a_sounding_voice():
    """A rest past the merge tolerance from every onset is dropped, not added to a
    sounding voice."""
    events = [_note_event(x, 4, y=60.0, stem="up") for x in (100.0, 140.0, 180.0, 220.0)]
    events += [_note_event(x, 4, y=120.0, stem="down") for x in (100.0, 180.0)]
    events += [_note_event(145.4, 4, y=62.0, rest=True)]  # 5.4pt from any onset
    cols = [_col(100.0, (1, "7"), (5, "3")), _col(140.0, (1, "8")),
            _col(180.0, (1, "9"), (5, "5")), _col(220.0, (1, "10"))]
    voices, _, _ = _measure(cols, events, budget=4.0)
    assert len(voices) == 2
    assert _quarters(voices[0]) == 4.0, voices[0]
    assert _quarters(voices[1]) == 4.0, voices[1]
    assert [b[2] for b in voices[0]] == [[(1, "7")], [(1, "8")], [(1, "9")], [(1, "10")]]


def test_a_voice_whose_notes_all_lost_their_digits_is_not_emitted():
    """A voice with no notes left isn't padded into a phantom voice of silence."""
    events = [
        _note_event(100.0, 4, y=60.0, stem="up"),
        _note_event(100.0, 4, y=120.0, stem="down"),
    ]
    cols = [_col(100.0, (1, "7"))]  # one digit for two noteheads
    voices, _, unmatched_notes = _measure(cols, events, budget=3.0)
    assert len(voices) == 1, voices
    assert voices[0] == [(4, 0, [(1, "7")])]
    assert _inferred_quarters(voices) == 0.0, "no silence is inferred for a voice that never played"
    assert unmatched_notes == 1


def test_a_bar_of_nothing_but_rests_still_keeps_them():
    """The phantom-voice filter must not throw away a genuinely silent bar."""
    events = [_note_event(100.0, 4, rest=True)]
    voices, _, _ = _measure([], events, budget=3.0)
    assert voices == [[(4, 0, [])]], voices


def test_bar_quarters_is_the_longest_voice_not_the_sum():
    bar = [[(4, 0, [])] * 3, [(8, 0, [])] * 6]
    assert _bar_quarters(bar) == 3.0
    assert _overfull_bars([(bar, (3, 4))]) == (0, 1)
    over = [[(4, 0, [])] * 3, [(4, 0, [])] * 4]
    assert _overfull_bars([(over, (3, 4))]) == (1, 1)


def _emitted_bars(musicxml_text):
    """[(budget, [voice quarters, ...]), ...] per emitted bar, read from the MusicXML;
    `<forward>` silence counts towards its voice."""
    return [(tabextract.meter._measure_quarter_length(meter or (4, 4)),
             [sum(q for q, _n in voice) for voice in bar])
            for bar, meter in zip(emitted_bars(musicxml_text), emitted_meters(musicxml_text))]


def test_reference_score_bars_mostly_add_up(score_a_pdf):
    """Separating score_a's two voices makes its bars add up."""
    result = tabextract.extract(score_a_pdf)
    assert result.extractable
    bars = _emitted_bars(result.musicxml)
    # 49, with a repeat pair's two strokes merged into one barline
    # (BARLINE_STROKE_MERGE_SPACES).
    assert len(bars) == 49, len(bars)

    exact = sum(1 for budget, vs in bars
                if all(abs(v - budget) < 1e-6 for v in vs))
    overfull = sum(1 for budget, vs in bars if any(v > budget + 1e-6 for v in vs))
    error = sum(abs(v - budget) for budget, vs in bars for v in vs)
    multivoice = sum(1 for _b, vs in bars if len(vs) > 1)

    assert exact >= 44, f"only {exact} of 50 bars sum exactly (was 12 before voices)"
    assert overfull <= 6, f"{overfull} bars overfull (was 37 before voices)"
    assert error <= 12.0, f"{error} quarters of error (was 72.5 before voices)"
    assert multivoice >= 30, f"only {multivoice} bars came out as two voices"


def test_reference_score_reports_the_bars_it_invented_silence_in(score_a_pdf):
    """Bars filled out from the meter are reported by number: padding can make a
    score with notes missing look conformant."""
    result = tabextract.extract(score_a_pdf)
    assert result.bars_padded > 0
    assert len(result.padded_bars) == result.bars_padded
    assert result.padded_bars == sorted(result.padded_bars)
    assert all(1 <= n <= result.bars for n in result.padded_bars)
    assert result.inferred_rest_quarters > 0

    padded = [w for w in result.warnings if "deduced from the time signature" in w]
    assert len(padded) == 1, result.warnings
    assert f"{result.bars_padded} of {result.bars_measured} bar(s)" in padded[0]
    assert str(result.padded_bars[0]) in padded[0]
    # Every padded bar read short of its meter.
    assert result.bars_short > 0


def test_reference_score_still_reports_the_bars_that_do_not_add_up(score_a_pdf):
    """The bars that still don't add up are reported."""
    result = tabextract.extract(score_a_pdf)
    fullness = [w for w in result.warnings if "hold more than their time signature" in w]
    assert len(fullness) == 1, result.warnings
    # 49, not 50 - see test_reference_score_bars_mostly_add_up.
    assert re.search(r"\b\d+ of 49 bar\(s\)", fullness[0]), fullness[0]
    assert any("concurrent voices" in w for w in result.warnings)


def _resolve_with_stats(monkeypatch, stats, notes=None):
    """Run the rhythm-source resolver against a stubbed decoder result."""
    if notes is None:
        notes = [_note_event(100.0, 8), _note_event(120.0, 8)]
    monkeypatch.setattr(
        glyph_rhythm, "decode_note_events",
        lambda *a, **k: (notes, stats),
    )
    return tabextract.rhythm._resolve_rhythm_source(
        object(), _staff("standard", 100.0), None, {})


def _stats(**over):
    base = {
        "unknown_glyphs": 0, "unknown_ratio": 0.0, "unknown_at_flag_position": 0,
        "unknown_gid_or_name_sample": [], "band_glyphs": 40, "note_events": 2,
        "font_warnings": [],
    }
    base.update(over)
    return base


def test_clean_decode_is_reported_as_glyph_sourced(monkeypatch):
    src = _resolve_with_stats(monkeypatch, _stats())
    assert src.provenance == tabextract.PROV_GLYPHS
    assert src.uses_glyphs


def test_unknown_glyphs_at_flag_positions_downgrade_confidence(monkeypatch):
    """Unknown glyphs at flag positions downgrade confidence: an unmapped flag gives a
    wrong duration while everything else looks healthy."""
    src = _resolve_with_stats(monkeypatch, _stats(
        unknown_glyphs=2, unknown_ratio=0.05, unknown_at_flag_position=2,
        unknown_gid_or_name_sample=[("Maestro", 222)]))
    assert src.provenance == tabextract.PROV_GLYPHS_DEGRADED
    assert src.uses_glyphs, "still usable, just not high confidence"
    assert "flag attaches" in src.detail
    assert "222" in src.detail


def test_mostly_unrecognised_vocabulary_falls_back_entirely(monkeypatch):
    src = _resolve_with_stats(monkeypatch, _stats(
        unknown_glyphs=30, unknown_ratio=0.75, band_glyphs=40,
        unknown_gid_or_name_sample=[("Maestro", 222)]))
    assert src.provenance == tabextract.PROV_SPACING
    assert not src.uses_glyphs
    assert "cannot be trusted" in src.detail


def test_high_unknown_ratio_alone_downgrades(monkeypatch):
    src = _resolve_with_stats(monkeypatch, _stats(
        unknown_glyphs=8, unknown_ratio=0.20, band_glyphs=40))
    assert src.provenance == tabextract.PROV_GLYPHS_DEGRADED


def test_a_rest_read_as_the_likelier_of_two_values_is_not_reported_as_read(monkeypatch):
    """A rest read as the likelier of half or whole (one glyph in Maestro and Opus)
    downgrades the staff: it's a twofold error in the bar's arithmetic."""
    src = _resolve_with_stats(monkeypatch, _stats(undecided_rests=1))
    assert src.provenance == tabextract.PROV_GLYPHS_DEGRADED
    assert src.uses_glyphs, "every other duration on the staff was still read"
    assert "1 rest(s)" in src.detail
    assert "read as a half rest" in src.detail


def test_a_notehead_whose_duration_was_floored_is_not_reported_as_read(monkeypatch):
    """A stemless filled notehead is floored to its longest value, a guess, so it
    downgrades the staff."""
    src = _resolve_with_stats(monkeypatch, _stats(no_stem_noteheads=3))
    assert src.provenance == tabextract.PROV_GLYPHS_DEGRADED
    assert src.uses_glyphs, "every notehead that did find its stem was still read"
    assert "3 notehead(s)" in src.detail
    assert "no stem" in src.detail


def test_a_staff_whose_heads_all_found_a_stem_is_still_fully_read(monkeypatch):
    """The gate doesn't fire on zero."""
    src = _resolve_with_stats(monkeypatch, _stats(no_stem_noteheads=0))
    assert src.provenance == tabextract.PROV_GLYPHS


def test_a_staff_with_stem_bearing_heads_but_no_stems_at_all_is_degraded(monkeypatch):
    """Stem-bearing heads with zero stems on the staff mean the stem pass missed them,
    so it is degraded (no_stem_noteheads does not count half notes)."""
    src = _resolve_with_stats(monkeypatch, _stats(
        stem_count=0, stem_bearing_noteheads=40, no_stem_noteheads=0))
    assert src.provenance == tabextract.PROV_GLYPHS_DEGRADED
    assert src.uses_glyphs, "the notehead shapes were still read - not thrown back to spacing"
    assert "40 stem-bearing notehead(s)" in src.detail
    assert "no stems on it at all" in src.detail


def test_a_stemless_staff_of_only_whole_notes_stays_fully_read(monkeypatch):
    """Whole notes have no stem, so a staff of them isn't degraded: the gate keys on
    stem-bearing heads, not stem_count."""
    src = _resolve_with_stats(monkeypatch, _stats(
        stem_count=0, stem_bearing_noteheads=0, no_stem_noteheads=0))
    assert src.provenance == tabextract.PROV_GLYPHS


def test_the_stemless_staff_gate_sits_after_the_no_stem_gate(monkeypatch):
    """Filled stemless heads are reported by the more specific no_stem_noteheads
    reason, even with zero stems."""
    src = _resolve_with_stats(monkeypatch, _stats(
        stem_count=0, stem_bearing_noteheads=5, no_stem_noteheads=5))
    assert src.provenance == tabextract.PROV_GLYPHS_DEGRADED
    assert "no stem this" in src.detail
    assert "no stems on it at all" not in src.detail


def test_the_no_stem_gate_sits_at_the_end_of_the_resolution_ladder(monkeypatch):
    """A mostly unrecognised vocabulary falls back to spacing even with stemless
    noteheads: no_stem_noteheads is checked after the ratio fallback."""
    src = _resolve_with_stats(monkeypatch, _stats(
        unknown_glyphs=36, unknown_ratio=0.9, band_glyphs=40, no_stem_noteheads=3))
    assert src.provenance == tabextract.PROV_SPACING
    assert not src.uses_glyphs


def test_no_decoded_events_falls_back_with_the_font_reason(monkeypatch):
    src = _resolve_with_stats(
        monkeypatch, _stats(font_warnings=["Opus is embedded with 'cff' outlines"]), notes=[])
    assert src.provenance == tabextract.PROV_SPACING
    assert "cff" in src.detail


def test_unpaired_tab_staff_falls_back_without_decoding():
    src = tabextract.rhythm._resolve_rhythm_source(
        object(), None, "no notation staff in this tab staff's own system", {})
    assert src.provenance == tabextract.PROV_SPACING
    assert "own system" in src.detail


def test_rhythm_report_downgrades_on_degraded_staves():
    counts = collections.Counter({tabextract.PROV_GLYPHS: 4,
                                  tabextract.PROV_GLYPHS_DEGRADED: 2})
    warnings, confidence = tabextract.report._rhythm_report(counts, {})
    assert confidence.startswith("medium")
    assert any("not been calibrated" in w for w in warnings)


def test_overfull_bars_are_reported_and_cap_the_confidence():
    """Overfull bars cap confidence and their count is reported."""
    all_glyph = collections.Counter({tabextract.PROV_GLYPHS: 5})
    w, c = tabextract.report._rhythm_report(
        all_glyph, {}, tabextract.conformance._BarConformance(37, 0, 37, 50))
    assert any("37 of 50 bar(s) hold more than their time signature" in x for x in w)
    assert any("two voices" in x for x in w)
    assert not c.startswith("high")
    assert "37 of 50" in c

    # One overfull bar costs "high" (#114), which means every bar adds up, but only
    # one rung.
    w2, c2 = tabextract.report._rhythm_report(
        all_glyph, {}, tabextract.conformance._BarConformance(1, 0, 1, 50))
    assert any("1 of 50 bar(s) hold more" in x for x in w2)
    assert c2.startswith("medium"), c2
    assert not c2.startswith("low"), "one bar in fifty is not a condemned score"


def test_overfull_on_a_spacing_only_document_does_not_blame_merged_voices():
    """For a spacing-only document the overfull warning blames spacing rounding, not
    merged voices: no stem or voice was ever read."""
    spacing_only = collections.Counter({tabextract.PROV_SPACING: 5})
    w, _c = tabextract.report._rhythm_report(
        spacing_only, {}, tabextract.conformance._BarConformance(14, 0, 14, 16))
    overfull = [x for x in w if "hold more than their time signature" in x]
    assert len(overfull) == 1, w
    assert "two voices" not in overfull[0]
    assert "concurrent voices" not in overfull[0]
    assert "flattened into one" not in overfull[0]
    assert "spacing between note columns" in overfull[0]
    assert "rounded to a notatable duration" in overfull[0]


def test_overfull_on_a_glyph_decoded_document_still_names_merged_voices():
    glyph = collections.Counter({tabextract.PROV_GLYPHS: 5})
    w, _c = tabextract.report._rhythm_report(
        glyph, {}, tabextract.conformance._BarConformance(3, 0, 3, 16))
    overfull = [x for x in w if "hold more than their time signature" in x]
    assert len(overfull) == 1, w
    assert "two voices" in overfull[0]
    assert "spacing between note columns" not in overfull[0]


def test_a_whole_staff_with_no_stems_found_is_disclosed(monkeypatch):
    """A staff whose stem layer came up empty is disclosed, apart from the per-note count."""
    glyph = collections.Counter({tabextract.PROV_GLYPHS: 4,
                                 tabextract.PROV_GLYPHS_DEGRADED: 1})
    w, _c = tabextract.report._rhythm_report(glyph, {}, staves_stemless=2)
    hits = [x for x in w if "no stem was found anywhere on the staff" in x]
    assert len(hits) == 1, w
    assert "2 notation staff system(s)" in hits[0]
    w2, _c2 = tabextract.report._rhythm_report(glyph, {}, staves_stemless=0)
    assert not any("no stem was found anywhere on the staff" in x for x in w2)


def test_bar_quarters_accounts_for_dots():
    # 4 = quarter.
    assert _bar_quarters([(4, 0, [])]) == 1.0
    assert _bar_quarters([(4, 1, [])]) == 1.5
    assert _bar_quarters([(4, 2, [])]) == 1.75
    assert _overfull_bars([([(4, 0, [])] * 3, (3, 4))]) == (0, 1)
    assert _overfull_bars([([(4, 0, [])] * 4, (3, 4))]) == (1, 1)


def test_rhythm_report_is_the_single_source_of_warnings_and_confidence():
    """Confidence agrees with the warnings for all-glyph, mixed and all-spacing."""
    all_glyph = collections.Counter({tabextract.PROV_GLYPHS: 5})
    w, c = tabextract.report._rhythm_report(all_glyph, {})
    assert c.startswith("high")
    assert not any("inferred from horizontal spacing" in x for x in w)

    mixed = collections.Counter({tabextract.PROV_GLYPHS: 3, tabextract.PROV_SPACING: 2})
    w, c = tabextract.report._rhythm_report(mixed, {})
    assert c.startswith("mixed")
    assert any("rougher estimate from note spacing" in x for x in w)

    none = collections.Counter({tabextract.PROV_SPACING: 4})
    w, c = tabextract.report._rhythm_report(none, {})
    assert c.startswith("low")
    assert any("inferred from horizontal spacing" in x for x in w)


def test_emitted_time_signature_is_always_usable(score_a_pdf):
    """The emitted meter is always one the renderer can draw (it is stored)."""
    result = tabextract.extract(score_a_pdf)
    assert glyph_rhythm.time_signature_is_valid(result.time_signature)
    for meter in emitted_meters(result.musicxml):
        assert glyph_rhythm.time_signature_is_valid(meter), meter


def test_unusable_manual_override_is_ignored_not_emitted(score_a_pdf):
    result = tabextract.extract(score_a_pdf, time_signature=(3, 12))
    assert result.extractable
    assert glyph_rhythm.time_signature_is_valid(result.time_signature)
    assert result.time_signature_source != "manual override"
    assert any("not a usable meter" in w for w in result.warnings)


def test_zero_denominator_signature_never_reaches_the_measure_budget():
    """A zero denominator is invalid, so it never reaches the measure budget."""
    assert not glyph_rhythm.time_signature_is_valid((4, 0))
    assert tabextract.meter._measure_quarter_length((4, 4)) == 4.0


def test_mid_score_meter_change_is_carried_into_the_transcription():
    measures = [
        ([(4, 0, [(1, "3")])], (4, 4)),
        ([(4, 0, [(1, "3")])], (4, 4)),
        ([(4, 0, [(1, "3")])], (7, 8)),
        ([(4, 0, [(1, "3")])], (7, 8)),
        ([(4, 0, [(1, "3")])], (4, 4)),
    ]
    root = ET.fromstring(
        musicxml.build("T", None, tabextract.DEFAULT_TUNING, (4, 4), measures))
    declared = [m.find("./attributes/time") is not None for m in root.findall("./part/measure")]
    # Only the opening and each change declare a meter.
    assert declared == [True, False, True, False, True]
    assert emitted_meters(ET.tostring(root, encoding="unicode")) == [
        (4, 4), (4, 4), (7, 8), (7, 8), (4, 4)]


def test_ts_timeline_lookup_uses_the_last_meter_printed_before_a_position():
    start = tabextract.meter._SYSTEM_START_X
    timeline = [(0, 100.0, start, (4, 4)), (1, 200.0, start, (7, 8)),
                (3, 50.0, start, (4, 4))]
    assert tabextract.meter._ts_at(timeline, 0, 150.0, 60.0) == (4, 4)
    assert tabextract.meter._ts_at(timeline, 1, 100.0, 60.0) == (4, 4)   # before the change
    assert tabextract.meter._ts_at(timeline, 1, 250.0, 60.0) == (7, 8)
    assert tabextract.meter._ts_at(timeline, 2, 999.0, 60.0) == (7, 8)   # carried forward
    assert tabextract.meter._ts_at(timeline, 3, 60.0, 60.0) == (4, 4)
    assert tabextract.meter._ts_at(timeline, 0, 10.0, 60.0) is None      # before anything
    # A meter at a system's start governs its first bar, whose left boundary comes
    # off the tab staff and can sit left of the notation staff's x0.
    assert tabextract.meter._ts_at(timeline, 0, 100.0, -1e6) == (4, 4)


def test_a_meter_further_along_a_bar_is_not_a_meter_at_this_barline(score_i_pdf):
    """A meter is refused at a barline candidate with a notehead between them, and
    the nearest accepted candidate to the right reads the same meter."""
    page = fitz.open(score_i_pdf)[0]
    staves, _ = tabextract.staves._detect_staves(page)
    std = sorted((s for s in staves if s.kind == "standard"), key=lambda s: s.top)[0]
    vseg = tabextract.staves._vertical_segments(page)
    opening = std.x0 + std.spacing * glyph_rhythm.TS_LEAD_SPACINGS
    tol = glyph_rhythm.tolerances._Tol(std.spacing)
    glyphs = glyph_rhythm.extract_glyph_events(page)
    mid = (std.top + std.bottom) / 2

    refused, accepted = [], []
    for bl in tabextract.staves._detect_barlines(vseg, std):
        bx = bl.x
        if bx <= opening or bx >= std.x1 - std.spacing:
            continue
        ts, why = glyph_rhythm.decode_meter_after_barline(
            page, std.top, std.bottom, bx, std.x1, std.spacing)
        if ts is not None:
            accepted.append((bx, ts))
        elif "courtesy signature" not in why:
            refused.append((bx, why))

    assert refused, "this page has a stem within reading distance of a printed meter"
    for bx, _why in refused:
        # The value the guard refuses: the same window, without the notehead check
        # or the clamp that pre-empts it.
        window = [e for e in glyphs.events
                  if std.top - tol.spacing <= e.yc <= std.bottom + tol.spacing
                  and bx < e.x0
                  <= bx + tol.spacing * glyph_rhythm.meter._MID_SYSTEM_MAX_LEAD_SPACINGS]
        refused_ts, why_no_ts = glyph_rhythm.meter._signature_from_window(window, mid)
        assert refused_ts is not None, (bx, "nothing for the guard to be refusing", why_no_ts)

        later = sorted((x, t) for x, t in accepted if x > bx)
        assert later, (bx, "nothing accepted after this refused position")
        nearest_x, nearest_ts = later[0]
        assert nearest_ts == refused_ts, (
            bx, refused_ts, "nearest accepted position", nearest_x, nearest_ts)


def test_a_key_change_at_a_mid_system_barline_does_not_hide_the_meter(score_j_pdf):
    """A key change at a mid-system barline doesn't push the meter out of the window:
    decode_meter_after_barline anchors on the accidentals."""
    result = tabextract.extract(score_j_pdf)
    meters = emitted_meters(result.musicxml)
    # Repeat-pair strokes merge into one barline (BARLINE_STROKE_MERGE_SPACES).
    assert meters == [(4, 4)] * 25 + [(2, 4)] * 1 + [(6, 4)] * 1 + [(4, 4)] * 22
    assert any("changes time signature part-way through" in w for w in result.warnings), (
        result.warnings)


def test_a_courtesy_meter_at_the_end_of_a_system_is_not_applied_early(score_k_pdf):
    """A courtesy 6/8 at a system's end, after its last barline, isn't applied there;
    the real change is read at the next system's opening."""
    # Page 2: the first system opens in 3/4 and ends on the courtesy 6/8.
    page = fitz.open(score_k_pdf)[1]
    staves, _ = tabextract.staves._detect_staves(page)
    stds = sorted((s for s in staves if s.kind == "standard"), key=lambda s: s.top)
    vseg = tabextract.staves._vertical_segments(page)
    courtesy_staff = stds[0]

    accepted, refused_over_unreadable_digits = tabextract.meter._mid_system_meters(
        page, courtesy_staff, vseg)
    assert refused_over_unreadable_digits == [], (
        "this staff's meters are all in a calibrated font - nothing here should "
        "trip the issue #129 refusal")
    for x, ts in accepted:
        assert ts != (6, 8), (
            "the courtesy signature at the end of this system was read as a change here", x)

    # The courtesy signature is a real refused candidate: with the guard bypassed
    # a barline candidate reads (6, 8), and the reader refuses it as a courtesy.
    tol = glyph_rhythm.tolerances._Tol(courtesy_staff.spacing)
    glyphs = glyph_rhythm.extract_glyph_events(page)
    mid = (courtesy_staff.top + courtesy_staff.bottom) / 2
    opening = courtesy_staff.x0 + courtesy_staff.spacing * glyph_rhythm.TS_LEAD_SPACINGS
    found_and_refused = False
    for bl in tabextract.staves._detect_barlines(vseg, courtesy_staff):
        bx = bl.x
        if bx <= opening or bx >= courtesy_staff.x1 - courtesy_staff.spacing:
            continue
        window = [e for e in glyphs.events
                  if courtesy_staff.top - tol.spacing <= e.yc <= courtesy_staff.bottom + tol.spacing
                  and bx < e.x0
                  <= bx + tol.spacing * glyph_rhythm.meter._MID_SYSTEM_MAX_LEAD_SPACINGS]
        bare_ts, _why = glyph_rhythm.meter._signature_from_window(window, mid)
        if bare_ts != (6, 8):
            continue
        ts, why = glyph_rhythm.decode_meter_after_barline(
            page, courtesy_staff.top, courtesy_staff.bottom, bx, courtesy_staff.x1,
            courtesy_staff.spacing)
        assert ts is None and "courtesy signature" in why, (bx, ts, why)
        found_and_refused = True
    assert found_and_refused, "this page's first system carries no (6, 8) candidate to refuse"

    result = tabextract.extract(score_k_pdf)
    meters = emitted_meters(result.musicxml)
    changes = [(i + 1, m) for i, m in enumerate(meters) if i == 0 or m != meters[i - 1]]
    assert changes == [(1, (3, 4)), (27, (6, 8))], changes
    assert any("changes time signature part-way through" in w for w in result.warnings), (
        result.warnings)


def test_ts_timeline_lookup_is_per_bar_not_per_system():
    timeline = [(0, 100.0, tabextract.meter._SYSTEM_START_X, (4, 4)),
                (0, 100.0, 300.0, (3, 4))]
    assert tabextract.meter._ts_at(timeline, 0, 100.0, 80.0) == (4, 4)    # first bar
    assert tabextract.meter._ts_at(timeline, 0, 100.0, 299.0) == (4, 4)   # bar before it
    assert tabextract.meter._ts_at(timeline, 0, 100.0, 300.0) == (3, 4)   # the bar itself
    assert tabextract.meter._ts_at(timeline, 0, 100.0, 480.0) == (3, 4)   # after it
    assert tabextract.meter._ts_at(timeline, 1, 60.0, 80.0) == (3, 4)     # next page


def test_ts_at_sorts_an_unsorted_timeline_before_reading_it():
    """_ts_at sorts its timeline: its loop stops at the first later entry."""
    unsorted_timeline = [(0, 100.0, 300.0, (3, 4)),
                          (0, 100.0, tabextract.meter._SYSTEM_START_X, (4, 4))]
    assert tabextract.meter._ts_at(unsorted_timeline, 0, 100.0, 80.0) == (4, 4)
    assert tabextract.meter._ts_at(unsorted_timeline, 0, 100.0, 300.0) == (3, 4)


def test_ts_at_anchor_must_match_a_recorded_system_top_exactly():
    """Known hazard: an anchor `y` a hair below the recorded system top returns the
    system's last meter; `_extract`'s `anchor_y` fallback has that shape."""
    timeline = [(0, 100.0, tabextract.meter._SYSTEM_START_X, (4, 4)),
                (0, 100.0, 300.0, (3, 4))]
    assert tabextract.meter._ts_at(timeline, 0, 100.0, 80.0) == (4, 4)
    # A hair-low anchor (greater y) reads the system's last meter.
    assert tabextract.meter._ts_at(timeline, 0, 100.0 + 1e-9, 80.0) == (3, 4)


def test_unrecognised_maestro_falls_back_honestly(score_a_pdf, monkeypatch):
    """A font named Maestro without the calibrated outlines falls back to spacing,
    says why, and reads no time signature from digit glyphs."""
    monkeypatch.setattr(
        glyph_rhythm.fonts, "MAESTRO_GLYF_DIGESTS",
        {gid: "0" * 32 for gid in glyph_rhythm.MAESTRO_GID_MAP},
    )
    clear_glyph_caches()
    try:
        result = tabextract.extract(score_a_pdf)
    finally:
        clear_glyph_caches()

    assert result.extractable
    assert result.notes > 300
    assert result.rhythm_provenance == {tabextract.PROV_SPACING: 10}
    assert result.confidence["rhythm"].startswith("low")
    assert any("NOT the calibrated Maestro subset" in w for w in result.warnings)
    assert result.time_signature_source != "glyph-decoded"


def test_calibrated_maestro_still_decodes(score_a_pdf):
    """The library's own Maestro files still decode with the fingerprint check."""
    clear_glyph_caches()
    result = tabextract.extract(score_a_pdf)
    assert result.rhythm_provenance == {tabextract.PROV_GLYPHS: 10}
    assert "own engraving" in result.confidence["rhythm"]
    assert result.time_signature_source == "glyph-decoded"
    assert not any("NOT the calibrated Maestro subset" in w for w in result.warnings)


def test_bar_conformance_counts_both_directions():
    """Rule 8 counts bars wrong in either direction. Fields: (overfull, short,
    defective, counted, padded, padded_bars, inferred_quarters, defective_bars,
    anacrusis, anacrusis_bars)."""
    exact = [[(4, 0, [(1, 0)])] * 3]
    over = [[(4, 0, [(1, 0)])] * 4]
    short = [[(4, 0, [(1, 0)])] * 2]
    assert tabextract.conformance._bar_conformance([(exact, (3, 4))]) == (0, 0, 0, 1, 0, (), 0.0, (), 0, ())
    assert tabextract.conformance._bar_conformance([(over, (3, 4))]) == (1, 0, 1, 1, 0, (), 0.0, (1,), 0, ())
    assert tabextract.conformance._bar_conformance([(short, (3, 4))]) == (0, 1, 1, 1, 0, (), 0.0, (1,), 0, ())
    # A bar over in one voice and under in another is defective once.
    both = [[(4, 0, [(1, 0)])] * 4, [(4, 0, [(2, 0)])] * 2]
    assert tabextract.conformance._bar_conformance([(both, (3, 4))]) == (1, 1, 1, 1, 0, (), 0.0, (1,), 0, ())
    # A padded voice is still short; the padding is reported separately.
    padded = [[(4, 0, [(1, 0)])] * 3,
              [(4, 0, [(2, 0)]), (2, 0, musicxml.inferred_rest())]]
    assert tabextract.conformance._bar_conformance([(exact, (3, 4)), (padded, (3, 4))]) == (
        0, 1, 1, 2, 1, (2,), 2.0, (2,), 0, ())
    # A bar with no meter isn't measured, but its padding is counted: it still
    # writes a <forward> into the file.
    assert tabextract.conformance._bar_conformance([(padded, None)]) == (
        0, 0, 0, 0, 1, (1,), 2.0, (), 0, ())
    assert _overfull_bars([(over, (3, 4))]) == (1, 1)


def test_a_first_bar_pickup_is_excused_from_rule_8_uncompensated():
    """A short first bar is a pickup when the final bar is a complete measure."""
    full = [[(4, 0, [(1, 0)])] * 3]        # one voice, 3.0 == a full 3/4 bar
    pickup = [[(4, 0, [(1, 0)])]]          # one voice, 1.0 - short of the meter
    c = tabextract.conformance._bar_conformance(
        [(pickup, (3, 4)), (full, (3, 4)), (full, (3, 4))])
    assert (c.short, c.defective, c.defective_bars) == (0, 0, ())
    assert (c.anacrusis, c.anacrusis_bars) == (1, (1,))


def test_a_first_bar_pickup_is_excused_from_rule_8_compensated():
    """Compensated pickup: the first and final bars sum to one measure, and both
    are the pickup."""
    full = [[(4, 0, [(1, 0)])] * 4]        # 4.0 == a full 4/4 bar
    pickup = [[(2, 0, [(1, 0)])]]          # 2.0 - short of 4/4
    final = [[(2, 0, [(1, 0)])]]           # 2.0 - and 2.0 + 2.0 == 4.0
    c = tabextract.conformance._bar_conformance(
        [(pickup, (4, 4)), (full, (4, 4)), (final, (4, 4))])
    assert (c.short, c.defective, c.defective_bars) == (0, 0, ())
    assert (c.anacrusis, c.anacrusis_bars) == (2, (1, 3))


def test_a_first_bar_short_in_only_one_voice_is_not_a_pickup():
    """A first bar short in one voice while another fills it is a dropped note,
    not a pickup."""
    full = [[(4, 0, [(1, 0)])] * 4]
    dropped = [[(4, 0, [(1, 0)])], [(4, 0, [(2, 0)])] * 4]
    c = tabextract.conformance._bar_conformance(
        [(dropped, (4, 4)), (full, (4, 4)), (full, (4, 4))])
    assert (c.short, c.defective, c.defective_bars) == (1, 1, (1,))
    assert (c.anacrusis, c.anacrusis_bars) == (0, ())


def test_a_short_first_bar_the_final_bar_does_not_complete_stays_defective():
    """A short first bar is defective when the final bar neither completes nor
    sums with it."""
    full = [[(4, 0, [(1, 0)])] * 3]
    pickup = [[(4, 0, [(1, 0)])]]          # 1.0, wholly short
    final = [[(4, 1, [(1, 0)])]]           # 1.5 (dotted quarter); 1.0 + 1.5 != 3.0
    c = tabextract.conformance._bar_conformance(
        [(pickup, (3, 4)), (full, (3, 4)), (final, (3, 4))])
    assert (c.short, c.defective, c.defective_bars) == (2, 2, (1, 3))
    assert (c.anacrusis, c.anacrusis_bars) == (0, ())


def test_a_single_short_bar_is_never_a_pickup():
    """A pickup needs a corroborating final bar, so a lone short bar isn't one."""
    pickup = [[(4, 0, [(1, 0)])]]
    c = tabextract.conformance._bar_conformance([(pickup, (3, 4))])
    assert (c.short, c.defective, c.anacrusis) == (1, 1, 0)


def test_the_pickup_exemption_is_disclosed_in_the_rhythm_warnings():
    conformance = tabextract.conformance._BarConformance(
        overfull=0, short=0, defective=0, counted=3, anacrusis=1,
        anacrusis_bars=(1,))
    warnings, _confidence = tabextract.report._rhythm_report(
        collections.Counter({tabextract.PROV_GLYPHS: 1}), {}, conformance)
    assert any("pickup (anacrusis)" in w and "bars are: 1" in w for w in warnings)


def test_a_pickup_is_recognised_and_lifts_its_demotion(score_e_pdf):
    """score_e's two-eighth pickup is recognised, so it has no defective bars and
    high confidence."""
    result = tabextract.extract(score_e_pdf)
    assert result.bars_anacrusis == 1
    assert result.anacrusis_bars == [1]
    assert result.bars_defective == 0
    assert result.bars_short == 0
    assert result.confidence["rhythm"].startswith("high")


def test_a_pickup_with_an_unrelated_short_bar_is_lifted_but_the_defect_remains(
        score_f_pdf):
    """score_f's pickup is recognised; its unrelated short bar 19 stays defective."""
    result = tabextract.extract(score_f_pdf)
    assert result.bars_anacrusis == 1
    assert result.anacrusis_bars == [1]
    assert result.bars_defective == 1
    assert result.confidence["rhythm"].startswith("medium")


def test_a_short_first_bar_in_one_voice_only_is_not_excused_as_a_pickup(score_g_pdf):
    """score_g's first bar, short in one voice only, isn't excused as a pickup."""
    result = tabextract.extract(score_g_pdf)
    assert result.bars_anacrusis == 0
    assert result.anacrusis_bars == []
    assert result.bars_defective == 2       # bars 1 and 16, both still counted
    assert result.confidence["rhythm"].startswith("medium")


def test_short_bars_are_reported_not_padded():
    warnings, _confidence = tabextract.report._rhythm_report(
        collections.Counter({tabextract.PROV_GLYPHS: 1}), {},
        tabextract.conformance._BarConformance(overfull=0, short=1, defective=1, counted=1))
    assert any("hold less than their time signature" in w for w in warnings)


def test_the_padded_bars_are_named_not_just_counted():
    """Padded bars are named by number, which a reader can check against the PDF."""
    counts = collections.Counter({tabextract.PROV_GLYPHS: 1})
    warnings, _c = tabextract.report._rhythm_report(
        counts, {}, tabextract.conformance._BarConformance(0, 3, 3, 20, 3, (2, 7, 13), 6.5))
    padded = [w for w in warnings if "deduced from the time signature" in w]
    assert len(padded) == 1, warnings
    assert "3 of 20 bar(s)" in padded[0]
    assert "The bars are: 2, 7, 13." in padded[0]
    assert "6.5 quarter note(s) of it in total" in padded[0]

    # Nothing is said when nothing was padded.
    quiet, _c = tabextract.report._rhythm_report(
        counts, {}, tabextract.conformance._BarConformance(0, 0, 0, 20))
    assert not any("deduced from the time signature" in w for w in quiet)


def test_floored_durations_are_counted_and_disclosed_on_a_real_score(score_h_pdf):
    """Floored durations are counted exactly on a real score whose stems the vector
    pass never sees (no committed fixture has this state)."""
    result = tabextract.extract(str(score_h_pdf))
    assert result.notes_no_stem == 73
    assert result.staves_no_stem == 4
    assert result.rhythm_provenance == {tabextract.PROV_GLYPHS_DEGRADED: 4}
    assert not result.confidence["rhythm"].startswith("high")
    # The headline keeps the stem caveat rather than claiming the engraving was read.
    assert "stem" in result.confidence["rhythm"], result.confidence["rhythm"]
    # It is said in a warning too: the interface shows warning strings, not fields.
    said = [w for w in result.warnings if "no stem this decoder could find" in w
            and "notehead(s) across" in w]
    assert len(said) == 1, result.warnings
    assert "73 notehead(s) across 4 staff system(s)" in said[0]
    assert any("no stem this decoder could find" in w for w in result.warnings)


def test_spacing_derived_rhythm_names_the_bars_it_produced():
    """Spacing-derived rhythm names its bars, so a reader can find the low-confidence music."""
    counts = collections.Counter({tabextract.PROV_GLYPHS: 3, tabextract.PROV_SPACING: 2})
    warnings, confidence = tabextract.report._rhythm_report(
        counts, {}, tabextract.conformance._BarConformance(0, 0, 0, 12),
        prov_bars={tabextract.PROV_SPACING: [5, 6, 7, 11]})
    said = [w for w in warnings if "rougher estimate from note spacing" in w]
    assert len(said) == 1, warnings
    assert "2 staff system(s) could not be read that way" in said[0]
    assert "The bars they produced are: 5, 6, 7, 11." in said[0]
    assert not confidence.startswith("high")


def test_a_degraded_staff_names_its_bars_and_does_not_claim_one_cause():
    """A degraded staff names its bars and doesn't claim a single cause (an
    uncalibrated glyph or a stemless notehead)."""
    counts = collections.Counter({tabextract.PROV_GLYPHS: 1,
                                  tabextract.PROV_GLYPHS_DEGRADED: 2})
    warnings, confidence = tabextract.report._rhythm_report(
        counts, {}, tabextract.conformance._BarConformance(0, 0, 0, 8),
        prov_bars={tabextract.PROV_GLYPHS_DEGRADED: [3, 4]})
    said = [w for w in warnings if "2 staff system(s) were read from the engraved" in w]
    assert len(said) == 1, warnings
    assert "no stem" in said[0]
    assert "not been calibrated" in said[0]
    assert "The bars they produced are: 3, 4." in said[0]
    assert confidence.startswith("medium")


def test_bar_numbers_are_not_invented_when_none_were_collected():
    """No bar numbers collected means no sentence about them, not an empty list."""
    counts = collections.Counter({tabextract.PROV_GLYPHS: 3, tabextract.PROV_SPACING: 2})
    warnings, _c = tabextract.report._rhythm_report(counts, {})
    said = next(w for w in warnings if "rougher estimate from note spacing" in w)
    assert "The bars they produced" not in said


def test_floored_note_durations_are_said_out_loud_with_their_count():
    """The floored-note count is said as a sentence of notes (the interface shows
    warnings); staff counts can't recover it."""
    counts = collections.Counter({tabextract.PROV_GLYPHS_DEGRADED: 4})
    warnings, _c = tabextract.report._rhythm_report(
        counts, {}, tabextract.conformance._BarConformance(0, 0, 0, 20),
        no_stem_notes=37, no_stem_staves=4)
    said = [w for w in warnings if "notehead(s) across" in w and "no stem this decoder" in w]
    assert len(said) == 1, warnings
    assert "37 notehead(s) across 4 staff system(s)" in said[0]
    assert "plain quarter" in said[0]

    # Nothing is said when every notehead found its stem.
    quiet, _c = tabextract.report._rhythm_report(
        counts, {}, tabextract.conformance._BarConformance(0, 0, 0, 20))
    assert not any("notehead(s) across" in w and "no stem this decoder" in w for w in quiet)


def test_a_quarter_note_count_is_exact_not_rounded():
    counts = collections.Counter({tabextract.PROV_GLYPHS: 1})
    for quarters, text in ((43.875, "43.875"), (104.25, "104.25"), (126.0, "126"),
                           (0.125, "0.125"), (2.5, "2.5")):
        warnings, _c = tabextract.report._rhythm_report(
            counts, {}, tabextract.conformance._BarConformance(0, 1, 1, 20, 1, (2,), quarters))
        padded = next(w for w in warnings if "deduced from the time signature" in w)
        assert f"{text} quarter note(s)" in padded, padded


def test_a_hundred_padded_bars_do_not_become_a_wall_of_numbers():
    """The listed bars are capped with a count of the rest; the total is always whole.
    The cap is pinned: a cap of 12 hid the fact for half the library's scores."""
    counts = collections.Counter({tabextract.PROV_GLYPHS: 1})
    cap = tabextract.wording._BARS_LISTED
    assert cap == 60, "the cap is a measured choice - see _BARS_LISTED"
    bars = tuple(range(1, cap + 41))
    warnings, _c = tabextract.report._rhythm_report(
        counts, {}, tabextract.conformance._BarConformance(
            0, len(bars), len(bars), len(bars), len(bars), bars, 200.0))
    padded = next(w for w in warnings if "deduced from the time signature" in w)
    assert f"{len(bars)} of {len(bars)} bar(s)" in padded
    listed = padded.split("The bars are: ")[1].split(" and ")[0]
    assert [int(n) for n in listed.split(", ")] == list(bars[:cap])
    assert f"and {len(bars) - cap} more" in padded

    short_list = tuple(range(1, cap + 1))
    warnings, _c = tabextract.report._rhythm_report(
        counts, {}, tabextract.conformance._BarConformance(
            0, cap, cap, cap, cap, short_list, 1.0))
    padded = next(w for w in warnings if "deduced from the time signature" in w)
    assert "more." not in padded
    assert str(cap) in padded


def test_short_bars_downgrade_confidence_the_same_way_overfull_ones_do():
    """Rule 8 treats short bars as defective, so they downgrade confidence like overfull."""
    counts = collections.Counter({tabextract.PROV_GLYPHS: 1})
    _w, one_short = tabextract.report._rhythm_report(
        counts, {}, tabextract.conformance._BarConformance(0, 1, 1, 10))
    assert one_short.startswith("medium"), one_short

    _w, low = tabextract.report._rhythm_report(
        counts, {}, tabextract.conformance._BarConformance(0, 6, 6, 10))
    assert low.startswith("low overall"), low
    assert "6 of 10" in low

    _w, low_over = tabextract.report._rhythm_report(
        counts, {}, tabextract.conformance._BarConformance(6, 0, 6, 10))
    assert low_over.startswith("low overall"), low_over

    # A bar wrong in both directions is one defective bar: 2 of 10 is under "low overall".
    _w, mid = tabextract.report._rhythm_report(
        counts, {}, tabextract.conformance._BarConformance(2, 2, 2, 10))
    assert mid.startswith("medium"), mid
    assert "2 of 10 bar(s)" in mid, "and 2, not 4 - overfull + short double-counts"


def test_high_rhythm_confidence_means_every_bar_adds_up_and_nothing_less(monkeypatch):
    """"High" means zero defective bars: one wrong bar in thirty-two is "medium"."""
    counts = collections.Counter({tabextract.PROV_GLYPHS: 1})

    _w, clean = tabextract.report._rhythm_report(
        counts, {}, tabextract.conformance._BarConformance(0, 0, 0, 32))
    assert clean.startswith("high"), clean
    # A clean score gets no qualifier.
    assert "bar(s)" not in clean, clean

    _w, one_of_32 = tabextract.report._rhythm_report(
        counts, {}, tabextract.conformance._BarConformance(0, 1, 1, 32))
    assert not one_of_32.startswith("high"), (
        "one impossible bar in thirty-two is not a fully-read score: " + one_of_32)
    assert one_of_32.startswith("medium"), one_of_32
    assert "1 of 32 bar(s) do not add up" in one_of_32

    # Just under the low-ratio line.
    _w, just_under = tabextract.report._rhythm_report(
        counts, {}, tabextract.conformance._BarConformance(0, 16, 16, 65))
    assert just_under.startswith("medium"), just_under
    assert "16 of 65 bar(s)" in just_under

    # The "low overall" boundary is at a quarter.
    assert tabextract.report._RHYTHM_LOW_RATIO == 0.25
    _w, at_the_line = tabextract.report._rhythm_report(
        counts, {}, tabextract.conformance._BarConformance(0, 25, 25, 100))
    assert at_the_line.startswith("low overall"), at_the_line


def test_the_rhythm_label_is_the_weaker_of_provenance_and_arithmetic():
    """The label is the weaker of provenance and arithmetic. A tie keeps the provenance
    word: "mixed" says durations came from spacing."""
    glyphs = collections.Counter({tabextract.PROV_GLYPHS: 1})
    mixed = collections.Counter({tabextract.PROV_GLYPHS: 4, tabextract.PROV_SPACING: 1})
    degraded = collections.Counter({tabextract.PROV_GLYPHS_DEGRADED: 1})
    spacing_only = collections.Counter({tabextract.PROV_SPACING: 5})
    clean = tabextract.conformance._BarConformance(0, 0, 0, 20)
    some = tabextract.conformance._BarConformance(0, 2, 2, 20)
    many = tabextract.conformance._BarConformance(0, 10, 10, 20)

    def label(counts, conformance):
        return tabextract.report._rhythm_report(counts, {}, conformance)[1].split(" - ")[0]

    assert label(glyphs, clean) == "high"
    assert label(glyphs, some) == "medium"
    assert label(glyphs, many) == "low overall"
    # provenance already below "high": clean arithmetic cannot lift it
    assert label(mixed, clean) == "mixed"
    assert label(mixed, some) == "mixed", "a tie keeps the word that says why"
    assert label(mixed, many) == "low overall"
    assert label(degraded, clean) == "medium"
    assert label(degraded, some) == "medium"
    assert label(spacing_only, clean) == "low"
    assert label(spacing_only, some) == "low"
    assert label(spacing_only, many) == "low overall"


def test_relabel_leaves_an_unranked_head_untouched():
    """A head `_CONFIDENCE_RANK` doesn't know (the manual override's "n/a") passes
    through unchanged rather than being ranked as "high" and demoted."""
    passed_through = tabextract.wording._relabel("n/a - caller supplied", "medium")
    assert passed_through == "n/a - caller supplied", passed_through

    # A reason is still appended.
    with_reason = tabextract.wording._relabel(
        "n/a - caller supplied", "medium", "1 printed meter(s) were refused")
    assert with_reason == "n/a - caller supplied; 1 printed meter(s) were refused", with_reason

    assert tabextract.wording._relabel("high - decoded from glyphs", "medium") == (
        "medium - decoded from glyphs")


def test_a_spacing_derived_score_can_never_present_as_fully_read():
    """One spacing-derived staff caps the score below "high", however many glyph
    staves there are and however cleanly the bars add up."""
    clean = tabextract.conformance._BarConformance(0, 0, 0, 100)
    for glyph_staves in (1, 10, 100):
        counts = collections.Counter({tabextract.PROV_GLYPHS: glyph_staves,
                                      tabextract.PROV_SPACING: 1})
        warnings, confidence = tabextract.report._rhythm_report(counts, {}, clean)
        assert not confidence.startswith("high"), confidence
        assert any("rougher estimate from note spacing" in w for w in warnings), (
            "and it is said in prose too, because a field on its own reaches nobody")


def test_bars_nothing_was_read_from_are_counted_and_named():
    """Bars of rests nothing was read from are counted and named apart from defective
    ones: they pass Rule 8, but they weren't read."""
    counts = collections.Counter({tabextract.PROV_GLYPHS: 1})
    warnings, confidence = tabextract.report._rhythm_report(
        counts, {}, tabextract.conformance._BarConformance(0, 0, 0, 40), tuple(range(1, 41)))
    unread = [w for w in warnings if "hold nothing that was read" in w]
    assert len(unread) == 1, warnings
    assert "40 of 40 bar(s)" in unread[0]
    assert "The bars are: 1, 2," in unread[0]
    assert confidence.startswith("low overall"), confidence
    assert "hold nothing that was read from the score (40)" in confidence

    # Below the threshold they still cost "high" (#114).
    warnings, confidence = tabextract.report._rhythm_report(
        counts, {}, tabextract.conformance._BarConformance(0, 0, 0, 40), (7, 9))
    assert any("2 of 40 bar(s) hold nothing" in w for w in warnings), warnings
    assert confidence.startswith("medium"), confidence
    assert "(2)" in confidence, confidence

    # A bar both defective and unread counts once.
    _w, both = tabextract.report._rhythm_report(
        counts, {}, tabextract.conformance._BarConformance(0, 4, 4, 4, 0, (), 0.0, (1, 2, 3, 4)),
        (1, 2, 3, 4))
    assert "4 of 4 bar(s) either" in both, both


def _onsets_by_voice(parsed):
    """{voice index: [(start, duration, is_rest), ...]} from an --onsets load."""
    out = collections.defaultdict(list)
    for _bar, voice, start, duration, is_rest in parsed["onsets"]:
        out[voice].append((start, duration, is_rest))
    for beats in out.values():
        beats.sort()
    return dict(out)


@pytest.mark.parametrize("where", ["leading", "trailing", "middle"])
def test_the_renderer_puts_a_note_after_inferred_silence_where_a_rest_would(where):
    """alphaTab places notes after a `<forward>` exactly where it would after a rest
    (Rule 14); compared against the rest version to stay independent of its units."""
    note, silence = (4, 0, [(1, 5)]), (2, 0, None)
    shapes = {
        "leading": [silence, note],
        "trailing": [note, silence],
        "middle": [(4, 0, [(1, 5)]), (4, 0, None), (4, 0, [(1, 7)])],
    }

    def build(marked):
        def fill(beat):
            code, dots, notes = beat
            if notes is not None:
                return beat
            return (code, dots, musicxml.inferred_rest() if marked else [])
        upper = [fill(b) for b in shapes[where]]
        lower = [(4, 0, [(6, 0)]), (4, 0, [(6, 2)]), (4, 0, [(6, 3)])]
        return musicxml.build("T", None, tabextract.DEFAULT_TUNING, (3, 4),
                              [([upper, lower], (3, 4))])

    inferred = _load_musicxml_with_alphatab(build(True), onsets=True)
    engraved = _load_musicxml_with_alphatab(build(False), onsets=True)

    assert "<forward>" in build(True), "the inferred version really does write one"
    assert "<forward>" not in build(False)

    def sounding(parsed):
        return {v: [b for b in beats if not b[2]]
                for v, beats in _onsets_by_voice(parsed).items()}

    assert sounding(inferred) == sounding(engraved), (
        f"a {where} <forward> did not hold the position a rest holds - every note "
        "after it moved")

    if where == "trailing":
        # A trailing forward may be dropped: the voice ends there and no note moves.
        assert _onsets_by_voice(inferred)[0] != _onsets_by_voice(engraved)[0]
        return

    # The padded voice spans the bar, and a late-entering voice's note isn't first.
    voices = _onsets_by_voice(inferred)
    upper, lower = voices[0], voices[1]

    def end(beats):
        return max(start + duration for start, duration, _rest in beats)

    assert end(upper) == end(lower), "the padded voice does not cover the bar"
    if where == "leading":
        starts = [start for start, _d, is_rest in upper if not is_rest]
        assert starts and min(starts) > upper[0][0], (
            "the late-entering voice sounds on the downbeat - the forward was ignored")


def test_reported_beat_count_matches_what_the_musicxml_holds():
    """`beats` counts the file's beats: a `<forward>` isn't a beat."""
    import xml.etree.ElementTree as ET

    from fermata import musicxml

    measures = [
        # One voice fully read, one padded with inferred silence.
        ([[(4, 0, [(1, 0)]), (4, 0, [(1, 2)]), (4, 0, [(1, 3)])],
          [(4, 0, [(5, 0)]), (2, 0, musicxml.inferred_rest())]], (3, 4)),
        # A chord is one beat (Rule 7); a beat with no writable pitch stays as a rest.
        ([[(4, 0, [(6, 0), (5, 2), (4, 2)]), (4, 0, [(1, 78)]), (4, 0, [(1, 1)])]], (3, 4)),
    ]
    assert musicxml.written_beats(measures) == 7
    root = ET.fromstring(
        musicxml.build("T", None, tabextract.DEFAULT_TUNING, (3, 4), measures))
    holds = len([n for n in root.findall("./part/measure/note") if n.find("chord") is None])
    assert holds == musicxml.written_beats(measures)
    assert len(root.findall("./part/measure/forward")) == 1


def test_reported_beat_count_matches_the_reference_scores_musicxml(score_a_pdf):
    import xml.etree.ElementTree as ET

    result = tabextract.extract(score_a_pdf)
    root = ET.fromstring(result.musicxml)
    holds = len([n for n in root.findall("./part/measure/note") if n.find("chord") is None])
    assert holds == result.beats
    assert len(root.findall("./part/measure/forward")) > 0


def test_reported_note_count_matches_what_the_musicxml_holds():
    """`notes` counts what the file holds, after unwritable notes are dropped."""
    import xml.etree.ElementTree as ET

    from fermata import musicxml

    beats = [[(4, 0, [(1, 78)]), (4, 0, [(1, 0)]), (4, 0, [(1, 2)]), (4, 0, [(1, 3)])]]
    measures = [(beats, (4, 4))]
    extracted = sum(len(n) for v in beats for _c, _d, n in v)
    unwritable = musicxml.unrepresentable_notes(measures, tabextract.DEFAULT_TUNING)
    root = ET.fromstring(
        musicxml.build("T", None, tabextract.DEFAULT_TUNING, (4, 4), measures))
    written = len([n for n in root.findall("./part/measure/note") if n.find("rest") is None])
    assert extracted == 4
    assert unwritable == 1
    assert written == extracted - unwritable


def test_extract_emits_musicxml_holding_every_note(score_a_pdf):
    result = tabextract.extract(score_a_pdf)
    assert result.musicxml is not None
    root = ET.fromstring(result.musicxml)
    assert root.tag == "score-partwise"
    assert len(root.findall("./part/measure")) == result.bars
    pitched = [n for n in root.findall("./part/measure/note") if n.find("rest") is None]
    assert len(pitched) == result.notes


def test_extract_decodes_the_key_signature(score_a_pdf):
    result = tabextract.extract(score_a_pdf)
    assert result.key_signature_source == "glyph-decoded"
    assert -7 <= result.key_fifths <= 7
    assert "high" in result.confidence["key_signature"]


def test_an_impossible_fret_becomes_a_rest_and_the_bar_still_adds_up(tmp_path):
    """A fret past MusicXML's octave range (a misread two-digit span) becomes a rest
    so the file validates and the bar still adds up."""
    import xml.etree.ElementTree as ET

    from fermata import musicxml

    beats = [[(4, 0, [(1, 78)]), (4, 0, [(1, 0)]), (4, 0, [(1, 2)]), (4, 0, [(1, 3)])]]
    measures = [(beats, (4, 4))]
    assert musicxml.unrepresentable_notes(measures, tabextract.DEFAULT_TUNING) == 1
    xml = musicxml.build("T", None, tabextract.DEFAULT_TUNING, (4, 4), measures)
    root = ET.fromstring(xml)
    notes = root.findall("./part/measure/note")
    assert len(notes) == 4
    assert notes[0].find("rest") is not None
    assert notes[0].findtext("duration") == str(musicxml.DIVISIONS)
    for octave in root.findall(".//pitch/octave"):
        assert musicxml.MIN_OCTAVE <= int(octave.text) <= musicxml.MAX_OCTAVE
    total = sum(int(n.findtext("duration")) for n in notes if n.find("chord") is None)
    assert total == 4 * musicxml.DIVISIONS


def test_a_chord_with_one_impossible_fret_keeps_its_other_notes():
    import xml.etree.ElementTree as ET

    from fermata import musicxml

    beats = [[(4, 0, [(1, 78), (3, 2), (5, 0)])]]
    xml = musicxml.build("T", None, tabextract.DEFAULT_TUNING, (4, 4), [(beats, (4, 4))])
    root = ET.fromstring(xml)
    notes = root.findall("./part/measure/note")
    assert len(notes) == 2
    # The surviving notes re-form a chord.
    assert notes[0].find("chord") is None
    assert notes[1].find("chord") is not None
    assert [n.findtext("notations/technical/fret") for n in notes] == ["2", "0"]


def test_reported_conformance_matches_the_emitted_measures(score_a_pdf):
    """The reported Rule 8 counts agree with what a consumer reads from the file."""
    import xml.etree.ElementTree as ET

    result = tabextract.extract(score_a_pdf)
    root = ET.fromstring(result.musicxml)
    assert result.bars_measured == result.bars

    defective = 0
    divisions = int(root.findtext("./part/measure/attributes/divisions"))
    beats = beat_type = None
    for measure in root.findall("./part/measure"):
        time = measure.find("attributes/time")
        if time is not None:
            beats = int(time.findtext("beats"))
            beat_type = int(time.findtext("beat-type"))
        expected = round(divisions * 4 * beats / beat_type)
        sums = {}
        for note in measure.findall("note"):
            if note.find("chord") is not None:
                continue
            voice = note.findtext("voice")
            sums[voice] = sums.get(voice, 0) + int(note.findtext("duration"))
        if any(total != expected for total in sums.values()):
            defective += 1
    assert defective == result.bars_defective
    # A bar can be wrong both ways, so these bound defective rather than sum to it.
    assert result.bars_defective <= result.bars_overfull + result.bars_short
    assert max(result.bars_overfull, result.bars_short) <= result.bars_defective


def test_no_voice_is_written_as_inferred_silence_alone(score_a_pdf):
    """A `<forward>`-only voice would be invisible to consumers counting `<note>` voices."""
    import xml.etree.ElementTree as ET

    result = tabextract.extract(score_a_pdf)
    root = ET.fromstring(result.musicxml)
    forwards = 0
    for measure in root.findall("./part/measure"):
        sounding = {n.findtext("voice") for n in measure.findall("note")}
        for forward in measure.findall("forward"):
            forwards += 1
            assert forward.findtext("voice") in sounding, (
                f"measure {measure.get('number')} writes a voice as silence alone")
    assert forwards > 0, "this score does have inferred silence in it to check"
    assert result.bars_padded > 0


def test_a_bar_wrong_in_both_directions_is_counted_once():
    """Only `defective` may be put over `measured`: overfull + short double-counts.
    No library score is wrong both ways, so this is the only pin."""
    from fermata.tabextract.conformance import _bar_conformance

    over = [(4, 0, None)] * 5
    under = [(4, 0, None)] * 3
    counts = _bar_conformance([([over, under], (4, 4))])

    assert counts.counted == 1
    assert counts.defective == 1, "one bar plays wrong, however many ways it is wrong"
    assert counts.overfull == 1
    assert counts.short == 1
    assert counts.overfull + counts.short > counts.counted, (
        "the sum overstates the music - this is the arithmetic no reader may do"
    )


def test_a_printed_tuning_instruction_is_recognised_without_being_applied():
    """A printed tuning instruction (half step down, capo) is recognised, not applied:
    `tuning`, the MusicXML and pitches are unchanged."""
    from fermata.tabextract import unread_tuning_instructions as found

    for text in [
        "Tune down a half step",
        "tune all strings down 1/2 step",
        "Tuning: 1/2 step down",
        "TUNE DOWN ONE HALF STEP",
        "Lower a half tone",
    ]:
        assert found(text) == ["tune down a half step"], text

    # The number is kept for the message, to check against the page.
    assert found("Capo 2") == ["capo 2"]
    assert found("capo at fret III") == ["capo III"]
    assert found("CAPO 3rd fret") == ["capo 3"]
    assert found("Play with capo") == ["capo"]
    # A capo at a line's end doesn't take a number from the next line.
    assert found("Capo\n7 notes") == ["capo"]

    assert found("Tune down a half step, then Capo 2") == [
        "tune down a half step",
        "capo 2",
    ]

    # "Da capo" is a repeat instruction, not a capo.
    for text in [
        "Da Capo al Fine",
        "da capo",
        "Dal capo",
        "D.C. al Fine",
        "capotasto",
        "a whole step down",
        "Andante",
        "",
    ]:
        assert found(text) == [], text


def test_read_tuning_recognises_named_tunings_by_their_printed_name():
    """Named tunings are recognised by name and returned with the label seen."""
    from fermata.tabextract import read_tuning

    assert read_tuning("Drop D") == (["D2", "A2", "D3", "G3", "B3", "E4"], "Drop D")
    assert read_tuning("DADGAD") == (["D2", "A2", "D3", "G3", "A3", "D4"], "DADGAD")
    assert read_tuning("Tuning: D A D G A D") == (
        ["D2", "A2", "D3", "G3", "A3", "D4"], "DADGAD")
    assert read_tuning("Open G")[1] == "Open G"
    # Nothing recognised is None, never an assumed standard tuning.
    assert read_tuning("just some prose about the piece") is None
    assert read_tuning("") is None


def test_read_tuning_does_not_trip_on_a_tuning_name_that_only_begins_a_word():
    """A tuning name must stand as its own token: a wrong match silently transposes
    the score."""
    from fermata.tabextract import read_tuning

    assert read_tuning("Open Doors (theme)") is None
    assert read_tuning("Drop Ceiling Blues") is None
    assert read_tuning("Open Ground") is None
    assert read_tuning("Teardrop D major study") is None
    assert read_tuning("q = 88  Open D")[1] == "Open D"
    assert read_tuning("Drop C\ntune the sixth string")[1] == "Drop C"


def test_a_named_tuning_beside_an_unread_capo_is_read_low_and_says_why(score_a_pdf):
    """A tuning read from a name is medium, or low and named when the page also
    prints an unread instruction."""
    import fermata.tabextract as tabextract

    result = tabextract.extract(score_a_pdf)
    assert result.extractable
    assert result.tuning_label == "Drop D"
    assert result.tuning_source == tabextract.TUNING_FROM_LABEL
    if result.tuning_unread:
        assert result.confidence["tuning"].startswith("low")
        for instruction in result.tuning_unread:
            assert instruction in result.confidence["tuning"]
    else:
        assert result.confidence["tuning"].startswith("medium")


def test_volta_number_regex_rejects_zero_and_leading_zeros():
    """Ending numbers follow the schema's `[1-9][0-9]*(, ?[1-9][0-9]*)*`: no 0 or
    leading zero."""
    ok = ["1", "2", "1,2", "10", "1, 2", "12,3"]
    bad = ["0", "00", "01", "1,0", "0,1", "10,02"]
    for text in ok:
        assert tabextract.repeats._VOLTA_NUMBER_RE.match(text), text
    for text in bad:
        assert not tabextract.repeats._VOLTA_NUMBER_RE.match(text), text


def test_anchor_mark_case_4_is_reachable():
    """Case 1 only snaps within ANCHOR_MARK_SNAP_SPACES of a bound, so an x far from
    every boundary reaches case 4."""
    bounds = [0.0, 100.0, 200.0, 300.0]
    lo, hi = 0.0, 300.0
    spacing = 10.0  # ANCHOR_MARK_SNAP_SPACES (1.5) * 10 = 15pt tolerance

    assert tabextract.repeats._anchor_mark(100.0, bounds, lo, hi, spacing) == (0, 1)
    assert tabextract.repeats._anchor_mark(112.0, bounds, lo, hi, spacing) == (0, 1)
    # Inside [lo, hi] but 50pt from each boundary: case 4.
    assert tabextract.repeats._anchor_mark(150.0, bounds, lo, hi, spacing) == (None, None)
    # Outside [lo, hi], cases 2 and 3 aren't proximity-gated.
    assert tabextract.repeats._anchor_mark(-500.0, bounds, lo, hi, spacing) == (None, 0)
    assert tabextract.repeats._anchor_mark(800.0, bounds, lo, hi, spacing) == (2, None)


def test_a_thick_stroke_read_as_thin_still_finds_its_repeat_dots(monkeypatch):
    """Repeat dots are searched whatever the stroke's shape: a missing `width` reads
    as 0.0, so a thick repeat stroke can read thin."""
    staff = tabextract.staves._Staff("tab", [50, 60, 70, 80, 90, 100], 50, 350)
    # Width 0.0: a thick stroke whose `width` was missing.
    vseg = [(200.0, 50.0, 100.0, 0.0)]

    class _FakeEvent:
        def __init__(self, xc, yc):
            self.xc = xc
            self.yc = yc

    # A forward-repeat dot pair right of the stroke, REPEAT_DOT_OFFSET_TAB (1.0
    # space, 10pt here) either side of the centre line at 75.
    dot_events = [_FakeEvent(210.0, 65.0), _FakeEvent(210.0, 85.0)]

    def fake_dot_events(page, y0, y1, x0, x1):
        return [e for e in dot_events if y0 <= e.yc <= y1 and x0 <= e.xc <= x1]

    monkeypatch.setattr(glyph_rhythm, "dot_like_glyph_events", fake_dot_events)

    barlines = tabextract.staves._detect_barlines(vseg, staff, page=object())
    assert len(barlines) == 1
    bl = barlines[0]
    assert bl.shape == "t", "the width-loss bug this test targets: a thick stroke reads thin"
    assert bl.repeat == "forward"
    assert bl.repeat_unread is False


def test_a_forward_repeat_with_both_endings_is_read_correctly(score_s_pdf):
    """score_s's hand-checked repeat structure: forward repeat at 1, endings 1 (7-8)
    and 2 (9), double barlines at 10 and 18, final barline at 23."""
    result = tabextract.extract(score_s_pdf)
    assert result.extractable
    assert result.bars == 23
    assert result.bars_unread == 0
    assert result.unread_bars == []

    from test_engraved_fixtures import _barline_structure
    structure = _barline_structure(result.musicxml)
    assert structure[1]["left"] == {"bar_style": "heavy-light", "repeat": "forward"}
    assert structure[7]["left"] == {"ending": ("1", "start")}
    assert structure[8]["right"] == {
        "bar_style": "light-heavy", "ending": ("1", "stop"), "repeat": "backward"}
    assert structure[9]["left"] == {"ending": ("2", "start")}
    assert structure[9]["right"] == {"ending": ("2", "discontinue")}
    assert structure[10]["right"] == {"bar_style": "light-light"}
    assert structure[18]["right"] == {"bar_style": "light-light"}
    assert structure[23]["right"] == {"bar_style": "light-heavy"}
    assert set(structure) == {1, 7, 8, 9, 10, 18, 23}

    # Form marks carry no duration, so no Rule 8 figure moves (#134 Rule 15).
    assert result.repeats_unread == 0
    assert result.endings_unread == 0
    assert result.endings_truncated == 0
    assert result.form_marks_unanchored == 0

    # Playback: 1-8, back to 1, 1-6, ending 2 from 9; then the D.C. at 18, which the
    # importer plays as a plain D.C. (see the next test).
    loaded = _load_musicxml_with_alphatab(result.musicxml, repeats=True)
    expected_order = (
        list(range(1, 9)) + list(range(1, 7)) + list(range(9, 19))
        + list(range(1, 7)) + list(range(9, 24)))
    assert loaded["tickLookup"] == expected_order


def test_a_ds_paired_with_its_drawn_segno_contributes_no_navigation_term(score_s_pdf):
    """score_s's navigation: To Coda after bar 8, D.C. al Coda after 18, coda at 19.
    The D.C. is engraved nearer system 3 but belongs to system 4, the staff below."""
    result = tabextract.extract(score_s_pdf)
    assert result.extractable
    assert result.bars == 23

    from test_engraved_fixtures import _navigation_structure
    assert _navigation_structure(result.musicxml) == {
        8: [("after", "To Coda", {"tocoda": "coda"})],
        18: [("after", "D.C. al Coda", {"dacapo": "yes"})],
        19: [("before", "coda", {"coda": "coda"})],
    }
    # The double barline on bar 18 corroborates the D.C.'s bar.
    from test_engraved_fixtures import _barline_structure
    assert _barline_structure(result.musicxml)[18]["right"] == {
        "bar_style": "light-light"}

    assert result.nav_marks_unanchored == 0
    assert result.nav_marks_unresolved == 0
    assert result.confidence["structure"].startswith("high")

    # A navigation mark carries no duration: phase-1 figures are unchanged.
    assert result.bars_unread == 0
    assert (result.bars_overfull, result.bars_short, result.bars_defective) == (
        1, 11, 12)

    # alphaTab doesn't play that form: after a jump it plays only last endings, so it
    # misses the To Coda ending ending 1. Pinned as measured.
    loaded = _load_musicxml_with_alphatab(result.musicxml, repeats=True)
    assert loaded["tickLookup"] == (
        list(range(1, 9)) + list(range(1, 7)) + list(range(9, 19))
        + list(range(1, 7)) + list(range(9, 24)))


def test_a_volta_bracket_opening_at_a_system_start_is_read(score_t_pdf):
    """A volta opening at a system start, with no barline near it (_anchor_mark case
    2), is read: here ending 2, one bar after ending 1."""
    result = tabextract.extract(score_t_pdf)
    assert result.extractable
    # 17 since #152: the last band prints two systems side by side.
    assert result.bars == 17
    assert result.bars_unread == 0
    assert result.systems_unread == 0

    from test_engraved_fixtures import _barline_structure
    structure = _barline_structure(result.musicxml)
    assert structure[3]["left"] == {"bar_style": "heavy-light", "repeat": "forward"}
    assert structure[10]["left"] == {"ending": ("1", "start")}
    assert structure[10]["right"] == {
        "bar_style": "light-heavy", "ending": ("1", "stop"), "repeat": "backward"}
    assert structure[11]["left"] == {"ending": ("2", "start")}
    assert structure[11]["right"] == {"ending": ("2", "discontinue")}
    # Bars 15 and 17 come from the systems #152 recovered; 17 is the final barline.
    assert set(structure) == {3, 10, 11, 15, 17}
    assert structure[17]["right"] == {"bar_style": "light-heavy"}

    # Form marks carry no duration.
    assert result.endings_unread == 0
    assert result.endings_truncated == 0
    assert result.form_marks_unanchored == 0
    assert result.endings_incomplete == 0

    loaded = _load_musicxml_with_alphatab(result.musicxml, repeats=True)
    # Bars 14-17 play in printed order (#152). The importer reads the D.S. al Coda at
    # 15 as a plain D.S.; the web player honours "al Coda" (2-9, then 16-17).
    expected_order = (
        list(range(1, 11)) + list(range(3, 10)) + list(range(11, 16))
        + list(range(2, 10)) + list(range(11, 18)))
    assert loaded["tickLookup"] == expected_order


def test_a_score_with_ruled_close_side_by_side_systems_reads_them(score_u_pdf):
    """score_u's close side-by-side systems are split into columns, not doubled lines."""
    page = fitz.open(score_u_pdf)[0]
    staves, anomalies = tabextract.staves._detect_staves(page)
    assert anomalies == []
    assert len(staves) == 12

    # The last standard and tab bands each split into a left and right staff.
    by_band = collections.defaultdict(list)
    for s in staves:
        by_band[s.band].append(s)
    standard_bands = [b for b, ss in by_band.items()
                      if all(s.kind == "standard" for s in ss)]
    tab_bands = [b for b, ss in by_band.items()
                 if all(s.kind == "tab" for s in ss)]
    last_std = by_band[max(standard_bands)]
    last_tab = by_band[max(tab_bands)]
    assert [s.kind for s in last_std] == ["standard", "standard"]
    assert [len(s.line_ys) for s in last_std] == [5, 5]
    assert [s.kind for s in last_tab] == ["tab", "tab"]
    assert [len(s.line_ys) for s in last_tab] == [6, 6]
    # Two systems, not a doubled line: the left ends before the right begins.
    left_std, right_std = sorted(last_std, key=lambda s: s.x0)
    assert left_std.x1 < right_std.x0

    result = tabextract.extract(score_u_pdf)
    assert result.extractable
    assert result.bars == 20
    assert result.systems_unread == 0


def test_an_incomplete_ending_run_alone_downgrades_structure_confidence(score_v_pdf):
    """`endings_incomplete` alone (a "2." with no "1.") downgrades structure
    confidence; every other term is zero here."""
    result = tabextract.extract(score_v_pdf)
    assert result.extractable
    assert result.endings_incomplete == 1
    assert result.repeats_unread == 0
    assert result.endings_unread == 0
    assert result.endings_truncated == 0
    assert result.form_marks_unanchored == 0
    assert result.nav_marks_unresolved == 0
    assert result.nav_marks_unanchored == 0
    assert result.confidence["structure"].startswith("medium"), result.confidence["structure"]
    assert "1 repeat/volta/navigation mark(s)" in result.confidence["structure"]


def test_a_ds_resolves_to_the_segno_the_page_draws(
        score_v_pdf):
    """A D.S. resolves to the segno the page draws (Maestro glyph ID 4). The SMuFL
    fixture reaches segnos by codepoint, so it can't cover this."""
    result = tabextract.extract(score_v_pdf)
    assert result.extractable
    from test_engraved_fixtures import _navigation_structure
    assert _navigation_structure(result.musicxml) == {
        4: [("before", "segno", {"segno": "segno"})],
        11: [("after", "D.S.", {"dalsegno": "segno"})],
    }
    assert result.nav_marks_unresolved == 0


def test_two_segnos_and_their_ds_jumps_are_numbered_by_the_printed_digit(
        score_w_pdf):
    """Numbered segnos get their own ids, so "D.S. 1" and "D.S. 2" land on theirs.
    The number comes from the music-font digit: the text layer's copy is offset by one."""
    result = tabextract.extract(score_w_pdf)
    assert result.extractable
    from test_engraved_fixtures import _navigation_structure
    assert _navigation_structure(result.musicxml) == {
        16: [("before", "segno", {"segno": "segno1"})],
        32: [("before", "segno", {"segno": "segno2"})],
        40: [("after", "To Coda 1", {"tocoda": "coda1"})],
        45: [("after", "To Coda 2", {"tocoda": "coda2"})],
        54: [("after", "D.S. 1", {"dalsegno": "segno1"})],
        55: [("before", "coda", {"coda": "coda1"}),
             ("after", "D.S. 2", {"dalsegno": "segno2"})],
        56: [("before", "coda", {"coda": "coda2"})],
    }
    assert result.nav_marks_unresolved == 0


def test_segnos_are_numbered_by_the_printed_digit_not_reading_order(
        score_x_pdf):
    """Segno ids come from the printed digit, not reading order: here "2" is above "1"."""
    result = tabextract.extract(score_x_pdf)
    assert result.extractable
    from test_engraved_fixtures import _navigation_structure
    structure = _navigation_structure(result.musicxml)
    assert structure[2] == [("before", "segno", {"segno": "segno2"})]
    assert structure[10] == [("before", "segno", {"segno": "segno1"})]
    assert structure[35] == [("after", "D.S. 2 al Coda", {"dalsegno": "segno2"})]
    assert structure[51] == [("after", "D.S. 1", {"dalsegno": "segno1"})]
    assert structure[2][0][2]["segno"] == "segno2"
    assert result.nav_marks_unresolved == 0


def test_codas_are_numbered_from_the_sign_digit_and_a_two_target_to_coda_is_disclosed(
        score_y_pdf):
    """Codas numbered by a music-font digit read as coda1/coda2; a "To Coda 1 & 2"
    can't be one `tocoda` id, so it is written as words and disclosed."""
    result = tabextract.extract(score_y_pdf)
    assert result.extractable
    from test_engraved_fixtures import _navigation_structure
    structure = _navigation_structure(result.musicxml)
    assert structure[19] == [("before", "coda", {"coda": "coda1"})]
    assert structure[27] == [("before", "coda", {"coda": "coda2"})]
    assert structure[11] == [("before", "segno", {"segno": "segno"})]
    assert structure[26] == [("after", "D.S.", {"dalsegno": "segno"})]
    assert structure[10] == [("after", "To Coda 1 & 2", None)]
    assert result.nav_marks_unresolved == 1
    assert result.nav_marks_unresolved_bars == [10]


def test_two_thick_strokes_with_no_readable_dots_emit_heavy_heavy_not_nothing(
        score_z_pdf):
    """Two thick strokes with no dots found still write heavy-heavy on both sides,
    with the repeat disclosed as unread."""
    result = tabextract.extract(score_z_pdf)
    assert result.extractable
    assert result.repeats_unread == 1
    assert result.repeats_unread_bars == [8]

    from test_engraved_fixtures import _barline_structure
    structure = _barline_structure(result.musicxml)
    assert structure[8]["right"] == {"bar_style": "heavy-heavy"}
    assert structure[9]["left"] == {"bar_style": "heavy-heavy"}
    assert "repeat" not in structure[8]["right"]
    assert "repeat" not in structure[9]["left"]

    assert any(
        "dots next to a barline group but the dots could not be resolved" in w
        and "8" in w
        for w in result.warnings
    )
    assert result.confidence["structure"].startswith("medium")


def _nav(text):
    """The single navigation mark `text` reads as, or None."""
    marks = tabextract.navigation._nav_text_marks([(text, 0.0, 0.0, 10.0, 5.0)])
    assert len(marks) <= 1, f"{text!r} read as {len(marks)} marks"
    return marks[0] if marks else None


@pytest.mark.parametrize("text,kind,back_to,until,number", [
    ("D.C. al Coda", "jump", "start", "coda", None),
    ("D.S. al Coda", "jump", "segno", "coda", None),
    ("D.C. al Fine", "jump", "start", "fine", None),
    ("D.S. al Fine", "jump", "segno", "fine", None),
    ("D.C.", "jump", "start", None, None),
    ("D. S.", "jump", "segno", None, None),
    ("D.S. 2", "jump", "segno", None, 2),
    ("Da Capo al Fine", "jump", "start", "fine", None),
    ("Dal Segno", "jump", "segno", None, None),
    ("To Coda", "tocoda", None, None, None),
    ("To Coda 2", "tocoda", None, None, 2),
    ("Coda", "coda", None, None, None),
    ("Coda 1", "coda", None, None, 1),
    # Finale puts the sign in the system's bar-number text line, so it reads like
    # this once the sign's private-use codepoint is stripped.
    ("41 Coda", "coda", None, None, None),
    ("55 Coda 1", "coda", None, None, 1),
    ("Fine", "fine", None, None, None),
])
def test_a_navigation_phrase_is_read_as_the_instruction_it_prints(
        text, kind, back_to, until, number):
    """`back_to` is where the jump goes and `until` where it stops: MusicXML carries
    them on different elements."""
    mark = _nav(text)
    assert mark is not None, f"{text!r} was not read as a navigation mark"
    assert (mark.kind, mark.back_to, mark.until, mark.number) == (
        kind, back_to, until, number)


@pytest.mark.parametrize("text", [
    # A phrase that CONTAINS a mark's own words must not be read as one.
    "Fine = Finish, end of the piece",   # a method book's legend
    "define",
    "Fingering",
    "Andante",
    "capo 2",
    # "Coda" alone is a mark; "Coda" inside a longer phrase is not, and the
    # longer phrases are read as themselves (asserted above), not twice.
    "the coda section repeats",
])
def test_prose_that_merely_contains_a_marks_words_is_not_a_mark(text):
    assert _nav(text) is None, f"{text!r} was read as a navigation mark"


@pytest.mark.parametrize("text", [
    # Library text lines, verbatim. The first four are performance prose about a jump.
    "repeat after D.C.",
    "after D.S. repeat this",
    "on return D.S.",
    "To Coda after repeat",
    # Performance notes naming a D.S. and which repeat to take.
    "D.S. 1: use second repeat",
    "D.S. 2: use first repeat to Coda",
    # Method-book definitions; one is printed with an "fi" ligature, a different string.
    "D.C. al Fine = Return to the beginning of the piece and play to the fine.",
    "D.C. al Fine = Return to the beginning of the piece and play to the ﬁne.",
    "D.C. al Fine - Return to beginning and play until the Fine.",
    "Da Capo al Fine - Return to the beginning and play until the Fine at the "
    "final barline.",
    "Students should observe the legato use of 3 on A when E occurs before or "
    "after, especially at the D.C. al Fine.",
])
def test_a_line_that_only_contains_a_jump_phrase_is_prose_not_a_jump(text):
    """The jump and "To Coda" patterns are anchored to the whole line. These are every
    prose line in the library either pattern matched."""
    assert _nav(text) is None, f"{text!r} was read as a navigation mark"


@pytest.mark.parametrize("text,number", [
    ("D.S. al Coda 1", None),      # the coda's number, after the phrase
    ("D.C. al Coda 2", None),
    ("D.S. 1 al Coda 1", 1),       # the D.S.'s own number, before it
    ("D.S. 2 al Coda", 2),
    ("D.C. al Coda x2", None),     # "play it twice"
    ("D.S. al Coda x2", None),
    ("D.C. al Fine.", None),       # a closing full stop
    ("To Coda 1 & 2", None),
])
def test_the_tails_the_library_prints_after_a_jump_still_read(text, number):
    """Real marks with a tail after the phrase (library lines verbatim) still read."""
    mark = _nav(text)
    assert mark is not None, f"{text!r} was not read as a navigation mark"
    assert mark.number == number


def test_a_numbered_to_coda_list_is_read_without_a_number_rather_than_wrongly():
    """"To Coda 1, 2" names two codas, which one `tocoda` id can't, so it reads with
    no number rather than taking the first."""
    mark = _nav("To Coda 1, 2")
    assert mark is not None
    assert (mark.kind, mark.number) == ("tocoda", None)


def test_a_coda_label_gives_its_number_to_the_sign_it_labels_not_a_mark_of_its_own(
        monkeypatch):
    """A Maestro line holding the bar number, coda sign, "Coda" and its number is one
    mark: the sign gives the position, the label the number."""
    sign = tabextract.navigation._NavMark("coda", "", 392.3, 609.3, 402.2, 629.8)
    monkeypatch.setattr(glyph_rhythm, "navigation_glyph_events",
                        lambda page: [_FakeGlyph(sign)])
    monkeypatch.setattr(glyph_rhythm, "navigation_digit_events",
                        lambda page: [])
    monkeypatch.setattr(tabextract.navigation, "_text_lines", lambda page: [
        # Bar number, sign and label in one line; the sign's box is inside it.
        ("55 Coda 1", 360.0, 610.1, 432.6, 623.3),
    ])
    marks = tabextract.navigation._read_navigation_marks(object())
    assert len(marks) == 1
    assert (marks[0].kind, marks[0].number) == ("coda", 1)
    assert marks[0].x0 == sign.x0, "the sign's position, not the line's"


def test_the_sign_printed_inside_a_to_coda_is_that_instructions_glyph_not_a_coda(
        monkeypatch):
    """A coda glyph inside a "To Coda" line is that instruction's sign, not a coda
    head (score_ag's boxes, to scale)."""
    sign = tabextract.navigation._NavMark("coda", "", 244.29, 345.18, 254.17, 365.68)
    monkeypatch.setattr(glyph_rhythm, "navigation_glyph_events",
                        lambda page: [_FakeGlyph(sign)])
    monkeypatch.setattr(glyph_rhythm, "navigation_digit_events",
                        lambda page: [])
    monkeypatch.setattr(tabextract.navigation, "_text_lines", lambda page: [
        ("To Coda", 197.1, 327.58, 254.17, 377.51),
    ])
    marks = tabextract.navigation._read_navigation_marks(object())
    assert [m.kind for m in marks] == ["tocoda"]


def test_a_coda_sign_beside_a_to_coda_rather_than_inside_it_is_still_a_coda(
        monkeypatch):
    """A coda sign clear of the "To Coda" box is still a coda: containment is the rule."""
    sign = tabextract.navigation._NavMark("coda", "", 417.9, 616.59, 427.78, 637.09)
    monkeypatch.setattr(glyph_rhythm, "navigation_glyph_events",
                        lambda page: [_FakeGlyph(sign)])
    monkeypatch.setattr(glyph_rhythm, "navigation_digit_events",
                        lambda page: [])
    monkeypatch.setattr(tabextract.navigation, "_text_lines", lambda page: [
        ("To Coda", 197.1, 327.58, 254.17, 377.51),
    ])
    marks = tabextract.navigation._read_navigation_marks(object())
    assert sorted(m.kind for m in marks) == ["coda", "tocoda"]


class _FakeGlyph:
    """Just enough of a glyph event for _read_navigation_marks."""

    def __init__(self, mark):
        self.category = mark.kind
        self.x0, self.y0, self.x1, self.y1 = mark.x0, mark.y0, mark.x1, mark.y1


class _FakeDigit:
    """A music-font digit glyph event, for the sign-number fold."""

    def __init__(self, category, x0, y0, x1, y1):
        self.category = category
        self.x0, self.y0, self.x1, self.y1 = x0, y0, x1, y1


def test_a_coda_label_with_no_sign_near_it_is_still_a_coda(monkeypatch):
    """The word "Coda" alone is enough (one library file draws the sign in an
    unrecognised font)."""
    monkeypatch.setattr(glyph_rhythm, "navigation_glyph_events",
                        lambda page: [])
    monkeypatch.setattr(glyph_rhythm, "navigation_digit_events",
                        lambda page: [])
    monkeypatch.setattr(tabextract.navigation, "_text_lines", lambda page: [
        ("Coda", 76.0, 610.0, 104.0, 623.0),
    ])
    marks = tabextract.navigation._read_navigation_marks(object())
    assert [(m.kind, m.x0) for m in marks] == [("coda", 76.0)]


def test_a_jump_and_a_sign_are_anchored_by_different_ends_of_their_own_text():
    """A sign anchors by its left edge's bar; an instruction to the bar its nearest
    boundary closes, so Finale's right-aligned and MuseScore's left-aligned agree."""
    bounds = [0.0, 100.0, 200.0, 300.0, 400.0]
    spacing = 5.0

    def bar_of(mark):
        anchored, refused = tabextract.navigation._apply_nav_marks(
            [mark], bounds, 1, spacing)
        assert not refused, f"{mark!r} was refused, not anchored"
        return anchored[0][0]

    # Finale: right-aligned, ending at bar 2's closing barline.
    right_aligned = tabextract.navigation._NavMark("jump", "D.C. al Coda", 150.0, 0, 199.0, 5)
    assert bar_of(right_aligned) == 2
    # MuseScore: left-aligned at the same barline. Same bar.
    left_aligned = tabextract.navigation._NavMark("jump", "D.C. al Coda", 201.0, 0, 250.0, 5)
    assert bar_of(left_aligned) == 2
    # A sign opens the bar it sits in, unsnapped (score_s's sits 34.8pt into its bar).
    sign = tabextract.navigation._NavMark("coda", "", 201.0, 0, 215.0, 5)
    assert bar_of(sign) == 3
    # An instruction aligned to nothing takes its left edge's bar.
    adrift = tabextract.navigation._NavMark("jump", "D.C.", 240.0, 0, 260.0, 5)
    assert bar_of(adrift) == 3
    # A right-aligned instruction overhanging the last barline still anchors.
    overhanging = tabextract.navigation._NavMark("jump", "D.C.", 380.0, 0, 440.0, 5)
    assert bar_of(overhanging) == 4


def test_a_mark_drawn_entirely_outside_the_staff_is_refused_not_clamped():
    """A mark past either end of the bar grid is refused (nav_marks_unanchored), not
    clamped: a missed right-hand coda system would put its sign on the D.C.'s bar."""
    bounds = [0.0, 100.0, 200.0, 300.0, 400.0]
    spacing = 5.0
    # score_aa's geometry: 7.5 spaces past the staff end; nothing in the library sits
    # closer than 3.42, so no borderline with the overhang above.
    past_the_end = tabextract.navigation._NavMark("coda", "", 437.5, 0, 447.4, 5)
    anchored, refused = tabextract.navigation._apply_nav_marks(
        [past_the_end], bounds, 1, spacing)
    assert anchored == []
    assert refused == [past_the_end]
    before = tabextract.navigation._NavMark("coda", "", -20.0, 0, -8.0, 5)
    anchored, refused = tabextract.navigation._apply_nav_marks([before], bounds, 1, spacing)
    assert anchored == []
    assert refused == [before]


def _page_with_rules(rules, width=612.0, height=792.0):
    """A one-page PDF with exactly the horizontal rules given, as (y, x0, x1).
    Engraved fixtures can't produce side-by-side systems."""
    import pymupdf as fitz

    doc = fitz.open()
    page = doc.new_page(width=width, height=height)
    shape = page.new_shape()
    for y, x0, x1 in rules:
        shape.draw_line(fitz.Point(x0, y), fitz.Point(x1, y))
    shape.finish(width=0.5)
    shape.commit()
    return doc


def _staff_rules(top, x0, x1, lines, spacing):
    return [(top + i * spacing, x0, x1) for i in range(lines)]


def test_two_systems_on_one_band_split_into_two_staves_when_interleaved():
    """Two tab staves ruled 1.7pt apart, interleaved into one 12-line cluster, split
    into two (score_ad and score_ae, to scale)."""
    doc = _page_with_rules(
        _staff_rules(300.0, 54.0, 341.7, 6, 7.7)
        + _staff_rules(301.7, 378.2, 575.9, 6, 7.7))
    with doc:
        staves, anomalies = tabextract.staves._detect_staves(doc[0])

    assert anomalies == [], "no 12-line group survives the split"
    assert [(s.kind, round(s.x0, 1), round(s.x1, 1)) for s in staves] == [
        ("tab", 54.0, 341.7), ("tab", 378.2, 575.9)]
    assert len({s.band for s in staves}) == 1
    assert [s.reading_order for s in staves] == sorted(s.reading_order for s in staves)


def test_two_systems_ruled_at_the_same_y_are_not_one_full_width_staff():
    """One full-width record would invent a bar boundary in the gap (score_ad, score_ag)."""
    doc = _page_with_rules(
        _staff_rules(300.0, 54.0, 341.7, 5, 5.1)
        + _staff_rules(300.0, 378.2, 575.9, 5, 5.1))
    with doc:
        staves, anomalies = tabextract.staves._detect_staves(doc[0])

    assert anomalies == []
    assert [(s.kind, round(s.x0, 1), round(s.x1, 1)) for s in staves] == [
        ("standard", 54.0, 341.7), ("standard", 378.2, 575.9)]
    assert not any(s.x0 < 100 and s.x1 > 500 for s in staves), (
        "no staff may span the gap between the two systems")


def test_a_short_system_is_read_but_a_tight_ornament_is_not():
    """Half-width systems are read, but a title ornament's rows, ruled 1.2-2.6pt
    apart (no staff is closer than 5.1), are refused by spacing."""
    ornament = [(100.0, 200.0, 320.0), (102.5, 200.0, 320.0),
                (103.8, 200.0, 320.0), (106.4, 200.0, 320.0),
                (107.6, 200.0, 320.0)]
    doc = _page_with_rules(
        ornament
        + _staff_rules(300.0, 54.0, 450.8, 6, 7.7)
        + _staff_rules(300.0, 486.5, 575.9, 6, 7.7))
    with doc:
        staves, anomalies = tabextract.staves._detect_staves(doc[0])

    assert [(s.kind, round(s.x0, 1), round(s.x1, 1)) for s in staves] == [
        ("tab", 54.0, 450.8), ("tab", 486.5, 575.9)]
    assert all(a["line_count"] < 5 for a in anomalies), anomalies
    assert not any(round(s.x0, 1) == 200.0 for s in staves)


def test_rows_packed_tighter_than_a_staff_are_not_staff_lines():
    """STAFF_LINE_MIN_SPACING, both sides: a notation staff and the tab below share an
    x extent, so one 40pt gap among 5pt gaps must pass."""
    assert tabextract.staves._rows_are_staff_spaced([100.0, 105.1, 110.2, 115.3, 120.4])
    assert tabextract.staves._rows_are_staff_spaced([100.0, 107.7, 115.4, 155.0, 162.7])
    assert not tabextract.staves._rows_are_staff_spaced(
        [100.0, 102.5, 103.8, 106.4, 107.6])
    assert not tabextract.staves._rows_are_staff_spaced([100.0, 105.1, 106.3, 111.4])


def test_a_right_hand_coda_system_is_read_in_its_printed_order(
        score_aa_pdf, score_ab_pdf, score_ad_pdf, score_ae_pdf):
    """Right-hand coda systems on four library pages are read in printed order. On
    score_aa the coda system is ruled 0.3pt higher, so `top` order would be wrong."""
    from test_engraved_fixtures import _navigation_structure

    score_aa = tabextract.extract(score_aa_pdf)
    assert score_aa.extractable
    assert score_aa.bars == 18, "the page prints 18 bars"
    assert _navigation_structure(score_aa.musicxml) == {
        1: [("before", "segno", {"segno": "segno"})],
        8: [("after", "To Coda", {"tocoda": "coda"})],
        17: [("after", "D.S. al Coda", {"dalsegno": "segno"})],
        18: [("before", "coda", {"coda": "coda"})],
    }
    # The jump and the coda land on different bars.
    assert score_aa.nav_marks_unanchored == 0
    assert score_aa.nav_marks_unresolved_bars == []
    assert score_aa.systems_unread == 0

    score_ab = tabextract.extract(score_ab_pdf)
    assert score_ab.extractable
    assert score_ab.bars == 37, "the page prints 37 bars"
    assert _navigation_structure(score_ab.musicxml) == {
        19: [("after", "To Coda", {"tocoda": "coda"})],
        36: [("after", "D.C. al Coda", {"dacapo": "yes"})],
        37: [("before", "coda", {"coda": "coda"})],
    }
    assert score_ab.nav_marks_unanchored == 0
    assert score_ab.nav_marks_unresolved_bars == []
    assert score_ab.systems_unread == 0

    # The 12-line route; its two notation staves are ruled at the same y.
    score_ad = tabextract.extract(score_ad_pdf)
    assert score_ad.extractable
    assert score_ad.bars == 35, "the page prints 35 bars"
    assert _navigation_structure(score_ad.musicxml) == {
        14: [("after", "To Coda", {"tocoda": "coda"})],
        33: [("after", "D.C. al Coda", {"dacapo": "yes"})],
        34: [("before", "coda", {"coda": "coda"})],
    }
    assert score_ad.nav_marks_unanchored == 0
    assert score_ad.systems_unread == 0

    # A 10-line notation pair and a 12-line tab pair on one band (#153).
    score_ae = tabextract.extract(score_ae_pdf)
    assert score_ae.extractable
    assert score_ae.bars == 58, "the page prints 58 bars"
    assert _navigation_structure(score_ae.musicxml) == {
        16: [("after", "To Coda", {"tocoda": "coda"})],
        56: [("after", "D.C. al Coda", {"dacapo": "yes"})],
        57: [("before", "coda", {"coda": "coda"})],
    }
    assert score_ae.nav_marks_unanchored == 0
    assert score_ae.systems_unread == 0


def test_the_two_systems_on_one_band_are_separate_staves(
        score_ad_pdf, score_aa_pdf):
    """score_ad's last band splits into two tab and two notation staves; score_aa's
    higher right-hand system still reads second."""
    import pymupdf as fitz

    with fitz.open(score_ad_pdf) as doc:
        staves, anomalies = tabextract.staves._detect_staves(doc[1])
    assert anomalies == [], "no 12-line group is left to discard"
    last = [s for s in staves if s.band == max(t.band for t in staves)]
    assert [(s.kind, round(s.x0, 1), round(s.x1, 1)) for s in last] == [
        ("tab", 54.0, 341.7), ("tab", 378.2, 575.9)]
    # The notation band above is two staves too.
    stds = [s for s in staves if s.kind == "standard" and s.top > 600]
    assert [(round(s.x0, 1), round(s.x1, 1)) for s in stds] == [
        (54.0, 341.7), (378.2, 575.9)]

    with fitz.open(score_aa_pdf) as doc:
        staves, anomalies = tabextract.staves._detect_staves(doc[0])
    assert anomalies == []
    band = max(s.band for s in staves)
    last = [s for s in staves if s.band == band]
    assert [(round(s.top, 1), round(s.x0, 1)) for s in last] == [
        (684.2, 54.0), (683.9, 441.2)]
    # The right-hand system is higher, yet reading order comes back left to right.
    assert last[1].top < last[0].top
    assert [s.reading_order for s in last] == sorted(s.reading_order for s in last)


def test_performance_prose_naming_a_jump_writes_no_jump(score_k_pdf):
    """score_k's player note "repeat after D.C." writes no jump; its real bare D.C.
    on the last bar still reads."""
    result = tabextract.extract(score_k_pdf)
    assert result.extractable
    from test_engraved_fixtures import _navigation_structure
    assert _navigation_structure(result.musicxml) == {
        42: [("after", "D.C.", {"dacapo": "yes"})],
    }
    assert result.nav_marks_unresolved == 0
    assert result.nav_marks_unanchored == 0


def test_the_sign_inside_a_to_coda_does_not_become_the_coda_it_points_at(
        score_ag_pdf):
    """score_ag's "To Coda (sign)" at bar 12 doesn't become a coda head; the real
    coda is bar 24, a one-bar system beside 22-23."""
    result = tabextract.extract(score_ag_pdf)
    assert result.extractable
    assert result.bars == 24, "the page prints 24 bars"
    from test_engraved_fixtures import _navigation_structure
    assert _navigation_structure(result.musicxml) == {
        12: [("after", "To Coda", {"tocoda": "coda"})],
        23: [("after", "D.C. al Coda", {"dacapo": "yes"})],
        24: [("before", "coda", {"coda": "coda"})],
    }
    assert result.musicxml.count("<coda />") == 1
    assert result.nav_marks_unresolved == 0
    assert result.nav_marks_unanchored == 0


def _score_s_page_staves():
    """Systems 3-5 of score_s's page, at the coordinates the staff detector reports."""
    def staff(kind, top, spacing, lines):
        return tabextract.staves._Staff(
            kind, [top + i * spacing for i in range(lines)], 41.2, 575.9)

    return {
        "s3_std": staff("standard", 361.5, 5.12, 5),
        "s3_tab": staff("tab", 427.1, 7.68, 6),     # bottom 465.5
        "s4_std": staff("standard", 515.5, 5.12, 5),
        "s4_tab": staff("tab", 576.1, 7.68, 6),     # bottom 614.5
        "s5_std": staff("standard", 658.5, 5.12, 5),
        "s5_tab": staff("tab", 721.7, 7.70, 6),
    }


def _assign_on(staves_by_name, mark):
    staves = list(staves_by_name.values())
    tab_for_top = {}
    for name, s in staves_by_name.items():
        if name.endswith("_std"):
            tab_for_top[id(s)] = staves_by_name[name.replace("_std", "_tab")]
        else:
            tab_for_top[id(s)] = s
    buckets, unowned = tabextract.navigation._assign_nav_marks([mark], staves, tab_for_top)
    if unowned:
        return None
    owner_id = next(iter(buckets))
    return next(n for n, s in staves_by_name.items() if id(s) == owner_id)


def test_a_navigation_mark_belongs_to_the_nearest_staff_below_it():
    """Even when nearer the previous system's tab staff (score_s's D.C. and coda
    sign); nearest by distance would leave four bars unplayed."""
    staves = _score_s_page_staves()

    dc = tabextract.navigation._NavMark("jump", "D.C. al Coda", 508.9, 472.4, 575.6, 485.6)
    assert _assign_on(staves, dc) == "s4_tab"

    coda = tabextract.navigation._NavMark("coda", "", 76.0, 621.9, 85.9, 642.4)
    assert _assign_on(staves, coda) == "s5_tab"

    # A case where both readings agree.
    two = {"s3_std": staves["s3_std"], "s3_tab": staves["s3_tab"],
           "s4_std": staves["s4_std"], "s4_tab": staves["s4_tab"]}
    to_coda = tabextract.navigation._NavMark("tocoda", "To Coda", 340.4, 480.8, 384.6, 494.1)
    assert _assign_on(two, to_coda) == "s4_tab"


def test_a_navigation_mark_between_a_systems_two_staves_belongs_to_that_system():
    """A mark between a system's notation and tab staves belongs to that system
    (`tab_for_top` maps the tab to itself)."""
    staves = _score_s_page_staves()
    between = tabextract.navigation._NavMark("fine", "Fine", 340.0, 400.0, 360.0, 410.0)
    assert _assign_on(staves, between) == "s3_tab"


def test_a_navigation_mark_too_far_from_any_staff_is_page_furniture():
    """NAV_BAND_SPACES is 12 of the staff's spaces (61pt here) against a library worst
    case of 10.87; a phrase farther off is page furniture."""
    staves = _score_s_page_staves()
    high = tabextract.navigation._NavMark("fine", "Fine", 340.0, 280.0, 360.0, 290.0)
    assert _assign_on(staves, high) is None


def test_a_navigation_mark_below_the_last_staff_belongs_to_the_staff_above_it():
    """A closing instruction below the last staff; nothing follows to be confused with."""
    staves = _score_s_page_staves()
    below = tabextract.navigation._NavMark("jump", "D.C.", 500.0, 775.0, 560.0, 785.0)
    assert _assign_on(staves, below) == "s5_tab"


def test_a_navigation_mark_on_a_staff_with_no_bar_grid_is_disclosed():
    """A notation staff with no detected tab partner has no bars, so a mark there is
    disclosed rather than pushed onto a neighbour's bars."""
    def staff(kind, top, spacing, lines):
        return tabextract.staves._Staff(
            kind, [top + i * spacing for i in range(lines)], 40.0, 570.0)

    orphan_std = staff("standard", 220.0, 5.0, 5)
    mark = tabextract.navigation._NavMark("coda", "", 80.0, 200.0, 92.0, 210.0)
    buckets, unowned = tabextract.navigation._assign_nav_marks([mark], [orphan_std], {})
    assert buckets == {}
    assert unowned == [mark]


def test_a_d_s_with_no_segno_is_written_as_words_with_no_jump_and_disclosed():
    """A D.S. whose segno isn't drawn is written as words with no jump and counted:
    a `<sound dalsegno=>` with no segno would play a form nobody engraved."""
    ds = tabextract.navigation._NavMark("jump", "D.S. al Coda", 100.0, 0, 160.0, 5,
                             back_to="segno", until="coda")
    coda = tabextract.navigation._NavMark("coda", "", 40.0, 0, 52.0, 5)
    directions, unresolved, _refused = tabextract.navigation._resolve_nav_marks([(4, ds), (6, coda)])
    assert unresolved == [4]
    assert directions[4]["after"] == [{"words": "D.S. al Coda", "sound": None}]
    assert directions[6]["before"] == [{"symbol": "coda", "sound": {"coda": "coda"}}]

    segno = tabextract.navigation._NavMark("segno", "", 40.0, 0, 52.0, 5)
    directions, unresolved, _refused = tabextract.navigation._resolve_nav_marks(
        [(1, segno), (4, ds), (6, coda)])
    assert unresolved == []
    assert directions[4]["after"] == [
        {"words": "D.S. al Coda", "sound": {"dalsegno": "segno"}}]


def test_a_d_c_needs_no_mark_to_point_at_but_its_al_fine_half_does():
    """`dacapo` is always written (the start is always there); a missing Fine for
    "al Fine" discloses the bar."""
    dc = tabextract.navigation._NavMark("jump", "D.C. al Fine", 100.0, 0, 160.0, 5,
                             back_to="start", until="fine")
    directions, unresolved, _refused = tabextract.navigation._resolve_nav_marks([(8, dc)])
    assert directions[8]["after"] == [
        {"words": "D.C. al Fine", "sound": {"dacapo": "yes"}}]
    assert unresolved == [8]

    fine = tabextract.navigation._NavMark("fine", "Fine", 40.0, 0, 60.0, 5)
    directions, unresolved, _refused = tabextract.navigation._resolve_nav_marks([(6, fine), (8, dc)])
    assert unresolved == []
    assert directions[6]["after"] == [{"words": "Fine", "sound": {"fine": "yes"}}]


def test_a_numbered_to_coda_names_the_coda_that_carries_the_same_number():
    """A numbered "To Coda" names the coda with that number; an unnumbered one with
    several codas names none and is disclosed."""
    coda1 = tabextract.navigation._NavMark("coda", "", 40.0, 0, 52.0, 5, number=1)
    coda2 = tabextract.navigation._NavMark("coda", "", 40.0, 0, 52.0, 5, number=2)
    to2 = tabextract.navigation._NavMark("tocoda", "To Coda 2", 100.0, 0, 150.0, 5, number=2)
    directions, unresolved, _refused = tabextract.navigation._resolve_nav_marks(
        [(4, to2), (10, coda1), (14, coda2)])
    assert unresolved == []
    assert directions[4]["after"] == [
        {"words": "To Coda 2", "sound": {"tocoda": "coda2"}}]
    assert directions[10]["before"] == [{"symbol": "coda", "sound": {"coda": "coda1"}}]
    assert directions[14]["before"] == [{"symbol": "coda", "sound": {"coda": "coda2"}}]

    plain = tabextract.navigation._NavMark("tocoda", "To Coda", 100.0, 0, 150.0, 5)
    _d, unresolved, _refused = tabextract.navigation._resolve_nav_marks([(4, plain), (10, coda1), (14, coda2)])
    assert unresolved == [4], "two codas, and nothing says which one"
    _d, unresolved, _refused = tabextract.navigation._resolve_nav_marks([(4, plain), (10, coda1)])
    assert unresolved == []


def test_a_numbered_ds_names_the_segno_that_carries_the_same_number():
    """A numbered D.S. names the segno with that number, by the jump's own number,
    not anchoring order (segno2 comes first here, as on score_x)."""
    segno2 = tabextract.navigation._NavMark("segno", "", 40.0, 0, 52.0, 5, number=2)
    segno1 = tabextract.navigation._NavMark("segno", "", 40.0, 0, 52.0, 5, number=1)
    ds1 = tabextract.navigation._NavMark("jump", "D.S. 1", 100.0, 0, 150.0, 5,
                              back_to="segno", number=1)
    ds2 = tabextract.navigation._NavMark("jump", "D.S. 2", 100.0, 0, 150.0, 5,
                              back_to="segno", number=2)
    directions, unresolved, _refused = tabextract.navigation._resolve_nav_marks(
        [(2, segno2), (10, segno1), (54, ds1), (55, ds2)])
    assert unresolved == []
    assert directions[2]["before"] == [
        {"symbol": "segno", "sound": {"segno": "segno2"}}]
    assert directions[10]["before"] == [
        {"symbol": "segno", "sound": {"segno": "segno1"}}]
    assert directions[54]["after"] == [
        {"words": "D.S. 1", "sound": {"dalsegno": "segno1"}}]
    assert directions[55]["after"] == [
        {"words": "D.S. 2", "sound": {"dalsegno": "segno2"}}]

    # A lone unnumbered D.S. still names a single unnumbered segno.
    segno = tabextract.navigation._NavMark("segno", "", 40.0, 0, 52.0, 5)
    plain = tabextract.navigation._NavMark("jump", "D.S.", 100.0, 0, 150.0, 5, back_to="segno")
    directions, unresolved, _refused = tabextract.navigation._resolve_nav_marks(
        [(1, segno), (11, plain)])
    assert unresolved == []
    assert directions[1]["before"] == [
        {"symbol": "segno", "sound": {"segno": "segno"}}]
    assert directions[11]["after"] == [
        {"words": "D.S.", "sound": {"dalsegno": "segno"}}]

    # A D.S. whose numbered segno isn't drawn is disclosed, not sent to the other one.
    _d, unresolved, _refused = tabextract.navigation._resolve_nav_marks(
        [(2, segno2), (54, ds1)])
    assert unresolved == [54], "D.S. 1 with no segno1 on the page"
    assert _d[54]["after"] == [{"words": "D.S. 1", "sound": None}]


def test_a_signs_printed_number_is_read_from_the_music_font_digit_beside_it(monkeypatch):
    """A segno's number is the music-font digit on its baseline to the right, a coda's
    to the left; a time signature's digits sit off the baseline."""
    segno = tabextract.navigation._NavMark("segno", "", 74.0, 40.0, 85.0, 60.0)
    coda = tabextract.navigation._NavMark("coda", "", 93.0, 620.0, 103.0, 640.0)
    monkeypatch.setattr(glyph_rhythm, "navigation_glyph_events",
                        lambda page: [_FakeGlyph(segno), _FakeGlyph(coda)])
    monkeypatch.setattr(tabextract.navigation, "_text_lines", lambda page: [])
    monkeypatch.setattr(glyph_rhythm, "navigation_digit_events", lambda page: [
        _FakeDigit("digit1", 87.0, 40.0, 97.0, 60.0),
        _FakeDigit("digit2", 82.0, 620.0, 92.0, 640.0),
        # A stacked 6/8 a sign-height off the coda's baseline.
        _FakeDigit("digit6", 60.0, 596.0, 70.0, 610.0),
        _FakeDigit("digit8", 60.0, 610.0, 70.0, 624.0),
    ])
    marks = {(m.kind, m.y0): m.number
             for m in tabextract.navigation._read_navigation_marks(object())}
    assert marks[("segno", 40.0)] == 1
    assert marks[("coda", 620.0)] == 2


def test_a_refused_coda_changes_the_disclosure_wording_and_not_a_single_count():
    """A refused coda changes only the wording ("the coda is on a system not held"),
    not `nav_marks_unresolved`."""
    tocoda = tabextract.navigation._NavMark("tocoda", "To Coda", 100.0, 0, 150.0, 5)
    coda = tabextract.navigation._NavMark("coda", "", 480.0, 0, 492.0, 5)

    _d, unresolved, refused_flag = tabextract.navigation._resolve_nav_marks([(4, tocoda)])
    assert unresolved == [4] and refused_flag is False, "nothing was refused"

    _d, unresolved, refused_flag = tabextract.navigation._resolve_nav_marks(
        [(4, tocoda)], refused=[coda])
    assert unresolved == [4], "the count is identical either way"
    assert refused_flag is True

    jump = tabextract.navigation._NavMark("jump", "D.S. 2", 480.0, 0, 520.0, 5,
                               back_to="segno")
    _d, _u, refused_flag = tabextract.navigation._resolve_nav_marks(
        [(4, tocoda)], refused=[jump])
    assert refused_flag is False


def test_the_unresolved_warning_says_which_cause_it_was(score_af_pdf):
    """score_af's "To Coda" has no coda anywhere; the refused-coda cause doesn't
    occur in the library, so it is exercised directly."""
    absent = tabextract.extract(score_af_pdf)
    assert absent.nav_marks_unanchored == 0
    assert any("al Coda with no coda read" in w for w in absent.warnings), \
        absent.warnings

    # An anchored "To Coda" and a refused coda sign.
    to_coda = tabextract.navigation._NavMark("tocoda", "To Coda", 10.0, 0, 60.0, 5)
    coda_sign = tabextract.navigation._NavMark("coda", "", 900.0, 0, 910.0, 5)
    directions, unresolved, coda_was_refused = tabextract.navigation._resolve_nav_marks(
        [(4, to_coda)], refused=[coda_sign])
    assert unresolved == [4], "the bar carrying the instruction is disclosed"
    assert coda_was_refused, "and the cause is the refused coda, not an absent one"
    # Words only, with no <sound>: naming a coda the file lacks plays a form nobody
    # engraved.
    assert directions[4]["after"] == [{"words": "To Coda", "sound": None}]

    _d, unresolved, coda_was_refused = tabextract.navigation._resolve_nav_marks([(4, to_coda)])
    assert unresolved == [4]
    assert not coda_was_refused


def _library_pdfs(library_root):
    return sorted(library_root.rglob("*.pdf"))


@pytest.mark.usefixtures("release_census")
def test_library_wide_repeat_structure_leaves_conformance_untouched(library_root):
    """Across the library, merging multi-stroke barlines moves bars and bars_unread
    but no Rule 8 figure."""
    totals = collections.Counter()
    scores_with_structure = 0
    scores_with_navigation = 0
    scores_with_endings_truncated = 0
    scores_with_systems_unread = 0
    extractable = 0
    for pdf in _library_pdfs(library_root):
        try:
            result = tabextract.extract(pdf)
        except Exception:
            continue
        if not result.extractable:
            continue
        extractable += 1
        totals["bars"] += result.bars
        totals["bars_unread"] += result.bars_unread
        totals["notes"] += result.notes
        totals["beats"] += result.beats
        totals["bars_overfull"] += result.bars_overfull
        totals["bars_short"] += result.bars_short
        totals["bars_defective"] += result.bars_defective
        totals["bars_anacrusis"] += result.bars_anacrusis
        totals["bars_padded"] += result.bars_padded
        totals["inferred_rest_quarters"] += result.inferred_rest_quarters
        totals["form_marks_unanchored"] += result.form_marks_unanchored
        totals["endings_truncated"] += result.endings_truncated
        totals["unison_digits_shared"] += result.unison_digits_shared
        totals["dots_unassigned"] += result.dots_unassigned
        totals["dots_unassigned_no_candidate"] += result.dots_unassigned_no_candidate
        totals["dots_unassigned_eliminated"] += result.dots_unassigned_eliminated
        totals["dots"] += result.musicxml.count("<dot />")
        totals["repeats"] += result.musicxml.count("<repeat ")
        totals["endings"] += result.musicxml.count("<ending ")
        totals["nav_marks_unanchored"] += result.nav_marks_unanchored
        totals["nav_marks_unresolved"] += result.nav_marks_unresolved
        totals["systems_unread"] += result.systems_unread
        totals["coda_signs"] += result.musicxml.count("<coda />")
        totals["segno_signs"] += result.musicxml.count("<segno />")
        totals["nav_directions"] += (result.musicxml.count("<direction ")
                                     - result.musicxml.count("<metronome>"))
        totals["structure_" + result.confidence["structure"].split(" ")[0]] += 1
        if result.endings_truncated:
            scores_with_endings_truncated += 1
        if result.systems_unread:
            scores_with_systems_unread += 1
        if "<repeat " in result.musicxml or "<ending " in result.musicxml:
            scores_with_structure += 1
        if (result.musicxml.count("<direction ")
                > result.musicxml.count("<metronome>")):
            scores_with_navigation += 1

    # Exact totals over the development library (308 PDFs, 303 extractable), so a
    # change that moves one says so. Re-measure when the library itself changes.
    assert extractable == 303
    assert totals["bars"] == 12430
    assert totals["bars_unread"] == 22
    assert totals["notes"] == 114795
    # Onsets, not durations: a fix to how long notes are must not move this.
    assert totals["beats"] == 94311
    assert totals["bars_overfull"] == 1857
    assert totals["bars_short"] == 4947
    assert totals["bars_defective"] == 6360
    # Pickup bars, excused from bars_short and bars_defective.
    assert totals["bars_anacrusis"] == 40
    assert totals["bars_padded"] == 3725
    assert totals["inferred_rest_quarters"] == 5078.875
    assert totals["systems_unread"] == 6
    assert scores_with_systems_unread == 3
    assert totals["unison_digits_shared"] == 26
    # `dots` (emitted) with dots_unassigned (bound to nothing) shows whether a dot
    # was bound or merely stopped being reported.
    assert totals["dots"] == 9373
    assert totals["dots_unassigned"] == 1127
    assert totals["dots_unassigned_no_candidate"] == 1122
    assert totals["dots_unassigned_eliminated"] == 5
    assert totals["repeats"] == 558
    assert totals["endings"] == 536
    # All 11 are on the one score that also loses four of its systems.
    assert totals["form_marks_unanchored"] == 11
    assert totals["endings_truncated"] == 32
    assert scores_with_endings_truncated == 26
    # A floor: most guitar scores carry a repeat or a volta.
    assert scores_with_structure >= 150
    assert totals["nav_directions"] == 604
    assert scores_with_navigation == 170
    assert totals["coda_signs"] == 154
    assert totals["segno_signs"] == 91
    assert totals["nav_marks_unresolved"] == 14
    assert totals["nav_marks_unanchored"] == 0
    assert totals["structure_high"] == 264
    assert totals["structure_medium"] == 35
    assert totals["structure_low"] == 3
    assert totals["structure_n/a"] == 1


# xs:NCName: (Letter | '_') (NCNameChar)*, so every id musicxml.py writes is
# prefixed with "n" (Rule 17).
_NCNAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]*$")


def _assert_no_offenders(scores, label, sample=6):
    """Raise naming at most `sample` offending files, so a systemic defect doesn't
    bury the message under the whole library."""
    if not scores:
        return
    shown = scores[:sample]
    remainder = len(scores) - len(shown)
    message = f"{label}, {len(scores)} score(s): {shown}"
    if remainder:
        message += f" and {remainder} more"
    raise AssertionError(message)


@pytest.mark.usefixtures("release_census")
def test_library_wide_note_ids_are_unique_and_valid_ncnames(library_root):
    """Rule 17 across the library: every `<note>` has an id, a valid xs:NCName,
    unique in its document; sounding notes count equals `result.notes`."""
    scores_checked = 0
    identity_mismatches = []
    duplicate_scores = []
    invalid_ncname_scores = []
    missing_id_scores = []
    for pdf in _library_pdfs(library_root):
        try:
            result = tabextract.extract(pdf)
        except Exception:
            continue
        if not result.extractable or not result.musicxml:
            continue
        root = ET.fromstring(result.musicxml)
        notes = root.findall("./part/measure/note")
        if not notes:
            continue
        scores_checked += 1
        ids = [n.get("id") for n in notes]
        sounding = sum(1 for n in notes if n.find("rest") is None)
        if sounding != result.notes:
            identity_mismatches.append((pdf.name, sounding, result.notes))
        if not all(ids):
            missing_id_scores.append(pdf.name)
        if not all(_NCNAME_RE.match(i) for i in ids if i):
            invalid_ncname_scores.append(pdf.name)
        if len(set(ids)) != len(ids):
            duplicate_scores.append(pdf.name)

    _assert_no_offenders(missing_id_scores, "note(s) missing an id")
    _assert_no_offenders(invalid_ncname_scores, "id(s) not a valid NCName")
    _assert_no_offenders(duplicate_scores, "duplicate id(s) within a document")
    assert identity_mismatches == [], (
        f"XML sounding-note count disagrees with result.notes (score, xml_sounding, "
        f"result.notes): {identity_mismatches[:10]}"
        + (f" and {len(identity_mismatches) - 10} more" if len(identity_mismatches) > 10 else ""))
    # A floor: the check must still run against most of the library.
    assert scores_checked >= 250, f"only {scores_checked} scores were checked"


@pytest.mark.usefixtures("release_census")
def test_library_wide_every_sounding_note_carries_string_and_fret(library_root):
    """Rule 9 across the library: every sounding `<note>` carries `<string>` and
    `<fret>`."""
    scores_checked = 0
    total_sounding = 0
    stringless = []
    for pdf in _library_pdfs(library_root):
        try:
            result = tabextract.extract(pdf)
        except Exception:
            continue
        if not result.extractable or not result.musicxml:
            continue
        root = ET.fromstring(result.musicxml)
        notes = root.findall("./part/measure/note")
        if not notes:
            continue
        scores_checked += 1
        for note in notes:
            if note.find("rest") is not None:
                continue
            total_sounding += 1
            technical = note.find("notations/technical")
            string_el = technical.find("string") if technical is not None else None
            fret_el = technical.find("fret") if technical is not None else None
            if string_el is None or fret_el is None:
                stringless.append((pdf.name, note.get("id")))

    _assert_no_offenders([f"{name}:{note_id}" for name, note_id in stringless],
                          "TAB-staff note(s) with no <string>/<fret>")
    assert total_sounding > 0
    # A floor, as in the note-id sweep.
    assert scores_checked >= 250, f"only {scores_checked} scores were checked"


@pytest.mark.usefixtures("release_census")
def test_no_emitted_note_is_longer_than_the_bar_it_sits_in(library_root):
    """No emitted note or rest is longer than its bar's meter. Hard cases: dotted
    wholes in 12/8 and 6/4, a whole rest read as its own voice, a shortened rest."""
    type_quarters = {"breve": 8.0, "whole": 4.0, "half": 2.0, "quarter": 1.0,
                     "eighth": 0.5, "16th": 0.25, "32nd": 0.125}
    impossible = []
    impossible_rests = []
    scores_checked = 0
    for pdf in _library_pdfs(library_root):
        try:
            result = tabextract.extract(pdf)
        except Exception:
            continue
        if not result.extractable or not result.musicxml:
            continue
        scores_checked += 1
        for part in ET.fromstring(result.musicxml).findall("part"):
            meter = None
            for measure in part.findall("measure"):
                time = measure.find("attributes/time")
                if time is not None:
                    meter = (int(time.findtext("beats")),
                             int(time.findtext("beat-type")))
                bar_quarters = meter[0] * 4.0 / meter[1] if meter else 4.0
                for note in measure.findall("note"):
                    written = type_quarters.get(note.findtext("type"))
                    if written is None:
                        continue
                    dots = len(note.findall("dot"))
                    written *= 2 - 0.5 ** dots
                    if written <= bar_quarters + 1e-9:
                        continue
                    where = (pdf.name, measure.get("number"), meter,
                             note.findtext("type"), dots)
                    if note.find("rest") is None:
                        impossible.append(where)
                    else:
                        impossible_rests.append(where)

    assert scores_checked >= 250, f"only {scores_checked} scores were checked"
    assert impossible == [], (
        "note(s) written longer than the bar they sit in (score, bar, meter, "
        f"type, dots): {impossible[:10]}"
        + (f" and {len(impossible) - 10} more" if len(impossible) > 10 else ""))
    assert impossible_rests == [], impossible_rests


def test_bar16_whole_measure_rest_reads_as_its_own_voice(
        score_ai_pdf):
    """A whole-measure rest beside a voice that fills the bar is its own silent voice
    (score_ai bar 16: no stems for the silent melody, so the stem split misses it)."""
    result = tabextract.extract(score_ai_pdf)
    assert result.extractable and result.musicxml

    type_quarters = {"breve": 8.0, "whole": 4.0, "half": 2.0, "quarter": 1.0,
                     "eighth": 0.5, "16th": 0.25, "32nd": 0.125}
    root = ET.fromstring(result.musicxml)
    bar16 = None
    for part in root.findall("part"):
        for measure in part.findall("measure"):
            if measure.get("number") == "16":
                bar16 = measure
                break
        if bar16 is not None:
            break
    assert bar16 is not None, "bar 16 was not emitted"

    # Written durations per voice (what _bar_conformance and MusicXML tools read).
    voice_quarters = {}
    voice_rest_types = {}
    for note in bar16.findall("note"):
        written = type_quarters.get(note.findtext("type"))
        if written is None:
            continue
        written *= 2 - 0.5 ** len(note.findall("dot"))
        voice = note.findtext("voice") or "1"
        voice_quarters[voice] = voice_quarters.get(voice, 0.0) + written
        if note.find("rest") is not None:
            voice_rest_types.setdefault(voice, []).append(
                (note.findtext("type"), len(note.findall("dot"))))

    assert len(voice_quarters) == 2, voice_quarters
    for voice, q in voice_quarters.items():
        assert abs(q - 3.0) < 1e-9, (voice, q, voice_quarters)

    # One voice is the arpeggio; the other the rest, as a dotted half, not a whole.
    rests = [types for types in voice_rest_types.values() if types]
    assert rests == [[("half", 1)]], voice_rest_types

    # Disclosed, as #163's reductions are.
    assert any("whole-measure rest" in w for w in result.warnings), result.warnings


def _tie_sample(with_tie: bool) -> str:
    """Two bars, a half note held (or not) into the next bar's half note."""
    first = musicxml.MarkedNote(1, 5, tie_start=True) if with_tie else (1, 5)
    second = musicxml.MarkedNote(1, 5, tie_stop=True) if with_tie else (1, 5)
    return musicxml.build(
        "Tie", None, tabextract.DEFAULT_TUNING, (4, 4),
        [([[(2, 0, [(2, 3)]), (2, 0, [first])]], (4, 4)),
         ([[(2, 0, [second]), (2, 0, [(2, 3)])]], (4, 4))])


def test_a_written_tie_is_heard_as_one_note_and_not_two():
    """Rule 18 through alphaTab's MIDI: a tied note is struck once, the untied twice.
    Only the note-on stream tells the two files apart."""
    tied = _load_musicxml_with_alphatab(_tie_sample(True), ties=True)
    struck = _load_musicxml_with_alphatab(_tie_sample(False), ties=True)

    assert tied["notes"] == struck["notes"] == 4, (
        "the tie changes nothing about how many notes are WRITTEN")
    assert tied["beats"] == struck["beats"]

    assert [(origin, destination)
            for _b, _v, _s, _f, origin, destination, _h in tied["ties"]] == [
        (False, False), (True, False), (False, True), (False, False)]
    assert all(not origin and not destination
               for _b, _v, _s, _f, origin, destination, _h in struck["ties"])

    def strikes(parsed, key):
        return [tick for tick, note_key in parsed["noteOns"] if note_key == key]

    pitch = musicxml.open_string_midi(tabextract.DEFAULT_TUNING, 1) + 5
    assert len(strikes(struck, pitch)) == 2, "untied: struck in both bars"
    assert len(strikes(tied, pitch)) == 1, (
        "tied: struck once and held - a 2 here means the renderer did not "
        "read the tie and the transcription re-strikes a note the page holds")
    other = musicxml.open_string_midi(tabextract.DEFAULT_TUNING, 2) + 3
    assert strikes(tied, other) == strikes(struck, other), (
        "the rest of the bar is untouched")


class _FakeStaff:
    """Just the two things _mark_harmonic_digits asks a staff for."""
    spacing = 8.0


def _digit(text, x0, yc, size=9.0, width=5.0, height=10.0):
    return tabextract.frets._DigitToken(
        text, (x0, yc - height / 2, x0 + width, yc + height / 2), "Arial-BoldMT", size)


def _brackets(*specs):
    """(char, x0, yc) each, as _harmonic_bracket_marks returns them; the marks are
    nearly twice the digits' size, so their boxes are taller."""
    return [(char, (x0, yc - 8.5, x0 + 5.1, yc + 8.5)) for char, x0, yc in specs]


def test_a_fret_number_between_two_guillemets_is_a_harmonic():
    """Both guillemets are required; they sit hard against the digit (median 0.06 and
    0.12 tab spacings)."""
    digit = _digit("12", 100.0, 200.0)
    marks = _brackets(("‹", 94.4, 199.0), ("›", 106.0, 199.0))
    assert tabextract.frets._mark_harmonic_digits([digit], _FakeStaff(), marks) == 1
    assert digit.harmonic


def test_one_guillemet_alone_is_not_the_convention():
    for spec in (("‹", 94.4, 199.0), ("›", 106.0, 199.0)):
        digit = _digit("12", 100.0, 200.0)
        assert tabextract.frets._mark_harmonic_digits(
            [digit], _FakeStaff(), _brackets(spec)) == 0
        assert not digit.harmonic


def test_a_chords_other_strings_are_not_swept_up_with_a_bracketed_one():
    """Each mark goes to its nearest digit only: a mark's box is taller than a chord's
    string spacing, so a fixed window would sweep up the neighbours."""
    on_line = _digit("12", 100.0, 200.0)
    below = _digit("7", 100.0, 208.0)
    above = _digit("5", 100.0, 192.0)
    marks = _brackets(("‹", 94.4, 199.0), ("›", 106.0, 199.0))
    assert tabextract.frets._mark_harmonic_digits(
        [above, on_line, below], _FakeStaff(), marks) == 1
    assert on_line.harmonic
    assert not below.harmonic and not above.harmonic


def test_a_bracket_belonging_to_the_next_note_does_not_reach_this_one():
    """The window is 0.9 tab spacings against a measured worst case of 0.62."""
    digit = _digit("12", 100.0, 200.0)
    far = _brackets(("‹", 60.0, 199.0), ("›", 140.0, 199.0))
    assert tabextract.frets._mark_harmonic_digits([digit], _FakeStaff(), far) == 0
    assert not digit.harmonic


def test_a_diamond_notehead_marks_its_tab_digit_as_a_harmonic():
    """A diamond notehead marks the tab digit a harmonic, typed by its fret; a fret that
    can't sound one gets nothing, and a plain head leaves a bracketed note as is."""
    diamond = glyph_rhythm.NoteEvent(100.0, 90.0, 1.0, 0, 0, False,
                                     "notehead_diamond",
                                     notehead_kind="notehead_diamond")
    plain = glyph_rhythm.NoteEvent(100.0, 90.0, 1.0, 0, 0, False,
                                   "notehead_filled",
                                   notehead_kind="notehead_filled")
    mark = tabextract.voices._mark_from_notehead
    assert mark((1, "12"), diamond) == (1, "12"), "still the same note"
    assert musicxml.note_harmonic(mark((1, "12"), diamond)) == musicxml.HARMONIC_NATURAL
    assert musicxml.note_harmonic(mark((1, "15"), diamond)) == musicxml.HARMONIC_ARTIFICIAL
    assert musicxml.note_harmonic(mark((1, "0"), diamond)) is None
    assert musicxml.note_harmonic(mark((1, "12"), plain)) is None
    already = musicxml.MarkedNote(1, "12", harmonic=musicxml.HARMONIC_ARTIFICIAL)
    assert musicxml.note_harmonic(mark(already, plain)) == musicxml.HARMONIC_ARTIFICIAL


def test_the_fret_table_and_harmonic_text_label_a_harmonic():
    """Rule 19's table over every touch fret 0-26, and text setting the label
    only where both kinds sound alike: 12, 19 and 24."""
    natural, artificial = musicxml.HARMONIC_NATURAL, musicxml.HARMONIC_ARTIFICIAL
    kind = tabextract.harmonics.kind
    for fret in range(27):
        got = kind(str(fret))
        if fret in (0, 1, 2, 6, 8, 10, 11):
            assert got is None and kind(fret, artificial) is None, fret
            continue
        assert got == (natural if fret in (3, 4, 5, 7, 9, 12, 19, 24) else artificial), fret
        either = fret in (12, 19, 24)
        assert kind(fret, artificial) == (artificial if either else got), fret
        assert kind(fret, natural) == (natural if either else got), fret


def test_harmonic_markers_label_the_notes_they_govern():
    """Harmonic text labels the columns it governs (the passage up to the next text);
    a diamond marks the one note under it that can sound a harmonic."""
    from fermata.tabextract.harmonic_signs import DIAMOND_MARKER, Marker, tie_markers

    columns = tabextract.frets._group_into_columns([
        (100.0, 1, "12", 0, False), (100.0, 3, "7", 0, False),   # under "h.XII"
        (200.0, 2, "12", 0, False), (200.0, 5, "0", 0, False),   # under "harm."
        (300.0, 4, "17", 0, True),                               # under "nat. harm."
        (400.0, 1, "19", 0, True),                               # under "art. harm.", wide
        (500.0, 2, "19", 0, True),
        (600.0, 3, "2", 0, False),                               # ends the passage
        (700.0, 1, "12", 0, False),                              # under a diamond
        (800.0, 1, "12", 0, False), (800.0, 2, "7", 0, False),   # diamond over a chord
        (900.0, 1, "0", 0, False),                               # "harm." over an open string
    ])

    def marker(text, x):
        return Marker(text, x, 0, x + 20, 10)

    unread = [marker(DIAMOND_MARKER, 800), marker("harm.", 898), marker("harm.", 1100)]
    # Read in page order, which is not x order: the later text comes first.
    left = tie_markers(columns, [
        marker("h.XII", 96), marker("harm.", 198), Marker("art. harm.", 340, 0, 410, 10),
        marker("nat. harm.", 300), marker(DIAMOND_MARKER, 701), *unread], 8.0)
    assert left == unread

    natural, artificial = musicxml.HARMONIC_NATURAL, musicxml.HARMONIC_ARTIFICIAL
    assert [[(tuple(n), musicxml.note_harmonic(n)) for n in c["notes"]] for c in columns[:7]] == [
        [((1, "12"), natural), ((3, "7"), None)],
        [((2, "12"), natural), ((5, "0"), None)],
        [((4, "17"), artificial)],
        [((1, "19"), artificial)],
        [((2, "19"), artificial)],
        [((3, "2"), None)],
        [((1, "12"), natural)],
    ]


def _tie_beats(*voices_per_measure):
    """measures, in the shape _extract builds: [(voices, meter), ...]."""
    return [([list(v) for v in voices], (4, 4)) for voices in voices_per_measure]


def test_a_tie_is_closed_across_a_barline_and_takes_the_struck_notes_fret():
    """Rule 18's producer half: a tie closes across a barline, and the held note takes
    the struck note's string and fret (the tab prints none under a held note)."""
    struck = musicxml.MarkedNote(2, 5, tie_start=True)
    held = musicxml.MarkedNote(5, 0, tie_stop=True)   # a neighbour's digit
    measures = _tie_beats(
        ([(4, 0, [(1, 3)]), (2, 0, [struck])],),
        ([(2, 0, [held]), (4, 0, [(1, 3)])],),
    )
    report = tabextract.conformance._resolve_ties(measures)
    assert (report.written, report.unpaired, report.bars) == (1, 0, [])
    landing = measures[1][0][0][0][2][0]
    assert tuple(landing) == (2, 5), "the struck note's string and fret"
    assert musicxml.note_tie_stop(landing)
    assert musicxml.note_tie_start(measures[0][0][0][1][2][0])


def test_a_tie_start_with_no_partner_is_erased_and_counted():
    """An unpaired start is erased and counted: alphaTab would let a distant note of
    the same pitch close it."""
    measures = _tie_beats(
        ([(4, 0, [musicxml.MarkedNote(2, 5, tie_start=True)]), (4, 0, [(1, 3)])],),
    )
    report = tabextract.conformance._resolve_ties(measures)
    assert (report.written, report.unpaired, report.bars) == (0, 1, [1])
    assert not musicxml.note_tie_start(measures[0][0][0][0][2][0])


def test_a_tie_stop_no_start_reached_is_erased_and_counted():
    """An unpaired stop (e.g. across a system break) is erased and counted too."""
    measures = _tie_beats(
        ([(4, 0, [(1, 3)]), (4, 0, [musicxml.MarkedNote(2, 5, tie_stop=True)])],),
    )
    report = tabextract.conformance._resolve_ties(measures)
    assert (report.written, report.unpaired, report.bars) == (0, 1, [1])
    assert not musicxml.note_tie_stop(measures[0][0][0][1][2][0])


def test_a_tie_does_not_reach_across_a_printed_rest():
    """A printed rest between them means the notes aren't adjacent: no tie, both erased."""
    measures = _tie_beats(
        ([(4, 0, [musicxml.MarkedNote(2, 5, tie_start=True)]),
          (4, 0, []),
          (2, 0, [musicxml.MarkedNote(2, 5, tie_stop=True)])],),
    )
    report = tabextract.conformance._resolve_ties(measures)
    assert (report.written, report.unpaired) == (0, 2)


def test_a_tie_does_reach_across_silence_the_producer_invented():
    """Inferred silence (Rule 14) isn't a printed rest, so a tie reaches across it."""
    measures = _tie_beats(
        ([(4, 0, [musicxml.MarkedNote(2, 5, tie_start=True)]),
          (2, 0, musicxml.inferred_rest())],),
        ([(4, 0, [musicxml.MarkedNote(2, 5, tie_stop=True)])],),
    )
    report = tabextract.conformance._resolve_ties(measures)
    assert (report.written, report.unpaired) == (1, 0)


def test_a_chain_of_three_ties_is_closed_link_by_link():
    """A note held on twice carries both marks; each link counts once."""
    measures = _tie_beats(
        ([(4, 0, [musicxml.MarkedNote(2, 5, tie_start=True)]),
          (4, 0, [musicxml.MarkedNote(2, 5, tie_start=True, tie_stop=True)]),
          (2, 0, [musicxml.MarkedNote(2, 5, tie_stop=True)])],),
    )
    report = tabextract.conformance._resolve_ties(measures)
    assert (report.written, report.unpaired) == (2, 0)
    voice = measures[0][0][0]
    marks = [(musicxml.note_tie_stop(b[2][0]), musicxml.note_tie_start(b[2][0]))
             for b in voice]
    assert marks == [(False, True), (True, True), (True, False)]


def test_ties_are_followed_per_voice_and_not_across_them():
    """Voice 1 across measures is one voice; voice 2 isn't in between."""
    measures = _tie_beats(
        ([(2, 0, [(1, 3)]), (2, 0, [musicxml.MarkedNote(2, 5, tie_start=True)])],
         [(1, 0, [(6, 0)])]),
        ([(2, 0, [musicxml.MarkedNote(2, 5, tie_stop=True)]), (2, 0, [(1, 3)])],
         [(1, 0, [(6, 0)])]),
    )
    report = tabextract.conformance._resolve_ties(measures)
    assert (report.written, report.unpaired) == (1, 0)


# Semitones a natural harmonic sounds above its open string, by touch fret, as
# alphaTab's importer has them.
NATURAL_INTERVALS = {12: 12, 7: 19, 19: 19, 5: 24, 24: 24, 4: 28, 9: 28, 3: 31}


def test_a_written_harmonic_sounds_as_one_through_the_player():
    """Rule 19 through alphaTab: naturals sound their partial at every node fret, and a
    lone `<artificial/>` plays as a plain note (alphaTab 1.9 needs a stopped fret)."""
    natural, artificial = musicxml.HARMONIC_NATURAL, musicxml.HARMONIC_ARTIFICIAL
    nodes = sorted(NATURAL_INTERVALS)
    beats = [[musicxml.MarkedNote(2, fret, harmonic=natural)] for fret in nodes]
    beats.append([musicxml.MarkedNote(s, 12, harmonic=natural) for s in (1, 2, 3)])
    beats.append([musicxml.MarkedNote(3, 20, harmonic=artificial)])
    xml = musicxml.build("Harmonic", None, tabextract.DEFAULT_TUNING, (1, 4),
                         [([[(4, 0, notes)]], (1, 4)) for notes in beats])

    parsed = _load_musicxml_with_alphatab(xml, ties=True)
    assert parsed["notes"] == sum(len(notes) for notes in beats)
    assert [entry[6] for entry in parsed["ties"]] == [1] * len(nodes) + [1, 1, 1] + [0]
    keys = [key for _tick, key in parsed["noteOns"]]
    open_midi = [musicxml.open_string_midi(tabextract.DEFAULT_TUNING, s) for s in range(1, 7)]
    assert keys[:len(nodes)] == [open_midi[1] + NATURAL_INTERVALS[f] for f in nodes]
    assert sorted(keys[len(nodes):len(nodes) + 3]) == sorted(
        open_midi[s - 1] + 12 for s in (1, 2, 3))
    assert keys[-1] == open_midi[2] + 20


def _explode(*_args, **_kwargs):
    raise ZeroDivisionError("float division by zero")


def test_an_extractor_crash_is_logged_and_marked_not_reported_as_no_tab(
        extractable_pdf, monkeypatch, caplog):
    """An extractor crash is logged with its traceback and marked crashed; the reason
    shown has no exception text."""
    monkeypatch.setattr(tabextract.pipeline, "_extract", _explode)
    with caplog.at_level("ERROR", logger="fermata.tabextract"):
        result = tabextract.extract(extractable_pdf)
    assert result.extractable is False
    assert result.crashed is True
    assert result.reason == tabextract.CRASHED_REASON
    assert "division" not in result.reason
    logged = [r for r in caplog.records if r.name == "fermata.tabextract"]
    assert logged and logged[0].exc_info is not None
    assert logged[0].exc_info[0] is ZeroDivisionError


def test_a_pdf_with_no_tab_is_not_a_crash(non_extractable_pdf):
    result = tabextract.extract(non_extractable_pdf)
    assert result.extractable is False
    assert result.crashed is False


def test_an_unopenable_file_gets_a_plain_reason(tmp_path):
    bogus = tmp_path / "bogus.pdf"
    bogus.write_bytes(b"this is not a pdf at all")
    result = tabextract.extract(bogus)
    assert (result.extractable, result.crashed) == (False, False)
    assert result.reason == tabextract.UNOPENABLE_REASON
    assert tabextract.analyze(bogus)["reason"] == tabextract.UNOPENABLE_REASON


def _scan_pdf(path, *, ocr_text=None, visible_text=None, draw_lines=False, strips=1,
              border=False):
    """One page holding a page-sized image (whole or in `strips`), optionally with an
    invisible OCR layer, a visible stamp, a few vector lines or a drawn border."""
    pix = fitz.Pixmap(fitz.csGRAY, fitz.IRect(0, 0, 200, 260), False)
    pix.clear_with(220)
    doc = fitz.open()
    page = doc.new_page()
    height = page.rect.height / strips
    for i in range(strips):
        page.insert_image(fitz.Rect(0, i * height, page.rect.width, (i + 1) * height),
                          pixmap=pix, keep_proportion=False)
    if ocr_text:
        page.insert_text((72, 72), ocr_text, render_mode=3)
    if visible_text:
        page.insert_text((72, 800), visible_text)
    if draw_lines:
        for y in (100, 106, 112, 118, 124, 130):
            page.draw_line((50, y), (550, y))
    if border:
        page.draw_rect(page.rect + (20, 20, -20, -20))
    doc.save(path)
    doc.close()
    return path


@pytest.mark.parametrize("kwargs", [
    {},
    {"ocr_text": "Allegro 1 2 3 0 5 7"},
    {"ocr_text": "Allegro 1 2 3", "visible_text": "Scanned with a phone"},
    {"ocr_text": "Allegro 1 2 3", "draw_lines": True},
    {"ocr_text": "Allegro 1 2 3", "visible_text": "Scanned with a phone", "border": True},
    {"visible_text": "Title", "strips": 9},
], ids=["image only", "invisible OCR layer", "OCR layer and a visible stamp",
        "OCR layer and stray lines", "OCR layer, a visible stamp and a border",
        "a scan placed as strips"])
def test_a_scanned_page_is_reported_as_a_scan(tmp_path, kwargs):
    """A scan is refused as a scan: OCR text, a stamp or a border don't make a page
    vector, and image cover (whole or strips) makes it a scan."""
    path = _scan_pdf(tmp_path / "scan.pdf", **kwargs)
    info = tabextract.analyze(path)
    assert (info["extractable"], info["vector"]) == (False, False)
    assert info["reason"] == tabextract.RASTER_REASON
    result = tabextract.extract(path)
    assert result.extractable is False
    assert result.reason == tabextract.RASTER_REASON


def test_an_engraved_page_over_a_background_image_is_still_vector(tmp_path):
    """Drawn lines and visible text over a page-sized image is an engraving on
    a paper texture, not a scan."""
    path = _scan_pdf(tmp_path / "textured.pdf", visible_text="0 2 3", draw_lines=True)
    with fitz.open(path) as doc:
        assert tabextract.raster._page_is_raster(doc[0]) is False


def test_the_engraved_fixtures_are_not_scans(extractable_pdf, non_extractable_pdf):
    for path in (extractable_pdf, non_extractable_pdf):
        with fitz.open(path) as doc:
            assert not any(tabextract.raster._page_is_raster(page) for page in doc)


_WEB_DIR = Path(__file__).resolve().parents[2] / "web"


def _js_string_constant(source, name):
    """The value of `const NAME = "..." + "...";` in a JavaScript file."""
    match = re.search(rf"const {name} =(.*?);\n", source, re.S)
    assert match, f"{name} is no longer defined"
    return "".join(json.loads(lit) for lit in re.findall(r'"(?:[^"\\]|\\.)*"', match.group(1)))


def test_the_web_checks_copies_of_the_standing_warnings_verbatim():
    """check-warning-patterns.mjs's hand-copied server sentences match the server's
    text, or that check stays green while the real sentence goes unclassified."""
    source = (_WEB_DIR / "scripts" / "check-warning-patterns.mjs").read_text(encoding="utf-8")
    assert _js_string_constant(source, "TUPLET_WARNING") == tabextract.report._TUPLET_WARNING
    assert _js_string_constant(source, "TIE_WARNING") == tabextract.report._TIE_WARNING
    fixture = (_WEB_DIR / "tests" / "browser" / "fixtures" / "transcription-warnings.js").read_text(
        encoding="utf-8")
    assert json.dumps(tabextract.report._TIE_WARNING) in fixture


@pytest.mark.parametrize("name", ("notation_and_tab", "tab_only", "fake_music_font",
                                  "tuplet_and_tie"))
def test_warnings_carry_no_issue_numbers_or_api_advice(name, engraved):
    """Warnings are for a reader: no issue numbers, and no time_signature advice (the
    score view can't pass one)."""
    result = tabextract.extract(engraved(name))
    assert result.warnings
    for warning in result.warnings:
        assert not re.search(r"issue #\d", warning), warning
        assert "time_signature" not in warning, warning


def test_fret_confidence_is_high_only_when_no_note_was_left_out():
    assert tabextract.report._fret_confidence(None, 100, 0) == tabextract.report._FRET_HIGH


def test_fret_confidence_drops_to_medium_then_low_with_the_missing_share():
    medium = tabextract.report._fret_confidence(None, 95, 5)
    assert medium.startswith("medium - read directly from vector text spans")
    assert "5 more note(s) are shown in the notation than reached the transcription" in medium
    # 10 of 100 is the threshold and stays medium.
    assert tabextract.report._fret_confidence(None, 90, 10).startswith("medium")
    assert tabextract.report._fret_confidence(None, 89, 11).startswith("low")


def test_fret_confidence_keeps_a_lost_system_caveat_and_adds_the_missing_notes():
    discard = "medium - read directly from vector text spans, but 1 staff-sized group was skipped"
    assert tabextract.report._fret_confidence(discard, 100, 0) == discard
    combined = tabextract.report._fret_confidence(discard, 50, 50)
    assert combined.startswith("low - read directly from vector text spans, but 1 staff-sized")
    assert combined.endswith("had no fret number to match in the tab")


def _without_tab_digits(monkeypatch, count):
    """Extraction with `count` fret numbers removed from the first tab staff
    of page 1 (after its first), so the noteheads above them find none."""
    real = tabextract.frets._extract_digit_tokens

    def fewer(page):
        tokens = real(page)
        if page.number != 0:
            return tokens
        tab = next(s for s in tabextract.staves._detect_staves(page)[0] if s.kind == "tab")
        on_tab = sorted((t for t in tokens if tab.top - 3 <= t.yc <= tab.bottom + 3),
                        key=lambda t: t.x0)
        gone = {id(t) for t in on_tab[1:1 + count]}
        return [t for t in tokens if id(t) not in gone]

    monkeypatch.setattr(tabextract.pipeline, "_extract_digit_tokens", fewer)


@pytest.mark.parametrize("removed, word", [(1, "medium"), (2, "medium"), (4, "low")])
def test_a_real_extraction_missing_notes_lowers_the_fret_confidence(
        engraved, monkeypatch, removed, word):
    """Each fret number removed leaves a note unwritten; medium for a few, low past a tenth."""
    whole = tabextract.extract(engraved("notation_and_tab"))
    assert whole.confidence["frets"] == tabextract.report._FRET_HIGH
    _without_tab_digits(monkeypatch, removed)
    result = tabextract.extract(engraved("notation_and_tab"))
    assert result.notes == whole.notes - removed
    assert result.noteheads_unmatched == removed
    assert result.confidence["frets"].startswith(word + " - ")
    assert f"{removed} more note(s) are shown in the notation" in result.confidence["frets"]


def test_a_spare_digit_in_one_bar_does_not_cover_a_note_missing_from_another():
    """Netting happens inside a bar. A chord read as two onsets stays in one
    bar, so a spare digit elsewhere is a different note, not this one."""
    lost = _measure_full([], [_note_event(120.0, 4, stem="up")], budget=4.0)
    spare = _measure_full([_col(118.0, (1, "3"), (2, "5"))],
                          [_note_event(120.0, 4, stem="up")], budget=4.0)
    assert lost[2] == 1 and lost[6] == 1, "the notehead found nothing, and nothing covers it"
    assert spare[2] == 0 and spare[6] == 0, "a second digit at the onset is kept, not lost"
    assert lost[6] + spare[6] == 1


def test_a_cover_page_over_a_full_bleed_image_still_names_the_tuning_and_tempo(
        tmp_path, extractable_pdf):
    """A cover printed over a full-bleed image, with a rule or two drawn on it,
    is skipped as music - but the tuning and tempo it prints are still read."""
    doc = fitz.open(extractable_pdf)
    cover = doc.new_page(0, width=doc[0].rect.width, height=doc[0].rect.height)
    pix = fitz.Pixmap(fitz.csGRAY, fitz.IRect(0, 0, 200, 260), False)
    pix.clear_with(200)
    cover.insert_image(cover.rect, pixmap=pix, keep_proportion=False)
    cover.draw_line((60, 140), (540, 140))
    cover.draw_line((60, 150), (540, 150))
    cover.insert_text((72, 120), "Tuning: Drop D", fontsize=14)
    cover.insert_text((72, 180), "Moderato = 132", fontsize=12)
    path = tmp_path / "with_cover.pdf"
    doc.save(path)
    doc.close()

    with fitz.open(path) as check:
        assert tabextract.raster._page_is_raster(check[0]) is True
    plain = tabextract.extract(extractable_pdf)
    result = tabextract.extract(path)
    assert result.extractable
    assert any(w.startswith("page 1 is a scanned image") for w in result.warnings)
    assert result.tuning_label == "Drop D" != plain.tuning_label
    assert result.tuning == tabextract.DROP_D_TUNING
    assert result.tempo == 132 != plain.tempo
    assert result.bars == plain.bars


def test_overlapping_images_cover_the_page_once():
    page_rect = fitz.Rect(0, 0, 100, 100)
    half = fitz.Rect(0, 0, 100, 50)
    assert tabextract.raster._union_area([half, half, half]) == abs(half)
    assert tabextract.raster._union_area([half, fitz.Rect(0, 50, 100, 100)]) == abs(page_rect)
    assert tabextract.raster._union_area([fitz.Rect(0, 0, 60, 60), fitz.Rect(40, 40, 100, 100)]) == (
        3600 + 3600 - 400)
    assert tabextract.raster._union_area([]) == 0
