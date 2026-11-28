// The sessions the practice page keeps until the server confirms them
// (unsaved-sessions.js), against a stand-in localStorage that may refuse.
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { expect, test } from "@playwright/test";

import {
  MAX_BACKDATE_DAYS,
  dropUnsaved,
  forgetLetGo,
  keepUnsaved,
  letGoCounts,
  resetForTests,
  unsavedSessions,
} from "../../src/lib/unsaved-sessions.js";

const KEY = "fermata.unsavedSessions";
// Noon on a fixed day, so day arithmetic never meets a midnight.
const NOW = new Date(2026, 10, 27, 12).getTime();

/** A localStorage stand-in. `refuse` is "read" (every access throws, as
 * blocked storage does) or "write" (writes throw, as a full store does). */
function storage({ refuse = null, initial = {} } = {}) {
  const items = new Map(Object.entries(initial));
  return {
    items,
    getItem(name) {
      if (refuse === "read") throw new Error("blocked");
      return items.has(name) ? items.get(name) : null;
    },
    setItem(name, value) {
      if (refuse) throw new Error(refuse === "write" ? "quota" : "blocked");
      items.set(name, String(value));
    },
    removeItem(name) {
      if (refuse === "read") throw new Error("blocked");
      items.delete(name);
    },
  };
}

function use(store) {
  globalThis.localStorage = store;
  resetForTests();
  return store;
}

function entry(key, localDate = "2026-11-27", extra = {}) {
  return {
    body: { activity: "technique", seconds: 600, local_date: localDate, client_key: key },
    patch: null,
    expected: null,
    ...extra,
  };
}

const keysOf = (list) => list.map((e) => e.body.client_key);

test.afterEach(() => {
  delete globalThis.localStorage;
  resetForTests();
});

test("a kept session stays kept, in storage, until it is dropped", () => {
  const store = use(storage());
  keepUnsaved(entry("a", "2026-11-27", { patch: { rating: 4 }, expected: { rating: [null] } }), NOW);
  keepUnsaved(entry("b"), NOW);
  expect(keysOf(unsavedSessions(NOW))).toEqual(["a", "b"]);
  expect(JSON.parse(store.items.get(KEY)).entries.map((e) => e.body.client_key)).toEqual(["a", "b"]);
  expect(unsavedSessions(NOW)[0]).toMatchObject({ patch: { rating: 4 }, expected: { rating: [null] } });

  // Kept again under the same key, it replaces itself rather than doubling.
  keepUnsaved(entry("a", "2026-11-27", { patch: { rating: 5 } }), NOW);
  expect(keysOf(unsavedSessions(NOW))).toEqual(["b", "a"]);

  dropUnsaved("a");
  dropUnsaved("b");
  expect(unsavedSessions(NOW)).toEqual([]);
  expect(store.items.has(KEY)).toBe(false);
});

test("the window kept is the server's own, which takes a practice day up to 400 days back", () => {
  const source = fs.readFileSync(
    path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "..", "..", "server", "fermata", "practice.py"),
    "utf8",
  );
  const server = Number(/^MAX_BACKDATE_DAYS = (\d+)$/m.exec(source)?.[1]);
  expect(server).toBe(400);
  expect(MAX_BACKDATE_DAYS).toBe(server);
  // So a session held back for most of a year is still kept and sent.
  use(storage());
  const spring = new Date(NOW - 300 * 86_400_000);
  const day = `${spring.getFullYear()}-${String(spring.getMonth() + 1).padStart(2, "0")}-${String(spring.getDate()).padStart(2, "0")}`;
  keepUnsaved(entry("from-spring", day), NOW);
  expect(keysOf(unsavedSessions(NOW))).toEqual(["from-spring"]);
  expect(letGoCounts()).toEqual({ expired: 0, changed: 0 });
});

test("one too far back for the server to take is let go, pruned from storage, and counted", () => {
  const store = use(storage());
  const edge = new Date(NOW - MAX_BACKDATE_DAYS * 86_400_000);
  const day = (d) =>
    `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  const beyond = new Date(edge.getTime() - 86_400_000);
  keepUnsaved(entry("on-the-edge", day(edge)), NOW);
  keepUnsaved(entry("a-day-past-it", day(beyond)), NOW);
  // Kept when it was written in time, then read once it has aged out.
  expect(keysOf(unsavedSessions(NOW))).toEqual(["on-the-edge"]);
  expect(JSON.parse(store.items.get(KEY)).entries.map((e) => e.body.client_key)).toEqual([
    "on-the-edge",
  ]);
  expect(letGoCounts()).toEqual({ expired: 1, changed: 0 });

  // A day later the other goes too.
  expect(unsavedSessions(NOW + 86_400_000)).toEqual([]);
  expect(letGoCounts()).toEqual({ expired: 2, changed: 0 });

  forgetLetGo();
  expect(letGoCounts()).toEqual({ expired: 0, changed: 0 });
  expect(store.items.has(KEY)).toBe(false);
});

test("a patch refused over a change made elsewhere is counted; a deletion is not", () => {
  use(storage());
  keepUnsaved(entry("changed"), NOW);
  keepUnsaved(entry("deleted"), NOW);
  dropUnsaved("changed", "changed");
  dropUnsaved("deleted");
  // Dropping a key not kept is nothing.
  dropUnsaved("never-kept", "changed");
  expect(unsavedSessions(NOW)).toEqual([]);
  expect(letGoCounts()).toEqual({ expired: 0, changed: 1 });
});

test("anything malformed in storage is dropped rather than thrown on", () => {
  const good = entry("good");
  use(
    storage({
      initial: {
        [KEY]: JSON.stringify({
          entries: [
            good,
            null,
            "text",
            { body: { client_key: "no-seconds", local_date: "2026-11-27" }, keptAt: NOW },
            { body: { client_key: 7, seconds: 60, local_date: "2026-11-27" }, keptAt: NOW },
            { ...entry("no-kept-at"), keptAt: undefined },
          ].map((e) => (e === good ? { ...good, keptAt: NOW } : e)),
          letGo: { expired: "many", changed: -2 },
        }),
      },
    }),
  );
  expect(keysOf(unsavedSessions(NOW))).toEqual(["good"]);
  expect(letGoCounts()).toEqual({ expired: 0, changed: 0 });

  use(storage({ initial: { [KEY]: "{not json" } }));
  expect(unsavedSessions(NOW)).toEqual([]);
  use(storage({ initial: { [KEY]: JSON.stringify([entry("an-old-shape")]) } }));
  expect(unsavedSessions(NOW)).toEqual([]);
});

test("storage that refuses to be read keeps the list for the life of the page", () => {
  use(storage({ refuse: "read" }));
  keepUnsaved(entry("a"), NOW);
  keepUnsaved(entry("b"), NOW);
  expect(keysOf(unsavedSessions(NOW))).toEqual(["a", "b"]);
  dropUnsaved("a");
  expect(keysOf(unsavedSessions(NOW))).toEqual(["b"]);
});

test("a full store does not lose an entry to the stale list it still holds", () => {
  const store = use(storage());
  keepUnsaved(entry("older"), NOW);
  // The store fills up: from here every write is refused, and the stored
  // list still says only "older".
  store.setItem = () => {
    throw new Error("quota");
  };
  keepUnsaved(entry("newer"), NOW);
  expect(keysOf(unsavedSessions(NOW))).toEqual(["older", "newer"]);
  dropUnsaved("older");
  expect(keysOf(unsavedSessions(NOW))).toEqual(["newer"]);

  // Room again: the next write lands, and storage is the true copy again.
  store.setItem = (name, value) => store.items.set(name, String(value));
  keepUnsaved(entry("third"), NOW);
  expect(JSON.parse(store.items.get(KEY)).entries.map((e) => e.body.client_key)).toEqual([
    "newer",
    "third",
  ]);
  expect(keysOf(unsavedSessions(NOW))).toEqual(["newer", "third"]);
});
