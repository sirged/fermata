// The chord flash card drill (#28). Chord tones come from a copy of the formula
// below, not the app's, so a break in the app's chord maths fails here.
import { expect, test } from "@playwright/test";

import { forbiddenWord } from "../../src/lib/practice.js";
import { refuseUnlessThrowaway } from "./support/library.js";
import { addInstrument, resetTrainer as reset, today } from "./support/trainer.js";

const drill = (page) => page.locator("section.drill");
const startButton = (page) => page.locator(".start-drill");
const progress = (page) => page.locator(".progress");
const answerStatement = (page) => page.locator(".answer-statement");

// Not imported from chord-theory.js, on purpose (see the header).
const PITCH_CLASSES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"];
const INTERVALS = {
  major: [0, 4, 7],
  minor: [0, 3, 7],
  dominant7: [0, 4, 7, 10],
  minor7: [0, 3, 7, 10],
  major7: [0, 4, 7, 11],
};
const SEVENTH_SUFFIX = { dominant7: "7", minor7: "m7", major7: "maj7" };
function chordTones(root, quality) {
  const i = PITCH_CLASSES.indexOf(root);
  return INTERVALS[quality].map((step) => PITCH_CLASSES[(i + step) % 12]);
}
function chordName(root, quality) {
  if (quality === "major" || quality === "minor") return `${root} ${quality}`;
  return `${root}${SEVENTH_SUFFIX[quality]}`;
}

// Spelling copy too (#269): letters from the root (third +2, fifth +4,
// seventh +6), sharped or flatted to match chordTones' pitch class.
const LETTERS = ["A", "B", "C", "D", "E", "F", "G"];
const NATURAL_SEMITONES = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 };
const LETTER_OFFSETS = [0, 2, 4, 6];
function spellChordTones(root, quality) {
  const tones = chordTones(root, quality);
  const rootLetterIndex = LETTERS.indexOf(root[0]);
  return tones.map((tone, degree) => {
    if (degree === 0) return root;
    const letter = LETTERS[(rootLetterIndex + LETTER_OFFSETS[degree]) % 7];
    const natural = NATURAL_SEMITONES[letter];
    const actual = PITCH_CLASSES.indexOf(tone);
    let accidentalSteps = (((actual - natural) % 12) + 12) % 12;
    if (accidentalSteps > 6) accidentalSteps -= 12;
    const accidental = accidentalSteps === 0
      ? ""
      : accidentalSteps > 0
        ? "#".repeat(accidentalSteps)
        : "b".repeat(-accidentalSteps);
    return `${letter}${accidental}`;
  });
}

test.beforeEach(async ({ page, request }) => {
  await refuseUnlessThrowaway(request, { because: "these tests delete practice history" });
  await reset(request);

  await page.goto("/#/chords");
  await expect(drill(page)).toBeVisible();
});

function question(page) {
  return drill(page).evaluate((el) => ({
    root: el.dataset.questionRoot,
    quality: el.dataset.questionQuality,
  }));
}

// Any other answer choice. `:not()`, not hasNot: hasNot matches descendants,
// and data-root/data-quality sit on the .choice itself.
function wrongChoice(page, root, quality) {
  return page.locator(`.choice:not([data-root="${root}"][data-quality="${quality}"])`).first();
}

// Taps one rendered position per required tone, each on a distinct string.
async function tapChord(page, tones) {
  const usedStrings = new Set();
  for (const note of tones) {
    const candidates = page.locator(`g.position[data-note="${note}"]`);
    const count = await candidates.count();
    let tapped = false;
    for (let i = 0; i < count; i++) {
      const el = candidates.nth(i);
      const string = await el.getAttribute("data-string");
      if (usedStrings.has(string)) continue;
      usedStrings.add(string);
      await el.click();
      tapped = true;
      break;
    }
    expect(tapped, `a free string sounding ${note}`).toBe(true);
  }
}

// The drill, both directions.

test("shape_to_name: naming the right chord says so plainly, and the count moves", async ({
  page,
}) => {
  await startButton(page).click();
  await expect(drill(page)).toHaveAttribute("data-direction", "shape_to_name");
  await expect(progress(page)).toHaveText("Nothing answered yet.");

  const q = await question(page);
  await page.locator(`.choice[data-root="${q.root}"][data-quality="${q.quality}"]`).click();

  await expect(drill(page)).toHaveAttribute("data-asked", "1");
  await expect(drill(page)).toHaveAttribute("data-correct", "1");
  await expect(progress(page)).toHaveText("1 chord, 1 answered correctly.");
  await expect(answerStatement(page)).toContainText(chordName(q.root, q.quality));
  await expect(
    page.locator(`.choice[data-root="${q.root}"][data-quality="${q.quality}"]`),
  ).toHaveClass(/correct/);

  const text = await answerStatement(page).textContent();
  expect(forbiddenWord(text), text).toBeNull();
  expect(text).not.toMatch(/%/);
});

test("shape_to_name: naming a different chord names the right one, without a verdict word", async ({
  page,
}) => {
  await startButton(page).click();
  const q = await question(page);
  const wrongButton = wrongChoice(page, q.root, q.quality);
  await wrongButton.click();

  await expect(drill(page)).toHaveAttribute("data-asked", "1");
  await expect(drill(page)).toHaveAttribute("data-correct", "0");
  await expect(progress(page)).toHaveText("1 chord, none answered correctly.");
  await expect(answerStatement(page)).toContainText(`That shape is ${chordName(q.root, q.quality)}.`);
  const text = await answerStatement(page).textContent();
  expect(forbiddenWord(text), text).toBeNull();
  expect(text).not.toMatch(/%/);
});

test("name_to_shape: tapping every required tone and only those grades correct", async ({
  page,
}) => {
  await page.locator(".direction-choice").nth(1).click();
  await startButton(page).click();
  await expect(drill(page)).toHaveAttribute("data-direction", "name_to_shape");
  const q = await question(page);
  const tones = chordTones(q.root, q.quality);

  await tapChord(page, tones);
  await expect(drill(page)).toHaveAttribute("data-tapped-count", String(tones.length));
  await page.locator(".check-shape").click();

  await expect(drill(page)).toHaveAttribute("data-asked", "1");
  await expect(drill(page)).toHaveAttribute("data-correct", "1");
  // Spelled tones (#269): E major's third is G#, not Ab.
  await expect(answerStatement(page)).toContainText(spellChordTones(q.root, q.quality).join(", "));
  const text = await answerStatement(page).textContent();
  expect(forbiddenWord(text), text).toBeNull();
});

test("name_to_shape: tapping too few tones grades incorrect and names the full chord", async ({
  page,
}) => {
  await page.locator(".direction-choice").nth(1).click();
  await startButton(page).click();
  const q = await question(page);
  const tones = chordTones(q.root, q.quality);

  await tapChord(page, tones.slice(0, -1));
  await page.locator(".check-shape").click();

  await expect(drill(page)).toHaveAttribute("data-asked", "1");
  await expect(drill(page)).toHaveAttribute("data-correct", "0");
  await expect(answerStatement(page)).toContainText(spellChordTones(q.root, q.quality).join(", "));
  const text = await answerStatement(page).textContent();
  expect(forbiddenWord(text), text).toBeNull();
});

test("a full cycle: prompt, answer, feedback, next, across a session", async ({ page }) => {
  await startButton(page).click();
  let q = await question(page);
  await page.locator(`.choice[data-root="${q.root}"][data-quality="${q.quality}"]`).click();
  await expect(drill(page)).toHaveAttribute("data-asked", "1");

  await page.locator(".next-question").click();
  await expect(progress(page)).toHaveText("1 chord, 1 answered correctly.");
  q = await question(page);
  expect(q.root).toBeTruthy();
  await expect(answerStatement(page)).toHaveCount(0);

  const wrongButton = wrongChoice(page, q.root, q.quality);
  await wrongButton.click();
  await expect(drill(page)).toHaveAttribute("data-asked", "2");
  await expect(drill(page)).toHaveAttribute("data-correct", "1");
  await expect(progress(page)).toHaveText("2 chords, 1 answered correctly.");

  await page.locator(".stop-drill").click();
  await expect(page.locator(".logged")).toBeVisible();
  await expect(page.locator(".logged")).toContainText("2 chords, 1 answered correctly.");
});

// The constraint model (#26).

test("narrowing to open position drops a chord whose shape needs a higher fret, and keeps one that fits", async ({
  page,
}) => {
  // Region controls are editable only before Start.
  await page.selectOption(".scope-end-fret", "2");
  await startButton(page).click();
  // The open G major shape frets as high as fret 3 - excluded from 0-2.
  await expect(page.locator('.choice[data-root="G"][data-quality="major"]')).toHaveCount(0);
  // The open E major shape fits entirely inside frets 0-2 - still offered.
  await expect(page.locator('.choice[data-root="E"][data-quality="major"]')).toHaveCount(1);
});

test("a fret range with nothing in it says so and offers no drill", async ({ page }) => {
  await page.selectOption(".scope-start-fret", "10");
  await page.selectOption(".scope-end-fret", "3");
  await expect(drill(page)).toHaveAttribute("data-askable", "0");
  await expect(page.locator(".narrow-scope")).toContainText("Nothing is selected");
  await expect(startButton(page)).toHaveCount(0);

  // Both ends restored: a chord shape spans several frets.
  await page.selectOption(".scope-start-fret", "0");
  await page.selectOption(".scope-end-fret", "12");
  await expect(drill(page)).toHaveAttribute("data-askable", "1");
  await expect(startButton(page)).toBeVisible();
});

test("a key that shares no chord with the family preset is honestly unaskable", async ({
  page,
}) => {
  // Open major and minor shapes cover roots E, A, D, G and C; none is in F# major.
  await page.locator(".key-enabled").check();
  await page.selectOption(".key-root", "F#");
  await page.selectOption(".key-quality", "major");
  await expect(drill(page)).toHaveAttribute("data-askable", "0");
  await expect(page.locator(".narrow-scope")).toContainText("Nothing is selected");

  await page.locator(".key-enabled").uncheck();
  await expect(drill(page)).toHaveAttribute("data-askable", "1");
});

// Results (#32): one row per question.

test("every answered question is posted as a structured row, correct and incorrect alike", async ({
  page,
  request,
}) => {
  const before = (await (await request.get("/api/trainer/chord-attempts")).json()).total;

  await startButton(page).click();
  const q1 = await question(page);
  await page.locator(`.choice[data-root="${q1.root}"][data-quality="${q1.quality}"]`).click();
  await expect(drill(page)).toHaveAttribute("data-attempt-log-failures", "0");

  await page.locator(".next-question").click();
  const q2 = await question(page);
  const wrongButton = wrongChoice(page, q2.root, q2.quality);
  const wrongRoot = await wrongButton.getAttribute("data-root");
  const wrongQuality = await wrongButton.getAttribute("data-quality");
  await wrongButton.click();
  await expect(drill(page)).toHaveAttribute("data-attempt-log-failures", "0");

  await expect(async () => {
    const { total } = await (await request.get("/api/trainer/chord-attempts")).json();
    expect(total).toBe(before + 2);
  }).toPass({ timeout: 10_000 });

  const { attempts } = await (
    await request.get("/api/trainer/chord-attempts?limit=2")
  ).json();
  expect(attempts).toHaveLength(2);
  const [second, first] = attempts;

  expect(first.drill).toBe("chord_flashcards");
  expect(first.direction).toBe("shape_to_name");
  expect(first.target_root).toBe(q1.root);
  expect(first.target_quality).toBe(q1.quality);
  expect(first.given_root).toBe(q1.root);
  expect(first.given_quality).toBe(q1.quality);
  expect(first.correct).toBe(true);
  expect(first.given_notes).toBeNull();
  expect(first.given_shape).toBeNull();
  expect(Array.isArray(first.target_shape)).toBe(true);
  expect(first.target_shape.length).toBeGreaterThan(0);

  expect(second.target_root).toBe(q2.root);
  expect(second.target_quality).toBe(q2.quality);
  expect(second.given_root).toBe(wrongRoot);
  expect(second.given_quality).toBe(wrongQuality);
  expect(second.correct).toBe(false);

  const missed = await (
    await request.get("/api/trainer/chord-attempts?correct=false&limit=100")
  ).json();
  expect(missed.attempts.map((a) => a.id)).toContain(second.id);
  expect(missed.attempts.map((a) => a.id)).not.toContain(first.id);
});

test("stopping the drill also logs one chords practice session, with a human-readable summary", async ({
  page,
  request,
}) => {
  await startButton(page).click();
  const q = await question(page);
  await page.locator(`.choice[data-root="${q.root}"][data-quality="${q.quality}"]`).click();
  await page.locator(".stop-drill").click();
  await expect(page.locator(".logged")).toBeVisible();

  const { sessions, total } = await (
    await request.get("/api/practice/sessions?limit=1000")
  ).json();
  expect(total).toBe(1);
  expect(sessions[0].activity).toBe("chords");
  expect(sessions[0].local_date).toBe(today);
  expect(sessions[0].note).toBe(
    "Chord flash cards, shape to name. 1 chord, 1 answered correctly. Major & minor, frets 0-12.",
  );
  expect(forbiddenWord(sessions[0].note), sessions[0].note).toBeNull();
  expect(sessions[0].note).not.toMatch(/%/);
});

// Minor 7 and major 7 in the sevenths preset (#252).

test("sevenths: a minor7 and a major7 card are each offered, answered, and logged with their own quality", async ({
  page,
  request,
}) => {
  await page.locator(".family-choice", { hasText: "Sevenths" }).click();
  await startButton(page).click();

  const answered = { minor7: null, major7: null };
  for (let i = 0; i < 40 && (!answered.minor7 || !answered.major7); i++) {
    const q = await question(page);
    if ((q.quality === "minor7" || q.quality === "major7") && !answered[q.quality]) {
      answered[q.quality] = q.root;
      await page.locator(`.choice[data-root="${q.root}"][data-quality="${q.quality}"]`).click();
      await expect(answerStatement(page)).toContainText(chordName(q.root, q.quality));
    } else {
      // Any other card is answered correctly just to advance.
      await page.locator(`.choice[data-root="${q.root}"][data-quality="${q.quality}"]`).click();
    }
    await page.locator(".next-question").click();
  }

  expect(answered.minor7, "a minor7 card was drawn and answered within 40 questions").toBeTruthy();
  expect(answered.major7, "a major7 card was drawn and answered within 40 questions").toBeTruthy();

  for (const quality of ["minor7", "major7"]) {
    // Retried: the page posts the attempt without waiting (#110).
    await expect(async () => {
      const { attempts, total } = await (
        await request.get(
          // Encoded: a bare "#" starts a URL fragment.
          `/api/trainer/chord-attempts?quality=${quality}&root=${encodeURIComponent(answered[quality])}`,
        )
      ).json();
      expect(total, `a logged ${quality} attempt`).toBeGreaterThan(0);
      expect(attempts[0].target_quality).toBe(quality);
      expect(attempts[0].target_root).toBe(answered[quality]);
      expect(attempts[0].correct).toBe(true);
    }).toPass({ timeout: 10_000 });
  }
});

// Open-position sevenths (#261). No barre shape fits frets 0-2, so any
// minor7 or major7 card here is an open shape.

test("sevenths, open position only: a minor7 or major7 card is offered at base fret 0 with an open string", async ({
  page,
}) => {
  await page.locator(".family-choice", { hasText: "Sevenths" }).click();
  await page.selectOption(".scope-end-fret", "2");
  await startButton(page).click();

  let openSeventh = null;
  for (let i = 0; i < 20 && !openSeventh; i++) {
    const q = await question(page);
    if (q.quality === "minor7" || q.quality === "major7") {
      openSeventh = q;
      break;
    }
    await page.locator(`.choice[data-root="${q.root}"][data-quality="${q.quality}"]`).click();
    await page.locator(".next-question").click();
  }

  expect(
    openSeventh,
    "a minor7 or major7 card was drawn within 20 questions, frets 0-2 only",
  ).toBeTruthy();
  expect(["E", "A"]).toContain(openSeventh.root);

  // The rendered shape includes an open string.
  const targetFrets = await page
    .locator('g.position[data-marker="target"]')
    .evaluateAll((els) => els.map((el) => Number(el.dataset.fret)));
  expect(targetFrets.length).toBeGreaterThan(0);
  expect(targetFrets).toContain(0);
});

// Spelled tones (#269).

test("name_to_shape: A major 7's statement spells the seventh G#, not the table's Ab", async ({
  page,
}) => {
  await page.locator(".direction-choice").nth(1).click();
  await page.locator(".family-choice", { hasText: "Sevenths" }).click();
  await page.selectOption(".scope-end-fret", "2");
  await startButton(page).click();

  let target = null;
  for (let i = 0; i < 40 && !target; i++) {
    const q = await question(page);
    if (q.root === "A" && q.quality === "major7") {
      target = q;
      break;
    }
    const tones = chordTones(q.root, q.quality);
    await tapChord(page, tones);
    await page.locator(".check-shape").click();
    await page.locator(".next-question").click();
  }
  expect(target, "an A major7 card was drawn within 40 questions").toBeTruthy();

  const spelled = spellChordTones("A", "major7");
  expect(spelled).toEqual(["A", "C#", "E", "G#"]);
  await tapChord(page, chordTones("A", "major7"));
  await page.locator(".check-shape").click();

  await expect(answerStatement(page)).toContainText(`${chordName("A", "major7")} is ${spelled.join(", ")}`);
  const text = await answerStatement(page).textContent();
  expect(forbiddenWord(text), text).toBeNull();
});

test("leaving the page mid-drill still logs the practice", async ({ page, request }) => {
  await startButton(page).click();
  const q = await question(page);
  await page.locator(`.choice[data-root="${q.root}"][data-quality="${q.quality}"]`).click();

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
  for (let i = 0; i < 2; i++) {
    const q = await question(page);
    await page.locator(`.choice[data-root="${q.root}"][data-quality="${q.quality}"]`).click();
    await expect(drill(page)).toHaveAttribute("data-asked", String(i + 1));
    if (i < 1) await page.locator(".next-question").click();
  }
  await page.locator(".stop-drill").click();
  await expect(page.locator(".logged")).toBeVisible();

  const { sessions } = await (await request.get("/api/practice/sessions?limit=1000")).json();
  expect(sessions).toHaveLength(1);
  expect(sessions[0].activity).toBe("chords");
  expect(sessions[0].note).toContain("2 chords");
  const linked = await (
    await request.get(`/api/trainer/chord-attempts?session_id=${sessions[0].id}&limit=100`)
  ).json();
  expect(linked.attempts).toHaveLength(2);
  expect(linked.attempts.every((a) => a.session_id === sessions[0].id)).toBe(true);
});

// Which instruments the drill offers.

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
  await addInstrument(request, VIOLIN);
  await page.reload();
  await expect(drill(page)).toBeVisible();
  await expect(page.locator(".unfretted-note")).toBeVisible();
  expect(await page.locator(".scope-source option").allTextContents()).toEqual([
    "Standard guitar",
  ]);
  await expect(page.locator(".scope-source")).toHaveValue("");
  await expect(drill(page)).toHaveAttribute("data-askable", "1");
});

test("reloading mid-run brings its session up to the run's real time and count", async ({
  page,
  request,
}) => {
  // Stopped clock: an installed one keeps real time, adding the test's own
  // duration to the stored seconds.
  const now = Date.now();
  await page.clock.install({ time: now });
  await page.reload();
  await expect(drill(page)).toBeVisible();
  await page.clock.pauseAt(now + 60_000);
  await startButton(page).click();
  for (let i = 0; i < 3; i++) {
    const q = await question(page);
    await page.locator(`.choice[data-root="${q.root}"][data-quality="${q.quality}"]`).click();
    await expect(drill(page)).toHaveAttribute("data-asked", String(i + 1));
    await page.clock.fastForward(15_000);
    if (i < 2) await page.locator(".next-question").click();
  }
  await expect.poll(async () => (await sessionsNow(request)).length).toBe(1);

  // A reload tears the page down without unmounting the drill.
  await page.reload();
  await expect(drill(page)).toBeVisible();

  await expect.poll(() => sessionsNow(request), { timeout: 10_000 })
    .toEqual([
      { seconds: 45, note: "Chord flash cards, shape to name. 3 chords, 3 answered correctly. Major & minor, frets 0-12." },
    ]);
});

/** Stops the page's clock, so only fastForward moves time. */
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

/** Names `count` shown chords, `secondsEach` apart. */
async function answerFor(page, count, secondsEach) {
  for (let i = 0; i < count; i++) {
    const q = await question(page);
    await page.locator(`.choice[data-root="${q.root}"][data-quality="${q.quality}"]`).click();
    await expect(drill(page)).toHaveAttribute("data-asked", String(i + 1));
    await page.clock.fastForward(secondsEach * 1000);
    if (i < count - 1) await page.locator(".next-question").click();
  }
}

const CHORD_NOTE = (n) =>
  `Chord flash cards, shape to name. ${n} chords, ${n} answered correctly. Major & minor, frets 0-12.`;

test("a page hidden mid-run brings its session up to date, and the run goes on", async ({
  page,
  request,
}) => {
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
    .toEqual([{ seconds: 30, note: CHORD_NOTE(3) }]);
  await expect(drill(page)).toHaveAttribute("data-running", "1");
});

for (const [how, leave] of [
  ["the tab is then closed", (page) => page.close({ runBeforeUnload: true })],
  [
    "the drill is then left in the app",
    async (page) => {
      await page.locator(".back").click();
      await expect(drill(page)).toHaveCount(0);
    },
  ],
]) {
  test(`a Stop that could not be logged is still written when ${how}`, async ({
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

    await leave(page);
    await expect
      .poll(() => sessionsNow(request), { timeout: 10_000 })
      .toEqual([{ seconds: 50, note: CHORD_NOTE(2) }]);
  });
}

test("Hear it sounds the chord at the instrument's own reference pitch", async ({
  page,
  request,
}) => {
  // Each audition's pitch-wheel range (RPN 0 via CC 101/100, CC 6) and wheel
  // value, read off the MIDI sent to the synthesiser's worker.
  await page.addInitScript(() => {
    window.__tunings = [];
    const original = Worker.prototype.postMessage;
    Worker.prototype.postMessage = function (message, ...rest) {
      const data = message?.midi;
      if (message?.cmd === "alphaSynth.playOneTimeMidiFile" && data instanceof Float64Array) {
        const tuning = { range: null, bend: null };
        let msb = 127;
        let lsb = 127;
        for (let i = 3 + data[2]; i + 7 <= data.length; i += 7) {
          if (data[i] === 176) {
            const [controller, value] = [data[i + 4], data[i + 5]];
            if (controller === 101) msb = value;
            else if (controller === 100) lsb = value;
            else if (controller === 6 && msb === 0 && lsb === 0) tuning.range = value;
          } else if (data[i] === 224) {
            tuning.bend = data[i + 4];
          }
        }
        window.__tunings.push(tuning);
      }
      return original.call(this, message, ...rest);
    };
  });
  await addInstrument(request, {
    kind: "string",
    name: "Baroque guitar",
    fretted: true,
    string_count: 6,
    string_pitches: ["E2", "A2", "D3", "G3", "B3", "E4"],
    fret_count: 12,
    capo: 0,
    reference_pitch: 415,
  });
  await page.reload();
  await expect(page.locator(".scope-source")).not.toHaveValue("");

  await startButton(page).click();
  await page.locator(".hear-it").click();
  await expect(page.locator(".hear-it")).toHaveText("Hear it", { timeout: 30_000 });
  await expect(page.locator(".sound-error")).toHaveCount(0);
  const expected = Math.round(((12 * Math.log2(415 / 440) + 12) / 24) * 16383);
  expect(await page.evaluate(() => window.__tunings)).toEqual([{ range: 12, bend: expected }]);
});

// Tunings other than standard.

test("drop D offers the shapes that leave string 6 unplayed, and says so", async ({
  page,
  request,
}) => {
  await addInstrument(request, {
    kind: "string",
    name: "Drop D guitar",
    fretted: true,
    string_count: 6,
    string_pitches: ["D2", "A2", "D3", "G3", "B3", "E4"],
    fret_count: 22,
    capo: 0,
    reference_pitch: 440,
  });
  await page.reload();
  await expect(page.locator(".scope-source")).not.toHaveValue("");
  await expect(page.locator(".tuning-note")).toHaveText(
    "String 6 is not tuned as in standard tuning, so the shapes offered leave it unplayed.",
  );
  await expect(page.locator(".narrow-scope")).toHaveCount(0);

  await startButton(page).click();
  for (let i = 0; i < 8; i++) {
    const strings = await page
      .locator('g.position[data-marker="target"]')
      .evaluateAll((els) => els.map((el) => el.dataset.string));
    expect(strings.length, `card ${i + 1} shows a shape`).toBeGreaterThan(0);
    expect(strings, `card ${i + 1}`).not.toContain("6");
    // The shape's notes on this tuning make the chord it is named.
    const q = await question(page);
    const notes = await page
      .locator('g.position[data-marker="target"]')
      .evaluateAll((els) => els.map((el) => el.dataset.note));
    expect(new Set(notes)).toEqual(new Set(chordTones(q.root, q.quality)));
    await page.locator(`.choice[data-root="${q.root}"][data-quality="${q.quality}"]`).click();
    await page.locator(".next-question").click();
  }
});

test("a bass is told the shapes are for standard tuning, not to widen the region", async ({
  page,
  request,
}) => {
  await addInstrument(request, {
    kind: "string",
    name: "Bass (four string)",
    fretted: true,
    string_count: 4,
    string_pitches: ["E1", "A1", "D2", "G2"],
    fret_count: 24,
    capo: 0,
    reference_pitch: 440,
  });
  await page.reload();
  await expect(page.locator(".scope-source")).not.toHaveValue("");
  await expect(drill(page)).toHaveAttribute("data-askable", "0");
  await expect(page.locator(".narrow-scope")).toHaveText(
    "These chord shapes are standard-tuning fingerings, and none of them fits this tuning.",
  );
  await expect(page.locator(".narrow-scope")).not.toContainText("widen");
  await expect(startButton(page)).toHaveCount(0);
});

test("a saved scope reaching past the drawn neck is cut to it", async ({ page, request }) => {
  for (const preset of await (await request.get("/api/trainer/presets")).json()) {
    await request.delete(`/api/trainer/presets/${preset.id}`);
  }
  const res = await request.post("/api/trainer/presets", {
    data: {
      name: "Up the neck",
      start_fret: 5,
      end_fret: 22,
      strings: [1, 2, 3, 4, 5, 6],
      key_root: null,
      key_quality: null,
    },
  });
  expect(res.ok(), await res.text()).toBe(true);
  await page.reload();
  await expect(drill(page)).toBeVisible();

  await page.locator('.preset-choice[data-preset-name="Up the neck"]').click();
  await expect(drill(page)).toHaveAttribute("data-start-fret", "5");
  await expect(drill(page)).toHaveAttribute("data-end-fret", "12");
  await expect(page.locator(".scope-end-fret")).toHaveValue("12");
  await expect(drill(page)).toHaveAttribute("data-preset", "");
  await expect(page.locator(".fret-range-notice")).toContainText("now 5 to 12");

  // Every barre shape asked about fits on the drawn neck.
  await page.locator(".family-choice", { hasText: "Barre chords" }).click();
  await startButton(page).click();
  for (let i = 0; i < 6; i++) {
    const frets = await page
      .locator('g.position[data-marker="target"]')
      .evaluateAll((els) => els.map((el) => Number(el.dataset.fret)));
    expect(frets.length, `question ${i + 1} shows a shape`).toBeGreaterThan(0);
    expect(Math.max(...frets), `question ${i + 1}`).toBeLessThanOrEqual(12);
    const q = await question(page);
    await page.locator(`.choice[data-root="${q.root}"][data-quality="${q.quality}"]`).click();
    await expect(drill(page)).toHaveAttribute("data-asked", String(i + 1));
    await page.locator(".next-question").click();
  }
  // Every answer is in before the presets are cleared away.
  await expect(drill(page)).toHaveAttribute("data-asked", "6");
  for (const preset of await (await request.get("/api/trainer/presets")).json()) {
    await request.delete(`/api/trainer/presets/${preset.id}`);
  }
});
