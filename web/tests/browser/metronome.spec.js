// The score viewer's metronome. Timing and accents come from a wrapped
// OscillatorNode.prototype.start; the dataset helpers can't catch a missing click.
import { expect, test } from "@playwright/test";
import {
  stubMetronomeScore,
  stubMetronomeScoreOther,
  stubMetronomeScoreRepeat,
  stubMetronomeScoreShortLoop,
} from "./fixtures/metronome-score.js";
import { playButton, scoreHost as host } from "./support/score.js";

// The score's click toggle, "Click" in the transport.
const metronomeButton = (page) => page.locator('button:has-text("Click")');
const modeSelect = (page) => page.locator("select.metronome-mode");
const proportionInput = (page) => page.locator("input.metronome-proportion");
const bpmInput = (page) => page.locator("input.metronome-bpm");
const speedSelect = (page) => page.locator('select[aria-label="Playback speed"]');
// The transport's own Loop: the loop card it brings up has a "Loop this bar".
const loopButton = (page) => page.locator('.player button:has-text("Loop")');
const countInButton = (page) => page.locator('button:has-text("Count-in")');
// Above METRONOME_BEAT_HZ (1180): the highest of the three clicks.
const ACCENT_HZ_THRESHOLD = 1200;
// Between METRONOME_TICK_HZ (950) and METRONOME_BEAT_HZ (1180).
const BEAT_HZ_THRESHOLD = 1065;

test.beforeEach(async ({ page }) => {
  await page.addInitScript((accentThreshold) => {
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
    // Every real click: `when` in the AudioContext's seconds, and frequency.
    window.__oscillatorStarts = [];
    window.__accentHzThreshold = accentThreshold;
    window.__audioContextIds = 0;
    const OriginalStart = OscillatorNode.prototype.start;
    OscillatorNode.prototype.start = function (when, ...rest) {
      window.__oscillatorStarts.push({
        // The count-in has an audio context of its own.
        context: (this.context.__probeId ??= ++window.__audioContextIds),
        when: when ?? 0,
        frequency: this.frequency.value,
        // Seconds ahead of the audio clock when handed over; the stall test
        // needs it, as `when` alone can't show a pile-up.
        lead: (when ?? 0) - this.context.currentTime,
      });
      return OriginalStart.call(this, when, ...rest);
    };
  }, ACCENT_HZ_THRESHOLD);
  await stubMetronomeScore(page);
  await stubMetronomeScoreOther(page);
  await stubMetronomeScoreShortLoop(page);
  await stubMetronomeScoreRepeat(page);
  await page.goto("/#/score/1");
  await expect(playButton(page)).toBeEnabled({ timeout: 30_000 });
});

/** Waits for `n` real clicks and returns their records. */
async function oscillatorStarts(page, n, timeout = 20_000) {
  await page.waitForFunction((count) => (window.__oscillatorStarts?.length ?? 0) >= count, n, { timeout });
  return page.evaluate((count) => window.__oscillatorStarts.slice(0, count), n);
}

/** Audio-clock gaps in milliseconds between the first `n` clicks. */
async function clickGapsMs(page, n, timeout) {
  const starts = await oscillatorStarts(page, n, timeout);
  const gaps = [];
  for (let i = 1; i < starts.length; i++) gaps.push((starts[i].when - starts[i - 1].when) * 1000);
  return gaps;
}

function average(values) {
  return values.reduce((a, b) => a + b, 0) / values.length;
}

/** Waits for the host's click count to reach `n`: a dataset value, so it
 * passes for a click with no oscillator behind it. */
async function waitForClickCount(page, n, timeout = 20_000) {
  await page.waitForFunction(
    (count) => Number(document.querySelector(".at-host")?.dataset.metronomeClicks || 0) >= count,
    n,
    { timeout },
  );
}

/** Each of the first `count` clicks' meter and phase, read as it is
 * scheduled. Bookkeeping, as above. */
async function collectClickMeta(page, count) {
  const out = [];
  for (let n = 1; n <= count; n++) {
    await waitForClickCount(page, n);
    const [numerator, denominator, phase] = await Promise.all([
      host(page).getAttribute("data-metronome-numerator"),
      host(page).getAttribute("data-metronome-denominator"),
      host(page).getAttribute("data-metronome-phase"),
    ]);
    out.push({ numerator, denominator, phase: Number(phase) });
  }
  return out;
}

test("the metronome is a second, independent audio path: off produces no real oscillators, on while playing starts a real AudioContext and real clicks, off stops scheduling more", async ({
  page,
}) => {
  // Switching it on before playback creates no audio by itself.
  await metronomeButton(page).click();
  const beforePlay = await page.evaluate(() => window.__audioContexts);
  expect(await page.evaluate(() => window.__oscillatorStarts.length)).toBe(0);

  await playButton(page).click();
  await expect
    .poll(() => page.evaluate(() => window.__audioContexts), { timeout: 5_000 })
    .toBeGreaterThan(beforePlay);

  await oscillatorStarts(page, 3);
  const startsWhileOn = (await page.evaluate(() => window.__oscillatorStarts.length));
  expect(startsWhileOn).toBeGreaterThanOrEqual(3);

  // Off mid-playback stops scheduling, not just the sound.
  await metronomeButton(page).click();
  await page.waitForTimeout(700);
  const startsAfterOff = await page.evaluate(() => window.__oscillatorStarts.length);
  expect(startsAfterOff).toBe(startsWhileOn);
});

test("the live tempo shown is the actual click RATE - clicks per minute, matching the real measured gap between clicks, not a quarter-note figure a listener would have to convert", async ({
  page,
}) => {
  await metronomeButton(page).click();
  await playButton(page).click();

  // 96 quarter-note BPM in 6/8 is 192 eighths a minute.
  await expect(host(page)).toHaveAttribute("data-metronome-bpm", "192");
  await expect(metronomeButton(page).locator(".metronome-readout")).toHaveText("192");

  const gaps = await clickGapsMs(page, 4);
  // 312.5ms; the audio clock doesn't drift, so the bounds can be tight.
  for (const gap of gaps) {
    expect(gap, `gaps: ${gaps.join(", ")}`).toBeGreaterThan(300);
    expect(gap, `gaps: ${gaps.join(", ")}`).toBeLessThan(325);
  }
});

test("6/8 sounds three distinct levels, exactly where the real phase says it should - verified against the real oscillator frequency, not just the dataset flag reported alongside it", async ({
  page,
}) => {
  // Player and click are separate AudioContexts, so a fresh play's first clicks
  // can read the playhead before it moves; switching on 500ms in avoids that.
  await loopButton(page).click();
  await playButton(page).click();
  await page.waitForTimeout(500);
  await metronomeButton(page).click();

  const [starts, meta] = await Promise.all([oscillatorStarts(page, 6), collectClickMeta(page, 6)]);
  expect(new Set(meta.map((c) => `${c.numerator}/${c.denominator}`))).toEqual(new Set(["6/8"]));

  const phases = meta.map((c) => c.phase);
  for (let i = 1; i < phases.length; i++) {
    expect(phases[i], `phases: ${phases.join(", ")}`).toBe((phases[i - 1] + 1) % 6);
  }

  // Downbeat at phase 0 only, the beat at 3, a tick elsewhere.
  const levels = starts.map((s) =>
    s.frequency > ACCENT_HZ_THRESHOLD ? "downbeat" : s.frequency > BEAT_HZ_THRESHOLD ? "beat" : "tick",
  );
  expect(levels, `phases: ${phases.join(", ")}, frequencies: ${starts.map((s) => s.frequency).join(", ")}`).toEqual(
    phases.map((p) => (p === 0 ? "downbeat" : p === 3 ? "beat" : "tick")),
  );
});

test("fixed-BPM mode clicks the typed rate itself, in every meter - not a quarter-note tempo converted onto the meter's unit", async ({
  page,
}) => {
  await metronomeButton(page).click();
  await modeSelect(page).selectOption("bpm");
  await bpmInput(page).fill("240");
  await bpmInput(page).press("Tab");
  // Half playback speed: the click must not follow it.
  await speedSelect(page).selectOption("0.5");
  await loopButton(page).click();
  await playButton(page).click();

  await expect(metronomeButton(page).locator(".metronome-readout")).toHaveText("240");

  const gaps = await clickGapsMs(page, 6);
  // 250ms. The wrong answers are 125ms (converted onto eighths) and 500ms
  // (tied to playback speed).
  for (const gap of gaps) {
    expect(gap, `gaps: ${gaps.join(", ")}`).toBeGreaterThan(240);
    expect(gap, `gaps: ${gaps.join(", ")}`).toBeLessThan(260);
  }
});

test("a proportion click tracks the score's own tempo, not the playback speed set alongside it", async ({
  page,
}) => {
  await metronomeButton(page).click();
  await modeSelect(page).selectOption("proportion");
  // 96 * 0.25 * 2 (6/8 eighths) = 48 a minute, 1250ms apart, with playback
  // sped up, the other direction from the test above.
  await proportionInput(page).fill("25");
  await proportionInput(page).press("Tab");
  await speedSelect(page).selectOption("1.25");
  await loopButton(page).click();
  await playButton(page).click();

  await expect(metronomeButton(page).locator(".metronome-readout")).toHaveText("48");

  const gaps = await clickGapsMs(page, 4);
  for (const gap of gaps) {
    expect(gap, `gaps: ${gaps.join(", ")}`).toBeGreaterThan(1235);
    expect(gap, `gaps: ${gaps.join(", ")}`).toBeLessThan(1265);
  }
});

test("gig mode shows the live tempo but not the mode/value controls - a stand is not where those get set", async ({
  page,
}) => {
  await metronomeButton(page).click();
  await playButton(page).click();
  await oscillatorStarts(page, 1);

  await page.getByRole("button", { name: "Perform", exact: true }).click();
  await expect(page.locator(".gig-hud")).toBeVisible();
  await expect(page.locator(".gig-hud .metronome-indicator")).toHaveText("♩ 192");
  await expect(page.locator("select.metronome-mode")).toHaveCount(0);
  await expect(page.locator("input.metronome-proportion")).toHaveCount(0);
});

// Bookkeeping (dataset); see waitForClickCount.
test("enabling the metronome mid-bar accents wherever the music actually is, not the start of a fresh count", async ({
  page,
}) => {
  // Bar 1 spans 1.875s; 1.1s in is around the fourth eighth.
  await loopButton(page).click();
  await playButton(page).click();
  await page.waitForTimeout(1100);
  await metronomeButton(page).click();

  const [meta] = await collectClickMeta(page, 1);
  expect(meta.numerator).toBe("6");
  expect(meta.denominator).toBe("8");
  expect(meta.phase).not.toBe(0);
});

test("the click stays silent during the count-in and starts only once real playback begins", async ({
  page,
}) => {
  await metronomeButton(page).click();
  await countInButton(page).click();
  await playButton(page).click();

  // The count-in is one bar, six clicks over about 1.875s, in a context of
  // its own; 1s in, those are the only clicks.
  await page.waitForTimeout(1000);
  const during = await page.evaluate(() => window.__oscillatorStarts);
  expect(during).toHaveLength(6);
  expect(new Set(during.map((s) => s.context)).size).toBe(1);

  // Then the metronome does start, in another context.
  await expect
    .poll(() => page.evaluate((countIn) => window.__oscillatorStarts.filter((s) => s.context !== countIn).length, during[0].context), {
      timeout: 5_000,
    })
    .toBeGreaterThan(0);
  const first = await page.evaluate((countIn) => window.__oscillatorStarts.find((s) => s.context !== countIn), during[0].context);
  expect(first.frequency).toBeGreaterThan(ACCENT_HZ_THRESHOLD);
});

// Bookkeeping (dataset); see waitForClickCount.
test("a loop whose length is not a whole number of click periods keeps reading its phase from the playhead rather than counting, after it wraps", async ({
  page,
}) => {
  // A 3.75s loop clicked every ~0.446s: neither period divides the other, so
  // a phase read off the playhead must break the "+1 mod 6" run somewhere.
  await page.goto("/#/score/3");
  await expect(playButton(page)).toBeEnabled({ timeout: 30_000 });
  await metronomeButton(page).click();
  await modeSelect(page).selectOption("proportion");
  await proportionInput(page).fill("70");
  await proportionInput(page).press("Tab");
  await loopButton(page).click();
  await playButton(page).click();

  const meta = await collectClickMeta(page, 24);
  expect(new Set(meta.map((c) => `${c.numerator}/${c.denominator}`))).toEqual(new Set(["6/8"]));
  expect(meta.every((c) => c.phase >= 0 && c.phase < 6)).toBe(true);

  const naiveIncrement = meta.slice(1).some((c, i) => c.phase !== (meta[i].phase + 1) % 6);
  expect(naiveIncrement, `phases: ${meta.map((c) => c.phase).join(", ")}`).toBe(true);
});

// Bookkeeping (dataset); see waitForClickCount.
test("a repeat sign does not desync the click's meter - the second pass of a repeated section still reports the repeated meter, not whatever bar follows it", async ({
  page,
}) => {
  // Two repeated 4/4 bars then a 6/8 bar: three notated bars playing as
  // five. Notated durations would put the 6/8 at 4s, not 8s (see barAtTick).
  await page.goto("/#/score/4");
  await expect(playButton(page)).toBeEnabled({ timeout: 30_000 });
  await metronomeButton(page).click();
  await modeSelect(page).selectOption("proportion");
  await proportionInput(page).fill("100");
  await proportionInput(page).press("Tab");
  await playButton(page).click();

  // A click every 0.5s; click 12 (~6s) is inside the second pass (4s to 8s).
  const meta = await collectClickMeta(page, 12);
  for (const c of meta) {
    expect(`${c.numerator}/${c.denominator}`, JSON.stringify(meta)).toBe("4/4");
  }

  // And the meter does change once the repeat is behind it.
  await page.waitForFunction(
    () => document.querySelector(".at-host")?.dataset.metronomeDenominator === "8",
    { timeout: 15_000 },
  );
});

// Bookkeeping, and about the bookkeeping itself.
test("switching a mounted viewer to a different score resets the metronome's click counter instead of inheriting the previous score's count", async ({
  page,
}) => {
  await metronomeButton(page).click();
  await playButton(page).click();
  await waitForClickCount(page, 3);
  const beforeSwitch = Number(await host(page).getAttribute("data-metronome-clicks"));
  expect(beforeSwitch).toBeGreaterThanOrEqual(3);

  // A hash change, not a navigation, so the same host element is reused.
  await page.evaluate(() => {
    location.hash = "#/score/2";
  });
  await expect(playButton(page)).toBeEnabled({ timeout: 30_000 });

  // Read before anything plays, so fresh clicks can't mask a stale count.
  expect(await host(page).getAttribute("data-metronome-clicks")).toBeNull();
});

test("a stall longer than the scheduler's lookahead drops the missed clicks instead of firing them all at once", async ({
  page,
}) => {
  await metronomeButton(page).click();
  await modeSelect(page).selectOption("bpm");
  // A click every 200ms, so a 700ms stall misses three or four.
  await bpmInput(page).fill("300");
  await bpmInput(page).press("Tab");
  await loopButton(page).click();
  await playButton(page).click();

  await oscillatorStarts(page, 2);

  // Blocks the main thread, where the scheduler runs; the audio clock keeps going.
  await page.evaluate(() => {
    const until = Date.now() + 700;
    while (Date.now() < until) {
      /* deliberately busy-blocking the main thread */
    }
  });

  const starts = await oscillatorStarts(page, 8);

  // A pile-up keeps the `when` gaps at one period: the missed clicks are
  // queued in the past and sound together. So `when` gaps alone can't see it.

  // Every click is scheduled ahead of the audio clock; a pile-up's have a
  // negative lead.
  const leads = starts.map((s) => s.lead);
  expect(
    leads.every((l) => l > 0),
    `leads (s): ${leads.map((l) => l.toFixed(4)).join(", ")}`,
  ).toBe(true);

  // Dropping the missed clicks leaves one gap longer than the period.
  const gaps = [];
  for (let i = 1; i < starts.length; i++) gaps.push((starts[i].when - starts[i - 1].when) * 1000);
  expect(
    gaps.some((g) => g > 260),
    `gaps: ${gaps.join(", ")}`,
  ).toBe(true);

  // And no gap collapsed.
  expect(
    gaps.every((g) => g > 90),
    `gaps: ${gaps.join(", ")}`,
  ).toBe(true);
});
