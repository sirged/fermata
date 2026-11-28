// Per-device preferences in browser storage, every access guarded: a private
// window throws on read and write, and the preference just lasts the visit.

function area(session) {
  return session ? globalThis.sessionStorage : globalThis.localStorage;
}

/** The stored string under `key`, or `fallback` when there is none, storage
 * is refused, or it is not one of `allowed` (when given). */
export function readPref(key, fallback = null, allowed = null) {
  let value;
  try {
    value = area(false).getItem(key);
  } catch {
    return fallback;
  }
  if (value == null) return fallback;
  return allowed && !allowed.includes(value) ? fallback : value;
}

/** Keep `value` under `key`; false when storage refused it. */
export function writePref(key, value) {
  try {
    area(false).setItem(key, String(value));
    return true;
  } catch {
    return false;
  }
}

/** An on/off preference: true for "on", false for "off", else `dflt`. */
export function readFlag(key, dflt = false) {
  const value = readPref(key, null, ["on", "off"]);
  return value == null ? dflt : value === "on";
}

export function writeFlag(key, on) {
  return writePref(key, on ? "on" : "off");
}

/** The JSON stored under `key`, or `fallback` when there is none, it does not
 * parse, or storage is refused. `session` reads sessionStorage instead. */
export function readJson(key, fallback = null, { session = false } = {}) {
  try {
    const raw = area(session).getItem(key);
    return raw == null ? fallback : JSON.parse(raw);
  } catch {
    return fallback;
  }
}

/** Keep `value` as JSON under `key`, or remove the key for null; false when
 * storage refused it. */
export function writeJson(key, value, { session = false } = {}) {
  try {
    if (value == null) area(session).removeItem(key);
    else area(session).setItem(key, JSON.stringify(value));
    return true;
  } catch {
    return false;
  }
}
