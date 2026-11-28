// The metronome engine's rate arithmetic, in Node (only ensureAudioCtx touches
// `window`). The phase tests install a fake AudioContext and use real timers.
import { expect, test } from "@playwright/test";

import { MAX_METRONOME_BPM, MIN_METRONOME_BPM } from "../../src/lib/metronome.js";
import {
  BPM_PRESETS,
  MAX_SUBDIVISION,
  PROPORTION_PRESETS,
  createMetronomeEngine,
  seedBpmForRate,
} from "../../src/lib/metronome-engine.js";

/** An engine that is never enabled (so never asks for an AudioContext), and its reported rates. */
function engine() {
  const reported = [];
  const e = createMetronomeEngine({ onTempo: (r) => reported.push(r) });
  return { e, reported };
}

// ----------------------------------------------- what the rate is made of

test("in fixed-BPM mode the typed number IS the rate, in every meter", () => {
  const { e } = engine();
  e.setMode("bpm");
  e.setBpm(120);
  for (const meter of [
    [4, 4],
    [6, 8],
    [3, 2],
    [12, 16],
  ]) {
    e.setMeter(meter[0], meter[1]);
    expect(e.currentRate(), `in ${meter[0]}/${meter[1]}`).toBe(120);
  }
});

test("a proportion is converted onto the meter's own click unit before it is reported", () => {
  const { e } = engine();
  e.setMode("proportion");
  e.setBaseTempo(96);
  e.setProportion(1);
  e.setMeter(4, 4);
  expect(e.currentRate()).toBe(96);
  e.setMeter(6, 8);
  expect(e.currentRate()).toBe(192);
  e.setMeter(2, 2);
  expect(e.currentRate()).toBe(48);
});

test("the whole widened preset range resolves to a real rate, not just the middle of it", () => {
  const { e } = engine();
  e.setMode("proportion");
  // 200, so even 15% (30) clears MIN_METRONOME_BPM.
  e.setBaseTempo(200);
  e.setMeter(4, 4);
  for (const preset of PROPORTION_PRESETS) {
    e.setProportion(preset / 100);
    expect(e.currentRate(), `${preset}%`).toBe(preset * 2);
  }
  expect(PROPORTION_PRESETS[0]).toBeLessThan(50);
  expect(PROPORTION_PRESETS.at(-1)).toBeGreaterThan(100);
});

test("the bottom of the ladder over an already-slow piece is held at the countable floor, and the rate reported is the floor rather than the wish", () => {
  // 15% of 100 is 15, below MIN_METRONOME_BPM.
  const { e } = engine();
  e.setMode("proportion");
  e.setBaseTempo(100);
  e.setMeter(4, 4);
  e.setProportion(0.15);
  expect(e.currentRate()).toBe(MIN_METRONOME_BPM);
});

test("every absolute preset is inside the range the click can actually be scheduled at", () => {
  const { e } = engine();
  e.setMode("bpm");
  for (const preset of BPM_PRESETS) {
    e.setBpm(preset);
    // Equal: no preset may need clamping.
    expect(e.currentRate(), `${preset} bpm`).toBe(preset);
  }
});

// ------------------------------------------------------- subdivisions

test("a subdivision multiplies the real click rate in both modes", () => {
  const { e } = engine();
  e.setMode("bpm");
  e.setBpm(60);
  e.setSubdivision(2);
  expect(e.currentRate()).toBe(120);
  e.setSubdivision(3);
  expect(e.currentRate()).toBe(180);

  e.setMode("proportion");
  e.setBaseTempo(80);
  e.setProportion(1);
  e.setMeter(4, 4);
  e.setSubdivision(1);
  expect(e.currentRate()).toBe(80);
  e.setSubdivision(4);
  expect(e.currentRate()).toBe(320);
});

test("the clamp lands on the rate actually scheduled, not on a number before the subdivision is applied", () => {
  // 200 bpm in sixteenths is 800 clicks a minute.
  const { e } = engine();
  e.setMode("bpm");
  e.setBpm(200);
  e.setSubdivision(4);
  expect(e.currentRate()).toBe(MAX_METRONOME_BPM);

  // In proportion mode the meter's unit and the subdivision compound.
  e.setMode("proportion");
  e.setBaseTempo(200);
  e.setProportion(1.75);
  e.setMeter(12, 16);
  e.setSubdivision(4);
  expect(e.currentRate()).toBe(MAX_METRONOME_BPM);
});

test("a subdivision outside the offered range is refused rather than applied", () => {
  const { e } = engine();
  e.setMode("bpm");
  e.setBpm(100);
  for (const bad of [0, -1, MAX_SUBDIVISION + 1, Number.NaN, "many", null]) {
    e.setSubdivision(bad);
    expect(e.currentRate(), `after setSubdivision(${String(bad)})`).toBe(100);
  }
});

// ------------------------------------------------------- the pre-fill

test("a pre-filled tempo is a starting point: the last value set is the one that counts, in either direction", () => {
  const { e } = engine();
  e.setMode("bpm");
  e.setBpm(92);
  expect(e.currentRate()).toBe(92);
  e.setBpm(104);
  expect(e.currentRate()).toBe(104);
  e.setBpm(40);
  expect(e.currentRate()).toBe(40);
});

test("an unusable tempo leaves the last usable one in place rather than resolving to nothing", () => {
  const { e } = engine();
  e.setMode("bpm");
  e.setBpm(88);
  for (const bad of [0, -20, Number.NaN, undefined, null, "fast", Infinity]) {
    e.setBpm(bad);
    expect(e.currentRate(), `after setBpm(${String(bad)})`).toBe(88);
  }
  // Usable but out of range is clamped, not ignored.
  e.setBpm(1);
  expect(e.currentRate()).toBe(MIN_METRONOME_BPM);
});

test("a live pulse source's meter overrides the pre-filled one, which is what lets a piece change time signature mid-stream", () => {
  const { e } = engine();
  e.setMode("proportion");
  e.setBaseTempo(96);
  e.setProportion(1);
  e.setMeter(4, 4);
  expect(e.currentRate()).toBe(96);

  let bar = { startTick: 0, endTick: 2880, numerator: 6, denominator: 8 };
  e.setPulseSource(() => ({ tick: 0, bar }));
  expect(e.currentRate()).toBe(192);

  // Read each time, not resolved once.
  bar = { startTick: 2880, endTick: 5760, numerator: 3, denominator: 2 };
  expect(e.currentRate()).toBe(48);

  // A source with nothing yet falls back to the pre-fill.
  e.setPulseSource(() => null);
  expect(e.currentRate()).toBe(96);
});

// -------------------------------------------------- what gets reported

test("nothing is reported before there is a context to report from, and everything after", () => {
  const reported = [];
  const e = createMetronomeEngine({ onTempo: (r) => reported.push(r), ready: false });
  e.setMode("bpm");
  e.setBpm(120);
  // A pre-fill may arrive asynchronously.
  expect(reported).toEqual([]);
  expect(e.currentRate()).toBeNull();

  e.setReady(true);
  expect(reported).toEqual([120]);
  expect(e.currentRate()).toBe(120);
});

test("the reported rate is de-duplicated, so a setting change that does not move the click does not announce one", () => {
  const { e, reported } = engine();
  e.setMode("bpm");
  e.setBpm(120);
  const afterFirst = reported.length;
  e.setBpm(120);
  e.setBpm(120);
  expect(reported.length).toBe(afterFirst);
  e.setBpm(121);
  expect(reported.at(-1)).toBe(121);
});

test("what is reported is what would be scheduled - one rounding, not two", () => {
  // 96 * 0.15 * 2 = 28.8.
  const { e, reported } = engine();
  e.setMode("proportion");
  e.setBaseTempo(96);
  e.setMeter(6, 8);
  e.setProportion(0.15);
  expect(e.currentRate()).toBe(29);
  expect(reported.at(-1)).toBe(29);
});

// ------------------------------------------- when the range runs out

test("the engine says which end of its range the clamp is holding the click at, so an interface can explain a readout that stopped matching its control", () => {
  const { e } = engine();
  e.setMode("proportion");
  e.setBaseTempo(120);
  e.setMeter(4, 4);

  // 15% of 120 is 18 a minute, below the countable floor.
  e.setProportion(0.15);
  expect(e.currentRate()).toBe(MIN_METRONOME_BPM);
  expect(e.currentLimit()).toBe("slowest");

  e.setProportion(0.5);
  expect(e.currentRate()).toBe(60);
  expect(e.currentLimit()).toBeNull();

  e.setMode("bpm");
  e.setBpm(200);
  e.setSubdivision(4);
  expect(e.currentRate()).toBe(MAX_METRONOME_BPM);
  expect(e.currentLimit()).toBe("fastest");
});

test("the limit is reported alongside the rate, including when it changes while the rate does not", () => {
  const reported = [];
  const e = createMetronomeEngine({ onTempo: (rate, limit) => reported.push([rate, limit]) });
  e.setMode("proportion");
  e.setMeter(4, 4);
  // 20% of 100 is exactly the floor, unclamped.
  e.setBaseTempo(100);
  e.setProportion(0.2);
  expect(reported.at(-1)).toEqual([20, null]);

  // 10% clamps to the same 20: same rate, new limit, still reported.
  e.setProportion(0.1);
  expect(reported.at(-1)).toEqual([20, "slowest"]);
});

// --------------------------------- seeding a fixed tempo from a live rate

test("seeding a fixed tempo from the live rate divides by the subdivision, so the box and the readout cannot disagree", () => {
  // 120 in eighths reports 240; seeding the box with 240 would sound 480,
  // clamped to 400.
  const e = createMetronomeEngine({ onTempo: () => {} });
  e.setMode("proportion");
  e.setBaseTempo(120);
  e.setMeter(4, 4);
  e.setSubdivision(2);
  expect(e.currentRate()).toBe(240);

  const seeded = seedBpmForRate(e.currentRate(), 2);
  expect(seeded).toBe(120);
  e.setMode("bpm");
  e.setBpm(seeded);
  expect(e.currentRate()).toBe(240);
  expect(e.currentLimit()).toBeNull();

  // Seeding with the rate itself would hit the ceiling.
  e.setBpm(240);
  expect(e.currentRate()).toBe(MAX_METRONOME_BPM);
  expect(e.currentLimit()).toBe("fastest");
});

test("seeding with no subdivision in force is the identity, and a nonsense subdivision does not corrupt it", () => {
  expect(seedBpmForRate(96)).toBe(96);
  expect(seedBpmForRate(96, 1)).toBe(96);
  for (const bad of [0, -2, Number.NaN, null, undefined, "two"]) {
    expect(seedBpmForRate(96, bad), `subdivision ${String(bad)}`).toBe(96);
  }
  for (const bad of [0, -5, Number.NaN, null, "fast"]) {
    expect(Number.isFinite(seedBpmForRate(bad, 2)), `rate ${String(bad)}`).toBe(true);
  }
  expect(seedBpmForRate(4000, 1)).toBe(MAX_METRONOME_BPM);
  expect(seedBpmForRate(30, 4)).toBe(MIN_METRONOME_BPM);
});

test("the ceiling is reachable from ordinary meters at ordinary presets, not only from extreme settings", () => {
  // A jig or a 12/8 blues above tempo.
  const e = createMetronomeEngine({ onTempo: () => {} });
  e.setMode("proportion");
  const cases = [
    { tempo: 144, meter: [6, 8], preset: 150, asked: 432 },
    { tempo: 120, meter: [6, 8], preset: 175, asked: 420 },
    { tempo: 120, meter: [9, 8], preset: 175, asked: 420 },
    { tempo: 120, meter: [12, 8], preset: 175, asked: 420 },
  ];
  for (const { tempo, meter, preset, asked } of cases) {
    e.setBaseTempo(tempo);
    e.setMeter(meter[0], meter[1]);
    e.setProportion(preset / 100);
    const label = `${preset}% of ${tempo} in ${meter[0]}/${meter[1]}`;
    expect(tempo * (preset / 100) * (meter[1] / 4), label).toBeCloseTo(asked, 5);
    expect(e.currentRate(), label).toBe(MAX_METRONOME_BPM);
    expect(e.currentLimit(), label).toBe("fastest");
  }

  // At 100% the same meters are in range.
  e.setProportion(1);
  for (const { tempo, meter } of cases) {
    e.setBaseTempo(tempo);
    e.setMeter(meter[0], meter[1]);
    expect(e.currentLimit(), `100% of ${tempo} in ${meter[0]}/${meter[1]}`).toBeNull();
  }
});

// ------------------------------------- reaching for a setting while running
// freeRunPhase (used with no pulse source) realigns when clicksPerBar changes (#121).

/** A Web Audio stand-in on `window` for one test: wall-clock time as the
 * audio clock, oscillators and gains that do nothing. */
function installFakeAudio() {
  const startedAt = Date.now();
  class FakeAudioParam {
    setValueAtTime() {}
    linearRampToValueAtTime() {}
    exponentialRampToValueAtTime() {}
  }
  class FakeGainNode {
    constructor() {
      this.gain = new FakeAudioParam();
    }
    connect() {}
  }
  class FakeOscillatorNode {
    constructor(ctx) {
      this.context = ctx;
      this.frequency = { value: 0 };
    }
    connect() {}
    start() {}
    stop() {}
  }
  class FakeAudioContext {
    get currentTime() {
      return (Date.now() - startedAt) / 1000;
    }
    createOscillator() {
      return new FakeOscillatorNode(this);
    }
    createGain() {
      return new FakeGainNode();
    }
    resume() {
      return Promise.resolve();
    }
    close() {
      return Promise.resolve();
    }
  }
  global.window = { AudioContext: FakeAudioContext };
  return () => {
    delete global.window;
  };
}

/** Polls real time until at least `n` onClick calls have landed. */
async function waitForClicks(calls, n, timeoutMs = 4000) {
  const deadline = Date.now() + timeoutMs;
  while (calls.length < n) {
    if (Date.now() > deadline) {
      throw new Error(`timed out waiting for ${n} clicks, got ${calls.length}: ${JSON.stringify(calls)}`);
    }
    await new Promise((r) => setTimeout(r, 5));
  }
}

test("changing the subdivision mid-run puts the very next click on the downbeat, not wherever the free-running counter had reached", async () => {
  const uninstall = installFakeAudio();
  try {
    const calls = [];
    const e = createMetronomeEngine({ onClick: (level, numerator, denominator, phase) => calls.push({ level, phase }) });
    e.setMode("bpm");
    e.setBpm(MAX_METRONOME_BPM); // fastest, so the wait stays short
    e.setMeter(4, 4);
    e.setEnabled(true);

    await waitForClicks(calls, 2);
    // Off the downbeat first, or the reset below would prove nothing.
    expect(calls[1].phase, JSON.stringify(calls)).not.toBe(0);

    e.setSubdivision(2);
    await waitForClicks(calls, 3);
    expect(calls[2].phase, JSON.stringify(calls)).toBe(0);

    e.setEnabled(false);
  } finally {
    uninstall();
  }
});

test("changing the meter mid-run puts the very next click on the downbeat the same way", async () => {
  const uninstall = installFakeAudio();
  try {
    const calls = [];
    const e = createMetronomeEngine({ onClick: (level, numerator, denominator, phase) => calls.push({ level, phase }) });
    e.setMode("bpm");
    e.setBpm(MAX_METRONOME_BPM);
    e.setMeter(4, 4);
    e.setEnabled(true);

    await waitForClicks(calls, 2);
    expect(calls[1].phase, JSON.stringify(calls)).not.toBe(0);

    e.setMeter(6, 8);
    await waitForClicks(calls, 3);
    expect(calls[2].phase, JSON.stringify(calls)).toBe(0);

    e.setEnabled(false);
  } finally {
    uninstall();
  }
});
