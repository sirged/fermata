// Scrolling the PDF pane mid-turn ends the turn; a tap is a turn of its own.
// scrollIntoView is stubbed: here the smooth scroll lands in the frame it's issued.
import { expect, test } from "@playwright/test";

import { emptyTheLibrary, refuseUnlessThrowaway, scores } from "./support/library.js";
import { pdfHud as hud, storedPage, uploadPdf } from "./support/pdf.js";

const SCORE_NAME = "turn-takeover-fixture.pdf";
const OWN_PATH = `Uploads/${SCORE_NAME}`;
const PAGES = 20;

const upload = (request) => uploadPdf(request, SCORE_NAME, PAGES);

// How much of each page the pane shows, as a fraction of the page, and the
// scroller's offset, read in one evaluate.
const paneState = (page) =>
  page.evaluate(() => {
    const pane = document.querySelector(".pages");
    const view = pane.getBoundingClientRect();
    const ratios = {};
    for (const c of document.querySelectorAll(".pdf-page")) {
      const r = c.getBoundingClientRect();
      ratios[c.dataset.page] = Math.max(0, Math.min(r.bottom, view.bottom) - Math.max(r.top, view.top)) / r.height;
    }
    return { scrollTop: pane.scrollTop, ratios };
  });

// Where a page's top sits in the scroller's own coordinates, and the pane's
// height.
const pageTop = (page, n) =>
  page.evaluate((num) => {
    const pane = document.querySelector(".pages");
    const c = document.querySelector(`.pdf-page[data-page="${num}"]`);
    return {
      top: c.getBoundingClientRect().top - pane.getBoundingClientRect().top + pane.scrollTop,
      paneHeight: pane.clientHeight,
    };
  }, n);

// Turns to page two with the turn's scroll held back, and checks the pane
// really did stay where it was.
async function turnHeldBack(page) {
  await page.evaluate(() => {
    Element.prototype.scrollIntoView = function () {};
  });
  const before = (await paneState(page)).scrollTop;
  await page.keyboard.press("ArrowRight");
  await expect(hud(page)).toHaveText(`2 / ${PAGES}`);
  expect(Math.abs((await paneState(page)).scrollTop - before)).toBeLessThanOrEqual(1);
}

// Page one showing most of the pane with a sliver of page two under it: the
// page turned to is still on screen, but the pane is plainly not there.
async function expectSliverOfPageTwo(page) {
  const { ratios } = await paneState(page);
  expect(ratios[2], "page two is still on screen").toBeGreaterThan(0);
  expect(ratios[1], "page one is most of what the pane shows").toBeGreaterThan(ratios[2]);
}

// The scroll offset that leaves that sliver.
async function sliverOffset(page) {
  const two = await pageTop(page, 2);
  return two.top - 0.85 * two.paneHeight;
}

// Waits for the pane to stop moving.
async function paneComesToRest(page) {
  let last = null;
  await expect
    .poll(async () => {
      const at = (await paneState(page)).scrollTop;
      const still = last !== null && Math.abs(at - last) < 1;
      last = at;
      return still && at > 0;
    })
    .toBe(true);
}

test.describe("a hand on the PDF pane during a turn", () => {
  test.use({ viewport: { width: 1280, height: 800 } });

  let score;

  test.beforeEach(async ({ page, request }) => {
    await refuseUnlessThrowaway(request, { allowed: (s) => s.path === OWN_PATH });
    await emptyTheLibrary(request);
    score = await upload(request);
    // A single column: a touch screen this wide would open a two-page spread.
    await page.addInitScript(() => localStorage.setItem("fermata.pdfSpreadMode", "off"));
    await page.goto(`/#/score/${score.id}`);
    await expect(page.locator(".pdf-page")).toHaveCount(PAGES, { timeout: 30_000 });
    await expect(hud(page)).toHaveText(`1 / ${PAGES}`);
    // at rest after loading, so nothing of the load is still moving the pane
    await expect(page.locator(".pages")).toHaveAttribute("data-settle-seq", /\d+/, { timeout: 10_000 });
  });

  test.afterEach(async ({ request }) => {
    await emptyTheLibrary(request);
    expect(await scores(request)).toEqual([]);
  });

  // The page turned to stays partly on screen, so the wheel must end the turn.
  test("a wheel moves the indicator with it while the page turned to is still partly in view", async ({
    page,
    request,
  }) => {
    await turnHeldBack(page);
    const to = await sliverOffset(page);
    const box = await page.locator(".pages").boundingBox();
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    await page.mouse.wheel(0, to);
    await paneComesToRest(page);
    await expectSliverOfPageTwo(page);

    await expect(hud(page)).toHaveText(`1 / ${PAGES}`);
    await expect.poll(() => storedPage(request, score.id), { timeout: 10_000 }).toBe(1);
  });

  // A scrollbar jump is one scroll event and nothing else, so the pane going
  // quiet elsewhere ends the turn.
  test("a scrollbar jump past the page turned to moves the indicator once the pane is quiet", async ({
    page,
    request,
  }) => {
    await turnHeldBack(page);
    const four = await pageTop(page, 4);
    await page.evaluate((to) => (document.querySelector(".pages").scrollTop = to), four.top);
    await expect.poll(async () => (await paneState(page)).ratios[2]).toBe(0);

    await expect(hud(page)).toHaveText(`4 / ${PAGES}`);
    await expect.poll(() => storedPage(request, score.id), { timeout: 10_000 }).toBe(4);
  });

  // Short of the page turned to: quiet anywhere unasked ends the turn.
  test("a scrollbar jump that leaves the page turned to partly in view still moves the indicator", async ({
    page,
    request,
  }) => {
    await turnHeldBack(page);
    const to = await sliverOffset(page);
    await page.evaluate((offset) => (document.querySelector(".pages").scrollTop = offset), to);
    await paneComesToRest(page);
    await expectSliverOfPageTwo(page);

    await expect(hud(page)).toHaveText(`1 / ${PAGES}`);
    await expect.poll(() => storedPage(request, score.id), { timeout: 10_000 }).toBe(1);
  });

  test.describe("on a touch screen", () => {
    test.use({ hasTouch: true });

    // The finger stays down, still moving a little, past the 200ms of quiet
    // that would end the turn; the indicator must follow before it lifts.
    test("a finger dragging the pane moves the indicator while it is still down", async ({ page }) => {
      await turnHeldBack(page);
      await page.evaluate(() => {
        const span = document.querySelector(".hud span");
        window.__hudAt = [];
        new MutationObserver(() =>
          window.__hudAt.push({ t: performance.now(), text: span.textContent.trim() }),
        ).observe(span, { childList: true, characterData: true, subtree: true });
      });
      const to = await sliverOffset(page);
      const box = await page.locator(".pages").boundingBox();
      const x = box.x + box.width / 2;
      const y0 = box.y + box.height * 0.8;
      const cdp = await page.context().newCDPSession(page);
      const touch = (type, y) =>
        cdp.send("Input.dispatchTouchEvent", { type, touchPoints: y === null ? [] : [{ x, y }] });
      await touch("touchStart", y0);
      const steps = 30;
      for (let i = 1; i <= steps; i += 1) await touch("touchMove", y0 - (to * i) / steps);
      // held: a resting hand, two pixels either way
      let y = y0 - to;
      for (let i = 0; i < 20; i += 1) {
        y += i % 2 ? 2 : -2;
        await touch("touchMove", y);
        await page.waitForTimeout(20);
      }
      const heldUntil = await page.evaluate(() => performance.now());
      await touch("touchEnd", null);
      await paneComesToRest(page);
      await expectSliverOfPageTwo(page);

      await expect(hud(page)).toHaveText(`1 / ${PAGES}`);
      const followed = await page.evaluate(() => window.__hudAt.find((e) => e.text.startsWith("1 /"))?.t ?? null);
      expect(followed, "the indicator moved to page one").not.toBeNull();
      expect(followed, "and did so while the finger was still on the pane").toBeLessThan(heldUntil);
    });

    // The second tap rests two frames before lifting: long enough for a
    // takeover reading to pull the indicator back.
    test("two gig-mode taps on the right turn two pages", async ({ page }) => {
      await page.evaluate(() => {
        Element.prototype.requestFullscreen = () => Promise.reject(new Error("denied"));
      });
      const pane = page.locator(".pages");
      const settled = await pane.getAttribute("data-settle-seq");
      await page.keyboard.press("f");
      await expect(page.getByTitle("Leave Perform (Esc)")).toBeVisible();
      await expect
        .poll(async () => Number((await pane.getAttribute("data-settle-seq")) ?? -1))
        .toBeGreaterThan(Number(settled ?? -1));
      // whole-page turns, which gig mode starts without
      const halfPage = page.getByTitle("Half-page turns");
      await halfPage.click();
      await expect(halfPage).not.toHaveClass(/\bon\b/);

      await page.evaluate(() => {
        Element.prototype.scrollIntoView = function () {};
      });
      const box = await pane.boundingBox();
      const x = box.x + box.width * (5 / 6);
      const y = box.y + box.height / 2;
      const cdp = await page.context().newCDPSession(page);
      const tap = async () => {
        await cdp.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x, y }] });
        await page.evaluate(
          () => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))),
        );
        await cdp.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
      };
      await tap();
      await expect(hud(page)).toHaveText(`2 / ${PAGES}`);
      await tap();
      await expect(hud(page)).toHaveText(`3 / ${PAGES}`);
    });
  });
});
