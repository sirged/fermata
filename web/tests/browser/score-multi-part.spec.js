// A multi-part score draws every part: alphaTab's renderScore() draws only
// tracks[0] without a track list. Checked on the SVG; a model read wouldn't catch it.
import { expect, test } from "@playwright/test";
import { stubMultiPartScore } from "./fixtures/multi-part-score.js";
import { openScore, scoreHost as host } from "./support/score.js";

// alphaTab pads some drawn text and joins a multi-word track name with U+00A0.
async function drawnText(page) {
  return await page.evaluate(() =>
    [...document.querySelectorAll(".at-host svg text")].map((t) => t.textContent.replace(/ /g, " ").trim()),
  );
}

test.describe("a multi-part score draws every part, not just the first", () => {
  test("both part names reach the rendered SVG", async ({ page }) => {
    const consoleErrors = [];
    page.on("console", (m) => {
      if (m.type() === "error") consoleErrors.push(m.text());
    });
    page.on("pageerror", (e) => consoleErrors.push(String(e)));

    await stubMultiPartScore(page);
    await openScore(page, 30);

    const drawn = await drawnText(page);
    expect(drawn).toContain("Upper Part");
    expect(drawn).toContain("Lower Part");
    expect(consoleErrors).toEqual([]);
  });

  test("the second part's own staff actually draws, not just its label", async ({ page }) => {
    // A track name prints whether or not its staff drew, so count staff-line
    // rows: 5 with one part, 10 with both.
    await stubMultiPartScore(page);
    await openScore(page, 30);
    const staffLineRowCount = await page.evaluate(() => {
            // Staff lines by height, not colour: staff_theme is a server-side setting
            // shared by the suite. Beams and flags are taller.
      const lines = [...document.querySelectorAll(".at-host svg rect")].filter(
        (r) => Number(r.getAttribute("height")) < 1.3,
      );
      return new Set(lines.map((r) => Number(r.getAttribute("y")).toFixed(1))).size;
    });
    expect(staffLineRowCount).toBe(10);
  });
});
