// The library as a place to start. Sorts before zz*.spec.js, which expect an
// empty library, so each test removes its scores, sessions and setlists.
import fs from "node:fs";
import path from "node:path";

import { expect, test } from "@playwright/test";

import { localDay } from "../../src/lib/practice.js";
import { buildMultiPagePdf, engravedFixture } from "./support/files.js";
import {
  SCAN_DEADLINE_MS,
  emptyTheLibrary,
  libraryDir,
  refuseUnlessThrowaway,
  scanAndWait,
  uploadScore,
} from "./support/library.js";

const cards = (page) => page.locator("a.card");
const cardFor = (page, score) => page.locator(`a.card[href="#/score/${score.id}"]`);
const pane = (page) => page.getByRole("complementary", { name: "Selected score" });
const sections = (page) => page.getByRole("navigation", { name: "Library sections" });
const chip = (page, name) => sections(page).getByRole("button", { name });
// One of the pane's figures (pages, bars, bpm), by its label.
const figure = (page, label) =>
  pane(page).locator(".figures div", { has: page.locator("dt", { hasText: new RegExp(`^${label}$`) }) }).locator("dd");

// Distinct bytes per file: the scanner relinks identical bytes as one score.
const pdf = (n, pages = 1) => buildMultiPagePdf(pages, { width: 200 + n });

// A piece opened by its bare URL: the score page renames it for the tab on
// screen once it knows which that is (lib/folio.js).
const openedUrl = (score) => new RegExp(`#/score/${score.id}(/(read|play|proof))?$`);

let made = { sessions: [], setlists: [] };

async function logSession(request, score, data) {
  // On the browser's own day, so "today" means the same day to the page.
  const res = await request.post(`/api/scores/${score.id}/practice`, { data: { local_date: localDay(), ...data } });
  expect(res.ok(), await res.text()).toBe(true);
  made.sessions.push((await res.json()).session.id);
}

/** Takes `score`'s file out of the library and scans, so the score stays with
 * its file marked missing - what a folder tidied by hand leaves behind. */
async function loseFile(request, score) {
  fs.rmSync(path.join(libraryDir(), score.path));
  const status = await scanAndWait(request);
  expect(status.refused, JSON.stringify(status)).toBe(false);
  const row = await (await request.get(`/api/scores/${score.id}`)).json();
  expect(row.missing_since).toBeTruthy();
}

async function sleep(ms) {
  await new Promise((resolve) => setTimeout(resolve, ms));
}

/** An engraved PDF with six bars to check, transcribed here only if the upload's
 * own bulk pass (waited out first) didn't. */
async function uploadWithBarsToCheck(request) {
  const score = await uploadScore(request, "library-home-proof.pdf", fs.readFileSync(engravedFixture("defective_bars.pdf")), {
    mimeType: "application/pdf",
  });
  const deadline = Date.now() + SCAN_DEADLINE_MS;
  for (;;) {
    const scan = await (await request.get("/api/scan/status")).json();
    if (!scan.scanning && scan.transcribe_batch_started !== null) break;
    if (Date.now() > deadline) throw new Error("the scan never decided about a bulk pass");
    await sleep(100);
  }
  for (;;) {
    const batch = await (await request.get("/api/transcribe/batch/status")).json();
    if (!batch.running) break;
    if (Date.now() > deadline) throw new Error("the bulk transcription pass never finished");
    await sleep(100);
  }
  if ((await request.get(`/api/scores/${score.id}/transcription`)).status() === 404) {
    const res = await request.post(`/api/scores/${score.id}/transcribe`, { data: {} });
    expect(res.ok(), await res.text()).toBe(true);
  }
  return score;
}

test.beforeEach(async ({ request }) => {
  await refuseUnlessThrowaway(request);
  made = { sessions: [], setlists: [] };
});

test.afterEach(async ({ request }) => {
  for (const id of made.sessions) await request.delete(`/api/practice/sessions/${id}`);
  for (const id of made.setlists) await request.delete(`/api/setlists/${id}`);
  await emptyTheLibrary(request);
});

test("search heads the page and finds a piece by a tag it carries and by its key signature", async ({ page, request }) => {
  const tagged = await uploadScore(request, "Home Tagged.pdf", pdf(1));
  const keyed = await uploadScore(request, "Home Keyed.pdf", pdf(2));
  await request.patch(`/api/scores/${tagged.id}`, { data: { tags: ["qzv-home-fingerstyle"] } });
  await request.patch(`/api/scores/${keyed.id}`, { data: { key: 2 } });

  await page.goto("/#/");
  await expect(cards(page)).toHaveCount(2);
  const search = page.getByRole("searchbox", { name: "Search the library" });
  // It is the first thing on the page after the title and its two actions.
  await expect(search).toHaveAttribute("placeholder", "Find a score, composer, key or tag…");
  // A phone keyboard must not capitalise the first letter: "Em" or "Ab" as
  // the start of a title would read as a key and fill the list.
  await expect(search).toHaveAttribute("autocapitalize", "off");
  await expect(search).toHaveAttribute("autocorrect", "off");
  await expect(search).toHaveAttribute("spellcheck", "false");

  await search.fill("home-fingerstyle");
  await expect(cards(page)).toHaveCount(1);
  await expect(cardFor(page, tagged)).toBeVisible();

  // The way the library writes a signature, and a key name read as one.
  for (const words of ["2 sharps", "D major"]) {
    await search.fill(words);
    await expect(cards(page)).toHaveCount(1);
    await expect(cardFor(page, keyed)).toBeVisible();
  }

  // "/" comes back to the search from anywhere on the page.
  await search.fill("");
  await page.locator("h1").click();
  await page.keyboard.press("/");
  await expect(search).toBeFocused();
});

test("the chips count the whole library, and To proof narrows to the pieces with bars to check", async ({ page, request }) => {
  const plain = await uploadScore(request, "Home Plain.pdf", pdf(3));
  const proofed = await uploadWithBarsToCheck(request);

  await page.goto("/#/");
  await expect(cards(page)).toHaveCount(2);
  await expect(chip(page, /^All/)).toHaveAttribute("aria-pressed", "true");
  await expect(chip(page, /^All/)).toContainText("2");
  const toProof = chip(page, /To proof/);
  await expect(toProof).toContainText("1");
  // The piece says where it stands without being opened.
  await expect(cardFor(page, proofed).locator(".status-line")).toHaveText("6 bars to check");
  await expect(cardFor(page, plain).locator(".status-line")).toHaveText("No tab yet");

  await toProof.click();
  await expect(toProof).toHaveAttribute("aria-pressed", "true");
  await expect(chip(page, /^All/)).toHaveAttribute("aria-pressed", "false");
  await expect(cards(page)).toHaveCount(1);
  await expect(cardFor(page, proofed)).toBeVisible();

  // A search narrows the list, not the counts on the chips.
  await page.getByRole("searchbox", { name: "Search the library" }).fill("no such piece qzv");
  await expect(cards(page)).toHaveCount(0);
  await expect(toProof).toContainText("1");
  await expect(chip(page, /^All/)).toContainText("2");
});

test("beside the detail pane a click shows the piece there first, and a click on the piece shown opens it", async ({ page, request }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const first = await uploadScore(request, "Home Alpha.pdf", pdf(4, 3));
  const second = await uploadScore(request, "Home Beta.pdf", pdf(5));
  await request.patch(`/api/scores/${second.id}`, { data: { composer: "Osric Vandermeer", tempo: 72 } });

  await page.goto("/#/");
  await expect(cards(page)).toHaveCount(2);
  // The first piece is shown until another is chosen.
  await expect(pane(page).getByRole("heading", { level: 2 })).toHaveText(first.title);
  await expect(figure(page, "pages")).toHaveText("3");

  await cardFor(page, second).click();
  await expect(page).toHaveURL(/#\/$/);
  await expect(pane(page).getByRole("heading", { level: 2 })).toHaveText(second.title);
  // Said aloud, since a press that only shows the piece changes nothing a
  // screen reader would otherwise mention.
  await expect(pane(page).locator('[aria-live="polite"]')).toHaveText(`Showing ${second.title}`);
  await expect(pane(page)).toContainText("Osric Vandermeer");
  await expect(figure(page, "bpm")).toHaveText("72");
  await expect(pane(page)).toContainText("No tab yet");
  await expect(cardFor(page, second)).toHaveAttribute("aria-current", "true");
  const open = pane(page).getByRole("link", { name: "Read", exact: true });
  await expect(open).toHaveAttribute("href", `#/score/${second.id}/read`);

  await cardFor(page, second).click();
  await expect(page).toHaveURL(openedUrl(second));
});

test("beside the detail pane, Enter on a piece opens it at once, as a link does", async ({ page, request }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await uploadScore(request, "Home Gamma.pdf", pdf(18));
  const second = await uploadScore(request, "Home Zeta.pdf", pdf(19));

  await page.goto("/#/");
  await expect(cards(page)).toHaveCount(2);
  // Not the piece the pane shows: a pointer's press would only show it.
  await expect(pane(page).getByRole("heading", { level: 2 })).not.toHaveText(second.title);
  await cardFor(page, second).focus();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(openedUrl(second));
});

test("on a phone there is no pane, and a click on a piece opens it", async ({ page, request }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const score = await uploadScore(request, "Home Phone.pdf", pdf(6));

  await page.goto("/#/");
  await expect(cardFor(page, score)).toBeVisible();
  await expect(pane(page)).toHaveCount(0);
  // The order's label is out of sight here, but still its name.
  await expect(page.getByRole("combobox", { name: "Sort" })).toBeVisible();
  await cardFor(page, score).click();
  await expect(page).toHaveURL(openedUrl(score));
});

test("the pane shows the tab's bars, and Start checking opens the piece beside its page", async ({ page, request }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const score = await uploadWithBarsToCheck(request);

  await page.goto("/#/");
  await expect(pane(page).getByRole("heading", { level: 2 })).toHaveText(score.title);
  const strip = pane(page).getByRole("toolbar", { name: "Bars of the tab" });
  await expect(strip.getByRole("button")).toHaveCount(8);
  await expect(strip.getByRole("button", { name: "Bar 1, to check" })).toBeVisible();
  await expect(strip.getByRole("button", { name: "Bar 4, unchecked" })).toBeVisible();
  await expect(pane(page)).toContainText("6 bars to check");
  await expect(pane(page)).toContainText("0 of 8 checked");

  // Whatever view the piece was last shown in: here, the page alone.
  await page.evaluate(() => localStorage.setItem("fermata.layout", "pdf"));
  await pane(page).getByRole("link", { name: "Start checking" }).click();
  await expect(page).toHaveURL(new RegExp(`#/score/${score.id}/proof$`));
  await expect(page.locator('.folio-tab[data-tab="proof"]')).toHaveClass(/\bon\b/);
  // The Proof tab's desk: the first bar to check, cut from its page.
  await expect(page.locator("[data-proof-desk]")).toHaveAttribute("data-desk-bar", "1", { timeout: 30_000 });
  await expect(page.locator("[data-proof-desk] .desk-crop")).toBeVisible({ timeout: 15_000 });
});

test("each way the pane opens a piece is a link to that tab of it, and a notation file is offered Play and Practice", async ({
  page,
  request,
}) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const score = await uploadWithBarsToCheck(request);
  const notation = await uploadScore(
    request,
    "home-notation.musicxml",
    fs.readFileSync(engravedFixture("notation_only.musicxml")),
    { mimeType: "application/xml" },
  );

  await page.goto("/#/");
  // A press on the piece the pane already shows would open it, so only the
  // other is pressed.
  const shown = pane(page).getByRole("heading", { level: 2 });
  await expect(shown).toHaveText(/\S/);
  if ((await shown.textContent()).trim() !== score.title) await cardFor(page, score).click();
  await expect(shown).toHaveText(score.title);
  // Links, so a click that opens a new tab does; each straight to its tab.
  const targets = {
    Read: "read",
    Play: "play",
    Proof: "proof",
    "Start checking": "proof",
    Practice: "practice",
  };
  for (const [name, tab] of Object.entries(targets)) {
    await expect(pane(page).getByRole("link", { name, exact: true })).toHaveAttribute(
      "href",
      `#/score/${score.id}/${tab}`,
    );
  }

  // A notation file has no page to read from or check against.
  await cardFor(page, notation).click();
  await expect(pane(page).getByRole("heading", { level: 2 })).toHaveText(notation.title);
  await expect(pane(page).getByRole("link", { name: "Play", exact: true })).toHaveAttribute(
    "href",
    `#/score/${notation.id}/play`,
  );
  await expect(pane(page).getByRole("link", { name: "Practice", exact: true })).toHaveAttribute(
    "href",
    `#/score/${notation.id}/practice`,
  );
  for (const name of ["Read", "Proof", "Start checking"]) {
    await expect(pane(page).getByRole("link", { name, exact: true })).toHaveCount(0);
  }
  await pane(page).getByRole("link", { name: "Play", exact: true }).click();
  await expect(page).toHaveURL(new RegExp(`#/score/${notation.id}/play$`));
  await expect(page.locator('.folio-tab[data-tab="play"]')).toHaveClass(/\bon\b/);
});

test("the pane says which folder and setlists a piece is also in, and a folder narrows the library to it", async ({ page, request }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const score = await uploadScore(request, "Home Setlisted.pdf", pdf(7));
  const other = await uploadScore(request, "Home Elsewhere.pdf", pdf(8), { folder: "Home Other" });
  const setlist = await (await request.post("/api/setlists", { data: { name: "Home gig" } })).json();
  made.setlists.push(setlist.id);
  await request.post(`/api/setlists/${setlist.id}/scores`, { data: { score_id: score.id } });

  await page.goto("/#/");
  await cardFor(page, score).click();
  await expect(pane(page).getByRole("heading", { level: 2 })).toHaveText(score.title);
  await expect(pane(page).getByRole("link", { name: "Home gig" })).toHaveAttribute("href", `#/setlists/${setlist.id}`);

  await pane(page).getByRole("button", { name: "Uploads" }).click();
  await expect(chip(page, /^Uploads/)).toHaveAttribute("aria-pressed", "true");
  await expect(cardFor(page, other)).toHaveCount(0);
  await expect(page.locator(".collection-bar")).toContainText("Uploads");
});

test("the pane's last bars and tempo come from one session, not one from each of two", async ({ page, request }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const score = await uploadScore(request, "Home Sittings.pdf", pdf(24));
  await logSession(request, score, { seconds: 600, from_bar: 12, to_bar: 16, tempo_bpm: 60 });
  await logSession(request, score, { seconds: 300, tempo_bpm: 90 });

  await page.goto("/#/");
  await expect(pane(page).getByRole("heading", { level: 2 })).toHaveText(score.title);
  // The newest session set a tempo and no bars: its tempo, under its own name.
  await expect(figure(page, "last tempo")).toHaveText("90 bpm");
  await expect(pane(page).locator(".practice-panel")).not.toContainText("bars 12-16");
});

test("on a phone, a chip reached by Tab comes fully into view, clear of the fade, and a press leaves the row where it is", async ({ page, request }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await uploadScore(request, "Home Chips.pdf", pdf(25));
  await page.goto("/#/");
  await expect(cards(page)).toHaveCount(1);
  const row = sections(page);
  const scrolled = () => row.evaluate((el) => el.scrollLeft);
  const rowPad = await row.evaluate((el) => parseFloat(getComputedStyle(el).paddingRight));
  const rowBox = await row.boundingBox();
  // The chip the row's edge cuts off, before anything has moved it.
  const cut = chip(page, /To proof/);
  const cutBox = await cut.boundingBox();
  expect(await scrolled()).toBe(0);
  expect(cutBox.x + cutBox.width, "the chip runs past the row's edge").toBeGreaterThan(rowBox.x + rowBox.width);

  // Reached by Tab from the search, it comes clear of the fade, ring and all.
  await page.getByRole("searchbox", { name: "Search the library" }).focus();
  for (let i = 0; i < 4; i++) await page.keyboard.press("Tab");
  await expect(cut).toBeFocused();
  let last = -1;
  await expect
    .poll(async () => {
      const now = await scrolled();
      const still = now === last && now > 0;
      last = now;
      return still;
    })
    .toBe(true);
  const box = await cut.boundingBox();
  const ring = 4; // the focus ring: 2px drawn 2px out
  expect(box.x - ring, "the ring's left edge is inside the row").toBeGreaterThanOrEqual(rowBox.x);
  expect(box.x + box.width + ring, "the chip and its ring stop clear of the fade").toBeLessThanOrEqual(
    rowBox.x + rowBox.width - rowPad,
  );
  expect(box.y - ring, "the ring's top is not cut off").toBeGreaterThanOrEqual(rowBox.y);
  expect(box.y + box.height + ring, "the ring's foot is not cut off").toBeLessThanOrEqual(rowBox.y + rowBox.height);

  // Pressed with a pointer instead, the same chip leaves the row where it is.
  await page.reload();
  await expect(cards(page)).toHaveCount(1);
  expect(await scrolled()).toBe(0);
  await page.mouse.click(cutBox.x + 12, cutBox.y + cutBox.height / 2);
  await expect(cut).toHaveAttribute("aria-pressed", "true");
  expect(await scrolled(), "a pointer's press slid the row").toBe(0);
});

test("the list shows each piece as a row with its status and when it was last played, and stays a list after a reload", async ({ page, request }) => {
  const played = await uploadScore(request, "Home Played.pdf", pdf(9));
  const unplayed = await uploadScore(request, "Home Unplayed.pdf", pdf(10));
  await logSession(request, played, { seconds: 600 });

  await page.goto("/#/");
  await expect(cards(page)).toHaveCount(2);
  await page.getByRole("radiogroup", { name: "Show as" }).getByRole("radio", { name: "List" }).click();
  await expect(page.locator(".grid.as-list")).toBeVisible();
  await expect(page.locator("a.card.row")).toHaveCount(2);
  await expect(cardFor(page, played)).toContainText("No tab yet");
  await expect(cardFor(page, played).locator(".practiced")).toHaveText("Today");
  await expect(cardFor(page, unplayed).locator(".practiced")).toHaveCount(0);

  await page.reload();
  await expect(page.locator("a.card.row")).toHaveCount(2);
  await expect(page.getByRole("radio", { name: "List" })).toHaveAttribute("aria-checked", "true");
});

test("in the order last played, pieces fall under when they were played", async ({ page, request }) => {
  const earlier = await uploadScore(request, "Home Aaa Unplayed.pdf", pdf(11));
  const today = await uploadScore(request, "Home Zzz Played.pdf", pdf(12));
  await logSession(request, today, { seconds: 300 });

  await page.goto("/#/");
  await expect(cards(page).first()).toHaveAttribute("href", `#/score/${earlier.id}`);
  await page.locator("select.sort-select").selectOption("played");
  await expect(cards(page).first()).toHaveAttribute("href", `#/score/${today.id}`);
  await expect(page.locator(".group-head")).toHaveText(["Today", "Not played yet"]);
});

test("Continue picks up the last piece played where it was left, and Resume opens it", async ({ page, request }) => {
  const score = await uploadScore(request, "Home Continue.pdf", pdf(13, 4));
  await request.patch(`/api/scores/${score.id}`, { data: { last_page: 3 } });
  await logSession(request, score, { seconds: 900, from_bar: 12, to_bar: 16, tempo_bpm: 76 });

  await page.goto("/#/");
  const card = page.getByRole("region", { name: score.title });
  await expect(card).toContainText("Continue");
  await expect(card).toContainText("Page 3 of 4 · bars 12-16 at 76 bpm · played today");
  // Not one of the library's pieces: the grid still counts one.
  await expect(cards(page)).toHaveCount(1);

  // Narrowing the library puts it away: it is not one of the results.
  await page.getByRole("searchbox", { name: "Search the library" }).fill("Home");
  await expect(card).toHaveCount(0);
  await page.getByRole("searchbox", { name: "Search the library" }).fill("");
  await card.getByRole("link", { name: "Resume" }).click();
  await expect(page).toHaveURL(openedUrl(score));
});

test("Continue still finds the last piece played after a run of drills logged since", async ({ page, request }) => {
  const score = await uploadScore(request, "Home Before Drills.pdf", pdf(20));
  await logSession(request, score, { seconds: 600, from_bar: 3, to_bar: 6 });
  // More drill sessions, with no piece, than the card reads sessions.
  for (let i = 0; i < 21; i++) {
    const res = await request.post("/api/practice/sessions", {
      data: { activity: "fretboard", seconds: 60, local_date: localDay() },
    });
    expect(res.ok(), await res.text()).toBe(true);
    made.sessions.push((await res.json()).id);
  }

  await page.goto("/#/");
  const card = page.getByRole("region", { name: score.title });
  await expect(card).toContainText("Bars 3-6 · played today");
});

test("Continue offers the piece played before when the last one's file has gone", async ({ page, request }) => {
  const earlier = await uploadScore(request, "Home Earlier.pdf", pdf(21));
  const latest = await uploadScore(request, "Home Latest.pdf", pdf(22));
  await logSession(request, earlier, { seconds: 600 });
  await logSession(request, latest, { seconds: 600 });
  await loseFile(request, latest);

  await page.goto("/#/");
  await expect(cardFor(page, latest).locator(".missing-flag")).toBeVisible();
  await expect(page.getByRole("region", { name: earlier.title })).toContainText("Continue");
  await expect(page.getByRole("region", { name: latest.title })).toHaveCount(0);
});

test("Continue goes once its piece is moved to the trash from the page", async ({ page, request }) => {
  const score = await uploadScore(request, "Home Trashed.pdf", pdf(17));
  await logSession(request, score, { seconds: 300 });

  await page.goto("/#/");
  const card = page.getByRole("region", { name: score.title });
  await expect(card).toBeVisible();
  await page.locator(".organise-toggle").click();
  await cardFor(page, score).click();
  await page.locator(".delete-open").click();
  // A dialog has the page's attention: "/" leaves the search alone under it.
  await page.keyboard.press("/");
  await expect(page.getByRole("searchbox", { name: "Search the library" })).not.toBeFocused();
  await page.locator(".dialog.delete .delete-apply").click();
  await expect(page.locator(".notice")).toContainText("Moved 1 score to the trash");
  await expect(card).toHaveCount(0);
});

test("Filters says how many are set, and clears them", async ({ page, request }) => {
  const a = await uploadScore(request, "Home Filter A.pdf", pdf(14));
  await uploadScore(request, "Home Filter B.pdf", pdf(15));
  await request.patch(`/api/scores/${a.id}`, { data: { difficulty: 4 } });

  await page.goto("/#/");
  await expect(cards(page)).toHaveCount(2);
  const filters = page.locator("button.filters-toggle");
  await expect(filters).toHaveAttribute("aria-expanded", "false");
  await expect(page.locator("select.difficulty-filter")).toHaveCount(0);

  await filters.click();
  await page.locator("select.difficulty-filter").selectOption("4");
  await expect(cards(page)).toHaveCount(1);
  await expect(filters.locator(".filter-count")).toHaveText("1");

  await page.getByRole("button", { name: "Clear filters" }).click();
  await expect(cards(page)).toHaveCount(2);
  await expect(filters.locator(".filter-count")).toHaveCount(0);
});

// The contrast of an element's text against what it is drawn on, as
// rendered - the same measure as token-contrast.spec.js's.
function renderedContrast(locator) {
  return locator.evaluate((el) => {
    const parse = (c) => {
      const m = c.match(/[\d.]+/g).map(Number);
      return { r: m[0], g: m[1], b: m[2], a: m[3] ?? 1 };
    };
    const over = (top, under) => ({
      r: top.r * top.a + under.r * (1 - top.a),
      g: top.g * top.a + under.g * (1 - top.a),
      b: top.b * top.a + under.b * (1 - top.a),
      a: 1,
    });
    const luminance = ({ r, g, b }) => {
      const lin = (c) => ((c /= 255) <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
      return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
    };
    let opacity = 1;
    for (let n = el; n; n = n.parentElement) opacity *= Number(getComputedStyle(n).opacity);
    const layers = [];
    for (let n = el; n; n = n.parentElement) {
      const bg = parse(getComputedStyle(n).backgroundColor);
      if (bg.a > 0) layers.push(bg);
      if (bg.a >= 1) break;
    }
    let backdrop = layers.pop() ?? { r: 255, g: 255, b: 255, a: 1 };
    while (layers.length) backdrop = over(layers.pop(), backdrop);
    const ink = parse(getComputedStyle(el).color);
    const front = over({ ...ink, a: ink.a * opacity }, backdrop);
    const [hi, lo] = [luminance(front), luminance(backdrop)].sort((x, y) => y - x);
    return Math.floor(((hi + 0.05) / (lo + 0.05)) * 1000) / 1000;
  });
}

/** Resolves once `locator`'s button, and everything in it, has finished
 * easing to its new colours: a reading taken mid-fade is of neither state. */
function settled(locator) {
  return locator.evaluate((el) => {
    const host = el.closest("button") ?? el;
    return Promise.all(host.getAnimations({ subtree: true }).map((a) => a.finished));
  });
}

test("as drawn: the library's quieter words reach 4.5:1 in each look, on a chip that is on too", async ({ page, request }) => {
  const played = await uploadScore(request, "Home Contrast.pdf", pdf(16));
  const shelved = { folder: "Home Shelf" };
  await uploadScore(request, "home-contrast.musicxml", fs.readFileSync(engravedFixture("notation_only.musicxml")), shelved);
  const lost = await uploadScore(request, "Home Lost.pdf", pdf(23), shelved);
  await logSession(request, played, { seconds: 120 });
  // A file gone from the folder, so its chip says how many are missing.
  await loseFile(request, lost);

  await page.goto("/#/");
  await expect(cards(page)).toHaveCount(3);
  const shelf = chip(page, /^Home Shelf/);
  await expect(shelf).toContainText("1 missing");
  const quiet = {
    "a piece with no tab": page.locator('.status-line[data-status="none"]').first(),
    "when it was played": page.locator(".card .practiced").first(),
    "a typeset cover's kind": page.locator(".sheet-icon .cover-type").first(),
    "how many pieces": page.locator(".result-count"),
    "a folder's count": shelf.locator(".collection-count"),
    "a folder's missing files": shelf.locator(".missing-count"),
  };
  for (const look of ["practice", "paper"]) {
    await page.evaluate((l) => (document.documentElement.dataset.theme = l), look);
    for (const [what, locator] of Object.entries(quiet)) {
      await expect(locator, what).toBeVisible();
      await settled(locator);
      expect(await renderedContrast(locator), `${look}: ${what}`).toBeGreaterThanOrEqual(4.5);
    }
    // The same figures on the chip once it is on: on paper the chip is ink.
    await shelf.click();
    await expect(shelf).toHaveAttribute("aria-pressed", "true");
    for (const what of ["a folder's count", "a folder's missing files"]) {
      await settled(quiet[what]);
      expect(await renderedContrast(quiet[what]), `${look}: ${what}, on a chip that is on`).toBeGreaterThanOrEqual(4.5);
    }
    await shelf.click();
    await expect(shelf).toHaveAttribute("aria-pressed", "false");
  }
  await page.evaluate(() => (document.documentElement.dataset.theme = "practice"));
});

test("the library leaves the places in the main nav to the main nav", async ({ page }) => {
  await page.goto("/#/");
  await expect(sections(page)).toBeVisible();
  const library = page.locator(".layout");
  for (const href of ["#/practice", "#/setlists", "#/metronome", "#/ear-training", "#/fretboard", "#/chords", "#/settings"]) {
    await expect(library.locator(`a[href="${href}"]`), href).toHaveCount(0);
  }
  // Its own sections are all still there.
  for (const name of [/^All/, /^Recent/, /^Favourites/, /To proof/, /^Needs attention/, /^Duplicates/, /^Trash/]) {
    await expect(chip(page, name)).toBeVisible();
  }
});
