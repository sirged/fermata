// Library moves, renames, deletes and restores. Sorts after zz-library-missing:
// it moves scores out of Uploads/.
import fs from "node:fs";
import path from "node:path";

import { expect, test } from "@playwright/test";

import { localDay } from "../../src/lib/practice.js";
import { NOTATION_ONLY_FIXTURE as FIXTURE, distinctCopy } from "./support/files.js";
import {
  SCAN_DEADLINE_MS,
  emptyTheLibrary,
  libraryDir,
  refuseUnlessThrowaway,
  scanSettled,
  scores,
  uploadScore,
} from "./support/library.js";

// The browser's local date, as the app stamps sessions; UTC can be a day ahead.
const today = localDay();

// Waits out the upload's scan: a move or delete is refused while a scan runs.
const upload = (request, name, folder = "Uploads") =>
  uploadScore(request, name, distinctCopy(name), { folder, mimeType: "application/xml" });

// Every folder the suite puts a score in; anything else means this isn't the
// throwaway instance.
const SUITE_FOLDERS = new Set([
  "Uploads", // zz-library-missing.spec.js and this file's own default
  "Alpha",
  "Duets",
  "Imports",
  "Recital",
  "Favourites",
  "Arrangements",
]);

test.beforeEach(async ({ request }) => {
  // Missing rows are zz-library-missing.spec.js's leftovers.
  await refuseUnlessThrowaway(request, {
    allowed: (s) => s.missing_since || SUITE_FOLDERS.has(s.path.split("/")[0]),
    because: "this file empties the library",
  });
  await emptyTheLibrary(request);
});

test.afterAll(async ({ request }) => {
  await emptyTheLibrary(request);
});

async function organise(page) {
  await page.goto("/#/");
  await page.locator(".organise-toggle").click();
  await expect(page.locator(".organise-bar")).toBeVisible();
}

async function choose(page, score) {
  const card = page.locator(`.card[href="#/score/${score.id}"]`);
  await expect(card).toBeVisible();
  await card.click();
  await expect(card).toHaveClass(/selected/);
}

async function unchoose(page, score) {
  const card = page.locator(`.card[href="#/score/${score.id}"]`);
  await card.click();
  await expect(card).not.toHaveClass(/selected/);
}

test("a move is previewed before it happens, and the move that happens is the one shown", async ({
  page,
  request,
}) => {
  const score = await upload(request, "organise-move.musicxml");
  const logged = await request.post(`/api/scores/${score.id}/practice`, {
    data: { seconds: 1800, note: "before the move", local_date: today },
  });
  expect(logged.ok(), await logged.text()).toBe(true);

  await organise(page);
  await choose(page, score);
  await page.locator(".move-open").click();

  const dialog = page.locator(".dialog.move");
  await expect(dialog).toBeVisible();
  await dialog.locator(".new-folder-input").fill("Recital");
  await dialog.locator(".new-folder-create").click();

  const line = dialog.locator(".plan-line");
  await expect(line).toHaveCount(1);
  await expect(line).toContainText("Uploads/organise-move.musicxml");
  await expect(line).toContainText("Recital/organise-move.musicxml");
  expect(fs.existsSync(path.join(libraryDir(), "Uploads", "organise-move.musicxml"))).toBe(
    true,
  );

  await dialog.locator(".move-apply").click();
  await expect(page.locator(".dialog.move")).toHaveCount(0);
  await expect(page.locator(".notice")).toContainText("Recital");

  await expect(async () => {
    const after = await (await request.get(`/api/scores/${score.id}`)).json();
    expect(after.path).toBe("Recital/organise-move.musicxml");
    expect(after.practice_seconds).toBe(1800);
    expect(after.missing_since).toBeNull();
  }).toPass({ timeout: SCAN_DEADLINE_MS });
  expect(fs.existsSync(path.join(libraryDir(), "Recital", "organise-move.musicxml"))).toBe(
    true,
  );
  expect(fs.existsSync(path.join(libraryDir(), "Uploads", "organise-move.musicxml"))).toBe(
    false,
  );
  // Reload, not goto: a goto to the current URL changes nothing.
  await page.reload();
  await expect(page.locator(`.card[href="#/score/${score.id}"]`)).toBeVisible();
  await expect(page.locator(".side-item", { hasText: "Recital" }).first()).toBeVisible();
});

test("a folder can be renamed from the same dialog, and its scores go with it", async ({
  page,
  request,
}) => {
  const score = await upload(request, "organise-rename.musicxml", "Imports");

  await organise(page);
  await choose(page, score);
  await page.locator(".move-open").click();

  const dialog = page.locator(".dialog.move");
  await dialog.locator(".folder-option", { hasText: "Imports" }).click();
  await dialog.locator(".folder-rename-open").click();
  await dialog.locator(".folder-rename-input").fill("Arrangements");
  await dialog.locator(".folder-rename-preview").click();
  await expect(dialog.locator(".rename-preview")).toContainText("1 score would move with it");
  expect(fs.existsSync(path.join(libraryDir(), "Imports"))).toBe(true);

  await dialog.locator(".folder-rename-apply").click();
  await expect(page.locator(".dialog.move")).toHaveCount(0);
  await expect(page.locator(".notice")).toContainText("Arrangements");

  await expect(async () => {
    const after = await (await request.get(`/api/scores/${score.id}`)).json();
    expect(after.path).toBe("Arrangements/organise-rename.musicxml");
    expect(after.collection).toBe("Arrangements");
  }).toPass({ timeout: SCAN_DEADLINE_MS });
  expect(fs.existsSync(path.join(libraryDir(), "Imports"))).toBe(false);
});

test("deleting a score takes it to the trash with its history, and one press brings it back", async ({
  page,
  request,
}) => {
  const score = await upload(request, "organise-delete.musicxml");
  await request.post(`/api/scores/${score.id}/practice`, {
    data: { seconds: 3600, note: "hours on this", local_date: today },
  });
  // A tag and a goal so the receipt has a nonzero count of each. The goal's
  // week is long past so it can't collide with another spec's current goal.
  await request.patch(`/api/scores/${score.id}`, { data: { tags: ["organise-delete-tag"] } });
  const goal = await (
    await request.post("/api/practice/goals", {
      data: { period_start: "2019-03-04", target_days: 1, scope: "score", score_id: score.id },
    })
  ).json();

  await organise(page);
  await choose(page, score);
  await page.locator(".delete-open").click();

  const dialog = page.locator(".dialog.delete");
  await expect(dialog).toContainText("trash folder inside your library");
  await expect(dialog).toContainText("practice history");
  await dialog.locator(".delete-apply").click();

  await expect(page.locator(`.card[href="#/score/${score.id}"]`)).toHaveCount(0);
  await expect(page.locator(".notice")).toContainText("every file moved to Trash");
  await expect(page.locator(".notice")).toContainText("1 practice session");
  await expect(page.locator(".notice")).toContainText("1 tag");
  await expect(page.locator(".notice")).toContainText("1 goal");
  await expect(page.locator(".notice")).toContainText("nothing was destroyed");

  await page.locator(".trash-link").click();
  const row = page.locator(".trash-row");
  await expect(row).toHaveCount(1);
  await expect(row).toContainText("Uploads/organise-delete.musicxml");
  await expect(row).toContainText("60 min practised");

  await row.locator(".trash-restore").click();
  await expect(page.locator(".notice")).toContainText("is back at");
  await expect(page.locator(".trash-row")).toHaveCount(0);

  await expect(async () => {
    const after = await (await request.get(`/api/scores/${score.id}`)).json();
    expect(after.path).toBe("Uploads/organise-delete.musicxml");
    expect(after.deleted_at).toBeNull();
    expect(after.practice_seconds).toBe(3600);
  }).toPass({ timeout: SCAN_DEADLINE_MS });
  // Reload, not goto: the URL is already "/#/", so a goto would stay on the trash.
  await page.reload();
  await expect(page.locator(`.card[href="#/score/${score.id}"]`)).toBeVisible();
  await request.delete(`/api/practice/goals/${goal.id}`);
});

test("deleting a score whose file was already missing needs no file moved", async ({
  page,
  request,
}) => {
  // The second file keeps the library non-empty: a scan that finds no files is refused.
  const score = await upload(request, "organise-delete-missing.musicxml");
  await upload(request, "organise-delete-keepalive.musicxml");
  fs.unlinkSync(path.join(libraryDir(), "Uploads", "organise-delete-missing.musicxml"));
  await (await request.post("/api/scan")).json();
  await scanSettled(request);
  await expect(async () => {
    const after = await (await request.get(`/api/scores/${score.id}`)).json();
    expect(after.missing_since, "the scan should have flagged it missing").not.toBeNull();
  }).toPass({ timeout: SCAN_DEADLINE_MS });

  await page.goto("/#/");
  await organise(page);
  await choose(page, score);
  await page.locator(".delete-open").click();
  await page.locator(".dialog.delete .delete-apply").click();

  await expect(page.locator(".notice")).toContainText("no file needed moving");
});

test("deleting several scores when one cannot go trashes the rest, and pressing again finishes the job", async ({
  page,
  request,
}) => {
  const one = await upload(request, "organise-bulk-one.musicxml");
  const blocked = await upload(request, "organise-bulk-two.musicxml");
  const three = await upload(request, "organise-bulk-three.musicxml");
  // A plain file where the middle score's trash folder must go makes its move fail.
  const trashRoot = path.join(libraryDir(), ".fermata-trash");
  const blocker = path.join(trashRoot, String(blocked.id));
  fs.mkdirSync(trashRoot, { recursive: true });
  fs.writeFileSync(blocker, "in the way");
  const card = (score) => page.locator(`.card[href="#/score/${score.id}"]`);
  const dialog = page.locator(".dialog.delete");
  try {
    await organise(page);
    await choose(page, one);
    await choose(page, blocked);
    await choose(page, three);
    await page.locator(".delete-open").click();
    await dialog.locator(".delete-apply").click();

    await expect(card(one)).toHaveCount(0);
    await expect(card(three)).toHaveCount(0);
    await expect(page.locator(".notice")).toContainText("Moved 2 scores to the trash");
    await expect(dialog.locator(".alert-error")).toContainText(
      "1 score could not be moved to the trash and is still selected",
    );
    await expect(dialog.locator(".delete-list li")).toHaveCount(1);
    await expect(dialog.locator(".delete-list li")).toContainText(
      "Uploads/organise-bulk-two.musicxml",
    );
    await expect(page.locator(".selected-count")).toHaveText("1 selected");
    await expect(card(blocked)).toHaveClass(/selected/);
  } finally {
    fs.rmSync(blocker, { force: true });
  }

  // The retry sends only what is left, so it can't fail on "already in the trash".
  await dialog.locator(".delete-apply").click();
  await expect(dialog).toHaveCount(0);
  await expect(page.locator(".notice")).toContainText("Moved 1 score to the trash");
  await expect(card(blocked)).toHaveCount(0);
  const trashed = (await (await request.get("/api/trash")).json()).map((s) => s.id);
  expect(trashed.sort((a, b) => a - b)).toEqual(
    [one.id, blocked.id, three.id].sort((a, b) => a - b),
  );
});

test("after a lock timeout, the scores not tried share one line rather than one each", async ({
  page,
  request,
}) => {
  const chosen = [];
  for (const n of ["one", "two", "three", "four"]) chosen.push(await upload(request, `organise-locked-${n}.musicxml`));
  // Stubbed: a real lock timeout takes the server's whole busy timeout.
  const LOCKED =
    "the database stayed locked by something else (database is locked), so this and the rest " +
    "of the selection were not tried - try again in a moment";
  const NOT_TRIED = "not tried, because the database was locked - try again in a moment";
  await page.route("**/api/library/trash", (route) => {
    const results = route.request().postDataJSON().score_ids.map((id, i) => ({
      score_id: id,
      status: "failed",
      title: i === 0 ? chosen.find((s) => s.id === id).title : null,
      reason: i === 0 ? LOCKED : NOT_TRIED,
      receipt: null,
    }));
    return route.fulfill({ json: { results, trashed: 0, failed: results.length } });
  });

  await organise(page);
  for (const score of chosen) await choose(page, score);
  const dialog = page.locator(".dialog.delete");
  await page.locator(".delete-open").click();
  await dialog.locator(".delete-apply").click();

  const said = dialog.locator(".alert-error");
  await expect(said).toContainText("4 scores could not be moved to the trash and are still selected");
  await expect(said).toContainText(`${chosen[0].title} - ${LOCKED}`);
  await expect(said).toContainText(`${chosen[1].title} and 2 more - ${NOT_TRIED}`);
  expect((await said.textContent()).split(NOT_TRIED).length - 1).toBe(1);
  await expect(page.locator(".selected-count")).toHaveText("4 selected");
});

test("a bulk delete whose answer is lost still shows what was trashed", async ({ page, request }) => {
  const one = await upload(request, "organise-lost-one.musicxml");
  const two = await upload(request, "organise-lost-two.musicxml");
  // The request is carried out; only its answer is lost.
  await page.route("**/api/library/trash", async (route) => {
    await route.fetch();
    await route.fulfill({ status: 502, json: { detail: "the answer did not arrive" } });
  });

  await organise(page);
  await choose(page, one);
  await choose(page, two);
  await page.locator(".delete-open").click();
  await page.locator(".dialog.delete .delete-apply").click();

  // The page re-reads the library: nothing is left chosen, so the dialog closes.
  await expect(page.locator(".dialog.delete")).toHaveCount(0);
  await expect(page.locator(".notice")).toContainText("the answer did not arrive");
  await expect(page.locator(".notice")).toContainText("every chosen score is in the trash now");
  await expect(page.locator(`.card[href="#/score/${one.id}"]`)).toHaveCount(0);
  await expect(page.locator(`.card[href="#/score/${two.id}"]`)).toHaveCount(0);
});

test("a bulk delete says so when a chosen score was already trashed from elsewhere", async ({
  page,
  request,
}) => {
  const one = await upload(request, "organise-gone-one.musicxml");
  const two = await upload(request, "organise-gone-two.musicxml");
  await organise(page);
  await choose(page, one);
  await choose(page, two);
  // Another tab trashes one of them while this page still has it chosen.
  expect((await request.delete(`/api/scores/${two.id}`)).ok()).toBe(true);

  await page.locator(".delete-open").click();
  await page.locator(".dialog.delete .delete-apply").click();

  await expect(page.locator(".dialog.delete")).toHaveCount(0);
  await expect(page.locator(".notice")).toContainText("Moved 1 score to the trash");
  await expect(page.locator(".notice")).toContainText(
    "1 of the chosen scores was already in the trash or no longer there.",
  );
});

test("a bulk delete whose answer is lost keeps a failed score chosen even when a filter hides it", async ({
  page,
  request,
}) => {
  const hidden = await upload(request, "organise-lost-hidden.musicxml", "Alpha");
  const shown = await upload(request, "organise-lost-shown.musicxml");
  // The hidden one cannot go: a plain file sits where its trash folder must.
  const trashRoot = path.join(libraryDir(), ".fermata-trash");
  const blocker = path.join(trashRoot, String(hidden.id));
  fs.mkdirSync(trashRoot, { recursive: true });
  fs.writeFileSync(blocker, "in the way");
  await page.route("**/api/library/trash", async (route) => {
    await route.fetch();
    await route.fulfill({ status: 502, json: { detail: "the answer did not arrive" } });
  });
  try {
    await organise(page);
    await choose(page, hidden);
    await choose(page, shown);
    // Filter the grid to Uploads, which hides the Alpha score but keeps it chosen.
    await page.locator(".side-item", { hasText: "Uploads" }).first().click();
    await expect(page.locator(`.card[href="#/score/${hidden.id}"]`)).toHaveCount(0);
    await expect(page.locator(".selected-count")).toHaveText("2 selected");

    await page.locator(".delete-open").click();
    await page.locator(".dialog.delete .delete-apply").click();

    await expect(page.locator(".dialog.delete .alert-error")).toContainText(
      "the answer did not arrive",
    );
    await expect(page.locator(`.card[href="#/score/${shown.id}"]`)).toHaveCount(0);
    // Still live and still chosen, though the grid does not show it.
    await expect(page.locator(".selected-count")).toHaveText("1 selected");
    expect((await (await request.get(`/api/scores/${hidden.id}`)).json()).deleted_at).toBeNull();
  } finally {
    fs.rmSync(blocker, { force: true });
  }
});

test("restoring a score whose file already left the trash still comes back, flagged missing", async ({
  page,
  request,
}) => {
  // The trash is a real folder a person may empty by hand.
  const score = await upload(request, "organise-restore-nofile.musicxml");
  const deleted = await request.delete(`/api/scores/${score.id}`);
  expect(deleted.ok(), await deleted.text()).toBe(true);
  const trashed = await deleted.json();
  fs.unlinkSync(path.join(libraryDir(), trashed.trashed_to));

  await page.goto("/#/");
  await page.locator(".trash-link").click();
  const row = page.locator(".trash-row");
  await expect(row).toHaveCount(1);
  await row.locator(".trash-restore").click();

  await expect(page.locator(".notice")).toContainText("there was no file in Trash to restore");
  await expect(page.locator(".notice")).toContainText("show as missing");
  await expect(async () => {
    const after = await (await request.get(`/api/scores/${score.id}`)).json();
    expect(after.deleted_at).toBeNull();
    expect(after.missing_since, "no file came back, so it must read as missing").not.toBeNull();
  }).toPass({ timeout: SCAN_DEADLINE_MS });
});

test("destroying a score takes two presses and says what it destroys", async ({
  page,
  request,
}) => {
  const score = await upload(request, "organise-destroy.musicxml");
  const logged = await (
    await request.post(`/api/scores/${score.id}/practice`, {
      data: { seconds: 600, local_date: today },
    })
  ).json();
  // A goal makes goals_kept nonzero; the real file makes file_deleted true.
  const goal = await (
    await request.post("/api/practice/goals", {
      data: { period_start: "2019-03-11", target_days: 1, scope: "score", score_id: score.id },
    })
  ).json();
  const deleted = await request.delete(`/api/scores/${score.id}`);
  expect(deleted.ok(), await deleted.text()).toBe(true);

  await page.goto("/#/");
  await page.locator(".trash-link").click();
  const row = page.locator(".trash-row");
  await expect(row).toHaveCount(1);

  // The first press only reveals the second.
  await row.locator(".trash-destroy").click();
  const confirm = row.locator(".trash-destroy-confirm");
  await expect(confirm).toContainText("your practice history stays");
  expect((await (await request.get("/api/trash")).json()).length).toBe(1);

  await confirm.click();
  await expect(page.locator(".trash-row")).toHaveCount(0);
  await expect(page.locator(".notice")).toContainText("gone for good");
  await expect(page.locator(".notice")).toContainText("its file is deleted too");
  await expect(page.locator(".notice")).toContainText("1 goal");
  await expect(page.locator(".notice")).toContainText("stayed in your history");

  await expect(async () => {
    const gone = await request.get(`/api/scores/${score.id}`);
    expect(gone.status()).toBe(404);
  }).toPass({ timeout: SCAN_DEADLINE_MS });
  // The same session, by id, stays in the history with no piece named.
  const sessions = await (await request.get("/api/practice/sessions")).json();
  const survivor = sessions.sessions.find((s) => s.id === logged.session.id);
  expect(survivor, "the practice session went with the score").toBeTruthy();
  expect(survivor.seconds).toBe(600);
  expect(survivor.score_id).toBeNull();
  await request.delete(`/api/practice/goals/${goal.id}`);
});

test("practice on a deleted score still counts, and stops being a way into it", async ({
  page,
  request,
}) => {
  // It stays in the by-piece breakdown so the totals add up, but not as a link.
  const score = await upload(request, "organise-history.musicxml");
  const logged = await request.post(`/api/scores/${score.id}/practice`, {
    data: { seconds: 2700, note: "before it went", local_date: today },
  });
  expect(logged.ok(), await logged.text()).toBe(true);

  await page.goto("/#/practice/history");
  const row = page.locator(".by-score li", { hasText: score.title });
  await expect(row.locator("a")).toHaveAttribute("href", `#/score/${score.id}`);
  const session = page.locator(".session-list li", { hasText: score.title });
  await expect(session.locator("a")).toHaveAttribute("href", `#/score/${score.id}`);

  const deleted = await request.delete(`/api/scores/${score.id}`);
  expect(deleted.ok(), await deleted.text()).toBe(true);

  await page.reload();
  const after = page.locator(".by-score li", { hasText: score.title });
  await expect(after).toBeVisible();
  await expect(after.locator(".deleted-mark")).toHaveText("deleted");
  await expect(after).toContainText("45m");
  await expect(after.locator("a")).toHaveCount(0);

  const sessionAfter = page.locator(".session-list li", { hasText: score.title });
  await expect(sessionAfter).toBeVisible();
  await expect(sessionAfter.locator(".deleted-mark")).toHaveText("deleted");
  await expect(sessionAfter).toContainText("45m");
  await expect(sessionAfter.locator("a")).toHaveCount(0);
});

test("uploading the same name twice is refused until Replace is pressed, and the file is untouched until then", async ({
  page,
  request,
}) => {
  // Through the real file input, not a POST to /api/upload.
  const name = "organise-upload-conflict.musicxml";
  const original = Buffer.concat([fs.readFileSync(FIXTURE), Buffer.from(`<!-- ${name} original -->\n`)]);
  const replacement = Buffer.concat([
    fs.readFileSync(FIXTURE),
    Buffer.from(`<!-- ${name} replacement -->\n`),
  ]);

  await page.goto("/#/");
  const input = page.locator('input[type="file"]');

  // The conflict paragraph is a .notice too.
  const receipt = page.locator(".notice:not(.upload-conflict)");
  await input.setInputFiles({ name, mimeType: "application/xml", buffer: original });
  await expect(receipt).toContainText(`Saved as Uploads/${name}`);
  await expect(async () => {
    const rows = await scores(request);
    expect(rows.find((s) => s.path === `Uploads/${name}`), `${name} never appeared`).toBeTruthy();
  }).toPass({ timeout: SCAN_DEADLINE_MS });
  await scanSettled(request);

  await input.setInputFiles({ name, mimeType: "application/xml", buffer: replacement });
  const conflict = page.locator(".upload-conflict");
  await expect(conflict).toContainText(`Uploads/${name}`);
  // The previous batch's receipt is cleared too.
  await expect(receipt).toHaveCount(0);
  const replaceButton = conflict.locator(".conflict-replace");
  await expect(replaceButton).toBeVisible();
  expect(fs.readFileSync(path.join(libraryDir(), "Uploads", name))).toEqual(original);

  await replaceButton.click();
  await expect(receipt).toContainText(`Replaced Uploads/${name}`);
  await expect(conflict).toHaveCount(0);
  await expect(async () => {
    expect(fs.readFileSync(path.join(libraryDir(), "Uploads", name))).toEqual(replacement);
  }).toPass({ timeout: SCAN_DEADLINE_MS });
  await scanSettled(request);
});

test("a batch move shows every line, and a collision is blocked rather than overwritten", async ({
  page,
  request,
}) => {
  // The same file name in two folders, moved into one.
  const first = await upload(request, "clash.musicxml", "Alpha");
  const second = await upload(request, "clash.musicxml", "Duets");
  expect(second.id).not.toBe(first.id);

  await organise(page);
  await choose(page, first);
  await choose(page, second);
  await expect(page.locator(".selected-count")).toHaveText("2 selected");

  await page.locator(".move-open").click();
  const dialog = page.locator(".dialog.move");
  await dialog.locator(".new-folder-input").fill("Favourites");
  await dialog.locator(".new-folder-create").click();

  await expect(dialog.locator(".plan-line")).toHaveCount(2);
  await expect(dialog.locator(".plan-line.blocked")).toHaveCount(1);
  await expect(dialog.locator(".plan-line.blocked")).toContainText("another score in this same move");
  // A batch is all or nothing.
  const apply = dialog.locator(".move-apply");
  await expect(apply).toBeDisabled();
  await expect(apply).toContainText("Fix the problems above first");

  expect(fs.existsSync(path.join(libraryDir(), "Alpha", "clash.musicxml"))).toBe(true);
  expect(fs.existsSync(path.join(libraryDir(), "Duets", "clash.musicxml"))).toBe(true);

  await dialog.locator(".dialog-cancel").click();
  await unchoose(page, second);
  await expect(page.locator(".selected-count")).toHaveText("1 selected");
  await page.locator(".move-open").click();
  await dialog.locator(".folder-option", { hasText: "Favourites" }).click();
  await expect(dialog.locator(".plan-line.blocked")).toHaveCount(0);
  await dialog.locator(".move-apply").click();

  await expect(async () => {
    const one = await (await request.get(`/api/scores/${first.id}`)).json();
    const other = await (await request.get(`/api/scores/${second.id}`)).json();
    expect(one.path).toBe("Favourites/clash.musicxml");
    expect(other.path).toBe("Duets/clash.musicxml");
  }).toPass({ timeout: SCAN_DEADLINE_MS });
});
