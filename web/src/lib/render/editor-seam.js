// The renderer side of the note editor, in ordinals matching document.js's
// soundingNotes() (a MusicXML @id doesn't reach alphaTab's model).
import { toError } from "./config.js";

// Slack so a click just outside a tight head rectangle (a small fret digit) lands.
const NOTE_HIT_PADDING = 3;

// How close (surface pixels) two clicks must be to cycle through an overlap: a
// real overlap draws its heads within a pixel or two of each other.
const SAME_SPOT_PX = 3;

/** Track 0's sounding notes in document order (bar, voice, beat, chord member,
 *  rests skipped), matching document.js's ordinals. */
export function* soundingNotes(score) {
  for (const staff of score?.tracks?.[0]?.staves ?? []) {
    for (const bar of staff.bars ?? []) {
      for (const voice of bar.voices ?? []) {
        for (const beat of voice.beats ?? []) {
          if (!beat.isRest) yield* beat.notes ?? [];
        }
      }
    }
  }
}

/** Every note-bounds entry in a render, staff system by staff system. */
export function* noteBounds(lookup) {
  for (const sys of lookup?.staffSystems ?? [])
    for (const mb of sys.bars ?? [])
      for (const bar of mb.bars ?? []) for (const beat of bar.beats ?? []) yield* beat.notes ?? [];
}

/** The editor half of a score view; `view` gives `isDestroyed()`,
 * `importDocument(text)` and `notationChanged(on)`. */
export function createEditorSeam(api, host, view) {
  // Notation on a tab-only file is drawn by flipping Staff.showStandardNotation;
  // the staveProfile alone does nothing, and "Score" throws on it.
  let editNotation = false;
  // Note -> ordinal, rebuilt after every render.
  let noteOrdinals = new Map();
  let notesInOrder = [];
  // The last head hit, so a repeat click at the same spot cycles.
  let lastHit = null;
  // Reloads waiting for their redraw, all settled together by the next
  // postRenderFinished or error; a replaced reload settles with its successor.
  let editWaiters = [];
  // True while a reload's (synchronous) import or render runs, so only an error
  // then is the reload's; a later soundfont error mustn't undo a good edit.
  let editDrawing = false;

  function settleEditWaiters(error) {
    const waiters = editWaiters;
    editWaiters = [];
    for (const w of waiters) {
      if (error) w.reject(error);
      else w.resolve();
    }
  }

  // Only the first part gets ordinals: a second renders but isn't selectable.
  function buildNoteOrdinals() {
    noteOrdinals = new Map();
    notesInOrder = [];
    lastHit = null;
    for (const note of soundingNotes(api.score)) {
      noteOrdinals.set(note, notesInOrder.length);
      notesInOrder.push(note);
    }
  }

  // Note bounds are absolute within the drawing surface; getBoundingClientRect
  // already accounts for scroll.
  function surfaceRect() {
    const surface = host?.querySelector(".at-surface") ?? host;
    return surface ? surface.getBoundingClientRect() : null;
  }

  function boundsOf() {
    return api.renderer?.boundsLookup ?? api.boundsLookup ?? null;
  }

  // The ordinal at a client position, or null, by head bounds (getBeatAtPos picks
  // the wrong voice). On an overlap, repeat clicks cycle from the nearest head.
  function hitTestNote(clientX, clientY) {
    const lookup = boundsOf();
    const rect = surfaceRect();
    if (!lookup || !rect) return null;
    const x = clientX - rect.left;
    const y = clientY - rect.top;
    // Notes whose head covers the point, by ordinal, with squared distance to
    // the nearer of its heads.
    const byOrdinal = new Map();
    for (const nb of noteBounds(lookup)) {
      const b = nb.noteHeadBounds;
      if (!b) continue;
      if (
        x < b.x - NOTE_HIT_PADDING ||
        x > b.x + b.w + NOTE_HIT_PADDING ||
        y < b.y - NOTE_HIT_PADDING ||
        y > b.y + b.h + NOTE_HIT_PADDING
      )
        continue;
      const ordinal = noteOrdinals.get(nb.note);
      if (ordinal == null) continue;
      const dx = x - (b.x + b.w / 2);
      const dy = y - (b.y + b.h / 2);
      const dist = dx * dx + dy * dy;
      const prev = byOrdinal.get(ordinal);
      if (prev == null || dist < prev) byOrdinal.set(ordinal, dist);
    }
    if (byOrdinal.size === 0) {
      lastHit = null;
      return null;
    }
    // Nearest first, document order breaking a tie, so cycling is predictable.
    const stack = [...byOrdinal.entries()].sort((a, b) => a[1] - b[1] || a[0] - b[0]).map(([ordinal]) => ordinal);

    const sameSpot = lastHit && Math.abs(lastHit.x - x) <= SAME_SPOT_PX && Math.abs(lastHit.y - y) <= SAME_SPOT_PX;
    let chosen;
    if (sameSpot && stack.length > 1) {
      // The next after the last pick, wrapping; the nearest if that note has
      // left the stack after a re-render.
      const at = stack.indexOf(lastHit.ordinal);
      chosen = at < 0 ? stack[0] : stack[(at + 1) % stack.length];
    } else {
      chosen = stack[0];
    }
    lastHit = { x, y, ordinal: chosen };
    return chosen;
  }

  // The note as alphaTab sees it, for the cross-check against document.js, in
  // MusicXML numbering (alphaTab counts strings from the lowest, voices from 0).
  function noteViewInfo(ordinal) {
    const note = notesInOrder[ordinal];
    if (!note) return null;
    const stringCount = note.beat?.voice?.bar?.staff?.tuning?.length ?? 0;
    const mxString = stringCount > 0 && note.string >= 1 ? stringCount + 1 - note.string : null;
    const voiceIndex = note.beat?.voice?.index;
    return {
      mxString,
      fret: note.fret ?? null,
      // The written pitch, as the document reads it: a harmonic's <pitch> is
      // where it is touched, and realValue would add the harmonic's interval.
      midi: Number.isFinite(note.realValueWithoutHarmonic) ? note.realValueWithoutHarmonic : null,
      voice: Number.isInteger(voiceIndex) ? voiceIndex + 1 : null,
    };
  }

  // A note head's client rectangle for a selection overlay: the union of its
  // tab digit and notation head.
  function noteHeadRect(ordinal) {
    const note = notesInOrder[ordinal];
    const lookup = boundsOf();
    const rect = surfaceRect();
    if (!note || !lookup || !rect) return null;
    let box = null;
    for (const nb of noteBounds(lookup)) {
      if (nb.note !== note) continue;
      const b = nb.noteHeadBounds;
      if (!b) continue;
      if (!box) box = { x1: b.x, y1: b.y, x2: b.x + b.w, y2: b.y + b.h };
      else {
        box.x1 = Math.min(box.x1, b.x);
        box.y1 = Math.min(box.y1, b.y);
        box.x2 = Math.max(box.x2, b.x + b.w);
        box.y2 = Math.max(box.y2, b.y + b.h);
      }
    }
    if (!box) return null;
    return {
      left: rect.left + box.x1,
      top: rect.top + box.y1,
      width: box.x2 - box.x1,
      height: box.y2 - box.y1,
    };
  }

  // The client centre of one real head (unlike noteHeadRect's union, whose
  // centre can fall between the staves). Used by tests to click a known note.
  function noteHeadPoint(ordinal) {
    const note = notesInOrder[ordinal];
    const lookup = boundsOf();
    const rect = surfaceRect();
    if (!note || !lookup || !rect) return null;
    for (const nb of noteBounds(lookup)) {
      if (nb.note !== note) continue;
      const b = nb.noteHeadBounds;
      if (b) return { x: rect.left + b.x + b.w / 2, y: rect.top + b.y + b.h / 2 };
    }
    return null;
  }

  // Re-import and redraw; resolves once drawn. The document is the only truth,
  // so the model is never written to directly.
  function reloadScore(text) {
    return new Promise((resolve, reject) => {
      if (view.isDestroyed()) return resolve();
      editWaiters.push({ resolve, reject });
      try {
        editDrawing = true;
        view.importDocument(text);
      } catch (e) {
        settleEditWaiters(toError(e, "the edited score couldn't be drawn"));
      } finally {
        editDrawing = false;
      }
    });
  }

  return {
    // -------------------------------------------- hooks for view.js

    get notationShown() {
      return editNotation;
    },
    /** The importer resets showStandardNotation on every load, so it is
     * re-applied before the first render and before supportedProfiles(). */
    scoreLoaded(loadedScore) {
      if (!editNotation) return;
      for (const track of loadedScore?.tracks ?? []) {
        for (const staff of track?.staves ?? []) staff.showStandardNotation = true;
      }
    },
    /** A render that draws a pending reload later than the reload itself (a
     * hidden staff, say) owns its errors until the next microtask. */
    renderStarted() {
      if (editWaiters.length && !editDrawing) {
        editDrawing = true;
        queueMicrotask(() => (editDrawing = false));
      }
    },
    /** Bounds and model were just rebuilt, so the ordinal map is too. */
    renderFinished() {
      buildNoteOrdinals();
      settleEditWaiters(null);
    },
    /** A failed import or render never reaches postRenderFinished. */
    renderFailed(e) {
      if (editDrawing) settleEditWaiters(toError(e, "the edited score couldn't be drawn"));
    },
    /** Nothing will draw now; an edit still waiting on a reload carries on. */
    destroy() {
      settleEditWaiters(null);
    },

    // -------------------------------------------- the public surface

    editor: {
      setNotationShown(on) {
        const next = !!on;
        if (next === editNotation) return;
        editNotation = next;
        for (const track of api.score?.tracks ?? []) {
          for (const staff of track?.staves ?? []) staff.showStandardNotation = next;
        }
        view.notationChanged(next);
      },
      hitTest: hitTestNote,
      viewInfo: noteViewInfo,
      headRect: noteHeadRect,
      headPoint: noteHeadPoint,
      reload: reloadScore,
      noteCount: () => notesInOrder.length,
      // Independent evidence that a bar edit survived the re-import.
      // `keySignature` is alphaTab's -7..7, the same as MusicXML's <fifths>.
      barCount: () => api.score?.masterBars?.length ?? 0,
      barInfo(index) {
        const mb = api.score?.masterBars?.[index];
        if (!mb) return null;
        return {
          index,
          keySignature: mb.keySignature ?? null,
          beats: mb.timeSignatureNumerator ?? null,
          beatType: mb.timeSignatureDenominator ?? null,
        };
      },
      // Equals the sounding-note count with notation off and doubles with it
      // on, so it confirms notation is actually drawn.
      boundsCount() {
        let n = 0;
        for (const _ of noteBounds(boundsOf())) n += 1;
        return n;
      },
    },
  };
}
