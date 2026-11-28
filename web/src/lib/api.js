// Carries the HTTP status so callers can branch on it rather than on the message.
export class ApiError extends Error {
  constructor(status, message, detail = null) {
    super(message);
    this.status = status;
    // The server's `detail` when it was an object, else null: the
    // transcription save's 409 (#267) names the stored row so it can be loaded.
    this.detail = detail;
  }
}

// FastAPI's own 422 `detail` is a list of objects. `loc` starts with the
// source ("body", "path", "query"), which means nothing on a form, so it's dropped.
function describeValidationErrors(errors) {
  return errors
    .map((e) => {
      const path = Array.isArray(e?.loc)
        ? e.loc.filter((part) => !["body", "path", "query"].includes(part)).join(".")
        : "";
      const message = e?.msg ?? "is not valid";
      return path ? `${path}: ${message}` : message;
    })
    .filter(Boolean)
    .join("; ");
}

/** The ApiError a refused response stands for: FastAPI's `detail`, else the
 * status line (res.statusText is empty over HTTP/2, so it can't stand alone). */
export async function errorFrom(res) {
  let detail = "";
  let structured = null;
  try {
    const body = await res.json();
    if (typeof body?.detail === "string") detail = body.detail;
    else if (Array.isArray(body?.detail)) detail = describeValidationErrors(body.detail);
    else if (body?.detail && typeof body.detail === "object") {
      // A refusal to act on (#267): `message` is the sentence, the object is kept.
      structured = body.detail;
      if (typeof body.detail.message === "string") detail = body.detail.message;
    }
  } catch {
    // not JSON - nothing to extract
  }
  return new ApiError(
    res.status,
    detail || res.statusText || `The request couldn't be completed (${res.status})`,
    structured,
  );
}

async function j(res) {
  if (!res.ok) throw await errorFrom(res);
  return res.json();
}

/** A fetch init sending `body` as JSON. */
export function jsonInit(method, body) {
  return { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
}

/** A query string from `params`, leaving out null, undefined and "". 0, "0" and
 * false are values (key 0 is C major; correct=false asks for wrong answers). */
export function query(params = {}) {
  return new URLSearchParams(
    Object.entries(params).filter(([, v]) => v != null && v !== ""),
  ).toString();
}

export const SESSIONS_URL = "/api/practice/sessions";

const scoreUrl = (id) => `/api/scores/${id}`;

/** A write that outlives the page: an ordinary fetch is cancelled once
 * unloading starts, a keepalive one is carried through. */
export function sendKeepalive(method, url, body) {
  return fetch(url, { ...jsonInit(method, body), keepalive: true });
}

/** An idempotency key for one session create (docs/api.md). getRandomValues, not
 * randomUUID, which needs a secure context that plain-http home hosting lacks. */
export function newClientKey() {
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

// A keyed create is resent when no answer came back or a proxy or restarting
// server answered; any other answer is final.
const RETRY_STATUSES = new Set([502, 503, 504]);
const RETRY_DELAYS_MS = [400, 1200];

const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

/** POST a session with one client_key across retries, so a create whose answer
 * was lost is found by the next attempt instead of logged twice. */
async function postSession(url, body) {
  const init = jsonInit("POST", { ...body, client_key: body.client_key ?? newClientKey() });
  for (let attempt = 0; ; attempt++) {
    const last = attempt >= RETRY_DELAYS_MS.length;
    let res;
    try {
      res = await fetch(url, init);
    } catch (e) {
      if (last) throw e;
      await pause(RETRY_DELAYS_MS[attempt]);
      continue;
    }
    if (!last && RETRY_STATUSES.has(res.status)) {
      await pause(RETRY_DELAYS_MS[attempt]);
      continue;
    }
    return j(res);
  }
}

// The per-score `status` values POST /api/library/trash answers with.
export const TRASH_STATUS = {
  trashed: "trashed",
  notMoved: "failed",
  alreadyInTrash: "already_in_trash",
  notFound: "not_found",
};

export const api = {
  // `params.today` is the browser's date (see currentGoal); the
  // `practiced=recent`/`neglected` filters window on it (#299).
  scores: (params = {}) => fetch(`/api/scores?${query(params)}`).then(j),
  // For a keepalive write sent while the page unloads.
  scoreUrl,
  score: (id) => fetch(scoreUrl(id)).then(j),
  patch: (id, body) =>
    fetch(scoreUrl(id), jsonInit("PATCH", body)).then(j),
  collections: () => fetch("/api/collections").then(j),
  duplicates: () => fetch("/api/duplicates").then(j),
  tags: () => fetch("/api/tags").then(j),
  // The setlists one score is in, for the library's detail pane.
  scoreSetlists: (id) => fetch(`${scoreUrl(id)}/setlists`).then(j),
  // Also where the practice timer's unload beacon is sent.
  practiceUrl: (id) => `${scoreUrl(id)}/practice`,
  // Both session creates retry with a client_key; see postSession.
  logPractice: (id, body) => postSession(api.practiceUrl(id), body),
  practiceSummary: (today) =>
    fetch(`/api/practice/summary?today=${today}`).then(j),
  // How one score is going (#57). Every figure is counted by the server, so
  // the client totals nothing itself (#32).
  scoreProgress: (id, days, today) =>
    fetch(`${scoreUrl(id)}/practice/progress?days=${days}&today=${today}`).then(j),
  // Detail added after the timer has logged the session. An explicit null
  // clears a field.
  patchSession: (id, body) =>
    fetch(`${SESSIONS_URL}/${id}`, jsonInit("PATCH", body)).then(j),
  deleteSession: (id) => fetch(`${SESSIONS_URL}/${id}`, { method: "DELETE" }).then(j),
  // Practice not against a score; `score_id` is required only for "piece".
  logSession: (body) => postSession(SESSIONS_URL, body),
  sessions: (params = {}) => fetch(`${SESSIONS_URL}?${query(params)}`).then(j),
  // The same listing with the response's Date header, which a session check
  // needs to put the device's clock on the server's (sessionChecks.serverSkewMs).
  sessionsWithDate: async (params = {}) => {
    const res = await fetch(`${SESSIONS_URL}?${query(params)}`);
    if (!res.ok) throw await errorFrom(res);
    return { ...(await res.json()), date: res.headers.get("date") };
  },
  practiceHistory: (days, today) =>
    fetch(`/api/practice/history?days=${days}&today=${today}`).then(j),
  // `today` is the browser's date on all of these: the server's is UTC, which
  // west of Greenwich is already tomorrow by evening.
  currentGoal: (today) => fetch(`/api/practice/goals/current?today=${today}`).then(j),
  setGoal: (body, today) =>
    fetch(`/api/practice/goals?today=${today}`, jsonInit("POST", body)).then(j),
  patchGoal: (id, body, today) =>
    fetch(`/api/practice/goals/${id}?today=${today}`, jsonInit("PATCH", body)).then(j),
  deleteGoal: (id) => fetch(`/api/practice/goals/${id}`, { method: "DELETE" }).then(j),
  practiceReview: (weeks, today) =>
    fetch(`/api/practice/review?weeks=${weeks}&today=${today}`).then(j),
  scan: () => fetch("/api/scan", { method: "POST" }).then(j),
  scanStatus: () => fetch("/api/scan/status").then(j),
  // Consents to one refused reconciliation. The token names its exact files,
  // so it can't be replayed against a larger loss.
  acknowledgeScan: (token) =>
    fetch("/api/scan/acknowledge", jsonInit("POST", { token })).then(j),
  // `replace` (#293) resends after a 409 named the existing path; the
  // receipt's `replaced` says whether it was overwritten.
  upload: (file, folder = "Uploads", replace = false) => {
    const fd = new FormData();
    fd.append("file", file);
    return fetch(
      `/api/upload?folder=${encodeURIComponent(folder)}&replace=${replace}`,
      { method: "POST", body: fd },
    ).then(j);
  },
  // --- Managing the library (#56): writes to the user's own files; bulk
  // operations are a dry run, then an apply. `folder` "" is the root.
  moveScore: (id, { folder, filename, dryRun = false } = {}) =>
    fetch(`${scoreUrl(id)}/move`, jsonInit("POST", {
      ...(folder === undefined ? {} : { folder }),
      ...(filename === undefined ? {} : { filename }),
      dry_run: dryRun,
    })).then(j),
  moveScores: (ids, folder, dryRun = true) =>
    fetch("/api/library/move", jsonInit("POST", { score_ids: ids, folder, dry_run: dryRun })).then(j),
  folders: () => fetch("/api/library/folders").then(j),
  createFolder: (path) =>
    fetch("/api/library/folders", jsonInit("POST", { path })).then(j),
  renameFolder: (from, to, dryRun = true) =>
    fetch("/api/library/folders/rename", jsonInit("POST", { from_path: from, to_path: to, dry_run: dryRun })).then(j),
  // Soft: files go to the trash folder and their rows and history stay. One
  // request, with a result per score.
  trashScores: (ids) =>
    fetch("/api/library/trash", jsonInit("POST", { score_ids: ids })).then(j),
  trash: () => fetch("/api/trash").then(j),
  restoreScore: (id) => fetch(`/api/trash/${id}/restore`, { method: "POST" }).then(j),
  // The only destructive call, named so no caller reaches for it by accident.
  destroyScore: (id) => fetch(`/api/trash/${id}`, { method: "DELETE" }).then(j),
  // The content hash makes a changed file a new URL for caches; the server ignores it.
  fileUrl: (id, hash = null) => `${scoreUrl(id)}/file${hash ? `?v=${encodeURIComponent(hash)}` : ""}`,
  thumbUrl: (id) => `${scoreUrl(id)}/thumb`,
  transcription: (id) => fetch(`${scoreUrl(id)}/transcription`).then(j),
  transcribe: (id, body) =>
    fetch(`${scoreUrl(id)}/transcribe`, jsonInit("POST", body ?? {})).then(j),
  // No `format`: the server reads it off the content. `expectedUpdatedAt` (#267)
  // is the edited row's `updated_at` or null; a mismatch is a 409.
  saveTranscription: (id, content, expectedUpdatedAt = null) =>
    fetch(`${scoreUrl(id)}/transcription`, jsonInit("PUT", {
      content,
      ...(expectedUpdatedAt ? { expected_updated_at: expectedUpdatedAt } : {}),
    })).then(j),
  // Deletes only the edited row, leaving the extracted one; may 404.
  deleteTranscription: (id) =>
    fetch(`${scoreUrl(id)}/transcription`, { method: "DELETE" }).then(j),
  transcriptionAnalysis: (id) => fetch(`${scoreUrl(id)}/transcription/analysis`).then(j),
  // Every bar with its status and what the extractor doubted; 404 with no transcription.
  proof: (id) => fetch(`${scoreUrl(id)}/proof`).then(j),
  // `{ status, bars }` or `{ status, pattern_key }`, with
  // `expected_transcription_updated_at`: a 409 means it changed and nothing was written.
  answerProof: (id, body) =>
    fetch(`${scoreUrl(id)}/proof`, jsonInit("PATCH", body)).then(j),
  // Across the library: scores with bars to check (most first), PDFs with no
  // transcription yet, and totals.
  proofQueue: () => fetch("/api/proof").then(j),
  // Bulk transcription (#55): start, then poll status. `scoreIds` and
  // `collection` are exclusive (422); neither means the whole library.
  transcribeBatch: (scoreIds, { collection, reconvert = false } = {}) =>
    fetch("/api/transcribe/batch", jsonInit("POST", {
      ...(scoreIds ? { score_ids: scoreIds } : {}),
      ...(collection !== undefined ? { collection } : {}),
      reconvert,
    })).then(j),
  transcribeBatchStatus: () => fetch("/api/transcribe/batch/status").then(j),
  instruments: () => fetch("/api/instruments").then(j),
  instrumentPresets: () => fetch("/api/instruments/presets").then(j),
  instrumentLimits: () => fetch("/api/instruments/limits").then(j),
  // A whole definition, not a patch: its string count, pitches and frets must agree.
  createInstrument: (body) =>
    fetch("/api/instruments", jsonInit("POST", body)).then(j),
  saveInstrument: (id, body) =>
    fetch(`/api/instruments/${id}`, jsonInit("PUT", body)).then(j),
  deleteInstrument: (id) => fetch(`/api/instruments/${id}`, { method: "DELETE" }).then(j),
  // One row per answered fretboard question (#27, #32), separate from the
  // session that logs the drill's time; see fret-to-note.js.
  logTrainerAttempt: (body) =>
    fetch("/api/trainer/attempts", jsonInit("POST", body)).then(j),
  trainerAttempts: (params = {}) => fetch(`/api/trainer/attempts?${query(params)}`).then(j),
  // The same for chord flash cards (#28), in a table of their own.
  logChordAttempt: (body) =>
    fetch("/api/trainer/chord-attempts", jsonInit("POST", body)).then(j),
  chordAttempts: (params = {}) => fetch(`/api/trainer/chord-attempts?${query(params)}`).then(j),
  // Named drill scopes shared by both drills (#236).
  trainerPresets: () => fetch("/api/trainer/presets").then(j),
  createTrainerPreset: (body) =>
    fetch("/api/trainer/presets", jsonInit("POST", body)).then(j),
  deleteTrainerPreset: (id) => fetch(`/api/trainer/presets/${id}`, { method: "DELETE" }).then(j),
  version: () => fetch("/api/version").then(j),
  // The reverse-proxy identity for this request, for display (#16, #293).
  // Always 200; `username` is null when proxy auth is off or none was sent.
  me: () => fetch("/api/me").then(j),
  settings: () => fetch("/api/settings").then(j),
  putSettings: (values) =>
    fetch("/api/settings", jsonInit("PUT", values)).then(j),
  // --- Export and import (#58). Export returns the zip's blob and the
  // filename from Content-Disposition.
  exportLibrary: async ({ includeTrash = true, includeFiles = true } = {}) => {
    const q = new URLSearchParams({
      include_trash: String(includeTrash),
      include_files: String(includeFiles),
    });
    const res = await fetch(`/api/export?${q}`);
    if (!res.ok) throw await errorFrom(res);
    const blob = await res.blob();
    const disposition = res.headers.get("content-disposition") || "";
    const match = disposition.match(/filename="([^"]+)"/);
    return { blob, filename: match ? match[1] : "fermata-export.zip" };
  },
  // `dryRun` defaults true, like the other bulk operations.
  importLibrary: (file, { dryRun = true } = {}) => {
    const fd = new FormData();
    fd.append("file", file);
    return fetch(`/api/import?dry_run=${dryRun}`, { method: "POST", body: fd }).then(j);
  },
  // --- Setlists (#6). The server owns the order, and every change returns
  // the whole setlist as it now stands.
  setlists: () => fetch("/api/setlists").then(j),
  setlist: (id) => fetch(`/api/setlists/${id}`).then(j),
  createSetlist: (name) =>
    fetch("/api/setlists", jsonInit("POST", { name })).then(j),
  renameSetlist: (id, name) =>
    fetch(`/api/setlists/${id}`, jsonInit("PATCH", { name })).then(j),
  deleteSetlist: (id) => fetch(`/api/setlists/${id}`, { method: "DELETE" }).then(j),
  addToSetlist: (id, scoreId) =>
    fetch(`/api/setlists/${id}/scores`, jsonInit("POST", { score_id: scoreId })).then(j),
  removeFromSetlist: (id, scoreId) =>
    fetch(`/api/setlists/${id}/scores/${scoreId}`, { method: "DELETE" }).then(j),
  // The whole new order: the server rejects anything but a permutation of the members.
  reorderSetlist: (id, scoreIds) =>
    fetch(`/api/setlists/${id}/order`, jsonInit("PUT", { score_ids: scoreIds })).then(j),
};
