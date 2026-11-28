// What a reader is told when a score's own file can't be loaded: the same
// sentence in both panes, and never a bare status code.
import { expect, test } from "@playwright/test";

import {
  FILE_FAILED_MESSAGE,
  FILE_MISSING_MESSAGE,
  FILE_UNREACHABLE_MESSAGE,
  fileLoadMessage,
} from "../../src/lib/score-file.js";

test("a missing file, no answer and any other failure each get their own sentence", () => {
  expect(fileLoadMessage(404)).toBe(FILE_MISSING_MESSAGE);
  expect(fileLoadMessage(0)).toBe(FILE_UNREACHABLE_MESSAGE);
  expect(fileLoadMessage(undefined)).toBe(FILE_UNREACHABLE_MESSAGE);
  for (const status of [500, 502, 403]) {
    expect(fileLoadMessage(status)).toBe(FILE_FAILED_MESSAGE);
    expect(fileLoadMessage(status)).not.toContain(String(status));
  }
});
