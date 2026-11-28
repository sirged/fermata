// Fails the run when a spec file runs fewer tests than its tests/spec-floors/
// entries claim (#126); Playwright stays silent when tests go missing.
// PLAYWRIGHT_ALLOW_PARTIAL=1 runs a subset. Skipped on a run cut short.
// scripts/run-browser-tests.mjs repeats it in case a --reporter flag drops this.
import path from "node:path";
import { fileURLToPath } from "node:url";

import { loadSpecFloors } from "./spec-floors.js";
import { checkSpecFloors } from "./spec-floor-guard.js";

const webRoot = path.dirname(path.dirname(fileURLToPath(import.meta.url)));

// Floor entries are relative to web/ with forward slashes on every platform.
function relativeSpecPath(absoluteFile) {
  return path.relative(webRoot, absoluteFile).split(path.sep).join("/");
}

export default class MinimumTests {
  constructor() {
    // Per file, tests that ran and were not skipped, whatever their result:
    // suite.allTests() would count skipped ones too.
    this.executedByFile = new Map();
    // To tell a run that stopped at --max-failures from a missing file.
    this.maxFailures = 0;
    this.unexpectedCount = 0;
  }

  onBegin(config) {
    this.maxFailures = config.maxFailures ?? 0;
  }

  onTestEnd(test, result) {
    if (test.outcome() === "unexpected") this.unexpectedCount += 1;
    if (result.status === "skipped") return;
    const file = relativeSpecPath(test.location.file);
    this.executedByFile.set(file, (this.executedByFile.get(file) ?? 0) + 1);
  }

  async onEnd(result) {
    if (process.env.PLAYWRIGHT_ALLOW_PARTIAL) return;
    // A run that hit --max-failures ends "failed", not "interrupted", with the
    // files it didn't reach at zero, so the count of failures is checked too.
    const bailedOnMaxFailures = this.maxFailures > 0 && this.unexpectedCount >= this.maxFailures;
    if (result.status === "interrupted" || result.status === "timedout" || bailedOnMaxFailures) return;
    const { ok, problems } = checkSpecFloors(this.executedByFile, loadSpecFloors());
    if (ok) return;
    console.error(
      "\nTests have gone missing (skipped, filtered, deleted, or unwired), or " +
        "tests/spec-floors/ needs a new entry on purpose:\n" +
        problems.map((p) => `  - ${p}`).join("\n") +
        "\nTo run a deliberate subset, set PLAYWRIGHT_ALLOW_PARTIAL=1.",
    );
    return { status: result.status === "passed" ? "failed" : result.status };
  }
}
