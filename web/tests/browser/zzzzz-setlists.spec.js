// Setlists (endpoints in test_setlists_api.py). Sorts late: it puts scores in the
// library, which earlier specs refuse.
import fs from "node:fs";
import path from "node:path";

import { expect, test } from "@playwright/test";

import { distinctCopy } from "./support/files.js";
import {
  emptyTheLibrary,
  libraryDir,
  refuseUnlessThrowaway,
  scanAndWait,
  stopIfRefused,
  uploadScore,
} from "./support/library.js";
import { pdfCanvases, pdfHud, uploadPdf } from "./support/pdf.js";
import { openDetails } from "./support/folio.js";

const upload = (request, name) => uploadScore(request, name, distinctCopy(name), { mimeType: "application/xml" });

/** Upload a score with a distinct title: every copy of the fixture has the same one. */
async function uploadTitled(request, name, title) {
  const score = await upload(request, name);
  const res = await request.patch(`/api/scores/${score.id}`, { data: { title } });
  expect(res.ok(), await res.text()).toBe(true);
  return { ...score, title };
}

async function emptyEverything(request) {
  stopIfRefused();
  for (const setlist of await (await request.get("/api/setlists")).json()) {
    await request.delete(`/api/setlists/${setlist.id}`);
  }
  await emptyTheLibrary(request);
}

test.beforeEach(async ({ request }) => {
  await refuseUnlessThrowaway(request, {
    allowed: (s) => s.missing_since || s.path.startsWith("Uploads/"),
    because: "this file empties the library",
  });
  await emptyEverything(request);
});

test.afterAll(async ({ request }) => {
  await emptyEverything(request);
});

const members = (page) => page.locator(".member");
const memberTitles = (page) => page.locator(".member .member-title");
const setlistRows = (page) => page.locator(".setlist-row");

/** Open the setlists list page and wait for it to have rendered. */
async function openList(page) {
  await page.goto("/#/setlists");
  await expect(page.locator(".setlists")).toBeVisible();
}

test("a setlist created from the page appears in the list, and a refused name is said under the field", async ({
  page,
}) => {
  await openList(page);
  await expect(page.locator(".empty")).toBeVisible();

  // An over-long name isn't cut: the server refuses it and the field keeps it.
  const sentence = "a setlist name can be at most 200 characters";
  const long = "Friday gig ".repeat(25);
  await page.locator(".new-name").fill(long);
  await page.locator(".create").click();
  await expect(page.locator(".create-setlist").getByRole("alert")).toHaveText(sentence);
  await expect(page.locator(".new-name")).toHaveValue(long);
  await expect(page.locator(".new-name")).toHaveAccessibleDescription(sentence);

  await page.locator(".new-name").fill("Friday gig");
  await page.locator(".create").click();

  // The detail page opens only once the POST returned an id.
  await expect(page.locator(".setlist-title")).toHaveText("Friday gig");

  await openList(page);
  await expect(setlistRows(page)).toHaveCount(1);
  await expect(page.locator(".setlist-name")).toHaveText("Friday gig");
});

test("scores added from the page render in order, and reorder survives a reload", async ({
  page,
  request,
}) => {
  const a = await uploadTitled(request, "alpha.musicxml", "Alpha");
  const b = await uploadTitled(request, "bravo.musicxml", "Bravo");
  const c = await uploadTitled(request, "charlie.musicxml", "Charlie");
  const created = await (
    await request.post("/api/setlists", { data: { name: "Set" } })
  ).json();

  await page.goto(`/#/setlists/${created.id}`);
  await expect(page.locator(".setlist-title")).toHaveText("Set");

  await page.locator(".add-scores").click();
  for (const score of [a, b, c]) {
    await page.locator(`.add-candidate[data-score-id="${score.id}"] .add-candidate-btn`).click();
    // The member list grows on the server's answer.
    await expect(page.locator(`.member[data-score-id="${score.id}"]`)).toBeVisible();
  }
  await expect(memberTitles(page)).toHaveText(["Alpha", "Bravo", "Charlie"]);

  // Move Charlie (index 2) up once -> [Alpha, Charlie, Bravo].
  await page.locator(`.member[data-score-id="${c.id}"] .reorder-up`).click();
  await expect(memberTitles(page)).toHaveText(["Alpha", "Charlie", "Bravo"]);

  // A reload proves the order was saved.
  await page.reload();
  await expect(memberTitles(page)).toHaveText(["Alpha", "Charlie", "Bravo"]);
});

test("removing a member takes it off the setlist but not out of the library", async ({
  page,
  request,
}) => {
  const a = await uploadTitled(request, "keep.musicxml", "Keep");
  const b = await uploadTitled(request, "drop.musicxml", "Drop");
  const created = await (await request.post("/api/setlists", { data: { name: "Set" } })).json();
  await request.post(`/api/setlists/${created.id}/scores`, { data: { score_id: a.id } });
  await request.post(`/api/setlists/${created.id}/scores`, { data: { score_id: b.id } });

  await page.goto(`/#/setlists/${created.id}`);
  await expect(members(page)).toHaveCount(2);

  await page.locator(`.member[data-score-id="${b.id}"] .remove-member`).click();
  await expect(members(page)).toHaveCount(1);
  await expect(memberTitles(page)).toHaveText(["Keep"]);

  const stillThere = await (await request.get(`/api/scores/${b.id}`)).json();
  expect(stillThere.id).toBe(b.id);
});

test("a trashed score stays in the setlist, marked, and is not a link", async ({
  page,
  request,
}) => {
  const a = await upload(request, "present.musicxml");
  const b = await upload(request, "trashed.musicxml");
  const created = await (await request.post("/api/setlists", { data: { name: "Set" } })).json();
  await request.post(`/api/setlists/${created.id}/scores`, { data: { score_id: a.id } });
  await request.post(`/api/setlists/${created.id}/scores`, { data: { score_id: b.id } });

  const del = await request.delete(`/api/scores/${b.id}`);
  expect(del.ok(), await del.text()).toBe(true);

  await page.goto(`/#/setlists/${created.id}`);
  await expect(members(page)).toHaveCount(2); // still listed, not dropped

  const trashedMember = page.locator(`.member[data-score-id="${b.id}"]`);
  await expect(trashedMember).toHaveClass(/deleted/);
  await expect(trashedMember.locator(".member-deleted")).toHaveText("in trash");
  await expect(trashedMember.locator("a.member-open")).toHaveCount(0);
  await expect(page.locator(`.member[data-score-id="${a.id}"] a.member-open`)).toHaveCount(1);
});

test("deleting a setlist removes it while its scores remain", async ({ page, request }) => {
  const a = await upload(request, "song.musicxml");
  const created = await (await request.post("/api/setlists", { data: { name: "Doomed" } })).json();
  await request.post(`/api/setlists/${created.id}/scores`, { data: { score_id: a.id } });

  await page.goto(`/#/setlists/${created.id}`);
  await expect(members(page)).toHaveCount(1);

  await page.locator(".delete-setlist").click();
  await page.locator(".confirm-delete-yes").click();

  // The list opens only once the DELETE returned.
  await expect(page.locator(".setlists")).toBeVisible();
  await expect(setlistRows(page)).toHaveCount(0);
  await expect(page.locator(".empty")).toBeVisible();
  // SetlistDeleteOut.scores_untouched.
  await expect(page.getByTestId("setlist-delete-notice")).toContainText("1 score");
  await expect(page.getByTestId("setlist-delete-notice")).toContainText("untouched");

  const stillThere = await (await request.get(`/api/scores/${a.id}`)).json();
  expect(stillThere.id).toBe(a.id);
});

test("deleting an empty setlist says so - zero scores, stated rather than hidden", async ({
  page,
  request,
}) => {
  const created = await (
    await request.post("/api/setlists", { data: { name: "Empty on purpose" } })
  ).json();

  await page.goto(`/#/setlists/${created.id}`);
  await expect(members(page)).toHaveCount(0);

  await page.locator(".delete-setlist").click();
  await page.locator(".confirm-delete-yes").click();

  await expect(page.locator(".setlists")).toBeVisible();
  await expect(page.getByTestId("setlist-delete-notice")).toContainText("0 scores");
});

test("Start practising opens the first member in the real viewer", async ({ page, request }) => {
  const a = await upload(request, "opener.musicxml");
  const created = await (await request.post("/api/setlists", { data: { name: "Gig" } })).json();
  await request.post(`/api/setlists/${created.id}/scores`, { data: { score_id: a.id } });

  await page.goto(`/#/setlists/${created.id}`);
  await expect(members(page)).toHaveCount(1);

  await page.locator(".start-practising").click();
  // The setlist rides in the query part of the ordinary viewer's URL.
  await expect(page).toHaveURL(walkUrl(created.id, a.id));
});

// Walking a setlist in the viewer, and getting scores into one.

/** The viewer URL of `scoreId` in a walk through `setlistId`, with the tab the
 * score page adds once it knows which is on screen. */
const walkUrl = (setlistId, scoreId) =>
  new RegExp(`#/score/${scoreId}(/(read|play|proof))?\\?setlist=${setlistId}$`);
const position = (page) => page.locator(".setlist-walk .walk-position");
const shownTitle = (page) => page.locator("header .titles .title");

async function setlistOf(request, name, scores) {
  const created = await (await request.post("/api/setlists", { data: { name } })).json();
  for (const score of scores) {
    const res = await request.post(`/api/setlists/${created.id}/scores`, { data: { score_id: score.id } });
    expect(res.ok(), await res.text()).toBe(true);
  }
  return created;
}

async function memberIdsOf(request, setlistId) {
  return (await (await request.get(`/api/setlists/${setlistId}`)).json()).scores.map((m) => m.score.id);
}

test("a setlist is walked in the viewer: next, previous, n of N, and back to the setlist", async ({
  page,
  request,
}) => {
  const a = await uploadTitled(request, "walk-a.musicxml", "Alpha");
  const b = await uploadTitled(request, "walk-b.musicxml", "Bravo");
  const c = await uploadTitled(request, "walk-c.musicxml", "Charlie");
  const set = await setlistOf(request, "Gig", [a, b, c]);

  await page.goto(`/#/setlists/${set.id}`);
  await page.locator(".start-practising").click();
  await expect(page).toHaveURL(walkUrl(set.id, a.id));
  await expect(shownTitle(page)).toHaveText("Alpha");
  await expect(position(page)).toHaveText("1 of 3 · Gig");
  await expect(page.locator(".walk-prev")).toBeDisabled();

  await page.locator(".walk-next").click();
  await expect(page).toHaveURL(walkUrl(set.id, b.id));
  await expect(shownTitle(page)).toHaveText("Bravo");
  await expect(position(page)).toHaveText("2 of 3 · Gig");

  await page.locator(".walk-next").click();
  await expect(page).toHaveURL(walkUrl(set.id, c.id));
  await expect(position(page)).toHaveText("3 of 3 · Gig");
  await expect(page.locator(".walk-next")).toBeDisabled();

  await page.locator(".walk-prev").click();
  await expect(page).toHaveURL(walkUrl(set.id, b.id));
  await expect(position(page)).toHaveText("2 of 3 · Gig");

  // Back goes to the setlist, not the library.
  await page.locator("header .back").click();
  await expect(page).toHaveURL(new RegExp(`#/setlists/${set.id}$`));
  await expect(page.locator(".setlist-title")).toHaveText("Gig");

  // A member opened from the list walks from there.
  await page.locator(`.member[data-score-id="${c.id}"] a.member-open`).click();
  await expect(page).toHaveURL(walkUrl(set.id, c.id));
  await expect(position(page)).toHaveText("3 of 3 · Gig");

  // The plain score URL is unchanged: no walk, and back is the library.
  await page.goto(`/#/score/${a.id}`);
  await expect(shownTitle(page)).toHaveText("Alpha");
  await expect(page.locator(".setlist-walk")).toHaveCount(0);
  await expect(page.locator("header .back")).toHaveAttribute("href", "#/");
});

test("a walk steps over members in the trash or with their file missing, and the setlist flags them", async ({
  page,
  request,
}) => {
  const trashed = await uploadTitled(request, "skip-trashed.musicxml", "Trashed");
  const a = await uploadTitled(request, "skip-a.musicxml", "Alpha");
  const missing = await uploadTitled(request, "skip-missing.musicxml", "Missing");
  const d = await uploadTitled(request, "skip-d.musicxml", "Delta");
  const set = await setlistOf(request, "Skips", [trashed, a, missing, d]);

  const del = await request.delete(`/api/scores/${trashed.id}`);
  expect(del.ok(), await del.text()).toBe(true);
  fs.rmSync(path.join(libraryDir(), missing.path));
  const status = await scanAndWait(request);
  expect(status.missing, JSON.stringify(status)).toBe(1);

  await page.goto(`/#/setlists/${set.id}`);
  await expect(members(page)).toHaveCount(4);
  await expect(page.locator(".unplayable-notice")).toContainText(
    "2 scores here can't be opened (1 in the trash, 1 with the file missing)",
  );
  await expect(page.locator(`.member[data-score-id="${missing.id}"] .member-missing`)).toHaveText(
    "file missing",
  );
  await expect(page.locator(`.member[data-score-id="${a.id}"] .member-missing`)).toHaveCount(0);

  // Start practising begins at the first member that can be opened.
  await page.locator(".start-practising").click();
  await expect(page).toHaveURL(walkUrl(set.id, a.id));
  await expect(position(page)).toHaveText("2 of 4 · Skips");
  await expect(page.locator(".walk-prev")).toBeDisabled();
  await expect(page.locator(".walk-next")).toHaveAttribute("title", /Delta.*skips 1/);

  await page.locator(".walk-next").click();
  await expect(page).toHaveURL(walkUrl(set.id, d.id));
  await expect(position(page)).toHaveText("4 of 4 · Skips");
  await page.locator(".walk-prev").click();
  await expect(page).toHaveURL(walkUrl(set.id, a.id));

  // Removing them takes them out of the setlist and nothing else.
  await page.locator("header .back").click();
  await page.locator(".remove-unplayable").click();
  await expect(memberTitles(page)).toHaveText(["Alpha", "Delta"]);
  await expect(page.locator(".unplayable-notice")).toHaveCount(0);
  expect((await request.get(`/api/scores/${trashed.id}`)).ok()).toBe(true);
  expect((await request.get(`/api/scores/${missing.id}`)).ok()).toBe(true);
});

test.describe("walking a PDF setlist from the keyboard", () => {
  test.use({ viewport: { width: 1280, height: 800 } });

  test("brackets step through the walk; the page-turn keys still turn pages", async ({ page, request }) => {
    const pdf = await uploadPdf(request, "walk-pages.pdf", 3);
    const b = await uploadTitled(request, "walk-after.musicxml", "Bravo");
    const set = await setlistOf(request, "Pedals", [pdf, b]);
    const hud = pdfHud(page);

    await page.goto(`/#/score/${pdf.id}?setlist=${set.id}`);
    await expect(pdfCanvases(page)).toHaveCount(3, { timeout: 30_000 });
    await expect(hud).toHaveText("1 / 3");
    await expect(position(page)).toHaveText("1 of 2 · Pedals");

    // What a page-turn pedal sends turns the page and never the piece, even
    // on the last page.
    await page.keyboard.press("PageDown");
    await expect(hud).toHaveText("2 / 3");
    await page.keyboard.press("ArrowRight");
    await expect(hud).toHaveText("3 / 3");
    await page.keyboard.press("PageDown");
    await page.keyboard.press("ArrowDown");
    await page.keyboard.press(" ");
    await page.keyboard.press("PageUp");
    await expect(hud).toHaveText("2 / 3");
    await page.keyboard.press("ArrowLeft");
    await expect(hud).toHaveText("1 / 3");
    await expect(page).toHaveURL(walkUrl(set.id, pdf.id));

    // A bracket typed into a field is text, not a step.
    await openDetails(page);
    await page.locator("header .controls button", { hasText: "+ tags" }).click();
    await page.locator(".tags-input").pressSequentially("a]b[");
    await expect(page.locator(".tags-input")).toHaveValue("a]b[");
    await expect(page).toHaveURL(walkUrl(set.id, pdf.id));
    await page.keyboard.press("Escape");
    await expect(page.locator(".tags-input")).toHaveCount(0);

    await page.keyboard.press("]");
    await expect(page).toHaveURL(walkUrl(set.id, b.id));
    await expect(position(page)).toHaveText("2 of 2 · Pedals");
    await page.keyboard.press("[");
    await expect(page).toHaveURL(walkUrl(set.id, pdf.id));
    await expect(position(page)).toHaveText("1 of 2 · Pedals");

    // Outside a walk the brackets do nothing.
    await page.goto(`/#/score/${pdf.id}`);
    await expect(pdfCanvases(page)).toHaveCount(3, { timeout: 30_000 });
    await page.keyboard.press("]");
    await page.keyboard.press("[");
    await expect(page).toHaveURL(new RegExp(`#/score/${pdf.id}(/(read|play|proof))?$`));
  });
});

test("a library selection goes into an existing setlist or a new one", async ({ page, request }) => {
  const a = await uploadTitled(request, "lib-a.musicxml", "Alpha");
  const b = await uploadTitled(request, "lib-b.musicxml", "Bravo");
  const set = await setlistOf(request, "Sunday", [b]);

  await page.goto("/#/");
  await page.locator(".organise-toggle").click();
  for (const score of [a, b]) await page.locator(`.card[href="#/score/${score.id}"]`).click();
  await expect(page.locator(".selected-count")).toHaveText("2 selected");

  await page.locator(".setlist-open").click();
  const dialog = page.locator(".add-to-setlist-dialog");
  await dialog.locator(`.setlist-choice[data-setlist-id="${set.id}"]`).click();
  // The one already there is left in place, and said so.
  await expect(dialog.locator(".added-to-setlist")).toContainText(
    "Added 1 score to Sunday; 1 was already there.",
  );
  expect(await memberIdsOf(request, set.id)).toEqual([b.id, a.id]);

  await dialog.locator(".new-setlist-name").fill("Friday");
  await dialog.locator(".create-setlist-and-add").click();
  await expect(dialog.locator(".added-to-setlist")).toContainText("Added 2 scores to Friday.");
  const friday = (await (await request.get("/api/setlists")).json()).find((s) => s.name === "Friday");
  expect(await memberIdsOf(request, friday.id)).toEqual([a.id, b.id]);

  await dialog.locator(".close-add-to-setlist").click();
  await expect(dialog).toHaveCount(0);
});

test("the viewer adds its score to a setlist", async ({ page, request }) => {
  const a = await uploadTitled(request, "viewer-a.musicxml", "Alpha");
  const set = await setlistOf(request, "Lesson", []);

  await page.goto(`/#/score/${a.id}`);
  await expect(shownTitle(page)).toHaveText("Alpha");
  await openDetails(page);
  await page.locator(".add-to-setlist-open").click();
  const panel = page.locator(".add-to-setlist-panel");
  await panel.locator(`.setlist-choice[data-setlist-id="${set.id}"]`).click();
  await expect(panel.locator(".added-to-setlist")).toContainText("Added 1 score to Lesson.");
  expect(await memberIdsOf(request, set.id)).toEqual([a.id]);

  // Twice is harmless, and says where it already is.
  await panel.locator(`.setlist-choice[data-setlist-id="${set.id}"]`).click();
  await expect(panel.locator(".added-to-setlist")).toContainText("Already in Lesson.");
  expect(await memberIdsOf(request, set.id)).toEqual([a.id]);

  await panel.locator(".new-setlist-name").fill("Encore");
  await panel.locator(".create-setlist-and-add").click();
  await expect(panel.locator(".added-to-setlist")).toContainText("Added 1 score to Encore.");

  await page.keyboard.press("Escape");
  await expect(panel).toHaveCount(0);
});

test("a member moves straight to the top or the bottom, and the order is written", async ({
  page,
  request,
}) => {
  const scores = [];
  for (const title of ["Alpha", "Bravo", "Charlie", "Delta"]) {
    scores.push(await uploadTitled(request, `order-${title}.musicxml`, title));
  }
  const [a, , , d] = scores;
  const set = await setlistOf(request, "Order", scores);

  await page.goto(`/#/setlists/${set.id}`);
  await expect(memberTitles(page)).toHaveText(["Alpha", "Bravo", "Charlie", "Delta"]);
  await expect(page.locator(`.member[data-score-id="${a.id}"] .reorder-top`)).toBeDisabled();
  await expect(page.locator(`.member[data-score-id="${d.id}"] .reorder-bottom`)).toBeDisabled();

  await page.locator(`.member[data-score-id="${d.id}"] .reorder-top`).click();
  await expect(memberTitles(page)).toHaveText(["Delta", "Alpha", "Bravo", "Charlie"]);
  await page.locator(`.member[data-score-id="${a.id}"] .reorder-bottom`).click();
  await expect(memberTitles(page)).toHaveText(["Delta", "Bravo", "Charlie", "Alpha"]);
  // Reachable by name too, for a screen reader.
  await page.getByRole("button", { name: "Move Delta to the bottom" }).click();
  await expect(memberTitles(page)).toHaveText(["Bravo", "Charlie", "Alpha", "Delta"]);

  await page.reload();
  await expect(memberTitles(page)).toHaveText(["Bravo", "Charlie", "Alpha", "Delta"]);
});

test("pieces that share a title are told apart by their folder", async ({ page, request }) => {
  const first = await uploadTitled(request, "same-one.musicxml", "Same");
  const second = await uploadScore(request, "same-two.musicxml", distinctCopy("same-two.musicxml"), {
    folder: "Uploads/Second",
    mimeType: "application/xml",
  });
  const renamed = await request.patch(`/api/scores/${second.id}`, { data: { title: "Same" } });
  expect(renamed.ok(), await renamed.text()).toBe(true);
  const unique = await uploadTitled(request, "unique.musicxml", "Unique");
  const set = await setlistOf(request, "Twins", []);

  await page.goto(`/#/setlists/${set.id}`);
  await page.locator(".add-scores").click();
  const candidate = (score) => page.locator(`.add-candidate[data-score-id="${score.id}"]`);
  await expect(candidate(first).locator(".candidate-where")).toHaveText("Uploads/");
  await expect(candidate(second).locator(".candidate-where")).toHaveText("Uploads/Second/");
  await expect(candidate(unique).locator(".candidate-where")).toHaveCount(0);

  for (const score of [first, second]) {
    await candidate(score).locator(".add-candidate-btn").click();
    await expect(page.locator(`.member[data-score-id="${score.id}"]`)).toBeVisible();
  }
  await expect(page.locator(`.member[data-score-id="${first.id}"] .member-where`)).toHaveText("Uploads/");
  await expect(page.locator(`.member[data-score-id="${second.id}"] .member-where`)).toHaveText(
    "Uploads/Second/",
  );
});

test("a setlist deleted mid-walk ends the walk and says so", async ({ page, request }) => {
  const a = await uploadTitled(request, "gone-a.musicxml", "Alpha");
  const b = await uploadTitled(request, "gone-b.musicxml", "Bravo");
  const set = await setlistOf(request, "Gig", [a, b]);

  await page.goto(`/#/score/${a.id}?setlist=${set.id}`);
  await expect(position(page)).toHaveText("1 of 2 · Gig");
  const del = await request.delete(`/api/setlists/${set.id}`);
  expect(del.ok(), await del.text()).toBe(true);

  // Next asks again before it moves, and finds nothing to walk.
  await page.locator(".walk-next").click();
  await expect(page.locator("header .walk-position")).toHaveText("That setlist is gone.");
  await expect(page.locator(".setlist-walk")).toHaveCount(0);
  await expect(page).toHaveURL(walkUrl(set.id, a.id));
  await page.keyboard.press("]");
  await expect(page).toHaveURL(walkUrl(set.id, a.id));
});

test("a member taken out mid-walk is stepped over, and so is the score on screen", async ({
  page,
  request,
}) => {
  const a = await uploadTitled(request, "out-a.musicxml", "Alpha");
  const b = await uploadTitled(request, "out-b.musicxml", "Bravo");
  const c = await uploadTitled(request, "out-c.musicxml", "Charlie");
  const set = await setlistOf(request, "Gig", [a, b, c]);

  await page.goto(`/#/score/${a.id}?setlist=${set.id}`);
  await expect(position(page)).toHaveText("1 of 3 · Gig");
  // Bravo leaves the setlist while Alpha is being played.
  await request.delete(`/api/setlists/${set.id}/scores/${b.id}`);
  await page.locator(".walk-next").click();
  await expect(page).toHaveURL(walkUrl(set.id, c.id));
  await expect(position(page)).toHaveText("2 of 2 · Gig");

  // The piece on screen leaves: the walk steps on from where it stood.
  await page.locator(".walk-prev").click();
  await expect(page).toHaveURL(walkUrl(set.id, a.id));
  await expect(position(page)).toHaveText("1 of 2 · Gig");
  await request.delete(`/api/setlists/${set.id}/scores/${a.id}`);
  await page.locator(".walk-next").click();
  await expect(page).toHaveURL(walkUrl(set.id, c.id));
  await expect(position(page)).toHaveText("1 of 1 · Gig");
});

test.describe("walking a setlist in gig mode", () => {
  test.use({ viewport: { width: 1280, height: 800 } });

  test("the gig HUDs say where the walk is and step to the next piece", async ({ page, request }) => {
    const pdf = await uploadPdf(request, "gig-walk.pdf", 2);
    const b = await uploadTitled(request, "gig-next.musicxml", "Bravo");
    const set = await setlistOf(request, "Stage", [pdf, b]);

    await page.goto(`/#/score/${pdf.id}?setlist=${set.id}`);
    await expect(pdfCanvases(page)).toHaveCount(2, { timeout: 30_000 });
    await page.keyboard.press("f");
    await expect(page.locator("header")).toHaveCount(0);

    // The PDF reader's HUD.
    const readerHud = page.locator(".hud .gig-walk");
    await expect(readerHud.locator(".gig-walk-position")).toHaveText("1 of 2");
    await expect(readerHud.locator(".gig-walk-prev")).toBeDisabled();
    await expect(readerHud.locator(".gig-walk-next")).toHaveText("Next: Bravo");
    await readerHud.locator(".gig-walk-next").click();
    await expect(page).toHaveURL(walkUrl(set.id, b.id));

    // Still in gig mode, now in the notation viewer's HUD.
    await expect(page.locator("header")).toHaveCount(0);
    const staffHud = page.locator(".gig-hud .gig-walk");
    await expect(staffHud.locator(".gig-walk-position")).toHaveText("2 of 2");
    await expect(staffHud.locator(".gig-walk-next")).toBeDisabled();
    await expect(staffHud.locator(".gig-walk-next")).toHaveText("Last score");
    await staffHud.locator(".gig-walk-prev").click();
    await expect(page).toHaveURL(walkUrl(set.id, pdf.id));
    await expect(page.locator(".hud .gig-walk .gig-walk-position")).toHaveText("1 of 2");

    // Outside a walk the HUD carries nothing of it.
    await page.keyboard.press("Escape");
    await expect(page.locator("header")).toHaveCount(1);
    await page.goto(`/#/score/${pdf.id}`);
    await expect(page.locator(".setlist-walk")).toHaveCount(0);
    await expect(pdfCanvases(page)).toHaveCount(2, { timeout: 30_000 });
    await page.keyboard.press("f");
    await expect(page.locator("header")).toHaveCount(0);
    await expect(page.locator(".hud")).toBeVisible();
    await expect(page.locator(".gig-walk")).toHaveCount(0);
  });
});

test("Option and AltGr brackets step too, but Cmd and Ctrl brackets do not", async ({ page, request }) => {
  const a = await uploadTitled(request, "mods-a.musicxml", "Alpha");
  const b = await uploadTitled(request, "mods-b.musicxml", "Bravo");
  const set = await setlistOf(request, "Keys", [a, b]);

  await page.goto(`/#/score/${a.id}?setlist=${set.id}`);
  await expect(position(page)).toHaveText("1 of 2 · Keys");
  // Cmd+[ is the browser's Back, and Ctrl alone is a browser shortcut.
  await page.keyboard.press("Meta+]");
  await page.keyboard.press("Control+]");
  await expect(position(page)).toHaveText("1 of 2 · Keys");
  await expect(page).toHaveURL(walkUrl(set.id, a.id));
  // Option on a Mac or iPad layout reports Alt.
  await page.keyboard.press("Alt+]");
  await expect(page).toHaveURL(walkUrl(set.id, b.id));
  await page.keyboard.press("Alt+[");
  await expect(page).toHaveURL(walkUrl(set.id, a.id));
});

test("a keyboard move keeps focus on the moved member", async ({ page, request }) => {
  const scores = [];
  for (const title of ["Alpha", "Bravo", "Charlie"]) {
    scores.push(await uploadTitled(request, `focus-${title}.musicxml`, title));
  }
  const c = scores[2];
  const set = await setlistOf(request, "Focus", scores);

  await page.goto(`/#/setlists/${set.id}`);
  await expect(memberTitles(page)).toHaveText(["Alpha", "Bravo", "Charlie"]);
  const row = page.locator(`.member[data-score-id="${c.id}"]`);
  await row.locator(".reorder-up").focus();
  await page.keyboard.press("Enter");
  await expect(memberTitles(page)).toHaveText(["Alpha", "Charlie", "Bravo"]);
  await expect(row.locator(".reorder-up")).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(memberTitles(page)).toHaveText(["Charlie", "Alpha", "Bravo"]);
  // Up is disabled at the top, so focus lands on the row's first usable button.
  await expect(row.locator(".reorder-down")).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(memberTitles(page)).toHaveText(["Alpha", "Charlie", "Bravo"]);
  await expect(row.locator(".reorder-down")).toBeFocused();
});

test("an add that stops part way says how many went in", async ({ page, request }) => {
  const scores = [];
  for (const title of ["Alpha", "Bravo", "Charlie"]) {
    scores.push(await uploadTitled(request, `part-${title}.musicxml`, title));
  }
  const set = await setlistOf(request, "Partial", []);
  let posts = 0;
  await page.route(`**/api/setlists/${set.id}/scores`, (route) => {
    if (route.request().method() !== "POST") return route.fallback();
    posts += 1;
    if (posts === 2) return route.fulfill({ status: 503, json: { detail: "The server is restarting." } });
    return route.fallback();
  });

  await page.goto("/#/");
  await page.locator(".organise-toggle").click();
  for (const score of scores) await page.locator(`.card[href="#/score/${score.id}"]`).click();
  await page.locator(".setlist-open").click();
  const dialog = page.locator(".add-to-setlist-dialog");
  await dialog.locator(`.setlist-choice[data-setlist-id="${set.id}"]`).click();
  await expect(dialog.locator(".add-to-setlist-error")).toHaveText(
    "The server is restarting. 1 score was added to Partial before that.",
  );
  expect(await memberIdsOf(request, set.id)).toEqual([scores[0].id]);
  // The list beside it is read again, so its count is the true one.
  await expect(dialog.locator(`.setlist-choice[data-setlist-id="${set.id}"]`)).toContainText("1 score");
});

test("a setlist's page says how many pieces it holds and how long they have been practised", async ({
  page,
  request,
}) => {
  const a = await uploadTitled(request, "summary-a.musicxml", "Alpha");
  const b = await uploadTitled(request, "summary-b.musicxml", "Bravo");
  const set = await setlistOf(request, "Recital", [a, b]);
  const logged = await request.post(`/api/scores/${a.id}/practice`, { data: { seconds: 1800 } });
  expect(logged.ok(), await logged.text()).toBe(true);
  const sessionId = (await logged.json()).session.id;
  try {
    await page.goto(`/#/setlists/${set.id}`);
    await expect(page.locator(".setlist-summary")).toHaveText("2 scores · 30m practised in all");
    await expect(page.locator(`.member[data-score-id="${b.id}"] .member-progress`)).toHaveText("not practised yet");
  } finally {
    // out-of-band-ok: teardown
    await request.delete(`/api/practice/sessions/${sessionId}`);
  }
});

test("deleting a setlist asks first, and Keep leaves it as it was", async ({ page, request }) => {
  const a = await upload(request, "kept-by-keep.musicxml");
  const set = await setlistOf(request, "Still here", [a]);

  await page.goto(`/#/setlists/${set.id}`);
  await page.locator(".delete-setlist").click();
  const question = page.getByRole("dialog", { name: "Delete this setlist?" });
  await expect(question).toBeVisible();
  await expect(question).toContainText("your scores are kept");
  await question.locator(".confirm-delete-no").click();
  await expect(question).toBeHidden();
  // Focus goes back to the button that asked.
  await expect(page.locator(".delete-setlist")).toBeFocused();
  await expect(members(page)).toHaveCount(1);
  const stillThere = await request.get(`/api/setlists/${set.id}`);
  expect(stillThere.ok()).toBe(true);
});

test("a delete the server refuses is said in the dialog that asked, and the setlist stays", async ({
  page,
  request,
}) => {
  const set = await setlistOf(request, "Refused", []);
  await page.route(`**/api/setlists/${set.id}`, (route) =>
    route.request().method() === "DELETE"
      ? route.fulfill({ status: 500, json: { detail: "The server is restarting." } })
      : route.fallback(),
  );

  await page.goto(`/#/setlists/${set.id}`);
  await page.locator(".delete-setlist").click();
  const question = page.getByRole("dialog", { name: "Delete this setlist?" });
  await question.locator(".confirm-delete-yes").click();
  await expect(question.getByRole("alert")).toHaveText("The server is restarting.");
  await expect(question).toBeVisible();
  await expect(page.locator(".setlist-title")).toHaveText("Refused");
  // Asked again, it starts without the old refusal.
  await question.locator(".confirm-delete-no").click();
  await page.locator(".delete-setlist").click();
  await expect(question).toBeVisible();
  await expect(question.getByRole("alert")).toHaveCount(0);
  expect((await request.get(`/api/setlists/${set.id}`)).ok()).toBe(true);
});
