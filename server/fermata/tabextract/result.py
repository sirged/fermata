"""ExtractionResult: the MusicXML, and every figure that says how much of it
was read off the page."""

from __future__ import annotations

from dataclasses import dataclass, field

from .frets import DEFAULT_TUNING


@dataclass
class ExtractionResult:
    extractable: bool
    reason: str | None = None
    # The extractor hit an unexpected error: a fault to report, not a PDF with no tab.
    crashed: bool = False
    # MusicXML 4.0 score-partwise, following docs/musicxml-tab-profile.md.
    musicxml: str | None = None
    title: str | None = None
    tempo: int | None = None
    tuning: list[str] = field(default_factory=lambda: list(DEFAULT_TUNING))
    tuning_label: str | None = None
    # One of the TUNING_* constants; None on a refusal path.
    tuning_source: str | None = None
    # Tuning instructions printed on the page and not applied to `tuning`
    # (unread_tuning_instructions); non-empty means `tuning` is incomplete.
    tuning_unread: list[str] = field(default_factory=list)
    time_signature: tuple[int, int] | None = None
    time_signature_source: str = "not detected"
    # MusicXML `fifths` (positive sharps, negative flats). Only picks between
    # enharmonic spellings (musicxml.spell_pitch), so 0 is a safe default.
    key_fifths: int = 0
    key_signature_source: str = "not detected"
    bars: int = 0
    beats: int = 0
    notes: int = 0
    # Bars failing profile Rule 8. `bars_defective` counts a bar once however it
    # is wrong; overfull + short double-counts a bar wrong both ways.
    bars_overfull: int = 0
    bars_short: int = 0
    bars_defective: int = 0
    bars_measured: int = 0
    # Bar numbers here and below are 1-based, as the emitted measures are numbered.
    defective_bars: list[int] = field(default_factory=list)
    # Bars holding silence deduced from the meter rather than a printed rest,
    # and how many quarter notes of it (_pad_voice_to_budget).
    bars_padded: int = 0
    padded_bars: list[int] = field(default_factory=list)
    inferred_rest_quarters: float = 0.0
    # Bars nothing was read from. Not in bars_defective, since the bar of rests
    # they emit does add up; they do lower the confidence.
    bars_unread: int = 0
    unread_bars: list[int] = field(default_factory=list)
    # Opening pickup bars excused from Rule 8 (_anacrusis_bars). Listed because
    # the exemption is an assumption a reader should be able to check.
    bars_anacrusis: int = 0
    anacrusis_bars: list[int] = field(default_factory=list)
    # Summed across all pages, as analyze() counts them.
    tab_staff_count: int = 0
    standard_staff_count: int = 0
    pages_processed: int = 0
    confidence: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    # Tab staves per rhythm source (PROV_*). Not stored or returned by the API.
    rhythm_provenance: dict = field(default_factory=dict)
    # Bars whose durations came from note spacing, and bars read from the
    # glyphs with something on their staff left unread.
    spacing_bars: list[int] = field(default_factory=list)
    degraded_bars: list[int] = field(default_factory=list)
    # The same as staff counts. These reach the stored confidence and the API
    # (routes.transcription._BAR_KEYS), and cap the rhythm confidence (_rhythm_report).
    staves_spacing_rhythm: int = 0
    staves_degraded_rhythm: int = 0
    # Staves whose printed meter was refused because an unmapped glyph sat
    # among its digits: dropping it could turn 10/8 into a confident 1/8.
    meter_digits_unreadable: int = 0
    # Filled noteheads with no stem found, emitted unflagged (errs long). Hollow
    # heads read as natural harmonics count too.
    notes_no_stem: int = 0
    staves_no_stem: int = 0
    # Staves with noteheads that need a stem but no stems found at all; unlike
    # staves_no_stem this covers half notes. Such a staff is degraded.
    staves_stemless: int = 0
    # Augmentation dots bound to no note: none in reach, or the one in reach
    # already had a conflicting dot.
    dots_unassigned: int = 0
    dots_unassigned_no_candidate: int = 0
    dots_unassigned_eliminated: int = 0
    staves_dots_unassigned: int = 0
    # Unison pairs (one glyph drawn twice) with one candidate stem, so both
    # copies stay on one voice.
    coincident_unsplit_pairs: int = 0
    staves_coincident_unsplit: int = 0
    # Noteheads given their unison twin's fret number: the tab prints a shared
    # unison once, so the second voice's digit is inferred.
    unison_digits_shared: int = 0
    # Repeats and voltas read only partly, so left out (profile Rule 15). A
    # truncated ending is emitted over its first bar only.
    repeats_unread: int = 0
    repeats_unread_bars: list[int] = field(default_factory=list)
    endings_unread: int = 0
    endings_unread_bars: list[int] = field(default_factory=list)
    endings_truncated: int = 0
    endings_truncated_bars: list[int] = field(default_factory=list)
    form_marks_unanchored: int = 0
    form_marks_unanchored_bars: list[int] = field(default_factory=list)
    endings_incomplete: int = 0
    # Navigation marks (profile Rule 16) with no bar to name, or written as
    # words with no <sound> because the target wasn't read.
    nav_marks_unanchored: int = 0
    nav_marks_unresolved: int = 0
    nav_marks_unresolved_bars: list[int] = field(default_factory=list)
    # Staff-sized groups of neither 5 nor 6 lines, never read (so pages, not
    # bars). Other figures cover read systems only, so this can lower bars_defective.
    systems_unread: int = 0
    systems_unread_pages: list[int] = field(default_factory=list)
    # Ties dropped because the held-into note wasn't found, so it is struck
    # twice; usually a tie across a system break.
    tie_ends_unpaired: int = 0
    tie_ends_unpaired_bars: list[int] = field(default_factory=list)
    # Noteheads matched to no fret number. Not missing notes: a chord read as
    # two onsets can give all its digits to the first (see _fret_confidence).
    noteheads_unmatched: int = 0
    # Digits near a tab staff placed on no string. Includes fingerings and bar
    # numbers, so a ceiling on lost frets.
    digits_unassigned: int = 0
    # One record per thing to check against the page: bar, issues.IssueKind,
    # the figures, and a pattern_key shared by records one answer may settle.
    bar_issues: list[dict] = field(default_factory=list)
    # Per bar, in PDF points: its page (1-based) and its system's box between
    # the bar's two boundaries.
    bar_regions: list[dict] = field(default_factory=list)
