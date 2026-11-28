// Hear a note, name it from four. Every string is checked against FORBIDDEN_WORDS;
// no accuracy percentage or streak, and replays aren't counted.
import { DEFAULT_REFERENCE_HZ, MAX_MIDI, MIN_MIDI, spellMidi } from "./pitch.js";
import { countOrNone, formatDuration } from "./practice.js";

/** One right answer and three worth confusing. */
export const CHOICE_COUNT = 4;

/** The narrowest range a question fits in: the answer and three others. */
export const MIN_RANGE_SEMITONES = CHOICE_COUNT - 1;

/** C2 to C6, used when not following an instrument: inside a guitar's, a
 * bass's and a cello's ranges, with room for an octave confusion. */
export const DEFAULT_RANGE = { low: 36, high: 84, top: "chosen" };

/** The drill's voice, midi program 0 (piano): the tuning check's nylon guitar
 * has three sample zones in sonivox.sf2, shifting notes up to two octaves. */
export const DRILL_VOICE = 0;

/** How long the note is held, in seconds: longer than the tuning check's 1.6,
 * so the pitch is heard past the attack. Not tuned by ear yet. */
export const DRILL_SECONDS = 2.5;

function clamp(midi) {
  return Math.min(MAX_MIDI, Math.max(MIN_MIDI, Math.round(midi)));
}

export function rangeWidth(range) {
  return (range?.high ?? 0) - (range?.low ?? 0);
}

/** Whether four distinct notes fit in a range. A single-string unfretted
 * instrument can't, and that isn't an error. */
export function rangeIsAskable(range) {
  if (!range || !Number.isFinite(range.low) || !Number.isFinite(range.high)) return false;
  return rangeWidth(range) >= MIN_RANGE_SEMITONES;
}

/** "E2 to D6" - the two ends, named. */
export function rangeLabel(range) {
  if (!range) return "";
  return `${spellMidi(range.low)} to ${spellMidi(range.high)}`;
}

/** The range, and the instrument it came from when it came from one. */
export function rangeStatement(range, instrumentName = "") {
  const label = rangeLabel(range);
  return instrumentName ? `${label}, ${instrumentName}` : label;
}

/** The notes an instrument sounds (sounding_midi, so after the capo), lowest
 * string to top fret; null with no strings. */
export function instrumentRange(instrument) {
  const midis = (instrument?.strings ?? [])
    .map((s) => Number(s?.sounding_midi))
    .filter((n) => Number.isFinite(n));
  if (!midis.length) return null;
  const capo = instrument?.fretted ? Math.max(0, Math.floor(Number(instrument.capo) || 0)) : 0;
  const frets = instrument?.fretted
    ? Math.max(0, (Number(instrument.fret_count) || 0) - capo)
    : 0;
  return {
    low: clamp(Math.min(...midis)),
    high: clamp(Math.max(...midis) + frets),
    top: instrument?.fretted ? "frets" : "strings",
  };
}

/** Why an unfretted range stops at its top string; "" otherwise. */
export function rangeSourceStatement(range) {
  if (range?.top !== "strings") return "";
  return (
    "An unfretted definition says what its strings are tuned to and nothing about how high " +
    "it is played, so this drill stays inside what its strings sound."
  );
}

/** The concert A the notes are sounded at (playPitch follows the instrument's
 * reference); "" at A440. */
export function referenceStatement(instrument) {
  const hz = Number(instrument?.reference_pitch);
  if (!Number.isFinite(hz) || hz === DEFAULT_REFERENCE_HZ) return "";
  const name = instrument?.name ? `${instrument.name} is` : "This instrument is";
  return `${name} defined at A${Number(hz.toFixed(2))}, and its notes are sounded there.`;
}

/** The next note to sound: uniform over the range, but never the note just
 * heard, which would read as the drill not advancing. */
export function pickTarget(range, previous = null, rand = Math.random) {
  if (!range || !Number.isFinite(range.low) || rangeWidth(range) < 0) return null;
  const span = rangeWidth(range) + 1;
  const excluded = previous != null && previous >= range.low && previous <= range.high;
  const count = excluded ? span - 1 : span;
  if (count <= 0) return null;
  // Math.min guards a caller's generator returning 1.
  const index = Math.min(count - 1, Math.floor(rand() * count));
  const midi = range.low + index;
  return excluded && midi >= previous ? midi + 1 : midi;
}

// Three kinds of distractor, one of each where the range allows: a semitone
// away, the same name an octave away, and a step to a fourth away.
const SEMITONE_OFFSETS = [-1, 1];
const OCTAVE_OFFSETS = [-12, 12, -24, 24];
const NEARBY_OFFSETS = [-5, -4, -3, -2, 2, 3, 4, 5];

/** The candidates of each kind that a range allows. */
export function distractorKinds(sounded, range) {
  const inside = (midi) =>
    midi !== sounded &&
    midi >= MIN_MIDI &&
    midi <= MAX_MIDI &&
    midi >= (range?.low ?? MIN_MIDI) &&
    midi <= (range?.high ?? MAX_MIDI);
  const from = (offsets) => offsets.map((o) => sounded + o).filter(inside);
  return {
    semitone: from(SEMITONE_OFFSETS),
    octave: from(OCTAVE_OFFSETS),
    nearby: from(NEARBY_OFFSETS),
  };
}

/** Four choices around the sounded note, one of each kind, shortfalls filled
 * nearest-first; empty when the range can't hold four. */
export function buildChoices(sounded, range, rand = Math.random) {
  if (!Number.isFinite(sounded) || !rangeIsAskable(range)) return [];
  const kinds = distractorKinds(sounded, range);
  const picked = [];
  const takeFrom = (list) => {
    const free = list.filter((m) => !picked.includes(m));
    if (!free.length) return;
    picked.push(free[Math.min(free.length - 1, Math.floor(rand() * free.length))]);
  };
  for (const kind of ["semitone", "octave", "nearby"]) takeFrom(kinds[kind]);
  if (picked.length < CHOICE_COUNT - 1) {
    const rest = [...new Set([...kinds.semitone, ...kinds.nearby, ...kinds.octave])]
      .filter((m) => !picked.includes(m))
      .sort((a, b) => Math.abs(a - sounded) - Math.abs(b - sounded));
    while (picked.length < CHOICE_COUNT - 1 && rest.length) picked.push(rest.shift());
  }
  return shuffle([sounded, ...picked], rand);
}

function shuffle(items, rand) {
  const out = [...items];
  for (let i = out.length - 1; i > 0; i--) {
    const j = Math.min(i, Math.floor(rand() * (i + 1)));
    [out[i], out[j]] = [out[j], out[i]];
  }
  return out;
}

/** What happened after an answer: the note, and the one chosen if different.
 * No verdict word either way. */
export function roundStatement(round) {
  const sounded = round?.sounded;
  const chosen = round?.chosen;
  if (!Number.isFinite(sounded) || !Number.isFinite(chosen)) return "";
  const was = `That was ${spellMidi(sounded)}.`;
  if (chosen === sounded) return was;
  return `${was} You chose ${spellMidi(chosen)}.`;
}

/** How the drill has gone: two counts, no percentage. */
export function progressStatement({ asked = 0, named = 0 } = {}) {
  const total = Math.max(0, Math.floor(Number(asked) || 0));
  if (!total) return "Nothing named yet.";
  const notes = total === 1 ? "1 note" : `${total} notes`;
  return `${notes}, ${countOrNone(named)} named as heard.`;
}

/** The logged session's `note`. Per-attempt results have no schema yet (see
 * docs/practice-data.md), so the counts go in the free text. */
export function sessionNote({ asked = 0, named = 0, range, instrumentName = "" } = {}) {
  return `Hear a note, name it. ${progressStatement({ asked, named })} ${rangeStatement(
    range,
    instrumentName,
  )}.`;
}

/** What was logged, said back once the drill has stopped. */
export function loggedStatement(seconds) {
  return `${formatDuration(seconds)} of ear training is in your practice history.`;
}
