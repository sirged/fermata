// The questions a bar's issue records ask: what the transcription holds, then
// "Does it match the page?". Beat counts already use the meter's own note value.

/** Every kind a record can carry, in the order the server sorts a bar's records. */
export const ISSUE_KINDS = [
  "bar_overfull",
  "bar_short",
  "voice_padded",
  "pickup_assumed",
  "bar_unread",
  "rhythm_from_spacing",
  "rhythm_degraded",
  "stem_missing",
  "dot_unattached",
  "rest_shortened",
  "notes_missing",
  "fret_unmatched",
  "fret_beyond_neck",
  "digit_unassigned",
  "tie_unmatched",
  "harmonic_unplaced",
  "harmonic_marker_unread",
  "repeat_unread",
  "volta_unread",
  "volta_truncated",
  "navigation_unresolved",
];

const VULGAR = {
  "1/2": "½",
  "1/3": "⅓",
  "2/3": "⅔",
  "1/4": "¼",
  "3/4": "¾",
  "1/5": "⅕",
  "1/6": "⅙",
  "5/6": "⅚",
  "1/8": "⅛",
  "3/8": "⅜",
  "5/8": "⅝",
  "7/8": "⅞",
};

// The smallest denominator that states `x` exactly, up to 1/96 (a dotted 64th),
// so float error from summing thirds still reads as thirds.
function asFraction(x) {
  for (let den = 1; den <= 96; den++) {
    const num = Math.round(x * den);
    if (Math.abs(num / den - x) < 1e-6) return [num, den];
  }
  return null;
}

/** A length as a person writes it: 3, 2½, ¾, 1 3/16. */
export function amountText(x) {
  if (typeof x !== "number" || !Number.isFinite(x)) return "?";
  const sign = x < 0 ? "-" : "";
  const value = Math.abs(x);
  const frac = asFraction(value);
  if (!frac) return sign + String(Math.round(value * 100) / 100);
  const [num, den] = frac;
  const whole = Math.floor(num / den);
  const rest = num - whole * den;
  if (rest === 0) return sign + String(whole);
  const part = VULGAR[`${rest}/${den}`] ?? `${rest}/${den}`;
  if (whole === 0) return sign + part;
  // A glyph like ½ joins its whole number; a spelled-out 3/16 needs a space.
  return sign + (VULGAR[`${rest}/${den}`] ? `${whole}${part}` : `${whole} ${part}`);
}

function plural(n, one, many) {
  return n === 1 ? one : many;
}

// A meter's note value by its lower number; only a quarter is "a beat".
const NOTE_VALUES = {
  1: ["whole note", "whole notes"],
  2: ["half note", "half notes"],
  4: ["beat", "beats"],
  8: ["eighth", "eighths"],
  16: ["sixteenth", "sixteenths"],
  32: ["thirty-second", "thirty-seconds"],
  64: ["sixty-fourth", "sixty-fourths"],
};

/** An amount of the meter's own note value: "1 beat", "½ beat", "5 eighths".
 * `ts` is [beats, beat-type]; without one the value is a beat. */
export function beatsText(x, ts = null) {
  const [one, many] = NOTE_VALUES[ts?.[1]] ?? NOTE_VALUES[4];
  return `${amountText(x)} ${x > 0 && x <= 1 ? one : many}`;
}

function count(r) {
  return Number.isInteger(r.count) && r.count > 0 ? r.count : 1;
}

function meter(r) {
  const ts = r.time_signature;
  return Array.isArray(ts) && ts.length === 2 ? ts : null;
}

// A bar's length against its meter's - "2½ of 3 beats", "5 of 6 eighths".
function lengthText(r) {
  const found = r.found_beats;
  const expected = r.expected_beats;
  if (typeof found !== "number" || typeof expected !== "number") return null;
  return `${amountText(found)} of ${beatsText(expected, meter(r))}`;
}

/** Where-wording: a single question names the bar, a list under its heading
 * doesn't. Gives subject, inBar, atBar and voice(v). */
function place(bar, listed, voices = false) {
  return listed
    ? { subject: "The bar", inBar: "", atBar: "", voices, voice: (v) => `Voice ${v}` }
    : {
        subject: `Bar ${bar}`,
        inBar: ` in bar ${bar}`,
        atBar: ` at bar ${bar}`,
        voices,
        voice: (v) => `Voice ${v} of bar ${bar}`,
      };
}

// The bar, or one voice of it: voice 2 and up always, and voice 1 beside a
// record about another voice, so a list never calls one voice "the bar".
function whose(r, at) {
  const v = r.voice;
  return Number.isInteger(v) && (v > 1 || at.voices) ? at.voice(v) : at.subject;
}

const MATCH = "Does it match the page?";

// Per kind: what the transcription holds, phrased so "matches the page" means right. `at` is a place().
const FACTS = {
  bar_overfull: (r, at) => {
    const length = lengthText(r);
    return length ? `${whose(r, at)} reads as ${length}.` : `${whose(r, at)} holds more than its meter.`;
  },
  bar_short: (r, at) => {
    const length = lengthText(r);
    return length ? `${whose(r, at)} reads as ${length}.` : `${whose(r, at)} holds less than its meter.`;
  },
  voice_padded: (r, at) => {
    const length = lengthText(r);
    const ts = meter(r);
    const padded = typeof r.padded_quarters === "number" && ts ? (r.padded_quarters * ts[1]) / 4 : null;
    const fill = padded != null ? `, padded with ${beatsText(padded, ts)} of silence` : ", padded with silence";
    return length ? `${whose(r, at)} reads as ${length}${fill}.` : `${whose(r, at)} was padded with silence.`;
  },
  pickup_assumed: (r, at) => {
    const length = lengthText(r);
    return length
      ? `${at.subject} reads as ${length}, so it was taken as a pickup.`
      : `${at.subject} was taken as a pickup.`;
  },
  bar_unread: (r, at) =>
    at.inBar ? `Nothing was read from bar ${r.bar}, so it holds rests.` : "Nothing was read from it, so it holds rests.",
  rhythm_from_spacing: (r, at) => `The rhythm${at.inBar} was estimated from the note spacing.`,
  rhythm_degraded: (r, at) => `Some of the rhythm${at.inBar} couldn't be read from the notation.`,
  stem_missing: (r, at) => {
    const n = count(r);
    return n === 1
      ? `A note${at.inBar} has no stem, so its length is a guess.`
      : `${n} notes${at.inBar} have no stem, so their lengths are a guess.`;
  },
  dot_unattached: (r, at) => {
    const n = count(r);
    const why =
      r.dot_cause === "no_candidate"
        ? plural(n, "sits next to no note", "sit next to no note")
        : plural(n, "couldn't be matched to a note", "couldn't be matched to notes");
    return n === 1 ? `A dot${at.inBar} ${why}, so it dots nothing.` : `${n} dots${at.inBar} ${why}, so they dot nothing.`;
  },
  rest_shortened: (r, at) => {
    const n = count(r);
    return n === 1
      ? `A rest${at.inBar} was longer than the bar and was shortened.`
      : `${n} rests${at.inBar} were longer than the bar and were shortened.`;
  },
  notes_missing: (r, at) => {
    const n = count(r);
    return n === 1
      ? `A notehead${at.inBar} had no fret number, so no note was written for it.`
      : `${n} noteheads${at.inBar} had no fret number, so no notes were written for them.`;
  },
  fret_unmatched: (r, at) => {
    const n = count(r);
    return n === 1
      ? `A fret number${at.inBar} matched no note in the notation, so its length is a guess.`
      : `${n} fret numbers${at.inBar} matched no note in the notation, so their lengths are a guess.`;
  },
  fret_beyond_neck: (r, at) => {
    const fret = Number.isInteger(r.fret) ? `fret ${r.fret}` : "a fret";
    const where = Number.isInteger(r.string) ? ` on string ${r.string}` : "";
    const left = r.written === false ? " It was written as a rest." : "";
    return `${at.subject} reads ${fret}${where}, past the neck.${left}`;
  },
  digit_unassigned: (r, at) => {
    const what = typeof r.digit === "string" && r.digit ? `A “${r.digit}”` : "A number";
    return `${what} beside the staff${at.inBar} wasn't put on any string, so it isn't a note.`;
  },
  tie_unmatched: (r, at) => {
    const note =
      Number.isInteger(r.fret) && Number.isInteger(r.string) ? ` fret ${r.fret} on string ${r.string}` : " a note";
    return r.tie_end === "stop"
      ? `A tie into${note}${at.inBar} has no note to start from, so it was left out.`
      : `A tie from${note}${at.inBar} has no note to end on, so it was left out.`;
  },
  harmonic_unplaced: (r, at) => {
    const where = Number.isInteger(r.string) ? ` on string ${r.string}` : "";
    return `A harmonic bracket${where}${at.inBar} holds no fret number that was read, so no harmonic was written.`;
  },
  harmonic_marker_unread: (r, at) =>
    r.marker === "diamond" || typeof r.marker !== "string" || !r.marker
      ? `A diamond notehead${at.inBar} couldn't be read, so no note was marked as a harmonic.`
      : `“${r.marker}” is printed${at.inBar}, but no note was read as a harmonic.`,
  repeat_unread: (r, at) => `A repeat sign${at.atBar} couldn't be read, so it was left out.`,
  volta_unread: (r, at) => `An ending bracket${at.atBar} has no number that could be read, so it was left out.`,
  volta_truncated: (r, at) =>
    at.atBar
      ? `The ending that starts at bar ${r.bar} has no last bar that could be found, so it covers bar ${r.bar} alone.`
      : "An ending starts here, but its last bar couldn't be found, so it covers this bar alone.",
  navigation_unresolved: (r, at) =>
    `A jump${at.atBar} (a D.S., To Coda or al Fine) has nowhere to go, so playback won't follow it.`,
};

function fact(record, listed, voices = false) {
  const at = place(record.bar, listed, voices);
  const make = FACTS[record.kind];
  if (make) return make(record, at);
  // A kind newer than this file: still a question, just not a specific one.
  return listed ? "Something here was read with doubt." : `Something in bar ${record.bar} was read with doubt.`;
}

/** The one question a single issue record asks, naming its bar. */
export function issueQuestion(record) {
  return `${fact(record, false)} ${MATCH}`;
}

/** What to ask about one bar: `{ text, items }`. Several records become a
 * heading, a deduplicated list and one question, so the bar gets one answer. */
export function barQuestion(bar, records) {
  const list = Array.isArray(records) ? records : [];
  if (list.length === 0) return { text: `Bar ${bar} has nothing recorded against it. ${MATCH}`, items: [] };
  if (list.length === 1) return { text: issueQuestion({ ...list[0], bar }), items: [] };
  const voices = list.some((r) => Number.isInteger(r.voice) && r.voice > 1);
  const items = [];
  for (const record of list) {
    const line = fact({ ...record, bar }, true, voices);
    if (!items.includes(line)) items.push(line);
  }
  if (items.length === 1) return { text: issueQuestion({ ...list[0], bar }), items: [] };
  return { text: `Bar ${bar} has ${items.length} things to check. ${MATCH}`, items };
}

/** The question laid out for the proof desk: `{ question, facts }`. */
export function deskQuestion(bar, records) {
  const list = Array.isArray(records) ? records : [];
  const question = `Does bar ${bar} match the page?`;
  if (list.length === 0) return { question, facts: [] };
  const voices = list.some((r) => Number.isInteger(r.voice) && r.voice > 1);
  const listed = [];
  for (const record of list) {
    const line = fact({ ...record, bar }, true, voices);
    if (!listed.includes(line)) listed.push(line);
  }
  if (listed.length === 1) return { question, facts: [fact({ ...list[0], bar }, false)] };
  return { question, facts: listed };
}

/** Checking progress from the proof `counts`: bars fixed or confirmed out of
 * those plus bars to check; null when nothing was ever asked. */
export function proofProgress(counts) {
  if (!counts || typeof counts !== "object") return null;
  const checked = Number.isInteger(counts.checked)
    ? counts.checked
    : (counts.fixed ?? 0) + (counts.confirmed ?? 0);
  const toCheck = counts.to_check ?? 0;
  const total = checked + toCheck;
  if (total === 0) return null;
  return { checked, total, text: `${checked} of ${total} ${plural(total, "bar", "bars")} checked` };
}
