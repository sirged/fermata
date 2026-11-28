// The shared wording helpers: counts, the running clock, bar spans and lists.
import { expect, test } from "@playwright/test";

import { barSpan, capitalise, clockLabel, joinList, plural, pluralWord } from "../../src/lib/format.js";

test("a count takes the singular only for one, and zero can be a word", () => {
  expect(plural(1, "bar")).toBe("1 bar");
  expect(plural(0, "bar")).toBe("0 bars");
  expect(plural(3, "fix", "fixes")).toBe("3 fixes");
  expect(plural(0, "day", "days", { zero: "no days" })).toBe("no days");
  expect(plural(2, "day", "days", { zero: "no days" })).toBe("2 days");
  expect(pluralWord(1, "page")).toBe("page");
  expect(pluralWord(4, "page")).toBe("pages");
});

test("the clock reads m:ss under an hour and h:mm:ss from an hour on", () => {
  expect(clockLabel(59)).toBe("0:59");
  expect(clockLabel(3599)).toBe("59:59");
  expect(clockLabel(3600)).toBe("1:00:00");
  expect(clockLabel(4500)).toBe("1:15:00");
});

test("a bar span in sentence style and heading style", () => {
  expect(barSpan(4, null)).toBe("bar 4");
  expect(barSpan(4, 4)).toBe("bar 4");
  expect(barSpan(12, 16)).toBe("bars 12-16");
  expect(barSpan(12, 16, { caps: true })).toBe("Bars 12–16");
  expect(barSpan(2, 3, { noun: "page" })).toBe("pages 2-3");
  expect(barSpan(null, 5)).toBe("");
});

test("a list joins with commas and a last 'and', and counts what is past its cap", () => {
  expect(joinList([])).toBe("");
  expect(joinList(["a"])).toBe("a");
  expect(joinList(["a", "b"])).toBe("a and b");
  expect(joinList([3, 9, 14])).toBe("3, 9 and 14");
  expect(joinList([12, 31, 47, 50, 60], { max: 3 })).toBe("12, 31, 47 and 2 more");
  expect(capitalise("bars 1-2")).toBe("Bars 1-2");
  expect(capitalise("")).toBe("");
});
