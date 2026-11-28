// Over-long timer sessions waiting to be kept, trimmed or discarded. The session
// is stored first; the question waits in localStorage for whichever page is open.
import { writeJson } from "./storage.js";

// The server's ceiling on one session (practice.MAX_SESSION_SECONDS): a longer
// one is stored at this length rather than refused.
export const PRACTICE_MAX_SECONDS = 86_400;
// A tick gap longer than this is time the timer couldn't run (a suspended tab);
// a hidden desktop tab ticks about once a minute.
export const PRACTICE_GAP_SECONDS = 300;
// Asked about even when the page saw all of it: a timer left running is the
// ordinary way to get a session this long.
export const PRACTICE_LONG_SECONDS = 4 * 3600;
// Unanswered for a week, a question is dropped; the session stays as stored.
const CHECK_MAX_AGE_MS = 7 * 24 * 3600 * 1000;
// How long before the stash a matching session may have been stored. Both
// times are on the server's clock (findCheckedSession), so this is only slack.
const STASH_SLACK_MS = 3600 * 1000;

const STORAGE_KEY = "fermata.sessionChecks";
export const CHECKS_CHANGED = "fermata:session-checks";
// Sent when a checked session is trimmed or discarded, so a page showing it
// can show the new length or drop it.
export const SESSION_SETTLED = "fermata:session-settled";

/** What a stopped timer stores and the question to ask, if any. `seen` never
 * exceeds what was stored, so keeping it is always a valid trim. */
export function measureSession(totalSeconds, unseenSeconds) {
  const total = Math.max(0, Math.floor(totalSeconds));
  const unseen = Math.min(total, Math.max(0, Math.floor(unseenSeconds)));
  const stored = Math.min(total, PRACTICE_MAX_SECONDS);
  const seen = Math.min(total - unseen, stored);
  const implausible =
    total > PRACTICE_MAX_SECONDS ||
    unseen >= PRACTICE_GAP_SECONDS ||
    total >= PRACTICE_LONG_SECONDS;
  return { stored, check: implausible ? { total, unseen, stored, seen } : null };
}

/** Count time since `clock.lastTick` (ms) as unseen when the gap is too long,
 * and move the tick on. Returns `clock`. */
export function noteGap(clock, now) {
  const gap = now - clock.lastTick;
  if (gap > PRACTICE_GAP_SECONDS * 1000) clock.unseenMs += gap;
  clock.lastTick = now;
  return clock;
}

/** Whether a stored entry is a check this code can act on; others are dropped. */
function isCheck(c) {
  return (
    c !== null &&
    typeof c === "object" &&
    typeof c.key === "string" &&
    Number.isInteger(c.scoreId) &&
    typeof c.localDate === "string" &&
    Number.isInteger(c.stored) &&
    Number.isInteger(c.total) &&
    Number.isInteger(c.unseen) &&
    Number.isInteger(c.seen) &&
    Number.isFinite(c.createdAt) &&
    (c.id == null || Number.isInteger(c.id))
  );
}

// The page's own copy. Storage that refuses a read isn't used again; a refused
// write is retried on each later write, and this copy is the true one meanwhile.
let memory = [];
let storageUsable = true;
let writePending = false;

// Not readJson: a refused read must keep this copy, and readJson answers it
// the same as an empty store.
function read() {
  if (storageUsable && !writePending) {
    let raw = null;
    try {
      raw = localStorage.getItem(STORAGE_KEY);
    } catch {
      storageUsable = false;
    }
    if (storageUsable) {
      let parsed = [];
      try {
        parsed = raw == null ? [] : JSON.parse(raw);
      } catch {
        parsed = [];
      }
      memory = Array.isArray(parsed) ? parsed.filter(isCheck) : [];
    }
  }
  return memory.slice();
}

function write(list) {
  memory = list.slice();
  if (storageUsable) writePending = !writeJson(STORAGE_KEY, list.length ? list : null);
  try {
    window.dispatchEvent(new CustomEvent(CHECKS_CHANGED));
  } catch {
    // no window to tell
  }
}

/** Every check still waiting, oldest first, without any past its age. */
export function pendingChecks(now = Date.now()) {
  const list = read();
  const fresh = list.filter((c) => now - c.createdAt < CHECK_MAX_AGE_MS);
  if (fresh.length !== list.length) write(fresh);
  return fresh;
}

export function stashCheck(check) {
  write([...read().filter((c) => c.key !== check.key), check]);
}

/** Give a check its session's id, once: the first id attached is never replaced. */
export function attachSessionId(key, id) {
  write(read().map((c) => (c.key === key && c.id == null ? { ...c, id } : c)));
}

export function settleCheck(key) {
  write(read().filter((c) => c.key !== key));
}

/** Drop every check about session `id`: it was changed or deleted by hand,
 * which answers whatever the check would have asked. */
export function settleChecksForSession(id) {
  const list = read();
  const kept = list.filter((c) => c.id !== id);
  if (kept.length !== list.length) write(kept);
}

/** Whether an API session row matches a check on every field they share. */
function isAbout(session, check) {
  return (
    session.score_id === check.scoreId &&
    session.local_date === check.localDate &&
    session.seconds === check.stored
  );
}

/** How far the server's clock runs ahead of this device's, from the `Date`
 * header of a response received at `receivedAt` (device time). 0 without one. */
export function serverSkewMs(dateHeader, receivedAt = Date.now()) {
  const serverNow = Date.parse(dateHeader ?? "");
  return Number.isFinite(serverNow) ? serverNow - receivedAt : 0;
}

/** The server's UTC timestamp ("YYYY-MM-DD HH:MM:SS") as milliseconds. */
function storedAt(session) {
  return Date.parse(`${String(session.started_at ?? "").replace(" ", "T")}Z`);
}

/** The stored session a check without an id is about: same score, day and
 * length, newest first, unclaimed. `skewMs` puts the device clock on the server's. */
export function findCheckedSession(sessions, check, claimed = new Set(), skewMs = 0) {
  const earliest = check.createdAt + skewMs - STASH_SLACK_MS;
  const matches = (sessions ?? []).filter(
    (s) => isAbout(s, check) && !claimed.has(s.id) && storedAt(s) >= earliest,
  );
  return matches.reduce((best, s) => (best == null || s.id > best.id ? s : best), null);
}

/** The row a check with an id is still about, or null. Ids are reused after
 * the highest row is deleted, so the fields must match too. */
export function confirmCheckedSession(sessions, check) {
  return (sessions ?? []).find((s) => s.id === check.id && isAbout(s, check)) ?? null;
}

// The question waits while gig mode is on. Set by the viewer; not stored.
let gigMode = false;

export function setGigMode(on) {
  if (gigMode === !!on) return;
  gigMode = !!on;
  try {
    window.dispatchEvent(new CustomEvent(CHECKS_CHANGED));
  } catch {
    // no window to tell
  }
}

export function inGigMode() {
  return gigMode;
}
