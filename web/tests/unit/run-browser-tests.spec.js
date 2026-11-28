// The argv scripts/run-browser-tests.mjs hands to `playwright test`.
import { expect, test } from "@playwright/test";

import { playwrightArgs } from "../../scripts/run-browser-tests.mjs";

test("keeps a multi-word --grep whole and drops the caller's reporters", () => {
  const passed = ["tests/browser/a.spec.js", "--grep", "gig mode", "--reporter", "dot", "--reporter=line", "-x"];
  expect(playwrightArgs(passed)).toEqual({
    args: ["test", "--reporter=list,./tests/minimum-tests.js,json", "tests/browser/a.spec.js", "--grep", "gig mode", "-x"],
    dropped: true,
  });
  expect(playwrightArgs(["--grep", "gig mode"], { ci: true })).toEqual({
    args: ["test", "--reporter=list,github,html,./tests/minimum-tests.js,json", "--grep", "gig mode"],
    dropped: false,
  });
});
