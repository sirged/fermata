// Fret to note, both directions (#27), pure: name a shown position's note, or find a
// named note. Scoping is constraints.js's (#26), re-exported here.
import { countOrNone, formatDuration } from "../practice.js";
import { scopeIsAskable, scopeLabel, scopePositions } from "./constraints.js";
import { noteAt, pitchClass } from "./neck.js";

export { scopeIsAskable, scopeLabel, scopePositions } from "./constraints.js";

export const POSITION_TO_NOTE = "position_to_note";
export const NOTE_TO_POSITION = "note_to_position";
export const DIRECTIONS = [POSITION_TO_NOTE, NOTE_TO_POSITION];

export const DRILL = "fret_to_note";

/** How the direction reads in a sentence. */
export function directionLabel(direction) {
  return direction === NOTE_TO_POSITION ? "note to position" : "position to note";
}

/** The next question, uniform over the scope and never the one just asked.
 * Null when the scope has nothing to ask. */
export function pickQuestion(strings, scope, direction, previous = null, rand = Math.random) {
  const pool = scopePositions(strings, scope);
  if (!pool.length) return null;

  if (direction === POSITION_TO_NOTE) {
    const eligible = previous
      ? pool.filter((p) => !(p.string === previous.string && p.fret === previous.fret))
      : pool;
    const from = eligible.length ? eligible : pool;
    const picked = from[Math.min(from.length - 1, Math.floor(rand() * from.length))];
    return { direction, string: picked.string, fret: picked.fret, note: picked.note };
  }

  const notes = [...new Set(pool.map((p) => p.note))];
  const eligible = previous ? notes.filter((n) => n !== previous.note) : notes;
  const from = eligible.length ? eligible : notes;
  const note = from[Math.min(from.length - 1, Math.floor(rand() * from.length))];
  return { direction, note, string: null, fret: null };
}

/** position-to-note: was the chosen note the one asked about. */
export function checkPositionAnswer(question, chosenNote) {
  return chosenNote === question.note;
}

/** note-to-position: the note the tapped position sounds in this tuning, and
 * whether it is the one asked for. */
export function checkTapAnswer(strings, question, tappedString, tappedFret) {
  const midi = noteAt(strings, tappedString, tappedFret);
  if (midi == null) return { correct: false, note: null };
  const note = pitchClass(midi);
  return { correct: note === question.note, note };
}

/** The row to POST to /api/trainer/attempts for one answer. `given.note` must
 * be resolved already; the server computes `correct`. */
export function attemptPayload({ sessionId = null, question, given, responseMs = null }) {
  const base = {
    session_id: sessionId,
    drill: DRILL,
    direction: question.direction,
    response_ms: responseMs ?? null,
  };
  if (question.direction === POSITION_TO_NOTE) {
    return {
      ...base,
      target_string: question.string,
      target_fret: question.fret,
      target_note: question.note,
      given_note: given.note,
    };
  }
  return {
    ...base,
    target_note: question.note,
    given_string: given.string,
    given_fret: given.fret,
    given_note: given.note,
  };
}

/** What to say about the answer: the note, and the position tapped. No verdict word. */
export function answerStatement(question, given, correct) {
  if (question.direction === POSITION_TO_NOTE) {
    const at = `String ${question.string}, fret ${question.fret} is ${question.note}.`;
    return correct ? at : `${at} You named ${given.note}.`;
  }
  const at = `String ${given.string}, fret ${given.fret} is ${given.note}.`;
  return correct ? at : `${at} ${question.note} is elsewhere on the neck.`;
}

/** How the drill has gone: two counts, no percentage. */
export function progressStatement({ asked = 0, correct = 0 } = {}) {
  const total = Math.max(0, Math.floor(Number(asked) || 0));
  if (!total) return "Nothing answered yet.";
  const questions = total === 1 ? "1 question" : `${total} questions`;
  return `${questions}, ${countOrNone(correct)} answered correctly.`;
}

/** The session's free-text `note`. `scope: null` (a session with a preset id,
 * #236) drops the scope, which the preset column already holds. */
export function sessionNote({ asked = 0, correct = 0, direction, strings, scope } = {}) {
  const summary = `Fret to note, ${directionLabel(direction)}. ${progressStatement({ asked, correct })}`;
  if (scope === null) return summary;
  return `${summary} ${scopeLabel(strings, scope)}.`;
}

/** What was logged, said back once the drill has stopped. */
export function loggedStatement(seconds) {
  return `${formatDuration(seconds)} of fretboard practice is in your practice history.`;
}
