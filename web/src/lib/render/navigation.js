// D.C., D.S., To Coda and Fine (Rule 16 of docs/musicxml-tab-profile.md). The importer
// drops "al Coda" words and builds a jump whatever its target; this restores the words
// and removes jumps that can't be played as printed.
import * as alphaTab from "@coderline/alphatab";
import { NAVIGATION_UNREAD_NOT_MUSICXML } from "./mxl.js";

const { Direction } = alphaTab.model;

// Signs and Fine are read only so their words can be tidied (clearLateBeatText).
const NAVIGATION_ATTRIBUTES = ["segno", "coda", "fine", "tocoda", "dacapo", "dalsegno"];

// `dacapo` and `fine` are yes-no attributes; the other four name the sign they
// point at, so any value means the mark is there.
const YES_NO_ATTRIBUTES = new Set(["dacapo", "fine"]);

function soundHasMark(sound, kind) {
  if (!sound.hasAttribute(kind)) return false;
  if (!YES_NO_ATTRIBUTES.has(kind)) return true;
  return sound.getAttribute(kind).trim().toLowerCase() !== "no";
}

// The tail of the extractor's _NAV_JUMP_RE (server/fermata/tabextract/navigation.py),
// unanchored: a coda number or repeat count may follow.
const AL_CODA = /\bal\s*coda\b/i;
const AL_FINE = /\bal\s*fine\b/i;

const JUMP_DIRECTIONS = {
  dacapo: {
    plain: Direction.JumpDaCapo,
    coda: Direction.JumpDaCapoAlCoda,
    fine: Direction.JumpDaCapoAlFine,
  },
  dalsegno: {
    plain: Direction.JumpDalSegno,
    coda: Direction.JumpDalSegnoAlCoda,
    fine: Direction.JumpDalSegnoAlFine,
  },
};

// Which mark each jump direction came from, to trace a declined one to its words.
const JUMP_KIND = new Map([
  [Direction.JumpDaCoda, "tocoda"],
  ...Object.entries(JUMP_DIRECTIONS).flatMap(([kind, flavours]) =>
    Object.values(flavours).map((direction) => [direction, kind]),
  ),
]);

// Words the importer takes as only the jump's label (no beat text), normalised.
// A copy of MusicXmlImporter's private `_soundDirectionLabels` (1.9.0).
const SOUND_LABELS = {
  dacapo: ["dc", "dacapo", "dcalfine", "dacapoalfine", "dcalcoda", "dacapoalcoda"],
  dalsegno: [
    "ds",
    "dalsegno",
    "delsegno",
    "dsalfine",
    "dalsegnoalfine",
    "delsegnoalfine",
    "dsalcoda",
    "dalsegnoalcoda",
    "delsegnoalcoda",
  ],
  tocoda: ["tocoda", "dacoda"],
  fine: ["fine"],
  coda: ["coda"],
  segno: ["segno"],
};

function wordsAreLabel(words, sound) {
  const normalized = words.toLowerCase().replace(/[.\s ]/g, "");
  if (!normalized) return false;
  // The importer asks this only of a `<sound>` it built a direction from.
  if (!NAVIGATION_ATTRIBUTES.some((kind) => soundHasMark(sound, kind))) return false;
  return Object.entries(SOUND_LABELS).some(
    ([attribute, labels]) => sound.hasAttribute(attribute) && labels.includes(normalized),
  );
}

function directionName(direction) {
  return Direction[direction] ?? String(direction);
}

/** The first part's `<measure>`s, or null if not part-wise MusicXML. The index is
 * the master bar index; `number` attributes restart, repeat and carry letters. */
function musicXmlMeasures(xmlText) {
  if (typeof xmlText !== "string" || typeof DOMParser === "undefined") return null;
  // A cheap content test before the parser is handed a whole file.
  if (!xmlText.includes("<score-partwise")) return null;
  let doc = null;
  try {
    doc = new DOMParser().parseFromString(xmlText, "application/xml");
  } catch {
    return null;
  }
  // DOMParser doesn't throw on malformed XML; it returns a <parsererror> document.
  if (!doc || doc.getElementsByTagName("parsererror").length > 0) return null;
  const root = doc.documentElement;
  if (!root || root.localName !== "score-partwise") return null;
  const part = [...root.children].find((el) => el.localName === "part");
  if (!part) return null;
  return [...part.children].filter((el) => el.localName === "measure");
}

/** Each `<sound>` in a `<direction>` as `{bar, kind, words, labelled, onsetsBefore}`,
 * `onsetsBefore` being how many beats the importer made in the measure before it. */
function navigationMarks(xmlText) {
  const measures = musicXmlMeasures(xmlText);
  if (!measures) return [];
  const marks = [];
  measures.forEach((measure, bar) => {
    // The importer makes one beat per non-`<chord/>` note, across voices.
    let onsets = 0;
    for (const direction of measure.children) {
      if (direction.localName === "note") {
        if (![...direction.children].some((c) => c.localName === "chord")) onsets += 1;
        continue;
      }
      if (direction.localName !== "direction") continue;
      let sound = null;
      let words = "";
      for (const child of direction.children) {
        if (child.localName === "sound") sound = child;
        else if (child.localName === "direction-type") {
          for (const type of child.children) {
            if (type.localName === "words") words += type.textContent ?? "";
          }
        }
      }
      if (!sound) continue;
      const labelled = wordsAreLabel(words, sound);
      for (const kind of NAVIGATION_ATTRIBUTES) {
        if (soundHasMark(sound, kind)) {
          marks.push({ bar, kind, words: words.trim(), labelled, onsetsBefore: onsets });
        }
      }
    }
  });
  return marks;
}

/** Whether a jump on `bar` has its target, by the renderer's search: To Coda needs
 * a later coda, D.S. a segno at or before it, al Coda/al Fine one anywhere. */
function jumpIsPlayable(direction, bar, targets) {
  if (direction === Direction.JumpDaCoda) return targets.coda.some((i) => i > bar);
  const kind = JUMP_KIND.get(direction);
  if (kind === undefined) return true;
  if (kind === "dalsegno" && !targets.segno.some((i) => i <= bar)) return false;
  const flavours = JUMP_DIRECTIONS[kind];
  if (direction === flavours.coda) return targets.coda.length > 0;
  if (direction === flavours.fine) return targets.fine.length > 0;
  return true;
}

/** Bar `barIndex`'s first-track beats in creation order. The importer gives a
 * direction's words to the next beat it makes, so they can echo on the next bar. */
function beatsInBarCreationOrder(score, barIndex) {
  const out = [];
  for (const staff of score.tracks?.[0]?.staves ?? []) {
    for (const voice of staff.bars?.[barIndex]?.voices ?? []) {
      for (const beat of voice.beats ?? []) out.push(beat);
    }
  }
  return out;
}

// The slot and the rest of its bar, or the next bar if the slot is past the end.
// Forward slack because the importer's filler rests add beats.
function echoCandidates(score, mark) {
  const inMarkBar = beatsInBarCreationOrder(score, mark.bar);
  return mark.onsetsBefore < inMarkBar.length
    ? inMarkBar.slice(mark.onsetsBefore)
    : beatsInBarCreationOrder(score, mark.bar + 1);
}

// Exact text, first match only, so an annotation before the slot is safe.
function clearLateBeatText(score, mark) {
  // Label words have no echo; searching would erase a matching annotation.
  if (!mark.words || mark.labelled) return;
  const echo = echoCandidates(score, mark).find((beat) => beat.text === mark.words);
  if (echo) echo.text = null;
}

// A declined jump takes its drawn label with it; put label words back on the
// `<direction>`'s beat so they're still printed.
function restoreDeclinedWords(score, mark) {
  if (!mark.words || !mark.labelled) return;
  const inMarkBar = beatsInBarCreationOrder(score, mark.bar);
  const beat = inMarkBar[Math.min(mark.onsetsBefore, inMarkBar.length - 1)];
  if (beat && !beat.text) beat.text = mark.words;
}

/** Give the imported score its printed form. Mutates `score`; returns `{skipped}`,
 * the jumps removed. A null `xmlText` still holds jumps to their targets. */
function applyNavigation(score, xmlText) {
  const bars = score?.masterBars ?? [];
  if (bars.length === 0) return { skipped: 0 };
  const marks = xmlText ? navigationMarks(xmlText) : [];

  // The readings first: whether a jump is playable depends on its reading.
  for (const mark of marks) {
    const flavours = JUMP_DIRECTIONS[mark.kind];
    const bar = bars[mark.bar];
    if (!flavours || !bar?.directions?.has(flavours.plain)) continue;
    const reading = AL_CODA.test(mark.words) ? flavours.coda : AL_FINE.test(mark.words) ? flavours.fine : null;
    if (reading === null) continue;
    bar.directions.delete(flavours.plain);
    bar.addDirection(reading);
  }

  const indexesOf = (direction) =>
    bars.reduce((out, b, i) => (b.directions?.has(direction) ? [...out, i] : out), []);
  const targets = {
    segno: indexesOf(Direction.TargetSegno),
    coda: indexesOf(Direction.TargetCoda),
    fine: indexesOf(Direction.TargetFine),
  };

  let skipped = 0;
  const declined = new Set();
  bars.forEach((bar, i) => {
    for (const direction of [...(bar.directions ?? [])]) {
      if (jumpIsPlayable(direction, i, targets)) continue;
      bar.directions.delete(direction);
      declined.add(`${i}:${JUMP_KIND.get(direction)}`);
      skipped += 1;
    }
  });

  for (const mark of marks) {
    if (declined.has(`${mark.bar}:${mark.kind}`)) restoreDeclinedWords(score, mark);
    else clearLateBeatText(score, mark);
  }
  return { skipped };
}

/** Every navigation direction as `"<1-based bar>:<DirectionName>"`, in bar order. */
function navigationSummary(score) {
  const out = [];
  (score?.masterBars ?? []).forEach((bar, i) => {
    for (const direction of [...(bar.directions ?? [])].sort((a, b) => a - b)) {
      out.push(`${i + 1}:${directionName(direction)}`);
    }
  });
  return out;
}

/** Forget the previous score's form on `host`. Absent: no score yet; "": no jump. */
export function clearNavigation(host) {
  if (!host) return;
  delete host.dataset.scoreJumps;
  delete host.dataset.scoreJumpsSkipped;
  delete host.dataset.scoreJumpsUnread;
}

/** Apply the form and publish `data-score-jumps(-skipped/-unread)`. Run inside
 * scoreLoaded, before the midi is built; a throw there would leave no cursor. */
export function applyLoadedNavigation(host, loadedScore, text, unread) {
  let skipped = 0;
  try {
    if (text || unread) skipped = applyNavigation(loadedScore, text).skipped;
  } catch (e) {
    console.warn(
      "score-render: could not read this score's navigation marks - its D.C. and D.S. " +
        "play as the renderer read them, without their al Coda/al Fine reading.",
      e,
    );
    unread = NAVIGATION_UNREAD_NOT_MUSICXML;
  }
  if (!host) return;
  host.dataset.scoreJumps = navigationSummary(loadedScore).join(" ");
  host.dataset.scoreJumpsSkipped = String(skipped);
  if (unread) {
    host.dataset.scoreJumpsUnread = unread;
    console.info(
      `score-render: this score's navigation marks were not read (${unread}), so its ` +
        "D.C. and D.S. play without their al Coda/al Fine reading.",
    );
  } else {
    delete host.dataset.scoreJumpsUnread;
  }
}
