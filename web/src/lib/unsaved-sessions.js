// Practice sessions sent but not confirmed, kept in localStorage and resent under
// the same key, so each is stored once. An entry is { body, patch, expected,
// keptAt }; `expected` lets the server refuse a patch over a change made elsewhere.

import { daysBetween, localDay } from "./practice.js";
import { writeJson } from "./storage.js";

const STORAGE_KEY = "fermata.unsavedSessions";
// The server's backdating limit (practice.MAX_BACKDATE_DAYS); an older entry is
// let go.
export const MAX_BACKDATE_DAYS = 400;

// Sent when the list changes, so a practice page already open can say so.
export const UNSAVED_CHANGED = "fermata:unsaved-sessions";

// Keys being sent right now, by this page or a practice page just left, so a
// second attempt does not race the first.
export const sending = new Set();

// The page's own copy, by sessionChecks.js's rule: a refused read stops using
// storage; after a refused write this copy is the true one until a write lands.
let memory = { entries: [], letGo: { expired: 0, changed: 0 } };
let storageUsable = true;
let writePending = false;

function isEntry(entry) {
  return (
    entry !== null &&
    typeof entry === "object" &&
    entry.body !== null &&
    typeof entry.body === "object" &&
    typeof entry.body.client_key === "string" &&
    typeof entry.body.local_date === "string" &&
    Number.isInteger(entry.body.seconds) &&
    Number.isFinite(entry.keptAt) &&
    (entry.patch == null || typeof entry.patch === "object") &&
    (entry.expected == null || typeof entry.expected === "object")
  );
}

function count(value) {
  return Number.isInteger(value) && value > 0 ? value : 0;
}

function parse(raw) {
  let parsed = null;
  try {
    parsed = raw == null ? null : JSON.parse(raw);
  } catch {
    parsed = null;
  }
  const state = parsed !== null && typeof parsed === "object" ? parsed : {};
  return {
    entries: Array.isArray(state.entries) ? state.entries.filter(isEntry) : [],
    letGo: { expired: count(state.letGo?.expired), changed: count(state.letGo?.changed) },
  };
}

// Not readJson, for sessionChecks.js's reason: a refused read keeps this copy.
function read() {
  if (storageUsable && !writePending) {
    let raw = null;
    try {
      raw = globalThis.localStorage.getItem(STORAGE_KEY);
    } catch {
      storageUsable = false;
    }
    if (storageUsable) memory = parse(raw);
  }
  return { entries: memory.entries.slice(), letGo: { ...memory.letGo } };
}

/** Whether the server would refuse `entry` as too far back to log now: the
 * device's day against the entry's, in whole calendar days. */
export function tooOld(entry, now = Date.now()) {
  const days = daysBetween(entry.body.local_date, localDay(now));
  return !Number.isFinite(days) || days > MAX_BACKDATE_DAYS;
}

function write(state, now = Date.now()) {
  const fresh = state.entries.filter((entry) => !tooOld(entry, now));
  const letGo = { ...state.letGo, expired: state.letGo.expired + state.entries.length - fresh.length };
  memory = { entries: fresh, letGo };
  if (storageUsable) {
    const keep = fresh.length || letGo.expired || letGo.changed;
    writePending = !writeJson(STORAGE_KEY, keep ? memory : null);
  }
  try {
    globalThis.dispatchEvent?.(new Event(UNSAVED_CHANGED));
  } catch {
    // no window to tell
  }
}

/** Every entry still worth sending, oldest first. One too old to send is let
 * go here, and counted. */
export function unsavedSessions(now = Date.now()) {
  const state = read();
  if (state.entries.some((entry) => tooOld(entry, now))) write(state, now);
  return state.entries.filter((entry) => !tooOld(entry, now));
}

/** Keep `entry` ({ body, patch, expected }) until it is confirmed, replacing
 * any entry under the same key. */
export function keepUnsaved(entry, now = Date.now()) {
  const state = read();
  const key = entry.body.client_key;
  state.entries = [
    ...state.entries.filter((kept) => kept.body.client_key !== key),
    { body: entry.body, patch: entry.patch ?? null, expected: entry.expected ?? null, keptAt: now },
  ];
  write(state, now);
}

/** Forget the entry under `key`. `reason` "changed" (the patch was refused
 * over a change elsewhere) is counted for the page to report. */
export function dropUnsaved(key, reason = null) {
  const state = read();
  if (!state.entries.some((kept) => kept.body.client_key === key)) return;
  state.entries = state.entries.filter((kept) => kept.body.client_key !== key);
  if (reason === "changed") state.letGo.changed += 1;
  write(state);
}

/** How many entries were let go since the page last said so. */
export function letGoCounts() {
  return read().letGo;
}

/** The page has said so. */
export function forgetLetGo() {
  const state = read();
  if (!state.letGo.expired && !state.letGo.changed) return;
  state.letGo = { expired: 0, changed: 0 };
  write(state);
}

/** For tests: start again with nothing kept and storage presumed usable. */
export function resetForTests() {
  memory = { entries: [], letGo: { expired: 0, changed: 0 } };
  storageUsable = true;
  writePending = false;
}
