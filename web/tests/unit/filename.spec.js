// sanitizeFilename()/midiFilename() (#270): Windows' 255-character limit,
// control characters, and a ".." title (Chrome rewrites "..mid" to "mid.mid").
import { expect, test } from "@playwright/test";

import { STEM_MAX_LENGTH, midiFilename, sanitizeFilename } from "../../src/lib/filename.js";

test("strips path separators and shell-reserved characters, keeping ordinary letters", () => {
  expect(midiFilename('a/b\\c:d*e?f"g<h>i|j')).toBe("abcdefghij.mid");
});

test("a title made of nothing but reserved characters falls back to Untitled", () => {
  expect(midiFilename('/\\:*?"<>|')).toBe("Untitled.mid");
});

test("an empty title falls back to Untitled", () => {
  expect(midiFilename("")).toBe("Untitled.mid");
});

test("a 300-character title is bounded to a 120-character stem before the extension", () => {
  const title = "L".repeat(300);
  const got = midiFilename(title);
  expect(got).toBe("L".repeat(STEM_MAX_LENGTH) + ".mid");
  // The bound is on the RETURNED stem, not just true of this one input -
  // guards against a fix that special-cases "L" or this exact length.
  expect(sanitizeFilename(title).length).toBe(STEM_MAX_LENGTH);
});

test('".." sanitises to Untitled, not to a name a browser could rewrite as a bare extension', () => {
  expect(midiFilename("..")).toBe("Untitled.mid");
});

test("a tab and a NUL are both stripped as control characters", () => {
  const tab = String.fromCharCode(9);
  const nul = String.fromCharCode(0);
  expect(midiFilename(`a${tab}b${nul}c`)).toBe("abc.mid");
});

test("an ordinary title is unaffected", () => {
  expect(midiFilename("My Score")).toBe("My Score.mid");
});
