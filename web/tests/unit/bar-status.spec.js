// The logic behind StatusMark and BarStrip (src/lib/ui/bar-status.js): status
// names and the bar strip's arithmetic.
import { expect, test } from "@playwright/test";

import {
  BAR_STATUSES,
  barLabel,
  countStatuses,
  nextBarWith,
  normaliseBars,
  scrollToReveal,
  showsNumber,
  statusInfo,
  stepIndex,
} from "../../src/lib/ui/bar-status.js";

test("each status has its own shape, name and colour token, and the four are proof.py's", () => {
  expect(BAR_STATUSES).toEqual(["unchecked", "to_check", "fixed", "confirmed"]);
  const info = BAR_STATUSES.map(statusInfo);
  expect(info.map((i) => i.shape)).toEqual(["ring", "triangle", "diamond", "tick"]);
  expect(info.map((i) => i.label)).toEqual(["Unchecked", "To check", "Fixed", "Confirmed"]);
  expect(new Set(info.map((i) => i.colour)).size).toBe(4);
  for (const { colour } of info) expect(colour).toMatch(/^--status-/);
});

test("a status the strip does not know is drawn as unchecked rather than as nothing", () => {
  expect(statusInfo("reopened")).toEqual(statusInfo("unchecked"));
  expect(statusInfo(undefined)).toEqual(statusInfo("unchecked"));
});

test("bars come as a plain list of statuses or as numbered entries, and read the same", () => {
  expect(normaliseBars(["confirmed", "to_check", "fixed"])).toEqual([
    { bar: 1, status: "confirmed" },
    { bar: 2, status: "to_check" },
    { bar: 3, status: "fixed" },
  ]);
  // Numbered entries keep their numbers, so a strip can start part way in.
  expect(normaliseBars([{ bar: 9, status: "fixed" }, { bar: 10 }])).toEqual([
    { bar: 9, status: "fixed" },
    { bar: 10, status: "unchecked" },
  ]);
  expect(normaliseBars([null])).toEqual([{ bar: 1, status: "unchecked" }]);
  expect(normaliseBars(undefined)).toEqual([]);
});

test("counts cover every status, with unknown ones counted as unchecked", () => {
  expect(countStatuses(["confirmed", "confirmed", "to_check", "odd"])).toEqual({
    unchecked: 1,
    to_check: 1,
    fixed: 0,
    confirmed: 2,
  });
  expect(countStatuses([])).toEqual({ unchecked: 0, to_check: 0, fixed: 0, confirmed: 0 });
});

test("a bar is read out by number and status, and as current when it is", () => {
  expect(barLabel(12, "to_check")).toBe("Bar 12, to check");
  expect(barLabel(3, "confirmed", { current: true })).toBe("Bar 3, confirmed, current");
  expect(barLabel(7, "mystery")).toBe("Bar 7, unchecked");
});

test("arrow keys step one bar, Page keys a page, Home and End go to the ends, none wrap", () => {
  expect(stepIndex(4, "ArrowRight", 10)).toBe(5);
  expect(stepIndex(4, "ArrowLeft", 10)).toBe(3);
  expect(stepIndex(4, "ArrowDown", 10)).toBe(5);
  expect(stepIndex(4, "ArrowUp", 10)).toBe(3);
  expect(stepIndex(4, "PageDown", 20, 8)).toBe(12);
  expect(stepIndex(12, "PageUp", 20, 8)).toBe(4);
  expect(stepIndex(4, "Home", 10)).toBe(0);
  expect(stepIndex(4, "End", 10)).toBe(9);
  // At the ends they stop rather than wrap.
  expect(stepIndex(9, "ArrowRight", 10)).toBe(9);
  expect(stepIndex(0, "ArrowLeft", 10)).toBe(0);
  expect(stepIndex(3, "PageUp", 10, 8)).toBe(0);
  expect(stepIndex(6, "PageDown", 10, 8)).toBe(9);
});

test("a key the strip does not handle, or an empty strip, moves nothing", () => {
  expect(stepIndex(4, "Enter", 10)).toBeNull();
  expect(stepIndex(4, "a", 10)).toBeNull();
  expect(stepIndex(0, "ArrowRight", 0)).toBeNull();
  // A stale index past the end is brought back inside first.
  expect(stepIndex(40, "ArrowLeft", 10)).toBe(8);
});

test("numbers go under the first bar, every eighth after it, the last and the current", () => {
  const shown = Array.from({ length: 30 }, (_, i) => i + 1).filter((bar) =>
    showsNumber(bar, { first: 1, last: 30, every: 8, current: 14 }),
  );
  expect(shown).toEqual([1, 9, 14, 17, 25, 30]);
  // Counted from the strip's own first bar.
  expect(showsNumber(13, { first: 5, last: 40, every: 8 })).toBe(true);
  expect(showsNumber(9, { first: 5, last: 40, every: 8 })).toBe(false);
  expect(showsNumber(9, { first: 1, last: 40, every: 0 })).toBe(false);
});

test("a bar already in view is left where it is; one off either side scrolls just into view", () => {
  const box = { viewStart: 100, viewSize: 300, margin: 10 };
  expect(scrollToReveal({ ...box, start: 150, end: 180 })).toBeNull();
  // Off the right: its end lands a margin inside the right edge.
  expect(scrollToReveal({ ...box, start: 420, end: 450 })).toBe(450 + 10 - 300);
  // Off the left: its start lands a margin inside the left edge.
  expect(scrollToReveal({ ...box, start: 40, end: 70 })).toBe(30);
  // Half out counts as out.
  expect(scrollToReveal({ ...box, start: 390, end: 420 })).toBe(130);
});

test("scrolling stays inside the strip and lines up the start of a bar wider than the view", () => {
  expect(scrollToReveal({ start: 5, end: 30, viewStart: 50, viewSize: 200, margin: 10 })).toBe(0);
  expect(scrollToReveal({ start: 900, end: 930, viewStart: 0, viewSize: 200, margin: 10, maxScroll: 700 })).toBe(700);
  expect(scrollToReveal({ start: 400, end: 700, viewStart: 0, viewSize: 200, margin: 10 })).toBe(390);
});

test("the next bar with a status is found after the current one, wrapping round", () => {
  const bars = ["confirmed", "to_check", "confirmed", "to_check", "fixed"];
  expect(nextBarWith(bars, "to_check")).toBe(2);
  expect(nextBarWith(bars, "to_check", 2)).toBe(4);
  expect(nextBarWith(bars, "to_check", 4)).toBe(2);
  expect(nextBarWith(bars, "unchecked", 1)).toBeNull();
  expect(nextBarWith([], "to_check")).toBeNull();
  // A current bar that is not in the strip starts from the beginning.
  expect(nextBarWith(bars, "fixed", 99)).toBe(5);
});
