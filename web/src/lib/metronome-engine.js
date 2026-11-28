// The metronome: a Web Audio click on its own clock, independent of the notes'
// playback speed (alphaTab's metronome can't run at a different tempo).
// Uses the lookahead pattern: setTimeout per click would drift under render load.

import {
  DEFAULT_METRONOME_BPM,
  MAX_METRONOME_BPM,
  MIN_METRONOME_BPM,
  clampBpm,
  clickLevel,
  clickPhaseInBar,
  metronomePattern,
  rawClickRate,
  secondsPerClick,
} from "./metronome.js";

export const METRONOME_LOOKAHEAD_MS = 25;
export const METRONOME_SCHEDULE_AHEAD_S = 0.12;
export const METRONOME_CLICK_SECONDS = 0.05;
// Downbeat, beat (a group start inside a compound bar) and tick. The beat tier
// stays under 1200 Hz, the browser specs' downbeat threshold. Gains sum to 0.95
// so an overlapping tail can't clip.
export const METRONOME_ACCENT_HZ = 1500;
export const METRONOME_BEAT_HZ = 1180;
export const METRONOME_TICK_HZ = 950;
export const METRONOME_ACCENT_GAIN = 0.6;
export const METRONOME_TICK_GAIN = 0.35;

/** The most a subdivision splits one notated click into; past four it's a buzz. */
export const MAX_SUBDIVISION = 4;

/** A metronome. `onTempo(rate, limit)`: `limit` is "slowest", "fastest" or null.
 * `onClick` fires only for clicks really scheduled. `ready: false` holds
 * onTempo until setReady(true). */
export function createMetronomeEngine({ onTempo = () => {}, onClick = () => {}, ready = true } = {}) {
  let enabled = false;
  // The transport gate, separate from `enabled`; true so a caller with no
  // transport clicks as soon as it is enabled.
  let running = true;
  let mode = "proportion";
  let proportion = 1;
  let bpm = DEFAULT_METRONOME_BPM;
  let subdivision = 1;
  let accentEnabled = true;
  // The quarter-note tempo a proportion is of; null until supplied, when
  // effectiveClickRate uses FALLBACK_SCORE_TEMPO (the renderer's own fallback).
  let baseTempo = null;
  // The meter to click when no pulse source supplies one.
  let meterNumerator = 4;
  let meterDenominator = 4;
  let hasContext = !!ready;

  // Optional `() => ({tick, bar})` on the playhead's timeline (metronome.js's bar
  // shape); without one, meter and phase come from the settings.
  let pulseSource = null;

  let audioCtx = null;
  let timer = null;
  let nextClickTime = 0;
  let lastReportedRate = null;
  let lastReportedLimit = null;
  // Scheduled oscillators not yet finished, so stop() can cut off up to
  // METRONOME_SCHEDULE_AHEAD_S of queued clicks.
  let pendingOscillators = [];
  // The phase counter, used only with no pulse source, when the click is the
  // only timeline. Reset by start() so a run begins on a downbeat.
  let freeRunPhase = 0;

  /** The live music context, or null when nothing supplies one. */
  function context() {
    if (!pulseSource) return null;
    const live = pulseSource();
    if (!live) return null;
    return live;
  }

  /** One click's meter, rate, slot and sound from a single reading of the context,
   * so a moving context can't give parts that disagree. */
  function resolve(live) {
    const bar = live?.bar ?? null;
    const numerator = bar?.numerator ?? meterNumerator;
    const denominator = bar?.denominator ?? meterDenominator;
    const pattern = metronomePattern(numerator, denominator);
    const clicksPerBar = pattern.clicksPerBar * subdivision;
    // Subdivision goes into the rate's inputs so the clamp still applies to
    // the rate actually scheduled.
    const raw =
      mode === "bpm"
        ? rawClickRate({ mode: "bpm", bpm: bpm * subdivision })
        : rawClickRate({
            mode: "proportion",
            proportion,
            scoreTempo: baseTempo,
            unit: denominator * subdivision,
          });
    const rate = clampBpm(raw);
    // Which end of the countable range the clamp holds the rate at, or null,
    // whenever the clamp is load-bearing (see rawClickRate in metronome.js).
    const limit = raw < MIN_METRONOME_BPM ? "slowest" : raw > MAX_METRONOME_BPM ? "fastest" : null;
    // Keyed on a source existing, not on its bar: a null bar gives the downbeat,
    // not the counter.
    const phase = pulseSource
      ? clickPhaseInBar(live?.tick ?? 0, bar, clicksPerBar)
      : ((freeRunPhase % clicksPerBar) + clicksPerBar) % clicksPerBar;
    return {
      numerator,
      denominator,
      clicksPerBar,
      phase,
      limit,
      // setAccent(false) flattens both upper tiers, so every click is identical.
      level: accentEnabled ? clickLevel(phase, clicksPerBar, pattern.accentEvery, subdivision) : "tick",
      // Rounded once here; the scheduler and the readout both use this number,
      // so the display can't show 121 while clicking 120.6.
      rate: Math.round(rate),
    };
  }

  function report(live) {
    if (!hasContext) return;
    const { rate, limit } = resolve(live ?? context());
    // De-duplicated on both: the limit can change while the rate doesn't (19.9
    // and 15 both clamp to 20).
    if (rate === lastReportedRate && limit === lastReportedLimit) return;
    lastReportedRate = rate;
    lastReportedLimit = limit;
    onTempo(rate, limit);
  }

  function shouldRun() {
    return enabled && running;
  }

  // onClick fires from inside the call that creates and starts the oscillator,
  // so a click is never reported without a real audio node behind it.
  function scheduleClick(time, level, numerator, denominator, phase) {
    const ctx = audioCtx;
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.frequency.value =
      level === "downbeat" ? METRONOME_ACCENT_HZ : level === "beat" ? METRONOME_BEAT_HZ : METRONOME_TICK_HZ;
    osc.connect(gain);
    gain.connect(ctx.destination);
    // The beat tier differs by pitch alone (see the headroom comment above).
    const peak = level === "downbeat" ? METRONOME_ACCENT_GAIN : METRONOME_TICK_GAIN;
    // Near-instant attack so the click reads as a transient, then an
    // exponential decay; a linear ramp to silence sounds cut off.
    gain.gain.setValueAtTime(0, time);
    gain.gain.linearRampToValueAtTime(peak, time + 0.001);
    gain.gain.exponentialRampToValueAtTime(0.0001, time + METRONOME_CLICK_SECONDS);
    // Before start(): the test suite hooks start() and needs this click
    // already announced when its hook runs.
    onClick(level, numerator, denominator, phase);
    osc.start(time);
    osc.stop(time + METRONOME_CLICK_SECONDS + 0.02);
    pendingOscillators.push(osc);
    osc.onended = () => {
      const i = pendingOscillators.indexOf(osc);
      if (i !== -1) pendingOscillators.splice(i, 1);
    };
  }

  function tick() {
    if (!audioCtx) return;
    // After a stall longer than the lookahead, resume from now rather than
    // firing every missed click in a burst.
    if (nextClickTime < audioCtx.currentTime) {
      nextClickTime = audioCtx.currentTime + METRONOME_LOOKAHEAD_MS / 1000;
    }
    while (nextClickTime < audioCtx.currentTime + METRONOME_SCHEDULE_AHEAD_S) {
      // The source reads the playhead now, not when this click sounds, so a click
      // near a boundary can land one slot early; it never accumulates.
      const click = resolve(context());
      scheduleClick(nextClickTime, click.level, click.numerator, click.denominator, click.phase);
      freeRunPhase += 1;
      nextClickTime += secondsPerClick(click.rate);
    }
    // The meter, and so the rate, can change at a bar boundary with no other
    // trigger; report() de-duplicates the rest of the time.
    report();
  }

  function ensureAudioCtx() {
    if (audioCtx) return audioCtx;
    try {
      audioCtx = new (window.AudioContext || window.webkitAudioContext)();
    } catch (e) {
      // Safari and iOS cap live AudioContexts. Swallowed: prime() runs inside
      // the Play gesture, and a throw would stop playback too.
      console.warn("metronome: could not create an AudioContext - the click will stay silent.", e);
      audioCtx = null;
    }
    return audioCtx;
  }

  function start() {
    if (timer) return;
    const ctx = ensureAudioCtx();
    if (!ctx) return;
    nextClickTime = ctx.currentTime + 0.05;
    freeRunPhase = 0;
    timer = setInterval(tick, METRONOME_LOOKAHEAD_MS);
  }

  function stop() {
    if (timer) {
      clearInterval(timer);
      timer = null;
    }
    const ctx = audioCtx;
    if (ctx) {
      const now = ctx.currentTime;
      for (const osc of pendingOscillators.splice(0)) {
        try {
          osc.stop(now);
        } catch {
          // already stopped/ended between the splice and this call
        }
      }
    }
  }

  function sync() {
    if (shouldRun()) start();
    else stop();
  }

  return {
    /** Create and resume the AudioContext inside a user gesture (autoplay
     * policy). Skipped while the click is off. */
    prime() {
      if (!enabled) return;
      ensureAudioCtx()?.resume().catch(() => {});
    },
    /** Whether the click is on. Doesn't prime: a caller without a transport
     * calls prime() right after, in the same handler. */
    setEnabled(v) {
      enabled = !!v;
      sync();
    },
    /** The transport gate; the score viewer holds it false through a count-in. */
    setRunning(v) {
      running = !!v;
      sync();
    },
    /** "proportion" clicks setProportion() of setBaseTempo() in the live meter's
     * click unit; "bpm" clicks the typed number in every meter, as a dial does. */
    setMode(next) {
      mode = next === "bpm" ? "bpm" : "proportion";
      report();
    },
    setProportion(next) {
      const v = Number(next);
      if (!Number.isFinite(v) || v <= 0) return;
      proportion = v;
      report();
    },
    setBpm(next) {
      const v = Number(next);
      if (!Number.isFinite(v) || v <= 0) return;
      bpm = v;
      report();
    },
    /** Clicks per notated click (2: eighths against a quarter beat). With no
     * pulse source the counter realigns to the downbeat. */
    setSubdivision(next) {
      const v = Math.round(Number(next));
      if (!Number.isInteger(v) || v < 1 || v > MAX_SUBDIVISION) return;
      subdivision = v;
      if (!pulseSource) freeRunPhase = 0;
      report();
    },
    /** Whether the first click of each bar is accented. */
    setAccent(v) {
      accentEnabled = !!v;
    },
    /** The meter to click with no pulse source; realigns the counter as
     * setSubdivision does. */
    setMeter(numerator, denominator) {
      const n = Math.round(Number(numerator));
      const d = Math.round(Number(denominator));
      if (Number.isInteger(n) && n > 0) meterNumerator = n;
      if (Number.isInteger(d) && d > 0) meterDenominator = d;
      if (!pulseSource) freeRunPhase = 0;
      report();
    },
    /** The quarter-note tempo a proportion is taken of. */
    setBaseTempo(next) {
      const v = Number(next);
      if (!Number.isFinite(v) || v <= 0) return;
      baseTempo = v;
      if (mode === "proportion") report();
    },
    /** Whether there is a real context to report a rate from (see `ready`).
     * Forces the next report through even if it matches a stale one. */
    setReady(v) {
      hasContext = !!v;
      lastReportedRate = null;
      lastReportedLimit = null;
      report();
    },
    /** Install (or clear, with null) the live playhead (see pulseSource). */
    setPulseSource(fn) {
      pulseSource = typeof fn === "function" ? fn : null;
    },
    /** The click rate now, clicks per minute, as onTempo reports it; null
     * before there is a context. */
    currentRate() {
      if (!hasContext) return null;
      return resolve(context()).rate;
    },
    /** "slowest" or "fastest" when the clamp decides the rate, else null. */
    currentLimit() {
      if (!hasContext) return null;
      return resolve(context()).limit;
    },
    destroy() {
      stop();
      pulseSource = null;
      if (audioCtx) {
        audioCtx.close().catch(() => {});
        audioCtx = null;
      }
    },
  };
}

/** The fixed-BPM box value that keeps the click at `rate`: the box holds the rate
 * per notated click, which the engine multiplies by the subdivision. Clamped. */
export function seedBpmForRate(rate, subdivision = 1) {
  const r = Number(rate);
  const d = Number(subdivision);
  if (!Number.isFinite(r) || r <= 0) return DEFAULT_METRONOME_BPM;
  const divisor = Number.isFinite(d) && d >= 1 ? d : 1;
  return clampBpm(Math.round(r / divisor));
}

/** Percentages of a piece's tempo offered for the click. */
export const PROPORTION_PRESETS = [15, 25, 35, 50, 60, 70, 80, 90, 100, 110, 125, 150, 175];

/** Absolute rates for a click with no piece behind it. */
export const BPM_PRESETS = [40, 50, 60, 72, 84, 96, 108, 120, 132, 144, 160, 176, 200];

// The note each subdivision clicks, by the meter's denominator: x2 in 6/8 is
// sixteenths, in 4/4 eighths; x3 is a triplet.
const SUBDIVISION_TABLE = {
  2: [
    [1, "Halves"],
    [2, "Quarters"],
    [3, "Quarter triplets"],
    [4, "Eighths"],
  ],
  4: [
    [1, "Quarters"],
    [2, "Eighths"],
    [3, "Eighth triplets"],
    [4, "Sixteenths"],
  ],
  8: [
    [1, "Eighths"],
    [2, "Sixteenths"],
    [3, "Sixteenth triplets"],
    [4, "Thirty-seconds"],
  ],
  16: [
    [1, "Sixteenths"],
    [2, "Thirty-seconds"],
    [3, "32nd triplets"],
    [4, "Sixty-fourths"],
  ],
};

/** Subdivision names for the meter's click unit (the denominator); an unlisted
 * unit falls back to x/4, as metronomePattern does. */
export function SUBDIVISION_LABELS(unit) {
  return SUBDIVISION_TABLE[unit] ?? SUBDIVISION_TABLE[4];
}

/** Time signatures offered as a pre-fill with no piece to read one from;
 * metronomePattern handles any meter. */
export const METER_PRESETS = ["4/4", "3/4", "2/4", "6/8", "9/8", "12/8", "5/4", "7/8"];
