// Scores with bars to check, made by uploading an engraved PDF through the real
// upload and extractor. defective_bars (server/tests/fixtures/engraved/) has
// eight 4/4 bars, six to check: 1, 3, 5, 7 over the meter, 2 and 6 under it.
import fs from "node:fs";

import { expect } from "@playwright/test";

import { engravedFixture } from "./files.js";
import { SCAN_DEADLINE_MS, uploadScore } from "./library.js";

export const DEFECTIVE_TO_CHECK = [1, 2, 3, 5, 6, 7];

async function sleep(ms) {
  await new Promise((resolve) => setTimeout(resolve, ms));
}

// Waits until the upload's scan has decided on a bulk transcription pass and
// any pass has finished, so nothing transcribes under a test.
export async function transcriptionsSettled(request) {
  const deadline = Date.now() + SCAN_DEADLINE_MS;
  for (;;) {
    const scan = await (await request.get("/api/scan/status")).json();
    if (!scan.scanning && scan.transcribe_batch_started !== null) break;
    if (Date.now() > deadline) throw new Error("the scan never decided about a bulk pass");
    await sleep(100);
  }
  for (;;) {
    const batch = await (await request.get("/api/transcribe/batch/status")).json();
    if (!batch.running) break;
    if (Date.now() > deadline) throw new Error("the bulk transcription pass never finished");
    await sleep(100);
  }
}

// Uploads an engraved fixture (or PDF bytes) as `name` and returns its row once
// transcribed, by the upload's bulk pass or here.
export async function uploadTranscribed(request, name, fixture = "defective_bars.pdf") {
  const bytes = Buffer.isBuffer(fixture) ? fixture : fs.readFileSync(engravedFixture(fixture));
  const score = await uploadScore(request, name, bytes, {
    mimeType: "application/pdf",
  });
  await transcriptionsSettled(request);
  const existing = await request.get(`/api/scores/${score.id}/transcription`);
  if (existing.status() === 404) {
    const made = await request.post(`/api/scores/${score.id}/transcribe`, { data: {} });
    expect(made.ok(), await made.text()).toBe(true);
  }
  return score;
}

/** A bar's status as the server has it. */
export async function serverStatus(request, id, bar) {
  const proof = await (await request.get(`/api/scores/${id}/proof`)).json();
  return proof.bars.find((b) => b.bar === bar)?.status;
}

/** A MusicXML document of `bars` measures of four quarter notes on the top
 * string, for a stubbed score's transcription. */
export function plainScore(bars) {
  const tuning = ["E2", "A2", "D3", "G3", "B3", "E4"]
    .map(
      (p, i) =>
        `<staff-tuning line="${i + 1}"><tuning-step>${p[0]}</tuning-step><tuning-octave>${p[1]}</tuning-octave></staff-tuning>`,
    )
    .join("");
  const attributes =
    "<attributes><divisions>480</divisions><key><fifths>0</fifths></key>" +
    "<time><beats>4</beats><beat-type>4</beat-type></time><clef><sign>TAB</sign><line>5</line></clef>" +
    `<staff-details><staff-lines>6</staff-lines>${tuning}</staff-details></attributes>`;
  const note = (m, k) =>
    `<note id="n${m}-${k}"><pitch><step>E</step><octave>4</octave></pitch><duration>480</duration><voice>1</voice>` +
    "<type>quarter</type><notations><technical><string>1</string><fret>0</fret></technical></notations></note>";
  const measures = [];
  for (let m = 1; m <= bars; m++) {
    const notes = [0, 1, 2, 3].map((k) => note(m, k)).join("");
    measures.push(`<measure number="${m}">${m === 1 ? attributes : ""}${notes}</measure>`);
  }
  return (
    '<?xml version="1.0" encoding="UTF-8"?>\n<score-partwise version="4.0"><part-list>' +
    '<score-part id="P1"><part-name>Guitar</part-name></score-part></part-list>' +
    `<part id="P1">${measures.join("")}</part></score-partwise>`
  );
}

// Proof state for a stubbed score of `bars` bars (up to 32), each of `toCheck`
// with the same issue (one group), boxed on page 1, eight bars to a system.
export function groupedProof(bars, toCheck) {
  const issue = (bar) => ({ bar, measure_index: bar - 1, kind: "rhythm_from_spacing", pattern_key: "rhythm_from_spacing" });
  const region = (bar) => {
    const i = (bar - 1) % 8;
    const row = Math.floor((bar - 1) / 8);
    return { bar, page: 1, x0: 4 + i * 24, y0: 4 + row * 48, x1: 26 + i * 24, y1: 44 + row * 48 };
  };
  return {
    score_id: 1,
    source: "extracted",
    transcription_updated_at: "2026-01-01 00:00:00.000",
    issues_recorded: true,
    bars_readable: true,
    bars_total: bars,
    bars_with_issues: toCheck.length,
    counts: { unchecked: bars - toCheck.length, to_check: toCheck.length, fixed: 0, confirmed: 0, checked: 0 },
    bars: Array.from({ length: bars }, (_, i) => {
      const bar = i + 1;
      const open = toCheck.includes(bar);
      return {
        bar,
        measure_index: i,
        status: open ? "to_check" : "unchecked",
        origin: open ? "extraction" : null,
        reviewed_by: null,
        note: null,
        updated_at: null,
        extracted_bar: bar,
        adds_up: true,
        region: region(bar),
        issues: open ? [issue(bar)] : [],
      };
    }),
    groups: [
      {
        pattern_key: "rhythm_from_spacing",
        kind: "rhythm_from_spacing",
        issues: toCheck.length,
        bars: toCheck,
        open_bars: toCheck,
        answerable_bars: toCheck,
        example: issue(toCheck[0]),
      },
    ],
  };
}
