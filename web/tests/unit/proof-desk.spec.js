// The proof desk's arithmetic: the next bar, where a bar sits on its page,
// which bars one answer settles, and the panels' words.
import { expect, test } from "@playwright/test";

import {
  barPlace,
  capoNote,
  deskKey,
  deskProgress,
  firstBar,
  groupFor,
  groupWords,
  kindLabels,
  listBars,
  neighbourhood,
  nextToCheck,
  previousToCheck,
  queuePosition,
  recentAnswers,
  shortDay,
  thumbBars,
  stringRuns,
  toCheckBars,
  tuningWords,
  voicesOf,
} from "../../src/lib/proof-desk.js";
import { deskQuestion, proofProgress } from "../../src/lib/proof-questions.js";
import { forbiddenWord } from "../../src/lib/practice.js";

// Page 1 holds systems of bars 1-4 and 5-8, page 2 one of 9-10. A system's bars
// share its height, give or take a point.
function region(bar) {
  if (bar <= 8) {
    const top = bar <= 4 ? 100 : 300;
    const i = (bar - 1) % 4;
    return { bar, page: 1, x0: 50 + i * 120, y0: top + (i % 2), x1: 170 + i * 120, y1: top + 150 };
  }
  const i = bar - 9;
  return { bar, page: 2, x0: 50 + i * 200, y0: 120, x1: 250 + i * 200, y1: 270 };
}

const SHORT = (bar) => ({ bar, kind: "bar_short", pattern_key: "bar_short:4/4:3", voice: 1, time_signature: [4, 4], expected_beats: 4, found_beats: 3 });

function proofState(statuses, extra = {}) {
  const bars = statuses.map((status, i) => {
    const bar = i + 1;
    return {
      bar,
      status,
      origin: status === "unchecked" ? null : "extraction",
      reviewed_by: null,
      updated_at: null,
      adds_up: true,
      region: region(bar),
      issues: [],
      ...(extra[bar] ?? {}),
    };
  });
  const counts = { unchecked: 0, to_check: 0, fixed: 0, confirmed: 0 };
  for (const b of bars) counts[b.status] += 1;
  counts.checked = counts.fixed + counts.confirmed;
  return { bars_total: bars.length, counts, bars, groups: [] };
}

const TEN = ["to_check", "unchecked", "to_check", "confirmed", "to_check", "fixed", "unchecked", "unchecked", "to_check", "unchecked"];

test("the bars to check, the first to start on, and the next and previous round the ends", () => {
  const proof = proofState(TEN);
  expect(toCheckBars(proof)).toEqual([1, 3, 5, 9]);
  expect(firstBar(proof)).toBe(1);
  expect(nextToCheck(proof, 3)).toBe(5);
  expect(nextToCheck(proof, 9)).toBe(1);
  // From a bar that is not one of them, the next one after it.
  expect(nextToCheck(proof, 6)).toBe(9);
  expect(previousToCheck(proof, 3)).toBe(1);
  expect(previousToCheck(proof, 1)).toBe(9);
  expect(previousToCheck(proof, 7)).toBe(5);
  expect(queuePosition(proof, 5)).toEqual({ index: 3, total: 4 });
  expect(queuePosition(proof, 4)).toEqual({ index: null, total: 4 });

  // One left: nowhere else to go from it.
  const one = proofState(["confirmed", "to_check", "unchecked"]);
  expect(nextToCheck(one, 2)).toBeNull();
  expect(previousToCheck(one, 2)).toBeNull();
  expect(nextToCheck(one, 1)).toBe(2);
  // None left: the desk starts on bar 1.
  const none = proofState(["confirmed", "unchecked"]);
  expect(firstBar(none)).toBe(1);
  expect(nextToCheck(none, 1)).toBeNull();
});

test("a bar's place is its page and which system it is on, counted down that page", () => {
  const proof = proofState(TEN);
  expect(barPlace(proof, 2)).toEqual({ page: 1, system: 1, text: "page 1, first system" });
  expect(barPlace(proof, 7)).toEqual({ page: 1, system: 2, text: "page 1, second system" });
  expect(barPlace(proof, 10)).toEqual({ page: 2, system: 1, text: "page 2, first system" });
  // A bar with nowhere recorded has no place.
  const edited = proofState(["to_check"], { 1: { region: null } });
  expect(barPlace(edited, 1)).toBeNull();
});

test("the bars either side are the ones read from the same system, boxed together", () => {
  const proof = proofState(TEN);
  const middle = neighbourhood(proof, 2);
  expect(middle.bars).toEqual({ from: 1, to: 3 });
  expect(middle.region).toEqual({ page: 1, x0: 50, y0: 100, x1: 410, y1: 250 });
  expect(middle.focus).toEqual(region(2));
  // At a system's end, only what is on it: bar 4 ends the first, bar 5
  // starts the second, and bar 8 is the last on its page.
  expect(neighbourhood(proof, 4).bars).toEqual({ from: 3, to: 4 });
  expect(neighbourhood(proof, 5).bars).toEqual({ from: 5, to: 6 });
  expect(neighbourhood(proof, 8).bars).toEqual({ from: 7, to: 8 });
  expect(neighbourhood(proof, 9).bars).toEqual({ from: 9, to: 10 });
  // On a phone, the bar alone.
  expect(neighbourhood(proof, 2, 0).bars).toEqual({ from: 2, to: 2 });
  expect(neighbourhood(proofState(["to_check"], { 1: { region: null } }), 1)).toBeNull();
  // A harmonic marker printed above the system is taken in.
  const marked = proofState(TEN, {
    2: { issues: [{ bar: 2, kind: "harmonic_marker_unread", marker: "h.XII", marker_box: [180, 60, 210, 70] }] },
  });
  expect(neighbourhood(marked, 2).region).toEqual({ page: 1, x0: 50, y0: 60, x1: 410, y1: 250 });
});

test("a group is offered only where one answer settles this bar and another", () => {
  const proof = proofState(["to_check", "to_check", "to_check", "to_check"], {
    1: { issues: [SHORT(1)] },
    2: { issues: [SHORT(2)] },
    3: { issues: [SHORT(3), { bar: 3, kind: "stem_missing", pattern_key: "stem_missing" }] },
    4: { issues: [SHORT(4)] },
  });
  proof.groups = [
    { pattern_key: "bar_short:4/4:3", kind: "bar_short", bars: [1, 2, 3, 4], open_bars: [1, 2, 3, 4], answerable_bars: [1, 2, 4] },
    { pattern_key: "stem_missing", kind: "stem_missing", bars: [3], open_bars: [3], answerable_bars: [] },
  ];
  expect(groupFor(proof, 2)).toEqual({ key: "bar_short:4/4:3", kind: "bar_short", reach: [1, 2, 4], others: [1, 4], left: 1 });
  // A bar with another issue too: no one answer settles it.
  expect(groupFor(proof, 3)).toBeNull();
  // A group only this bar is in, or no issue at all: nothing to offer.
  proof.groups[0].answerable_bars = [2];
  expect(groupFor(proof, 2)).toBeNull();
  expect(groupFor(proofState(["unchecked"]), 1)).toBeNull();
});

test("a group's words name the other bars, and the rhythm only where the key is a length", () => {
  expect(listBars([31])).toBe("31");
  expect(listBars([31, 47])).toBe("31 and 47");
  expect(listBars([3, 9, 14])).toBe("3, 9 and 14");
  expect(groupWords({ kind: "bar_short", reach: [23, 31, 47], others: [31, 47] })).toEqual({
    title: "Bars 31 and 47 read the same rhythm",
    line: "Whatever you decide here can go to all three bars.",
  });
  expect(groupWords({ kind: "bar_overfull", reach: [1, 5], others: [5] })).toEqual({
    title: "Bar 5 reads the same rhythm",
    line: "Whatever you decide here can go to both bars.",
  });
  expect(groupWords({ kind: "rhythm_from_spacing", reach: [2, 4, 6], others: [4, 6] }).title).toBe(
    "Bars 4 and 6 have the same thing to check",
  );
  expect(groupWords(null)).toBeNull();
  // A long group names a few and counts the rest.
  expect(listBars([12, 31, 47, 50, 61], 3)).toBe("12, 31, 47 and 2 more");
  expect(listBars([12, 31, 47], 3)).toBe("12, 31 and 47");
  const big = { kind: "bar_short", reach: Array.from({ length: 16 }, (_, i) => i * 2 + 2), others: [] };
  big.others = big.reach.filter((b) => b !== 2);
  expect(groupWords(big)).toEqual({
    title: "Bars 4, 6, 8 and 12 more read the same rhythm",
    line: "Whatever you decide here can go to all 16 bars.",
  });
});

test("a group is drawn small three bars at a time, this bar among them, and the rest counted", () => {
  const big = { reach: [2, 4, 6, 8, 10], others: [2, 4, 8, 10] };
  expect(thumbBars(big, 6)).toEqual({ shown: [2, 4, 6], more: 2 });
  expect(thumbBars({ reach: [1, 5], others: [5] }, 1)).toEqual({ shown: [1, 5], more: 0 });
  expect(thumbBars(null, 3)).toEqual({ shown: [], more: 0 });
});

test("what a bar holds, in a few words: its kinds, voices and strings", () => {
  expect(kindLabels([SHORT(1), { kind: "voice_padded" }, SHORT(1)])).toEqual([
    "Rhythm · too few beats",
    "Rhythm · filled out with rests",
  ]);
  expect(kindLabels([{ kind: "something_new" }])).toEqual(["Read with doubt"]);
  expect(kindLabels([])).toEqual([]);
  expect(voicesOf([{ voice: 2 }, { voice: 1 }, { voice: 2 }])).toBe("1 and 2");
  expect(voicesOf([{ kind: "repeat_unread" }])).toBeNull();
  expect(stringRuns([5, 1, 2, 3])).toBe("1–3, 5");
  expect(stringRuns([1, 2])).toBe("1, 2");
  expect(stringRuns([6])).toBe("6");
  expect(stringRuns([])).toBe("");
});

test("progress counts the bars asked about, as every other place counts them", () => {
  // Four to check, one fixed and one confirmed; the four nobody was asked
  // about are in neither figure.
  const proof = proofState(TEN);
  expect(deskProgress(proof)).toEqual({ checked: 2, total: 6, toGo: 4, text: "2 of 6 bars checked", toGoText: "4 to go" });
  expect(deskProgress(proof).text).toBe(proofProgress(proof.counts).text);
  const done = proofState(["confirmed", "fixed", "unchecked"]);
  expect(deskProgress(done).text).toBe("2 of 2 bars checked");
  expect(deskProgress(done).toGoText).toBe("all checked");
  expect(deskProgress(proofState(["unchecked"]))).toEqual({
    checked: 0,
    total: 0,
    toGo: 0,
    text: "Nothing was marked to check",
    toGoText: "",
  });
});

test("a person's answers are told newest first, by who gave them and what they said", () => {
  const proof = proofState(["confirmed", "confirmed", "fixed", "confirmed", "to_check"], {
    1: { origin: "person", updated_at: "2026-11-22 10:00:00.000" },
    2: { origin: "person", updated_at: "2026-11-20 09:00:00.000" },
    3: { origin: "person", updated_at: "2026-11-21 18:30:00.000" },
    4: { origin: "person", reviewed_by: "sam", updated_at: "2025-12-30 08:00:00.000" },
    5: { origin: "extraction" },
  });
  expect(recentAnswers(proof, { thisYear: 2026 })).toEqual([
    { status: "confirmed", text: "You confirmed 2 bars", day: "22 Nov" },
    { status: "fixed", text: "You fixed 1 bar", day: "21 Nov" },
    { status: "confirmed", text: "sam confirmed 1 bar", day: "30 Dec 2025" },
  ]);
  // An edit's or the extraction's statuses are not a person's answers.
  expect(recentAnswers(proofState(["fixed"], { 1: { origin: "edit" } }))).toEqual([]);
  expect(shortDay("nonsense")).toBeNull();
});

test("the folio's tuning is its name, or its pitches, and a capo the page names is said", () => {
  expect(tuningWords({ tuning_label: "DADGAD", tuning: ["D2"] })).toBe("DADGAD");
  expect(tuningWords({ tuning_label: null, tuning: ["E2", "A2", "D3", "G3", "B3", "E4"] })).toBe("E2 A2 D3 G3 B3 E4");
  expect(tuningWords({})).toBeNull();
  expect(capoNote({ tuning_unread: ["half-step down", "capo 2"] })).toBe("Capo 2");
  expect(capoNote({ tuning_unread: [] })).toBeNull();
  expect(capoNote(null)).toBeNull();
});

test("the desk's keys", () => {
  expect(["n", "N", "p", "s", "f", "y", " ", "Enter", "x"].map(deskKey)).toEqual([
    "next",
    "next",
    "previous",
    "skip",
    "fix",
    "confirm",
    "play",
    null,
    null,
  ]);
});

test("the desk asks one question naming the bar, over what was read", () => {
  expect(deskQuestion(2, [SHORT(2)])).toEqual({
    question: "Does bar 2 match the page?",
    facts: ["Bar 2 reads as 3 of 4 beats."],
  });
  const two = deskQuestion(3, [
    { kind: "bar_overfull", voice: 2, time_signature: [4, 4], expected_beats: 4, found_beats: 5 },
    { kind: "voice_padded", voice: 1, time_signature: [4, 4], expected_beats: 4, found_beats: 3, padded_quarters: 1 },
  ]);
  expect(two).toEqual({
    question: "Does bar 3 match the page?",
    facts: ["Voice 2 reads as 5 of 4 beats.", "Voice 1 reads as 3 of 4 beats, padded with 1 beat of silence."],
  });
  expect(deskQuestion(4, [])).toEqual({ question: "Does bar 4 match the page?", facts: [] });
  for (const text of [two.question, ...two.facts]) expect(forbiddenWord(text), text).toBeNull();
});

test("no word the desk writes is one the app keeps out of what a player reads", () => {
  const texts = [
    ...kindLabels(
      [
        "bar_overfull",
        "bar_short",
        "voice_padded",
        "pickup_assumed",
        "bar_unread",
        "rhythm_from_spacing",
        "rhythm_degraded",
        "stem_missing",
        "dot_unattached",
        "rest_shortened",
        "notes_missing",
        "fret_unmatched",
        "fret_beyond_neck",
        "digit_unassigned",
        "tie_unmatched",
        "harmonic_unplaced",
        "harmonic_marker_unread",
        "repeat_unread",
        "volta_unread",
        "volta_truncated",
        "navigation_unresolved",
      ].map((kind) => ({ kind })),
    ),
    groupWords({ kind: "bar_short", reach: [1, 2, 3], others: [2, 3] }).title,
    groupWords({ kind: "bar_short", reach: [1, 2, 3], others: [2, 3] }).line,
    deskProgress(proofState(TEN)).toGoText,
  ];
  for (const text of texts) expect(forbiddenWord(text), text).toBeNull();
  // Every kind has words of its own.
  expect(texts.filter((t) => t === "Read with doubt")).toEqual([]);
});
