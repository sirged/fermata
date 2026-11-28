// The Play tab's transport arithmetic and wording: speed steps, the tempo
// ladder, tuning/capo labels and the start-up estimate. Import-free.

// Fractions of the score's tempo. The floor stays above the synthesiser's own
// (13%), below which it plays faster than the readout says.
export const SPEED_MIN = 0.25;
export const SPEED_MAX = 2;
export const SPEED_STEP = 0.05;

/** `speed` moved by `direction` steps onto a whole step, in range; a speed
 * between steps moves to the next step that way. */
export function stepSpeed(speed, direction) {
  const steps = Math.round(SPEED_STEP * 1000);
  const at = Math.round(speed * 1000);
  const below = Math.floor(at / steps) * steps;
  const above = Math.ceil(at / steps) * steps;
  let next;
  if (direction > 0) next = above > at ? above : at + steps;
  else next = below < at ? below : at - steps;
  return Math.min(SPEED_MAX, Math.max(SPEED_MIN, next / 1000));
}

/** A speed as the whole percentage it is shown as. */
export function speedPercent(speed) {
  return Math.round(speed * 100);
}

/** The tempo the player is at, in bpm: the score's own tempo times the
 * speed, or null without one. */
export function playedBpm(scoreTempo, speed) {
  return Number.isFinite(scoreTempo) && scoreTempo > 0 ? Math.round(scoreTempo * speed) : null;
}

// The tempo ladder: the loop rises from `start` percent by `step` every `passes`
// passes; the last rung is `target` even when a step misses it.

export const LADDER_LIMITS = {
  start: [13, 100],
  step: [1, 25],
  target: [10, 200],
  passes: [1, 10],
};

/** The ladder's rungs, in percent, from `start` up to `target`. A target at
 * or below the start is a ladder of one rung. */
export function ladderRungs(start, step, target) {
  const rungs = [start];
  if (!(step > 0)) return rungs;
  for (let at = start + step; at < target; at += step) rungs.push(at);
  if (target > start) rungs.push(target);
  return rungs;
}

/** A fresh climb: on the first rung, no pass played yet. */
export function ladderStart() {
  return { rung: 0, pass: 0, played: 0 };
}

/** The climb after one more pass: `rung` and `pass` from 0, `played` passes in
 * all. The last rung stays and keeps counting. */
export function ladderAfterPass(progress, rungs, passes) {
  const played = progress.played + 1;
  const pass = progress.pass + 1;
  if (pass < passes || progress.rung >= rungs.length - 1) {
    return { rung: progress.rung, pass: Math.min(pass, passes), played };
  }
  return { rung: progress.rung + 1, pass: 0, played };
}

/** The climb in words: "Step 4 of 7 · pass 1 of 2", and "at the target"
 * once the last rung is reached. */
export function ladderProgressText(progress, rungs, passes) {
  const step = `Step ${progress.rung + 1} of ${rungs.length}`;
  if (progress.rung >= rungs.length - 1 && rungs.length > 1) return `${step} · at the target`;
  return `${step} · pass ${Math.min(progress.pass + 1, passes)} of ${passes}`;
}

// ------------------------------------------------------------ the facts strip

const NOTE_NAMES = ["C", "D♭", "D", "E♭", "E", "F", "G♭", "G", "A♭", "A", "B♭", "B"];
const STANDARD = {
  6: [40, 45, 50, 55, 59, 64],
  7: [35, 40, 45, 50, 55, 59, 64],
  4: [28, 33, 38, 43],
  5: [23, 28, 33, 38, 43],
};

/** A tuning (MIDI numbers, lowest string first) as said: "Standard tuning" for
 * a guitar's or bass's own, else the notes ("D A D G B E"). "" for none. */
export function tuningLabel(tuning) {
  if (!Array.isArray(tuning) || tuning.length === 0) return "";
  const standard = STANDARD[tuning.length];
  if (standard && standard.every((n, i) => n === tuning[i])) return "Standard tuning";
  return tuning.map((n) => NOTE_NAMES[((n % 12) + 12) % 12]).join(" ");
}

const ROMAN = ["", "I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII"];

/** A capo as guitarists write it, "Capo II"; empty for none. */
export function capoLabel(capo) {
  if (!(capo > 0)) return "";
  return `Capo ${ROMAN[capo] ?? capo}`;
}

/** How many bars, "1 bar" or "63 bars". */
export function barsLabel(n) {
  return `${n} ${n === 1 ? "bar" : "bars"}`;
}

// ------------------------------------------------------- the player's start-up

/** The player's start-up time from its recent timed starts: the quickest while
 * under three (the first builds the audio graph), then the median. null for none. */
export function startupEstimate(readings) {
  if (!readings.length) return null;
  const sorted = [...readings].sort((a, b) => a - b);
  if (sorted.length < 3) return sorted[0];
  const mid = sorted.length >> 1;
  return sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
}
