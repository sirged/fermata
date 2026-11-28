// The fret drill's weak-positions panel (#235). trainer_attempts has no DELETE,
// so this name sorts before every spec that answers a fret question.
import { expect, test } from "@playwright/test";

import { forbiddenWord } from "../../src/lib/practice.js";
import { refuseUnlessThrowaway } from "./support/library.js";
import { resetTrainer as reset } from "./support/trainer.js";

const drill = (page) => page.locator("section.drill");
const startButton = (page) => page.locator(".start-drill");
const panel = (page) => page.locator(".position-counts");
const rows = (page) => panel(page).locator("li");

test.beforeEach(async ({ page, request }) => {
  await refuseUnlessThrowaway(request, { because: "these tests delete practice history" });
  await reset(request);
});

function question(page) {
  return drill(page).evaluate((el) => ({
    note: el.dataset.questionNote,
    string: el.dataset.questionString ? Number(el.dataset.questionString) : null,
    fret: el.dataset.questionFret === "" ? null : Number(el.dataset.questionFret),
  }));
}

// Must run first in the suite (see the header).

test("with no attempts anywhere yet, the panel shows its empty state", async ({
  page,
  request,
}) => {
  const { total } = await (await request.get("/api/trainer/attempts")).json();
  expect(
    total,
    "trainer_attempts already has rows - this test has to run before anything in " +
      "the suite answers a fret-to-note question; see this file's own header on ordering.",
  ).toBe(0);

  await page.goto("/#/fretboard");
  await expect(drill(page)).toBeVisible();
  await expect(panel(page)).toHaveAttribute("data-loaded", "1");
  await expect(panel(page)).toHaveAttribute("data-row-count", "0");
  await expect(panel(page).locator(".empty-state")).toBeVisible();

  const text = await panel(page).textContent();
  expect(forbiddenWord(text), text).toBeNull();
  expect(text).not.toMatch(/%/);
});

// Misses on two frets of one string, plus one elsewhere, tell grouping by
// (string, fret) apart from grouping by string alone.

test("misses on two different frets of the same string stay in separate rows, most-missed first, and keep updating live", async ({
  page,
  request,
}) => {
  // Fret 5 on another string: a key that dropped the string would merge this
  // into string 3's fret-5 count.
  const noise = await request.post("/api/trainer/attempts", {
    data: {
      drill: "fret_to_note",
      direction: "position_to_note",
      target_string: 6,
      target_fret: 5,
      target_note: "A",
      given_note: "B",
    },
  });
  expect(noise.ok(), await noise.text()).toBe(true);

  await page.goto("/#/fretboard");
  await expect(drill(page)).toBeVisible();

  // The seeded row alone, before anything is answered here.
  await expect(rows(page)).toHaveCount(1);
  await expect(rows(page).first()).toHaveAttribute("data-string", "6");
  await expect(rows(page).first()).toHaveAttribute("data-fret", "5");
  await expect(rows(page).first()).toHaveAttribute("data-count", "1");

  // One position in scope at a time, so pickQuestion's no-repeat rule falls
  // back to it and every question is that position.
  for (const n of [6, 5, 4, 2, 1]) {
    await page.locator(".string-choice", { hasText: new RegExp(`^\\s*${n}\\s*$`) }).click();
  }

  async function drillFret(fret, correctCount, incorrectCount) {
    await page.selectOption(".scope-start-fret", String(fret));
    await page.selectOption(".scope-end-fret", String(fret));
    await expect(drill(page)).toHaveAttribute("data-askable", "1");

    await startButton(page).click();
    await expect(drill(page)).toHaveAttribute("data-direction", "position_to_note");

    async function answer(wantCorrect) {
      const q = await question(page);
      expect(q.string).toBe(3);
      expect(q.fret).toBe(fret);
      const note = wantCorrect ? q.note : q.note === "C" ? "C#" : "C";
      await page.locator(`.choice[data-note="${note}"]`).click();
      await expect(drill(page)).toHaveAttribute("data-attempt-log-failures", "0");
    }

    for (let i = 0; i < correctCount; i++) {
      await answer(true);
      await page.locator(".next-question").click();
    }
    for (let i = 0; i < incorrectCount; i++) {
      await answer(false);
      if (i < incorrectCount - 1) await page.locator(".next-question").click();
    }

    // Ends the session; the next phase narrows the scope again first.
    await page.locator(".stop-drill").click();
    await expect(startButton(page)).toBeVisible();
  }

  // Three misses at fret 5, one at fret 7, ten answers in all.
  await drillFret(5, 4, 3);
  await drillFret(7, 2, 1);

  await expect(rows(page)).toHaveCount(3);
  const first = rows(page).first();
  await expect(first).toHaveAttribute("data-string", "3");
  await expect(first).toHaveAttribute("data-fret", "5");
  await expect(first).toHaveAttribute("data-count", "3");

  // Its own row, not folded into the one above.
  const fretSeven = panel(page).locator('li[data-string="3"][data-fret="7"]');
  await expect(fretSeven).toHaveCount(1);
  await expect(fretSeven).toHaveAttribute("data-count", "1");

  const firstText = await first.textContent();
  expect(firstText).toContain("String 3, fret 5");
  expect(firstText).toContain("3 times");
  expect(forbiddenWord(firstText), firstText).toBeNull();
  expect(firstText).not.toMatch(/%/);

  // Updates live, with no reload.
  await page.selectOption(".scope-start-fret", "5");
  await page.selectOption(".scope-end-fret", "5");
  await expect(drill(page)).toHaveAttribute("data-askable", "1");
  await startButton(page).click();
  const q = await question(page);
  expect(q.string).toBe(3);
  expect(q.fret).toBe(5);
  await page.locator(`.choice[data-note="${q.note === "C" ? "C#" : "C"}"]`).click();
  await expect(drill(page)).toHaveAttribute("data-attempt-log-failures", "0");
  await expect(first).toHaveAttribute("data-count", "4");
});

// More misses than one fetch returns must say the panel is partial. Against
// the real server's `truncated` flag: the oldest rows fall outside the window.

test("when the record holds more incorrect answers than one fetch can return, the panel says exactly how much it counted and claims nothing more", async ({
  page,
  request,
}) => {
  // Seeded first: the server returns newest first, so a capped fetch leaves these out.
  const SMALL_COUNT = 3;
  for (let i = 0; i < SMALL_COUNT; i++) {
    const r = await request.post("/api/trainer/attempts", {
      data: {
        drill: "fret_to_note",
        direction: "position_to_note",
        target_string: 7,
        target_fret: 7,
        target_note: "E",
        given_note: "F",
      },
    });
    expect(r.ok(), await r.text()).toBe(true);
  }

  // Over MAX_SESSION_LIMIT (1000, mirrored as ATTEMPT_FETCH_LIMIT) by ten,
  // whatever the earlier tests left.
  const LARGE_COUNT = 1010;
  for (let i = 0; i < LARGE_COUNT; i++) {
    const r = await request.post("/api/trainer/attempts", {
      data: {
        drill: "fret_to_note",
        direction: "position_to_note",
        target_string: 1,
        target_fret: 1,
        target_note: "E",
        given_note: "F",
      },
    });
    expect(r.ok(), await r.text()).toBe(true);
  }

  // The panel is checked against the server's own answer.
  const server = await (
    await request.get("/api/trainer/attempts?drill=fret_to_note&correct=false&limit=1000")
  ).json();
  expect(
    server.truncated,
    `server did not report truncation: total=${server.total} returned=${server.attempts.length}`,
  ).toBe(true);

  await page.goto("/#/fretboard");
  await expect(drill(page)).toBeVisible();
  await expect(panel(page)).toHaveAttribute("data-loaded", "1");
  await expect(panel(page)).toHaveAttribute("data-truncated", "1");

  const expected =
    `Counted over the most recent ${server.attempts.length} of ${server.total} ` +
    "incorrect answers.";
  await expect(panel(page).locator(".truncated")).toHaveText(expected);

  await expect(panel(page).locator('li[data-string="7"][data-fret="7"]')).toHaveCount(0);

  const text = await panel(page).textContent();
  expect(forbiddenWord(text), text).toBeNull();
  expect(text).not.toMatch(/%/);
});
