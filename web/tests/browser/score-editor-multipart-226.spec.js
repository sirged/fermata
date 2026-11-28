// The editor maps only the first <part>, so it refuses a multi-part document
// while the viewer draws every part; checked on the SVG, as no editor hook exists.
import fs from "node:fs";
import { test, expect } from "@playwright/test";

import { EDITOR_MUSICXML } from "./fixtures/editor-score.js";
import { openStubbedScore } from "./support/editor.js";
import { testFixture } from "./support/files.js";
import { renderedOk, staffHost as host, staffWrap as wrap } from "./support/score.js";

const TWO_PART_MUSICXML = fs.readFileSync(testFixture("editor-two-part-tab.musicxml"), "utf-8");
const PART_COUNT = 2;
const REFUSAL_MESSAGE = `The note editor works on one part at a time; this document has ${PART_COUNT}.`;

// The refusal counts <part> elements, not <score-part> entries: this names two
// parts in <part-list> but writes one <part>.
const TWO_SCORE_PART_LIST_MUSICXML = EDITOR_MUSICXML.replace(
  '<score-part id="P1"><part-name>Guitar</part-name></score-part>',
  '<score-part id="P1"><part-name>Guitar</part-name></score-part>\n    <score-part id="P2"><part-name>Ghost</part-name></score-part>',
);

const RENDER_TIMEOUT = 30_000;

const openStaff = (page, content) => openStubbedScore(page, content, { timeout: RENDER_TIMEOUT });

// Track names come back padded and NBSP-joined.
async function drawnTexts(page) {
  return await page.evaluate(() =>
    [...document.querySelectorAll(".at-host svg text")].map((t) => t.textContent.replace(/ /g, " ").trim()),
  );
}

// Distinct y of alphaTab's thin staff-line rects (height, not colour, marks
// one): 6 per six-string tab staff.
async function staffLineRowCount(page) {
  return await page.evaluate(() => {
    const rects = [...document.querySelectorAll(".at-host svg rect")];
    const lines = rects.filter((r) => Number(r.getAttribute("height")) < 1.3);
    return new Set(lines.map((r) => Number(r.getAttribute("y")).toFixed(1))).size;
  });
}

test.describe("a two-part transcription is refused by the note editor (#226)", () => {
  test("opening it in the editor shows the refusal and selects nothing", async ({ page }) => {
    await openStaff(page, TWO_PART_MUSICXML);
    await page.getByRole("button", { name: "Edit notes" }).click();
        // createDocument threw before edit mode began, so the inline panel never
        // mounts; the message must still be on the page, not only in an attribute.
    await expect(wrap(page)).toHaveAttribute("data-editor-active", "false");
    await expect(wrap(page)).toHaveAttribute("data-editor-error", REFUSAL_MESSAGE);
    await expect(wrap(page)).not.toHaveAttribute("data-editor-selected", /.*/);
    await expect(page.locator(".wrap p.error", { hasText: REFUSAL_MESSAGE })).toBeVisible();
    await expect(page.locator("body")).toContainText(REFUSAL_MESSAGE);
  });

  test("no note is selected after clicking the staff or pressing arrow keys", async ({ page }) => {
    await openStaff(page, TWO_PART_MUSICXML);
    await page.getByRole("button", { name: "Edit notes" }).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-active", "false");

        // With edit mode off the wrap has no click handler.
    const box = await host(page).boundingBox();
    await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2);
    await expect(wrap(page)).not.toHaveAttribute("data-editor-selected", /.*/);
    await expect(wrap(page)).toHaveAttribute("data-editor-active", "false");

        // The editor claims arrows only in edit mode with a selection.
    for (let i = 0; i < 8; i++) await page.keyboard.press("ArrowRight");
    await expect(wrap(page)).not.toHaveAttribute("data-editor-selected", /.*/);
    await expect(wrap(page)).toHaveAttribute("data-editor-active", "false");
  });

  test("the viewer still draws both parts, read-only", async ({ page }) => {
    await openStaff(page, TWO_PART_MUSICXML);
        // Polled: data-score-render-ok flips when alphaTab reports the render done,
        // but the <text> and <rect> nodes land over the following frames.
    await expect.poll(() => drawnTexts(page)).toContain("Upper");
    await expect.poll(() => drawnTexts(page)).toContain("Lower");
        // 12 rows with both parts drawn, 6 with only the first.
    await expect.poll(() => staffLineRowCount(page)).toBe(12);
  });

  test("a single-part document still opens in the editor", async ({ page }) => {
    await openStaff(page, EDITOR_MUSICXML);
    await page.getByRole("button", { name: "Edit notes" }).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-active", "true");
    await expect(wrap(page)).not.toHaveAttribute("data-editor-error", /.*/);
    await expect
      .poll(() => page.evaluate(() => window.__scoreEditor?.noteCount() ?? 0))
      .toBe(8);
  });

  test("a document with one <part> but two <score-part> entries still opens in the editor", async ({ page }) => {
    await openStaff(page, TWO_SCORE_PART_LIST_MUSICXML);
    await page.getByRole("button", { name: "Edit notes" }).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-active", "true");
    await expect(wrap(page)).not.toHaveAttribute("data-editor-error", /.*/);
    await expect
      .poll(() => page.evaluate(() => window.__scoreEditor?.noteCount() ?? 0))
      .toBe(8);
  });

  test("after the refusal, the viewer still renders both parts", async ({ page }) => {
    await openStaff(page, TWO_PART_MUSICXML);
    await page.getByRole("button", { name: "Edit notes" }).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-active", "false");
    await expect(page.locator("body")).toContainText(REFUSAL_MESSAGE);
    await renderedOk(page, { timeout: RENDER_TIMEOUT });
        // Polled, as above.
    await expect.poll(() => drawnTexts(page)).toContain("Upper");
    await expect.poll(() => drawnTexts(page)).toContain("Lower");
    await expect.poll(() => staffLineRowCount(page)).toBe(12);
  });
});
