// Locators and waits for the score view: one pair for a staff beside a PDF
// (ScoreCompare's .staff-render), one for a staff alone.
import { expect } from "@playwright/test";

/** TabViewer's root and its alphaTab host, beside a PDF. */
export const staffWrap = (page) => page.locator(".staff-render .wrap");
export const staffHost = (page) => page.locator(".staff-render .at-host");

/** TabViewer's root and its alphaTab host, on a score that is its own file. */
export const scoreWrap = (page) => page.locator(".wrap").first();
export const scoreHost = (page) => page.locator(".at-host");

export const playButton = (page) => page.locator(".player button.primary");

/** Opens the staff's notes sheet (a transcription's warnings, provenance and
 *  instrument) from its button in the transport, and returns the sheet. */
export async function openNotes(page) {
  await page.locator(".staff-render .details-open").click();
  const sheet = page.locator(".details-sheet");
  await expect(sheet).toBeVisible();
  return sheet;
}

/** Waits for the staff beside a PDF to finish a render. render/view.js
 *  publishes data-score-render-ok after every successful one. */
export async function renderedOk(page, { timeout } = {}) {
  await expect(staffHost(page)).toHaveAttribute("data-score-render-ok", "true", timeout ? { timeout } : {});
}

// Opens a library score and waits for it to draw: data-score-render-ok is "true"
// before the first render too, so wait for the play button instead.
export async function openScore(page, id) {
  await page.goto(`/#/score/${id}`);
  await expect(playButton(page)).toBeEnabled({ timeout: 30_000 });
  await expect(scoreHost(page)).toHaveAttribute("data-score-render-ok", "true", { timeout: 30_000 });
}
