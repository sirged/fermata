// Swiping pages on a touch tablet. Swipes are dispatched pointer events, so
// their speed is exact; scrolling and pinching use the browser's own touch input.
import { expect, test } from "@playwright/test";

import { emptyTheLibrary, refuseUnlessThrowaway } from "./support/library.js";
import { pdfCanvases, pdfHud as hud, uploadPdf } from "./support/pdf.js";
import { dispatchPointers, realTouch, stroke } from "./support/pointers.js";

const OWN_NAME = "swipe-fixture.pdf";
const PAGES = 6;

const pane = (page) => page.locator(".pages");
const onPane = (page, steps, options = {}) => dispatchPointers(page, steps, { inside: ".pages", ...options });

// The middle of the pane, and points either side of it a swipe runs between.
async function middle(page) {
  const box = await pane(page).boundingBox();
  return { x: box.x + box.width / 2, y: box.y + box.height / 2 };
}
const leftward = (c) => [{ x: c.x + 150, y: c.y }, { x: c.x - 150, y: c.y }];
const rightward = (c) => [{ x: c.x - 150, y: c.y }, { x: c.x + 150, y: c.y }];

// About 2.3 px/ms; a turn wants 0.3. The slow drag below is under 0.2.
const FAST_MS = 130;
const SLOW_MS = 1600;

const zoomScale = (page) => page.evaluate(() => window.visualViewport.scale);

async function open(page, score, spread) {
  await page.addInitScript((mode) => localStorage.setItem("fermata.pdfSpreadMode", mode), spread);
  await page.goto(`/#/score/${score.id}`);
  await expect(pdfCanvases(page)).toHaveCount(PAGES, { timeout: 30_000 });
  await expect(hud(page)).toHaveText(spread === "on" ? `1-2 / ${PAGES}` : `1 / ${PAGES}`);
  await expect(pane(page)).toHaveAttribute("data-settle-seq", /\d+/, { timeout: 10_000 });
}

test.use({ hasTouch: true, viewport: { width: 1024, height: 768 } });

test.describe("swiping the PDF pane", () => {
  let score;

  test.beforeEach(async ({ request }) => {
    await refuseUnlessThrowaway(request);
    score = await uploadPdf(request, OWN_NAME, PAGES, { width: 400, height: 520 });
  });

  test.afterEach(async ({ request }) => {
    await emptyTheLibrary(request);
  });

  test("a swipe to the left turns to the next page, and one to the right turns back", async ({ page }) => {
    await open(page, score, "off");
    expect(await pane(page).evaluate((el) => getComputedStyle(el).touchAction)).toBe("pan-y pinch-zoom");
    const c = await middle(page);
    await onPane(page, stroke(...leftward(c), FAST_MS));
    await expect(hud(page)).toHaveText(`2 / ${PAGES}`);
    await onPane(page, stroke(...leftward(c), FAST_MS));
    await expect(hud(page)).toHaveText(`3 / ${PAGES}`);
    await onPane(page, stroke(...rightward(c), FAST_MS));
    await expect(hud(page)).toHaveText(`2 / ${PAGES}`);
  });

  test("a swipe from a side of the screen or from a control on the pane turns nothing, and a pen swipes as a finger does", async ({
    page,
  }) => {
    await open(page, score, "off");
    const c = await middle(page);
    await onPane(page, stroke(...leftward(c), FAST_MS));
    await expect(hud(page)).toHaveText(`2 / ${PAGES}`);
    const width = page.viewportSize().width;
    // Inward from either edge, where system gestures live: back once from the
    // left, on twice from the right, so neither side hides a turn.
    await onPane(page, stroke({ x: 10, y: c.y }, { x: 310, y: c.y }, FAST_MS));
    await onPane(page, stroke({ x: width - 10, y: c.y }, { x: width - 310, y: c.y }, FAST_MS));
    await onPane(page, stroke({ x: width - 10, y: c.y }, { x: width - 310, y: c.y }, FAST_MS));

    // something drawn over the page that keeps its own presses
    const [from, to] = leftward(c);
    await page.evaluate(({ x, y }) => {
      const mark = document.createElement("div");
      mark.className = "stand-in";
      mark.dataset.gestureIgnore = "";
      Object.assign(mark.style, { position: "fixed", left: `${x - 20}px`, top: `${y - 20}px`, width: "40px", height: "40px" });
      mark.append(document.createElement("span"));
      mark.firstChild.style.cssText = "display:block;width:100%;height:100%";
      document.querySelector(".pages").append(mark);
    }, from);
    await onPane(page, stroke(from, to, FAST_MS));
    await page.locator(".stand-in").evaluate((el) => el.remove());

    await onPane(page, stroke(...leftward(c), FAST_MS), { pointerType: "pen" });
    await expect(hud(page)).toHaveText(`3 / ${PAGES}`);
  });

  test("while zoomed in, a finger dragged sideways pans the page instead of turning it", async ({ page }) => {
    await open(page, score, "off");
    const touch = await realTouch(page);
    await touch.zoom(2);
    await expect.poll(() => zoomScale(page)).toBe(2);
    await expect.poll(() => pane(page).evaluate((el) => getComputedStyle(el).touchAction)).toBe("manipulation");
    const offsetLeft = () => page.evaluate(() => window.visualViewport.offsetLeft);
    const before = await offsetLeft();
    // right to left inside the zoomed view, which is 512 by 384 at this size
    await touch.drag({ x: 400, y: 250 }, { x: 100, y: 250 }, { steps: 20 });
    await expect.poll(offsetLeft).toBeGreaterThan(before + 100);
    await expect(hud(page)).toHaveText(`1 / ${PAGES}`);
    await touch.zoom(1);
    await expect.poll(() => pane(page).evaluate((el) => getComputedStyle(el).touchAction)).toBe("pan-y pinch-zoom");
  });

  test("with two pages showing, a swipe turns the spread the way the keys do", async ({ page }) => {
    await open(page, score, "on");
    const c = await middle(page);
    await onPane(page, stroke(...leftward(c), FAST_MS));
    await expect(hud(page)).toHaveText(`2-3 / ${PAGES}`);
    await onPane(page, stroke(...rightward(c), FAST_MS));
    await expect(hud(page)).toHaveText(`1-2 / ${PAGES}`);
  });

  test("a slow drag turns nothing, and while zoomed in no drag turns", async ({ page }) => {
    await open(page, score, "off");
    const c = await middle(page);
    await onPane(page, stroke(...leftward(c), SLOW_MS, { moves: 32 }));
    // a fast swipe after it is the barrier: it turns exactly one page
    const touch = await realTouch(page);
    await touch.zoom(2);
    await expect.poll(() => zoomScale(page)).toBe(2);
    await onPane(page, stroke(...leftward(c), SLOW_MS, { moves: 32 }));
    await onPane(page, stroke(...leftward(c), FAST_MS));
    await touch.zoom(1);
    await expect.poll(() => zoomScale(page)).toBe(1);
    await onPane(page, stroke(...leftward(c), FAST_MS));
    await expect(hud(page)).toHaveText(`2 / ${PAGES}`);
  });

  test("a vertical drag turns nothing, and the pane still scrolls under a finger", async ({ page }) => {
    await open(page, score, "off");
    const c = await middle(page);
    // fast, and long enough sideways to be a swipe were it not so steep
    await onPane(page, stroke({ x: c.x, y: c.y + 150 }, { x: c.x - 20, y: c.y - 150 }, FAST_MS));
    await onPane(page, stroke({ x: c.x + 60, y: c.y + 150 }, { x: c.x - 60, y: c.y - 150 }, FAST_MS));
    // A swipe as the barrier, before anything scrolls by hand: a hand on the
    // pane would stop a wrong turn part-way and could leave it on page one.
    await onPane(page, stroke(...leftward(c), FAST_MS));
    await expect(hud(page)).toHaveText(`2 / ${PAGES}`);

    // the browser's own scroll, which the pane's touch-action leaves to it
    await expect(pane(page)).toHaveAttribute("data-settle-seq", /\d+/, { timeout: 10_000 });
    const before = await pane(page).evaluate((el) => el.scrollTop);
    const touch = await realTouch(page);
    await touch.drag({ x: c.x, y: c.y + 150 }, { x: c.x, y: c.y - 150 });
    await expect.poll(() => pane(page).evaluate((el) => el.scrollTop)).toBeGreaterThan(before + 100);
  });

  test("a pinch zooms the page and turns nothing, nor does a two-finger swipe", async ({ page }) => {
    await open(page, score, "off");
    const c = await middle(page);
    const touch = await realTouch(page);
    await touch.pinch(c, 40, 360);
    await expect.poll(() => zoomScale(page)).toBeGreaterThan(1.5);
    await expect(hud(page)).toHaveText(`1 / ${PAGES}`);
    await touch.zoom(1);
    await expect.poll(() => zoomScale(page)).toBe(1);

    // a second finger down for the whole swipe of the first
    const [from, to] = leftward(c);
    const steps = stroke(from, to, FAST_MS);
    steps.splice(1, 0, { type: "down", id: 2, x: from.x, y: from.y + 80 });
    steps.push({ type: "up", id: 2, x: to.x, y: to.y + 80 });
    await onPane(page, steps);
    // and a second finger that comes down part-way through
    const late = stroke(from, to, FAST_MS);
    late.splice(4, 0, { type: "down", id: 2, x: c.x, y: c.y + 80 });
    late.push({ type: "up", id: 2 });
    await onPane(page, late);
    await onPane(page, stroke(...leftward(c), FAST_MS));
    await expect(hud(page)).toHaveText(`2 / ${PAGES}`);
  });

  test("a mouse drag turns nothing, and a gig-mode click still turns by its third", async ({ page }) => {
    await open(page, score, "off");
    const c = await middle(page);
    const [from, to] = leftward(c);
    await page.mouse.move(from.x, from.y);
    await page.mouse.down();
    await page.mouse.move(to.x, to.y, { steps: 4 });
    await page.mouse.up();
    // the same stroke as a mouse's pointer events, at a finger's speed
    await onPane(page, stroke(from, to, FAST_MS), { pointerType: "mouse" });

    await page.evaluate(() => {
      Element.prototype.requestFullscreen = () => Promise.reject(new Error("denied"));
    });
    await page.keyboard.press("f");
    await expect(page.getByTitle("Leave Perform (Esc)")).toBeVisible();
    // whole-page turns, which gig mode starts without
    const halfPage = page.getByTitle("Half-page turns");
    await halfPage.click();
    await expect(halfPage).not.toHaveClass(/\bon\b/);
    await expect(hud(page)).toHaveText(`1 / ${PAGES}`);
    const box = await pane(page).boundingBox();
    await page.mouse.click(box.x + box.width * (5 / 6), box.y + box.height / 2);
    await expect(hud(page)).toHaveText(`2 / ${PAGES}`);

    // a finger that strays and comes back to where it went down is no tap
    const right = { x: box.x + box.width * (5 / 6), y: box.y + box.height / 2 };
    await onPane(page, [
      { type: "down", ...right },
      { type: "move", x: right.x, y: right.y - 30, wait: 40 },
      { type: "move", ...right, wait: 40 },
      { type: "up", ...right, wait: 40 },
    ]);
    await onPane(page, [{ type: "down", ...right }, { type: "up", ...right, wait: 40 }]);
    await expect(hud(page)).toHaveText(`3 / ${PAGES}`);
  });
});
