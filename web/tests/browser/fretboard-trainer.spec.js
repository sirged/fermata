// The interactive neck (#25) and the fret-to-note drill (#27). Ground truth is
// the section's data-question-* attributes.
import { expect, test } from "@playwright/test";

import { forbiddenWord } from "../../src/lib/practice.js";
import { refuseUnlessThrowaway } from "./support/library.js";
import { addInstrument, resetTrainer as reset, today } from "./support/trainer.js";

const drill = (page) => page.locator("section.drill");
const startButton = (page) => page.locator(".start-drill");
const progress = (page) => page.locator(".progress");
const answerStatement = (page) => page.locator(".answer-statement");

const SEVEN_STRING = {
  kind: "string",
  name: "Seven-string guitar",
  fretted: true,
  string_count: 7,
  string_pitches: ["B1", "E2", "A2", "D3", "G3", "B3", "E4"],
  fret_count: 24,
  capo: 0,
  reference_pitch: 440,
};

test.beforeEach(async ({ page, request }) => {
  await refuseUnlessThrowaway(request, { because: "these tests delete practice history" });
  await reset(request);

  await page.goto("/#/fretboard");
  await expect(drill(page)).toBeVisible();
});

function question(page) {
  return drill(page).evaluate((el) => ({
    note: el.dataset.questionNote,
    string: el.dataset.questionString ? Number(el.dataset.questionString) : null,
    fret: el.dataset.questionFret === "" ? null : Number(el.dataset.questionFret),
  }));
}

test("the neck renders the correct note at open strings and at the fifth-fret relationship, standard tuning", async ({
  page,
}) => {
  // Reference mode: every position labelled, nothing answered yet.
  await startButton(page).click();
  await expect(drill(page)).toHaveAttribute("data-running", "1");

  // Every position carries data-note whether or not a label is drawn.
  const openE6 = await page
    .locator('g.position[data-string="6"][data-fret="0"]')
    .getAttribute("data-note");
  const openA5 = await page
    .locator('g.position[data-string="5"][data-fret="0"]')
    .getAttribute("data-note");
  const openD4 = await page
    .locator('g.position[data-string="4"][data-fret="0"]')
    .getAttribute("data-note");
  const openG3 = await page
    .locator('g.position[data-string="3"][data-fret="0"]')
    .getAttribute("data-note");
  const openB2 = await page
    .locator('g.position[data-string="2"][data-fret="0"]')
    .getAttribute("data-note");
  const openE1 = await page
    .locator('g.position[data-string="1"][data-fret="0"]')
    .getAttribute("data-note");
  expect({ openE6, openA5, openD4, openG3, openB2, openE1 }).toEqual({
    openE6: "E",
    openA5: "A",
    openD4: "D",
    openG3: "G",
    openB2: "B",
    openE1: "E",
  });

  // Fret 5 matches the next string open, except G to B, which is fret 4.
  const fret5string6 = await page
    .locator('g.position[data-string="6"][data-fret="5"]')
    .getAttribute("data-note");
  expect(fret5string6).toBe(openA5);
  const fret4string3 = await page
    .locator('g.position[data-string="3"][data-fret="4"]')
    .getAttribute("data-note");
  expect(fret4string3).toBe(openB2);

  // Fret 12 has the open string's pitch class (data-note is a pitch class).
  const fret12string6 = await page
    .locator('g.position[data-string="6"][data-fret="12"]')
    .getAttribute("data-note");
  expect(fret12string6).toBe(openE6);
});

test("string count and fret count are published on the neck, matching the standard-guitar fallback", async ({
  page,
}) => {
  await startButton(page).click();
  const neck = page.locator(".neck");
  await expect(neck).toHaveAttribute("data-string-count", "6");
  await expect(neck).toHaveAttribute("data-fret-count", "12");
});

// Real fret spacing (#287), read off the fret wires' x1: the one place
// geometry is checked, since the other tests find positions by data attributes.
test("frets narrow toward the body: the gap between frets 1 and 2 is wider than between 11 and 12", async ({
  page,
}) => {
  await startButton(page).click();
  await expect(page.locator(".neck")).toHaveAttribute("data-fret-count", "12");

  async function wireX(fret) {
    const x = await page.locator(`.wire[data-fret="${fret}"]`).getAttribute("x1");
    return Number(x);
  }

  const gapFirst = (await wireX(2)) - (await wireX(1));
  const gapLast = (await wireX(12)) - (await wireX(11));
  expect(gapFirst).toBeGreaterThan(gapLast);
});

test("a saved instrument's own tuning drives the neck, not a hardcoded six strings", async ({
  page,
  request,
}) => {
  await addInstrument(request, SEVEN_STRING);
  await page.reload();
  await expect(drill(page)).toBeVisible();

  await page.selectOption(".scope-source", { label: "Seven-string guitar" });
  await startButton(page).click();
  await expect(page.locator(".neck")).toHaveAttribute("data-string-count", "7");
  await expect(page.locator(".neck")).toHaveAttribute("data-fret-count", "24");
  // The low B string exists and sounds B.
  await expect(
    page.locator('g.position[data-string="7"][data-fret="0"]'),
  ).toHaveAttribute("data-note", "B");
});

// High frets sit close, so each hit circle is sized to its own fret (#287);
// hit-tested a pixel inside each circle's right edge.
test("a tap at any fret's hit-circle edge resolves to that fret, not its narrowing neighbour", async ({
  page,
  request,
}) => {
  await addInstrument(request, SEVEN_STRING);
  await page.reload();
  await expect(drill(page)).toBeVisible();

  await page.selectOption(".scope-source", { label: "Seven-string guitar" });
  await startButton(page).click();
  await expect(page.locator(".neck")).toHaveAttribute("data-fret-count", "24");

  const stringNumber = "1";
  for (let fret = 1; fret <= 24; fret++) {
    const resolvedFret = await page.evaluate(
      ({ stringNumber, fret }) => {
        const pos = document.querySelector(
          `g.position[data-string="${stringNumber}"][data-fret="${fret}"]`,
        );
        const hit = pos.querySelector("circle.hit");
        const rect = hit.getBoundingClientRect();
        // One CSS pixel inside the circle's right edge.
        const x = rect.x + rect.width - 1;
        const y = rect.y + rect.height / 2;
        const resolved = document.elementFromPoint(x, y)?.closest(".position");
        return resolved ? resolved.dataset.fret : null;
      },
      { stringNumber, fret },
    );
    expect(resolvedFret, `fret ${fret}'s own hit-circle edge`).toBe(String(fret));
  }
});

test("in note-to-position mode, tapping the neck marks the position and reveals every place the note sounds", async ({
  page,
}) => {
  await page.locator(".direction-choice").nth(1).click();
  await startButton(page).click();
  await expect(drill(page)).toHaveAttribute("data-direction", "note_to_position");
  const q = await question(page);
  expect(q.note).toBeTruthy();
  expect(q.string).toBeNull();

  // Finds the target by the rendered data-note, not neck.js's noteAt (circular).
  const match = page.locator(`g.position[data-note="${q.note}"]`).first();
  await expect(match).toBeVisible();
  const { string, fret } = await match.evaluate((el) => ({
    string: el.dataset.string,
    fret: el.dataset.fret,
  }));
  await match.click();

  await expect(drill(page)).toHaveAttribute("data-asked", "1");
  await expect(drill(page)).toHaveAttribute("data-correct", "1");
  const tapped = page.locator(
    `g.position[data-string="${string}"][data-fret="${fret}"] .mark.correct`,
  );
  await expect(tapped).toBeVisible();
  // Every other position sounding the note is revealed too.
  const revealed = page.locator(`g.position[data-note="${q.note}"] .mark`);
  await expect(revealed).toHaveCount(
    await page.locator(`g.position[data-note="${q.note}"]`).count(),
  );
  await expect(answerStatement(page)).toContainText(q.note);
});

test("a second tap after answering does nothing - one answer per question", async ({ page }) => {
  await page.locator(".direction-choice").nth(1).click();
  await startButton(page).click();
  const q = await question(page);
  const first = page.locator(`g.position[data-note="${q.note}"]`).first();
  await first.click();
  await expect(drill(page)).toHaveAttribute("data-asked", "1");

  // Tap a DIFFERENT position now that the question is answered.
  const other = page.locator('g.position[data-string="1"][data-fret="0"]');
  await other.click({ force: true });
  await expect(drill(page)).toHaveAttribute("data-asked", "1");
});

test("position-to-note: naming the right note says so plainly, and the count moves", async ({
  page,
}) => {
  await startButton(page).click();
  await expect(drill(page)).toHaveAttribute("data-direction", "position_to_note");
  await expect(progress(page)).toHaveText("Nothing answered yet.");

  const q = await question(page);
  await page.locator(`.choice[data-note="${q.note}"]`).click();

  await expect(drill(page)).toHaveAttribute("data-asked", "1");
  await expect(drill(page)).toHaveAttribute("data-correct", "1");
  await expect(progress(page)).toHaveText("1 question, 1 answered correctly.");
  await expect(answerStatement(page)).toContainText(
    `String ${q.string}, fret ${q.fret} is ${q.note}.`,
  );
  await expect(page.locator(`.choice[data-note="${q.note}"]`)).toHaveClass(/correct/);
  await expect(page.locator(".choice.picked")).toHaveCount(0);

  const text = await answerStatement(page).textContent();
  expect(forbiddenWord(text), text).toBeNull();
});

test("position-to-note: naming a different note states which one, without a verdict word", async ({
  page,
}) => {
  await startButton(page).click();
  const q = await question(page);
  // The pitch-class button grid always offers all twelve, so a wrong choice
  // always exists.
  const wrongNote = q.note === "C" ? "C#" : "C";
  await page.locator(`.choice[data-note="${wrongNote}"]`).click();

  await expect(drill(page)).toHaveAttribute("data-asked", "1");
  await expect(drill(page)).toHaveAttribute("data-correct", "0");
  await expect(progress(page)).toHaveText("1 question, none answered correctly.");
  await expect(answerStatement(page)).toHaveText(
    `String ${q.string}, fret ${q.fret} is ${q.note}. You named ${wrongNote}.`,
  );
  // The right answer is marked; the wrong pick is shown as picked, not a fault.
  await expect(page.locator(`.choice[data-note="${q.note}"]`)).toHaveClass(/correct/);
  await expect(page.locator(`.choice[data-note="${wrongNote}"]`)).toHaveClass(/picked/);

  const text = await answerStatement(page).textContent();
  expect(forbiddenWord(text), text).toBeNull();
  expect(text).not.toMatch(/%/);

  // Not --danger.
  const danger = await page.evaluate(() =>
    getComputedStyle(document.documentElement).getPropertyValue("--danger").trim(),
  );
  const dangerRgb = await page.evaluate((hex) => {
    const probe = document.createElement("span");
    probe.style.color = hex;
    document.body.appendChild(probe);
    const value = getComputedStyle(probe).color;
    probe.remove();
    return value;
  }, danger);
  const pickedColour = await page
    .locator(`.choice[data-note="${wrongNote}"]`)
    .evaluate((el) => getComputedStyle(el).borderColor);
  expect(pickedColour).not.toBe(dangerRgb);
});

test("note-to-position: tapping the wrong spot names what is there instead, without a verdict word", async ({
  page,
}) => {
  await page.locator(".direction-choice").nth(1).click();
  await startButton(page).click();
  const q = await question(page);
  // A position guaranteed NOT to sound the asked note.
  const wrong = page
    .locator(`g.position:not([data-note="${q.note}"])`)
    .first();
  const wrongNote = await wrong.getAttribute("data-note");
  await wrong.click();

  await expect(drill(page)).toHaveAttribute("data-asked", "1");
  await expect(drill(page)).toHaveAttribute("data-correct", "0");
  await expect(answerStatement(page)).toContainText(wrongNote);
  await expect(answerStatement(page)).toContainText(`${q.note} is elsewhere on the neck.`);
  const text = await answerStatement(page).textContent();
  expect(forbiddenWord(text), text).toBeNull();
});

test("a full cycle: prompt, answer, feedback, next, in both directions across a session", async ({
  page,
}) => {
  await startButton(page).click();
  let q = await question(page);
  await page.locator(`.choice[data-note="${q.note}"]`).click();
  await expect(drill(page)).toHaveAttribute("data-asked", "1");

  await page.locator(".next-question").click();
  await expect(progress(page)).toHaveText("1 question, 1 answered correctly.");
  q = await question(page);
  expect(q.note).toBeTruthy();
  await expect(answerStatement(page)).toHaveCount(0);

  const wrongNote = q.note === "C" ? "C#" : "C";
  await page.locator(`.choice[data-note="${wrongNote}"]`).click();
  await expect(drill(page)).toHaveAttribute("data-asked", "2");
  await expect(drill(page)).toHaveAttribute("data-correct", "1");
  await expect(progress(page)).toHaveText("2 questions, 1 answered correctly.");

  await page.locator(".stop-drill").click();
  await expect(page.locator(".logged")).toBeVisible();
  await expect(page.locator(".logged")).toContainText("2 questions, 1 answered correctly.");
});

test("deselecting every string keeps at least one selected, rather than silently asking about all of them", async ({
  page,
}) => {
  for (const n of [6, 5, 4, 3, 2]) {
    await page.locator(".string-choice", { hasText: new RegExp(`^\\s*${n}\\s*$`) }).click();
  }
  // Five of six are off; the drill still has one to ask about.
  await expect(drill(page)).toHaveAttribute("data-askable", "1");
  await startButton(page).click();
  const q = await question(page);
  expect(q.string ?? (await drill(page).getAttribute("data-question-string"))).toBeTruthy();

  // The last remaining string cannot be turned off.
  await page.locator(".stop-drill").click();
  const last = page.locator(".string-choice", { hasText: /^\s*1\s*$/ });
  await last.click();
  await expect(last).toHaveClass(/active/);
  await expect(drill(page)).toHaveAttribute("data-askable", "1");
});

test("a fret range with nothing in it says so and offers no drill, rather than asking an impossible question", async ({
  page,
}) => {
  await page.selectOption(".scope-start-fret", "10");
  await page.selectOption(".scope-end-fret", "3");
  await expect(drill(page)).toHaveAttribute("data-askable", "0");
  await expect(page.locator(".narrow-scope")).toContainText("Nothing is selected");
  await expect(startButton(page)).toHaveCount(0);

  await page.selectOption(".scope-end-fret", "12");
  await expect(drill(page)).toHaveAttribute("data-askable", "1");
  await expect(startButton(page)).toBeVisible();
});

test("every answered question is posted as a structured row, correct and incorrect alike", async ({
  page,
  request,
}) => {
  // trainer_attempts isn't reset between tests and other tests write to it, so
  // this reads its own two rows by a baseline and newest-first order.
  const before = (await (await request.get("/api/trainer/attempts")).json()).total;

  await startButton(page).click();
  const q1 = await question(page);
  await page.locator(`.choice[data-note="${q1.note}"]`).click();
  await expect(drill(page)).toHaveAttribute("data-attempt-log-failures", "0");

  await page.locator(".next-question").click();
  const q2 = await question(page);
  const wrong = q2.note === "C" ? "C#" : "C";
  await page.locator(`.choice[data-note="${wrong}"]`).click();
  await expect(drill(page)).toHaveAttribute("data-attempt-log-failures", "0");

  await expect(async () => {
    const { total } = await (await request.get("/api/trainer/attempts")).json();
    expect(total).toBe(before + 2);
  }).toPass({ timeout: 10_000 });

  // Newest first (created_at DESC, id DESC): the two rows just written.
  const { attempts } = await (await request.get("/api/trainer/attempts?limit=2")).json();
  expect(attempts).toHaveLength(2);
  const [second, first] = attempts;

  expect(first.drill).toBe("fret_to_note");
  expect(first.direction).toBe("position_to_note");
  expect(first.target_string).toBe(q1.string);
  expect(first.target_fret).toBe(q1.fret);
  expect(first.target_note).toBe(q1.note);
  expect(first.given_note).toBe(q1.note);
  expect(first.correct).toBe(true);
  expect(first.given_string).toBeNull();
  expect(first.given_fret).toBeNull();

  expect(second.target_string).toBe(q2.string);
  expect(second.target_fret).toBe(q2.fret);
  expect(second.target_note).toBe(q2.note);
  expect(second.given_note).toBe(wrong);
  expect(second.correct).toBe(false);

  // This row is among the missed ones (not an exact total, as above).
  const missed = await (
    await request.get("/api/trainer/attempts?correct=false&limit=100")
  ).json();
  expect(missed.attempts.map((a) => a.id)).toContain(second.id);
  expect(missed.attempts.map((a) => a.id)).not.toContain(first.id);
});

test("stopping the drill also logs one fretboard practice session, with a human-readable summary", async ({
  page,
  request,
}) => {
  await startButton(page).click();
  const q = await question(page);
  await page.locator(`.choice[data-note="${q.note}"]`).click();
  await page.locator(".stop-drill").click();
  await expect(page.locator(".logged")).toBeVisible();

  const { sessions, total } = await (
    await request.get("/api/practice/sessions?limit=1000")
  ).json();
  expect(total).toBe(1);
  expect(sessions[0].activity).toBe("fretboard");
  expect(sessions[0].local_date).toBe(today);
  expect(sessions[0].note).toBe(
    "Fret to note, position to note. 1 question, 1 answered correctly. frets 0-12.",
  );
  expect(forbiddenWord(sessions[0].note), sessions[0].note).toBeNull();
  expect(sessions[0].note).not.toMatch(/%/);
});

test("leaving the page mid-drill still logs the practice", async ({ page, request }) => {
  await startButton(page).click();
  const q = await question(page);
  await page.locator(`.choice[data-note="${q.note}"]`).click();

  await page.locator(".back").click();
  await expect(page.locator("section.drill")).toHaveCount(0);

  await expect(async () => {
    const { total } = await (await request.get("/api/practice/sessions?limit=1000")).json();
    expect(total).toBe(1);
  }).toPass({ timeout: 10_000 });
});

test("every answer in a run is linked to the session that run is logged under", async ({
  page,
  request,
}) => {
  await startButton(page).click();
  for (let i = 0; i < 3; i++) {
    const q = await question(page);
    await page.locator(`.choice[data-note="${q.note}"]`).click();
    await expect(drill(page)).toHaveAttribute("data-asked", String(i + 1));
    if (i < 2) await page.locator(".next-question").click();
  }
  await page.locator(".stop-drill").click();
  await expect(page.locator(".logged")).toBeVisible();

  const { sessions } = await (await request.get("/api/practice/sessions?limit=1000")).json();
  expect(sessions).toHaveLength(1);
  expect(sessions[0].note).toContain("3 questions");
  const linked = await (
    await request.get(`/api/trainer/attempts?session_id=${sessions[0].id}&limit=100`)
  ).json();
  expect(linked.attempts).toHaveLength(3);
  expect(linked.attempts.every((a) => a.session_id === sessions[0].id)).toBe(true);

  // A second run is a second session, with its own answers.
  await startButton(page).click();
  const q = await question(page);
  await page.locator(`.choice[data-note="${q.note}"]`).click();
  await page.locator(".stop-drill").click();
  await expect(page.locator(".logged")).toBeVisible();
  const after = (await (await request.get("/api/practice/sessions?limit=1000")).json()).sessions;
  expect(after).toHaveLength(2);
  const second = after.find((s) => s.id !== sessions[0].id);
  const secondLinked = await (
    await request.get(`/api/trainer/attempts?session_id=${second.id}&limit=100`)
  ).json();
  expect(secondLinked.attempts).toHaveLength(1);
});

/** Installs and pauses the page clock so only fastForward moves time; a running
 * clock would add the test's duration to the stored seconds. */
async function stoppedClock(page) {
  const now = Date.now();
  await page.clock.install({ time: now });
  await page.reload();
  await expect(drill(page)).toBeVisible();
  await page.clock.pauseAt(now + 60_000);
}

const sessionsNow = async (request) =>
  (await (await request.get("/api/practice/sessions?limit=1000")).json()).sessions.map((s) => ({
    seconds: s.seconds,
    note: s.note,
  }));

/** Answers `count` position-to-note questions, `secondsEach` apart. */
async function answerFor(page, count, secondsEach) {
  for (let i = 0; i < count; i++) {
    const q = await question(page);
    await page.locator(`.choice[data-note="${q.note}"]`).click();
    await expect(drill(page)).toHaveAttribute("data-asked", String(i + 1));
    await page.clock.fastForward(secondsEach * 1000);
    if (i < count - 1) await page.locator(".next-question").click();
  }
}

test("closing the page mid-run brings its session up to the run's real time and count", async ({
  page,
  request,
}) => {
  await stoppedClock(page);
  await startButton(page).click();
  for (let i = 0; i < 4; i++) {
    const q = await question(page);
    await page.locator(`.choice[data-note="${q.note}"]`).click();
    await expect(drill(page)).toHaveAttribute("data-asked", String(i + 1));
    await page.clock.fastForward(20_000);
    if (i < 3) await page.locator(".next-question").click();
  }
  // The row opened at the first answer is there before the page goes.
  await expect.poll(async () => (await sessionsNow(request)).length).toBe(1);

  // No Stop: the tab is closed. onDestroy never runs for that.
  await page.close({ runBeforeUnload: true });

  await expect.poll(() => sessionsNow(request), { timeout: 10_000 })
    .toEqual([
      {
        seconds: 80,
        note: "Fret to note, position to note. 4 questions, 4 answered correctly. frets 0-12.",
      },
    ]);
});

test("a page hidden mid-run brings its session up to date, and the run goes on", async ({
  page,
  request,
}) => {
  // Switching apps on a phone fires only visibilitychange before a discard.
  await stoppedClock(page);
  await startButton(page).click();
  await answerFor(page, 3, 10);
  await expect.poll(() => sessionsNow(request)).toHaveLength(1);

  await page.evaluate(() => {
    Object.defineProperty(document, "visibilityState", { value: "hidden", configurable: true });
    document.dispatchEvent(new Event("visibilitychange"));
  });
  await expect
    .poll(() => sessionsNow(request), { timeout: 10_000 })
    .toEqual([
      {
        seconds: 30,
        note: "Fret to note, position to note. 3 questions, 3 answered correctly. frets 0-12.",
      },
    ]);
  // Still running, and still one row.
  await expect(drill(page)).toHaveAttribute("data-running", "1");
});

test("a Stop that could not be logged is still written when the tab is then closed", async ({
  page,
  request,
}) => {
  await stoppedClock(page);
  await startButton(page).click();
  await answerFor(page, 2, 25);
  await expect.poll(() => sessionsNow(request)).toHaveLength(1);

  // The stop's update fails, and the page says so with a Try again.
  await page.route("**/api/practice/sessions/*", (route) =>
    route.request().method() === "PATCH" ? route.abort("failed") : route.continue(),
  );
  await page.locator(".stop-drill").click();
  await expect(page.locator(".log-error")).toBeVisible();
  await page.unroute("**/api/practice/sessions/*");

  // Not retried by hand: the tab is closed instead.
  await page.close({ runBeforeUnload: true });
  await expect
    .poll(() => sessionsNow(request), { timeout: 10_000 })
    .toEqual([
      {
        seconds: 50,
        note: "Fret to note, position to note. 2 questions, 2 answered correctly. frets 0-12.",
      },
    ]);
});

test("a Stop that could not be logged is still written when the drill is then left in the app", async ({
  page,
  request,
}) => {
  await stoppedClock(page);
  await startButton(page).click();
  await answerFor(page, 2, 25);
  await expect.poll(() => sessionsNow(request)).toHaveLength(1);

  await page.route("**/api/practice/sessions/*", (route) =>
    route.request().method() === "PATCH" ? route.abort("failed") : route.continue(),
  );
  await page.locator(".stop-drill").click();
  await expect(page.locator(".log-error")).toBeVisible();
  await page.unroute("**/api/practice/sessions/*");

  // Not retried by hand: back to the library, which unmounts the drill.
  await page.locator(".back").click();
  await expect(drill(page)).toHaveCount(0);
  await expect
    .poll(() => sessionsNow(request), { timeout: 10_000 })
    .toEqual([
      {
        seconds: 50,
        note: "Fret to note, position to note. 2 questions, 2 answered correctly. frets 0-12.",
      },
    ]);
});

/** Hides or shows the page the way switching tabs or apps does. */
async function setVisibility(page, state) {
  await page.evaluate((value) => {
    Object.defineProperty(document, "visibilityState", { value, configurable: true });
    document.dispatchEvent(new Event("visibilitychange"));
  }, state);
}

test("hiding and showing the page mid-run keeps one session, and the Stop's numbers are the ones kept", async ({
  page,
  request,
}) => {
  // The ordinary desktop case: another tab in front for a while, then back.
  await stoppedClock(page);
  await startButton(page).click();
  for (let i = 0; i < 3; i++) {
    const q = await question(page);
    await page.locator(`.choice[data-note="${q.note}"]`).click();
    await expect(drill(page)).toHaveAttribute("data-asked", String(i + 1));
    await page.clock.fastForward(10_000);
    if (i < 2) {
      await setVisibility(page, "hidden");
      await expect
        .poll(() => sessionsNow(request))
        .toEqual([
          expect.objectContaining({ note: expect.stringContaining(`${i + 1} question`) }),
        ]);
      await setVisibility(page, "visible");
      await expect(drill(page)).toHaveAttribute("data-running", "1");
      await page.locator(".next-question").click();
    }
  }
  await page.locator(".stop-drill").click();
  await expect(page.locator(".logged")).toBeVisible();
  expect(await sessionsNow(request)).toEqual([
    {
      seconds: 30,
      note: "Fret to note, position to note. 3 questions, 3 answered correctly. frets 0-12.",
    },
  ]);
});

const VIOLIN = {
  kind: "string",
  name: "Violin",
  fretted: false,
  string_count: 4,
  string_pitches: ["G3", "D4", "A4", "E5"],
  fret_count: null,
  capo: null,
  reference_pitch: 440,
};

test("an unfretted instrument is not offered as a tuning, and says why", async ({
  page,
  request,
}) => {
  // A violin has no frets, so it is left out and never adopted.
  await addInstrument(request, VIOLIN);
  await page.reload();
  await expect(drill(page)).toBeVisible();
  await expect(page.locator(".unfretted-note")).toBeVisible();
  expect(await page.locator(".scope-source option").allTextContents()).toEqual([
    "Standard guitar",
  ]);
  await expect(page.locator(".scope-source")).toHaveValue("");

  // The only fretted instrument is adopted.
  const seven = await addInstrument(request, SEVEN_STRING);
  await page.reload();
  await expect(page.locator(".unfretted-note")).toBeVisible();
  await expect(page.locator(".scope-source")).toHaveValue(String(seven.id));
  expect(await page.locator(".scope-source option").allTextContents()).toEqual([
    "Standard guitar",
    "Seven-string guitar",
  ]);
});

test("a capo'd instrument's neck stops at its last fret, not the capo's distance past it", async ({
  page,
  request,
}) => {
  // 24 frets, capo at 3: drawn fret 0 is the capo, 21 frets are left, and the
  // top drawn fret on string 1 is the 24th: E, two octaves up.
  await addInstrument(request, { ...SEVEN_STRING, name: "Capo'd seven", capo: 3 });
  await page.reload();
  await expect(page.locator(".scope-source")).not.toHaveValue("");

  await expect(drill(page)).toHaveAttribute("data-end-fret", "21");
  expect(await page.locator(".scope-end-fret option").count()).toBe(22);
  await startButton(page).click();
  await expect(page.locator(".neck")).toHaveAttribute("data-fret-count", "21");
  await expect(page.locator('g.position[data-string="1"][data-fret="21"]')).toHaveAttribute(
    "data-note",
    "E",
  );
  await expect(page.locator('g.position[data-string="1"][data-fret="22"]')).toHaveCount(0);
});

async function clearPresets(request) {
  for (const preset of await (await request.get("/api/trainer/presets")).json()) {
    await request.delete(`/api/trainer/presets/${preset.id}`);
  }
}

test("a saved scope wholly past the drawn neck gives way to the whole neck, and no question lands off it", async ({
  page,
  request,
}) => {
  // Frets 15 to 22, saved on a long neck, applied to a 12-fret guitar.
  await clearPresets(request);
  const res = await request.post("/api/trainer/presets", {
    data: {
      name: "High frets",
      start_fret: 15,
      end_fret: 22,
      strings: [1, 2, 3, 4, 5, 6],
      key_root: null,
      key_quality: null,
    },
  });
  expect(res.ok(), await res.text()).toBe(true);
  await page.reload();
  await expect(drill(page)).toBeVisible();

  await page.locator('.preset-choice[data-preset-name="High frets"]').click();
  await expect(drill(page)).toHaveAttribute("data-start-fret", "0");
  await expect(drill(page)).toHaveAttribute("data-end-fret", "12");
  // The selects show a fret they actually offer.
  await expect(page.locator(".scope-start-fret")).toHaveValue("0");
  await expect(page.locator(".scope-end-fret")).toHaveValue("12");
  // The scope in force is not the one saved.
  await expect(drill(page)).toHaveAttribute("data-preset", "");
  await expect(page.locator(".fret-range-notice")).toHaveText(
    "This saved scope covers frets 15 to 22, past the end of this 12-fret neck. " +
      "The whole neck is in use instead of the saved scope.",
  );
  const notice = await page.locator(".fret-range-notice").textContent();
  expect(forbiddenWord(notice), notice).toBeNull();

  await startButton(page).click();
  for (let i = 0; i < 6; i++) {
    const q = await question(page);
    expect(q.fret, `question ${i + 1}`).toBeLessThanOrEqual(12);
    await page.locator(`.choice[data-note="${q.note}"]`).click();
    await page.locator(".next-question").click();
  }
  await clearPresets(request); // out-of-band-ok: answering never writes a preset
});

test("a saved scope naming a string this instrument does not have drops it, and says so", async ({
  page,
  request,
}) => {
  // Saved on a seven-string, applied to the six-string standard guitar.
  await clearPresets(request);
  const res = await request.post("/api/trainer/presets", {
    data: {
      name: "Low strings",
      start_fret: 0,
      end_fret: 12,
      strings: [5, 6, 7],
      key_root: null,
      key_quality: null,
    },
  });
  expect(res.ok(), await res.text()).toBe(true);
  await page.reload();
  await expect(drill(page)).toBeVisible();

  await page.locator('.preset-choice[data-preset-name="Low strings"]').click();
  await expect(drill(page)).toHaveAttribute("data-strings", "5,6");
  await expect(drill(page)).toHaveAttribute("data-preset", "");
  await expect(page.locator(".string-scope-notice")).toHaveText(
    "This saved scope names string 7, which this 6-string instrument does not have, so it is left out. " +
      "The saved scope is no longer the one in use.",
  );

  await startButton(page).click();
  for (let i = 0; i < 6; i++) {
    const q = await question(page);
    expect([5, 6], `question ${i + 1}`).toContain(q.string);
    await page.locator(`.choice[data-note="${q.note}"]`).click();
    await page.locator(".next-question").click();
  }
  await clearPresets(request); // out-of-band-ok: answering never writes a preset
});

test("changing to a shorter neck pulls a hand-set fret range onto it", async ({
  page,
  request,
}) => {
  await addInstrument(request, SEVEN_STRING);
  await addInstrument(request, { ...SEVEN_STRING, name: "Second guitar" });
  await page.reload();
  await expect(page.locator(".scope-source option")).toHaveCount(3);

  await page.selectOption(".scope-source", { label: "Seven-string guitar" });
  await page.selectOption(".scope-start-fret", "14");
  await page.selectOption(".scope-end-fret", "20");
  await expect(drill(page)).toHaveAttribute("data-end-fret", "20");

  // Frets 14 to 20 are wholly past the 12-fret standard guitar.
  await page.selectOption(".scope-source", "");
  await expect(drill(page)).toHaveAttribute("data-start-fret", "0");
  await expect(drill(page)).toHaveAttribute("data-end-fret", "12");
  await expect(page.locator(".scope-end-fret")).toHaveValue("12");
  await expect(page.locator(".fret-range-notice")).toContainText(
    "frets 14 to 20, is past the end of this 12-fret neck",
  );

  // A range that overlaps the shorter neck keeps the part that is on it.
  await page.selectOption(".scope-source", { label: "Seven-string guitar" });
  await page.selectOption(".scope-start-fret", "8");
  await page.selectOption(".scope-end-fret", "20");
  await page.selectOption(".scope-source", "");
  await expect(drill(page)).toHaveAttribute("data-start-fret", "8");
  await expect(drill(page)).toHaveAttribute("data-end-fret", "12");
  await expect(page.locator(".fret-range-notice")).toHaveText(
    "This is a 12-fret neck, so the fret range is now 8 to 12.",
  );
});
