// The practice timer and session panel on a real score. Its own file: the specs
// that delete practice history refuse a library with a score in it.
import fs from "node:fs";
import path from "node:path";

import { expect, test } from "@playwright/test";

import { localDay } from "../../src/lib/practice.js";
import { NOTATION_ONLY_FIXTURE } from "./support/files.js";
import { libraryDir, refuseUnlessThrowaway, scores, stopIfRefused, uploadScore } from "./support/library.js";

const SCORE_NAME = "practice-timer-fixture.musicxml";
// A second score, so the route swaps `id` on the same Viewer instance.
const OTHER_NAME = "practice-timer-fixture-two.musicxml";

const panel = (page) => page.locator(".session-detail");
const timer = (page) => page.locator("button.timer");

// replace: every test uploads to the same path (see removeFixtureFiles).
const upload = (request, name) =>
  uploadScore(request, name, fs.readFileSync(NOTATION_ONLY_FIXTURE), { mimeType: "application/xml", replace: true });

const OWN_PATHS = [SCORE_NAME, OTHER_NAME].map((name) => `Uploads/${name}`);

// The files stay between tests: removing them marks scores missing, and a scan
// finding no files while scores exist refuses to reconcile. Removed at the end.
async function removeFixtureFiles() {
  for (const name of [SCORE_NAME, OTHER_NAME]) {
    const target = path.join(libraryDir(), "Uploads", name);
    if (fs.existsSync(target)) fs.rmSync(target);
  }
}

let score;

test.beforeEach(async ({ request }) => {
  // This spec's own fixtures may still be on record from an earlier test.
  await refuseUnlessThrowaway(request, {
    allowed: (s) => OWN_PATHS.includes(s.path),
    because: "this spec deletes practice history",
  });

  // Other specs clear history on the way in, so the last leaves rows behind.
  const stale = (await (await request.get("/api/practice/sessions?limit=1000")).json()).sessions;
  for (const session of stale) await request.delete(`/api/practice/sessions/${session.id}`);

  score = await upload(request, SCORE_NAME);
});

test.afterAll(async () => {
  await removeFixtureFiles();
});

test.afterEach(async ({ request }) => {
  stopIfRefused();
  const sessions = (await (await request.get("/api/practice/sessions?limit=1000")).json())
    .sessions;
  for (const session of sessions) await request.delete(`/api/practice/sessions/${session.id}`);
});

/** Runs the timer long enough to be stored (sessions under ten seconds aren't). */
async function practiseFor(page, seconds = 12) {
  await timer(page).click();
  await expect(timer(page)).toHaveClass(/on/);
  await page.waitForTimeout(seconds * 1000);
  await timer(page).click();
}

test("stopping the timer stores a session, and the panel adds detail to that session", async ({
  page,
  request,
}) => {
  await page.goto(`/#/score/${score.id}`);
  await expect(timer(page)).toBeVisible();

  await practiseFor(page);
  await expect(panel(page)).toBeVisible();
  // The length and the day it was filed under, stated back.
  await expect(panel(page)).toContainText(localDay());

  const logged = (await (await request.get("/api/practice/sessions")).json()).sessions;
  expect(logged).toHaveLength(1);
  expect(logged[0].seconds).toBeGreaterThanOrEqual(10);
  expect(logged[0].score_id).toBe(score.id);
  expect(logged[0].local_date).toBe(localDay());
  expect(logged[0].local_date_source).toBe("recorded");
  // Nothing has been said about it yet.
  expect(logged[0].rating).toBeNull();

  await page.locator('[data-rating="4"]').click();
  await page.locator(".detail-mode").selectOption("section");
  await page.locator(".detail-bar").first().fill("17");
  await page.locator(".detail-bar").nth(1).fill("32");
  await page.locator(".detail-tempo").fill("76");
  await page.locator(".detail-target-tempo").fill("120");
  await page.locator(".detail-note").fill("left hand still behind");
  await page.locator(".save-detail").click();
  await expect(panel(page)).toHaveCount(0);

  const stored = (await (await request.get("/api/practice/sessions")).json()).sessions;
  expect(stored).toHaveLength(1);
  expect(stored[0].id).toBe(logged[0].id);
  expect(stored[0].rating).toBe(4);
  expect(stored[0].mode).toBe("section");
  expect(stored[0].from_bar).toBe(17);
  expect(stored[0].to_bar).toBe(32);
  expect(stored[0].tempo_bpm).toBe(76);
  expect(stored[0].target_tempo_bpm).toBe(120);
  expect(stored[0].note).toBe("left hand still behind");
  // Derived from the two tempos, not stored.
  expect(stored[0].reached_target).toBe(false);
});

test("a field left empty is unset rather than zero", async ({ page, request }) => {
  // Number(null) is 0, which the server would refuse.
  await page.goto(`/#/score/${score.id}`);
  await practiseFor(page);
  await expect(panel(page)).toBeVisible();

  await page.locator(".detail-tempo").fill("76");
  await page.locator(".detail-tempo").fill("");
  await page.locator(".detail-note").fill("no tempo worth naming");
  await page.locator(".save-detail").click();

  await expect(panel(page)).toHaveCount(0);
  await expect(page.locator(".detail-hint")).toHaveCount(0);
  const stored = (await (await request.get("/api/practice/sessions")).json()).sessions;
  expect(stored[0].tempo_bpm).toBeNull();
  expect(stored[0].note).toBe("no tempo worth naming");
});

test("closing the panel keeps the session it was about", async ({ page, request }) => {
  await page.goto(`/#/score/${score.id}`);
  await practiseFor(page);
  await expect(panel(page)).toBeVisible();
  await page.locator(".close-detail").click();
  await expect(panel(page)).toHaveCount(0);

  const stored = (await (await request.get("/api/practice/sessions")).json()).sessions;
  expect(stored).toHaveLength(1);
  expect(stored[0].rating).toBeNull();
});

test("moving to another score closes the panel rather than aiming it there", async ({
  page,
  request,
}) => {
  // The route swaps `id` on the same Viewer, so an open panel would save onto
  // the previous score. A hash change, since goto() destroys the panel anyway.
  const other = await upload(request, OTHER_NAME);

  await page.goto(`/#/score/${score.id}`);
  await practiseFor(page);
  await expect(panel(page)).toBeVisible();
  const logged = (await (await request.get("/api/practice/sessions")).json()).sessions;
  expect(logged).toHaveLength(1);

  await page.evaluate((id) => {
    window.location.hash = `#/score/${id}`;
  }, other.id);
  await expect(page.locator("header .title")).toContainText("Notation-only example");
  await expect(panel(page)).toHaveCount(0);

  const after = (await (await request.get("/api/practice/sessions")).json()).sessions;
  expect(after).toHaveLength(1);
  expect(after[0].id).toBe(logged[0].id);
  expect(after[0].rating).toBeNull();
});

test("a session that runs past midnight is filed on the day it started", async ({
  page,
  request,
}) => {
  // A fake clock at a fixed local time, so both days are known.
  const beforeMidnight = new Date(2026, 7, 17, 23, 59, 50);
  await page.clock.install({ time: beforeMidnight });
  await page.goto(`/#/score/${score.id}`);
  await expect(timer(page)).toBeVisible();

  await timer(page).click();
  await expect(timer(page)).toHaveClass(/on/);
  // Past midnight, and past the ten-second floor.
  await page.clock.fastForward("00:30");
  await timer(page).click();
  await expect(panel(page)).toBeVisible();

  const stored = (await (await request.get("/api/practice/sessions")).json()).sessions;
  expect(stored).toHaveLength(1);
  expect(stored[0].local_date).toBe("2026-08-17");
  expect(stored[0].local_date_source).toBe("recorded");
});

test("a session the device slept through is saved, then offered back to trim", async ({
  page,
  request,
}) => {
  // fastForward jumps the clock and fires each due timer once, which is what
  // a device waking from sleep does; runFor is ten minutes of a page awake.
  await page.clock.install();
  await page.goto(`/#/score/${score.id}`);
  await expect(timer(page)).toBeVisible();
  await timer(page).click();
  await expect(timer(page)).toHaveClass(/on/);
  await page.clock.runFor("10:00");
  // The clock reads m:ss under an hour, h:mm:ss past it.
  await expect(timer(page).locator(".timer-time")).toHaveText("10:00");
  await page.clock.fastForward("02:00:00");
  await expect(timer(page).locator(".timer-time")).toHaveText("2:10:00");
  await timer(page).click();

  const check = page.locator(".session-check");
  await expect(check).toContainText("the timer could not run");
  await expect(check).toContainText("All of it was saved");
  const stored = (await (await request.get("/api/practice/sessions")).json()).sessions;
  expect(stored).toHaveLength(1);
  expect(stored[0].seconds).toBeGreaterThanOrEqual(2 * 3600 + 600);

  await check.locator(".keep-seen").click();
  await expect(check).toHaveCount(0);
  const trimmed = (await (await request.get("/api/practice/sessions")).json()).sessions;
  expect(trimmed).toHaveLength(1);
  expect(trimmed[0].seconds).toBeGreaterThanOrEqual(600);
  expect(trimmed[0].seconds).toBeLessThan(700);
});

test("a session longer than a session can hold is saved at the most it holds, and can be discarded", async ({
  page,
  request,
}) => {
  // The server refuses a session over a day.
  await page.clock.install();
  await page.goto(`/#/score/${score.id}`);
  await expect(timer(page)).toBeVisible();
  await timer(page).click();
  await expect(timer(page)).toHaveClass(/on/);
  await page.clock.fastForward(25 * 3600 * 1000);
  await timer(page).click();

  const check = page.locator(".session-check");
  await expect(check).toContainText("One session holds at most 24h");
  await expect(page.locator(".practice-error")).toHaveCount(0);
  const stored = (await (await request.get("/api/practice/sessions")).json()).sessions;
  expect(stored.map((s) => s.seconds)).toEqual([86_400]);

  await check.locator(".discard-session").click();
  await expect(check).toHaveCount(0);
  await expect(panel(page)).toHaveCount(0);
  expect((await (await request.get("/api/practice/sessions")).json()).sessions).toEqual([]);
});

/** Ten minutes of timer, then eight hours asleep. The page clock ends eight
 * hours ahead of the server's, which the beacon lookup must allow for. */
async function sleepThroughASession(page) {
  await page.clock.install();
  await page.goto(`/#/score/${score.id}`);
  await expect(timer(page)).toBeVisible();
  await timer(page).click();
  await expect(timer(page)).toHaveClass(/on/);
  await page.clock.runFor("10:00");
  await page.clock.fastForward("08:00:00");
}

const storedSessions = async (request) =>
  (await (await request.get("/api/practice/sessions")).json()).sessions;
const storedChecks = (page) =>
  page.evaluate(() => {
    try {
      return localStorage.getItem("fermata.sessionChecks");
    } catch {
      return "unreadable";
    }
  });
const SLEPT = "the timer could not run";

test("a slept-through session is still asked about after going straight to another page", async ({
  page,
  request,
}) => {
  // Leaving the viewer unmounts it, and the question has to outlive it.
  await sleepThroughASession(page);
  await page.goto("/#/practice");
  await expect(page.locator("section.week")).toBeVisible();

  const check = page.locator(".session-check");
  await expect(check).toContainText(SLEPT);
  await expect(check.locator(".check-piece")).toHaveText(score.title);
  const stored = await storedSessions(request);
  expect(stored).toHaveLength(1);
  expect(stored[0].seconds).toBeGreaterThanOrEqual(8 * 3600 + 600);

  await check.locator(".keep-seen").click();
  await expect(check).toHaveCount(0);
  const trimmed = await storedSessions(request);
  expect(trimmed[0].seconds).toBeGreaterThanOrEqual(600);
  expect(trimmed[0].seconds).toBeLessThan(700);
});

test("a slept-through session stored as the page closed is asked about on the next load", async ({
  page,
  request,
}) => {
  // The page going away stores the session by beacon, which answers nothing
  // back; the question waits for the next load and finds the session there.
  await sleepThroughASession(page);
  await page.reload();
  const check = page.locator(".session-check");
  // The lookup retries on a timer the fake clock drives, so keep it moving.
  await expect
    .poll(async () => {
      await page.clock.runFor(1000);
      return check.count();
    })
    .toBe(1);

  await expect(check).toContainText(SLEPT);
  await check.locator(".discard-session").click();
  await expect(check).toHaveCount(0);
  expect(await storedSessions(request)).toEqual([]);
  // Answered once, and not asked again.
  expect(await storedChecks(page)).toBeNull();
  await page.reload();
  await expect(timer(page)).toBeVisible();
  await page.clock.runFor(6000);
  await expect(check).toHaveCount(0);
});

test("a question whose session was deleted and its id reused acts on nothing", async ({
  page,
  request,
}) => {
  // Deleting the highest row frees its id for reuse; one session first, so
  // the slept one is the highest.
  const earlier = await request.post(`/api/scores/${score.id}/practice`, {
    data: { seconds: 60 },
  });
  expect(earlier.ok(), await earlier.text()).toBe(true);
  await sleepThroughASession(page);
  await page.goto("/#/practice");
  const check = page.locator(".session-check");
  await expect(check).toContainText(SLEPT);
  const slept = Number(await check.getAttribute("data-session"));
  const sleptDay = (await storedSessions(request)).find((s) => s.id === slept).local_date;

  // Deleted elsewhere, and its id handed to an ordinary fifteen minutes on
  // the same piece and day.
  expect((await request.delete(`/api/practice/sessions/${slept}`)).ok()).toBe(true);
  const unrelated = await (
    await request.post(`/api/scores/${score.id}/practice`, {
      data: { seconds: 900, local_date: sleptDay },
    })
  ).json();
  expect(unrelated.session.id).toBe(slept);

  await check.locator(".discard-session").click();
  await expect(check).toHaveCount(0);
  const kept = await storedSessions(request);
  expect(kept.map((s) => s.seconds).sort((a, b) => a - b)).toEqual([60, 900]);
  expect(await storedChecks(page)).toBeNull();
});

test("on the next load, a question whose session's id was reused is dropped unasked", async ({
  page,
  request,
}) => {
  // Checked before showing, not only before acting.
  const earlier = await request.post(`/api/scores/${score.id}/practice`, {
    data: { seconds: 60 },
  });
  expect(earlier.ok(), await earlier.text()).toBe(true);
  await sleepThroughASession(page);
  await page.goto("/#/practice");
  const check = page.locator(".session-check");
  await expect(check).toContainText(SLEPT);
  const slept = Number(await check.getAttribute("data-session"));
  const sleptDay = (await storedSessions(request)).find((s) => s.id === slept).local_date;

  expect((await request.delete(`/api/practice/sessions/${slept}`)).ok()).toBe(true);
  const unrelated = await (
    await request.post(`/api/scores/${score.id}/practice`, {
      data: { seconds: 900, local_date: sleptDay },
    })
  ).json();
  expect(unrelated.session.id).toBe(slept);

  await page.reload();
  await expect(page.locator("section.week")).toBeVisible();
  await expect.poll(() => storedChecks(page)).toBeNull();
  await expect(check).toHaveCount(0);
  const kept = await storedSessions(request);
  expect(kept.map((s) => s.seconds).sort((a, b) => a - b)).toEqual([60, 900]);
});

test("the question waits while gig mode is on", async ({ page, request }) => {
  // Fullscreen refused, as on a phone, so gig mode runs windowed and the
  // panel would otherwise sit over the gig controls.
  await page.addInitScript(() => {
    Element.prototype.requestFullscreen = () => Promise.reject(new Error("refused"));
  });
  await sleepThroughASession(page);
  await page.getByRole("button", { name: "Perform", exact: true }).click();
  await page.locator(".practice-indicator").click();
  // Wait for the held marker, so the panel's absence is gig mode's doing.
  await expect.poll(async () => (await storedSessions(request)).length).toBe(1);
  const [stored] = await storedSessions(request);
  await expect(page.locator(".session-check-held")).toHaveAttribute(
    "data-session",
    String(stored.id),
  );
  await expect(page.locator(".session-check")).toHaveCount(0);

  await page.getByRole("button", { name: /Leave Perform/ }).click();
  await expect(page.locator(".session-check")).toContainText(SLEPT);
});

test("a stored check that cannot be read does not stop the session being saved", async ({
  page,
  request,
}) => {
  await sleepThroughASession(page);
  // Written after the page loaded - by another tab, or another version -
  // so it is what the stop itself reads.
  await page.evaluate(() => localStorage.setItem("fermata.sessionChecks", "[null]"));
  await timer(page).click();
  await expect(page.locator(".session-check")).toContainText(SLEPT);
  await expect(page.locator(".practice-error")).toHaveCount(0);
  expect((await storedSessions(request)).length).toBe(1);
});

test("with storage refused, the question is still asked on the page that raised it", async ({
  page,
  request,
}) => {
  await page.addInitScript(() => {
    const refuse = () => {
      throw new DOMException("refused", "SecurityError");
    };
    Storage.prototype.getItem = refuse;
    Storage.prototype.setItem = refuse;
    Storage.prototype.removeItem = refuse;
  });
  await sleepThroughASession(page);
  await timer(page).click();
  await expect(page.locator(".session-check")).toContainText(SLEPT);
  expect((await storedSessions(request)).length).toBe(1);
});

test("a question whose session could not be confirmed at load is asked once the server answers", async ({
  page,
}) => {
  // A question that already knows its session, left by an earlier page.
  const stored = 9 * 3600;
  const check = {
    key: `${score.id}:1`,
    id: 4242,
    scoreId: score.id,
    localDate: localDay(),
    title: null,
    total: stored,
    unseen: 8 * 3600,
    stored,
    seen: 3600,
    createdAt: Date.now(),
  };
  await page.addInitScript((c) => localStorage.setItem("fermata.sessionChecks", JSON.stringify([c])), check);
  // The first two confirming reads find the server restarting.
  let reads = 0;
  await page.route(
    (url) => url.pathname === "/api/practice/sessions",
    (route) => {
      if (route.request().method() !== "GET") return route.fallback();
      reads += 1;
      if (reads <= 2) return route.fulfill({ status: 503, json: { detail: "the server is restarting" } });
      return route.fulfill({
        json: {
          sessions: [
            { id: 4242, score_id: score.id, local_date: check.localDate, seconds: stored, started_at: "2026-01-01 00:00:00" },
          ],
        },
      });
    },
  );
  await page.goto("/#/");
  await expect(page.locator(".session-check")).toContainText(SLEPT, { timeout: 15_000 });
  expect(reads).toBe(3);
});

test("the session reaches the library's own view of the score", async ({ page, request }) => {
  await page.goto(`/#/score/${score.id}`);
  await practiseFor(page);
  await expect(panel(page)).toBeVisible();

  // By id: the other fixture's row may be on record with the same title.
  const listed = await scores(request);
  const mine = listed.find((s) => s.id === score.id);
  expect(mine.practice_seconds).toBeGreaterThanOrEqual(10);
  // A day, not a timestamp.
  expect(mine.last_practiced).toBe(localDay());

  await page.goto("/#/");
  await expect(page.locator(".card .practiced")).toHaveText("practiced today");
});

test("the library asks for scores with the browser's today, like the practice page's own calls (#299)", async ({
  page,
}) => {
  const [request] = await Promise.all([
    page.waitForRequest((r) => r.url().includes("/api/scores?")),
    page.goto("/#/"),
  ]);
  const url = new URL(request.url());
  expect(url.searchParams.get("today")).toBe(localDay());
});

test("a rejected scores query surfaces an error rather than leaving the previous list under a filter it no longer matches (#299)", async ({
  page,
  request,
}) => {
  // A skewed device clock gets a 422; simulated here so the host clock
  // doesn't matter. The practice logged first gives "Recent" something to show.
  const logged = await request.post(`/api/scores/${score.id}/practice`, {
    data: { seconds: 600 },
  });
  expect(logged.ok(), await logged.text()).toBe(true);

  await page.goto("/#/");
  await expect(page.locator(".card").first()).toBeVisible();

  let intercepted = false;
  await page.route("**/api/scores?*", async (route) => {
    if (intercepted) return route.continue();
    intercepted = true;
    await route.fulfill({
      status: 422,
      contentType: "application/json",
      body: JSON.stringify({ detail: "today must be between 2024-01-01 and 2099-01-01" }),
    });
  });

  await page.locator(".side-item", { hasText: "Recent" }).click();

  const error = page.locator(".load-error");
  await expect(error).toBeVisible();
  await expect(page.locator(".grid")).toHaveCount(0);

  // The route rejects only once, so Try again reaches the real server.
  await error.getByRole("button", { name: "Try again" }).click();
  await expect(error).toHaveCount(0);
  await expect(page.locator(".card").first()).toBeVisible();
});
