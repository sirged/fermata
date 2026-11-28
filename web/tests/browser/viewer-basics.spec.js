// The PDF reader's basics. Each test uploads its own copy, so one's remembered
// page can't start the next.
import { expect, test } from "@playwright/test";

import { emptyTheLibrary, refuseUnlessThrowaway, scores } from "./support/library.js";
import { openDetails } from "./support/folio.js";
import {
  atRest,
  expectInView,
  openPdf,
  pdfHud as hud,
  settleStamp,
  settlesPast,
  storedPage,
  uploadPdf,
} from "./support/pdf.js";

const SCORE_NAME = "viewer-basics-fixture.pdf";
const OWN_PATH = `Uploads/${SCORE_NAME}`;
const PAGES = 4;
// The computed filter of a canvas while the container is inverted.
const INVERTED = "invert(0.92) hue-rotate(180deg)";

const pages = (page) => page.locator(".pages");
const canvas = (page, n) => page.locator(`canvas.pdf-page[data-page="${n}"]`);
const invertButton = (page) => page.getByTitle("Invert for practice in the dark");
const nextButton = (page) => page.getByTitle("Next page");
const prevButton = (page) => page.getByTitle("Previous page");

const openScore = (page, id) => openPdf(page, id, PAGES);

// Turns (or tries to) and waits past a prior stamp, so the next press starts
// from a landed turn; a turn that can't move still restamps.
async function turnAndSettle(page, act) {
  const before = await settleStamp(page);
  await act();
  await settlesPast(page, before);
}

const pageOf = (text) => Number(text.split(" / ")[0]);

async function expectPage(page, text) {
  await expect(hud(page)).toHaveText(text);
  await expectInView(page, pageOf(text));
}

async function pressAndExpect(page, key, text) {
  await turnAndSettle(page, () => page.keyboard.press(key));
  await expectPage(page, text);
}

async function clickAndExpect(page, button, text) {
  await turnAndSettle(page, () => button.click());
  await expectPage(page, text);
}

let score;

test.describe("the PDF reader basics", () => {
  test.use({ viewport: { width: 1280, height: 800 } });

  test.beforeEach(async ({ request, page }) => {
    await refuseUnlessThrowaway(request, { allowed: (s) => s.path === OWN_PATH });
    await emptyTheLibrary(request);
    score = await uploadPdf(request, SCORE_NAME, PAGES);
    await openScore(page, score.id);
  });

  test.afterEach(async ({ request }) => {
    await emptyTheLibrary(request);
    expect(await scores(request)).toEqual([]);
  });

  test("the invert button toggles the container class and the canvas filter", async ({ page }) => {
    const filter = () => canvas(page, 1).evaluate((el) => getComputedStyle(el).filter);
    // The reader opens inverted: darkMode starts true in the component.
    await expect(pages(page)).toHaveClass(/\bdark\b/);
    await expect.poll(filter).toBe(INVERTED);

    await invertButton(page).click();
    await expect(pages(page)).not.toHaveClass(/\bdark\b/);
    await expect.poll(filter).toBe("none");

    await invertButton(page).click();
    await expect(pages(page)).toHaveClass(/\bdark\b/);
    await expect.poll(filter).toBe(INVERTED);
  });

  test("ArrowRight, PageDown and Space each turn forward one page and stop at the last", async ({ page }) => {
    await pressAndExpect(page, "ArrowRight", `2 / ${PAGES}`);
    await pressAndExpect(page, "PageDown", `3 / ${PAGES}`);
    await pressAndExpect(page, "Space", `4 / ${PAGES}`);
    await pressAndExpect(page, "ArrowRight", `4 / ${PAGES}`);
  });

  test("ArrowLeft and PageUp turn back one page and stop at the first", async ({ page }) => {
    for (let n = 2; n <= PAGES; n += 1) await pressAndExpect(page, "ArrowRight", `${n} / ${PAGES}`);
    await pressAndExpect(page, "ArrowLeft", `3 / ${PAGES}`);
    await pressAndExpect(page, "PageUp", `2 / ${PAGES}`);
    await pressAndExpect(page, "ArrowLeft", `1 / ${PAGES}`);
    await pressAndExpect(page, "ArrowLeft", `1 / ${PAGES}`);
  });

  test("the Next page and Previous page buttons move the HUD like the keys do", async ({ page }) => {
    await clickAndExpect(page, nextButton(page), `2 / ${PAGES}`);
    await clickAndExpect(page, nextButton(page), `3 / ${PAGES}`);
    await clickAndExpect(page, prevButton(page), `2 / ${PAGES}`);
    await clickAndExpect(page, prevButton(page), `1 / ${PAGES}`);
    await clickAndExpect(page, prevButton(page), `1 / ${PAGES}`);
  });

  test("the page turned to is stored after the debounce and restored on reopening", async ({ page, request }) => {
    await pressAndExpect(page, "ArrowRight", `2 / ${PAGES}`);
    await pressAndExpect(page, "ArrowRight", `3 / ${PAGES}`);
    // setPage() debounces the write by 1.2s; poll for the stored value.
    await expect.poll(() => storedPage(request, score.id), { timeout: 10_000 }).toBe(3);

    await page.goto("/#/");
    await expect(pages(page)).toHaveCount(0);
    await page.goto(`/#/score/${score.id}`);
    await expect(canvas(page, 3)).toHaveCount(1, { timeout: 30_000 });
    await expectPage(page, `3 / ${PAGES}`);
  });

  test("keys do not turn the page while a text field has focus", async ({ page }) => {
    // The tempo field in the score header is a number input reachable
    // without leaving the score page.
    await openDetails(page);
    const field = page.locator("input.tempo-input");
    await expect(field).toBeVisible();
    await field.focus();
    await expect(field).toBeFocused();
    await page.keyboard.press("ArrowRight");
    await atRest(page);
    await expect(hud(page)).toHaveText(`1 / ${PAGES}`);
    // The same key, outside the field, does turn: the page was not simply
    // unresponsive.
    await field.evaluate((el) => el.blur());
    await pressAndExpect(page, "ArrowRight", `2 / ${PAGES}`);
  });
});
