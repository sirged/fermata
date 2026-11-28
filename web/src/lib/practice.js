// How practice is put into words, and which day a session belongs to. The words
// are the feature: state facts, never grade or compare periods, no severities.

import { barSpan, plural } from "./format.js";
import { wholeCount } from "./numbers.js";

/** Words that must never reach a person about their own practice. Matched as
 * whole words: "No practice recorded" must pass, so not as substrings. */
export const FORBIDDEN_WORDS = [
  "fail",
  "failed",
  "missed",
  "miss",
  "behind",
  "streak",
  "best",
  "worst",
  "record",
  "average",
  "should",
  "only",
  "just",
  "shame",
  "lazy",
  "poor",
  "bad",
];

const FORBIDDEN_PATTERN = new RegExp(`\\b(${FORBIDDEN_WORDS.join("|")})\\b`, "i");

/** The first forbidden word in some text, or null. */
export function forbiddenWord(text) {
  const found = FORBIDDEN_PATTERN.exec(String(text ?? ""));
  return found ? found[1].toLowerCase() : null;
}

export const DAY_MS = 86_400_000;

const DAY_NAMES = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

const MONTH_NAMES = [
  "Jan", "Feb", "Mar", "Apr", "May", "Jun",
  "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
];

/** How each activity is written for a person to read. */
export const ACTIVITY_LABELS = {
  piece: "A score",
  technique: "Technique",
  sight_reading: "Sight reading",
  ear_training: "Ear training",
  fretboard: "Fretboard",
  chords: "Chords",
  improvisation: "Improvisation",
  theory: "Theory",
  free: "Playing freely",
  other: "Something else",
};

export const MODE_LABELS = {
  section: "Section work",
  run_through: "Run-through",
};

export function activityLabel(activity) {
  return ACTIVITY_LABELS[activity] ?? "Practice";
}

/** Shown where the title of a deleted score would go: its sessions outlive it. */
export const MISSING_SCORE_LABEL = "A score no longer in your library";

/** What a session is about: the score's title, that it has gone, or the kind of work. */
export function sessionSubject(session) {
  if (!session) return "";
  if (session.score_title) return session.score_title;
  if (session.score_missing) return MISSING_SCORE_LABEL;
  return activityLabel(session.activity);
}

/** Today's date in the browser's timezone, YYYY-MM-DD. Not toISOString(), whose
 * UTC date files an evening session west of Greenwich on tomorrow. */
export function localDay(dateOrMs = new Date()) {
  const date = dateOrMs instanceof Date ? dateOrMs : new Date(dateOrMs);
  const pad = (n) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

/** A YYYY-MM-DD string as a Date at local midday: new Date("2026-08-17")
 * parses as UTC, and local midnight is a daylight-saving edge in some zones. */
export function dayDate(day) {
  const [y, m, d] = String(day).split("-").map(Number);
  return new Date(y, m - 1, d, 12);
}

/** Whole calendar days from `from` to `to` (YYYY-MM-DD; the rest is ignored).
 * Counted on UTC dates so daylight saving can't shift it. NaN for a non-date. */
export function daysBetween(from, to) {
  const utc = (day) => {
    const [y, m, d] = String(day).slice(0, 10).split("-").map(Number);
    return Date.UTC(y, m - 1, d);
  };
  return Math.round((utc(to) - utc(from)) / DAY_MS);
}

export function addDays(day, n) {
  const date = dayDate(day);
  date.setDate(date.getDate() + n);
  return localDay(date);
}

/** The first day of the week `day` falls in, by the same rule as the server. */
export function weekStart(day, startsOn = "monday") {
  const weekday = dayDate(day).getDay(); // 0 is Sunday
  const offset = startsOn === "sunday" ? weekday : (weekday + 6) % 7;
  return addDays(day, -offset);
}

export function shortDayName(day) {
  return DAY_NAMES[dayDate(day).getDay()];
}

/** "17 Aug" - a day, for a label. */
export function shortDate(day) {
  const date = dayDate(day);
  return `${date.getDate()} ${MONTH_NAMES[date.getMonth()]}`;
}

/** "17-23 Aug", or "28 Sep - 4 Oct" across a month boundary, or "17 Aug"
 * for a week clipped to a single day by the goals on either side of it. */
export function periodLabel(start, end) {
  if (start === end) return shortDate(start);
  const from = dayDate(start);
  const to = dayDate(end);
  if (from.getMonth() === to.getMonth()) {
    return `${from.getDate()}-${to.getDate()} ${MONTH_NAMES[to.getMonth()]}`;
  }
  return `${shortDate(start)} - ${shortDate(end)}`;
}

/** A length of practice as a person says it: "45m", "1h 30m", "2h"; zero is "none". */
export function formatDuration(seconds) {
  const total = wholeCount(seconds);
  if (total < 60) return total ? "under a minute" : "none";
  const minutes = Math.floor(total / 60);
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  if (!hours) return `${minutes}m`;
  return rest ? `${hours}h ${rest}m` : `${hours}h`;
}

/** The same, from minutes: the unit a goal's target is set in. */
export function formatMinutes(minutes) {
  return formatDuration(wholeCount(minutes) * 60);
}

/** A count where zero is "none", as formatDuration does: a bare nought beside
 * a target reads like a mark. */
export function countOrNone(count) {
  const n = wholeCount(count);
  return n ? String(n) : "none";
}

/** A number of days, as a person says it: "no days", "1 day", "4 days". */
export function formatDays(days) {
  return plural(wholeCount(days), "day", "days", { zero: "no days" });
}

/** One `{ key, text, met }` per target the goal set. There is deliberately no
 * value for "went badly": a caller given one would colour it. */
export function goalStatements(goal) {
  if (!goal) return [];
  const progress = goal.progress ?? {};
  // A goal about a deleted score can't be counted, and "0 of 3" would say the
  // person didn't practise. Callers show uncountableStatement instead.
  if (progress.countable === false) return [];
  const out = [];
  if (goal.target_days != null) {
    out.push({
      key: "days",
      text: `${countOrNone(progress.days_practised)} of ${goal.target_days} planned days`,
      met: progress.met_days === true,
    });
  }
  if (goal.target_minutes != null) {
    out.push({
      key: "minutes",
      text: `${formatMinutes(progress.minutes ?? 0)} of ${formatMinutes(goal.target_minutes)} planned`,
      met: progress.met_minutes === true,
    });
  }
  return out;
}

/** What a goal is scoped to, in words: "any practice", a title, "ear training". */
export function goalScopeLabel(goal) {
  if (!goal) return "";
  if (goal.scope === "score") {
    if (goal.score_title) return goal.score_title;
    return goal.score_id == null ? MISSING_SCORE_LABEL.toLowerCase() : "one score";
  }
  if (goal.scope === "activity") return activityLabel(goal.activity).toLowerCase();
  return "any practice";
}

/** Why a goal has no counts, when it has none. Empty for an ordinary goal. */
export function uncountableStatement(goal) {
  if (!goal || goal.progress?.countable !== false) return "";
  return "This goal was about a score that is no longer in your library, so there is nothing left to count it against. The practice itself is still in your history.";
}

/** Days left in a running period, or "" once it has ended. Days, not a rate
 * needed to catch up: that would be a verdict. */
export function timeLeftStatement(progress) {
  if (!progress || progress.status !== "running") return "";
  const left = progress.days_left ?? 0;
  if (left <= 0) return "";
  return `${plural(left, "day")} left in this week`;
}

/** What a period came to, goal or not. `current` is false for a past week,
 * which mustn't say "this week". */
export function periodStatement(facts, current = true) {
  if (!facts || !facts.days_practised) {
    return current ? "No practice recorded this week" : "No practice recorded";
  }
  const total = `${formatDays(facts.days_practised)}, ${formatDuration(facts.seconds)}`;
  // Discloses sessions whose day was taken from a UTC timestamp, not recorded
  // (#103). "Assumed" is the app's one word for that; see provenance.js.
  const inferred = facts.sessions_inferred ?? 0;
  if (!inferred) return total;
  return `${total} (${plural(inferred, "session")} on an assumed day)`;
}

/** A week's per-day bars, scaled against the busiest day in that week only:
 * scaling across weeks would be a comparison. An empty week has empty bars. */
export function dayBars(days = []) {
  const most = days.reduce((max, d) => Math.max(max, d.seconds ?? 0), 0);
  return days.map((d) => ({
    date: d.date,
    label: shortDayName(d.date),
    seconds: d.seconds ?? 0,
    sessions: d.sessions ?? 0,
    // A floor so "a little" never renders as "nothing".
    fill: most > 0 && d.seconds > 0 ? Math.max(0.12, d.seconds / most) : 0,
  }));
}

/** A session's worked range, as a person wrote it: "bars 17-32", "page 2". */
export function rangeLabel(session) {
  if (!session) return "";
  return [
    barSpan(session.from_bar, session.to_bar),
    barSpan(session.from_page, session.to_page, { noun: "page" }),
  ]
    .filter(Boolean)
    .join(", ");
}

/** A session's details on one line (how worked, range, tempo, scope, `note`).
 * Unstated "how" reads "Not stated" with `unstated`, else is left out. */
export function sessionSummary(session, presetsById, { note = false, unstated = false } = {}) {
  if (!session) return "";
  return [
    session.mode || unstated ? modeLabel(session.mode) : "",
    rangeLabel(session),
    tempoLabel(session),
    presetLabel(session, presetsById),
    note ? session.note : "",
  ]
    .filter(Boolean)
    .join(" · ");
}

/** A session's drill-scope name (#236, #276); "" for an id not in `presetsById`. */
export function presetLabel(session, presetsById) {
  if (!session || session.preset_id == null) return "";
  return presetsById?.[session.preset_id] ?? "";
}

// One score: how is it going (#57). Numbers from the server, put into words;
// nothing turns two of them into a direction.

/** Sessions and total time for the whole record; never a per-session average,
 * which would become a standard to fall short of. */
export function allTimeStatement(allTime) {
  if (!allTime || !allTime.sessions) return "No practice logged against this score yet";
  return `${plural(allTime.sessions, "session")}, ${formatDuration(allTime.seconds)} in total`;
}

/** When it was last and first practised, from the whole record rather than
 * the window on screen. */
export function lastPractisedStatement(allTime) {
  if (!allTime || !allTime.last_practised) return "";
  const last = `Last practised ${shortDate(allTime.last_practised)}`;
  if (!allTime.first_practised || allTime.first_practised === allTime.last_practised) {
    return `${last}, which is the one day it has been`;
  }
  return `${last}, first on ${shortDate(allTime.first_practised)}`;
}

/** What a window came to for one score, naming the window's length. */
export function windowStatement(window, days) {
  const span = `the last ${days} days`;
  if (!window || !window.days_practised) return `No practice on this score in ${span}`;
  const total = `${formatDays(window.days_practised)}, ${formatDuration(window.seconds)} in ${span}`;
  // The same assumed-day disclosure as periodStatement.
  const inferred = window.sessions_inferred ?? 0;
  if (!inferred) return total;
  return `${total} (${plural(inferred, "session")} on an assumed day)`;
}

/** How many sessions carry a tempo. A single one says it is not a progression;
 * the server's `comparable` decides that (#57). */
export function tempoStatement(tempo) {
  if (!tempo || !tempo.count) return "No session on this score wrote down a tempo";
  const without = tempo.sessions_without_tempo ?? 0;
  const rest = without
    ? `, and ${plural(without, "session")} without one`
    : "";
  if (!tempo.comparable) {
    return `One session with a tempo${rest}. One session is not a progression`;
  }
  return `${tempo.count} sessions with a tempo${rest}`;
}

/** The latest target tempo written down, not the highest ever set (see the
 * server's tempo_progression). */
export function targetStatement(tempo) {
  if (!tempo || tempo.latest_target == null) return "";
  return `Working towards ${tempo.latest_target} bpm`;
}

/** How the work was approached; "Not stated" when the session didn't say. */
export function modeLabel(mode) {
  return MODE_LABELS[mode] ?? "Not stated";
}

/** How many sessions were rated. Counts, never a mean: a mean is a grade. */
export function ratingStatement(ratings) {
  if (!ratings || !ratings.rated) return "No session on this score was rated";
  const unrated = ratings.unrated ?? 0;
  const rated = `${plural(ratings.rated, "session")} rated`;
  return unrated ? `${rated}, ${unrated} without a rating` : rated;
}

/** A split's bars (modes, or ratings), scaled within that split only, as dayBars is. */
export function splitBars(rows = [], value = (row) => row.seconds) {
  const most = rows.reduce((max, row) => Math.max(max, value(row) ?? 0), 0);
  return rows.map((row) => ({
    ...row,
    // A floor so "a little" never renders as "nothing"; zero stays empty.
    fill: most > 0 && (value(row) ?? 0) > 0 ? Math.max(0.06, value(row) / most) : 0,
  }));
}

// Horizontal room a printed bpm needs: three digits at 15px in the UI face are
// a little under 30 chart units.
const LABEL_ROOM = 34;

/** SVG positions for the tempo points, on the server's `axis_low`/`axis_high`;
 * a single point sits centred. */
export function tempoChart(tempo, { width = 640, height = 180, pad = 26 } = {}) {
  const points = tempo?.points ?? [];
  if (!points.length) return { points: [], target: null, width, height, pad };
  const low = tempo.axis_low;
  const high = tempo.axis_high;
  // A flat axis (every session at one tempo) would divide by zero: centre it.
  const span = high > low ? high - low : 0;
  const inner = height - pad * 2;
  const y = (bpm) => (span ? pad + inner * (1 - (bpm - low) / span) : pad + inner / 2);
  const step = points.length > 1 ? (width - pad * 2) / (points.length - 1) : 0;
  // Label every nth dot so numbers don't overlap; the list under the chart
  // carries every point anyway.
  const spacing = step > 0 ? Math.max(1, Math.ceil(LABEL_ROOM / step)) : 1;
  const last = points.length - 1;
  return {
    width,
    height,
    pad,
    points: points.map((point, i) => ({
      ...point,
      x: points.length > 1 ? pad + step * i : width / 2,
      y: y(point.tempo_bpm),
      // The latest is always labelled.
      label: i % spacing === 0 || i === last,
    })),
    target:
      tempo.latest_target == null
        ? null
        : { bpm: tempo.latest_target, y: y(tempo.latest_target) },
  };
}

/** A session's tempo, and the ladder target it reached or aimed at.
 * `reached_target` is null when either number is missing. */
export function tempoLabel(session) {
  if (!session || session.tempo_bpm == null) return "";
  const at = `${session.tempo_bpm} bpm`;
  if (session.target_tempo_bpm == null) return at;
  if (session.reached_target === true) {
    return `${at}, reached the ${session.target_tempo_bpm} target`;
  }
  return `${at}, aiming at ${session.target_tempo_bpm}`;
}
