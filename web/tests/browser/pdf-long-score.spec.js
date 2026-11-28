// A long PDF draws only pages near the reader (all at once exceeds a tablet's
// canvas memory). A sampler from before load records the peak canvases held.
import { expect, test } from "@playwright/test";

import { buildMultiPagePdf } from "./support/files.js";
import { emptyTheLibrary, refuseUnlessThrowaway, scores, uploadScore } from "./support/library.js";
import { pdfCanvases as canvases, pdfHud as hud, settleStamp, settlesPast, storedPage } from "./support/pdf.js";

const SCORE_NAME = "long-score-fixture.pdf";
const OWN_PATH = `Uploads/${SCORE_NAME}`;
const PAGES = 60;
// The reader's limit on all bitmaps together (MAX_TOTAL_PIXELS in PdfViewer).
const PIXEL_BUDGET = 32 * 1024 * 1024;

// Portrait pages, as a score's are.
const buildPdf = (pageCount, { unreadable = null } = {}) =>
  buildMultiPagePdf(pageCount, { width: 200, height: 260, unreadable });

async function upload(request, lastPage, buffer = buildPdf(PAGES)) {
  const score = await uploadScore(request, SCORE_NAME, buffer, { mimeType: "application/pdf" });
  if (lastPage) {
    const saved = await request.patch(`/api/scores/${score.id}`, { data: { last_page: lastPage } });
    expect(saved.ok()).toBe(true);
  }
  return score;
}

// Installed before the app loads, so it sees the whole visit.
async function sampleCanvases(page) {
  await page.addInitScript(() => {
    const peak = (window.__canvasPeak = { drawn: 0, pixels: 0 });
    const tick = () => {
      let drawn = 0;
      let pixels = 0;
      for (const c of document.querySelectorAll(".pdf-page")) {
        if (c.width) drawn += 1;
        pixels += c.width * c.height;
      }
      peak.drawn = Math.max(peak.drawn, drawn);
      peak.pixels = Math.max(peak.pixels, pixels);
      requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  });
}
const canvasPeak = (page) => page.evaluate(() => ({ ...window.__canvasPeak }));

const drawnPages = (page) =>
  page.evaluate(() =>
    [...document.querySelectorAll(".pdf-page")].filter((c) => c.width > 0).map((c) => Number(c.dataset.page)),
  );

// The page most on screen, measured off the rects rather than asked of the
// component, so agreeing with the HUD is a claim about the pane.
const shownPage = (page) =>
  page.evaluate(() => {
    const view = document.querySelector(".pages").getBoundingClientRect();
    let best = null;
    for (const c of document.querySelectorAll(".pdf-page")) {
      const r = c.getBoundingClientRect();
      if (!r.height) continue;
      const ratio = (Math.min(r.bottom, view.bottom) - Math.max(r.top, view.top)) / r.height;
      if (ratio > 0 && (!best || ratio > best.ratio)) best = { page: Number(c.dataset.page), ratio };
    }
    return best?.page ?? null;
  });


test.describe("the PDF reader on a long score", () => {
  test.use({ viewport: { width: 1280, height: 800 } });

  test.beforeEach(async ({ request }) => {
    await refuseUnlessThrowaway(request, { allowed: (s) => s.path === OWN_PATH });
    await emptyTheLibrary(request);
  });

  test.afterEach(async ({ request }) => {
    await emptyTheLibrary(request);
    expect(await scores(request)).toEqual([]);
  });

  test("opens on the saved page and follows scrolling while most pages are undrawn", async ({ page, request }) => {
    const score = await upload(request, 45);
    await sampleCanvases(page);
    await page.goto(`/#/score/${score.id}`);
    await expect(canvases(page)).toHaveCount(PAGES, { timeout: 30_000 });

    // The indicator names the saved page and the pane shows it, which is
    // the restore; and that page is drawn while page one never is.
    await expect(hud(page)).toHaveText(`45 / ${PAGES}`);
    await expect.poll(() => shownPage(page)).toBe(45);
    await expect.poll(async () => (await drawnPages(page)).includes(45)).toBe(true);
    const drawn = await drawnPages(page);
    expect(drawn).not.toContain(1);
    expect(drawn.length).toBeLessThan(PAGES / 4);

    // The reader scrolls on two pages by hand, which is tracking's job, not a
    // turn's: the indicator follows, and nothing pulls them back afterwards.
    const stamp = await settleStamp(page);
    await page.evaluate(() => {
      const pane = document.querySelector(".pages");
      const target = document.querySelector('.pdf-page[data-page="47"]');
      pane.scrollTop += target.getBoundingClientRect().top - pane.getBoundingClientRect().top;
    });
    await expect(hud(page)).toHaveText(`47 / ${PAGES}`);
    await settlesPast(page, stamp);
    await expect(hud(page)).toHaveText(`47 / ${PAGES}`);
    expect(await shownPage(page)).toBe(47);
    await expect.poll(() => storedPage(request, score.id), { timeout: 10_000 }).toBe(47);

    const peak = await canvasPeak(page);
    expect(peak.drawn).toBeLessThan(PAGES / 4);
  });

  test.describe("on a screen of pixel ratio 2", () => {
    test.use({ deviceScaleFactor: 2 });

    test("pages far from the one being read give their canvas back, within the pixel budget", async ({
      page,
      request,
    }) => {
      const score = await upload(request);
      await sampleCanvases(page);
      await page.goto(`/#/score/${score.id}`);
      await expect(canvases(page)).toHaveCount(PAGES, { timeout: 30_000 });
      await expect(hud(page)).toHaveText(`1 / ${PAGES}`);
      await expect.poll(async () => (await drawnPages(page)).includes(1)).toBe(true);
      // drawn at the screen's ratio, not at one CSS pixel per pixel
      const ratio = await page.evaluate(() => {
        const c = document.querySelector('.pdf-page[data-page="1"]');
        return c.width / c.getBoundingClientRect().width;
      });
      expect(ratio).toBeGreaterThan(1.99);
      expect(ratio).toBeLessThanOrEqual(2);
      expect(await drawnPages(page)).not.toContain(PAGES);

      await page.keyboard.press("End");
      await expect(hud(page)).toHaveText(`${PAGES} / ${PAGES}`);
      await expect.poll(async () => (await drawnPages(page)).includes(PAGES)).toBe(true);
      await expect.poll(async () => (await drawnPages(page)).includes(1)).toBe(false);

      await page.keyboard.press("Home");
      await expect(hud(page)).toHaveText(`1 / ${PAGES}`);
      await expect.poll(async () => (await drawnPages(page)).includes(1)).toBe(true);
      await expect.poll(async () => (await drawnPages(page)).includes(PAGES)).toBe(false);

      const peak = await canvasPeak(page);
      expect(peak.drawn).toBeLessThan(PAGES / 4);
      expect(peak.pixels).toBeLessThanOrEqual(PIXEL_BUDGET);
    });
  });

  // Page two fails and page three is still drawn. The pane is narrowed so page
  // three is within drawing range of page one.
  test("a page that cannot be read does not stop the pages after it being drawn", async ({ page, request }) => {
    await page.setViewportSize({ width: 600, height: 800 });
    const score = await upload(request, null, buildPdf(6, { unreadable: 2 }));
    const errors = [];
    page.on("pageerror", (e) => errors.push(String(e)));
    await page.goto(`/#/score/${score.id}`);
    await expect(canvases(page)).toHaveCount(6, { timeout: 30_000 });
    await expect(hud(page)).toHaveText("1 / 6");
    await expect.poll(async () => (await drawnPages(page)).includes(3)).toBe(true);
    const drawn = await drawnPages(page);
    expect(drawn).toContain(1);
    expect(drawn).not.toContain(2);
    expect(errors).toEqual([]);
  });

  test("a spread draws the pairs around the one showing and nothing far from it", async ({ page, request }) => {
    const score = await upload(request, 30);
    await page.addInitScript(() => localStorage.setItem("fermata.pdfSpreadMode", "on"));
    await sampleCanvases(page);
    await page.goto(`/#/score/${score.id}`);
    await expect(canvases(page)).toHaveCount(PAGES, { timeout: 30_000 });
    await expect(hud(page)).toHaveText(`30-31 / ${PAGES}`);
    await expect
      .poll(async () => {
        const drawn = await drawnPages(page);
        return drawn.includes(30) && drawn.includes(31);
      })
      .toBe(true);

    await page.keyboard.press("ArrowRight");
    await expect(hud(page)).toHaveText(`31-32 / ${PAGES}`);
    await expect.poll(async () => (await drawnPages(page)).includes(32)).toBe(true);
    const drawn = await drawnPages(page);
    expect(Math.min(...drawn)).toBeGreaterThanOrEqual(26);
    expect(Math.max(...drawn)).toBeLessThanOrEqual(37);
    expect((await canvasPeak(page)).drawn).toBeLessThan(PAGES / 4);
  });
});
