// Pitch arithmetic for a draft instrument: names to MIDI notes to frequencies.
// The constants mirror instruments.py; server/tests/test_instruments_api.py
// parses them out of this file.

import { mod } from "./numbers.js";

export const DEFAULT_REFERENCE_HZ = 440;
// MIDI's range, floored at C0 rather than MIDI's own C-1 because MusicXML's
// octave type starts at 0 - see instruments.py.
export const MIN_MIDI = 12;
export const MAX_MIDI = 127;
// Concert A: the note a reference pitch names.
export const REFERENCE_MIDI = 69;

/** Each natural letter's semitone above C. */
export const LETTER_SEMITONES = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 };
// musicxml.PITCH_NAME_PATTERN and its groups, for callers that don't ask the
// server; a passed `limits` uses the served pattern. Checked by the same test.
const PITCH_NAME = /^[ \t\n\r\f\v]*([A-Ga-g])(#{1,2}|b{1,2}|)(-?[0-9]+)[ \t\n\r\f\v]*$/;
const PITCH_GROUPS = ["step", "accidentals", "octave"];

// musicxml.spell_pitch at fifths=0 (a server test compares them). No spelling
// crosses an octave (no B#, no Cb), so the octave comes straight off the MIDI number.
const PITCH_CLASS_NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"];

/** The MIDI note of a written pitch, C4 = 60 (alphaTab's convention); null for
 * a bad letter or octave. */
export function midiOf(step, octave, alter = 0) {
  const s = LETTER_SEMITONES[String(step).toUpperCase()];
  if (s == null || !Number.isFinite(octave)) return null;
  return 12 * (octave + 1) + s + (Number(alter) || 0);
}

/** A pitch class (0-11) moved by `semitones`, either way. */
export function transposeClass(pitchClass, semitones) {
  return mod(pitchClass + semitones, 12);
}

// The MIDI note a pitch name names, read off its match by what each group
// holds (`groups`), not by position, or null when it is not a pitch name.
function nameMidi(name, pattern, groups) {
  const m = pattern.exec(String(name ?? ""));
  if (!m) return null;
  const part = Object.fromEntries(groups.map((group, i) => [group, m[i + 1] ?? ""]));
  const accidentals = part.accidentals;
  const alter = accidentals.startsWith("#") ? accidentals.length : -accidentals.length;
  return midiOf(part.step, Number(part.octave), alter);
}

// The served bounds as this module uses them, or the local copies without.
function bounds(limits) {
  return limits
    ? {
        pattern: new RegExp(limits.pitch_pattern),
        groups: limits.pitch_groups,
        min: limits.min_midi,
        max: limits.max_midi,
      }
    : { pattern: PITCH_NAME, groups: PITCH_GROUPS, min: MIN_MIDI, max: MAX_MIDI };
}

/** A pitch name ("F#2") as a MIDI note, or null when malformed or out of range,
 * by `limits` when given, else the local copies of the server's. */
export function pitchMidi(name, limits) {
  const { pattern, groups, min, max } = bounds(limits);
  const midi = nameMidi(name, pattern, groups);
  return midi != null && midi >= min && midi <= max ? midi : null;
}

/** A MIDI note as a pitch name: the inverse of pitchMidi. */
export function spellMidi(midi) {
  return `${PITCH_CLASS_NAMES[mod(midi, 12)]}${Math.floor(midi / 12) - 1}`;
}

/** The equal-tempered frequency of a MIDI note with concert A at `referenceHz`.
 * Unrounded, like the server's; formatFrequency does the text. */
export function pitchFrequency(midi, referenceHz = DEFAULT_REFERENCE_HZ) {
  return referenceHz * 2 ** ((midi - REFERENCE_MIDI) / 12);
}

/** How far a reference pitch moves the scale from A440, in cents. */
export function referenceCents(referenceHz = DEFAULT_REFERENCE_HZ) {
  return 1200 * Math.log2(Number(referenceHz) / DEFAULT_REFERENCE_HZ);
}

/** The 14-bit pitch-wheel value (8192 = none) bending an A440 synthesiser to
 * `referenceHz` over ±`rangeSemitones`; null when out of reach. */
export function referencePitchBend(referenceHz, rangeSemitones) {
  const hz = Number(referenceHz);
  if (!Number.isFinite(hz) || hz <= 0 || !(rangeSemitones > 0)) return null;
  const semitones = referenceCents(hz) / 100;
  if (Math.abs(semitones) > rangeSemitones) return null;
  return Math.round(((semitones + rangeSemitones) / (2 * rangeSemitones)) * 16383);
}

/** The concert A an instrument is defined at, or A440 when it names none. */
export function referenceOf(instrument) {
  return instrument?.reference_pitch ?? DEFAULT_REFERENCE_HZ;
}

/** "A440", "A415.5": trimmed rather than rounded, so a reference of 415.6
 * doesn't read back as a tuning nobody uses. */
export function referenceLabel(hz) {
  return `A${Number(Number(hz).toFixed(2))}`;
}

/** How every frequency is written. Two decimals: a cent at the bottom of a
 * bass's range is about 0.03 Hz. */
export function formatFrequency(hz) {
  return `${hz.toFixed(2)} Hz`;
}

/** A draft's reference pitch, or null when unusable. Empty takes the default;
 * out of bounds is null so the screen never shows what won't save. */
export function draftReference(draft, limits) {
  const raw = draft?.reference_pitch;
  if (raw == null || raw === "") return limits?.default_reference_hz ?? DEFAULT_REFERENCE_HZ;
  const hz = Number(raw);
  if (!Number.isFinite(hz)) return null;
  if (!limits) return hz > 0 ? hz : null;
  return hz >= limits.min_reference_hz && hz <= limits.max_reference_hz ? hz : null;
}

/** What is wrong with a fretted draft's fret count or capo, or "": the rules
 * of instruments.py's normalise. An empty capo is sent as none. */
export function draftFretProblem(draft, limits) {
  if (!draft?.fretted || !limits) return "";
  const { min_frets: minFrets, max_frets: maxFrets } = limits;
  const rawFrets = draft.fret_count;
  const frets = Number(rawFrets);
  if (rawFrets == null || rawFrets === "" || !Number.isInteger(frets)
    || frets < minFrets || frets > maxFrets) {
    return `The fret count must be a whole number from ${minFrets} to ${maxFrets}.`;
  }
  const rawCapo = draft.capo;
  if (rawCapo == null || rawCapo === "") return "";
  const capo = Number(rawCapo);
  if (!Number.isInteger(capo) || capo < 0 || capo > frets) {
    return `The capo must be a whole number from 0 to ${frets - 1}, below the last fret.`;
  }
  // On the last fret it leaves only the open strings, nothing to fret.
  if (capo === frets) {
    return frets === 1
      ? "A capo on the only fret leaves nothing to fret - take it off."
      : `A capo on the last fret leaves nothing to fret - put it at ${frets - 1} or lower.`;
  }
  return "";
}

/** A name as the server will store it: the characters `limits` says it drops
 * removed, whitespace collapsed and trimmed. */
export function cleanName(name, limits) {
  const ignored = new RegExp(limits.name_ignored_pattern, "gu");
  return String(name ?? "").replace(ignored, "").replace(/\s+/gu, " ").trim();
}

/** What is wrong with a draft's name, or "". A name made only of characters
 * the server drops is empty once stored, and the server refuses it. */
export function draftNameProblem(draft, limits) {
  if (!draft || !limits) return "";
  const name = cleanName(draft.name, limits);
  if (!name) return "Give the instrument a name.";
  // In code points, the way the server counts.
  if ([...name].length > limits.max_name_chars) {
    return `The name can be at most ${limits.max_name_chars} characters.`;
  }
  return "";
}

/** What is wrong with a draft's strings, or "": their count, and each one's
 * name and range by `limits`. A capo pushing one out of range is isPlayable's. */
export function draftPitchProblem(draft, limits) {
  if (!draft || !limits) return "";
  const pitches = draft.string_pitches ?? [];
  const count = pitches.length;
  if (count < limits.min_strings || count > limits.max_strings) {
    return `An instrument has from ${limits.min_strings} to ${limits.max_strings} strings.`;
  }
  const { pattern, groups } = bounds(limits);
  for (const [index, raw] of pitches.entries()) {
    const number = count - index;
    // Checked as typed: the pattern says which whitespace may surround a name.
    const midi = nameMidi(raw, pattern, groups);
    const pitch = String(raw ?? "").trim();
    if (midi == null) return `String ${number}: "${pitch}" is not a pitch name, such as E2, F#2 or Eb3.`;
    if (midi < limits.min_midi || midi > limits.max_midi) {
      return `String ${number}: ${pitch} is outside the range a string can be tuned to.`;
    }
  }
  return "";
}

/** A draft's strings in the server's saved shape, capo applied. `midi` is null
 * for a half-typed name; frequencies too, and when the reference is unusable. */
export function draftStrings(draft, limits) {
  const pitches = draft?.string_pitches ?? [];
  const reference = draftReference(draft, limits);
  const capo = (draft?.fretted && Number(draft.capo)) || 0;
  return pitches.map((pitch, index) => {
    const midi = pitchMidi(pitch, limits);
    const sounding = midi == null ? null : midi + capo;
    const measurable = reference != null;
    return {
      number: pitches.length - index,
      pitch,
      midi,
      frequency: midi != null && measurable ? pitchFrequency(midi, reference) : null,
      sounding_midi: sounding,
      sounding_pitch: sounding == null ? null : spellMidi(sounding),
      sounding_frequency:
        sounding != null && measurable ? pitchFrequency(sounding, reference) : null,
    };
  });
}

/** Whether a string's sounding pitch is in range: a capo can push it past the
 * top, which the server refuses to store. */
export function isPlayable(string, limits) {
  const { min, max } = bounds(limits);
  const midi = string?.sounding_midi;
  return midi != null && midi >= min && midi <= max;
}
