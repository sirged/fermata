import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { defineConfig, devices } from "@playwright/test";

const here = path.dirname(fileURLToPath(import.meta.url));

// The suite drives the real backend serving the build, so the build must exist.
if (!fs.existsSync(path.join(here, "dist", "index.html"))) {
  throw new Error("web/dist is missing - run `npm run build` before `npm run test:browser`.");
}

// A throwaway library and config per run, not per worker: this file is evaluated
// again in every worker, which inherits the variable.
const suppliedScratch = process.env.FERMATA_TEST_SCRATCH;
const scratch = suppliedScratch ?? fs.mkdtempSync(path.join(os.tmpdir(), "fermata-browser-"));
process.env.FERMATA_TEST_SCRATCH = scratch;
// Removed only by the process that made it (a supplied folder may be under inspection),
// on exit: globalTeardown runs while the server still has its database open in here.
if (suppliedScratch === undefined) {
  process.on("exit", () => {
    try {
      fs.rmSync(scratch, { recursive: true, force: true });
    } catch (e) {
      console.error(`playwright.config.js: couldn't remove ${scratch}: ${e.message}`);
    }
  });
}
// For specs that put a real file in the library.
process.env.FERMATA_TEST_LIBRARY_DIR = path.join(scratch, "library");
// The server refuses a missing library folder (it looks like a lost mount), so
// the suite makes it.
fs.mkdirSync(process.env.FERMATA_TEST_LIBRARY_DIR, { recursive: true });
// Not 8080: the suite never adopts a running server, so a collision fails.
const port = Number(process.env.FERMATA_TEST_PORT || 8931);

export default defineConfig({
  // tests/unit (no page fixture, so no browser) and tests/browser.
  testDir: "tests",
  // One worker: the tests share one server and database.
  workers: 1,
  forbidOnly: !!process.env.CI,
  // One test makes four soundfont-dependent auditions, each allowed 30s.
  timeout: 180_000,
  reporter: process.env.CI
    ? [["list"], ["github"], ["html", { open: "never" }], ["./tests/minimum-tests.js"]]
    : [["list"], ["./tests/minimum-tests.js"]],
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    // A click is a user gesture, so autoplay is allowed; muted for local runs.
    launchOptions: { args: ["--mute-audio"] },
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: {
    command: `python -m uvicorn fermata.main:app --host 127.0.0.1 --port ${port}`,
    cwd: path.join(here, "..", "server"),
    url: `http://127.0.0.1:${port}/api/health`,
    // Never reuse: the fixtures delete data, and a server already on this port
    // could be a real install.
    reuseExistingServer: false,
    timeout: 60_000,
    env: {
      FERMATA_WEB_DIST: path.join(here, "dist"),
      FERMATA_LIBRARY: path.join(scratch, "library"),
      FERMATA_CONFIG: path.join(scratch, "config"),
    },
  },
});
