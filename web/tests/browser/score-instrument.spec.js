// Choosing a score's instrument and transcribing with its tuning: drop_d prints
// "Drop D", so a DADGAD transcription must carry DADGAD and say why.
import fs from "node:fs";

import { expect, test } from "@playwright/test";

import { SCORE, SAMPLE_TEX, stubScoreApi } from "./fixtures/transcription-warnings.js";
import { engravedFixture } from "./support/files.js";
import { emptyTheLibrary, refuseUnlessThrowaway, uploadScore } from "./support/library.js";
import { addInstrument } from "./support/trainer.js";
import { openTab } from "./support/folio.js";
import { openNotes } from "./support/score.js";

const SCORE_NAME = "instrument-choice.pdf";
const OWN_PATH = `Uploads/${SCORE_NAME}`;
const DROP_D_PDF = fs.readFileSync(engravedFixture("drop_d.pdf"));
const DROP_D = ["D2", "A2", "D3", "G3", "B3", "E4"];
const DADGAD = ["D2", "A2", "D3", "G3", "A3", "D4"];
const OPEN_G = ["D2", "G2", "D3", "G3", "B3", "D4"];

const picker = (page) => page.locator(".instrument-select");
const offer = (page) => page.locator(".retranscribe-offer");
const tuningLine = (page) => page.locator(".prov-tuning");

async function clearInstruments(request) {
  for (const instrument of await (await request.get("/api/instruments")).json()) {
    expect((await request.delete(`/api/instruments/${instrument.id}`)).ok()).toBe(true);
  }
}

function createInstrument(request, name, pitches) {
  return addInstrument(request, {
    name,
    fretted: true,
    string_count: pitches.length,
    string_pitches: pitches,
    fret_count: 22,
  });
}

/** A stubbed extracted transcription read against `tuning` by an instrument. */
function shownFor(tuning) {
  return {
    content: SAMPLE_TEX, format: "alphatex", source: "extracted", warnings: [],
    tuning, tuning_source: "instrument", tuning_label: null, tuning_unread: [],
  };
}

async function transcriptionOf(request, id) {
  const res = await request.get(`/api/scores/${id}/transcription`);
  expect(res.ok(), await res.text()).toBe(true);
  return res.json();
}

test.beforeEach(async ({ request }) => {
  await refuseUnlessThrowaway(request, {
    allowed: (s) => s.path === OWN_PATH,
    because: "these tests delete instruments and empty the library",
  });
  await clearInstruments(request);
});

test.afterAll(async ({ request }) => {
  await emptyTheLibrary(request);
  await clearInstruments(request);
});

test("an instrument chosen for a score is kept, and transcribing again uses its tuning", async ({
  page,
  request,
}) => {
  const dadgad = await createInstrument(request, "DADGAD guitar", DADGAD);
  const score = await uploadScore(request, SCORE_NAME, DROP_D_PDF, {
    mimeType: "application/pdf",
  });
  // The scan that indexed the upload transcribes it on its own, with no
  // instrument assigned, so its tuning is the one printed on the page.
  await expect
    .poll(async () => (await (await request.get(`/api/scores/${score.id}`)).json()).has_transcription, {
      timeout: 60_000,
    })
    .toBe(true);
  const first = await transcriptionOf(request, score.id);
  expect([first.tuning, first.tuning_source]).toEqual([DROP_D, "label"]);

  await page.goto(`/#/score/${score.id}`);
  await openTab(page, "play");
  await openNotes(page);
  await expect(picker(page)).toHaveValue("");
  await expect(picker(page).locator("option")).toHaveText([
    "None - tuning from the page",
    "DADGAD guitar (D2 A2 D3 G3 A3 D4)",
  ]);
  await expect(tuningLine(page)).toBeVisible();
  await expect(offer(page)).toHaveCount(0);

  await picker(page).selectOption(String(dadgad.id));
  // Offered, not done: the transcription on screen is still the page's.
  await expect(offer(page)).toContainText(
    "This transcription was made for a different tuning than DADGAD guitar (D2 A2 D3 G3 A3 D4).",
  );
  await expect(tuningLine(page)).not.toContainText("from the instrument");
  const assigned = await (await request.get(`/api/scores/${score.id}`)).json();
  expect(assigned.instrument_id).toBe(dadgad.id);
  expect((await transcriptionOf(request, score.id)).tuning_source).toBe("label");

  // Worked out from what is stored, so a reload still says it.
  await page.reload();
  await openTab(page, "play");
  await expect(picker(page)).toHaveValue(String(dadgad.id));
  await expect(offer(page)).toBeVisible();
  await expect(offer(page)).toContainText("made for a different tuning");

  await offer(page).getByRole("button", { name: "Transcribe again" }).click();
  await expect(tuningLine(page)).toHaveText(
    "Tuning: from the instrument assigned when it was transcribed (D2 A2 D3 G3 A3 D4).",
    { timeout: 60_000 },
  );
  await expect(offer(page)).toHaveCount(0);
  const again = await transcriptionOf(request, score.id);
  expect([again.tuning, again.tuning_source]).toEqual([DADGAD, "instrument"]);

  // Taking the instrument away leaves the transcription as it is, and says
  // what it was read against.
  await openNotes(page);
  await picker(page).selectOption("");
  await expect(offer(page)).toContainText(
    "This transcription was read against an instrument this score no longer names.",
  );
  expect((await (await request.get(`/api/scores/${score.id}`)).json()).instrument_id).toBeNull();
  expect((await transcriptionOf(request, score.id)).tuning_source).toBe("instrument");

  // Choosing it again is a fit once more, with nothing transcribed.
  await picker(page).selectOption(String(dadgad.id));
  await expect(offer(page)).toHaveCount(0);
  await expect(picker(page)).toBeEnabled();
});

test("an instrument chosen before the first transcription is saved before it runs", async ({
  page,
  request,
}) => {
  const dadgad = await createInstrument(request, "DADGAD guitar", DADGAD);
  await stubScoreApi(page, null);
  let stored = { ...SCORE, instrument_id: null };
  const order = [];
  // The save is held open until the test lets it go, so the panel can be seen
  // refusing to transcribe while it is still in flight.
  let release;
  const held = new Promise((resolve) => (release = resolve));
  await page.route("**/api/scores/1", async (route) => {
    if (route.request().method() !== "PATCH") return route.fulfill({ json: stored });
    const body = route.request().postDataJSON();
    if ("instrument_id" in body) {
      order.push(`PATCH ${JSON.stringify(body)}`);
      await held;
    }
    stored = { ...stored, ...body };
    return route.fulfill({ json: stored });
  });
  await page.route("**/api/scores/1/transcribe", (route) => {
    order.push("POST transcribe");
    return route.fulfill({ json: shownFor(DADGAD) });
  });
  await page.goto("/#/score/1");
  await openTab(page, "play");

  await expect(page.locator(".empty-state h3")).toHaveText("No staff transcription yet");
  const transcribe = page.getByRole("button", { name: "Transcribe this PDF" });
  await expect(transcribe).toBeEnabled();
  await picker(page).selectOption(String(dadgad.id));
  await expect(transcribe).toBeDisabled();
  expect(order).toEqual([`PATCH {"instrument_id":${dadgad.id}}`]);
  release();
  await expect(transcribe).toBeEnabled();
  await transcribe.click();
  await expect(tuningLine(page)).toHaveText(
    "Tuning: from the instrument assigned when it was transcribed (D2 A2 D3 G3 A3 D4).",
  );
  expect(order).toEqual([`PATCH {"instrument_id":${dadgad.id}}`, "POST transcribe"]);
  // Nothing to offer: the transcription was made for the instrument chosen.
  await expect(offer(page)).toHaveCount(0);
});

/** A score shown with a transcription, both stubbed: `stored` is the score
 * row, `transcription` what GET answers, `reverted` what a revert hands back. */
async function stubShownScore(page, { instrumentId, transcription, reverted = null }) {
  await stubScoreApi(page, transcription);
  let stored = { ...SCORE, instrument_id: instrumentId };
  await page.route("**/api/scores/1", (route) => {
    if (route.request().method() === "PATCH") stored = { ...stored, ...route.request().postDataJSON() };
    return route.fulfill({ json: stored });
  });
  await page.route("**/api/scores/1/transcription", (route) => {
    const method = route.request().method();
    if (method === "DELETE") return route.fulfill({ json: reverted });
    if (method === "GET") return route.fulfill({ json: transcription });
    return route.continue();
  });
  const calls = { transcribe: 0 };
  await page.route("**/api/scores/1/transcribe", (route) => {
    calls.transcribe += 1;
    return route.fulfill({ json: shownFor(OPEN_G) });
  });
  await page.goto("/#/score/1");
  await openTab(page, "play");
  return calls;
}

test("an edited transcription is kept, and once reverted its tuning is compared again", async ({
  page,
  request,
}) => {
  const dadgad = await createInstrument(request, "DADGAD guitar", DADGAD);
  const openG = await createInstrument(request, "Open G guitar", OPEN_G);
  const extracted = shownFor(DADGAD);
  const edited = { ...extracted, source: "edited", tuning: null, tuning_source: null, tuning_unread: null };
  await stubShownScore(page, { instrumentId: dadgad.id, transcription: edited, reverted: extracted });

  await expect(picker(page)).toHaveValue(String(dadgad.id));
  await openNotes(page);
  await picker(page).selectOption(String(openG.id));
  await expect(offer(page)).toContainText("edited by hand, so it stays as it is");
  await expect(offer(page).getByRole("button", { name: "Transcribe again" })).toHaveCount(0);
  await page.keyboard.press("Escape");

  page.on("dialog", (dialog) => dialog.accept());
  await page.getByRole("button", { name: "Revert to extracted" }).click();
  await expect(offer(page)).toContainText(
    "This transcription was made for a different tuning than Open G guitar (D2 G2 D3 G3 B3 D4).",
  );
  await expect(offer(page).getByRole("button", { name: "Transcribe again" })).toBeVisible();
});

test("transcribing again asks before it replaces unsaved source edits", async ({ page, request }) => {
  await createInstrument(request, "DADGAD guitar", DADGAD);
  const openG = await createInstrument(request, "Open G guitar", OPEN_G);
  const calls = await stubShownScore(page, { instrumentId: openG.id, transcription: shownFor(DADGAD) });
  await expect(offer(page)).toContainText("made for a different tuning");

  await page.getByRole("button", { name: "Edit source" }).click();
  await page.locator(".editor-input").fill("MY UNSAVED HAND EDIT");
  const questions = [];
  let accept = false;
  page.on("dialog", (dialog) => {
    questions.push(dialog.message());
    return accept ? dialog.accept() : dialog.dismiss();
  });
  await offer(page).getByRole("button", { name: "Transcribe again" }).click();
  await expect.poll(() => questions).toEqual([
    "Your source edits aren't saved. Transcribe again and lose them?",
  ]);
  expect(calls.transcribe).toBe(0);
  await expect(page.locator(".editor-input")).toHaveValue("MY UNSAVED HAND EDIT");

  accept = true;
  await offer(page).getByRole("button", { name: "Transcribe again" }).click();
  await expect(tuningLine(page)).toContainText("(D2 G2 D3 G3 B3 D4)");
  expect(calls.transcribe).toBe(1);
  await expect(offer(page)).toHaveCount(0);
});

test("an instrument deleted elsewhere is named as no longer available, not as None", async ({
  page,
  request,
}) => {
  await createInstrument(request, "DADGAD guitar", DADGAD);
  const gone = await createInstrument(request, "Open G guitar", OPEN_G);
  expect((await request.delete(`/api/instruments/${gone.id}`)).ok()).toBe(true);
  await stubShownScore(page, { instrumentId: gone.id, transcription: shownFor(OPEN_G) });
  await expect(picker(page)).toHaveValue(String(gone.id));
  await expect(picker(page).locator("option:checked")).toHaveText(
    "An instrument that is no longer available",
  );
});
