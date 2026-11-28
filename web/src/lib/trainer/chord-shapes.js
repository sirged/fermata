// Guitar chord shapes (#28): open shapes, plus E- and A-form barres at every base fret.
// Standard-tuning fingerings, offered only where every string they play is standard up
// to one shift (a capo, a tuning moved down), which moves an open root: E under capo 2 is F#.
import { PITCH_CLASSES, defaultStrings, noteAt, pitchClass } from "./neck.js";
import { chordTones } from "./chord-theory.js";

// Standard tuning's open strings by number, from neck.js's fallback tuning.
const STANDARD_MIDI = new Map(defaultStrings().map((s) => [s.number, s.midi]));

/** Which of strings 1-6 are tuned as standard under one `offset` (semitones, the most
 * agreed, ties to the smaller): `standard`, `retuned` and `missing` string numbers. */
export function standardTuningMatch(strings) {
  const byNumber = new Map(
    (strings ?? []).filter((s) => Number.isFinite(s?.midi)).map((s) => [s.number, s.midi]),
  );
  const votes = new Map();
  for (const [number, midi] of STANDARD_MIDI) {
    if (!byNumber.has(number)) continue;
    const offset = byNumber.get(number) - midi;
    votes.set(offset, (votes.get(offset) ?? 0) + 1);
  }
  let offset = 0;
  let best = 0;
  for (const [candidate, count] of votes) {
    const closer = Math.abs(candidate) < Math.abs(offset)
      || (Math.abs(candidate) === Math.abs(offset) && candidate < offset);
    if (count > best || (count === best && closer)) {
      offset = candidate;
      best = count;
    }
  }
  const standard = new Set();
  const retuned = [];
  const missing = [];
  for (const [number, midi] of STANDARD_MIDI) {
    if (!byNumber.has(number)) missing.push(number);
    else if (best > 0 && byNumber.get(number) === midi + offset) standard.add(number);
    else retuned.push(number);
  }
  const ascending = (a, b) => a - b;
  return { offset, standard, retuned: retuned.sort(ascending), missing: missing.sort(ascending) };
}

/** Whether all six strings are tuned as standard, capo'd or shifted as a whole. */
export function isStandardGuitarTuning(strings) {
  return standardTuningMatch(strings).standard.size === 6;
}

/** Whether every string a shape plays is tuned as standard tuning has it. */
function playsOnly(frets, standard) {
  return frets.every(([string]) => standard.has(string));
}

/** A pitch class moved by a number of semitones. */
function transpose(note, semitones) {
  const index = PITCH_CLASSES.indexOf(note);
  return PITCH_CLASSES[(((index + semitones) % 12) + 12) % 12];
}

// `frets` is [[string, fret], ...] for every string sounded; one absent is muted.
const OPEN_SHAPE_TEMPLATES = [
  { root: "E", quality: "major", frets: [[6, 0], [5, 2], [4, 2], [3, 1], [2, 0], [1, 0]] },
  { root: "E", quality: "minor", frets: [[6, 0], [5, 2], [4, 2], [3, 0], [2, 0], [1, 0]] },
  { root: "E", quality: "dominant7", frets: [[6, 0], [5, 2], [4, 0], [3, 1], [2, 0], [1, 0]] },
  { root: "A", quality: "major", frets: [[5, 0], [4, 2], [3, 2], [2, 2], [1, 0]] },
  { root: "A", quality: "minor", frets: [[5, 0], [4, 2], [3, 2], [2, 1], [1, 0]] },
  { root: "A", quality: "dominant7", frets: [[5, 0], [4, 2], [3, 0], [2, 2], [1, 0]] },
  { root: "D", quality: "major", frets: [[4, 0], [3, 2], [2, 3], [1, 2]] },
  { root: "D", quality: "minor", frets: [[4, 0], [3, 2], [2, 3], [1, 1]] },
  { root: "D", quality: "dominant7", frets: [[4, 0], [3, 2], [2, 1], [1, 2]] },
  { root: "G", quality: "major", frets: [[6, 3], [5, 2], [4, 0], [3, 0], [2, 0], [1, 3]] },
  { root: "G", quality: "dominant7", frets: [[6, 3], [5, 2], [4, 0], [3, 0], [2, 0], [1, 1]] },
  { root: "C", quality: "major", frets: [[5, 3], [4, 2], [3, 0], [2, 1], [1, 0]] },
  { root: "B", quality: "dominant7", frets: [[5, 2], [4, 1], [3, 2], [2, 0], [1, 2]] },
  // The E/A-form seventh barres at fret 0 (#261): barreShapesFor starts at 1.
  { root: "E", quality: "minor7", frets: [[6, 0], [5, 2], [4, 0], [3, 0], [2, 0], [1, 0]] },
  { root: "E", quality: "major7", frets: [[6, 0], [5, 2], [4, 1], [3, 1], [2, 0], [1, 0]] },
  { root: "A", quality: "minor7", frets: [[5, 0], [4, 2], [3, 0], [2, 1], [1, 0]] },
  { root: "A", quality: "major7", frets: [[5, 0], [4, 2], [3, 1], [2, 2], [1, 0]] },
];

// Barre forms as fret offsets from a base fret on the root string: 6 for the
// E-form, 5 for the A-form (string 6 muted).
const BARRE_TEMPLATES = {
  "barre-e-major": {
    rootString: 6,
    quality: "major",
    offsets: [[6, 0], [5, 2], [4, 2], [3, 1], [2, 0], [1, 0]],
  },
  "barre-e-minor": {
    rootString: 6,
    quality: "minor",
    offsets: [[6, 0], [5, 2], [4, 2], [3, 0], [2, 0], [1, 0]],
  },
  // Open Em7 and Emaj7 made movable (#252).
  "barre-e-minor7": {
    rootString: 6,
    quality: "minor7",
    offsets: [[6, 0], [5, 2], [4, 0], [3, 0], [2, 0], [1, 0]],
  },
  "barre-e-major7": {
    rootString: 6,
    quality: "major7",
    offsets: [[6, 0], [5, 2], [4, 1], [3, 1], [2, 0], [1, 0]],
  },
  // Open E7 made movable.
  "barre-e-dominant7": {
    rootString: 6,
    quality: "dominant7",
    offsets: [[6, 0], [5, 2], [4, 0], [3, 1], [2, 0], [1, 0]],
  },
  "barre-a-major": {
    rootString: 5,
    quality: "major",
    offsets: [[5, 0], [4, 2], [3, 2], [2, 2], [1, 0]],
  },
  "barre-a-minor": {
    rootString: 5,
    quality: "minor",
    offsets: [[5, 0], [4, 2], [3, 2], [2, 1], [1, 0]],
  },
  // Open Am7 and Amaj7 made movable (#252).
  "barre-a-minor7": {
    rootString: 5,
    quality: "minor7",
    offsets: [[5, 0], [4, 2], [3, 0], [2, 1], [1, 0]],
  },
  "barre-a-major7": {
    rootString: 5,
    quality: "major7",
    offsets: [[5, 0], [4, 2], [3, 1], [2, 2], [1, 0]],
  },
  // Open A7 made movable.
  "barre-a-dominant7": {
    rootString: 5,
    quality: "dominant7",
    offsets: [[5, 0], [4, 2], [3, 0], [2, 2], [1, 0]],
  },
};

/** Every open shape `strings` can play, named for what it sounds:
 * { id, root, quality, family: "open", frets: [{string, fret}] }. */
export function openShapesFor(strings) {
  const { offset, standard } = standardTuningMatch(strings);
  return OPEN_SHAPE_TEMPLATES.filter((t) => playsOnly(t.frets, standard)).map((t) => {
    const root = transpose(t.root, offset);
    return {
      id: `open:${root}:${t.quality}`,
      root,
      quality: t.quality,
      family: "open",
      frets: t.frets.map(([string, fret]) => ({ string, fret })),
    };
  });
}

/** Every barre instance from base fret `minBaseFret` with all frets up to `maxFret` (default +12). */
export function barreShapesFor(strings, { minBaseFret = 1, maxFret } = {}) {
  const { standard } = standardTuningMatch(strings);
  const top = Number.isFinite(maxFret) ? maxFret : minBaseFret + 12;
  const out = [];
  for (const [family, tpl] of Object.entries(BARRE_TEMPLATES)) {
    if (!playsOnly(tpl.offsets, standard)) continue;
    const highestOffset = Math.max(...tpl.offsets.map(([, rel]) => rel));
    for (let base = Math.max(0, minBaseFret); base + highestOffset <= top; base++) {
      const midi = noteAt(strings, tpl.rootString, base);
      if (midi == null) continue;
      out.push({
        id: `${family}:${base}`,
        root: pitchClass(midi),
        quality: tpl.quality,
        family,
        frets: tpl.offsets.map(([string, rel]) => ({ string, fret: base + rel })),
      });
    }
  }
  return out;
}

/** Every open and barre shape `strings` can offer, up to `maxFret`. */
export function allShapes(strings, { maxFret } = {}) {
  return [...openShapesFor(strings), ...barreShapesFor(strings, { maxFret })];
}

/** The pitch classes a shape sounds in `strings`' tuning, whatever it is
 * labelled. Frets outside the MIDI range are skipped. */
export function shapeNotes(strings, shape) {
  return (shape?.frets ?? [])
    .map(({ string, fret }) => noteAt(strings, string, fret))
    .filter((midi) => midi != null)
    .map(pitchClass);
}

/** Whether a shape sounds exactly the pitch-class set of its chord, or of the
 * given root and quality (for grading a tapped shape). */
export function shapeMatchesChord(strings, shape, root = shape?.root, quality = shape?.quality) {
  const want = chordTones(root, quality);
  if (!want) return false;
  const got = new Set(shapeNotes(strings, shape));
  if (got.size !== want.length) return false;
  return want.every((note) => got.has(note));
}
