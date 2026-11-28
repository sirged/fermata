// Choosing a loop by touch on "/#/demo" on a landscape tablet, against the
// renderer's own mouse drag (data-loop-start-tick, -end-tick).
import { expect, test } from "@playwright/test";

import { CLEAN_CONFIDENCE, stubScoreApi, transcriptionResponse } from "./fixtures/transcription-warnings.js";
import { buildMultiPagePdf } from "./support/files.js";
import { playButton, scoreHost } from "./support/score.js";
import { dispatchPointers, realTouch, stroke } from "./support/pointers.js";
import { EDGE_SCROLL_ZONE } from "../../src/lib/gestures/recognize.js";
import { folioTab } from "./support/folio.js";

test.use({ hasTouch: true, viewport: { width: 1024, height: 768 } });

const scroller = (page) => page.locator(".score-scroll");
const hint = (page) => page.locator(".loop-arming-hint");
const onScore = (page, steps, options = {}) => dispatchPointers(page, steps, { inside: ".score-scroll", ...options });

// Long enough past the 500 ms a long press takes, on a loaded runner too.
const HOLD = 700;

async function openDemo(page) {
  await page.goto("/#/demo");
  await expect(playButton(page)).toBeEnabled({ timeout: 15_000 });
  await expect(scoreHost(page)).toHaveAttribute("data-score-render-ok", "true");
}

// A fresh copy of the sample, with no loop and nothing armed.
async function reopen(page) {
  await page.reload();
  await expect(playButton(page)).toBeEnabled({ timeout: 15_000 });
  await expect(scoreHost(page)).toHaveAttribute("data-score-render-ok", "true");
}

// The bar cursor lands on a bar a frame after render, possibly after play
// enables; read before that, it marks no bar.
async function cursorBarRect(page) {
  const read = () =>
    page.evaluate(() => {
      const r = document.querySelector(".at-cursor-bar").getBoundingClientRect();
      return { x: r.x, y: r.y, w: r.width, h: r.height };
    });
  await expect.poll(async () => (await read()).h).toBeGreaterThan(1);
  return read();
}

// Points on the tablature of bars one, two and three: `bar(n, f)` is a
// fraction f of the way along bar n.
async function beats(page) {
  await expect(scoreHost(page)).toHaveAttribute("data-cursor-bar", "0");
  const first = await cursorBarRect(page);
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("ArrowDown");
  await expect(scoreHost(page)).toHaveAttribute("data-cursor-bar", "2");
  await expect.poll(async () => (await cursorBarRect(page)).y).toBeGreaterThan(first.y + first.h);
  const third = await cursorBarRect(page);
  const at = (r, f) => ({ x: r.x + f * r.w, y: r.y + 0.7 * r.h });
  return (n, f) => (n === 1 ? at(first, f) : n === 2 ? at(first, 1 + f) : at(third, f));
}

const loopRange = (page) =>
  scoreHost(page).evaluate((h) => [h.dataset.loopStartTick ?? null, h.dataset.loopEndTick ?? null]);

// The loop the renderer's own mouse drag leaves between two points.
// `replacing` is the loop already set, which the new one has to differ from.
async function mouseLoop(page, from, to, { replacing = [null, null] } = {}) {
  await page.mouse.move(from.x, from.y);
  await page.mouse.down();
  await page.mouse.move(to.x, to.y, { steps: 8 });
  await page.mouse.up();
  await expect.poll(() => loopRange(page)).not.toEqual(replacing);
  return loopRange(page);
}

// The rectangles of the loop highlight the renderer draws.
const highlight = (page) =>
  page.evaluate(() =>
    [...document.querySelectorAll(".at-selection div")].map((d) => {
      const r = d.getBoundingClientRect();
      return [r.x, r.y, r.width, r.height].map(Math.round).join(",");
    }),
  );

async function expectArmed(page) {
  await expect(scroller(page)).toHaveAttribute("data-loop-arming", "true");
  await expect(hint(page)).toBeVisible();
  expect(await scroller(page).evaluate((el) => getComputedStyle(el).touchAction)).toBe("none");
}

async function expectNotArmed(page) {
  await expect(scroller(page)).not.toHaveAttribute("data-loop-arming");
  await expect(hint(page)).toHaveCount(0);
}

test("a long press and a drag over the beats loops what a mouse drag over them loops", async ({ page }) => {
  await openDemo(page);
  const at = await beats(page);
  const byMouse = await mouseLoop(page, at(1, 0.4), at(2, 0.35));
  expect(Number(byMouse[1])).toBeGreaterThan(Number(byMouse[0]));

  await reopen(page);
  expect(await loopRange(page)).toEqual([null, null]);
  await onScore(page, [{ type: "down", ...at(1, 0.4) }, { type: "wait", wait: HOLD }]);
  await expectArmed(page);
  await onScore(page, stroke(at(1, 0.4), at(2, 0.35), 200).slice(1));
  await expect.poll(() => loopRange(page)).toEqual(byMouse);
  await expectNotArmed(page);
});

test("a long press, a lift and a tap where the loop ends loops the same", async ({ page }) => {
  await openDemo(page);
  const at = await beats(page);
  const byMouse = await mouseLoop(page, at(1, 0.4), at(2, 0.7));

  await reopen(page);
  await onScore(page, [{ type: "down", ...at(1, 0.4) }, { type: "up", wait: HOLD }]);
  await expectArmed(page);
  await onScore(page, [
    { type: "down", id: 2, ...at(2, 0.7) },
    { type: "up", id: 2, wait: 50 },
  ]);
  await expect.poll(() => loopRange(page)).toEqual(byMouse);
  await expectNotArmed(page);
});

// A 40 px box at `p` that keeps its presses; `as` is "ignore", "dialog" or
// null, and `onPage` puts it outside the score.
async function standIn(page, p, { inner = "span", as = "ignore", onPage = false } = {}) {
  await page.evaluate(
    ({ x, y, inner, as, onPage }) => {
      const scroller = document.querySelector(".score-scroll");
      const r = onPage ? { left: 0, top: 0 } : scroller.getBoundingClientRect();
      const box = document.createElement("div");
      box.className = "stand-in";
      if (as === "ignore") box.dataset.gestureIgnore = "";
      if (as === "dialog") box.setAttribute("role", "dialog");
      Object.assign(box.style, {
        position: onPage ? "fixed" : "absolute",
        zIndex: "5",
        left: `${x - r.left + (onPage ? 0 : scroller.scrollLeft) - 20}px`,
        top: `${y - r.top + (onPage ? 0 : scroller.scrollTop) - 20}px`,
        width: "40px",
        height: "40px",
      });
      const child = document.createElement(inner);
      child.style.cssText = "display:block;width:100%;height:100%;padding:0";
      box.append(child);
      box.addEventListener("pointerdown", () => (window.__standInPresses = (window.__standInPresses ?? 0) + 1));
      box.addEventListener("mousedown", () => (window.__standInMouse = (window.__standInMouse ?? 0) + 1));
      box.addEventListener("keydown", (e) => {
        if (e.key === "Escape") window.__standInEscapes = (window.__standInEscapes ?? 0) + 1;
      });
      (onPage ? document.body : scroller).append(box);
    },
    { ...p, inner, as, onPage },
  );
}
const removeStandIns = (page) => page.evaluate(() => document.querySelectorAll(".stand-in").forEach((el) => el.remove()));

test("a long press on a control or an overlay over the staff arms nothing", async ({ page }) => {
  await openDemo(page);
  const at = await beats(page);
  await standIn(page, at(1, 0.4));
  await standIn(page, at(1, 0.75), { inner: "button", as: null });
  for (const p of [at(1, 0.4), at(1, 0.75)]) {
    await onScore(page, [{ type: "down", ...p }, { type: "up", wait: HOLD }]);
    await expect(scroller(page)).not.toHaveAttribute("data-loop-arming");
  }
  expect(await page.evaluate(() => window.__standInPresses)).toBe(2);
  await onScore(page, [{ type: "down", ...at(2, 0.35) }, { type: "up", wait: HOLD }]);
  await expectArmed(page);
});

test("while armed, a tap on an overlay over the staff neither ends the loop nor calls it off", async ({ page }) => {
  await openDemo(page);
  const at = await beats(page);
  const byMouse = await mouseLoop(page, at(1, 0.4), at(2, 0.35));

  await reopen(page);
  await standIn(page, at(2, 0.35));
  await onScore(page, [{ type: "down", ...at(1, 0.4) }, { type: "up", wait: HOLD }]);
  await expectArmed(page);
  await onScore(page, [{ type: "down", id: 2, ...at(2, 0.35) }, { type: "up", id: 2, wait: 50 }]);
  expect(await page.evaluate(() => window.__standInPresses)).toBe(1);
  await expectArmed(page);
  expect(await loopRange(page)).toEqual([null, null]);
  // its own mouse events reach it too
  await page.locator(".stand-in span").dispatchEvent("mousedown", { button: 0 });
  expect(await page.evaluate(() => window.__standInMouse)).toBe(1);
  // and a dialog on the page outside the score is no press outside it
  const toolbar = await page.locator(".toolbar").boundingBox();
  const aside = { x: toolbar.x + 40, y: toolbar.y + toolbar.height / 2 };
  await standIn(page, aside, { inner: "button", as: "dialog", onPage: true });
  await dispatchPointers(page, [{ type: "down", id: 3, ...aside }, { type: "up", id: 3, wait: 50 }]);
  expect(await page.evaluate(() => window.__standInPresses)).toBe(2);
  await expectArmed(page);
  await removeStandIns(page);
  await onScore(page, [{ type: "down", id: 2, ...at(2, 0.35) }, { type: "up", id: 2, wait: 50 }]);
  await expect.poll(() => loopRange(page)).toEqual(byMouse);
});

test("while armed, Escape with focus in a dialog or an overlay over the staff is theirs", async ({ page }) => {
  await openDemo(page);
  const at = await beats(page);
  await standIn(page, at(2, 0.35), { inner: "button", as: "dialog" });
  await standIn(page, at(2, 0.7), { inner: "button", as: "ignore" });
  await onScore(page, [{ type: "down", ...at(1, 0.4) }, { type: "up", wait: HOLD }]);
  await expectArmed(page);
  for (const [i, box] of [0, 1].entries()) {
    await page.locator(".stand-in button").nth(box).focus();
    await page.keyboard.press("Escape");
    await expect.poll(() => page.evaluate(() => window.__standInEscapes)).toBe(i + 1);
    await expectArmed(page);
  }
  await page.locator(".stand-in button").nth(1).blur();
  await page.keyboard.press("Escape");
  await expectNotArmed(page);
});

test("a finger that lifts away from the score still ends the loop it was running", async ({ page }) => {
  await openDemo(page);
  const at = await beats(page);
  const byMouse = await mouseLoop(page, at(1, 0.4), at(2, 0.35));

  await reopen(page);
  await onScore(page, [{ type: "down", ...at(1, 0.4) }, { type: "up", wait: HOLD }]);
  await expectArmed(page);
  // the capture lost on the way, as when the staff redraws under the finger,
  // and the finger lifting over the hint
  await onScore(page, [
    { type: "down", id: 2, ...at(2, 0.35) },
    { type: "up", id: 2, wait: 50, target: ".loop-arming-hint" },
  ]);
  await expect.poll(() => loopRange(page)).toEqual(byMouse);
  await expectNotArmed(page);
});

test("a press held on the last beat while armed finishes the loop rather than starting another", async ({ page }) => {
  await openDemo(page);
  const at = await beats(page);
  const byMouse = await mouseLoop(page, at(1, 0.4), at(2, 0.7));

  await reopen(page);
  await onScore(page, [{ type: "down", ...at(1, 0.4) }, { type: "up", wait: HOLD }]);
  await expectArmed(page);
  await onScore(page, [
    { type: "down", id: 2, ...at(2, 0.7) },
    { type: "up", id: 2, wait: HOLD },
  ]);
  await expect.poll(() => loopRange(page)).toEqual(byMouse);
  await expectNotArmed(page);
});

test("after a touch loop the arrow keys step on from the loop's start", async ({ page }) => {
  await openDemo(page);
  const at = await beats(page);
  await reopen(page);
  await onScore(page, stroke(at(1, 0.4), at(2, 0.35), 200, { hold: HOLD }));
  await expect.poll(() => loopRange(page)).not.toEqual([null, null]);
  const [start] = await loopRange(page);

  // Walk the cursor onto the loop's start and two beats past it, so the
  // start is a place the cursor has already been.
  await reopen(page);
  const cursor = () => scoreHost(page).getAttribute("data-cursor-tick");
  for (let i = 0; i < 16 && (await cursor()) !== start; i += 1) {
    const was = await cursor();
    await page.keyboard.press("ArrowRight");
    await expect.poll(cursor).not.toBe(was);
  }
  expect(await cursor()).toBe(start);
  await page.keyboard.press("ArrowRight");
  await expect.poll(cursor).not.toBe(start);
  const next = await cursor();
  await page.keyboard.press("ArrowRight");
  await expect.poll(cursor).not.toBe(next);

  await onScore(page, stroke(at(1, 0.4), at(2, 0.35), 200, { hold: HOLD }));
  await expect.poll(() => loopRange(page)).not.toEqual([null, null]);
  await expect(scoreHost(page)).toHaveAttribute("data-cursor-tick", start);
  await page.keyboard.press("ArrowRight");
  await expect(scoreHost(page)).toHaveAttribute("data-cursor-tick", next);
});

test("a real mouse just after a touch loop sets its own, and a tap's made-up mouse events clear nothing", async ({
  page,
}) => {
  await openDemo(page);
  const at = await beats(page);
  const byMouse = await mouseLoop(page, at(1, 0.75), at(2, 0.7));
  const madeUpClick = (p) =>
    page.evaluate(({ x, y }) => {
      const under = document.elementFromPoint(x, y);
      for (const type of ["mousedown", "mouseup"]) {
        under.dispatchEvent(
          new MouseEvent(type, { bubbles: true, cancelable: true, clientX: x, clientY: y, button: 0, buttons: type === "mousedown" ? 1 : 0 }),
        );
      }
    }, p);

  await reopen(page);
  // the mouse events a touch browser can send after the finger lifts
  await onScore(page, stroke(at(1, 0.4), at(2, 0.35), 200, { hold: HOLD }));
  await madeUpClick(at(2, 0.35));
  await expect.poll(() => loopRange(page)).not.toEqual([null, null]);
  const byTouch = await loopRange(page);
  // and a real mouse 300 ms on, whose pointer event lifts the guard
  await page.waitForTimeout(300);
  await mouseLoop(page, at(1, 0.75), at(2, 0.7), { replacing: byTouch });
  expect(await loopRange(page)).toEqual(byMouse);

  // the same made-up click, once the guard has lapsed, is a click that clears
  // the loop: what the guard kept from happening
  await onScore(page, stroke(at(1, 0.4), at(2, 0.35), 200, { hold: HOLD }));
  await expect.poll(() => loopRange(page)).toEqual(byTouch);
  await page.waitForTimeout(1000);
  await madeUpClick(at(2, 0.35));
  await expect.poll(() => loopRange(page)).toEqual([null, null]);
});

test("in the side-by-side view, gig mode hiding the staff calls a selection off", async ({ page }) => {
  await stubScoreApi(page, transcriptionResponse({ warnings: [], confidence: CLEAN_CONFIDENCE }));
  await page.route("**/api/scores/1/file", (route) =>
    route.fulfill({ body: buildMultiPagePdf(2), contentType: "application/pdf" }),
  );
  await page.goto("/#/score/1");
  await expect(playButton(page)).toBeEnabled({ timeout: 15_000 });
  await expect(folioTab(page, "proof")).toHaveClass(/\bon\b/);
  await page.evaluate(() => {
    Element.prototype.requestFullscreen = () => Promise.reject(new Error("denied"));
  });
  const bar = await cursorBarRect(page);
  await onScore(page, [
    { type: "down", x: bar.x + 0.4 * bar.w, y: bar.y + 0.7 * bar.h },
    { type: "up", wait: HOLD },
  ]);
  await expectArmed(page);
  await page.keyboard.press("f");
  // the PDF pane's own, the pane gig mode shows
  const exitGig = page.locator(".hud").getByTitle("Leave Perform (Esc)");
  await expect(exitGig).toBeVisible();
  await expectNotArmed(page);
  // so Escape is gig mode's again
  await page.keyboard.press("Escape");
  await expect(exitGig).toHaveCount(0);
});

test.describe("on a short screen", () => {
  // At this height the sample's next system just shows above the fold and its
  // last bar sits below it.
  test.use({ viewport: { width: 1024, height: 640 } });

  test("a selection held at the bottom edge scrolls the score on, to bars that were off screen", async ({ page }) => {
    await openDemo(page);
    const bar = await cursorBarRect(page);
    const a = { x: bar.x + 0.4 * bar.w, y: bar.y + 0.7 * bar.h };
    const box = await scroller(page).boundingBox();
    const bottom = box.y + box.height;
    const x = box.x + box.width * 0.3;
    // The next system's top, found from the cursor rather than a fixed offset,
    // which would move with the chrome's height.
    await page.keyboard.press("ArrowDown");
    await page.keyboard.press("ArrowDown");
    await expect(scoreHost(page)).toHaveAttribute("data-cursor-bar", "2");
    // The cursor is drawn a moment after the attribute moves (as in beats()).
    await expect.poll(async () => (await cursorBarRect(page)).y).toBeGreaterThan(bar.y + bar.h);
    const nextTop = (await cursorBarRect(page)).y + (await scroller(page).evaluate((el) => el.scrollTop));
    await reopen(page);
    // Inside that bar, and clear of the band along the edge that scrolls -
    // but only just: a finger stopping well short of the edge proves nothing.
    const shortOfEdge = Math.min(nextTop + 10, bottom - 52);
    expect(shortOfEdge, "the next system shows above the edge's scrolling band").toBeGreaterThan(nextTop);
    expect(bottom - shortOfEdge, "the finger stops just short of the edge").toBeLessThanOrEqual(60);

    // stopped just short of the edge, the score stays put
    await onScore(page, [...stroke(a, { x, y: shortOfEdge }, 200, { hold: HOLD }).slice(0, -1), { type: "wait", wait: 600 }]);
    await onScore(page, [{ type: "up" }]);
    await expect.poll(() => loopRange(page)).not.toEqual([null, null]);
    const short = await loopRange(page);
    expect(await scroller(page).evaluate((el) => el.scrollTop)).toBe(0);

    await reopen(page);
    await onScore(page, [...stroke(a, { x, y: bottom - 8 }, 200, { hold: HOLD }).slice(0, -1), { type: "wait", wait: 1500 }]);
    await onScore(page, [{ type: "up" }]);
    await expect.poll(() => loopRange(page)).not.toEqual([null, null]);
    expect(await scroller(page).evaluate((el) => el.scrollTop)).toBeGreaterThan(0);
    const [, end] = await loopRange(page);
    expect(Number(end)).toBeGreaterThan(Number(short[1]));
  });
});

test.describe("without touch", () => {
  test.use({ hasTouch: false });

  test("the score's drawn text can still be selected", async ({ page }) => {
    await openDemo(page);
    expect(await scroller(page).evaluate((el) => getComputedStyle(el).userSelect)).not.toBe("none");
  });
});

test.describe("with the third system clear of the edge", () => {
  // Tall enough that the third-system point is outside the scroll band along
  // the staff's foot.
  test.use({ viewport: { width: 1024, height: 900 } });

  test("a real finger held and then dragged down the page loops across systems without scrolling", async ({
    page,
  }) => {
    await openDemo(page);
    const at = await beats(page);
    const byMouse = await mouseLoop(page, at(1, 0.4), at(3, 0.6));

    await reopen(page);
    const before = await scroller(page).evaluate((el) => el.scrollTop);
    const box = await scroller(page).boundingBox();
    expect(box.y + box.height - at(3, 0.6).y, "the finger stops clear of the edge").toBeGreaterThan(EDGE_SCROLL_ZONE);
    const touch = await realTouch(page);
    await touch.drag(at(1, 0.4), at(3, 0.6), { hold: HOLD });
    await expect.poll(() => loopRange(page)).toEqual(byMouse);
    expect(await scroller(page).evaluate((el) => el.scrollTop)).toBe(before);
    await expectNotArmed(page);
  });
});

test("drifting, a second finger, the browser taking the touch, or leaving call a long press off", async ({
  page,
}) => {
  await openDemo(page);
  const at = await beats(page);
  const a = at(1, 0.4);
  const variants = {
    drift: [{ type: "down", ...a }, { type: "move", x: a.x + 15, y: a.y, wait: 100 }],
    "second finger": [{ type: "down", ...a }, { type: "down", id: 2, ...at(2, 0.5), wait: 100 }],
    cancel: [{ type: "down", ...a }, { type: "cancel", wait: 100 }],
    leave: [{ type: "down", ...a }, { type: "leave", target: ".score-scroll", wait: 100 }],
  };
  for (const [name, steps] of Object.entries(variants)) {
    await onScore(page, [...steps, { type: "wait", wait: HOLD }]);
    await expect(scroller(page), name).not.toHaveAttribute("data-loop-arming");
    await onScore(page, [{ type: "up" }, { type: "up", id: 2 }]);
  }
  // within the drift allowed, the same press does arm
  await onScore(page, [{ type: "down", ...a }, { type: "move", x: a.x + 5, y: a.y + 3, wait: 100 }]);
  await onScore(page, [{ type: "wait", wait: HOLD }]);
  await expectArmed(page);
});

test("Escape or a press outside the score calls the selection off and leaves the loop as it was", async ({
  page,
}) => {
  await openDemo(page);
  const at = await beats(page);
  await onScore(page, stroke(at(1, 0.4), at(2, 0.35), 200, { hold: HOLD }));
  await expect.poll(() => loopRange(page)).not.toEqual([null, null]);
  const loop = await loopRange(page);
  const shown = await highlight(page);
  expect(shown.length).toBeGreaterThan(0);

  // a finger still down part-way through a new selection
  await onScore(page, [{ type: "down", ...at(1, 0.75) }, { type: "wait", wait: HOLD }]);
  await onScore(page, stroke(at(1, 0.75), at(2, 0.7), 150).slice(1, -1));
  await expectArmed(page);
  await expect.poll(() => highlight(page)).not.toEqual(shown);
  await page.keyboard.press("Escape");
  await expectNotArmed(page);
  await onScore(page, [{ type: "up" }]);
  expect(await loopRange(page)).toEqual(loop);
  expect(await highlight(page)).toEqual(shown);

  // the browser takes that finger, and the selection waits for the next touch
  await onScore(page, [{ type: "down", ...at(1, 0.75) }, { type: "wait", wait: HOLD }]);
  await onScore(page, stroke(at(1, 0.75), at(2, 0.7), 150).slice(1, -1));
  await onScore(page, [{ type: "cancel" }]);
  await expectArmed(page);
  const toolbar = await page.locator(".toolbar").boundingBox();
  await dispatchPointers(page, [
    { type: "down", id: 3, x: toolbar.x + 4, y: toolbar.y + 4 },
    { type: "up", id: 3, wait: 50 },
  ]);
  await expectNotArmed(page);
  expect(await loopRange(page)).toEqual(loop);
  expect(await highlight(page)).toEqual(shown);
});

test("in gig mode Escape calls the selection off and leaves gig mode on", async ({ page }) => {
  await openDemo(page);
  const windowed = await cursorBarRect(page);
  await page.evaluate(() => {
    Element.prototype.requestFullscreen = () => Promise.reject(new Error("denied"));
  });
  await page.keyboard.press("f");
  const exitGig = page.getByRole("button", { name: "Leave Perform" });
  await expect(exitGig).toBeVisible();
  // gig mode lays the staff out again, higher up without the toolbar
  await expect(scoreHost(page)).toHaveAttribute("data-score-preset", "stand");
  await expect.poll(async () => (await cursorBarRect(page)).y).toBeLessThan(windowed.y);
  const bar = await cursorBarRect(page);
  await onScore(page, [
    { type: "down", x: bar.x + 0.4 * bar.w, y: bar.y + 0.7 * bar.h },
    { type: "up", wait: HOLD },
  ]);
  await expectArmed(page);
  await page.keyboard.press("Escape");
  await expectNotArmed(page);
  await expect(exitGig).toBeVisible();
  // and the next Escape is gig mode's again
  await page.keyboard.press("Escape");
  await expect(exitGig).toHaveCount(0);
});

test("with nothing armed the score scrolls under a finger", async ({ page }) => {
  await openDemo(page);
  expect(await scroller(page).evaluate((el) => getComputedStyle(el).touchAction)).not.toBe("none");
  // and a held finger is not read as the start of a text selection
  expect(await scroller(page).evaluate((el) => getComputedStyle(el).userSelect)).toBe("none");
  const box = await scroller(page).boundingBox();
  const x = box.x + box.width / 2;
  const touch = await realTouch(page);
  await touch.drag({ x, y: box.y + box.height - 40 }, { x, y: box.y + box.height - 260 });
  await expect.poll(() => scroller(page).evaluate((el) => el.scrollTop)).toBeGreaterThan(50);
  await expectNotArmed(page);
});

test("a mouse held down over a beat arms nothing, and its drag loops as before", async ({ page }) => {
  await openDemo(page);
  const at = await beats(page);
  const quick = await mouseLoop(page, at(1, 0.4), at(2, 0.35));
  const later = await mouseLoop(page, at(1, 0.75), at(2, 0.7), { replacing: quick });

  await reopen(page);
  const a = at(1, 0.4);
  await page.mouse.move(a.x, a.y);
  await page.mouse.down();
  await page.waitForTimeout(HOLD);
  await expect(scroller(page)).not.toHaveAttribute("data-loop-arming");
  const b = at(2, 0.35);
  await page.mouse.move(b.x, b.y, { steps: 8 });
  await page.mouse.up();
  await expect.poll(() => loopRange(page)).toEqual(quick);
  await expectNotArmed(page);

  // a mouse arriving while a touch selection is armed takes over with its own
  await onScore(page, [{ type: "down", ...at(1, 0.4) }, { type: "up", wait: HOLD }]);
  await expectArmed(page);
  const c = at(1, 0.75);
  const d = at(2, 0.7);
  await page.mouse.move(c.x, c.y);
  await page.mouse.down();
  await page.mouse.move(d.x, d.y, { steps: 8 });
  await page.mouse.up();
  await expectNotArmed(page);
  await expect.poll(() => loopRange(page)).toEqual(later);
});
