// The scope that narrows every neck drill (#26): { stringNumbers (empty = all),
// startFret, endFret, key: { root, quality: "major" | "minor" } }, all optional.
import { DEFAULT_FRET_COUNT, PITCH_CLASSES, positions as neckPositions } from "./neck.js";

// Semitones from the root: major (Ionian) and natural minor (Aeolian).
export const KEY_QUALITIES = {
  major: [0, 2, 4, 5, 7, 9, 11],
  minor: [0, 2, 3, 5, 7, 8, 10],
};

export const KEY_QUALITY_LIST = Object.keys(KEY_QUALITIES);

/** Every pitch class in a key, root and quality - "G major" -> ["G","A","B",
 * "C","D","E","F#"] - or null when either is not one this module knows. */
export function keyNotes(root, quality = "major") {
  const rootIndex = PITCH_CLASSES.indexOf(root);
  const intervals = KEY_QUALITIES[quality];
  if (rootIndex < 0 || !intervals) return null;
  return intervals.map((step) => PITCH_CLASSES[(rootIndex + step) % 12]);
}

/** Whether a fret falls inside a scope's fret range. */
export function fretInScope(fret, scope = {}) {
  const start = Math.max(0, Number(scope.startFret ?? 0));
  const end = Number(scope.endFret ?? DEFAULT_FRET_COUNT);
  return fret >= start && fret <= end;
}

/** A fret range pulled onto a neck of `fretCount` frets (saved scopes cross instruments).
 * One starting past the last fret becomes the whole neck with `outside` set. */
export function fitFretRange({ startFret = 0, endFret = DEFAULT_FRET_COUNT } = {}, fretCount) {
  const top = Math.max(0, Math.floor(Number(fretCount) || 0));
  const start = Math.max(0, Math.floor(Number(startFret) || 0));
  if (start > top) return { startFret: 0, endFret: top, outside: true };
  const end = Math.max(0, Math.floor(Number(endFret) || 0));
  return { startFret: start, endFret: Math.min(top, end), outside: false };
}

/** What to say once fitFretRange moved a range; `presetDropped` when a saved scope no longer applies. */
export function fittedRangeStatement(fretCount, from, fitted, presetDropped = false) {
  const neck = fretCount === 1 ? "1-fret neck" : `${fretCount}-fret neck`;
  if (fitted.outside) {
    const where = `frets ${from.startFret} to ${from.endFret}`;
    return presetDropped
      ? `This saved scope covers ${where}, past the end of this ${neck}. ` +
          "The whole neck is in use instead of the saved scope."
      : `The range set, ${where}, is past the end of this ${neck}, so the whole neck is in use instead.`;
  }
  const said = `This is a ${neck}, so the fret range is now ${fitted.startFret} to ${fitted.endFret}.`;
  return presetDropped
    ? `${said} The saved scope reaches further, so it is no longer the one in use.`
    : said;
}

/** A string selection kept to the instrument's strings (`missing` the dropped); none left means every string. */
export function fitStringSelection(stringNumbers, strings) {
  const have = (strings ?? []).map((s) => s.number);
  const selected = stringNumbers ?? [];
  const missing = selected.filter((n) => !have.includes(n)).sort((a, b) => a - b);
  if (!missing.length) return { stringNumbers: selected, missing, everyString: false };
  const kept = selected.filter((n) => have.includes(n));
  return kept.length
    ? { stringNumbers: kept, missing, everyString: false }
    : { stringNumbers: [...have], missing, everyString: true };
}

/** What to say once fitStringSelection has dropped strings, worded like
 * fittedRangeStatement. */
export function fittedStringsStatement(stringCount, fitted, presetDropped = false) {
  const { missing } = fitted;
  const numbers =
    missing.length === 1 ? String(missing[0]) : `${missing.slice(0, -1).join(", ")} and ${missing.at(-1)}`;
  const which = `${missing.length === 1 ? "string" : "strings"} ${numbers}`;
  const instrument = `${stringCount}-string instrument`;
  const leftOut = missing.length === 1 ? "it is left out" : "they are left out";
  if (presetDropped) {
    const said = `This saved scope names ${which}, which this ${instrument} does not have`;
    return fitted.everyString
      ? `${said}. Every string is in use instead of the saved scope.`
      : `${said}, so ${leftOut}. The saved scope is no longer the one in use.`;
  }
  return fitted.everyString
    ? `This ${instrument} has no ${which}, so every string is in use instead.`
    : `This ${instrument} has no ${which}, so ${leftOut}.`;
}

/** Whether a scope allows a string; an empty or missing list allows every one
 * (so callers must not let the last box be unchecked; see toggleString). */
export function stringInScope(stringNumber, scope = {}) {
  return !Array.isArray(scope.stringNumbers) || !scope.stringNumbers.length
    || scope.stringNumbers.includes(stringNumber);
}

/** Whether a pitch class is in the scope's key; true with no key. */
export function noteInScope(note, scope = {}) {
  if (!scope.key) return true;
  const notes = keyNotes(scope.key.root, scope.key.quality ?? "major");
  return notes ? notes.includes(note) : true;
}

/** Whether one (string, fret, note) position satisfies every part of a scope. */
export function positionInScope(stringNumber, fret, note, scope = {}) {
  return stringInScope(stringNumber, scope)
    && fretInScope(fret, scope)
    && noteInScope(note, scope);
}

/** Whether every position of a group (a chord shape) fits a scope. An empty
 * group never does. */
export function groupInScope(positionsGroup, scope = {}) {
  const group = positionsGroup ?? [];
  if (!group.length) return false;
  return group.every((p) => positionInScope(p.string, p.fret, p.note, scope));
}

/** Every position on `strings` the scope allows. */
export function scopePositions(strings, scope = {}) {
  const start = Math.max(0, Number(scope.startFret ?? 0));
  const end = Number(scope.endFret ?? DEFAULT_FRET_COUNT);
  return neckPositions(strings, start, end).filter((p) =>
    positionInScope(p.string, p.fret, p.note, scope),
  );
}

/** Whether a scope has anything to ask about. */
export function scopeIsAskable(strings, scope) {
  return scopePositions(strings, scope).length > 0;
}

/** "strings 1, 2, frets 0-5, key of G major"; every string goes unstated. */
export function scopeLabel(strings, scope = {}) {
  const start = Math.max(0, Number(scope.startFret ?? 0));
  const end = Number(scope.endFret ?? DEFAULT_FRET_COUNT);
  const all = (strings ?? []).map((s) => s.number).sort((a, b) => a - b);
  const selected = Array.isArray(scope.stringNumbers) && scope.stringNumbers.length
    ? [...scope.stringNumbers].sort((a, b) => a - b)
    : all;
  const parts = [];
  if (selected.length !== all.length) {
    parts.push(`string${selected.length === 1 ? "" : "s"} ${selected.join(", ")}`);
  }
  parts.push(`frets ${start}-${end}`);
  if (scope.key) {
    parts.push(`key of ${scope.key.root} ${scope.key.quality ?? "major"}`);
  }
  return parts.join(", ");
}

// Named scopes (#236): a stored preset always names its strings, so "every string"
// is spelled out from the instrument's.

/** A scope as the body POST /api/trainer/presets wants. */
export function presetFromScope(name, strings, scope = {}) {
  const all = (strings ?? []).map((s) => s.number);
  const selected = Array.isArray(scope.stringNumbers) && scope.stringNumbers.length
    ? [...new Set(scope.stringNumbers)]
    : all;
  return {
    name,
    start_fret: Math.max(0, Number(scope.startFret ?? 0)),
    end_fret: Number(scope.endFret ?? DEFAULT_FRET_COUNT),
    strings: selected.sort((a, b) => a - b),
    key_root: scope.key?.root ?? null,
    key_quality: scope.key ? (scope.key.quality ?? "major") : null,
  };
}

/** A stored preset row as a scope; no key_root gives no `key` property, like
 * a fresh scope. */
export function scopeFromPreset(preset) {
  if (!preset) return null;
  const scope = {
    startFret: Number(preset.start_fret ?? 0),
    endFret: Number(preset.end_fret ?? DEFAULT_FRET_COUNT),
    stringNumbers: [...(preset.strings ?? [])].sort((a, b) => a - b),
  };
  if (preset.key_root) {
    scope.key = { root: preset.key_root, quality: preset.key_quality ?? "major" };
  }
  return scope;
}
