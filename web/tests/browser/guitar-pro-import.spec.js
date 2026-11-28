// A real `.gp` file (from guitar-pro-import-fixture.alphatex) through upload and
// viewer. Tuning is read off data-score-tuning: a stored name can outlive edits.
import fs from "node:fs";

import { expect, test } from "@playwright/test";

import { testFixture } from "./support/files.js";
import { emptyTheLibrary, refuseUnlessThrowaway, uploadScore } from "./support/library.js";
import { openScore, scoreHost as host } from "./support/score.js";

const FIXTURE = testFixture("guitar-pro-import-fixture.gp");
const SCORE_NAME = "guitar-pro-import-fixture.gp";

const EXPECTED_BARS = 4;
const EXPECTED_NOTES = 18;
const EXPECTED_TUNING_TEXT = "Guitar Standard Tuning";
const EXPECTED_TUNING_MIDI = "64,59,55,50,45,40";
const EXPECTED_TRACKS = "1";

const OWN_PATH = `Uploads/${SCORE_NAME}`;

const uploadFixture = (request) => uploadScore(request, SCORE_NAME, fs.readFileSync(FIXTURE));

// Every drawn text node, and whether it is in the bold tablature font.
async function drawnText(page) {
  return await page.evaluate(() =>
    [...document.querySelectorAll(".at-host svg text")].map((t) => ({
      text: t.textContent,
      bold: /\bbold\b/.test(t.style.font),
    })),
  );
}

const isNumber = (t) => /^\s*\d+\s*$/.test(t.text);

// One bar number per bar in this single-system layout, never in the tab font.
function barCount(texts) {
  return new Set(texts.filter((t) => isNumber(t) && !t.bold).map((t) => t.text.trim())).size;
}

// One bold digit per fretted note; nothing else on this staff draws one.
function noteCount(texts) {
  return texts.filter((t) => isNumber(t) && t.bold).length;
}

test.describe("a real Guitar Pro file loads through the real importer", () => {
  test.beforeEach(async ({ request }) => {
    await refuseUnlessThrowaway(request, { allowed: (s) => s.path === OWN_PATH });
  });

    // Leaves the shared library empty for later specs' throwaway checks.
  test.afterEach(async ({ request }) => {
    await emptyTheLibrary(request);
  });

  test("bar count, note count and tuning match the fixture, through the real Guitar Pro importer", async ({
    page,
    request,
  }) => {
    const consoleErrors = [];
    page.on("console", (m) => {
      if (m.type() === "error") consoleErrors.push(m.text());
    });
    page.on("pageerror", (e) => consoleErrors.push(String(e)));

    const score = await uploadFixture(request);
    expect(score.file_type).toBe("gp");

    await openScore(page, score.id);

        // A nonzero render count: data-score-render-ok can read "true" with nothing
        // drawn (tab-profile-selection.md, "A score that draws nothing").
    await expect(host(page)).toHaveAttribute("data-score-renders", /^[1-9]\d*$/);

    const texts = await drawnText(page);
    expect(barCount(texts), `bar-number text nodes: ${JSON.stringify(texts)}`).toBe(EXPECTED_BARS);
    expect(noteCount(texts), `fret-number text nodes: ${JSON.stringify(texts)}`).toBe(EXPECTED_NOTES);
    await expect(host(page)).toHaveAttribute("data-score-tuning", EXPECTED_TUNING_MIDI);
    await expect(host(page)).toHaveAttribute("data-score-tracks", EXPECTED_TRACKS);
        // The stored label only, not the strings.
    expect(texts.map((t) => t.text)).toContain(EXPECTED_TUNING_TEXT);

        // The fixture's staff supports every profile, so each button renders.
    expect(await page.locator(".seg button").allTextContents()).toEqual(["Notation", "Tab", "Both"]);
    for (const label of [/^Notation$/, /^Tab$/, /^Both$/]) {
      await page.locator(".seg button", { hasText: label }).click();
      await expect(host(page).locator("svg")).not.toHaveCount(0);
    }

    expect(consoleErrors).toEqual([]);
  });
});
