// The question each issue record asks on the tab. The wording is the feature:
// the popover's yes is "Looks right", so a question whose yes means "fix it",
// or that names the wrong bar, records the wrong answer.
import { expect, test } from "@playwright/test";

import {
  ISSUE_KINDS,
  amountText,
  barQuestion,
  beatsText,
  issueQuestion,
  proofProgress,
} from "../../src/lib/proof-questions.js";
import { forbiddenWord } from "../../src/lib/practice.js";

const FOUR_FOUR = { time_signature: [4, 4], expected_quarters: 4, expected_beats: 4 };
// Every question closes on this, so its yes is always the popover's "Looks
// right" and its no always "Fix".
const CONFIRM = " Does it match the page?";

// One record of every kind, shaped the way GET /api/scores/{id}/proof sends
// it (server/fermata/tabextract/issues.py), with what each should ask.
const EVERY_KIND = {
  bar_overfull: [
    { bar: 3, kind: "bar_overfull", voice: 1, ...FOUR_FOUR, found_quarters: 5, found_beats: 5 },
    "Bar 3 reads as 5 of 4 beats. Does it match the page?",
  ],
  bar_short: [
    {
      bar: 23,
      kind: "bar_short",
      voice: 1,
      time_signature: [3, 4],
      expected_quarters: 3,
      expected_beats: 3,
      found_quarters: 2.5,
      found_beats: 2.5,
    },
    "Bar 23 reads as 2½ of 3 beats. Does it match the page?",
  ],
  voice_padded: [
    {
      bar: 7,
      kind: "voice_padded",
      voice: 1,
      ...FOUR_FOUR,
      found_quarters: 3,
      found_beats: 3,
      padded_quarters: 1,
    },
    "Bar 7 reads as 3 of 4 beats, padded with 1 beat of silence. Does it match the page?",
  ],
  pickup_assumed: [
    { bar: 1, kind: "pickup_assumed", ...FOUR_FOUR, found_quarters: 1, found_beats: 1 },
    "Bar 1 reads as 1 of 4 beats, so it was taken as a pickup. Does it match the page?",
  ],
  bar_unread: [
    { bar: 12, kind: "bar_unread" },
    "Nothing was read from bar 12, so it holds rests. Does it match the page?",
  ],
  rhythm_from_spacing: [
    { bar: 5, kind: "rhythm_from_spacing" },
    "The rhythm in bar 5 was estimated from the note spacing. Does it match the page?",
  ],
  rhythm_degraded: [
    { bar: 5, kind: "rhythm_degraded" },
    "Some of the rhythm in bar 5 couldn't be read from the notation. Does it match the page?",
  ],
  stem_missing: [
    { bar: 4, kind: "stem_missing", count: 3 },
    "3 notes in bar 4 have no stem, so their lengths are a guess. Does it match the page?",
  ],
  dot_unattached: [
    { bar: 6, kind: "dot_unattached", count: 1, dot_cause: "no_candidate" },
    "A dot in bar 6 sits next to no note, so it dots nothing. Does it match the page?",
  ],
  rest_shortened: [
    { bar: 7, kind: "rest_shortened", count: 1 },
    "A rest in bar 7 was longer than the bar and was shortened. Does it match the page?",
  ],
  notes_missing: [
    { bar: 8, kind: "notes_missing", count: 2 },
    "2 noteheads in bar 8 had no fret number, so no notes were written for them. Does it match the page?",
  ],
  fret_unmatched: [
    { bar: 8, kind: "fret_unmatched", count: 1 },
    "A fret number in bar 8 matched no note in the notation, so its length is a guess. Does it match the page?",
  ],
  fret_beyond_neck: [
    { bar: 9, kind: "fret_beyond_neck", voice: 1, string: 6, fret: 30, written: true },
    "Bar 9 reads fret 30 on string 6, past the neck. Does it match the page?",
  ],
  digit_unassigned: [
    { bar: 4, kind: "digit_unassigned", digit: "7" },
    "A “7” beside the staff in bar 4 wasn't put on any string, so it isn't a note. Does it match the page?",
  ],
  tie_unmatched: [
    { bar: 4, kind: "tie_unmatched", voice: 1, string: 3, fret: 5, tie_end: "start" },
    "A tie from fret 5 on string 3 in bar 4 has no note to end on, so it was left out. Does it match the page?",
  ],
  harmonic_unplaced: [
    { bar: 3, kind: "harmonic_unplaced", string: 3, cause: "bracket_empty" },
    "A harmonic bracket on string 3 in bar 3 holds no fret number that was read, so no harmonic was written. Does it match the page?",
  ],
  harmonic_marker_unread: [
    { bar: 16, kind: "harmonic_marker_unread", marker: "h.XII", marker_box: [100, 40, 120, 48] },
    "“h.XII” is printed in bar 16, but no note was read as a harmonic. Does it match the page?",
  ],
  repeat_unread: [
    { bar: 9, kind: "repeat_unread" },
    "A repeat sign at bar 9 couldn't be read, so it was left out. Does it match the page?",
  ],
  volta_unread: [
    { bar: 9, kind: "volta_unread" },
    "An ending bracket at bar 9 has no number that could be read, so it was left out. Does it match the page?",
  ],
  volta_truncated: [
    { bar: 9, kind: "volta_truncated" },
    "The ending that starts at bar 9 has no last bar that could be found, so it covers bar 9 alone. Does it match the page?",
  ],
  navigation_unresolved: [
    { bar: 9, kind: "navigation_unresolved" },
    "A jump at bar 9 (a D.S., To Coda or al Fine) has nowhere to go, so playback won't follow it. Does it match the page?",
  ],
};

// Records that change the wording rather than the numbers.
const VARIANTS = [
  { bar: 4, kind: "stem_missing", count: 1 },
  { bar: 6, kind: "dot_unattached", count: 2, dot_cause: "eliminated" },
  { bar: 7, kind: "rest_shortened", count: 2 },
  { bar: 8, kind: "notes_missing", count: 1 },
  { bar: 8, kind: "fret_unmatched", count: 3 },
  { bar: 4, kind: "tie_unmatched", voice: 1, string: 2, fret: 7, tie_end: "stop" },
  { bar: 9, kind: "fret_beyond_neck", string: 1, fret: 40, written: false },
  { bar: 9, kind: "bar_short", voice: 2, time_signature: [6, 8], expected_beats: 6, found_beats: 5 },
  { bar: 1, kind: "harmonic_marker_unread", marker: "diamond", marker_box: [50, 20, 55, 24] },
  { bar: 2, kind: "something_new" },
];

test("the kinds listed are the twenty-one the server sends, each with a case here", () => {
  expect(ISSUE_KINDS).toHaveLength(21);
  expect(Object.keys(EVERY_KIND).sort()).toEqual([...ISSUE_KINDS].sort());
});

for (const kind of ISSUE_KINDS) {
  test(`${kind}: one plain question naming its bar`, () => {
    const [record, question] = EVERY_KIND[kind];
    expect(issueQuestion(record)).toBe(question);
    // A bar's only record asks exactly the record's own question.
    expect(barQuestion(record.bar, [record])).toEqual({ text: question, items: [] });
  });
}

test("every question is asked the same way, so yes always means it looks right", () => {
  const records = Object.values(EVERY_KIND).map(([record]) => record);
  const listed = barQuestion(9, records);
  const texts = [...records, ...VARIANTS].map(issueQuestion);
  texts.push(listed.text, barQuestion(4, []).text);
  for (const text of texts) {
    expect(text.endsWith(CONFIRM), text).toBe(true);
    // The closing question is the only one: nothing before it asks anything
    // a yes could answer the other way round.
    expect(text.slice(0, -CONFIRM.length), text).not.toContain("?");
  }
  // A list under one bar states facts and asks nothing itself.
  for (const item of listed.items) expect(item, item).not.toContain("?");
});

test("no question uses a word the app keeps out of what a player reads", () => {
  const records = Object.values(EVERY_KIND).map(([record]) => record);
  const texts = [...records, ...VARIANTS, ...records.map((r) => ({ ...r, count: 2 }))].map(issueQuestion);
  const listed = barQuestion(9, records);
  texts.push(listed.text, ...listed.items);
  for (const text of texts) expect(forbiddenWord(text), text).toBeNull();
});

test("a kind the server adds later still asks something about its bar", () => {
  expect(issueQuestion({ bar: 2, kind: "something_new" })).toBe(
    "Something in bar 2 was read with doubt. Does it match the page?",
  );
});

test("a length counts in the meter's own note value, and an eighth is never called a beat", () => {
  const six = { bar: 9, kind: "bar_short", voice: 1, time_signature: [6, 8], expected_beats: 6, found_beats: 5 };
  expect(issueQuestion(six)).toBe("Bar 9 reads as 5 of 6 eighths. Does it match the page?");
  const cut = { bar: 2, kind: "bar_overfull", voice: 1, time_signature: [2, 2], expected_beats: 2, found_beats: 2.5 };
  expect(issueQuestion(cut)).toBe("Bar 2 reads as 2½ of 2 half notes. Does it match the page?");
  // Padding is stored in quarters and asked about in the meter's own value.
  const padded = {
    bar: 4,
    kind: "voice_padded",
    voice: 1,
    time_signature: [6, 8],
    expected_beats: 6,
    found_beats: 5,
    padded_quarters: 0.5,
  };
  expect(issueQuestion(padded)).toBe(
    "Bar 4 reads as 5 of 6 eighths, padded with 1 eighth of silence. Does it match the page?",
  );
});

test("a second voice is named, and so is the first beside it", () => {
  const over = { bar: 3, kind: "bar_overfull", voice: 2, ...FOUR_FOUR, found_beats: 5 };
  expect(issueQuestion(over)).toBe("Voice 2 of bar 3 reads as 5 of 4 beats. Does it match the page?");
  const padded = { bar: 3, kind: "voice_padded", voice: 1, ...FOUR_FOUR, found_beats: 3, padded_quarters: 1 };
  expect(barQuestion(3, [over, padded])).toEqual({
    text: "Bar 3 has 2 things to check. Does it match the page?",
    items: ["Voice 2 reads as 5 of 4 beats.", "Voice 1 reads as 3 of 4 beats, padded with 1 beat of silence."],
  });
});

test("a bar with several issues is one question over a short list that does not repeat the bar", () => {
  const records = [
    { bar: 9, kind: "rhythm_from_spacing" },
    { bar: 9, kind: "fret_beyond_neck", string: 1, fret: 40, written: false },
    { bar: 9, kind: "repeat_unread" },
  ];
  const q = barQuestion(9, records);
  expect(q.text).toBe("Bar 9 has 3 things to check. Does it match the page?");
  expect(q.items).toEqual([
    "The rhythm was estimated from the note spacing.",
    "The bar reads fret 40 on string 1, past the neck. It was written as a rest.",
    "A repeat sign couldn't be read, so it was left out.",
  ]);
  for (const item of q.items) expect(item).not.toContain("bar 9");
  // Two records that come out as the same sentence are one item, and one
  // item is a plain question again.
  const twice = barQuestion(5, [
    { bar: 5, kind: "rhythm_degraded" },
    { bar: 5, kind: "rhythm_degraded" },
  ]);
  expect(twice).toEqual({
    text: "Some of the rhythm in bar 5 couldn't be read from the notation. Does it match the page?",
    items: [],
  });
});

test("counts and causes change the wording, not just the number", () => {
  expect(VARIANTS.slice(0, 7).map(issueQuestion)).toEqual([
    "A note in bar 4 has no stem, so its length is a guess. Does it match the page?",
    "2 dots in bar 6 couldn't be matched to notes, so they dot nothing. Does it match the page?",
    "2 rests in bar 7 were longer than the bar and were shortened. Does it match the page?",
    "A notehead in bar 8 had no fret number, so no note was written for it. Does it match the page?",
    "3 fret numbers in bar 8 matched no note in the notation, so their lengths are a guess. Does it match the page?",
    "A tie into fret 7 on string 2 in bar 4 has no note to start from, so it was left out. Does it match the page?",
    "Bar 9 reads fret 40 on string 1, past the neck. It was written as a rest. Does it match the page?",
  ]);
});

test("lengths read as a person writes them", () => {
  expect([3, 2.5, 0.5, 0.75, 1 / 3, 14 / 3, 1.1875, 0.0625, 0].map(amountText)).toEqual([
    "3",
    "2½",
    "½",
    "¾",
    "⅓",
    "4⅔",
    "1 3/16",
    "1/16",
    "0",
  ]);
  expect(beatsText(1)).toBe("1 beat");
  expect(beatsText(0.5)).toBe("½ beat");
  expect(beatsText(1.5)).toBe("1½ beats");
  expect(beatsText(5, [6, 8])).toBe("5 eighths");
  expect(beatsText(1, [12, 16])).toBe("1 sixteenth");
});

test("progress counts the bars settled out of those that were asked about", () => {
  expect(proofProgress({ unchecked: 57, to_check: 22, fixed: 6, confirmed: 35, checked: 41 })).toEqual({
    checked: 41,
    total: 63,
    text: "41 of 63 bars checked",
  });
  expect(proofProgress({ unchecked: 7, to_check: 1, fixed: 0, confirmed: 0, checked: 0 })?.text).toBe(
    "0 of 1 bar checked",
  );
  // Nothing was ever asked: no line at all, rather than "0 of 0".
  expect(proofProgress({ unchecked: 8, to_check: 0, fixed: 0, confirmed: 0, checked: 0 })).toBeNull();
  expect(proofProgress(null)).toBeNull();
});
