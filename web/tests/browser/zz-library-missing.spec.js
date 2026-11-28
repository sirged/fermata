// Missing scores are listed and flagged, and a refused scan says why. Sorts
// late: a deleted file's row stays, so this spec can't empty the library.
import fs from "node:fs";
import path from "node:path";

import { expect, test } from "@playwright/test";

import { distinctCopy } from "./support/files.js";
import { libraryDir, refuseUnlessThrowaway, scanAndWait, scores, uploadScore } from "./support/library.js";

// Two files: marking a row missing needs one still present, since an empty
// library is refused outright.
const FIRST = "missing-flag-fixture-one.musicxml";
const SECOND = "missing-flag-fixture-two.musicxml";
const OWN = [FIRST, SECOND].map((name) => `Uploads/${name}`);

// The refusal test's extra files, named by a pattern so cleanup finds them all.
const REFUSAL_PREFIX = "refusal-fixture-";
const refusalName = (n) => `${REFUSAL_PREFIX}${String(n).padStart(2, "0")}.musicxml`;
const isRefusalFile = (name) => name.startsWith(REFUSAL_PREFIX) && name.endsWith(".musicxml");

// scanner.LOSS_FLOOR, mirrored: below this many scores there's no proportional refusal.
const LOSS_FLOOR = 10;

const filePath = (name) => path.join(libraryDir(), "Uploads", name);

/** Deletes this spec's files from disk; their rows stay. */
function removeOwnFiles() {
  const dir = path.join(libraryDir(), "Uploads");
  if (!fs.existsSync(dir)) return;
  for (const name of fs.readdirSync(dir)) {
    if (name === FIRST || name === SECOND || isRefusalFile(name)) {
      fs.rmSync(path.join(dir, name));
    }
  }
}

// Distinct bytes per name, or the content-hash relink treats the second upload
// as a rename of the first.
const upload = (request, name) => uploadScore(request, name, distinctCopy(name), { mimeType: "application/xml" });

test.beforeEach(async ({ request }) => {
  await refuseUnlessThrowaway(request, {
    allowed: (s) => s.missing_since || OWN.includes(s.path) || s.path.startsWith("Uploads/"),
  });
  removeOwnFiles();
});

test.afterAll(() => {
  removeOwnFiles();
});

test("a score whose file has gone is shown as missing rather than vanishing", async ({
  page,
  request,
}) => {
  const first = await upload(request, FIRST);
  await upload(request, SECOND);

  await page.goto("/#/");
  const card = page.locator(`.card[href="#/score/${first.id}"]`);
  await expect(card).toBeVisible();
  await expect(card.locator(".missing-flag")).toHaveCount(0);

  fs.rmSync(filePath(FIRST));
  const status = await scanAndWait(request);
  expect(status.refused, JSON.stringify(status)).toBe(false);
  expect(status.missing).toBe(1);

  const row = (await scores(request)).find((s) => s.id === first.id);
  expect(row, "the score row was deleted rather than marked").toBeTruthy();
  expect(row.missing_since).toBeTruthy();

  await page.reload();
  const flagged = page.locator(`.card[href="#/score/${first.id}"]`);
  await expect(flagged).toBeVisible();
  await expect(flagged.locator(".missing-flag")).toHaveText("file missing");
  await expect(page.locator(".side-item", { hasText: "Uploads" }).first()).toContainText(
    "missing",
  );

  // Putting it back clears the flag with no confirmation.
  await upload(request, FIRST);
  await page.reload();
  const restored = page.locator(`.card[href="#/score/${first.id}"]`);
  await expect(restored.locator(".missing-flag")).toHaveCount(0);
});

// Enough files that losing them halves the high-water mark, whatever earlier
// specs left; the empty-library refusal is in test_scanner.py.
test("a refused scan says so on the page, and can be confirmed", async ({ page, request }) => {
  // Rows believed present, as the scanner counts them.
  const before = (await scores(request)).filter((s) => !s.missing_since).length;
  // `before * 2 + 2` also outweighs a couple of unrowed files an earlier spec
  // left on disk, which the settling scan rows; LOSS_FLOOR - before clears the floor.
  const count = Math.max(before * 2 + 2, LOSS_FLOOR - before, 2);
  const names = [FIRST, SECOND, ...Array.from({ length: count - 2 }, (_, i) => refusalName(i))];

  for (const name of names) await upload(request, name);
  // The upload helper returns once a row exists, possibly still marked missing
  // from an earlier test; this scan clears that and sets the high-water mark.
  await scanAndWait(request);
  const startingPoint = await scores(request);
  for (const name of names) {
    const row = startingPoint.find((s) => s.path === `Uploads/${name}`);
    expect(row, `${name} is not in the library`).toBeTruthy();
    expect(row.missing_since, `${name} should be present before this test starts`).toBeFalsy();
  }

  for (const name of names) fs.rmSync(filePath(name));
  const refused = await scanAndWait(request);
  expect(refused.refused, JSON.stringify(refused)).toBe(true);
  expect(refused.missing).toBe(0);
  expect(refused.acknowledge_token).toBeTruthy();
  expect(refused.unmatched_count, JSON.stringify(refused)).toBeGreaterThanOrEqual(names.length);

  await page.goto("/#/");
  const alert = page.locator(".alert");
  await expect(alert).toBeVisible();
  await expect(alert).toContainText("Fermata did not update your library");
  // Compared with the server's reason, since which of the two reasons fires
  // depends on what else is in the library.
  const shown = (await alert.locator(".alert-body").innerText()).replace(/\s+/g, " ").trim();
  expect(shown).toBe(refused.refused_reason.replace(/\s+/g, " ").trim());
  expect(shown).toContain("NOTHING HAS BEEN CHANGED");
  expect(shown).toContain("Your practice history, tags and transcriptions are untouched");
  await expect(alert).toContainText("Confirming never deletes anything");
  // Against the listed paths, not the total: a refusal lists at most
  // scanner.UNMATCHED_SAMPLE of them.
  await alert.locator("details summary").click();
  await expect(alert.locator("details li")).toHaveCount(refused.unmatched_paths.length);

  await alert.getByRole("button", { name: /I meant to do that/i }).click();
  await expect(page.locator(".alert")).toHaveCount(0, { timeout: 30_000 });

  // Polled: the alert going away comes before the rescan that marks the rows finishes.
  await expect(async () => {
    const after = await (await request.get("/api/scan/status")).json();
    expect(after.scanning, JSON.stringify(after)).toBe(false);
    expect(after.refused, JSON.stringify(after)).toBe(false);
    // The token names that set of paths, so the count must match the refusal's.
    expect(after.missing, JSON.stringify(after)).toBe(refused.unmatched_count);
  }).toPass({ timeout: 30_000 });

  const listed = await scores(request);
  for (const name of names.map((n) => `Uploads/${n}`)) {
    const row = listed.find((s) => s.path === name);
    expect(row, `${name} was deleted rather than marked`).toBeTruthy();
    expect(row.missing_since).toBeTruthy();
  }
});

// Keep last: placed before the refusal test, it makes that test's acknowledge
// token assertion fail on a slower runner.
test("a scan that found a missing file again says so, rather than only clearing the flag", async ({
  page,
  request,
}) => {
  // `restored` counts files back at the path they left from, not hash relinks.
  const first = await upload(request, FIRST);
  await upload(request, SECOND);
  await scanAndWait(request);
  const bytes = fs.readFileSync(filePath(FIRST));

  fs.rmSync(filePath(FIRST));
  const marked = await scanAndWait(request);
  expect(marked.refused, JSON.stringify(marked)).toBe(false);
  expect(marked.missing).toBe(1);
  // No note yet, so the one below comes from the recovery.
  await page.goto("/#/");
  await expect(page.locator(`.card[href="#/score/${first.id}"] .missing-flag`)).toBeVisible();
  await expect(page.locator(".scan-note")).toHaveCount(0);

  // Rewriting changes the mtime, so this scan also counts an update (a real
  // remount wouldn't): the note is found by its testid, not `.scan-note`.
  fs.writeFileSync(filePath(FIRST), bytes);
  const recovered = await scanAndWait(request);
  expect(recovered.restored, JSON.stringify(recovered)).toBe(1);

  await page.reload();
  const note = page.locator('[data-testid="scan-restored"]');
  await expect(note).toBeVisible();
  await expect(note).toContainText("1 score found again");
  await expect(note).toContainText("at the path it went missing from");
  await expect(page.locator(`.card[href="#/score/${first.id}"] .missing-flag`)).toHaveCount(0);
});
