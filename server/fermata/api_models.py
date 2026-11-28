"""Request and response shapes for fermata/routes/. A response field is `| None` or
defaulted wherever some path can omit it, so validation never 500s a real response."""

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

from . import instruments, names, practice, proof
from .tabextract.issues import IssueKind


# --- Request field types ---

# SQLite's INTEGER is 64-bit; a wider id raises OverflowError inside the query.
SQLITE_MAX_INTEGER = 2**63 - 1

# Pydantic's default mode would coerce `true` to 1 before any validator runs.
Count = Annotated[StrictInt, Field()]


# --- System ---


class HealthOut(BaseModel):
    status: str


class VersionOut(BaseModel):
    version: str
    commit: str
    built: str


class MeOut(BaseModel):
    """The identity a trusted reverse proxy vouched for, shown only; nothing acts on it.
    `enabled: true` (proxy auth on) always comes with a `username`."""

    enabled: bool
    username: str | None


# --- Settings ---


class SettingsOut(BaseModel):
    """The stored preferences."""

    staff_theme: str
    week_starts_on: str
    app_theme: str


# --- Instruments ---


class InstrumentStringOut(BaseModel):
    """One string's nominal tuning and what it sounds under the capo."""

    number: int
    pitch: str
    midi: int
    frequency: float
    sounding_pitch: str
    sounding_midi: int
    sounding_frequency: float


class InstrumentOut(BaseModel):
    id: int
    owner: str
    kind: str
    name: str
    fretted: bool
    string_count: int
    string_pitches: list[str]
    fret_count: int | None
    capo: int | None
    reference_pitch: float
    created_at: str
    updated_at: str
    # Derived, not stored.
    strings: list[InstrumentStringOut]


class InstrumentPresetOut(BaseModel):
    """A built-in tuning: InstrumentOut's fields without id, owner and timestamps."""

    key: str
    name: str
    kind: str
    fretted: bool
    string_count: int
    string_pitches: list[str]
    fret_count: int | None
    capo: int | None
    reference_pitch: float
    strings: list[InstrumentStringOut]


class InstrumentDeleteOut(BaseModel):
    deleted: int
    scores_unlinked: int


class InstrumentLimitsOut(BaseModel):
    """The bounds an instrument definition is checked against on save."""

    max_name_chars: int
    # ECMAScript (u flag): characters dropped from a name before it is measured.
    name_ignored_pattern: str
    min_strings: int
    max_strings: int
    min_frets: int
    max_frets: int
    min_reference_hz: float
    max_reference_hz: float
    default_reference_hz: float
    # MIDI range for a string's open pitch, with and without the capo.
    min_midi: int
    max_midi: int
    # "E2", "F#2", "Eb3"; valid in Python and ECMAScript alike.
    pitch_pattern: str
    # pitch_pattern's capture groups in order: "step", "accidentals", "octave".
    pitch_groups: list[str]


class InstrumentIn(BaseModel):
    """A whole instrument definition; an update replaces it, since a tuning is only
    coherent as a set."""

    # Only "string" is implemented (instruments.VALID_KINDS).
    kind: str = instruments.DEFAULT_KIND
    # The raw ceiling; names.clean_name applies instruments.MAX_NAME_CHARS.
    name: str = Field(max_length=names.MAX_RAW_NAME_CHARS)
    fretted: bool = True
    string_count: int
    string_pitches: list[str]
    fret_count: int | None = None
    capo: int | None = None
    reference_pitch: float = instruments.DEFAULT_REFERENCE_HZ


# --- Scores / library ---


class ScoreOut(BaseModel):
    """A score: its stored columns plus tags, transcription presence, bar
    check progress and practice totals."""

    id: int
    title: str
    composer: str | None
    collection: str | None
    series: str | None
    source: str | None
    path: str
    file_type: str
    content_kind: str
    pages: int | None
    favorite: bool
    hash: str
    size: int
    mtime: float
    last_page: int
    missing_since: str | None
    # Set only on a deleted score; `path` is then its place in the trash.
    deleted_at: str | None
    deleted_from: str | None
    added_at: str
    instrument_id: int | None
    # `key` is a MusicXML `fifths` count (-7..7), not a name, which would claim a mode.
    key: int | None
    tempo: int | None
    difficulty: int | None
    # 'scan', or 'user' once a person has set title or composer.
    metadata_source: str
    # A PDF shown as pages only: never transcribed. Set by hand.
    display_only: bool
    tags: list[str]
    has_transcription: bool
    # bars_checked counts fixed and confirmed bars.
    bars_to_check: int
    bars_checked: int
    practice_seconds: int
    last_practiced: str | None


class DuplicateGroupOut(BaseModel):
    hash: str
    count: int
    scores: list[ScoreOut]


class CollectionOut(BaseModel):
    collection: str
    count: int
    missing: int


class TagOut(BaseModel):
    name: str
    count: int


# Closed ranges, shared by PATCH /scores/{id} and GET /scores' filters.
MIN_KEY_FIFTHS = -7
MAX_KEY_FIFTHS = 7
MIN_TEMPO_BPM = practice.MIN_TEMPO_BPM
MAX_TEMPO_BPM = practice.MAX_TEMPO_BPM
MIN_DIFFICULTY = 1
MAX_DIFFICULTY = 5

KeyFifths = Annotated[StrictInt, Field(ge=MIN_KEY_FIFTHS, le=MAX_KEY_FIFTHS)]
Tempo = Annotated[StrictInt, Field(ge=MIN_TEMPO_BPM, le=MAX_TEMPO_BPM)]
Difficulty = Annotated[StrictInt, Field(ge=MIN_DIFFICULTY, le=MAX_DIFFICULTY)]


class ScorePatch(BaseModel):
    title: str | None = None
    composer: str | None = None
    source: str | None = None
    content_kind: str | None = None
    favorite: bool | None = None
    # 1-based. patch_score also checks it against the page count when known.
    last_page: Annotated[StrictInt, Field(ge=1, le=SQLITE_MAX_INTEGER)] | None = None
    tags: list[str] | None = None
    # Null clears this and the three below.
    instrument_id: int | None = Field(default=None, ge=1, le=SQLITE_MAX_INTEGER)
    key: KeyFifths | None = None
    tempo: Tempo | None = None
    difficulty: Difficulty | None = None
    # PDF only. Setting it removes any transcription and its bar statuses;
    # a hand edit among them is refused with 409 unless `discard_edits`.
    display_only: bool | None = None
    discard_edits: bool = False


# --- Practice: sessions ---


class PracticeSessionOut(BaseModel):
    """One session: the stored row, plus `local_date_source` ('recorded' or 'utc_date'),
    `reached_target` (null without both tempos) and `score_missing` (row gone)."""

    id: int
    owner: str
    score_id: int | None
    activity: str
    mode: str | None
    started_at: str
    local_date: str
    seconds: int
    from_bar: int | None
    to_bar: int | None
    from_page: int | None
    to_page: int | None
    tempo_bpm: int | None
    target_tempo_bpm: int | None
    rating: int | None
    note: str | None
    # The saved drill scope this was practised under, if any.
    preset_id: int | None
    # The idempotency key and the hash of the request it came with, or null.
    client_key: str | None
    client_fingerprint: str | None
    local_date_source: str
    reached_target: bool | None
    score_missing: bool


class PracticeSessionListOut(PracticeSessionOut):
    """A session as GET /api/practice/sessions lists it, plus the piece's title.
    `score_deleted` means in the trash; `score_missing` means the row is gone."""

    score_title: str | None
    score_deleted: bool


class ScorePracticeOut(BaseModel):
    """GET /api/scores/{id}/practice: this piece's recent sessions and totals."""

    sessions: list[PracticeSessionOut]
    session_count: int
    practice_seconds: int
    last_practiced: str | None


class LogPracticeOut(ScorePracticeOut):
    """POST /api/scores/{id}/practice: the session just logged, plus recent sessions and totals."""

    session: PracticeSessionOut


class SessionListOut(BaseModel):
    sessions: list[PracticeSessionListOut]
    total: int
    truncated: bool


class TopScoreOut(BaseModel):
    id: int
    title: str
    practice_seconds: int
    # In the trash: still counted, but not to be linked to.
    deleted: bool


class PracticeSummaryOut(BaseModel):
    week_seconds: int
    week_sessions: int
    top_scores: list[TopScoreOut]


class SessionDeleteOut(BaseModel):
    deleted: int


class PracticeIn(BaseModel):
    """A session logged against the score in the path; only `seconds` is required."""

    seconds: Count
    activity: str | None = None
    mode: str | None = None
    # The practiser's own calendar day; omit it to use the UTC day.
    local_date: str | None = None
    from_bar: Count | None = None
    to_bar: Count | None = None
    from_page: Count | None = None
    to_page: Count | None = None
    tempo_bpm: Count | None = None
    target_tempo_bpm: Count | None = None
    rating: Count | None = None
    note: str | None = Field(default=None, max_length=practice.MAX_NOTE_CHARS)
    preset_id: Count | None = Field(default=None, ge=1, le=SQLITE_MAX_INTEGER)
    # Idempotency key: a repeat returns the stored session; reused on another
    # request it is a 422.
    client_key: str | None = Field(
        default=None,
        min_length=1,
        max_length=practice.MAX_CLIENT_KEY_CHARS,
        pattern=practice.CLIENT_KEY_PATTERN,
    )


class SessionIn(PracticeIn):
    """A session that names its own score, or names none at all."""

    score_id: Count | None = Field(default=None, ge=1, le=SQLITE_MAX_INTEGER)


# The most values a patch's `expected` may list for one field.
MAX_EXPECTED_VALUES = 20


class SessionPatch(BaseModel):
    """Detail added to, or corrected on, a stored session; an explicit null clears a
    field, and the merged record is checked in full."""

    seconds: Count | None = None
    activity: str | None = None
    mode: str | None = None
    local_date: str | None = None
    from_bar: Count | None = None
    to_bar: Count | None = None
    from_page: Count | None = None
    to_page: Count | None = None
    tempo_bpm: Count | None = None
    target_tempo_bpm: Count | None = None
    rating: Count | None = None
    note: str | None = Field(default=None, max_length=practice.MAX_NOTE_CHARS)
    preset_id: Count | None = Field(default=None, ge=1, le=SQLITE_MAX_INTEGER)
    # Per field, the values this client may have left there; a field holding none
    # of them (nor the patch's value) was changed elsewhere: 409.
    expected: dict[str, list[StrictInt | str | None]] | None = None

    @model_validator(mode="after")
    def _expected_names_fields(self):
        if self.expected is None:
            return self
        fields = set(type(self).model_fields) - {"expected"}
        unknown = sorted(set(self.expected) - fields)
        if unknown:
            raise ValueError(f"expected names fields a patch cannot change: {', '.join(unknown)}")
        for name, values in self.expected.items():
            if not 1 <= len(values) <= MAX_EXPECTED_VALUES:
                raise ValueError(
                    f"expected.{name} lists between 1 and {MAX_EXPECTED_VALUES} values"
                )
        return self


# --- Practice: history / review facts ---


class DayFactOut(BaseModel):
    """One day's totals; `inferred` counts sessions dated by UTC day."""

    date: str
    seconds: int
    sessions: int
    inferred: int


class ByScoreOut(BaseModel):
    score_id: int
    title: str
    seconds: int
    sessions: int
    last_practised: str | None
    deleted: bool


class ByActivityOut(BaseModel):
    activity: str
    seconds: int
    sessions: int


class PeriodFactsOut(BaseModel):
    """Practice totals over a period, day by day."""

    days: list[DayFactOut]
    seconds: int
    minutes: int
    days_practised: int
    sessions: int
    sessions_inferred: int


class PracticeHistoryOut(PeriodFactsOut):
    """GET /api/practice/history: totals over one window, by score and by activity."""

    start: str
    end: str
    by_score: list[ByScoreOut]
    by_activity: list[ByActivityOut]
    scores_worked: int
    by_score_truncated: bool


# --- Practice: goals ---


class GoalDayOut(BaseModel):
    """One day inside a goal's progress; `inferred` is null when the goal isn't countable."""

    date: str
    seconds: int
    sessions: int
    inferred: int | None = None


class GoalProgressOut(BaseModel):
    """Where a goal stands: counts and targets. A `met_` field is null when its target
    wasn't set; `countable` is false for a goal about a deleted piece, whose met fields
    and `sessions_inferred` are then null."""

    days: list[GoalDayOut]
    seconds: int
    minutes: int
    days_practised: int
    sessions: int
    sessions_inferred: int | None = None
    status: str
    days_left: int
    countable: bool
    met_days: bool | None
    met_minutes: bool | None
    met: bool | None


class GoalOut(BaseModel):
    """A goal, the piece's title if it names one, and its progress."""

    id: int
    owner: str
    period: str
    period_start: str
    period_end: str
    target_days: int | None
    target_minutes: int | None
    scope: str
    score_id: int | None
    activity: str | None
    intent: str | None
    reflection: str | None
    realistic: str | None
    created_at: str
    updated_at: str
    score_title: str | None
    progress: GoalProgressOut


class CurrentGoalOut(BaseModel):
    goal: GoalOut | None
    today: str
    week_starts_on: str
    week_start: str
    week_end: str


class GoalListOut(BaseModel):
    goals: list[GoalOut]


class GoalDeleteOut(BaseModel):
    deleted: int


class WeekReviewOut(BaseModel):
    """One week of GET /api/practice/review: its facts (unscoped), its goal if set, and
    where the practice went."""

    period: str
    period_start: str
    period_end: str
    status: str
    goal: GoalOut | None
    facts: PeriodFactsOut
    by_score: list[ByScoreOut]
    by_activity: list[ByActivityOut]
    scores_worked: int
    by_score_truncated: bool


class PracticeReviewOut(BaseModel):
    today: str
    week_starts_on: str
    weeks: list[WeekReviewOut]


class GoalIn(BaseModel):
    """A whole goal, replacing any set for the same period. Omit `period_start` for
    the period containing today; `period_end` may end it early, never late."""

    period: str | None = None
    period_start: str | None = None
    period_end: str | None = None
    target_days: Count | None = None
    target_minutes: Count | None = None
    scope: str | None = None
    score_id: Count | None = Field(default=None, ge=1, le=SQLITE_MAX_INTEGER)
    activity: str | None = None
    intent: str | None = Field(default=None, max_length=practice.MAX_INTENT_CHARS)


class GoalPatch(BaseModel):
    """A change to a goal already set; targets stay editable while the period runs."""

    target_days: Count | None = None
    target_minutes: Count | None = None
    scope: str | None = None
    score_id: Count | None = Field(default=None, ge=1, le=SQLITE_MAX_INTEGER)
    activity: str | None = None
    intent: str | None = Field(default=None, max_length=practice.MAX_INTENT_CHARS)
    reflection: str | None = Field(default=None, max_length=practice.MAX_REFLECTION_CHARS)
    realistic: str | None = None


# --- Practice: one piece ---


class ScoreAllTimeOut(BaseModel):
    """This piece's whole record, ignoring the window; the dates are null if never
    practised."""

    sessions: int
    seconds: int
    minutes: int
    first_practised: str | None
    last_practised: str | None
    sessions_inferred: int


class TempoPointOut(BaseModel):
    """One session's tempo, as entered; nothing is fitted or smoothed."""

    session_id: int
    date: str
    tempo_bpm: int
    target_tempo_bpm: int | None
    reached_target: bool | None
    mode: str | None


class TempoProgressionOut(BaseModel):
    """The tempo of each session on this piece, oldest first. `axis_low` / `axis_high`
    are chart bounds over tempos and targets, not a personal best."""

    points: list[TempoPointOut]
    count: int
    sessions_without_tempo: int
    axis_low: int | None
    axis_high: int | None
    latest_target: int | None
    comparable: bool


class ByModeOut(BaseModel):
    """Section work against run-throughs for one piece; `mode` null means unstated."""

    mode: str | None
    seconds: int
    sessions: int


class RatingCountOut(BaseModel):
    rating: int
    sessions: int


class RatingsOut(BaseModel):
    """How many sessions got each 1-5 rating: counts, never a mean."""

    counts: list[RatingCountOut]
    rated: int
    unrated: int


class ScoreProgressOut(BaseModel):
    """GET /api/scores/{id}/practice/progress: how one piece is going.
    `grouped_by` names the day each figure is grouped by (local, else UTC). A
    `deleted` piece's practice still counts, but it is not to be linked to."""

    score_id: int
    title: str
    deleted: bool
    practised: bool
    start: str
    end: str
    grouped_by: str
    all_time: ScoreAllTimeOut
    window: PeriodFactsOut
    tempo: TempoProgressionOut
    modes: list[ByModeOut]
    ratings: RatingsOut
    goals: list[GoalOut]
    sessions: list[PracticeSessionOut]
    session_total: int
    sessions_truncated: bool


# --- Transcription ---


class TranscriptionAnalysisOut(BaseModel):
    """GET /api/scores/{id}/transcription/analysis: whether the PDF can be transcribed."""

    extractable: bool
    reason: str | None
    vector: bool
    tab_staff_count: int
    standard_staff_count: int
    page_count: int


def _omitted():
    """A response field left out when it holds nothing."""
    return Field(default=None, exclude_if=lambda value: value is None)


class BarIssueOut(BaseModel):
    """One thing the extractor measured about a bar, to check against the page. Fields
    a kind doesn't use are left out. `pattern_key` is shared by records one answer is
    likely to settle (e.g. `bar_short:3/4:2.5`)."""

    bar: int
    measure_index: int
    kind: IssueKind
    pattern_key: str
    voice: int | None = _omitted()
    time_signature: list[int] | None = _omitted()
    # In quarter notes, and in the meter's own beat (eighths in 6/8).
    expected_quarters: float | None = _omitted()
    found_quarters: float | None = _omitted()
    expected_beats: float | None = _omitted()
    found_beats: float | None = _omitted()
    # voice_padded: the silence deduced from the meter to fill the voice.
    padded_quarters: float | None = _omitted()
    count: int | None = _omitted()
    string: int | None = _omitted()
    fret: int | None = _omitted()
    # fret_beyond_neck: false when no pitch can express it, so a rest stands in.
    written: bool | None = _omitted()
    tie_end: Literal["start", "stop"] | None = _omitted()
    dot_cause: Literal["no_candidate", "eliminated"] | None = _omitted()
    digit: str | None = _omitted()
    cause: Literal["bracket_empty"] | None = _omitted()
    # marker_box is [x0, y0, x1, y1] in PDF points on the bar's page.
    marker: str | None = _omitted()
    marker_box: list[float] | None = _omitted()


class BarRegionOut(BaseModel):
    """Where a bar was read from: its page (1-based) and box, in PDF points from the
    page's top-left corner."""

    bar: int
    page: int
    x0: float
    y0: float
    x1: float
    y1: float


class TranscriptionOut(BaseModel):
    """A stored transcription with its conformance figures and meter/key/tuning
    provenance; figures are null on a hand edit or an older row."""

    id: int
    score_id: int
    format: str
    content: str
    source: str
    # Parsed JSON, or the raw text if it didn't parse.
    confidence: Any = None
    created_at: str
    updated_at: str
    warnings: list[str]

    # Mirrors routes/transcription.py's key tuples (circular import); tests pin them.
    # _BAR_KEYS
    bars_overfull: int | None
    bars_short: int | None
    bars_defective: int | None
    bars_measured: int | None
    bars_padded: int | None
    bars_unread: int | None
    # First-bar pickups excused rather than counted as short.
    bars_anacrusis: int | None
    notes_no_stem: int | None
    staves_no_stem: int | None
    # Notation staves where no stem was found at all though noteheads need one.
    staves_stemless: int | None
    dots_unassigned: int | None
    dots_unassigned_no_candidate: int | None
    dots_unassigned_eliminated: int | None
    staves_dots_unassigned: int | None
    repeats_unread: int | None
    endings_unread: int | None
    endings_truncated: int | None
    form_marks_unanchored: int | None
    endings_incomplete: int | None
    unison_digits_shared: int | None
    coincident_unsplit_pairs: int | None
    staves_coincident_unsplit: int | None
    nav_marks_unanchored: int | None
    nav_marks_unresolved: int | None
    # Systems timed by notehead spacing, and systems read with something unread.
    staves_spacing_rhythm: int | None
    staves_degraded_rhythm: int | None
    # Printed time signatures refused for an unreadable glyph among the digits.
    meter_digits_unreadable: int | None
    # The tie isn't written, so the second note is re-struck rather than held.
    tie_ends_unpaired: int | None
    # Every other figure covers only the systems that were read.
    systems_unread: int | None
    # Not missing notes: a chord read as two onsets can give one head all its digits.
    noteheads_unmatched: int | None
    # Fingerings and bar numbers land here too: a ceiling on lost fret numbers.
    digits_unassigned: int | None

    # _BAR_LIST_KEYS
    padded_bars: list[int] | None
    unread_bars: list[int] | None
    defective_bars: list[int] | None
    anacrusis_bars: list[int] | None
    spacing_bars: list[int] | None
    degraded_bars: list[int] | None
    repeats_unread_bars: list[int] | None
    endings_unread_bars: list[int] | None
    endings_truncated_bars: list[int] | None
    form_marks_unanchored_bars: list[int] | None
    # No list for `nav_marks_unanchored`: an unanchored mark has no bar.
    nav_marks_unresolved_bars: list[int] | None
    # Pages, not bars: an unread system has no bar numbers.
    systems_unread_pages: list[int] | None
    tie_ends_unpaired_bars: list[int] | None

    # _BAR_AMOUNT_KEYS
    inferred_rest_quarters: float | None

    # _PROVENANCE_KEYS
    time_signature: list[int] | None
    time_signature_source: str | None
    key_fifths: int | None
    key_signature_source: str | None
    tuning: list[str] | None
    tuning_label: str | None
    # "instrument", "label", "assumed standard", or null.
    tuning_source: str | None
    tuning_unread: list[str] | None

    # _BAR_RECORD_KEYS
    bar_issues: list[BarIssueOut] | None
    bar_regions: list[BarRegionOut] | None


class TranscribeResultOut(TranscriptionOut):
    """POST /api/scores/{id}/transcribe: the stored transcription, plus extraction detail."""

    bars: int
    beats: int
    notes: int
    tempo: int | None


class TranscribeBatchResultLineOut(BaseModel):
    """One score's outcome from a bulk transcription pass: "transcribed",
    "already_transcribed", "non_extractable", "display_only" or "errored".
    `reason` is set for all but "transcribed"; the bar counts only for it."""

    score_id: int
    # Null only when the id named no score.
    title: str | None
    outcome: str
    reason: str | None
    bars_defective: int | None
    bars_measured: int | None


class TranscribeBatchStatusOut(BaseModel):
    """The bulk transcription pass: totals by outcome, and one line per score."""

    running: bool
    total: int
    processed: int
    transcribed: int
    already_transcribed: int
    non_extractable: int
    display_only: int
    errored: int
    with_defective_bars: int
    reconvert: bool
    results: list[TranscribeBatchResultLineOut]
    started_at: float | None
    finished_at: float | None


class TranscribeBatchTriggerOut(TranscribeBatchStatusOut):
    """POST /api/transcribe/batch: whether this call started a pass, plus the current status."""

    started: bool


# Several times the longest library score as MusicXML (about 660 KB).
MAX_TRANSCRIPTION_CHARS = 8_000_000


class TranscribeIn(BaseModel):
    time_signature: tuple[int, int] | None = None


class TranscriptionEditIn(BaseModel):
    content: str = Field(min_length=1, max_length=MAX_TRANSCRIPTION_CHARS)
    # Omitted, it is sniffed from the content; the renderer dispatches on it.
    format: str | None = None
    expected_updated_at: str | None = Field(
        default=None,
        description=(
            "The `updated_at` of the edited transcription this edit was made on "
            "top of, echoed back as a precondition. When it does not match the "
            "row's current value the save is refused with 409 and nothing is "
            "written. Omit it to save unconditionally."
        ),
    )


class TranscribeBatchIn(BaseModel):
    """What to bulk-transcribe: `score_ids` or `collection`, or neither for the whole
    library. Every listed id gets an outcome; the other two select live PDFs only."""

    score_ids: list[Count] | None = Field(default=None, min_length=1, max_length=500)
    collection: str | None = None
    # Replace extracted transcriptions; an edited one is never replaced.
    reconvert: bool = False


# --- The proof queue ---

MAX_PROOF_BARS = 5000


class ProofCountsOut(BaseModel):
    """Bars by status. `checked` is fixed plus confirmed."""

    unchecked: int
    to_check: int
    fixed: int
    confirmed: int
    checked: int


class ProofBarOut(BaseModel):
    """One bar of the shown transcription, with its status and issues. `extracted_bar`
    is the extraction's number for it (null for a bar a hand edit added); `adds_up`
    is null where it can't be measured."""

    bar: int
    measure_index: int
    status: proof.ReviewStatus
    origin: proof.ReviewOrigin | None
    reviewed_by: str | None
    note: str | None
    updated_at: str | None
    extracted_bar: int | None
    adds_up: bool | None
    region: BarRegionOut | None
    issues: list[BarIssueOut]


class ProofGroupOut(BaseModel):
    """Every bar with an issue of one pattern_key, for answering together.
    `answerable_bars` are the open bars with no other issue: what a group answer reaches."""

    pattern_key: str
    kind: IssueKind
    issues: int
    bars: list[int]
    open_bars: list[int]
    answerable_bars: list[int]
    example: BarIssueOut


class ProofOut(BaseModel):
    """GET /api/scores/{id}/proof: the bar-by-bar check of the shown transcription.
    Send `transcription_updated_at` back as `expected_transcription_updated_at`.
    `bars_readable` is false for an alphaTex edit, whose bars use the extraction's numbers."""

    score_id: int
    source: str
    transcription_updated_at: str
    issues_recorded: bool
    bars_readable: bool
    bars_total: int
    bars_with_issues: int
    counts: ProofCountsOut
    bars: list[ProofBarOut]
    groups: list[ProofGroupOut]


class ProofAnswerOut(ProofOut):
    """PATCH /api/scores/{id}/proof: the proof state after the answer. `skipped_bars` are
    a group's open bars left alone because they carry another issue."""

    answered_bars: list[int]
    skipped_bars: list[int]
    skipped: int


class ProofQueuePieceOut(BaseModel):
    """A piece with bars still to check, with its library card's counts."""

    id: int
    title: str
    composer: str | None
    collection: str | None
    bars_to_check: int
    bars_checked: int


class ProofQueueUntranscribedOut(BaseModel):
    """A PDF in the library with no transcription yet."""

    id: int
    title: str
    composer: str | None


class ProofQueueOut(BaseModel):
    """GET /api/proof: the proof queue across the library, most to check first, plus
    untranscribed PDFs by title. Trashed and missing scores are on neither list."""

    pieces: list[ProofQueuePieceOut]
    untranscribed: list[ProofQueueUntranscribedOut]
    pieces_to_check: int
    bars_to_check: int
    bars_checked: int
    pieces_checked: int


class ProofAnswerIn(BaseModel):
    """An answer for the bars `bars` names, or for a group by `pattern_key` (exactly one).
    A given `note` replaces each bar's note (empty clears it). Unknown fields are refused."""

    model_config = ConfigDict(extra="forbid")

    status: proof.ReviewStatus
    bars: list[Annotated[StrictInt, Field(ge=1, le=MAX_PROOF_BARS)]] | None = Field(
        default=None, min_length=1, max_length=MAX_PROOF_BARS)
    pattern_key: str | None = Field(default=None, min_length=1, max_length=200)
    note: str | None = Field(default=None, max_length=proof.MAX_NOTE_CHARS)
    expected_transcription_updated_at: str | None = Field(
        default=None,
        description=(
            "The `transcription_updated_at` of the proof state this answer was "
            "made on. When the shown transcription has changed since, the answer "
            "is refused with 409 and nothing is written. Omit it to answer "
            "against whatever is there now."
        ),
    )

    @model_validator(mode="after")
    def _one_selection(self):
        if (self.bars is None) == (self.pattern_key is None):
            raise ValueError("give bars or pattern_key, exactly one of the two")
        if self.bars is not None and len(set(self.bars)) != len(self.bars):
            raise ValueError("bars must name each bar once")
        return self


# --- Scan / upload ---


class ScanStatusOut(BaseModel):
    """The scan's progress and last outcome. `refused` means it changed nothing; then
    `unmatched_paths` (capped) is what it saw and POST /api/scan/acknowledge takes
    `acknowledge_token` to go ahead."""

    scanning: bool
    total: int
    processed: int
    added: int
    updated: int
    missing: int
    restored: int
    unmatched_moves: int
    refused: bool
    refused_reason: str | None
    unmatched_paths: list[str]
    unmatched_count: int
    acknowledge_token: str | None
    errors: int
    last_error: str | None
    started_at: float | None
    finished_at: float | None
    # Null until a scan that added something finishes; false if a pass was running.
    transcribe_batch_started: bool | None
    transcribe_batch_note: str | None


class ScanTriggerOut(ScanStatusOut):
    """POST /api/scan and POST /api/scan/acknowledge: whether this call started
    a pass, plus the status of whichever pass is current."""

    started: bool


class UploadOut(BaseModel):
    saved: str
    # True only when `replace=true` overwrote an existing file.
    replaced: bool


class ScanAcknowledgement(BaseModel):
    token: str = Field(min_length=1, max_length=128)


# --- Managing the library: answers name exact paths, and what was kept ---


class MovePlanItemOut(BaseModel):
    """One line of a move plan: `status` is 'move', 'unchanged' or 'blocked' (with a
    `reason`). A plan with any 'blocked' line is refused as a whole."""

    score_id: int
    title: str
    from_path: str
    to_path: str
    status: str
    reason: str | None = None


class ScoreMoveOut(BaseModel):
    """POST /api/scores/{id}/move: where one score's file went (or would go)."""

    dry_run: bool
    applied: bool
    moves: list[MovePlanItemOut]
    score: ScoreOut


class LibraryMoveOut(BaseModel):
    """POST /api/library/move: a batch move and its plan, counted by status."""

    dry_run: bool
    applied: bool
    folder: str
    moves: list[MovePlanItemOut]
    moved: int
    unchanged: int
    blocked: int


class FolderOut(BaseModel):
    """One folder in the library tree; `score_count` excludes its subfolders."""

    path: str
    name: str
    depth: int
    score_count: int


class FolderCreateOut(BaseModel):
    """POST /api/library/folders; `existed` (not an error) means it was already there."""

    created: str
    existed: bool


class FolderRenameOut(BaseModel):
    """POST /api/library/folders/rename: a folder moved, with every score in it."""

    dry_run: bool
    applied: bool
    from_path: str
    to_path: str
    moves: list[MovePlanItemOut]
    moved: int


class ScoreDeleteOut(BaseModel):
    """DELETE /api/scores/{id}: a score moved to the trash; the `_kept` counts are what
    stays attached. Nothing is destroyed."""

    deleted: int
    title: str
    deleted_from: str
    # Null when there was no file to move.
    trashed_to: str | None
    file_moved: bool
    practice_sessions_kept: int
    goals_kept: int
    tags_kept: int
    transcriptions_kept: int


class LibraryTrashItemOut(BaseModel):
    """One score's line in POST /api/library/trash: 'trashed' (with the DELETE
    `receipt`), 'already_in_trash', 'not_found' or 'failed' (each with a `reason`)."""

    score_id: int
    status: str
    title: str | None
    reason: str | None
    receipt: ScoreDeleteOut | None


class LibraryTrashOut(BaseModel):
    """POST /api/library/trash: one line per id, in order. Each score is trashed on its
    own, so a failure leaves the others done."""

    results: list[LibraryTrashItemOut]
    trashed: int
    failed: int


class ScoreRestoreOut(BaseModel):
    """POST /api/trash/{id}/restore: a score out of the trash. `restored_to` gets a
    distinct name if something else took the original path."""

    restored: int
    restored_from: str
    restored_to: str
    # False when the trash held no file; the score returns marked missing.
    file_restored: bool
    score: ScoreOut


class ScorePurgeOut(BaseModel):
    """DELETE /api/trash/{id}: deletes a score for good. Tags and transcriptions go
    with it; practice sessions and goals stay, losing only the reference."""

    deleted: int
    title: str
    file_deleted: str | None
    tags_destroyed: int
    transcriptions_destroyed: int
    practice_sessions_kept: int
    goals_kept: int


class ScoreMoveIn(BaseModel):
    """Where one score's file should go: `folder`, `filename` or both. An empty
    `folder` is the library root, not the same as omitting it."""

    folder: str | None = None
    filename: str | None = None
    dry_run: bool = False


# Bounded, so an impossible id is a 422 before any score in the batch is touched.
ScoreIdIn = Annotated[StrictInt, Field(ge=1, le=SQLITE_MAX_INTEGER)]


class LibraryMoveIn(BaseModel):
    """Several scores into one folder. See LibraryMoveOut for the plan shape."""

    score_ids: list[ScoreIdIn] = Field(min_length=1, max_length=500)
    folder: str
    # True by default: a batch's effect isn't obvious until it is previewed.
    dry_run: bool = True


class FolderIn(BaseModel):
    path: str = Field(max_length=1000)


class FolderRenameIn(BaseModel):
    from_path: str = Field(max_length=1000)
    to_path: str = Field(max_length=1000)
    # True by default: a batch's effect isn't obvious until it is previewed.
    dry_run: bool = True


class LibraryTrashIn(BaseModel):
    """Several scores to move to the trash. See LibraryTrashOut."""

    score_ids: list[ScoreIdIn] = Field(min_length=1, max_length=500)


# --- Getting everything in and out (GET /api/export answers zip bytes) ---


class ImportOut(BaseModel):
    """POST /api/import: what an archive held, or what was written from it (see
    `dry_run`). Import only adds, so every count is of new rows or files."""

    dry_run: bool
    # This server's SCHEMA_VERSION, and the archive's (older ones are upgraded).
    schema_version: int
    schema_version_read: int
    exported_at: str
    fermata_version: str
    scores_imported: int
    scores_trashed_imported: int
    files_written: int
    transcriptions_imported: int
    bar_reviews_imported: int
    tags_imported: int
    # Always 0 on a dry run, which doesn't compare against the live tags.
    tags_reused: int
    score_tags_imported: int
    instruments_imported: int
    practice_sessions_imported: int
    practice_goals_imported: int
    settings_imported: int
    setlists_imported: int
    setlist_scores_imported: int
    trainer_attempts_imported: int
    trainer_chord_attempts_imported: int
    trainer_presets_imported: int
    trainer_preset_strings_imported: int
    # `{"from", "to"}` per renamed preset, with an optional `reason` ("cleaned" or
    # "collision"; none means a plain collision).
    trainer_scope_presets_renamed: list[dict[str, str]]
    # Rows tidied on the way in, per table (non-zero counts only).
    cleaned: dict[str, int]
    # On a dry run, why applying would be a 409; null when it would apply.
    refused_because: str | None = None


# --- Trainer: per-attempt fretboard drill results ---


class TrainerAttemptOut(BaseModel):
    """One fretboard drill question: the stored row, with `correct` as a bool.
    `direction` decides which of the target and given positions is null."""

    id: int
    owner: str
    session_id: int | None
    drill: str
    direction: str
    target_string: int | None
    target_fret: int | None
    target_note: str
    given_string: int | None
    given_fret: int | None
    given_note: str
    correct: bool
    response_ms: int | None
    created_at: str


class TrainerAttemptListOut(BaseModel):
    """GET /api/trainer/attempts: newest first, capped at `limit`; `truncated` says more matched."""

    attempts: list[TrainerAttemptOut]
    total: int
    truncated: bool


class TrainerAttemptIn(BaseModel):
    """One fretboard drill question, as answered; the server computes `correct`.
    `session_id`, the drill run's practice session, is optional."""

    session_id: Count | None = Field(default=None, ge=1, le=SQLITE_MAX_INTEGER)
    drill: str
    direction: str
    target_string: Count | None = None
    target_fret: Count | None = None
    target_note: str
    given_string: Count | None = None
    given_fret: Count | None = None
    given_note: str
    response_ms: Count | None = None


# --- Chord flash cards ---


class ChordShapePosition(BaseModel):
    """One fretted position of a chord shape; a string absent from it is muted."""

    string: int
    fret: int


class TrainerChordAttemptOut(BaseModel):
    """One chord flash card question. `direction` decides which pair is set:
    (given_root, given_quality) or (given_notes, given_shape)."""

    id: int
    owner: str
    session_id: int | None
    drill: str
    direction: str
    target_root: str
    target_quality: str
    target_shape: list[ChordShapePosition] | None
    given_root: str | None
    given_quality: str | None
    given_notes: list[str] | None
    given_shape: list[ChordShapePosition] | None
    correct: bool
    response_ms: int | None
    created_at: str


class TrainerChordAttemptListOut(BaseModel):
    """GET /api/trainer/chord-attempts: newest first, capped at `limit`; `truncated` says
    more matched."""

    attempts: list[TrainerChordAttemptOut]
    total: int
    truncated: bool


class ChordShapePositionIn(BaseModel):
    string: int
    fret: int


class TrainerChordAttemptIn(BaseModel):
    """One chord flash card question, as answered; the server computes `correct`.
    `shape_to_name` sends a chosen name; `name_to_shape` a tapped shape's notes."""

    session_id: Count | None = Field(default=None, ge=1, le=SQLITE_MAX_INTEGER)
    drill: str
    direction: str
    target_root: str
    target_quality: str
    target_shape: list[ChordShapePositionIn] | None = None
    given_root: str | None = None
    given_quality: str | None = None
    given_notes: list[str] | None = None
    given_shape: list[ChordShapePositionIn] | None = None
    response_ms: Count | None = None


# --- Named drill scopes, shared by both drills ---


class TrainerPresetOut(BaseModel):
    """One named drill scope. `key_root` and `key_quality` are null together (every
    note); `strings` names every string for "every string"."""

    id: int
    owner: str
    name: str
    start_fret: int
    end_fret: int
    key_root: str | None
    key_quality: str | None
    strings: list[int]
    created_at: str


class TrainerPresetDeleteOut(BaseModel):
    """DELETE /api/trainer/presets/{id}; the `sessions_kept` stay, losing the reference."""

    deleted: int
    sessions_kept: int


class TrainerPresetIn(BaseModel):
    """A drill scope to save under a name. `strings` must not be empty;
    `key_root`/`key_quality` come together or not at all."""

    # The raw ceiling; names.clean_name applies trainer.MAX_PRESET_NAME_CHARS.
    name: str = Field(max_length=names.MAX_RAW_NAME_CHARS)
    start_fret: StrictInt
    end_fret: StrictInt
    strings: list[StrictInt]
    key_root: str | None = None
    key_quality: str | None = None


# --- Setlists: a member carries its whole score; a purged one is gone ---


class SetlistOut(BaseModel):
    """A setlist for the list view; `score_count` includes trashed members."""

    id: int
    owner: str
    name: str
    created_at: str
    updated_at: str
    score_count: int


class SetlistMemberOut(BaseModel):
    """One setlist entry: a whole score at its position (a trashed one has `deleted_at`)."""

    position: int
    score: ScoreOut


class SetlistDetailOut(BaseModel):
    """One setlist with its ordered members; add, remove and reorder answer with it."""

    id: int
    owner: str
    name: str
    created_at: str
    updated_at: str
    scores: list[SetlistMemberOut]


class SetlistDeleteOut(BaseModel):
    """DELETE /api/setlists/{id}: the setlist is gone; its `scores_untouched` are not."""

    deleted: int
    scores_untouched: int


# Applied by names.clean_name to the cleaned name; a longer one is refused.
MAX_SETLIST_NAME_CHARS = 200


class SetlistIn(BaseModel):
    """A new setlist, created empty."""

    name: str = Field(max_length=names.MAX_RAW_NAME_CHARS)


class SetlistPatch(BaseModel):
    """Rename a setlist. Membership and order have their own endpoints."""

    name: str = Field(max_length=names.MAX_RAW_NAME_CHARS)


class SetlistAddIn(BaseModel):
    """Add one score to a setlist, after the last member."""

    score_id: ScoreIdIn


class SetlistOrderIn(BaseModel):
    """Set a setlist's order: `score_ids` must be exactly the current members, each
    once; anything else is a 422."""

    score_ids: list[ScoreIdIn]
