// Which positions get answered incorrectly (#235), grouped client-side from
// GET /api/trainer/attempts?correct=false. Counts only, never a rate.

/** Only position_to_note rows have a target position; it is null otherwise. */
function hasTargetPosition(attempt) {
  return attempt?.target_string != null && attempt?.target_fret != null;
}

/** Incorrect attempts grouped by target position, largest count first, ties
 * by string then fret. */
export function positionCounts(attempts, { limit = 5 } = {}) {
  const counts = new Map();
  for (const attempt of attempts ?? []) {
    if (!hasTargetPosition(attempt)) continue;
    const key = `${attempt.target_string}:${attempt.target_fret}`;
    const entry = counts.get(key) ?? {
      string: attempt.target_string,
      fret: attempt.target_fret,
      count: 0,
    };
    entry.count += 1;
    counts.set(key, entry);
  }
  return [...counts.values()]
    .sort((a, b) => b.count - a.count || a.string - b.string || a.fret - b.fret)
    .slice(0, Math.max(0, Math.floor(Number(limit) || 0)));
}

/** One position's line. */
export function positionStatement({ string, fret, count }) {
  const times = count === 1 ? "1 time" : `${count} times`;
  return `String ${string}, fret ${fret} - answered incorrectly ${times}.`;
}

/** What the panel says when there is nothing to group yet. */
export const NO_POSITIONS_STATEMENT = "Nothing has been answered incorrectly yet.";

/** The `limit` asked of GET /api/trainer/attempts: the server's
 * MAX_SESSION_LIMIT (practice.py), kept in step by hand. */
export const ATTEMPT_FETCH_LIMIT = 1000;

/** The line shown when the response was `truncated`. */
export function truncationStatement({ returned, total }) {
  return `Counted over the most recent ${returned} of ${total} incorrect answers.`;
}
