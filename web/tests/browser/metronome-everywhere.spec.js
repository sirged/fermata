// The metronome outside the score viewer. Timing and accents are read from
// what reaches OscillatorNode.start, not a value the interface reports.
import { expect, test } from "@playwright/test";

import {
  METRONOME_MUSICXML_NO_TEMPO,
  stubMetronomeScore,
  stubMetronomeScoreFast,
  stubMetronomeScoreLateTempo,
  stubMetronomeScoreNoTempo,
  stubMetronomeScoreOther,
  stubMetronomeScoreRepeat,
} from "./fixtures/metronome-score.js";
import { CLEAN_CONFIDENCE, stubScoreApi, transcriptionResponse } from "./fixtures/transcription-warnings.js";
import { localDay } from "../../src/lib/practice.js";
import { refuseUnlessThrowaway } from "./support/library.js";
import { playButton } from "./support/score.js";

// The score's click toggle, "Click" in the transport.
const metronomeButton = (page) => page.locator('button:has-text("Click")');
const startButton = (page) => page.locator('.metronome.prominent > button');
const bigReadout = (page) => page.locator(".metronome-readout-large");
const readout = (page) => page.locator(".metronome-readout");
const modeSelect = (page) => page.locator("select.metronome-mode");
const presetSelect = (page) => page.locator("select.metronome-presets");
const bpmInput = (page) => page.locator("input.metronome-bpm");
const faster = (page) => page.locator("button.metronome-faster");
const slower = (page) => page.locator("button.metronome-slower");
const subdivisionSelect = (page) => page.locator("select.metronome-subdivision");
const meterSelect = (page) => page.locator("select.metronome-meter");
const accentButton = (page) => page.locator("button.metronome-accent");
const baseNote = (page) => page.locator(".metronome-base");
const limitNote = (page) => page.locator(".metronome-limit");

// Above METRONOME_BEAT_HZ (1180): the highest of the three clicks.
const ACCENT_HZ_THRESHOLD = 1200;
// Between METRONOME_TICK_HZ (950) and METRONOME_BEAT_HZ (1180).
const BEAT_HZ_THRESHOLD = 1065;

function levelOf(frequency) {
  return frequency > ACCENT_HZ_THRESHOLD ? "downbeat" : frequency > BEAT_HZ_THRESHOLD ? "beat" : "tick";
}

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    // The audio-clock instant and frequency of every real click.
    window.__oscillatorStarts = [];
    const OriginalStart = OscillatorNode.prototype.start;
    OscillatorNode.prototype.start = function (when, ...rest) {
      window.__oscillatorStarts.push({ when: when ?? 0, frequency: this.frequency.value });
      return OriginalStart.call(this, when, ...rest);
    };
    window.__resetOscillatorStarts = () => {
      window.__oscillatorStarts.length = 0;
    };
  });
});

/** Waits for `n` real clicks and returns their {when, frequency} records. */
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

/** Clicks per minute over `n` clicks: one gap's start-up jitter exceeds the
 * one-bpm differences asserted. */
async function measuredRate(page, n = 6, timeout = 20_000) {
  const gaps = await clickGapsMs(page, n, timeout);
  return 60_000 / average(gaps);
}

/** Discards clicks already scheduled (up to the 120ms lookahead) under the old setting. */
async function afterSettingChange(page) {
  await page.waitForTimeout(400);
  await page.evaluate(() => window.__resetOscillatorStarts());
}

// ------------------------------------------------------ on its own

test("the metronome has a page of its own, and starting it there produces real clicks on the real audio clock at the rate shown", async ({
  page,
}) => {
  await page.goto("/#/metronome");
  await expect(bigReadout(page)).toBeVisible();
  // No audio before the gesture that starts it.
  expect(await page.evaluate(() => window.__oscillatorStarts.length)).toBe(0);

  await bpmInput(page).fill("150");
  await bpmInput(page).press("Tab");
  await expect(bigReadout(page)).toHaveText("150");
  await startButton(page).click();

  const rate = await measuredRate(page, 6);
  expect(rate, `measured ${rate}`).toBeGreaterThan(149.5);
  expect(rate, `measured ${rate}`).toBeLessThan(150.5);

  // Stopping stops scheduling, not just the sound.
  await startButton(page).click();
  await page.waitForTimeout(700);
  const afterStop = await page.evaluate(() => window.__oscillatorStarts.length);
  await page.waitForTimeout(700);
  expect(await page.evaluate(() => window.__oscillatorStarts.length)).toBe(afterStop);
});

test("one beat per minute is adjustable on its own, and the single step lands on the real click rate rather than only on the readout", async ({
  page,
}) => {
  await page.goto("/#/metronome");
  await bpmInput(page).fill("120");
  await bpmInput(page).press("Tab");
  await startButton(page).click();
  await expect(bigReadout(page)).toHaveText("120");

  await faster(page).click();
  await faster(page).click();
  await expect(bigReadout(page)).toHaveText("122");
  await afterSettingChange(page);

  // Bounds tight enough that either neighbour (121, 123) fails.
  const rate = await measuredRate(page, 8);
  expect(rate, `measured ${rate}`).toBeGreaterThan(121.6);
  expect(rate, `measured ${rate}`).toBeLessThan(122.4);

  await slower(page).click();
  await expect(bigReadout(page)).toHaveText("121");
  await afterSettingChange(page);
  const slowed = await measuredRate(page, 8);
  expect(slowed, `measured ${slowed}`).toBeGreaterThan(120.6);
  expect(slowed, `measured ${slowed}`).toBeLessThan(121.4);
});

test("a subdivision splits each beat in the real audio, not just in the label - and the accent still lands on the bar rather than on every split", async ({
  page,
}) => {
  await page.goto("/#/metronome");
  await meterSelect(page).selectOption("4/4");
  await bpmInput(page).fill("60");
  await bpmInput(page).press("Tab");
  await subdivisionSelect(page).selectOption("2");
  await startButton(page).click();

  // 60 beats a minute in eighths is 120 clicks a minute.
  const rate = await measuredRate(page, 8);
  expect(rate, `measured ${rate}`).toBeGreaterThan(119);
  expect(rate, `measured ${rate}`).toBeLessThan(121);

  // Eight eighths make one bar of 4/4, so one accent in every eight.
  const starts = await oscillatorStarts(page, 16);
  const accents = starts.map((s) => s.frequency > ACCENT_HZ_THRESHOLD);
  expect(accents.filter(Boolean).length, `accents: ${accents.join(",")}`).toBe(2);
});

test("turning the accent off makes every real click identical, and turning it back on restores a louder, higher one", async ({
  page,
}) => {
  await page.goto("/#/metronome");
  await meterSelect(page).selectOption("4/4");
  await bpmInput(page).fill("240");
  await bpmInput(page).press("Tab");
  await startButton(page).click();

  // On by default: two accents over two bars of 4/4.
  const withAccent = await oscillatorStarts(page, 8);
  expect(withAccent.filter((s) => s.frequency > ACCENT_HZ_THRESHOLD).length).toBe(2);

  await accentButton(page).click();
  await afterSettingChange(page);
  const withoutAccent = await oscillatorStarts(page, 12);
  expect(
    withoutAccent.every((s) => s.frequency < ACCENT_HZ_THRESHOLD),
    `frequencies: ${withoutAccent.map((s) => s.frequency).join(",")}`,
  ).toBe(true);

  await accentButton(page).click();
  await afterSettingChange(page);
  const restored = await oscillatorStarts(page, 12);
  expect(
    restored.some((s) => s.frequency > ACCENT_HZ_THRESHOLD),
    `frequencies: ${restored.map((s) => s.frequency).join(",")}`,
  ).toBe(true);
});

// -------------------------------------------- a bar with no bar

test("in 6/8 the bar is audible, not only the grouping - a third, distinct click marks where it starts", async ({
  page,
}) => {
  await page.goto("/#/metronome");
  await meterSelect(page).selectOption("6/8");
  await bpmInput(page).fill("240");
  await bpmInput(page).press("Tab");
  await subdivisionSelect(page).selectOption("1");
  await startButton(page).click();

  // Two bars and one click: the standalone page always starts at phase 0,
  // so the sequence is fixed from the first click.
  const starts = await oscillatorStarts(page, 13);
  const levels = starts.map((s) => levelOf(s.frequency));
  expect(levels, `frequencies: ${starts.map((s) => s.frequency).join(",")}`).toEqual([
    "downbeat", "tick", "tick", "beat", "tick", "tick",
    "downbeat", "tick", "tick", "beat", "tick", "tick",
    "downbeat",
  ]);

  // Downbeat (0) above beat (3) above tick (1).
  expect(starts[0].frequency).toBeGreaterThan(starts[3].frequency);
  expect(starts[3].frequency).toBeGreaterThan(starts[1].frequency);
});

test("compound meters of different lengths do not sound the same - 6/8 and 9/8 are not the same click stream wearing different labels", async ({
  page,
}) => {
  await page.goto("/#/metronome");
  await meterSelect(page).selectOption("6/8");
  await bpmInput(page).fill("300");
  await bpmInput(page).press("Tab");
  await subdivisionSelect(page).selectOption("1");
  await startButton(page).click();
  const sixEight = (await oscillatorStarts(page, 25)).map((s) => levelOf(s.frequency));

  await startButton(page).click(); // stop
  await page.evaluate(() => window.__resetOscillatorStarts());
  await meterSelect(page).selectOption("9/8");
  await startButton(page).click(); // a fresh start - phase resets to the downbeat

  const nineEight = (await oscillatorStarts(page, 25)).map((s) => levelOf(s.frequency));

  // The grouping alone is identical in every compound meter; only an audible
  // bar tells them apart.
  expect(nineEight, `6/8: ${sixEight.join(",")} / 9/8: ${nineEight.join(",")}`).not.toEqual(sixEight);
});

test("the subdivision option that names the eighth really clicks the eighth, not the sixteenth underneath it", async ({
  page,
}) => {
  await page.goto("/#/metronome");
  await meterSelect(page).selectOption("6/8");

  // Found by label, not by assuming which value carries "Eighths".
  const options = await subdivisionSelect(page)
    .locator("option")
    .evaluateAll((opts) => opts.map((o) => ({ value: o.value, label: o.textContent })));
  const eighths = options.find((o) => o.label === "Eighths");
  expect(eighths, `options: ${JSON.stringify(options)}`).toBeTruthy();
  await subdivisionSelect(page).selectOption(eighths.value);

  await bpmInput(page).fill("100");
  await bpmInput(page).press("Tab");
  await startButton(page).click();

  // About 100 a minute; sixteenths would be 200.
  const rate = await measuredRate(page, 6);
  expect(rate, `measured ${rate}`).toBeGreaterThan(97);
  expect(rate, `measured ${rate}`).toBeLessThan(103);

  // Six clicks per bar of 6/8, not twelve or eighteen.
  const starts = await oscillatorStarts(page, 13);
  const downbeats = [];
  starts.forEach((s, i) => {
    if (levelOf(s.frequency) === "downbeat") downbeats.push(i);
  });
  expect(downbeats.length, `frequencies: ${starts.map((s) => s.frequency).join(",")}`).toBeGreaterThanOrEqual(2);
  expect(downbeats[1] - downbeats[0], `downbeats at: ${downbeats.join(",")}`).toBe(6);
});

test("standing on its own, the metronome arrives at what it was last left at - the only context it has", async ({
  page,
}) => {
  await page.goto("/#/metronome");
  await bpmInput(page).fill("176");
  await bpmInput(page).press("Tab");
  await meterSelect(page).selectOption("6/8");
  // Eighths, not triplets: 176 in triplets would be capped at 400.
  await subdivisionSelect(page).selectOption("2");
  await expect(bigReadout(page)).toHaveText("352");

  // A full reload, so anything kept came from storage, not memory.
  await page.reload();
  await expect(bpmInput(page)).toHaveValue("176");
  await expect(meterSelect(page)).toHaveValue("6/8");
  await expect(subdivisionSelect(page)).toHaveValue("2");
  await expect(bigReadout(page)).toHaveText("352");

  await bpmInput(page).fill("44");
  await bpmInput(page).press("Tab");
  await expect(bigReadout(page)).toHaveText("88");
});

// ------------------------------------------------------ over a piece

test("the tempo presets reach far below half speed, and a passage really can be clicked there", async ({
  page,
}) => {
  await stubMetronomeScore(page);
  await page.goto("/#/score/1");
  await expect(playButton(page)).toBeEnabled({ timeout: 30_000 });
  await metronomeButton(page).click();
  await expect(modeSelect(page)).toHaveValue("proportion");

  const offered = await presetSelect(page).locator("option").evaluateAll((o) => o.map((x) => x.value));
  expect(offered).toContain("15");
  expect(offered).toContain("175");

  await presetSelect(page).selectOption("15");
  await page.locator('button:has-text("Loop")').click();
  await playButton(page).click();

  // 15% of 96 quarter-note BPM in 6/8 eighths: 96 * 0.15 * 2 = 28.8, shown
  // and scheduled as 29.
  await expect(readout(page)).toHaveText("29");
  const rate = await measuredRate(page, 4, 30_000);
  expect(rate, `measured ${rate}`).toBeGreaterThan(28);
  expect(rate, `measured ${rate}`).toBeLessThan(30);
});

test("nudging one beat per minute over a piece takes the tempo over as a fixed number, seeded from what is actually being heard", async ({
  page,
}) => {
  await stubMetronomeScore(page);
  await page.goto("/#/score/1");
  await expect(playButton(page)).toBeEnabled({ timeout: 30_000 });
  await metronomeButton(page).click();
  await page.locator('button:has-text("Loop")').click();
  await playButton(page).click();

  // 6/8 at 96 quarter-note BPM, 100%: 192 eighth-note clicks a minute.
  await expect(readout(page)).toHaveText("192");

  await faster(page).click();
  await expect(modeSelect(page)).toHaveValue("bpm");
  await expect(bpmInput(page)).toHaveValue("193");
  await expect(readout(page)).toHaveText("193");

  await afterSettingChange(page);
  // 192 is only 1.6ms a click away, hence the average over 10.
  const rate = await measuredRate(page, 10);
  expect(rate, `measured ${rate}`).toBeGreaterThan(192.5);
  expect(rate, `measured ${rate}`).toBeLessThan(193.5);
});

test("a tempo printed on the page is called marked; one lifted out of a transcription is called transcribed and carries the unverified mark", async ({
  page,
}) => {
  await stubMetronomeScore(page);
  await page.goto("/#/score/1");
  await expect(playButton(page)).toBeEnabled({ timeout: 30_000 });
  await metronomeButton(page).click();
  // The fixture prints a metronome mark of 96.
  await expect(baseNote(page)).toHaveText(/marked/);
  await expect(baseNote(page)).toContainText("96");
  await expect(baseNote(page)).not.toContainText("transcribed");
  await expect(baseNote(page).locator(".mark")).toHaveCount(0);
});

test("the same control over a transcription says transcribed, so the number it is a percentage of cannot be mistaken for one read off a page", async ({
  page,
}) => {
  await stubScoreApi(page, transcriptionResponse({ warnings: [], confidence: CLEAN_CONFIDENCE }));
  await page.goto("/#/score/1");
  // The transcription's own tempo is 90.
  await expect(playButton(page)).toBeEnabled({ timeout: 30_000 });
  await metronomeButton(page).click();
  await expect(baseNote(page)).toHaveText(/transcribed/);
  await expect(baseNote(page)).toContainText("90");
  await expect(baseNote(page)).not.toContainText("marked");
  // The app's unverified mark.
  await expect(baseNote(page).locator(".mark")).toHaveCount(1);
});

test("a transcription whose own document declares no tempo says assumed rather than transcribed - nothing was lifted off anything", async ({
  page,
}) => {
  // The extractor writes no tempo when it read none off the PDF, so many real
  // transcriptions look like this; the 120 is the renderer's fallback.
  await stubScoreApi(
    page,
    transcriptionResponse({
      warnings: [],
      confidence: CLEAN_CONFIDENCE,
      content: METRONOME_MUSICXML_NO_TEMPO,
      format: "musicxml",
    }),
  );
  await page.goto("/#/score/1");
  await expect(playButton(page)).toBeEnabled({ timeout: 30_000 });
  await metronomeButton(page).click();
  await expect(baseNote(page)).toHaveText(/assumed 120 bpm/);
  await expect(baseNote(page)).toContainText("none in the score");
  await expect(baseNote(page)).not.toContainText("transcribed");
  await expect(baseNote(page)).not.toContainText("marked");
});

// ------------------------------------------------------ on the practice page

test("the practice page has a click of its own, pre-filled from the tempo the last session was working towards, and it really clicks there", async ({
  page,
  request,
}) => {
  // Practice history can't be regenerated from the files, so only on the throwaway instance.
  await refuseUnlessThrowaway(request, { because: "this test deletes practice history" });
  const existing = (await (await request.get("/api/practice/sessions?limit=1000")).json()).sessions;
  for (const s of existing) await request.delete(`/api/practice/sessions/${s.id}`);

  const today = localDay();
  const res = await request.post("/api/practice/sessions", {
    data: { activity: "technique", seconds: 900, local_date: today, tempo_bpm: 92, target_tempo_bpm: 104 },
  });
  expect(res.ok(), await res.text()).toBe(true);

  await page.goto("/#/practice");
  const section = page.locator("section.metronome-section");
  await expect(section).toBeVisible();
  // The target tempo, not the one reached.
  await expect(section.locator(".metronome-readout-large")).toHaveText("104");
  await expect(section.locator("input.metronome-bpm")).toHaveValue("104");
  await expect(section.locator(".hint")).toContainText("104");

  await section.locator(".metronome.prominent > button").click();
  const rate = await measuredRate(page, 6);
  expect(rate, `measured ${rate}`).toBeGreaterThan(103);
  expect(rate, `measured ${rate}`).toBeLessThan(105);

  await section.locator("input.metronome-bpm").fill("60");
  await section.locator("input.metronome-bpm").press("Tab");
  await afterSettingChange(page);
  const changed = await measuredRate(page, 6);
  expect(changed, `measured ${changed}`).toBeGreaterThan(59);
  expect(changed, `measured ${changed}`).toBeLessThan(61);

  // Cleanup only; nothing asserts on these rows.
  // out-of-band-ok: teardown
  const leftover = (await (await request.get("/api/practice/sessions?limit=1000")).json()).sessions;
  // out-of-band-ok: teardown
  for (const s of leftover) await request.delete(`/api/practice/sessions/${s.id}`);
});

test("a tempo set up before stepping into gig mode is still set when stepping back out", async ({ page }) => {
  // Gig mode unmounts the toolbar's metronome controls and rebuilds them on the way out.
  await stubMetronomeScore(page);
  await page.goto("/#/score/1");
  await expect(playButton(page)).toBeEnabled({ timeout: 30_000 });
  await metronomeButton(page).click();
  await presetSelect(page).selectOption("35");
  await page.locator('button:has-text("Loop")').click();
  await playButton(page).click();

  // 96 * 0.35 * 2 (6/8 eighths) = 67.2, rounded to 67.
  await expect(readout(page)).toHaveText("67");

  await page.getByRole("button", { name: "Perform", exact: true }).click();
  await expect(page.locator(".gig-hud")).toBeVisible();
  await expect(page.locator(".gig-hud .metronome-indicator")).toHaveText("♩ 67");

  await page.keyboard.press("Escape");
  await expect(page.locator(".toolbar")).toBeVisible();
  await expect(presetSelect(page)).toHaveValue("35");
  await expect(readout(page)).toHaveText("67");

  // The audio agrees too: a reset to 100% would click at 192.
  await afterSettingChange(page);
  const rate = await measuredRate(page, 4, 30_000);
  expect(rate, `measured ${rate}`).toBeGreaterThan(66);
  expect(rate, `measured ${rate}`).toBeLessThan(68);
});

test("a score that prints no tempo at all calls the number assumed and says there was none to read", async ({
  page,
}) => {
  // alphaTab's Score.tempo is 120 when the first bar has none, so an unnumbered
  // score must not read as "marked ♩ = 120".
  await stubMetronomeScoreNoTempo(page);
  await page.goto("/#/score/6");
  await expect(playButton(page)).toBeEnabled({ timeout: 30_000 });
  await metronomeButton(page).click();

  await expect(baseNote(page)).toHaveText(/assumed 120 bpm/);
  await expect(baseNote(page)).not.toContainText("marked");
  await expect(baseNote(page)).not.toContainText("transcribed");
  await expect(baseNote(page)).not.toContainText("♩ =");
  await expect(baseNote(page)).toContainText("none in the score");
  await expect(baseNote(page)).toContainText("120");
  await expect(baseNote(page).locator(".mark")).toHaveCount(1);

  // Two lines, and no toolbar overflow: the toolbar is one non-wrapping row,
  // and only a measurement can see clipping or a third line.
  const lines = await baseNote(page).evaluate((el) => {
    const style = getComputedStyle(el);
    const lineHeight = parseFloat(style.lineHeight) || parseFloat(style.fontSize) * 1.2;
    return Math.round(el.getBoundingClientRect().height / lineHeight);
  });
  expect(lines, "the base note is expected to occupy exactly two lines").toBe(2);
  const toolbar = await page.locator(".toolbar").evaluate((el) => ({
    scrollWidth: el.scrollWidth,
    clientWidth: el.clientWidth,
  }));
  expect(toolbar.scrollWidth, JSON.stringify(toolbar)).toBeLessThanOrEqual(toolbar.clientWidth);

  // The mode option must not say "score tempo" beside a note saying there is none.
  await expect(modeSelect(page).locator("option[value=proportion]")).toHaveText(
    "% of assumed tempo",
  );
  await expect(modeSelect(page)).not.toContainText("% of score tempo");

  // In 4/4 the quarter-note base and the click rate are one number.
  await expect(readout(page)).toHaveText("120");
  await page.locator('button:has-text("Loop")').click();
  await playButton(page).click();
  const rate = await measuredRate(page, 8);
  expect(rate, `measured ${rate}`).toBeGreaterThan(119);
  expect(rate, `measured ${rate}`).toBeLessThan(121);
});

test("a score whose tempo mark sits in a later bar is not told it has none - that would be the same fault with the sign flipped", async ({
  page,
}) => {
  // The fixture marks 88 on bar two (a pickup, say): the renderer still
  // falls back to 120, but the score does declare a tempo.
  await stubMetronomeScoreLateTempo(page);
  await page.goto("/#/score/7");
  await expect(playButton(page)).toBeEnabled({ timeout: 30_000 });
  await metronomeButton(page).click();

  await expect(baseNote(page)).toHaveText(/assumed 120 bpm/);
  await expect(baseNote(page)).toContainText("none at the start");
  await expect(baseNote(page)).not.toContainText("none in the score");
  await expect(baseNote(page)).not.toContainText("marked");
  await expect(baseNote(page).locator(".mark")).toHaveAttribute(
    "aria-label",
    /marks no tempo at its start/,
  );
  await expect(baseNote(page).locator(".mark")).toHaveAttribute(
    "aria-label",
    /was assumed rather than read/,
  );
});

// ------------------------------------------- where the range runs out

test("a percentage the click cannot actually sound says so in plain sight, rather than leaving the readout looking wrong", async ({
  page,
}) => {
  // 15% of 120 is 18, below MIN_METRONOME_BPM, so the click runs at 20.
  await stubMetronomeScoreRepeat(page);
  await page.goto("/#/score/4");
  await expect(playButton(page)).toBeEnabled({ timeout: 30_000 });
  await metronomeButton(page).click();
  await presetSelect(page).selectOption("15");

  await expect(readout(page)).toHaveText("20");
  // Visible text, not a title: a phone on a stand has nothing to hover with.
  await expect(limitNote(page)).toBeVisible();
  await expect(limitNote(page)).toHaveText("at its slowest");

  await presetSelect(page).selectOption("50");
  await expect(readout(page)).toHaveText("60");
  await expect(limitNote(page)).toHaveCount(0);
});

test("the ceiling is reached on an ordinary meter at an ordinary preset, and says so - it is the end of the range a player meets first", async ({
  page,
}) => {
  await stubMetronomeScoreFast(page);
  await page.goto("/#/score/5");
  await expect(playButton(page)).toBeEnabled({ timeout: 30_000 });
  await metronomeButton(page).click();

  // 144 in 6/8 eighths is 288: in range, so no notice yet.
  await expect(readout(page)).toHaveText("288");
  await expect(limitNote(page)).toHaveCount(0);

  await presetSelect(page).selectOption("150");
  // 144 * 1.5 * 2 = 432, held at 400.
  await expect(readout(page)).toHaveText("400");
  await expect(limitNote(page)).toHaveText("at its fastest");

  // The click really runs at 400, not 432.
  await page.locator('button:has-text("Loop")').click();
  await playButton(page).click();
  const rate = await measuredRate(page, 10);
  expect(rate, `measured ${rate}`).toBeGreaterThan(398);
  expect(rate, `measured ${rate}`).toBeLessThan(402);
});

test("the top of the range says so too, and the notice is not styled as an error", async ({ page }) => {
  await page.goto("/#/metronome");
  await bpmInput(page).fill("176");
  await bpmInput(page).press("Tab");
  await subdivisionSelect(page).selectOption("3");
  // 176 in triplets is 528; MAX_METRONOME_BPM holds it at 400.
  await expect(bigReadout(page)).toHaveText("400");
  await expect(limitNote(page)).toHaveText("at its fastest");

  // Not a fault, so not in --danger.
  const danger = await page.evaluate(() =>
    getComputedStyle(document.documentElement).getPropertyValue("--danger").trim(),
  );
  expect(danger, "--danger is expected to exist, or this assertion proves nothing").not.toBe("");
  // Through a probe: the token is hex, computed colours are rgb().
  const dangerRgb = await page.evaluate((hex) => {
    const probe = document.createElement("span");
    probe.style.color = hex;
    document.body.appendChild(probe);
    const value = getComputedStyle(probe).color;
    probe.remove();
    return value;
  }, danger);
  const colour = await limitNote(page).evaluate((el) => getComputedStyle(el).color);
  expect(colour).not.toBe(dangerRgb);

  await subdivisionSelect(page).selectOption("1");
  await expect(bigReadout(page)).toHaveText("176");
  await expect(limitNote(page)).toHaveCount(0);
});

// --------------------- state that has to survive, and state that must not

test("a per-piece tempo does not survive a full reload - a proportion left over from a slow passage is not the next session's default", async ({
  page,
}) => {
  await stubMetronomeScore(page);
  await page.goto("/#/score/1");
  await expect(playButton(page)).toBeEnabled({ timeout: 30_000 });
  await metronomeButton(page).click();
  await presetSelect(page).selectOption("35");
  await expect(readout(page)).toHaveText("67");

  await page.reload();
  await expect(playButton(page)).toBeEnabled({ timeout: 30_000 });
  await metronomeButton(page).click();
  await expect(presetSelect(page)).toHaveValue("100");
  await expect(readout(page)).toHaveText("192");
});

test("a tempo set for one score is still set when a mounted viewer is switched to another", async ({ page }) => {
  await stubMetronomeScore(page);
  await stubMetronomeScoreOther(page);
  await page.goto("/#/score/1");
  await expect(playButton(page)).toBeEnabled({ timeout: 30_000 });
  await metronomeButton(page).click();
  await presetSelect(page).selectOption("50");
  await expect(readout(page)).toHaveText("96");

  await page.evaluate(() => {
    location.hash = "#/score/2";
  });
  await expect(playButton(page)).toBeEnabled({ timeout: 30_000 });
  await expect(presetSelect(page)).toHaveValue("50");
  // Score 2 is 4/4 at 140: the percentage carried over, not the old number.
  await expect(readout(page)).toHaveText("70");
});

test("leaving a page while the click is running really stops it, rather than leaving a scheduler behind", async ({
  page,
}) => {
  await page.goto("/#/metronome");
  await bpmInput(page).fill("300");
  await bpmInput(page).press("Tab");
  await startButton(page).click();
  await oscillatorStarts(page, 4);

  await page.evaluate(() => {
    location.hash = "#/";
  });
  // At 300 a minute a surviving scheduler would click several times in 900ms.
  await page.waitForTimeout(300);
  const afterLeaving = await page.evaluate(() => window.__oscillatorStarts.length);
  await page.waitForTimeout(900);
  expect(await page.evaluate(() => window.__oscillatorStarts.length)).toBe(afterLeaving);

  // Coming back arrives stopped, at the tempo it was left at.
  await page.evaluate(() => {
    location.hash = "#/metronome";
  });
  await expect(bigReadout(page)).toHaveText("300");
  await page.waitForTimeout(500);
  expect(await page.evaluate(() => window.__oscillatorStarts.length)).toBe(afterLeaving);
});

test("on the practice page a tempo set by hand is not thrown away when the pre-fill it started from changes underneath it", async ({
  page,
  request,
}) => {
  // The pre-fill changes whenever the session list reloads (each logged
  // session); it is adopted only while nothing was set by hand.
  await refuseUnlessThrowaway(request, { because: "this test deletes practice history" });
  const clear = async () => {
    const rows = (await (await request.get("/api/practice/sessions?limit=1000")).json()).sessions;
    for (const r of rows) await request.delete(`/api/practice/sessions/${r.id}`);
  };
  await clear();

  // No sessions yet, so no pre-fill.
  await page.goto("/#/practice");
  const section = page.locator("section.metronome-section");
  await expect(section).toBeVisible();
  await expect(section.locator(".metronome-readout-large")).toHaveText("120");

  await section.locator("input.metronome-bpm").fill("58");
  await section.locator("input.metronome-bpm").press("Tab");
  await expect(section.locator(".metronome-readout-large")).toHaveText("58");

  // A session with a tempo, then the sessions reload as logging does.
  const res = await request.post("/api/practice/sessions", {
    data: { activity: "technique", seconds: 600, local_date: localDay(), target_tempo_bpm: 132 },
  });
  expect(res.ok(), await res.text()).toBe(true);
  await page.locator("button.log-other-button").click();
  await expect(section.locator(".hint")).toContainText("132");

  // The hint offers the new number; the control keeps the chosen one.
  await expect(section.locator(".metronome-readout-large")).toHaveText("58");
  await expect(section.locator("input.metronome-bpm")).toHaveValue("58");

  await clear();
});
