<script>
  import { getContext, tick, untrack } from "svelte";
  import GigWalk from "./GigWalk.svelte";
  import { api } from "./api.js";
  import { createScoreView, UNRENDERABLE_MESSAGE, tabWithheldMessage } from "./score-render.js";
  import { midiDownload } from "./midi-download.js";
  import { saveBlob } from "./download.js";
  import { hasCommandModifier, isTypingTarget } from "./keys.js";
  import { getSettings, setSetting, STAFF_THEMES, STAFF_THEME_LABELS } from "./settings.svelte.js";
  import Metronome from "./Metronome.svelte";
  import { createNoteSession } from "./editor/session.svelte.js";
  import ProofLayer from "./ProofLayer.svelte";
  import NoteEditPanel from "./NoteEditPanel.svelte";
  import NoteSelectionMarks from "./NoteSelectionMarks.svelte";
  import { TAP_MAX_MOVE, edgeScrollStep, isGestureExempt, longPress, onOutsidePress } from "./gestures/index.js";
  import LoopCard from "./LoopCard.svelte";
  import Icon from "./ui/Icon.svelte";
  import Button from "./ui/Button.svelte";
  import IconButton from "./ui/IconButton.svelte";
  import Segmented from "./ui/Segmented.svelte";
  import StatusMark from "./ui/StatusMark.svelte";
  import Sheet from "./ui/Sheet.svelte";
  import { compactWindow } from "./media.svelte.js";
  import { PLAY_FACTS, STAND } from "./folio.js";
  import { createCountInBar } from "./count-in.js";
  import {
    barsLabel,
    capoLabel,
    ladderAfterPass,
    ladderRungs,
    ladderStart as freshClimb,
    playedBpm,
    SPEED_MAX,
    SPEED_MIN,
    speedPercent,
    stepSpeed,
    tuningLabel,
  } from "./play-transport.js";

  const settings = getSettings();

  // Changed here so a theme can be switched mid-practice: leaving would rebuild
  // the renderer and stop playback. setSetting puts the select back on a refusal.
  let themeError = $state("");
  function saveTheme(next) {
    themeError = "";
    setSetting("staff_theme", next).catch((e) => {
      themeError = `Couldn't save the staff theme. ${e?.message ?? ""}`.trim();
    });
  }
  function chooseTheme(ev) {
    saveTheme(ev.target.value);
  }

  let {
    score = null,
    demo = false,
    tex = null,
    // Which format `tex` holds: a row may be older than MusicXML storage, or
    // hand-edited in alphaTex.
    format = "alphatex",
    // "file", "edited" (a hand edit stored beside it, #262) or "extracted" (a
    // scanned page's transcription); it decides the tempo's provenance.
    staffSource = "file",
    gigMode = false,
    onToggleGig = () => {},
    practiceLabel = null,
    onStopPractice = () => {},
    // See GigWalk.svelte.
    setlistWalk = null,
    // Whether the single-key shortcuts (#92) respond: ScoreCompare's hidden PdfViewer
    // owns Space and the arrows, so it passes true only while the staff has the keys.
    active = true,
    // Note-by-note editing (#10), for a MusicXML document only.
    editable = false,
    // `async (text, opts)`: save the edited MusicXML; throws a 409 ApiError on a
    // conflict, which `{ overwrite: true }` saves over (#267).
    onSaveEdit = null,
    // `async ()`: reload the stored edit, discarding the working document; it
    // comes back through `tex`.
    onReloadEdit = null,
    // `(on) => void`. ScoreCompare hands this pane the keys while editing side by side.
    onEditModeChange = () => {},
    // `(unsaved) => void`, so the parent asks before replacing the document.
    onUnsavedChange = () => {},
    // The proof queue's state for this transcription (GET /api/scores/{id}/proof).
    proof = null,
    // The score is in the trash: the questions show, the answers don't.
    proofReadOnly = false,
    // `async (selection) => state | null`; see ProofLayer's onAnswer.
    onProofAnswer = null,
    // `async (region) => data URL | null` - the bar as printed.
    proofCrop = null,
    // Open the source editor, for a "Fix" the note editor can't take (an alphaTex
    // row). null when there is none.
    onOpenSource = null,
    // Whether the staff is the only pane (Play), not half of side by side.
    staffAlone = true,
    // The parent's notes about this staff (warnings, provenance) for the details
    // sheet, as a snippet; null for none.
    details = null,
    // Whether those notes hold warnings, which their button then shows.
    detailsWarn = false,
  } = $props();

  // On a compact window the facts, options and notes wait in a sheet behind More;
  // wider, the sheet holds the notes alone.
  let compact = $derived(compactWindow.current && staffAlone && !gigMode && !demo);
  let hasDetails = $derived(compact || (!!details && !gigMode && !demo));
  let detailsOpen = $state(false);
  // What the sheet holds changes with the window, so it closes then.
  $effect(() => {
    compact;
    if (untrack(() => detailsOpen)) detailsOpen = false;
  });
  $effect(() => {
    if (!hasDetails) detailsOpen = false;
  });

  let host = $state(null);
  let scroller = $state(null);
  let view = $state(null);
  // Bumped after every finished render, for what is drawn over the staff.
  let renderTick = $state(0);
  let renderWaiters = [];

  // Resolves once the next render has finished, or after `ms` if none does.
  function afterNextRender(ms = 5000) {
    return new Promise((resolve) => {
      const done = () => {
        clearTimeout(timer);
        resolve();
      };
      const timer = setTimeout(() => {
        renderWaiters = renderWaiters.filter((w) => w !== done);
        resolve();
      }, ms);
      renderWaiters.push(done);
    });
  }

  function rendered() {
    renderTick++;
    const waiting = renderWaiters;
    renderWaiters = [];
    for (const done of waiting) done();
  }

  const nextFrame = () => new Promise((resolve) => requestAnimationFrame(() => resolve()));
  let profile = $state("scoretab");
  // The drawable profiles; null until a score loads, so no button can be offered
  // and then withdrawn.
  let profileOptions = $state(null);
  // Staves whose tablature disqualifyUnstrungTabStaves() turned off (#165), so an
  // undrawable score gets tabWithheldMessage() rather than UNRENDERABLE_MESSAGE.
  let tabWithheldCount = $state(0);
  let playing = $state(false);
  let transportReady = $state(false);
  // Fetched on the first play (render/view.js's loadSound): "idle", "loading",
  // "ready" or "failed".
  let sound = $state("idle");
  let speed = $state(1);
  let looping = $state(false);
  // Owned here because gig mode hides the metronome controls but shows the
  // readout. Never persisted, like speed and looping.
  let metronome = $state(false);
  // The tempo the audio layer reports it is clicking at (onMetronomeTempo), not
  // recomputed here; null until loaded.
  let metronomeTempo = $state(null);
  // "slowest"/"fastest" when the countable-range clamp, not the chosen
  // percentage, set the rate; otherwise null.
  let metronomeLimit = $state(null);
  // Owned here so gig mode, which unmounts the toolbar, doesn't reset them. null
  // until Metronome.svelte fills each in.
  let metronomeMode = $state(null);
  let metronomeProportion = $state(null);
  let metronomeBpm = $state(null);
  // The tempo the percentages are of, and where it came from ("start", "later",
  // "none"): `score.tempo` can't tell a declared tempo from the 120 fallback (#102).
  let scoreTempo = $state(null);
  let scoreTempoFrom = $state("none");
  let countIn = $state(false);
  let loadError = $state("");
  // The file itself couldn't be fetched, so Try again is offered.
  let fileRetry = $state(false);
  // Why the last Download MIDI press produced no file, or "".
  let midiError = $state("");
  // The MusicXML of the library file being drawn, so the editor opens on that
  // document (#262); null for a transcription or a non-MusicXML file.
  let fileText = $state(null);
  let ladder = $state(false);
  let ladderStart = $state(60);
  let ladderStep = $state(5);
  let ladderTarget = $state(100);
  // Passes per speed and the climb so far (play-transport.js).
  let ladderPasses = $state(1);
  let climb = $state(freshClimb());
  let rungs = $derived(ladderRungs(ladderStart, ladderStep, ladderTarget));

  // The Play tab's chrome, read off render/view.js's callbacks.
  let position = $state(null);
  let loopBars = $state(null);
  let facts = $state(null);
  // One bar or two. Clicked here (count-in.js) at the opening bar's meter and
  // tempo; the player starts with its own count-in off as the last bar ends.
  let countInBars = $state(1);
  const precount = createCountInBar();
  let precounting = $state(false);
  // How early the player starts so the music lands on the beat after the count-in:
  // its measured startup time, a guess until timed.
  const UNMEASURED_STARTUP_MS = 60;
  const MAX_STARTUP_MS = 300;
  let precountLead = $state(null);
  $effect(() => () => precount.destroy());
  // Folded to start, so it doesn't cover the bars to tap.
  let loopCardOpen = $state(false);
  const playFacts = getContext(PLAY_FACTS) ?? null;
  const stand = getContext(STAND) ?? null;

  // The note editor (#10): editor/session.svelte.js and NoteEditPanel.svelte.

  // The editor's document: the row on screen (`tex`), else the file's MusicXML;
  // null for a non-MusicXML file, so the button falls away.
  function editText() {
    return tex != null ? tex : fileText;
  }

  // A row's declared format (it can be alphaTex), or musicxml for a file, whose
  // text is only reported when it held <score-partwise>.
  function editTextFormat() {
    return tex != null ? format : "musicxml";
  }

  const notes = createNoteSession({
    seam: () => view?.editor ?? null,
    barBoxes: () => view?.barBoxes() ?? [],
    surfaceRect: () => view?.surfaceRect() ?? null,
    scroller: () => scroller,
    text: editText,
    format: editTextFormat,
    editable: () => editable,
    save: () => onSaveEdit,
    reload: () => onReloadEdit,
    onEnter: () => cancelLoopArming(),
    onLoadError: (message) => (loadError = message),
    onModeChange: (on) => onEditModeChange(on),
    onUnsavedChange: (unsaved) => onUnsavedChange(unsaved),
  });

  function toggleEdit() {
    // Editing happens on the staff, so the sheet makes way.
    detailsOpen = false;
    if (notes.editMode) notes.requestExitEdit();
    else notes.enterEdit();
  }

  // The proof marks' "Fix": the note editor on the bar's first note (or rest),
  // scrolled into view; the source editor where the note editor can't open it.
  async function fixBar(bar) {
    if (!notes.canEditNotes()) {
      onOpenSource?.();
      return;
    }
    if (!notes.editMode) {
      const before = renderTick;
      const redrawn = afterNextRender();
      notes.enterEdit();
      // The edit-mode effect re-seeds the document and clears the selection, and
      // draws the notation staff, which moves the bars: select after both.
      await tick();
      if (renderTick === before) await redrawn;
    }
    if (!notes.selectBar(bar)) return;
    await tick();
    // The renderer scrolls to its cursor a frame after each render; scroll after it.
    await nextFrame();
    await nextFrame();
    notes.scrollToBar(bar);
  }

  const PROFILE_LABELS = [
    ["score", "Notation"],
    ["tab", "Tab"],
    ["scoretab", "Both"],
  ];

  const SPEEDS = [0.5, 0.75, 1, 1.25];

  const DEMO_TEX = `\\title "Fermata Demo"
\\subtitle "A short demonstration"
\\tempo 80
.
:8 0.1 3.2 2.3 0.1 3.2 2.3 0.1 3.2 |
:8 0.2 2.3 2.4 0.2 2.3 2.4 0.2 2.3 |
:8 1.1 0.2 2.3 1.1 0.2 2.3 1.1 0.2 |
:8 0.1 0.2 1.3 0.1 0.2 1.3 0.1 0.2 |
:2 (0.6 2.5 2.4 0.3 0.2 0.1) :2 (0.6 2.5 2.4 0.3 0.2 0.1)`;

  // The file behind `score`: id, and hash so a replaced file redraws. Header edits
  // hand down a fresh score object, which must not rebuild the player.
  let fileId = $derived(score?.id ?? null);
  let fileHash = $derived(score?.hash ?? null);
  let fileKey = $derived(score ? `${score.id}:${score.hash ?? ""}` : null);

  function retryFile() {
    loadError = "";
    fileRetry = false;
    view?.reload();
  }

  function source() {
    if (demo) return { kind: "alphatex", text: DEMO_TEX };
    if (tex != null) return { kind: format === "musicxml" ? "musicxml" : "alphatex", text: tex };
    if (fileKey != null) return { kind: "file", url: api.fileUrl(fileId, fileHash) };
    return null;
  }

  // After enough passes, step up a rung; the last rung holds at the target.
  function advanceLadder() {
    if (!ladder) return;
    climb = ladderAfterPass(climb, rungs, ladderPasses);
    const next = rungs[climb.rung] / 100;
    if (next === speed) return;
    speed = next;
    view?.setSpeed(speed);
  }

  $effect(() => {
    // Read tracked, outside the untrack: a new tex/score/demo rebuilds the renderer.
    const src = source();
    // Clear the last load's error and transport state.
    loadError = "";
    fileRetry = false;
    midiError = "";
    transportReady = false;
    sound = "idle";
    playing = false;
    endLoopArming();
    position = null;
    loopBars = null;
    pickStart = null;
    facts = null;
    precount.cancel();
    precounting = false;
    // A new score has its own tempo; don't show the last one's until it reports.
    metronomeTempo = null;
    metronomeLimit = null;
    scoreTempo = null;
    scoreTempoFrom = "none";
    // Unknown again: see profileOptions.
    profileOptions = null;
    tabWithheldCount = 0;
    // Set again from onSourceText only if this load reads a document, so an edit is
    // never seeded from the previous score's.
    fileText = null;
    // Tracking what follows would rebuild the renderer (and stop playback) on a
    // profile switch or a toggle.
    const v = untrack(() =>
      createScoreView(host, {
        scroller,
        source: src,
        profile,
        preset: gigMode ? "stand" : "desk",
        theme: settings.staff_theme,
        transport: { speed, looping },
        onReady: () => (transportReady = true),
        onSoundReady: () => (sound = "ready"),
        onPlaying: (p) => (playing = p),
        onError: (m, retry) => {
          loadError = m;
          fileRetry = !!retry;
          // A compact Play hides its header; the way back out is there.
          stand?.showChrome?.();
        },
        onPassComplete: advanceLadder,
        onMetronomeTempo: (bpm, limit) => {
          metronomeTempo = bpm;
          metronomeLimit = limit;
        },
        onScoreTempo: (t, from) => {
          scoreTempo = t;
          scoreTempoFrom = from;
        },
        // See fileText.
        onSourceText: (text) => (fileText = text),
        // Which buttons to offer, not which is highlighted (onProfileApplied). An empty
        // array means nothing drawable; `withheld` (#165) is tabWithheldCount.
        onProfiles: (profiles, _unrenderable, withheld) => {
          profileOptions = profiles;
          tabWithheldCount = withheld ?? 0;
        },
        // The highlight follows what finished drawing. Clearing loadError lets a
        // retry of a different profile through.
        onProfileApplied: (p) => {
          profile = p;
          loadError = "";
          fileRetry = false;
          // A re-render moves the beat a touch selection started on.
          if (loopArming) placeLoopAnchor();
        },
        onRendered: rendered,
        onPosition: (p) => (position = p),
        onLoop: (bars) => {
          loopBars = bars;
          loopTick++;
        },
        onFacts: (f) => (facts = f),
      }),
    );
    view = v;
    return () => v.destroy();
  });

  // Gig mode is the same width read from further away: a different layout, not
  // a different width.
  $effect(() => {
    view?.setPreset(gigMode ? "stand" : "desk");
  });

  $effect(() => {
    view?.setTheme(settings.staff_theme);
  });

  function setProfile(p) {
    if (!profileOptions?.includes(p)) return;
    // `profile` is set by onProfileApplied once this render finishes, so the
    // highlight never sits on a profile whose render failed over an older one.
    view?.setProfile(p);
  }

  function setSpeed(ev) {
    applySpeed(Number(ev.target.value));
  }

  // A speed chosen by hand takes over from the ladder.
  function applySpeed(next) {
    ladder = false;
    speed = next;
    view?.setSpeed(speed);
  }

  function nudgeSpeed(direction) {
    applySpeed(stepSpeed(speed, direction));
  }

  // With the count-in on, its bars are clicked here first at the opening bar's
  // meter and tempo, and the player starts as they end.
  async function playPause() {
    if (precounting) {
      precount.cancel();
      precounting = false;
      return;
    }
    // The first press fetches the sound, then plays; presses meanwhile wait.
    if (!playing && view && sound !== "ready") {
      if (sound === "loading") return;
      const v = view;
      sound = "loading";
      const ok = await v.loadSound().then(
        () => true,
        () => false,
      );
      if (view !== v) return;
      sound = ok ? "ready" : "failed";
      if (!ok) return;
    }
    if (!playing && countIn && view) {
      const at = view.countInAt();
      view.metronome?.prime?.();
      precountLead = Math.min(MAX_STARTUP_MS, view.playerStartupMs ?? UNMEASURED_STARTUP_MS);
      const started = precount.play({
        bpm: (at?.bpm ?? 120) * speed,
        numerator: at?.numerator ?? 4,
        denominator: at?.denominator ?? 4,
        bars: countInBars,
        beatsIn: at?.beatsIn ?? 0,
        leadMs: precountLead,
        onDone: () => {
          precounting = false;
          // Started some other way meanwhile (a double click's play from here); leave it.
          if (!playing) view?.playPause();
        },
      });
      precounting = !!started;
      if (precounting) return;
    }
    view?.playPause();
  }

  // Playing started some other way during the count-in: its clicks stop.
  $effect(() => {
    if (!playing || !untrack(() => precounting)) return;
    precount.cancel();
    precounting = false;
  });

  function stop() {
    precount.cancel();
    precounting = false;
    view?.stop();
  }

  // A loop chosen by touch (alphaTab's drag answers a mouse only): a long press
  // arms it, the score stops scrolling, and a drag runs it to the finger.
  let loopArming = $state(false);
  let loopAnchor = $state(null);
  let loopPointer = null;
  // Safari follows a tap with synthetic mouse events, which would clear the new
  // loop; a real mouse's pointer event lifts the guard at once.
  let swallowMouseUntil = 0;

  function armLoop({ x, y, pointerId }) {
    if (loopArming || notes.editMode || !transportReady || !view?.loopSelect.begin(x, y)) return;
    loopArming = true;
    loopPointer = pointerId;
    placeLoopAnchor();
  }

  function placeLoopAnchor() {
    const r = view?.loopSelect.anchorRect();
    if (!r || !scroller) {
      loopAnchor = null;
      return;
    }
    const sr = scroller.getBoundingClientRect();
    loopAnchor = {
      left: r.left - sr.left + scroller.scrollLeft,
      top: r.top - sr.top + scroller.scrollTop,
      width: r.width,
      height: r.height,
    };
  }

  function endLoopArming() {
    stopEdgeScroll();
    loopArming = false;
    loopAnchor = null;
    loopPointer = null;
  }

  function cancelLoopArming() {
    if (!loopArming) return;
    view?.loopSelect.cancel();
    endLoopArming();
  }

  // Gig mode lays the staff out again, and beside a PDF hides it.
  $effect(() => {
    gigMode;
    untrack(cancelLoopArming);
  });

  // While armed the score can't scroll under the finger, so a finger near an edge
  // scrolls it on, re-reading the beat: a loop can be longer than the screen.
  let edgePoint = null;
  let edgeFrame = 0;
  function followEdge(x, y) {
    edgePoint = { x, y };
    if (!edgeFrame) edgeFrame = requestAnimationFrame(scrollAtEdge);
  }
  function scrollAtEdge() {
    edgeFrame = 0;
    if (!loopArming || loopPointer == null || !edgePoint || !scroller) return;
    const r = scroller.getBoundingClientRect();
    const { scrollLeft, scrollTop } = scroller;
    scroller.scrollBy(edgeScrollStep(edgePoint.x, r.left, r.right), edgeScrollStep(edgePoint.y, r.top, r.bottom));
    // Away from the edges, or at the end of the score.
    if (scroller.scrollLeft === scrollLeft && scroller.scrollTop === scrollTop) return;
    view?.loopSelect.extend(edgePoint.x, edgePoint.y);
    edgeFrame = requestAnimationFrame(scrollAtEdge);
  }
  function stopEdgeScroll() {
    cancelAnimationFrame(edgeFrame);
    edgeFrame = 0;
    edgePoint = null;
  }

  function onLoopPointerDown(e) {
    if (e.pointerType === "mouse") swallowMouseUntil = 0;
    if (!loopArming) return;
    // A mouse has alphaTab's own selection.
    if (e.pointerType === "mouse") return cancelLoopArming();
    // Controls and overlays over the staff keep their own presses.
    if (isGestureExempt(e.target)) return;
    // No synthetic mouse events for this touch.
    e.preventDefault();
    loopPointer = e.pointerId;
    view?.loopSelect.extend(e.clientX, e.clientY);
    followEdge(e.clientX, e.clientY);
  }

  function onLoopPointerMove(e) {
    if (!loopArming || e.pointerId !== loopPointer) return;
    view?.loopSelect.extend(e.clientX, e.clientY);
    followEdge(e.clientX, e.clientY);
  }

  function onLoopPointerUp(e) {
    if (!loopArming || e.pointerId !== loopPointer) return;
    loopPointer = null;
    stopEdgeScroll();
    view?.loopSelect.extend(e.clientX, e.clientY);
    if (!view?.loopSelect.commit()) return;
    swallowMouseUntil = performance.now() + 800;
    endLoopArming();
  }

  // The browser took the finger for a scroll begun before arming; stay armed.
  function onLoopPointerCancel(e) {
    if (e.pointerId !== loopPointer) return;
    loopPointer = null;
    stopEdgeScroll();
  }

  const DIALOG_LIKE = '[role="dialog"], [data-gesture-ignore]';

  function swallowMadeUpMouse(e) {
    if (isGestureExempt(e.target)) return;
    if (loopArming || performance.now() < swallowMouseUntil) e.stopPropagation();
  }

  $effect(() => {
    if (!loopArming) return;
    const node = scroller;
    // Captured on the window and stopped, so it doesn't also leave gig mode;
    // unless focus is in a dialog or overlay, whose own Escape comes first.
    const onKey = (e) => {
      if (e.key !== "Escape" || document.activeElement?.closest?.(DIALOG_LIKE)) return;
      e.preventDefault();
      e.stopPropagation();
      cancelLoopArming();
    };
    // touch-action is read when a touch begins, so the arming finger is held still
    // this way. Not passive, so only while armed.
    const holdScroll = (e) => {
      if (e.cancelable) e.preventDefault();
    };
    // Followed on the window: a redraw can drop the capture, and the finger may lift
    // over the hint.
    const passive = { passive: true };
    window.addEventListener("keydown", onKey, true);
    // Except inside a dialog or overlay stacked above the staff.
    const offPress = onOutsidePress(node, () => cancelLoopArming(), DIALOG_LIKE);
    window.addEventListener("pointermove", onLoopPointerMove, passive);
    window.addEventListener("pointerup", onLoopPointerUp, passive);
    window.addEventListener("pointercancel", onLoopPointerCancel, passive);
    node?.addEventListener("touchmove", holdScroll, { passive: false });
    return () => {
      window.removeEventListener("keydown", onKey, true);
      offPress();
      window.removeEventListener("pointermove", onLoopPointerMove, passive);
      window.removeEventListener("pointerup", onLoopPointerUp, passive);
      window.removeEventListener("pointercancel", onLoopPointerCancel, passive);
      node?.removeEventListener("touchmove", holdScroll);
    };
  });

  function toggleLoop() {
    looping = !looping;
    view?.setLooping(looping);
    pickStart = null;
    // The ladder advances on loop completions, so it can't run unlooped.
    if (!looping) ladder = false;
  }

  function toggleCountIn() {
    countIn = !countIn;
  }

  // The loop card's Off / 1 bar / 2 bars.
  function setCountInLength(bars) {
    countIn = bars > 0;
    if (bars > 0) countInBars = bars;
  }

  // The end moved goes to a barline; the other stays.
  function nudgeLoop(which, direction) {
    if (!loopBars) return;
    const max = facts?.bars ?? loopBars.end;
    const { start, end } = loopBars;
    if (which === "start") view?.moveLoopEnd("start", Math.min(end, Math.max(1, start + direction)));
    else view?.moveLoopEnd("end", Math.max(start, Math.min(max, end + direction)));
  }

  // With no loop yet: the bar the readout stands at.
  function loopReadoutBar() {
    const bar = position?.bar ?? 1;
    view?.setLoopBars(bar, bar);
  }

  // A loop chosen by tapping, with the loop card up: one bar starts it, another
  // ends it. Drags and double taps aren't taps.
  let pickStart = $state(null);
  // Bumped whenever the loop changes, for the handles drawn over the staff.
  let loopTick = $state(0);
  let pressAt = null;
  // How high the cards over the transport reach, so the score's end can be
  // scrolled out from under them.
  let dockCardsHeight = $state(0);
  // The most the cards may cover.
  let staffRoom = $state(0);

  function onStaffPointerDown(e) {
    pressAt = { x: e.clientX, y: e.clientY };
    onLoopPointerDown(e);
  }

  function onStaffClick(e) {
    if (notes.editMode) {
      notes.selectAt(e.clientX, e.clientY);
      return;
    }
    // A compact Play's header comes and goes on a tap, as on the stand.
    if (compact && !looping && !loopArming && !isGestureExempt(e.target)) {
      stand?.toggleChrome?.();
      return;
    }
    if (!looping || gigMode || loopArming || !transportReady) return;
    if (isGestureExempt(e.target) || performance.now() < swallowMouseUntil) return;
    if (pressAt && Math.hypot(e.clientX - pressAt.x, e.clientY - pressAt.y) > TAP_MAX_MOVE) return;
    if (e.detail > 1) {
      pickStart = null;
      return;
    }
    const bar = barUnder(e.clientX, e.clientY);
    if (bar == null) return;
    if (pickStart == null) {
      pickStart = bar;
      return;
    }
    const from = pickStart;
    pickStart = null;
    view?.setLoopBars(from, bar);
  }

  // The bar under a client point. `along` is a dragged handle's line height: its
  // grip hangs below the bars, so the finger is read there.
  function barUnder(x, y, along = null) {
    const surface = view?.surfaceRect();
    if (!surface) return null;
    const boxes = view.barBoxes();
    const inside = (box, py) =>
      x - surface.left >= box.x &&
      x - surface.left < box.x + box.width &&
      py - surface.top >= box.y &&
      py - surface.top < box.y + box.height;
    const hit =
      along == null
        ? boxes.find((b) => inside(b.real, y))
        : (boxes.find((b) => inside(b.staff, y)) ?? boxes.find((b) => inside(b.real, along)));
    return hit?.bar ?? null;
  }

  // In the scroller's scroll space, placed again after every render and loop change.
  let handles = $state(null);
  let pickBox = $state(null);
  $effect(() => {
    void renderTick;
    void loopTick;
    void pickStart;
    void looping;
    void notes.editMode;
    void gigMode;
    untrack(placeLoopMarks);
  });

  function placeLoopMarks() {
    const surface = view?.surfaceRect();
    if (!scroller || !surface || !looping || notes.editMode || gigMode) {
      handles = null;
      pickBox = null;
      return;
    }
    const boxes = view.barBoxes();
    const sr = scroller.getBoundingClientRect();
    const ox = surface.left - sr.left + scroller.scrollLeft;
    const oy = surface.top - sr.top + scroller.scrollTop;
    const boxOf = (bar) => boxes.find((b) => b.bar === bar)?.real ?? null;
    const pick = pickStart != null ? boxOf(pickStart) : null;
    pickBox = pick
      ? { bar: pickStart, left: ox + pick.x, top: oy + pick.y, width: pick.width, height: pick.height }
      : null;
    const edges = view.loopEdges();
    const place = (edge) => {
      const box = edge && boxOf(edge.bar);
      return box ? { bar: edge.bar, x: ox + box.x + edge.at * box.width, top: oy + box.y, height: box.height } : null;
    };
    handles = edges ? { start: place(edges.start), end: place(edges.end) } : null;
  }

  // A bar at a time, never past the other end.
  let dragging = $state(null);
  let dragAlong = null;

  function grabHandle(which, e) {
    if (!loopBars) return;
    e.preventDefault();
    e.stopPropagation();
    dragging = which;
    const r = e.currentTarget.parentElement.getBoundingClientRect();
    dragAlong = r.top + r.height / 2;
    e.currentTarget.setPointerCapture?.(e.pointerId);
  }

  function dragHandle(e) {
    if (!dragging || !loopBars) return;
    const bar = barUnder(e.clientX, e.clientY, dragAlong);
    if (bar == null) return;
    if (dragging === "start") view?.moveLoopEnd("start", Math.min(bar, loopBars.end));
    else view?.moveLoopEnd("end", Math.max(bar, loopBars.start));
  }

  function dropHandle() {
    dragging = null;
    dragAlong = null;
  }

  // The bars, or the bar a first tap chose.
  let loopSub = $derived(
    pickStart != null
      ? `From bar ${pickStart}`
      : loopBars
        ? loopBars.start === loopBars.end
          ? `Bar ${loopBars.start}`
          : `Bars ${loopBars.start}–${loopBars.end}`
        : null,
  );
  const uid = $props.id();

  // A bpm only when the score states its tempo at the start.
  let tempoKnown = $derived(scoreTempoFrom === "start" && scoreTempo != null);
  // What the click may call the score's tempo; see the Metronome mounts.
  let clickTempoSource = $derived(
    scoreTempoFrom !== "start" ? "default" : staffSource === "extracted" ? "transcribed" : "marked",
  );

  // The MIDI the renderer plays from (#270), saved without a server round trip.
  // Filename rules are in filename.js.
  function downloadMidi() {
    midiError = "";
    const made = midiDownload(() => view?.exportMidi());
    if (made.error) {
      midiError = made.error;
      return;
    }
    saveBlob(new Blob([made.bytes], { type: "audio/midi" }), made.filename);
  }

  function setLadder(on) {
    ladder = on;
    if (!ladder) return;
    // A target at or below the start would quit at once.
    if (ladderTarget <= ladderStart) ladderTarget = Math.min(200, ladderStart + ladderStep);
    looping = true;
    view?.setLooping(true);
    climbFromTheBottom();
  }

  function climbFromTheBottom() {
    climb = freshClimb();
    speed = rungs[0] / 100;
    view?.setSpeed(speed);
  }

  // From the loop card, already in range (LADDER_LIMITS); the start's floor of 13
  // is the synth's: lower plays faster than the readout says.
  function setLadderField(name, value) {
    if (name === "start") ladderStart = value;
    else if (name === "step") ladderStep = value;
    else if (name === "target") ladderTarget = value;
    else if (name === "passes") ladderPasses = value;
    if (ladder) climbFromTheBottom();
  }

  // Shortcuts (#92). "S" steps through the speed presets, wrapping.
  function cycleSpeed() {
    const at = SPEEDS.indexOf(speed);
    applySpeed(SPEEDS[(at + 1 + SPEEDS.length) % SPEEDS.length] ?? SPEEDS[0]);
  }

  // "T" cycles the staff theme, the same write chooseTheme() makes.
  function cycleTheme() {
    const at = STAFF_THEMES.indexOf(settings.staff_theme);
    const next = STAFF_THEMES[(at + 1 + STAFF_THEMES.length) % STAFF_THEMES.length] ?? STAFF_THEMES[0];
    saveTheme(next);
  }

  // As Metronome.svelte's toggle() does with a supplied `control`
  // (ownsClick={false}). Nothing to prime from a key: Play starts the audio here.
  function toggleMetronome() {
    metronome = !metronome;
    view?.metronome?.setEnabled(metronome);
  }

  // Space activates a focused button, which isTypingTarget doesn't cover, and
  // this window listener would otherwise swallow that click and toggle playback.
  function isButtonLikeTarget(el) {
    const tag = el?.tagName;
    return tag === "BUTTON" || el?.getAttribute?.("role") === "button";
  }

  // The single-key transport (#92): only when `active`, with no Ctrl or Meta,
  // no text field focused, and not on a key the focused element owns.
  function onKey(e) {
    if (!active) return;
    if (isTypingTarget(e.target)) return;
    // See the session's undoKey.
    if (notes.undoKey(e)) return;
    // Never take a browser or OS shortcut. Alt passes: #92's Alt+A/D fine-tempo
    // keys aren't wired, since speed here is a multiplier with no bpm to step.
    if (hasCommandModifier(e)) return;
    // A radio group moves its own choice with the arrows.
    if (/^(Arrow|Home$|End$)/.test(e.key) && e.target?.closest?.('[role="radiogroup"]')) return;
    if (e.repeat && e.key !== "ArrowLeft" && e.key !== "ArrowRight" && e.key !== "ArrowUp" && e.key !== "ArrowDown") {
      // Repeat only for the arrows (cursor steps, loop nudges); a repeated toggle
      // is noise.
      return;
    }
    // The note editor's keys first (#186); see the session's handleKey.
    if (notes.handleKey(e)) return;
    switch (e.key) {
      case " ":
        // A focused button owns Space (isButtonLikeTarget). Return before
        // preventDefault(), which would suppress the button's own activation.
        if (isButtonLikeTarget(e.target)) return;
        // Always, even before transportReady: Space would scroll the page and
        // Backspace could navigate history. PdfViewer's onKey does the same.
        e.preventDefault();
        if (transportReady) playPause();
        return;
      case "Backspace":
        e.preventDefault();
        if (transportReady) stop();
        return;
      case "ArrowLeft":
      case "ArrowRight": {
        e.preventDefault();
        if (!transportReady) return;
        const dir = e.key === "ArrowRight" ? 1 : -1;
        if (e.shiftKey) view?.nudgeLoopBoundary(dir);
        else view?.moveCursorBeat(dir);
        return;
      }
      case "ArrowUp":
      case "ArrowDown": {
        e.preventDefault();
        if (!transportReady) return;
        view?.moveCursorBar(e.key === "ArrowDown" ? 1 : -1);
        return;
      }
      case "l":
      case "L":
        toggleLoop();
        return;
      case "s":
      case "S":
        cycleSpeed();
        return;
      case "n":
      case "N":
        toggleMetronome();
        return;
      case "c":
      case "C":
        toggleCountIn();
        return;
      case "t":
      case "T":
        cycleTheme();
        return;
      case "1":
      case "2":
      case "3":
        setProfile(["score", "tab", "scoretab"][Number(e.key) - 1]);
        return;
      default:
        return;
    }
  }
</script>

{#snippet staffOptions()}
    <!-- The facts strip: the piece as read off its staff, and how it is drawn. -->
    <div class="toolbar">
      {#if facts}
        <ul class="facts" aria-label="About this score">
          {#if tuningLabel(facts.tuning)}
            <li class="fact fact-tuning">
              <Icon name="fretboard" size={16} />
              {tuningLabel(facts.tuning)}
            </li>
          {/if}
          {#if capoLabel(facts.capo)}
            <li class="fact fact-capo">{capoLabel(facts.capo)}</li>
          {/if}
          {#if facts.numerator}
            <li class="fact fact-meter">{facts.numerator}/{facts.denominator}</li>
          {/if}
          <li class="fact fact-tempo">
            {#if scoreTempoFrom === "start" && scoreTempo != null}
              {#if staffSource === "extracted"}
                <!-- Lifted off a scanned page: the app's mark for what is unverified. -->
                <span class="mark" aria-hidden="true">●</span>
                <span class="visually-hidden">Unverified, transcribed rather than printed:</span>
              {/if}
              <Icon name="crotchet" size={18} fill="currentColor" label="Quarter note" />
              = {scoreTempo}
            {:else}
              No tempo marked
            {/if}
          </li>
          <li class="fact fact-bars">{barsLabel(facts.bars)}</li>
          {#if playFacts?.toCheck > 0 && playFacts?.proofHref}
            <li class="fact">
              <a class="fact-to-check" href={playFacts.proofHref}>
                <StatusMark status="to_check" size={12} decorative />
                {barsLabel(playFacts.toCheck)} to check
              </a>
            </li>
          {/if}
        </ul>
      {/if}
      <div class="view-controls">
        {#if profileOptions?.length}
          <!-- The key goes in the title and aria-keyshortcuts, never the text:
            toolbar-responsive.spec.js matches each option's exact text. -->
          <Segmented
            label="Staff"
            class="seg"
            controlled
            focusOnPress={false}
            value={profile}
            onchange={setProfile}
            options={PROFILE_LABELS.map(([value, label], i) => ({
              value,
              label,
              title: `${label} (${i + 1})`,
              keys: String(i + 1),
              class: profile === value ? "on" : "",
            })).filter((o) => profileOptions.includes(o.value))}
          />
        {/if}
        <select
          class="theme-picker"
          value={settings.staff_theme}
          onchange={chooseTheme}
          title="Staff theme (T)"
          aria-label="Staff theme"
          aria-keyshortcuts="T"
        >
          {#each STAFF_THEMES as t}
            <option value={t}>{STAFF_THEME_LABELS[t]}</option>
          {/each}
        </select>
        {#if notes.canEditNotes()}
          <button
            class="edit-toggle"
            class:on={notes.editMode}
            onclick={toggleEdit}
            title="Correct notes on the staff — click a note, then change its fret, string or duration"
          >
            <Icon name="pencil" size={16} />
            <span class="control-label">{notes.editMode ? "Done editing" : "Edit notes"}</span>
          </button>
        {/if}
        <!-- Disabled by the same signal as the "nothing drawable" notice, and by
          loadError. -->
        <button
          class="midi-download"
          disabled={!profileOptions?.length || !!loadError}
          onclick={downloadMidi}
          title="Download this score's MIDI, as the renderer plays it — bends approximated as pitch-bend events; not a re-engraving of the score"
        >
          <Icon name="download" size={16} />
          <span class="control-label">Download MIDI</span>
        </button>
      </div>
    </div>
{/snippet}


<svelte:window onkeydown={onKey} />

<div
  class="wrap"
  data-editor-available={notes.canEditNotes()}
  data-editor-active={notes.editMode}
  data-editor-error={notes.editError || null}
  data-editor-warn={notes.editWarn || null}
  data-editor-conflict={notes.saveConflict ? (notes.saveConflict.source ?? "gone") : null}
  data-editor-selected={notes.selectedOrdinal}
  data-editor-selected-extent={notes.selExtent}
  data-editor-selected-count={notes.selectedOrdinal != null ? notes.selRange.length : null}
  data-editor-selected-ordinals={notes.selectedOrdinal != null ? notes.selRange.join(",") : null}
  data-editor-selected-fret={notes.selFret}
  data-editor-selected-string={notes.selString}
  data-editor-selected-type={notes.selType}
  data-editor-selected-dots={notes.selectedOrdinal != null ? notes.selDots : null}
  data-editor-selected-tie-start={notes.selectedOrdinal != null ? notes.selTieStart : null}
  data-editor-selected-tie-stop={notes.selectedOrdinal != null ? notes.selTieStop : null}
  data-editor-selected-midi={notes.selMidi}
  data-editor-selected-step={notes.selStep}
  data-editor-selected-alter={notes.selectedOrdinal != null && notes.selAlter != null ? notes.selAlter : null}
  data-editor-selected-accidental={notes.selAccidental}
  data-editor-selected-note-id={notes.selNoteId}
  data-editor-selected-voice={notes.selVoice}
  data-editor-selected-onset={notes.selOnset}
  data-editor-render-voice={notes.selRenderVoice}
  data-editor-divergence-ok={notes.editMode ? notes.divergenceOk : null}
  data-editor-dirty={notes.dirty}
  data-editor-can-undo={notes.undoStack.length > 0}
  data-editor-can-redo={notes.redoStack.length > 0}
  data-editor-selected-rest={notes.selectedRest?.restOrdinal}
  data-editor-selected-rest-voice={notes.selectedRest?.voice}
  data-editor-selected-rest-duration={notes.selectedRest?.duration}
  data-editor-selected-rest-type={notes.selectedRest?.type}
  data-editor-selected-rest-dots={notes.selectedRest ? notes.selDots : null}
  data-editor-selected-rest-string={notes.selectedRest ? notes.selRestString : null}
  data-editor-bar-index={notes.selBar?.index}
  data-editor-bar-number={notes.selBar?.number}
  data-editor-bar-count={notes.selBar?.count}
  data-editor-bar-fifths={notes.selBar?.fifths}
  data-editor-bar-beats={notes.selBar?.beats}
  data-editor-bar-beat-type={notes.selBar?.beatType}
  data-count-in-lead={precountLead}
>
  {#if gigMode}
    <!-- Perform: the staff alone and a floating bar of big touch targets, so
      playback and the way out work without a keyboard. -->
    <div class="gig-hud">
      <button
        class="hud-stop"
        disabled={!transportReady}
        onclick={stop}
        aria-label="Stop — back to the start"
        title="Stop — back to the start (Backspace)"
        aria-keyshortcuts="Backspace"
      >
        <Icon name="skip-back" size={24} />
      </button>
      <button
        class="primary hud-play"
        disabled={!transportReady}
        aria-busy={sound === "loading"}
        onclick={playPause}
        title="Play or pause (Space)"
        aria-keyshortcuts="Space"
      >
        <Icon name={playing || precounting ? "pause" : "play"} size={24} fill="currentColor" />
        <span class="hud-play-label">{playing || precounting ? "Pause" : "Play"}</span>
      </button>
      <span class="hud-position" role="group" aria-label="Bar and beat">
        <span class="hud-figure">{position?.bar ?? 1}</span><span class="hud-beat">· {position?.beat ?? 1}</span>
      </span>
      {#if metronome && metronomeTempo != null}
        <!-- Gig mode keeps the click's readout but not its controls, which are set
          before entering it. -->
        <span class="metronome-indicator" title="Metronome, clicks per minute">♩ {metronomeTempo}</span>
      {/if}
      <GigWalk walk={setlistWalk} />
      {#if practiceLabel}
        <button class="practice-indicator" onclick={onStopPractice} title="Stop practice timer">
          <span class="practice-dot" aria-hidden="true"></span>
          {practiceLabel}
        </button>
      {/if}
      <button
        class="hud-leave"
        onclick={onToggleGig}
        aria-label="Leave Perform"
        title="Leave Perform (Esc)"
        aria-keyshortcuts="Escape"
      >
        <Icon name="minimize" size={22} />
      </button>
    </div>
  {:else}
    {#if !compact}{@render staffOptions()}{/if}
  {/if}

  {#if loadError}
    <p class="error">{loadError}</p>
    {#if fileRetry}
      <div class="retry"><Button size="sm" onclick={retryFile}>Try again</Button></div>
    {/if}
  {/if}

  {#if midiError && !gigMode}
    <p class="error midi-error" role="status">{midiError}</p>
  {/if}
  {#if themeError && !gigMode}
    <p class="error theme-error" role="status">{themeError}</p>
  {/if}

  {#if profileOptions && profileOptions.length === 0}
    <!-- Nothing drawable; the staff area stays in the DOM, hidden, for view.js's
      `host` binding. -->
    <p class="notice">
      {tabWithheldCount > 0 ? tabWithheldMessage(tabWithheldCount) : UNRENDERABLE_MESSAGE}
    </p>
  {/if}

  {#if notes.editError && !notes.editMode}
    <!-- enterEdit() sets editError and returns before editMode turns on, so the
      panel below never shows it (#226). -->
    <p class="error">{notes.editError}</p>
  {/if}

  {#if notes.editMode}
    <NoteEditPanel session={notes} />
  {/if}

  <!-- A click selects a note by its head; the keyboard twin is the session's
    handleKey (#186). Focusable, so the staff scrolls from the keyboard. -->
  <!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions, a11y_no_noninteractive_tabindex, a11y_no_noninteractive_element_interactions -->
  <div
    class="score-scroll"
    role="region"
    aria-label="Staff"
    tabindex="0"
    class:hidden={profileOptions?.length === 0}
    class:editing={notes.editMode}
    class:loop-arming={loopArming}
    data-loop-arming={loopArming || null}
    style:--dock-cards={gigMode ? null : `${dockCardsHeight}px`}
    bind:this={scroller}
    bind:clientHeight={staffRoom}
    onclick={onStaffClick}
    onpointerdown={onStaffPointerDown}
    onmousedowncapture={swallowMadeUpMouse}
    onmouseupcapture={swallowMadeUpMouse}
    {@attach longPress({ onPress: armLoop, enabled: () => !loopArming })}
  >
    <div class="at-host" bind:this={host}></div>
    {#if proof && !gigMode}
      <ProofLayer
        {view}
        {scroller}
        {host}
        {renderTick}
        {proof}
        interactive={!notes.editMode}
        readOnly={proofReadOnly}
        crop={proofCrop}
        onAnswer={onProofAnswer}
        onFix={fixBar}
      />
    {/if}
    {#if loopAnchor}
      <div
        class="loop-anchor"
        style="left:{loopAnchor.left}px; top:{loopAnchor.top}px; width:{loopAnchor.width}px; height:{loopAnchor.height}px;"
      ></div>
    {/if}
    {#if pickBox}
      <!-- The bar tapped first, waiting for the tap that ends the loop. -->
      <div
        class="loop-pick"
        data-bar={pickBox.bar}
        style="left:{pickBox.left}px; top:{pickBox.top}px; width:{pickBox.width}px; height:{pickBox.height}px;"
      ></div>
    {/if}
    {#if handles}
      <!-- The loop's two ends. Hidden from the keyboard, which has the card's − and +. -->
      {#each ["start", "end"] as which (which)}
        {@const h = handles[which]}
        {#if h}
          <div
            class="loop-handle {which}"
            class:dragging={dragging === which}
            data-bar={h.bar}
            data-gesture-ignore
            aria-hidden="true"
            style="left:{h.x}px; top:{h.top}px; height:{h.height}px;"
          >
            <span class="handle-flag">{h.bar}</span>
            <span
              class="handle-grip"
              onpointerdown={(e) => grabHandle(which, e)}
              onpointermove={dragHandle}
              onpointerup={dropHandle}
              onpointercancel={dropHandle}
            ></span>
          </div>
        {/if}
      {/each}
    {/if}
    <NoteSelectionMarks session={notes} />
  </div>

  {#if !gigMode}
    <!-- The transport, with its cards floating above it over the staff. -->
    <div class="dock" class:hidden={profileOptions?.length === 0}>
      <!-- No taller than the staff: the loop card scrolls inside itself. -->
      <div
        class="dock-cards"
        bind:clientHeight={dockCardsHeight}
        style:max-height={staffRoom ? `${staffRoom}px` : null}
      >
        {#if loopArming}
          <div class="loop-arming-hint" role="status">
            <span>Drag to where the loop ends</span>
            <button onclick={cancelLoopArming}>Cancel</button>
          </div>
        {/if}
        {#if looping}
          <LoopCard
            bars={loopBars}
            {pickStart}
            barCount={facts?.bars ?? 0}
            onNudge={nudgeLoop}
            {countIn}
            {countInBars}
            onCountIn={setCountInLength}
            {ladder}
            onLadder={setLadder}
            {ladderStart}
            {ladderStep}
            {ladderTarget}
            {ladderPasses}
            onLadderField={setLadderField}
            {rungs}
            {climb}
            tempo={scoreTempoFrom === "start" ? scoreTempo : null}
            open={loopCardOpen}
            onToggleOpen={() => (loopCardOpen = !loopCardOpen)}
            onLoopBar={loopReadoutBar}
            readoutBar={position?.bar ?? 1}
          />
        {/if}
        <!-- tempoSource: see the toggle's mount below. -->
        <div class="click-card">
          <Metronome
            part="controls"
            ownsClick={false}
            control={view?.metronome ?? null}
            bind:enabled={metronome}
            tempo={metronomeTempo}
            limit={metronomeLimit}
            proportionBase={true}
            baseTempoLabel={scoreTempo}
            tempoSource={clickTempoSource}
            tempoElsewhere={scoreTempoFrom === "later"}
            bind:mode={metronomeMode}
            bind:proportion={metronomeProportion}
            bind:bpm={metronomeBpm}
            compact={true}
          />
        </div>
      </div>

      <div class="player" role="group" aria-label="Player">
        <div class="transport-main">
          <button
            class="stop"
            disabled={!transportReady}
            onclick={stop}
            aria-label="Stop — back to the start"
            title="Stop — back to the start (Backspace)"
            aria-keyshortcuts="Backspace"
          >
            <Icon name="skip-back" size={26} />
          </button>
          <button
            class="primary play"
            disabled={!transportReady}
            aria-busy={sound === "loading"}
            onclick={playPause}
            title="Play or pause (Space)"
            aria-keyshortcuts="Space"
          >
            <Icon name={playing || precounting ? "pause" : "play"} size={32} fill="currentColor" />
            <span class="visually-hidden">{playing || precounting ? "Pause" : "Play"}</span>
          </button>
          <div class="readout position" data-bar={position?.bar ?? 1} data-beat={position?.beat ?? 1}>
            <span class="readout-figures">
              <span class="readout-big">{position?.bar ?? 1}</span><span class="readout-small">{` · ${position?.beat ?? 1}`}</span>
            </span>
            <span class="readout-caption">Bar · beat</span>
          </div>
          <span class="play-sound" class:quiet={sound === "idle" || sound === "ready"} role="status" data-sound={sound}>
            {#if sound === "loading"}
              Loading sound…
            {:else if sound === "failed"}
              The sound couldn't be loaded. Press play to try again.
            {/if}
          </span>
        </div>

        <div class="tempo">
          <button
            class="tempo-step slower"
            disabled={speed <= SPEED_MIN}
            onclick={() => nudgeSpeed(-1)}
            aria-label="Slower"
            title="Slower, by 5% of the score's tempo"
          >
            <Icon name="minus" size={24} />
          </button>
          <!-- A select laid over the tempo figure offers the preset speeds. -->
          <label class="readout tempo-readout">
            <span class="readout-figures">
              <span class="readout-big">{tempoKnown ? playedBpm(scoreTempo, speed) : `${speedPercent(speed)}%`}</span>
            </span>
            <span class="readout-caption">{tempoKnown ? `bpm · ${speedPercent(speed)}%` : "speed"}</span>
            <select
              class="speed"
              value={speed}
              onchange={setSpeed}
              title="Playback speed (S)"
              aria-label="Playback speed"
              aria-keyshortcuts="S"
            >
              {#if !SPEEDS.includes(speed)}
                <!-- The ladder and − + step to speeds between the presets. -->
                <option value={speed}>{speedPercent(speed)}%</option>
              {/if}
              {#each SPEEDS as s}
                <option value={s}>{speedPercent(s)}%</option>
              {/each}
            </select>
          </label>
          <button
            class="tempo-step faster"
            disabled={speed >= SPEED_MAX}
            onclick={() => nudgeSpeed(1)}
            aria-label="Faster"
            title="Faster, by 5% of the score's tempo"
          >
            <Icon name="plus" size={24} />
          </button>
        </div>

        <div class="practice">
          <button
            class="toggle loop-toggle"
            class:on={looping}
            aria-pressed={looping}
            aria-label="Loop"
            aria-describedby={loopSub ? `${uid}-loop-sub` : undefined}
            onclick={toggleLoop}
            title="Loop playback (L) — tap a bar, then another, or drag across bars on the score"
            aria-keyshortcuts="L"
          >
            <Icon name="repeat" size={20} />
            <!-- Always named "Loop"; what it is set to is its description. -->
            <span class="toggle-text">
              <span class="toggle-name">Loop</span>
              {#if loopSub}
                <span class="toggle-sub" id="{uid}-loop-sub">{` ${loopSub}`}</span>
              {/if}
            </span>
          </button>
          {#if looping}
            <!-- On a short screen the loop strip isn't drawn; this opens its card. -->
            <IconButton
              icon="chevron-down"
              size="sm"
              variant="boxed"
              class="loop-card-open"
              label="Loop settings"
              aria-expanded={loopCardOpen}
              onclick={() => (loopCardOpen = !loopCardOpen)}
            />
          {/if}
          <button
            class="toggle count-in-toggle"
            class:on={countIn}
            aria-pressed={countIn}
            aria-label="Count-in"
            aria-describedby={countIn ? `${uid}-count-in-sub` : undefined}
            onclick={toggleCountIn}
            title="Count-in before playback starts (C)"
            aria-keyshortcuts="C"
          >
            <Icon name="clock" size={20} />
            <span class="toggle-text">
              <span class="toggle-name">Count-in</span>
              {#if countIn}
                <span class="toggle-sub" id="{uid}-count-in-sub">{` ${countInBars === 2 ? "2 bars" : "1 bar"}`}</span>
              {/if}
            </span>
          </button>
          <!-- The metronome (#97) on this score's tempo; it shares the card above's
            settings through bindings. -->
          <Metronome
            part="toggle"
            label="Click"
            ownsClick={false}
            control={view?.metronome ?? null}
            bind:enabled={metronome}
            tempo={metronomeTempo}
            limit={metronomeLimit}
            proportionBase={true}
            baseTempoLabel={scoreTempo}
            tempoSource={clickTempoSource}
            tempoElsewhere={scoreTempoFrom === "later"}
            bind:mode={metronomeMode}
            bind:proportion={metronomeProportion}
            bind:bpm={metronomeBpm}
            compact={true}
            keyHint="N"
          />
          {#if hasDetails}
            <span class="details-open-wrap">
              <IconButton
                icon={compact ? "more" : "info"}
                variant="boxed"
                label={compact
                  ? `More: the staff's options and notes${detailsWarn ? ", with warnings" : ""}`
                  : detailsWarn
                    ? "Notes and warnings"
                    : "Notes"}
                class="details-open"
                aria-haspopup="dialog"
                onclick={() => (detailsOpen = true)}
              />
              {#if detailsWarn}<span class="details-warn" aria-hidden="true"></span>{/if}
            </span>
          {/if}
        </div>
      </div>
    </div>
    {#if hasDetails}
      <Sheet
        bind:open={detailsOpen}
        title={compact ? "Staff options and notes" : detailsWarn ? "Notes and warnings" : "Notes"}
        class="details-sheet"
      >
        {@render details?.()}
        {#if compact}{@render staffOptions()}{/if}
      </Sheet>
    {/if}
  {:else if loopArming}
    <div class="loop-arming-hint gig" role="status">
      <span>Drag to where the loop ends</span>
      <button onclick={cancelLoopArming}>Cancel</button>
    </div>
  {/if}
</div>

<style>
  .wrap {
    position: relative;
    flex: 1;
    min-height: 0;
    display: flex;
    flex-direction: column;
    /* The transport and facts strip lay out by the staff's room (half the window
      beside a PDF; less height under warnings), never by their content. */
    container: player / size;
  }

  .visually-hidden {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip-path: inset(50%);
    white-space: nowrap;
  }

  /* ---------------------------------------------------------- facts strip
    Wraps a row onto a second line rather than shrinking a control. */
  .toolbar {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: var(--space-2) var(--space-4);
    padding: var(--space-2) var(--space-4);
    border-bottom: 1px solid var(--line);
    background: var(--bg-raised);
  }

  /* One row, swiped along when it runs long. */
  .facts {
    display: flex;
    align-items: center;
    flex-wrap: nowrap;
    gap: var(--space-1) var(--space-5);
    flex: 1 1 0;
    min-width: 240px;
    overflow-x: auto;
    scrollbar-width: none;
    margin: 0;
    padding: 0;
    list-style: none;
    font-size: var(--text-md);
    font-weight: var(--weight-medium);
    color: var(--ink);
  }

  .fact {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
    white-space: nowrap;
    font-variant-numeric: var(--figures-readout);
  }

  .fact-tuning :global(.ui-icon) {
    color: var(--ink-dim);
  }

  /* A meter, a tempo and a count of bars read as one group, as in print. */
  .fact-meter {
    padding-left: var(--space-5);
    border-left: 1px solid var(--line);
  }

  .fact-tempo .mark {
    font-size: 9px;
    color: var(--ink-dim);
  }

  .fact-to-check {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
    min-height: var(--target-sm);
    padding: 0 var(--space-3);
    border-radius: var(--radius-sm);
    color: var(--ink);
    font-weight: var(--weight-semibold);
  }

  .fact-to-check:hover {
    background: var(--surface);
  }

  .fact-to-check:focus-visible {
    outline: 2px solid var(--focus-ring);
    outline-offset: 2px;
  }

  .view-controls {
    display: flex;
    flex: none;
    align-items: center;
    flex-wrap: wrap;
    gap: var(--space-2);
    margin-left: auto;
  }

  .view-controls > button,
  .view-controls > select {
    flex-shrink: 0;
    min-height: var(--target-sm);
    border-color: var(--control-line);
    border-radius: var(--radius-sm);
  }

  .view-controls > button {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
    padding: 0 var(--space-3);
    font-weight: var(--weight-semibold);
  }

  .view-controls > button:focus-visible,
  .view-controls > select:focus-visible {
    outline: 2px solid var(--focus-ring);
    outline-offset: 2px;
  }

  /* Short of a wide screen, Edit notes and Download MIDI are icons, still named
    for a screen reader. */
  @container player (max-width: 1240px) {
    .view-controls > button {
      width: var(--target-sm);
      padding: 0;
      justify-content: center;
    }

    .view-controls .control-label {
      position: absolute;
      width: 1px;
      height: 1px;
      overflow: hidden;
      clip-path: inset(50%);
      white-space: nowrap;
    }
  }

  /* A phone: facts on one swipeable line, controls on one under it. */
  @container player (max-width: 600px) {
    .toolbar {
      padding: var(--space-2) var(--space-3);
    }

    .facts {
      flex: 1 1 100%;
      gap: var(--space-1) var(--space-4);
      font-size: var(--text-sm);
    }

    .fact-meter {
      padding-left: var(--space-4);
    }

    .view-controls {
      margin-left: 0;
      flex-wrap: nowrap;
    }

    .view-controls > select {
      max-width: 120px;
      font-size: var(--text-sm);
    }

    .view-controls :global(.seg .ui-segment) {
      height: 32px;
      padding: 0 var(--space-3);
    }
  }

  /* ---------------------------------------------------------- transport */
  .dock {
    position: relative;
    z-index: 4;
    flex: none;
  }

  .dock.hidden {
    display: none;
  }

  /* Floating over the staff's foot so opening one never resizes the page; the
    scroller gets the same room at its end. */
  .dock-cards {
    position: absolute;
    left: 0;
    right: 0;
    bottom: 100%;
    display: flex;
    flex-direction: column;
    align-items: flex-end;
    gap: var(--space-2);
    padding: 0 var(--space-4) var(--space-3);
    pointer-events: none;
  }

  .dock-cards > :global(*) {
    pointer-events: auto;
  }

  .click-card {
    display: contents;
  }

  .click-card :global(.metronome-controls) {
    flex-shrink: 0;
    pointer-events: auto;
    gap: var(--space-2);
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--line);
    border-radius: var(--radius-lg);
    background: var(--bg-raised);
    box-shadow: var(--shadow-popover-strong);
  }

  .click-card :global(.metronome-controls select),
  .click-card :global(.metronome-controls input) {
    min-height: var(--target-sm);
    font-size: var(--text-sm);
  }

  .player {
    position: relative;
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: var(--space-3) var(--space-5);
    padding: var(--space-3) var(--space-4) calc(var(--space-3) + env(safe-area-inset-bottom));
    border-top: 1px solid var(--line);
    background: var(--bg-raised);
  }

  /* Over the player's top edge, so the row keeps its shape while it shows. */
  .play-sound {
    position: absolute;
    left: var(--space-4);
    bottom: 100%;
    padding: var(--space-1) var(--space-3);
    border-radius: var(--radius-sm) var(--radius-sm) 0 0;
    background: var(--bg-raised);
    color: var(--ink-dim);
    font-size: var(--text-sm);
  }

  .play-sound.quiet {
    padding: 0;
  }

  .transport-main,
  .tempo,
  .practice {
    display: flex;
    align-items: center;
    gap: var(--space-3);
  }

  .tempo {
    gap: var(--space-2);
    margin: 0 auto;
  }

  .practice {
    gap: var(--space-2);
  }

  .player button {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: var(--space-2);
    border: 1px solid var(--control-line);
    background: var(--surface);
    color: var(--ink);
  }

  .player button:focus-visible {
    outline: 2px solid var(--focus-ring);
    outline-offset: 2px;
  }

  .player button:disabled {
    opacity: 0.45;
    cursor: default;
  }

  .stop,
  .tempo-step {
    width: var(--target-lg);
    height: var(--target-lg);
    padding: 0;
    border-radius: var(--radius-lg);
  }

  /* The one accent on the screen: the next thing to press. */
  .player .play {
    width: var(--target-xl);
    height: var(--target-xl);
    padding: 0;
    border-radius: var(--radius-pill);
    background: var(--accent);
    border-color: var(--accent);
    color: var(--ink-on-accent);
  }

  .player .play:hover {
    background: var(--accent-strong);
    border-color: var(--accent-strong);
  }

  .readout {
    display: flex;
    flex-direction: column;
    align-items: center;
    min-width: 88px;
    line-height: 1;
  }

  .readout-figures {
    white-space: nowrap;
    font-variant-numeric: var(--figures-readout);
  }

  .readout-big {
    font-size: var(--readout-lg);
    font-weight: var(--weight-bold);
    color: var(--ink);
  }

  .readout-small {
    font-size: var(--readout-sm);
    font-weight: var(--weight-semibold);
    color: var(--ink-dim);
  }

  .readout-caption {
    margin-top: var(--space-2);
    font-size: var(--text-xs);
    font-weight: var(--weight-semibold);
    letter-spacing: var(--tracking-overline);
    text-transform: uppercase;
    color: var(--ink-dim);
    white-space: nowrap;
  }

  /* An unseen select over the figure, so a tap opens the preset speeds. */
  .tempo-readout {
    position: relative;
    min-width: 104px;
    padding: var(--space-2) var(--space-1);
    border-radius: var(--radius-md);
    cursor: pointer;
  }

  .tempo-readout:hover {
    background: var(--surface);
  }

  .tempo-readout:focus-within {
    outline: 2px solid var(--focus-ring);
    outline-offset: 2px;
  }

  .tempo-readout .speed {
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
    opacity: 0;
    cursor: pointer;
  }

  .practice .toggle,
  .practice :global(.metro-toggle) {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: var(--space-2);
    height: var(--target-lg);
    padding: 0 18px;
    border: 1px solid var(--control-line);
    border-radius: var(--radius-lg);
    background: var(--surface);
    color: var(--ink);
    font: var(--weight-semibold) var(--text-md) / 1 var(--font-ui);
    white-space: nowrap;
  }

  .toggle-text {
    display: inline-flex;
    flex-direction: column;
    align-items: flex-start;
    gap: 2px;
    line-height: 1.1;
  }

  .toggle-sub {
    font-size: var(--text-xs);
    font-weight: var(--weight-medium);
    font-variant-numeric: var(--figures-readout);
  }

  /* Drawn only on a short screen, where the loop's strip is not. */
  .practice :global(.loop-card-open) {
    display: none;
  }

  .details-open-wrap {
    position: relative;
    display: inline-flex;
    flex: none;
  }

  /* Inside the button's corner: the dock clips what sticks out. */
  .details-warn {
    position: absolute;
    top: 7px;
    right: 7px;
    width: 9px;
    height: 9px;
    border-radius: 50%;
    background: var(--danger);
    box-shadow: 0 0 0 2px var(--surface);
    pointer-events: none;
  }

  .practice :global(.metro-toggle:focus-visible) {
    outline: 2px solid var(--focus-ring);
    outline-offset: 2px;
  }

  .practice .toggle.on,
  .practice :global(.metro-toggle.on) {
    background: var(--chip-on-bg);
    border-color: var(--chip-on-line);
    color: var(--chip-on-ink);
  }

  /* Narrower than a tablet: the toggles share a row of their own. */
  @container player (max-width: 980px) {
    .practice {
      flex: 1 1 100%;
      order: 3;
    }

    .practice .toggle,
    .practice :global(.metro-toggle) {
      flex: 1 1 0;
    }

    .tempo {
      margin: 0 0 0 auto;
    }
  }

  /* A phone: smaller thumb-sized targets, the transport's halves in one row
    above the toggles. */
  @container player (max-width: 560px) {
    .player {
      gap: var(--space-2) var(--space-3);
      padding-left: var(--space-3);
      padding-right: var(--space-3);
    }

    .transport-main {
      gap: var(--space-2);
    }

    .transport-main,
    .tempo {
      gap: 6px;
    }

    /* 44px, the least a fingertip is given anywhere here. */
    .stop,
    .tempo-step {
      width: 44px;
      height: 44px;
      border-radius: var(--radius-md);
    }

    .player .play {
      width: 60px;
      height: 60px;
    }

    .readout {
      min-width: 48px;
    }

    .tempo-readout {
      min-width: 60px;
      padding: var(--space-1) 0;
    }

    .readout-big {
      font-size: var(--readout-sm);
    }

    .readout-small {
      font-size: var(--text-lg);
    }

    .readout-caption {
      letter-spacing: 0.06em;
    }

    .practice .toggle,
    .practice :global(.metro-toggle) {
      height: var(--target-md);
      padding: 0 var(--space-2);
      font-size: var(--text-sm);
    }
  }

  /* A short screen: the transport stays one row of 44px targets, captions for
    screen readers only. */
  @container player (max-height: 640px) {
    .player {
      flex-wrap: nowrap;
      gap: var(--space-2) var(--space-3);
      padding: var(--space-2) var(--space-3) calc(var(--space-2) + env(safe-area-inset-bottom));
    }

    .transport-main,
    .tempo {
      gap: 6px;
    }

    .tempo {
      margin: 0 auto;
    }

    .practice {
      flex: none;
      order: 0;
    }

    .stop,
    .tempo-step {
      width: 44px;
      height: 44px;
      border-radius: var(--radius-md);
    }

    .player .play {
      width: 52px;
      height: 52px;
    }

    .readout {
      min-width: 52px;
    }

    .tempo-readout {
      min-width: 60px;
      padding: var(--space-1) 0;
    }

    .readout-big {
      font-size: var(--readout-sm);
    }

    .readout-small {
      font-size: var(--text-lg);
    }

    .readout-caption,
    .toggle-sub {
      position: absolute;
      width: 1px;
      height: 1px;
      overflow: hidden;
      clip-path: inset(50%);
      white-space: nowrap;
    }

    .practice .toggle,
    .practice :global(.metro-toggle) {
      flex: none;
      height: 44px;
      padding: 0 var(--space-3);
      border-radius: var(--radius-md);
      font-size: var(--text-sm);
    }
  }

  /* The folded loop strip would cover the bars to tap on a staff this short; the
    toggle beside Loop opens the card, and Loop shows its setting. */
  @container player (max-height: 640px) {
    .dock-cards :global(.loop-card:not(.open)) {
      display: none;
    }

    .practice :global(.loop-card-open) {
      display: inline-grid;
      width: 44px;
      height: 44px;
    }

    .tempo-readout {
      display: flex;
      flex-direction: column;
      justify-content: center;
      min-height: 44px;
    }
  }

  @container player (max-height: 640px) and (min-width: 761px) {
    .loop-toggle .toggle-sub {
      position: static;
      width: auto;
      height: auto;
      overflow: visible;
      clip-path: none;
    }

    .loop-toggle .toggle-text {
      flex-direction: row;
      align-items: baseline;
      gap: var(--space-1);
    }
  }

  @container player (max-height: 640px) and (max-width: 760px) {
    .practice .toggle,
    .practice :global(.metro-toggle) {
      width: 44px;
      padding: 0;
    }

    .toggle-text {
      position: absolute;
      width: 1px;
      height: 1px;
      overflow: hidden;
      clip-path: inset(50%);
      white-space: nowrap;
    }

    /* Drawn at no size, still its name. */
    .practice :global(.metro-toggle) {
      font-size: 0;
    }
  }

  /* Too narrow for one row: the toggles go under, with their words. */
  @container player (max-height: 640px) and (max-width: 520px) {
    .player {
      flex-wrap: wrap;
      row-gap: 6px;
    }

    .practice {
      flex: 1 1 100%;
      order: 3;
    }

    .practice .toggle,
    .practice :global(.metro-toggle) {
      flex: 1 1 0;
      width: auto;
      padding: 0 var(--space-2);
    }

    .toggle-text {
      position: static;
      width: auto;
      height: auto;
      overflow: visible;
      clip-path: none;
    }

    .practice :global(.metro-toggle) {
      font-size: var(--text-sm);
    }
  }

  /* Shortest, a phone sideways under the folio's header: one slim row each. */
  @container player (max-height: 360px) {
    .toolbar {
      padding: var(--space-1) var(--space-3);
    }

    .view-controls > button,
    .view-controls > select {
      min-height: 36px;
    }

    .view-controls > button {
      width: 36px;
    }

    .view-controls :global(.seg .ui-segment) {
      height: 28px;
    }

    .player {
      padding: var(--space-1) var(--space-3) calc(var(--space-1) + env(safe-area-inset-bottom));
    }

    .player .play {
      width: 44px;
      height: 44px;
    }
  }

  /* ------------------------------------------------------------- Perform */
  .gig-hud {
    position: absolute;
    z-index: 5;
    bottom: calc(var(--space-5) + env(safe-area-inset-bottom));
    left: 50%;
    transform: translateX(-50%);
    display: flex;
    align-items: center;
    justify-content: center;
    flex-wrap: wrap;
    gap: var(--space-2) var(--space-3);
    width: max-content;
    max-width: calc(100% - 2 * var(--space-4));
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--line);
    border-radius: var(--radius-xl);
    background: var(--hud-bg);
    box-shadow: var(--shadow-popover-strong);
    backdrop-filter: blur(8px);
  }

  .hud-stop,
  .hud-leave,
  .hud-play,
  .practice-indicator {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: var(--space-2);
    min-height: var(--target-lg);
    border-radius: var(--radius-lg);
    border: 1px solid var(--control-line);
    background: var(--surface);
    color: var(--ink);
    font: var(--weight-semibold) var(--text-md) / 1 var(--font-ui);
  }

  .hud-stop,
  .hud-leave {
    width: var(--target-lg);
    padding: 0;
  }

  .gig-hud .hud-play {
    min-width: 128px;
    padding: 0 var(--space-6);
    border-radius: var(--radius-pill);
    background: var(--accent);
    border-color: var(--accent);
    color: var(--ink-on-accent);
  }

  .gig-hud button:focus-visible {
    outline: 2px solid var(--focus-ring);
    outline-offset: 2px;
  }

  .hud-position {
    display: inline-flex;
    align-items: baseline;
    gap: var(--space-1);
    padding: 0 var(--space-2);
    font-variant-numeric: var(--figures-readout);
    white-space: nowrap;
  }

  .hud-figure {
    font-size: var(--readout-md);
    font-weight: var(--weight-bold);
  }

  .hud-beat {
    font-size: var(--text-lg);
    color: var(--ink-dim);
  }

  .practice-indicator {
    padding: 0 var(--space-4);
    font-variant-numeric: var(--figures-readout);
    white-space: nowrap;
  }

  .practice-dot {
    width: 10px;
    height: 10px;
    border-radius: var(--radius-pill);
    background: var(--accent);
  }

  /* See the markup. */
  .metronome-indicator {
    font-size: var(--text-md);
    font-weight: var(--weight-semibold);
    font-variant-numeric: var(--figures-readout);
    color: var(--accent-strong);
    white-space: nowrap;
  }

  @container player (max-width: 560px) {
    .hud-stop,
    .hud-leave,
    .hud-play,
    .practice-indicator {
      min-height: var(--target-md);
    }

    .hud-stop,
    .hud-leave {
      width: var(--target-md);
    }

    .gig-hud .hud-play {
      min-width: 96px;
      padding: 0 var(--space-4);
    }
  }

  .score-scroll {
    flex: 1;
    /* Horizontal layout is one endless system, so scroll sideways too. */
    overflow: auto;
    padding: 20px;
    /* The containing block for the marks drawn in its scroll space. */
    position: relative;
    /* The renderer's cursor is at z-index 1000; isolated here so the marks can
      sit above it without anything outside outbidding it. */
    isolation: isolate;
  }

  .score-scroll.editing {
    cursor: pointer;
  }

  /* On touch a held finger selects a loop, not text; a mouse still can. */
  @media (pointer: coarse) {
    .score-scroll {
      -webkit-touch-callout: none;
      -webkit-user-select: none;
      user-select: none;
    }
  }

  .score-scroll.loop-arming {
    touch-action: none;
  }

  .loop-anchor {
    position: absolute;
    z-index: 1;
    border: 2px solid var(--brass-bright);
    border-radius: 4px;
    pointer-events: none;
    box-sizing: border-box;
  }

  .loop-arming-hint {
    display: flex;
    align-items: center;
    gap: 10px;
    white-space: nowrap;
    background: var(--bg-raised);
    border: 1px solid var(--brass);
    border-radius: 99px;
    padding: 6px 8px 6px 16px;
    pointer-events: auto;
  }

  /* Above Perform's controls, not over them. */
  .loop-arming-hint.gig {
    position: absolute;
    z-index: 6;
    bottom: calc(120px + env(safe-area-inset-bottom));
    left: 50%;
    transform: translateX(-50%);
  }

  /* The bar a first tap chose, until the second ends the loop. */
  .loop-pick {
    position: absolute;
    z-index: 1;
    border: 2px dashed var(--staff-accent);
    border-radius: 4px;
    pointer-events: none;
  }

  /* A loop end: a line down its bars, a bar-number flag, and a grip. Only the
    grip takes presses. */
  .loop-handle {
    position: absolute;
    z-index: 2;
    width: 0;
    border-left: 3px solid var(--staff-accent);
    margin-left: -1.5px;
    pointer-events: none;
  }

  .handle-flag {
    position: absolute;
    bottom: 100%;
    left: -1.5px;
    min-width: 28px;
    padding: 3px 7px;
    border-radius: var(--radius-sm) var(--radius-sm) var(--radius-sm) 0;
    background: var(--staff-accent);
    color: var(--staff-surface);
    font: var(--weight-bold) var(--text-sm) / 1.1 var(--font-ui);
    font-variant-numeric: var(--figures-readout);
    text-align: center;
  }

  .loop-handle.end .handle-flag {
    left: auto;
    right: -1.5px;
    border-radius: var(--radius-sm) var(--radius-sm) 0 var(--radius-sm);
  }

  /* 44px to press, drawn as a fingertip-sized ring. */
  .handle-grip {
    position: absolute;
    top: 100%;
    left: -23.5px;
    width: 44px;
    height: 44px;
    pointer-events: auto;
    touch-action: none;
    cursor: ew-resize;
  }

  .handle-grip::after {
    content: "";
    position: absolute;
    top: 4px;
    left: 11px;
    width: 22px;
    height: 22px;
    box-sizing: border-box;
    border-radius: var(--radius-pill);
    border: 3px solid var(--staff-accent);
    background: var(--staff-surface);
  }

  .loop-handle.dragging .handle-grip::after {
    background: var(--staff-accent);
  }

  .edit-toggle.on {
    background: var(--chip-on-bg);
    border-color: var(--chip-on-line);
    color: var(--chip-on-ink);
  }

  /* Stays in the DOM for render/view.js's `host` binding, just not shown. */
  .score-scroll.hidden {
    display: none;
  }

  .notice {
    color: var(--ink-dim);
    text-align: center;
    margin: 32px 8px;
  }

  /* Follow the staff theme render/view.js sets as data-score-theme
    (styles/tokens.css). */
  .at-host {
    background: var(--staff-surface);
    border-radius: 6px;
    /* A reading measure for page layout; render/view.js overrides it for
      horizontal layout. */
    max-width: 1400px;
    margin: 0 auto;
    /* A margin, not padding, so the score's end scrolls out from under the
      floating cards. */
    margin-bottom: var(--dock-cards, 0px);
    padding: 24px;
    box-shadow: var(--shadow-paper);
  }

  /* The renderer creates its cursors and selection with position only and no
     colour at all - they are invisible until styled here. */
  .at-host :global(.at-cursor-bar) {
    background: var(--staff-accent);
    opacity: 0.1;
  }

  /* width is the renderer's: it writes an inline width with a matching scale
     transform, so overriding one alone breaks the cursor */
  .at-host :global(.at-cursor-beat) {
    background: var(--staff-accent);
    opacity: 0.85;
  }

  .at-host :global(.at-selection div) {
    background: var(--staff-accent);
    opacity: 0.16;
  }

  .error {
    color: var(--danger);
    text-align: center;
    margin: 8px;
  }
  .retry {
    display: flex;
    justify-content: center;
    margin: 0 8px 8px;
  }
</style>
