// The proof desk's pure arithmetic and wording, over GET /api/scores/{id}/proof.

/** The bars still to check, in order. */
export function toCheckBars(proof) {
  return (proof?.bars ?? []).filter((b) => b.status === "to_check").map((b) => b.bar);
}

/** The bar to start on: the first still to check, or bar 1. */
export function firstBar(proof) {
  return toCheckBars(proof)[0] ?? (proof?.bars?.[0]?.bar ?? null);
}

/** The next bar to check after `bar`, wrapping; null when only `bar` is left. */
export function nextToCheck(proof, bar) {
  const queue = toCheckBars(proof).filter((b) => b !== bar);
  if (!queue.length) return null;
  return queue.find((b) => b > bar) ?? queue[0];
}

/** The bar to check before `bar`, wrapping; null when only `bar` is left. */
export function previousToCheck(proof, bar) {
  const queue = toCheckBars(proof).filter((b) => b !== bar);
  if (!queue.length) return null;
  return [...queue].reverse().find((b) => b < bar) ?? queue[queue.length - 1];
}

/** `{ index, total }` of `bar` among bars to check; index from 1, null if not one. */
export function queuePosition(proof, bar) {
  const queue = toCheckBars(proof);
  const at = queue.indexOf(bar);
  return { index: at === -1 ? null : at + 1, total: queue.length };
}

const ORDINALS = [
  "first",
  "second",
  "third",
  "fourth",
  "fifth",
  "sixth",
  "seventh",
  "eighth",
  "ninth",
  "tenth",
  "eleventh",
  "twelfth",
];

// Same system when their vertical spans overlap by most of the shorter: the
// extractor gives every bar of a system the system's height, give or take a point.
function sameSystem(a, b) {
  if (!a || !b || a.page !== b.page) return false;
  const overlap = Math.min(a.y1, b.y1) - Math.max(a.y0, b.y0);
  return overlap > 0.5 * Math.min(a.y1 - a.y0, b.y1 - b.y0);
}

function regionOf(proof, bar) {
  const r = proof?.bars?.find((b) => b.bar === bar)?.region;
  return r && Number.isInteger(r.page) && [r.x0, r.y0, r.x1, r.y1].every(Number.isFinite) ? r : null;
}

/** Where `bar` was read from: `{ page, system, text }`, or null for a bar with
 * no region. */
export function barPlace(proof, bar) {
  const region = regionOf(proof, bar);
  if (!region) return null;
  const systems = [];
  for (const b of proof.bars) {
    const r = regionOf(proof, b.bar);
    if (!r || r.page !== region.page || systems.some((s) => sameSystem(s, r))) continue;
    systems.push(r);
  }
  systems.sort((a, b) => a.y0 - b.y0);
  const system = systems.findIndex((s) => sameSystem(s, region)) + 1;
  const word = ORDINALS[system - 1];
  const text = `page ${region.page}, ${word ? `${word} system` : `system ${system}`}`;
  return { page: region.page, system, text };
}

/** `bar` and up to `reach` neighbours in its system, boxed with the markings its
 * records point at: `{ region, bars, focus }`, or null with no region. */
export function neighbourhood(proof, bar, reach = 1) {
  const focus = regionOf(proof, bar);
  if (!focus) return null;
  let from = bar;
  let to = bar;
  for (let step = 1; step <= reach; step++) {
    if (sameSystem(focus, regionOf(proof, bar - step)) && from === bar - step + 1) from = bar - step;
    if (sameSystem(focus, regionOf(proof, bar + step)) && to === bar + step - 1) to = bar + step;
  }
  const regions = [];
  for (let b = from; b <= to; b++) regions.push(regionOf(proof, b));
  for (const r of proof.bars.find((b) => b.bar === bar)?.issues ?? []) {
    const box = r.marker_box;
    if (Array.isArray(box) && box.length === 4 && box.every(Number.isFinite)) {
      regions.push({ x0: box[0], y0: box[1], x1: box[2], y1: box[3] });
    }
  }
  const region = {
    page: focus.page,
    x0: Math.min(...regions.map((r) => r.x0)),
    y0: Math.min(...regions.map((r) => r.y0)),
    x1: Math.max(...regions.map((r) => r.x1)),
    y1: Math.max(...regions.map((r) => r.y1)),
  };
  return { region, bars: { from, to }, focus };
}

/** The group one answer for `bar` would settle (shared pattern_key reaching other
 * bars): `{ key, kind, reach, others, left }`, `left` counting bars to check
 * where the issue sits beside something else. */
export function groupFor(proof, bar) {
  const row = proof?.bars?.find((b) => b.bar === bar);
  if (!row?.issues?.length) return null;
  const keys = new Set(row.issues.map((r) => r.pattern_key));
  if (keys.size !== 1) return null;
  const [key] = keys;
  const g = (proof?.groups ?? []).find((x) => x.pattern_key === key);
  const reach = g?.answerable_bars ?? [];
  if (reach.length < 2 || !reach.includes(bar)) return null;
  const left = (g.open_bars ?? []).filter((b) => !reach.includes(b)).length;
  return { key, kind: g.kind, reach: [...reach], others: reach.filter((b) => b !== bar), left };
}

/** "3", "3 and 9", "3, 9 and 14"; past `max`, the rest counted: "12, 31, 47 and 9 more". */
export function listBars(bars, max = Infinity) {
  const words = bars.map(String);
  if (words.length > max) return `${words.slice(0, max).join(", ")} and ${words.length - max} more`;
  if (words.length <= 1) return words.join("");
  return `${words.slice(0, -1).join(", ")} and ${words[words.length - 1]}`;
}

/** A group's bars to draw small: `bar` then the next others in bar order, `max` in all, plus how many more. */
export function thumbBars(group, bar, max = 3) {
  if (!group) return { shown: [], more: 0 };
  const shown = [bar, ...group.others.slice(0, Math.max(0, max - 1))].sort((a, b) => a - b);
  return { shown, more: Math.max(0, group.reach.length - shown.length) };
}

// Kinds whose pattern_key carries the bar's read length, so a shared key means the same rhythm.
const ARITHMETIC = new Set(["bar_overfull", "bar_short", "voice_padded", "pickup_assumed"]);

const NUMBER_WORDS = ["no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"];

/** A group's heading and the line under it. */
export function groupWords(group) {
  if (!group) return null;
  const n = group.others.length;
  const who = `${n === 1 ? "Bar" : "Bars"} ${listBars(group.others, 3)}`;
  const verb = n === 1 ? "reads" : "read";
  const title = ARITHMETIC.has(group.kind)
    ? `${who} ${verb} the same rhythm`
    : `${who} ${n === 1 ? "has" : "have"} the same thing to check`;
  const total = group.reach.length;
  const all = total === 2 ? "both bars" : `all ${NUMBER_WORDS[total] ?? total} bars`;
  return { title, line: `Whatever you decide here can go to ${all}.` };
}

// A record's kind in a few words for the "This bar" panel: area, then what was found.
const KIND_LABELS = {
  bar_overfull: "Rhythm · too many beats",
  bar_short: "Rhythm · too few beats",
  voice_padded: "Rhythm · filled out with rests",
  pickup_assumed: "Rhythm · taken as a pickup",
  bar_unread: "Nothing read",
  rhythm_from_spacing: "Rhythm · from the spacing",
  rhythm_degraded: "Rhythm · partly read",
  stem_missing: "Rhythm · a stem not found",
  dot_unattached: "Rhythm · a loose dot",
  rest_shortened: "Rhythm · a rest shortened",
  notes_missing: "Notes · a fret number not found",
  fret_unmatched: "Notes · a fret unmatched",
  fret_beyond_neck: "Notes · past the neck",
  digit_unassigned: "Notes · a number on no string",
  tie_unmatched: "Ties · one end not found",
  harmonic_unplaced: "Harmonics · not placed",
  harmonic_marker_unread: "Harmonics · a marking not read",
  repeat_unread: "Form · a repeat sign",
  volta_unread: "Form · an ending bracket",
  volta_truncated: "Form · an ending's last bar",
  navigation_unresolved: "Form · a jump",
};

/** The kinds a bar's records are, each once, in words. */
export function kindLabels(records) {
  const out = [];
  for (const r of records ?? []) {
    const label = KIND_LABELS[r.kind] ?? "Read with doubt";
    if (!out.includes(label)) out.push(label);
  }
  return out;
}

/** The voices a bar's records name: "1", "1 and 2", or null. */
export function voicesOf(records) {
  const voices = [...new Set((records ?? []).map((r) => r.voice).filter(Number.isInteger))].sort((a, b) => a - b);
  return voices.length ? listBars(voices) : null;
}

/** Strings (1 the highest) with consecutive ones run together: [1, 2, 3, 5] is "1–3, 5". */
export function stringRuns(strings) {
  const sorted = [...new Set(strings ?? [])].filter(Number.isInteger).sort((a, b) => a - b);
  const runs = [];
  for (const s of sorted) {
    const last = runs[runs.length - 1];
    if (last && s === last[1] + 1) last[1] = s;
    else runs.push([s, s]);
  }
  return runs.map(([a, b]) => (a === b ? String(a) : b === a + 1 ? `${a}, ${b}` : `${a}–${b}`)).join(", ");
}

/** Checking progress as proofProgress counts it: "3 of 8 bars checked". */
export function deskProgress(proof) {
  const counts = proof?.counts ?? {};
  const checked = Number.isInteger(counts.checked) ? counts.checked : (counts.fixed ?? 0) + (counts.confirmed ?? 0);
  const toGo = counts.to_check ?? 0;
  const total = checked + toGo;
  return {
    checked,
    total,
    toGo,
    text: total ? `${checked} of ${total} ${total === 1 ? "bar" : "bars"} checked` : "Nothing was marked to check",
    toGoText: !total ? "" : toGo ? `${toGo} to go` : "all checked",
  };
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** A stored timestamp ("2026-11-21 10:00:00.000") as "21 Nov", with the year
 * unless it is `thisYear`. null for anything else. */
export function shortDay(stamp, thisYear = null) {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(stamp ?? ""));
  if (!m) return null;
  const [, year, month, day] = m;
  const name = MONTHS[Number(month) - 1];
  if (!name) return null;
  const words = `${Number(day)} ${name}`;
  return thisYear != null && Number(year) !== thisYear ? `${words} ${year}` : words;
}

const VERBS = { fixed: "fixed", confirmed: "confirmed" };

/** Answers so far, newest first, one per person and verdict: `{ status, text,
 * day }`. No proxy name reads "You". */
export function recentAnswers(proof, { thisYear = null, limit = 3 } = {}) {
  const groups = new Map();
  for (const b of proof?.bars ?? []) {
    if (b.origin !== "person" || !VERBS[b.status]) continue;
    const who = b.reviewed_by || "You";
    const key = `${who}\u0000${b.status}`;
    const g = groups.get(key) ?? { who, status: b.status, count: 0, latest: "" };
    g.count += 1;
    if ((b.updated_at ?? "") > g.latest) g.latest = b.updated_at ?? "";
    groups.set(key, g);
  }
  return [...groups.values()]
    .sort((a, b) => (a.latest < b.latest ? 1 : a.latest > b.latest ? -1 : 0))
    .slice(0, limit)
    .map((g) => ({
      status: g.status,
      text: `${g.who} ${VERBS[g.status]} ${g.count} ${g.count === 1 ? "bar" : "bars"}`,
      day: shortDay(g.latest, thisYear),
    }));
}

/** The capo the page showed but the transcription didn't apply (from `tuning_unread`), or null. */
export function capoNote(transcription) {
  const unread = Array.isArray(transcription?.tuning_unread) ? transcription.tuning_unread : [];
  const capo = unread.find((s) => typeof s === "string" && /^capo\b/i.test(s));
  return capo ? capo.charAt(0).toUpperCase() + capo.slice(1) : null;
}

/** The tuning a transcription was read against: its name, else its pitches, else null. */
export function tuningWords(transcription) {
  if (typeof transcription?.tuning_label === "string" && transcription.tuning_label) return transcription.tuning_label;
  if (Array.isArray(transcription?.tuning) && transcription.tuning.length) return transcription.tuning.join(" ");
  return null;
}

/** The desk's action for `event.key`: n/p move, s skips, f fixes, y confirms, Space plays. */
export function deskKey(key) {
  switch (key) {
    case "n":
    case "N":
      return "next";
    case "p":
    case "P":
      return "previous";
    case "s":
    case "S":
      return "skip";
    case "f":
    case "F":
      return "fix";
    case "y":
    case "Y":
      return "confirm";
    case " ":
      return "play";
    default:
      return null;
  }
}
