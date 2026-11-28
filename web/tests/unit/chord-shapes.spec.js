// Guitar chord shapes (#28): every open and barre shape's sounded notes
// checked against chord-theory.js for its declared root and quality.
import { expect, test } from "@playwright/test";

import { chordTones } from "../../src/lib/trainer/chord-theory.js";
import { defaultStrings } from "../../src/lib/trainer/neck.js";
import {
  allShapes,
  barreShapesFor,
  isStandardGuitarTuning,
  openShapesFor,
  shapeMatchesChord,
  shapeNotes,
  standardTuningMatch,
} from "../../src/lib/trainer/chord-shapes.js";

const strings = defaultStrings();

// ---------------------------------------------------------------- tuning gate

test("the standard tuning is recognised, including transposed by a capo", () => {
  expect(isStandardGuitarTuning(strings)).toBe(true);
  const capoed = strings.map((s) => ({ ...s, midi: s.midi + 3 }));
  expect(isStandardGuitarTuning(capoed)).toBe(true);
});

/** Strings from pitch numbers, highest-numbered (lowest) string first. */
function tuning(midis) {
  return midis.map((midi, i) => ({ number: midis.length - i, midi }));
}

test("a dropped tuning offers every shape that leaves the dropped string unplayed, and none that plays it", () => {
  // Drop D: open A, C, D and A-shape barres still fit; E and G shapes and
  // E-shape barres don't.
  const dropD = strings.map((s) => (s.number === 6 ? { ...s, midi: s.midi - 2 } : s));
  expect(isStandardGuitarTuning(dropD)).toBe(false);
  expect(standardTuningMatch(dropD)).toMatchObject({ retuned: [6], missing: [] });
  const shapes = allShapes(dropD, { maxFret: 12 });
  expect(shapes.length).toBeGreaterThan(20);
  for (const shape of shapes) {
    expect(shape.frets.some((f) => f.string === 6), `${shape.id} plays string 6`).toBe(false);
    expect(shapeMatchesChord(dropD, shape), `${shape.id} sounds what it is named`).toBe(true);
  }
  expect(shapes.map((s) => s.id)).toContain("open:D:major");
  expect(shapes.map((s) => s.id)).toContain("barre-a-minor:3");
  expect(shapes.some((s) => s.family.startsWith("barre-e-"))).toBe(false);

  // Missing a string outright rules out the shapes that would play it.
  const fiveString = strings.filter((s) => s.number !== 6);
  expect(isStandardGuitarTuning(fiveString)).toBe(false);
  // Absent, not retuned: string 6 is not tuned anywhere at all.
  expect(standardTuningMatch(fiveString)).toMatchObject({ retuned: [], missing: [6] });
  expect(openShapesFor(fiveString).some((s) => s.frets.some((f) => f.string === 6))).toBe(false);
  expect(openShapesFor(fiveString).map((s) => s.id)).toContain("open:C:major");
});

test("a tuning no standard shape fits gets none - honest, not invented", () => {
  const cases = {
    bass: tuning([28, 33, 38, 43]), // E1 A1 D2 G2
    ukulele: tuning([67, 60, 64, 69]), // G4 C4 E4 A4
    dadgad: tuning([38, 45, 50, 55, 57, 62]),
    openG: tuning([38, 43, 50, 55, 59, 62]),
  };
  for (const [name, set] of Object.entries(cases)) {
    expect(allShapes(set, { maxFret: 12 }), name).toEqual([]);
  }
});

test("a seven-string guitar gets every shape a six-string does, since none plays the seventh string", () => {
  const seven = tuning([35, 40, 45, 50, 55, 59, 64]);
  expect(isStandardGuitarTuning(seven)).toBe(true);
  expect(allShapes(seven, { maxFret: 12 }).map((s) => s.id)).toEqual(
    allShapes(strings, { maxFret: 12 }).map((s) => s.id),
  );
});

test("an open shape under a capo, or in a tuning a step down, is named for what it sounds", () => {
  // Capo at 2: the open E fingering sounds F# major, which is also what an
  // E-shape barre at the same place is named - the two families agree.
  const capoed = strings.map((s) => ({ ...s, midi: s.midi + 2 }));
  const open = openShapesFor(capoed);
  const eFingering = { 6: 0, 5: 2, 4: 2, 3: 1, 2: 0, 1: 0 };
  const eShape = open.find(
    (s) => JSON.stringify(Object.fromEntries(s.frets.map((f) => [f.string, f.fret])))
      === JSON.stringify(eFingering),
  );
  expect(eShape).toMatchObject({ root: "F#", quality: "major", id: "open:F#:major" });
  const stepDown = strings.map((s) => ({ ...s, midi: s.midi - 1 }));
  for (const set of [capoed, stepDown]) {
    for (const shape of allShapes(set, { maxFret: 12 })) {
      expect(shapeMatchesChord(set, shape), `${shape.id} sounds what it is named`).toBe(true);
    }
  }
  expect(standardTuningMatch(stepDown)).toMatchObject({ offset: -1, retuned: [], missing: [] });
});

// ---------------------------------------------------------------- open shapes, exhaustively

test("every open shape's actual sounded notes are exactly its declared chord's tones", () => {
  const shapes = openShapesFor(strings);
  expect(shapes.length).toBeGreaterThan(10);
  for (const shape of shapes) {
    const want = new Set(chordTones(shape.root, shape.quality));
    const got = new Set(shapeNotes(strings, shape));
    expect(got, `${shape.id} sounded notes`).toEqual(want);
  }
});

test("a known open shape's frets read exactly as a guitarist would write them - C major, x32010", () => {
  const c = openShapesFor(strings).find((s) => s.id === "open:C:major");
  const byString = Object.fromEntries(c.frets.map((f) => [f.string, f.fret]));
  expect(byString).toEqual({ 5: 3, 4: 2, 3: 0, 2: 1, 1: 0 });
  expect(byString[6]).toBeUndefined(); // muted, same as chord notation's "x"
});

// -------------------------------------------------- open minor7/major7 shapes (issue #261)

test("Em7, Emaj7, Am7 and Amaj7 are all offered as open shapes, base fret 0 with an open string", () => {
  const shapes = openShapesFor(strings);
  const em7 = shapes.find((s) => s.id === "open:E:minor7");
  const emaj7 = shapes.find((s) => s.id === "open:E:major7");
  const am7 = shapes.find((s) => s.id === "open:A:minor7");
  const amaj7 = shapes.find((s) => s.id === "open:A:major7");
  for (const shape of [em7, emaj7, am7, amaj7]) {
    expect(shape, `${shape?.id ?? "shape"} is present`).toBeTruthy();
    expect(shape.frets.some((f) => f.fret === 0), `${shape.id} has an open string`).toBe(true);
    expect(shape.frets.every((f) => f.fret >= 0), `${shape.id} never frets below the nut`).toBe(true);
  }
  // Em7 020000, Emaj7 021100, Am7 x02010, Amaj7 x02120.
  expect(Object.fromEntries(em7.frets.map((f) => [f.string, f.fret]))).toEqual({
    6: 0, 5: 2, 4: 0, 3: 0, 2: 0, 1: 0,
  });
  expect(Object.fromEntries(emaj7.frets.map((f) => [f.string, f.fret]))).toEqual({
    6: 0, 5: 2, 4: 1, 3: 1, 2: 0, 1: 0,
  });
  const am7ByString = Object.fromEntries(am7.frets.map((f) => [f.string, f.fret]));
  expect(am7ByString).toEqual({ 5: 0, 4: 2, 3: 0, 2: 1, 1: 0 });
  expect(am7ByString[6]).toBeUndefined(); // muted, like the open A shapes above it
  const amaj7ByString = Object.fromEntries(amaj7.frets.map((f) => [f.string, f.fret]));
  expect(amaj7ByString).toEqual({ 5: 0, 4: 2, 3: 1, 2: 2, 1: 0 });
  expect(amaj7ByString[6]).toBeUndefined();
});

// ---------------------------------------------------------------- barre shapes, generated

test("dominant sevenths have movable E-shape and A-shape barres, like the other sevenths", () => {
  const shapes = barreShapesFor(strings, { minBaseFret: 1, maxFret: 12 });
  // F7 is 131211 and C7 is x35353 - the open E7 and A7 moved up the neck.
  const f7 = shapes.find((s) => s.id === "barre-e-dominant7:1");
  expect(f7).toMatchObject({ root: "F", quality: "dominant7" });
  expect(Object.fromEntries(f7.frets.map((f) => [f.string, f.fret]))).toEqual({
    6: 1, 5: 3, 4: 1, 3: 2, 2: 1, 1: 1,
  });
  const c7 = shapes.find((s) => s.id === "barre-a-dominant7:3");
  expect(c7).toMatchObject({ root: "C", quality: "dominant7" });
  expect(Object.fromEntries(c7.frets.map((f) => [f.string, f.fret]))).toEqual({
    5: 3, 4: 5, 3: 3, 2: 5, 1: 3,
  });
  for (const family of ["barre-e-dominant7", "barre-a-dominant7"]) {
    const instances = shapes.filter((s) => s.family === family);
    for (const shape of instances) {
      expect(shapeMatchesChord(strings, shape), `${shape.id} sounds its own chord`).toBe(true);
    }
  }
  // Twelve consecutive base frets name all twelve roots.
  const roots = barreShapesFor(strings, { minBaseFret: 1, maxFret: 14 })
    .filter((s) => s.family === "barre-e-dominant7")
    .slice(0, 12)
    .map((s) => s.root);
  expect(new Set(roots).size).toBe(12);
});

test("barre shapes are generated across a fret range, root read off the neck at each one", () => {
  const shapes = barreShapesFor(strings, { minBaseFret: 1, maxFret: 12 });
  expect(shapes.length).toBeGreaterThan(20);
  // F major is the classic first barre chord: E-shape major at fret 1.
  const f = shapes.find((s) => s.id === "barre-e-major:1");
  expect(f.root).toBe("F");
  // A-shape major at fret 3 is C major.
  const c = shapes.find((s) => s.id === "barre-a-major:3");
  expect(c.root).toBe("C");
});

test("every generated barre shape's actual sounded notes are exactly its own chord's tones", () => {
  const shapes = barreShapesFor(strings, { minBaseFret: 1, maxFret: 15 });
  expect(shapes.length).toBeGreaterThan(0);
  for (const shape of shapes) {
    const want = new Set(chordTones(shape.root, shape.quality));
    const got = new Set(shapeNotes(strings, shape));
    expect(got, `${shape.id} (${shape.root} ${shape.quality}) sounded notes`).toEqual(want);
  }
});

test("across twelve consecutive base frets, an E-shape major barre names every one of the twelve roots", () => {
  // The shape's own highest string needs two frets past the base, so
  // twelve usable base positions (1..12) need the range to reach 14.
  const shapes = barreShapesFor(strings, { minBaseFret: 1, maxFret: 14 })
    .filter((s) => s.id.startsWith("barre-e-major:"));
  const roots = new Set(shapes.map((s) => s.root));
  expect(roots.size).toBe(12);
});

// ---------------------------------------------------------------- minor7 / major7 barre shapes (issue #252)

test("the new minor7 and major7 barre shapes are generated the same way, root read off the neck at each one", () => {
  const shapes = barreShapesFor(strings, { minBaseFret: 1, maxFret: 12 });
  // F minor7: E-shape minor7 at fret 1.
  const fMinor7 = shapes.find((s) => s.id === "barre-e-minor7:1");
  expect(fMinor7.root).toBe("F");
  expect(fMinor7.quality).toBe("minor7");
  // C major7: A-shape major7 at fret 3.
  const cMajor7 = shapes.find((s) => s.id === "barre-a-major7:3");
  expect(cMajor7.root).toBe("C");
  expect(cMajor7.quality).toBe("major7");
});

test("across twelve consecutive base frets, an E-shape minor7 barre names every one of the twelve roots", () => {
  const shapes = barreShapesFor(strings, { minBaseFret: 1, maxFret: 14 })
    .filter((s) => s.id.startsWith("barre-e-minor7:"));
  const roots = new Set(shapes.map((s) => s.root));
  expect(roots.size).toBe(12);
});

// ---------------------------------------------------------------- shapeMatchesChord

test("shapeMatchesChord is true for a shape against its own declared chord", () => {
  const shape = openShapesFor(strings).find((s) => s.id === "open:E:minor");
  expect(shapeMatchesChord(strings, shape)).toBe(true);
});

test("shapeMatchesChord is false against a different chord, and false for an unknown one", () => {
  const shape = openShapesFor(strings).find((s) => s.id === "open:E:minor");
  expect(shapeMatchesChord(strings, shape, "E", "major")).toBe(false);
  expect(shapeMatchesChord(strings, shape, "H", "major")).toBe(false);
});

test("shapeMatchesChord catches a shape doctored to miss one required tone", () => {
  const shape = openShapesFor(strings).find((s) => s.id === "open:C:major");
  // Drop the string that supplies the fifth (G, string 3 open) - the
  // remaining notes are only C and E, not a complete C major chord.
  const broken = { ...shape, frets: shape.frets.filter((f) => f.string !== 3) };
  expect(shapeMatchesChord(strings, broken)).toBe(false);
});

// ---------------------------------------------------------------- allShapes

test("allShapes combines open and barre shapes from the same tuning", () => {
  const shapes = allShapes(strings, { maxFret: 12 });
  expect(shapes.some((s) => s.family === "open")).toBe(true);
  expect(shapes.some((s) => s.family.startsWith("barre"))).toBe(true);
});
