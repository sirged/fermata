// The practice page against the real backend; phrasing is unit-tested in
// tests/unit/practice.spec.js.
import fs from "node:fs";

import { expect, test } from "@playwright/test";

import { addDays, dayDate, forbiddenWord, formatDuration, localDay, weekStart } from "../../src/lib/practice.js";
import { NOTATION_ONLY_FIXTURE } from "./support/files.js";
import { refuseUnlessThrowaway, uploadScore } from "./support/library.js";

const week = (page) => page.locator("section.week");
const statements = (page) => page.locator("section.week .statement");
const days = (page) => page.locator("section.week .strip .day");
const sessionRows = (page) => page.locator(".session-list .session");
const pastWeeks = (page) => page.locator(".past-week");
// Shared, so every toHaveCount(0) uses a selector some test proves can match.
const notices = (page) => page.locator(".notice");

const today = localDay();

// A zone whose calendar day differs from UTC's at whatever hour this runs.
const SKEWED_ZONE = new Date().getUTCHours() < 11 ? "Pacific/Midway" : "Pacific/Kiritimati";

async function reset(request) {
  // The suite shares one database and a goal is unique per week.
  const goals = (await (await request.get(`/api/practice/goals?today=${today}`)).json()).goals;
  for (const goal of goals) await request.delete(`/api/practice/goals/${goal.id}`);
  const sessions = (
    await (await request.get("/api/practice/sessions?limit=1000")).json()
  ).sessions;
  for (const session of sessions) await request.delete(`/api/practice/sessions/${session.id}`);
  // Presets last, once no session references one; all of them, not just named ones.
  for (const preset of await (await request.get("/api/trainer/presets")).json()) {
    await request.delete(`/api/trainer/presets/${preset.id}`);
  }
  await request.put("/api/settings", { data: { week_starts_on: "monday" } });
}

async function logPractice(request, { day, minutes, activity = "technique", note = null }) {
  const res = await request.post("/api/practice/sessions", {
    data: { activity, seconds: minutes * 60, local_date: day, note },
  });
  expect(res.ok(), await res.text()).toBe(true);
}

test.beforeEach(async ({ page, request }) => {
  // reset() deletes practice history, which can't be regenerated from the files.
  await refuseUnlessThrowaway(request, { because: "these tests delete practice history" });

  await reset(request);
  await page.goto("/#/practice");
  await expect(week(page)).toBeVisible();
});

// A session with no recorded day is filed under its UTC day while the page asks
// for the week around its local day: different weeks late on a Sunday.
test.describe("with a practice day that was assumed rather than recorded", () => {
  test.use({ timezoneId: "UTC" });

  test("the day says so beside the date, and the week's total says how much of it rests on one", async ({
    page,
    request,
  }) => {
    // No local_date, which gives an inferred day, as older rows have.
    const inferred = await request.post("/api/practice/sessions", {
      data: { activity: "technique", seconds: 1800 },
    });
    expect(inferred.ok(), await inferred.text()).toBe(true);
    const inferredSession = await inferred.json();
    expect(
      inferredSession.local_date_source,
      "the server is expected to call this day inferred, or this test proves nothing",
    ).toBe("utc_date");

    // Checked, so a timezone pin that stops working fails here, not later.
    const browserDay = await page.evaluate(() => {
      const now = new Date();
      const pad = (n) => String(n).padStart(2, "0");
      return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
    });
    expect(browserDay, "the timezone pin is what makes this test deterministic").toBe(
      new Date().toISOString().slice(0, 10),
    );

    // A recorded session on the same day, so the mark is shown to be per row.
    await logPractice(request, { day: browserDay, minutes: 20 });

    await page.reload();
    await expect(week(page)).toBeVisible();
    await expect(sessionRows(page)).toHaveCount(2);
    // By id: both rows share a date.
    const marked = page.locator(
      `.session-list .session[data-session="${inferredSession.id}"] .session-day`,
    );
    await expect(marked.locator(".day-inferred")).toHaveText("assumed");
    await expect(page.locator(".session-list .session .session-day .day-inferred")).toHaveCount(1);

    // Beside the date: a grid track a few pixels too narrow wraps the badge
    // onto its own line, which no text assertion sees.
    const box = async (locator) => locator.boundingBox();
    const date = await box(marked.locator(".day-date"));
    const badge = await box(marked.locator(".day-inferred"));
    expect(badge.x, `date ${JSON.stringify(date)} badge ${JSON.stringify(badge)}`).toBeGreaterThan(
      date.x + date.width - 1,
    );
    // Same line: midpoints within one line height.
    expect(
      Math.abs(badge.y + badge.height / 2 - (date.y + date.height / 2)),
      `date ${JSON.stringify(date)} badge ${JSON.stringify(badge)}`,
    ).toBeLessThan(date.height);

    // Explained once under the list.
    const note = page.locator(".day-note");
    await expect(note).toBeVisible();
    await expect(note).toContainText("taken from the session's own timestamp");
    await expect(note).toContainText("rather than recorded when the practice happened");

    await expect(week(page).locator(".no-goal")).toContainText("1 session on an assumed day");
    const said = await week(page).locator(".no-goal").textContent();
    expect(forbiddenWord(said), said).toBeNull();
  });
});

test("with no goal set, the week says so and shows seven empty days", async ({ page }) => {
  const thisWeek = week(page).locator(".no-goal");
  await expect(thisWeek).toContainText("No goal set for this week");
  await expect(thisWeek).toContainText("No practice recorded this week");
  await expect(days(page)).toHaveCount(7);
  const fills = await days(page)
    .locator(".bar")
    .evaluateAll((bars) => bars.map((b) => b.style.height));
  expect(fills).toEqual(Array(7).fill("0%"));
  await expect(notices(page)).toHaveCount(0);
});

test("a fresh install is greeted rather than shown fourteen absences", async ({ page }) => {
  await expect(page.locator(".nothing-yet")).toBeVisible();
  await expect(page.locator(".nothing-yet")).toContainText("Nothing logged yet");
  await expect(days(page)).toHaveCount(7);
  await expect(page.locator(".edit-goal")).toBeVisible();
  await page.goto("/#/practice/reviews");
  await expect(page.locator(".nothing-yet")).toBeVisible();
  await expect(pastWeeks(page)).toHaveCount(0);
  await expect(page.locator("section.review")).toHaveCount(0);
});

test("once there is practice, the review appears", async ({ page, request }) => {
  await logPractice(request, { day: weekStart(today, "monday"), minutes: 20 });
  await page.reload();
  await expect(page.locator(".nothing-yet")).toHaveCount(0);
  await page.goto("/#/practice/reviews");
  await expect(page.locator("section.review")).toBeVisible();
  await expect(page.locator(".nothing-yet")).toHaveCount(0);
  await expect(pastWeeks(page)).toHaveCount(7);
  // A recorded day shows no assumed-day badge or note.
  await page.goto("/#/practice/history");
  await expect(sessionRows(page)).toHaveCount(1);
  await expect(page.locator(".session-list .session .day-inferred")).toHaveCount(0);
  await expect(page.locator(".day-note")).toHaveCount(0);
});

test("a goal about a piece since deleted still shows the week's practice", async ({
  page,
  request,
}) => {
  // beforeEach refuses a library with scores, so the score is uploaded and
  // destroyed here before the page is looked at.
  const name = "practice-deleted-piece.musicxml";
  const score = await uploadScore(request, name, fs.readFileSync(NOTATION_ONLY_FIXTURE), {
    mimeType: "application/xml",
  });
  // Checked after `finally`: an assertion inside it would hide the setup's failure.
  let removal;
  try {
    const goal = await request.post(`/api/practice/goals?today=${today}`, {
      data: { scope: "score", score_id: score.id, target_days: 2 },
    });
    expect(goal.ok(), await goal.text()).toBe(true);
    const logged = await request.post(`/api/scores/${score.id}/practice`, {
      data: { seconds: 1200, local_date: today },
    });
    expect(logged.ok(), await logged.text()).toBe(true);
  } finally {
    removal = [
      await request.delete(`/api/scores/${score.id}`),
      await request.delete(`/api/trash/${score.id}`),
    ];
  }
  // A score left behind would make every later test here refuse to run.
  for (const res of removal) expect(res.ok(), await res.text()).toBe(true);

  await page.reload();
  await expect(week(page).locator(".uncountable")).toBeVisible();
  await expect(week(page).locator(`.strip .day[data-day="${today}"]`)).toHaveAttribute(
    "data-seconds",
    "1200",
  );
});

test("practice older than the history window is not greeted as nothing logged", async ({
  page,
  request,
}) => {
  // Older than the 90 days the history covers.
  await logPractice(request, { day: addDays(today, -120), minutes: 20 });
  await page.reload();
  await expect(page.locator(".nothing-yet")).toHaveCount(0);
  await page.goto("/#/practice/reviews");
  await expect(page.locator("section.review")).toBeVisible();
  await expect(page.locator(".nothing-yet")).toHaveCount(0);
});

test("a goal is set from this page and its progress is stated as counts", async ({
  page,
  request,
}) => {
  const monday = weekStart(today, "monday");
  await logPractice(request, { day: monday, minutes: 30 });
  await logPractice(request, { day: addDays(monday, 1), minutes: 30 });
  await page.reload();

  await page.locator(".edit-goal").click();
  await page.locator(".days-target").selectOption("3");
  await page.locator(".minutes-target").fill("120");
  await page.locator(".intent-input").fill("the awkward middle section");
  await page.locator(".save-goal").click();

  await expect(statements(page)).toHaveCount(2);
  await expect(page.locator('[data-statement="days"]')).toContainText("2 of 3 planned days");
  await expect(page.locator('[data-statement="minutes"]')).toContainText("1h of 2h planned");
  await expect(page.locator(".intent-text")).toContainText("the awkward middle section");
  await expect(notices(page)).toHaveCount(0);

  // A reload reads the server's answer back.
  await page.reload();
  await expect(page.locator('[data-statement="days"]')).toContainText("2 of 3 planned days");
});

test("a target not reached is drawn exactly like one that is", async ({ page, request }) => {
  const monday = weekStart(today, "monday");
  await logPractice(request, { day: monday, minutes: 200 });
  await page.reload();

  await page.locator(".edit-goal").click();
  await page.locator(".days-target").selectOption("5");
  await page.locator(".minutes-target").fill("60");
  await page.locator(".save-goal").click();

  const unmet = page.locator('[data-statement="days"]');
  const met = page.locator('[data-statement="minutes"]');
  await expect(unmet).toContainText("1 of 5 planned days");
  await expect(met).toContainText("3h 20m of 1h planned");

  const style = (locator) =>
    locator.evaluate((el) => {
      const computed = getComputedStyle(el);
      const text = getComputedStyle(el.querySelector(".statement-text"));
      return {
        color: computed.color,
        textColor: text.color,
        weight: text.fontWeight,
        background: computed.backgroundColor,
        border: computed.borderColor,
      };
    });
  const unmetStyle = await style(unmet);
  const metStyle = await style(met);
  expect(unmetStyle).toEqual(metStyle);

  // The comparison above would pass if both were red, so check --danger too.
  const danger = await page.evaluate(() =>
    getComputedStyle(document.documentElement).getPropertyValue("--danger").trim(),
  );
  expect(danger).not.toBe("");
  const dangerRgb = await page.evaluate((hex) => {
    const probe = document.createElement("span");
    probe.style.color = hex;
    document.body.appendChild(probe);
    const value = getComputedStyle(probe).color;
    probe.remove();
    return value;
  }, danger);
  expect(unmetStyle.textColor).not.toBe(dangerRgb);

  // The only difference is a tick beside what was reached.
  await expect(met.locator(".tick")).toHaveText("✓");
  await expect(unmet.locator(".tick")).toHaveText("");
});

test("a running week says how many days are left and nothing about catching up", async ({
  page,
}) => {
  await page.locator(".edit-goal").click();
  await page.locator(".save-goal").click();
  await expect(page.locator(".days-left")).toContainText(/\d+ days? left in this week/);
  const text = await page.locator("section.week").innerText();
  expect(text.toLowerCase()).not.toContain("catch up");
  expect(text.toLowerCase()).not.toContain("per day");
});

test("practice that is not a piece is logged here and lands in the record", async ({ page }) => {
  await page.locator(".other-activity").selectOption("ear_training");
  await page.locator(".other-minutes").fill("20");
  await page.locator(".other-note").fill("intervals, ascending only");
  await page.locator(".log-other-button").click();

  await expect(sessionRows(page)).toHaveCount(1);
  await expect(sessionRows(page).first()).toContainText("Ear training");
  await expect(sessionRows(page).first()).toContainText("20m");
  await expect(sessionRows(page).first()).toContainText("intervals, ascending only");
  await expect(sessionRows(page).first()).toContainText(today);
  await expect(notices(page)).toHaveCount(0);

  // A bar on today, by the browser's date, and nowhere else.
  const withPractice = await days(page).evaluateAll((cells) =>
    cells.filter((c) => Number(c.dataset.seconds) > 0).map((c) => c.dataset.day),
  );
  expect(withPractice).toEqual([today]);

  await page.goto("/#/practice/history");
  await expect(page.locator(".by-activity")).toContainText("Ear training");
});

test("a session logged under a named scope shows that scope's name, and one logged without shows none", async ({
  page,
  request,
}) => {
  // The scope comes from `preset_id`, not from `note`.
  const preset = await request.post("/api/trainer/presets", {
    data: { name: "Top two, fifth position", start_fret: 5, end_fret: 9, strings: [1, 2] },
  });
  expect(preset.ok(), await preset.text()).toBe(true);
  const presetId = (await preset.json()).id;

  const scoped = await request.post("/api/practice/sessions", {
    data: { activity: "fretboard", seconds: 120, local_date: today, preset_id: presetId },
  });
  expect(scoped.ok(), await scoped.text()).toBe(true);
  const unscoped = await request.post("/api/practice/sessions", {
    data: { activity: "fretboard", seconds: 60, local_date: today },
  });
  expect(unscoped.ok(), await unscoped.text()).toBe(true);

  await page.reload();
  await expect(sessionRows(page)).toHaveCount(2);
  const rowText = await sessionRows(page).allInnerTexts();
  const scopedRow = rowText.find((t) => t.includes("2m"));
  const unscopedRow = rowText.find((t) => t.includes("1m"));
  expect(scopedRow, rowText.join("\n")).toContain("Top two, fifth position");
  expect(unscopedRow, rowText.join("\n")).not.toContain("Top two, fifth position");
});

test("a failing presets fetch drops the scope label, not the practice history", async ({
  page,
  request,
}) => {
  const logged = await request.post("/api/practice/sessions", {
    data: { activity: "fretboard", seconds: 90, local_date: today },
  });
  expect(logged.ok(), await logged.text()).toBe(true);

  // Presets are fetched fire-and-forget, so a missing .catch shows only as
  // an unhandled rejection, which Chromium reports via pageerror.
  const pageErrors = [];
  page.on("pageerror", (e) => pageErrors.push(String(e)));

  await page.route("**/api/trainer/presets", (route) =>
    route.request().method() === "GET" ? route.fulfill({ status: 500 }) : route.fallback(),
  );

  await page.reload();
  await expect(sessionRows(page)).toHaveCount(1);
  await expect(sessionRows(page).first()).toContainText("1m");
  await expect(notices(page)).toHaveCount(0);
  await page.waitForTimeout(200);
  expect(pageErrors).toEqual([]);
});

test("a finished week asks whether the goal was realistic, and remembers the answer", async ({
  page,
  request,
}) => {
  const lastWeek = addDays(weekStart(today, "monday"), -7);
  await logPractice(request, { day: lastWeek, minutes: 45 });
  const created = await request.post(`/api/practice/goals?today=${today}`, {
    data: { period_start: lastWeek, target_days: 4 },
  });
  expect(created.ok(), await created.text()).toBe(true);
  await page.reload();
  await page.goto("/#/practice/reviews");

  const card = page.locator(`.past-week[data-week="${lastWeek}"]`);
  await expect(card).toBeVisible();
  await expect(card).toContainText("1 of 4 planned days");
  await expect(card.locator(".question")).toHaveText("Was this goal realistic?");

  await card.locator('[data-answer="no"]').click();
  await card.locator(".reflection-text").fill("away for three days");
  // Barrier: the PATCH must land before the reload. The notice check below
  // is true before the click too, so it orders nothing.
  const saved = page.waitForResponse(
    (res) => res.request().method() === "PATCH" && res.url().includes("/api/practice/goals/"),
  );
  await card.locator(".save-reflection").click();
  await saved;

  await expect(notices(page)).toHaveCount(0);
  await page.reload();
  const again = page.locator(`.past-week[data-week="${lastWeek}"]`);
  await expect(again.locator(".reflection-text")).toHaveValue("away for three days");
  await expect(again.locator('[data-answer="no"]')).toHaveClass(/on/);
});

test("a week nobody set a goal for still appears with what happened in it", async ({
  page,
  request,
}) => {
  const lastWeek = addDays(weekStart(today, "monday"), -7);
  await logPractice(request, { day: addDays(lastWeek, 2), minutes: 25 });
  await page.reload();
  await page.goto("/#/practice/reviews");

  const card = page.locator(`.past-week[data-week="${lastWeek}"]`);
  await expect(card).toContainText("1 day, 25m");
  await expect(card.locator(".no-goal")).toContainText("No goal was set for these days");
  await expect(card).not.toContainText("this week");
  // Every week in the window is listed, goal or not.
  await expect(pastWeeks(page)).toHaveCount(7);
});

test("a past week with nothing in it does not call itself this week", async ({
  page,
  request,
}) => {
  await logPractice(request, { day: today, minutes: 20 });
  await page.reload();
  await page.goto("/#/practice/reviews");

  const empty = pastWeeks(page).first();
  await expect(empty).toContainText("No practice recorded");
  await expect(empty).not.toContainText("this week");
  // The current week's panel still says it.
  await page.goto("/#/practice");
  await expect(week(page)).toContainText("this week");
});

test("the week this page offers is the week the server counts", async ({ page, request }) => {
  await request.put("/api/settings", { data: { week_starts_on: "sunday" } });
  await page.reload();

  const offered = await week(page).getAttribute("data-week");
  expect(offered).toBe(weekStart(today, "sunday"));

  await page.locator(".edit-goal").click();
  await page.locator(".save-goal").click();
  // Barrier before the out-of-band read: the sheet closes only after the save's
  // response. Every UI assertion before such a read here is one; keep them.
  await expect(page.locator(".goal-form")).toHaveCount(0);
  const goals = (await (await request.get(`/api/practice/goals?today=${today}`)).json()).goals;
  expect(goals).toHaveLength(1);
  expect(goals[0].period_start).toBe(weekStart(today, "sunday"));
});

test("after the week start changes, this week's goal covers the days the old goal left", async ({
  page,
  request,
}) => {
  // Pinned to a Wednesday, so the Sunday that starts the new grid's week is
  // one the old Monday-start goal still covers on whatever day this runs.
  const wednesday = addDays(today, -((dayDate(today).getDay() + 4) % 7));
  const sunday = weekStart(wednesday, "sunday");
  const oldMonday = addDays(sunday, -6);
  const old = await request.post(`/api/practice/goals?today=${wednesday}`, {
    data: { period_start: oldMonday, target_days: 3 },
  });
  expect(old.ok(), await old.text()).toBe(true);
  await request.put("/api/settings", { data: { week_starts_on: "sunday" } });
  await page.clock.setFixedTime(dayDate(wednesday));
  await page.reload();

  await expect(week(page)).toHaveAttribute("data-week", addDays(sunday, 1));
  await expect(days(page)).toHaveCount(6);
  await page.locator(".edit-goal").click();
  await expect(page.locator(".days-target option")).toHaveCount(6);
  await page.locator(".days-target").selectOption("3");
  await page.locator(".save-goal").click();
  // Barrier: the goal sheet closes only once the server has answered.
  await expect(page.locator(".goal-form")).toHaveCount(0);
  await expect(notices(page)).toHaveCount(0);
  await expect(page.locator('[data-statement="days"]')).toContainText("of 3 planned days");

  const goals = (await (await request.get(`/api/practice/goals?today=${wednesday}`)).json())
    .goals;
  expect(goals.map((g) => [g.period_start, g.period_end])).toEqual([
    [addDays(sunday, 1), addDays(sunday, 6)],
    [oldMonday, sunday],
  ]);
});

test("practice logged after midnight on a page opened the day before is filed today", async ({
  page,
  request,
}) => {
  const yesterday = addDays(today, -1);
  const lateEvening = dayDate(yesterday);
  lateEvening.setHours(23, 59, 30, 0);
  await page.clock.install({ time: lateEvening });
  await page.reload();
  await expect(week(page)).toBeVisible();
  await page.clock.fastForward("01:00");

  await page.locator(".other-activity").selectOption("technique");
  await page.locator(".other-minutes").fill("15");
  await page.locator(".log-other-button").click();
  await expect(sessionRows(page)).toHaveCount(1);
  await expect(sessionRows(page).first()).toContainText(today);

  const stored = (await (await request.get("/api/practice/sessions?limit=10")).json())
    .sessions;
  expect(stored.map((s) => s.local_date)).toEqual([today]);
});

test("a goal can be adjusted mid-week, and removing it keeps the practice", async ({
  page,
  request,
}) => {
  await logPractice(request, { day: today, minutes: 20 });
  await page.reload();

  await page.locator(".edit-goal").click();
  await page.locator(".days-target").selectOption("5");
  await page.locator(".save-goal").click();
  await expect(page.locator('[data-statement="days"]')).toContainText("1 of 5 planned days");

  await page.locator(".edit-goal").click();
  await page.locator(".days-target").selectOption("1");
  await page.locator(".save-goal").click();
  await expect(page.locator('[data-statement="days"]')).toContainText("1 of 1 planned days");
  await expect(page.locator('[data-statement="days"] .tick')).toHaveText("✓");
  // Replaced, not a second goal for the week.
  const goals = (await (await request.get(`/api/practice/goals?today=${today}`)).json()).goals;
  expect(goals).toHaveLength(1);

  await page.locator(".edit-goal").click();
  await page.locator(".remove-goal").click();
  await expect(page.locator("section.week .no-goal")).toContainText("No goal set for this week");
  await expect(sessionRows(page)).toHaveCount(1);
});

test.describe("in a timezone whose calendar day is not the UTC one", () => {
  test.use({ timezoneId: SKEWED_ZONE });

  test("a session is filed under the practiser's own day, not the server's", async ({
    page,
    request,
  }) => {
    // The server stores UTC timestamps, so the day has to come from the browser.
    const browserDay = await page.evaluate(() => {
      const now = new Date();
      const pad = (n) => String(n).padStart(2, "0");
      return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
    });
    const utcDay = new Date().toISOString().slice(0, 10);
    expect(
      browserDay,
      `this test is only meaningful when the browser's day differs from UTC's (zone ${SKEWED_ZONE})`,
    ).not.toBe(utcDay);

    await page.locator(".other-activity").selectOption("technique");
    await page.locator(".other-minutes").fill("18");
    await page.locator(".log-other-button").click();
    await expect(sessionRows(page)).toHaveCount(1);

    const stored = (
      await (await request.get("/api/practice/sessions?limit=10")).json()
    ).sessions;
    expect(stored).toHaveLength(1);
    expect(stored[0].local_date).toBe(browserDay);
    expect(stored[0].local_date_source).toBe("recorded");
    await expect(sessionRows(page).first()).toContainText(browserDay);
  });
});

test("nothing on this page says anything that grades the person", async ({ page, request }) => {
  // The least flattering state: a goal far from reached, an almost empty
  // week, a past goal.
  const monday = weekStart(today, "monday");
  await logPractice(request, { day: monday, minutes: 2 });
  const created = await request.post(`/api/practice/goals?today=${today}`, {
    data: { period_start: monday, target_days: 7, target_minutes: 600 },
  });
  expect(created.ok(), await created.text()).toBe(true);
  const lastWeek = addDays(monday, -7);
  await request.post(`/api/practice/goals?today=${today}`, {
    data: { period_start: lastWeek, target_days: 6 },
  });
  await page.reload();
  await expect(statements(page)).toHaveCount(2);

  // Every tab, each read once its own content is there.
  const tabs = [
    ["/#/practice", "section.week"],
    ["/#/practice/goals", ".goal-plan"],
    ["/#/practice/history", ".where"],
    ["/#/practice/reviews", "section.review"],
  ];
  for (const [url, content] of tabs) {
    await page.goto(url);
    await expect(page.locator(content)).toBeVisible();
    const text = await page.locator("main").innerText();
    expect(forbiddenWord(text), `${url}: ${text}`).toBeNull();
  }
});

test("the last 7 days section shows the route's own totals, a different window than This week", async ({
  page,
  request,
}) => {
  // A real piece so top_scores has something to name; removed in `finally`,
  // since beforeEach refuses a library with scores.
  const name = "practice-summary-293.musicxml";
  const score = await uploadScore(request, name, fs.readFileSync(NOTATION_ONLY_FIXTURE), {
    mimeType: "application/xml",
  });

  const sessionIds = [];
  try {
    const piece = await (
      await request.post(`/api/scores/${score.id}/practice`, {
        data: { seconds: 1800, local_date: today },
      })
    ).json();
    sessionIds.push(piece.session.id);
    const other = await request.post("/api/practice/sessions", {
      data: { activity: "technique", seconds: 900, local_date: today },
    });
    expect(other.ok(), await other.text()).toBe(true);
    sessionIds.push((await other.json()).id);

    await page.reload();
    await page.goto("/#/practice/history");
    const summary = page.locator("section.last7");
    await expect(summary).toBeVisible();
    // 1800s + 900s, the route's own totals.
    await expect(summary.locator(".last7-totals")).toContainText("45m across 2 sessions");
    const row = summary.locator(".last7-scores li", { hasText: score.title });
    await expect(row).toContainText("30m");
    await expect(row.locator("a")).toHaveAttribute("href", `#/score/${score.id}`);
  } finally {
    for (const id of sessionIds) await request.delete(`/api/practice/sessions/${id}`);
    await request.delete(`/api/scores/${score.id}`);
    await request.delete(`/api/trash/${score.id}`);
  }
});

// Correcting sessions by hand: edit, delete, a timer left running, a lost log.

async function storedSessions(request) {
  return (await (await request.get("/api/practice/sessions?limit=1000")).json()).sessions;
}

async function sessionOf(request, data) {
  const res = await request.post("/api/practice/sessions", {
    data: { activity: "technique", local_date: today, ...data },
  });
  expect(res.ok(), await res.text()).toBe(true);
  return res.json();
}

const rowFor = (page, id) => page.locator(`.session-list .session[data-session="${id}"]`);

test("a session in the list can be edited, and what was not touched keeps its exact value", async ({
  page,
  request,
}) => {
  const session = await sessionOf(request, { seconds: 605, note: "warm-up" });
  await page.reload();
  const row = rowFor(page, session.id);
  await expect(row).toContainText("warm-up");

  await row.locator(".session-edit").click();
  const editor = row.locator(".session-editor");
  await expect(editor.locator(".edit-minutes")).toHaveValue("10.1");
  await editor.locator(".edit-note").fill("scales, then arpeggios");
  await editor.locator(".edit-rating").selectOption("4");
  await editor.locator(".edit-tempo").fill("88");
  await editor.locator(".session-save").click();
  await expect(editor).toHaveCount(0);
  await expect(row).toContainText("scales, then arpeggios");

  let [stored] = await storedSessions(request);
  // Untouched, so not rounded to the minutes shown.
  expect(stored.seconds).toBe(605);
  expect(stored.note).toBe("scales, then arpeggios");
  expect(stored.rating).toBe(4);
  expect(stored.tempo_bpm).toBe(88);

  await row.locator(".session-edit").click();
  await editor.locator(".edit-minutes").fill("20");
  await editor.locator(".edit-tempo").fill("");
  await editor.locator(".session-save").click();
  await expect(row.locator(".session-length")).toHaveText(formatDuration(1200));
  [stored] = await storedSessions(request);
  expect(stored.seconds).toBe(1200);
  // Emptied means cleared, never zero.
  expect(stored.tempo_bpm).toBeNull();
  expect(stored.note).toBe("scales, then arpeggios");

  // Cancel writes nothing.
  await row.locator(".session-edit").click();
  await editor.locator(".edit-minutes").fill("45");
  await editor.locator(".session-cancel").click();
  await expect(editor).toHaveCount(0);
  [stored] = await storedSessions(request);
  expect(stored.seconds).toBe(1200);
  await expect(notices(page)).toHaveCount(0);
});

test("a session is deleted from the list only once that is confirmed", async ({ page, request }) => {
  const kept = await sessionOf(request, { seconds: 900, note: "kept" });
  const doomed = await sessionOf(request, { seconds: 600, note: "not real" });
  await page.reload();
  await expect(sessionRows(page)).toHaveCount(2);

  const row = rowFor(page, doomed.id);
  await row.locator(".session-delete").click();
  await expect(row.locator(".session-delete-question")).toContainText("can't be brought back");
  await row.locator(".session-delete-no").click();
  await expect(row.locator(".session-delete-question")).toHaveCount(0);
  expect((await storedSessions(request)).map((s) => s.id).sort()).toEqual([kept.id, doomed.id].sort());

  await row.locator(".session-delete").click();
  await row.locator(".session-delete-yes").click();
  await expect(sessionRows(page)).toHaveCount(1);
  await expect(rowFor(page, kept.id)).toBeVisible();
  expect((await storedSessions(request)).map((s) => s.id)).toEqual([kept.id]);
  // The week's own figures follow.
  await expect(days(page).filter({ hasText: formatDuration(900) })).toHaveCount(1);
});

test("a session long enough to be a timer left running is marked and easy to put right", async ({
  page,
  request,
}) => {
  const runaway = await sessionOf(request, { seconds: 5 * 3600 });
  const ordinary = await sessionOf(request, { seconds: 1800 });
  await page.reload();

  await expect(rowFor(page, runaway.id).locator(".session-long")).toHaveText("long session");
  await expect(rowFor(page, ordinary.id).locator(".session-long")).toHaveCount(0);
  const text = await page.locator(".session-list").innerText();
  expect(forbiddenWord(text), text).toBeNull();

  await rowFor(page, runaway.id).locator(".session-edit").click();
  await rowFor(page, runaway.id).locator(".edit-minutes").fill("40");
  await rowFor(page, runaway.id).locator(".session-save").click();
  await expect(rowFor(page, runaway.id).locator(".session-long")).toHaveCount(0);
  const stored = (await storedSessions(request)).find((s) => s.id === runaway.id);
  expect(stored.seconds).toBe(40 * 60);
});

test("a log whose answer is lost on the way back is sent again and stored once", async ({
  page,
  request,
}) => {
  // The first POST reaches the server and is stored; its answer never
  // reaches the page - a tablet dropping off the network at that moment.
  const keys = [];
  let posts = 0;
  await page.route(
    (url) => url.pathname === "/api/practice/sessions",
    async (route) => {
      if (route.request().method() !== "POST") return route.fallback();
      posts += 1;
      keys.push(route.request().postDataJSON().client_key);
      if (posts === 1) {
        const stored = await route.fetch();
        expect(stored.ok()).toBe(true);
        return route.abort("connectionreset");
      }
      return route.fallback();
    },
  );

  await page.locator(".other-minutes").fill("12");
  await page.locator(".other-note").fill("after the drop");
  await page.locator(".log-other-button").click();
  await expect(sessionRows(page)).toHaveCount(1);
  await expect(sessionRows(page)).toContainText("after the drop");
  await expect(notices(page)).toHaveCount(0);

  expect(posts).toBe(2);
  expect(keys[0]).toMatch(/^[0-9a-f]{32}$/);
  expect(keys[1]).toBe(keys[0]);
  const stored = await storedSessions(request);
  expect(stored).toHaveLength(1);
  expect(stored[0].client_key).toBe(keys[0]);
  expect(stored[0].seconds).toBe(12 * 60);
});

test("Log it pressed again after a log that could not be saved sends the same request, and logs once", async ({
  page,
  request,
}) => {
  // The first attempt is stored and its answer lost; every retry after it
  // finds no network at all, so the page says it could not save.
  const bodies = [];
  let down = true;
  await page.route(
    (url) => url.pathname === "/api/practice/sessions",
    async (route) => {
      if (route.request().method() !== "POST") return route.fallback();
      bodies.push(route.request().postData());
      if (!down) return route.fallback();
      if (bodies.length === 1) await route.fetch();
      return route.abort("internetdisconnected");
    },
  );

  await page.locator(".other-minutes").fill("9");
  await page.locator(".log-other-button").click();
  await expect(notices(page)).toHaveCount(1);
  expect(bodies).toHaveLength(3);
  expect(new Set(bodies).size).toBe(1);

  down = false;
  await page.locator(".log-other-button").click();
  await expect(notices(page)).toHaveCount(0);
  await expect(sessionRows(page)).toHaveCount(1);
  // The same request, byte for byte - so the server takes it for the retry
  // it is rather than for different practice under a used key.
  expect(bodies).toHaveLength(4);
  expect(bodies[3]).toBe(bodies[0]);
  expect(await storedSessions(request)).toHaveLength(1);

  // Different practice afterwards is a new request with a key of its own.
  await page.locator(".other-minutes").fill("5");
  await page.locator(".log-other-button").click();
  await expect(sessionRows(page)).toHaveCount(2);
  expect(JSON.parse(bodies[4]).client_key).not.toBe(JSON.parse(bodies[0]).client_key);
});

// The page's tabs, the week against its goal, and a timed session.

const tab = (page, name) => page.locator(`.practice-tab[data-tab="${name}"]`);

test("each tab has an address of its own, kept through a reload and the back button", async ({ page }) => {
  await expect(tab(page, "today")).toHaveAttribute("aria-current", "page");

  await tab(page, "history").click();
  await expect(page).toHaveURL(/#\/practice\/history$/);
  await expect(tab(page, "history")).toHaveAttribute("aria-current", "page");
  await expect(page.locator('.practice-tab[aria-current="page"]')).toHaveCount(1);
  await expect(page.locator("section.last7")).toBeVisible();
  await expect(week(page)).toHaveCount(0);
  // Still the Practice place in the app's own nav.
  await expect(page.locator('nav[aria-label="Main"] [data-nav="practice"]')).toHaveAttribute(
    "aria-current",
    "page",
  );

  await page.reload();
  await expect(tab(page, "history")).toHaveAttribute("aria-current", "page");
  await expect(page.locator("section.last7")).toBeVisible();

  await page.goBack();
  await expect(page).toHaveURL(/#\/practice$/);
  await expect(week(page)).toBeVisible();
  await expect(tab(page, "today")).toHaveAttribute("aria-current", "page");
});

test("the week's time is drawn as a share of a minutes goal, never past it", async ({ page, request }) => {
  const goal = await request.post(`/api/practice/goals?today=${today}`, {
    data: { target_minutes: 60 },
  });
  expect(goal.ok(), await goal.text()).toBe(true);
  await logPractice(request, { day: today, minutes: 15 });
  await page.reload();
  await expect(page.locator('[data-statement="minutes"]')).toContainText("15m of 1h planned");
  await expect(week(page).locator(".meter span")).toHaveAttribute("style", /^width: ?25%;?$/);

  // Past the goal it is full, and drawn no differently.
  await logPractice(request, { day: today, minutes: 90 });
  await page.reload();
  await expect(page.locator('[data-statement="minutes"]')).toContainText("1h 45m of 1h planned");
  await expect(week(page).locator(".meter span")).toHaveAttribute("style", /^width: ?100%;?$/);
});

/** Holds the page's clock at ten this morning: runFor is time the page sees
 * pass, fastForward a jump it doesn't (a device asleep). */
async function holdTheClock(page) {
  const morning = dayDate(today);
  morning.setHours(10, 0, 0, 0);
  await page.clock.install({ time: morning });
  await page.reload();
  await expect(week(page)).toBeVisible();
  await page.clock.pauseAt(new Date(morning.getTime() + 60_000));
}

const liveCard = (page) => page.locator(".live-session");
const closeSheet = (page) => page.locator("dialog.close-session");
const sessionPosts = (request) =>
  request.method() === "POST" && new URL(request.url()).pathname === "/api/practice/sessions";

/** Start a session of `activity` and let the page see it run for `time`. */
async function timeASession(page, activity, time) {
  await page.locator(".other-activity").selectOption(activity);
  await page.locator(".start-session").click();
  await expect(liveCard(page)).toBeVisible();
  await page.clock.runFor(time);
}

test("a session timed here is closed with how it went and a note, and stored once", async ({
  page,
  request,
}) => {
  await holdTheClock(page);
  await timeASession(page, "sight_reading", "12:00");
  await expect(liveCard(page)).toContainText("Sight reading");
  await expect(liveCard(page).locator(".live-clock")).toHaveText("12:00");

  // Finishing asks how it went. Keep going closes the question, stores
  // nothing, and the clock never stopped.
  await page.locator(".finish-session").click();
  await expect(closeSheet(page)).toBeVisible();
  await expect(closeSheet(page)).toContainText("How did it go?");
  await closeSheet(page).locator(".keep-going").click();
  await expect(closeSheet(page)).toBeHidden();
  await page.clock.runFor("03:00");
  await expect(liveCard(page).locator(".live-clock")).toHaveText("15:00");
  expect(await storedSessions(request)).toEqual([]);

  await page.locator(".finish-session").click();
  await expect(closeSheet(page).locator(".close-clock")).toHaveText("15:00");
  // A rating picked can be taken back.
  await closeSheet(page).getByRole("radio", { name: "2" }).click();
  await closeSheet(page).locator(".clear-rating").click();
  await expect(closeSheet(page).locator('[role="radio"][aria-checked="true"]')).toHaveCount(0);
  // The button that went is not where focus was left: it moves to the scale.
  await expect(closeSheet(page).getByRole("radio", { name: "1" })).toBeFocused();
  await closeSheet(page).getByRole("radio", { name: "4" }).click();
  await closeSheet(page).locator(".close-note").fill("sharps in the second line");
  const saved = page.waitForResponse((res) => sessionPosts(res.request()));
  await closeSheet(page).locator(".save-session").click();
  await saved;
  await expect(closeSheet(page)).toBeHidden();
  await expect(liveCard(page)).toHaveCount(0);

  const row = sessionRows(page).filter({ hasText: "Sight reading" });
  await expect(row).toHaveCount(1);
  await expect(row.locator(".session-length")).toHaveText("15m");
  await expect(row).toContainText("sharps in the second line");
  await expect(row.locator(".session-rating .dot.on")).toHaveCount(4);

  const stored = await storedSessions(request);
  expect(stored).toHaveLength(1);
  expect(stored[0]).toMatchObject({
    activity: "sight_reading",
    seconds: 900,
    rating: 4,
    note: "sharps in the second line",
    local_date: today,
  });
});

test("a session under ten seconds is not kept, and says so", async ({ page, request }) => {
  await holdTheClock(page);
  await timeASession(page, "technique", "00:05");
  await page.locator(".finish-session").click();
  await closeSheet(page).locator(".save-session").click();
  await expect(page.locator(".live-notice")).toContainText("under ten seconds");
  await expect(liveCard(page)).toHaveCount(0);
  expect(await storedSessions(request)).toEqual([]);
});

test("a session still running is stored when the page is left, or closed", async ({ page, request }) => {
  await holdTheClock(page);
  await timeASession(page, "improvisation", "02:00");
  await expect(liveCard(page).locator(".live-clock")).toHaveText("2:00");

  // Away to another page in the app.
  await page.locator('nav[aria-label="Main"] [data-nav="trainers"]').click();
  await expect(page.getByRole("heading", { level: 1, name: "Trainers" })).toBeVisible();
  await expect
    .poll(async () => (await storedSessions(request)).map((s) => [s.activity, s.seconds]))
    .toEqual([["improvisation", 120]]);

  // And with the page itself going away: by beacon, the one request a
  // browser finishes after the page has gone.
  const beacons = [];
  page.on("request", (req) => {
    if (sessionPosts(req) && req.resourceType() === "ping") beacons.push(req.url());
  });
  await page.goto("/#/practice");
  await timeASession(page, "theory", "01:00");
  await expect(liveCard(page).locator(".live-clock")).toHaveText("1:00");
  await page.reload();
  await expect.poll(() => beacons.length).toBe(1);
  await expect
    .poll(async () => (await storedSessions(request)).map((s) => [s.activity, s.seconds]).sort())
    .toEqual([
      ["improvisation", 120],
      ["theory", 60],
    ]);
});

test("a save still on its way when the page is left is stored once", async ({ page, request }) => {
  await holdTheClock(page);
  await timeASession(page, "chords", "05:00");

  // The save's request is held on the way, as on a slow connection.
  let release;
  const held = new Promise((resolve) => (release = resolve));
  const keys = [];
  await page.route(
    (url) => url.pathname === "/api/practice/sessions",
    async (route) => {
      if (route.request().method() !== "POST") return route.fallback();
      keys.push(route.request().postDataJSON().client_key);
      if (keys.length === 1) {
        await held;
        return route.fulfill({ response: await route.fetch() });
      }
      return route.fallback();
    },
  );
  await page.locator(".finish-session").click();
  await closeSheet(page).locator(".save-session").click();
  await expect(closeSheet(page).locator(".save-session")).toHaveText("Saving…");

  // Left while it is out (the sheet still up, so by the address, as Back
  // would): the request sent on leaving is the same one.
  await page.goto("/#/trainers");
  await expect(page.getByRole("heading", { level: 1, name: "Trainers" })).toBeVisible();
  await expect.poll(() => keys.length).toBe(2);
  release();
  expect(keys[1]).toBe(keys[0]);
  await expect
    .poll(async () => (await storedSessions(request)).map((s) => [s.activity, s.seconds]))
    .toEqual([["chords", 300]]);
  // And it stays one once the held request lands as well.
  await page.unrouteAll({ behavior: "wait" });
  expect((await storedSessions(request)).map((s) => [s.activity, s.seconds])).toEqual([["chords", 300]]);
});

test("a save whose answer was lost is sent again under its key, keeping what was changed since", async ({
  page,
  request,
}) => {
  await holdTheClock(page);
  await timeASession(page, "theory", "10:00");

  // The first save reaches the server and is stored, and no answer comes
  // back to it or to the two tries the page makes on its own.
  let down = true;
  const keys = [];
  await page.route(
    (url) => url.pathname === "/api/practice/sessions",
    async (route) => {
      if (route.request().method() !== "POST") return route.fallback();
      keys.push(route.request().postDataJSON().client_key);
      if (!down) return route.fallback();
      if (keys.length === 1) await route.fetch();
      return route.abort("connectionreset");
    },
  );
  await page.locator(".finish-session").click();
  await closeSheet(page).getByRole("radio", { name: "2" }).click();
  await closeSheet(page).locator(".close-note").fill("first note");
  await closeSheet(page).locator(".save-session").click();
  await expect
    .poll(async () => {
      await page.clock.runFor(500);
      return keys.length;
    })
    .toBe(3);
  await expect(closeSheet(page).locator(".close-error")).toBeVisible();
  await expect(closeSheet(page).locator(".save-session")).toHaveText("Try again");
  down = false;

  // Changed after the lost save, then resent: one session, with the length at
  // Save and the answers as they are now.
  await page.clock.runFor("01:00");
  await closeSheet(page).getByRole("radio", { name: "5" }).click();
  await closeSheet(page).locator(".close-note").fill("corrected note");
  await closeSheet(page).locator(".save-session").click();
  // The sheet closes only once the save, patch and all, has been answered.
  await expect(closeSheet(page)).toBeHidden();
  expect(new Set(keys).size).toBe(1);
  const stored = await storedSessions(request);
  expect(stored).toHaveLength(1);
  expect(stored[0]).toMatchObject({ activity: "theory", seconds: 600, rating: 5, note: "corrected note" });
});

test("Keep going after a save whose answer was lost goes on with the same session", async ({
  page,
  request,
}) => {
  await holdTheClock(page);
  await timeASession(page, "technique", "15:00");
  // The first save reaches the server and is stored, and no answer comes
  // back to it or to the two tries the page makes on its own.
  let down = true;
  const keys = [];
  await page.route(
    (url) => url.pathname === "/api/practice/sessions",
    async (route) => {
      if (route.request().method() !== "POST") return route.fallback();
      keys.push(route.request().postDataJSON().client_key);
      if (!down) return route.fallback();
      if (keys.length === 1) await route.fetch();
      return route.abort("connectionreset");
    },
  );
  await page.locator(".finish-session").click();
  await closeSheet(page).locator(".save-session").click();
  await expect
    .poll(async () => {
      await page.clock.runFor(500);
      return keys.length;
    })
    .toBe(3);
  await expect(closeSheet(page).locator(".close-error")).toBeVisible();
  down = false;

  // Closed with Esc, which is Keep going: the clock runs on, the moments
  // spent on the save that was lost included.
  await page.keyboard.press("Escape");
  await expect(closeSheet(page)).toBeHidden();
  await page.clock.runFor("02:00");
  await expect(liveCard(page).locator(".live-clock")).toHaveText(/^17:0\d$/);

  await page.locator(".finish-session").click();
  await closeSheet(page).locator(".save-session").click();
  // The session ends only once the save, patch and all, has been answered.
  await expect(liveCard(page)).toHaveCount(0);
  expect(new Set(keys).size).toBe(1);
  const stored = await storedSessions(request);
  expect(stored).toHaveLength(1);
  expect(stored[0].activity).toBe("technique");
  // Fifteen minutes, the save that was lost, and two more.
  expect(stored[0].seconds).toBeGreaterThanOrEqual(1020);
  expect(stored[0].seconds).toBeLessThan(1030);
});

test("time the device spent asleep is not counted, and the sheet says so", async ({ page, request }) => {
  await holdTheClock(page);
  await timeASession(page, "technique", "25:00");
  await page.clock.fastForward("09:00:00");
  await expect(liveCard(page).locator(".live-clock")).toHaveText("25:00");
  await expect(liveCard(page).locator(".live-gap")).toContainText("couldn't run for 9h");

  await page.locator(".finish-session").click();
  await expect(closeSheet(page).locator(".close-clock")).toHaveText("25:00");
  await expect(closeSheet(page).locator(".close-gap")).toContainText("couldn't run for 9h");
  await closeSheet(page).locator(".save-session").click();
  await expect(liveCard(page)).toHaveCount(0);
  expect((await storedSessions(request)).map((s) => s.seconds)).toEqual([1500]);

  // Left after a night asleep, it stores the time seen too.
  await timeASession(page, "theory", "04:00");
  await page.clock.fastForward("08:00:00");
  await page.locator('nav[aria-label="Main"] [data-nav="trainers"]').click();
  await expect
    .poll(async () => (await storedSessions(request)).map((s) => s.seconds).sort((a, b) => a - b))
    .toEqual([240, 1500]);
});

test("a forgotten timer can be thrown away from the sheet", async ({ page, request }) => {
  await holdTheClock(page);
  await timeASession(page, "technique", "03:00");
  await page.clock.fastForward("10:00:00");
  await page.locator(".finish-session").click();
  await closeSheet(page).locator(".discard-live").click();
  // Asked first, with focus on the question; Back keeps it, and focus goes
  // back to the button that asked.
  await expect(closeSheet(page).locator(".discard-no")).toBeFocused();
  await closeSheet(page).locator(".discard-no").click();
  await expect(closeSheet(page).locator(".discard-live")).toBeFocused();
  await expect(liveCard(page)).toBeVisible();
  await closeSheet(page).locator(".discard-live").click();
  await closeSheet(page).locator(".discard-yes").click();
  await expect(closeSheet(page)).toBeHidden();
  await expect(liveCard(page)).toHaveCount(0);
  await expect(page.locator(".live-notice")).toContainText("Nothing of that session was saved");
  // Nothing goes out on leaving, either.
  await page.goto("/#/trainers");
  await expect(page.getByRole("heading", { level: 1, name: "Trainers" })).toBeVisible();
  expect(await storedSessions(request)).toEqual([]);
});

test("a session the server couldn't take on leaving is kept, said, and sent again", async ({
  page,
  request,
}) => {
  await holdTheClock(page);
  let down = true;
  const keys = [];
  await page.route(
    (url) => url.pathname === "/api/practice/sessions",
    (route) => {
      if (route.request().method() !== "POST") return route.fallback();
      keys.push(route.request().postDataJSON().client_key);
      return down ? route.abort("internetdisconnected") : route.fallback();
    },
  );
  await timeASession(page, "free", "06:00");
  await page.locator('nav[aria-label="Main"] [data-nav="trainers"]').click();
  await expect(page.getByRole("heading", { level: 1, name: "Trainers" })).toBeVisible();
  // The send on leaving, and the two tries it makes on its own, all refused.
  await expect
    .poll(async () => {
      await page.clock.runFor(500);
      return keys.length;
    })
    .toBe(3);

  // Back on the practice page it says so, still unable to send it.
  await page.locator('nav[aria-label="Main"] [data-nav="practice"]').click();
  const notice = page.locator(".unsaved-notice");
  await expect
    .poll(async () => {
      await page.clock.runFor(500);
      return notice.count();
    })
    .toBe(1);
  await expect(notice).toContainText("hasn't reached the server yet");
  expect(await storedSessions(request)).toEqual([]);

  // Once the server can be reached, Try again stores it once, under its key.
  down = false;
  await notice.locator(".retry-unsaved").click();
  await expect(notice).toHaveCount(0);
  await expect(sessionRows(page).filter({ hasText: "Playing freely" })).toHaveCount(1);
  expect(new Set(keys).size).toBe(1);
  expect((await storedSessions(request)).map((s) => [s.activity, s.seconds])).toEqual([["free", 360]]);
});

test("a screen locked mid-session is asked about: all of it, or the time the timer saw", async ({
  page,
  request,
}) => {
  await holdTheClock(page);
  await timeASession(page, "technique", "00:30");
  // Twenty minutes the timer did not see - a locked screen looks the same as
  // a sleeping device, and the person may have been practising throughout.
  await page.clock.fastForward("20:00");
  await expect(liveCard(page).locator(".live-clock")).toHaveText("0:30");

  await page.locator(".finish-session").click();
  const choice = closeSheet(page).getByRole("group", { name: /couldn't run for 20m/ });
  const seen = choice.getByRole("radio", { name: "Count the time the timer saw (0:30)" });
  const all = choice.getByRole("radio", { name: "Count all of it (20:30)" });
  // The time seen until somebody says otherwise.
  await expect(seen).toBeChecked();
  await expect(closeSheet(page).locator(".close-clock")).toHaveText("0:30");
  await all.check();
  await expect(closeSheet(page).locator(".close-clock")).toHaveText("20:30");
  await closeSheet(page).locator(".save-session").click();
  await expect(liveCard(page)).toHaveCount(0);
  expect((await storedSessions(request)).map((s) => s.seconds)).toEqual([1230]);
});

test("the ten-second floor is for the length chosen", async ({ page, request }) => {
  await holdTheClock(page);
  await timeASession(page, "technique", "00:05");
  await page.clock.fastForward("15:00");
  await page.locator(".finish-session").click();
  // Five seconds seen: kept to that, it is not a session.
  await closeSheet(page).locator(".save-session").click();
  await expect(page.locator(".live-notice")).toContainText("under ten seconds");
  expect(await storedSessions(request)).toEqual([]);

  // Counting all of it, it is.
  await timeASession(page, "technique", "00:05");
  await page.clock.fastForward("15:00");
  await page.locator(".finish-session").click();
  await closeSheet(page).getByRole("radio", { name: /Count all of it/ }).check();
  await closeSheet(page).locator(".save-session").click();
  await expect(liveCard(page)).toHaveCount(0);
  expect((await storedSessions(request)).map((s) => s.seconds)).toEqual([905]);
});

test("the screen is kept awake while a session runs, asked again when it comes back, and let go", async ({
  page,
}) => {
  await page.addInitScript(() => {
    window.__wake = [];
    Object.defineProperty(navigator, "wakeLock", {
      configurable: true,
      value: {
        async request(type) {
          window.__wake.push(`request:${type}`);
          const lock = new EventTarget();
          lock.release = async () => {
            window.__wake.push("release");
            lock.dispatchEvent(new Event("release"));
          };
          window.__lastLock = lock;
          return lock;
        },
      },
    });
  });
  await holdTheClock(page);
  const wake = () => page.evaluate(() => window.__wake);
  expect(await wake()).toEqual([]);

  await timeASession(page, "technique", "01:00");
  await expect.poll(wake).toEqual(["request:screen"]);

  // Hidden, the system lets it go; back in view, it is asked for again.
  await page.evaluate(() => {
    window.__lastLock.dispatchEvent(new Event("release"));
    document.dispatchEvent(new Event("visibilitychange"));
  });
  await expect.poll(wake).toEqual(["request:screen", "request:screen"]);

  await page.locator(".finish-session").click();
  await closeSheet(page).locator(".save-session").click();
  await expect(liveCard(page)).toHaveCount(0);
  await expect.poll(wake).toEqual(["request:screen", "request:screen", "release"]);
});

test("a kept session whose session was deleted meanwhile is not brought back", async ({
  page,
  request,
}) => {
  await holdTheClock(page);
  await timeASession(page, "theory", "03:00");
  // Closed: the beacon stores it, and the device keeps it until it hears so -
  // which, offline as the page opens again, it does not.
  await page.route(
    (url) => url.pathname === "/api/practice/sessions",
    (route) =>
      route.request().method() === "POST" && route.request().resourceType() !== "ping"
        ? route.abort("internetdisconnected")
        : route.fallback(),
  );
  await page.reload();
  await expect.poll(async () => (await storedSessions(request)).length).toBe(1);
  const notice = page.locator(".unsaved-notice");
  await expect
    .poll(async () => {
      await page.clock.runFor(500);
      return notice.count();
    })
    .toBe(1);

  // Meanwhile the session is deleted on another device.
  const [stored] = await storedSessions(request);
  expect((await request.delete(`/api/practice/sessions/${stored.id}`)).ok()).toBe(true);

  await page.unrouteAll({ behavior: "wait" });
  await notice.locator(".retry-unsaved").click();
  await expect(notice).toHaveCount(0);
  // Not sent again into a new session, and nothing to say about it.
  expect(await storedSessions(request)).toEqual([]);
  await expect(page.locator(".let-go-notice")).toHaveCount(0);
});

test("a kept change does not write over one made elsewhere meanwhile, and says so", async ({
  page,
  request,
}) => {
  await holdTheClock(page);
  await timeASession(page, "theory", "10:00");
  let down = true;
  let posts = 0;
  await page.route(
    (url) => url.pathname === "/api/practice/sessions",
    async (route) => {
      if (route.request().method() !== "POST") return route.fallback();
      posts += 1;
      if (!down) return route.fallback();
      if (posts === 1) await route.fetch();
      return route.abort("connectionreset");
    },
  );
  // Saved with a 2, the answer lost; then changed to a 5 here.
  await page.locator(".finish-session").click();
  await closeSheet(page).getByRole("radio", { name: "2" }).click();
  await closeSheet(page).locator(".save-session").click();
  await expect
    .poll(async () => {
      await page.clock.runFor(500);
      return posts;
    })
    .toBe(3);
  await closeSheet(page).getByRole("radio", { name: "5" }).click();

  // Left while still offline: kept, with its change.
  await page.goto("/#/trainers");
  await expect
    .poll(async () => {
      await page.clock.runFor(500);
      return posts;
    })
    .toBe(6);

  // Meanwhile another device sets it to 3.
  const [stored] = await storedSessions(request);
  expect(stored.rating).toBe(2);
  const elsewhere = await request.patch(`/api/practice/sessions/${stored.id}`, { data: { rating: 3 } });
  expect(elsewhere.ok(), await elsewhere.text()).toBe(true);

  down = false;
  await page.goto("/#/practice");
  await expect(page.locator(".let-go-notice")).toContainText("changed elsewhere");
  await expect(page.locator(".unsaved-notice")).toHaveCount(0);
  const after = await storedSessions(request);
  expect(after.map((s) => [s.id, s.rating])).toEqual([[stored.id, 3]]);

  await page.locator(".dismiss-let-go").click();
  await expect(page.locator(".let-go-notice")).toHaveCount(0);
});

test("a gap answered in the sheet but never saved is stored as the time the timer saw", async ({
  page,
  request,
}) => {
  await holdTheClock(page);
  await timeASession(page, "technique", "02:00");
  await page.clock.fastForward("30:00");
  await page.locator(".finish-session").click();
  await closeSheet(page).getByRole("radio", { name: /Count all of it/ }).check();
  await expect(closeSheet(page).locator(".close-clock")).toHaveText("32:00");
  // Left without Save: nobody confirmed the time the timer missed.
  await page.goto("/#/trainers");
  await expect
    .poll(async () => (await storedSessions(request)).map((s) => s.seconds))
    .toEqual([120]);
});

test("Count all of it covers the gap it answered, not one that comes after", async ({ page, request }) => {
  await holdTheClock(page);
  let down = true;
  await page.route(
    (url) => url.pathname === "/api/practice/sessions",
    (route) =>
      route.request().method() === "POST" && down ? route.abort("internetdisconnected") : route.fallback(),
  );
  // Thirty seconds, then twenty minutes behind a locked screen, counted.
  await timeASession(page, "technique", "00:30");
  await page.clock.fastForward("20:00");
  await page.locator(".finish-session").click();
  await closeSheet(page).getByRole("radio", { name: /Count all of it/ }).check();
  await expect(closeSheet(page).locator(".close-clock")).toHaveText("20:30");
  // Saved while offline: refused, so Keep going.
  await closeSheet(page).locator(".save-session").click();
  await expect
    .poll(async () => {
      await page.clock.runFor(500);
      return closeSheet(page).locator(".close-error").count();
    })
    .toBe(1);
  await closeSheet(page).locator(".keep-going").click();

  // A minute more, then a night asleep: a gap nobody has answered for.
  await page.clock.runFor("01:00");
  await page.clock.fastForward("08:00:00");
  await page.locator(".finish-session").click();
  const asked = closeSheet(page).getByRole("group", { name: /couldn't run for 8h\. Count/ });
  await expect(asked).toBeVisible();
  await expect(asked.getByRole("radio", { name: /Count the time the timer saw/ })).toBeChecked();
  await expect(closeSheet(page).locator(".close-clock")).toHaveText(/^21:3\d$/);
  await page.keyboard.press("Escape");

  // Closed with that unanswered: the twenty minutes count, the night does not.
  down = false;
  await page.reload();
  await expect
    .poll(async () => (await storedSessions(request)).map((s) => s.seconds))
    .toEqual([expect.any(Number)]);
  await expect
    .poll(async () => (await storedSessions(request))[0].seconds)
    .toBeGreaterThanOrEqual(1290);
  const [stored] = await storedSessions(request);
  expect(stored.seconds).toBeLessThan(1300);
});

test("a choice in the sheet that was not saved is asked again from the time seen", async ({ page, request }) => {
  await holdTheClock(page);
  await timeASession(page, "technique", "00:30");
  await page.clock.fastForward("20:00");
  await page.locator(".finish-session").click();
  await closeSheet(page).getByRole("radio", { name: /Count all of it/ }).check();
  // Not saved: Keep going instead, then a night asleep.
  await closeSheet(page).locator(".keep-going").click();
  await page.clock.runFor("01:00");
  await page.clock.fastForward("08:00:00");

  await page.locator(".finish-session").click();
  const asked = closeSheet(page).getByRole("group", { name: /couldn't run for 8h 20m\. Count/ });
  await expect(asked).toBeVisible();
  await expect(asked.getByRole("radio", { name: /Count the time the timer saw/ })).toBeChecked();
  await expect(closeSheet(page).locator(".close-clock")).toHaveText("1:30");
  await closeSheet(page).locator(".save-session").click();
  await expect(liveCard(page)).toHaveCount(0);
  expect((await storedSessions(request)).map((s) => s.seconds)).toEqual([90]);
});
