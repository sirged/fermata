// A freshly scanned library transcribes itself, on screen (the hook is pinned
// in test_transcribe_batch_api.py). Sorts with zzzz-library-*: it empties the library.
import fs from "node:fs";
import path from "node:path";

import { expect, test } from "@playwright/test";

import { engravedFixture } from "./support/files.js";
import {
  SCAN_DEADLINE_MS as DEADLINE_MS,
  emptyTheLibrary,
  libraryDir,
  refuseUnlessThrowaway,
  uploadScore,
} from "./support/library.js";

const EXTRACTABLE_PDF = fs.readFileSync(engravedFixture("notation_and_tab.pdf"));
const NON_EXTRACTABLE_PDF = fs.readFileSync(engravedFixture("notation_only.pdf"));

async function sleep(ms) {
  await new Promise((resolve) => setTimeout(resolve, ms));
}

async function scanStatus(request) {
  return (await request.get("/api/scan/status")).json();
}

async function batchStatus(request) {
  return (await request.get("/api/transcribe/batch/status")).json();
}

/** Waits for the scan's hook to decide on a bulk pass (`transcribe_batch_started`
 * leaving null; `scanning: false` comes earlier), then for the pass to finish. */
async function autoTranscribePassSettled(request) {
  const deadline = Date.now() + DEADLINE_MS;
  let status;
  for (;;) {
    status = await scanStatus(request);
    if (!status.scanning && status.transcribe_batch_started !== null) break;
    if (Date.now() > deadline) {
      throw new Error(
        `the scan's own chain never finished deciding about a bulk pass: ${JSON.stringify(status)}`,
      );
    }
    await sleep(100);
  }
  for (;;) {
    const b = await batchStatus(request);
    if (!b.running) return { scan: status, batch: b };
    if (Date.now() > deadline) throw new Error("the automatic bulk transcription pass never finished");
    await sleep(100);
  }
}

/** Upload a PDF and wait out its scan and any bulk pass that scan started. */
async function uploadAndSettle(request, buffer, name, title) {
  const found = await uploadScore(request, name, buffer, { mimeType: "application/pdf" });
  await autoTranscribePassSettled(request);
  const patched = await request.patch(`/api/scores/${found.id}`, { data: { title } });
  expect(patched.ok(), await patched.text()).toBe(true);
  return patched.json();
}

/** Upload a PDF and wait only for its row, for tests that mock the batch routes. */
const uploadRowOnly = (request, buffer, name) =>
  uploadScore(request, name, buffer, { mimeType: "application/pdf", settle: false });

// Missing rows are zz-library-missing.spec.js's leftovers; any other score
// outside Uploads means this isn't the throwaway instance.
test.beforeAll(async ({ request }) => {
  await refuseUnlessThrowaway(request, {
    allowed: (s) => s.missing_since || s.path.split("/")[0] === "Uploads",
    because: "this file empties the library",
  });
  await emptyTheLibrary(request);
});

test.afterEach(async ({ request }) => {
  await emptyTheLibrary(request);
});

test("an uploaded extractable score transcribes itself, and the card shows it", async ({
  page,
  request,
}) => {
  const good = await uploadAndSettle(
    request, EXTRACTABLE_PDF, "auto-extractable.pdf", "Auto extractable score",
  );
  expect(good.has_transcription, JSON.stringify(good)).toBe(true);

  const bad = await uploadAndSettle(
    request, NON_EXTRACTABLE_PDF, "auto-non-extractable.pdf", "Auto non-extractable score",
  );
  expect(bad.has_transcription, JSON.stringify(bad)).toBe(false);

  await page.goto("/#/");
  await expect(page.locator(`.card[href="#/score/${good.id}"] .transcribed-mark`)).toBeVisible();
  await expect(page.locator(`.card[href="#/score/${bad.id}"] .transcribed-mark`)).toHaveCount(0);

  // scan.transcribe_batch_note reaches the screen.
  await expect(page.locator(".scan-note", { hasText: "transcribing" })).toContainText(
    "started transcribing",
  );
});

test("the transcription filter narrows the grid to the transcribed set and its complement", async ({
  page,
  request,
}) => {
  const good = await uploadAndSettle(
    request, EXTRACTABLE_PDF, "filter-extractable.pdf", "Filter extractable score",
  );
  const bad = await uploadAndSettle(
    request, NON_EXTRACTABLE_PDF, "filter-non-extractable.pdf", "Filter non-extractable score",
  );
  expect(good.has_transcription).toBe(true);
  expect(bad.has_transcription).toBe(false);

  await page.goto("/#/");
  await expect(page.locator(".card")).toHaveCount(2);

  await page.locator(".filters-toggle").click();
  await page.locator(".transcribed-filter").selectOption("yes");
  await expect(page.locator(".card")).toHaveCount(1);
  await expect(page.locator(`.card[href="#/score/${good.id}"]`)).toBeVisible();
  await expect(page.locator(`.card[href="#/score/${bad.id}"]`)).toHaveCount(0);

  await page.locator(".transcribed-filter").selectOption("no");
  await expect(page.locator(".card")).toHaveCount(1);
  await expect(page.locator(`.card[href="#/score/${bad.id}"]`)).toBeVisible();
  await expect(page.locator(`.card[href="#/score/${good.id}"]`)).toHaveCount(0);
});

// The next two mock their responses: an extraction takes 15-40 ms, too fast to
// hold a real pass open.

test("selecting a score while a pass is already running is refused, not silently adopted", async ({
  page,
  request,
}) => {
  // While another pass runs, POST /api/transcribe/batch answers 200 with
  // `started: false` and that pass's status, not one for this selection.
  const target = await uploadRowOnly(request, EXTRACTABLE_PDF, "target.pdf");

  await page.route("**/api/transcribe/batch", (route) =>
    route.fulfill({
      json: {
        started: false,
        running: true,
        total: 2,
        processed: 0,
        transcribed: 0,
        already_transcribed: 0,
        non_extractable: 0,
        errored: 0,
        with_defective_bars: 0,
        reconvert: false,
        results: [],
        started_at: Date.now() / 1000,
        finished_at: null,
      },
    }),
  );

  await page.goto("/#/");
  await page.locator(".organise-toggle").click();
  const card = page.locator(`.card[href="#/score/${target.id}"]`);
  await expect(card).toBeVisible();
  await card.click();
  await page.locator(".transcribe-open").click();
  const dialog = page.locator(".dialog.transcribe");
  await expect(dialog).toBeVisible();
  await dialog.locator(".transcribe-apply").click();

  await expect(dialog.locator(".alert-error")).toContainText(
    "already running in the background",
  );
  await expect(dialog.locator(".alert-error")).toContainText("your selection was not started");
  // The other pass's progress and results are not shown as this selection's.
  await expect(dialog.locator(".transcribe-progress")).toHaveCount(0);
  await expect(dialog.locator(".transcribe-line")).toHaveCount(0);
});

test("a pass this page did not start is visible while it runs and after it is refused", async ({
  page,
}) => {
  await page.route("**/api/transcribe/batch/status", (route) =>
    route.fulfill({
      json: {
        running: true,
        total: 7,
        processed: 3,
        transcribed: 2,
        already_transcribed: 1,
        non_extractable: 0,
        errored: 0,
        with_defective_bars: 0,
        reconvert: false,
        results: [],
        started_at: Date.now() / 1000,
        finished_at: null,
      },
    }),
  );
  await page.route("**/api/scan/status", (route) =>
    route.fulfill({
      json: {
        scanning: false,
        total: 1,
        processed: 1,
        added: 1,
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
        started_at: Date.now() / 1000,
        finished_at: Date.now() / 1000,
        transcribe_batch_started: false,
        transcribe_batch_note:
          "did not start transcribing the newly scanned scores because a bulk " +
          "transcription pass was already running - start one by hand from the " +
          "library view to pick them up",
      },
    }),
  );

  await page.goto("/#/");

  // The live line, matched on its trailing "…": the scan's success note also
  // says "in the background", but no scan note ends in an ellipsis.
  await expect(page.locator(".scan-note", { hasText: "…" })).toContainText(
    "in the background",
  );
  await expect(page.locator(".scan-note", { hasText: "did not start" })).toContainText(
    "already running",
  );
});

test("clicking Scan while the page is open shows the live background-pass line, unmocked", async ({
  page,
  request,
}) => {
  // Files go on disk so one scan finds them all; 400 keeps the pass busy about
  // 6.6 s against a worst case near 3.2 s to reach Apply.
  const BULK_COUNT = 400;
  const dir = path.join(libraryDir(), "Uploads");
  fs.mkdirSync(dir, { recursive: true });
  for (let i = 0; i < BULK_COUNT; i++) {
    fs.writeFileSync(path.join(dir, `bulk${i}.pdf`), EXTRACTABLE_PDF);
  }

  await page.goto("/#/");
  await page.locator("button", { hasText: "Scan library" }).click();

  // Confirmed through the API, independently of the page.
  await expect(async () => {
    const b = await batchStatus(request);
    expect(b.running, JSON.stringify(b)).toBe(true);
  }).toPass({ timeout: DEADLINE_MS });

  // \s+: the template wraps across two source lines, so the text holds a newline.
  await expect(
    page.locator(".scan-note", { hasText: /Transcribing \d+ scores? in\s+the background/ }),
  ).toBeVisible({ timeout: DEADLINE_MS });

  // The adopted-pass refusal, unmocked.
  await page.locator(".organise-toggle").click();
  const anyCard = page.locator(".card").first();
  await expect(anyCard).toBeVisible({ timeout: DEADLINE_MS });
  await anyCard.click();
  await page.locator(".transcribe-open").click();
  const dialog = page.locator(".dialog.transcribe");
  await expect(dialog).toBeVisible();
  await dialog.locator(".transcribe-apply").click();
  await expect(dialog.locator(".alert-error")).toContainText(
    "already running in the background",
  );
  await expect(dialog.locator(".alert-error")).toContainText("your selection was not started");

  // A leftover pass would hold the batch slot for the next spec.
  await dialog.locator(".dialog-cancel").click();
  // out-of-band-ok: cancelling writes nothing; this only waits out the pass
  await autoTranscribePassSettled(request);
});

test("a failed background-poll request does not end polling for the rest of the page's life", async ({
  page,
}) => {
  // A server restart with the page open drops a request. The first poll at
  // mount is aborted, before any has succeeded.
  let requestCount = 0;
  let aborted = false;
  let reportRunning = false;

  await page.route("**/api/transcribe/batch/status", (route) => {
    requestCount += 1;
    if (!aborted) {
      aborted = true;
      return route.abort("failed");
    }
    return route.fulfill({
      json: reportRunning
        ? {
            running: true,
            total: 3,
            processed: 1,
            transcribed: 1,
            already_transcribed: 0,
            non_extractable: 0,
            errored: 0,
            with_defective_bars: 0,
            reconvert: false,
            results: [],
            started_at: Date.now() / 1000,
            finished_at: null,
          }
        : {
            running: false,
            total: 0,
            processed: 0,
            transcribed: 0,
            already_transcribed: 0,
            non_extractable: 0,
            errored: 0,
            with_defective_bars: 0,
            reconvert: false,
            results: [],
            started_at: null,
            finished_at: null,
          },
    });
  });

  await page.goto("/#/");

  // Waits out the idle poll's 15 s interval.
  await expect
    .poll(() => requestCount, { timeout: DEADLINE_MS, intervals: [500] })
    .toBeGreaterThanOrEqual(2);

  // And still shows a pass once one starts.
  reportRunning = true;
  await expect(
    page.locator(".scan-note", { hasText: "…" }),
  ).toContainText("in the background", { timeout: DEADLINE_MS });
});
