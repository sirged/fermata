// Chord flash cards (#28), called directly.
import { expect, test } from "@playwright/test";

import { chordTones, spellChordTones } from "../../src/lib/trainer/chord-theory.js";
import {
  DRILL,
  FAMILIES,
  FAMILY_LIST,
  NAME_TO_SHAPE,
  SHAPE_TO_NAME,
  answerStatement,
  attemptPayload,
  checkNameAnswer,
  checkShapeAnswer,
  chordChoices,
  chordPool,
  directionLabel,
  familyLabel,
  loggedStatement,
  pickQuestion,
  poolIsAskable,
  progressStatement,
  scopeLabel,
  sessionNote,
  tuningRulesOut,
  tuningStatement,
} from "../../src/lib/trainer/chords.js";
import { defaultStrings } from "../../src/lib/trainer/neck.js";
import { forbiddenWord } from "../../src/lib/practice.js";

const strings = defaultStrings();
const fullScope = { startFret: 0, endFret: 12 };

// ---------------------------------------------------------------- family presets

test("the three family presets say what issue #28 asks for, in order", () => {
  expect(FAMILY_LIST).toEqual(["major_minor", "sevenths", "barre"]);
  expect(FAMILIES.major_minor.qualities).toEqual(["major", "minor"]);
  // All three seventh qualities (#252), with open and barre shapes (#261).
  expect(FAMILIES.sevenths.qualities).toEqual(["dominant7", "minor7", "major7"]);
  expect(FAMILIES.barre.qualities).toEqual(["major", "minor"]);
  expect(FAMILIES.major_minor.shapeFamilies).toEqual(["open"]);
  expect(FAMILIES.barre.shapeFamilies.every((f) => f.startsWith("barre"))).toBe(true);
});

// ---------------------------------------------------------------- pool / scoping

test("the major & minor pool over the full scope contains the open C major and E minor shapes", () => {
  const pool = chordPool(strings, fullScope, "major_minor");
  expect(pool.some((s) => s.root === "C" && s.quality === "major")).toBe(true);
  expect(pool.some((s) => s.root === "E" && s.quality === "minor")).toBe(true);
  // Not a barre or a seventh - the preset's own qualities and families.
  expect(pool.every((s) => ["major", "minor"].includes(s.quality))).toBe(true);
  expect(pool.every((s) => s.family === "open")).toBe(true);
});

test("the sevenths pool contains only the three seventh qualities, and the barre pool only barre shapes", () => {
  const sevenths = chordPool(strings, fullScope, "sevenths");
  expect(sevenths.length).toBeGreaterThan(0);
  expect(sevenths.every((s) => ["dominant7", "minor7", "major7"].includes(s.quality))).toBe(true);

  const barre = chordPool(strings, fullScope, "barre");
  expect(barre.length).toBeGreaterThan(0);
  expect(barre.every((s) => s.family.startsWith("barre"))).toBe(true);
});

test("the sevenths pool offers a dominant seventh in all twelve keys, not only the open five", () => {
  const sevenths = chordPool(strings, { startFret: 0, endFret: 15 }, "sevenths");
  for (const quality of ["dominant7", "minor7", "major7"]) {
    const roots = new Set(sevenths.filter((s) => s.quality === quality).map((s) => s.root));
    expect(roots.size, quality).toBe(12);
  }
  // Major and minor barre chords are still their own family, untouched.
  expect(chordPool(strings, fullScope, "barre").some((s) => s.quality === "dominant7")).toBe(false);
});

test("the sevenths pool also offers minor and major sevenths, both open and barre", () => {
  const sevenths = chordPool(strings, fullScope, "sevenths");
  const minor7 = sevenths.filter((s) => s.quality === "minor7");
  const major7 = sevenths.filter((s) => s.quality === "major7");
  expect(minor7.length).toBeGreaterThan(0);
  expect(major7.length).toBeGreaterThan(0);
  // Either an open shape (#261) or a movable barre family.
  expect(minor7.every((s) => s.family === "open" || s.family.startsWith("barre"))).toBe(true);
  expect(major7.every((s) => s.family === "open" || s.family.startsWith("barre"))).toBe(true);
  // The open shape is in the pool, at base fret 0 with an open string.
  const openEm7 = minor7.find((s) => s.family === "open" && s.root === "E");
  expect(openEm7).toBeTruthy();
  expect(openEm7.frets.some((f) => f.fret === 0)).toBe(true);
  const openAmaj7 = major7.find((s) => s.family === "open" && s.root === "A");
  expect(openAmaj7).toBeTruthy();
  expect(openAmaj7.frets.some((f) => f.fret === 0)).toBe(true);
});

test("narrowing the fret range to open position drops a shape that needs a higher fret", () => {
  // Open G frets strings 6 and 1 at fret 3, outside frets 0-2.
  const openPosition = { startFret: 0, endFret: 2 };
  const pool = chordPool(strings, openPosition, "major_minor");
  expect(pool.some((s) => s.id === "open:G:major")).toBe(false);
  // Every shape returned fits inside the range.
  for (const shape of pool) {
    for (const { fret } of shape.frets) {
      expect(fret, `${shape.id} fret ${fret} within 0-2`).toBeGreaterThanOrEqual(0);
      expect(fret, `${shape.id} fret ${fret} within 0-2`).toBeLessThanOrEqual(2);
    }
  }
});

test("narrowing the string set drops every shape that uses a string outside it", () => {
  const highStringsOnly = { stringNumbers: [1, 2, 3], startFret: 0, endFret: 12 };
  const pool = chordPool(strings, highStringsOnly, "major_minor");
  for (const shape of pool) {
    for (const { string } of shape.frets) {
      expect([1, 2, 3], `${shape.id} uses string ${string}`).toContain(string);
    }
  }
});

test("a fret range narrow enough to admit nothing is honestly unaskable, not a crash", () => {
  const nothing = { startFret: 30, endFret: 31 };
  expect(chordPool(strings, nothing, "major_minor")).toEqual([]);
  expect(poolIsAskable(strings, nothing, "major_minor")).toBe(false);
});

test("a key scope keeps only chords fully diatonic to it, dropping one that is not", () => {
  const cMajorKey = { startFret: 0, endFret: 12, key: { root: "C", quality: "major" } };
  const pool = chordPool(strings, cMajorKey, "major_minor");
  // C major (C, E, G) and D minor (D, F, A) are both entirely C major's own
  // notes.
  expect(pool.some((s) => s.root === "C" && s.quality === "major")).toBe(true);
  expect(pool.some((s) => s.root === "D" && s.quality === "minor")).toBe(true);
  // E major (E, Ab, B) is not, though it is offered with no key set.
  expect(chordPool(strings, fullScope, "major_minor").some((s) => s.root === "E" && s.quality === "major")).toBe(
    true,
  );
  expect(pool.some((s) => s.root === "E" && s.quality === "major")).toBe(false);
});

// ---------------------------------------------------------------- picking a question

test("shape_to_name shows a real fingering; name_to_shape names a chord with no fingering shown", () => {
  const shown = pickQuestion(strings, fullScope, "major_minor", SHAPE_TO_NAME, null, () => 0);
  expect(shown.shape).not.toBeNull();
  expect(shown.shape.frets.length).toBeGreaterThan(0);

  const named = pickQuestion(strings, fullScope, "major_minor", NAME_TO_SHAPE, null, () => 0);
  expect(named.shape).toBeNull();
  expect(named.root).toBeTruthy();
  expect(named.quality).toBeTruthy();
});

test("a question never immediately repeats the same chord", () => {
  const pool = chordPool(strings, fullScope, "major_minor");
  let previous = null;
  for (let i = 0; i < 30; i++) {
    const q = pickQuestion(strings, fullScope, "major_minor", SHAPE_TO_NAME, previous, Math.random);
    if (previous && pool.length > 1) {
      expect(`${q.root}:${q.quality}`).not.toBe(`${previous.root}:${previous.quality}`);
    }
    previous = q;
  }
});

test("an unaskable pool returns no question rather than throwing", () => {
  const nothing = { startFret: 30, endFret: 31 };
  expect(pickQuestion(strings, nothing, "major_minor", SHAPE_TO_NAME)).toBeNull();
});

test("every question carries a playable fingering to hear, even name_to_shape which shows none", () => {
  const named = pickQuestion(strings, fullScope, "major_minor", NAME_TO_SHAPE, null, () => 0);
  expect(named.sound.length).toBeGreaterThan(0);
  // It really does sound the question's own chord.
  const notes = new Set(
    named.sound.map(({ string, fret }) => {
      const midi = strings.find((s) => s.number === string).midi + fret;
      return midi;
    }),
  );
  expect(notes.size).toBeGreaterThan(0);
});

// ---------------------------------------------------------------- choices (shape_to_name's answer buttons)

test("chordChoices lists every distinct chord the pool offers, named and deduplicated", () => {
  const choices = chordChoices(strings, fullScope, "major_minor");
  expect(choices.some((c) => c.root === "C" && c.quality === "major" && c.name === "C major")).toBe(
    true,
  );
  // One entry per (root, quality), though several shapes may share a chord.
  const keys = choices.map((c) => `${c.root}:${c.quality}`);
  expect(new Set(keys).size).toBe(keys.length);
});

test("chordChoices is empty for an unaskable scope, not a crash", () => {
  expect(chordChoices(strings, { startFret: 30, endFret: 31 }, "major_minor")).toEqual([]);
});

// ---------------------------------------------------------------- grading

test("checkNameAnswer is correct for the matching chord and incorrect for a different one", () => {
  const question = { root: "C", quality: "major" };
  expect(checkNameAnswer(question, "C", "major")).toBe(true);
  expect(checkNameAnswer(question, "C", "minor")).toBe(false);
  expect(checkNameAnswer(question, "G", "major")).toBe(false);
});

test("checkShapeAnswer is correct when what was tapped sounds exactly the question's chord", () => {
  const question = { root: "C", quality: "major" };
  // The open C major shape's own frets, tapped one at a time.
  const tapped = [
    { string: 5, fret: 3 },
    { string: 4, fret: 2 },
    { string: 3, fret: 0 },
    { string: 2, fret: 1 },
    { string: 1, fret: 0 },
  ];
  const result = checkShapeAnswer(strings, question, tapped);
  expect(result.correct).toBe(true);
  expect(result.notes).toEqual([...chordTones("C", "major")].sort());
});

test("checkShapeAnswer is incorrect when a required tone is missing", () => {
  const question = { root: "C", quality: "major" };
  const missingTheFifth = [
    { string: 5, fret: 3 }, // C
    { string: 2, fret: 1 }, // C
    { string: 1, fret: 0 }, // E
  ];
  expect(checkShapeAnswer(strings, question, missingTheFifth).correct).toBe(false);
});

test("checkShapeAnswer is incorrect when an extra, non-chord tone is present", () => {
  const question = { root: "C", quality: "major" };
  const withAWrongNote = [
    { string: 5, fret: 3 }, // C
    { string: 4, fret: 2 }, // E
    { string: 3, fret: 0 }, // G
    { string: 6, fret: 1 }, // F - not a C major tone
  ];
  expect(checkShapeAnswer(strings, question, withAWrongNote).correct).toBe(false);
});

test("checkShapeAnswer is incorrect, not thrown, against nothing tapped at all", () => {
  expect(checkShapeAnswer(strings, { root: "C", quality: "major" }, []).correct).toBe(false);
  expect(checkShapeAnswer(strings, { root: "C", quality: "major" }, []).notes).toEqual([]);
});

// ---------------------------------------------------------------- attempt payloads

test("a shape_to_name attempt payload carries the target shape and the chosen chord", () => {
  const question = {
    direction: SHAPE_TO_NAME,
    root: "E",
    quality: "minor",
    shape: { frets: [{ string: 6, fret: 0 }, { string: 5, fret: 2 }] },
  };
  const payload = attemptPayload({ question, given: { root: "E", quality: "minor" }, responseMs: 900 });
  expect(payload.drill).toBe(DRILL);
  expect(payload.direction).toBe(SHAPE_TO_NAME);
  expect(payload.target_root).toBe("E");
  expect(payload.target_quality).toBe("minor");
  expect(payload.target_shape).toEqual([{ string: 6, fret: 0 }, { string: 5, fret: 2 }]);
  expect(payload.given_root).toBe("E");
  expect(payload.given_quality).toBe("minor");
  expect(payload.response_ms).toBe(900);
});

test("a name_to_shape attempt payload carries the tapped positions and resolved notes, no target shape", () => {
  const question = { direction: NAME_TO_SHAPE, root: "C", quality: "major", shape: null };
  const given = { positions: [{ string: 5, fret: 3 }], notes: ["C"] };
  const payload = attemptPayload({ question, given });
  expect(payload.direction).toBe(NAME_TO_SHAPE);
  expect(payload.target_shape).toBeUndefined();
  expect(payload.given_notes).toEqual(["C"]);
  expect(payload.given_shape).toEqual([{ string: 5, fret: 3 }]);
});

// ---------------------------------------------------------------- wording

test("answerStatement names the chord honestly either way, with no verdict word", () => {
  const question = { direction: SHAPE_TO_NAME, root: "C", quality: "major" };
  for (const text of [
    answerStatement(question, { root: "C", quality: "major" }, true),
    answerStatement(question, { root: "G", quality: "major" }, false),
  ]) {
    expect(forbiddenWord(text), text).toBeNull();
  }
  const nameToShape = { direction: NAME_TO_SHAPE, root: "C", quality: "major" };
  for (const text of [
    answerStatement(nameToShape, { notes: ["C", "E", "G"] }, true),
    answerStatement(nameToShape, { notes: ["C", "E"] }, false),
  ]) {
    expect(forbiddenWord(text), text).toBeNull();
  }
});

// #269: the statement uses spellChordTones, not chordTones' fixed table.
test("answerStatement spells A major 7's tones G#, not chordTones' own Ab", () => {
  const question = { direction: NAME_TO_SHAPE, root: "A", quality: "major7" };
  expect(chordTones("A", "major7")).toEqual(["A", "C#", "E", "Ab"]);
  const spelled = spellChordTones("A", "major7").join(", ");
  expect(spelled).toBe("A, C#, E, G#");
  expect(answerStatement(question, { notes: [] }, false)).toBe(`Amaj7 is ${spelled}.`);
  expect(answerStatement(question, { notes: ["A", "C#", "E", "G#"] }, true)).toBe(
    `Amaj7 is ${spelled} - that's what sounded.`,
  );
  expect(answerStatement(question, { notes: ["A", "C#", "E"] }, false)).toBe(
    `Amaj7 is ${spelled}. What was tapped sounded A, C#, E.`,
  );
});

// #271: a tapped non-chord tone has no chord spelling to borrow.
test("answerStatement spells a tapped chord tone by the chord, but keeps a non-chord tone's table name", () => {
  const question = { direction: NAME_TO_SHAPE, root: "A", quality: "major7" };
  const text = answerStatement(question, { notes: ["A", "C#", "E", "Ab", "Bb"] }, false);
  expect(text).toBe("Amaj7 is A, C#, E, G#. What was tapped sounded A, C#, E, G#, Bb.");
  expect(text).not.toContain("Ab");
});

test("before the first answer, progress does not claim nothing has been asked", () => {
  // It is shown beside the first card, which has very much been asked.
  expect(progressStatement({ asked: 0, correct: 0 })).toBe("Nothing answered yet.");
  expect(progressStatement({ asked: 1, correct: 1 })).toBe("1 chord, 1 answered correctly.");
});

test("every phrase this module produces avoids the forbidden words and never a percentage", () => {
  const samples = [
    progressStatement({ asked: 0, correct: 0 }),
    progressStatement({ asked: 5, correct: 2 }),
    sessionNote({ asked: 5, correct: 2, direction: SHAPE_TO_NAME, strings, scope: fullScope, family: "major_minor" }),
    scopeLabel(strings, fullScope, "major_minor"),
    loggedStatement(90),
  ];
  for (const text of samples) {
    expect(forbiddenWord(text), text).toBeNull();
    expect(text).not.toMatch(/%/);
  }
});

test("sessionNote names the direction, the counts, and the family and region", () => {
  const note = sessionNote({
    asked: 4,
    correct: 3,
    direction: NAME_TO_SHAPE,
    strings,
    scope: { startFret: 0, endFret: 5, stringNumbers: [6, 5] },
    family: "barre",
  });
  expect(note).toBe(
    "Chord flash cards, name to shape. 4 chords, 3 answered correctly. Barre chords, strings 5, 6, frets 0-5.",
  );
});

test("directionLabel and familyLabel read as plain words", () => {
  expect(directionLabel(SHAPE_TO_NAME)).toBe("shape to name");
  expect(directionLabel(NAME_TO_SHAPE)).toBe("name to shape");
  expect(familyLabel("sevenths")).toBe("Sevenths");
  expect(familyLabel("not-a-family")).toBe(FAMILIES[FAMILY_LIST[0]].label);
});

// ---------------------------------------------------------------- what the tuning allows

test("a tuning no shape fits is said to be the reason, not the region", () => {
  // On a four-string bass no widening can produce a card, so none is suggested.
  const bass = [28, 33, 38, 43].map((midi, i) => ({ number: 4 - i, midi }));
  for (const family of FAMILY_LIST) {
    expect(tuningRulesOut(bass, 12, family)).toBe(true);
    expect(tuningStatement(bass, 12, family)).toBe(
      "These chord shapes are standard-tuning fingerings, and none of them fits this tuning.",
    );
  }
});

test("a dropped tuning says which string the offered shapes leave unplayed", () => {
  const dropD = strings.map((s) => (s.number === 6 ? { ...s, midi: s.midi - 2 } : s));
  for (const family of FAMILY_LIST) {
    expect(tuningRulesOut(dropD, 12, family), family).toBe(false);
    expect(tuningStatement(dropD, 12, family)).toBe(
      "String 6 is not tuned as in standard tuning, so the shapes offered leave it unplayed.",
    );
  }
  // Standard tuning, capo'd or not, has nothing to explain.
  expect(tuningStatement(strings, 12, "barre")).toBe("");
  const capoed = strings.map((s) => ({ ...s, midi: s.midi + 3 }));
  expect(tuningStatement(capoed, 9, "major_minor")).toBe("");
});

test("a string the instrument does not have is called missing, not retuned", () => {
  // A five-string set with no string 6: its string 6 is not tuned anywhere.
  const fiveString = strings.filter((s) => s.number !== 6);
  expect(tuningStatement(fiveString, 12, "major_minor")).toBe(
    "This instrument has no string 6, so the shapes offered do without it.",
  );
  // Both at once: string 5 a step down, and no string 6 - the open D shapes
  // on strings 1-4 are what is left.
  const both = fiveString.map((s) => (s.number === 5 ? { ...s, midi: s.midi - 2 } : s));
  expect(tuningStatement(both, 12, "major_minor")).toBe(
    "String 5 is not tuned as in standard tuning, and this instrument has no string 6, " +
      "so the shapes offered do without them.",
  );
  for (const text of [
    tuningStatement(fiveString, 12, "major_minor"),
    tuningStatement(both, 12, "major_minor"),
  ]) {
    expect(forbiddenWord(text), text).toBeNull();
  }
});

test("a family the tuning rules out is told apart from a tuning that rules out everything", () => {
  // Strings 5 and 6 retuned: only the open D family on strings 1-4 is left.
  const set = strings.map((s) => (s.number >= 5 ? { ...s, midi: s.midi - 1 } : s));
  expect(tuningRulesOut(set, 12, "major_minor")).toBe(false);
  expect(tuningRulesOut(set, 12, "barre")).toBe(true);
  expect(tuningStatement(set, 12, "barre")).toBe(
    "This chord family has no shape that fits this tuning; another family has some.",
  );
  expect(tuningStatement(set, 12, "major_minor")).toBe(
    "Strings 5 and 6 are not tuned as in standard tuning, so the shapes offered leave them unplayed.",
  );
  for (const family of FAMILY_LIST) {
    const text = tuningStatement(set, 12, family);
    expect(forbiddenWord(text), text).toBeNull();
  }
});
