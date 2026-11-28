// The neck's note arithmetic for the fretboard trainers (#25), pure; standard
// six-string guitar is only the fallback.
import { MAX_MIDI, MIN_MIDI, pitchMidi, spellMidi } from "../pitch.js";

export const MIN_FRETS = 1;

// Standard guitar, as instruments.py's "guitar-standard" preset; the fallback only.
const STANDARD_TUNING_PITCHES = ["E2", "A2", "D3", "G3", "B3", "E4"];
export const DEFAULT_FRET_COUNT = 12;

/** Standard six-string guitar strings, numbered 6 (low E) to 1 (high e). */
export function defaultStrings() {
  return STANDARD_TUNING_PITCHES.map((pitch, index) => ({
    number: STANDARD_TUNING_PITCHES.length - index,
    midi: pitchMidi(pitch),
  }));
}

/** A fretted instrument's strings ({ number, midi }, by `sounding_midi` so a capo counts), else the standard set. */
export function stringsFromInstrument(instrument) {
  const rows = instrument?.fretted ? instrument.strings : null;
  if (!Array.isArray(rows) || !rows.length) return defaultStrings();
  const strings = rows
    .map((s) => ({ number: s.number, midi: s.sounding_midi ?? s.midi }))
    .filter((s) => Number.isInteger(s.number) && Number.isFinite(s.midi));
  return strings.length ? strings : defaultStrings();
}

/** The instruments a fretboard drill can be drawn from: the fretted ones. */
export function frettedInstruments(list) {
  return (list ?? []).filter((instrument) => instrument?.fretted);
}

/** How many frets to draw: those above the capo (fret 0 here is the capo), or
 * `fallback` with no fretted instrument. */
export function fretCountFromInstrument(instrument, fallback = DEFAULT_FRET_COUNT) {
  const count = instrument?.fretted ? Number(instrument.fret_count) : null;
  if (!Number.isFinite(count) || count <= 0) return fallback;
  const capo = Math.max(0, Math.floor(Number(instrument.capo) || 0));
  return Math.max(0, count - capo);
}

/** The MIDI note at a string and fret, or null for an unknown string or a
 * note outside MIN_MIDI..MAX_MIDI. */
export function noteAt(strings, stringNumber, fret) {
  const string = (strings ?? []).find((s) => s.number === stringNumber);
  if (!string || !Number.isFinite(string.midi)) return null;
  const midi = string.midi + fret;
  return midi >= MIN_MIDI && midi <= MAX_MIDI ? midi : null;
}

/** A MIDI note's pitch class ("C", not "C4"), from spellMidi. */
export function pitchClass(midi) {
  return spellMidi(midi).replace(/-?\d+$/, "");
}

// The twelve values pitchClass produces. trainer.py's PITCH_CLASSES must match;
// tests/unit/neck.spec.js reads both.
export const PITCH_CLASSES = [
  "C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B",
];

/** A key for one position, for maps and equality; not for parsing. */
export function posKey(stringNumber, fret) {
  return `${stringNumber}:${fret}`;
}

/** Every position across `strings` from `startFret` to `endFret` inclusive,
 * with its note; positions outside MIDI's range are left out. */
export function positions(strings, startFret = 0, endFret = DEFAULT_FRET_COUNT) {
  const out = [];
  for (const string of strings ?? []) {
    for (let fret = Math.max(0, startFret); fret <= endFret; fret++) {
      const midi = noteAt(strings, string.number, fret);
      if (midi == null) continue;
      out.push({ string: string.number, fret, midi, note: pitchClass(midi) });
    }
  }
  return out;
}

/** Every position in the range that sounds a pitch class. */
export function positionsForNote(strings, note, startFret = 0, endFret = DEFAULT_FRET_COUNT) {
  return positions(strings, startFret, endFret).filter((p) => p.note === note);
}

// Inlay dots: single, and double at the octaves.
const SINGLE_DOTS = new Set([3, 5, 7, 9, 15, 17, 19, 21]);
const DOUBLE_DOTS = new Set([12, 24]);

/** How many inlay dots a fret carries: 0, 1, or 2. */
export function inlayDots(fret) {
  if (DOUBLE_DOTS.has(fret)) return 2;
  if (SINGLE_DOTS.has(fret)) return 1;
  return 0;
}
