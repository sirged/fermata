// Key, tempo and difficulty set on the score view and filtered on in the
// library. Sorts after zzzzz-setlists: it leaves two rows under Uploads/.
import fs from "node:fs";

import { expect, test } from "@playwright/test";

import { WIDTHS, clippingAudit, tap } from "./responsive-audit.js";
import { NOTATION_ONLY_FIXTURE } from "./support/files.js";
import { refuseUnlessThrowaway, uploadScore } from "./support/library.js";
import { openDetails } from "./support/folio.js";

const SCORE_A_NAME = "score-metadata-fixture-a.musicxml";
const SCORE_B_NAME = "score-metadata-fixture-b.musicxml";
const SCORE_A_TITLE = "Score Metadata Fixture A";
const SCORE_B_TITLE = "Score Metadata Fixture B";

async function uploadNamed(request, name, title) {
  // replace: beforeEach re-uploads the same two names on purpose.
  const found = await uploadScore(request, name, fs.readFileSync(NOTATION_ONLY_FIXTURE), {
    mimeType: "application/xml",
    replace: true,
  });
  const patched = await request.patch(`/api/scores/${found.id}`, { data: { title } });
  expect(patched.ok(), await patched.text()).toBe(true);
  return (await patched.json());
}

let scoreA;
let scoreB;

test.beforeEach(async ({ request }) => {
  await refuseUnlessThrowaway(request, { allowed: (s) => s.missing_since || s.path.startsWith("Uploads/") });

  scoreA = await uploadNamed(request, SCORE_A_NAME, SCORE_A_TITLE);
  scoreB = await uploadNamed(request, SCORE_B_NAME, SCORE_B_TITLE);
  // Cleared on the way in: the rows are reused between runs.
  await request.patch(`/api/scores/${scoreA.id}`, { data: { key: null, tempo: null, difficulty: null } });
  await request.patch(`/api/scores/${scoreB.id}`, { data: { key: null, tempo: null, difficulty: null } });
});

test("setting a difficulty from the score view writes it, and it survives a reload", async ({
  page,
}) => {
  await page.goto(`/#/score/${scoreA.id}`);
  await openDetails(page);
  const select = page.locator("select.difficulty-select");
  await expect(select).toBeVisible();
  await expect(select).toHaveValue("");

  // Wait for the PATCH: the select shows "4" at once, and a reload before the
  // request lands would cancel it.
  await Promise.all([
    page.waitForResponse(
      (r) => r.url().includes(`/api/scores/${scoreA.id}`) && r.request().method() === "PATCH",
    ),
    select.selectOption("4"),
  ]);
  await expect(select).toHaveValue("4");

  await page.reload();
  await openDetails(page);
  await expect(page.locator("select.difficulty-select")).toHaveValue("4");
});

test("clearing a difficulty from the score view writes null, not zero or the empty string", async ({
  page,
  request,
}) => {
  await request.patch(`/api/scores/${scoreA.id}`, { data: { difficulty: 3 } });
  await page.goto(`/#/score/${scoreA.id}`);
  await openDetails(page);
  const select = page.locator("select.difficulty-select");
  await expect(select).toHaveValue("3");

  // Wait for the PATCH, as above.
  await Promise.all([
    page.waitForResponse(
      (r) => r.url().includes(`/api/scores/${scoreA.id}`) && r.request().method() === "PATCH",
    ),
    select.selectOption(""),
  ]);
  await expect(select).toHaveValue("");

  const stored = await (await request.get(`/api/scores/${scoreA.id}`)).json();
  expect(stored.difficulty).toBeNull();
});

// min/max don't stop a typed value, so the page refuses one out of range
// (api_models.MIN_TEMPO_BPM / MAX_TEMPO_BPM) before any request.
test("typing an out-of-range tempo is refused: the box reverts to the server's value, an error is shown, and nothing reaches the page as an uncaught error", async ({
  page,
}) => {
  const pageErrors = [];
  page.on("pageerror", (e) => pageErrors.push(String(e)));

  await page.goto(`/#/score/${scoreA.id}`);
  await openDetails(page);
  const tempo = page.locator(".tempo-input");
  await expect(tempo).toHaveValue("");

  let patchSent = false;
  page.on("request", (r) => {
    if (r.url().includes(`/api/scores/${scoreA.id}`) && r.method() === "PATCH") patchSent = true;
  });

  await tempo.fill("500");
  await tempo.dispatchEvent("change");

  // Back to what the server holds, not the refused 500.
  await expect(tempo).toHaveValue("");
  await expect(page.locator(".tempo-error")).toContainText("must be between 20 and 400");
  expect(patchSent, "an out-of-range value must never reach the network").toBe(false);
  expect(pageErrors, `uncaught page error(s): ${pageErrors.join("; ")}`).toEqual([]);
});

test("a fractional tempo is rounded and saved, in one PATCH", async ({ page }) => {
  await page.goto(`/#/score/${scoreA.id}`);
  await openDetails(page);
  const tempo = page.locator(".tempo-input");

  const [request] = await Promise.all([
    page.waitForRequest(
      (r) => r.url().includes(`/api/scores/${scoreA.id}`) && r.method() === "PATCH",
    ),
    (async () => {
      await tempo.fill("76.5");
      await tempo.dispatchEvent("change");
    })(),
  ]);
  expect(request.postDataJSON()).toEqual({ tempo: 77 });
  await expect(tempo).toHaveValue("77");
});

test("an ordinary in-range tempo sends exactly one PATCH", async ({ page }) => {
  await page.goto(`/#/score/${scoreA.id}`);
  await openDetails(page);
  const tempo = page.locator(".tempo-input");

  const patches = [];
  page.on("request", (r) => {
    if (r.url().includes(`/api/scores/${scoreA.id}`) && r.method() === "PATCH") {
      patches.push(r.postDataJSON());
    }
  });

  await Promise.all([
    page.waitForResponse(
      (r) => r.url().includes(`/api/scores/${scoreA.id}`) && r.request().method() === "PATCH",
    ),
    (async () => {
      await tempo.fill("120");
      await tempo.dispatchEvent("change");
    })(),
  ]);
  await expect(tempo).toHaveValue("120");
  expect(patches).toEqual([{ tempo: 120 }]);
});

test("a tempo refusal shown for one score does not survive navigating to another (#8 review)", async ({
  page,
}) => {
  // The route changes `id` on the same component instance, so nothing tied to
  // the previous score clears by itself.
  await page.goto(`/#/score/${scoreA.id}`);
  await openDetails(page);
  const tempo = page.locator(".tempo-input");
  await tempo.fill("500");
  await tempo.dispatchEvent("change");
  await expect(page.locator(".tempo-error")).toContainText("must be between 20 and 400");

  // The hash changes in the page: a full load would remount and pass for the wrong reason.
  await page.evaluate((id) => {
    window.location.hash = `#/score/${id}`;
  }, scoreB.id);
  await expect(page.locator("header .title")).toContainText(SCORE_B_TITLE);
  await expect(page.locator(".tempo-error")).toHaveCount(0);
});

test("the difficulty filter on the library grid narrows to an exact match", async ({
  page,
  request,
}) => {
  await request.patch(`/api/scores/${scoreA.id}`, { data: { difficulty: 5 } });
  await request.patch(`/api/scores/${scoreB.id}`, { data: { difficulty: 2 } });

  await page.goto("/#/");
  await expect(page.locator(".card", { hasText: SCORE_A_TITLE })).toBeVisible();
  await expect(page.locator(".card", { hasText: SCORE_B_TITLE })).toBeVisible();

  await page.locator(".filters-toggle").click();
  await page.locator("select.difficulty-filter").selectOption("5");
  await expect(page.locator(".card", { hasText: SCORE_A_TITLE })).toBeVisible();
  await expect(page.locator(".card", { hasText: SCORE_B_TITLE })).toHaveCount(0);

  await page.locator("select.difficulty-filter").selectOption("");
  await expect(page.locator(".card", { hasText: SCORE_B_TITLE })).toBeVisible();
});

test("the key filter on the library grid narrows to an exact match, including 0 fifths", async ({
  page,
  request,
}) => {
  // 0 (no sharps or flats) is falsy, the trap the filter state must avoid.
  await request.patch(`/api/scores/${scoreA.id}`, { data: { key: 0 } });
  await request.patch(`/api/scores/${scoreB.id}`, { data: { key: 3 } });

  await page.goto("/#/");
  await page.locator(".filters-toggle").click();
  await page.locator("select.key-filter").selectOption("0");
  await expect(page.locator(".card", { hasText: SCORE_A_TITLE })).toBeVisible();
  await expect(page.locator(".card", { hasText: SCORE_B_TITLE })).toHaveCount(0);
});

// The score view's controls row wraps rather than shrinks; checked with the
// same audit as toolbar-responsive.spec.js.
test.describe("the score view's controls row has zero clipping and the page never overflows horizontally", () => {
  for (const width of WIDTHS) {
    test(`at ${width}px`, async ({ page }) => {
      await page.setViewportSize({ width, height: 900 });
      await page.goto(`/#/score/${scoreA.id}`);
      await openDetails(page);
      await page.waitForSelector(".controls");
      const audit = await clippingAudit(page, ".controls");
      expect(audit.rootMissing, ".controls was not found at all").toBeFalsy();
      expect(audit.clipped, `clipped controls: ${JSON.stringify(audit.clipped)}`).toEqual([]);
      expect(audit.pageOverflow, "page grew a horizontal scrollbar").toBe(0);
    });
  }
});

test.describe("every score view control is reachable by an actual click, not merely present", () => {
  for (const width of [768, 430]) {
    test(`at ${width}px`, async ({ page }) => {
      await page.setViewportSize({ width, height: 900 });
      await page.goto(`/#/score/${scoreA.id}`);
      await openDetails(page);
      await page.waitForSelector(".controls");

      const keySelect = page.locator("select.key-select");
      await tap(page, keySelect, "key select");
      await keySelect.selectOption("2");
      await expect(keySelect).toHaveValue("2");

      const difficultySelect = page.locator("select.difficulty-select");
      await tap(page, difficultySelect, "difficulty select");
      await difficultySelect.selectOption("4");
      await expect(difficultySelect).toHaveValue("4");

      const tempoInput = page.locator(".tempo-input");
      await tap(page, tempoInput, "tempo input");
      await tempoInput.fill("120");
      await tempoInput.dispatchEvent("change");
      await expect(tempoInput).toHaveValue("120");
    });
  }
});
