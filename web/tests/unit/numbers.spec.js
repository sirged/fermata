// Numeric input coercion shared by the screens.
import { expect, test } from "@playwright/test";

import { mod, numberOrNull, wholeCount } from "../../src/lib/numbers.js";

test("a whole count floors, never goes below zero, and reads junk as zero", () => {
  expect(wholeCount(4.9)).toBe(4);
  expect(wholeCount(-3)).toBe(0);
  expect(wholeCount("7")).toBe(7);
  expect(wholeCount(null)).toBe(0);
  expect(wholeCount("abc")).toBe(0);
});

test("an empty field is unset rather than zero, and a typed number is rounded", () => {
  expect(numberOrNull("")).toBeNull();
  expect(numberOrNull(null)).toBeNull();
  expect(numberOrNull(undefined)).toBeNull();
  expect(numberOrNull("abc")).toBeNull();
  expect(numberOrNull(0)).toBe(0);
  expect(numberOrNull("76.5")).toBe(77);
});

test("modulo is never negative", () => {
  expect(mod(-1, 12)).toBe(11);
  expect(mod(-13, 12)).toBe(11);
  expect(mod(25, 12)).toBe(1);
});
