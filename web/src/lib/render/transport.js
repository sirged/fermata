// The cursor and the loop. `api.tickPosition` is both the drawn cursor and where
// playPause() resumes, so there is no separate "selected beat".

import { startupEstimate } from "../play-transport.js";

const TRANSPORT_DATASET = [
  "cursorTick",
  "cursorBar",
  "loopStartTick",
  "loopEndTick",
  "loopStartBar",
  "loopEndBar",
  "playbackBars",
  "playingBar",
  "playerStartupMs",
  "playerStartupLast",
];

// The renderer's ticks per quarter note, whatever the file's divisions.
const QUARTER_TICKS = 960;

// Slack around a cached beat's start: the worker's tick -> ms -> tick round trip
// comes back +-1 off, and a beat is hundreds of ticks wide.
const CURSOR_LAG_TOLERANCE_TICKS = 4;
// More seeks than the synth worker was seen running behind (six). See
// ensureCursorPosition.
const OWN_SEEK_MEMORY = 16;

/** The cursor/loop half of a score view, reflected onto `host`'s dataset. `prime`
 * readies the metronome inside the gesture that starts playback. Bars are from 1. */
export function createTransport(api, host, prime, { onPosition = () => {}, onLoop = () => {}, play = () => api.play() } = {}) {
  // `host` outlives a view across a score switch.
  if (host) for (const key of TRANSPORT_DATASET) delete host.dataset[key];

  // The pass (MasterBarTickLookup) spanning `tick`; at or before the start, the
  // first bar.
  function masterBarLookupAtTick(tick) {
    const bars = api.tickCache?.masterBars;
    if (!bars || bars.length === 0) return null;
    let found = bars[0];
    for (const mb of bars) {
      if (mb.start > tick) break;
      found = mb;
    }
    return found;
  }

  // {masterBar, beatLookup} for the tick. tickCache.findBeat() relies on a hint
  // from a previous call and answers wrong or empty cold.
  function beatPositionAtTick(tick) {
    const mb = masterBarLookupAtTick(tick);
    if (!mb) return null;
    const relTick = tick - mb.start;
    let bt = mb.firstBeat;
    while (bt?.nextBeat && relTick >= bt.end) bt = bt.nextBeat;
    return bt ? { masterBar: mb, beatLookup: bt } : null;
  }

  // A beat's own start is relative to its pass.
  function positionTick(pos) {
    return pos.masterBar.start + pos.beatLookup.start;
  }

  // One beat forward (direction > 0) or back, crossing passes; null at either end.
  function stepBeatPosition(pos, direction) {
    if (!pos) return null;
    if (direction > 0) {
      if (pos.beatLookup.nextBeat) return { masterBar: pos.masterBar, beatLookup: pos.beatLookup.nextBeat };
      const nextMasterBar = pos.masterBar.nextMasterBar;
      return nextMasterBar?.firstBeat ? { masterBar: nextMasterBar, beatLookup: nextMasterBar.firstBeat } : null;
    }
    if (pos.beatLookup.previousBeat) return { masterBar: pos.masterBar, beatLookup: pos.beatLookup.previousBeat };
    const previousMasterBar = pos.masterBar.previousMasterBar;
    return previousMasterBar?.lastBeat ? { masterBar: previousMasterBar, beatLookup: previousMasterBar.lastBeat } : null;
  }

  // The cursor's position, kept so repeated steps follow nextBeat/previousBeat.
  // Re-seeded whenever tickPosition moved some other way (playback, stop, seek).
  let cursorPos = null;
  const ownSeekTicks = [];
  // Only consulted while stopped - see ensureCursorPosition.
  let playerIsPlaying = false;

  // The only place this file writes api.tickPosition, so every seek is remembered.
  function seekTick(tick) {
    api.tickPosition = tick;
    rememberOwnSeek(tick);
  }

  function rememberOwnSeek(tick) {
    ownSeekTicks.push(tick);
    if (ownSeekTicks.length > OWN_SEEK_MEMORY) ownSeekTicks.shift();
  }

  // Same slack as the range check: the echo is the worker's round trip.
  function isOwnSeekEcho(tick) {
    return ownSeekTicks.some((t) => Math.abs(tick - t) <= CURSOR_LAG_TOLERANCE_TICKS);
  }

  // The cached position, unless tickPosition has really moved. The worker's reply
  // to an earlier seek can land after a later one, so while stopped a tick matching
  // one of our own seeks is a late echo and the cache stands.
  function ensureCursorPosition() {
    const tick = api.tickPosition ?? 0;
    if (cursorPos) {
      const start = positionTick(cursorPos);
      const end = start + cursorPos.beatLookup.duration;
      if (tick >= start - CURSOR_LAG_TOLERANCE_TICKS && tick < end) return cursorPos;
      if (!playerIsPlaying && isOwnSeekEcho(tick)) return cursorPos;
    }
    cursorPos = beatPositionAtTick(tick);
    return cursorPos;
  }

  function publishCursor() {
    const tick = api.tickPosition ?? 0;
    // Only while stopped: playing, the playhead speaks for itself.
    if (!playerIsPlaying) reportPosition(tick);
    if (!host) return;
    // A grace note at the start reports a negative tick (it plays just before
    // the beat); only the readout is clamped.
    host.dataset.cursorTick = String(Math.max(0, tick));
    const mb = masterBarLookupAtTick(tick);
    if (mb) host.dataset.cursorBar = String(mb.masterBar.index);
    else delete host.dataset.cursorBar;
  }

  // The bar and beat at `tick`, told only on a change: the player reports many
  // times a beat.
  let reported = null;
  function reportPosition(tick) {
    const mb = masterBarLookupAtTick(tick);
    if (!mb) return;
    const numerator = mb.masterBar.timeSignatureNumerator || 4;
    const beatTicks = (QUARTER_TICKS * 4) / (mb.masterBar.timeSignatureDenominator || 4);
    const beat = Math.min(numerator, Math.max(1, Math.floor((tick - mb.start) / beatTicks) + 1));
    const bar = mb.masterBar.index + 1;
    if (reported?.bar === bar && reported?.beat === beat) return;
    reported = { bar, beat };
    onPosition(reported);
  }

  // The bars in the order the midi plays them, one entry per pass (e.g.
  // `1 2 3 4 1 2 6 7 8` with D.S./D.C. followed).
  function publishPlaybackBars() {
    if (!host) return;
    const bars = api.tickCache?.masterBars;
    if (!bars || bars.length === 0) {
      delete host.dataset.playbackBars;
      return;
    }
    host.dataset.playbackBars = bars.map((mb) => mb.masterBar.index + 1).join(" ");
  }

  // The bar the player last reported, from 1. Kept apart from the cursor, which
  // playback mustn't drag; this is what shows a jump being taken, live.
  function publishPlayingBar(tick) {
    if (!host) return;
    const mb = masterBarLookupAtTick(tick);
    if (mb) host.dataset.playingBar = String(mb.masterBar.index + 1);
    else delete host.dataset.playingBar;
  }

  // The bars, from 1, that a range's start and last tick fall in.
  function barsOfRange(range) {
    if (!range) return null;
    const first = masterBarLookupAtTick(range.startTick);
    const last = masterBarLookupAtTick(Math.max(range.startTick, range.endTick - 1));
    if (!first || !last) return null;
    return { start: first.masterBar.index + 1, end: last.masterBar.index + 1 };
  }

  // What onLoop last heard; told again when the range or its bars move, since
  // a beat nudge moves the range within its bars.
  let toldLoop = null;
  function publishLoopRange() {
    const range = api.playbackRange;
    const bars = barsOfRange(range);
    const said = `${range?.startTick}:${range?.endTick}:${bars?.start}:${bars?.end}`;
    if (said !== toldLoop) {
      toldLoop = said;
      onLoop(bars);
    }
    if (!host) return;
    if (range) {
      host.dataset.loopStartTick = String(range.startTick);
      host.dataset.loopEndTick = String(range.endTick);
    } else {
      delete host.dataset.loopStartTick;
      delete host.dataset.loopEndTick;
    }
    if (bars) {
      host.dataset.loopStartBar = String(bars.start);
      host.dataset.loopEndBar = String(bars.end);
    } else {
      delete host.dataset.loopStartBar;
      delete host.dataset.loopEndBar;
    }
  }

  // One publisher for alphaTab's drag selection and the keyboard nudge, so the
  // two can't disagree.
  api.playbackRangeChanged.on(() => publishLoopRange());

  // The last highlighted beats, whoever drew them, so a cancelled touch
  // selection can restore the previous loop's highlight.
  let shownHighlight = null;
  api.playbackRangeHighlightChanged.on((e) => {
    shownHighlight = e?.startBeat && e?.endBeat ? { from: e.startBeat, to: e.endBeat } : null;
  });

  // The beat under a client point, by the lookup alphaTab's mouse selection uses.
  function beatAtPoint(clientX, clientY) {
    const lookup = api.renderer?.boundsLookup;
    const surface = host?.querySelector(".at-surface") ?? host;
    if (!lookup || !surface) return null;
    const rect = surface.getBoundingClientRect();
    return lookup.getBeatAtPos(clientX - rect.left, clientY - rect.top) ?? null;
  }

  // A loop chosen by touch: alphaTab's drag selection reads mouse events only, so
  // this makes the two calls its mouseup makes (highlight, then apply).
  let selectFrom = null;
  let selectTo = null;
  let highlightBefore = null;
  let highlighted = false;
  const loopSelect = {
    /** Starts at the beat under the point; false when there is none. */
    begin(clientX, clientY) {
      const beat = beatAtPoint(clientX, clientY);
      if (!beat || !api.tickCache) return false;
      selectFrom = beat;
      selectTo = null;
      highlightBefore = shownHighlight;
      highlighted = false;
      return true;
    },
    /** Runs the selection to the beat under the point; true once it spans two beats or more. */
    extend(clientX, clientY) {
      if (!selectFrom) return false;
      const beat = beatAtPoint(clientX, clientY);
      // between two beats the selection stays as it was
      let to = selectTo;
      if (beat === selectFrom) to = null;
      else if (beat) to = beat;
      if (to !== selectTo) {
        selectTo = to;
        // from == to highlights nothing, and is what a re-render redraws
        api.highlightPlaybackRange(selectFrom, to ?? selectFrom);
        highlighted = true;
      }
      return selectTo != null;
    },
    /** Makes the selection the loop; false, and nothing changed, while it covers one beat. */
    commit() {
      if (!selectFrom || !selectTo) return false;
      api.highlightPlaybackRange(selectFrom, selectTo);
      api.applyPlaybackRangeFromHighlight();
      // That also moved the playhead to the loop's start, as a mouse drag does:
      // a seek, remembered like seekTick's.
      const start = api.playbackRange?.startTick;
      if (start != null) {
        rememberOwnSeek(start);
        cursorPos = beatPositionAtTick(start);
      }
      selectFrom = selectTo = null;
      // the range's own event comes a microtask later
      publishLoopRange();
      publishCursor();
      return true;
    },
    /** Drops the selection and shows the loop there was before it. */
    cancel() {
      const from = selectFrom;
      selectFrom = selectTo = null;
      if (!from || !highlighted) return;
      // alphaTab redraws the last highlight after every render, so the reset is
      // a highlight too: of the loop before, or of no span
      const before = highlightBefore?.from.voice?.bar?.staff?.track?.score === api.score ? highlightBefore : null;
      api.highlightPlaybackRange(before?.from ?? from, before?.to ?? from);
    },
    /** The client rectangle of the beat the selection started on, or null. */
    anchorRect() {
      const surface = host?.querySelector(".at-surface") ?? host;
      const bounds = selectFrom && api.renderer?.boundsLookup?.findBeat(selectFrom);
      if (!bounds || !surface) return null;
      const rect = surface.getBoundingClientRect();
      const bar = bounds.barBounds.masterBarBounds.visualBounds;
      return {
        left: rect.left + bounds.realBounds.x,
        top: rect.top + bar.y,
        width: bounds.realBounds.w,
        height: bar.h,
      };
    },
  };

  // Two tick spaces: beat.absolutePlaybackStart is as written; tickPosition and
  // playbackRange are with repeats played out. getBeatStart converts, to the first pass.
  function playFromBeat(beat) {
    if (!beat) return;
    const tick = api.tickCache?.getBeatStart(beat) ?? beat.absolutePlaybackStart;
    prime();
    seekTick(tick);
    // From the tick just written, not read back (see ensureCursorPosition).
    cursorPos = beatPositionAtTick(tick);
    publishCursor();
    // `play` loads the sound first if it has to.
    play();
  }

  // Seek on dblclick, which a drag never produces, with the beat the last
  // mousedown reported: beatMouseDown also fires on a drag's first click.
  let lastMouseDownBeat = null;
  api.beatMouseDown.on((beat) => {
    lastMouseDownBeat = beat;
  });
  // Named so destroy() can remove it: `host` outlives the view.
  function onHostDblClick() {
    if (lastMouseDownBeat) playFromBeat(lastMouseDownBeat);
  }
  if (host) host.addEventListener("dblclick", onHostDblClick);

  // How long the player takes from the ask to the first sound: the quickest of
  // the first starts, then the median of the last five.
  const STARTUP_READINGS = 5;
  const startupReadings = [];
  let startupMs = null;
  let startAskedAt = null;

  function recordStartup(ms) {
    if (!Number.isFinite(ms) || ms < 0) return;
    startupReadings.push(ms);
    if (startupReadings.length > STARTUP_READINGS) startupReadings.shift();
    startupMs = startupEstimate(startupReadings);
    if (host) {
      host.dataset.playerStartupMs = String(Math.round(startupMs));
      host.dataset.playerStartupLast = String(Math.round(ms));
    }
  }

  // The tempo in force where `lookup`'s bar starts, in played order.
  function tempoAt(lookup) {
    let bpm = api.score?.tempo ?? 120;
    for (const mb of api.tickCache?.masterBars ?? []) {
      if (mb.start > lookup.start) break;
      for (const a of mb.masterBar.tempoAutomations ?? []) {
        if (mb.start < lookup.start || (a.ratioPosition ?? 0) === 0) bpm = a.value;
      }
    }
    return bpm;
  }

  // The first played pass of bar `n` (from 1) at or after `fromTick`.
  function firstPassOf(n, fromTick = -Infinity) {
    for (const mb of api.tickCache?.masterBars ?? []) {
      if (mb.masterBar.index === n - 1 && mb.start >= fromTick) return mb;
    }
    return null;
  }

  // The playbackRange setter moves tickPosition to the range's start; a loop
  // change keeps the cursor unless the new loop no longer holds it.
  function applyRangeKeepingCursor(range, savedPos, savedTick) {
    api.playbackRange = range;
    // The setter's relocation is a seek like ours, and is echoed the same way.
    rememberOwnSeek(range.startTick);
    if (savedTick >= range.startTick && savedTick < range.endTick) {
      seekTick(savedTick);
      if (savedPos) cursorPos = savedPos;
    } else {
      cursorPos = beatPositionAtTick(range.startTick);
    }
    // playbackRangeChanged fires a microtask later, and a keyboard handler's
    // caller reads the dataset as soon as this returns.
    publishLoopRange();
    publishCursor();
  }

  return {
    // -------------------------------------------- hooks for view.js

    /** A render finished or the midi was generated: the tick lookup exists. */
    lookupReady() {
      publishCursor();
      publishPlaybackBars();
      publishLoopRange();
    },
    /** A new score: the cached position and remembered seeks belong to the
     * previous score's timeline. */
    scoreLoaded() {
      cursorPos = null;
      ownSeekTicks.length = 0;
      reported = null;
      publishCursor();
      publishLoopRange();
    },
    setPlaying(isPlaying) {
      playerIsPlaying = isPlaying;
    },
    /** The player reported its position. `tick` is the event's currentTick, not
     * a lagging api.tickPosition read; `isSeek` marks a seek, not sound played. */
    positionChanged(tick, isSeek = false) {
      publishPlayingBar(tick);
      if (playerIsPlaying) reportPosition(tick);
      // The first report of sound since a start was asked for.
      if (startAskedAt != null && !isSeek) {
        recordStartup(performance.now() - startAskedAt);
        startAskedAt = null;
      }
    },
    destroy() {
      if (host) host.removeEventListener("dblclick", onHostDblClick);
    },

    // -------------------------------------------- public transport

    loopSelect,

    playPause() {
      if (!playerIsPlaying) startAskedAt = performance.now();
      prime();
      api.playPause();
    },

    /** Milliseconds from asking the player to start to sound, or null untimed. */
    get startupMs() {
      return startupMs;
    },

    /** The cursor bar's meter, the score's quarter-note tempo there (before speed)
     * and the cursor's beat in the bar, for a count-in. null before layout. */
    countInAt() {
      const pos = ensureCursorPosition();
      const tick = pos ? positionTick(pos) : Math.max(0, api.tickPosition ?? 0);
      const mb = masterBarLookupAtTick(tick);
      if (!mb) return null;
      const denominator = mb.masterBar.timeSignatureDenominator || 4;
      const into = (tick - mb.start) / ((QUARTER_TICKS * 4) / denominator);
      return {
        numerator: mb.masterBar.timeSignatureNumerator || 4,
        denominator,
        bpm: tempoAt(mb),
        beatsIn: into > 0.01 ? into : 0,
      };
    },

    stop() {
      api.stop();
      // stop() resets the position asynchronously; seeking too lets a caller
      // read data-cursor-tick on the next line.
      const startTick = api.playbackRange?.startTick ?? 0;
      seekTick(startTick);
      cursorPos = beatPositionAtTick(startTick);
      publishCursor();
    },

    /** One beat forward (direction > 0) or backward, without starting
     * playback. A no-op at either end, or before a score has loaded. */
    moveCursorBeat(direction) {
      const target = stepBeatPosition(ensureCursorPosition(), direction);
      if (!target) return;
      cursorPos = target;
      seekTick(positionTick(target));
      publishCursor();
    },

    // A whole bar forward or back: the renderer doesn't expose which system a bar is on.
    moveCursorBar(direction) {
      // Through ensureCursorPosition, or a bar key straight after a beat key
      // could jump from where the cursor was one press ago.
      const mb = ensureCursorPosition()?.masterBar;
      const target = direction > 0 ? mb?.nextMasterBar : mb?.previousMasterBar;
      if (!target) return;
      seekTick(target.start);
      cursorPos = target.firstBeat ? { masterBar: target, beatLookup: target.firstBeat } : beatPositionAtTick(target.start);
      publishCursor();
    },

    /** Nudge the loop's end out (direction > 0) or in by one beat; with no loop,
     * start one at the cursor's bar. The region is [startTick, endTick). */
    nudgeLoopBoundary(direction) {
      // The cursor is restored as the beat's own tick: a tickPosition read-back
      // is +1 off each time.
      const savedPos = ensureCursorPosition();
      const savedTick = savedPos ? positionTick(savedPos) : (api.tickPosition ?? 0);
      let range = api.playbackRange;
      let established = false;
      if (!range) {
        // savedTick, so the region starts in the cursor's bar.
        const mb = masterBarLookupAtTick(savedTick);
        if (!mb) return;
        range = { startTick: mb.start, endTick: mb.end };
        established = true;
      }
      let newEnd = null;
      if (direction > 0) {
        const grown = stepBeatPosition(beatPositionAtTick(range.endTick), 1);
        if (grown) newEnd = positionTick(grown);
      } else {
        const lastIncluded = beatPositionAtTick(Math.max(range.startTick, range.endTick - 1));
        if (lastIncluded) newEnd = positionTick(lastIncluded);
      }
      if (newEnd != null && newEnd > range.startTick) {
        range = { startTick: range.startTick, endTick: newEnd };
      } else if (!established) {
        // Don't re-apply a region that can't move as a no-op change event.
        return;
      }
      applyRangeKeepingCursor(range, savedPos, savedTick);
    },

    /** Loop bars `start` to `end` (either order), from their first passes. False,
     * with nothing changed, for a missing bar or before layout. */
    setLoopBars(start, end) {
      const from = firstPassOf(Math.min(start, end));
      if (!from) return false;
      const to = firstPassOf(Math.max(start, end), from.start) ?? firstPassOf(Math.max(start, end));
      if (!to || to.end <= from.start) return false;
      // A tick short of the barline, as the renderer's drag leaves it: at the
      // barline the highlight would reach the next bar's first beat.
      const endTick = to.end - 1;
      const range = api.playbackRange;
      if (range && range.startTick === from.start && range.endTick === endTick) return true;
      const savedPos = ensureCursorPosition();
      const savedTick = savedPos ? positionTick(savedPos) : (api.tickPosition ?? 0);
      applyRangeKeepingCursor({ startTick: from.start, endTick }, savedPos, savedTick);
      return true;
    },

    /** Move the loop's "start" or "end" to bar `bar`'s barline. False, with nothing
     * changed, with no loop, a missing bar, or ends that would cross. */
    moveLoopEnd(which, bar) {
      const range = api.playbackRange;
      if (!range) return false;
      let { startTick, endTick } = range;
      if (which === "start") {
        const mb = firstPassOf(bar);
        if (!mb) return false;
        startTick = mb.start;
      } else {
        const mb = firstPassOf(bar, startTick) ?? firstPassOf(bar);
        if (!mb) return false;
        // a tick short of the barline, as setLoopBars leaves it
        endTick = mb.end - 1;
      }
      if (endTick <= startTick) return false;
      if (startTick === range.startTick && endTick === range.endTick) return true;
      const savedPos = ensureCursorPosition();
      const savedTick = savedPos ? positionTick(savedPos) : (api.tickPosition ?? 0);
      applyRangeKeepingCursor({ startTick, endTick }, savedPos, savedTick);
      return true;
    },

    // The loop's ends as `{start, end}`, each `{bar, at}` with `at` the fraction
    // of the bar before that end; null with no loop.
    loopEdges() {
      const range = api.playbackRange;
      if (!range) return null;
      const edge = (tick, mb) => ({
        bar: mb.masterBar.index + 1,
        at: Math.min(1, Math.max(0, (tick - mb.start) / Math.max(1, mb.end - mb.start))),
      });
      const first = masterBarLookupAtTick(range.startTick);
      const last = masterBarLookupAtTick(Math.max(range.startTick, range.endTick - 1));
      if (!first || !last) return null;
      return { start: edge(range.startTick, first), end: edge(range.endTick, last) };
    },
  };
}
