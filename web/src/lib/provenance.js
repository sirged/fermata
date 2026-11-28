// What a transcription read off the page and what it assumed (#103): "read" is
// the source's, "assumed" the app's choice; "Marked" for a printed tempo.

// The extractor's ts_source / key_source values (tabextract/pipeline.py),
// matched exactly: an unknown source reports nothing rather than either word.
const READ_SOURCES = new Set([
  "glyph-decoded",
  // The older digit-shape detector: still read from the page.
  "auto-detected",
]);
// Typed into the "Time signature" box beside the transcribe button.
const SUPPLIED_SOURCES = new Set(["manual override"]);
// "not detected", optionally followed by "(assumed 4/4)" and the like.
const ASSUMED_PREFIX = "not detected";

/** "read" | "assumed" | "supplied" | null (nothing recorded, or a source
 * string this version does not recognise). */
export function sourceKind(source) {
  if (typeof source !== "string" || !source) return null;
  if (READ_SOURCES.has(source)) return "read";
  if (SUPPLIED_SOURCES.has(source)) return "supplied";
  if (source.startsWith(ASSUMED_PREFIX)) return "assumed";
  return null;
}

/** A MusicXML `fifths` count as a person would say it. */
export function keySignatureLabel(fifths) {
  if (fifths === 0) return "no key signature";
  const count = Math.abs(fifths);
  const accidental = fifths > 0 ? "sharp" : "flat";
  return `${count} ${accidental}${count === 1 ? "" : "s"}`;
}

/** The meter and key, each in the group naming how it was obtained; fields are
 * optional, so an edited row gives three empty groups. */
export function transcriptionProvenance(t) {
  const groups = { read: [], assumed: [], supplied: [] };
  if (!t) return groups;

  const ts = t.time_signature;
  if (Array.isArray(ts) && ts.length === 2) {
    const kind = sourceKind(t.time_signature_source);
    if (kind) groups[kind].push(`${ts[0]}/${ts[1]}`);
  }

  if (typeof t.key_fifths === "number") {
    const kind = sourceKind(t.key_signature_source);
    if (kind) groups[kind].push(keySignatureLabel(t.key_fifths));
  }

  return groups;
}

/** The standard guitar tuning the extractor falls back to -
 * tabextract/frets.py's DEFAULT_TUNING. */
const STANDARD_TUNING = ["E2", "A2", "D3", "G3", "B3", "E4"];

function isStandardTuning(tuning) {
  return (
    Array.isArray(tuning) &&
    tuning.length === STANDARD_TUNING.length &&
    tuning.every((note, i) => note === STANDARD_TUNING[i])
  );
}

/** What can be said about the tuning, or null. Never "read" (only a name is
 * matched) or "assumed" (standard is assumed almost everywhere). `kind` is
 * "incomplete" or "recognised". */
export function tuningStatement(t) {
  if (!t) return null;
  const unread = Array.isArray(t.tuning_unread) ? t.tuning_unread.filter(Boolean) : [];
  const label = typeof t.tuning_label === "string" && t.tuning_label ? t.tuning_label : null;

  // From the instrument assigned to the score (#72): named with its strings so
  // a wrong assignment is caught.
  if (t.tuning_source === "instrument") {
    const strings = Array.isArray(t.tuning) ? t.tuning.join(" ") : "";
    // "when it was transcribed": the score may name another instrument since.
    const from =
      `from the instrument assigned when it was transcribed` + (strings ? ` (${strings})` : "");
    // The instrument sets the strings, but an unread capo or shift on the page
    // still applies.
    if (unread.length) {
      return {
        kind: "incomplete",
        text:
          `Tuning: ${from}, but the page also says ${unread.join(" and ")}, which Fermata ` +
          `does not read — so the pitches sounded are not the pitches printed.`,
      };
    }
    return { kind: "recognised", text: `Tuning: ${from}.` };
  }

  if (unread.length) {
    const instructions = unread.join(" and ");
    const lead = label
      ? `the page names ${label}, and also says ${instructions}`
      : `the page says ${instructions}`;
    return {
      kind: "incomplete",
      text:
        `Tuning: ${lead}, which Fermata does not read — so the pitches sounded ` +
        `are not the pitches printed.`,
    };
  }

  if (label) {
    return {
      kind: "recognised",
      text: `Tuning: the page names ${label}. Nothing else about the tuning was read.`,
    };
  }

  // Standard and unnamed: true but uninformative. The staff shows its tuning.
  if (isStandardTuning(t.tuning)) return null;

  // Neither named nor standard (possible once #80 widens recognition): its
  // source is unknown, so nothing is said, as sourceKind does.
  return null;
}
