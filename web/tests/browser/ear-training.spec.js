// Hear a note, name it. The answer is read from data-sounded-midi, what
// playPitch resolved with, since the question must follow what sounded.
import { expect, test } from "@playwright/test";

import { spellMidi } from "../../src/lib/pitch.js";
import { forbiddenWord } from "../../src/lib/practice.js";
import { refuseUnlessThrowaway } from "./support/library.js";
import { addInstrument, resetTrainer as reset, today } from "./support/trainer.js";

const drill = (page) => page.locator("section.drill");
const choices = (page) => page.locator(".choice");
const statement = (page) => page.locator(".round-statement");
const progress = (page) => page.locator(".progress");
const startButton = (page) => page.locator(".start-drill");
const referenceNote = (page) => page.locator(".reference-note");
// Shared, so every toHaveCount(0) uses a selector a test here proves matches.
const notices = (page) => page.locator("section.drill .notice");

const BASS = {
  kind: "string",
  name: "Bass (four string)",
  fretted: true,
  string_count: 4,
  string_pitches: ["E1", "A1", "D2", "G2"],
  fret_count: 24,
  capo: 0,
  reference_pitch: 440,
};

test.beforeEach(async ({ page, request }) => {
  await refuseUnlessThrowaway(request, { because: "these tests delete practice history" });

  await reset(request);

  // Counts AudioContexts, as evidence a click reaches real audio.
  await page.addInitScript(() => {
    window.__audioContexts = 0;
    for (const name of ["AudioContext", "webkitAudioContext"]) {
      const Original = window[name];
      if (!Original) continue;
      window[name] = class extends Original {
        constructor(...args) {
          super(...args);
          window.__audioContexts += 1;
        }
      };
    }
  });

  // Peak sample on the node alphaTab feeds the destination: a soundfont with no
  // voiceable presets renders zeros (#120). --mute-audio mutes only the device.
  await page.addInitScript(() => {
    window.__audioPeak = 0;
    const tap = (node, ctx) => {
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 2048;
      node.connect(analyser);
      const frame = new Float32Array(analyser.fftSize);
      setInterval(() => {
        analyser.getFloatTimeDomainData(frame);
        for (const sample of frame) {
          window.__audioPeak = Math.max(window.__audioPeak, Math.abs(sample));
        }
      }, 25);
    };
    const Worklet = window.AudioWorkletNode;
    if (Worklet) {
      window.AudioWorkletNode = class extends Worklet {
        constructor(ctx, name, options) {
          super(ctx, name, options);
          tap(this, ctx);
        }
      };
    }
    // The fallback path when AudioWorklet is unavailable.
    for (const proto of [window.AudioContext?.prototype, window.OfflineAudioContext?.prototype]) {
      if (!proto?.createScriptProcessor) continue;
      const original = proto.createScriptProcessor;
      proto.createScriptProcessor = function (...args) {
        const node = original.apply(this, args);
        tap(node, this);
        return node;
      };
    }
  });

  await page.goto("/#/ear-training");
  await expect(drill(page)).toBeVisible();
});

/** The MIDI note the synthesiser was handed, not the one the component meant. */
async function soundedMidi(page) {
  const value = await drill(page).getAttribute("data-sounded-midi");
  expect(value, "nothing has been sounded, so there is no answer to read").not.toBe("");
  return Number(value);
}

async function choiceMidis(page) {
  return choices(page).evaluateAll((els) => els.map((el) => Number(el.dataset.midi)));
}

async function startDrill(page) {
  await expect(drill(page)).toHaveAttribute("data-sounded-count", "0");
  await startButton(page).click();
  // Generous: the soundfont (about a megabyte) is fetched first.
  await expect(drill(page)).toHaveAttribute("data-sounded-count", "1", { timeout: 30_000 });
  await expect(choices(page)).toHaveCount(4);
}

async function nextNote(page, expectedSoundings) {
  await page.locator(".next-note").click();
  await expect(drill(page)).toHaveAttribute(
    "data-sounded-count",
    String(expectedSoundings),
    { timeout: 30_000 },
  );
  await expect(choices(page)).toHaveCount(4);
}

/** Answer the round on screen: the note that sounded, or a different one. */
async function answer(page, { as }) {
  const sounded = await soundedMidi(page);
  const midis = await choiceMidis(page);
  const pick = as === "heard" ? sounded : midis.find((m) => m !== sounded);
  await page.locator(`.choice[data-midi="${pick}"]`).click();
  await expect(statement(page)).toBeVisible();
  return { sounded, chosen: pick };
}

test("a drill sounds a note and offers four notes built around what was heard", async ({
  page,
}) => {
  const soundfontRequests = [];
  page.on("request", (r) => {
    if (/soundfont|\.sf2/.test(r.url())) soundfontRequests.push(r.url());
  });

  await startDrill(page);

  const sounded = await soundedMidi(page);
  const midis = await choiceMidis(page);
  expect(midis).toHaveLength(4);
  expect(new Set(midis).size, `choices ${midis}`).toBe(4);
  // The note that sounded is one of the four.
  expect(midis, `sounded ${sounded}`).toContain(sounded);

  // The others: one a semitone away, one the same name in another octave, one
  // a step or two off.
  const others = midis.filter((m) => m !== sounded);
  expect(others.filter((m) => Math.abs(m - sounded) === 1), `choices ${midis}`).toHaveLength(1);
  expect(others.filter((m) => (m - sounded) % 12 === 0), `choices ${midis}`).toHaveLength(1);
  expect(
    others.filter((m) => Math.abs(m - sounded) >= 2 && Math.abs(m - sounded) <= 5),
    `choices ${midis}`,
  ).toHaveLength(1);
  const shown = await choices(page)
    .locator(".choice-pitch")
    .evaluateAll((els) => els.map((el) => el.textContent.trim()));
  expect(shown).toEqual(midis.map((m) => spellMidi(m)));

  // Nothing marks the right one before an answer (the next test proves the
  // selector matches).
  await expect(page.locator(".choice.correct")).toHaveCount(0);
  await expect(statement(page)).toHaveCount(0);
  await expect(notices(page)).toHaveCount(0);

  expect(soundfontRequests.length).toBeGreaterThan(0);
  expect(await page.evaluate(() => window.__audioContexts)).toBeGreaterThan(0);
});

test("naming the note that sounded says what it was, and the counts move", async ({ page }) => {
  await startDrill(page);
  await expect(progress(page)).toHaveText("Nothing named yet.");

  const { sounded } = await answer(page, { as: "heard" });

  await expect(statement(page)).toHaveText(`That was ${spellMidi(sounded)}.`);
  await expect(drill(page)).toHaveAttribute("data-asked", "1");
  await expect(drill(page)).toHaveAttribute("data-named", "1");
  await expect(progress(page)).toHaveText("1 note, 1 named as heard.");

  // The mark is on the note that sounded, and on no other.
  const marked = page.locator(".choice.correct");
  await expect(marked).toHaveCount(1);
  await expect(marked).toHaveAttribute("data-midi", String(sounded));
  const tick = marked.locator(".tick");
  const inside = await tick.boundingBox();
  const button = await marked.boundingBox();
  expect(inside.x, JSON.stringify({ inside, button })).toBeGreaterThanOrEqual(button.x - 1);
  expect(inside.x + inside.width).toBeLessThanOrEqual(button.x + button.width + 1);
  expect(inside.y).toBeGreaterThanOrEqual(button.y - 1);
  expect(inside.y + inside.height).toBeLessThanOrEqual(button.y + button.height + 1);

  await expect(notices(page)).toHaveCount(0);
});

test("naming a different note says which one, in exactly the words and colours of the other case", async ({
  page,
}) => {
  // A wrong answer is stated, and nothing else happens to it.
  const style = (locator) =>
    locator.evaluate((el) => {
      const s = getComputedStyle(el);
      return {
        color: s.color,
        background: s.backgroundColor,
        weight: s.fontWeight,
        size: s.fontSize,
      };
    });

  await startDrill(page);
  const first = await answer(page, { as: "something else" });
  expect(first.chosen).not.toBe(first.sounded);

  await expect(statement(page)).toHaveText(
    `That was ${spellMidi(first.sounded)}. You chose ${spellMidi(first.chosen)}.`,
  );
  await expect(drill(page)).toHaveAttribute("data-asked", "1");
  await expect(drill(page)).toHaveAttribute("data-named", "0");
  await expect(progress(page)).toHaveText("1 note, none named as heard.");
  // The mark names the note that sounded; the pick is shown as picked, not as
  // an error.
  await expect(page.locator(".choice.correct")).toHaveAttribute(
    "data-midi",
    String(first.sounded),
  );
  await expect(page.locator(".choice.picked")).toHaveAttribute("data-midi", String(first.chosen));
  const unnamed = await style(statement(page));
  // Read now: the next round is answered as heard and has no picked mark.
  const pickedColour = await page
    .locator(".choice.picked")
    .evaluate((el) => getComputedStyle(el).borderColor);

  await nextNote(page, 2);
  const second = await answer(page, { as: "heard" });
  await expect(statement(page)).toHaveText(`That was ${spellMidi(second.sounded)}.`);
  const named = await style(statement(page));

  expect(unnamed, JSON.stringify({ unnamed, named })).toEqual(named);

  // Not --danger. Resolved through a probe: the token holds a hex string,
  // getComputedStyle answers in rgb().
  const danger = await page.evaluate(() =>
    getComputedStyle(document.documentElement).getPropertyValue("--danger").trim(),
  );
  expect(danger, "--danger is expected to exist, or this assertion proves nothing").not.toBe("");
  const dangerRgb = await page.evaluate((hex) => {
    const probe = document.createElement("span");
    probe.style.color = hex;
    document.body.appendChild(probe);
    const value = getComputedStyle(probe).color;
    probe.remove();
    return value;
  }, danger);
  expect(unnamed.color).not.toBe(dangerRgb);
  expect(pickedColour).not.toBe(dangerRgb);
  // No picked mark on a round named as heard.
  await expect(page.locator(".choice.picked")).toHaveCount(0);
});

test("the note can be heard again before and after answering, and that is not counted", async ({
  page,
}) => {
  // Replays before and after answering, and nothing counts them.
  await startDrill(page);
  const sounded = await soundedMidi(page);

  await page.locator(".hear-again").click();
  await expect(drill(page)).toHaveAttribute("data-sounded-count", "2", { timeout: 30_000 });
  // The replay sounded the same note.
  await expect(drill(page)).toHaveAttribute("data-sounded-midi", String(sounded));
  await expect(drill(page)).toHaveAttribute("data-asked", "0");
  // and didn't reshuffle the choices
  expect(await choiceMidis(page)).toContain(sounded);

  await answer(page, { as: "heard" });
  await expect(drill(page)).toHaveAttribute("data-asked", "1");

  // Again, after answering.
  await page.locator(".hear-again").click();
  await expect(drill(page)).toHaveAttribute("data-sounded-count", "3", { timeout: 30_000 });
  await expect(drill(page)).toHaveAttribute("data-sounded-midi", String(sounded));
  await expect(drill(page)).toHaveAttribute("data-asked", "1");
  await expect(progress(page)).toHaveText("1 note, 1 named as heard.");
});

test("answering does not move the choices out from under the cursor", async ({ page }) => {
  // The statement's space above the buttons is held open, and a button's tick
  // is rendered empty, so the buttons don't slide.
  await startDrill(page);
  const boxes = async () =>
    choices(page).evaluateAll((els) =>
      els.map((el) => {
        const r = el.getBoundingClientRect();
        return { midi: el.dataset.midi, x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height) };
      }),
    );
  const before = await boxes();
  const hearBefore = await page.locator(".hear-again").boundingBox();
  // The assertion after the click proves this selector matches.
  await expect(statement(page)).toHaveCount(0);

  await answer(page, { as: "heard" });
  await expect(statement(page)).toHaveCount(1);

  expect(await boxes()).toEqual(before);
  const hearAfter = await page.locator(".hear-again").boundingBox();
  expect(Math.round(hearAfter.x)).toBe(Math.round(hearBefore.x));
  expect(Math.round(hearAfter.y)).toBe(Math.round(hearBefore.y));
});

test("stopping the drill logs one ear-training session, and the note says what was done", async ({
  page,
  request,
}) => {
  await startDrill(page);
  await answer(page, { as: "heard" });
  await nextNote(page, 2);
  await answer(page, { as: "something else" });

  await page.locator(".stop-drill").click();
  const logged = page.locator(".logged");
  await expect(logged).toBeVisible();
  await expect(logged).toContainText("of ear training is in your practice history");
  await expect(logged).toContainText("2 notes, 1 named as heard.");
  await expect(notices(page)).toHaveCount(0);
  // The drill is over: nothing left to answer.
  await expect(choices(page)).toHaveCount(0);

  const { sessions, total } = await (
    await request.get("/api/practice/sessions?limit=1000")
  ).json();
  expect(total).toBe(1);
  const [session] = sessions;
  expect(session.activity).toBe("ear_training");
  expect(session.score_id).toBeNull();
  expect(session.mode).toBeNull();
  // The practiser's own calendar day, not the server's UTC one.
  expect(session.local_date).toBe(today);
  expect(session.local_date_source).toBe("recorded");
  expect(session.seconds).toBeGreaterThanOrEqual(1);
  // No rating or tempo: a stored zero could later be averaged.
  expect(session.rating).toBeNull();
  expect(session.tempo_bpm).toBeNull();
  expect(session.target_tempo_bpm).toBeNull();

  // The counts and range go in the free-text note (docs/practice-data.md).
  expect(session.note).toBe("Hear a note, name it. 2 notes, 1 named as heard. C2 to C6.");
  expect(forbiddenWord(session.note), session.note).toBeNull();
  expect(session.note).not.toMatch(/%/);
});

test("that session shows on the practice page and counts towards a goal about ear training", async ({
  page,
  request,
}) => {
  // A drill's time counts toward the same goals as any practice.
  const goal = await request.post(`/api/practice/goals?today=${today}`, {
    data: {
      target_days: 1,
      target_minutes: null,
      scope: "activity",
      activity: "ear_training",
      intent: "hear the difference between a semitone and nothing",
    },
  });
  expect(goal.ok(), await goal.text()).toBe(true);

  await startDrill(page);
  await answer(page, { as: "heard" });
  await page.locator(".stop-drill").click();
  await expect(page.locator(".logged")).toBeVisible();

  await page.goto("/#/practice");
  await expect(page.locator("section.week")).toBeVisible();

  // The goal it was scoped to, counted from the session the drill just wrote.
  await expect(page.locator("section.week .scope")).toHaveText("ear training");
  await expect(page.locator('section.week .statement[data-statement="days"]')).toContainText(
    "1 of 1 planned days",
  );
  await expect(page.locator('section.week .statement[data-statement="days"]')).toHaveClass(
    /reached/,
  );

  const rows = page.locator(".session-list .session");
  await expect(rows).toHaveCount(1);
  await expect(rows.first().locator(".session-what")).toHaveText("Ear training");
  await expect(rows.first().locator(".session-extra")).toContainText("Hear a note, name it.");
  // The day was recorded rather than worked out from a timestamp.
  await expect(rows.first().locator(".day-inferred")).toHaveCount(0);
  await page.goto("/#/practice/history");
  await expect(page.locator(".by-activity")).toContainText("Ear training");
});

test("leaving the page in the middle of a drill still logs the practice", async ({
  page,
  request,
}) => {
  // The route change unmounts the component, which logs from its teardown.
  await startDrill(page);
  await answer(page, { as: "heard" });

  await page.locator(".back").click();
  await expect(page.locator("section.drill")).toHaveCount(0);

  await expect(async () => {
    const { total } = await (await request.get("/api/practice/sessions?limit=1000")).json();
    expect(total).toBe(1);
  }).toPass({ timeout: 10_000 });

  const { sessions } = await (await request.get("/api/practice/sessions?limit=1000")).json();
  expect(sessions[0].activity).toBe("ear_training");
  expect(sessions[0].note).toBe("Hear a note, name it. 1 note, 1 named as heard. C2 to C6.");
});

test("with one instrument defined the drill follows it, and never leaves its range", async ({
  page,
  request,
}) => {
  // With exactly one instrument, the range follows it.
  await addInstrument(request, BASS);
  await page.reload();
  await expect(drill(page)).toBeVisible();

  await expect(page.locator(".range-source")).toHaveValue(/^\d+$/);
  // E1 (28) is the lowest string; the top string G2 (43) plus 24 frets is G4 (67).
  await expect(page.locator(".range-label")).toHaveText("E1 to G4, Bass (four string)");
  await expect(drill(page)).toHaveAttribute("data-range", "28-67");

  await startDrill(page);
  for (let round = 1; round <= 4; round++) {
    if (round > 1) await nextNote(page, round);
    const sounded = await soundedMidi(page);
    expect(sounded, `round ${round}`).toBeGreaterThanOrEqual(28);
    expect(sounded, `round ${round}`).toBeLessThanOrEqual(67);
    for (const midi of await choiceMidis(page)) {
      expect(midi, `round ${round} choices`).toBeGreaterThanOrEqual(28);
      expect(midi, `round ${round} choices`).toBeLessThanOrEqual(67);
    }
    await answer(page, { as: "heard" });
  }
  await expect(progress(page)).toHaveText("4 notes, 4 named as heard.");

  // ...and the range is what the session says it was practised in.
  await page.locator(".stop-drill").click();
  await expect(page.locator(".logged")).toBeVisible();
  const { sessions } = await (await request.get("/api/practice/sessions?limit=1000")).json();
  expect(sessions[0].note).toBe(
    "Hear a note, name it. 4 notes, 4 named as heard. E1 to G4, Bass (four string).",
  );
});

test("a capo raises the bottom of an instrument's range but not its top", async ({
  page,
  request,
}) => {
  // Capo at 5: the open strings sound A1 to C3, and the top is still G4.
  await addInstrument(request, { ...BASS, name: "Capo'd bass", capo: 5 });
  await page.reload();
  await expect(drill(page)).toBeVisible();
  await expect(page.locator(".range-label")).toHaveText("A1 to G4, Capo'd bass");
  await expect(drill(page)).toHaveAttribute("data-range", "33-67");
});

test("with two instruments defined neither is adopted, because which one is in your hands is not known", async ({
  page,
  request,
}) => {
  // With several instruments and no current one, nothing is guessed.
  await addInstrument(request, BASS);
  await addInstrument(request, {
    ...BASS,
    name: "Violin",
    fretted: false,
    string_count: 4,
    string_pitches: ["G3", "D4", "A4", "E5"],
    fret_count: null,
    capo: null,
  });
  await page.reload();
  await expect(drill(page)).toBeVisible();

  const options = page.locator(".range-source option");
  // Loaded, so the empty selection below is not a failed fetch.
  await expect(options).toHaveCount(3);
  await expect(options.nth(1)).toHaveText("Bass (four string)");
  await expect(options.nth(2)).toHaveText("Violin");
  await expect(page.locator(".range-source")).toHaveValue("");
  await expect(page.locator(".range-label")).toHaveText("C2 to C6");
  await expect(drill(page)).toHaveAttribute("data-range", "36-84");

  // An unfretted definition says why its range stops at the top string.
  await page.selectOption(".range-source", { label: "Violin" });
  await expect(page.locator(".range-label")).toHaveText("G3 to E5, Violin");
  await expect(drill(page)).toHaveAttribute("data-range", "55-76");
  await expect(page.locator(".range-source-note")).toContainText("unfretted definition");
  // and a fretted one has nothing to explain
  await page.selectOption(".range-source", { label: "Bass (four string)" });
  await expect(page.locator(".range-source-note")).toHaveCount(0);
});

test("a definition that spans one note says so instead of asking an impossible question", async ({
  page,
  request,
}) => {
  // A one-string unfretted instrument names exactly one pitch.
  await addInstrument(request, {
    kind: "string",
    name: "One string",
    fretted: false,
    string_count: 1,
    string_pitches: ["G3"],
    fret_count: null,
    capo: null,
    reference_pitch: 440,
  });
  await page.reload();
  await expect(drill(page)).toBeVisible();

  await expect(page.locator(".narrow-range")).toContainText("spans one note");
  await expect(page.locator(".narrow-range")).toContainText("not four to choose between");
  // No drill offered; the same selector is proved to match below.
  await expect(startButton(page)).toHaveCount(0);

  await page.selectOption(".range-source", "");
  await expect(startButton(page)).toBeVisible();
  await expect(page.locator(".narrow-range")).toHaveCount(0);
});

/** Records each audition's tuning from the encoded MIDI: pitch-wheel range
 * (RPN 0 via CC 101/100, CC 6) and value. */
async function recordTuning(page) {
  await page.addInitScript(() => {
    window.__tunings = [];
    const original = Worker.prototype.postMessage;
    Worker.prototype.postMessage = function (message, ...rest) {
      const data = message?.midi;
      if (message?.cmd === "alphaSynth.playOneTimeMidiFile" && data instanceof Float64Array) {
        // division, tick shift, track count, one event count per track, then
        // seven numbers per event: type, track, tick, and four parameters.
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
}

/** The pitch-wheel value for a reference, the wheel spanning an octave either
 * way. Computed here, not imported from the app. */
function bendFor(hz) {
  const semitones = 12 * Math.log2(hz / 440);
  return Math.round(((semitones + 12) / 24) * 16383);
}

test("an instrument defined away from A440 is sounded at its own reference, and says so", async ({
  page,
  request,
}) => {
  // The soundfont sits at A440; a baroque definition's notes are bent to its
  // own concert A.
  await recordTuning(page);
  await addInstrument(request, { ...BASS, name: "Baroque bass", reference_pitch: 415 });
  await page.reload();
  await expect(drill(page)).toBeVisible();

  await expect(referenceNote(page)).toHaveText(
    "Baroque bass is defined at A415, and its notes are sounded there.",
  );
  await startDrill(page);
  expect(await page.evaluate(() => window.__tunings)).toEqual([
    { range: 12, bend: bendFor(415) },
  ]);
  expect(bendFor(415)).toBeLessThan(8192);

  // The plain range sounds at A440: the bend is reset.
  await page.locator(".stop-drill").click();
  await page.selectOption(".range-source", "");
  await expect(referenceNote(page)).toHaveCount(0);
  await startButton(page).click();
  await expect(drill(page)).toHaveAttribute("data-sounded-count", "1", { timeout: 30_000 });
  expect(await page.evaluate(() => window.__tunings)).toEqual([
    { range: 12, bend: bendFor(415) },
    { range: 12, bend: 8192 },
  ]);
});

test("an instrument at A440 has nothing said about its reference", async ({
  page,
  request,
}) => {
  await addInstrument(request, { ...BASS, name: "Baroque bass", reference_pitch: 415 });
  await page.reload();
  await expect(drill(page)).toBeVisible();
  await expect(referenceNote(page)).toContainText("Baroque bass is defined at A415");

  // Nothing is said for an instrument at A440 (the selector is proved above).
  await addInstrument(request, { ...BASS, name: "Modern bass", reference_pitch: 440 });
  await page.reload();
  await expect(drill(page)).toBeVisible();
  await page.selectOption(".range-source", { label: "Modern bass" });
  await expect(page.locator(".range-label")).toHaveText("E1 to G4, Modern bass");
  await expect(referenceNote(page)).toHaveCount(0);
});

test("a synthesiser that will not load says so rather than leaving a silent drill, and can be retried", async ({
  page,
}) => {
  // The audition resets on failure, so the retry is fresh, not a cached
  // rejection.
  let failing = true;
  await page.route(/soundfont|\.sf2/, (route) =>
    failing ? route.abort("failed") : route.continue(),
  );

  await startButton(page).click();
  const failure = page.locator(".sound-error");
  await expect(failure).toBeVisible({ timeout: 30_000 });
  await expect(failure).toContainText("soundfont");
  // No question about a note that never sounded (the retry proves the selector).
  await expect(choices(page)).toHaveCount(0);
  await expect(drill(page)).toHaveAttribute("data-sounded-count", "0");
  await expect(statement(page)).toHaveCount(0);

  failing = false;
  await failure.locator(".retry-sound").click();
  await expect(drill(page)).toHaveAttribute("data-sounded-count", "1", { timeout: 30_000 });
  await expect(choices(page)).toHaveCount(4);
  await expect(notices(page)).toHaveCount(0);
});

test("a sounded note is actually audible - not a note-on handed to a synth with nothing to voice it", async ({
  page,
}) => {
  // #120: data-sounded-midi is set even when the synthesiser renders only
  // zeros; only the audio-peak tap from beforeEach sees real samples.
  await startDrill(page);
  await expect
    .poll(() => page.evaluate(() => window.__audioPeak), {
      message: "expected a non-zero sample to have reached the audio graph",
      timeout: 10_000,
    })
    .toBeGreaterThan(0.01);
});

test("the tab stays responsive through a sounding - a heartbeat kept ticking, before and after", async ({
  page,
}) => {
  // A 50 ms heartbeat keeps advancing across a sounding (#120). Visibility is
  // asserted first: a background tab's timers are throttled to about 1 Hz.
  await expect
    .poll(() => page.evaluate(() => document.visibilityState))
    .toBe("visible");

  await page.evaluate(() => {
    window.__heartbeats = 0;
    window.__heartbeatTimer = setInterval(() => {
      window.__heartbeats += 1;
    }, 50);
  });

  const before = await page.evaluate(() => window.__heartbeats);
  await startDrill(page);
  // Again across a second sounding.
  await page.locator(".hear-again").click();
  await expect(drill(page)).toHaveAttribute("data-sounded-count", "2", { timeout: 30_000 });
  const after = await page.evaluate(() => window.__heartbeats);

  expect(after, `heartbeats stalled: ${before} before, ${after} after`).toBeGreaterThan(before);
});

test("Try again after a log whose answer was lost sends the same request, and logs once", async ({
  page,
  request,
}) => {
  await startDrill(page);
  await answer(page, { as: "heard" });

  // Stored on the first attempt, its answer lost, and no network after it.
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
  await page.locator(".stop-drill").click();
  await expect(page.locator(".log-error")).toBeVisible();

  down = false;
  await page.locator(".retry-log").click();
  await expect(page.locator(".logged")).toBeVisible();
  expect(bodies.at(-1)).toBe(bodies[0]);
  const { sessions, total } = await (await request.get("/api/practice/sessions?limit=1000")).json();
  expect(total).toBe(1);
  expect(sessions[0].client_key).toBe(JSON.parse(bodies[0]).client_key);
});
