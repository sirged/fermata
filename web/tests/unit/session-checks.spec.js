// What a stopped practice timer stores, when it asks about it, and how the
// question finds - and refuses to mistake - the session it is about.
import { expect, test } from "@playwright/test";

import {
  PRACTICE_MAX_SECONDS,
  confirmCheckedSession,
  findCheckedSession,
  measureSession,
  serverSkewMs,
} from "../../src/lib/sessionChecks.js";

test("an ordinary session is stored as measured and asked nothing", () => {
  expect(measureSession(1800, 0)).toEqual({ stored: 1800, check: null });
});

test("time the timer could not run is asked about, with the seen part offered back", () => {
  const { stored, check } = measureSession(600 + 8 * 3600, 8 * 3600);
  expect(stored).toBe(600 + 8 * 3600);
  expect(check).toEqual({ total: stored, unseen: 8 * 3600, stored, seen: 600 });
});

test("a session past the ceiling is stored at it, and nothing offered is longer", () => {
  // Awake for all of 25 hours: the time the timer saw is more than a session
  // can hold, and keeping it must still be a length the stored row can take.
  const { stored, check } = measureSession(25 * 3600, 0);
  expect(stored).toBe(PRACTICE_MAX_SECONDS);
  expect(check.total).toBe(25 * 3600);
  expect(check.seen).toBe(PRACTICE_MAX_SECONDS);
  expect(check.seen).toBeLessThanOrEqual(check.stored);
});

test("a long session the page saw throughout is still asked about", () => {
  expect(measureSession(5 * 3600, 0).check).not.toBeNull();
});

const stashedAt = Date.parse("2026-11-24T08:00:00Z");
const check = { scoreId: 3, localDate: "2026-11-24", stored: 29_400, createdAt: stashedAt };
const row = (id, startedAt, rest = {}) => ({
  id,
  score_id: 3,
  local_date: "2026-11-24",
  seconds: 29_400,
  started_at: startedAt,
  ...rest,
});

test("a check without an id finds the newest matching session not already claimed", () => {
  const sessions = [
    row(7, "2026-11-24 08:00:01"),
    row(9, "2026-11-24 08:00:02"),
    row(8, "2026-11-24 08:00:03", { seconds: 600 }),
    row(10, "2026-11-24 08:00:04", { score_id: 4 }),
  ];
  expect(findCheckedSession(sessions, check).id).toBe(9);
  expect(findCheckedSession(sessions, check, new Set([9])).id).toBe(7);
  expect(findCheckedSession([], check)).toBeNull();
});

test("an older session that merely matches is not taken for the one the beacon stored", () => {
  // Same piece, day and length, but stored hours before the question was
  // stashed: somebody else's practice, not the session it is about.
  expect(findCheckedSession([row(4, "2026-11-24 02:00:00")], check)).toBeNull();
  // A clock a little wrong on either side is allowed for.
  expect(findCheckedSession([row(5, "2026-11-24 07:30:00")], check).id).toBe(5);
});

test("a device clock hours off the server's still finds the beacon's session", () => {
  // The device clock runs two hours ahead: compared raw, a row stored a second
  // after the stash looks two hours too old.
  const ahead = { ...check, createdAt: stashedAt + 2 * 3600 * 1000 };
  const sessions = [row(6, "2026-11-24 08:00:01")];
  expect(findCheckedSession(sessions, ahead)).toBeNull();
  const skew = serverSkewMs("Tue, 24 Nov 2026 08:00:05 GMT", ahead.createdAt + 5000);
  expect(skew).toBe(-2 * 3600 * 1000);
  expect(findCheckedSession(sessions, ahead, new Set(), skew).id).toBe(6);
  // No readable header, no correction.
  expect(serverSkewMs(null)).toBe(0);
});

test("a check's id, once attached, is not replaced by a later match", async () => {
  const values = {};
  const checks = await freshChecks({
    getItem: (k) => values[k] ?? null,
    setItem: (k, v) => (values[k] = v),
    removeItem: (k) => delete values[k],
  });
  try {
    checks.stashCheck(aCheck("3:3"));
    checks.attachSessionId("3:3", 12);
    checks.attachSessionId("3:3", 7);
    expect(checks.pendingChecks().map((c) => c.id)).toEqual([12]);
  } finally {
    delete globalThis.localStorage;
  }
});

test("an id is confirmed only while it still holds the same session", () => {
  const checked = { ...check, id: 1 };
  expect(confirmCheckedSession([row(1, "2026-11-24 08:00:01")], checked).id).toBe(1);
  // Deleted, and the id handed to an ordinary fifteen minutes since.
  expect(confirmCheckedSession([row(1, "2026-11-24 09:00:00", { seconds: 900 })], checked)).toBeNull();
  expect(confirmCheckedSession([], checked)).toBeNull();
});

/** A fresh copy of the module, so each storage case starts from nothing. */
async function freshChecks(storage) {
  globalThis.localStorage = storage;
  return import(`../../src/lib/sessionChecks.js?case=${Math.random()}`);
}

const aCheck = (key) => ({
  key,
  id: null,
  scoreId: 3,
  localDate: "2026-11-24",
  title: null,
  total: 29_400,
  unseen: 28_800,
  stored: 29_400,
  seen: 600,
  createdAt: Date.now(),
});

test("a stored value that is not a check is dropped rather than thrown on", async () => {
  const values = { "fermata.sessionChecks": "[null, 3, {\"key\": 1}]" };
  const checks = await freshChecks({
    getItem: (k) => values[k] ?? null,
    setItem: (k, v) => (values[k] = v),
    removeItem: (k) => delete values[k],
  });
  try {
    expect(checks.pendingChecks()).toEqual([]);
    expect(() => checks.stashCheck(aCheck("3:1"))).not.toThrow();
    expect(checks.pendingChecks().map((c) => c.key)).toEqual(["3:1"]);
  } finally {
    delete globalThis.localStorage;
  }
});

test("a full store keeps the unanswered checks, and records an answer once a write fits", async () => {
  // A full store, as browsers enforce one: a write that would grow it is
  // refused, and one that does not still lands.
  const values = {};
  const storage = {
    getItem: (k) => values[k] ?? null,
    setItem: (k, v) => {
      if (v.length > (values[k]?.length ?? 0)) throw new DOMException("the store is full", "QuotaExceededError");
      values[k] = v;
    },
    removeItem: (k) => delete values[k],
  };
  const createdAt = Date.now();
  const check = (key) => ({ ...aCheck(key), createdAt });
  values["fermata.sessionChecks"] = JSON.stringify([check("3:4"), check("3:5")]);
  const page = await freshChecks(storage);
  try {
    // A new question does not fit; the page still asks it.
    page.stashCheck(check("3:6"));
    expect(page.pendingChecks().map((c) => c.key)).toEqual(["3:4", "3:5", "3:6"]);
    // The questions already stored are still there for the next load.
    expect((await freshChecks(storage)).pendingChecks().map((c) => c.key)).toEqual(["3:4", "3:5"]);

    // Answering one makes room, so the next write lands: the answer and the
    // new question are both recorded.
    page.settleCheck("3:4");
    expect(page.pendingChecks().map((c) => c.key)).toEqual(["3:5", "3:6"]);
    expect((await freshChecks(storage)).pendingChecks().map((c) => c.key)).toEqual(["3:5", "3:6"]);
  } finally {
    delete globalThis.localStorage;
  }
});

test("with storage refused, a check is kept for the life of the page", async () => {
  const refuse = () => {
    throw new Error("storage is disabled");
  };
  const checks = await freshChecks({ getItem: refuse, setItem: refuse, removeItem: refuse });
  try {
    checks.stashCheck(aCheck("3:2"));
    expect(checks.pendingChecks().map((c) => c.key)).toEqual(["3:2"]);
    checks.settleCheck("3:2");
    expect(checks.pendingChecks()).toEqual([]);
  } finally {
    delete globalThis.localStorage;
  }
});
