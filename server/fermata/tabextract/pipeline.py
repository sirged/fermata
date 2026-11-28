"""analyze() and extract(), and the stages extract() runs."""

from __future__ import annotations

import collections
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf as fitz

from .. import glyph_rhythm as glyph
from .. import musicxml as mxl
from .beats import (
    _build_measure_beats_glyph, _infer_measure_rhythm, _rest_beats_for, _snap_duration,
)
from .conformance import _bar_conformance, _resolve_ties
from . import harmonic_signs
from .frets import (
    DEFAULT_TUNING, TUNING_ASSUMED_STANDARD, TUNING_FROM_INSTRUMENT, TUNING_FROM_LABEL,
    _MAX_SANE_FRET, _MAX_SANE_TOUCH_FRET, _assign_tokens_to_tab_staves, _extract_digit_tokens,
    _group_into_columns, _harmonic_bracket_marks, _mark_harmonic_digits, _merge_multidigit, read_tuning,
    unread_tuning_instructions,
)
from .meter import (
    _build_time_signature_timeline, _detect_key_signature, _detect_time_signature,
    _measure_quarter_length, _ts_at,
)
from .navigation import (
    _apply_nav_marks, _assign_nav_marks, _read_navigation_marks, _resolve_nav_marks,
)
from .issues import (
    DIGIT_NEAR_SPACINGS, REGION_PAD_ABOVE, REGION_PAD_BELOW, IssueKind, bar_at, bar_issues,
)
from .raster import _page_is_raster
from .repeats import _add_form_mark, _apply_repeat_marks, _associate_voltas, _read_volta_brackets
from .report import _fret_confidence, _rhythm_report
from .result import ExtractionResult
from .rhythm import PROV_GLYPHS_DEGRADED, PROV_SPACING, _resolve_rhythm_source
from .staves import (
    _detect_barlines, _detect_staves, _discard_report, _pair_standard_staves, _vertical_segments,
)
from .wording import _BARS_LISTED, _bar_list, _relabel

log = logging.getLogger("fermata.tabextract")


# Shared by analyze() and extract(). An exception's text goes to the log, not here.
UNOPENABLE_REASON = "this file could not be opened as a PDF - it may be damaged or not a PDF"
CRASHED_REASON = (
    "the transcription stopped on an unexpected error while reading this PDF, so nothing "
    "was saved - the server log has the details"
)
CHECK_FAILED_REASON = (
    "this PDF could not be checked because of an unexpected error - the server log has the "
    "details"
)
NO_PAGES_REASON = "pdf has no pages"
RASTER_REASON = (
    "the pages are scanned images, not vector engraving - pdf is a raster scan, and only "
    "vector-engraved scores can be read"
)
NOTATION_ONLY_REASON = (
    "no 6-line tab staff groups found - pages are vector but appear to be "
    "standard-notation only (fingering numbers are not fret numbers)"
)


def _no_tab_staff_reason(systems_unread, systems_unread_pages):
    """Why a vector document with no tab staff was refused. Discarded staff-sized
    groups usually mean the tab staff merged with the notation staff above it."""
    if not systems_unread:
        return NOTATION_ONLY_REASON
    return (
        f"no readable 6-line tab staff - but {systems_unread} staff-sized line "
        "group(s) on this score were discarded for having an unexpected line count "
        f"(page(s) {_bar_list(systems_unread_pages)}); a notation staff and the tab "
        "staff under it that merge into one oversized group look like this, so the "
        "tablature was probably present and unresolved, not absent"
    )


def analyze(pdf_path) -> dict:
    """Cheap triage: vector or raster, staff counts, worth extracting. Never
    raises: a malformed PDF comes back extractable false with a reason."""
    try:
        doc = fitz.open(pdf_path)
    except Exception as exc:
        log.warning("could not open %s: %s", pdf_path, exc)
        return {
            "extractable": False,
            "reason": UNOPENABLE_REASON,
            "vector": False,
            "tab_staff_count": 0,
            "standard_staff_count": 0,
            "page_count": 0,
        }
    try:
        if doc.page_count == 0:
            return {
                "extractable": False,
                "reason": NO_PAGES_REASON,
                "vector": False,
                "tab_staff_count": 0,
                "standard_staff_count": 0,
                "page_count": 0,
            }
        vector_pages = 0
        tab_total = 0
        std_total = 0
        discarded_groups = []  # (page number, [anomaly, ...]) - see _discard_report
        for page_no, page in enumerate(doc):
            if _page_is_raster(page):
                continue
            vector_pages += 1
            staves, anomalies = _detect_staves(page)
            tab_total += sum(1 for s in staves if s.kind == "tab")
            std_total += sum(1 for s in staves if s.kind == "standard")
            if anomalies:
                discarded_groups.append((page_no + 1, anomalies))
        if vector_pages == 0:
            return {
                "extractable": False,
                "reason": RASTER_REASON,
                "vector": False,
                "tab_staff_count": 0,
                "standard_staff_count": 0,
                "page_count": doc.page_count,
            }
        extractable = tab_total > 0
        reason = None
        if not extractable:
            _w, _note, systems_unread, systems_unread_pages = _discard_report(discarded_groups)
            reason = _no_tab_staff_reason(systems_unread, systems_unread_pages)
        return {
            "extractable": extractable,
            "reason": reason,
            "vector": True,
            "tab_staff_count": tab_total,
            "standard_staff_count": std_total,
            "page_count": doc.page_count,
        }
    except Exception:
        log.exception("analysing %s failed", pdf_path)
        return {
            "extractable": False,
            "reason": CHECK_FAILED_REASON,
            "vector": False,
            "tab_staff_count": 0,
            "standard_staff_count": 0,
            "page_count": 0,
        }
    finally:
        doc.close()


def extract(pdf_path, time_signature: tuple[int, int] | None = None,
            instrument_tuning: list[str] | None = None) -> ExtractionResult:
    """Full extraction: MusicXML, counts, tuning, confidence and warnings. Never
    raises (unreadable: extractable=False; error: crashed=True). time_signature
    is a fallback; instrument_tuning applies only if its string count matches."""
    try:
        doc = fitz.open(pdf_path)
    except Exception as exc:
        log.warning("could not open %s: %s", pdf_path, exc)
        return ExtractionResult(extractable=False, reason=UNOPENABLE_REASON)
    try:
        return _extract(doc, pdf_path, time_signature, instrument_tuning)
    except Exception:
        log.exception("extracting %s failed", pdf_path)
        return ExtractionResult(extractable=False, crashed=True, reason=CRASHED_REASON)
    finally:
        doc.close()


@dataclass
class _Extraction:
    """One extraction in progress, handed between stages; `warnings` are shown
    in the order the stages append them."""

    doc: object
    pdf_path: object
    warnings: list = field(default_factory=list)
    # A meter the caller supplied, already checked to be usable.
    override: tuple | None = None

    # --- the census (pass 1) ---
    tempo: int | None = None
    # What the page names; weighed against the assigned instrument in _settle_tuning.
    read_label: str | None = None
    read_tuning_array: list | None = None
    tuning_unread: list = field(default_factory=list)
    # Summed across pages, as analyze() counts them.
    tab_count: int = 0
    std_count: int = 0
    vector_pages: int = 0
    pages_with_tab: list = field(default_factory=list)  # (page_index, page, tabs, stds)
    discarded_groups: list = field(default_factory=list)  # see _discard_report
    discard_note: str | None = None
    systems_unread: int = 0
    systems_unread_pages: list = field(default_factory=list)

    # --- settled before any bar is read ---
    tuning: list = field(default_factory=lambda: list(DEFAULT_TUNING))
    tuning_label: str | None = None
    tuning_source: str | None = None
    ts: tuple | None = None
    ts_source: str | None = None
    ts_timeline: list = field(default_factory=list)
    meter_digits_unreadable: int = 0
    meters_in_force: list = field(default_factory=list)
    key_fifths: int = 0
    key_source: str | None = None

    # --- the bars (pass 2) ---
    all_measures: list = field(default_factory=list)  # (beats, measure_ts) per bar
    unmatched_total: int = 0
    rejected_merges_total: int = 0
    suspicious_frets_total: int = 0
    # Per rhythm source: tab staves, distinct reasons, and bars produced.
    prov_counts: collections.Counter = field(default_factory=collections.Counter)
    prov_details: dict = field(default_factory=lambda: collections.defaultdict(list))
    prov_bars: dict = field(default_factory=lambda: collections.defaultdict(list))
    # Decode stats are summed once per notation-staff decode, not per tab
    # staff; `decode_seen` holds the decodes already summed.
    decode_seen: set = field(default_factory=set)
    no_stem_notes: int = 0
    no_stem_staves: int = 0
    staves_stemless: int = 0
    dots_unassigned_total: int = 0
    dots_unassigned_no_candidate_total: int = 0
    dots_unassigned_eliminated_total: int = 0
    dots_unassigned_staves: int = 0
    coincident_unsplit_total: int = 0
    coincident_unsplit_staves: int = 0
    # Counted per bar as it is built.
    unmatched_columns_glyph: int = 0
    unmatched_glyph_notes_total: int = 0
    notes_missing_total: int = 0
    unison_digits_shared_total: int = 0
    overlong_rests_reduced_total: int = 0
    overlong_rest_bars: list = field(default_factory=list)
    whole_measure_rests_separated_total: int = 0
    whole_measure_rest_bars: list = field(default_factory=list)
    multivoice_bars: int = 0
    # Tracked as they happen: their rests can't be told afterwards from read ones.
    unread_bars: list = field(default_factory=list)
    font_warnings_seen: list = field(default_factory=list)
    # Repeats and endings per document-level measure number (_add_form_mark).
    form_marks: dict = field(default_factory=dict)
    repeats_unread_bars: list = field(default_factory=list)
    endings_unread_bars: list = field(default_factory=list)
    endings_truncated_bars: list = field(default_factory=list)
    form_marks_unanchored_bars: list = field(default_factory=list)
    ending_numbers_seen: set = field(default_factory=set)
    # Per-bar facts for issues.bar_issues.
    bar_tallies: dict = field(
        default_factory=lambda: collections.defaultdict(collections.Counter))
    bar_marks: list = field(default_factory=list)
    bar_regions: list = field(default_factory=list)
    # Resolved once every bar exists: a "To Coda" usually names a coda on a later page.
    nav_anchored: list = field(default_factory=list)
    nav_unanchored: int = 0
    # Kept so _resolve_nav_marks can tell a coda never drawn from one not placed.
    nav_refused: list = field(default_factory=list)

    # --- after the bars ---
    conformance: object = None
    rhythm_confidence: str | None = None
    nav_directions: list = field(default_factory=list)
    nav_unresolved_bars: list = field(default_factory=list)
    endings_incomplete: int = 0
    unwritable: int = 0
    tie_report: object = None


def _extract(doc, pdf_path, time_signature: tuple[int, int] | None,
             instrument_tuning: list[str] | None = None) -> ExtractionResult:
    """The stages of extract(), in order; two can end the run with a refusal."""
    if doc.page_count == 0:
        return ExtractionResult(extractable=False, reason=NO_PAGES_REASON)
    run = _Extraction(doc=doc, pdf_path=pdf_path)
    _check_override(run, time_signature)
    _census(run)
    refusal = _refuse_without_tab(run)
    if refusal is not None:
        return refusal
    _settle_tuning(run, instrument_tuning)
    _settle_meter(run)
    _disclose_unread_tuning(run)
    _settle_key(run)
    _disclose_meter_changes(run)
    for page_idx, page, tab_staves, std_staves in run.pages_with_tab:
        _read_page(run, page_idx, page, tab_staves, std_staves)
    _report_rhythm(run)
    _report_frets(run)
    _report_form(run)
    if not run.all_measures:
        return _refuse_without_frets(run)
    _close_ties(run)
    return _result(run)


def _check_override(run, time_signature):
    """Keep a supplied meter, if usable, as _settle_meter's fallback."""
    override = tuple(time_signature) if time_signature else None
    if override and not glyph.time_signature_is_valid(override):
        run.warnings.append(
            f"the supplied time signature {override[0]}/{override[1]} is not a usable meter - "
            "ignored in favour of detection"
        )
        override = None
    run.override = override


def _census(run):
    """Pass 1, no glyph work: vector pages, their staves, tempo and tuning hints."""
    doc = run.doc
    for page_no in range(doc.page_count):
        page = doc[page_no]
        text = page.get_text("text")
        # Before the scan check: a cover page over a full-bleed image can still
        # name the tuning and tempo.
        if run.tempo is None:
            q_match = re.search(r"=\s*(\d{2,3})", text)
            if q_match:
                run.tempo = int(q_match.group(1))

        if run.read_label is None:
            found = read_tuning(text)
            if found is not None:
                run.read_tuning_array, run.read_label = found

        # Collected even when a tuning name was found: "Drop D" plus "tune
        # down a half step" is both.
        for instruction in unread_tuning_instructions(text):
            if instruction not in run.tuning_unread:
                run.tuning_unread.append(instruction)

        if _page_is_raster(page):
            run.warnings.append(
                f"page {page_no + 1} is a scanned image, not vector engraving - skipped")
            continue
        run.vector_pages += 1

        staves, anomalies = _detect_staves(page)
        if anomalies:
            run.discarded_groups.append((page_no + 1, anomalies))
        # Reading order, not top: a coda system to the right of the last full
        # system can sit a shade higher.
        tab_staves = sorted((s for s in staves if s.kind == "tab"),
                            key=lambda s: s.reading_order)
        std_staves = sorted((s for s in staves if s.kind == "standard"),
                            key=lambda s: s.reading_order)
        run.tab_count += len(tab_staves)
        run.std_count += len(std_staves)

        if tab_staves:
            run.pages_with_tab.append((page_no, page, tab_staves, std_staves))

    # Here, so a refusal carries it too.
    (discard_warnings, run.discard_note,
     run.systems_unread, run.systems_unread_pages) = _discard_report(run.discarded_groups)
    run.warnings.extend(discard_warnings)


def _refuse_without_tab(run):
    """The refusal for a document with no vector page or no tab staff, or
    None when there is tab to read."""
    if run.vector_pages == 0:
        return ExtractionResult(
            extractable=False,
            reason=RASTER_REASON,
        )
    if run.pages_with_tab:
        return None
    return ExtractionResult(
        extractable=False,
        reason=_no_tab_staff_reason(run.systems_unread, run.systems_unread_pages),
        tab_staff_count=run.tab_count,
        standard_staff_count=run.std_count,
        warnings=run.warnings,
        systems_unread=run.systems_unread,
        systems_unread_pages=run.systems_unread_pages,
    )


def _settle_tuning(run, instrument_tuning):
    """Settle the tuning: the assigned instrument if its string count matches,
    else a printed tuning name, else standard six-string."""
    tab_string_count = len(run.pages_with_tab[0][2][0].line_ys)

    if instrument_tuning:
        if len(instrument_tuning) == tab_string_count:
            run.tuning = list(instrument_tuning)
            run.tuning_source = TUNING_FROM_INSTRUMENT
            if run.read_tuning_array is not None and run.read_tuning_array != run.tuning:
                run.warnings.append(
                    f"this score is assigned an instrument tuned {' '.join(run.tuning)}, but "
                    f"the page names {run.read_label} ({' '.join(run.read_tuning_array)}) - the "
                    "instrument's tuning is used and the printed name is not"
                )
        else:
            run.warnings.append(
                f"this score is assigned a {len(instrument_tuning)}-string instrument, but its "
                f"tablature staff has {tab_string_count} lines - the instrument's tuning is not "
                "applied, and the tuning is read from the page or assumed standard instead"
            )

    if run.tuning_source is None:
        if run.read_tuning_array is not None:
            run.tuning = list(run.read_tuning_array)
            run.tuning_label = run.read_label
            run.tuning_source = TUNING_FROM_LABEL
        else:
            run.tuning = list(DEFAULT_TUNING)
            run.tuning_source = TUNING_ASSUMED_STANDARD


def _settle_meter(run):
    """The opening meter and a timeline of every printed meter, which can change
    part-way along a system."""
    ts = None
    ts_source = None
    ts_timeline, ts_reasons, ts_opening_read, ts_unreadable = (
        _build_time_signature_timeline(run.pages_with_tab))
    if ts_timeline and ts_opening_read:
        ts = ts_timeline[0][3]
        ts_source = "glyph-decoded"
    else:
        for _page_idx, page, _t, std_staves in run.pages_with_tab:
            if not std_staves:
                continue
            detected = _detect_time_signature(page, std_staves[0])
            if detected and glyph.time_signature_is_valid(detected):
                ts = detected
                ts_source = "auto-detected"
                break

    override = run.override
    if override is not None:
        if ts is None:
            ts = override
            ts_source = "manual override"
        elif ts != override:
            run.warnings.append(
                f"the supplied time signature {override[0]}/{override[1]} was not used, because "
                f"the score's own {ts[0]}/{ts[1]} was read from the page"
            )

    if ts is None:
        ts = (4, 4)
        ts_source = "not detected (assumed 4/4)"
        run.warnings.append(
            "time signature not detected - no meter could be read from the score, so 4/4 is "
            "assumed for grouping the notes into bars"
        )
        for reason in list(dict.fromkeys(ts_reasons))[:3]:
            run.warnings.append(f"time signature: {reason}")

    # Said whatever source the meter finally came from.
    run.meter_digits_unreadable = len(ts_unreadable)
    if run.meter_digits_unreadable:
        run.warnings.append(
            f"{run.meter_digits_unreadable} printed time signature(s) could not be read because "
            "a glyph this decoder has no category for sits among their digits - a music font "
            "subset whose glyph for one digit is not in the calibrated tables. Each was "
            "refused outright rather than assembled from the digits that WERE recognised, "
            "which would have produced a confident meter missing a digit; the bars they "
            "govern are barred by whatever meter is reported instead. The decoder's own "
            "account: " + "; ".join(list(dict.fromkeys(ts_unreadable))[:3])
        )

    if ts_timeline and not ts_opening_read:
        # The opening meter unread, a later one read.
        later = ts_timeline[0][3]
        if later != ts:
            run.warnings.append(
                f"the meter printed at the start of this score was not read, but a {later[0]}/"
                f"{later[1]} printed further into it was - the bars before that point are "
                f"barred as {ts[0]}/{ts[1]} rather than measured against a meter read from a "
                "later part of the score"
            )
    run.ts, run.ts_source, run.ts_timeline = ts, ts_source, ts_timeline


def _disclose_unread_tuning(run):
    """Warn about printed tuning instructions that weren't applied."""
    if run.tuning_unread:
        run.warnings.append(
            "the score prints a tuning instruction that was not applied ("
            + ", ".join(run.tuning_unread)
            + ") - the fret numbers are transcribed as written and the tuning is recorded as "
            "the strings are named, so the sounding pitches will be wrong by whatever that "
            "instruction asks for"
        )


def _settle_key(run):
    """The key signature, used for enharmonic spelling only - see
    _detect_key_signature and musicxml.spell_pitch."""
    run.key_fifths, run.key_source, key_reason = _detect_key_signature(run.pages_with_tab)
    if key_reason:
        run.warnings.append(
            f"key signature: {key_reason} - notes are spelled as if there were none")


def _disclose_meter_changes(run):
    """Every meter the transcription is barred in, from `ts` (an assumed 4/4
    isn't in the timeline)."""
    for meter in [run.ts] + [entry[3] for entry in run.ts_timeline]:
        if not run.meters_in_force or run.meters_in_force[-1] != meter:
            run.meters_in_force.append(meter)

    if len(run.meters_in_force) > 1:
        changes = ", ".join(f"{n}/{d}" for n, d in run.meters_in_force[:6])
        run.warnings.append(
            f"this score changes time signature part-way through ({changes}) - the change is "
            "carried into the transcription, but bar grouping around a meter change is lower "
            "confidence than a single-meter score"
        )


def _read_page(run, page_idx, page, tab_staves, std_staves):
    """Pass 2 for one page: every tab staff's bars, form marks and
    navigation marks."""
    tokens = _extract_digit_tokens(page)
    by_staff, unmatched = _assign_tokens_to_tab_staves(tokens, tab_staves)
    run.unmatched_total += len(unmatched)
    # Read per page, applied per staff: the tolerance is in staff spaces.
    harmonic_marks = _harmonic_bracket_marks(page)
    empty_brackets = {}
    for si, staff in enumerate(tab_staves):
        _mark_harmonic_digits(by_staff.get(si, []), staff, harmonic_marks)
        empty_brackets[id(staff)] = harmonic_signs.empty_bracket_pairs(
            by_staff.get(si, []), staff, harmonic_marks)
    vseg = _vertical_segments(page)
    pairs, pair_reasons = _pair_standard_staves(tab_staves + std_staves)
    # Maps each staff to the tab staff whose bars its marks name: a notation
    # staff to its tab, a tab staff to itself.
    tab_for_top = {}
    for tab in tab_staves:
        std = pairs.get(id(tab))
        if std is not None:
            tab_for_top[id(std)] = tab
        tab_for_top[id(tab)] = tab
    nav_marks, nav_unowned = _assign_nav_marks(
        _read_navigation_marks(page), tab_staves + std_staves, tab_for_top)
    # _read_staff ties harmonic markers to notes and leaves the rest here.
    harmonic_markers, _unowned = _assign_nav_marks(
        harmonic_signs.read_markers(page), tab_staves + std_staves, tab_for_top)
    run.nav_unanchored += len(nav_unowned)
    decoded = {}
    grids = []
    for si, staff in enumerate(tab_staves):
        toks = by_staff.get(si, [])
        if not toks:
            continue
        grids.append(_read_staff(run, page_idx, page, staff, toks, vseg, pairs.get(id(staff)),
                                 pair_reasons.get(id(staff)), decoded, nav_marks,
                                 harmonic_markers))
    _locate_unassigned_digits(run, unmatched, grids)
    _locate_harmonic_signs(run, grids, harmonic_markers, empty_brackets)

    # Left over: marks on a tab staff with no fret numbers, so no bars.
    run.nav_unanchored += sum(len(rest) for rest in nav_marks.values())


def _locate_harmonic_signs(run, grids, markers, empty_brackets):
    """Put each read staff's untied harmonic markers and empty bracket pairs
    in the bars they sit in (see harmonic_signs)."""
    for staff, bounds, first_bar, _first_column in grids:
        for marker in markers.get(id(staff), ()):
            run.bar_marks.append((bar_at(bounds, first_bar, marker.x0),
                                  IssueKind.HARMONIC_MARKER_UNREAD,
                                  {"marker": marker.text, "marker_box": marker.box()}))
        for x, string in empty_brackets.get(id(staff), ()):
            run.bar_marks.append((bar_at(bounds, first_bar, x), IssueKind.HARMONIC_UNPLACED,
                                  {"string": string, "cause": "bracket_empty"}))


def _locate_unassigned_digits(run, unmatched, grids):
    """Locate digits on no string just outside a read staff, for the issue
    records. Bar numbers and a lone triplet "3" are skipped."""
    for tok in unmatched:
        best = None
        for staff, bounds, first_bar, first_column in grids:
            if not staff.x0 - 5 <= tok.x0 <= staff.x1 + 5:
                continue
            band = staff.spacing * 0.75
            gap = max(staff.top - band - tok.yc, tok.yc - staff.bottom - band)
            if gap > staff.spacing * DIGIT_NEAR_SPACINGS:
                continue
            if best is None or gap < best[0]:
                best = (gap, staff, bounds, first_bar, first_column)
        if best is None:
            continue
        _gap, staff, bounds, first_bar, first_column = best
        bar = bar_at(bounds, first_bar, tok.x0)
        above, below = tok.yc < staff.top, tok.yc > staff.bottom
        if tok.text == "3" and (above or below):
            continue
        if above and tok.x0 < first_column:
            continue
        if bar == first_bar and int(tok.text) in (bar, bar - 1):
            continue
        run.bar_marks.append((bar, IssueKind.DIGIT_UNASSIGNED, {"digit": tok.text}))


def _read_staff(run, page_idx, page, staff, toks, vseg, std_staff, pair_reason, decoded,
                nav_marks, harmonic_markers):
    """One tab staff: its bars, appended to `all_measures`, and the repeat,
    volta and navigation marks anchored to them."""
    notes, rejected, suspicious = _merge_multidigit(toks, staff)
    run.rejected_merges_total += rejected
    run.suspicious_frets_total += suspicious
    columns = _group_into_columns(notes)
    harmonic_markers[id(staff)] = harmonic_signs.tie_markers(
        columns, harmonic_markers.get(id(staff), ()), staff.spacing)
    barline_recs = _detect_barlines(vseg, staff, page)
    col_xs = [c["x"] for c in columns]
    lo, hi = min(col_xs) - 5, max(col_xs) + 5
    bars = [bl.x for bl in barline_recs if lo <= bl.x <= hi]
    bounds = sorted(set([staff.x0] + bars + [staff.x1]))

    measure_idx = 0
    measures_for_staff = [[] for _ in range(len(bounds) - 1)]
    for col in columns:
        while measure_idx < len(bounds) - 2 and col["x"] >= bounds[measure_idx + 1]:
            measure_idx += 1
        measures_for_staff[measure_idx].append(col)

    source = _resolve_rhythm_source(page, std_staff, pair_reason, decoded)
    decode_counted = _tally_rhythm_source(run, source, page_idx, std_staff)

    # Where to look up the meter, which is resolved per bar.
    anchor_y = std_staff.top if std_staff is not None else staff.top

    # Wider than notehead-to-digit jitter, tight enough for a dense passage.
    x_tol = staff.spacing * 2.5
    if source.uses_glyphs:
        # col["x"] is a digit's left edge, a note event's x the notehead centre.
        avg_digit_w = (sum(t.width for t in toks) / len(toks)) if toks else 5.0
        for col in columns:
            col["xc"] = col["x"] + avg_digit_w / 2

    # Each bar read appends one measure, so the staff owns the run from here.
    staff_first_bar = len(run.all_measures) + 1
    for i, m_cols in enumerate(measures_for_staff):
        _read_bar(run, source, std_staff, page_idx, anchor_y, x_tol, m_cols,
                  bounds[i], bounds[i + 1], staff_first_bar + i)
    run.prov_bars[source.provenance].extend(
        range(staff_first_bar, len(run.all_measures) + 1))
    # A bar's crop spans the whole system, padded for ledger notes above and
    # low-string digits below, clamped to the page.
    top_staff = std_staff if std_staff is not None else staff
    system_top = max(0.0, top_staff.top - top_staff.spacing * REGION_PAD_ABOVE)
    system_bottom = min(page.rect.height, staff.bottom + staff.spacing * REGION_PAD_BELOW)
    for i in range(len(bounds) - 1):
        run.bar_regions.append({
            "bar": staff_first_bar + i, "page": page_idx + 1,
            "x0": round(bounds[i], 1), "y0": round(system_top, 1),
            "x1": round(bounds[i + 1], 1), "y1": round(system_bottom, 1),
        })
    if decode_counted:
        _locate_decode_marks(run, source.stats, bounds, staff_first_bar)

    _read_form_marks(run, page, staff, std_staff, barline_recs, bounds, lo, hi,
                     staff_first_bar)

    staff_nav, staff_nav_refused = _apply_nav_marks(
        nav_marks.pop(id(staff), ()), bounds, staff_first_bar, staff.spacing)
    run.nav_anchored.extend(staff_nav)
    run.nav_unanchored += len(staff_nav_refused)
    run.nav_refused.extend(staff_nav_refused)
    return staff, bounds, staff_first_bar, min(col_xs)


def _locate_decode_marks(run, stats, bounds, first_bar):
    """Put the decode's stemless noteheads and unattached dots in the bars
    they sit in - located once per decode, as they are counted once."""
    for x in stats.get("no_stem_at") or ():
        run.bar_marks.append((bar_at(bounds, first_bar, x), IssueKind.STEM_MISSING, {}))
    for x, count, cause in stats.get("dots_unassigned_at") or ():
        run.bar_marks.append((bar_at(bounds, first_bar, x), IssueKind.DOT_UNATTACHED,
                              {"count": count, "dot_cause": cause}))


def _tally_rhythm_source(run, source, page_idx, std_staff):
    """Count this staff's rhythm source; add its decode's stats once per notation
    staff. Returns whether this call added them."""
    run.prov_counts[source.provenance] += 1
    if source.detail and source.detail not in run.prov_details[source.provenance]:
        run.prov_details[source.provenance].append(source.detail)
    for fw in source.stats.get("font_warnings") or []:
        if fw not in run.font_warnings_seen:
            run.font_warnings_seen.append(fw)
    if not source.uses_glyphs:
        return False
    seen_key = (page_idx, id(std_staff))
    if seen_key in run.decode_seen:
        return False
    run.decode_seen.add(seen_key)
    stats = source.stats
    staff_no_stem = stats.get("no_stem_noteheads", 0)
    if staff_no_stem:
        run.no_stem_notes += staff_no_stem
        run.no_stem_staves += 1
    if stats.get("stem_count", 0) == 0 and stats.get("stem_bearing_noteheads", 0):
        run.staves_stemless += 1
    staff_dots_unassigned = stats.get("dots_unassigned", 0)
    if staff_dots_unassigned:
        run.dots_unassigned_total += staff_dots_unassigned
        run.dots_unassigned_no_candidate_total += stats.get("dots_unassigned_no_candidate", 0)
        run.dots_unassigned_eliminated_total += stats.get("dots_unassigned_eliminated", 0)
        run.dots_unassigned_staves += 1
    staff_coincident_unsplit = stats.get("coincident_unsplit_pairs", 0)
    if staff_coincident_unsplit:
        run.coincident_unsplit_total += staff_coincident_unsplit
        run.coincident_unsplit_staves += 1
    return True


def _read_bar(run, source, std_staff, page_idx, anchor_y, x_tol, m_cols, m_lo, m_hi,
              bar_number):
    """One bar's beats, appended to `all_measures`, against the meter at its own position."""
    bar_ts = _ts_at(run.ts_timeline, page_idx, anchor_y, m_lo) or run.ts
    measure_quarter_len = _measure_quarter_length(bar_ts)
    if source.uses_glyphs:
        (voices, unmatched_cols, unmatched_notes, shared_digits,
         overlong_reduced, wm_rests_separated, notes_missing) = (
            _build_measure_beats_glyph(
                m_cols, m_lo, m_hi, source.note_events, source.note_xs,
                x_tol, std_staff.spacing, measure_quarter_len,
            )
        )
        run.unmatched_columns_glyph += unmatched_cols
        run.unmatched_glyph_notes_total += unmatched_notes
        run.notes_missing_total += notes_missing
        tally = run.bar_tallies[bar_number]
        tally["unmatched_columns"] += unmatched_cols
        tally["notes_missing"] += notes_missing
        tally["rests_shortened"] += overlong_reduced
        run.unison_digits_shared_total += shared_digits
        run.overlong_rests_reduced_total += overlong_reduced
        if overlong_reduced:
            run.overlong_rest_bars.append(bar_number)
        run.whole_measure_rests_separated_total += wm_rests_separated
        if wm_rests_separated:
            run.whole_measure_rest_bars.append(bar_number)
        if len(voices) > 1:
            run.multivoice_bars += 1
        if not voices:
            # A bar of rests keeps the numbering. Not marked inferred: a voice of
            # only `<forward>` would leave Rule 8 nothing to sum. Counted as unread.
            voices = [_rest_beats_for(measure_quarter_len)]
            run.unread_bars.append(len(run.all_measures) + 1)
        run.all_measures.append((voices, bar_ts))
        return
    if not m_cols:
        # As above. Rests that add up to the meter, not one snapped value (3/4
        # would snap to a whole rest).
        run.unread_bars.append(len(run.all_measures) + 1)
        run.all_measures.append((_rest_beats_for(measure_quarter_len), bar_ts))
        return
    durations_q = _infer_measure_rhythm(m_cols, measure_quarter_len, m_hi)
    beats = [(_snap_duration(dq), 0, col["notes"]) for col, dq in zip(m_cols, durations_q)]
    run.all_measures.append((beats, bar_ts))


def _read_form_marks(run, page, staff, std_staff, barline_recs, bounds, lo, hi,
                     staff_first_bar):
    """Repeat barlines and volta brackets on one staff, read after its bars
    exist so they anchor to document-level measure numbers."""
    staff_repeats_unread, staff_unanchored = _apply_repeat_marks(
        barline_recs, bounds, lo, hi, staff_first_bar, run.form_marks, staff.spacing)
    run.repeats_unread_bars.extend(staff_repeats_unread)
    run.form_marks_unanchored_bars.extend(staff_unanchored)

    # A volta bracket is drawn above the system's top staff, never the tab staff.
    if std_staff is None:
        return
    # Measured in the notation staff's spaces, which are smaller than the tab staff's.
    brackets, volta_hooks = _read_volta_brackets(
        page, std_staff.top, std_staff.spacing, std_staff.x0, std_staff.x1)
    endings, unread, volta_unanchored = _associate_voltas(
        brackets, volta_hooks, barline_recs, bounds, lo, hi, staff_first_bar,
        std_staff.spacing, staff.spacing)
    run.endings_unread_bars.extend(unread)
    run.form_marks_unanchored_bars.extend(volta_unanchored)
    for first_bar, last_bar, number, ending_type, truncated in endings:
        run.ending_numbers_seen.add(number)
        _add_form_mark(run.form_marks, first_bar, "left", ending_number=number,
                       ending_type="start")
        _add_form_mark(run.form_marks, last_bar, "right", ending_number=number,
                       ending_type=ending_type)
        if truncated:
            run.endings_truncated_bars.append(first_bar)


def _report_rhythm(run):
    """The rhythm warnings and confidence."""
    run.conformance = _bar_conformance(run.all_measures)
    rhythm_warnings, run.rhythm_confidence = _rhythm_report(
        run.prov_counts, run.prov_details, run.conformance, tuple(run.unread_bars),
        prov_bars=run.prov_bars, no_stem_notes=run.no_stem_notes,
        no_stem_staves=run.no_stem_staves,
        staves_stemless=run.staves_stemless,
        dots_unassigned=run.dots_unassigned_total,
        dots_unassigned_no_candidate=run.dots_unassigned_no_candidate_total,
        dots_unassigned_eliminated=run.dots_unassigned_eliminated_total,
        dots_unassigned_staves=run.dots_unassigned_staves,
        coincident_unsplit_pairs=run.coincident_unsplit_total,
        coincident_unsplit_staves=run.coincident_unsplit_staves,
        unison_digits_shared=run.unison_digits_shared_total,
        overlong_rests_reduced=run.overlong_rests_reduced_total,
        overlong_rest_bars=tuple(sorted(run.overlong_rest_bars)),
        whole_measure_rests_separated=run.whole_measure_rests_separated_total,
        whole_measure_rest_bars=tuple(sorted(run.whole_measure_rest_bars)),
    )
    run.warnings.extend(rhythm_warnings)
    # Font problems not already given as a staff's "rhythm source" reason.
    already = "\n".join(run.warnings)
    for fw in run.font_warnings_seen[:3]:
        if fw not in already:
            run.warnings.append(f"music font: {fw}")


def _report_frets(run):
    """Warnings about the voices, the digits and the notes as read."""
    warnings = run.warnings
    if run.multivoice_bars:
        warnings.append(
            f"{run.multivoice_bars} bar(s) were transcribed as two concurrent voices, split by "
            "the direction of the stems the score engraves them with"
        )
    if run.unmatched_columns_glyph:
        warnings.append(
            f"{run.unmatched_columns_glyph} fret number(s) could not be matched to a note in the "
            "engraved notation and got an estimated duration instead - treat those specific notes "
            "as low confidence"
        )
    if run.unmatched_glyph_notes_total:
        warnings.append(
            f"{run.unmatched_glyph_notes_total} notehead(s) read from the engraved notation "
            "matched no fret number of their own - where a chord's fret numbers went to another "
            "of its noteheads the note is still written, and the fret confidence counts only the "
            "notes actually missing"
        )
    if run.unmatched_total:
        warnings.append(
            f"{run.unmatched_total} digit token(s) near a tab staff could not be assigned to a "
            "string"
        )
    if run.rejected_merges_total:
        warnings.append(
            f"{run.rejected_merges_total} adjacent-digit merge(s) were rejected because they "
            f"would have produced a fret number above {_MAX_SANE_FRET} ({_MAX_SANE_TOUCH_FRET} for "
            "a bracketed harmonic) - kept as separate notes instead"
        )
    if run.suspicious_frets_total:
        warnings.append(
            f"{run.suspicious_frets_total} fret number(s) above {_MAX_SANE_FRET} were read "
            "directly from the PDF's own text (not from a merge) - likely two adjacent notes "
            "rendered as one text span in the source - treat those frets as low confidence"
        )
    # A note past MusicXML's octave range is emitted as a rest of its length.
    run.unwritable = mxl.unrepresentable_notes(run.all_measures, run.tuning,
                                               fifths=run.key_fifths)
    if run.unwritable:
        warnings.append(
            f"{run.unwritable} note(s) sit outside the range a MusicXML pitch can express - an "
            "impossible fret number puts them there - and are emitted as a rest of the same "
            "length rather than as a note at some other pitch"
        )


def _report_form(run):
    """Warnings about repeat, volta and navigation marks read only partly."""
    warnings = run.warnings
    if run.repeats_unread_bars:
        warnings.append(
            f"{len(run.repeats_unread_bars)} repeat barline(s) had dots next to a barline group "
            "but the dots could not be resolved to a clean forward/backward direction, so no "
            f"<repeat> was written for them. The bars are: "
            f"{', '.join(str(n) for n in run.repeats_unread_bars[:_BARS_LISTED])}."
        )
    if run.endings_unread_bars:
        warnings.append(
            f"{len(run.endings_unread_bars)} volta bracket(s) had a left hook landing on a "
            "barline but no readable ending number nearby, so no <ending> was written for them. "
            f"The bars are: {', '.join(str(n) for n in run.endings_unread_bars[:_BARS_LISTED])}."
        )
    if run.endings_truncated_bars:
        warnings.append(
            f"{len(run.endings_truncated_bars)} volta ending(s) could not have their last bar "
            "established (no backward repeat closing them, and the bracket's drawn right end "
            "snaps to no boundary), so each was written over its first bar only. The bars are: "
            f"{', '.join(str(n) for n in run.endings_truncated_bars[:_BARS_LISTED])}."
        )
    if run.form_marks_unanchored_bars:
        warnings.append(
            f"{len(run.form_marks_unanchored_bars)} repeat or volta mark(s) had no bar boundary "
            "to anchor to and were dropped. Nearest bars: "
            f"{', '.join(str(n) for n in run.form_marks_unanchored_bars[:_BARS_LISTED])}."
        )
    run.nav_directions, run.nav_unresolved_bars, nav_coda_was_refused = _resolve_nav_marks(
        run.nav_anchored, run.nav_refused)
    if run.nav_unresolved_bars:
        # A coda read but refused for having no bar wasn't "not read".
        coda_clause = (
            "a To Coda or al Coda whose coda this score draws on a system this "
            "transcription does not hold (see the unanchored count below)"
            if nav_coda_was_refused else
            "a To Coda or al Coda with no coda read"
        )
        warnings.append(
            f"{len(run.nav_unresolved_bars)} bar(s) carry a navigation instruction naming a jump "
            f"this transcription holds no target for - a D.S. with no segno read, {coda_clause}, "
            "or an al Fine with no Fine - so each is written as the words the page prints, with "
            "no playback jump attached. The bars are: "
            f"{', '.join(str(n) for n in run.nav_unresolved_bars[:_BARS_LISTED])}."
        )
    if run.nav_unanchored:
        warnings.append(
            f"{run.nav_unanchored} navigation mark(s) were read off the page but sit against no "
            "bar this transcription holds - drawn outside the horizontal span of the staff below "
            "them (usually a coda engraved as its own short system, which the staff detector "
            "does not report), too far from any staff, or on a staff no fret numbers were read "
            "from - and were left out rather than moved onto a bar the page does not draw them "
            "over"
        )
    if run.ending_numbers_seen:
        try:
            seen_ints = sorted({int(n.split(",")[0]) for n in run.ending_numbers_seen})
        except ValueError:
            seen_ints = []
        if seen_ints and seen_ints != list(range(1, seen_ints[-1] + 1)):
            run.endings_incomplete = 1
            warnings.append(
                "the volta ending numbers read from this score do not form a run starting at 1 "
                f"({', '.join(str(n) for n in seen_ints)}) - written as read rather than guessed"
            )


def _refuse_without_frets(run):
    """The refusal for tab staves with no fret digit matched to a string."""
    return ExtractionResult(
        extractable=False,
        reason=(
            "tab staff systems were found but no fret-number digits could be matched to a "
            "string - likely an outlined-text export where fret numbers are vector paths, "
            "not selectable text"
        ),
        tab_staff_count=run.tab_count,
        standard_staff_count=run.std_count,
        pages_processed=len(run.pages_with_tab),
        warnings=run.warnings,
        systems_unread=run.systems_unread,
        systems_unread_pages=run.systems_unread_pages,
        meter_digits_unreadable=run.meter_digits_unreadable,
        digits_unassigned=run.unmatched_total,
    )


def _close_ties(run):
    """Close ties over the whole model, since a tie's second note is often in the next bar."""
    run.tie_report = _resolve_ties(run.all_measures)
    if run.tie_report.unpaired:
        where = (f" Bars: {_bar_list(run.tie_report.bars)}."
                 if run.tie_report.bars else "")
        run.warnings.append(
            f"{run.tie_report.unpaired} end(s) of a tie were found in the engraving whose other "
            "end was not, so those ties are not written and their second note is transcribed "
            "as separately re-struck rather than held. A tie drawn across a system break is "
            "the usual cause: the engraving splits it into two partial curves whose notes sit "
            f"on different staves, and neither half finds its partner.{where}"
        )


def _meter_confidence(run):
    ts_confidence = {
        "manual override": "n/a - caller supplied",
        "glyph-decoded": "high - read directly from the time-signature digit glyphs printed on the score",
        "auto-detected": "medium - read from page text",
    }.get(run.ts_source, "low - not detected, assumed 4/4")
    if len(run.meters_in_force) > 1 and run.ts_source == "glyph-decoded":
        ts_confidence = (
            "medium - read directly from the time-signature digit glyphs, but the score changes "
            "meter part-way through"
        )
    if run.meter_digits_unreadable:
        # A caller-supplied "n/a" is on no _relabel rung, so it only gains the reason.
        ts_confidence = _relabel(
            ts_confidence, "medium",
            f"{run.meter_digits_unreadable} printed meter(s) on this score were refused because a "
            "glyph with no category sits among their digits, so a meter this score prints was "
            "not read",
        )
    return ts_confidence


def _structure_confidence(run):
    """The repeat and navigation confidence, kept apart from `rhythm`."""
    structure_issues = (len(run.repeats_unread_bars) + len(run.endings_unread_bars)
                        + len(run.endings_truncated_bars) + len(run.form_marks_unanchored_bars)
                        + run.endings_incomplete
                        + len(run.nav_unresolved_bars) + run.nav_unanchored)
    # A lost system comes first: the bars a jump names may be on it.
    if run.systems_unread:
        return (
            f"low - {run.systems_unread} system(s) on this score could not be read at all "
            f"(page(s) {_bar_list(run.systems_unread_pages)}), so their bars are missing from "
            "this transcription entirely and any repeat or navigation mark naming them has "
            "nothing to point at"
        )
    if not run.form_marks and not run.nav_directions and not structure_issues:
        return (
            "n/a - no repeat barlines, volta brackets or navigation marks were found on this "
            "score"
        )
    if structure_issues:
        return (
            f"medium - {structure_issues} repeat/volta/navigation mark(s) could not be read in "
            "full and were left out rather than guessed"
        )
    return (
        "high - repeat barlines, volta brackets and navigation marks read directly from the "
        "score's own engraving"
    )


def _tuning_confidence(run):
    """How the tuning was obtained. A printed name is a label, not a reading of
    the strings, so it caps at medium, and an unapplied instruction lowers it."""
    if run.tuning_source == TUNING_FROM_INSTRUMENT:
        return (
            "high - the tuning of the instrument this score is assigned; the fret numbers are "
            "read from the page and sounded against it"
        )
    if run.tuning_source == TUNING_FROM_LABEL:
        if run.tuning_unread:
            return (
                f"low - recognised the tuning name {run.tuning_label!r}, but the page also prints "
                + " and ".join(run.tuning_unread)
                + " which is not applied, so the sounding pitches are wrong by whatever that asks "
                "for"
            )
        return (
            f"medium - recognised the tuning name {run.tuning_label!r} printed on the page; the "
            "strings were not verified against the notation, so a name that is wrong or "
            "incomplete would not be caught here"
        )
    return (
        "low - no tuning was read from the page and no instrument is assigned, so the "
        "standard six-string tuning is assumed; the fret numbers are read from the page but "
        "the pitches they sound are only as right as that assumption"
    )


def _result(run):
    """The emitted MusicXML and every figure reported beside it."""
    title = Path(run.pdf_path).stem
    musicxml = mxl.build(title, run.tempo, run.tuning, run.ts, run.all_measures,
                         fifths=run.key_fifths, barlines=run.form_marks,
                         directions=run.nav_directions)
    # What the emitted score holds: no `<forward>` beats, no unwritable notes.
    beats_total = mxl.written_beats(run.all_measures)
    notes_total = sum(len(notes) for beats, _ in run.all_measures
                      for v in mxl.voices_of(beats) for _, _, notes in v) - run.unwritable

    confidence = {
        "frets": _fret_confidence(run.discard_note, notes_total, run.notes_missing_total),
        "rhythm": run.rhythm_confidence,
        "time_signature": _meter_confidence(run),
        "tuning": _tuning_confidence(run),
        "structure": _structure_confidence(run),
        "key_signature": (
            "high - read from the accidentals engraved between the clef and the meter; affects "
            "enharmonic spelling only"
            if run.key_source == "glyph-decoded" else
            "not detected - notes are spelled as if there were no key signature, which affects "
            "how accidentals are written and not which pitches sound"
        ),
    }
    conformance = run.conformance
    prov_counts = run.prov_counts
    return ExtractionResult(
        extractable=True,
        musicxml=musicxml,
        title=title,
        tempo=run.tempo,
        tuning=run.tuning,
        tuning_label=run.tuning_label,
        tuning_source=run.tuning_source,
        tuning_unread=run.tuning_unread,
        time_signature=run.ts,
        time_signature_source=run.ts_source,
        key_fifths=run.key_fifths,
        key_signature_source=run.key_source,
        bars=len(run.all_measures),
        beats=beats_total,
        notes=notes_total,
        bars_overfull=conformance.overfull,
        bars_short=conformance.short,
        bars_defective=conformance.defective,
        bars_measured=conformance.counted,
        defective_bars=list(conformance.defective_bars),
        bars_padded=conformance.padded,
        padded_bars=list(conformance.padded_bars),
        inferred_rest_quarters=conformance.inferred_quarters,
        bars_unread=len(run.unread_bars),
        unread_bars=list(run.unread_bars),
        bars_anacrusis=conformance.anacrusis,
        anacrusis_bars=list(conformance.anacrusis_bars),
        tab_staff_count=run.tab_count,
        standard_staff_count=run.std_count,
        pages_processed=len(run.pages_with_tab),
        confidence=confidence,
        warnings=run.warnings,
        rhythm_provenance=dict(prov_counts),
        spacing_bars=sorted(run.prov_bars.get(PROV_SPACING, ())),
        degraded_bars=sorted(run.prov_bars.get(PROV_GLYPHS_DEGRADED, ())),
        staves_spacing_rhythm=prov_counts.get(PROV_SPACING, 0),
        staves_degraded_rhythm=prov_counts.get(PROV_GLYPHS_DEGRADED, 0),
        meter_digits_unreadable=run.meter_digits_unreadable,
        notes_no_stem=run.no_stem_notes,
        staves_no_stem=run.no_stem_staves,
        staves_stemless=run.staves_stemless,
        dots_unassigned=run.dots_unassigned_total,
        dots_unassigned_no_candidate=run.dots_unassigned_no_candidate_total,
        dots_unassigned_eliminated=run.dots_unassigned_eliminated_total,
        staves_dots_unassigned=run.dots_unassigned_staves,
        coincident_unsplit_pairs=run.coincident_unsplit_total,
        staves_coincident_unsplit=run.coincident_unsplit_staves,
        unison_digits_shared=run.unison_digits_shared_total,
        repeats_unread=len(run.repeats_unread_bars),
        repeats_unread_bars=list(run.repeats_unread_bars),
        endings_unread=len(run.endings_unread_bars),
        endings_unread_bars=list(run.endings_unread_bars),
        endings_truncated=len(run.endings_truncated_bars),
        endings_truncated_bars=list(run.endings_truncated_bars),
        form_marks_unanchored=len(run.form_marks_unanchored_bars),
        form_marks_unanchored_bars=list(run.form_marks_unanchored_bars),
        endings_incomplete=run.endings_incomplete,
        systems_unread=run.systems_unread,
        systems_unread_pages=run.systems_unread_pages,
        nav_marks_unanchored=run.nav_unanchored,
        nav_marks_unresolved=len(run.nav_unresolved_bars),
        nav_marks_unresolved_bars=run.nav_unresolved_bars,
        tie_ends_unpaired=run.tie_report.unpaired,
        tie_ends_unpaired_bars=list(run.tie_report.bars),
        noteheads_unmatched=run.unmatched_glyph_notes_total,
        digits_unassigned=run.unmatched_total,
        bar_issues=bar_issues(
            measures=run.all_measures, conformance=conformance,
            unread_bars=run.unread_bars, prov_bars=run.prov_bars,
            tallies=run.bar_tallies, marks=run.bar_marks, tie_ends=run.tie_report.ends,
            repeats_unread_bars=run.repeats_unread_bars,
            endings_unread_bars=run.endings_unread_bars,
            endings_truncated_bars=run.endings_truncated_bars,
            nav_unresolved_bars=run.nav_unresolved_bars,
            tuning=run.tuning, fifths=run.key_fifths,
            spacing_provenance=PROV_SPACING, degraded_provenance=PROV_GLYPHS_DEGRADED),
        bar_regions=run.bar_regions,
    )
