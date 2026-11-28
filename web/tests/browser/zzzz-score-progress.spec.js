// A piece's progress page (figures in test_score_progress_api.py). Sorts late:
// it puts scores in the library, which the specs before it refuse.
import { expect, test } from "@playwright/test";

import { addDays, localDay } from "../../src/lib/practice.js";
import { distinctCopy } from "./support/files.js";
import { emptyTheLibrary, refuseUnlessThrowaway, uploadScore } from "./support/library.js";

const today = localDay();

/** A distinct score, with its scan waited out so a later delete isn't refused. */
const upload = (request, name) => uploadScore(request, name, distinctCopy(name), { mimeType: "application/xml" });

/** One session against a piece; await it before navigating. */
async function practise(request, scoreId, body) {
  const res = await request.post(`/api/scores/${scoreId}/practice`, { data: body });
  expect(res.ok(), await res.text()).toBe(true);
  return res.json();
}

/** The library, and every session, goal and preset the suite has recorded. */
async function emptyTheLibraryAndHistory(request) {
  await emptyTheLibrary(request);
  const sessions = (await (await request.get("/api/practice/sessions?limit=1000")).json())
    .sessions;
  for (const session of sessions) await request.delete(`/api/practice/sessions/${session.id}`);
  const goals = (await (await request.get(`/api/practice/goals?today=${today}`)).json()).goals;
  for (const goal of goals) await request.delete(`/api/practice/goals/${goal.id}`);
  // Presets last, once no session refers to one. Every preset goes, since the
  // suite shares one database.
  for (const preset of await (await request.get("/api/trainer/presets")).json()) {
    await request.delete(`/api/trainer/presets/${preset.id}`);
  }
}

test.beforeEach(async ({ request }) => {
  await refuseUnlessThrowaway(request, {
    allowed: (s) => s.missing_since || s.path.startsWith("Uploads/"),
    because: "this file empties the library",
  });
  await emptyTheLibraryAndHistory(request);
});

test.afterAll(async ({ request }) => {
  await emptyTheLibraryAndHistory(request);
});

const headline = (page) => page.locator(".headline");
const tempoTotal = (page) => page.locator(".tempo-total");
const tempoValues = (page) => page.locator(".tempo-value");
const tempoPoints = (page) => page.locator(".tempo-point");
const sessions = (page) => page.locator(".session-list .session");

async function open(page, scoreId) {
  await page.goto(`/#/score/${scoreId}/practice`);
  await expect(page.locator(".score-progress")).toBeVisible();
}

test("a piece nobody has played says so, instead of showing a screen of noughts", async ({
  page,
  request,
}) => {
  // The server says which this is (`practised`), so the page needn't guess from a zero.
  const score = await upload(request, "progress-untouched.musicxml");
  await open(page, score.id);

  await expect(page.locator(".nothing-yet")).toBeVisible();
  await expect(page.locator(".nothing-yet")).toContainText("No practice logged against this score yet");
  await expect(headline(page)).toHaveCount(0);
  await expect(page.locator(".history-strip")).toHaveCount(0);
  await expect(page.locator(".tempo-chart")).toHaveCount(0);
  await expect(page.locator(".session-list")).toHaveCount(0);
  await expect(page.locator(".open-score")).toHaveAttribute("href", `#/score/${score.id}`);
});

test("the whole record and the window are stated separately, in words and in figures", async ({
  page,
  request,
}) => {
  const score = await upload(request, "progress-totals.musicxml");
  await practise(request, score.id, { seconds: 1500, local_date: today });
  await practise(request, score.id, { seconds: 2100, local_date: addDays(today, -2) });
  await open(page, score.id);

  // 25m + 35m.
  await expect(headline(page)).toHaveText("2 sessions, 1h in total");
  await expect(page.locator(".window-total")).toHaveText("2 days, 1h in the last 90 days");
  // "Last played" has no window; it reads the whole record.
  await expect(page.locator(".last-practised")).toContainText("Last practised");
  // Ninety columns, one per day, empty days included.
  await expect(page.locator(".history-strip .history-day")).toHaveCount(90);
  await expect(
    page.locator(`.history-strip .history-day[data-day="${today}"]`),
  ).toHaveAttribute("data-seconds", "1500");
  await expect(
    page.locator(`.history-strip .history-day[data-day="${addDays(today, -1)}"]`),
  ).toHaveAttribute("data-seconds", "0");
});

test("one session at a tempo is drawn as one session and not as a trend", async ({
  page,
  request,
}) => {
  const score = await upload(request, "progress-one-tempo.musicxml");
  await practise(request, score.id, {
    seconds: 1200,
    local_date: today,
    tempo_bpm: 90,
    target_tempo_bpm: 120,
  });
  await open(page, score.id);

  await expect(tempoTotal(page)).toContainText("One session is not a progression");
  await expect(tempoPoints(page)).toHaveCount(1);
  // No line: one point would read as the start of a climb.
  await expect(page.locator(".tempo-line")).toHaveCount(0);
  await expect(tempoValues(page)).toHaveText(["90"]);
});

test("several tempo points are drawn in the order they happened, with their values in the page", async ({
  page,
  request,
}) => {
  const score = await upload(request, "progress-tempo-ladder.musicxml");
  // Logged newest first, so insertion order would come out backwards.
  await practise(request, score.id, {
    seconds: 900,
    local_date: today,
    tempo_bpm: 120,
    target_tempo_bpm: 120,
  });
  await practise(request, score.id, { seconds: 900, local_date: addDays(today, -10), tempo_bpm: 100 });
  await practise(request, score.id, { seconds: 900, local_date: addDays(today, -20), tempo_bpm: 80 });
  await open(page, score.id);

  await expect(tempoTotal(page)).toHaveText("3 sessions with a tempo");
  // Oldest first, every value as text: no hovering at a music stand.
  await expect(tempoValues(page)).toHaveText(["80", "100", "120"]);
  await expect(page.locator(".tempo-line")).toHaveCount(1);
  await expect(page.locator(".tempo-target")).toHaveText("Working towards 120 bpm");
  await expect(page.locator(".target-label")).toContainText("120");
  // Only the session that reached its target is marked.
  await expect(page.locator(".tempo-point.reached")).toHaveCount(1);
  await expect(page.locator(".tempo-point.reached")).toHaveAttribute("data-bpm", "120");
});

test("the time splits between section work and run-throughs, and the unstated stays visible", async ({
  page,
  request,
}) => {
  const score = await upload(request, "progress-modes.musicxml");
  await practise(request, score.id, { seconds: 900, local_date: today, mode: "section" });
  await practise(request, score.id, { seconds: 300, local_date: today, mode: "run_through" });
  await practise(request, score.id, { seconds: 120, local_date: today });
  await open(page, score.id);

  await expect(page.locator('.split li[data-mode="section"] .split-value')).toHaveText("15m");
  await expect(page.locator('.split li[data-mode="run_through"] .split-value')).toHaveText("5m");
  await expect(page.locator('.split li[data-mode="unstated"] .split-label')).toHaveText(
    "Not stated",
  );
});

test("the sessions arrive with whatever was written about them", async ({ page, request }) => {
  const score = await upload(request, "progress-notes.musicxml");
  await practise(request, score.id, {
    seconds: 1800,
    local_date: today,
    note: "left hand shape at bar 34 still collapsing",
    from_bar: 30,
    to_bar: 38,
    tempo_bpm: 88,
    target_tempo_bpm: 120,
    mode: "section",
  });
  await open(page, score.id);

  await expect(sessions(page)).toHaveCount(1);
  await expect(page.locator(".session-note")).toHaveText(
    "left hand shape at bar 34 still collapsing",
  );
  await expect(page.locator(".session-extra")).toContainText("bars 30-38");
  await expect(page.locator(".session-extra")).toContainText("88 bpm, aiming at 120");
});

test("a goal set about this piece appears with its intent and its counts", async ({
  page,
  request,
}) => {
  const score = await upload(request, "progress-goal.musicxml");
  const goal = await request.post(`/api/practice/goals?today=${today}`, {
    data: {
      target_days: 3,
      scope: "score",
      score_id: score.id,
      intent: "the awkward middle section",
    },
  });
  expect(goal.ok(), await goal.text()).toBe(true);
  await practise(request, score.id, { seconds: 1200, local_date: today });
  await open(page, score.id);

  const shown = page.locator(".goal");
  await expect(shown).toHaveCount(1);
  await expect(shown.locator(".goal-intent")).toHaveText("the awkward middle section");
  // The count only: no percentage or grade.
  await expect(shown.locator(".statement-text")).toHaveText("1 of 3 planned days");
});

test("this view is reachable from the score itself", async ({ page, request }) => {
  // The other tests open the URL directly; this one gets there from the score.
  const score = await upload(request, "progress-from-viewer.musicxml");
  await practise(request, score.id, { seconds: 600, local_date: today });

  await page.goto(`/#/score/${score.id}`);
  const link = page.locator(".history-link");
  await expect(link).toBeVisible();
  await link.click();
  await expect(page.locator(".score-progress")).toBeVisible();
  await expect(headline(page)).toHaveText("1 session, 10m in total");
});

test("a piece in the trash keeps every hour and stops being a way into the library", async ({
  page,
  request,
}) => {
  // The hours still count, but nothing links into the deleted piece.
  const score = await upload(request, "progress-deleted.musicxml");
  await practise(request, score.id, { seconds: 2700, local_date: today, tempo_bpm: 90 });

  await open(page, score.id);
  await expect(headline(page)).toHaveText("1 session, 45m in total");
  await expect(page.locator(`a[href="#/score/${score.id}"]`)).toHaveCount(1);

  const deleted = await request.delete(`/api/scores/${score.id}`);
  expect(deleted.ok(), await deleted.text()).toBe(true);

  await page.reload();
  await expect(page.locator(".score-progress")).toBeVisible();
  await expect(page.locator(".deleted-mark")).toHaveText("deleted");
  await expect(headline(page)).toHaveText("1 session, 45m in total");
  await expect(sessions(page)).toHaveCount(1);
  await expect(tempoPoints(page)).toHaveCount(1);
  await expect(page.locator(`a[href="#/score/${score.id}"]`)).toHaveCount(0);
  await expect(page.locator(".open-score")).toHaveCount(0);
});

test("a session logged under a named scope shows that scope's name on this piece's row too", async ({
  page,
  request,
}) => {
  // This page fetches presets separately from Practice.svelte, so the label is
  // checked here too.
  const score = await upload(request, "progress-preset-label.musicxml");
  const preset = await request.post("/api/trainer/presets", {
    data: { name: "Top two, fifth position", start_fret: 5, end_fret: 9, strings: [1, 2] },
  });
  expect(preset.ok(), await preset.text()).toBe(true);
  const presetId = (await preset.json()).id;

  await practise(request, score.id, {
    seconds: 120,
    local_date: today,
    activity: "fretboard",
    preset_id: presetId,
  });
  await open(page, score.id);

  await expect(sessions(page)).toHaveCount(1);
  await expect(sessions(page).first().locator(".session-extra")).toContainText(
    "Top two, fifth position",
  );
});

test("a failing presets fetch drops the scope label, not this piece's practice history", async ({
  page,
  request,
}) => {
  // A presets failure must lose only the label, not the whole history.
  const score = await upload(request, "progress-preset-500.musicxml");
  await practise(request, score.id, { seconds: 180, local_date: today, activity: "fretboard" });

  // Presets are fetched without waiting, so a missing .catch shows only as an
  // unhandled rejection, which Chromium reports through `pageerror`.
  const pageErrors = [];
  page.on("pageerror", (e) => pageErrors.push(String(e)));

  await page.route("**/api/trainer/presets", (route) =>
    route.request().method() === "GET" ? route.fulfill({ status: 500 }) : route.fallback(),
  );

  await open(page, score.id);
  await expect(sessions(page)).toHaveCount(1);
  await expect(headline(page)).toHaveText("1 session, 3m in total");
  await expect(page.locator(".notice")).toHaveCount(0);
  await page.waitForTimeout(200);
  expect(pageErrors).toEqual([]);
});

test("nothing on this page is styled as an error", async ({ page, request }) => {
  // A missed target is not a fault, so nothing is drawn in the error colour.
  const score = await upload(request, "progress-no-danger.musicxml");
  await practise(request, score.id, {
    seconds: 600,
    local_date: today,
    tempo_bpm: 80,
    target_tempo_bpm: 120,
    rating: 2,
  });
  await open(page, score.id);

  const danger = await page.evaluate(() =>
    getComputedStyle(document.documentElement).getPropertyValue("--danger").trim(),
  );
  expect(danger, "--danger is expected to be defined, or this test proves nothing").toBeTruthy();
  // Through a probe: the variable holds a hex, computed colours come back rgb().
  const dangerRgb = await page.evaluate((hex) => {
    const probe = document.createElement("span");
    probe.style.color = hex;
    document.body.appendChild(probe);
    const value = getComputedStyle(probe).color;
    probe.remove();
    return value;
  }, danger);
  expect(dangerRgb).toMatch(/^rgb/);

  const colours = await page.evaluate(() =>
    [...document.querySelectorAll(".score-progress *")].map((el) => {
      const style = getComputedStyle(el);
      return [style.color, style.backgroundColor, style.borderColor, style.fill].join(" ");
    }),
  );
  expect(colours.length, "nothing was inspected, so nothing was proved").toBeGreaterThan(20);
  const dangerous = colours.filter((c) => c.includes(dangerRgb));
  expect(dangerous, "something on this page is drawn in the error colour").toEqual([]);
});
