// The pure arithmetic behind a fret, string or duration edit (profile Rules 5, 9
// and 10), shared by editor/document.js and the renderer seam.

const STEP_SEMITONE = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 };

// The inverse of STEP_SEMITONE: undefined for the five semitones no letter
// names alone. Setting an accidental fixes the alter and solves for the letter.
const SEMITONE_STEP = { 0: "C", 2: "D", 4: "E", 5: "F", 7: "G", 9: "A", 11: "B" };

// The line of fifths, as in server/fermata/musicxml.py's spell_pitch: position n
// is FIFTHS_LETTERS[(n + 1) mod 7] with alter floor((n + 1) / 7), so -1 is F.
const FIFTHS_LETTERS = ["F", "C", "G", "D", "A", "E", "B"];
// The single-accidental range spell_pitch considers: F flat (-8) to B sharp (12).
const FIFTHS_MIN = -8;
const FIFTHS_MAX = 12;

// The order accidentals are added to a key signature.
const SHARP_ORDER = "FCGDAEB";
const FLAT_ORDER = "BEADGCF";

// The <accidental> value for each alter (-2..+2). The schema's names are
// asymmetric: "flat-flat" but "double-sharp".
const ALTER_ACCIDENTAL = {
  "-2": "flat-flat",
  "-1": "flat",
  0: "natural",
  1: "sharp",
  2: "double-sharp",
};

// Matches Python's % (JS keeps the dividend's sign).
function mod(n, m) {
  return ((n % m) + m) % m;
}

// _fifths_position on the server.
function fifthsPosition(n) {
  return [FIFTHS_LETTERS[mod(n + 1, 7)], Math.floor((n + 1) / 7)];
}

/** The MIDI number of a written pitch, C4 = 60 as in alphaTab's `realValue`. */
export function midiOfPitch(step, octave, alter = 0) {
  const s = STEP_SEMITONE[String(step).toUpperCase()];
  if (s == null || !Number.isFinite(octave)) return null;
  return 12 * (octave + 1) + s + (Number(alter) || 0);
}

// MusicXML's octave is 0-9, so C0 (12) to B9 (131). An edit landing outside is
// refused (Rule 11): an octave of 10 makes the document unreadable.
export const MIN_WRITABLE_MIDI = 12;
export const MAX_WRITABLE_MIDI = 131;

/** Whether a MIDI number can be written as a `<pitch>` at all (Rule 11). */
export function isWritablePitch(midi) {
  return Number.isFinite(midi) && midi >= MIN_WRITABLE_MIDI && midi <= MAX_WRITABLE_MIDI;
}

/** Spell a MIDI number as `{ step, alter, octave }` in the key of `fifths`, as the server's
 * spell_pitch does (Rules 12-13): nearest fifths + 2 wins; ties go natural, then flat. */
export function spellPitch(midi, fifths = 0) {
  if (!Number.isFinite(midi)) return null;
  const m = Math.round(midi);
  const pitchClass = mod(m, 12);
  const centre = (Number(fifths) || 0) + 2;
  let best = null;
  for (let n = FIFTHS_MIN; n <= FIFTHS_MAX; n++) {
    if (mod(7 * n, 12) !== pitchClass) continue;
    const alter = fifthsPosition(n)[1];
    const rank = [Math.abs(n - centre), Math.abs(alter), n];
    if (best === null || rankLess(rank, best.rank)) best = { rank, n };
  }
  const [step, alter] = fifthsPosition(best.n);
  const octave = Math.floor((m - alter - STEP_SEMITONE[step]) / 12) - 1;
  return { step, alter, octave };
}

// Python's tuple `<`.
function rankLess(x, y) {
  for (let i = 0; i < x.length; i++) {
    if (x[i] !== y[i]) return x[i] < y[i];
  }
  return false;
}

/** The C-major spelling of a MIDI number: `spellPitch(midi, 0)` without the key. */
export function pitchFromMidi(midi) {
  const p = spellPitch(midi, 0);
  return p && { step: p.step, octave: p.octave, alter: p.alter };
}

/** The alter (+1, -1 or 0) the key of `fifths` alone puts on a letter. */
export function keyAlter(step, fifths) {
  const f = Number(fifths) || 0;
  if (f > 0) return SHARP_ORDER.slice(0, f).includes(step) ? 1 : 0;
  if (f < 0) return FLAT_ORDER.slice(0, -f).includes(step) ? -1 : 0;
  return 0;
}

/** The `<accidental>` name for an alter (-2..+2), or null for one out of range. */
export function accidentalName(alter) {
  return ALTER_ACCIDENTAL[String(alter)] ?? null;
}

/** The spelling of `midi` with exactly accidental `alter` (-2..+2), or null when none fits in octaves 0..9. */
export function spellWithAlter(midi, alter) {
  if (!Number.isFinite(midi) || !Number.isInteger(alter) || alter < -2 || alter > 2) return null;
  const m = Math.round(midi);
  const step = SEMITONE_STEP[mod(m - alter, 12)];
  if (!step) return null;
  const octave = Math.floor((m - alter - STEP_SEMITONE[step]) / 12) - 1;
  if (octave < 0 || octave > 9) return null;
  return { step, alter, octave };
}

/** The flat, natural and sharp spellings of `midi`; the octave moves with them (B sharp 3 is MIDI 60). */
export function enharmonicSpellings(midi) {
  const out = [];
  for (const alter of [-1, 0, 1]) {
    const spelled = spellWithAlter(midi, alter);
    if (spelled) out.push(spelled);
  }
  return out;
}

/** The `<staff-tuning line=>` for a `<string>` (Rule 5): string 1 is the highest, line 1 the lowest. */
export function stringToTuningLine(stringCount, string) {
  return stringCount + 1 - string;
}

/** The sounding MIDI of a string and fret; `tuningByLine` is line -> MIDI. Null when untuned. */
export function midiForStringFret(tuningByLine, stringCount, string, fret) {
  const open = tuningByLine.get(stringToTuningLine(stringCount, string));
  if (open == null || !Number.isFinite(fret) || fret < 0) return null;
  return open + fret;
}

// Plain written types only; tuplets and ties are not edited here (#10).
export const DURATION_TYPES = ["whole", "half", "quarter", "eighth", "16th", "32nd"];

const TYPE_QUARTERS = {
  whole: 4,
  half: 2,
  quarter: 1,
  eighth: 0.5,
  "16th": 0.25,
  "32nd": 0.125,
};

/** The `<duration>` of a plain `type` at `divisions` per quarter, or null when not whole. */
export function durationForType(type, divisions) {
  const q = TYPE_QUARTERS[type];
  if (q == null || !Number.isFinite(divisions) || divisions <= 0) return null;
  const value = q * divisions;
  return Number.isInteger(value) ? value : null;
}

/** The `<duration>` of `type` with 0-2 dots (#183), or null when not whole or out of range. */
export function durationForDots(type, divisions, dots = 0) {
  if (!Number.isInteger(dots) || dots < 0 || dots > 2) return null;
  const base = durationForType(type, divisions);
  if (base == null) return null;
  const numerator = 2 ** (dots + 1) - 1; // 1, 3, 7
  const denominator = 2 ** dots; //          1, 2, 4
  const value = (base * numerator) / denominator;
  return Number.isInteger(value) ? value : null;
}
