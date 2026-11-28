// The library page's poll for scans it didn't start, seen as a new card (a real
// scan takes ms). Sorts last: a failing run leaves a file behind.
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";

import { expect, test } from "@playwright/test";

import { distinctCopy } from "./support/files.js";
import { libraryDir, refuseUnlessThrowaway, scanAndWait, scores, stopIfRefused } from "./support/library.js";

// One name per test, so no test depends on another's cleanup.
const NAMES = {
  noticed: "scan-poll-noticed.musicxml",
  survived: "scan-poll-survived.musicxml",
  // .gp: the PDF and MusicXML metadata readers swallow every error, while a
  // .gp file is only hashed, so an unreadable one reaches the OSError handler.
  unreadable: "scan-poll-unreadable.gp",
};

const filePath = (name) => path.join(libraryDir(), "Uploads", name);
const relPath = (name) => `Uploads/${name}`;

/** Put a file in the library directly: an upload would start a scan of its own. */
function placeFile(name) {
  fs.mkdirSync(path.dirname(filePath(name)), { recursive: true });
  // Distinct bytes, or the content-hash relink reads it as a rename.
  fs.writeFileSync(filePath(name), distinctCopy(name));
}

/** Open the library and wait for the first status and score reads, so the grid
 *  can't first be drawn after the scan has landed. */
async function openLibrary(page) {
  const firstStatus = page.waitForResponse((r) => r.url().includes("/api/scan/status"));
  const firstScores = page.waitForResponse((r) => r.url().includes("/api/scores"));
  await page.goto("/#/");
  await Promise.all([firstStatus, firstScores]);
}

/** Denies this user read access to a file, returning the undo: a permission,
 * since Linux locks are advisory; an ACL deny on Windows, where chmod can't. */
function breakFileForReading(absPath) {
  if (process.platform === "win32") {
    const user = process.env.USERNAME;
    execFileSync("icacls", [absPath, "/deny", `${user}:(R)`]);
    return () => execFileSync("icacls", [absPath, "/remove:d", user]);
  }
  fs.chmodSync(absPath, 0o000);
  return () => fs.chmodSync(absPath, 0o644);
}

test.beforeEach(async ({ request }) => {
  await refuseUnlessThrowaway(request, { allowed: (s) => s.missing_since || s.path.startsWith("Uploads/") });
  for (const name of Object.values(NAMES)) {
    if (fs.existsSync(filePath(name))) fs.rmSync(filePath(name));
  }
});

test.afterEach(async ({ request }) => {
  stopIfRefused();
  const purge = [];
  for (const name of Object.values(NAMES)) {
    const row = (await scores(request)).find((s) => s.path === relPath(name));
    if (row) {
      await request.delete(`/api/scores/${row.id}`);
      purge.push(row.id);
    }
    if (fs.existsSync(filePath(name))) fs.rmSync(filePath(name));
  }
  // By id, so other specs' trash stays.
  for (const id of purge) await request.delete(`/api/trash/${id}`);
});

test("a scan started while the page is open is noticed without a reload", async ({
  page,
  request,
}) => {
  await openLibrary(page);

  placeFile(NAMES.noticed);
  const status = await scanAndWait(request);
  expect(status.refused, JSON.stringify(status)).toBe(false);
  const added = (await scores(request)).find((s) => s.path === relPath(NAMES.noticed));
  expect(added, "the scan did not add the file this test put in the library").toBeTruthy();

  const card = page.locator(`.card[href="#/score/${added.id}"]`);
  // Read once, not waited for: the next idle poll is up to an interval away.
  expect(await card.count(), "the card was already on the page before the scan").toBe(0);

  // One idle interval (15 s) plus margin.
  await expect(card).toBeVisible({ timeout: 45_000 });
  await expect(page.locator('[data-testid="scan-added-updated"]')).toContainText("1 score added");
});

test("one failed status request does not end the poll", async ({ page, request }) => {
  let statusRequests = 0;
  let sawTheFailure;
  const failed = new Promise((resolve) => (sawTheFailure = resolve));
  // Abort the second request, after the baseline read has landed.
  await page.route("**/api/scan/status", async (route) => {
    statusRequests += 1;
    if (statusRequests === 2) {
      await route.abort("failed");
      sawTheFailure();
      return;
    }
    await route.continue();
  });

  await openLibrary(page);
  await failed;

  placeFile(NAMES.survived);
  const status = await scanAndWait(request);
  expect(status.refused, JSON.stringify(status)).toBe(false);
  const added = (await scores(request)).find((s) => s.path === relPath(NAMES.survived));
  expect(added, "the scan did not add the file this test put in the library").toBeTruthy();

  await expect(page.locator(`.card[href="#/score/${added.id}"]`)).toBeVisible({
    timeout: 45_000,
  });
  expect(statusRequests, "the poll made no request after the one that failed").toBeGreaterThan(2);
});

// Stubs the status: a real scan finishes too fast to be seen running.
test("the scan button reflects a scan the page did not start, at the fast poll cadence", async ({
  page,
}) => {
  // A mid-scan ScanStatusOut.
  const scanningStatus = {
    scanning: true,
    total: 4,
    processed: 2,
    added: 0,
    updated: 0,
    missing: 0,
    restored: 0,
    unmatched_moves: 0,
    refused: false,
    refused_reason: null,
    unmatched_paths: [],
    unmatched_count: 0,
    acknowledge_token: null,
    errors: 0,
    last_error: null,
    started_at: Date.now() / 1000,
    finished_at: null,
    transcribe_batch_started: null,
    transcribe_batch_note: null,
  };
  let statusRequests = 0;
  await page.route("**/api/scan/status", async (route) => {
    statusRequests += 1;
    await route.fulfill({ json: scanningStatus });
  });

  await page.goto("/#/");
  await page.waitForResponse((r) => r.url().includes("/api/scan/status"));

  await expect(page.getByRole("button", { name: /^Scan library$|^Scanning \d+\/\d+…$/ })).toHaveText(
    `Scanning ${scanningStatus.processed}/${scanningStatus.total}…`,
  );

  // Three requests in 5 s needs the fast 1.5 s cadence; idle is 15 s.
  await expect
    .poll(() => statusRequests, {
      timeout: 5000,
      message: "expected at least 3 status requests within 5s at the fast cadence",
    })
    .toBeGreaterThanOrEqual(3);
});

test("a file the scan cannot read shows an errors line naming what went wrong", async ({
  page,
  request,
}) => {
  // Denied for the whole scan, so the error isn't a race. The floor entry
  // counts this root-only skip in rootSkips.
  test.skip(process.getuid?.() === 0, "running as root, which reads a chmod 000 file anyway");
  placeFile(NAMES.unreadable);
  const repair = breakFileForReading(filePath(NAMES.unreadable));
  let status;
  try {
    status = await scanAndWait(request);
  } finally {
    repair();
  }
  expect(status.errors, JSON.stringify(status)).toBe(1);
  expect(status.last_error, JSON.stringify(status)).toContain(relPath(NAMES.unreadable));

  await page.goto("/#/");
  const errorsLine = page.locator('[data-testid="scan-errors"]');
  await expect(errorsLine).toContainText("1 file could not be read");
  await expect(errorsLine).toContainText(relPath(NAMES.unreadable));

  // Rescan now it's readable, so afterEach finds the row to clean up.
  await scanAndWait(request);
});
