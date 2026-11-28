// A chord's pitch classes from root and quality (#28), what chord-shapes.js is
// checked against. Mirrors trainer.py; test_chord_theory.py parses QUALITIES.
import { PITCH_CLASSES } from "./neck.js";

// Semitones from the root (#28, #252).
export const QUALITIES = {
  major: { label: "major", suffix: "", intervals: [0, 4, 7] },
  minor: { label: "minor", suffix: "m", intervals: [0, 3, 7] },
  dominant7: { label: "7th", suffix: "7", intervals: [0, 4, 7, 10] },
  minor7: { label: "minor 7th", suffix: "m7", intervals: [0, 3, 7, 10] },
  major7: { label: "major 7th", suffix: "maj7", intervals: [0, 4, 7, 11] },
};

export const QUALITY_LIST = Object.keys(QUALITIES);

// The chord roots offered: the pitch classes.
export const ROOTS = PITCH_CLASSES;

/** A chord's pitch classes ("C", "major" -> ["C", "E", "G"]), or null for an
 * unknown root or quality. */
export function chordTones(root, quality) {
  const rootIndex = PITCH_CLASSES.indexOf(root);
  const q = QUALITIES[quality];
  if (rootIndex < 0 || !q) return null;
  return q.intervals.map((step) => PITCH_CLASSES[(rootIndex + step) % 12]);
}

/** How a chord is named everywhere: "C major", "A minor", "G7", "Cm7",
 * "Cmaj7". Null for an unknown root or quality. */
export function chordName(root, quality) {
  const q = QUALITIES[quality];
  if (PITCH_CLASSES.indexOf(root) < 0 || !q) return null;
  if (quality === "major" || quality === "minor") return `${root} ${q.label}`;
  return `${root}${q.suffix}`;
}

// Letter names in staff-step order, for spelling.
const LETTERS = ["A", "B", "C", "D", "E", "F", "G"];

const NATURAL_SEMITONES = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 };

// Letters above the root for each chord degree: root, third, fifth, seventh.
const LETTER_OFFSETS = [0, 2, 4, 6];

/** A chord's tones spelled by letter from the root for display (#269: A, C#, E, G#); null if unknown. */
export function spellChordTones(root, quality) {
  const tones = chordTones(root, quality);
  if (!tones) return null;
  const rootLetterIndex = LETTERS.indexOf(root[0]);
  return tones.map((tone, degree) => {
    if (degree === 0) return root;
    const letter = LETTERS[(rootLetterIndex + LETTER_OFFSETS[degree]) % 7];
    const natural = NATURAL_SEMITONES[letter];
    const actual = PITCH_CLASSES.indexOf(tone);
    let accidentalSteps = ((actual - natural) % 12 + 12) % 12;
    if (accidentalSteps > 6) accidentalSteps -= 12;
    const accidental = accidentalSteps === 0
      ? ""
      : accidentalSteps > 0
        ? "#".repeat(accidentalSteps)
        : "b".repeat(-accidentalSteps);
    return `${letter}${accidental}`;
  });
}

/** Whether two (root, quality) chords have the same pitch-class set. */
export function chordsMatch(rootA, qualityA, rootB, qualityB) {
  const a = chordTones(rootA, qualityA);
  const b = chordTones(rootB, qualityB);
  if (!a || !b) return false;
  if (a.length !== b.length) return false;
  const setB = new Set(b);
  return a.every((note) => setB.has(note));
}
