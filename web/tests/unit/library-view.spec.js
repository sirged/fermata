// How the library page words a piece (proof status, last played, the Continue
// card) and orders the list.
import { expect, test } from "@playwright/test";

import {
  activeFilterCount,
  byline,
  continueCandidates,
  continueDetail,
  dayPhrase,
  knownSort,
  lastWorkedOn,
  loopLabel,
  pieceFigures,
  playedDay,
  playedGroup,
  proofStatus,
  scoreTitle,
  sortScores,
} from "../../src/lib/library-view.js";
import { forbiddenWord } from "../../src/lib/practice.js";

const TODAY = "2026-11-27"; // a Friday

const piece = (over = {}) => ({
  id: 1,
  file_type: "pdf",
  has_transcription: false,
  bars_to_check: 0,
  bars_checked: 0,
  ...over,
});

test("the proof status says how many bars are left to check, or checked, and never claims all of them", () => {
  expect(proofStatus(piece({ has_transcription: true, bars_to_check: 12 }))).toEqual({
    status: "to_check",
    text: "12 bars to check",
  });
  expect(proofStatus(piece({ has_transcription: true, bars_to_check: 1 })).text).toBe("1 bar to check");
  // Bars still to check outrank bars checked: they are the next thing to do.
  expect(proofStatus(piece({ has_transcription: true, bars_to_check: 2, bars_checked: 30 })).status).toBe("to_check");
  // The list does not know how many bars there are, so "checked" is a count,
  // not "all".
  expect(proofStatus(piece({ has_transcription: true, bars_checked: 40 }))).toEqual({
    status: "confirmed",
    text: "40 bars checked",
  });
  expect(proofStatus(piece({ has_transcription: true }))).toEqual({ status: "unchecked", text: "Tab ready" });
});

test("a PDF with no tab says so, and a file that is music already says what it is", () => {
  expect(proofStatus(piece())).toEqual({ status: null, text: "No tab yet" });
  expect(proofStatus(piece({ display_only: true }))).toEqual({ status: null, text: "Not for transcribing" });
  expect(proofStatus(piece({ file_type: "musicxml" }))).toEqual({ status: null, text: "MusicXML" });
  expect(proofStatus(piece({ file_type: "gp" }))).toEqual({ status: null, text: "Guitar Pro" });
});

test("when a piece was last played reads as a person says it, by practice day", () => {
  expect(playedDay(null, TODAY)).toBe("");
  expect(playedDay("2026-11-27", TODAY)).toBe("Today");
  expect(playedDay("2026-11-26", TODAY)).toBe("Yesterday");
  expect(playedDay("2026-11-23", TODAY)).toBe("Mon");
  expect(playedDay("2026-11-20", TODAY)).toBe("20 Nov");
  // A timestamp from an older server still reads as its day.
  expect(playedDay("2026-11-26 21:10:00", TODAY)).toBe("Yesterday");
});

test("pieces in played order fall under today, this week, this month, earlier, or not yet", () => {
  expect(playedGroup("2026-11-27", TODAY)).toBe("Today");
  expect(playedGroup("2026-11-21", TODAY)).toBe("This week");
  expect(playedGroup("2026-11-20", TODAY)).toBe("This month");
  expect(playedGroup("2026-10-01", TODAY)).toBe("Earlier");
  expect(playedGroup(null, TODAY)).toBe("Not played yet");
});

test("a day as part of a sentence", () => {
  expect(dayPhrase("2026-11-27", TODAY)).toBe("today");
  expect(dayPhrase("2026-11-26", TODAY)).toBe("yesterday");
  expect(dayPhrase("2026-11-24", TODAY)).toBe("on Tue");
  expect(dayPhrase("2026-09-03", TODAY)).toBe("on 3 Sep");
  expect(dayPhrase(null, TODAY)).toBe("");
});

test("a session's loop is its bars and the tempo they were played at", () => {
  expect(loopLabel({ from_bar: 12, to_bar: 16, tempo_bpm: 76 })).toBe("bars 12-16 at 76 bpm");
  expect(loopLabel({ from_bar: 4, to_bar: 4, tempo_bpm: null })).toBe("bar 4");
  expect(loopLabel({ from_bar: null, to_bar: null, tempo_bpm: 90 })).toBe("90 bpm");
  expect(loopLabel({ from_bar: null, to_bar: null, tempo_bpm: null })).toBe("");
  expect(loopLabel(null)).toBe("");
});

test("the Continue card picks up at the page left on and the last loop", () => {
  const pdf = piece({ pages: 4, last_page: 3 });
  const session = { from_bar: 12, to_bar: 16, tempo_bpm: 76 };
  expect(continueDetail(session, pdf)).toBe("Page 3 of 4 · bars 12-16 at 76 bpm");
  // One page says nothing about pages; the loop then starts the line.
  expect(continueDetail(session, piece({ pages: 1, last_page: 1 }))).toBe("Bars 12-16 at 76 bpm");
  // A file with no pages to turn says only the loop, or nothing.
  expect(continueDetail({}, piece({ file_type: "musicxml", pages: null }))).toBe("");
  // A page past the end (the file changed since) is held to the last page.
  expect(continueDetail({}, piece({ pages: 2, last_page: 5 }))).toBe("Page 2 of 2");
});

test("Continue offers the newest session of each piece still in the library, newest first", () => {
  const sessions = [
    { id: 9, score_id: null },
    { id: 8, score_id: 3, score_deleted: true },
    { id: 7, score_id: 4, score_missing: true },
    { id: 6, score_id: 5 },
    { id: 5, score_id: 6 },
    // An older session of a piece already offered adds nothing.
    { id: 4, score_id: 5 },
  ];
  expect(continueCandidates(sessions).map((s) => s.id)).toEqual([6, 5]);
  expect(continueCandidates([{ score_id: null }])).toEqual([]);
  expect(continueCandidates(undefined)).toEqual([]);
});

test("a piece's last bars and tempo come from one session", () => {
  const sessions = [
    { id: 3, from_bar: null, to_bar: null, tempo_bpm: null },
    { id: 2, from_bar: null, to_bar: null, tempo_bpm: 90 },
    { id: 1, from_bar: 12, to_bar: 16, tempo_bpm: 60 },
  ];
  // The newest session that says anything, even if an older one says more:
  // 90 bpm is not shown against bars 12-16, which were played at 60.
  expect(lastWorkedOn(sessions).id).toBe(2);
  expect(lastWorkedOn(sessions.slice(2))).toEqual(sessions[2]);
  expect(lastWorkedOn([{ from_bar: null, tempo_bpm: null }])).toBeNull();
  expect(lastWorkedOn(undefined)).toBeNull();
});

test("each order the list takes, with the title order breaking ties", () => {
  // The server's order is by title.
  const list = [
    { id: 1, title: "A", last_practiced: "2026-11-01", added_at: "2026-01-03", bars_to_check: 0 },
    { id: 2, title: "B", last_practiced: null, added_at: "2026-01-05", bars_to_check: 4 },
    { id: 3, title: "C", last_practiced: "2026-11-20", added_at: "2026-01-01", bars_to_check: 4 },
    { id: 4, title: "D", last_practiced: "2026-11-01", added_at: "2026-01-02", bars_to_check: 9 },
  ];
  const ids = (sort) => sortScores(list, sort).map((s) => s.id);
  expect(ids("title")).toEqual([1, 2, 3, 4]);
  expect(ids("played")).toEqual([3, 1, 4, 2]);
  expect(ids("added")).toEqual([2, 1, 4, 3]);
  expect(ids("proof")).toEqual([4, 2, 3, 1]);
  // Sorting leaves the list it was given alone.
  expect(list.map((s) => s.id)).toEqual([1, 2, 3, 4]);
  // An order kept from an older build falls back to the title.
  expect(knownSort("composer")).toBe("title");
  expect(knownSort("played")).toBe("played");
});

test("the Filters button counts the filters that are set", () => {
  expect(activeFilterCount({})).toBe(0);
  expect(activeFilterCount({ kind: "tab", key: "0", difficulty: "", transcribed: "yes" })).toBe(3);
  expect(activeFilterCount({ kind: "", key: "", difficulty: "4", transcribed: "" })).toBe(1);
});

test("a piece's figures leave out what is not known", () => {
  expect(pieceFigures(piece({ pages: 4, tempo: 66 }), 48)).toEqual([
    { value: 4, label: "pages" },
    { value: 48, label: "bars" },
    { value: 66, label: "bpm" },
  ]);
  expect(pieceFigures(piece({ pages: 1 }), null)).toEqual([{ value: 1, label: "page" }]);
  expect(pieceFigures(piece({ pages: null }), null)).toEqual([]);
});

test("nothing here says a piece was missed, failed, or fell behind", () => {
  const said = [
    proofStatus(piece()).text,
    proofStatus(piece({ has_transcription: true })).text,
    playedGroup(null, TODAY),
    continueDetail({ from_bar: 1, to_bar: 2, tempo_bpm: 60 }, piece({ pages: 3, last_page: 2 })),
  ];
  for (const text of said) expect(forbiddenWord(text), text).toBeNull();
});

test("a score with no title in the row stands in by number, and its byline joins what is known", () => {
  expect(scoreTitle("Etude", 7)).toBe("Etude");
  expect(scoreTitle(null, 7)).toBe("Score #7");
  expect(byline({ composer: "A. Writer", source: "Book 2" })).toBe("A. Writer · Book 2");
  expect(byline({ composer: "", source: "Book 2" })).toBe("Book 2");
  expect(byline(null)).toBe("");
});
