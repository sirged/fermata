// The temp folders a browser run makes are gone once it ends. Each case runs in
// a child process with its own temp folder: some cleanup happens only at exit,
// and this run's own folders must not be touched.
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import { createRequire } from "node:module";
import os from "node:os";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

import { expect, test } from "@playwright/test";

const webRoot = path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
const CONFIG = path.join(webRoot, "playwright.config.js");
const PLAYWRIGHT_CLI = createRequire(import.meta.url).resolve("@playwright/test/cli");
const RUN_SCRIPT = path.join(webRoot, "scripts", "run-browser-tests.mjs");
const FILES = path.join(webRoot, "tests", "browser", "support", "files.js");

// Loads the config, reports what it set up, then ends the way it is told to.
const SCRIPT = `
const fs = await import("node:fs");
await import(process.argv[1]);
console.log(JSON.stringify({
  scratch: process.env.FERMATA_TEST_SCRATCH,
  library: fs.existsSync(process.env.FERMATA_TEST_LIBRARY_DIR),
}));
const ending = process.argv[2];
if (ending === "failed") process.exit(1);
// What the runner does once it has handled Ctrl-C.
if (ending === "interrupted") process.exit(130);
if (ending === "crashed") throw new Error("crashed");
`;

const made = [];

test.afterAll(() => {
  for (const dir of made) fs.rmSync(dir, { recursive: true, force: true });
});

function freshTemp() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "fermata-scratch-cleanup-"));
  made.push(dir);
  return dir;
}

// This run's own scratch variables are dropped, so the child decides for
// itself whether it is the one making the folder.
function childEnv(tmp, extra = {}) {
  const env = { ...process.env, TMPDIR: tmp, TMP: tmp, TEMP: tmp, ...extra };
  if (!("FERMATA_TEST_SCRATCH" in extra)) delete env.FERMATA_TEST_SCRATCH;
  delete env.FERMATA_TEST_LIBRARY_DIR;
  return env;
}

function loadConfig(tmp, ending, extra) {
  const run = spawnSync(
    process.execPath,
    ["--input-type=module", "-e", SCRIPT, pathToFileURL(CONFIG).href, ending],
    { cwd: webRoot, encoding: "utf8", env: childEnv(tmp, extra) },
  );
  const line = run.stdout.trim().split("\n").pop();
  return { run, seen: line ? JSON.parse(line) : null };
}

const leftovers = (tmp, prefix = "fermata-browser-") =>
  fs.readdirSync(tmp).filter((name) => name.startsWith(prefix));

const ENDINGS = [
  ["passes", "passed", 0],
  ["fails", "failed", 1],
  ["is interrupted", "interrupted", 130],
  ["crashes", "crashed", 1],
];

for (const [title, ending, status] of ENDINGS) {
  test(`the scratch folder a run makes is removed when the run ${title}`, () => {
    const tmp = freshTemp();
    const { run, seen } = loadConfig(tmp, ending);
    expect(run.status, run.stderr).toBe(status);
    expect(path.dirname(seen.scratch)).toBe(tmp);
    expect(seen.library).toBe(true);
    expect(leftovers(tmp)).toEqual([]);
    expect(run.stderr).not.toContain("couldn't remove");
  });
}

test("a scratch folder supplied from outside is left in place", () => {
  const tmp = freshTemp();
  const supplied = path.join(tmp, "supplied");
  fs.mkdirSync(supplied);
  fs.writeFileSync(path.join(supplied, "keep.txt"), "still here");
  const { run, seen } = loadConfig(tmp, "passed", { FERMATA_TEST_SCRATCH: supplied });
  expect(run.status, run.stderr).toBe(0);
  expect(seen.scratch).toBe(supplied);
  expect(fs.readFileSync(path.join(supplied, "keep.txt"), "utf8")).toBe("still here");
  expect(fs.existsSync(path.join(supplied, "library"))).toBe(true);
  expect(leftovers(tmp)).toEqual([]);
});

test("the real runner leaves no scratch folder behind", () => {
  const tmp = freshTemp();
  // --list loads the config the way a full run does, without a server or a
  // browser; PLAYWRIGHT_ALLOW_PARTIAL because it runs no tests.
  const run = spawnSync(
    process.execPath,
    [PLAYWRIGHT_CLI, "test", "--list", "--reporter=list", "tests/unit/scratch-cleanup.spec.js"],
    { cwd: webRoot, encoding: "utf8", env: childEnv(tmp, { PLAYWRIGHT_ALLOW_PARTIAL: "1" }) },
  );
  expect(run.status, run.stderr).toBe(0);
  expect(run.stdout).toMatch(/^Total: \d+ tests? in 1 file$/m);
  expect(leftovers(tmp)).toEqual([]);
});

test("the browser run script removes its summary folder once it has read it", () => {
  const tmp = freshTemp();
  // --list still writes and reads the summary. Build age and floors aren't
  // checked here, and CI would add reporters that write reports of their own.
  const env = childEnv(tmp, { PLAYWRIGHT_ALLOW_PARTIAL: "1", PLAYWRIGHT_ALLOW_STALE_DIST: "1" });
  delete env.CI;
  const run = spawnSync(process.execPath, [RUN_SCRIPT, "--list", "tests/unit/scratch-cleanup.spec.js"], {
    cwd: webRoot,
    encoding: "utf8",
    env,
  });
  expect(run.status, run.stderr).toBe(0);
  expect(run.stdout).toMatch(/^Total: \d+ tests? in 1 file$/m);
  expect(run.stderr).not.toContain("could not read the JSON summary");
  expect(leftovers(tmp, "fermata-test-summary-")).toEqual([]);
  expect(leftovers(tmp)).toEqual([]);
});

// Saves a stand-in download through support/files.js, and prints what came
// back and where it was saved.
const DOWNLOAD_SCRIPT = `
const fs = await import("node:fs");
const path = await import("node:path");
const { downloadedBytes } = await import(process.argv[1]);
const saves = process.argv[2] === "saves";
let dir = null;
const download = {
  saveAs: async (file) => {
    dir = path.dirname(file);
    if (!saves) throw new Error("couldn't save");
    fs.writeFileSync(file, "MThd");
  },
};
try {
  const bytes = await downloadedBytes(download, "x.mid");
  console.log(JSON.stringify({ dir, bytes: bytes.toString("ascii") }));
} catch (e) {
  console.log(JSON.stringify({ dir, error: e.message }));
}
`;

function saveDownload(tmp, how) {
  const run = spawnSync(
    process.execPath,
    ["--input-type=module", "-e", DOWNLOAD_SCRIPT, pathToFileURL(FILES).href, how],
    { cwd: webRoot, encoding: "utf8", env: childEnv(tmp) },
  );
  expect(run.status, run.stderr).toBe(0);
  return JSON.parse(run.stdout.trim().split("\n").pop());
}

test("a download's folder is removed once its bytes are read", () => {
  const tmp = freshTemp();
  const seen = saveDownload(tmp, "saves");
  expect(seen.bytes).toBe("MThd");
  expect(path.dirname(seen.dir)).toBe(tmp);
  expect(path.basename(seen.dir)).toMatch(/^fermata-download-/);
  expect(leftovers(tmp, "fermata-download-")).toEqual([]);
});

test("a download that couldn't be saved leaves no folder either", () => {
  const tmp = freshTemp();
  const seen = saveDownload(tmp, "throws");
  expect(seen.error).toBe("couldn't save");
  expect(path.dirname(seen.dir)).toBe(tmp);
  expect(leftovers(tmp, "fermata-download-")).toEqual([]);
});
