// The player's instrument definitions, stored on the server; one shared live
// object, loaded once. The arithmetic is in ./pitch.js.
import { api } from "./api.js";
import { DEFAULT_REFERENCE_HZ, pitchFrequency, referenceOf, spellMidi } from "./pitch.js";
import { playPitch } from "./audition.svelte.js";

export {
  DEFAULT_REFERENCE_HZ,
  draftFretProblem,
  draftNameProblem,
  draftPitchProblem,
  draftReference,
  draftStrings,
  formatFrequency,
  isPlayable,
} from "./pitch.js";

// `limits` is what a save is checked against (GET /api/instruments/limits).
const store = $state({ list: [], presets: [], limits: null, loaded: false, error: "" });

let loadPromise = null;

/** The live store: `list`, `presets`, `limits` and `error`. Mutating it
 * persists nothing. */
export function getInstruments() {
  return store;
}

export function loadInstruments() {
  if (loadPromise) return loadPromise;
  const attempt = Promise.all([api.instruments(), api.instrumentPresets(), api.instrumentLimits()])
    .then(([list, presets, limits]) => {
      store.list = list;
      store.presets = presets;
      store.limits = limits;
      store.error = "";
      store.loaded = true;
    })
    .catch((e) => {
      // A failure isn't cached, so a remount or the retry button tries again:
      // unlike settings, there is nothing to fall back on.
      if (loadPromise === attempt) loadPromise = null;
      store.loaded = true;
      // `||`: an aborted fetch's Error has an empty message.
      store.error = e?.message || "Couldn't load your instruments.";
    });
  loadPromise = attempt;
  return attempt;
}

/** Read the saved instruments again, for a screen that names one this list
 * lacks: saved, or deleted, in another tab since the list was loaded. */
export async function refreshInstruments() {
  store.list = await api.instruments();
}

/** Create a definition, or replace one. Returns what the server stored. */
export async function saveInstrument(id, definition) {
  const saved = id == null
    ? await api.createInstrument(definition)
    : await api.saveInstrument(id, definition);
  // Re-read rather than splice: the server's COLLATE NOCASE order folds only
  // ASCII, which no client comparator reproduces.
  store.list = await api.instruments();
  return saved;
}

/** Forget an instrument. Returns how many scores stopped naming one as a
 * result, so the interface can say so instead of unlinking them silently. */
export async function removeInstrument(id) {
  const result = await api.deleteInstrument(id);
  store.list = store.list.filter((i) => i.id !== id);
  return result?.scores_unlinked ?? 0;
}

/** Sound one string at concert A `referenceHz`. Resolves with the MIDI note the
 * synthesiser got, or null; rejects until prepareAudition() has loaded it. */
export function auditionPitch(midi, referenceHz = DEFAULT_REFERENCE_HZ) {
  return playPitch(midi, { referenceHz });
}

/** A played MIDI note, named and measured: pass the value auditionPitch returned. */
export function playedPitch(midi, referenceHz = DEFAULT_REFERENCE_HZ) {
  return {
    midi,
    pitch: spellMidi(midi),
    frequency: pitchFrequency(midi, referenceHz),
  };
}

/** A draft the editor can hold, from a preset or a saved instrument (the same shape). */
export function draftFrom(source) {
  return {
    id: source?.id ?? null,
    kind: source?.kind ?? "string",
    name: source?.name ?? "",
    fretted: source?.fretted ?? true,
    string_pitches: [...(source?.string_pitches ?? [])],
    fret_count: source?.fret_count ?? null,
    capo: source?.capo ?? null,
    reference_pitch: referenceOf(source),
  };
}

/** The draft as the API wants it, with string_count taken from the pitches. */
export function definitionFrom(draft) {
  const reference = Number(draft.reference_pitch);
  return {
    kind: draft.kind ?? "string",
    name: draft.name,
    fretted: draft.fretted,
    string_count: draft.string_pitches.length,
    string_pitches: draft.string_pitches,
    // The server rejects a fret count on an unfretted instrument.
    fret_count: draft.fretted ? draft.fret_count : null,
    capo: draft.fretted ? (draft.capo ?? 0) : null,
    // An emptied input is null, meaning unset: send the default the screen
    // computed with, not null (a 422).
    reference_pitch: reference > 0 ? reference : DEFAULT_REFERENCE_HZ,
  };
}

/** Resize a draft's strings at the low end, where instruments gain them (a
 * seven-string's low B). A new string copies the lowest pitch. */
export function resizeStrings(pitches, count) {
  const next = [...pitches];
  while (next.length > count && next.length > 0) next.shift();
  while (next.length < count) next.unshift(next[0] ?? "E2");
  return next;
}
