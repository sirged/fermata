// The MusicXML document as the editor's single source of truth (#10): every edit
// is written here and the renderer redraws from the text. Needs DOMParser.
import {
  DURATION_TYPES,
  accidentalName,
  durationForDots,
  durationForType,
  enharmonicSpellings,
  isWritablePitch,
  keyAlter,
  midiForStringFret,
  midiOfPitch,
  spellPitch,
  spellWithAlter,
} from "./notes.js";

export { DURATION_TYPES };

function firstChildTag(el, tag) {
  if (!el) return null;
  for (const child of el.children) if (child.tagName === tag) return child;
  return null;
}

function tagText(el, tag) {
  const found = firstChildTag(el, tag);
  return found ? found.textContent.trim() : null;
}

// Rests keep their place in document order, so an ordinal never shifts.
function isRest(noteEl) {
  return !!firstChildTag(noteEl, "rest");
}

function technicalOf(noteEl) {
  const notations = firstChildTag(noteEl, "notations");
  return notations ? firstChildTag(notations, "technical") : null;
}

// A chord member carries <chord/> first (Rule 7); only the chord's first note
// advances the time cursor.
function hasChord(noteEl) {
  return !!firstChildTag(noteEl, "chord");
}

// <note>'s children in the MusicXML 4.0 schema's sequence; tags in one entry
// share a position. Any other order fails validation.
const NOTE_CHILD_ORDER = [
  ["grace"],
  ["cue"],
  ["chord"],
  ["pitch", "unpitched", "rest"],
  ["duration"],
  ["tie"],
  ["instrument"],
  ["footnote"],
  ["level"],
  ["voice"],
  ["type"],
  ["dot"],
  ["accidental"],
  ["time-modification"],
  ["stem"],
  ["notehead"],
  ["notehead-text"],
  ["staff"],
  ["beam"],
  ["notations"],
  ["lyric"],
  ["play"],
  ["listen"],
];
const NOTE_CHILD_SLOT = new Map(NOTE_CHILD_ORDER.flatMap((tags, i) => tags.map((t) => [t, i])));

// Insert `child` into a note at its schema position: after every child that
// sorts at or before it, before the first that sorts after it.
function insertNoteChild(noteEl, child) {
  const slot = NOTE_CHILD_SLOT.get(child.tagName) ?? NOTE_CHILD_ORDER.length;
  let before = null;
  for (const c of noteEl.children) {
    if ((NOTE_CHILD_SLOT.get(c.tagName) ?? NOTE_CHILD_ORDER.length) > slot) {
      before = c;
      break;
    }
  }
  noteEl.insertBefore(child, before);
}

// The nearest <note> before (dir < 0) or after in the same voice block, or null;
// a <backup> or <forward> ends the block.
function siblingNote(noteEl, dir) {
  let n = dir > 0 ? noteEl.nextElementSibling : noteEl.previousElementSibling;
  for (; n; n = dir > 0 ? n.nextElementSibling : n.previousElementSibling) {
    if (n.tagName === "note") return n;
    if (n.tagName === "backup" || n.tagName === "forward") return null;
  }
  return null;
}

// Every note sounding at this note's beat, head first (Rule 7).
function beatOf(noteEl) {
  let head = noteEl;
  while (hasChord(head)) {
    const prev = siblingNote(head, -1);
    if (!prev) break;
    head = prev;
  }
  const out = [head];
  for (let n = siblingNote(head, 1); n && hasChord(n); n = siblingNote(n, 1)) out.push(n);
  return out;
}

// The <tie type=> sound element of `type`, or null (#183). A note can carry
// both a stop and a start; the <tied> notation half is in <notations>.
function firstTie(noteEl, type) {
  for (const child of noteEl.children) {
    if (child.tagName === "tie" && child.getAttribute("type") === type) return child;
  }
  return null;
}

function hasTie(noteEl, type) {
  return !!firstTie(noteEl, type);
}

// 0 when absent or unreadable, so the time walk never adds NaN.
function intDuration(el) {
  const n = Number(tagText(el, "duration"));
  return Number.isFinite(n) ? n : 0;
}

// Voices are consecutive numbers from 1 (Rule 6).
function voiceNumber(el) {
  const n = Number(tagText(el, "voice"));
  return Number.isFinite(n) ? n : null;
}

/** Build the editable document from MusicXML text; throws unless it's one part with a tuned tab staff. */
export function createDocument(xml) {
  // Not called `text`: the `text()` function declaration below would hoist over
  // a parameter of that name, and this would parse the function's source.
  const doc = new DOMParser().parseFromString(xml, "application/xml");
  // DOMParser reports a malformed document as a <parsererror> element rather
  // than by throwing, so it has to be looked for.
  const parseError = doc.getElementsByTagName("parsererror")[0];
  if (parseError) {
    throw new Error("This transcription is not valid XML, so it cannot be opened in the note editor.");
  }
  const root = doc.documentElement;
  if (!root || root.tagName !== "score-partwise") {
    throw new Error("The note editor works on partwise MusicXML transcriptions.");
  }

  // More than one part is refused at open rather than mapping only the first (#226).
  const partCount = doc.getElementsByTagName("part").length;
  if (partCount > 1) {
    throw new Error(`The note editor works on one part at a time; this document has ${partCount}.`);
  }

  // line -> MIDI of the open string. Lines count from the bottom, <string> from
  // the top (Rule 5).
  const tuningByLine = new Map();
  for (const st of doc.getElementsByTagName("staff-tuning")) {
    const line = Number(st.getAttribute("line"));
    const step = tagText(st, "tuning-step");
    const octave = Number(tagText(st, "tuning-octave"));
    const alter = Number(tagText(st, "tuning-alter") ?? 0) || 0;
    const midi = step != null ? midiOfPitch(step, octave, alter) : null;
    if (Number.isFinite(line) && midi != null) tuningByLine.set(line, midi);
  }
  const stringCount = tuningByLine.size;
  if (stringCount === 0) {
    throw new Error("This transcription has no string tuning, so its notes have no fretboard to edit on.");
  }

  const divisionsText = doc.getElementsByTagName("divisions")[0]?.textContent;
  const divisions = Number(divisionsText);

  // The <key><fifths> in force at each measure (Rules 12-13), carried forward
  // from the last measure that set one; none is C major.
  const fifthsByMeasure = new Map();
  let fifthsInForce = 0;
  for (const measureEl of doc.getElementsByTagName("measure")) {
    const attrs = firstChildTag(measureEl, "attributes");
    const keyEl = attrs ? firstChildTag(attrs, "key") : null;
    const f = keyEl ? Number(tagText(keyEl, "fifths")) : NaN;
    if (Number.isFinite(f)) fifthsInForce = f;
    fifthsByMeasure.set(measureEl, fifthsInForce);
  }
  const documentFifths = fifthsByMeasure.values().next().value ?? 0;

  function fifthsOf(el) {
    const measureEl = el?.closest ? el.closest("measure") : null;
    return (measureEl && fifthsByMeasure.get(measureEl)) ?? 0;
  }

  // Sounding notes in document order: the same order render/editor-seam.js walks
  // the alphaTab model, so an index here is the ordinal both sides agree on.
  const noteEls = [...doc.getElementsByTagName("note")].filter((n) => !isRest(n));

  // Rests, indexed separately (#238). The renderer's ordinals skip rests, so a
  // rest selection has no note-head bounds on screen.
  const restEls = [...doc.getElementsByTagName("note")].filter(isRest);

  // The <measure number> of each sounding note, by ordinal, for note-to-note and
  // bar-to-bar stepping (#186).
  const measureNums = noteEls.map((el) => {
    const m = el.closest ? el.closest("measure") : null;
    const n = m ? Number(m.getAttribute("number")) : NaN;
    return Number.isFinite(n) ? n : null;
  });
  // Measures in document order, since numbers needn't run 1..N (a pickup numbered
  // 0, a reused number): the neighbour is the adjacent entry here.
  const measureOrder = [];
  for (const n of measureNums) if (n != null && !measureOrder.includes(n)) measureOrder.push(n);

  // Each note's onset (divisions) within its measure, and the voices each measure
  // sounds. Voices rewind to the measure start (Rule 6), so this is the voice onset (#182).
  const onsetByEl = new Map();
  const voicesByMeasure = new Map(); // measureEl -> Set<voiceNum that sounds>
  // measureEl -> total duration, for ties across a barline (#183).
  const measureDurByEl = new Map();
  // Re-run by every edit that can move a note in time or change the voices: a
  // duration change shifts every later onset in its voice.
  function computeTiming() {
    onsetByEl.clear();
    voicesByMeasure.clear();
    measureDurByEl.clear();
    for (const measureEl of doc.getElementsByTagName("measure")) {
      let cursor = 0;
      let headOnset = 0;
      let measureDur = 0;
      const voices = new Set();
      voicesByMeasure.set(measureEl, voices);
      for (const child of measureEl.children) {
        const tag = child.tagName;
        if (tag === "backup") {
          cursor -= intDuration(child);
          continue;
        }
        if (tag === "forward") {
          cursor += intDuration(child);
          if (cursor > measureDur) measureDur = cursor;
          continue;
        }
        if (tag !== "note") continue;
        const v = voiceNumber(child);
        if (v != null && !isRest(child)) voices.add(v);
        if (hasChord(child)) {
          // A chord member shares its head's onset and doesn't move the cursor (Rule 7).
          onsetByEl.set(child, headOnset);
        } else {
          onsetByEl.set(child, cursor);
          headOnset = cursor;
          cursor += intDuration(child);
          if (cursor > measureDur) measureDur = cursor;
        }
      }
      measureDurByEl.set(measureEl, measureDur);
    }
  }
  computeTiming();

  function describe(el, ordinal) {
    const tech = technicalOf(el);
    const string = tech ? Number(tagText(tech, "string")) : null;
    const fret = tech ? Number(tagText(tech, "fret")) : null;
    const type = tagText(el, "type");
    const dots = [...el.children].filter((c) => c.tagName === "dot").length;
    const pitchEl = firstChildTag(el, "pitch");
    const step = pitchEl ? tagText(pitchEl, "step") : null;
    const alter = pitchEl ? Number(tagText(pitchEl, "alter") ?? 0) : null;
    const midi = pitchEl ? midiOfPitch(step, Number(tagText(pitchEl, "octave")), alter) : null;
    // The printed <accidental>, verbatim, or null.
    const accEl = firstChildTag(el, "accidental");
    const accidental = accEl ? accEl.textContent.trim() : null;
    const measureEl = el.closest ? el.closest("measure") : null;
    const voices = measureEl ? voicesByMeasure.get(measureEl) : null;
    return {
      ordinal,
      id: el.getAttribute("id"),
      string: Number.isFinite(string) ? string : null,
      fret: Number.isFinite(fret) ? fret : null,
      type,
      dots,
      midi,
      step,
      alter,
      accidental,
      measure: measureNums[ordinal] ?? null,
      // How many voices the measure sounds is what the move control offers (#182).
      voice: voiceNumber(el),
      onset: onsetByEl.has(el) ? onsetByEl.get(el) : null,
      measureVoices: voices ? voices.size : null,
      // #183. The control toggles the start; the stop is shown so a tied pair reads
      // as one.
      tieStart: hasTie(el, "start"),
      tieStop: hasTie(el, "stop"),
    };
  }

  /** The ordinal one sounding note forward (direction > 0) or back, or null at either end (#186). */
  function stepNote(ordinal, direction) {
    if (!Number.isInteger(ordinal)) return null;
    const next = ordinal + (direction > 0 ? 1 : -1);
    return next >= 0 && next < noteEls.length ? next : null;
  }

  /** The ordinal at the same place in the adjacent measure (or its last note), or null (#186). */
  function stepMeasure(ordinal, direction) {
    const here = measureNums[ordinal];
    if (here == null) return null;
    const at = measureOrder.indexOf(here);
    const target = measureOrder[at + (direction > 0 ? 1 : -1)];
    if (target == null) return null;
    let indexInMeasure = 0;
    const inTarget = [];
    for (let i = 0; i < noteEls.length; i++) {
      if (measureNums[i] === here && i < ordinal) indexInMeasure += 1;
      if (measureNums[i] === target) inTarget.push(i);
    }
    if (inTarget.length === 0) return null;
    return inTarget[Math.min(indexInMeasure, inTarget.length - 1)];
  }

  function soundingNotes() {
    return noteEls.map(describe);
  }

  function noteAt(ordinal) {
    const el = noteEls[ordinal];
    return el ? describe(el, ordinal) : null;
  }

  // The read side of rest selection (#238): what restToNote will keep.
  function describeRest(el, restOrdinal) {
    const measureEl = el.closest ? el.closest("measure") : null;
    const mnum = measureEl ? Number(measureEl.getAttribute("number")) : NaN;
    return {
      restOrdinal,
      id: el.getAttribute("id"),
      type: tagText(el, "type"),
      dots: [...el.children].filter((c) => c.tagName === "dot").length,
      duration: intDuration(el),
      voice: voiceNumber(el),
      onset: onsetByEl.has(el) ? onsetByEl.get(el) : null,
      measure: Number.isFinite(mnum) ? mnum : null,
    };
  }

  function restCount() {
    return restEls.length;
  }

  function restAt(restOrdinal) {
    const el = restEls[restOrdinal];
    return el ? describeRest(el, restOrdinal) : null;
  }

  // Every <note>, rests included, for arrow keys that stop on rests (#238). A
  // selection is `{ ordinal }` or `{ restOrdinal }`; the renderer knows only the first.
  const allEls = [...doc.getElementsByTagName("note")];

  function elementIndexOf(sel) {
    if (!sel) return -1;
    if (sel.ordinal != null) return allEls.indexOf(noteEls[sel.ordinal]);
    if (sel.restOrdinal != null) return allEls.indexOf(restEls[sel.restOrdinal]);
    return -1;
  }

  function selectionOf(el) {
    if (!el) return null;
    if (isRest(el)) {
      const idx = restEls.indexOf(el);
      return idx >= 0 ? { restOrdinal: idx } : null;
    }
    const idx = noteEls.indexOf(el);
    return idx >= 0 ? { ordinal: idx } : null;
  }

  /** The selection one step forward (direction > 0) or back, rests included, or null (#238). */
  function stepAny(sel, direction) {
    const at = elementIndexOf(sel);
    if (at < 0) return null;
    const next = at + (direction > 0 ? 1 : -1);
    if (next < 0 || next >= allEls.length) return null;
    return selectionOf(allEls[next]);
  }

  // The ordinal continuing the run at `ordinal` one step, or null where it ends (#251).
  // A rest, another voice or the document edge stops it, so a run can't cross a barline when polyphonic.
  function stepContiguous(ordinal, direction) {
    const el = noteEls[ordinal];
    if (!el) return null;
    const at = allEls.indexOf(el);
    if (at < 0) return null;
    const next = allEls[at + (direction > 0 ? 1 : -1)];
    // Explicit, though noteEls would also miss a rest: stopping at a rest is the
    // rule, the same one tieNext follows.
    if (!next || isRest(next)) return null;
    if (voiceNumber(next) !== voiceNumber(el)) return null;
    const idx = noteEls.indexOf(next);
    return idx >= 0 ? idx : null;
  }

  // Write `{ step, alter, octave }` into <pitch> in schema order, omitting <alter>
  // for a natural. The printed <accidental> is writeAccidental's.
  function putPitch(el, spelled) {
    let pitch = firstChildTag(el, "pitch");
    if (!pitch) {
      pitch = doc.createElement("pitch");
      insertNoteChild(el, pitch);
    }
    while (pitch.firstChild) pitch.removeChild(pitch.firstChild);
    const step = doc.createElement("step");
    step.textContent = spelled.step;
    pitch.appendChild(step);
    if (spelled.alter) {
      const alter = doc.createElement("alter");
      alter.textContent = String(spelled.alter);
      pitch.appendChild(alter);
    }
    const octave = doc.createElement("octave");
    octave.textContent = String(spelled.octave);
    pitch.appendChild(octave);
  }

  // Set (alter a number) or clear (null) the printed <accidental>.
  function writeAccidental(el, alter) {
    const existing = firstChildTag(el, "accidental");
    if (existing) el.removeChild(existing);
    if (alter == null) return;
    const name = accidentalName(alter);
    if (!name) return;
    const acc = doc.createElement("accidental");
    acc.textContent = name;
    insertNoteChild(el, acc);
  }

  // Accidentals printed earlier in the bar, "STEP|OCTAVE" -> alter; they carry to
  // the barline. Document order within a measure is time order in this profile.
  function accidentalsInForce(measureEl, targetEl) {
    const map = new Map();
    if (!measureEl) return map;
    for (const note of measureEl.getElementsByTagName("note")) {
      if (note === targetEl) break;
      const acc = firstChildTag(note, "accidental");
      const pitchEl = firstChildTag(note, "pitch");
      if (!acc || !pitchEl) continue;
      const step = tagText(pitchEl, "step");
      const octave = Number(tagText(pitchEl, "octave"));
      if (step == null || !Number.isFinite(octave)) continue;
      map.set(`${step}|${octave}`, Number(tagText(pitchEl, "alter") ?? 0));
    }
    return map;
  }

  // Spelling for a recomputed pitch (Rules 12-13): reuse an accidental in force in
  // the bar for this MIDI, else spell by the key; print one only to override.
  function spellForEdit(el, midi) {
    const measureEl = el.closest ? el.closest("measure") : null;
    const fifths = fifthsOf(el);
    const inForce = accidentalsInForce(measureEl, el);
    let spelled = null;
    for (const [key, alter] of inForce) {
      const [step, octave] = key.split("|");
      if (midiOfPitch(step, Number(octave), alter) === midi) {
        spelled = { step, alter, octave: Number(octave) };
        break;
      }
    }
    if (!spelled) spelled = spellPitch(midi, fifths);
    const held = inForce.get(`${spelled.step}|${spelled.octave}`);
    const priorAlter = held != null ? held : keyAlter(spelled.step, fifths);
    const accidental = spelled.alter !== priorAlter ? spelled.alter : null;
    return { spelled, accidental };
  }

  // Recompute <pitch> and <accidental> from a MIDI number, so Rule 10's pitch
  // never disagrees with the Rule 9 position after a fret or string edit.
  function writePitch(el, midi) {
    const { spelled, accidental } = spellForEdit(el, midi);
    if (!spelled) return;
    putPitch(el, spelled);
    writeAccidental(el, accidental);
  }

  function setTechText(el, tag, value) {
    const tech = technicalOf(el);
    if (!tech) return false;
    const target = firstChildTag(tech, tag);
    if (!target) return false;
    target.textContent = String(value);
    return true;
  }

  /** Set a sounding note's fret, recomputing <pitch>; refuses an unwritable one (Rule 11). */
  function setFret(ordinal, fret) {
    const el = noteEls[ordinal];
    if (!el || !Number.isInteger(fret) || fret < 0) return false;
    const string = Number(tagText(technicalOf(el), "string"));
    const midi = midiForStringFret(tuningByLine, stringCount, string, fret);
    if (midi == null || !isWritablePitch(midi)) return false;
    if (!setTechText(el, "fret", fret)) return false;
    writePitch(el, midi);
    dropBrokenTies(ordinal);
    return true;
  }

  /** Move a sounding note to string 1..stringCount (#165), recomputing <pitch>. True when changed. */
  function setString(ordinal, string) {
    const el = noteEls[ordinal];
    if (!el || !Number.isInteger(string) || string < 1 || string > stringCount) return false;
    const fret = Number(tagText(technicalOf(el), "fret"));
    const midi = midiForStringFret(tuningByLine, stringCount, string, fret);
    // Rule 11, as in setFret.
    if (midi == null || !isWritablePitch(midi)) return false;
    if (!setTechText(el, "string", string)) return false;
    writePitch(el, midi);
    dropBrokenTies(ordinal);
    return true;
  }

  // Rewrite <pitch> and <accidental> to another spelling of the same MIDI; the
  // caller guarantees it sounds the same. <accidental> always names its alter (Rule 10).
  function respell(el, spelled) {
    putPitch(el, spelled);
    writeAccidental(el, spelled.alter);
  }

  /** Spell the note with accidental `alter` (-2..+2), keeping its pitch (#185). True when changed. */
  function setAccidental(ordinal, alter) {
    const el = noteEls[ordinal];
    if (!el || isRest(el)) return false;
    const midi = describe(el, ordinal).midi;
    if (midi == null) return false;
    const spelled = spellWithAlter(midi, alter);
    if (!spelled) return false;
    respell(el, spelled);
    return true;
  }

  /** Step the note through its flat, natural and sharp spellings (#185); false with fewer than two. */
  function cycleSpelling(ordinal, direction) {
    const el = noteEls[ordinal];
    if (!el || isRest(el)) return false;
    const here = describe(el, ordinal);
    if (here.midi == null) return false;
    const options = enharmonicSpellings(here.midi);
    if (options.length < 2) return false;
    let idx = options.findIndex((o) => o.step === here.step && o.alter === here.alter);
    if (idx < 0) idx = 0;
    const step = direction > 0 ? 1 : -1;
    const next = options[(idx + step + options.length) % options.length];
    if (next.step === here.step && next.alter === here.alter) return false;
    respell(el, next);
    return true;
  }

  // Set a sounding note's duration to a plain type, dropping dots. True when changed.
  // Refuses a tuplet member (#251): its <duration> is scaled by the ratio.
  function setDurationType(ordinal, type) {
    const el = noteEls[ordinal];
    if (!el) return false;
    // A chord's notes share one duration.
    const beat = beatOf(el);
    if (beat.some((n) => firstChildTag(n, "time-modification") || !firstChildTag(n, "duration"))) return false;
    const value = durationForType(type, divisions);
    if (value == null) return false;
    for (const n of beat) {
      firstChildTag(n, "duration").textContent = String(value);
      let typeEl = firstChildTag(n, "type");
      if (!typeEl) {
        // A note made from a rest that filled a dotted-length gap has none. <type>
        // follows <voice> in the schema.
        typeEl = doc.createElement("type");
        insertNoteChild(n, typeEl);
      }
      typeEl.textContent = type;
      for (const dot of [...n.children].filter((c) => c.tagName === "dot")) n.removeChild(dot);
    }
    computeTiming();
    return true;
  }

  // Set a sounding note's dots (0-2), recomputing <duration> (#183). True when changed.
  // Refuses a note with no <type>, a fractional duration or a tuplet member.
  function setDots(ordinal, dots) {
    const el = noteEls[ordinal];
    if (!el || !Number.isInteger(dots) || dots < 0 || dots > 2) return false;
    // A chord's notes share one duration.
    const beat = beatOf(el);
    if (beat.some((n) => firstChildTag(n, "time-modification"))) return false;
    const type = tagText(el, "type");
    if (!type) return false;
    const value = durationForDots(type, divisions, dots);
    if (value == null) return false;
    if (beat.some((n) => !firstChildTag(n, "duration") || !firstChildTag(n, "type"))) return false;
    for (const n of beat) {
      const typeEl = firstChildTag(n, "type");
      typeEl.textContent = type;
      // Drop the old dots and write the new count right after <type>.
      for (const dot of [...n.children].filter((c) => c.tagName === "dot")) n.removeChild(dot);
      let anchor = typeEl;
      for (let i = 0; i < dots; i++) {
        const dot = doc.createElement("dot");
        anchor.insertAdjacentElement?.("afterend", dot) ?? n.appendChild(dot);
        anchor = dot;
      }
      firstChildTag(n, "duration").textContent = String(value);
    }
    computeTiming();
    return true;
  }

  // Ties (#183): <tie> (sound) and <tied> (notation) are written on both notes.

  // The next same-voice note starting where this one ends, in this bar or on the
  // next bar's first beat, as { el, ordinal } or null. Pitch isn't checked.
  function tieNext(ordinal) {
    const el = noteEls[ordinal];
    if (!el || isRest(el) || hasChord(el)) return null;
    const voice = voiceNumber(el);
    const onset = onsetByEl.get(el);
    const dur = intDuration(el);
    const measureEl = el.closest ? el.closest("measure") : null;
    if (voice == null || onset == null || !measureEl) return null;
    for (let i = ordinal + 1; i < noteEls.length; i++) {
      const cand = noteEls[i];
      // The head precedes its chord members and is what a tie attaches to.
      if (hasChord(cand)) continue;
      if (voiceNumber(cand) !== voice) continue;
      const candMeasure = cand.closest ? cand.closest("measure") : null;
      const candOnset = onsetByEl.get(cand);
      if (candMeasure === measureEl) {
        // A gap (a rest) between them can't be tied across.
        return candOnset === onset + dur ? { el: cand, ordinal: i } : null;
      }
      // Across the barline only to the first beat, and only when this note reaches
      // its measure's end.
      if (candOnset === 0 && onset + dur === measureDurByEl.get(measureEl)) {
        return { el: cand, ordinal: i };
      }
      return null;
    }
    return null;
  }

  // Ensure the <tie> (after <duration>) and the <tied> notation (in <notations>,
  // before <technical>) of `type` on a note.
  function writeTie(el, type) {
    if (!firstTie(el, type)) {
      const tie = doc.createElement("tie");
      tie.setAttribute("type", type);
      insertNoteChild(el, tie);
    }
    let notations = firstChildTag(el, "notations");
    if (!notations) {
      notations = doc.createElement("notations");
      insertNoteChild(el, notations);
    }
    const already = [...notations.children].some((c) => c.tagName === "tied" && c.getAttribute("type") === type);
    if (!already) {
      const tied = doc.createElement("tied");
      tied.setAttribute("type", type);
      notations.insertBefore(tied, notations.firstChild);
    }
  }

  // A tie is dropped once its ends differ in string or fret (#189): alphaTab draws
  // a tie-stop at its start's fret.
  function samePosition(a, b) {
    return a.string != null && a.string === b.string && a.fret === b.fret;
  }
  function dropBrokenTies(ordinal) {
    const el = noteEls[ordinal];
    if (!el) return;
    const mine = describe(el, ordinal);
    if (hasTie(el, "start")) {
      const partner = tieNext(ordinal);
      if (!partner || !samePosition(mine, describe(partner.el, partner.ordinal))) {
        removeTie(el, "start");
        if (partner) removeTie(partner.el, "stop");
      }
    }
    // Confirm the predecessor actually ties here before breaking it.
    if (hasTie(el, "stop")) {
      const voice = voiceNumber(el);
      for (let i = ordinal - 1; i >= 0; i--) {
        const cand = noteEls[i];
        if (hasChord(cand)) continue;
        if (voiceNumber(cand) !== voice) continue;
        if (hasTie(cand, "start")) {
          const pn = tieNext(i);
          if (pn && pn.ordinal === ordinal && !samePosition(mine, describe(cand, i))) {
            removeTie(cand, "start");
            removeTie(el, "stop");
          }
        }
        break; // the contiguous predecessor is the only candidate
      }
    }
  }

  function removeTie(el, type) {
    const tie = firstTie(el, type);
    if (tie) el.removeChild(tie);
    const notations = firstChildTag(el, "notations");
    if (notations) {
      for (const c of [...notations.children]) {
        if (c.tagName === "tied" && c.getAttribute("type") === type) notations.removeChild(c);
      }
    }
  }

  // Either the <tie> or the <tied> of `type`.
  function hasTieEnd(el, type) {
    if (hasTie(el, type)) return true;
    const notations = firstChildTag(el, "notations");
    return !!notations && [...notations.children].some((c) => c.tagName === "tied" && c.getAttribute("type") === type);
  }

  function midiOfEl(el) {
    const p = firstChildTag(el, "pitch");
    if (!p) return null;
    return midiOfPitch(tagText(p, "step"), Number(tagText(p, "octave")), Number(tagText(p, "alter") ?? 0));
  }

  // The beat directly after (dir > 0) or before this one in its voice, as in
  // tieNext but counting chords. `end` is the tie end looked for there.
  function adjacentBeat(el, dir, end) {
    const head = beatOf(el)[0];
    const voice = voiceNumber(head);
    const measureEl = head.closest ? head.closest("measure") : null;
    const onset = onsetByEl.get(head);
    if (voice == null || onset == null || !measureEl) return null;
    const finish = onset + intDuration(head);
    const midi = midiOfEl(el);
    const all = [...doc.getElementsByTagName("note")];
    const at = all.indexOf(head);
    for (let i = at + dir; i >= 0 && i < all.length; i += dir) {
      const cand = all[i];
      if (hasChord(cand) || voiceNumber(cand) !== voice) continue;
      // A grace or cue note between two tied notes is stepped over, unless it is one
      // end of the tie itself (MusicXML allows that).
      if (firstChildTag(cand, "grace") || firstChildTag(cand, "cue")) {
        if (!beatOf(cand).some((n) => hasTieEnd(n, end) && midiOfEl(n) === midi)) continue;
      }
      const candMeasure = cand.closest("measure");
      const candOnset = onsetByEl.get(cand);
      const candEnd = candOnset + intDuration(cand);
      if (candMeasure === measureEl) {
        return (dir > 0 ? candOnset === finish : candEnd === onset) ? beatOf(cand) : null;
      }
      const crosses =
        dir > 0
          ? candOnset === 0 && finish === measureDurByEl.get(measureEl)
          : onset === 0 && candEnd === measureDurByEl.get(candMeasure);
      return crosses ? beatOf(cand) : null;
    }
    return null;
  }

  // Drop every tie on this note, both ends, before it is deleted, so no partner
  // is left reading as held.
  function unlinkTies(el) {
    const midi = midiOfEl(el);
    for (const [mine, dir, theirs] of [
      ["start", 1, "stop"],
      ["stop", -1, "start"],
    ]) {
      if (!hasTieEnd(el, mine)) continue;
      // The partner: the same pitch in the adjacent beat with the matching end, or
      // that beat's only such note.
      const ends = (adjacentBeat(el, dir, theirs) ?? []).filter((n) => n !== el && hasTieEnd(n, theirs));
      const partner = ends.find((n) => midiOfEl(n) === midi) ?? (ends.length === 1 ? ends[0] : null);
      if (partner) removeTie(partner, theirs);
      removeTie(el, mine);
    }
  }

  // Tie the note to the next one (`on`) or remove that tie (#183). True when changed.
  // Refused across a chord, a gap or a string/fret change (#189).
  function setTie(ordinal, on) {
    const el = noteEls[ordinal];
    if (!el || isRest(el) || hasChord(el)) return false;
    const startsHere = hasTie(el, "start");
    if (on) {
      if (startsHere) return false; // already tied to the next note - a no-op
      const next = tieNext(ordinal);
      if (!next) return false;
      const here = describe(el, ordinal);
      const there = describe(next.el, next.ordinal);
      if (here.string == null || here.fret == null) return false;
      if (here.string !== there.string || here.fret !== there.fret) return false;
      writeTie(el, "start");
      writeTie(next.el, "stop");
      return true;
    }
    if (!startsHere) return false; // nothing to remove
    const next = tieNext(ordinal);
    removeTie(el, "start");
    // Found by contiguity, so a pair whose pitch was edited still unties cleanly.
    if (next) removeTie(next.el, "stop");
    return true;
  }

  // Delete a sounding note by turning it into a rest of the same length (#186).
  // A chord member or grace note is removed instead (Rule 7). Ordinals after it shift.
  function deleteNote(ordinal) {
    const el = noteEls[ordinal];
    if (!el || isRest(el) || !el.parentNode) return false;
    unlinkTies(el);
    const beat = beatOf(el);
    if (beat.length > 1 || firstChildTag(el, "grace")) {
      const remaining = beat.filter((n) => n !== el);
      if (remaining.length && remaining[0] !== beat[0]) {
        const chord = firstChildTag(remaining[0], "chord");
        if (chord) remaining[0].removeChild(chord);
        handOverBeat(el, remaining[0]);
      } else if (remaining.length) {
        handOverSlurs(el, remaining[0]);
      } else {
        reattachSlurs(el);
      }
      el.parentNode.removeChild(el);
      renumberChord(remaining);
      computeTiming();
      return true;
    }
    reattachSlurs(el);
    // Drop the sounding-only children and put <rest/> where <pitch> was, before
    // <duration>.
    for (const tag of ["pitch", "unpitched", "notations", "accidental"]) {
      for (const child of [...el.children].filter((c) => c.tagName === tag)) el.removeChild(child);
    }
    insertNoteChild(el, doc.createElement("rest"));
    computeTiming();
    return true;
  }

  // What a deleted chord head carries for the whole beat moves to the member that
  // replaces it; the member's own copy wins, matched by kind and number.
  const BEAT_CHILDREN = new Set(["time-modification", "stem", "beam", "lyric", "play", "listen"]);
  const NUMBERED = new Set(["beam", "lyric", "slur", "tuplet", "glissando", "slide"]);
  function kindOf(el) {
    if (!NUMBERED.has(el.tagName)) return el.tagName;
    return `${el.tagName}#${el.getAttribute("number") ?? "1"}#${el.getAttribute("type") ?? ""}`;
  }
  function handOverBeat(head, heir) {
    const heirKinds = new Set([...heir.children].map(kindOf));
    for (const c of [...head.children]) {
      if (BEAT_CHILDREN.has(c.tagName) && !heirKinds.has(kindOf(c))) insertNoteChild(heir, c);
    }
    const notationsOf = (note) =>
      [...note.children].filter((n) => n.tagName === "notations").flatMap((n) => [...n.children]);
    const stays = new Set(["technical", "tied", "footnote", "level", ...notationsOf(heir).map(kindOf)]);
    const moving = notationsOf(head).filter((c) => !stays.has(kindOf(c)));
    if (moving.length === 0) return;
    let into = firstChildTag(heir, "notations");
    if (!into) {
      into = doc.createElement("notations");
      insertNoteChild(heir, into);
    }
    for (const c of moving) into.appendChild(c);
  }

  function notationChildren(note) {
    return [...note.children].filter((n) => n.tagName === "notations").flatMap((n) => [...n.children]);
  }

  function notationsFor(note) {
    let into = firstChildTag(note, "notations");
    if (!into) {
      into = doc.createElement("notations");
      insertNoteChild(note, into);
    }
    return into;
  }

  function slurOf(note, type, number) {
    return (
      notationChildren(note).find(
        (c) => c.tagName === "slur" && c.getAttribute("type") === type && (c.getAttribute("number") ?? "1") === number,
      ) ?? null
    );
  }

  // A deleted chord member hands its slur ends to a note that stays.
  function handOverSlurs(from, to) {
    for (const slur of notationChildren(from).filter((c) => c.tagName === "slur")) {
      if (!notationChildren(to).some((c) => kindOf(c) === kindOf(slur))) {
        notationsFor(to).appendChild(slur);
      }
    }
  }

  // A deleted slur end moves to the nearest sounding note in the voice still
  // inside the slur; with none, the partner's end goes too.
  function reattachSlurs(el) {
    const slurs = notationChildren(el).filter((c) => c.tagName === "slur");
    if (!slurs.length) return;
    const voice = voiceNumber(el);
    const all = [...doc.getElementsByTagName("note")];
    const at = all.indexOf(el);
    const sounding = (n) => n !== el && !isRest(n);
    const sameVoice = (n) => sounding(n) && voiceNumber(n) === voice;
    const before = all.slice(0, at).filter(sameVoice).reverse();
    const after = all.slice(at + 1).filter(sameVoice);
    for (const slur of slurs) {
      const type = slur.getAttribute("type");
      if (type !== "start" && type !== "stop") continue;
      const number = slur.getAttribute("number") ?? "1";
      const toward = type === "stop" ? before : after;
      const partnerType = type === "stop" ? "start" : "stop";
      const partner = toward.find((n) => slurOf(n, partnerType, number));
      if (!partner) {
        // A slur can join two voices; which note of this one stays inside it is unknown,
        // so the other end goes too.
        const anyVoice = (type === "stop" ? all.slice(0, at).reverse() : all.slice(at + 1)).filter(sounding);
        const end = anyVoice.map((n) => slurOf(n, partnerType, number)).find(Boolean);
        if (end) end.parentNode.removeChild(end);
        continue;
      }
      const heir = toward[0];
      if (beatOf(heir).includes(partner)) {
        const end = slurOf(partner, partnerType, number);
        end.parentNode.removeChild(end);
      } else if (!slurOf(heir, type, number)) {
        notationsFor(heir).appendChild(slur);
      }
    }
  }

  // Rule 17 ids name the chord position (n{measure}-{voice}-{onset}-{chord}); an
  // id in another form is left alone.
  function renumberChord(notes) {
    notes.forEach((n, i) => {
      const m = /^(n\d+-\d+-\d+)-\d+$/.exec(n.getAttribute("id") ?? "");
      if (m) n.setAttribute("id", `${m[1]}-${i}`);
    });
  }

  // Turn a rest into a sounding note at `string`/`fret` (#238), keeping its duration.
  // Returns the new ordinal, or null when refused; later ordinals shift.
  function restToNote(restOrdinal, string, fret) {
    const el = restEls[restOrdinal];
    if (!el || !isRest(el)) return null;
    if (!Number.isInteger(string) || string < 1 || string > stringCount) return null;
    if (!Number.isInteger(fret) || fret < 0) return null;
    const midi = midiForStringFret(tuningByLine, stringCount, string, fret);
    if (midi == null || !isWritablePitch(midi)) return null;

    const restEl = firstChildTag(el, "rest");
    if (restEl) el.removeChild(restEl);

    const notations = doc.createElement("notations");
    const technical = doc.createElement("technical");
    const stringEl = doc.createElement("string");
    stringEl.textContent = String(string);
    const fretEl = doc.createElement("fret");
    fretEl.textContent = String(fret);
    technical.appendChild(stringEl);
    technical.appendChild(fretEl);
    notations.appendChild(technical);
    insertNoteChild(el, notations);

    // Puts <pitch> where <rest/> was and writes any <accidental> the key and bar
    // call for.
    writePitch(el, midi);
    computeTiming();

    const nowSounding = [...doc.getElementsByTagName("note")].filter((n) => !isRest(n));
    const newOrdinal = nowSounding.indexOf(el);
    return newOrdinal >= 0 ? newOrdinal : null;
  }

  // Moving a note to another voice (#182): voices rewind to the measure start
  // (Rule 6) and each fills it (Rule 8), so the measure is rebuilt from its voices.

  // The plain type for a rest of `dur` divisions, or null for a dotted-length gap,
  // which is written with <duration> alone (valid).
  function typeForDuration(dur) {
    for (const t of DURATION_TYPES) if (durationForType(t, divisions) === dur) return t;
    return null;
  }

  // A rest <note> of `dur` divisions in `voiceNum`, children in schema order.
  function makeRest(dur, voiceNum) {
    const note = doc.createElement("note");
    note.appendChild(doc.createElement("rest"));
    const d = doc.createElement("duration");
    d.textContent = String(dur);
    note.appendChild(d);
    const v = doc.createElement("voice");
    v.textContent = String(voiceNum);
    note.appendChild(v);
    const type = typeForDuration(dur);
    if (type) {
      const typeEl = doc.createElement("type");
      typeEl.textContent = type;
      note.appendChild(typeEl);
    }
    return note;
  }

  // Creates <voice> in its schema position (before <type>) when missing.
  function setVoiceEl(el, voiceNum) {
    let v = firstChildTag(el, "voice");
    if (!v) {
      v = doc.createElement("voice");
      insertNoteChild(el, v);
    }
    v.textContent = String(voiceNum);
  }

  // A beat's head carries no <chord/> and every later member one (Rule 7).
  function setChordFlag(el, on) {
    const existing = firstChildTag(el, "chord");
    if (on && !existing) insertNoteChild(el, doc.createElement("chord"));
    if (!on && existing) el.removeChild(existing);
  }

  // Re-derive the note ids in a measure from position (Rule 17:
  // n{measure}-{voice}-{onset}-{chord}, 0-based). Written notes only.
  function renumberMeasure(measureEl) {
    const mnum = Number(measureEl.getAttribute("number"));
    if (!Number.isFinite(mnum)) return;
    const beatIdx = new Map();
    const chordIdx = new Map();
    for (const note of measureEl.getElementsByTagName("note")) {
      const v = voiceNumber(note);
      if (v == null) continue;
      if (hasChord(note) && beatIdx.has(v)) {
        chordIdx.set(v, (chordIdx.get(v) ?? 0) + 1);
      } else {
        beatIdx.set(v, beatIdx.has(v) ? beatIdx.get(v) + 1 : 0);
        chordIdx.set(v, 0);
      }
      note.setAttribute("id", `n${mnum}-${v}-${beatIdx.get(v)}-${chordIdx.get(v)}`);
    }
  }

  // Move the note into voice `targetVoice` at the same onset; its new ordinal, or null.
  // Refused for a voice more than one past the highest (Rule 6), a voice already
  // sounding there, or a measure with a <forward> (Rule 14).
  function moveToVoice(ordinal, targetVoice) {
    const mv = noteEls[ordinal];
    if (!mv || isRest(mv)) return null;
    if (!Number.isInteger(targetVoice) || targetVoice < 1) return null;
    const measureEl = mv.closest ? mv.closest("measure") : null;
    if (!measureEl) return null;
    const srcVoice = voiceNumber(mv);
    if (srcVoice == null || targetVoice === srcVoice) return null;
    if (measureEl.getElementsByTagName("forward").length > 0) return null;

    // The measure's <note> and <backup> children in order. Anything else
    // interleaved between notes is refused: the rebuild wouldn't know where it goes.
    const kids = [...measureEl.children];
    const streamIdx = [];
    for (let i = 0; i < kids.length; i++) {
      const t = kids[i].tagName;
      if (t === "note" || t === "backup") streamIdx.push(i);
    }
    if (streamIdx.length === 0) return null;
    const first = streamIdx[0];
    const last = streamIdx[streamIdx.length - 1];
    for (let i = first + 1; i < last; i++) {
      const t = kids[i].tagName;
      if (t !== "note" && t !== "backup") return null;
    }

    const soundingByVoice = new Map(); // vnum -> [{ onset, duration, notes: [el] }]
    let cursor = 0;
    let measureDur = 0;
    let lastBeat = null;
    for (let i = first; i <= last; i++) {
      const el = kids[i];
      if (el.tagName === "backup") {
        cursor -= intDuration(el);
        lastBeat = null;
        continue;
      }
      const rest = isRest(el);
      const dur = intDuration(el);
      const v = voiceNumber(el);
      if (hasChord(el) && lastBeat) {
        if (!rest) lastBeat.notes.push(el);
      } else {
        const beat = { onset: cursor, duration: dur, notes: rest ? [] : [el] };
        if (!rest && v != null) {
          if (!soundingByVoice.has(v)) soundingByVoice.set(v, []);
          soundingByVoice.get(v).push(beat);
        }
        cursor += dur;
        if (cursor > measureDur) measureDur = cursor;
        lastBeat = rest ? null : beat;
      }
    }
    if (!(measureDur > 0)) return null;

    const srcBeats = soundingByVoice.get(srcVoice) || [];
    const mvBeat = srcBeats.find((b) => b.notes.includes(mv));
    if (!mvBeat) return null;
    const onset = mvBeat.onset;
    const duration = mvBeat.duration;

    // Rule 6: at most one past the highest voice that sounds.
    let maxVoice = 0;
    for (const v of soundingByVoice.keys()) if (v > maxVoice) maxVoice = v;
    if (targetVoice > maxVoice + 1) return null;

    const tgtBeats = soundingByVoice.get(targetVoice) || [];
    for (const b of tgtBeats) {
      if (onset < b.onset + b.duration && b.onset < onset + duration) return null;
    }

    // An emptied beat becomes silence, refilled as a rest below.
    mvBeat.notes = mvBeat.notes.filter((n) => n !== mv);
    if (mvBeat.notes.length === 0) {
      soundingByVoice.set(
        srcVoice,
        srcBeats.filter((b) => b !== mvBeat),
      );
    }

    setChordFlag(mv, false);
    tgtBeats.push({ onset, duration, notes: [mv] });
    tgtBeats.sort((a, b) => a.onset - b.onset);
    soundingByVoice.set(targetVoice, tgtBeats);

    // Rebuild every voice 1..max as a full timeline, gaps filled by rests, with a
    // <backup> before each voice after the first.
    const maxAfter = Math.max(maxVoice, targetVoice);
    const newSeq = [];
    for (let v = 1; v <= maxAfter; v++) {
      if (v > 1) {
        const backup = doc.createElement("backup");
        const bd = doc.createElement("duration");
        bd.textContent = String(measureDur);
        backup.appendChild(bd);
        newSeq.push(backup);
      }
      const beats = (soundingByVoice.get(v) || []).slice().sort((a, b) => a.onset - b.onset);
      let pos = 0;
      for (const beat of beats) {
        if (beat.onset > pos) newSeq.push(makeRest(beat.onset - pos, v));
        else if (beat.onset < pos) return null; // overlap - would corrupt the bar
        beat.notes.forEach((n, idx) => {
          setVoiceEl(n, v);
          setChordFlag(n, idx > 0);
        });
        for (const n of beat.notes) newSeq.push(n);
        pos = beat.onset + beat.duration;
      }
      if (pos < measureDur) newSeq.push(makeRest(measureDur - pos, v));
    }

    // insertBefore re-parents the reused notes; siblings outside the stream keep
    // their place.
    const anchor = kids[last].nextSibling;
    for (let i = first; i <= last; i++) measureEl.removeChild(kids[i]);
    for (const el of newSeq) measureEl.insertBefore(el, anchor);

    renumberMeasure(measureEl);

    const nowSounding = [...doc.getElementsByTagName("note")].filter((n) => !isRest(n));
    const newOrdinal = nowSounding.indexOf(mv);
    return newOrdinal >= 0 ? newOrdinal : null;
  }

  // Bar-scoped editing (#300), by 0-based measure index. Reads the DOM live: an
  // insert or delete invalidates the parse-time caches above.

  // <attributes>' children in schema order (the ones this profile writes), so the
  // document stays valid against the XSD the server checks on save.
  const ATTRIBUTE_ORDER = [
    "divisions",
    "key",
    "time",
    "staves",
    "part-symbol",
    "instruments",
    "clef",
    "staff-details",
    "transpose",
    "directive",
    "measure-style",
  ];

  function measureEls() {
    return [...doc.getElementsByTagName("measure")];
  }

  function measureCount() {
    return measureEls().length;
  }

  // The measure's own <time> / <key><fifths>, or null when it inherits.
  function ownTimeOf(measureEl) {
    const attrs = firstChildTag(measureEl, "attributes");
    const timeEl = attrs ? firstChildTag(attrs, "time") : null;
    if (!timeEl) return null;
    const beats = Number(tagText(timeEl, "beats"));
    const beatType = Number(tagText(timeEl, "beat-type"));
    return Number.isFinite(beats) && Number.isFinite(beatType) ? { beats, beatType } : null;
  }

  function ownFifthsOf(measureEl) {
    const attrs = firstChildTag(measureEl, "attributes");
    const keyEl = attrs ? firstChildTag(attrs, "key") : null;
    const f = keyEl ? Number(tagText(keyEl, "fifths")) : NaN;
    return Number.isFinite(f) ? f : null;
  }

  // The key and time in force at `index`. fifths defaults to 0 (Rule 13); time
  // stays null when no meter is written anywhere, rather than assuming 4/4.
  function inForceAt(index) {
    const els = measureEls();
    let fifths = 0;
    let time = null;
    for (let i = 0; i <= index && i < els.length; i++) {
      const f = ownFifthsOf(els[i]);
      if (f != null) fifths = f;
      const t = ownTimeOf(els[i]);
      if (t) time = t;
    }
    return { fifths, beats: time?.beats ?? null, beatType: time?.beatType ?? null };
  }

  // A measure's length in divisions (per quarter), or null when this document's
  // divisions can't express it exactly (7/16 under divisions=1).
  function divisionsForMeter(beats, beatType) {
    if (!Number.isInteger(beats) || beats < 1) return null;
    if (!Number.isInteger(beatType) || beatType < 1) return null;
    if (!Number.isFinite(divisions) || divisions <= 0) return null;
    const value = (divisions * 4 * beats) / beatType;
    return Number.isInteger(value) && value > 0 ? value : null;
  }

  // Each voice's sum in divisions (Rule 8), read live. Chord members and
  // <backup> add nothing; a <forward> counts, since inferred silence fills the bar.
  function measureVoiceSums(measureEl) {
    const sums = new Map();
    const add = (v, dur) => sums.set(v, (sums.get(v) ?? 0) + dur);
    for (const child of measureEl.children) {
      if (child.tagName === "note") {
        if (hasChord(child)) continue;
        add(voiceNumber(child) ?? 1, intDuration(child));
      } else if (child.tagName === "forward") {
        add(voiceNumber(child) ?? 1, intDuration(child));
      }
    }
    return sums;
  }

  // The longest voice; 0 for an empty measure.
  function measureDuration(measureEl) {
    let max = 0;
    for (const total of measureVoiceSums(measureEl).values()) if (total > max) max = total;
    return max;
  }

  // Voice numbers written in the measure, ascending, at least [1]: what an
  // inserted measure fills with rests (Rules 6, 8).
  function voicesWritten(measureEl) {
    const seen = new Set();
    for (const note of measureEl.getElementsByTagName("note")) {
      const v = voiceNumber(note);
      if (v != null && v > 0) seen.add(v);
    }
    if (seen.size === 0) seen.add(1);
    return [...seen].sort((a, b) => a - b);
  }

  /** The measure's key and time in force, whether it states them, and its Rule 8 sums; null outside. */
  function measureAt(index) {
    const els = measureEls();
    const el = els[index];
    if (!el) return null;
    const force = inForceAt(index);
    const num = Number(el.getAttribute("number"));
    const sums = [...measureVoiceSums(el).values()];
    return {
      index,
      number: Number.isFinite(num) ? num : null,
      count: els.length,
      fifths: force.fifths,
      beats: force.beats,
      beatType: force.beatType,
      ownKey: ownFifthsOf(el) != null,
      ownTime: ownTimeOf(el) != null,
      voices: voicesWritten(el).length,
      duration: sums.length ? Math.max(...sums) : 0,
    };
  }

  /** The measure index a `{ ordinal }` or `{ restOrdinal }` selection sits in, or -1. */
  function measureIndexOf(sel) {
    let el = null;
    if (sel?.ordinal != null) el = noteEls[sel.ordinal];
    else if (sel?.restOrdinal != null) el = restEls[sel.restOrdinal];
    const measureEl = el?.closest ? el.closest("measure") : null;
    if (!measureEl) return -1;
    return measureEls().indexOf(measureEl);
  }

  // Created as the first child: where the emitter writes it and the only place
  // the importer reads an opening key or meter from.
  function ensureAttributes(measureEl) {
    const existing = firstChildTag(measureEl, "attributes");
    if (existing) return existing;
    const attrs = doc.createElement("attributes");
    measureEl.insertBefore(attrs, measureEl.firstChild);
    return attrs;
  }

  // <staff-details>' child order. A bar may restate part of it (just
  // <staff-lines>), so it is merged into rather than replaced.
  const STAFF_DETAILS_ORDER = [
    "staff-type",
    "staff-lines",
    "line-detail",
    "staff-tuning",
    "capo",
    "staff-size",
  ];

  // The merge key for a child of <attributes> or <staff-details>: the tag, except
  // <staff-tuning> by its `line`, since a scordatura bar restates only some strings.
  function sameChildKey(el) {
    if (el.tagName === "staff-tuning") return `staff-tuning@${el.getAttribute("line") ?? ""}`;
    return el.tagName;
  }

  // Insert `el` into `parent` at its place in `order`; <staff-tuning> siblings
  // order by `line`, lowest string first as the profile writes them.
  function insertInOrder(parent, el, order) {
    const at = order.indexOf(el.tagName);
    const line = el.tagName === "staff-tuning" ? Number(el.getAttribute("line")) : null;
    let before = null;
    for (const child of parent.children) {
      const idx = order.indexOf(child.tagName);
      if (idx > at) {
        before = child;
        break;
      }
      if (idx === at && Number.isFinite(line)) {
        const theirs = Number(child.getAttribute("line"));
        if (Number.isFinite(theirs) && theirs > line) {
          before = child;
          break;
        }
      }
    }
    parent.insertBefore(el, before); // insertBefore MOVES an element already in the tree
  }

  // Move each child of `source` that `target` lacks into it in schema order,
  // recursing into <staff-details>. Present keys are read once, so repeats move as a set.
  function mergeMissingChildren(target, source, order) {
    const present = new Set([...target.children].map(sameChildKey));
    for (const child of [...source.children]) {
      if (!present.has(sameChildKey(child))) {
        insertInOrder(target, child, order);
        continue;
      }
      if (child.tagName === "staff-details") {
        const existing = firstChildTag(target, "staff-details");
        if (existing) mergeMissingChildren(existing, child, STAFF_DETAILS_ORDER);
      }
    }
  }

  // A repeat or volta (Rule 15) lives in a <barline> of the measure, so a
  // deletion would take it along.
  function repeatStructureIn(measureEl) {
    for (const barline of measureEl.getElementsByTagName("barline")) {
      if (barline.getElementsByTagName("repeat").length) return "repeat";
      if (barline.getElementsByTagName("ending").length) return "ending";
    }
    return null;
  }

  /** Why the measure can't be deleted, or null; a repeat or ending is refused, as it changes the form. */
  function deleteMeasureRefusal(index) {
    const els = measureEls();
    const measureEl = els[index];
    if (!measureEl) return "That bar is not in this document.";
    if (els.length <= 1) {
      return "This is the only bar in the transcription, so it can't be deleted.";
    }
    const mark = repeatStructureIn(measureEl);
    if (mark === "repeat") {
      return (
        `Bar ${measureEl.getAttribute("number") ?? index + 1} carries a repeat sign, and deleting it would ` +
        `leave the other half of that repeat pointing somewhere else. Remove the repeat first.`
      );
    }
    if (mark === "ending") {
      return (
        `Bar ${measureEl.getAttribute("number") ?? index + 1} carries a volta ending, and deleting it would ` +
        `leave the other endings of that set incomplete. Remove the ending first.`
      );
    }
    return null;
  }

  // Created in ATTRIBUTE_ORDER position when absent.
  function ensureAttributeChild(attrs, tag) {
    const existing = firstChildTag(attrs, tag);
    if (existing) return existing;
    const el = doc.createElement(tag);
    const at = ATTRIBUTE_ORDER.indexOf(tag);
    let before = null;
    for (const child of attrs.children) {
      const idx = ATTRIBUTE_ORDER.indexOf(child.tagName);
      if (idx > at) {
        before = child;
        break;
      }
    }
    attrs.insertBefore(el, before);
    return el;
  }

  function setTagText(parent, tag, value) {
    let el = firstChildTag(parent, tag);
    if (!el) {
      el = doc.createElement(tag);
      parent.appendChild(el);
    }
    el.textContent = String(value);
  }

  /** Set the key at the measure to `fifths` (-7..7); existing notes keep their spelling. */
  function setKey(index, fifths) {
    const measureEl = measureEls()[index];
    if (!measureEl) return false;
    if (!Number.isInteger(fifths) || fifths < -7 || fifths > 7) return false;
    const keyEl = ensureAttributeChild(ensureAttributes(measureEl), "key");
    setTagText(keyEl, "fifths", fifths);
    return true;
  }

  const BEAT_VALUE_NAMES = {
    1: "whole-note",
    2: "half-note",
    4: "quarter-note",
    8: "eighth-note",
    16: "16th-note",
    32: "32nd-note",
    64: "64th-note",
  };

  // `total` divisions in the meter's beats ("3.5 eighth-notes") for the refusal
  // text; exact even when a beat is a fraction of a division.
  function beatsOfMusic(total, expected, beats, beatType) {
    const unit = expected / beats; // > 0: expected and beats are both positive integers
    const name = BEAT_VALUE_NAMES[beatType] ?? `1/${beatType} note`;
    const count = total / unit;
    // Keep the half beat that is why the bar doesn't fit.
    const said = Number.isInteger(count) ? String(count) : String(Math.round(count * 100) / 100);
    return `${said} ${name}${count === 1 ? "" : "s"}`;
  }

  // Why a time change at `index` can't be written, or null. Content isn't re-barred,
  // so every bar that inherits the meter must already fill it (Rule 8).
  function timeChangeRefusal(index, beats, beatType) {
    const els = measureEls();
    const measureEl = els[index];
    if (!measureEl) return "That bar is not in this document.";
    if (!Number.isInteger(beats) || beats < 1 || beats > 32) {
      return "A time signature's top number is a whole number of beats, 1 to 32.";
    }
    if (!Number.isInteger(beatType) || ![1, 2, 4, 8, 16, 32, 64].includes(beatType)) {
      return "A time signature's bottom number is a note value: 1, 2, 4, 8, 16, 32 or 64.";
    }
    const expected = divisionsForMeter(beats, beatType);
    if (expected == null) {
      return `${beats}/${beatType} is not a whole number of this transcription's divisions (${divisions} per quarter note), so it cannot be written here.`;
    }
    for (let i = index; i < els.length; i++) {
      if (i > index && ownTimeOf(els[i])) break; // it states its own meter - untouched
      const el = els[i];
      const sums = measureVoiceSums(el);
      const num = el.getAttribute("number") ?? String(i + 1);
      for (const [voice, total] of sums) {
        if (total === expected) continue;
        const where = sums.size > 1 ? `Bar ${num}, voice ${voice},` : `Bar ${num}`;
        return (
          `${where} holds ${beatsOfMusic(total, expected, beats, beatType)} of music and ` +
          `${beats}/${beatType} holds ${beats}, ` +
          `so the time signature can't change here. Change the durations in that bar first.`
        );
      }
    }
    return null;
  }

  /** Set the time signature at the measure; refuses, untouched, where timeChangeRefusal objects. */
  function setTime(index, beats, beatType) {
    if (timeChangeRefusal(index, beats, beatType) != null) return false;
    const measureEl = measureEls()[index];
    if (!measureEl) return false;
    const timeEl = ensureAttributeChild(ensureAttributes(measureEl), "time");
    setTagText(timeEl, "beats", beats);
    setTagText(timeEl, "beat-type", beatType);
    return true;
  }

  // The first measure's number, or 1 when it has none.
  function firstMeasureNumber(els) {
    const n = Number(els[0]?.getAttribute("number"));
    return Number.isFinite(n) ? n : 1;
  }

  // Renumber measures consecutively from `start` (an excerpt from bar 40 stays at
  // 40, a pickup at 0); Rule 17 ids are re-derived only where the number moved.
  function renumberMeasures(start) {
    const els = measureEls();
    if (els.length === 0) return;
    els.forEach((el, i) => {
      const want = String(start + i);
      if (el.getAttribute("number") !== want) {
        el.setAttribute("number", want);
        renumberMeasure(el);
      }
    });
  }

  /** Insert a measure after `afterIndex`: a whole rest per voice, inheriting key and time (Rules 6, 8). */
  function insertMeasure(afterIndex) {
    const els = measureEls();
    const prev = els[afterIndex];
    if (!prev) return false;
    const startNumber = firstMeasureNumber(els);
    const force = inForceAt(afterIndex);
    // With no <time> anywhere, the preceding bar's length stands in.
    const metered = force.beats != null ? divisionsForMeter(force.beats, force.beatType) : null;
    const dur = metered ?? measureDuration(prev);
    if (!(dur > 0)) return false;

    const measureEl = doc.createElement("measure");
    // Placeholder; renumberMeasures gives the real one.
    measureEl.setAttribute("number", "0");
    const voices = voicesWritten(prev);
    voices.forEach((v, i) => {
      if (i > 0) {
        const backup = doc.createElement("backup");
        const bd = doc.createElement("duration");
        bd.textContent = String(dur);
        backup.appendChild(bd);
        measureEl.appendChild(backup);
      }
      measureEl.appendChild(makeRest(dur, v));
    });
    prev.parentNode.insertBefore(measureEl, prev.nextSibling);
    renumberMeasures(startNumber);
    return true;
  }

  // Remove the measure; its <attributes> move to the next one unless declared there,
  // since the opening bar holds the tuning (Rule 4). Refuses where deleteMeasureRefusal objects.
  function deleteMeasure(index) {
    if (deleteMeasureRefusal(index) != null) return false;
    const els = measureEls();
    const measureEl = els[index];
    if (!measureEl) return false;

    const startNumber = firstMeasureNumber(els);
    const attrs = firstChildTag(measureEl, "attributes");
    const next = els[index + 1];
    if (attrs && next) mergeMissingChildren(ensureAttributes(next), attrs, ATTRIBUTE_ORDER);
    measureEl.parentNode.removeChild(measureEl);
    // Deleting a pickup (numbered 0) leaves a whole first bar, numbered from 1.
    renumberMeasures(index === 0 && startNumber === 0 ? 1 : startNumber);
    return true;
  }

  function text() {
    const body = new XMLSerializer().serializeToString(root);
    // DOMParser drops the XML declaration; an exported file should have it.
    return `<?xml version="1.0" encoding="UTF-8"?>\n${body}`;
  }

  return {
    stringCount,
    divisions,
    fifths: documentFifths,
    soundingNotes,
    noteAt,
    count: () => noteEls.length,
    stepNote,
    stepMeasure,
    // #251.
    stepContiguous,
    // #238.
    restCount,
    restAt,
    stepAny,
    restToNote,
    setFret,
    setString,
    setAccidental,
    cycleSpelling,
    setDurationType,
    setDots,
    setTie,
    deleteNote,
    moveToVoice,
    // Bar-scoped editing (#300), by measure index.
    measureCount,
    measureAt,
    measureIndexOf,
    timeChangeRefusal,
    deleteMeasureRefusal,
    setKey,
    setTime,
    insertMeasure,
    deleteMeasure,
    text,
  };
}
