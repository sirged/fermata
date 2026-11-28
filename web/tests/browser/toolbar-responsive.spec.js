// The score toolbar wraps rather than shrinks (#106). Clicks prove reach at 768
// and 430: Playwright's visibility check ignores an ancestor's clipping.
import { expect, test } from "@playwright/test";

import { WIDTHS, clippingAudit, tap } from "./responsive-audit.js";
import { stubPlayScore } from "./fixtures/play-score.js";

/** The bundled demo score: alphaTeX's default staff shows notation and tab, so
 * the profile switch renders all three buttons at full width. */
async function openDemo(page) {
  await page.goto("/#/demo");
  await page.waitForSelector(".toolbar .seg button", { timeout: 15_000 });
}

async function enterGigMode(page) {
    // Demo mode's header has no "Gig mode" button; the shortcut works regardless.
  await page.keyboard.press("f");
  await page.waitForSelector(".gig-hud", { timeout: 5_000 });
}

for (const width of WIDTHS) {
  test.describe(`at ${width}px`, () => {
    test.use({ viewport: { width, height: 900 } });

    test(`the toolbar has zero clipping and the page never overflows horizontally`, async ({ page }) => {
      await openDemo(page);
      for (const root of [".toolbar", ".player"]) {
        const audit = await clippingAudit(page, root);
        expect(audit.rootMissing, `${root} was not found at all`).toBeFalsy();
        expect(audit.clipped, `${root}: clipped controls: ${JSON.stringify(audit.clipped)}`).toEqual([]);
        expect(audit.pageOverflow, "page grew a horizontal scrollbar").toBe(0);
      }
    });

    test(`gig mode's HUD has zero clipping and the page never overflows horizontally`, async ({ page }) => {
      await openDemo(page);
      await enterGigMode(page);
      const audit = await clippingAudit(page, ".gig-hud");
      expect(audit.rootMissing, ".gig-hud was not found at all").toBeFalsy();
      expect(audit.clipped, `clipped controls: ${JSON.stringify(audit.clipped)}`).toEqual([]);
      expect(audit.pageOverflow, "page grew a horizontal scrollbar").toBe(0);
    });
  });
}

test.describe("every toolbar control is reachable by an actual click, not merely present", () => {
  for (const width of [768, 430]) {
    test(`at ${width}px`, async ({ page }) => {
      test.setTimeout(60_000);
      await page.setViewportSize({ width, height: 900 });
      await openDemo(page);

            // `.seg` has overflow: hidden, so a squeezed switch clips its buttons
            // out of hit-testing while they stay in the DOM.
      const notation = page.locator(".seg button", { hasText: "Notation" });
      const tab = page.locator(".seg button", { hasText: /^Tab$/ });
      const both = page.locator(".seg button", { hasText: "Both" });
      await tap(page, tab, "Tab");
      await expect(tab).toHaveClass(/on/);
      await tap(page, both, "Both");
      await expect(both).toHaveClass(/on/);
      await tap(page, notation, "Notation");
      await expect(notation).toHaveClass(/on/);
            // Back to "Both", the widest toolbar, for the transport checks.
      await tap(page, both, "Both");
      await expect(both).toHaveClass(/on/);

      const themePicker = page.locator("select.theme-picker");
      await tap(page, themePicker, "theme picker");
      await themePicker.selectOption("noir");
      await expect(themePicker).toHaveValue("noir");

      const play = page.locator(".player button.primary");
      await expect(play).toBeEnabled({ timeout: 20_000 });
      await tap(page, play, "Play");
      await expect(play).toHaveText(/Pause/);
      const stop = page.locator(".player").getByRole("button", { name: "Stop — back to the start" });
      await tap(page, stop, "Stop");
      await expect(play).toHaveText(/Play/);

      const speed = page.locator('.player select[aria-label="Playback speed"]');
      await tap(page, speed, "speed");
      await speed.selectOption("1.25");
      await expect(speed).toHaveValue("1.25");

      const loop = page.locator(".practice button", { hasText: "Loop" });
      await tap(page, loop, "Loop");
      await expect(loop).toHaveClass(/on/);

      const metronome = page.locator(".practice button", { hasText: "Click" });
      await tap(page, metronome, "Click");
      await expect(metronome).toHaveClass(/on/);

      const countIn = page.locator(".practice button", { hasText: "Count-in" });
      await tap(page, countIn, "Count-in");
      await expect(countIn).toHaveClass(/on/);

      await tap(page, page.getByRole("button", { name: "Open the loop card" }), "open the loop card");
            // The card is held to the staff's height and scrolls inside itself.
      const ladder = page.locator(".ladder-toggle button", { hasText: "On" });
      await ladder.scrollIntoViewIfNeeded();
      await tap(page, ladder, "Ladder");
      await expect(ladder).toHaveAttribute("aria-checked", "true");
      const ladderStart = page.locator(".ladder-controls input").first();
      await expect(ladderStart).toBeVisible();
      await ladderStart.scrollIntoViewIfNeeded();
      await tap(page, ladderStart, "ladder start");
      await ladderStart.fill("70");
      await expect(ladderStart).toHaveValue("70");

            // staff_theme is a server-side setting shared by the whole suite, so put
            // it back: "noir" broke a later spec's staff-colour read.
      await tap(page, themePicker, "theme picker");
      await themePicker.selectOption("parchment");
      await expect(themePicker).toHaveValue("parchment");
    });
  }
});

test("below the wrap breakpoint, the transport (Play/Speed/Loop) keeps a row of its own at the foot of the staff, apart from the profile switch and theme picker", async ({
  page,
}) => {
    // The rows must not overlap vertically: comparing tops alone passes on one
    // unwrapped row whose items are centred at uneven heights.
  await page.setViewportSize({ width: 768, height: 900 });
  await openDemo(page);
  const playerBox = await page.locator(".player").boundingBox();
  const segBox = await page.locator(".toolbar .seg").boundingBox();
  expect(playerBox, ".player did not render").not.toBeNull();
  expect(segBox, ".seg did not render").not.toBeNull();
  expect(
    segBox.y + segBox.height,
    `.seg (bottom ${segBox.y + segBox.height}) must not vertically overlap .player (top ${playerBox.y}) - they have to be on separate rows, not just centered unevenly within one`,
  ).toBeLessThanOrEqual(playerBox.y);
  expect(playerBox.y + playerBox.height).toBeLessThanOrEqual(900);
  const scrollBox = await page.locator(".score-scroll").boundingBox();
  expect(playerBox.y).toBeGreaterThanOrEqual(scrollBox.y + scrollBox.height - 1);
});

// The folio header and transcription rows take height on a short Play tab;
// each `least` is a little under the staff's measured height.
test.describe("on a short screen the staff keeps its height and the whole transport is on screen", () => {
  for (const [width, height, least] of [
    [844, 390, 95],
    [1024, 600, 290],
    [1024, 768, 450],
  ]) {
    test(`at ${width}×${height}`, async ({ page }) => {
      await page.setViewportSize({ width, height });
      await stubPlayScore(page);
      await page.goto("/#/score/1/play");
      const play = page.locator(".player button.primary");
      await expect(play).toBeEnabled({ timeout: 30_000 });
      const staff = await page.locator(".staff-render .score-scroll").boundingBox();
      expect(staff.height, "the staff's height").toBeGreaterThanOrEqual(least);
      const playBox = await play.boundingBox();
      for (const control of await page.locator(".player button, .player select").all()) {
        const box = await control.boundingBox();
        expect(box.y, "a control above the screen").toBeGreaterThanOrEqual(0);
        expect(box.y + box.height, "a control below the screen").toBeLessThanOrEqual(height);
        expect(box.height, "a target under 44px tall").toBeGreaterThanOrEqual(44);
        const middle = box.y + box.height / 2;
        expect(middle, "a control off Play's row").toBeGreaterThan(playBox.y);
        expect(middle, "a control off Play's row").toBeLessThan(playBox.y + playBox.height);
      }
      const audit = await clippingAudit(page, ".player");
      expect(audit.clipped, `clipped controls: ${JSON.stringify(audit.clipped)}`).toEqual([]);
      expect(audit.pageOverflow, "page grew a horizontal scrollbar").toBe(0);
      await tap(page, page.locator(".practice button", { hasText: "Loop" }), "Loop");
      await expect(page.locator(".practice button", { hasText: "Loop" })).toHaveClass(/\bon\b/);
    });
  }
});

// The library filter row (#8), checked the same two ways with the Filters
// panel open. Renders with no scores, so nothing is left behind.
test.describe("the library filter row has zero clipping and the page never overflows horizontally", () => {
  for (const width of WIDTHS) {
    test(`at ${width}px`, async ({ page }) => {
      await page.setViewportSize({ width, height: 900 });
      await page.goto("/#/");
      await page.waitForSelector("header.filter-row");
      await page.locator("button.filters-toggle").click();
      await page.waitForSelector(".filter-panel");
      for (const root of ["header.filter-row", ".view-row", ".filter-panel"]) {
        const audit = await clippingAudit(page, root);
        expect(audit.rootMissing, `${root} was not found at all`).toBeFalsy();
        expect(audit.clipped, `${root}: clipped controls: ${JSON.stringify(audit.clipped)}`).toEqual([]);
        expect(audit.pageOverflow, "page grew a horizontal scrollbar").toBe(0);
      }
    });
  }
});

test.describe("every library filter control is reachable by an actual click, not merely present", () => {
  for (const width of [768, 430]) {
    test(`at ${width}px`, async ({ page }) => {
      await page.setViewportSize({ width, height: 900 });
      await page.goto("/#/");
      await page.waitForSelector("header.filter-row");

      const search = page.locator("header.filter-row .search");
      await tap(page, search, "search");
      await search.fill("a probe that matches nothing");
      await expect(search).toHaveValue("a probe that matches nothing");
      await search.fill("");

      const filters = page.locator("button.filters-toggle");
      await tap(page, filters, "Filters");
      await expect(filters).toHaveAttribute("aria-expanded", "true");

      const keyFilter = page.locator("select.key-filter");
      await tap(page, keyFilter, "key filter");
      await keyFilter.selectOption("2");
      await expect(keyFilter).toHaveValue("2");
      await keyFilter.selectOption("");

      const difficultyFilter = page.locator("select.difficulty-filter");
      await tap(page, difficultyFilter, "difficulty filter");
      await difficultyFilter.selectOption("3");
      await expect(difficultyFilter).toHaveValue("3");
      await difficultyFilter.selectOption("");

      const organise = page.locator("button.organise-toggle");
      await tap(page, organise, "Organise");
      await expect(organise).toHaveText(/Done organising/);
            // Left the way it was found.
      await tap(page, organise, "Done organising");
      // The button part pads its label with the spaces between its parts.
      await expect(organise).toHaveText(/^\s*Organise\s*$/);
    });
  }
});
