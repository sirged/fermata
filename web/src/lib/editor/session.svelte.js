// The note editor's session (#10) over one score view; NoteEditPanel.svelte draws it.
// Call while a component initialises. The view's inputs are getters, as a save rebuilds it.
import { untrack } from "svelte";
import { guardLeaving } from "../leave-guard.js";
import { createDocument } from "./document.js";

export const UNSAVED_LEAVE_MESSAGE = "Your note edits aren't saved. Leave and lose them?";

export function createNoteSession({
  seam, // render/editor-seam.js, or null
  barBoxes,
  surfaceRect,
  scroller: getScroller, // where the marks are drawn
  text: editText,
  format: editTextFormat,
  editable,
  save: getSave,
  reload: getReload,
  within = () => true, // whether the arrows may enter measure `index`
  onEnter,
  onLoadError,
  onModeChange,
  onUnsavedChange,
  onSaved = () => {},
  guardTabs = false, // also guard a move to another tab of the piece
}) {
  // `doc` (editor/document.js) is mutated in place and isn't reactive: what the
  // panel shows is copied into the $state below on each selection.
  let editMode = $state(false);
  let doc = null;
  let editStringCount = $state(6);
  let selectedOrdinal = $state(null);
  // A selected rest (#238), exclusive with selectedOrdinal. Renderer ordinals skip
  // rests, so it sets no overlay.
  let selectedRest = $state(null);
  // The far end of a multi-note selection (#251), or null; selectedOrdinal is the
  // anchor that per-note operations act on.
  let selExtent = $state(null);
  // The string offered for a rest-to-note conversion (#238): lastEditString, or
  // the rest's voice's default.
  let selRestString = $state(null);
  // The string of the last fret/string edit this session, or null. Not reactive:
  // it only seeds selRestString.
  let lastEditString = null;
  let selFret = $state(null);
  let selString = $state(null);
  let selType = $state(null);
  // #183.
  let selDots = $state(0);
  let selTieStart = $state(false);
  let selTieStop = $state(false);
  let selMidi = $state(null);
  // The selected note's spelling (#185); the sounding pitch is selMidi.
  let selStep = $state(null);
  let selAlter = $state(null);
  let selAccidental = $state(null);
  let selNoteId = $state(null);
  // Voice, onset (in divisions) and move targets (#182). selRenderVoice is the
  // renderer's read of the voice, for the divergence check.
  let selVoice = $state(null);
  let selOnset = $state(null);
  let selRenderVoice = $state(null);
  let selVoiceOptions = $state([]);
  // The selection's bar (#300), doc.measureAt's shape, or null. State because
  // `doc` isn't reactive; refreshed wherever the selection or document changes.
  let selBar = $state(null);
  // Whether the renderer's read of the selected note matches the document's;
  // false means the positional map, string mirror or pitch recompute is wrong.
  let divergenceOk = $state(true);
  let editError = $state("");
  // A refused edit's message, shown beside the actions with the fields left in
  // place. editError is a load failure that replaces the panel.
  let editWarn = $state("");
  let dirty = $state(false);
  let saving = $state(false);
  let saveError = $state("");
  // A save the server refused because the stored edit isn't the one this session
  // started from (#267), with what is stored now; null when none.
  let saveConflict = $state(null);
  // "" when neither conflict action is in flight.
  let resolvingConflict = $state("");
  let undoStack = $state([]);
  let redoStack = $state([]);
  let leavePrompt = $state(false);
  // One mark per selected note-head (#251), from the renderer's headRect.
  let overlays = $state([]);
  // The selected ordinals, ascending, refreshed by updateOverlay (#251). State,
  // since rangeOrdinals() reads the non-reactive `doc`.
  let selRange = $state([]);

  // Two-digit fret entry (#186): a second digit on the same note within
  // TWO_DIGIT_MS extends the first ("1", "2" = 12). Null between entries.
  const TWO_DIGIT_MS = 600;
  let fretEntry = null;

  function canEditNotes() {
    return editable() && editTextFormat() === "musicxml" && editText() != null;
  }

  // The document as last saved or loaded, in the model's serialization, so an
  // undo back to it leaves nothing unsaved.
  let savedText = null;
  function unsaved(text) {
    return text !== savedText;
  }

  function initEditDoc(text) {
    editError = "";
    const source = text ?? editText();
    try {
      doc = createDocument(source);
      editStringCount = doc.stringCount;
      savedText = doc.text();
      return true;
    } catch (e) {
      doc = null;
      editError = String(e?.message ?? e);
      return false;
    }
  }

  function clearSelection() {
    selectedOrdinal = null;
    selExtent = null;
    selectedRest = null;
    selRestString = null;
    selFret = selString = selType = selMidi = selNoteId = null;
    selStep = selAlter = selAccidental = null;
    selDots = 0;
    selTieStart = selTieStop = false;
    selVoice = selOnset = selRenderVoice = null;
    selVoiceOptions = [];
    divergenceOk = true;
    overlays = [];
    selRange = [];
    selBar = null;
    editWarn = "";
    // A digit on a new note must never extend the last note's fret.
    fretEntry = null;
  }

  // Called from every path that changes the selection or rebuilds the document,
  // so the bar controls never describe a bar the selection has left.
  function refreshBar() {
    if (!doc) {
      selBar = null;
      return;
    }
    const sel =
      selectedOrdinal != null
        ? { ordinal: selectedOrdinal }
        : selectedRest != null
          ? { restOrdinal: selectedRest.restOrdinal }
          : null;
    const index = sel ? doc.measureIndexOf(sel) : -1;
    selBar = index >= 0 ? doc.measureAt(index) : null;
  }

  function enterEdit() {
    if (!canEditNotes()) return;
    if (!initEditDoc()) return;
    onEnter();
    undoStack = [];
    redoStack = [];
    dirty = false;
    saveError = "";
    saveConflict = null;
    clearSelection();
    editMode = true;
    // The $effect below applies the notation and doc, also after a rebuild.
  }

  function exitEdit() {
    editMode = false;
    leavePrompt = false;
    clearSelection();
    doc = null;
    editError = "";
    seam()?.setNotationShown(false);
    releaseHooks();
  }

  // Two sessions can be on a page (the proof desk's and the staff's behind it),
  // so each takes down only its own test hooks.
  let ownHooks = null;
  function releaseHooks() {
    if (typeof window === "undefined" || !ownHooks) return;
    if (window.__scoreEditor === ownHooks.editor) window.__scoreEditor = null;
    if (window.__scoreEditorHarness === ownHooks.harness) window.__scoreEditorHarness = null;
    ownHooks = null;
  }
  $effect(() => () => untrack(releaseHooks));

  // Asks first when there are unsaved edits: ending the session drops the working
  // document while the staff would go on drawing it.
  function requestExitEdit() {
    if (!dirty) exitEdit();
    else leavePrompt = true;
  }

  async function saveAndExitEdit() {
    leavePrompt = false;
    await saveEdits();
    if (!dirty) exitEdit();
  }

  async function discardAndExitEdit() {
    const saved = editText();
    exitEdit();
    dirty = false;
    if (saved == null || !seam()) return;
    try {
      await seam().reload(saved);
    } catch (e) {
      onLoadError(String(e?.message ?? e));
    }
  }

  $effect(() => {
    onModeChange(editMode);
  });
  $effect(() => () => untrack(() => onModeChange(false)));
  $effect(() => {
    onUnsavedChange(editMode && dirty);
  });
  $effect(() => () => untrack(() => onUnsavedChange(false)));


  // App.svelte's router reads guardLeaving.
  $effect(() => {
    if (!(editMode && dirty)) return;
    const release = guardLeaving(UNSAVED_LEAVE_MESSAGE, { tabs: guardTabs });
    const onBeforeUnload = (e) => {
      e.preventDefault();
      e.returnValue = "";
    };
    window.addEventListener("beforeunload", onBeforeUnload);
    return () => {
      release();
      window.removeEventListener("beforeunload", onBeforeUnload);
    };
  });

  // Hit-tests the renderer's note-head bounds, which cover sounding notes only;
  // a rest is reached with the arrows.
  function selectAt(clientX, clientY) {
    if (!editMode || !seam() || !doc) return;
    const ord = seam().hitTest(clientX, clientY);
    if (ord == null) return;
    editWarn = "";
    fretEntry = null;
    selectedRest = null;
    // A click starts a fresh single selection (#251).
    selExtent = null;
    selectedOrdinal = ord;
    refreshSelection();
  }

  // The string offered when a rest becomes a note (#238): the last one fretted
  // this session, else voice n -> string n, wrapping past the string count.
  function defaultStringForVoice(voice) {
    if (lastEditString != null) return lastEditString;
    const count = editStringCount || 1;
    const v = Number.isInteger(voice) && voice > 0 ? voice : 1;
    return ((v - 1) % count) + 1;
  }

  function selectRest(restOrdinal) {
    if (!doc) return;
    const d = doc.restAt(restOrdinal);
    if (!d) {
      clearSelection();
      return;
    }
    selectedOrdinal = null;
    // A rest has no ordinal, so selecting one collapses the range (#251).
    selExtent = null;
    selFret = selString = selType = selMidi = selNoteId = null;
    selStep = selAlter = selAccidental = null;
    selDots = d.dots ?? 0;
    selTieStart = selTieStop = false;
    selVoice = d.voice;
    selOnset = d.onset;
    selRenderVoice = null;
    selVoiceOptions = [];
    // Nothing to cross-check for a rest; true so it never reads as out of sync.
    divergenceOk = true;
    overlays = [];
    selRange = [];
    editWarn = "";
    fretEntry = null;
    selRestString = defaultStringForVoice(d.voice);
    selectedRest = d;
    refreshBar();
  }

  // The lowest index below `n` whose measure index is `index`, or null. Measure
  // indexes never fall in document order, so a binary search finds it.
  function firstInMeasure(index, n, measureOf) {
    let lo = 0;
    let hi = n;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (measureOf(mid) < index) lo = mid + 1;
      else hi = mid;
    }
    return lo < n && measureOf(lo) === index ? lo : null;
  }

  // Bring bar `bar` (from 1) into view in every scrolling ancestor (the staff's,
  // and ScoreCompare's pane) by scrolling to a box laid over it for a moment.
  function scrollToBar(bar) {
    const scroller = getScroller();
    if (!seam() || !scroller) return;
    const b = barBoxes().find((x) => x.bar === bar);
    const surface = surfaceRect();
    if (!b || !surface) return;
    const sr = scroller.getBoundingClientRect();
    const box = document.createElement("div");
    box.style.cssText =
      "position:absolute;pointer-events:none;visibility:hidden;" +
      `left:${surface.left - sr.left + scroller.scrollLeft + b.real.x}px;` +
      `top:${surface.top - sr.top + scroller.scrollTop + b.real.y}px;` +
      `width:${b.real.width}px;height:${b.real.height}px;`;
    scroller.appendChild(box);
    box.scrollIntoView({ block: "center", inline: "nearest" });
    box.remove();
  }

  // Select bar `bar`'s (from 1) first note, or its first rest if nothing sounds:
  // the selection half of TabViewer's fixBar. False with no session.
  function selectBar(bar) {
    if (!editMode || !doc) return false;
    const index = bar - 1;
    const ordinal = firstInMeasure(index, doc.count(), (i) => doc.measureIndexOf({ ordinal: i }));
    if (ordinal != null) {
      editWarn = "";
      fretEntry = null;
      selExtent = null;
      selectedRest = null;
      selectedOrdinal = ordinal;
      refreshSelection();
    } else {
      const rest = firstInMeasure(index, doc.restCount(), (i) => doc.measureIndexOf({ restOrdinal: i }));
      if (rest != null) selectRest(rest);
    }
    return true;
  }

  // The multi-note selection (#251): an anchor plus an optional extent.

  // Ascending; [anchor] when not extended. Clamped, so a shortened document never
  // yields a missing ordinal.
  function rangeOrdinals() {
    if (selectedOrdinal == null) return [];
    const count = doc ? doc.count() : 0;
    const other = selExtent ?? selectedOrdinal;
    const lo = Math.min(selectedOrdinal, other);
    const hi = Math.min(Math.max(selectedOrdinal, other), count - 1);
    const out = [];
    for (let i = Math.max(0, lo); i <= hi; i++) out.push(i);
    return out;
  }

  // Extend the moving end one note along stepContiguous. The other direction
  // walks back past the anchor, as a text selection does.
  function extendSelection(direction) {
    if (selectedOrdinal == null || !doc) return;
    fretEntry = null;
    const from = selExtent ?? selectedOrdinal;
    const next = doc.stepContiguous(from, direction);
    if (next == null || !within(doc.measureIndexOf({ ordinal: next }))) return; // the run ends; the selection stands
    editWarn = "";
    selExtent = next === selectedOrdinal ? null : next;
    updateOverlay();
  }

  // Back to the anchor alone (Escape, any plain arrow).
  function collapseSelection() {
    if (selExtent == null) return false;
    selExtent = null;
    editWarn = "";
    updateOverlay();
    return true;
  }

  function refreshSelection() {
    if (selectedOrdinal == null || !doc || !seam()) return;
    selectedRest = null;
    const d = doc.noteAt(selectedOrdinal);
    if (!d) {
      clearSelection();
      return;
    }
    // #251: a range delete may have shortened the document.
    if (selExtent != null && (selExtent < 0 || selExtent >= doc.count())) {
      selExtent = doc.count() > 0 ? Math.min(Math.max(selExtent, 0), doc.count() - 1) : null;
      if (selExtent === selectedOrdinal) selExtent = null;
    }
    if (d.string != null) lastEditString = d.string;
    const v = seam().viewInfo(selectedOrdinal);
    selFret = d.fret;
    selString = d.string;
    selType = d.type;
    selDots = d.dots ?? 0;
    selTieStart = !!d.tieStart;
    selTieStop = !!d.tieStop;
    selNoteId = d.id;
    selMidi = v?.midi ?? d.midi;
    selStep = d.step;
    selAlter = d.alter;
    selAccidental = d.accidental;
    selVoice = d.voice;
    selOnset = d.onset;
    selRenderVoice = v?.voice ?? null;
    // Move targets (#182): consecutive from 1 (Rule 6), the measure's voices plus
    // one, at least [1, 2], capped at 4.
    const upto = Math.min(4, Math.max(2, (d.measureVoices ?? 1) + 1));
    selVoiceOptions = Array.from({ length: upto }, (_, i) => i + 1);
    // Only when the renderer reports a voice, so a missing one never fails it.
    divergenceOk =
      !!v &&
      v.mxString === d.string &&
      v.fret === d.fret &&
      v.midi === d.midi &&
      (v.voice == null || v.voice === d.voice);
    refreshBar();
    updateOverlay();
  }

  // A mark over every selected note-head (#251); a head with no bounds is skipped.
  function updateOverlay() {
    selRange = rangeOrdinals();
    const scroller = getScroller();
    if (selectedOrdinal == null || !seam() || !scroller) {
      overlays = [];
      return;
    }
    // The overlay sits in the scroller's scroll space, so it follows scrolling with
    // no listener. headRect is in client space.
    const sr = scroller.getBoundingClientRect();
    const marks = [];
    for (const ord of selRange) {
      const r = seam().headRect(ord);
      if (!r) continue;
      marks.push({
        ordinal: ord,
        anchor: ord === selectedOrdinal,
        left: r.left - sr.left + scroller.scrollLeft,
        top: r.top - sr.top + scroller.scrollTop,
        width: r.width,
        height: r.height,
      });
    }
    overlays = marks;
  }

  // The fuzz guard's check (#189): every drawn note, and the live model, against a
  // re-import of doc.text(). Returns { ok, docCount, renderCount, divergences }.
  function auditAllNotes() {
    if (!doc || !seam()) return { ok: false, docCount: 0, renderCount: 0, divergences: [{ field: "no-document" }] };
    let redoc;
    try {
      redoc = createDocument(doc.text());
    } catch (e) {
      return { ok: false, docCount: 0, renderCount: 0, divergences: [{ field: "reimport-failed", detail: String(e?.message ?? e) }] };
    }
    const docCount = redoc.count();
    const renderCount = seam().noteCount();
    const divergences = [];
    if (docCount !== renderCount) divergences.push({ field: "count", doc: docCount, render: renderCount });
    const n = Math.min(docCount, renderCount);
    for (let i = 0; i < n; i++) {
      const d = redoc.noteAt(i);
      const v = seam().viewInfo(i);
      if (!v) {
        divergences.push({ ordinal: i, field: "no-render-view", id: d?.id ?? null });
        continue;
      }
      if (v.midi !== d.midi) divergences.push({ ordinal: i, field: "midi", id: d.id, doc: d.midi, render: v.midi });
      if (v.mxString !== d.string)
        divergences.push({ ordinal: i, field: "string", id: d.id, doc: d.string, render: v.mxString });
      if (v.fret !== d.fret) divergences.push({ ordinal: i, field: "fret", id: d.id, doc: d.fret, render: v.fret });
      if (v.voice != null && v.voice !== d.voice)
        divergences.push({ ordinal: i, field: "voice", id: d.id, doc: d.voice, render: v.voice });
    }
    // The seam doesn't expose onset, duration or ties, so the round-trip checks them.
    const live = doc.soundingNotes();
    const round = redoc.soundingNotes();
    if (live.length !== round.length) {
      divergences.push({ field: "roundtrip-count", live: live.length, round: round.length });
    } else {
      const fields = ["id", "midi", "step", "alter", "string", "fret", "voice", "onset", "type", "dots", "tieStart", "tieStop"];
      for (let i = 0; i < live.length; i++) {
        for (const f of fields) {
          if (live[i][f] !== round[i][f])
            divergences.push({ ordinal: i, field: `roundtrip-${f}`, id: live[i].id, live: live[i][f], round: round[i][f] });
        }
      }
    }
    return { ok: divergences.length === 0, docCount, renderCount, divergences };
  }

  // History, dirty flag and selection, taken just before an edit commits so a
  // failed redraw can put them back.
  function editState() {
    return {
      undo: undoStack,
      redo: redoStack,
      dirty,
      ordinal: selectedOrdinal,
      extent: selExtent,
      rest: selectedRest,
    };
  }

  // Redraw the staff from `text`; resolves true once drawn. On failure the document
  // and staff return to `before`, the rest to `saved`, and the reason is shown.
  async function redraw(text, before, saved) {
    try {
      await seam().reload(text);
      return true;
    } catch (e) {
      const reason = String(e?.message ?? e);
      // Or a quick second digit would extend a fret that is no longer there.
      fretEntry = null;
      undoStack = saved.undo;
      redoStack = saved.redo;
      dirty = saved.dirty;
      selectedOrdinal = saved.ordinal;
      selExtent = saved.extent;
      selectedRest = saved.rest;
      doc = createDocument(before);
      editStringCount = doc.stringCount;
      let restored = true;
      try {
        await seam().reload(before);
      } catch {
        restored = false;
      }
      reselectAfterRebuild();
      // After the reselection, which clears any warning.
      editWarn = restored
        ? `The staff couldn't be drawn with that change (${reason}), so it wasn't applied.`
        : `The staff couldn't be drawn (${reason}).`;
      return false;
    }
  }

  // `opts.structural` (#300): the edit changes measures or key, so the model is
  // rebuilt from the new text and the selection re-resolved.
  async function applyEdit(mutate, refusal, opts) {
    const structural = opts?.structural === true;
    if (!doc || !seam()) return;
    // A bar-scoped edit also runs from a selected rest: an empty bar has no note.
    if (selectedOrdinal == null && !(structural && selectedRest != null)) return;
    const before = doc.text();
    // Refused by the document (Rule 11, a string out of range): say so rather than
    // do nothing.
    if (!mutate()) {
      editWarn = refusal || "That change can't be applied to this note.";
      return;
    }
    editWarn = "";
    const after = doc.text();
    if (after === before) return;
    // Rebuild before committing (#300): mutate() already changed the DOM, so a throw
    // here is undone by re-parsing the pre-edit text.
    let rebuilt = null;
    if (structural) {
      try {
        rebuilt = createDocument(after);
      } catch (e) {
        doc = createDocument(before);
        // Reselect first: a rest reselection clears editWarn.
        reselectAfterRebuild();
        editWarn = `That change would leave a transcription the editor can't open (${String(e?.message ?? e)}), so it wasn't applied.`;
        return;
      }
    }
    const saved = editState();
    undoStack = [...undoStack, before];
    redoStack = [];
    dirty = unsaved(after);
    if (rebuilt) {
      doc = rebuilt;
      editStringCount = doc.stringCount;
    }
    if (!(await redraw(after, before, saved))) return;
    if (structural) {
      // A structural edit renumbers ordinals, so it collapses a range (#300, #251).
      // Not in reselectAfterRebuild: undo restores the document the range was made in.
      selExtent = null;
      reselectAfterRebuild();
    } else refreshSelection();
  }

  // Restore the selection after a rebuild: the same address, else the nearest,
  // else none. A range is left alone (see applyEdit).
  function reselectAfterRebuild() {
    if (!doc || !seam()) return;
    if (selectedRest != null) {
      const count = doc.restCount();
      if (count === 0) {
        clearSelection();
        return;
      }
      selectRest(Math.min(selectedRest.restOrdinal, count - 1));
      return;
    }
    if (selectedOrdinal == null) return;
    const count = doc.count();
    if (count === 0) {
      clearSelection();
      return;
    }
    if (selectedOrdinal >= count) selectedOrdinal = count - 1;
    if (selExtent === selectedOrdinal) selExtent = null;
    if (doc.noteAt(selectedOrdinal)) refreshSelection();
    else clearSelection();
  }

  // Apply `mutate(ordinal)` to each note of the range as one undo entry (#251),
  // all or nothing: one refusal re-parses the pre-gesture text.
  async function applyRange(mutate, refusal) {
    if (selectedOrdinal == null || !doc || !seam()) return;
    const ords = rangeOrdinals();
    if (ords.length === 0) return;
    fretEntry = null;
    const before = doc.text();
    let changed = 0;
    let skipped = 0;
    for (const ord of [...ords].sort((a, b) => b - a)) {
      if (mutate(ord)) changed += 1;
      else skipped += 1;
    }
    if (skipped > 0) {
      // Nothing pushed to undo; `dirty` stays as it was.
      doc = createDocument(before);
      editStringCount = doc.stringCount;
      editWarn = `${refusal} Nothing in the selection of ${ords.length} notes was changed.`;
      return;
    }
    const after = doc.text();
    if (changed === 0 || after === before) {
      editWarn = refusal;
      return;
    }
    editWarn = "";
    const saved = editState();
    undoStack = [...undoStack, before];
    redoStack = [];
    dirty = unsaved(after);
    // A range delete moves every later ordinal, so rebuild from the text.
    doc = createDocument(after);
    editStringCount = doc.stringCount;
    if (!(await redraw(after, before, saved))) return;
    if (doc.count() === 0) {
      clearSelection();
      return;
    }
    if (selectedOrdinal >= doc.count()) selectedOrdinal = doc.count() - 1;
    if (selExtent != null && selExtent >= doc.count()) selExtent = doc.count() - 1;
    if (selExtent === selectedOrdinal) selExtent = null;
    if (doc.noteAt(selectedOrdinal)) refreshSelection();
    else clearSelection();
  }

  // With one note selected, every control takes its single-note path.
  function isRange() {
    return selectedOrdinal != null && selExtent != null && selExtent !== selectedOrdinal;
  }

  function changeFret(value) {
    const v = Number(value);
    if (!Number.isInteger(v) || v < 0) {
      editWarn = "A fret is a whole number, zero or more.";
      return;
    }
    return applyEdit(
      () => doc.setFret(selectedOrdinal, v),
      "That fret would put the note outside the pitch range MusicXML can write (octaves 0–9).",
    );
  }

  function changeString(value) {
    const v = Number(value);
    if (!Number.isInteger(v)) return;
    const refusal = "That string would put the note outside the pitch range MusicXML can write (octaves 0–9).";
    if (isRange()) return applyRange((ord) => doc.setString(ord, v), refusal);
    return applyEdit(() => doc.setString(selectedOrdinal, v), refusal);
  }

  function changeDuration(type) {
    const refusal = "That duration can't be written for this note.";
    if (isRange()) return applyRange((ord) => doc.setDurationType(ord, type), refusal);
    return applyEdit(() => doc.setDurationType(selectedOrdinal, type), refusal);
  }

  // #183. Ordinal unchanged, so through applyEdit; setDots refuses a value that
  // isn't a whole number of divisions, or a tuplet member.
  function changeDots(value) {
    const v = Number(value);
    if (!Number.isInteger(v) || v < 0 || v > 2) return;
    const refusal = "That dotted value can't be written for this note.";
    if (isRange()) return applyRange((ord) => doc.setDots(ord, v), refusal);
    return applyEdit(() => doc.setDots(selectedOrdinal, v), refusal);
  }

  // #183. Both notes change but neither is added or removed, so applyEdit is
  // enough; setTie refuses a different position or a gap.
  function toggleTie() {
    return applyEdit(
      () => doc.setTie(selectedOrdinal, !selTieStart),
      "A tie needs the next note to be the same pitch and directly follow this one.",
    );
  }

  // #185. Same sounding pitch; setAccidental refuses a spelling that doesn't exist
  // or leaves the octave range.
  function changeAccidental(value) {
    const v = Number(value);
    if (!Number.isInteger(v)) return;
    const refusal = "That accidental can't spell this note (its pitch has no such spelling in a writable octave).";
    if (isRange()) return applyRange((ord) => doc.setAccidental(ord, v), refusal);
    return applyEdit(() => doc.setAccidental(selectedOrdinal, v), refusal);
  }

  // #185. Refused only when the pitch has one spelling.
  function cycleEnharmonic(direction) {
    const refusal = "This note has no other enharmonic spelling to cycle to.";
    if (isRange()) return applyRange((ord) => doc.cycleSpelling(ord, direction), refusal);
    return applyEdit(() => doc.cycleSpelling(selectedOrdinal, direction), refusal);
  }

  // #182. Structural: the moved note's ordinal changes, so the model is rebuilt
  // and the note reselected at the ordinal moveToVoice returns. Its onset is kept.
  async function changeVoice(value) {
    const v = Number(value);
    if (!Number.isInteger(v) || v < 1) return;
    if (selectedOrdinal == null || !doc || !seam()) return;
    if (v === selVoice) return; // choosing the note's own voice is a no-op
    fretEntry = null;
    // The move renumbers later ordinals, so a range collapses to the moved note (#251).
    selExtent = null;
    const before = doc.text();
    const newOrdinal = doc.moveToVoice(selectedOrdinal, v);
    if (newOrdinal == null) {
      editWarn = "That note can't be moved to that voice.";
      return;
    }
    const after = doc.text();
    if (after === before) return;
    editWarn = "";
    const saved = editState();
    undoStack = [...undoStack, before];
    redoStack = [];
    dirty = unsaved(after);
    doc = createDocument(after);
    editStringCount = doc.stringCount;
    selectedOrdinal = newOrdinal;
    if (!(await redraw(after, before, saved))) return;
    if (doc.noteAt(selectedOrdinal)) refreshSelection();
    else clearSelection();
  }

  // Bar-scoped edits (#300) on selBar, the bar of the selected note or rest.

  const KEY_REFUSAL = "A key signature is between 7 flats and 7 sharps.";

  function changeKey(value) {
    const v = Number(value);
    if (selBar == null || !Number.isInteger(v)) return;
    return applyEdit(() => doc.setKey(selBar.index, v), KEY_REFUSAL, { structural: true });
  }

  // One "beats/beat-type" value, checked whole: changing the numbers one at a time
  // would refuse 4/4 to 2/2 on the way.
  async function changeTime(value, el) {
    if (selBar == null || !doc) return;
    const [beats, beatType] = String(value).split("/");
    const b = Number(beats);
    const t = Number(beatType);
    if (Number.isInteger(b) && Number.isInteger(t)) {
      const refusal = doc.timeChangeRefusal(selBar.index, b, t);
      await applyEdit(
        () => doc.setTime(selBar.index, b, t),
        refusal ?? "That time signature can't be written at this bar.",
        { structural: true },
      );
    } else {
      editWarn = "A time signature is two whole numbers.";
    }
    // A refused change leaves the <select> on the refused meter, and selBar didn't
    // change, so nothing re-applies the binding: reset it from the document.
    if (el) el.value = selBar?.beats != null ? `${selBar.beats}/${selBar.beatType}` : "";
  }

  function insertBarAfter() {
    if (selBar == null) return;
    return applyEdit(
      () => doc.insertMeasure(selBar.index),
      // Refused only when there is no meter anywhere and the bar has no music to
      // measure.
      "This bar has no length to copy - it carries no music, and the transcription declares no time signature - so an empty bar can't be built to match it.",
      { structural: true },
    );
  }

  function deleteBar() {
    if (selBar == null || !doc) return;
    const refusal = doc.deleteMeasureRefusal(selBar.index);
    return applyEdit(
      () => doc.deleteMeasure(selBar.index),
      refusal ?? "That bar can't be deleted.",
      { structural: true },
    );
  }

  // The keyboard core loop (#186), claimed only while something is selected.

  // Move note-to-note ("note", rests are stops, #238) or bar-to-bar ("measure",
  // sounding notes only, so nothing from a rest).
  function moveSelection(kind, direction) {
    if ((selectedOrdinal == null && selectedRest == null) || !doc) return;
    fretEntry = null;
    // A plain arrow collapses a range (#251), then steps from the anchor.
    selExtent = null;
    if (kind === "measure") {
      if (selectedOrdinal == null) return;
      const target = doc.stepMeasure(selectedOrdinal, direction);
      if (target == null || target === selectedOrdinal || !within(doc.measureIndexOf({ ordinal: target }))) return;
      editWarn = "";
      selectedOrdinal = target;
      refreshSelection();
      return;
    }
    const sel = selectedRest != null ? { restOrdinal: selectedRest.restOrdinal } : { ordinal: selectedOrdinal };
    const target = doc.stepAny(sel, direction);
    if (!target || !within(doc.measureIndexOf(target))) return;
    editWarn = "";
    if (target.ordinal != null) {
      selectedOrdinal = target.ordinal;
      refreshSelection();
    } else {
      selectRest(target.restOrdinal);
    }
  }

  // A second digit within TWO_DIGIT_MS extends the fret; an out-of-range result
  // (Rule 11) leaves the first. On a rest the digit makes a note (#238).
  const FRET_REFUSAL = "That fret would put the note outside the pitch range MusicXML can write (octaves 0–9).";
  function typeFretDigit(d) {
    if (selectedRest != null) {
      convertRestDigit(d);
      return;
    }
    if (selectedOrdinal == null || !doc) return;
    const now = typeof performance !== "undefined" ? performance.now() : Date.now();
    const extend = fretEntry && fretEntry.ordinal === selectedOrdinal && now - fretEntry.at <= TWO_DIGIT_MS;
    if (extend) {
      const combined = fretEntry.value * 10 + d;
      // No three-digit frets: a third digit starts again.
      fretEntry = null;
      applyEdit(() => doc.setFret(selectedOrdinal, combined), FRET_REFUSAL);
    } else {
      fretEntry = { ordinal: selectedOrdinal, value: d, at: now };
      applyEdit(() => doc.setFret(selectedOrdinal, d), FRET_REFUSAL);
    }
  }

  // Turn a rest into a note (#238) and select it; returns the new ordinal, or null
  // when refused (the rest stays selected).
  const REST_TO_NOTE_REFUSAL = "That fret can't be written as a note on this string (octaves 0–9).";
  async function applyRestToNote(restOrdinal, string, fret) {
    if (!doc || !seam()) return null;
    const before = doc.text();
    const newOrdinal = doc.restToNote(restOrdinal, string, fret);
    if (newOrdinal == null) {
      // After selectRest, which clears editWarn.
      selectRest(restOrdinal);
      editWarn = REST_TO_NOTE_REFUSAL;
      return null;
    }
    editWarn = "";
    const after = doc.text();
    const saved = editState();
    undoStack = [...undoStack, before];
    redoStack = [];
    dirty = unsaved(after);
    lastEditString = string;
    doc = createDocument(after);
    editStringCount = doc.stringCount;
    selectedRest = null;
    selRestString = null;
    selExtent = null;
    selectedOrdinal = newOrdinal;
    // So a quick second digit extends it, as on a note.
    fretEntry = { ordinal: newOrdinal, value: fret, at: typeof performance !== "undefined" ? performance.now() : Date.now() };
    if (!(await redraw(after, before, saved))) return null;
    if (doc.noteAt(selectedOrdinal)) refreshSelection();
    else clearSelection();
    return newOrdinal;
  }

  async function convertRestDigit(d) {
    if (!selectedRest) return;
    const string = selRestString ?? defaultStringForVoice(selectedRest.voice);
    await applyRestToNote(selectedRest.restOrdinal, string, d);
  }

  // #238. Nothing is written until a digit is typed.
  function changeRestString(value) {
    const v = Number(value);
    if (!Number.isInteger(v)) return;
    selRestString = v;
  }

  // Backspace or Delete. Later ordinals shift, so the note that slides into the
  // slot stays selected.
  async function deleteSelected() {
    if (selectedOrdinal == null || !doc || !seam()) return;
    // One undo entry for the whole range (see applyRange).
    if (isRange()) {
      await applyRange((ord) => doc.deleteNote(ord), "Those notes can't be deleted.");
      return;
    }
    fretEntry = null;
    const before = doc.text();
    if (!doc.deleteNote(selectedOrdinal)) {
      editWarn = "That note can't be deleted.";
      return;
    }
    const after = doc.text();
    if (after === before) return;
    editWarn = "";
    const saved = editState();
    undoStack = [...undoStack, before];
    redoStack = [];
    dirty = unsaved(after);
    doc = createDocument(after);
    editStringCount = doc.stringCount;
    if (!(await redraw(after, before, saved))) return;
    if (doc.noteAt(selectedOrdinal)) refreshSelection();
    else clearSelection();
  }

  async function restore(text, before, saved) {
    // Can't throw: applyEdit refuses any edit whose text doesn't parse.
    doc = createDocument(text);
    editStringCount = doc.stringCount;
    dirty = unsaved(text);
    if (!(await redraw(text, before, saved))) return;
    // A snapshot can hold a different number of bars (#300), so the address may
    // have moved.
    reselectAfterRebuild();
  }

  async function undo() {
    if (!undoStack.length || !doc || !seam()) return;
    const saved = editState();
    const current = doc.text();
    const prev = undoStack[undoStack.length - 1];
    undoStack = undoStack.slice(0, -1);
    redoStack = [...redoStack, current];
    await restore(prev, current, saved);
  }

  async function redo() {
    if (!redoStack.length || !doc || !seam()) return;
    const saved = editState();
    const current = doc.text();
    const next = redoStack[redoStack.length - 1];
    redoStack = redoStack.slice(0, -1);
    undoStack = [...undoStack, current];
    await restore(next, current, saved);
  }

  async function saveEdits() {
    await runSave((text) => getSave()(text));
  }

  // One place that reads a save's outcome, for Save and "save mine over it".
  async function runSave(save) {
    if (!doc || !getSave()) return;
    const text = doc.text();
    saving = true;
    saveError = "";
    saveConflict = null;
    try {
      await save(text);
      savedText = text;
      dirty = !!doc && unsaved(doc.text());
      onSaved();
    } catch (e) {
      // 409: the stored edit isn't the one this session started from (#267). The
      // panel says what happened and offers the two ways out.
      if (e?.status === 409) {
        saveConflict = {
          message: String(e?.message ?? e),
          updatedAt: e?.detail?.updated_at ?? null,
          // null: the stored edit was reverted rather than replaced.
          source: e?.detail?.source ?? null,
        };
      } else {
        saveError = String(e?.message ?? e);
      }
    } finally {
      saving = false;
    }
  }

  // "Load the stored version": the parent re-fetches into `tex`, which re-seeds the
  // session and drops the working document.
  async function loadStoredEdit() {
    if (!getReload() || resolvingConflict) return;
    resolvingConflict = "load";
    try {
      await getReload()();
      saveConflict = null;
      // When the stored version equals this one nothing re-seeds, so record it here.
      if (doc) savedText = doc.text();
      dirty = false;
    } catch (e) {
      saveError = String(e?.message ?? e);
    } finally {
      resolvingConflict = "";
    }
  }

  // "Save mine over it": read what is stored now and save on top of it.
  async function saveOverStoredEdit() {
    if (resolvingConflict) return;
    resolvingConflict = "overwrite";
    try {
      await runSave((text) => getSave()(text, { overwrite: true }));
    } finally {
      resolvingConflict = "";
    }
  }

  // Re-applies the notation staff and rebuilds `doc` on entering edit mode and
  // whenever a save rebuilds the view.
  $effect(() => {
    if (!editMode) return;
    const v = seam();
    const t = editText();
    if (!v) return;
    untrack(() => {
      if (!doc) initEditDoc();
      else if (t != null && t !== doc.text()) {
        // The document changed underneath (a revert, #262): re-seed and drop undo
        // history. `t == null` means the new text is still loading.
        if (initEditDoc(t)) {
          undoStack = [];
          redoStack = [];
          dirty = false;
          saveError = "";
          // Re-seeding is what "load the stored version" asks for.
          saveConflict = null;
          clearSelection();
        }
      }
      v.setNotationShown(true);
      if (selectedOrdinal != null) refreshSelection();
      // Read-only test hooks: a browser test asks the live view where a note is
      // rather than guessing at pixels.
      if (typeof window !== "undefined") {
        releaseHooks();
        const editorHook = {
          headRect: (ordinal) => v.headRect(ordinal),
          headPoint: (ordinal) => v.headPoint(ordinal),
          hitTest: (x, y) => v.hitTest(x, y),
          viewInfo: (ordinal) => v.viewInfo(ordinal),
          noteCount: () => v.noteCount(),
          boundsCount: () => v.boundsCount(),
          // #300, see render/editor-seam.js.
          barCount: () => v.barCount(),
          barInfo: (index) => v.barInfo(index),
          // The whole-model audit (#189), read-only, for the fuzz spec.
          audit: () => auditAllNotes(),
        };
        window.__scoreEditor = editorHook;
        // The fuzz driver (#189), when a test sets the flag before load. It edits only
        // through the panel's handlers; `corrupt` fakes a stale render for the guard.
        let harness = null;
        if (window.__fermataEditorHarness) {
          harness = {
            count: () => (doc ? doc.count() : 0),
            stringCount: () => (doc ? doc.stringCount : 0),
            noteAt: (ordinal) => (doc ? doc.noteAt(ordinal) : null),
            restCount: () => (doc ? doc.restCount() : 0),
            restAt: (restOrdinal) => (doc ? doc.restAt(restOrdinal) : null),
            measureCount: () => (doc ? doc.measureCount() : 0),
            measureAt: (index) => (doc ? doc.measureAt(index) : null),
            text: () => (doc ? doc.text() : null),
            select: (ordinal) => {
              if (doc == null || ordinal == null || ordinal < 0 || ordinal >= doc.count()) return null;
              selExtent = null;
              selectedOrdinal = ordinal;
              refreshSelection();
              return selectedOrdinal;
            },
            // Through extendSelection, like shift+arrow (#251).
            extend: (direction) => {
              extendSelection(direction);
              return rangeOrdinals();
            },
            range: () => rangeOrdinals(),
            selectRestOrdinal: (restOrdinal) => {
              if (doc == null || restOrdinal == null || restOrdinal < 0 || restOrdinal >= doc.restCount()) return null;
              selectRest(restOrdinal);
              return selectedRest?.restOrdinal ?? null;
            },
            audit: () => auditAllNotes(),
            // Apply one op and report whether it applied, and the divergence flag. For
            // "restToNote" the ordinal is a rest's (#238) and `arg` is `{ string, fret }`.
            async apply(ordinal, op, arg) {
              if (op === "restToNote") {
                if (doc == null || ordinal == null || ordinal < 0 || ordinal >= doc.restCount())
                  return { applied: false, refused: false, reason: "rest-ordinal-out-of-range", divergenceOk };
                editWarn = "";
                const before = doc.text();
                const { string, fret } = arg ?? {};
                const newOrdinal = await applyRestToNote(ordinal, string, fret);
                const after = doc ? doc.text() : before;
                return {
                  op,
                  arg: arg ?? null,
                  ordinal,
                  applied: after !== before,
                  refused: newOrdinal == null,
                  warn: editWarn || null,
                  selected: selectedOrdinal,
                  divergenceOk,
                };
              }
              if (doc == null || ordinal == null || ordinal < 0 || ordinal >= doc.count())
                return { applied: false, refused: false, reason: "ordinal-out-of-range", divergenceOk };
              selExtent = null;
              selectedOrdinal = ordinal;
              refreshSelection();
              editWarn = "";
              const before = doc.text();
              // #251: extend by `arg.k` notes, then move the range to `arg.string`. A string
              // change leaves durations alone, so it can't stack length changes.
              if (op === "rangeString") {
                const k = Math.max(0, Number(arg?.k ?? 0));
                for (let s = 0; s < k; s++) extendSelection(1);
                const ords = rangeOrdinals();
                await changeString(arg?.string);
                const afterRange = doc ? doc.text() : before;
                return {
                  op,
                  arg: arg ?? null,
                  ordinal,
                  range: ords,
                  applied: afterRange !== before,
                  refused: !!editWarn,
                  warn: editWarn || null,
                  selected: selectedOrdinal,
                  divergenceOk,
                };
              }
              switch (op) {
                case "fret": await changeFret(arg); break;
                case "string": await changeString(arg); break;
                case "duration": await changeDuration(arg); break;
                case "dots": await changeDots(arg); break;
                case "tie": await toggleTie(); break;
                case "accidental": await changeAccidental(arg); break;
                case "enharmonic": await cycleEnharmonic(arg); break;
                case "voice": await changeVoice(arg); break;
                case "delete": await deleteSelected(); break;
                default: return { applied: false, refused: false, reason: "unknown-op", divergenceOk };
              }
              const after = doc ? doc.text() : before;
              return {
                op,
                arg: arg ?? null,
                ordinal,
                applied: after !== before,
                refused: !!editWarn,
                warn: editWarn || null,
                selected: selectedOrdinal,
                divergenceOk,
              };
            },
            // Mutate the document without re-rendering, for the spec that proves the
            // guard catches a divergence (#189).
            corrupt(ordinal, op, arg) {
              if (doc == null || ordinal == null || ordinal < 0 || ordinal >= doc.count()) return { changed: false };
              const before = doc.text();
              let changed = false;
              switch (op) {
                case "fret": changed = doc.setFret(ordinal, arg); break;
                case "string": changed = doc.setString(ordinal, arg); break;
                case "duration": changed = doc.setDurationType(ordinal, arg); break;
                case "delete": changed = doc.deleteNote(ordinal); break;
                case "voice": changed = doc.moveToVoice(ordinal, arg) != null; break;
                default: return { changed: false, reason: "unknown-op" };
              }
              // The model matches its text for the round-trip audit; the view is not
              // reloaded, on purpose.
              if (changed) doc = createDocument(doc.text());
              return { changed, before, after: doc.text() };
            },
          };
        }
        window.__scoreEditorHarness = harness;
        ownHooks = { editor: editorHook, harness };
      }
    });
  });

  // Ctrl+Z / Ctrl+Shift+Z (Cmd on a Mac), only in edit mode. Asked before the
  // window handler drops modified keys; true when taken.
  function undoKey(e) {
    if (!(editMode && (e.ctrlKey || e.metaKey) && !e.altKey && (e.key === "z" || e.key === "Z"))) return false;
    e.preventDefault();
    if (e.repeat) return true;
    if (e.shiftKey) redo();
    else undo();
    return true;
  }

  // Asked by TabViewer's onKey; true when the key was taken. Only while something
  // is selected, and never Space, L, S, N, C or T, so playback stays live.
  function handleKey(e) {
    if (!(editMode && (selectedOrdinal != null || selectedRest != null))) return false;
    switch (e.key) {
      case "Escape":
        // Left alone when nothing is extended.
        if (collapseSelection()) {
          e.preventDefault();
          return true;
        }
        return false;
      case "ArrowLeft":
      case "ArrowRight":
        e.preventDefault();
        // Shift+arrow extends the run (#251), taking it from the transport's loop
        // nudge while a note is selected. With a rest selected it does nothing.
        if (e.shiftKey) {
          if (selectedOrdinal != null) extendSelection(e.key === "ArrowRight" ? 1 : -1);
          return true;
        }
        moveSelection("note", e.key === "ArrowRight" ? 1 : -1);
        return true;
      case "ArrowUp":
      case "ArrowDown":
        e.preventDefault();
        moveSelection("measure", e.key === "ArrowDown" ? 1 : -1);
        return true;
      case "Backspace":
      case "Delete":
        e.preventDefault();
        deleteSelected();
        return true;
      default:
        if (e.key.length === 1 && e.key >= "0" && e.key <= "9") {
          e.preventDefault();
          typeFretDigit(Number(e.key));
          return true;
        }
        // Not an editor key: close the fret window and let the transport have it.
        fretEntry = null;
        return false;
    }
  }

  return {
    get editMode() {
      return editMode;
    },
    get editStringCount() {
      return editStringCount;
    },
    get selectedOrdinal() {
      return selectedOrdinal;
    },
    get selectedRest() {
      return selectedRest;
    },
    get selExtent() {
      return selExtent;
    },
    get selRestString() {
      return selRestString;
    },
    get selFret() {
      return selFret;
    },
    get selString() {
      return selString;
    },
    get selType() {
      return selType;
    },
    get selDots() {
      return selDots;
    },
    get selTieStart() {
      return selTieStart;
    },
    get selTieStop() {
      return selTieStop;
    },
    get selMidi() {
      return selMidi;
    },
    get selStep() {
      return selStep;
    },
    get selAlter() {
      return selAlter;
    },
    get selAccidental() {
      return selAccidental;
    },
    get selNoteId() {
      return selNoteId;
    },
    get selVoice() {
      return selVoice;
    },
    get selOnset() {
      return selOnset;
    },
    get selRenderVoice() {
      return selRenderVoice;
    },
    get selVoiceOptions() {
      return selVoiceOptions;
    },
    get selBar() {
      return selBar;
    },
    get divergenceOk() {
      return divergenceOk;
    },
    get editError() {
      return editError;
    },
    get editWarn() {
      return editWarn;
    },
    get dirty() {
      return dirty;
    },
    get saving() {
      return saving;
    },
    get saveError() {
      return saveError;
    },
    get saveConflict() {
      return saveConflict;
    },
    get resolvingConflict() {
      return resolvingConflict;
    },
    get undoStack() {
      return undoStack;
    },
    get redoStack() {
      return redoStack;
    },
    // Set false by the leave prompt's Keep editing.
    get leavePrompt() {
      return leavePrompt;
    },
    set leavePrompt(v) {
      leavePrompt = v;
    },
    get overlays() {
      return overlays;
    },
    get selRange() {
      return selRange;
    },
    // Whether the conflict's "Load what is stored" has a reload to call.
    get canReload() {
      return !!getReload();
    },
    canEditNotes,
    enterEdit,
    requestExitEdit,
    saveAndExitEdit,
    discardAndExitEdit,
    selectAt,
    selectBar,
    scrollToBar,
    isRange,
    changeFret,
    changeString,
    changeDuration,
    changeDots,
    toggleTie,
    changeAccidental,
    cycleEnharmonic,
    changeVoice,
    changeKey,
    changeTime,
    insertBarAfter,
    deleteBar,
    changeRestString,
    undo,
    redo,
    saveEdits,
    loadStoredEdit,
    saveOverStoredEdit,
    undoKey,
    handleKey,
  };
}
