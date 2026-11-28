// Chord flash cards, both directions (#28), pure. Grading compares pitch-class sets
// either way, so a built shape is graded on what its frets sound in this tuning.
import { countOrNone, formatDuration } from "../practice.js";
import { chordName, chordTones, chordsMatch, spellChordTones } from "./chord-theory.js";
import { allShapes, shapeMatchesChord, shapeNotes, standardTuningMatch } from "./chord-shapes.js";
import { groupInScope, keyNotes, scopeLabel as regionLabel } from "./constraints.js";
import { DEFAULT_FRET_COUNT, noteAt, pitchClass } from "./neck.js";

export const SHAPE_TO_NAME = "shape_to_name";
export const NAME_TO_SHAPE = "name_to_shape";
export const DIRECTIONS = [SHAPE_TO_NAME, NAME_TO_SHAPE];

export const DRILL = "chord_flashcards";

// Presets of qualities and shape families together (#28), rather than two
// axes for the player to reconcile.
export const FAMILIES = {
  major_minor: {
    label: "Major & minor",
    qualities: ["major", "minor"],
    shapeFamilies: ["open"],
  },
  sevenths: {
    label: "Sevenths",
    // Open shapes plus E/A-form barres of all three, so every root has each
    // (#252, #261).
    qualities: ["dominant7", "minor7", "major7"],
    shapeFamilies: [
      "open",
      "barre-e-dominant7",
      "barre-a-dominant7",
      "barre-e-minor7",
      "barre-a-minor7",
      "barre-e-major7",
      "barre-a-major7",
    ],
  },
  barre: {
    label: "Barre chords",
    qualities: ["major", "minor"],
    shapeFamilies: ["barre-e-major", "barre-e-minor", "barre-a-major", "barre-a-minor"],
  },
};

export const FAMILY_LIST = Object.keys(FAMILIES);

/** How the direction reads in a sentence. */
export function directionLabel(direction) {
  return direction === NAME_TO_SHAPE ? "name to shape" : "shape to name";
}

/** How a family preset reads in a sentence. */
export function familyLabel(family) {
  return FAMILIES[family]?.label ?? FAMILIES[FAMILY_LIST[0]].label;
}

/** A shape's fretted positions with the note each sounds, for groupInScope. */
function shapeFretsWithNotes(strings, shape) {
  return (shape?.frets ?? [])
    .map(({ string, fret }) => {
      const midi = noteAt(strings, string, fret);
      return midi == null ? null : { string, fret, note: pitchClass(midi) };
    })
    .filter(Boolean);
}

/** Whether every tone of a chord is in the key, not merely its root. True
 * with no key. */
function chordInKey(root, quality, key) {
  if (!key) return true;
  const notes = keyNotes(key.root, key.quality ?? "major");
  const tones = chordTones(root, quality);
  if (!notes || !tones) return false;
  const set = new Set(notes);
  return tones.every((t) => set.has(t));
}

/** Every shape a scope and family preset allow: the preset's qualities and
 * families, chords inside the key, and shapes entirely inside the region. */
export function chordPool(strings, scope = {}, family = FAMILY_LIST[0]) {
  const preset = FAMILIES[family] ?? FAMILIES[FAMILY_LIST[0]];
  const maxFret = Math.max(0, Number(scope.endFret ?? DEFAULT_FRET_COUNT));
  return allShapes(strings, { maxFret })
    .filter((s) => preset.shapeFamilies.includes(s.family) && preset.qualities.includes(s.quality))
    .filter((s) => chordInKey(s.root, s.quality, scope.key))
    .filter((s) => groupInScope(shapeFretsWithNotes(strings, s), scope));
}

/** Whether a scope and family preset have anything to ask about. */
export function poolIsAskable(strings, scope, family) {
  return chordPool(strings, scope, family).length > 0;
}

/** Whether the tuning alone, on `fretCount` frets, leaves a family with no
 * shapes: widening the scope can't help then. */
export function tuningRulesOut(strings, fretCount, family) {
  return !poolIsAskable(strings, { startFret: 0, endFret: fretCount }, family);
}

/** "string 6", "strings 5 and 6", "strings 4, 5 and 6". */
function stringsNamed(numbers) {
  if (numbers.length === 1) return `string ${numbers[0]}`;
  const head = numbers.slice(0, -1).join(", ");
  return `strings ${head} and ${numbers[numbers.length - 1]}`;
}

function capitalised(text) {
  return text[0].toUpperCase() + text.slice(1);
}

/** What to say when the tuning rules out shapes that play a retuned or missing string, or "". */
export function tuningStatement(strings, fretCount, family) {
  const { retuned, missing } = standardTuningMatch(strings);
  if (!retuned.length && !missing.length) return "";
  if (FAMILY_LIST.every((f) => tuningRulesOut(strings, fretCount, f))) {
    return "These chord shapes are standard-tuning fingerings, and none of them fits this tuning.";
  }
  if (tuningRulesOut(strings, fretCount, family)) {
    return "This chord family has no shape that fits this tuning; another family has some.";
  }
  const parts = [];
  if (retuned.length) {
    const verb = retuned.length === 1 ? "is" : "are";
    parts.push(`${stringsNamed(retuned)} ${verb} not tuned as in standard tuning`);
  }
  if (missing.length) parts.push(`this instrument has no ${stringsNamed(missing)}`);
  const one = retuned.length + missing.length === 1;
  const ending = missing.length
    ? `the shapes offered do without ${one ? "it" : "them"}.`
    : `the shapes offered leave ${one ? "it" : "them"} unplayed.`;
  return `${capitalised(parts.join(", and "))}, so ${ending}`;
}

/** Every distinct chord (root and quality) the pool offers, named and sorted:
 * shape_to_name's answer buttons. */
export function chordChoices(strings, scope, family) {
  const seen = new Map();
  for (const shape of chordPool(strings, scope, family)) {
    const key = `${shape.root}:${shape.quality}`;
    if (!seen.has(key)) {
      seen.set(key, { root: shape.root, quality: shape.quality, name: chordName(shape.root, shape.quality) });
    }
  }
  return [...seen.values()].sort((a, b) => a.name.localeCompare(b.name));
}

/** "Major & minor, strings 1-6, frets 0-3": the family and the scope. */
export function scopeLabel(strings, scope, family) {
  return `${familyLabel(family)}, ${regionLabel(strings, scope)}`;
}

/** The next question, never the chord just asked (in any shape). Null when the
 * pool is empty. */
export function pickQuestion(strings, scope, family, direction, previous = null, rand = Math.random) {
  const pool = chordPool(strings, scope, family);
  if (!pool.length) return null;
  const eligible = previous
    ? pool.filter((s) => !chordsMatch(s.root, s.quality, previous.root, previous.quality))
    : pool;
  const from = eligible.length ? eligible : pool;
  const shape = from[Math.min(from.length - 1, Math.floor(rand() * from.length))];
  return {
    direction,
    root: shape.root,
    quality: shape.quality,
    shape: direction === SHAPE_TO_NAME ? shape : null,
    // Positions for "hear it" (#28), in either direction.
    sound: shape.frets,
  };
}

/** shape_to_name: whether the chosen chord has the shown chord's tones. */
export function checkNameAnswer(question, givenRoot, givenQuality) {
  return chordsMatch(question.root, question.quality, givenRoot, givenQuality);
}

/** name_to_shape: whether `tapped` ([{string, fret}]) sounds exactly the
 * chord's tones in this tuning. Returns `{ correct, notes }` sounded. */
export function checkShapeAnswer(strings, question, tapped) {
  const positions = tapped ?? [];
  const notes = [...new Set(shapeNotes(strings, { frets: positions }))].sort();
  const correct = positions.length > 0
    && shapeMatchesChord(strings, { frets: positions }, question.root, question.quality);
  return { correct, notes };
}

/** The row to POST to /api/trainer/chord-attempts for one answer. No grading
 * here: the server computes `correct`. */
export function attemptPayload({ sessionId = null, question, given, responseMs = null }) {
  const base = {
    session_id: sessionId,
    drill: DRILL,
    direction: question.direction,
    target_root: question.root,
    target_quality: question.quality,
    response_ms: responseMs ?? null,
  };
  if (question.direction === SHAPE_TO_NAME) {
    return {
      ...base,
      target_shape: question.shape ? question.shape.frets.map(({ string, fret }) => ({ string, fret })) : null,
      given_root: given.root,
      given_quality: given.quality,
    };
  }
  return {
    ...base,
    given_notes: given.notes,
    given_shape: (given.positions ?? []).map(({ string, fret }) => ({ string, fret })),
  };
}

/** What to say about the answer, with no verdict word. Tones are spelled for the chord
 * (#269), and a tapped chord tone borrows that spelling. */
export function answerStatement(question, given, correct) {
  const name = chordName(question.root, question.quality);
  if (question.direction === SHAPE_TO_NAME) {
    const givenName = chordName(given.root, given.quality);
    return correct ? `That shape is ${name}.` : `That shape is ${name}. You named ${givenName ?? "nothing"}.`;
  }
  const tones = chordTones(question.root, question.quality);
  const spelledTones = spellChordTones(question.root, question.quality);
  const spelled = spelledTones.join(", ");
  if (!given.notes?.length) return `${name} is ${spelled}.`;
  if (correct) return `${name} is ${spelled} - that's what sounded.`;
  const spellingByPitchClass = new Map(tones.map((tone, i) => [tone, spelledTones[i]]));
  const tapped = given.notes.map((note) => spellingByPitchClass.get(note) ?? note).join(", ");
  return `${name} is ${spelled}. What was tapped sounded ${tapped}.`;
}

/** How the drill has gone: two counts, no percentage. */
export function progressStatement({ asked = 0, correct = 0 } = {}) {
  const total = Math.max(0, Math.floor(Number(asked) || 0));
  if (!total) return "Nothing answered yet.";
  const questions = total === 1 ? "1 chord" : `${total} chords`;
  return `${questions}, ${countOrNone(correct)} answered correctly.`;
}

/** The session's free-text `note`. `scope: null` (a session with a preset id,
 * #236) drops the region but keeps the family, which a preset doesn't hold. */
export function sessionNote({ asked = 0, correct = 0, direction, strings, scope, family } = {}) {
  const summary = `Chord flash cards, ${directionLabel(direction)}. ${progressStatement({ asked, correct })}`;
  if (scope === null) return `${summary} ${familyLabel(family)}.`;
  return `${summary} ${scopeLabel(strings, scope, family)}.`;
}

/** What was logged, said back once the drill has stopped. */
export function loggedStatement(seconds) {
  return `${formatDuration(seconds)} of chord practice is in your practice history.`;
}
