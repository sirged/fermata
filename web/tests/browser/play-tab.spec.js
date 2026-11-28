// The Play tab over a stubbed transcription (fixtures/play-score.js); the loop
// is read from the host's data-loop-* attributes.
import { expect, test } from "@playwright/test";

import { playMusicXml, stubPlayScore } from "./fixtures/play-score.js";
import { NINE_WARNINGS } from "./fixtures/transcription-warnings.js";
import { folioTab } from "./support/folio.js";
import { playButton, staffHost as host } from "./support/score.js";

test.use({ viewport: { width: 1180, height: 820 } });

const loopToggle = (page) => page.locator(".player .loop-toggle");
const card = (page) => page.locator(".loop-card");
const speed = (page) => page.locator('select[aria-label="Playback speed"]');

async function openPlay(page, options = {}) {
  await stubPlayScore(page, options);
  await page.goto("/#/score/1/play");
  await expect(playButton(page)).toBeEnabled({ timeout: 30_000 });
  await expect(host(page)).toHaveAttribute("data-score-render-ok", "true");
}

const loopBars = (page) =>
  host(page).evaluate((h) => [h.dataset.loopStartBar ?? null, h.dataset.loopEndBar ?? null]);

// A point on bar `n`'s tablature: the cursor is walked there with the arrow
// keys, and its bar highlight tells where the bar is drawn.
async function barPoint(page, n, along = 0.7) {
  for (let i = 0; i < 60; i++) {
    const at = Number(await host(page).getAttribute("data-cursor-bar"));
    if (at === n - 1) break;
    await page.keyboard.press(at < n - 1 ? "ArrowDown" : "ArrowUp");
  }
  await expect(host(page)).toHaveAttribute("data-cursor-bar", String(n - 1));
  // The renderer moves its highlight on a frame of its own after the cursor
  // has moved, so it is read until it holds still.
  const read = () =>
    page.evaluate((f) => {
      const el = document.querySelector(".staff-render .at-cursor-bar");
      el.scrollIntoView({ block: "center" });
      const r = el.getBoundingClientRect();
      return { x: r.x + r.width / 2, y: r.y + f * r.height };
    }, along);
  let last = await read();
  for (let i = 0; i < 20; i++) {
    await page.waitForTimeout(100);
    const now = await read();
    if (now.x === last.x && now.y === last.y) return now;
    last = now;
  }
  return last;
}

// A tap: a press and a lift with nothing between, and a pause after it so a
// second one is not read as a double click.
async function tap(page, point) {
  await page.mouse.click(point.x, point.y);
  await page.waitForTimeout(600);
}

async function loopBarsByTapping(page, from, to) {
  await tap(page, await barPoint(page, from));
  await tap(page, await barPoint(page, to));
  await expect.poll(() => loopBars(page)).toEqual([String(Math.min(from, to)), String(Math.max(from, to))]);
}

test("the facts strip says the staff's tuning, capo, meter, tempo and bars, and its bars to check open Proof", async ({
  page,
}) => {
  await openPlay(page, { content: playMusicXml({ bars: 24, tempo: 96, capo: 2 }), bars: 24, toCheck: 3 });
  const facts = page.locator(".toolbar .facts");
  await expect(facts.locator(".fact-tuning")).toHaveText("D A D G B E");
  await expect(facts.locator(".fact-capo")).toHaveText("Capo II");
  await expect(facts.locator(".fact-meter")).toHaveText("4/4");
  // transcribed off a page, so marked as not read from print
  await expect(facts.locator(".fact-tempo")).toContainText("= 96");
  await expect(facts.locator(".fact-tempo .mark")).toHaveAttribute("aria-hidden", "true");
  await expect(facts.locator(".fact-tempo .visually-hidden")).toHaveText(/transcribed/);
  await expect(facts.locator(".fact-bars")).toHaveText("24 bars");
  const toCheck = facts.locator(".fact-to-check");
  await expect(toCheck).toHaveText("3 bars to check");
  await toCheck.click();
  await expect(page).toHaveURL(/#\/score\/1\/proof$/);
  await expect(folioTab(page, "proof")).toHaveClass(/\bon\b/);
  // Proof opens on its desk; the staff and its facts are on the whole page.
  await page.getByRole("radio", { name: "Whole page" }).click();
  // where it would only link to itself, it is not said
  await expect(page.locator(".staff-render .toolbar .fact-bars")).toBeVisible();
  await expect(page.locator(".staff-render .fact-to-check")).toHaveCount(0);
});

test("a standard staff with no capo and no bars to check says so, and no more", async ({ page }) => {
  await openPlay(page, {
    content: playMusicXml({ bars: 6, capo: 0, tuning: ["E2", "A2", "D3", "G3", "B3", "E4"], tempo: null }),
    bars: 6,
    toCheck: 0,
  });
  const facts = page.locator(".toolbar .facts");
  await expect(facts.locator(".fact-tuning")).toHaveText("Standard tuning");
  await expect(facts.locator(".fact-capo")).toHaveCount(0);
  await expect(facts.locator(".fact-tempo")).toHaveText("No tempo marked");
  await expect(facts.locator(".fact-to-check")).toHaveCount(0);
  // and with no tempo to multiply, the transport gives the speed alone
  await expect(page.locator(".tempo-readout .readout-big")).toHaveText("100%");
  await expect(page.locator(".tempo-readout .readout-caption")).toHaveText("speed");
});

test("the readout follows the cursor's bar and beat, and − and + step the tempo by 5% of the score's", async ({
  page,
}) => {
  await openPlay(page);
  const readout = page.locator(".player .position");
  await expect(readout).toHaveAttribute("data-bar", "1");
  await expect(readout).toHaveAttribute("data-beat", "1");
  // eighth notes in 4/4: two steps of the cursor make a beat
  await page.keyboard.press("ArrowRight");
  await page.keyboard.press("ArrowRight");
  await expect(readout).toHaveAttribute("data-beat", "2");
  await page.keyboard.press("ArrowDown");
  await expect(readout).toHaveAttribute("data-bar", "2");
  await expect(readout).toHaveAttribute("data-beat", "1");
  await expect(readout.locator(".readout-figures")).toHaveText("2 · 1");

  const tempo = page.locator(".tempo-readout");
  await expect(tempo.locator(".readout-big")).toHaveText("96");
  await expect(tempo.locator(".readout-caption")).toHaveText("bpm · 100%");
  await page.getByRole("button", { name: "Faster" }).click();
  await expect(speed(page)).toHaveValue("1.05");
  await expect(tempo.locator(".readout-big")).toHaveText("101");
  await expect(tempo.locator(".readout-caption")).toHaveText("bpm · 105%");
  await page.getByRole("button", { name: "Slower" }).click();
  await page.getByRole("button", { name: "Slower" }).click();
  await expect(speed(page)).toHaveValue("0.95");
  await expect(tempo.locator(".readout-big")).toHaveText("91");
  // the figure is the preset picker too
  await speed(page).selectOption("0.5");
  await expect(tempo.locator(".readout-big")).toHaveText("48");
});

test("with Loop on, a tap on a bar and a tap on another loop the bars between, with a handle at each end", async ({
  page,
}) => {
  await openPlay(page);
  await loopToggle(page).click();
  await expect(card(page)).toBeVisible();
  await expect(card(page).locator(".loop-bars")).toHaveText("No bars chosen");

  await tap(page, await barPoint(page, 4));
  await expect(card(page).locator(".loop-bars")).toHaveText("From bar 4");
  await expect(page.locator(".loop-pick")).toHaveAttribute("data-bar", "4");
  await tap(page, await barPoint(page, 2));
  await expect.poll(() => loopBars(page)).toEqual(["2", "4"]);
  await expect(card(page).locator(".loop-bars")).toHaveText("Bars 2–4");
  await expect(loopToggle(page).locator(".toggle-sub")).toHaveText("Bars 2–4");
  await expect(page.getByRole("button", { name: "Loop", exact: true })).toHaveAccessibleDescription("Bars 2–4");
  await expect(page.locator(".loop-pick")).toHaveCount(0);
  await expect(page.locator(".loop-handle.start")).toHaveAttribute("data-bar", "2");
  await expect(page.locator(".loop-handle.end")).toHaveAttribute("data-bar", "4");
  // the handles stand at the loop's ends: the start at bar 2's first beat
  const start = await page.locator(".loop-handle.start").boundingBox();
  const end = await page.locator(".loop-handle.end").boundingBox();
  expect(end.x).toBeGreaterThan(start.x);

  // a double click is the renderer's play-from-here, not a tap
  await page.keyboard.press("Backspace");
  const p = await barPoint(page, 3);
  await page.mouse.dblclick(p.x, p.y);
  await expect(playButton(page)).toHaveText(/Pause/, { timeout: 10_000 });
  await page.locator(".player .stop").click();
  await expect(page.locator(".loop-pick")).toHaveCount(0);

  // with Loop off a tap is the renderer's own again
  await loopToggle(page).click();
  await expect(card(page)).toHaveCount(0);
  await expect(page.locator(".loop-handle")).toHaveCount(0);
  await tap(page, await barPoint(page, 5));
  await expect(page.locator(".loop-pick")).toHaveCount(0);
});

test("the card's − and + move each end of the loop by a bar, never past the other, and the handles follow", async ({
  page,
}) => {
  await openPlay(page);
  await loopToggle(page).click();
  await loopBarsByTapping(page, 2, 4);
  // folded, it offers the end alone
  await card(page).getByRole("button", { name: "End one bar later" }).click();
  await expect.poll(() => loopBars(page)).toEqual(["2", "5"]);
  await card(page).getByRole("button", { name: "Open the loop card" }).click();
  await expect(card(page)).toHaveAttribute("data-loop-card", "open");
  await card(page).getByRole("button", { name: "Start one bar earlier" }).click();
  await expect.poll(() => loopBars(page)).toEqual(["1", "5"]);
  await expect(card(page).getByRole("button", { name: "Start one bar earlier" })).toBeDisabled();
  await expect(page.locator(".loop-handle.start")).toHaveAttribute("data-bar", "1");
  await expect(page.locator(".loop-handle.end")).toHaveAttribute("data-bar", "5");
  // the cursor is left where it was, in bar 4, as a nudge from the keyboard
  // leaves it
  await expect(host(page)).toHaveAttribute("data-cursor-bar", "3");
  for (let i = 0; i < 4; i++) await card(page).getByRole("button", { name: "End one bar earlier" }).click();
  await expect.poll(() => loopBars(page)).toEqual(["1", "1"]);
  await expect(card(page).locator(".loop-bars")).toHaveText("Bar 1");
  await expect(card(page).getByRole("button", { name: "End one bar earlier" })).toBeDisabled();
  await expect(card(page).getByRole("button", { name: "Start one bar later" })).toBeDisabled();
  // until the loop no longer holds it: then it goes to the loop's start,
  // where playing it begins
  await expect(host(page)).toHaveAttribute("data-cursor-bar", "0");
});

test("dragging a handle along the staff moves that end of the loop a bar at a time", async ({ page }) => {
  await openPlay(page);
  await loopToggle(page).click();
  await loopBarsByTapping(page, 2, 4);
  const grip = async (which) => {
    const box = await page.locator(`.loop-handle.${which} .handle-grip`).boundingBox();
    return { x: box.x + box.width / 2, y: box.y + box.height / 2 };
  };
  // the end handle, back along its line of music into bar 3, the finger
  // below the staff where it holds the grip
  const bar3 = await barPoint(page, 3, 0.5);
  const end = await grip("end");
  await page.mouse.move(end.x, end.y);
  await page.mouse.down();
  await page.mouse.move(bar3.x, end.y, { steps: 6 });
  await page.mouse.up();
  await expect.poll(() => loopBars(page)).toEqual(["2", "3"]);
  await expect(page.locator(".loop-handle.end")).toHaveAttribute("data-bar", "3");
  // the start handle cannot be dragged past the end
  const bar4 = await barPoint(page, 4, 0.5);
  const start = await grip("start");
  await page.mouse.move(start.x, start.y);
  await page.mouse.down();
  await page.mouse.move(bar4.x, start.y, { steps: 6 });
  await page.mouse.up();
  await expect.poll(() => loopBars(page)).toEqual(["3", "3"]);
});

// Every oscillator started (the count-in's clicks) and every silent source
// stopped (the count-in's hand-over), with the audio-clock time each is for.
async function watchAudio(page) {
  await page.addInitScript(() => {
    window.__oscillatorStarts = [];
    window.__handOvers = [];
    const start = OscillatorNode.prototype.start;
    OscillatorNode.prototype.start = function (when, ...rest) {
      window.__oscillatorStarts.push({ when: when ?? 0, frequency: this.frequency.value });
      return start.call(this, when, ...rest);
    };
    const stop = ConstantSourceNode.prototype.stop;
    ConstantSourceNode.prototype.stop = function (when, ...rest) {
      window.__handOvers.push({ when: when ?? 0, now: this.context.currentTime });
      return stop.call(this, when, ...rest);
    };
  });
}

// The clicks started so far, and the hand-overs scheduled.
const clicksSoFar = (page) => page.evaluate(() => window.__oscillatorStarts);
const handOvers = (page) => page.evaluate(() => window.__handOvers);

// The cursor walked to bar `n` (from 1) with the arrow keys.
async function cursorTo(page, n) {
  for (let i = 0; i < 60; i++) {
    const at = Number(await host(page).getAttribute("data-cursor-bar"));
    if (at === n - 1) break;
    await page.keyboard.press(at < n - 1 ? "ArrowDown" : "ArrowUp");
  }
  await expect(host(page)).toHaveAttribute("data-cursor-bar", String(n - 1));
}

test("a count-in of one bar or two is clicked by the page and hands over to the player on the audio clock", async ({
  page,
}) => {
  await watchAudio(page);
  // 3/4 at 200: a beat of the count-in is 0.3s
  await openPlay(page, { content: playMusicXml({ bars: 6, tempo: 200, beats: 3 }), bars: 6 });

  // A start with no count-in times how long the player takes to sound.
  await playButton(page).click();
  await expect(host(page)).toHaveAttribute("data-player-startup-last", /\d/, { timeout: 10_000 });
  await page.locator(".player .stop").click();
  await expect(playButton(page)).toHaveText(/Play/);
  expect(await clicksSoFar(page)).toHaveLength(0);

  await loopToggle(page).click();
  await card(page).getByRole("button", { name: "Open the loop card" }).click();
  for (const [bars, beats] of [
    [1, 3],
    [2, 6],
  ]) {
    await card(page).locator(`.count-in-length [data-value='${bars}']`).click();
    await expect(page.locator(".player .count-in-toggle")).toHaveClass(/\bon\b/);
    await expect(page.getByRole("button", { name: "Count-in", exact: true })).toHaveAccessibleDescription(
      bars === 1 ? "1 bar" : "2 bars",
    );
    const before = (await clicksSoFar(page)).length;
    const handedBefore = (await handOvers(page)).length;
    await playButton(page).click();
    await expect(playButton(page)).toHaveText(/Pause/);
    // every beat of the count-in is the page's own click, the first of each
    // bar accented, at the bar's tempo
    await expect.poll(async () => (await clicksSoFar(page)).length).toBe(before + beats);
    const clicks = (await clicksSoFar(page)).slice(before);
    for (let i = 1; i < beats; i++) {
      expect((clicks[i].when - clicks[i - 1].when) * 1000).toBeCloseTo(300, 0);
      expect(clicks[i].frequency > clicks[1].frequency).toBe(i % 3 === 0);
    }
    expect(clicks[0].frequency).toBeGreaterThan(clicks[1].frequency);
    // The player is started by a silent source ending on the audio clock, a
    // beat after the last click less the player's start-up, as timed so far.
    await expect.poll(async () => (await handOvers(page)).length).toBe(handedBefore + 1);
    const handOver = (await handOvers(page)).at(-1);
    const lead = Number(await page.locator(".staff-render .wrap").getAttribute("data-count-in-lead"));
    expect(lead).toBeGreaterThan(0);
    expect(lead).toBeLessThan(250);
    expect(lead).toBeCloseTo(Number(await host(page).getAttribute("data-player-startup-ms")), -1);
    expect(handOver.when).toBeCloseTo(clicks[0].when + beats * 0.3 - lead / 1000, 3);
    expect(handOver.when).toBeGreaterThan(handOver.now);
    // and the music, with no bar of the player's own first: its start is
    // timed as a plain start-up, not a bar longer
    await expect(host(page)).toHaveAttribute("data-playing-bar", "2", { timeout: 15_000 });
    expect(Number(await host(page).getAttribute("data-player-startup-last"))).toBeLessThan(250);
    expect(await clicksSoFar(page)).toHaveLength(before + beats);
    await page.locator(".player .stop").click();
    await expect(playButton(page)).toHaveText(/Play/);
  }

  // Pause during the count-in calls the whole start off.
  const before = (await clicksSoFar(page)).length;
  await playButton(page).click();
  await expect.poll(async () => (await clicksSoFar(page)).length).toBe(before + 6);
  await playButton(page).click();
  await expect(playButton(page)).toHaveText(/Play/);
  await page.waitForTimeout(2500);
  await expect(playButton(page)).toHaveText(/Play/);
});

test("a two-bar count-in whose audio is held suspended still starts the player, by a timer behind it", async ({
  page,
}) => {
  // The browser refuses the count-in's audio: its clock never runs, so the
  // silent source that hands over never ends.
  await page.addInitScript(() => {
    const start = ConstantSourceNode.prototype.start;
    ConstantSourceNode.prototype.start = function (...rest) {
      this.context.suspend();
      this.context.resume = () => Promise.reject(new Error("refused"));
      window.__heldSuspended = true;
      return start.apply(this, rest);
    };
  });
  await openPlay(page, { content: playMusicXml({ bars: 6, tempo: 200, beats: 3 }), bars: 6 });
  await loopToggle(page).click();
  await card(page).getByRole("button", { name: "Open the loop card" }).click();
  await card(page).locator(".count-in-length [data-value='2']").click();
  await playButton(page).click();
  await expect.poll(() => page.evaluate(() => window.__heldSuspended === true)).toBe(true);
  await expect(playButton(page)).toHaveText(/Pause/);
  // the player starts all the same, and plays on into the music
  await expect(host(page)).toHaveAttribute("data-playing-bar", "2", { timeout: 15_000 });
  await page.locator(".player .stop").click();
  await expect(playButton(page)).toHaveText(/Play/);
});

test("on a phone held sideways, Loop on leaves the staff clear to tap, and the card opens from the transport", async ({
  page,
}) => {
  await page.setViewportSize({ width: 844, height: 390 });
  await openPlay(page);
  await loopToggle(page).click();
  // nothing floats over the staff: the strip is not drawn on a screen this short
  const covered = () =>
    page.evaluate(() => {
      const staff = document.querySelector(".staff-render .score-scroll").getBoundingClientRect();
      let over = 0;
      for (const el of document.querySelectorAll(".dock-cards > *, .dock-cards .metronome-controls")) {
        const r = el.getBoundingClientRect();
        if (!r.width || !r.height) continue;
        over = Math.max(over, Math.min(staff.bottom, r.bottom) - Math.max(staff.top, r.top));
      }
      return { over, staff: staff.height };
    });
  expect((await covered()).over).toBeLessThanOrEqual(0);
  // so a tap on a bar and another loops them, and Loop says which
  await loopBarsByTapping(page, 1, 2);
  expect((await covered()).over).toBeLessThanOrEqual(0);
  await expect(loopToggle(page).locator(".toggle-sub")).toBeVisible();
  await expect(page.getByRole("button", { name: "Loop", exact: true })).toHaveAccessibleDescription("Bars 1–2");
  // the card, the count-in and the ladder are a press away
  const settings = page.getByRole("button", { name: "Loop settings" });
  await expect(settings).toHaveAttribute("aria-expanded", "false");
  await settings.click();
  await expect(card(page)).toHaveAttribute("data-loop-card", "open");
  await expect(card(page).locator(".loop-bars")).toHaveText("Bars 1–2");
  await card(page).getByRole("button", { name: "Fold the loop card" }).click();
  await expect(card(page)).toBeHidden();
  expect((await covered()).over).toBeLessThanOrEqual(0);
});

test("a count-in clicks the meter and tempo of the bar the music starts in, a change at that bar's start too", async ({
  page,
}) => {
  await watchAudio(page);
  // 4/4 at 120, then from bar 3, 3/4 at 90
  await openPlay(page, {
    content: playMusicXml({ bars: 6, tempo: 120, change: { at: 3, beats: 3, beatType: 4, tempo: 90 } }),
    bars: 6,
  });
  await loopToggle(page).click();
  await card(page).getByRole("button", { name: "Open the loop card" }).click();

  for (const [bar, bars, beats, gapMs] of [
    // the bar the change is written at: its own 3/4 at 90, for one bar or two
    [3, 1, 3, 666.7],
    [3, 2, 6, 666.7],
    // the bar before it: 4/4 at 120
    [2, 1, 4, 500],
  ]) {
    await cursorTo(page, bar);
    await card(page).locator(`.count-in-length [data-value='${bars}']`).click();
    const before = (await clicksSoFar(page)).length;
    const handedBefore = (await handOvers(page)).length;
    await playButton(page).click();
    await expect.poll(async () => (await clicksSoFar(page)).length).toBe(before + beats);
    const clicks = (await clicksSoFar(page)).slice(before);
    for (let i = 1; i < beats; i++) expect((clicks[i].when - clicks[i - 1].when) * 1000).toBeCloseTo(gapMs, 0);
    // the music is due on the beat after the last click
    await expect.poll(async () => (await handOvers(page)).length).toBe(handedBefore + 1);
    const handOver = (await handOvers(page)).at(-1);
    const lead = Number(await page.locator(".staff-render .wrap").getAttribute("data-count-in-lead"));
    expect(handOver.when).toBeCloseTo(clicks.at(-1).when + gapMs / 1000 - lead / 1000, 3);
    // and comes in at once: no bar of the player's own, at any tempo, first
    await expect(page.locator(".player .position")).toHaveAttribute("data-beat", "2", { timeout: 10_000 });
    expect(Number(await host(page).getAttribute("data-player-startup-last"))).toBeLessThan(250);
    await expect(page.locator(".player .position")).toHaveAttribute("data-bar", String(bar));
    await page.locator(".player .stop").click();
    await expect(playButton(page)).toHaveText(/Play/);
  }
});

test("a double click's play from here during the count-in is not paused when the count-in ends", async ({ page }) => {
  await watchAudio(page);
  // 4/4 at 60: the count-in's bar is four seconds
  await openPlay(page, { content: playMusicXml({ bars: 6, tempo: 60 }), bars: 6 });
  const point = await barPoint(page, 3);
  await page.keyboard.press("c");
  await expect(page.locator(".player .count-in-toggle")).toHaveClass(/\bon\b/);
  await playButton(page).click();
  await expect.poll(async () => (await clicksSoFar(page)).length).toBe(4);
  await page.mouse.dblclick(point.x, point.y);
  await expect(playButton(page)).toHaveText(/Pause/);
  // past where the count-in would have handed over: still playing, on into
  // the next bar
  await page.waitForTimeout(4500);
  await expect(playButton(page)).toHaveText(/Pause/);
  await expect
    .poll(async () => Number(await page.locator(".player .position").getAttribute("data-bar")))
    .toBeGreaterThanOrEqual(4);
  await expect(playButton(page)).toHaveText(/Pause/);
  await page.locator(".player .stop").click();
});

test("from the keyboard alone, the loop card starts a loop at the readout's bar and moves its ends", async ({
  page,
}) => {
  await openPlay(page);
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("ArrowDown");
  await expect(page.locator(".player .position")).toHaveAttribute("data-bar", "3");
  await page.keyboard.press("l");
  await expect(card(page)).toBeVisible();
  const focusedText = () => page.evaluate(() => document.activeElement?.textContent?.trim() ?? "");
  const focusedName = () => page.evaluate(() => document.activeElement?.getAttribute("aria-label") ?? "");
  // Tab on to it, as a keyboard does
  for (let i = 0; i < 80 && (await focusedText()) !== "Loop this bar"; i++) await page.keyboard.press("Tab");
  expect(await focusedText()).toBe("Loop this bar");
  await page.keyboard.press("Enter");
  await expect.poll(() => loopBars(page)).toEqual(["3", "3"]);
  await expect(card(page).locator(".loop-bars")).toHaveText("Bar 3");
  for (let i = 0; i < 80 && (await focusedName()) !== "End one bar later"; i++) await page.keyboard.press("Tab");
  expect(await focusedName()).toBe("End one bar later");
  await page.keyboard.press("Enter");
  await expect.poll(() => loopBars(page)).toEqual(["3", "4"]);
  // and the open card names the keys that move the end a beat
  for (let i = 0; i < 80 && (await focusedName()) !== "Open the loop card"; i++) await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");
  await expect(card(page)).toHaveAttribute("data-loop-card", "open");
  await expect(card(page).locator(".loop-hint kbd")).toHaveText("Shift →");
});

test("moving one end of a loop that ends inside a bar leaves that end where it was", async ({ page }) => {
  await openPlay(page);
  await page.keyboard.press("ArrowDown");
  await expect(host(page)).toHaveAttribute("data-cursor-bar", "1");
  // bar 2 and a beat of bar 3, from the keyboard
  await page.keyboard.press("Shift+ArrowRight");
  await expect.poll(() => loopBars(page)).toEqual(["2", "3"]);
  const endTick = await host(page).getAttribute("data-loop-end-tick");
  await loopToggle(page).click();
  await card(page).getByRole("button", { name: "Open the loop card" }).click();
  await card(page).getByRole("button", { name: "Start one bar earlier" }).click();
  await expect.poll(() => loopBars(page)).toEqual(["1", "3"]);
  await expect(host(page)).toHaveAttribute("data-loop-end-tick", endTick);
  await expect(host(page)).toHaveAttribute("data-loop-start-tick", "0");
  // and the end taken to a barline leaves the start
  await card(page).getByRole("button", { name: "End one bar later" }).click();
  await expect.poll(() => loopBars(page)).toEqual(["1", "4"]);
  await expect(host(page)).toHaveAttribute("data-loop-start-tick", "0");
  expect(Number(await host(page).getAttribute("data-loop-end-tick"))).toBe(4 * 3840 - 1);
});

test("the tempo ladder steps up after the passes each step asks for, and says how far it has climbed", async ({
  page,
}) => {
  // 4/4 at 240: a bar is a second at full speed
  await openPlay(page, { content: playMusicXml({ bars: 4, tempo: 240 }), bars: 4 });
  await loopToggle(page).click();
  await loopBarsByTapping(page, 1, 2);
  await card(page).getByRole("button", { name: "End one bar earlier" }).click();
  await expect.poll(() => loopBars(page)).toEqual(["1", "1"]);
  await card(page).getByRole("button", { name: "Open the loop card" }).click();
  await card(page).locator(".ladder-toggle [data-value='on']").click();
  const fields = card(page).locator(".ladder-controls input");
  for (const [i, value] of [
    [0, "50"],
    [1, "60"],
    [3, "2"],
  ]) {
    await fields.nth(i).fill(value);
    await fields.nth(i).blur();
  }
  await expect(card(page).locator(".rung")).toHaveCount(3);
  // the whole card is in view over a tablet's staff, nothing scrolled away
  expect(await card(page).evaluate((el) => el.scrollHeight - el.clientHeight)).toBeLessThanOrEqual(1);
  await expect(speed(page)).toHaveValue("0.5");
  await expect(page.locator(".tempo-readout .readout-big")).toHaveText("120");
  const progress = card(page).locator(".ladder-progress .ladder-step");
  await expect(progress).toHaveText("Step 1 of 3 · pass 1 of 2");

  await playButton(page).click();
  await expect(progress).toHaveText("Step 1 of 3 · pass 2 of 2", { timeout: 10_000 });
  await expect(speed(page)).toHaveValue("0.5");
  await expect(progress).toHaveText("Step 2 of 3 · pass 1 of 2", { timeout: 10_000 });
  await expect(speed(page)).toHaveValue("0.55");
  await expect(card(page).locator(".rung").nth(1)).toHaveAttribute("aria-current", "step");
  await expect(progress).toHaveText("Step 3 of 3 · at the target", { timeout: 15_000 });
  await expect(speed(page)).toHaveValue("0.6");
  await expect(card(page).locator(".ladder-played")).toHaveText(/^\d+ passes so far$/);

  // a speed chosen by hand takes the tempo over
  await page.getByRole("button", { name: "Faster" }).click();
  await expect(card(page).locator(".ladder-toggle [data-value='off']")).toHaveAttribute("aria-checked", "true");
  await page.locator(".player .stop").click();
});

test("the arrow keys on the Tab / Notation / Both switch change the staff, not the cursor", async ({ page }) => {
  await page.goto("/#/demo");
  await expect(playButton(page)).toBeEnabled({ timeout: 30_000 });
  const both = page.locator(".toolbar .seg button", { hasText: "Both" });
  await expect(both).toHaveAttribute("aria-checked", "true");
  await both.focus();
  // Both is the last of the three, so the choice wraps round to the first
  await page.keyboard.press("ArrowRight");
  await expect(page.locator(".at-host")).toHaveAttribute("data-score-profile", "score");
  await expect(page.locator(".toolbar .seg button", { hasText: "Notation" })).toHaveAttribute("aria-checked", "true");
  await expect(page.locator(".at-host")).toHaveAttribute("data-cursor-bar", "0");
  expect(Number(await page.locator(".at-host").getAttribute("data-cursor-tick"))).toBeLessThanOrEqual(1);

  // A press with the mouse chooses without taking the focus, so the arrow
  // keys go on moving the cursor.
  await page.evaluate(() => document.activeElement?.blur());
  await page.locator(".toolbar .seg button", { hasText: "Both" }).click();
  expect(await page.evaluate(() => document.activeElement?.getAttribute("role") ?? null)).not.toBe("radio");
  await expect(page.locator(".at-host")).toHaveAttribute("data-score-profile", "scoretab");
  await page.keyboard.press("ArrowRight");
  await expect.poll(async () => Number(await page.locator(".at-host").getAttribute("data-cursor-tick"))).toBeGreaterThan(1);
  await expect(page.locator(".at-host")).toHaveAttribute("data-score-profile", "scoretab");
});

test("the transcription's notes wait behind one button, on Play and on Proof's whole page", async ({ page }) => {
  await openPlay(page, { warnings: NINE_WARNINGS });
  const notes = ":is(.warnings, .provenance, .instrument-row, .disclosures):visible";
  await expect(page.locator(notes)).toHaveCount(0);
  // The staff starts right under the tools row.
  const gap = await page.evaluate(
    () =>
      document.querySelector(".staff-render").getBoundingClientRect().top -
      document.querySelector(".compare > .toolbar").getBoundingClientRect().bottom,
  );
  expect(gap).toBeLessThan(24);

  await page.getByRole("button", { name: "Notes and warnings" }).click();
  const sheet = page.getByRole("dialog", { name: "Notes and warnings" });
  await expect(sheet.locator(".warnings-detail")).toBeVisible();
  await expect(sheet.locator(".instrument-row")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(sheet).toBeHidden();

  await folioTab(page, "proof").click();
  await page.getByRole("radio", { name: "Whole page" }).click();
  await expect(page.locator(".panes.side")).toBeVisible();
  await expect(page.locator(notes)).toHaveCount(0);
  await page.getByRole("button", { name: "Notes and warnings" }).click();
  await expect(sheet.locator(".warnings")).toBeVisible();
});

// A compact window (Material 3: under 600 wide or 480 tall) shows the staff and
// transport alone, the rest in one sheet behind More.
for (const [width, height] of [
  [390, 844],
  [568, 320],
]) {
  test(`at ${width}×${height} Play is the staff, with the rest behind More`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    await openPlay(page, { warnings: NINE_WARNINGS });
    await expect(page.locator(".staff-render .score-scroll")).toBeInViewport();
    await expect(page.locator(":is(.warnings, .facts, .disclosures, .toolbar):visible")).toHaveCount(0);
    await expect(playButton(page)).toBeInViewport();

    await page.getByRole("button", { name: /^More/ }).click();
    const sheet = page.getByRole("dialog", { name: "Staff options and notes" });
    await expect(sheet.locator(".warnings")).toBeVisible();
    await expect(sheet.locator(".facts")).toBeAttached();
    await page.keyboard.press("Escape");
    await expect(sheet).toBeHidden();
  });
}
