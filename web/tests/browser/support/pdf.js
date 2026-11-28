// Uploads, locators and waits for the PDF reader. Every page is a
// `canvas.pdf-page` with its `data-page`, drawn or not.
import { expect } from "@playwright/test";

import { buildMultiPagePdf } from "./files.js";
import { uploadScore } from "./library.js";

/** The HUD's page indicator ("3 / 4"), not its other text. */
export const pdfHud = (page) => page.locator(".hud span", { hasText: / \/ / });

/** Every page's canvas. */
export const pdfCanvases = (page) => page.locator("canvas.pdf-page");

/** Uploads a blank PDF of `pages` pages as Uploads/`name` and returns its row.
 *  `size` is buildMultiPagePdf's page size. */
export const uploadPdf = (request, name, pages, size = {}) =>
  uploadScore(request, name, buildMultiPagePdf(pages, size), { mimeType: "application/pdf" });

/** The last page the server has stored for a score. */
export async function storedPage(request, id) {
  return (await (await request.get(`/api/scores/${id}`)).json()).last_page;
}

/** Opens a PDF score and waits for exactly one canvas per page, 1 to
 *  `pages`, no others, and the indicator on page 1. */
export async function openPdf(page, id, pages) {
  await page.goto(`/#/score/${id}`);
  for (let n = 1; n <= pages; n += 1) {
    await expect(page.locator(`canvas.pdf-page[data-page="${n}"]`)).toHaveCount(1, { timeout: 30_000 });
  }
  await expect(pdfCanvases(page)).toHaveCount(pages, { timeout: 30_000 });
  await expect(pdfHud(page)).toHaveText(`1 / ${pages}`);
}

/** Two animation frames, so a "nothing changed" check runs after a change
 *  would have rendered. */
export async function atRest(page) {
  await page.evaluate(
    () => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))),
  );
}

/** Waits until page `n`'s canvas overlaps the pane by more than a pixel: the
 *  indicator alone can name a page the pane never moved to. */
export async function expectInView(page, n) {
  await expect
    .poll(() =>
      page.evaluate((num) => {
        const box = document.querySelector(".pages").getBoundingClientRect();
        const r = document.querySelector(`canvas.pdf-page[data-page="${num}"]`)?.getBoundingClientRect();
        return !!r && r.bottom > box.top + 1 && r.top < box.bottom - 1;
      }, n),
    )
    .toBe(true);
}

/** The pane's rest stamp: written once it has been quiet for 200ms with
 *  nothing queued, and removed the moment a turn asks it to move. */
export const settleStamp = (page) =>
  page.evaluate(() => document.querySelector(".pages")?.dataset.settleSeq ?? null);

/** Waits for the pane to be at rest past a stamp taken before whatever moved
 *  it. */
export async function settlesPast(page, stamp) {
  await expect
    .poll(async () => {
      const now = await settleStamp(page);
      if (now === null) return "the pane is still moving";
      return Number(now) > Number(stamp ?? -1) ? "settled" : `still at stamp ${now}`;
    })
    .toBe("settled");
}
