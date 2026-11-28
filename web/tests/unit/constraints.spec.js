// The constraint model (#26), called directly: string set, fret range, key
// filter, and the group scope a chord shape's notes are checked against.
import { expect, test } from "@playwright/test";

import { forbiddenWord } from "../../src/lib/practice.js";
import { defaultStrings } from "../../src/lib/trainer/neck.js";
import {
  KEY_QUALITIES,
  fitFretRange,
  fitStringSelection,
  fittedRangeStatement,
  fittedStringsStatement,
  fretInScope,
  groupInScope,
  keyNotes,
  noteInScope,
  positionInScope,
  presetFromScope,
  scopeFromPreset,
  scopeIsAskable,
  scopeLabel,
  scopePositions,
  stringInScope,
} from "../../src/lib/trainer/constraints.js";

const strings = defaultStrings();


test("the full scope covers every string across the fret range", () => {
  const pool = scopePositions(strings, { startFret: 0, endFret: 12 });
  expect(pool.length).toBe(6 * 13);
  expect(new Set(pool.map((p) => p.string))).toEqual(new Set([1, 2, 3, 4, 5, 6]));
});

test("narrowing to particular strings narrows the pool to exactly those", () => {
  const pool = scopePositions(strings, { stringNumbers: [6, 1], startFret: 0, endFret: 5 });
  expect(new Set(pool.map((p) => p.string))).toEqual(new Set([6, 1]));
});

test("an empty stringNumbers list means no filter, not 'select nothing'", () => {
  const full = scopePositions(strings, { startFret: 0, endFret: 3 });
  const empty = scopePositions(strings, { stringNumbers: [], startFret: 0, endFret: 3 });
  expect(empty).toEqual(full);
});

test("a fret range that excludes everything asks nothing - degenerate, not a crash", () => {
  expect(scopeIsAskable(strings, { startFret: 20, endFret: 3 })).toBe(false);
  expect(scopePositions(strings, { startFret: 20, endFret: 3 })).toEqual([]);
});

test("stringInScope and fretInScope agree with scopePositions on individual positions", () => {
  const scope = { stringNumbers: [6, 5], startFret: 2, endFret: 4 };
  expect(stringInScope(6, scope)).toBe(true);
  expect(stringInScope(3, scope)).toBe(false);
  expect(fretInScope(3, scope)).toBe(true);
  expect(fretInScope(5, scope)).toBe(false);
});


test("keyNotes names the diatonic pitch classes of a major and a minor key", () => {
  expect(keyNotes("C", "major")).toEqual(["C", "D", "E", "F", "G", "A", "B"]);
  expect(keyNotes("G", "major")).toEqual(["G", "A", "B", "C", "D", "E", "F#"]);
  expect(keyNotes("A", "minor")).toEqual(["A", "B", "C", "D", "E", "F", "G"]);
    // Every key has seven distinct notes, both qualities, all twelve roots.
  for (const root of ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]) {
    for (const quality of Object.keys(KEY_QUALITIES)) {
      const notes = keyNotes(root, quality);
      expect(notes, `${root} ${quality}`).toHaveLength(7);
      expect(new Set(notes).size, `${root} ${quality} has no repeated note`).toBe(7);
      expect(notes[0], `${root} ${quality} starts on its own root`).toBe(root);
    }
  }
});

test("an unknown root or quality is refused with null, not a guess", () => {
  expect(keyNotes("H", "major")).toBeNull();
  expect(keyNotes("C", "dorian")).toBeNull();
});

test("noteInScope allows every note with no key set, and only the key's notes with one", () => {
  expect(noteInScope("F#", {})).toBe(true);
  const scope = { key: { root: "C", quality: "major" } };
  expect(noteInScope("E", scope)).toBe(true);
  expect(noteInScope("Eb", scope)).toBe(false);
});

test("a key scope narrows scopePositions to only the notes of that key", () => {
  const scope = { key: { root: "C", quality: "major" }, startFret: 0, endFret: 12 };
  const pool = scopePositions(strings, scope);
  expect(pool.length).toBeGreaterThan(0);
  const inKey = new Set(keyNotes("C", "major"));
  for (const p of pool) expect(inKey.has(p.note), `${p.note} in C major`).toBe(true);
    // A key sharing no note with the strings in range leaves nothing to ask.
  expect(
    scopeIsAskable(strings, { key: { root: "C", quality: "major" }, startFret: 1, endFret: 0 }),
  ).toBe(false);
});

test("positionInScope is the single test every dimension reduces to at once", () => {
  const scope = { stringNumbers: [6], startFret: 0, endFret: 3, key: { root: "E", quality: "minor" } };
  // String 6 open is E - in the string set, in range, and in E minor.
  expect(positionInScope(6, 0, "E", scope)).toBe(true);
  // Right string and range, wrong key (C# is not in E minor).
  expect(positionInScope(6, 1, "F", scope)).toBe(false);
  // Right note and range, wrong string.
  expect(positionInScope(5, 0, "A", scope)).toBe(false);
});


test("scopeLabel states a narrowed scope and stays quiet about the default one", () => {
  const label = scopeLabel(strings, { stringNumbers: [6, 5], startFret: 0, endFret: 3 });
  expect(label).toBe("strings 5, 6, frets 0-3");
  const full = scopeLabel(strings, { startFret: 0, endFret: 12 });
  expect(full).toBe("frets 0-12");
  expect(full).not.toContain("string");
});

test("scopeLabel names the key when one is set", () => {
  const label = scopeLabel(strings, {
    startFret: 0,
    endFret: 12,
    key: { root: "G", quality: "major" },
  });
  expect(label).toBe("frets 0-12, key of G major");
});


test("groupInScope requires every member of the group inside the scope, and a group of one", () => {
  const scope = { stringNumbers: [5, 4, 3], startFret: 0, endFret: 3 };
  const cMajorTriadOpenish = [
    { string: 5, fret: 3, note: "C" },
    { string: 4, fret: 2, note: "E" },
    { string: 3, fret: 0, note: "G" },
  ];
  expect(groupInScope(cMajorTriadOpenish, scope)).toBe(true);
    // One member outside the string set breaks the whole group.
  const withOneOutside = [...cMajorTriadOpenish, { string: 1, fret: 0, note: "E" }];
  expect(groupInScope(withOneOutside, scope)).toBe(false);
});

test("an empty group is never in scope - a shape with nothing fretted is not a shape", () => {
  expect(groupInScope([], { startFret: 0, endFret: 12 })).toBe(false);
});

// Named scopes (#236): the live scope and the stored preset row translate both
// ways without loss; they differ only on an unfiltered string set.

test("a scope with every dimension set survives the round trip through a preset row", () => {
  const scope = {
    startFret: 5,
    endFret: 9,
    stringNumbers: [3, 1, 2],
    key: { root: "G", quality: "minor" },
  };
  const row = presetFromScope("Middle of the neck", strings, scope);
  expect(row).toEqual({
    name: "Middle of the neck",
    start_fret: 5,
    end_fret: 9,
        // Sorted, so two presets compare without sorting first.
    strings: [1, 2, 3],
    key_root: "G",
    key_quality: "minor",
  });
  expect(scopeFromPreset({ ...row, id: 1 })).toEqual({
    startFret: 5,
    endFret: 9,
    stringNumbers: [1, 2, 3],
    key: { root: "G", quality: "minor" },
  });
});

test("an unfiltered string set is stored by naming every string, never as an empty set", () => {
    // A live scope's empty stringNumbers means "no filter"; a saved row spells
    // the strings out, as empty would look like a failed write.
  const named = presetFromScope("Everything", strings, { startFret: 0, endFret: 12 });
  expect(named.strings).toEqual([1, 2, 3, 4, 5, 6]);
  expect(
    presetFromScope("Everything", strings, { startFret: 0, endFret: 12, stringNumbers: [] })
      .strings,
  ).toEqual([1, 2, 3, 4, 5, 6]);
    // And it still offers every position the unscoped neck does.
  const restored = scopeFromPreset(named);
  expect(scopePositions(strings, restored).length).toBe(
    scopePositions(strings, { startFret: 0, endFret: 12 }).length,
  );
});

test("a scope with no key stores two nulls, and comes back with no key at all", () => {
  const row = presetFromScope("Open position", strings, { startFret: 0, endFret: 3 });
  expect(row.key_root).toBeNull();
  expect(row.key_quality).toBeNull();
  const restored = scopeFromPreset(row);
    // Not `key: null`: noteInScope reads both alike, but the object shapes would
    // differ from a fresh scope.
  expect("key" in restored).toBe(false);
  expect(noteInScope("C#", restored)).toBe(true);
});

test("a key whose quality was left implicit is stored as major rather than as nothing", () => {
    // A live scope may omit the key quality (read as major); the server refuses
    // key_root without key_quality, so the default is written here.
  const row = presetFromScope("Key of D", strings, {
    startFret: 0,
    endFret: 12,
    key: { root: "D" },
  });
  expect(row.key_quality).toBe("major");
  expect(scopeFromPreset(row).key).toEqual({ root: "D", quality: "major" });
});

test("a restored preset narrows the position pool exactly as the scope it was saved from did", () => {
    // Practising a saved scope is practising what was saved.
  const scope = {
    startFret: 5,
    endFret: 7,
    stringNumbers: [6, 5],
    key: { root: "A", quality: "minor" },
  };
  const before = scopePositions(strings, scope);
  const after = scopePositions(
    strings,
    scopeFromPreset(presetFromScope("A minor box", strings, scope)),
  );
  expect(after.length).toBe(before.length);
  expect(before.length).toBeGreaterThan(0);
  expect(after.map((p) => `${p.string}:${p.fret}`).sort()).toEqual(
    before.map((p) => `${p.string}:${p.fret}`).sort(),
  );
});

test("nothing at all is not a preset - scopeFromPreset says so rather than inventing a scope", () => {
  expect(scopeFromPreset(null)).toBeNull();
  expect(scopeFromPreset(undefined)).toBeNull();
});


test("a fret range reaching past the drawn neck keeps the part that is on it", () => {
  // A scope saved on a 22-fret guitar, applied to the 12-fret fallback.
  const fitted = fitFretRange({ startFret: 3, endFret: 20 }, 12);
  expect(fitted).toEqual({ startFret: 3, endFret: 12, outside: false });
  const pool = scopePositions(strings, fitted);
  expect(pool.length).toBeGreaterThan(0);
  expect(Math.max(...pool.map((p) => p.fret))).toBeLessThanOrEqual(12);
  // A range that already fits is returned as it was.
  expect(fitFretRange({ startFret: 3, endFret: 7 }, 12)).toEqual({
    startFret: 3, endFret: 7, outside: false,
  });
    // A start past the end stays an empty range, not "repaired".
  expect(fitFretRange({ startFret: 9, endFret: 4 }, 12)).toEqual({
    startFret: 9, endFret: 4, outside: false,
  });
  // A neck with no frets above the capo has only the open strings.
  expect(fitFretRange({ startFret: 0, endFret: 12 }, 0)).toEqual({
    startFret: 0, endFret: 0, outside: false,
  });
});

test("a fret range wholly past the drawn neck becomes the whole neck, not its last fret", () => {
    // Frets 15 to 22 don't exist on a 12-fret neck: fall back to the whole neck,
    // not a lone fret 12 nobody chose.
  expect(fitFretRange({ startFret: 15, endFret: 22 }, 12)).toEqual({
    startFret: 0, endFret: 12, outside: true,
  });
  expect(fitFretRange({ startFret: 13, endFret: 13 }, 12).outside).toBe(true);
  expect(fitFretRange({ startFret: 12, endFret: 22 }, 12).outside).toBe(false);
});

test("what is said about a fitted range names the neck and the range, and a dropped scope", () => {
  const cut = fitFretRange({ startFret: 3, endFret: 20 }, 12);
  const plain = fittedRangeStatement(12, { startFret: 3, endFret: 20 }, cut);
  expect(plain).toBe("This is a 12-fret neck, so the fret range is now 3 to 12.");
  const dropped = fittedRangeStatement(12, { startFret: 3, endFret: 20 }, cut, true);
  expect(dropped).toContain("no longer the one in use");

  const away = { startFret: 15, endFret: 22 };
  const outside = fitFretRange(away, 12);
  const scope = fittedRangeStatement(12, away, outside, true);
  expect(scope).toBe(
    "This saved scope covers frets 15 to 22, past the end of this 12-fret neck. " +
      "The whole neck is in use instead of the saved scope.",
  );
  const hand = fittedRangeStatement(12, away, outside, false);
  expect(hand).toBe(
    "The range set, frets 15 to 22, is past the end of this 12-fret neck, so the whole neck is in use instead.",
  );
  for (const text of [plain, dropped, scope, hand]) expect(forbiddenWord(text), text).toBeNull();
});

test("a string selection drops the strings the instrument does not have, and says so", () => {
  // `strings` is the six-string fallback.
  expect(fitStringSelection([1, 2, 6], strings)).toEqual({ stringNumbers: [1, 2, 6], missing: [], everyString: false });
  const seven = fitStringSelection([8, 1, 7], strings);
  expect(seven).toEqual({ stringNumbers: [1], missing: [7, 8], everyString: false });
  const none = fitStringSelection([7], strings);
  expect(none).toEqual({ stringNumbers: strings.map((s) => s.number), missing: [7], everyString: true });

  const one = fittedStringsStatement(6, fitStringSelection([1, 7], strings), true);
  expect(one).toBe(
    "This saved scope names string 7, which this 6-string instrument does not have, so it is left out. " +
      "The saved scope is no longer the one in use.",
  );
  const two = fittedStringsStatement(6, seven, false);
  expect(two).toBe("This 6-string instrument has no strings 7 and 8, so they are left out.");
  const scope = fittedStringsStatement(6, none, true);
  expect(scope).toBe(
    "This saved scope names string 7, which this 6-string instrument does not have. " +
      "Every string is in use instead of the saved scope.",
  );
  const hand = fittedStringsStatement(6, none, false);
  expect(hand).toBe("This 6-string instrument has no string 7, so every string is in use instead.");
  for (const text of [one, two, scope, hand]) expect(forbiddenWord(text), text).toBeNull();
});
