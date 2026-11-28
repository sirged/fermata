// Per-device preferences: read back as kept, and never thrown on when the
// browser refuses storage.
import { expect, test } from "@playwright/test";

import { readFlag, readJson, readPref, writeFlag, writeJson, writePref } from "../../src/lib/storage.js";

function store({ refuse = false } = {}) {
  const items = new Map();
  const guard = () => {
    if (refuse) throw new Error("blocked");
  };
  return {
    items,
    getItem: (k) => (guard(), items.has(k) ? items.get(k) : null),
    setItem: (k, v) => (guard(), items.set(k, String(v))),
    removeItem: (k) => (guard(), items.delete(k)),
  };
}

test.afterEach(() => {
  delete globalThis.localStorage;
  delete globalThis.sessionStorage;
});

test("a preference reads back as kept, and an unknown value as the fallback", () => {
  globalThis.localStorage = store();
  expect(readPref("view", "grid")).toBe("grid");
  expect(writePref("view", "list")).toBe(true);
  expect(readPref("view", "grid", ["grid", "list"])).toBe("list");
  writePref("view", "tiles");
  expect(readPref("view", "grid", ["grid", "list"])).toBe("grid");
  writeFlag("dim", true);
  expect(readFlag("dim")).toBe(true);
  writeFlag("dim", false);
  expect(readFlag("dim", true)).toBe(false);
  expect(readFlag("never-set", true)).toBe(true);
});

test("JSON round-trips, null removes it, and junk reads as the fallback", () => {
  globalThis.localStorage = store();
  globalThis.sessionStorage = store();
  writeJson("bpm", { tempo: 90 });
  expect(readJson("bpm")).toEqual({ tempo: 90 });
  writeJson("bpm", null);
  expect(globalThis.localStorage.items.has("bpm")).toBe(false);
  globalThis.localStorage.setItem("bad", "{not json");
  expect(readJson("bad", [])).toEqual([]);
  writeJson("draft", [1], { session: true });
  expect(readJson("draft", null, { session: true })).toEqual([1]);
  expect(readJson("draft")).toBeNull();
});

test("storage that throws gives the fallbacks and reports the writes as not kept", () => {
  globalThis.localStorage = store({ refuse: true });
  expect(readPref("view", "grid")).toBe("grid");
  expect(writePref("view", "list")).toBe(false);
  expect(readFlag("dim", true)).toBe(true);
  expect(readJson("bpm", 7)).toBe(7);
  expect(writeJson("bpm", 1)).toBe(false);
  delete globalThis.localStorage;
  expect(readPref("view", "grid")).toBe("grid");
});
