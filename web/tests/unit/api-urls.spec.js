// What api.js builds: URLs for callers that can't use fetch, query strings,
// JSON writes and the errors a refusal turns into.
import { expect, test } from "@playwright/test";

import { api, errorFrom, jsonInit, query } from "../../src/lib/api.js";

test("a score's practice URL is built from its own resource", () => {
  expect(api.practiceUrl(7)).toBe("/api/scores/7/practice");
  expect(api.practiceUrl(7).startsWith(api.scoreUrl(7))).toBe(true);
});

test("a score's file URL names the file's hash when there is one", () => {
  expect(api.fileUrl(7, "ab12")).toBe("/api/scores/7/file?v=ab12");
  expect(api.fileUrl(7, "a b&c")).toBe("/api/scores/7/file?v=a%20b%26c");
  expect(api.fileUrl(7)).toBe("/api/scores/7/file");
  expect(api.fileUrl(7, "")).toBe("/api/scores/7/file");
});

test("a query leaves out unset filters but keeps zero, false and the key of C major", () => {
  expect(query({ key: "0", correct: false, kind: "", tag: null, x: undefined, n: 0, q: "a b" })).toBe(
    "key=0&correct=false&n=0&q=a+b",
  );
  expect(query()).toBe("");
});

test("a refusal's error carries the server's sentence, a validation list or the object it sent", async () => {
  const refused = (status, body) => errorFrom(new Response(JSON.stringify(body), { status }));
  expect((await refused(404, { detail: "No such score." })).message).toBe("No such score.");
  const invalid = await refused(422, { detail: [{ loc: ["body", "name"], msg: "is too long" }] });
  expect(invalid.message).toBe("name: is too long");
  const conflict = await refused(409, { detail: { message: "Changed elsewhere.", source: "edited" } });
  expect([conflict.status, conflict.message, conflict.detail.source]).toEqual([409, "Changed elsewhere.", "edited"]);
  const bare = await errorFrom(new Response("oops", { status: 502 }));
  expect(bare.message).toContain("502");
});

test("a JSON write names its method and sends its body as JSON", () => {
  expect(jsonInit("PATCH", { a: 1 })).toEqual({
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: '{"a":1}',
  });
});
