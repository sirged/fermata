// Where a bar's crop is cut from its PDF page. A region is in unrotated page
// points (as PyMuPDF reads it), so the crop is cut unturned, then turned.
import { expect, test } from "@playwright/test";

import { createPageKeeper, cropPlan, markWithin } from "../../src/lib/pdf-crop.js";

// A portrait page, 600 by 800 points before any turn.
const VIEW = [0, 0, 600, 800];
// A bar's box on it: 120 points wide (132 with the barlines either side),
// 100 points tall.
const BAR = { page: 1, x0: 100, y0: 200, x1: 220, y1: 300 };

test("an unturned page is cut at the box, scaled to the width asked for", () => {
  const plan = cropPlan({ region: BAR, view: VIEW, rotate: 0, width: 264, ratio: 1 });
  // 6 points either side, for the barlines: 94 to 226 is 132 points, 264 px.
  expect(plan).toEqual({
    scale: 2,
    offsetX: -188,
    offsetY: -400,
    width: 264,
    height: 200,
    turn: 0,
    outWidth: 264,
    outHeight: 200,
  });
});

test("a page turned a quarter is cut unturned, then turned, so it reads as the page is shown", () => {
  const plan = cropPlan({ region: BAR, view: VIEW, rotate: 90, width: 300, ratio: 1 });
  // The box's own 100-point height lies across the screen once turned.
  expect(plan.scale).toBe(3);
  // Cut from the unturned page: the offsets are the box's own corner.
  expect(plan.offsetX).toBe(-94 * 3);
  expect(plan.offsetY).toBe(-200 * 3);
  expect([plan.width, plan.height]).toEqual([396, 300]);
  // Then turned: the result is as tall as the cut is wide.
  expect(plan.turn).toBe(90);
  expect([plan.outWidth, plan.outHeight]).toEqual([300, 396]);

  const back = cropPlan({ region: BAR, view: VIEW, rotate: 270, width: 300, ratio: 1 });
  expect(back.turn).toBe(270);
  expect([back.outWidth, back.outHeight]).toEqual([300, 396]);
  const upside = cropPlan({ region: BAR, view: VIEW, rotate: 180, width: 264, ratio: 1 });
  expect(upside.turn).toBe(180);
  expect([upside.outWidth, upside.outHeight]).toEqual([264, 200]);
  // PDF.js reports a turn below zero or past a full one the way it was written.
  expect(cropPlan({ region: BAR, view: VIEW, rotate: -90, width: 300 }).turn).toBe(270);
  expect(cropPlan({ region: BAR, view: VIEW, rotate: 450, width: 300 }).turn).toBe(90);
});

test("the box is kept to the unturned page, whichever way the page is shown", () => {
  // Past the right edge of the unturned 600-point page, though a turned page
  // is 800 points across: the cut stops at 600.
  const wide = { page: 1, x0: 500, y0: 10, x1: 700, y1: 60 };
  const plan = cropPlan({ region: wide, view: VIEW, rotate: 90, width: 100, ratio: 1 });
  expect(plan.width).toBe(Math.round((600 - 494) * plan.scale));
  expect(cropPlan({ region: { page: 1, x0: 650, y0: 10, x1: 700, y1: 60 }, view: VIEW })).toBeNull();
});

test("an empty or unreadable box is not cut at all", () => {
  expect(cropPlan({ region: { page: 1, x0: 10, y0: 10, x1: 10, y1: 50 }, view: VIEW })).toBeNull();
  expect(cropPlan({ region: { page: 1, x0: 10, y0: 60, x1: 50, y1: 50 }, view: VIEW })).toBeNull();
  expect(cropPlan({ region: { page: 1, x0: "a", y0: 0, x1: 50, y1: 50 }, view: VIEW })).toBeNull();
  expect(cropPlan({ region: null, view: VIEW })).toBeNull();
});

test("a crop is never drawn sharper than twice the CSS pixels, nor past its pixel budget", () => {
  const sharp = cropPlan({ region: BAR, view: VIEW, width: 264, ratio: 3 });
  expect(sharp.scale).toBe(4);
  const huge = cropPlan({ region: { page: 1, x0: 0, y0: 0, x1: 600, y1: 800 }, view: VIEW, width: 3000, ratio: 2 });
  expect(huge.width * huge.height).toBeLessThanOrEqual(1_500_000 * 1.01);
});

test("one bar is marked where it sits in a crop of it and its neighbours, turned as the page is", () => {
  // Three bars side by side, 100 to 400 points; the crop adds 6 either side,
  // so it runs 94 to 406. The middle bar is 200 to 300.
  const three = { page: 1, x0: 100, y0: 200, x1: 400, y1: 300 };
  const middle = { x0: 200, y0: 200, x1: 300, y1: 300 };
  const flat = markWithin({ region: three, focus: middle, view: VIEW, rotate: 0 });
  expect(flat.left).toBeCloseTo(106 / 312, 6);
  expect(flat.width).toBeCloseTo(100 / 312, 6);
  expect([flat.top, flat.height]).toEqual([0, 1]);
  // Turned a quarter clockwise, across becomes down.
  const quarter = markWithin({ region: three, focus: middle, view: VIEW, rotate: 90 });
  expect([quarter.left, quarter.width]).toEqual([0, 1]);
  expect(quarter.top).toBeCloseTo(106 / 312, 6);
  expect(quarter.height).toBeCloseTo(100 / 312, 6);
  // Upside down and the other quarter: the far side comes first.
  const upside = markWithin({ region: three, focus: middle, view: VIEW, rotate: 180 });
  expect(upside.left).toBeCloseTo(1 - 206 / 312, 6);
  const back = markWithin({ region: three, focus: middle, view: VIEW, rotate: 270 });
  expect(back.top).toBeCloseTo(1 - 206 / 312, 6);
  // A bar outside the crop, or a box that is not one, is not marked.
  expect(markWithin({ region: three, focus: { x0: 500, y0: 200, x1: 550, y1: 300 }, view: VIEW })).toBeNull();
  expect(markWithin({ region: three, focus: null, view: VIEW })).toBeNull();
});

test("one page is kept parsed between crops: the same page again costs nothing, another lets it go", () => {
  const page = (n) => ({ n, cleaned: 0, cleanup() {
    this.cleaned += 1;
  } });
  const one = page(1);
  const two = page(2);
  const keeper = createPageKeeper();
  expect(keeper.held).toBe(0);
  keeper.keep(one);
  keeper.keep(one);
  expect([keeper.held, one.cleaned]).toEqual([1, 0]);
  keeper.keep(two);
  expect([keeper.held, one.cleaned, two.cleaned]).toEqual([1, 1, 0]);
  keeper.release();
  expect([keeper.held, two.cleaned]).toEqual([0, 1]);
});
