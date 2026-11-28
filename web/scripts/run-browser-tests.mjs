// Wraps `playwright test` so a caller's --reporter, which replaces the config's list,
// can't switch off the spec-floor guard: it adds a JSON reporter and checks its counts.
// Not checked when the run stopped early, as every file not reached would look deleted.
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

import { loadSpecFloors } from "../tests/spec-floors.js";
import { checkSpecFloors } from "../tests/spec-floor-guard.js";

const here = path.dirname(fileURLToPath(import.meta.url));
const webRoot = path.dirname(here);

// The suite serves web/dist, so a dist older than src would test old code.
function newestSourceFile(dir) {
  let best = null;
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    const found = entry.isDirectory() ? newestSourceFile(full) : { file: full, mtimeMs: fs.statSync(full).mtimeMs };
    if (found && (best == null || found.mtimeMs > best.mtimeMs)) best = found;
  }
  return best;
}

// The argv for `playwright test`: the caller's --reporter dropped and ours
// added; other arguments pass through as their own elements.
export function playwrightArgs(passedArgs, { ci = false } = {}) {
  const kept = [];
  for (let i = 0; i < passedArgs.length; i++) {
    const arg = passedArgs[i];
    if (arg === "--reporter") {
      i += 1; // also drop the value that follows ("--reporter" "list")
      continue;
    }
    if (arg.startsWith("--reporter=")) continue;
    kept.push(arg);
  }
  const reporters = ci ? "list,github,html,./tests/minimum-tests.js,json" : "list,./tests/minimum-tests.js,json";
  return { args: ["test", `--reporter=${reporters}`, ...kept], dropped: kept.length !== passedArgs.length };
}

// spec.file is relative to testDir ("tests"), floor entries to web/: asserted, since a
// moved testDir would make every file look deleted.
function assertRootDirIsTests(summary) {
  const rootDir = summary?.config?.rootDir ?? "";
  if (!rootDir.endsWith("/tests")) {
    throw new Error(
      `run-browser-tests: expected the JSON summary's config.rootDir to end in "/tests" (playwright.config.js's ` +
        `testDir), got ${JSON.stringify(rootDir)} - the "tests/" prefix this script builds spec-floor keys with ` +
        `would be wrong.`,
    );
  }
}

// Per spec file, the tests in the JSON summary that were not skipped.
function countByFile(summary) {
  const byFile = new Map();
  function walk(suite) {
    for (const spec of suite.specs ?? []) {
      const file = `tests/${spec.file}`;
      for (const test of spec.tests ?? []) {
        if (test.status === "skipped") continue;
        byFile.set(file, (byFile.get(file) ?? 0) + 1);
      }
    }
    for (const sub of suite.suites ?? []) walk(sub);
  }
  for (const suite of summary?.suites ?? []) walk(suite);
  return byFile;
}

// A run stopped by --max-failures reports "failed", not "interrupted", and the
// JSON has no status, so this compares stats.unexpected with config.maxFailures.
function bailedOnMaxFailures(summary) {
  const maxFailures = summary?.config?.maxFailures ?? 0;
  const unexpected = summary?.stats?.unexpected ?? 0;
  return maxFailures > 0 && unexpected >= maxFailures;
}

function main() {
  const distIndex = path.join(webRoot, "dist", "index.html");
  if (fs.existsSync(distIndex)) {
    // Vite's entry page lives outside src.
    const entryPage = path.join(webRoot, "index.html");
    const candidates = [newestSourceFile(path.join(webRoot, "src"))];
    if (fs.existsSync(entryPage)) candidates.push({ file: entryPage, mtimeMs: fs.statSync(entryPage).mtimeMs });
    const newest = candidates.filter(Boolean).reduce((a, b) => (b.mtimeMs > a.mtimeMs ? b : a), { mtimeMs: -Infinity });
    const distMs = fs.statSync(distIndex).mtimeMs;
    if (newest && newest.mtimeMs > distMs) {
      const message =
        `run-browser-tests: ${path.relative(webRoot, newest.file)} (${new Date(newest.mtimeMs).toISOString()}) is newer than ` +
        `dist/index.html (${new Date(distMs).toISOString()}); the suite serves web/dist, so this run would test old code.`;
      if (process.env.PLAYWRIGHT_ALLOW_STALE_DIST === "1") {
        console.error(`${message} Continuing because PLAYWRIGHT_ALLOW_STALE_DIST=1.`);
      } else {
        console.error(`${message} Run \`npm run build\` first.`);
        process.exit(1);
      }
    }
  }

  const { args, dropped } = playwrightArgs(process.argv.slice(2), { ci: Boolean(process.env.CI) });
  if (dropped) {
    console.error(
      "run-browser-tests: a --reporter argument was dropped - this script always " +
        "runs its own reporter set so the spec-floor guard cannot be bypassed.",
    );
  }

  // The out-of-band read check runs first, so the pattern fails fast. No
  // shell, and this script's own node binary.
  const guard = spawnSync(process.execPath, ["scripts/check-out-of-band-reads.mjs"], {
    cwd: webRoot,
    stdio: "inherit",
  });
  if (guard.status !== 0) {
    process.exit(guard.status ?? 1);
  }

  // Removed once read. PLAYWRIGHT_JSON_OUTPUT_NAME is always overridden.
  const summaryDir = fs.mkdtempSync(path.join(os.tmpdir(), "fermata-test-summary-"));
  const summaryPath = path.join(summaryDir, "summary.json");

  // Run through node with no shell: on Windows, shell: true joins argv into one
  // cmd.exe line and a multi-word --grep is split into words.
  const playwrightCli = createRequire(import.meta.url).resolve("@playwright/test/cli");

  // Ctrl-C reaches Playwright directly (same process group); this listener
  // keeps this process alive to remove the summary folder.
  process.on("SIGINT", () => {});

  const result = spawnSync(process.execPath, [playwrightCli, ...args], {
    cwd: webRoot,
    stdio: "inherit",
    env: { ...process.env, PLAYWRIGHT_JSON_OUTPUT_NAME: summaryPath },
  });

  let summary = null;
  let byFile = null;
  try {
    summary = JSON.parse(fs.readFileSync(summaryPath, "utf8"));
    assertRootDirIsTests(summary);
    byFile = countByFile(summary);
  } catch (e) {
    console.error(`run-browser-tests: could not read the JSON summary at ${summaryPath} - ${e.message}`);
  }
  fs.rmSync(summaryDir, { recursive: true, force: true });

  // 130: Playwright's exit code for Ctrl-C.
  const interrupted = result.status === 130;

  if (!process.env.PLAYWRIGHT_ALLOW_PARTIAL && !interrupted && !(summary && bailedOnMaxFailures(summary))) {
    if (byFile == null) {
      console.error("run-browser-tests: the spec-floor guard could not be checked at all - failing closed.");
      process.exit(1);
    }
    const { ok, problems } = checkSpecFloors(byFile, loadSpecFloors());
    if (!ok) {
      console.error(
        "run-browser-tests: tests have gone missing (skipped, filtered, deleted, or unwired), or " +
          "tests/spec-floors/ needs a new entry on purpose:\n" +
          problems.map((p) => `  - ${p}`).join("\n"),
      );
      process.exit(1);
    }
  }

  process.exit(result.status ?? 1);
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) main();
