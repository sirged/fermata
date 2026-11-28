// support/library.js's throwaway guard on a stub request context: once refused,
// cleanup must delete nothing. Each case runs in a child process, since the
// refusal lasts for the module's life.
import { spawnSync } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { expect, test } from "@playwright/test";

const LIBRARY = path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "browser", "support", "library.js");

// Guards a library holding `rows`, then empties it, and prints every request
// the stub saw as JSON.
const SCRIPT = `
const { emptyTheLibrary, refuseUnlessThrowaway } = await import(process.argv[1]);
const rows = JSON.parse(process.argv[2]);
const seen = [];
const answer = (body) => ({ ok: () => true, status: () => 200, text: async () => "", json: async () => body });
const request = {
  get: async (url) => {
    seen.push("GET " + url);
    if (url === "/api/scan/status") return answer({ scanning: false });
    if (url === "/api/scores") return answer(rows);
    return answer([]);
  },
  delete: async (url) => {
    seen.push("DELETE " + url);
    return answer({});
  },
};
let guard = "passed";
try {
  await refuseUnlessThrowaway(request);
} catch {
  guard = "refused";
}
let cleanup = "ran";
try {
  await emptyTheLibrary(request);
} catch {
  cleanup = "stopped";
}
console.log(JSON.stringify({ guard, cleanup, seen }));
`;

function guardThenClean(rows) {
  const run = spawnSync(process.execPath, ["--input-type=module", "-e", SCRIPT, LIBRARY, JSON.stringify(rows)], {
    encoding: "utf8",
  });
  expect(run.status, run.stderr).toBe(0);
  return JSON.parse(run.stdout.trim().split("\n").pop());
}

test("a refused backend is not cleaned up afterwards", () => {
  const result = guardThenClean([{ id: 7, path: "Someone/real.pdf", missing_since: null }]);
  expect(result.guard).toBe("refused");
  expect(result.cleanup).toBe("stopped");
  expect(result.seen).toEqual(["GET /api/scores"]);
});

test("a backend the guard accepts is cleaned up as usual", () => {
  const result = guardThenClean([]);
  expect(result.guard).toBe("passed");
  expect(result.cleanup).toBe("ran");
  expect(result.seen).toContain("GET /api/trash");
});
