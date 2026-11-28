// Uploads, scans and cleanup on the real library. The run shares one server and
// one throwaway library, so whatever a spec leaves stays for every later spec.
import { expect } from "@playwright/test";

/** The throwaway library's folder on disk, published by playwright.config.js. */
export function libraryDir() {
  const dir = process.env.FERMATA_TEST_LIBRARY_DIR;
  if (!dir) throw new Error("FERMATA_TEST_LIBRARY_DIR is not set - see playwright.config.js");
  return dir;
}

/** Every score in the library, trash left out. */
export async function scores(request) {
  return (await request.get("/api/scores")).json();
}

// Fails unless `allowed` accepts every row (a foreign row means this isn't the
// throwaway instance), and returns the rows. `because` names what's at stake.
export async function refuseUnlessThrowaway(request, { allowed = () => false, because } = {}) {
  const existing = await scores(request);
  const foreign = existing.filter((s) => !allowed(s));
  if (foreign.length) refused = true;
  expect(
    foreign,
    "refusing to run: this backend has scores in its library that the suite did not put there, " +
      `so it is not the throwaway instance the suite creates${because ? ` - and ${because}` : ""}`,
  ).toEqual([]);
  return existing;
}

// Set once a guard has refused: after hooks still run when beforeEach fails,
// and must not delete from a backend that isn't the throwaway.
let refused = false;

// Throws once a guard in this worker has refused the backend; call it before
// any cleanup that deletes through the API.
export function stopIfRefused() {
  if (refused) {
    throw new Error("not cleaning up: a guard refused this backend as not the throwaway instance the suite creates");
  }
}

// The scan runs on a background thread, and a loaded runner is slow.
export const SCAN_DEADLINE_MS = 30_000;

/** Waits until no scan at all is running, then returns the idle status.
 *  Pass a shared `deadline` to bound several waits together. */
export async function scanSettled(request, deadline = Date.now() + SCAN_DEADLINE_MS) {
  for (;;) {
    const status = await (await request.get("/api/scan/status")).json();
    if (!status.scanning) return status;
    if (Date.now() > deadline) throw new Error("a scan never finished");
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
}

// Runs a scan this call started and returns its final status. POST /api/scan
// doesn't queue (`started: false` while one runs), so a running one is waited out.
export async function scanAndWait(request) {
  const deadline = Date.now() + SCAN_DEADLINE_MS;
  for (;;) {
    await scanSettled(request, deadline);
    const res = await (await request.post("/api/scan")).json();
    if (res.started) break;
    if (Date.now() > deadline) throw new Error("no scan this call started ever began");
  }
  return scanSettled(request, deadline);
}

// Waits for `name` (a whole path, or a whole tail unless `exact`) to appear,
// then for its scan to finish (moves and deletes are refused during one;
// `settle: false` skips it), and returns its row.
export async function waitForScore(request, name, { settle = true, exact = false } = {}) {
  const matches = (p) => p === name || (!exact && p.endsWith(`/${name}`));
  let found;
  await expect(async () => {
    const scores = await (await request.get("/api/scores")).json();
    found = scores.find((s) => matches(s.path));
    expect(found, `the uploaded score ${name} never appeared in the library`).toBeTruthy();
  }).toPass({ timeout: SCAN_DEADLINE_MS });
  if (settle) await scanSettled(request);
  return found;
}

/** Uploads `buffer` as `folder/name` through the real /api/upload and returns
 *  the indexed row at exactly that path (see waitForScore). */
export async function uploadScore(
  request,
  name,
  buffer,
  { folder = "Uploads", mimeType = "application/octet-stream", replace = false, settle = true } = {},
) {
  const query = `folder=${encodeURIComponent(folder)}${replace ? "&replace=true" : ""}`;
  const res = await request.post(`/api/upload?${query}`, {
    multipart: { file: { name, mimeType, buffer } },
  });
  expect(res.ok(), await res.text()).toBe(true);
  return waitForScore(request, `${folder}/${name}`, { settle, exact: true });
}

// A 409 (a change in flight, not always visible in the scan status) is retried
// until the deadline; any other failure fails, as a leftover score lingers.
async function deleteOrFail(request, url, what) {
  const deadline = Date.now() + SCAN_DEADLINE_MS;
  for (;;) {
    const res = await request.delete(url);
    if (res.status() === 409 && Date.now() < deadline) {
      await scanSettled(request, deadline);
      await new Promise((resolve) => setTimeout(resolve, 200));
      continue;
    }
    expect(res.ok(), `${what}: ${res.status()} ${await res.text()}`).toBe(true);
    return;
  }
}

/** Removes every score, purging the trash too (a DELETE only trashes). */
export async function emptyTheLibrary(request) {
  stopIfRefused();
  await scanSettled(request);
  for (const score of await (await request.get("/api/scores")).json()) {
    await deleteOrFail(request, `/api/scores/${score.id}`, `trashing score ${score.id}`);
  }
  for (const score of await (await request.get("/api/trash")).json()) {
    await deleteOrFail(request, `/api/trash/${score.id}`, `purging score ${score.id}`);
  }
}
