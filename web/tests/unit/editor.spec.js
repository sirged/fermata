// editor/notes.js's arithmetic, called directly. The document model and the
// renderer seam are covered in the browser (score-editor.spec.js).
import { expect, test } from "@playwright/test";

import {
  DURATION_TYPES,
  MAX_WRITABLE_MIDI,
  MIN_WRITABLE_MIDI,
  accidentalName,
  durationForDots,
  durationForType,
  enharmonicSpellings,
  isWritablePitch,
  keyAlter,
  midiForStringFret,
  midiOfPitch,
  pitchFromMidi,
  spellPitch,
  spellWithAlter,
  stringToTuningLine,
} from "../../src/lib/editor/notes.js";

// Standard tuning as document.js maps <staff-tuning>: line 1 is the lowest string.
const STANDARD = new Map([
  [1, 40], // E2
  [2, 45], // A2
  [3, 50], // D3
  [4, 55], // G3
  [5, 59], // B3
  [6, 64], // E4
]);
const STRINGS = 6;


test("middle C is MIDI 60 and E4 is 64", () => {
  expect(midiOfPitch("C", 4)).toBe(60);
  expect(midiOfPitch("E", 4)).toBe(64);
  expect(midiOfPitch("A", 2)).toBe(45);
});

test("an alter shifts the pitch by that many semitones", () => {
  expect(midiOfPitch("C", 4, 1)).toBe(61);
  expect(midiOfPitch("D", 4, -1)).toBe(61);
});

test("pitchFromMidi round-trips every MIDI number back to the same number", () => {
  for (let m = 21; m <= 108; m++) {
    const p = pitchFromMidi(m);
    expect(midiOfPitch(p.step, p.octave, p.alter)).toBe(m);
  }
});

test("pitchFromMidi is the C-major spelling (sharp sharps, flat flats)", () => {
    // The server's spell_pitch at fifths 0: sharps on the sharp side, flats on the flat side.
  expect(pitchFromMidi(61)).toEqual({ step: "C", octave: 4, alter: 1 }); // C#
  expect(pitchFromMidi(66)).toEqual({ step: "F", octave: 4, alter: 1 }); // F#
  expect(pitchFromMidi(63)).toEqual({ step: "E", octave: 4, alter: -1 }); // Eb
  expect(pitchFromMidi(68)).toEqual({ step: "A", octave: 4, alter: -1 }); // Ab
  expect(pitchFromMidi(70)).toEqual({ step: "B", octave: 4, alter: -1 }); // Bb
});


test("spellPitch preserves the sounding pitch in every key", () => {
  for (let f = -8; f <= 8; f++) {
    for (let m = MIN_WRITABLE_MIDI; m <= MAX_WRITABLE_MIDI; m++) {
      const p = spellPitch(m, f);
      expect(midiOfPitch(p.step, p.octave, p.alter)).toBe(m);
    }
  }
});

test("a flat key spells a black key flat and a sharp key sharp - same sound", () => {
  expect(spellPitch(66, -4)).toEqual({ step: "G", alter: -1, octave: 4 }); // Ab major -> Gb
  expect(spellPitch(66, 0)).toEqual({ step: "F", alter: 1, octave: 4 }); // C major -> F#
  expect(midiOfPitch("G", 4, -1)).toBe(66);
  expect(midiOfPitch("F", 4, 1)).toBe(66);
});

test("the octave follows the spelling, not the MIDI number alone", () => {
  expect(spellPitch(60, 0)).toEqual({ step: "C", alter: 0, octave: 4 });
  expect(spellWithAlter(60, 1)).toEqual({ step: "B", alter: 1, octave: 3 });
});

test("keyAlter is what the key signature already puts on a letter", () => {
  expect(keyAlter("F", 1)).toBe(1); // G major sharps F
  expect(keyAlter("F", 0)).toBe(0); // C major does not
  expect(keyAlter("B", -1)).toBe(-1); // F major flats B
  expect(keyAlter("G", -4)).toBe(0); // Ab major leaves G natural
});

test("spellWithAlter fixes the accidental and solves for the letter, same sound", () => {
  expect(spellWithAlter(66, -1)).toEqual({ step: "G", alter: -1, octave: 4 }); // Gb
  expect(spellWithAlter(66, 1)).toEqual({ step: "F", alter: 1, octave: 4 }); // F#
  expect(spellWithAlter(66, 0)).toBeNull();
});

test("enharmonicSpellings are the flat/natural/sharp alternatives, same MIDI", () => {
  expect(enharmonicSpellings(66)).toEqual([
    { step: "G", alter: -1, octave: 4 },
    { step: "F", alter: 1, octave: 4 },
  ]);
  expect(enharmonicSpellings(60)).toEqual([
    { step: "C", alter: 0, octave: 4 },
    { step: "B", alter: 1, octave: 3 },
  ]);
  for (let m = MIN_WRITABLE_MIDI; m <= MAX_WRITABLE_MIDI; m++) {
    for (const p of enharmonicSpellings(m)) expect(midiOfPitch(p.step, p.octave, p.alter)).toBe(m);
  }
});

test("accidentalName maps an alter to its printed accidental", () => {
  expect(accidentalName(-1)).toBe("flat");
  expect(accidentalName(0)).toBe("natural");
  expect(accidentalName(1)).toBe("sharp");
  expect(accidentalName(-2)).toBe("flat-flat");
  expect(accidentalName(2)).toBe("double-sharp");
  expect(accidentalName(3)).toBeNull();
});


test("string 1 is the highest staff line and string 6 the lowest", () => {
    // <string> counts from the highest string, <staff-tuning line> from the bottom.
  expect(stringToTuningLine(6, 1)).toBe(6);
  expect(stringToTuningLine(6, 6)).toBe(1);
  expect(stringToTuningLine(6, 3)).toBe(4);
});


test("an open string sounds its own tuning", () => {
  expect(midiForStringFret(STANDARD, STRINGS, 1, 0)).toBe(64); // E4
  expect(midiForStringFret(STANDARD, STRINGS, 6, 0)).toBe(40); // E2
});

test("a fret raises the open string by that many semitones", () => {
  expect(midiForStringFret(STANDARD, STRINGS, 6, 3)).toBe(43); // E2 + 3 = G2
  expect(midiForStringFret(STANDARD, STRINGS, 2, 2)).toBe(61); // B3 + 2 = C#4
});

test("an out-of-range string or a negative fret has no pitch", () => {
  expect(midiForStringFret(STANDARD, STRINGS, 7, 0)).toBeNull();
  expect(midiForStringFret(STANDARD, STRINGS, 0, 0)).toBeNull();
  expect(midiForStringFret(STANDARD, STRINGS, 1, -1)).toBeNull();
});


test("a pitch is writable only inside MusicXML's octave range (MIDI 12-131)", () => {
    // <octave> is 0-9: C0 (12) to B9 (131).
  expect(MIN_WRITABLE_MIDI).toBe(12);
  expect(MAX_WRITABLE_MIDI).toBe(131);
  expect(isWritablePitch(64)).toBe(true);
  expect(isWritablePitch(12)).toBe(true);
  expect(isWritablePitch(131)).toBe(true);
  expect(isWritablePitch(132)).toBe(false);
  expect(isWritablePitch(11)).toBe(false);
  expect(isWritablePitch(midiForStringFret(STANDARD, STRINGS, 1, 67))).toBe(true);
  expect(isWritablePitch(midiForStringFret(STANDARD, STRINGS, 1, 68))).toBe(false);
});


test("a quarter is one division-per-quarter's worth of duration", () => {
  expect(durationForType("quarter", 480)).toBe(480);
  expect(durationForType("half", 480)).toBe(960);
  expect(durationForType("whole", 480)).toBe(1920);
  expect(durationForType("eighth", 480)).toBe(240);
  expect(durationForType("16th", 480)).toBe(120);
});

test("a duration that cannot be expressed as a whole number of units is refused", () => {
    // A 32nd at divisions 1 is a quarter of a unit: refused, not rounded.
  expect(durationForType("32nd", 1)).toBeNull();
  expect(durationForType("quarter", 1)).toBe(1);
});

test("an unknown type has no duration", () => {
  expect(durationForType("breve", 480)).toBeNull();
  expect(DURATION_TYPES).toContain("quarter");
});


test("zero dots is the plain duration", () => {
  expect(durationForDots("quarter", 480, 0)).toBe(480);
  expect(durationForDots("eighth", 480, 0)).toBe(240);
});

test("a dot adds half the value again, a second dot half of that", () => {
  expect(durationForDots("quarter", 480, 1)).toBe(720);
  expect(durationForDots("quarter", 480, 2)).toBe(840);
  expect(durationForDots("eighth", 480, 1)).toBe(360);
  expect(durationForDots("eighth", 480, 2)).toBe(420);
  expect(durationForDots("half", 480, 1)).toBe(1440);
});

test("a dotted value that is not a whole number of divisions is refused", () => {
  expect(durationForDots("16th", 480, 1)).toBe(180);
  expect(durationForDots("16th", 480, 2)).toBe(210);
  expect(durationForDots("quarter", 1, 1)).toBeNull();
  expect(durationForDots("32nd", 1, 0)).toBeNull();
});

test("a dot count outside 0..2 is refused", () => {
  expect(durationForDots("quarter", 480, 3)).toBeNull();
  expect(durationForDots("quarter", 480, -1)).toBeNull();
  expect(durationForDots("quarter", 480, 1.5)).toBeNull();
});
