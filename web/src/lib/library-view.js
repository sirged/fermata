// What the library page says about a piece, kept out of the components so each
// rule can be tested without a page. Every figure is the server's.

import { barSpan, capitalise, plural, pluralWord } from "./format.js";
import { daysBetween, localDay, shortDate, shortDayName } from "./practice.js";

/** The orders the library can be listed in. "title" is the server's own. */
export const SORTS = [
  { value: "title", label: "Title" },
  { value: "played", label: "Last played" },
  { value: "added", label: "Recently added" },
  { value: "proof", label: "Most to check" },
];

const SORT_VALUES = new Set(SORTS.map((s) => s.value));

/** A sort kept from an earlier visit, or the default if it's no longer offered. */
export function knownSort(value) {
  return SORT_VALUES.has(value) ? value : "title";
}

/** `scores` in the order `sort` names; ties fall back to title order, which the list arrives in. */
export function sortScores(scores, sort) {
  const list = [...scores];
  const byTitle = new Map(scores.map((s, i) => [s.id, i]));
  const tie = (a, b) => byTitle.get(a.id) - byTitle.get(b.id);
  const desc = (key) => (a, b) => {
    const x = a[key] ?? "";
    const y = b[key] ?? "";
    if (x === y) return tie(a, b);
    if (!x) return 1;
    if (!y) return -1;
    return x < y ? 1 : -1;
  };
  if (sort === "played") return list.sort(desc("last_practiced"));
  if (sort === "added") return list.sort(desc("added_at"));
  if (sort === "proof") {
    return list.sort((a, b) => (b.bars_to_check ?? 0) - (a.bars_to_check ?? 0) || tie(a, b));
  }
  return list;
}

/** A score's title, or what stands in for one the row didn't carry. */
export function scoreTitle(title, id) {
  return title ?? `Score #${id}`;
}

/** Who and where a score is from: "composer · source", or "" for neither. */
export function byline(score) {
  return [score?.composer, score?.source].filter(Boolean).join(" · ");
}

const FILE_NAMES = { pdf: "PDF", musicxml: "MusicXML", gp: "Guitar Pro" };

/** The file a piece is, as a person names it. */
export function fileLabel(score) {
  return FILE_NAMES[score?.file_type] ?? String(score?.file_type ?? "").toUpperCase();
}

/** A piece's proof progress as `{status, text}`. A non-PDF says what it is; with
 * no bar total, "checked" never claims "all". */
export function proofStatus(score) {
  if (!score) return { status: null, text: "" };
  if (score.display_only && score.file_type === "pdf") return { status: null, text: "Not for transcribing" };
  if (score.has_transcription) {
    if (score.bars_to_check > 0) {
      return { status: "to_check", text: `${plural(score.bars_to_check, "bar")} to check` };
    }
    if (score.bars_checked > 0) {
      return { status: "confirmed", text: `${plural(score.bars_checked, "bar")} checked` };
    }
    return { status: "unchecked", text: "Tab ready" };
  }
  if (score.file_type === "pdf") return { status: null, text: "No tab yet" };
  return { status: null, text: fileLabel(score) };
}

/** When a piece was last played, for a list row: "Today", "Yesterday", a
 * weekday within the week, else the date; "" when never played. */
export function playedDay(lastPracticed, today = localDay()) {
  if (!lastPracticed) return "";
  const days = daysBetween(lastPracticed, today);
  if (!Number.isFinite(days)) return "";
  if (days <= 0) return "Today";
  if (days === 1) return "Yesterday";
  if (days < 7) return shortDayName(String(lastPracticed).slice(0, 10));
  return shortDate(String(lastPracticed).slice(0, 10));
}

/** The group heading for a piece when the list is sorted by last played. */
export function playedGroup(lastPracticed, today = localDay()) {
  if (!lastPracticed) return "Not played yet";
  const days = daysBetween(lastPracticed, today);
  if (days <= 0) return "Today";
  if (days < 7) return "This week";
  if (days < 31) return "This month";
  return "Earlier";
}

/** Bars a to b, or one bar, and the tempo they were played at, from a
 * practice session: "bars 12-16 at 76 bpm", "bar 4", "76 bpm". */
export function loopLabel(session) {
  if (!session) return "";
  const { from_bar: from, to_bar: to, tempo_bpm: bpm } = session;
  const bars = barSpan(from, to);
  if (bars && bpm) return `${bars} at ${bpm} bpm`;
  return bars || (bpm ? `${bpm} bpm` : "");
}

/** The Continue card's detail: the page left on (multi-page PDFs) and the last session's bars and tempo. */
export function continueDetail(session, score) {
  const parts = [];
  if (score?.file_type === "pdf" && score.pages > 1) {
    parts.push(`Page ${Math.min(score.last_page || 1, score.pages)} of ${score.pages}`);
  }
  const loop = loopLabel(session);
  if (loop) parts.push(parts.length ? loop : capitalise(loop));
  return parts.join(" · ");
}

/** A practice day mid-sentence: "today", "yesterday", "on Mon", "on 3 Nov". */
export function dayPhrase(day, today = localDay()) {
  if (!day) return "";
  const date = String(day).slice(0, 10);
  const days = daysBetween(date, today);
  if (!Number.isFinite(days)) return "";
  if (days <= 0) return "today";
  if (days === 1) return "yesterday";
  if (days < 7) return `on ${shortDayName(date)}`;
  return `on ${shortDate(date)}`;
}

/** When a session was, as part of a sentence - see dayPhrase. */
export function sessionWhen(session, today = localDay()) {
  return dayPhrase(session?.local_date, today);
}

/** Sessions the Continue card could resume, newest first: one per piece, skipping
 * trashed or deleted pieces. The caller takes the first whose file still opens. */
export function continueCandidates(sessions) {
  const seen = new Set();
  const out = [];
  for (const s of sessions ?? []) {
    if (s.score_id == null || s.score_deleted || s.score_missing || seen.has(s.score_id)) continue;
    seen.add(s.score_id);
    out.push(s);
  }
  return out;
}

/** The newest session with bars or tempo, so both come from the same sitting. */
export function lastWorkedOn(sessions) {
  return (sessions ?? []).find((s) => s.from_bar != null || s.tempo_bpm != null) ?? null;
}

/** How many of the filters behind the Filters button are set. */
export function activeFilterCount(filters) {
  return ["kind", "transcribed", "key", "difficulty"].filter((name) => filters?.[name]).length;
}

/** A piece's figures for the detail pane, each omitted when unknown: pages,
 * bars (from its tab) and a hand-set tempo. */
export function pieceFigures(score, barsTotal = null) {
  const figures = [];
  if (score?.pages) figures.push({ value: score.pages, label: pluralWord(score.pages, "page") });
  if (barsTotal) figures.push({ value: barsTotal, label: pluralWord(barsTotal, "bar") });
  if (score?.tempo) figures.push({ value: score.tempo, label: "bpm" });
  return figures;
}
