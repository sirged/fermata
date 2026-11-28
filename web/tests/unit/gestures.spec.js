// The edges of the touch-gesture arithmetic (src/lib/gestures/recognize.js):
// swipes, taps and lift-off speed.
import { expect, test } from "@playwright/test";

import {
  EDGE_SCROLL_MAX,
  EDGE_SCROLL_ZONE,
  SWIPE_EDGE_GUARD,
  SWIPE_MIN_DISTANCE,
  SWIPE_MIN_VELOCITY,
  TAP_MAX_MOVE,
  TAP_MAX_TIME,
  atScreenEdge,
  edgeScrollStep,
  isTap,
  releaseVelocity,
  swipeDirection,
} from "../../src/lib/gestures/recognize.js";
import { onOutsidePress } from "../../src/lib/gestures/index.js";

// A straight stroke of `dx`, `dy` px over `ms`, sampled every 16 ms.
function stroke(dx, dy, ms, { x = 500, y = 400, t = 1000 } = {}) {
  const samples = [];
  const n = Math.max(1, Math.round(ms / 16));
  for (let i = 0; i <= n; i += 1) samples.push({ x: x + (dx * i) / n, y: y + (dy * i) / n, t: t + (ms * i) / n });
  return samples;
}

test("a quick horizontal stroke is a swipe, named for the way the finger went", () => {
  expect(swipeDirection(stroke(-200, 10, 120))).toBe("left");
  expect(swipeDirection(stroke(200, -10, 120))).toBe("right");
});

test("the same distance covered slowly is not a swipe, and neither is a short flick", () => {
  // 200 px over 1.2 s is under 0.2 px/ms
  expect(swipeDirection(stroke(-200, 0, 1200))).toBeNull();
  expect(swipeDirection(stroke(-(SWIPE_MIN_DISTANCE - 1), 0, 40))).toBeNull();
  expect(swipeDirection(stroke(-SWIPE_MIN_DISTANCE, 0, 40))).toBe("left");
});

test("a stroke steeper than about thirty degrees is a scroll, not a swipe", () => {
  expect(swipeDirection(stroke(-200, 110, 120))).toBe("left");
  expect(swipeDirection(stroke(-200, 130, 120))).toBeNull();
  expect(swipeDirection(stroke(-20, 300, 120))).toBeNull();
});

test("no swipe while the page is pinch-zoomed in, however fast", () => {
  expect(swipeDirection(stroke(-300, 0, 80), { zoomed: true })).toBeNull();
});

test("the speed that counts is the speed at the lift", () => {
  // fast, then held still for a quarter second before lifting
  const rested = stroke(-200, 0, 100);
  const last = rested[rested.length - 1];
  rested.push({ ...last, t: last.t + 250 });
  expect(swipeDirection(rested)).toBeNull();

  // a slow start that ends in a flick is a swipe
  const slowThenFast = stroke(-40, 0, 600);
  const end = slowThenFast[slowThenFast.length - 1];
  for (const s of stroke(-160, 0, 96, { x: end.x, y: end.y, t: end.t }).slice(1)) slowThenFast.push(s);
  expect(swipeDirection(slowThenFast)).toBe("left");

  // out and back: still moving fast, but the other way
  const outAndBack = stroke(-300, 0, 150);
  const turn = outAndBack[outAndBack.length - 1];
  for (const s of stroke(150, 0, 96, { x: turn.x, y: turn.y, t: turn.t }).slice(1)) outAndBack.push(s);
  expect(releaseVelocity(outAndBack)).toBeGreaterThan(SWIPE_MIN_VELOCITY);
  expect(swipeDirection(outAndBack)).toBeNull();
});

test("release velocity is measured over the last hundred milliseconds", () => {
  const samples = [
    { x: 0, y: 0, t: 0 },
    { x: 10, y: 0, t: 500 },
    { x: 40, y: 0, t: 550 },
    { x: 70, y: 0, t: 600 },
  ];
  expect(releaseVelocity(samples)).toBeCloseTo(60 / 100);
  expect(releaseVelocity([{ x: 5, y: 0, t: 10 }])).toBe(0);
  expect(SWIPE_MIN_VELOCITY).toBeLessThan(60 / 100);
});

test("a tap stays put and lifts soon, and a finger that strayed is not one even back home", () => {
  const down = { x: 100, y: 100, t: 0 };
  expect(isTap(down, { x: 100 + TAP_MAX_MOVE, y: 100, t: TAP_MAX_TIME })).toBe(true);
  expect(isTap(down, { x: 100 + TAP_MAX_MOVE + 1, y: 100, t: 50 })).toBe(false);
  expect(isTap(down, { x: 100, y: 100, t: TAP_MAX_TIME + 1 })).toBe(false);
  expect(isTap(down, { x: 100, y: 100, t: 50 }, true)).toBe(false);
});

test("a press within twenty pixels of either side of the screen is at its edge", () => {
  expect(SWIPE_EDGE_GUARD).toBe(20);
  expect(atScreenEdge(19, 1024)).toBe(true);
  expect(atScreenEdge(20, 1024)).toBe(false);
  expect(atScreenEdge(1004, 1024)).toBe(false);
  expect(atScreenEdge(1005, 1024)).toBe(true);
});

test("near an edge a selection scrolls toward it, faster the closer, and not at all in between", () => {
  // an area from 100 to 600
  expect(edgeScrollStep(350, 100, 600)).toBe(0);
  expect(edgeScrollStep(100 + EDGE_SCROLL_ZONE, 100, 600)).toBe(0);
  expect(edgeScrollStep(600 - EDGE_SCROLL_ZONE / 2, 100, 600)).toBe(EDGE_SCROLL_MAX / 2);
  expect(edgeScrollStep(599, 100, 600)).toBeGreaterThan(EDGE_SCROLL_MAX / 2);
  expect(edgeScrollStep(101, 100, 600)).toBeLessThan(-EDGE_SCROLL_MAX / 2);
  // past the edge, at the most
  expect(edgeScrollStep(700, 100, 600)).toBe(EDGE_SCROLL_MAX);
  expect(edgeScrollStep(0, 100, 600)).toBe(-EDGE_SCROLL_MAX);
});

test("a press outside the node and its exempt overlays puts it away, until undone", () => {
  const listeners = new Map();
  const doc = {
    addEventListener: (type, fn) => listeners.set(type, fn),
    removeEventListener: (type, fn) => listeners.get(type) === fn && listeners.delete(type),
  };
  const el = (name) => ({ name, closest: (sel) => (sel === ".mark" && name === "mark" ? {} : null) });
  const popover = { contains: (t) => t?.name === "inside" };
  const pressed = [];
  const undo = onOutsidePress(() => popover, (e) => pressed.push(e.target.name), ".mark", doc);
  for (const name of ["inside", "mark", "page"]) listeners.get("pointerdown")({ target: el(name) });
  expect(pressed).toEqual(["page"]);
  undo();
  expect(listeners.has("pointerdown")).toBe(false);
});
