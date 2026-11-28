// The practice session a drill run is logged under (drill-session.js), with a
// stand-in api.
import { expect, test } from "@playwright/test";

import { drillSession } from "../../src/lib/trainer/drill-session.js";

function fakeApi({ failLogs = 0 } = {}) {
  const calls = [];
  let nextId = 41;
  let failures = failLogs;
  return {
    calls,
    async logSession(body) {
      calls.push(["log", body]);
      if (failures > 0) {
        failures -= 1;
        throw new Error("offline");
      }
      nextId += 1;
      return { id: nextId, ...body };
    },
    async patchSession(id, body) {
      calls.push(["patch", id, body]);
      return { id, ...body };
    },
  };
}

const body = (seconds, note) => ({
  activity: "fretboard",
  seconds,
  local_date: "2026-11-25",
  note,
});

// What a create sends: the body plus the run's one key.
const keyed = (b, key = "run-key-1") => ({ ...b, client_key: key });

/** A key maker that counts, so a second run's key is told from the first's. */
function keys() {
  let n = 0;
  return () => `run-key-${++n}`;
}

test("every answer in a run names the one session the run is logged under", async () => {
  const api = fakeApi();
  const session = drillSession(api);
  // Two answers in quick succession share one session, not two.
  const [first, second] = await Promise.all([
    session.open(body(3, "1 question")),
    session.open(body(4, "2 questions")),
  ]);
  expect(first).toBe(42);
  expect(second).toBe(42);
  expect(api.calls.filter(([kind]) => kind === "log")).toHaveLength(1);

  // Stopping brings that same row up to date rather than adding a second.
  const stored = await session.close(body(90, "5 questions"));
  expect(stored.id).toBe(42);
  expect(api.calls.at(-1)).toEqual(["patch", 42, { seconds: 90, note: "5 questions" }]);
});

test("a saved scope's id is kept on the session when the run stops", async () => {
  const api = fakeApi();
  const session = drillSession(api);
  await session.open({ ...body(2, "1 question"), preset_id: 7 });
  await session.close({ ...body(30, "3 questions"), preset_id: 7 });
  expect(api.calls.at(-1)).toEqual(["patch", 42, { seconds: 30, note: "3 questions", preset_id: 7 }]);
});

test("a session that could not be opened leaves the answer unlinked, and is tried again", async () => {
  const api = fakeApi({ failLogs: 1 });
  const session = drillSession(api);
  expect(await session.open(body(2, "1 question"))).toBeNull();
  expect(await session.open(body(5, "2 questions"))).toBe(42);
  await session.close(body(20, "2 questions"));
  expect(api.calls.at(-1)[0]).toBe("patch");
});

function fakeTransport({ postAnswers = { id: 77 } } = {}) {
  const sent = [];
  return {
    sent,
    patch: (url, body) => sent.push(["patch", url, body]),
    post: (url, body) => {
      sent.push(["post", url, body]);
      return Promise.resolve(postAnswers);
    },
  };
}

const settled = () => new Promise((resolve) => setTimeout(resolve, 0));

test("a page going away updates the run's row in place, without waiting", async () => {
  const api = fakeApi();
  const transport = fakeTransport();
  const session = drillSession(api, transport);
  expect(session.id()).toBeNull();
  await session.open(body(1, "1 question"));
  expect(session.id()).toBe(42);
  // Four answers and a minute later, the tab is closed.
  session.leave(body(64, "4 questions"));
  expect(transport.sent).toEqual([
    ["patch", "/api/practice/sessions/42", { seconds: 64, note: "4 questions" }],
  ]);
});

test("a page going away before any session exists logs one, and never a second", async () => {
  const api = fakeApi();
  const transport = fakeTransport();
  const session = drillSession(api, transport, keys());
  session.leave(body(9, "1 question"));
  session.leave(body(9, "1 question")); // beforeunload, then pagehide
  await settled();
  expect(transport.sent.filter(([kind]) => kind === "post")).toEqual([
    ["post", "/api/practice/sessions", keyed(body(9, "1 question"))],
  ]);
  // The page stayed (a cancelled unload or a bfcache restore), so the rest of
  // the run updates the row it logged rather than logging another.
  expect(session.id()).toBe(77);
  expect(await session.open(body(10, "2 questions"))).toBe(77);
  await session.close(body(12, "2 questions"));
  expect(api.calls).toEqual([["patch", 77, { seconds: 12, note: "2 questions" }]]);
});

test("a hidden page only updates a session that exists, and never creates one", async () => {
  const api = fakeApi();
  const transport = fakeTransport();
  const session = drillSession(api, transport);
  session.leave(body(5, "1 question"), { create: false });
  await settled();
  expect(transport.sent).toEqual([]);
  await session.open(body(6, "1 question"));
  session.leave(body(20, "3 questions"), { create: false });
  expect(transport.sent).toEqual([
    ["patch", "/api/practice/sessions/42", { seconds: 20, note: "3 questions" }],
  ]);
});

test("a page leaving while Try again is still logging the row updates that row, not a second", async () => {
  // The open failed, the Stop's log failed, and Try again is in flight when
  // the tab is closed.
  let release;
  const api = fakeApi();
  const slowLog = api.logSession;
  api.logSession = (fields) =>
    new Promise((resolve) => {
      release = () => resolve(slowLog(fields));
    });
  const transport = fakeTransport();
  const session = drillSession(api, transport);
  const retry = session.close(body(40, "2 questions"));
  await settled();
  session.leave(body(40, "2 questions"));
  await settled();
  expect(transport.sent.filter(([kind]) => kind === "post")).toEqual([]);

  release();
  expect((await retry).id).toBe(42);
  await settled();
  expect(transport.sent).toEqual([
    ["patch", "/api/practice/sessions/42", { seconds: 40, note: "2 questions" }],
  ]);
  expect(api.calls.filter(([kind]) => kind === "log")).toHaveLength(1);
});

test("a Stop whose log fails still says so, so it can be tried again", async () => {
  const api = fakeApi({ failLogs: 1 });
  const session = drillSession(api);
  await expect(session.close(body(20, "1 question"))).rejects.toThrow("offline");
  expect(session.id()).toBeNull();
  expect((await session.close(body(20, "1 question"))).id).toBe(42);
});

test("a page-leave log that did not land is tried again by the next stop, under the same key", async () => {
  const api = fakeApi();
  const transport = fakeTransport({ postAnswers: null });
  const session = drillSession(api, transport, keys());
  session.leave(body(9, "1 question"));
  await settled();
  expect(session.id()).toBeNull();
  const stored = await session.close(body(15, "1 question"));
  expect(stored.id).toBe(42);
  // The leave's own body and key, in case it landed after all, and then the
  // stop's time and count onto the row.
  expect(api.calls).toEqual([
    ["log", keyed(body(9, "1 question"))],
    ["patch", 42, { seconds: 15, note: "1 question" }],
  ]);
});

test("a page going away while the session is being created updates it once it lands", async () => {
  const api = fakeApi();
  const transport = fakeTransport();
  const session = drillSession(api, transport);
  const opened = session.open(body(1, "1 question"));
  session.leave(body(30, "2 questions"));
  expect(transport.sent).toEqual([]);
  await opened;
  await Promise.resolve();
  expect(transport.sent).toEqual([
    ["patch", "/api/practice/sessions/42", { seconds: 30, note: "2 questions" }],
  ]);
  expect(api.calls.filter(([kind]) => kind === "log")).toHaveLength(1);
});

test("a run whose session was never opened is still logged when it stops", async () => {
  const api = fakeApi();
  const session = drillSession(api, undefined, keys());
  const stored = await session.close(body(12, "1 question"));
  expect(stored.id).toBe(42);
  expect(api.calls).toEqual([["log", keyed(body(12, "1 question"))]]);
  // A retry after that writes to the same row.
  await session.close(body(12, "1 question"));
  expect(api.calls.at(-1)[0]).toBe("patch");
});

// The server's side of the key: a stored key answers with its row (and refuses
// another body); `lose` drops the next answers after storing.
function keyedServer() {
  const rows = new Map();
  const calls = [];
  let nextId = 100;
  let lose = 0;
  return {
    calls,
    rows,
    loseNext(n) {
      lose = n;
    },
    async logSession(b) {
      calls.push(["log", b]);
      let row = rows.get(b.client_key);
      if (row && JSON.stringify(row.sent) !== JSON.stringify(b)) throw new Error("422 different body");
      if (!row) {
        nextId += 1;
        row = { sent: b, stored: { ...b, id: nextId } };
        rows.set(b.client_key, row);
      }
      if (lose > 0) {
        lose -= 1;
        throw new TypeError("Failed to fetch");
      }
      return row.stored;
    },
    async patchSession(id, patch) {
      calls.push(["patch", id, patch]);
      const row = [...rows.values()].find((r) => r.stored.id === id);
      Object.assign(row.stored, patch);
      return row.stored;
    },
  };
}

test("an open whose answer was lost is found again by the stop, and the run is one session", async () => {
  const server = keyedServer();
  const session = drillSession(server, undefined, keys());
  server.loseNext(1);
  // Stored, but the page never heard: the answer is recorded unlinked.
  expect(await session.open(body(3, "1 question"))).toBeNull();
  const stored = await session.close(body(80, "4 questions"));
  expect(server.rows.size).toBe(1);
  expect(stored).toMatchObject({ id: 101, seconds: 80, note: "4 questions" });
  // The stop resent the open's exact body and key, so the server could not
  // take it for different practice.
  const logs = server.calls.filter(([kind]) => kind === "log").map(([, b]) => b);
  expect(logs).toEqual([keyed(body(3, "1 question")), keyed(body(3, "1 question"))]);
});

test("a stop that lost every answer and is tried again logs the run once", async () => {
  const server = keyedServer();
  const session = drillSession(server, undefined, keys());
  server.loseNext(1);
  await expect(session.close(body(40, "2 questions"))).rejects.toThrow("Failed to fetch");
  // Try again, a little later, with the clock moved on.
  const stored = await session.close(body(41, "2 questions"));
  expect(server.rows.size).toBe(1);
  expect(stored).toMatchObject({ id: 101, seconds: 41 });
});

test("a page leaving after a lost create resends that create and then updates the row", async () => {
  const server = keyedServer();
  const transport = {
    sent: [],
    patch(url, b) {
      this.sent.push(["patch", url, b]);
    },
    async post(url, b) {
      this.sent.push(["post", url, b]);
      return server.logSession(b).catch(() => null);
    },
  };
  const session = drillSession(server, transport, keys());
  server.loseNext(1);
  expect(await session.open(body(2, "1 question"))).toBeNull();
  session.leave(body(30, "3 questions"));
  await settled();
  await settled();
  expect(server.rows.size).toBe(1);
  expect(transport.sent).toEqual([
    ["post", "/api/practice/sessions", keyed(body(2, "1 question"))],
    ["patch", "/api/practice/sessions/101", { seconds: 30, note: "3 questions" }],
  ]);
});

test("every run has a key of its own", async () => {
  const server = keyedServer();
  const make = keys();
  await drillSession(server, undefined, make).close(body(10, "1 question"));
  await drillSession(server, undefined, make).close(body(10, "1 question"));
  expect(server.rows.size).toBe(2);
});

// An api whose session is deleted part way: `gone` keys answer 410, `deletedIds`
// 404, and `lost` keys store the row but lose the first answer.
function deletingApi({ gone = new Set(), deletedIds = new Set(), lost = new Set() } = {}) {
  const calls = [];
  let nextId = 41;
  return {
    calls,
    async logSession(sent) {
      calls.push(["log", sent.client_key, sent.seconds]);
      if (gone.has(sent.client_key)) throw Object.assign(new Error("deleted"), { status: 410 });
      if (lost.has(sent.client_key)) {
        lost.delete(sent.client_key);
        throw new Error("offline");
      }
      nextId += 1;
      return { id: nextId, ...sent };
    },
    async patchSession(id, sent) {
      calls.push(["patch", id, sent.seconds]);
      if (deletedIds.has(id)) throw Object.assign(new Error("not found"), { status: 404 });
      return { id, ...sent };
    },
  };
}

test("a run whose key is refused as deleted carries on with the time since, under a key of its own", async () => {
  // The first answer's create lands, its answer is lost, and the session is
  // deleted by hand before the run stops.
  const gone = new Set();
  const api = deletingApi({ gone, lost: new Set(["run-key-1"]) });
  const session = drillSession(api, undefined, keys());
  expect(await session.open(body(5, "1 question"))).toBeNull();
  gone.add("run-key-1");

  const stored = await session.close(body(120, "6 questions"));
  // Not the whole run: the deleted session took its five seconds with it.
  expect(stored.seconds).toBe(115);
  expect(api.calls).toEqual([
    ["log", "run-key-1", 5],
    ["log", "run-key-1", 5],
    ["log", "run-key-2", 115],
  ]);
  expect(session.id()).toBe(stored.id);
});

test("a run whose row was deleted since it was made carries on afresh, once, with the time since", async () => {
  const deletedIds = new Set();
  const api = deletingApi({ deletedIds });
  const session = drillSession(api, undefined, keys());
  const id = await session.open(body(5, "1 question"));
  deletedIds.add(id);

  const stored = await session.close(body(120, "6 questions"));
  expect(stored.seconds).toBe(115);
  expect(stored.id).not.toBe(id);
  expect(api.calls).toEqual([
    ["log", "run-key-1", 5],
    ["patch", id, 120],
    ["log", "run-key-2", 115],
  ]);
  // And the rest of the run updates the new row, counted the same way.
  const again = await session.close(body(180, "8 questions"));
  expect(again).toMatchObject({ id: stored.id, seconds: 175 });
});

test("a refusal that is not a deletion is not taken for one", async () => {
  const refusing = {
    async logSession() {
      throw Object.assign(new Error("refused"), { status: 422 });
    },
    async patchSession() {
      throw new Error("not reached");
    },
  };
  await expect(drillSession(refusing, undefined, keys()).close(body(60, "1 question"))).rejects.toThrow(
    "refused",
  );

  const api = deletingApi();
  api.patchSession = async () => {
    throw Object.assign(new Error("server busy"), { status: 503 });
  };
  const session = drillSession(api, undefined, keys());
  await session.open(body(5, "1 question"));
  await expect(session.close(body(60, "3 questions"))).rejects.toThrow("server busy");
  expect(api.calls.filter(([kind]) => kind === "log")).toHaveLength(1);
});
