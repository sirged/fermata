// Bulk transcription from the library view. Sorts before zzzz-score-progress,
// which uploads the same way.
import fs from "node:fs";
import path from "node:path";

import { expect, test } from "@playwright/test";

import { engravedFixture } from "./support/files.js";
import {
  SCAN_DEADLINE_MS,
  emptyTheLibrary,
  libraryDir,
  refuseUnlessThrowaway,
  scanSettled,
  scores,
  uploadScore,
} from "./support/library.js";

const EXTRACTABLE_PDF = fs.readFileSync(engravedFixture("notation_and_tab.pdf"));
const NON_EXTRACTABLE_PDF = fs.readFileSync(engravedFixture("notation_only.pdf"));

/** Uploads a PDF and waits for its row and scan. The embedded title wins over
 * the file name, so `title` patches in a distinct one. */
async function upload(request, buffer, name, folder = "Uploads", title = null) {
  let found = await uploadScore(request, name, buffer, { folder, mimeType: "application/pdf" });
  if (title) {
    const patched = await request.patch(`/api/scores/${found.id}`, { data: { title } });
    expect(patched.ok(), await patched.text()).toBe(true);
    found = await patched.json();
  }
  return found;
}

const SUITE_FOLDERS = new Set(["Uploads", "BulkFolder", "OtherFolder"]);

test.beforeEach(async ({ request }) => {
  await refuseUnlessThrowaway(request, {
    allowed: (s) => s.missing_since || SUITE_FOLDERS.has(s.path.split("/")[0]),
    because: "this file empties the library",
  });
  await emptyTheLibrary(request);
});

test.afterAll(async ({ request }) => {
  await emptyTheLibrary(request);
});

async function organise(page) {
  await page.goto("/#/");
  await page.locator(".organise-toggle").click();
  await expect(page.locator(".organise-bar")).toBeVisible();
}

async function choose(page, score) {
  const card = page.locator(`.card[href="#/score/${score.id}"]`);
  await expect(card).toBeVisible();
  await card.click();
  await expect(card).toHaveClass(/selected/);
}

/** Waits for the run to finish ("Close" renders only once `running` is false). */
async function waitForBatchDone(page) {
  await expect(page.locator(".dialog.transcribe .dialog-cancel")).toBeVisible({
    timeout: SCAN_DEADLINE_MS,
  });
}

async function apiBatchSettled(request, timeout = SCAN_DEADLINE_MS) {
  const deadline = Date.now() + timeout;
  for (;;) {
    const status = await (await request.get("/api/transcribe/batch/status")).json();
    if (!status.running) return status;
    if (Date.now() > deadline) throw new Error("a bulk transcription pass never finished");
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
}

test("a bulk pass over a mixed selection shows live progress and every score's real outcome", async ({
  page,
  request,
}) => {
  // An upload transcribes itself, so the automatic pass must be refused: the
  // warmups hold the batch slot, and "fresh.pdf" is scanned only once it runs.
  const WARMUP_COUNT = 15;
  const warmups = await Promise.all(
    Array.from({ length: WARMUP_COUNT }, (_, i) =>
      upload(request, EXTRACTABLE_PDF, `warmup${i}.pdf`, "Uploads", `Warmup score ${i}`),
    ),
  );
  // upload() waits for the scan, not for the automatic pass it may start.
  await apiBatchSettled(request);

  const freshDir = path.join(libraryDir(), "Uploads");
  fs.mkdirSync(freshDir, { recursive: true });
  fs.writeFileSync(path.join(freshDir, "fresh.pdf"), EXTRACTABLE_PDF);

  const occupyRes = await request.post("/api/transcribe/batch", {
    data: { score_ids: warmups.map((w) => w.id), reconvert: true },
  });
  expect((await occupyRes.json()).started, "the occupying pass could not start").toBe(true);
  await expect(async () => {
    const status = await (await request.get("/api/transcribe/batch/status")).json();
    expect(status.running, JSON.stringify(status)).toBe(true);
  }).toPass({ timeout: 5_000 });

  const scanRes = await request.post("/api/scan");
  expect(scanRes.ok(), await scanRes.text()).toBe(true);
  const scanBody = await scanRes.json();
  expect(scanBody.started, JSON.stringify(scanBody)).toBe(true);
  await scanSettled(request);
  await apiBatchSettled(request);

  let fresh;
  await expect(async () => {
    fresh = (await scores(request)).find((s) => s.path === "Uploads/fresh.pdf");
    expect(fresh, "fresh.pdf never appeared in the library").toBeTruthy();
  }).toPass({ timeout: SCAN_DEADLINE_MS });
  const freshPatched = await request.patch(`/api/scores/${fresh.id}`, {
    data: { title: "Fresh score" },
  });
  expect(freshPatched.ok(), await freshPatched.text()).toBe(true);
  fresh = await freshPatched.json();

  // The premise, checked: the automatic pass didn't reach "fresh.pdf".
  expect(
    fresh.has_transcription,
    "fresh.pdf was auto-transcribed despite a bulk pass being confirmed running when its " +
      "scan was triggered",
  ).toBe(false);

  const already = await upload(
    request, EXTRACTABLE_PDF, "already.pdf", "Uploads", "Already transcribed score",
  );
  const transcribed = await request.post(`/api/scores/${already.id}/transcribe`);
  expect(transcribed.ok(), await transcribed.text()).toBe(true);
  const edited = await upload(request, EXTRACTABLE_PDF, "edited.pdf", "Uploads", "Hand-edited score");
  await request.post(`/api/scores/${edited.id}/transcribe`);
  const savedEdit = await request.put(`/api/scores/${edited.id}/transcription`, {
    data: { content: '\\title "hand edited"\n.\n:4 0.1 |' },
  });
  expect(savedEdit.ok(), await savedEdit.text()).toBe(true);
  const bad = await upload(
    request, NON_EXTRACTABLE_PDF, "bad.pdf", "Uploads", "Not-extractable score",
  );

  await organise(page);
  await choose(page, fresh);
  await choose(page, already);
  await choose(page, edited);
  await choose(page, bad);
  await expect(page.locator(".selected-count")).toHaveText("4 selected");

  await page.locator(".transcribe-open").click();
  const dialog = page.locator(".dialog.transcribe");
  await expect(dialog).toBeVisible();
  await dialog.locator(".transcribe-apply").click();

  await expect(dialog.locator(".transcribe-progress")).toContainText("Transcribing");

  await waitForBatchDone(page);

  const line = (title) => dialog.locator(".transcribe-line", { hasText: title });
  await expect(line("Fresh score")).toContainText("transcribed");
  await expect(line("Already transcribed score")).toContainText("already had one");
  await expect(line("Already transcribed score")).toContainText("reconvert");
  await expect(line("Hand-edited score")).toContainText("already had one");
  await expect(line("Hand-edited score")).toContainText("never overwrites");
  await expect(line("Not-extractable score")).toContainText("not extractable");

  await expect(dialog.locator(".transcribe-progress").first()).toContainText("1 transcribed");
  await expect(dialog.locator(".transcribe-progress").first()).toContainText(
    "2 already had one",
  );
  await expect(dialog.locator(".transcribe-progress").first()).toContainText(
    "1 not extractable",
  );

  await dialog.locator(".dialog-cancel").click();
  await expect(page.locator(".dialog.transcribe")).toHaveCount(0);
  await expect(page.locator(".notice")).toContainText("1 transcribed");

  const stillEdited = await (
    await request.get(`/api/scores/${edited.id}/transcription`)
  ).json();
  expect(stillEdited.source).toBe("edited");
  expect(stillEdited.content).toBe('\\title "hand edited"\n.\n:4 0.1 |');

  await page.reload();
  const freshTranscribed = await (await request.get(`/api/scores/${fresh.id}`)).json();
  expect(freshTranscribed.has_transcription).toBe(true);
});

test("a folder's own Transcribe button selects only that folder", async ({
  page,
  request,
}) => {
  const inFolder = await upload(
    request, EXTRACTABLE_PDF, "in-folder.pdf", "BulkFolder", "In the folder",
  );
  await upload(request, EXTRACTABLE_PDF, "elsewhere.pdf", "OtherFolder", "Elsewhere entirely");

  await page.goto("/#/");
  await expect(page.locator(".side-item", { hasText: "BulkFolder" })).toBeVisible();
  // A folder's own actions are on the bar that heads it once it is chosen.
  await page.locator(".side-item", { hasText: "BulkFolder" }).click();
  await page.locator(".collection-bar", { hasText: "BulkFolder" }).locator(".side-transcribe").click();

  const dialog = page.locator(".dialog.transcribe");
  await expect(dialog).toBeVisible();
  await expect(dialog.locator(".dialog-head")).toContainText("BulkFolder");
  await dialog.locator(".transcribe-apply").click();
  await waitForBatchDone(page);

  await expect(dialog.locator(".transcribe-line")).toHaveCount(1);
  await expect(dialog.locator(".transcribe-line")).toContainText("In the folder");

  const finished = await apiBatchSettled(request);
  expect(finished.results.map((r) => r.score_id)).toEqual([inFolder.id]);

  // Not has_transcription: the automatic pass gives elsewhere.pdf one anyway.
  const inFolderNow = (await scores(request)).find((s) => s.id === inFolder.id);
  expect(inFolderNow.has_transcription).toBe(true);
});

// The dialog's status poll, stubbed so a check can fail on cue: a real pass
// won't hold still. The one folder offered is stubbed too.
function stubbedStatus(overrides = {}) {
  return {
    running: true,
    total: 1,
    processed: 0,
    transcribed: 0,
    already_transcribed: 0,
    non_extractable: 0,
    errored: 0,
    with_defective_bars: 0,
    reconvert: false,
    results: [],
    started_at: 1,
    finished_at: null,
    ...overrides,
  };
}

const STUBBED_STATUS = {
  idle: stubbedStatus({ running: false, total: 0 }),
  running: stubbedStatus(),
  done: stubbedStatus({
    running: false,
    processed: 1,
    transcribed: 1,
    finished_at: 2,
    results: [
      {
        score_id: 1,
        title: "Stubbed score",
        outcome: "transcribed",
        reason: null,
        bars_defective: 0,
        bars_measured: 4,
      },
    ],
  }),
};

// A scan at rest: the real tests above leave a scan note that could be
// mistaken for the stubbed pass's background line.
const IDLE_SCAN = {
  scanning: false,
  total: 0,
  processed: 0,
  added: 0,
  updated: 0,
  missing: 0,
  restored: 0,
  unmatched_moves: 0,
  refused: false,
  refused_reason: null,
  unmatched_paths: [],
  unmatched_count: 0,
  acknowledge_token: null,
  errors: 0,
  last_error: null,
  started_at: null,
  finished_at: null,
  transcribe_batch_started: null,
  transcribe_batch_note: null,
};

/** Stubs the batch routes; set `.now` ("idle", "running", "failing", "done")
 * to choose the next status answer. */
async function stubBatch(page) {
  const state = { now: "idle" };
  await page.route("**/api/scan/status", (route) => route.fulfill({ json: IDLE_SCAN }));
  await page.route("**/api/collections", (route) =>
    route.fulfill({ json: [{ collection: "StubFolder", count: 1, missing: 0 }] }),
  );
  await page.route("**/api/transcribe/batch", (route) =>
    route.fulfill({ json: { ...STUBBED_STATUS.running, started: true } }),
  );
  await page.route("**/api/transcribe/batch/status", (route) =>
    state.now === "failing"
      ? route.fulfill({ status: 503, json: { detail: "the server is restarting" } })
      : route.fulfill({ json: STUBBED_STATUS[state.now] }),
  );
  return state;
}

async function startStubbedPass(page, state, statusWhileRunning) {
  await page.goto("/#/");
  await page.locator(".side-item", { hasText: "StubFolder" }).click();
  await page.locator(".collection-bar", { hasText: "StubFolder" }).locator(".side-transcribe").click();
  const dialog = page.locator(".dialog.transcribe");
  await expect(dialog).toBeVisible();
  state.now = statusWhileRunning;
  await dialog.locator(".transcribe-apply").click();
  await expect(dialog.locator(".transcribe-progress")).toContainText("Transcribing… 0/1");
  return dialog;
}

test("the transcribe dialog keeps checking after a status check fails, says so, and catches up", async ({
  page,
}) => {
  const state = await stubBatch(page);
  const dialog = await startStubbedPass(page, state, "failing");

  // Three failures in a row (about 3.5s with the backoff) before it says so.
  await expect(dialog.locator(".transcribe-poll-error")).toContainText("keeps trying", {
    timeout: 15_000,
  });
  // Still on its last progress line, and still closable.
  await expect(dialog.locator(".transcribe-progress")).toContainText("Transcribing… 0/1");
  await expect(dialog.locator(".transcribe-hide")).toBeVisible();

  state.now = "done";
  await expect(dialog.locator(".transcribe-line", { hasText: "Stubbed score" })).toContainText(
    "transcribed",
    { timeout: 15_000 },
  );
  await expect(dialog.locator(".transcribe-poll-error")).toHaveCount(0);
  await dialog.locator(".dialog-cancel").click();
  await expect(page.locator(".notice")).toContainText("1 transcribed");
});

test("the transcribe dialog can be closed while the pass runs, which carries on in the background", async ({
  page,
}) => {
  const state = await stubBatch(page);
  const dialog = await startStubbedPass(page, state, "running");

  await dialog.locator(".transcribe-hide").click();
  await expect(page.locator(".dialog.transcribe")).toHaveCount(0);
  await expect(page.locator(".notice")).toContainText("carries on in the background");
  const background = page.locator(".scan-note", {
    hasText: /Transcribing 1 score in\s+the background/,
  });
  await expect(background).toBeVisible();

  state.now = "done";
  await expect(background).toHaveCount(0, { timeout: 10_000 });
});

test("a pass whose dialog was closed says how it went once it finishes", async ({ page }) => {
  const state = await stubBatch(page);
  const dialog = await startStubbedPass(page, state, "running");
  await dialog.locator(".transcribe-hide").click();
  await expect(page.locator(".notice")).toContainText("carries on in the background");
  // This pass's live line, not an earlier scan's note.
  await expect(
    page.locator(".scan-note", { hasText: /Transcribing 1 score in\s+the background/ }),
  ).toBeVisible();

  state.now = "done";
  await expect(page.locator(".notice")).toHaveText(
    /The transcription pass finished: 1 transcribed, 0 already had one, 0 not extractable, 0 errored\./,
    { timeout: 10_000 },
  );
  await expect(page.locator(".dialog.transcribe")).toHaveCount(0);
});

test("the transcribe dialog cannot be cancelled while its pass is starting", async ({ page }) => {
  const state = await stubBatch(page);
  let release;
  const held = new Promise((resolve) => (release = resolve));
  // Registered after stubBatch's, so it wins: Start is held in flight.
  await page.route("**/api/transcribe/batch", async (route) => {
    await held;
    await route.fulfill({ json: { ...STUBBED_STATUS.running, started: true } });
  });
  await page.goto("/#/");
  await page.locator(".side-item", { hasText: "StubFolder" }).click();
  await page.locator(".collection-bar", { hasText: "StubFolder" }).locator(".side-transcribe").click();
  const dialog = page.locator(".dialog.transcribe");
  state.now = "running";
  await dialog.locator(".transcribe-apply").click();

  await expect(dialog.locator(".dialog-cancel")).toBeDisabled();

  release();
  await expect(dialog.locator(".transcribe-progress")).toContainText("Transcribing… 0/1");
  await expect(dialog.locator(".transcribe-hide")).toBeVisible();
});
