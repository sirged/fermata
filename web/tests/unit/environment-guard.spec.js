// Runs test-fixtures/environment-guard.mjs in a child process: each case needs
// a fresh module read against a patched renderer Environment.
import { spawnSync } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { expect, test } from "@playwright/test";

const webRoot = path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "..");

test("the profile check degrades safely when the renderer's Environment changes shape", () => {
  const run = spawnSync(process.execPath, ["test-fixtures/environment-guard.mjs"], {
    cwd: webRoot,
    encoding: "utf8",
  });
  const failed = run.stderr.split("\n").filter((line) => line.startsWith("FAIL:"));
  expect(failed).toEqual([]);
  expect(run.stdout).toContain("All checks passed.");
  expect(run.status).toBe(0);
});
