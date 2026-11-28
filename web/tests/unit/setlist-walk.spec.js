// The setlist walk's own arithmetic: the URL it rides in, where next and
// previous land, and how pieces sharing a title are told apart.
import { expect, test } from "@playwright/test";

import {
  firstPlayable,
  nameKey,
  playable,
  setlistFromHash,
  setlistHref,
  titleDisambiguators,
  walkHref,
  walkStep,
} from "../../src/lib/setlist-walk.js";

const member = (id, extra = {}) => ({ position: id, score: { id, title: `t${id}`, path: `Uploads/${id}.pdf`, ...extra } });

test("the walk rides in the score URL's query part, and a plain score URL carries none", () => {
  expect(walkHref(3, 7)).toBe("#/score/7?setlist=3");
  expect(setlistHref(3)).toBe("#/setlists/3");
  expect(nameKey("  Gig Set ")).toBe(nameKey("gig set"));
  expect(nameKey(null)).toBe("");
  expect(setlistFromHash("#/score/7?setlist=3")).toBe(3);
  expect(setlistFromHash("#/score/7")).toBeNull();
  expect(setlistFromHash("#/score/7?")).toBeNull();
  for (const bad of ["0", "-1", "abc", "1.5", "", "01"]) {
    expect(setlistFromHash(`#/score/7?setlist=${bad}`), bad).toBeNull();
  }
});

test("a member in the trash or with its file missing cannot be played", () => {
  expect(playable({ id: 1 })).toBe(true);
  expect(playable({ id: 1, deleted_at: "2026-01-01" })).toBe(false);
  expect(playable({ id: 1, missing_since: "2026-01-01" })).toBe(false);
  expect(playable(null)).toBe(false);
});

test("next and previous step over members that cannot be opened, and n of N counts them all", () => {
  const members = [
    member(1, { deleted_at: "x" }),
    member(2),
    member(3, { missing_since: "x" }),
    member(4, { deleted_at: "x" }),
    member(5),
  ];
  expect(firstPlayable(members).id).toBe(2);
  const atTwo = walkStep(members, 2);
  expect(atTwo).toMatchObject({ index: 1, total: 5, skippedNext: 2, skippedPrev: 0 });
  expect(atTwo.next.id).toBe(5);
  expect(atTwo.prev).toBeNull();
  const atFive = walkStep(members, 5);
  expect(atFive.next).toBeNull();
  expect(atFive.prev.id).toBe(2);
  expect(atFive.skippedPrev).toBe(2);
  // A score that is not a member has no place and nowhere to step.
  expect(walkStep(members, 99)).toMatchObject({ index: -1, total: 5, next: null, prev: null });
  expect(firstPlayable([member(1, { deleted_at: "x" })])).toBeNull();
});

test("pieces sharing a title are told apart by folder, or by path when the folder is shared too", () => {
  const labels = titleDisambiguators([
    { id: 1, title: "Same", path: "Uploads/a.pdf" },
    { id: 2, title: "same ", path: "Books/a.pdf" },
    { id: 3, title: "Other", path: "Uploads/o.pdf" },
    { id: 4, title: "Twin", path: "Uploads/t1.pdf" },
    { id: 5, title: "Twin", path: "Uploads/t2.pdf" },
    { id: 6, title: "Top", path: "top.pdf" },
    { id: 7, title: "Top", path: ".fermata-trash/top.pdf", deleted_from: "Books/top.pdf" },
  ]);
  expect(labels.get(1)).toBe("Uploads/");
  expect(labels.get(2)).toBe("Books/");
  expect(labels.has(3)).toBe(false);
  expect(labels.get(4)).toBe("Uploads/t1.pdf");
  expect(labels.get(5)).toBe("Uploads/t2.pdf");
  // The top of the library has no folder name to show, and a trashed piece
  // is placed where it came from.
  expect(labels.get(6)).toBe("top.pdf");
  expect(labels.get(7)).toBe("Books/");
});

test("a score taken out of the setlist mid-walk steps on from where it stood", () => {
  // It stood at index 1, between 1 and 3; it is gone now.
  const members = [member(1), member(3), member(4, { deleted_at: "x" }), member(5)];
  const step = walkStep(members, 2, 1);
  expect(step.index).toBe(-1);
  expect(step.next.id).toBe(3);
  expect(step.prev.id).toBe(1);
  // From the end of a shortened list there is only back.
  const atEnd = walkStep([member(1)], 9, 3);
  expect(atEnd.next).toBeNull();
  expect(atEnd.prev.id).toBe(1);
  // Without a last place there is nowhere to step from.
  expect(walkStep(members, 2)).toMatchObject({ next: null, prev: null });
});
