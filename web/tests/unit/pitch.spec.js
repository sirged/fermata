// The pitch arithmetic against table values: a constants check would pass with
// REFERENCE_MIDI an octave off.
import { expect, test } from "@playwright/test";

import {
  DEFAULT_REFERENCE_HZ,
  MAX_MIDI,
  MIN_MIDI,
  REFERENCE_MIDI,
  cleanName,
  draftFretProblem,
  draftNameProblem,
  draftPitchProblem,
  draftReference,
  draftStrings,
  formatFrequency,
  isPlayable,
  LETTER_SEMITONES,
  midiOf,
  pitchFrequency,
  pitchMidi,
  referenceCents,
  referenceLabel,
  referenceOf,
  referencePitchBend,
  spellMidi,
  transposeClass,
} from "../../src/lib/pitch.js";

const STANDARD = ["E2", "A2", "D3", "G3", "B3", "E4"];

/** The bounds GET /api/instruments/limits serves. */
async function servedLimits(request) {
  const res = await request.get("/api/instruments/limits");
  expect(res.ok(), await res.text()).toBe(true);
  return res.json();
}
const guitar = (over = {}) => ({
  fretted: true,
  string_pitches: STANDARD,
  capo: 0,
  reference_pitch: 440,
  ...over,
});

// Equal-temperament frequencies at A440, to two decimals.
const AT_A440 = [
  ["E2", 40, 82.41],
  ["A2", 45, 110.0],
  ["D3", 50, 146.83],
  ["G3", 55, 196.0],
  ["B3", 59, 246.94],
  ["E4", 64, 329.63],
  ["A4", 69, 440.0],
  ["E5", 76, 659.26],
  ["C4", 60, 261.63],
  ["C0", 12, 16.35],
  ["G9", 127, 12543.85],
];

test("the scale pivots on concert A", () => {
  // The first assertion holds for any REFERENCE_MIDI; A3 at half the reference
  // and A5 at double are what pin it to 69.
  for (const reference of [392, 415, 430, 440, 442, 466]) {
    expect(pitchFrequency(REFERENCE_MIDI, reference)).toBeCloseTo(reference, 9);
    expect(pitchFrequency(57, reference)).toBeCloseTo(reference / 2, 9);
    expect(pitchFrequency(81, reference)).toBeCloseTo(reference * 2, 9);
  }
  expect(REFERENCE_MIDI).toBe(69);
  expect(pitchFrequency(57, 440)).toBeCloseTo(220, 9);
});

test("known frequencies at A440", () => {
  for (const [name, midi, hz] of AT_A440) {
    expect(pitchMidi(name), `${name} parses to MIDI ${midi}`).toBe(midi);
    expect(pitchFrequency(midi, 440), `${name} at A440`).toBeCloseTo(hz, 2);
    expect(pitchFrequency(midi), `${name} at the default reference`).toBeCloseTo(hz, 2);
  }
  expect(DEFAULT_REFERENCE_HZ).toBe(440);
});

test("a written pitch, a moved pitch class and a reference are worked out one way", () => {
  expect(midiOf("C", 4)).toBe(60);
  expect(midiOf("e", 2)).toBe(40);
  expect(midiOf("B", 3, -1)).toBe(58);
  expect(midiOf("H", 4)).toBeNull();
  expect(midiOf("C", NaN)).toBeNull();
  expect(midiOf("F", 2, 1)).toBe(pitchMidi("F#2"));
  expect(LETTER_SEMITONES.G).toBe(7);
  expect(transposeClass(11, 2)).toBe(1);
  expect(transposeClass(1, -3)).toBe(10);
  expect(referenceOf({ reference_pitch: 415 })).toBe(415);
  expect(referenceOf({})).toBe(DEFAULT_REFERENCE_HZ);
  expect(referenceOf(null)).toBe(DEFAULT_REFERENCE_HZ);
  expect(referenceLabel(440)).toBe("A440");
  expect(referenceLabel(415.6)).toBe("A415.6");
  expect(referenceLabel(415.555)).toBe("A415.56");
});

test("an octave up is exactly double", () => {
  for (let midi = MIN_MIDI; midi + 12 <= MAX_MIDI; midi += 1) {
    expect(pitchFrequency(midi + 12)).toBeCloseTo(pitchFrequency(midi) * 2, 6);
  }
});

test("a semitone is the twelfth root of two", () => {
  const ratio = 2 ** (1 / 12);
  for (let midi = MIN_MIDI; midi < MAX_MIDI; midi += 1) {
    expect(pitchFrequency(midi + 1) / pitchFrequency(midi)).toBeCloseTo(ratio, 12);
  }
});

test("a period reference moves the whole scale with it", () => {
  // A415: MIDI 45 is 415/4 = 103.75, and the low E follows.
  expect(pitchFrequency(45, 415)).toBeCloseTo(103.75, 6);
  expect(pitchFrequency(40, 415)).toBeCloseTo(77.7247, 4);
  expect(formatFrequency(pitchFrequency(40, 415))).toBe("77.72 Hz");
  // and the ratio between any two strings is unchanged by it
  expect(pitchFrequency(45, 415) / pitchFrequency(40, 415)).toBeCloseTo(
    pitchFrequency(45, 440) / pitchFrequency(40, 440),
    12,
  );
});

test("accidentals and octaves are read the way they are written", () => {
  expect(pitchMidi("F#2")).toBe(42);
  expect(pitchMidi("Gb2")).toBe(42);
  expect(pitchMidi("Eb3")).toBe(51);
  expect(pitchMidi("D#3")).toBe(51);
  expect(pitchMidi("F##2")).toBe(43);
  expect(pitchMidi("Gbb2")).toBe(41);
  // case is not meaningful in a note name
  expect(pitchMidi("e2")).toBe(40);
  expect(pitchMidi(" E2 ")).toBe(40);
});

test("what is not a pitch name is refused", () => {
  for (const bad of ["", " ", "H2", "E", "E2x", "Ebb", "2E", null, undefined, {}]) {
    expect(pitchMidi(bad), JSON.stringify(bad)).toBeNull();
  }
});

test("the range stops where MIDI and MusicXML stop", () => {
  // C0 is the floor: MIDI reaches down to C-1, but MusicXML's octave type
  // starts at 0, so a tuning below C0 could never be written out.
  expect(pitchMidi("C0")).toBe(MIN_MIDI);
  expect(pitchMidi("B-1")).toBeNull();
  expect(pitchMidi("C-1")).toBeNull();
  // G9 is the ceiling: MIDI's own.
  expect(pitchMidi("G9")).toBe(MAX_MIDI);
  expect(pitchMidi("G#9")).toBeNull();
  expect(MIN_MIDI).toBe(12);
  expect(MAX_MIDI).toBe(127);
});

test("spelling a MIDI note and reading it back is a round trip", () => {
  for (let midi = MIN_MIDI; midi <= MAX_MIDI; midi += 1) {
    const name = spellMidi(midi);
    expect(pitchMidi(name), `${midi} spelled ${name}`).toBe(midi);
  }
});

// The capo term lives in draftStrings, so it is tested there.

test("no capo leaves the nominal and sounding pitches identical", () => {
  for (const rows of [draftStrings(guitar()), draftStrings(guitar({ capo: null }))]) {
    expect(rows.map((r) => r.pitch)).toEqual(STANDARD);
    expect(rows.map((r) => r.sounding_pitch)).toEqual(STANDARD);
    for (const r of rows) {
      expect(r.sounding_midi).toBe(r.midi);
      expect(r.sounding_frequency).toBe(r.frequency);
    }
  }
});

test("a capo raises every sounding pitch by its own number of semitones", () => {
  for (const capo of [1, 2, 5, 7, 12, 24]) {
    const rows = draftStrings(guitar({ capo }));
    for (const r of rows) {
      expect(r.sounding_midi - r.midi, `capo ${capo}, string ${r.number}`).toBe(capo);
      // and the nominal side is untouched, whatever the capo
      expect(r.pitch).toBe(STANDARD[STANDARD.length - r.number]);
    }
  }
});

test("a capo at the fifth fret is the tuning a guitarist expects", () => {
  const rows = draftStrings(guitar({ capo: 5 }));
  expect(rows.map((r) => `${r.pitch}->${r.sounding_pitch}`)).toEqual([
    "E2->A2",
    "A2->D3",
    "D3->G3",
    "G3->C4",
    "B3->E4",
    "E4->A4",
  ]);
  expect(rows.map((r) => formatFrequency(r.sounding_frequency))).toEqual([
    "110.00 Hz",
    "146.83 Hz",
    "196.00 Hz",
    "261.63 Hz",
    "329.63 Hz",
    "440.00 Hz",
  ]);
  // the nominal frequencies are still the open-string ones
  expect(rows.map((r) => formatFrequency(r.frequency))).toEqual([
    "82.41 Hz",
    "110.00 Hz",
    "146.83 Hz",
    "196.00 Hz",
    "246.94 Hz",
    "329.63 Hz",
  ]);
});

test("a capo at the twelfth fret doubles every frequency", () => {
  for (const r of draftStrings(guitar({ capo: 12 }))) {
    expect(r.sounding_frequency / r.frequency).toBeCloseTo(2, 9);
  }
});

test("an unfretted instrument has no capo term at all", () => {
  // A stale capo on a draft switched to unfretted moves nothing.
  const rows = draftStrings({
    fretted: false,
    string_pitches: ["G3", "D4", "A4", "E5"],
    capo: 5,
    reference_pitch: 440,
  });
  for (const r of rows) expect(r.sounding_midi).toBe(r.midi);
  expect(rows.map((r) => r.sounding_pitch)).toEqual(["G3", "D4", "A4", "E5"]);
});

test("the capo and the reference pitch compose", () => {
  const rows = draftStrings(guitar({ capo: 5, reference_pitch: 415 }));
  expect(rows[0].sounding_frequency).toBeCloseTo(103.75, 6);
  expect(rows[0].frequency).toBeCloseTo(77.7247, 4);
});

test("a capo that pushes a string past MIDI makes it unplayable", () => {
  const rows = draftStrings({
    fretted: true,
    string_pitches: ["G9"],
    capo: 24,
    reference_pitch: 440,
  });
  expect(rows[0].midi).toBe(127);
  expect(rows[0].sounding_midi).toBe(151);
  expect(isPlayable(rows[0])).toBe(false);
  // an ordinary string is playable, so the check is about the capo
  expect(isPlayable(draftStrings(guitar())[0])).toBe(true);
});

test("string numbers run opposite to list order, reentrant or not", () => {
  const uke = draftStrings({
    fretted: true,
    string_pitches: ["G4", "C4", "E4", "A4"],
    capo: 0,
    reference_pitch: 440,
  });
  expect(uke.map((r) => r.number)).toEqual([4, 3, 2, 1]);
  // reentrant: string 4 sounds above string 3, and nothing may "correct" it
  expect(uke[0].sounding_midi).toBeGreaterThan(uke[1].sounding_midi);
});

test("a half-typed pitch name yields no numbers rather than wrong ones", () => {
  const rows = draftStrings(guitar({ string_pitches: ["E", "A2", "D3", "G3", "B3", "E4"] }));
  expect(rows[0].midi).toBeNull();
  expect(rows[0].sounding_midi).toBeNull();
  expect(rows[0].frequency).toBeNull();
  expect(rows[0].sounding_frequency).toBeNull();
  expect(isPlayable(rows[0])).toBe(false);
  expect(rows[1].midi).toBe(45);
});

// ------------------------------------------------- the reference pitch field

test("an empty reference pitch means unset, not invalid", async ({ request }) => {
  const limits = await servedLimits(request);
  for (const bounds of [limits, undefined]) {
    expect(draftReference({ reference_pitch: null }, bounds)).toBe(DEFAULT_REFERENCE_HZ);
    expect(draftReference({ reference_pitch: "" }, bounds)).toBe(DEFAULT_REFERENCE_HZ);
    expect(draftReference({}, bounds)).toBe(DEFAULT_REFERENCE_HZ);
  }
});

test("a reference pitch outside the bounds is refused, not defaulted", async ({ request }) => {
  const limits = await servedLimits(request);
  for (const bad of [-100, 0, 10, 299, 601, 5000, Number.NaN, Infinity]) {
    expect(draftReference({ reference_pitch: bad }, limits), String(bad)).toBeNull();
  }
  for (const good of [300, 415, 440, 600]) {
    expect(draftReference({ reference_pitch: good }, limits), String(good)).toBe(good);
  }
});

test("the reference bounds are the ones the server serves, not a copy", () => {
  // Bounds unlike the server's, so a check with its own numbers would accept 440.
  const narrow = { min_reference_hz: 400, max_reference_hz: 430, default_reference_hz: 440 };
  expect(draftReference({ reference_pitch: 440 }, narrow)).toBeNull();
  expect(draftReference({ reference_pitch: 415 }, narrow)).toBe(415);
  // With the bounds not loaded yet, a usable number still shows a frequency.
  expect(draftReference({ reference_pitch: 415 })).toBe(415);
  expect(draftReference({ reference_pitch: -415 })).toBeNull();
});

test("an unusable reference pitch produces no frequencies at all", async ({ request }) => {
  const limits = await servedLimits(request);
  for (const r of draftStrings(guitar({ reference_pitch: -100 }), limits)) {
    // the note names still parse - it is the reference that cannot be used
    expect(r.midi).not.toBeNull();
    expect(r.sounding_pitch).not.toBeNull();
    expect(r.frequency).toBeNull();
    expect(r.sounding_frequency).toBeNull();
  }
});

test("a frequency is written to two decimals", () => {
  expect(formatFrequency(110)).toBe("110.00 Hz");
  expect(formatFrequency(82.4068892282175)).toBe("82.41 Hz");
  expect(formatFrequency(195.99771799087463)).toBe("196.00 Hz");
});

test("a frequency is rounded once, not twice", () => {
  // Why the server sends the unrounded value: rounding to three decimals, then
  // formatting to two, disagrees with formatting the real number for 48 pairs.
  const twiceRounded = (hz) => formatFrequency(Number(hz.toFixed(3)));
  const c2at300 = pitchFrequency(36, 300);
  expect(formatFrequency(c2at300)).toBe("44.60 Hz");
  expect(twiceRounded(c2at300)).toBe("44.59 Hz");

  const b2at300 = pitchFrequency(47, 300);
  expect(formatFrequency(b2at300)).toBe("84.18 Hz");
  expect(twiceRounded(b2at300)).toBe("84.19 Hz");
});

test("a reference pitch becomes a pitch-wheel bend by its distance from A440", () => {
  // The synthesiser's samples are at A440; playback reaches any other
  // reference by bending the channel. 8192 is the wheel's centre: no bend.
  expect(referencePitchBend(440, 12)).toBe(8192);
  // A415 is very nearly a semitone flat (-101.3 cents).
  expect(referenceCents(415)).toBeCloseTo(-101.27, 2);
  // Read back as a synthesiser does (value / 16383 across the two-sided
  // range), every reference lands within a tenth of a cent.
  for (const hz of [300, 392, 415, 430, 432, 440.5, 466, 600]) {
    const value = referencePitchBend(hz, 12);
    expect(value).toBeGreaterThanOrEqual(0);
    expect(value).toBeLessThanOrEqual(16383);
    const heardCents = ((value / 16383) * 24 - 12) * 100;
    expect(Math.abs(heardCents - referenceCents(hz)), `A${hz}`).toBeLessThan(0.1);
    // and the frequency that works out to is the one the editor prints
    expect(440 * 2 ** (heardCents / 1200)).toBeCloseTo(hz, 1);
  }
  // A reference the wheel cannot reach, or not a number at all, gets no bend
  // rather than a wrong one.
  expect(referencePitchBend(600, 2)).toBeNull();
  expect(referencePitchBend(null, 12)).toBeNull();
  expect(referencePitchBend(-415, 12)).toBeNull();
});

test("a fretted draft's fret count and capo are checked by the server's own rules", async ({
  request,
}) => {
  const limits = await servedLimits(request);
  const draft = (over) => guitar({ fret_count: 22, ...over });
  expect(draftFretProblem(draft({}), limits)).toBe("");
  expect(draftFretProblem(draft({ capo: 21 }), limits)).toBe("");
  // An emptied capo is sent as no capo, so it is not a problem.
  expect(draftFretProblem(draft({ capo: null }), limits)).toBe("");
  // An emptied fret count is one the server refuses, so it is a problem here.
  for (const fret_count of [null, "", 0, 37, 2.5]) {
    expect(draftFretProblem(draft({ fret_count }), limits), String(fret_count)).toContain(
      "fret count",
    );
  }
  // A capo past the last fret, or not on a fret at all.
  for (const capo of [23, -1, 1.5]) {
    expect(draftFretProblem(draft({ capo }), limits), String(capo)).toContain("capo");
  }
  // An unfretted draft has neither, and nothing to say about them.
  expect(draftFretProblem({ fretted: false, fret_count: null, capo: null }, limits)).toBe("");
  // The served bound, not one of its own: 22 frets is too many under a max of 20.
  expect(draftFretProblem(draft({}), { ...limits, max_frets: 20 })).toContain("from 1 to 20");
});

test("a capo on the last fret is refused, because it leaves nothing to fret", async ({
  request,
}) => {
  const limits = await servedLimits(request);
  const draft = (over) => guitar({ fret_count: 22, ...over });
  expect(draftFretProblem(draft({ capo: 22 }), limits)).toContain("leaves nothing to fret");
  expect(draftFretProblem(draft({ capo: 22 }), limits)).toContain("21 or lower");
  expect(draftFretProblem(guitar({ fret_count: 1, capo: 1 }), limits)).toContain("take it off");
  expect(draftFretProblem(guitar({ fret_count: 1, capo: 0 }), limits)).toBe("");
});

// ----------------------------------------------------- name and string checks

test("a name is counted the way the server stores it", async ({ request }) => {
  const limits = await servedLimits(request);
  // Invisible characters dropped, whitespace collapsed, ends trimmed.
  expect(cleanName("  My\u200b   guitar\u0007 ", limits)).toBe("My guitar");
  expect(cleanName("\u202eGuitar", limits)).toBe("Guitar");
  // A name made only of what the server drops is refused (422), so the editor
  // refuses it first.
  for (const empty of ["", "   ", "\u200b", "\u200b\u200d", "\u0007", "\u0085", "\ufeff"]) {
    expect(draftNameProblem({ name: empty }, limits), JSON.stringify(empty)).toBe(
      "Give the instrument a name.",
    );
  }
  expect(draftNameProblem({ name: "My guitar" }, limits)).toBe("");
  // The limit is in characters, not UTF-16 units, as the server counts.
  const longest = "\u{1D11E}".repeat(limits.max_name_chars);
  expect(draftNameProblem({ name: longest }, limits)).toBe("");
  expect(draftNameProblem({ name: longest + "x" }, limits)).toContain(
    `at most ${limits.max_name_chars} characters`,
  );
});

test("each string is checked with the server's pitch grammar and range", async ({ request }) => {
  const limits = await servedLimits(request);
  expect(draftPitchProblem(guitar(), limits)).toBe("");
  expect(draftPitchProblem(guitar({ string_pitches: ["F#2", "Bb2", "e3", " G3 "] }), limits)).toBe(
    "",
  );
  // String numbers run opposite to list order: entry 0 of six is string 6.
  expect(draftPitchProblem(guitar({ string_pitches: ["H2", ...STANDARD.slice(1)] }), limits)).toBe(
    'String 6: "H2" is not a pitch name, such as E2, F#2 or Eb3.',
  );
  expect(draftPitchProblem(guitar({ string_pitches: ["E2", "A2", "D3", "G3", "B3", "E"] }), limits))
    .toContain("String 1:");
  // Below C0 and above G9 are outside the range the server stores.
  expect(draftPitchProblem(guitar({ string_pitches: ["B-1"] }), limits)).toContain(
    "outside the range",
  );
  expect(draftPitchProblem(guitar({ string_pitches: ["G#9"] }), limits)).toContain(
    "outside the range",
  );
  expect(draftPitchProblem(guitar({ string_pitches: ["C0", "G9"] }), limits)).toBe("");
  // Too many strings, or none.
  const tooMany = Array(limits.max_strings + 1).fill("E2");
  expect(draftPitchProblem(guitar({ string_pitches: tooMany }), limits)).toContain(
    `from ${limits.min_strings} to ${limits.max_strings} strings`,
  );
  expect(draftPitchProblem(guitar({ string_pitches: [] }), limits)).toContain("strings");
  // The served grammar, not one of its own: a pattern that refuses flats
  // refuses Bb2 here.
  const noFlats = { ...limits, pitch_pattern: "^([A-Ga-g])(#{1,2}|)(-?[0-9]+)$" };
  expect(draftPitchProblem(guitar({ string_pitches: ["Bb2"] }), noFlats)).toContain(
    "not a pitch name",
  );
});

test("a pitch name may have the server's padding around it, and no other", async ({ request }) => {
  const limits = await servedLimits(request);
  for (const fine of ["E2", " E2 ", "\tE2\n", "E2\n\n"]) {
    expect(pitchMidi(fine, limits), JSON.stringify(fine)).toBe(40);
    expect(draftPitchProblem(guitar({ string_pitches: [fine] }), limits)).toBe("");
  }
  // Whitespace to one language's trim and not the other's: the server refuses
  // these, so the editor does too.
  for (const refused of ["E2\ufeff", "\ufeffE2", "E2\u001c", "E2\u001f", "E2\u0085", "E2\u00a0"]) {
    expect(pitchMidi(refused, limits), JSON.stringify(refused)).toBeNull();
    expect(draftPitchProblem(guitar({ string_pitches: [refused] }), limits)).toContain(
      "not a pitch name",
    );
  }
});

test("the served groups and range are the ones a pitch is read and sounded by", async ({
  request,
}) => {
  const limits = await servedLimits(request);
  // By what each group holds, not by its position.
  const reordered = {
    ...limits,
    pitch_pattern: "^(-?[0-9]+)(#{1,2}|b{1,2}|)([A-Ga-g])$",
    pitch_groups: ["octave", "accidentals", "step"],
  };
  expect(pitchMidi("2#F", reordered)).toBe(pitchMidi("F#2", limits));
  expect(draftPitchProblem(guitar({ string_pitches: ["2#F"] }), reordered)).toBe("");
  const narrow = { ...limits, min_midi: 40, max_midi: 64 };
  expect(pitchMidi("D2", narrow)).toBeNull();
  expect(pitchMidi("E2", narrow)).toBe(40);
  expect(isPlayable({ sounding_midi: 65 }, narrow)).toBe(false);
  expect(isPlayable({ sounding_midi: 65 }, limits)).toBe(true);
  expect(draftStrings(guitar({ string_pitches: ["D2"] }), narrow)[0].midi).toBeNull();
});
