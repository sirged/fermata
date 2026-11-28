// Fixtures and route stubs for the transcription warnings, shaped like
// _transcription_dict in server/fermata/routes/transcription.py.

import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { DISCLOSURE_ROWS } from "../../../src/lib/disclosures.js";

// The vendored key list, not DISCLOSURE_ROWS: a row dropped from DISCLOSURE_ROWS
// must not also stop being nulled here.
const DISCLOSURE_KEYS = JSON.parse(
  fs.readFileSync(
    path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "..", "disclosure-keys.json"),
    "utf8",
  ),
);

export const MIN_PDF = Buffer.from(
  "%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n" +
    "2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n" +
    "3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]>>endobj\n" +
    "xref\n0 4\n0000000000 65535 f \n0000000009 00000 n \n0000000052 00000 n \n0000000101 00000 n \n" +
    "trailer<</Size 4/Root 1 0 R>>\nstartxref\n164\n%%EOF",
  "utf-8",
);

export const SCORE = {
  id: 1,
  title: "Test Score",
  file_type: "pdf",
  has_transcription: true,
  favorite: false,
  content_kind: "tab",
  tags: [],
};

// Real alphaTex, so a staff actually paints.
export const SAMPLE_TEX = `\\title "Test Score"
\\tempo 90
.
:8 0.1 3.2 2.3 0.1 3.2 2.3 0.1 3.2 |
:8 0.2 2.3 2.4 0.2 2.3 2.4 0.2 2.3 |
:2 (0.6 2.5 2.4 0.3 0.2 0.1) :2 (0.6 2.5 2.4 0.3 0.2 0.1)`;

// One bar-conformance sentence, the two standing limitations (tuplets, ties)
// and six other per-score items.
export const NINE_WARNINGS = [
  "3 of 50 bar(s) hold more than their time signature allows. Music written in two voices (a melody over a separate bass line) is separated into concurrent voices where the stems say so, but a bar whose voices the stems do not separate is still flattened into one, and an undetected tuplet or a missed flag lands here too - the notes and their individual durations can still be right while the bar as a whole is not, so playback timing will drift in those bars",
  "tuplets (triplets and similar) are not detected - a note written inside a tuplet will show its plain written duration rather than the shortened tuplet duration",
  "a tie is written only where the curve joining its two notes was matched on one staff - a tie drawn across a system break is engraved as two partial curves with its notes on different staves, is not matched, and its second note is transcribed as a separate re-struck note rather than as one held note",
  "time signature not detected - no meter could be read from the score, so 4/4 is assumed for grouping the notes into bars",
  "key signature: could not be read - notes are spelled as if there were none",
  "2 fret number(s) could not be matched to a note in the engraved notation and got an estimated duration instead - treat those specific notes as low confidence",
  "5 digit token(s) near a tab staff could not be assigned to a string",
  "music font: unrecognised glyph set 'CustomTabFont-Subset' - some symbols may not decode",
  "1 fret number(s) above 24 were read directly from the PDF's own text (not from a merge) - likely two adjacent notes rendered as one text span in the source - treat those frets as low confidence",
];
// 9 less the 2 standing limitations, less the bar sentence folded into the
// headline (when bars_* are present), leaves 6 "more".
export const NINE_WARNINGS_EXPECTED_SUMMARY =
  "3 of 50 bars don't add up · rhythm confidence medium · 6 more";

export const CAPPED_CONFIDENCE = {
  frets: "high - read directly from vector text spans positioned against detected tab staff lines",
  rhythm:
    "medium - decoded from the score's engraving, but some music-font glyphs used by this score are outside the decoder's calibrated vocabulary",
  time_signature: "low - not detected, assumed 4/4",
};

export const CLEAN_CONFIDENCE = {
  frets: "high - read directly from vector text spans positioned against detected tab staff lines",
  rhythm:
    "high - decoded directly from the notehead/stem/flag/beam/dot glyphs in the score's own engraving",
  time_signature: "high - read directly from the time-signature digit glyphs printed on the score",
};

// A two-voice bar can be both overfull and short, so these counts (7 + 6)
// exceed the 12 bars measured and must not be summed.
export const TWO_VOICE_WARNINGS = [
  "7 of 12 bar(s) hold more than their time signature allows. Music written in two voices (a melody over a separate bass line) is separated into concurrent voices where the stems say so, but a bar whose voices the stems do not separate is still flattened into one, and an undetected tuplet or a missed flag lands here too - the notes and their individual durations can still be right while the bar as a whole is not, so playback timing will drift in those bars",
  "6 of 12 bar(s) hold less than their time signature allows - a note whose duration was read short, or one dropped for want of a fret number, leaves the bar with a gap at the end. The emitted score says so rather than padding it out, so any MusicXML tool will report those bars too",
];
export const TWO_VOICE_CONFIDENCE = {
  frets: "high - read directly from vector text spans positioned against detected tab staff lines",
  rhythm:
    "low overall - decoded directly from the notehead/stem/flag/beam/dot glyphs in the score's own engraving; 9 of 12 bar(s) do not add up to their time signature",
  time_signature: "high - read directly from the time-signature digit glyphs printed on the score",
};

export const STANDING_LIMITS_ONLY_WARNINGS = [
  "tuplets (triplets and similar) are not detected - a note written inside a tuplet will show its plain written duration rather than the shortened tuplet duration",
  "a tie is written only where the curve joining its two notes was matched on one staff - a tie drawn across a system break is engraved as two partial curves with its notes on different staves, is not matched, and its second note is transcribed as a separate re-struck note rather than as one held note",
];

// Every disclosure counter at a measured zero, to spread and override: an
// undefined counter reads as "never measured".
export function zeroDisclosures() {
  const t = {};
  for (const row of DISCLOSURE_ROWS) {
    t[row.key] = 0;
    if (row.barsKey) t[row.barsKey] = [];
  }
  return t;
}

// A GET /transcription (or POST /transcribe) body. `nestWarningsOnly` puts
// `warnings` only inside the `confidence` JSON string; `bars`, `provenance` and
// `disclosures` are stored in the blob and lifted to the top level.
export function transcriptionResponse({
  warnings,
  confidence,
  bars,
  nestWarningsOnly = false,
  provenance = null,
  disclosures = null,
  content = SAMPLE_TEX,
  format = "alphatex",
}) {
  const blob = { warnings, confidence };
  if (bars) {
    blob.bars_overfull = bars.overfull ?? 0;
    blob.bars_short = bars.short ?? 0;
    blob.bars_defective = bars.defective;
    blob.bars_measured = bars.measured;
  }
  if (provenance) Object.assign(blob, provenance);
  if (disclosures) Object.assign(blob, disclosures);
  const body = {
    id: 1,
    score_id: 1,
    format,
    content,
    source: "extracted",
    confidence: JSON.stringify(blob),
  };
  if (!nestWarningsOnly) body.warnings = warnings;
  if (bars) {
    body.bars_overfull = blob.bars_overfull;
    body.bars_short = blob.bars_short;
    body.bars_defective = blob.bars_defective;
    body.bars_measured = blob.bars_measured;
  }
  if (provenance) Object.assign(body, provenance);
  if (disclosures) Object.assign(body, disclosures);
  return body;
}

// What an extraction that read nothing records. Standard tuning isn't marked
// assumed (see tuningStatement in provenance.js).
export const ASSUMED_PROVENANCE = {
  time_signature: [4, 4],
  time_signature_source: "not detected (assumed 4/4)",
  key_fifths: 0,
  key_signature_source: "not detected (assumed no key signature)",
  tuning: ["E2", "A2", "D3", "G3", "B3", "E4"],
  tuning_label: null,
  tuning_unread: [],
};

/** Meter and key decoded from glyphs, and a tuning name read with nothing left unread. */
export const READ_PROVENANCE = {
  time_signature: [6, 8],
  time_signature_source: "glyph-decoded",
  key_fifths: 2,
  key_signature_source: "glyph-decoded",
  tuning: ["D2", "A2", "D3", "G3", "B3", "E4"],
  tuning_label: "Drop D",
  tuning_unread: [],
};

/** A Drop D label plus a printed instruction the extractor discards, so
 * `tuning` can be wrong while looking read. */
export const INCOMPLETE_TUNING_PROVENANCE = {
  ...READ_PROVENANCE,
  tuning_unread: ["capo 2"],
};

// A saved hand edit's body: every figure null, not omitted, so a client merging
// it over the old row drops the pre-edit figures (0 would claim bars add up).
export function editedTranscriptionResponse() {
  const nulls = {};
  for (const key of DISCLOSURE_KEYS) nulls[key] = null;
  return {
    id: 1,
    score_id: 1,
    format: "musicxml",
    content: "<score-partwise><!-- hand-edited --></score-partwise>",
    source: "edited",
    confidence: null,
    warnings: [],
    // _BAR_KEYS' conformance figures; its disclosure counters are in `nulls`.
    bars_overfull: null,
    bars_short: null,
    bars_defective: null,
    bars_measured: null,
    bars_padded: null,
    bars_unread: null,
    // _BAR_LIST_KEYS.
    padded_bars: null,
    unread_bars: null,
    spacing_bars: null,
    degraded_bars: null,
    repeats_unread_bars: null,
    endings_unread_bars: null,
    endings_truncated_bars: null,
    form_marks_unanchored_bars: null,
    nav_marks_unresolved_bars: null,
    systems_unread_pages: null,
    tie_ends_unpaired_bars: null,
    // _BAR_AMOUNT_KEYS.
    inferred_rest_quarters: null,
    // _PROVENANCE_KEYS.
    time_signature: null,
    time_signature_source: null,
    key_fifths: null,
    key_signature_source: null,
    tuning: null,
    tuning_label: null,
    tuning_unread: null,
    ...nulls,
  };
}

/** GET /api/scores/{id}/proof for a row with no issues and no bar regions. */
export function proofResponse(transcription) {
  return {
    score_id: 1,
    source: transcription.source,
    transcription_updated_at: transcription.updated_at ?? "2026-01-01 00:00:00.000",
    issues_recorded: false,
    bars_readable: false,
    bars_total: 0,
    bars_with_issues: 0,
    counts: { unchecked: 0, to_check: 0, fixed: 0, confirmed: 0, checked: 0 },
    bars: [],
    groups: [],
  };
}

// Stubs score 1's /api routes; `transcription` null makes GET answer 404.
// `editRevert` makes PUT answer an edited body and DELETE `transcription`;
// `analysis` overrides GET /transcription/analysis (read only without one, #294).
export async function stubScoreApi(page, transcription, { editRevert = false, analysis = null } = {}) {
  await page.route("**/api/scores/1", (route) => route.fulfill({ json: SCORE }));
  await page.route("**/api/scores/1/file", (route) =>
    route.fulfill({ body: MIN_PDF, contentType: "application/pdf" }),
  );
  await page.route("**/api/scores/1/practice", (route) =>
    route.fulfill({ json: { total_seconds: 0, sessions: [] } }),
  );
  await page.route("**/api/scores/1/transcription/analysis", (route) =>
    route.fulfill({ json: analysis ?? { extractable: true } }),
  );
  await page.route("**/api/scores/1/proof", (route) => {
    if (!transcription) return route.fulfill({ status: 404, json: { detail: "no transcription for this score" } });
    return route.fulfill({ json: proofResponse(transcription) });
  });
  if (editRevert) {
    await page.route("**/api/scores/1/transcription", (route) => {
      const method = route.request().method();
      if (method === "PUT") return route.fulfill({ json: editedTranscriptionResponse() });
      if (method === "DELETE") return route.fulfill({ json: transcription });
      return route.fulfill({ json: transcription });
    });
    return;
  }
  await page.route("**/api/scores/1/transcription", (route) => {
    if (route.request().method() !== "GET") return route.continue();
    if (!transcription) return route.fulfill({ status: 404, json: { detail: "not found" } });
    return route.fulfill({ json: transcription });
  });
}
