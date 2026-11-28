// The metronome's pure arithmetic: click rate, subdivision and accents.

/** A click slower than this stops being a metronome and starts being a wait. */
export const MIN_METRONOME_BPM = 20;
// Bounds the click rate after meter conversion: a 150 ms period keeps one
// click's ~70 ms tail off the next's attack.
export const MAX_METRONOME_BPM = 400;
/** Where a fixed-BPM click starts before a player has chosen otherwise. */
export const DEFAULT_METRONOME_BPM = 120;
// alphaTab's Score.tempo when nothing declares one, so an unmarked score clicks
// like one marked "quarter = 120".
export const FALLBACK_SCORE_TEMPO = 120;

/** Pulled into the countable range; a non-number gives the minimum (NaN would
 * hang the scheduler). */
export function clampBpm(bpm) {
  const n = Number(bpm);
  if (!Number.isFinite(n)) return MIN_METRONOME_BPM;
  return Math.min(MAX_METRONOME_BPM, Math.max(MIN_METRONOME_BPM, n));
}

/** Clicks per minute to sound and display. "bpm" mode takes the typed number;
 * "proportion" takes `proportion` of the score's quarter-note `scoreTempo`,
 * converted onto the click `unit` before clamping. */
export function effectiveClickRate(request) {
  return clampBpm(rawClickRate(request));
}

/** The rate before clampBpm, so a readout can explain why it differs from its
 * control (15% of 120 runs at the 20 floor). */
export function rawClickRate({ mode, bpm, proportion, scoreTempo, unit }) {
  if (mode === "bpm") {
    return Number.isFinite(bpm) && bpm > 0 ? bpm : DEFAULT_METRONOME_BPM;
  }
  const base = Number.isFinite(scoreTempo) && scoreTempo > 0 ? scoreTempo : FALLBACK_SCORE_TEMPO;
  const ratio = Number.isFinite(proportion) && proportion > 0 ? proportion : 1;
  const u = Number.isInteger(unit) && unit > 0 ? unit : 4;
  return base * ratio * (u / 4);
}

/** How a bar is clicked: `clicksPerBar` clicks of `unit`, accented every
 * `accentEvery`. Compound meters click the subdivision with the group as the
 * accent; x/4 stays simple, even 6/4. */
export function metronomePattern(numerator, denominator) {
  const n = Number.isInteger(numerator) && numerator > 0 ? numerator : 4;
  const d = Number.isInteger(denominator) && denominator > 0 ? denominator : 4;
  const isCompound = (d === 8 || d === 16) && n % 3 === 0;
  return {
    clicksPerBar: n,
    accentEvery: isCompound ? 3 : n,
    unit: d,
  };
}

/** A click's sound: "downbeat", "beat" (a group start inside the bar) or "tick".
 * `accentEvery` is metronomePattern's, before the subdivision multiplies it. */
export function clickLevel(phase, clicksPerBar, accentEvery, subdivision) {
  const cpb = Number(clicksPerBar);
  const p = Number(phase);
  if (!Number.isFinite(p) || !(cpb > 0)) return "tick";
  const normalized = ((p % cpb) + cpb) % cpb;
  if (normalized === 0) return "downbeat";
  const ae = Number(accentEvery);
  const sub = Number.isInteger(Number(subdivision)) && Number(subdivision) >= 1 ? Number(subdivision) : 1;
  const beatEvery = Number.isFinite(ae) && ae > 0 ? ae * sub : 0;
  if (beatEvery > 0 && normalized % beatEvery === 0) return "beat";
  return "tick";
}

/** Seconds between clicks at a rate already in clicks per minute. */
export function secondsPerClick(clickRate) {
  return 60 / clickRate;
}

/** The bar of `bars` (`{startTick, endTick, numerator, denominator}[]`) active at
 * `tick`, or null. The list must be the MIDI timeline's, with repeats played out
 * (score-metronome.js), not summed notated durations. */
export function barAtTick(bars, tick) {
  if (!bars || bars.length === 0) return null;
  let lo = 0;
  let hi = bars.length - 1;
  let found = bars[0];
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (bars[mid].startTick <= tick) {
      found = bars[mid];
      lo = mid + 1;
    } else {
      hi = mid - 1;
    }
  }
  return found;
}

/** Which of a bar's `clicksPerBar` slots `tick` falls in, from 0; derived from the
 * tick span, so seeks, loops and mid-bar starts need nothing. 0 for a null bar. */
export function clickPhaseInBar(tick, bar, clicksPerBar) {
  if (!bar || !(clicksPerBar > 0)) return 0;
  const barTicks = bar.endTick - bar.startTick;
  if (!(barTicks > 0)) return 0;
  const ticksPerClick = barTicks / clicksPerBar;
  const ticksIntoBar = Math.min(Math.max(tick - bar.startTick, 0), barTicks - 1e-6);
  return Math.floor(ticksIntoBar / ticksPerClick) % clicksPerBar;
}
