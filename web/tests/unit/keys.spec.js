// Which keydowns a single-key shortcut leaves alone.
import { expect, test } from "@playwright/test";

import { hasCommandModifier, isTypingTarget } from "../../src/lib/keys.js";

test("a field being typed into keeps its keys, and anything else does not", () => {
  for (const tagName of ["INPUT", "TEXTAREA", "SELECT"]) expect(isTypingTarget({ tagName })).toBe(true);
  expect(isTypingTarget({ tagName: "DIV", isContentEditable: true })).toBe(true);
  expect(isTypingTarget({ tagName: "BUTTON" })).toBe(false);
  expect(isTypingTarget(null)).toBe(false);
});

test("Ctrl, Cmd and Alt make a key the browser's, and Shift does not", () => {
  expect(hasCommandModifier({ ctrlKey: true })).toBe(true);
  expect(hasCommandModifier({ metaKey: true })).toBe(true);
  expect(hasCommandModifier({ altKey: true })).toBe(true);
  expect(hasCommandModifier({ shiftKey: true })).toBe(false);
  expect(hasCommandModifier({})).toBe(false);
});
