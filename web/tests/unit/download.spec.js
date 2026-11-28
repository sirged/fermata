// Saving a file the page made: the link is clicked once, and its URL kept
// until the browser has had time to start the download.
import { expect, test } from "@playwright/test";

import { REVOKE_AFTER_MS, saveBlob } from "../../src/lib/download.js";

test("the link is clicked with the file's name, and its URL revoked only later", async () => {
  const revoked = [];
  const clicked = [];
  const urls = { createObjectURL: () => "blob:x", revokeObjectURL: (u) => revoked.push(u) };
  const link = { click: () => clicked.push([link.href, link.download]), remove: () => {} };
  const doc = { createElement: () => link, body: { appendChild: () => {} } };
  const realTimeout = globalThis.setTimeout;
  const timers = [];
  globalThis.setTimeout = (fn, ms) => timers.push({ fn, ms });
  try {
    saveBlob(new Blob(["a"]), "export.zip", { urls, doc });
  } finally {
    globalThis.setTimeout = realTimeout;
  }
  expect(clicked).toEqual([["blob:x", "export.zip"]]);
  expect(revoked).toEqual([]);
  expect(timers.map((t) => t.ms)).toEqual([REVOKE_AFTER_MS]);
  timers[0].fn();
  expect(revoked).toEqual(["blob:x"]);
});
