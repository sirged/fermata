"""Unit tests for the glyph rhythm decoder's primitives, on explicit geometry
rather than a PDF: the question is which primitive a notehead attached to."""
import collections
import io
import struct

import pytest

from fermata import glyph_rhythm as G, tabextract


class _P:
    """Stand-in for a pymupdf Point."""

    __slots__ = ("x", "y")

    def __init__(self, x, y):
        self.x = x
        self.y = y


def _ev(category, x0, y0, x1, y1, gid=0, family="Maestro"):
    return G.GlyphEvent(family, gid, category, (x0, y0, x1, y1), 0)


REF = G.REFERENCE_STAFF_SPACING  # 5.125pt


def _tol(spacing=REF, staff_height=None, staff_width=500.0):
    if staff_height is None:
        staff_height = spacing * 4
    return G.tolerances._Tol(spacing, staff_height, staff_width)


# Maestro fingerprint


def _embedded_maestro_bytes(pdf_path):
    """The raw bytes of the first embedded font named Maestro in a PDF."""
    import pymupdf as fitz

    doc = fitz.open(pdf_path)
    try:
        for pno in range(doc.page_count):
            for f in doc[pno].get_fonts(full=True):
                if f[3].split("+")[-1] != "Maestro":
                    continue
                content = doc.extract_font(f[0])
                if isinstance(content, tuple):
                    content = content[-1]
                if content:
                    return bytes(content)
    finally:
        doc.close()
    return None


def test_fingerprint_accepts_the_calibrated_library_font(score_a_pdf):
    """The real thing must pass, or the check is just an outage."""
    TTFont = pytest.importorskip("fontTools.ttLib").TTFont
    raw = _embedded_maestro_bytes(score_a_pdf)
    assert raw, "expected an embedded Maestro in the reference file"
    ok, detail = G.maestro_fingerprint_ok(TTFont(io.BytesIO(raw), fontNumber=0))
    assert ok, detail
    # and it must be based on real evidence, not an empty-set vacuous pass
    assert "match" in detail


def test_fingerprint_rejects_altered_glyph_outlines(score_a_pdf):
    """A font named "Maestro" without the calibrated outlines is refused."""
    TTFont = pytest.importorskip("fontTools.ttLib").TTFont
    raw = _embedded_maestro_bytes(score_a_pdf)
    assert raw

    tt = TTFont(io.BytesIO(raw), fontNumber=0)
    order = tt.getGlyphOrder()
    glyf = tt["glyf"]
    # swap two filled glyphs: what another subsetting path produces
    a, b = order[157], order[199]  # notehead_filled <-> notehead_half
    glyf[a], glyf[b] = glyf[b], glyf[a]
    buf = io.BytesIO()
    tt.save(buf)
    buf.seek(0)

    ok, detail = G.maestro_fingerprint_ok(TTFont(buf, fontNumber=0))
    assert not ok
    assert "differ from the calibrated Maestro subset" in detail


def test_fingerprint_rejects_when_every_digest_disagrees():
    """Pure comparison logic, no library needed."""
    class _FakeTT:
        pass

    bogus = {gid: "0" * 32 for gid in G.MAESTRO_GID_MAP}
    real = {157: "a" * 32, 13: "b" * 32, 52: "c" * 32, 199: "d" * 32, 40: "e" * 32}

    def fake_digests(tt, gids):
        return real

    original = G.fonts._glyf_digests
    G.fonts._glyf_digests = fake_digests
    try:
        ok, detail = G.maestro_fingerprint_ok(_FakeTT(), digests=bogus)
        assert not ok
        assert "differ" in detail
        # ...and accepts when they agree
        ok2, _ = G.maestro_fingerprint_ok(_FakeTT(), digests=dict(real))
        assert ok2
    finally:
        G.fonts._glyf_digests = original


def test_fingerprint_needs_enough_evidence_to_bless_a_font():
    """One or two matching outlines don't prove the calibrated subset."""
    class _FakeTT:
        pass

    real = {157: "a" * 32}
    original = G.fonts._glyf_digests
    G.fonts._glyf_digests = lambda tt, gids: real
    try:
        ok, detail = G.maestro_fingerprint_ok(_FakeTT(), digests=dict(real))
        assert not ok
        assert "need" in detail
    finally:
        G.fonts._glyf_digests = original


# A renamed Maestro resource is still recognised (issue #154)


class _FakeFontDoc:
    """Just enough of a pymupdf Document to extract a font resource's bytes."""

    def __init__(self, content_by_xref):
        self._content = content_by_xref

    def extract_font(self, xref):
        return self._content[xref]


def test_a_renamed_maestro_is_still_loaded_by_its_fingerprint(score_a_pdf):
    """Real Maestro bytes under a generic resource name (named=False, as
    score_ah's 'CIDFont+F1') are recognised by fingerprint."""
    raw = _embedded_maestro_bytes(score_a_pdf)
    assert raw, "expected an embedded Maestro in the reference file"

    mf, warn = G.fonts._load_one_font(_FakeFontDoc({11: raw}), xref=11, base="F1",
                                ext="ttf", named=False)
    assert mf is not None, warn
    assert warn is None
    assert mf.family == "Maestro"
    # read through the same calibrated GID map as a correctly named Maestro
    assert mf.category(157) == "notehead_filled"


def test_load_music_fonts_recognises_a_renamed_maestro_resource(score_a_pdf):
    """load_music_fonts files a renamed Maestro under the renamed key, which is
    what extract_glyph_events looks candidates up by."""
    raw = _embedded_maestro_bytes(score_a_pdf)
    assert raw

    doc = _FakeFontDoc({11: raw})

    class _FakePage:
        parent = doc

        def get_fonts(self, full=True):
            # (xref, ext, ftype, basefont, name, encoding, flags), as score_ah reports it
            return [(11, "ttf", "Type0", "CIDFont+F1", "F1", "Identity-H", 0)]

    fonts, warnings = G.load_music_fonts(doc, _FakePage())
    assert warnings == []
    assert list(fonts) == ["F1"], f"expected the renamed resource as the key, got {list(fonts)}"
    assert len(fonts["F1"]) == 1
    assert fonts["F1"][0].family == "Maestro"


def test_an_unrelated_renamed_font_is_not_mistaken_for_maestro(engraved):
    """A real non-Maestro TrueType font (FreeSans) under an unknown name is
    ignored without a warning; see _load_one_font on why."""
    import pymupdf as fitz

    doc = fitz.open(engraved("notation_and_tab"))
    try:
        xref = None
        for f in doc[0].get_fonts(full=True):
            if f[3].split("+")[-1] == "FreeSans":
                xref = f[0]
                break
        assert xref is not None, "expected the notation_and_tab fixture to embed FreeSans"

        mf, warn = G.fonts._load_one_font(doc, xref=xref, base="F12", ext="ttf", named=False)
        assert mf is None
        assert warn is None
    finally:
        doc.close()


def test_a_generically_renamed_font_resource_still_draws_glyph_events_on_every_page(score_ah_pdf):
    """score_ah's generically named Maestro yields glyph events on all 3 pages,
    and its segno."""
    import pymupdf as fitz

    doc = fitz.open(score_ah_pdf)
    try:
        assert doc.page_count == 3, (
            "the reference score is expected to be exactly 3 pages - if this "
            "fails, the wrong file is configured as the score_ah fixture")
        counts = [len(G.extract_glyph_events(doc[pno]).events)
                  for pno in range(doc.page_count)]
        assert all(c > 0 for c in counts), (
            f"expected non-zero glyph events on every page, got {counts}")
        categories = collections.Counter(
            ev.category
            for pno in range(doc.page_count)
            for ev in G.extract_glyph_events(doc[pno]).events)
        assert categories["notehead_filled"] > 0
        assert categories["segno"] == 1
    finally:
        doc.close()


# Stem / barline discrimination


def test_barline_is_not_mistaken_for_a_stem():
    """A barline reaches the outer staff lines; read as a stem, it would turn a
    nearby rest into a flag."""
    tol = _tol()
    top, bottom = 100.0, 100.0 + REF * 4
    # barline: both ends on the outer staff lines (measured offset ~0.03pt)
    assert G.primitives._is_barline(top + 0.03, bottom + 0.03, top, bottom, tol)
    # a down-stem to a beam just below the staff: similar span, misses both lines by ~1pt
    assert not G.primitives._is_barline(top + 0.88, bottom + 1.30, top, bottom, tol)
    # ordinary stem inside the staff
    assert not G.primitives._is_barline(top + 5.0, bottom - 2.0, top, bottom, tol)


# Beam geometry


def _quad(x0, y0, x1, y1, thickness):
    """A beam-shaped filled parallelogram from (x0,y0) to (x1,y1)."""
    return [
        _P(x0, y0), _P(x1, y1), _P(x1, y1 + thickness), _P(x0, y0 + thickness), _P(x0, y0),
    ]


def test_beam_carries_interpolated_end_ys_not_a_bbox_centre():
    """A slanted beam's bbox centre is far from its y at either end, where stems meet it."""
    tol = _tol()
    beam = G.primitives._beam_from_contour(_quad(100.0, 200.0, 185.0, 216.7, 2.0), tol)
    assert beam is not None
    # centreline at each end, not the bbox centre (~209.35)
    assert beam.y_at_x0 == pytest.approx(201.0, abs=0.6)
    assert beam.y_at_x1 == pytest.approx(217.7, abs=0.6)
    assert G.beam_y_at(beam, 100.0) == pytest.approx(beam.y_at_x0, abs=0.01)
    assert G.beam_y_at(beam, 185.0) == pytest.approx(beam.y_at_x1, abs=0.01)
    mid = G.beam_y_at(beam, 142.5)
    assert beam.y_at_x0 < mid < beam.y_at_x1


def test_slanted_beam_is_counted_at_both_ends_of_the_group():
    tol = _tol()
    beam = G.primitives._beam_from_contour(_quad(100.0, 200.0, 185.0, 216.7, 2.0), tol)
    assert beam is not None
    # up-stems: notehead below, free (beam) end above
    first = G.Stem(100.0, 201.0, 230.0)
    last = G.Stem(185.0, 217.7, 246.0)
    assert G.stems._beam_count_near([beam], first, notehead_yc=230.0, tol=tol) == 1
    assert G.stems._beam_count_near([beam], last, notehead_yc=246.0, tol=tol) == 1


def _stack(stem_x, tip_y, levels, pitch, width=40.0, thickness=1.9):
    """A beam group: `levels` strokes from the stem's tip, stacking at signed
    `pitch` (positive toward larger y, for an up-stem)."""
    tol = _tol()
    out = []
    for i in range(levels):
        y = tip_y + i * pitch
        beam = G.primitives._beam_from_contour(
            _quad(stem_x, y, stem_x + width, y, thickness), tol)
        assert beam is not None
        out.append(beam)
    return sorted(out, key=lambda b: b.x0)


def test_a_beam_group_is_counted_to_its_full_depth():
    """The nth stroke is (n-1) pitches in from the tip: at the library's 0.75
    space pitch the third is at 1.5, outside beam_y_tol (1.17), and still counts."""
    tol = _tol()
    pitch = 0.75 * REF
    # down-stem: notehead above, free end below, group stacking back up
    for levels in (1, 2, 3, 4):
        beams = _stack(100.0, 260.0, levels, -pitch)
        stem = G.Stem(100.0, 230.0, 260.0)
        assert G.stems._beam_count_near(beams, stem, notehead_yc=230.0, tol=tol) == levels
    # and the same group under an up-stem, stacking the other way
    for levels in (1, 2, 3, 4):
        beams = _stack(100.0, 200.0, levels, pitch)
        stem = G.Stem(100.0, 200.0, 230.0)
        assert G.stems._beam_count_near(beams, stem, notehead_yc=230.0, tol=tol) == levels


def test_a_beam_offset_inside_tolerance_that_rounds_outside_is_still_counted():
    """The offset is compared before rounding (to 0.1pt): 5.9711pt is inside
    5.99625pt at REF but rounds to 6.0, which would cost the stem its only level."""
    tol = _tol()
    free_y = 260.0
    notehead_yc = 230.0
    stem = G.Stem(100.0, notehead_yc, free_y)
    offset = 5.9711
    assert offset < tol.beam_y_tol
    assert round(offset, 1) > tol.beam_y_tol
    thickness = 1.9
    # _beam_from_contour averages in the closing point, so offset y0 by
    # thickness/3 to put the centreline exactly `offset` from the tip.
    y0 = free_y - offset - thickness / 3  # down-stem: inward runs toward smaller y
    beam = G.primitives._beam_from_contour(_quad(100.0, y0, 113.0, y0, thickness), tol)
    assert beam is not None
    assert G.beam_y_at(beam, 100.0) == pytest.approx(free_y - offset, abs=1e-6)
    assert G.stems._beam_count_near([beam], stem, notehead_yc=notehead_yc, tol=tol) == 1


def test_a_beam_that_starts_nowhere_near_the_tip_is_still_not_this_stem_s():
    """A stack is followed inward only from the tip: other voices' beams cross
    stems constantly."""
    tol = _tol()
    stem = G.Stem(100.0, 230.0, 260.0)
    # a lone stroke well inside the stem, with nothing at the tip
    stray = _stack(100.0, 260.0 - 3.5 * REF, 1, -0.75 * REF)
    assert G.stems._beam_count_near(stray, stem, notehead_yc=230.0, tol=tol) == 0
    # and a stroke that neither continues the group nor sits at the tip isn't added
    anchored = _stack(100.0, 260.0, 2, -0.75 * REF)
    assert G.stems._beam_count_near(anchored + stray, stem,
                              notehead_yc=230.0, tol=tol) == 2


def test_staff_line_shaped_rect_is_not_a_beam():
    """Exporters draw staff lines as thin filled rects
    (tabextract.staves._long_horizontal_segments); one must not pass as a beam."""
    tol = _tol(staff_width=500.0)
    # a staff-line-wide dark rect must be rejected on width...
    wide = G.primitives._beam_from_contour(_quad(50.0, 200.0, 500.0, 200.0, 0.5), tol)
    assert wide is None
    # ...while a real beam of ordinary width is still accepted
    normal = G.primitives._beam_from_contour(_quad(100.0, 200.0, 113.0, 200.0, 2.0), tol)
    assert normal is not None


def test_beam_detection_short_circuits_oversized_contours():
    """A beam is one quad. A 200-point decorative contour is not, and must
    not cost an O(n^2) all-pairs scan just to be rejected."""
    tol = _tol()
    big = [_P(100.0 + i * 0.2, 200.0 + (i % 3)) for i in range(200)]
    assert G.primitives._beam_from_contour(big, tol) is None


# Stem selection


def test_note_keeps_its_own_plain_stem_against_a_neighbours_beam():
    """A quarter keeps its own zero-count stem against a neighbour's beamed one."""
    tol = _tol()
    yc = 200.0
    # notehead spanning x 96..103; its own up-stem sits on the right edge
    own = G.Stem(103.0, 175.0, 200.5)
    # another voice's beamed down-stem on the left edge, from a notehead a step
    # lower, so its near end is further in y
    other = G.Stem(96.2, 206.0, 228.0)
    chosen = G.stems._best_stem([other, own], [96.2, 103.0], 96.0, 103.0, yc, tol)
    assert chosen == own


def test_stem_selection_prefers_the_closest_candidate():
    tol = _tol()
    near = G.Stem(103.0, 176.0, 200.2)
    far = G.Stem(105.9, 176.0, 200.2)
    chosen = G.stems._best_stem([near, far], [103.0, 105.9], 96.0, 103.0, 200.0, tol)
    assert chosen == near


def _best(stems, x0, x1, yc, tol):
    ordered = sorted(stems, key=lambda s: s.x)
    return G.stems._best_stem(ordered, [s.x for s in ordered], x0, x1, yc, tol)


def test_a_melody_note_over_a_chord_keeps_its_own_stem_not_the_chords():
    """A melody quarter over a stem-down chord: the stems differ by 0.16pt in x but a
    staff space in y, so x alone can't rank them."""
    tol = _tol(spacing=4.975)
    yc = 167.253
    ink_x0, ink_x1 = 417.19, 423.72
    own_up = G.Stem(423.398, 149.891, 166.322)       # ends 0.93pt from yc
    chords_down = G.Stem(417.333, 172.992, 206.938)  # ends 5.74pt from yc
    assert abs(chords_down.x - ink_x0) < abs(own_up.x - ink_x1), (
        "the losing stem really is the nearer one in x")
    assert _best([own_up, chords_down], ink_x0, ink_x1, yc, tol) == own_up


def test_an_up_stem_is_not_measured_from_the_advance_width():
    """Opus's notehead box overhangs its ink 0.324 spaces on the right, so stems
    are measured from the ink edges (score_d, page 2, measure 11)."""
    tol = _tol(spacing=5.05)
    yc = 548.382
    box_x0, box_x1 = 89.16, 97.67
    ink_x0, ink_x1 = 89.16, 96.04
    own_up = G.Stem(95.92, 533.452, 547.606)
    chords_down = G.Stem(89.316, 554.211, 584.878)
    head = G.GlyphEvent("Opus", 210, "notehead_filled",
                        (box_x0, yc - 10.0, box_x1, yc + 10.0), 0,
                        baseline_y=yc, ink=(yc - 2.5, yc + 2.5),
                        ink_x=(ink_x0, ink_x1))
    assert head.stem_edges == (ink_x0, ink_x1)
    assert box_x1 - ink_x1 > 0.3 * tol.spacing, "the side bearing under test"
    assert _best([own_up, chords_down], *head.stem_edges, yc, tol) == own_up


def test_a_notehead_with_no_readable_outline_still_uses_its_metrics_box():
    """An unreadable outline falls back to the metrics box edges."""
    head = G.GlyphEvent("Maestro", 210, "notehead_filled",
                        (96.0, 190.0, 103.0, 210.0), 0, baseline_y=200.0)
    assert head.stem_edges == (96.0, 103.0)
    tol = _tol()
    own = G.Stem(103.0, 175.0, 200.5)
    assert _best([own], *head.stem_edges, 200.0, tol) == own


class _StubFont:
    """One glyph's `glyf` header, as _InkBoxes reads it: five int16s of
    (numberOfContours, xMin, yMin, xMax, yMax) at 1000 units per em."""

    def __init__(self, xmin, ymin, xmax, ymax, contours=1):
        self._data = struct.pack(">hhhhh", contours, xmin, ymin, xmax, ymax)

    def getTableData(self, tag):
        assert tag == "glyf"
        return self._data

    def __getitem__(self, tag):
        if tag == "loca":
            return [0, len(self._data)]
        if tag == "head":
            return type("_H", (), {"unitsPerEm": 1000})()
        raise KeyError(tag)


def test_the_ink_reader_answers_for_each_axis_separately():
    """Each axis is refused independently: a vertical stroke has no x extent but
    a good y one, which the half-or-whole rest needs."""
    boxes = G.fonts._InkBoxes(_StubFont(-120, -250, 130, 260))
    assert boxes.xspan(0) == (-0.120, 0.130)
    assert boxes.span(0) == (-0.250, 0.260)
    flat = G.fonts._InkBoxes(_StubFont(40, -250, 40, 260))
    assert flat.xspan(0) is None
    assert flat.span(0) == (-0.250, 0.260)
    absurd = G.fonts._InkBoxes(_StubFont(-120, -32000, 130, 260))
    assert absurd.span(0) is None
    assert absurd.xspan(0) == (-0.120, 0.130)
    # y failing its ordering test doesn't couple into xspan either
    inverted_y = G.fonts._InkBoxes(_StubFont(-120, 260, 130, -250))
    assert inverted_y.span(0) is None
    assert inverted_y.xspan(0) == (-0.120, 0.130)


def test_the_horizontal_ink_scales_out_from_the_glyphs_origin():
    """Page x and font x both grow rightward: a straight scale, no flip."""
    boxes = G.fonts._InkBoxes(_StubFont(-120, -250, 130, 260))
    assert G.events._ink_x_on_page(boxes, 0, 400.0, 20.0) == (400.0 - 2.4, 400.0 + 2.6)
    assert G.events._ink_span_on_page(boxes, 0, 400.0, 20.0) == (400.0 - 5.2, 400.0 + 5.0)
    assert G.events._ink_x_on_page(boxes, 0, None, 20.0) is None
    assert G.events._ink_x_on_page(None, 0, 400.0, 20.0) is None


def test_a_stem_further_in_x_does_not_win_on_a_hair_of_y():
    """A neighbour's stem can end nearer in y (by 0.02 spaces against 0.63 of x);
    weighting each distance by its tolerance keeps the attachment."""
    tol = _tol()
    yc = 246.0
    ink_x0, ink_x1 = 232.08, 238.72
    own_up = G.Stem(238.8, 224.4, 250.5)        # touching the right edge
    neighbours_up = G.Stem(228.85, 224.4, 245.3)  # 3.2pt clear of the left edge
    assert abs(neighbours_up.y1 - yc) < abs(own_up.y1 - yc), (
        "the losing stem really is the nearer one in y")
    assert _best([own_up, neighbours_up], ink_x0, ink_x1, yc, tol) == own_up


# Flag counting


def test_opus_shared_flag_rest_glyph_counts_as_a_flag():
    """Opus draws an eighth's hook with its quarter-rest glyph (uniF0CE), which
    decode_note_events skips as a rest beside a stem, so it must count as a flag."""
    assert "flag8_or_rest_quarter" in G.FLAG_HOOKS
    assert G.FLAG_HOOKS["flag8_or_rest_quarter"] == 1
    tol = _tol()
    stem = G.Stem(103.0, 175.0, 200.5)  # up-stem, free end at y=175
    flag = _ev("flag8_or_rest_quarter", 103.0, 172.0, 108.0, 180.0, family="Opus")
    hooks = G.stems._flag_count_near([flag], [flag.xc], stem, notehead_yc=200.0, tol=tol)
    assert hooks == 1
    # flag16 still counts as two halvings
    f16 = _ev("flag16", 103.0, 172.0, 108.0, 180.0)
    assert G.stems._flag_count_near([f16], [f16.xc], stem, 200.0, tol) == 2


# Augmentation dots


def test_one_dot_belongs_to_exactly_one_note():
    """A dot sits half a space off its line, so the y window can't separate two
    voices a step apart; each dot goes to one note."""
    tol = _tol()
    upper = _ev("notehead_half", 96.0, 197.0, 103.0, 203.0)   # yc 200
    lower = _ev("notehead_half", 96.0, 202.0, 103.0, 208.0)   # yc 205
    dot = _ev("dot", 105.0, 203.0, 107.0, 205.0)              # yc 204 - lower's
    counts, no_cand, eliminated = G.dots._assign_dots([upper, lower], [dot], tol)
    assert counts[id(lower)] == 1
    assert counts.get(id(upper), 0) == 0
    assert sum(counts.values()) == 1
    assert no_cand == 0 and eliminated == 0


def test_double_dot_is_still_read_when_two_dots_really_are_there():
    tol = _tol()
    head = _ev("notehead_half", 96.0, 197.0, 103.0, 203.0)  # yc 200
    d1 = _ev("dot", 104.0, 199.0, 106.0, 201.0)
    d2 = _ev("dot", 107.0, 199.0, 109.0, 201.0)
    counts, no_cand, eliminated = G.dots._assign_dots([head], [d1, d2], tol)
    assert counts[id(head)] == 2
    assert no_cand == 0 and eliminated == 0


# Staff-space tolerances


@pytest.mark.parametrize("spacing", [2.0, 5.125, 12.0])
def test_geometry_decodes_the_same_at_any_staff_size(spacing):
    """Every tolerance is in staff spaces, so a scaled engraving decodes the same."""
    k = spacing / REF
    tol = _tol(spacing, staff_width=500.0 * k)
    # a beam and its stem, both scaled by k
    beam = G.primitives._beam_from_contour(
        _quad(100.0 * k, 200.0 * k, 113.0 * k, 202.6 * k, 2.0 * k), tol)
    assert beam is not None, f"beam lost at spacing {spacing}"
    stem = G.Stem(100.0 * k, 201.0 * k, 226.0 * k)
    assert G.stems._beam_count_near([beam], stem, notehead_yc=226.0 * k, tol=tol) == 1
    # ...and the stem attaches to its notehead at any size
    chosen = G.stems._best_stem([stem], [stem.x], 94.0 * k, 100.0 * k, 226.0 * k, tol)
    assert chosen == stem


def test_tolerances_scale_linearly_with_spacing():
    small = _tol(2.0)
    big = _tol(20.0)
    assert big.stem_x_tol == pytest.approx(small.stem_x_tol * 10)
    assert big.dot_x_tol == pytest.approx(small.dot_x_tol * 10)
    assert big.beam_min_thickness == pytest.approx(small.beam_min_thickness * 10)


def test_tolerances_fall_back_to_the_reference_spacing_when_unknown():
    """A degenerate staff must not produce zero-width tolerances (which would
    match nothing) or a division by zero."""
    for bad in (0, None, -1):
        tol = G.tolerances._Tol(bad)
        assert tol.spacing == G.REFERENCE_STAFF_SPACING
        assert tol.stem_x_tol > 0


# Time signature validation


def test_time_signature_validity_matches_the_api_rule():
    assert G.time_signature_is_valid((4, 4))
    assert G.time_signature_is_valid((12, 16))
    assert G.time_signature_is_valid((7, 8))
    # the denominator must be a power of two; alphaTab throws on \ts 3 12
    assert not G.time_signature_is_valid((3, 12))
    assert not G.time_signature_is_valid((1, 28))
    assert not G.time_signature_is_valid((4, 0))
    assert not G.time_signature_is_valid((0, 4))
    assert not G.time_signature_is_valid((33, 4))
    assert not G.time_signature_is_valid(None)


def test_digit_clusters_do_not_merge_vertically_stacked_digits():
    """A numerator digit in the denominator band isn't merged by x-gap with the
    denominator (1/16 as 116 reaches \\ts unrenderable)."""
    # two digits at the same x but different rows: never one number
    top = _ev("digit1", 60.0, 210.0, 66.0, 224.0)
    bottom = _ev("digit6", 60.4, 220.0, 66.4, 234.0)
    clusters = G.meter._group_digit_clusters([top, bottom])
    assert len(clusters) == 2
    # two digits side by side on the same row: one number
    left = _ev("digit1", 60.0, 210.0, 66.0, 224.0)
    right = _ev("digit2", 66.2, 210.0, 74.0, 224.0)
    clusters2 = G.meter._group_digit_clusters([left, right])
    assert len(clusters2) == 1
    assert G.meter._cluster_value(clusters2[0]) == 12


def test_unusable_signature_is_reported_as_not_detected():
    """A digit grouping that isn't a real meter is "not detected" and never reaches \\ts."""
    mid = 224.0
    window = [
        _ev("digit3", 60.0, 212.0, 66.0, 220.0),   # numerator, yc 216
        _ev("digit1", 60.0, 226.0, 66.0, 232.0),   # denominator "1"
        _ev("digit2", 66.2, 226.0, 72.2, 232.0),   # denominator "2" -> 12
    ]
    ts, reason = G.meter._signature_from_window(window, mid)
    assert ts is None
    assert "not a usable time signature" in reason


def test_valid_stacked_signature_is_still_read():
    mid = 224.0
    window = [
        _ev("digit1", 60.0, 212.0, 66.0, 220.0),
        _ev("digit2", 66.2, 212.0, 74.0, 220.0),   # numerator 12
        _ev("digit8", 62.0, 226.0, 70.0, 234.0),   # denominator 8
    ]
    ts, reason = G.meter._signature_from_window(window, mid)
    assert ts == (12, 8)


# Calibrated table completeness (issue #84): an unrecognised glyph must never
# become a confident wrong answer.


def test_opus_digit_map_covers_all_ten_digits_by_the_confirmed_naming_rule():
    """Opus names its digits "uniF03X" (confirmed on 2, 3, 4, 6, 8 in the library);
    a missing '1' would read a 12/8 as 2/8."""
    for d in range(10):
        name = f"uniF03{d}"
        assert name in G.OPUS_NAME_MAP, f"{name} (digit{d}) missing from OPUS_NAME_MAP"
        assert G.OPUS_NAME_MAP[name] == f"digit{d}"


def test_opus_font_resolves_a_previously_unmapped_digit_by_gid():
    """GID to glyph name via the font's glyph order, then OPUS_NAME_MAP; tt=None
    uses MusicFont's fallback for a hand-built resource."""
    mf = G.MusicFont("Opus", xref=1, tt=None)
    mf.glyph_order = ["uniF030", "uniF031", "uniF039"]
    assert mf.category(0) == "digit0"
    assert mf.category(1) == "digit1"
    assert mf.category(2) == "digit9"


def test_opus_12_8_assembles_once_digit1_exists():
    """Opus's PUA digit names resolved through MusicFont.category and stacked
    into 12/8; an unmapped uniF031 would leave (2, 8)."""
    mf = G.MusicFont("Opus", xref=1, tt=None)
    mf.glyph_order = ["uniF031", "uniF032", "uniF038"]
    mid = 224.0
    window = [
        _ev(mf.category(0), 60.0, 212.0, 66.0, 220.0, family="Opus"),   # '1'
        _ev(mf.category(1), 66.2, 212.0, 74.0, 220.0, family="Opus"),   # '2'
        _ev(mf.category(2), 62.0, 226.0, 70.0, 234.0, family="Opus"),   # '8'
    ]
    assert None not in [e.category for e in window]
    ts, reason = G.meter._signature_from_window(window, mid)
    assert ts == (12, 8)


def test_opus_flag16_and_rests_remain_an_acknowledged_gap():
    """No library sample fills these Opus names, so none is guessed (see
    OPUS_NAME_MAP); pinned so the gap isn't silently closed by a guess."""
    assert "flag16" not in G.OPUS_NAME_MAP.values()
    assert "rest16" not in G.OPUS_NAME_MAP.values()
    assert "rest32" not in G.OPUS_NAME_MAP.values()


def test_maestro_digit0_flag32_and_rests_remain_an_acknowledged_gap():
    """Maestro GIDs have no naming rule, so entries no library sample shows stay out."""
    assert "digit0" not in G.MAESTRO_GID_MAP.values()
    assert "flag32" not in G.MAESTRO_GID_MAP.values()
    assert "rest16" not in G.MAESTRO_GID_MAP.values()
    assert "rest32" not in G.MAESTRO_GID_MAP.values()


def test_a_finale_ten_eight_is_refused_rather_than_read_as_one_eight():
    """An unmapped digit refuses the meter rather than letting '1' and '8'
    assemble into a confident (1, 8)."""
    mid = 224.0
    window = [
        _ev("digit1", 60.0, 212.0, 66.0, 220.0),
        _ev(None, 66.2, 212.0, 74.0, 220.0, gid=99),  # the unmapped '0'
        _ev("digit8", 62.0, 226.0, 70.0, 234.0),
    ]
    ts, reason = G.meter._signature_from_window(window, mid)
    assert ts is None, f"a partial digit read must not become a meter - got {ts!r}"
    assert reason.startswith(G.UNREADABLE_DIGIT_REASON), reason
    # and names the glyph by its calibration-table key
    assert "Maestro" in reason and "99" in reason, reason


def test_an_unrecognised_glyph_beside_a_meter_does_not_refuse_it():
    """The meter window also holds clef, key and ornaments, so only an unknown
    glyph inside a digit band refuses it."""
    mid = 224.0
    window = [
        _ev("digit3", 60.0, 212.0, 66.0, 220.0),
        _ev("digit4", 60.0, 226.0, 66.0, 234.0),
        # far right, where an articulation would be: not a digit position
        _ev(None, 140.0, 212.0, 148.0, 220.0),
    ]
    ts, _reason = G.meter._signature_from_window(window, mid)
    assert ts == (3, 4)


def test_an_unrecognised_glyph_among_the_denominator_refuses_too():
    """The refusal is per band: a 4/16 with its '1' unmapped would read as a usable 4/6."""
    mid = 224.0
    window = [
        _ev("digit4", 60.0, 212.0, 66.0, 220.0),
        _ev(None, 58.0, 226.0, 64.0, 234.0),         # the unmapped '1'
        _ev("digit6", 64.2, 226.0, 70.2, 234.0),
    ]
    ts, reason = G.meter._signature_from_window(window, mid)
    assert ts is None, f"got {ts!r}"
    assert reason.startswith(G.UNREADABLE_DIGIT_REASON), reason


# fontTools availability


def test_missing_fonttools_degrades_instead_of_crashing(monkeypatch):
    """glyph_rhythm is imported at server startup, so a missing fontTools must
    degrade decoding, not crash the server."""
    monkeypatch.setattr(G.fonts, "_TTFONT", None)
    monkeypatch.setattr(G.fonts, "_TTFONT_STATE", "missing")
    mf, warn = G.fonts._load_one_font(doc=None, xref=1, base="Maestro", ext="ttf")
    assert mf is None
    assert "fontTools" in warn


def test_non_truetype_embedding_is_refused_by_flavour():
    """The Maestro GID map and the Opus name maps were both calibrated on
    TrueType subsets; a CFF-flavour embed is not covered."""
    mf, warn = G.fonts._load_one_font(doc=None, xref=1, base="Maestro", ext="cff")
    assert mf is None
    assert "cff" in warn


# Stem direction: the signal voices are separated by


def _note(x, y, key):
    return G.NoteEvent(x, y, 1.0, 0, 0, False, "notehead_filled",
                       notehead_kind="notehead_filled", stem_key=key)


def test_stem_direction_comes_from_which_end_overhangs_the_notehead():
    """Page y grows downward; an up-stem overhangs its notehead on the small-y side."""
    # Stems attach at a notehead's edge: up-stem right, down-stem left.
    up = G.Stem(x=54.0, y0=60.0, y1=100.0)      # tip above a notehead at y=100
    down = G.Stem(x=76.0, y0=100.0, y1=140.0)   # tip below a notehead at y=100
    notes = [_note(50.0, 100.0, "u"), _note(80.0, 100.0, "d")]
    G.stems._assign_stem_directions(notes, {"u": up, "d": down})
    assert [n.stem_dir for n in notes] == ["up", "down"]


def test_a_chords_direction_is_not_read_off_one_of_its_noteheads():
    """A chord's one stem runs past every inner member, so direction comes from
    the whole chord, not one notehead."""
    # up-stem chord: noteheads at y=100/110/120, stem on their right from y=60
    stem = G.Stem(x=54.0, y0=60.0, y1=120.0)
    notes = [_note(50.0, y, "c") for y in (100.0, 110.0, 120.0)]
    G.stems._assign_stem_directions(notes, {"c": stem})
    assert [n.stem_dir for n in notes] == ["up", "up", "up"]

    # and the mirror image: down-stem on their left
    stem_d = G.Stem(x=46.0, y0=100.0, y1=160.0)
    notes_d = [_note(50.0, y, "c") for y in (100.0, 110.0, 120.0)]
    G.stems._assign_stem_directions(notes_d, {"c": stem_d})
    assert [n.stem_dir for n in notes_d] == ["down", "down", "down"]


def test_a_notehead_partway_along_a_chord_stem_still_finds_it():
    """_best_stem attaches only at a stem's end, so inner chord members are
    found by the stem passing through them."""
    tol = G.tolerances._Tol(REF)
    stem = G.Stem(x=50.0, y0=60.0, y1=120.0)
    stems, stem_xs = [stem], [stem.x]
    # a notehead centred at y=100: halfway up the stem, nowhere near an end
    assert G.stems._best_stem(stems, stem_xs, 44.0, 50.0, 100.0, tol) is None
    assert G.stems._stem_through_notehead(stems, stem_xs, 44.0, 50.0, 100.0, tol) is stem
    # ...but a notehead the stem does not span is not on it
    assert G.stems._stem_through_notehead(stems, stem_xs, 44.0, 50.0, 200.0, tol) is None


def test_the_chord_threading_lookup_also_narrows_on_opus(monkeypatch):
    """The chord-threading branch uses the same ink edges as the stem-end lookup,
    not Opus's wider metrics box. The library never hits this, so it's built here."""
    tol = _tol(spacing=5.0)
    ink_x0, ink_x1 = 100.0, 110.0
    box_x1 = ink_x1 + 0.324 * tol.spacing  # Opus's right-side bearing
    yc = 115.0
    ev = G.GlyphEvent("Opus", 210, "notehead_filled",
                      (ink_x0, yc - 10.0, box_x1, yc + 10.0), 0,
                      baseline_y=yc, ink=(yc - 2.0, yc + 2.0),
                      ink_x=(ink_x0, ink_x1))
    assert ev.stem_edges == (ink_x0, ink_x1)

    # Reaches the threading branch: clears the box window but not the ink one; an
    # up-stem on the right, so _assign_stem_directions keeps it.
    stem = G.Stem(x=114.5, y0=90.0, y1=130.0)
    assert min(abs(stem.x - ink_x0), abs(stem.x - ink_x1)) > tol.stem_x_tol
    assert min(abs(stem.x - ev.x0), abs(stem.x - ev.x1)) <= tol.stem_x_tol

    page = _BarePage()
    monkeypatch.setattr(
        G.notes, "extract_glyph_events",
        lambda _page: G.PageGlyphs([ev], {"Opus": []}, [], []))
    monkeypatch.setattr(
        G.notes, "extract_stems_beams_curves",
        lambda *a, **k: ([stem], [], []))
    notes, _stats = G.decode_note_events(
        page, 100.0, 120.0, 50.0, 150.0, [100.0, 105.0, 110.0, 115.0, 120.0],
        tol.spacing)
    assert len(notes) == 1
    assert notes[0].stem_key is None, (
        "the ink-edge window must not thread this notehead onto a stem the "
        "wider metrics box would have allowed")


# Coincident duplicate noteheads: a unison shared by two voices (issue #116)


def _coincident_pair(ink_x0=100.0, ink_x1=106.0, yc=115.0):
    """Two GlyphEvents identical in (family, gid, x0, y0): one glyph drawn twice,
    as a unison shared by two voices is engraved."""
    bbox = (ink_x0, yc - 10.0, ink_x1, yc + 10.0)
    kwargs = dict(baseline_y=yc, ink=(yc - 3.0, yc + 3.0), ink_x=(ink_x0, ink_x1))
    a = G.GlyphEvent("Maestro", 210, "notehead_filled", bbox, 0, **kwargs)
    b = G.GlyphEvent("Maestro", 210, "notehead_filled", bbox, 0, **kwargs)
    return a, b


def test_a_coincident_pair_with_two_candidate_stems_binds_one_copy_to_each(monkeypatch):
    """With two opposing candidate stems, the two copies take different stems."""
    ink_x0, ink_x1, yc = 100.0, 106.0, 115.0
    up = G.Stem(x=106.1, y0=95.0, y1=115.3)      # right edge, tip above
    down = G.Stem(x=99.9, y0=114.7, y1=135.0)    # left edge, tip below
    a, b = _coincident_pair(ink_x0, ink_x1, yc)
    page = _BarePage()
    monkeypatch.setattr(
        G.notes, "extract_glyph_events",
        lambda _page: G.PageGlyphs([a, b], {"Maestro": []}, [], []))
    monkeypatch.setattr(
        G.notes, "extract_stems_beams_curves",
        lambda *a2, **k: ([down, up], [], []))
    notes, stats = G.decode_note_events(
        page, 100.0, 120.0, 50.0, 150.0, [100.0, 105.0, 110.0, 115.0, 120.0])
    assert len(notes) == 2
    assert notes[0].stem_key is not None and notes[1].stem_key is not None
    assert notes[0].stem_key != notes[1].stem_key, (
        "each copy of the coincident pair must hang off its OWN stem")
    assert {notes[0].stem_key, notes[1].stem_key} == {G.stems._stem_key(up), G.stems._stem_key(down)}
    assert stats["coincident_split_pairs"] == 1
    assert stats["coincident_unsplit_pairs"] == 0


def test_a_coincident_pair_with_only_one_candidate_stem_stays_bound_and_says_so(monkeypatch):
    """With only one stem near the pair, both stay on it and the case is counted."""
    ink_x0, ink_x1, yc = 100.0, 106.0, 115.0
    up = G.Stem(x=106.1, y0=95.0, y1=115.3)
    a, b = _coincident_pair(ink_x0, ink_x1, yc)
    page = _BarePage()
    monkeypatch.setattr(
        G.notes, "extract_glyph_events",
        lambda _page: G.PageGlyphs([a, b], {"Maestro": []}, [], []))
    monkeypatch.setattr(
        G.notes, "extract_stems_beams_curves",
        lambda *a2, **k: ([up], [], []))
    notes, stats = G.decode_note_events(
        page, 100.0, 120.0, 50.0, 150.0, [100.0, 105.0, 110.0, 115.0, 120.0])
    assert len(notes) == 2
    assert notes[0].stem_key == notes[1].stem_key == G.stems._stem_key(up)
    assert stats["coincident_unsplit_pairs"] == 1
    assert stats["coincident_split_pairs"] == 0


def test_a_runner_up_stem_at_a_different_onset_is_not_this_pairs_other_voice(monkeypatch):
    """A split bass stem at the same x but a different onset belongs to another note,
    so the pair falls to the unsplit path."""
    ink_x0, ink_x1, yc = 100.0, 106.0, 115.0
    # up is closer on both axes than runner, so the ranking isn't left to a tie
    up = G.Stem(x=106.05, y0=95.0, y1=115.1)          # winner: the pair's own up-stem
    runner = G.Stem(x=99.9, y0=114.7, y1=135.0)       # geometrically valid 2nd candidate
    # A distant note whose own stem shares `runner`'s x, standing in for another
    # segment of one long printed stem.
    claim_stem = G.Stem(x=99.9, y0=180.0, y1=200.0)
    other = G.GlyphEvent("Maestro", 210, "notehead_filled",
                         (93.0, yc + 75.0, 99.9, yc + 95.0), 0,
                         baseline_y=199.0, ink=(196.5, 201.5), ink_x=(93.0, 99.9))
    a, b = _coincident_pair(ink_x0, ink_x1, yc)
    page = _BarePage()
    monkeypatch.setattr(
        G.notes, "extract_glyph_events",
        lambda _page: G.PageGlyphs([a, b, other], {"Maestro": []}, [], []))
    # stem_xs must be sorted ascending (see _bounds)
    monkeypatch.setattr(
        G.notes, "extract_stems_beams_curves",
        lambda *a2, **k: (sorted([runner, up, claim_stem], key=lambda s: s.x), [], []))
    notes, stats = G.decode_note_events(
        page, 100.0, 220.0, 50.0, 150.0, [100.0, 105.0, 110.0, 115.0, 120.0])
    pair_notes = [n for n in notes if n.x == a.xc]
    assert len(pair_notes) == 2
    assert pair_notes[0].stem_key == pair_notes[1].stem_key == G.stems._stem_key(up), (
        "the runner-up belongs to the other note's onset and must be refused")
    assert stats["coincident_unsplit_pairs"] == 1
    assert stats["coincident_split_pairs"] == 0


def test_a_stem_whose_side_contradicts_its_overhang_is_not_believed():
    """An up-stem leaves its notehead at the right edge, a down-stem at the left;
    a stem on the wrong side for its overhang is a neighbour's and is dropped."""
    contradictory = G.Stem(x=44.0, y0=65.0, y1=100.0)  # left of the head, points up
    n = _note(48.0, 100.0, "c")
    G.stems._assign_stem_directions([n], {"c": contradictory})
    assert n.stem_dir is None
    assert n.stem_key is None, "and it must not group with that stem either"

    # a genuine right-edge up-stem is still believed
    own = G.Stem(x=52.0, y0=65.0, y1=100.0)
    m = _note(48.0, 100.0, "own")
    G.stems._assign_stem_directions([m], {"own": own})
    assert m.stem_dir == "up"

    # ...as is a genuine left-edge down-stem
    down = G.Stem(x=44.0, y0=100.0, y1=135.0)
    d = _note(48.0, 100.0, "d")
    G.stems._assign_stem_directions([d], {"d": down})
    assert d.stem_dir == "down"


def test_a_seconds_chord_keeps_its_stem_despite_one_displaced_notehead():
    """A second displaces one notehead across the stem, so the side test uses the group's mean."""
    stem = G.Stem(x=52.0, y0=60.0, y1=110.0)
    members = [_note(48.0, 110.0, "c"), _note(48.0, 105.0, "c"),
               _note(57.0, 100.0, "c")]  # the displaced one, right of the stem
    G.stems._assign_stem_directions(members, {"c": stem})
    assert [m.stem_dir for m in members] == ["up", "up", "up"]


# Key signature

# One synthetic notation staff: five lines 5pt apart, top 200, bottom 220,
# middle 210. A clef at x 50-66, then the key signature, then the meter.
_KS_TOP, _KS_BOTTOM, _KS_MID = 200.0, 220.0, 210.0


def _ks_clef(x0=50.0):
    return _ev("clef", x0, 200.0, x0 + 16.0, 220.0)


def _ks_meter(x0=110.0):
    """A stacked 4/4 at one x, either side of the middle line."""
    return [
        _ev("digit4", x0, 200.0, x0 + 7.0, 209.0),
        _ev("digit4", x0, 211.0, x0 + 7.0, 220.0),
    ]


def _ks_sharps(count, x0=70.0, step=7.0):
    return [_ev("sharp", x0 + i * step, 203.0, x0 + i * step + 5.0, 213.0)
            for i in range(count)]


def _decode_ks(events, monkeypatch):
    page = object()
    monkeypatch.setattr(
        G.meter, "extract_glyph_events",
        lambda _page: G.PageGlyphs(list(events), {"Opus": []}, [], []))
    return G.decode_key_signature(page, _KS_TOP, _KS_BOTTOM, 48.0, 5.0)


def test_key_signature_reads_the_accidentals_between_clef_and_meter(monkeypatch):
    events = [_ks_clef()] + _ks_sharps(4) + _ks_meter()
    fifths, why = _decode_ks(events, monkeypatch)
    assert fifths == 4
    assert "4 accidental glyph" in why


def test_key_signature_counts_flats_as_negative_fifths(monkeypatch):
    flats = [_ev("flat", 70.0 + i * 7.0, 203.0, 75.0 + i * 7.0, 213.0) for i in range(3)]
    events = [_ks_clef()] + flats + _ks_meter()
    fifths, _why = _decode_ks(events, monkeypatch)
    assert fifths == -3


def test_an_octave_transposing_clef_digit_is_not_a_meter_boundary(monkeypatch):
    """An octave clef's small 8 is a digit at the clef; only a stacked pair is a
    meter, or the window collapses and the key reads a confident 0."""
    transposing_8 = _ev("digit8", 54.0, 221.0, 60.0, 229.0)  # under the clef
    events = [_ks_clef(), transposing_8] + _ks_sharps(4) + _ks_meter()
    fifths, why = _decode_ks(events, monkeypatch)
    assert fifths == 4, f"transposing clef digit swallowed the key signature: {why}"


def test_a_stray_numeral_between_accidentals_does_not_truncate_the_run(monkeypatch):
    """A lone digit inside the key signature doesn't end the run."""
    stray = _ev("digit3", 83.0, 221.0, 88.0, 229.0)
    events = [_ks_clef(), stray] + _ks_sharps(4) + _ks_meter()
    fifths, _why = _decode_ks(events, monkeypatch)
    assert fifths == 4


def test_no_printed_meter_declines_rather_than_answering_zero(monkeypatch):
    """Without a meter to bound it, a key signature can't be told from a first
    note's accidental: "not detected", not C major."""
    events = [_ks_clef()] + _ks_sharps(1)
    fifths, why = _decode_ks(events, monkeypatch)
    assert fifths is None
    assert "no meter is printed" in why


def test_a_lone_meter_digit_is_not_enough_to_establish_the_window(monkeypatch):
    events = [_ks_clef()] + _ks_sharps(2) + [_ev("digit4", 110.0, 200.0, 117.0, 209.0)]
    fifths, why = _decode_ks(events, monkeypatch)
    assert fifths is None
    assert "no meter is printed" in why


def test_a_common_time_symbol_is_a_valid_meter_boundary(monkeypatch):
    events = [_ks_clef()] + _ks_sharps(2) + [_ev("common_time", 110.0, 203.0, 118.0, 217.0)]
    fifths, _why = _decode_ks(events, monkeypatch)
    assert fifths == 2


def test_an_empty_key_signature_is_zero_not_a_failure(monkeypatch):
    """With the window established, no accidentals is an answer: C major or A minor."""
    events = [_ks_clef()] + _ks_meter()
    fifths, why = _decode_ks(events, monkeypatch)
    assert fifths == 0
    assert "no accidentals" in why


def test_a_meter_left_of_the_clef_declines_instead_of_reading_zero(monkeypatch):
    """A degenerate window must not read as an empty key signature."""
    events = [_ks_clef(x0=90.0)] + _ks_sharps(2, x0=70.0) + _ks_meter(x0=50.0)
    fifths, why = _decode_ks(events, monkeypatch)
    assert fifths is None
    assert "not to the right of the clef" in why


def test_mixed_sharps_and_flats_are_not_a_key_signature(monkeypatch):
    events = ([_ks_clef()] + _ks_sharps(1)
              + [_ev("flat", 80.0, 203.0, 85.0, 213.0)] + _ks_meter())
    fifths, why = _decode_ks(events, monkeypatch)
    assert fifths is None
    assert "both sharps and flats" in why


def test_more_accidentals_than_a_key_signature_can_hold_is_declined(monkeypatch):
    events = [_ks_clef()] + _ks_sharps(8, x0=70.0, step=4.0) + _ks_meter()
    fifths, why = _decode_ks(events, monkeypatch)
    assert fifths is None
    assert "more than a key signature can hold" in why


def test_meter_left_edge_takes_the_leftmost_stacked_pair():
    window = _ks_meter(x0=110.0) + _ks_meter(x0=200.0)
    edge, why = G.meter._meter_left_edge(window, _KS_MID)
    assert edge == 110.0
    assert why is None


# Time signature: the notehead/rest clamp


def _decode_ts(events, monkeypatch):
    """Run decode_time_signature over a synthetic glyph set on the key-signature staff."""
    page = object()
    monkeypatch.setattr(
        G.meter, "extract_glyph_events",
        lambda _page: G.PageGlyphs(list(events), {"Opus": []}, [], []))
    return G.decode_time_signature(page, _KS_TOP, _KS_BOTTOM, 48.0, 5.0)


def test_a_stray_digit_pair_beyond_a_ledger_line_note_is_refused(monkeypatch):
    """The clamp's band is wider than the digit band, so a ledger-line note stops the
    window before a stray digit pair inside the flat 44pt reach."""
    ledger_note = _ev("notehead_filled", 70.0, 228.0, 76.0, 232.0)  # yc=230, 2.0 spacings below
    stray_pair = _ks_meter(x0=80.0)  # further right than the note, still inside the flat reach
    events = [_ks_clef(), ledger_note] + stray_pair
    ts, why = _decode_ts(events, monkeypatch)
    assert ts is None, (ts, why)


def test_a_meter_before_a_ledger_line_note_is_still_read(monkeypatch):
    """A ledger-line note after a meter doesn't cost the meter."""
    meter = _ks_meter(x0=70.0)
    ledger_note = _ev("notehead_filled", 90.0, 228.0, 96.0, 232.0)  # after the meter
    events = [_ks_clef()] + meter + [ledger_note]
    ts, why = _decode_ts(events, monkeypatch)
    assert ts == (4, 4), why


# Half rest or whole rest

# One synthetic notation staff: five lines 5pt apart, 200 to 220.
_REST_LINES = [200.0, 205.0, 210.0, 215.0, 220.0]
_REST_SPACING = 5.0
# Both rests are half a space deep: a half rest sits on a line (ink above it),
# a whole rest hangs below one (ink below it). Depth in points.
_REST_DEPTH = _REST_SPACING / 2


def _half_rest_on(line_y):
    return line_y - _REST_DEPTH / 2


def _whole_rest_under(line_y):
    return line_y + _REST_DEPTH / 2


def test_a_rest_sitting_on_a_line_reads_as_a_half_and_one_hanging_below_as_whole():
    """Maestro and Opus draw both rests with one glyph: on the middle line a
    half, under the line above it a whole."""
    half, decided = G.half_or_whole_rest(
        _half_rest_on(210.0), _REST_LINES, _REST_SPACING)
    assert (half, decided) == (2.0, True)
    whole, decided = G.half_or_whole_rest(
        _whole_rest_under(205.0), _REST_LINES, _REST_SPACING)
    assert (whole, decided) == (4.0, True)


def test_a_whole_rest_hanging_below_the_staff_is_not_read_as_a_half():
    """A lower voice's whole rest two spaces under the staff stays a whole."""
    base, decided = G.half_or_whole_rest(
        _whole_rest_under(230.0), _REST_LINES, _REST_SPACING)
    assert (base, decided) == (4.0, True)


def test_a_half_rest_above_the_staff_is_not_read_as_a_whole():
    """An upper voice's half rest above the staff stays a half."""
    base, decided = G.half_or_whole_rest(
        _half_rest_on(195.0), _REST_LINES, _REST_SPACING)
    assert (base, decided) == (2.0, True)


def test_the_reading_holds_at_every_line_of_the_grid():
    """The reading depends on the line grid's parity, not on which line is nearest."""
    for i in range(-2, 8):
        line = _REST_LINES[0] + i * _REST_SPACING
        assert G.half_or_whole_rest(
            _half_rest_on(line), _REST_LINES, _REST_SPACING) == (2.0, True), line
        assert G.half_or_whole_rest(
            _whole_rest_under(line), _REST_LINES, _REST_SPACING) == (4.0, True), line


def test_the_parity_reading_is_confidently_wrong_at_an_odd_half_space():
    """Known limit: a rest displaced by an odd half space reads as the other rest with
    decided=True. Library rests sit 0.235-0.266 spaces from a line."""
    on_line = _half_rest_on(_REST_LINES[2])
    assert G.half_or_whole_rest(on_line, _REST_LINES, _REST_SPACING) == (2.0, True)
    shifted = on_line + _REST_SPACING / 2
    assert G.half_or_whole_rest(shifted, _REST_LINES, _REST_SPACING) == (4.0, True)
    # ...and a whole space back gives the original answer again
    assert G.half_or_whole_rest(
        on_line + _REST_SPACING, _REST_LINES, _REST_SPACING) == (2.0, True)


def test_a_non_positive_spacing_never_reaches_the_rest_reading():
    """half_or_whole_rest's spacing guard is unreachable: _Tol floors a bad
    spacing to the reference first, so the floor is what's pinned."""
    for bad in (0, 0.0, -1.0, None):
        assert G.tolerances._Tol(bad).spacing == G.REFERENCE_STAFF_SPACING
    assert _tol().spacing > 0


@pytest.mark.parametrize("yc", [210.0, 207.5])
def test_a_rest_whose_position_says_neither_is_not_given_a_reading(yc):
    """An ink centre on a line or midway between two is a quarter space from both
    answers, so the reading is declined, not rounded."""
    base, decided = G.half_or_whole_rest(yc, _REST_LINES, _REST_SPACING)
    assert decided is False
    assert base == 2.0


def _rest_glyph(ink_top, ink_bottom, x0=300.0):
    """A one-glyph rest as extract_glyph_events builds one: metrics box, baseline, measured ink."""
    ev = G.GlyphEvent(
        "Maestro", 187, "rest_half_whole",
        (x0, ink_top - 8.0, x0 + 6.0, ink_top + 12.0), 0,
        baseline_y=ink_top, ink=(ink_top, ink_bottom))
    return ev


class _BarePage:
    """A page with no drawings or text; glyph events are injected. Weak-referenceable
    for the per-page caches."""


def _decode_rests(events, monkeypatch, line_ys=_REST_LINES):
    page = _BarePage()
    monkeypatch.setattr(
        G.notes, "extract_glyph_events",
        lambda _page: G.PageGlyphs(list(events), {"Maestro": []}, [], []))
    return G.decode_note_events(page, _REST_LINES[0], _REST_LINES[-1], 40.0, 500.0,
                                line_ys, _REST_SPACING)


def test_the_decode_reads_both_rests_from_the_one_glyph(monkeypatch):
    events = [_rest_glyph(207.5, 210.0, x0=300.0),      # sits on the middle line
              _rest_glyph(205.0, 207.5, x0=400.0)]      # hangs below the one above
    notes, stats = _decode_rests(events, monkeypatch)
    assert [n.base_units for n in notes] == [2.0, 4.0]  # x order: 300 then 400
    assert [n.is_rest for n in notes] == [True, True]
    assert stats["undecided_rests"] == 0


def test_a_rest_whose_outline_could_not_be_read_is_counted_not_guessed(monkeypatch):
    """Without the outline the baseline sits on the grid (offset zero), so the
    rest is read as a half and counted as undecided."""
    ev = G.GlyphEvent("Maestro", 187, "rest_half_whole",
                      (300.0, 199.5, 306.0, 219.5), 0, baseline_y=210.0)
    assert not ev.ink_measured
    notes, stats = _decode_rests([ev], monkeypatch)
    assert [n.base_units for n in notes] == [2.0]
    assert stats["undecided_rests"] == 1


def test_a_staff_with_no_detected_lines_decodes_undecided_rather_than_failing(monkeypatch):
    """With no lines detected there is no grid: the rest is a counted guess,
    not an exception."""
    notes, stats = _decode_rests([_rest_glyph(205.0, 207.5)], monkeypatch, line_ys=[])
    assert [n.base_units for n in notes] == [2.0]
    assert stats["undecided_rests"] == 1


# A notehead with no stem has its duration floored, and says so (#115)


def _head_glyph(category, yc=207.5, x0=300.0):
    """A notehead as extract_glyph_events builds one, with its outline read."""
    return G.GlyphEvent("Maestro", 207, category,
                        (x0, yc - 4.0, x0 + 7.0, yc + 4.0), 0,
                        baseline_y=yc, ink=(yc - 2.5, yc + 2.5))


def test_a_filled_notehead_with_no_stem_is_counted_not_just_floored(monkeypatch):
    """With no stem there is no flag or beam to count, so a filled head goes out
    as a quarter (the longest reading) and is counted."""
    notes, stats = _decode_rests([_head_glyph("notehead_filled")], monkeypatch)
    assert [n.base_units for n in notes] == [1.0]
    assert [n.flags for n in notes] == [0], "no stem, so no flag could be counted"
    assert notes[0].stem_key is None
    assert stats["no_stem_noteheads"] == 1
    # ...and where, so the bar can be named
    assert stats["no_stem_at"] == [notes[0].x]


def test_a_stemless_notehead_that_cannot_carry_a_flag_is_not_counted(monkeypatch):
    """Half and whole heads take no flag, so a missing stem doesn't change their
    duration and isn't counted."""
    notes, stats = _decode_rests(
        [_head_glyph("notehead_half", x0=300.0),
         _head_glyph("notehead_whole", x0=400.0)], monkeypatch)
    assert [n.base_units for n in notes] == [2.0, 4.0]
    assert all(n.stem_key is None for n in notes), "no stems on this page at all"
    assert stats["no_stem_noteheads"] == 0


def test_the_stemless_count_is_zero_when_every_head_found_its_stem(score_a_pdf):
    """The counter can report zero: every notehead in this score attaches."""
    result = tabextract.extract(str(score_a_pdf))
    assert result.notes_no_stem == 0
    assert result.staves_no_stem == 0
    assert result.rhythm_provenance == {tabextract.PROV_GLYPHS: 10}
    assert not any("no stem this decoder could find" in w for w in result.warnings)


# A flag is joined to its stem's tip, not centred on it


def _flag_glyph(category, ink_top, ink_bottom, x=200.0, measured=True):
    """A flag as drawn: ink reaching well down from the stem tip it joins."""
    bbox = (x - 1.0, ink_top - 8.0, x + 5.0, ink_top + 12.0)
    return G.GlyphEvent("Leland", 40, category, bbox, 0xE244,
                        baseline_y=ink_top,
                        ink=(ink_top, ink_bottom) if measured else None)


def test_a_flag_counts_when_the_stem_tip_is_inside_its_ink():
    """A 32nd's hooks reach two spaces below the tip, so the test is the tip
    inside the ink, not distance to the ink centre."""
    tol = _tol()
    tip = 100.0
    flag = _flag_glyph("flag32", tip, tip + 4 * REF)  # ink centre 2 spaces down
    assert abs(flag.yc - tip) > tol.flag_y_tol, "a centre test would refuse this"
    assert G.stems._at_stem_end(flag, tip, tol)
    stem = G.Stem(200.0, tip, tip + 6 * REF)
    assert G.stems._flag_count_near([flag], [flag.xc], stem, stem.y1, tol) == 3


def test_a_flag_on_another_voices_stem_is_not_counted():
    """Two voices' stems can share an x; a hook at another stem's tip isn't counted."""
    tol = _tol()
    flag = _flag_glyph("flag16", 100.0, 100.0 + 2 * REF)
    far_tip = 100.0 + 6 * REF
    assert not G.stems._at_stem_end(flag, far_tip, tol)
    stem = G.Stem(200.0, far_tip, far_tip + 6 * REF)
    assert G.stems._flag_count_near([flag], [flag.xc], stem, stem.y1, tol) == 0


def test_a_flag_with_no_measured_ink_falls_back_to_the_centre_window():
    tol = _tol()
    flag = _flag_glyph("flag8", 100.0, 100.0 + 2 * REF, measured=False)
    assert not flag.ink_measured
    assert G.stems._at_stem_end(flag, flag.yc + tol.flag_y_tol * 0.9, tol)
    assert not G.stems._at_stem_end(flag, flag.yc + tol.flag_y_tol * 1.1, tol)


# Which note an augmentation dot belongs to

# A dot sits mid-space, so it is level with its note or half a space above or
# below, and the neighbouring readings are equidistant. Geometry from library pages.


def _dotted(y, x0=96.0):
    return _ev("notehead_half", x0, y - 3.0, x0 + 7.0, y + 3.0)


def _dot_at(y, x0=105.0):
    return _ev("dot", x0, y - 1.0, x0 + 2.0, y + 1.0)


def test_a_chords_stacked_dots_go_one_to_each_notehead():
    """Two chord heads a space apart, dots raised: the lower dot is as far from
    the upper head as its own, and each head gets one."""
    tol = _tol(REF)
    upper = _dotted(200.0)
    lower = _dotted(200.0 + REF)
    dots = [_dot_at(200.0 - REF / 2), _dot_at(200.0 + REF / 2)]
    counts, no_cand, eliminated = G.dots._assign_dots([upper, lower], dots, tol)
    assert counts[id(upper)] == 1
    assert counts[id(lower)] == 1
    assert no_cand == 0 and eliminated == 0


def test_a_dot_in_the_space_below_its_note_still_belongs_to_it():
    """A lower voice's dot can sit in the space below, when the upper voice holds the space above."""
    tol = _tol(REF)
    head = _dotted(200.0)
    counts, no_cand, eliminated = G.dots._assign_dots([head], [_dot_at(200.0 + REF / 2)], tol)
    assert counts[id(head)] == 1
    assert no_cand == 0 and eliminated == 0


def test_a_dot_a_whole_space_from_every_note_belongs_to_none_of_them():
    """No head fits this offset: a no-candidate dot, not an eliminated one (see _assign_dots)."""
    tol = _tol(REF)
    head = _dotted(200.0)
    counts, no_cand, eliminated = G.dots._assign_dots([head], [_dot_at(200.0 + REF)], tol)
    assert sum(counts.values()) == 0
    assert no_cand == 1
    assert eliminated == 0


def test_an_eliminated_dot_is_distinct_from_one_with_no_candidate():
    """One owner, two sole-candidate dots at different tiers: the first commits the
    owner to tier 0, so the second is eliminated, not candidate-less."""
    tol = _tol(REF)
    head = _dotted(200.0)
    own_dot = _dot_at(200.0)              # tier 0: the note's own space
    above_dot = _dot_at(200.0 - REF / 2)  # tier 1: the space above it
    counts, no_cand, eliminated = G.dots._assign_dots([head], [own_dot, above_dot], tol)
    assert counts[id(head)] == 1, "the note keeps its own, unambiguous dot"
    assert no_cand == 0, "the second dot DID reach a candidate"
    assert eliminated == 1, "...and lost it to the tier-exclusivity lock, not to having none"


def test_an_unassigned_dot_says_where_it_is_and_why():
    """Each unattached dot is reported with its x, glyph count and cause."""
    tol = _tol(REF)
    head = _dotted(200.0)
    where = []
    G.dots._assign_dots([head], [_dot_at(200.0), _dot_at(200.0 - REF / 2)], tol,
                        unassigned_at=where)
    assert where == [(_dot_at(200.0 - REF / 2).xc, 1, "eliminated")]
    where = []
    G.dots._assign_dots([head], [_dot_at(200.0 + REF)], tol, unassigned_at=where)
    assert where == [(_dot_at(200.0 + REF).xc, 1, "no_candidate")]


def test_a_three_note_chord_gives_one_dot_to_each_notehead():
    """Geometry from score_p: the middle note's own dot settles first and locks its
    tier, leaving the top note as the only owner for the ambiguous dot."""
    tol = _tol(5.125)
    top = _dotted(250.07, x0=232.19)
    middle = _dotted(255.20, x0=232.19)
    bottom = _dotted(262.89, x0=232.19)
    dots = [_dot_at(252.62, x0=238.96), _dot_at(257.75, x0=238.96),
            _dot_at(262.87, x0=238.96)]
    counts, no_cand, eliminated = G.dots._assign_dots([top, middle, bottom], dots, tol)
    assert counts[id(top)] == 1
    assert counts[id(middle)] == 1
    assert counts[id(bottom)] == 1
    assert no_cand == 0 and eliminated == 0


# A second dot is reached from the first dot, not from the notehead (#111)


def test_a_second_dot_out_of_the_noteheads_reach_is_still_that_notes():
    """The second dot is 1.342 spaces past the head edge, beyond the 1.17 reach,
    and is read as beside the first."""
    tol = _tol(REF)
    head = _dotted(200.0)                       # right edge at x=103
    first = _dot_at(200.0, x0=105.56)           # xc 106.56: 0.695 spaces past
    second = _dot_at(200.0, x0=108.88)          # xc 109.88: 1.345 spaces past
    counts, no_cand, eliminated = G.dots._assign_dots([head], [first, second], tol)
    assert counts[id(head)] == 2, "a double dot, not a dot and an anomaly"
    assert no_cand == 0 and eliminated == 0


def test_two_dots_too_far_apart_are_not_one_notes_double_dot():
    """Library second dots sit 0.5-0.917 spaces past the first; another note's
    nearest same-height dot is 2.5 away, as here."""
    tol = _tol(REF)
    head = _dotted(200.0)
    first = _dot_at(200.0, x0=105.56)
    far = _dot_at(200.0, x0=118.37)             # 2.5 spaces past the first
    counts, no_cand, eliminated = G.dots._assign_dots([head], [first, far], tol)
    assert counts[id(head)] == 1, "only the dot this note is written with"
    assert (no_cand, eliminated) == (1, 0), "the far one reaches no notehead at all"


def test_a_repeat_barlines_dot_pair_is_not_taken_by_the_note_after_it():
    """Maestro and Opus draw repeat dots with the augmentation-dot glyph; only reach
    keeps them apart (score_k: level with the head, 2.92 spaces left)."""
    tol = _tol(5.125)
    head = _ev("notehead_half", 160.583, 145.427, 167.307, 151.427)  # yc 148.427
    upper = _ev("dot", 151.348, 142.288, 153.348, 144.288)           # yc 143.288
    lower = _ev("dot", 151.348, 147.413, 153.348, 149.413)           # yc 148.413
    counts, no_cand, eliminated = G.dots._assign_dots([head], [upper, lower], tol)
    assert sum(counts.values()) == 0, "a repeat's dots belong to no note"
    assert (no_cand, eliminated) == (2, 0), "...and are reported, both of them"


def test_a_long_row_of_dots_is_not_one_notes_run():
    """Chaining is transitive, so runs are capped (_DOT_RUN_MAX) and the rest reported."""
    tol = _tol(REF)
    head = _dotted(200.0)
    row = [_dot_at(200.0, x0=105.56 + 3.32 * k) for k in range(5)]
    counts, no_cand, eliminated = G.dots._assign_dots([head], row, tol)
    assert counts[id(head)] <= 3, "a note takes at most a triple dot's worth"
    assert no_cand + eliminated == len(row) - counts[id(head)], \
        "and every mark not taken is reported, not dropped"


def test_two_dots_at_the_same_x_are_a_duplicate_pair_not_a_double_dot():
    """The library also draws a notehead-and-dot pair twice at the same place; a
    zero gap isn't a run (see _DOT_X_DUP_TOL)."""
    tol = _tol(REF)
    left = _dotted(200.0)
    right = _dotted(200.0)                      # the duplicate, same place
    dot = _dot_at(200.0, x0=105.56)
    same = _dot_at(200.0, x0=105.56)
    counts, no_cand, eliminated = G.dots._assign_dots([left, right], [dot, same], tol)
    assert sorted(counts.values()) == [1, 1], "one dot each, not two on one"
    assert no_cand == 0 and eliminated == 0


# A displaced chord member reaches its dot from the column (#112)


# seconds_interval_dots bar 2: heads 1.297 spaces wide, touching, both dots in one
# column 0.697 spaces past the right head (1.892 past the left).
_SECONDS_SPACING = 4.975
_LOWER_HEAD = (172.260, 178.712, 109.489)   # x0, x1, yc
_UPPER_HEAD = (178.209, 184.661, 107.009)
_DOT_COLUMN_X = 188.127


def _head(box, y_shift=0.0):
    x0, x1, yc = box
    return _ev("notehead_half", x0, yc + y_shift - 3.0, x1, yc + y_shift + 3.0)


def _column_dot(yc):
    return _ev("dot", _DOT_COLUMN_X - 1.0, yc - 1.0, _DOT_COLUMN_X + 1.0, yc + 1.0)


# The pair's shared stem, which runs between the two heads: why one had to move.
_SECONDS_STEM = [G.Stem(178.46, 107.0, 130.0)]


def test_a_seconds_interval_member_reaches_the_column_its_dot_sits_in():
    """The left head's dot is 1.892 spaces past its own edge (window 1.17) but 0.697
    past its partner's, which the column is set from."""
    tol = _tol(_SECONDS_SPACING)
    lower, upper = _head(_LOWER_HEAD), _head(_UPPER_HEAD)
    dots = [_column_dot(109.480), _column_dot(104.520)]
    counts, no_cand, eliminated = G.dots._assign_dots(
        [lower, upper], dots, tol, _SECONDS_STEM)
    assert counts[id(lower)] == 1, "the head off the column still reaches its own dot"
    assert counts[id(upper)] == 1
    assert no_cand == 0 and eliminated == 0


def test_a_head_a_third_away_is_not_a_displaced_partner():
    """Only a second forces the extra anchor: heads a third apart don't lend
    each other an edge."""
    tol = _tol(_SECONDS_SPACING)
    # the same pair, pushed to a third apart (one whole space)
    lower = _head(_LOWER_HEAD, y_shift=+_SECONDS_SPACING / 2)
    upper = _head(_UPPER_HEAD)
    counts, no_cand, eliminated = G.dots._assign_dots(
        [lower, upper], [_column_dot(109.480 + _SECONDS_SPACING / 2)], tol,
        _SECONDS_STEM)
    assert counts.get(id(lower), 0) == 0, "a third apart is not a displacement"
    assert (no_cand, eliminated) == (1, 0)


def test_two_notes_one_after_the_other_do_not_lend_each_other_an_anchor():
    """Consecutive notes in tight engraving look like a displaced pair, but each
    has its own stem; only a shared stem lends an anchor."""
    tol = _tol(_SECONDS_SPACING)
    earlier, later = _head(_LOWER_HEAD), _head(_UPPER_HEAD)
    own_stems = [G.Stem(172.10, 109.0, 130.0), G.Stem(184.80, 107.0, 130.0)]
    counts, no_cand, eliminated = G.dots._assign_dots(
        [earlier, later], [_column_dot(109.480)], tol, own_stems)
    assert counts.get(id(earlier), 0) == 0, "the later note's dot is not this one's"
    assert counts[id(later)] == 1, "it is in the space below the note it is drawn for"
    assert (no_cand, eliminated) == (0, 0)


def test_a_pushed_down_pair_gives_each_member_its_own_dot():
    """From score_l, rescaled: both members of a displaced pair are dotted, so both dots
    are pushed down a step; the contested dot is the upper member's."""
    tol = _tol(_SECONDS_SPACING)
    lower, upper = _head(_LOWER_HEAD), _head(_UPPER_HEAD)
    contested = _column_dot(109.480)                       # level with `lower`
    beneath = _column_dot(109.480 + _SECONDS_SPACING)      # a full space below
    counts, no_cand, eliminated = G.dots._assign_dots(
        [lower, upper], [contested, beneath], tol, _SECONDS_STEM)
    assert counts[id(upper)] == 1, "the contested dot is the UPPER member's"
    assert counts[id(lower)] == 1, "and the lower member's own is the one below"
    assert (no_cand, eliminated) == (0, 0), "nothing is left over"


def test_a_dot_a_space_below_a_note_that_owns_it_is_not_a_pushed_pair():
    """A dot a space below that a column notehead owns at its own tier is that
    head's: nothing was pushed."""
    tol = _tol(_SECONDS_SPACING)
    lower, upper = _head(_LOWER_HEAD), _head(_UPPER_HEAD)
    third = _ev("notehead_half", _UPPER_HEAD[0], 109.480 + _SECONDS_SPACING - 3.0,
                _UPPER_HEAD[1], 109.480 + _SECONDS_SPACING + 3.0)
    contested = _column_dot(109.480)
    beneath = _column_dot(109.480 + _SECONDS_SPACING)
    counts, no_cand, eliminated = G.dots._assign_dots(
        [lower, upper, third], [contested, beneath], tol, _SECONDS_STEM)
    assert counts[id(third)] == 1, "the lower dot is that head's own"
    assert counts[id(lower)] == 1, "and the contested one the ordinary rules'"
    assert counts.get(id(upper), 0) == 0


def test_the_column_anchor_never_takes_a_dot_out_of_reach():
    """The partner's edge is added to an owner's anchors, not substituted, so a
    dot in reach of the head's own edge stays in reach."""
    tol = _tol(_SECONDS_SPACING)
    lower, upper = _head(_LOWER_HEAD), _head(_UPPER_HEAD)
    own_x = _LOWER_HEAD[1] + 0.697 * _SECONDS_SPACING
    own_dot = _ev("dot", own_x - 1.0, 109.480 - 1.0, own_x + 1.0, 109.480 + 1.0)
    counts, no_cand, eliminated = G.dots._assign_dots([lower, upper], [own_dot], tol)
    assert counts[id(lower)] == 1
    assert no_cand == 0 and eliminated == 0


def test_a_five_member_chord_shares_its_dot_column():
    """Five members, five dots in one column, nothing pushed: every member on
    the left column is lent the column-setting edge, not just the pair's lower head."""
    tol = _tol(_SECONDS_SPACING)
    upper = _head(_UPPER_HEAD)                    # right column, yc 107.009
    lower = _head(_LOWER_HEAD)                    # left column, yc 109.489 (a second below)
    far_a = _head(_LOWER_HEAD, y_shift=-9.95)     # left column, 2 spaces above lower
    far_b = _head(_LOWER_HEAD, y_shift=-14.925)   # left column, 3 spaces above
    far_c = _head(_LOWER_HEAD, y_shift=-19.9)     # left column, 4 spaces above
    heads = [far_c, far_b, far_a, upper, lower]
    dots = [
        _column_dot(109.489),                     # level with lower (tier 0)
        _column_dot(107.009 - 0.5 * _SECONDS_SPACING),  # the space above upper (tier 1)
        _column_dot(99.539), _column_dot(94.564), _column_dot(89.589),  # the far heads' own
    ]
    counts, no_cand, eliminated = G.dots._assign_dots(heads, dots, tol, _SECONDS_STEM)
    assert all(counts[id(h)] == 1 for h in heads), \
        "every member reads its own dot - not just the two within their own reach"
    assert (no_cand, eliminated) == (0, 0)


def test_a_pushed_down_cascade_gives_each_member_its_own_dot():
    """A cascading push: the member a third below has its dot pushed in turn; a member
    a fifth below keeps its own."""
    tol = _tol(_SECONDS_SPACING)
    sp = _SECONDS_SPACING
    upper = _head(_UPPER_HEAD)                    # right, yc 107.009
    lower = _head(_LOWER_HEAD)                    # left, yc 109.489 (a second below upper)
    mid = _head(_UPPER_HEAD, y_shift=(109.489 + sp) - 107.009)   # a third below lower
    low = _head(_UPPER_HEAD, y_shift=(109.489 + 3 * sp) - 107.009)  # a fifth below lower
    contested = _column_dot(109.489)              # level with lower -> upper's, pushed
    beneath = _column_dot(109.489 + sp)           # a space below lower -> lower's own, pushed
    third = _column_dot(109.489 + 2 * sp)         # a further space -> mid's own, pushed
    ordinary = _column_dot(109.489 + 3 * sp)      # level with low -> low's own, NOT pushed
    counts, no_cand, eliminated = G.dots._assign_dots(
        [upper, lower, mid, low], [contested, beneath, third, ordinary], tol, _SECONDS_STEM)
    assert counts[id(upper)] == 1, "the contested dot is the UPPER member's"
    assert counts[id(lower)] == 1, "the first pushed dot is the lower member's"
    assert counts[id(mid)] == 1, "the cascade carries the push to the third member"
    assert counts[id(low)] == 1, "and the fifth-below member keeps its own untouched dot"
    assert (no_cand, eliminated) == (0, 0), "nothing is left over - 4 of 4"


# A glyph's position is its ink, not its metrics box


def _off_grid(y, staff):
    """Distance of y from the staff's half-space grid, in spaces. Every notehead
    sits on a line or mid-space, so this measures the reading with no ground truth."""
    steps = (y - staff.line_ys[0]) / staff.spacing * 2
    return abs(steps - round(steps)) / 2


def test_glyph_positions_land_on_the_staffs_own_grid(score_a_pdf):
    """Maestro's metrics-box centre sits 0.39 spaces off the baseline, which cancels
    between glyphs but not against the staff; ink positions land on the grid."""
    import pymupdf as fitz

    doc = fitz.open(score_a_pdf)
    ink, metrics = [], []
    try:
        for page in doc:
            staves, _anomalies = tabextract.staves._detect_staves(page)
            glyphs = G.extract_glyph_events(page)
            for staff in [s for s in staves if s.kind == "standard"]:
                pad = (staff.bottom - staff.top) * 1.6
                for ev in glyphs.events:
                    if ev.category not in G.NOTEHEAD_CATS:
                        continue
                    if not staff.top - pad <= ev.yc <= staff.bottom + pad:
                        continue
                    assert ev.ink_measured
                    ink.append(_off_grid(ev.yc, staff))
                    metrics.append(_off_grid((ev.y0 + ev.y1) / 2, staff))
    finally:
        doc.close()

    assert len(ink) > 300, f"only {len(ink)} noteheads - the file did not decode"
    assert max(ink) < 0.03, f"worst notehead sits {max(ink):.3f} spaces off the grid"
    # ...and box centres are off it (0.39 spaces folds to 0.11 on a half-space grid)
    assert min(metrics) > 0.09, f"metrics centres were on the grid after all: {min(metrics)}"


# page_drawings memoises successes only (issue #91)


class _FlakyPage:
    """A page whose get_drawings() raises once, then returns drawings."""

    def __init__(self):
        self.calls = 0

    def get_drawings(self):
        self.calls += 1
        if self.calls == 1:
            raise RuntimeError("transient content-stream parse error")
        return [{"stem": "here"}, {"beam": "here"}]


def test_a_transient_drawing_failure_is_not_cached_forever():
    """A failed read is retried, not cached as "no drawings"; successes are cached."""
    page = _FlakyPage()
    G.events._DRAWINGS_CACHE.pop(page, None)

    first = G.page_drawings(page)   # the transient failure
    assert first == [], "a failed read yields an empty list to this caller"

    second = G.page_drawings(page)  # must try again, not serve the cached failure
    assert second == [{"stem": "here"}, {"beam": "here"}], (
        "the failure was cached and the real drawings were never seen"
    )

    third = G.page_drawings(page)   # the success IS cached - no third get_drawings
    assert third == second
    assert page.calls == 2, "the success should be memoised, the failure should not"


def test_a_successful_empty_drawing_read_is_still_cached():
    """A real empty read is memoised, so a blank page isn't re-parsed per staff."""

    class _BlankPage:
        def __init__(self):
            self.calls = 0

        def get_drawings(self):
            self.calls += 1
            return []

    page = _BlankPage()
    G.events._DRAWINGS_CACHE.pop(page, None)
    assert G.page_drawings(page) == []
    assert G.page_drawings(page) == []
    assert page.calls == 1, "a genuine empty read is memoised, not repeated"
