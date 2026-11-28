// The score view: the one place a score renderer is constructed. Transport,
// metronome, form and note editor are wired in from their modules.
import * as alphaTab from "@coderline/alphatab";
import { SCORE_THEMES } from "../score-themes.js";
import { FileLoadError } from "../score-file.js";
import { readBarBoxes, surfaceRectOf } from "./bar-boxes.js";
import { FONT_DIRECTORY, RENDER_IN_WORKER, SOUNDFONT_URL } from "./config.js";
import { artificialOrdinals, bracketArtificials } from "./artificial-harmonics.js";
import { createEditorSeam } from "./editor-seam.js";
import {
  LAYOUT_PRESETS,
  applyDisplay,
  applyTitleFonts,
  displaySettings,
  fontsFor,
  layoutForWidth,
  readScoreTheme,
} from "./layout-theme.js";
import { COMPACT_WINDOW } from "../media.svelte.js";
import { readMusicXml } from "./mxl.js";
import { applyLoadedNavigation, clearNavigation } from "./navigation.js";
import { ALL_TRACKS, SCORE_PROFILES, STAVE_PROFILE, disqualifyUnstrungTabStaves, supportedProfiles } from "./profiles.js";
import { createScoreMetronome, tempoProvenance } from "./score-metronome.js";
import { soundLoader } from "./sound.js";
import { createTransport } from "./transport.js";

// A loaded score's first staff, for the facts beside the player. The renderer
// lists a staff's strings from the highest down.
function scoreFacts(score, tracks) {
  const staff = tracks?.[0]?.staves?.[0];
  const first = score?.masterBars?.[0];
  return {
    tuning: [...(staff?.tuning ?? [])].reverse(),
    capo: staff?.capo ?? 0,
    numerator: first?.timeSignatureNumerator ?? null,
    denominator: first?.timeSignatureDenominator ?? null,
    bars: score?.masterBars?.length ?? 0,
  };
}

// Set once a page has fetched the sound - see loadSound().
let soundWanted = false;

/** Create a score view on `host`; the handle speaks Fermata's vocabulary, not
 * the renderer's. Callback arguments are noted on each option below. */
export function createScoreView(host, opts = {}) {
  const {
    scroller = null, // scrolling ancestor the playback cursor follows
    source = null, // {kind:"alphatex"|"musicxml",text} | {kind:"file",url}
    profile: initialProfile = "scoretab",
    preset: initialPreset = "desk",
    theme: initialTheme = SCORE_THEMES[0],
    transport: initialTransport = {}, // {speed, looping} to start at
    onReady = () => {}, // cursor, loop and play usable; play may still load the sound
    onSoundReady = () => {},
    onPlaying = () => {}, // (playing)
    onError = () => {}, // (message, retry): retry when refetching may fix it
    onPassComplete = () => {}, // each loop pass, and a play that ends without looping
    onLayout = () => {}, // (layout)
    onProfiles = () => {}, // (profiles, unrenderable, tabWithheldCount), once per load
    onProfileApplied = () => {}, // (profile) a render finished showing it
    onMetronomeTempo = () => {}, // (bpm, limit)
    onScoreTempo = () => {}, // (bpm, "start"|"later"|"none"), once per load
    onSourceText = () => {}, // (MusicXML text | null) of a file source, before the render
    onRendered = () => {}, // any render finished; barBoxes may have moved
    onPosition = () => {}, // ({bar, beat})
    onLoop = () => {}, // ({start, end} | null)
    onFacts = () => {}, // ({tuning, capo, numerator, denominator, bars}); tuning is MIDI, lowest string first
  } = opts;

  // The profile most recently asked for; not necessarily on screen (appliedProfile).
  let profile = SCORE_PROFILES.includes(initialProfile) ? initialProfile : "scoretab";
  // null until a score loads: nothing is known to be supported yet, so a caller
  // offers no profile button rather than offering all and walking some back.
  let scoreProfiles = null;
  // The profile the last finished render showed. setProfile() dedupes on this,
  // so a switch whose render failed can be retried.
  let appliedProfile = null;
  // Nothing drawable under any profile. The load's first render can't be
  // cancelled, so the host is hidden and that render skipped at width 0.
  let unrenderable = false;
  let preset = LAYOUT_PRESETS.includes(initialPreset) ? initialPreset : "desk";
  let theme = readScoreTheme(initialTheme);
  const fonts = fontsFor(document.documentElement);

  // The stage's width, never the host's: in horizontal layout the host grows to
  // fit the score, which would feed the layout back into itself and oscillate.
  function stageWidth() {
    const el = scroller ?? host;
    if (!el) return 0;
    const style = getComputedStyle(el);
    const padding = Number.parseFloat(style.paddingLeft) + Number.parseFloat(style.paddingRight);
    return el.clientWidth - (Number.isFinite(padding) ? padding : 0);
  }

  let layout = layoutForWidth(stageWidth(), preset);
  let renderStartedAt = 0;
  let lastRenderMs = null;
  let renderCount = 0;
  // `profile` as it was when the finishing render began.
  let renderingProfile = profile;
  // True from renderStarted to postRenderFinished. A render that throws never
  // finishes, so this stays set. Feeds data-score-render-ok only.
  let renderInFlight = false;
  // Whether the last attempted render finished; renderCount and lastRenderMs
  // advance only on success.
  let renderOk = true;
  // a queued resize render must not touch a torn-down renderer
  let destroyed = false;

  const api = new alphaTab.AlphaTabApi(host, {
    core: {
      fontDirectory: FONT_DIRECTORY,
      useWorkers: RENDER_IN_WORKER,
      // Per note, not per beat: getBeatAtPos picks the wrong voice on polyphony.
      // Always on, since changing a core setting forces a reload.
      includeNoteBounds: true,
    },
    player: {
      // No soundFont: it is fetched by loadSound(), on the first press of play.
      enablePlayer: true,
      scrollElement: scroller ?? undefined,
    },
    display: displaySettings(theme, fonts, layout, profile),
  });

  // A harmonic is marked by its bracketed fret alone, as the owner's scores
  // mark it: no "N.H." band over the tab.
  api.settings.notation.elements.set(alphaTab.NotationElement.EffectHarmonics, false);

  // On a compact window Play is the staff alone, so the score's title, credits
  // and tuning block go too (the folio header names the score).
  const compact = typeof matchMedia === "function" ? matchMedia(COMPACT_WINDOW) : null;
  const showScoreInfo = () => {
    const show = !compact?.matches;
    for (let el = alphaTab.NotationElement.ScoreTitle; el <= alphaTab.NotationElement.GuitarTuning; el++) {
      api.settings.notation.elements.set(el, show);
    }
  };
  const onCompactChange = () => {
    showScoreInfo();
    api.updateSettings();
    api.render();
  };
  showScoreInfo();
  compact?.addEventListener("change", onCompactChange);

  // Muted permanently - see metronome-engine.js's header for why alphaTab's
  // built-in click cannot be what the metronome is built from.
  api.metronomeVolume = 0;

  const metronome = createScoreMetronome(api, host, onMetronomeTempo);
  // The sound is the biggest download, so it waits for the first play; once a
  // page has fetched it, later views fetch it straight away.
  const loadSound = soundLoader(api, () => {
    soundWanted = true;
    api.loadSoundFont(SOUNDFONT_URL);
  });
  // play() declines while the sound is missing, so it is loaded first.
  function playWhenSounded() {
    if (api.isReadyForPlayback) api.play();
    else loadSound().then(() => !destroyed && api.play(), () => {});
  }

  const transport = createTransport(api, host, () => metronome.control.prime(), {
    onPosition,
    onLoop,
    play: playWhenSounded,
  });
  clearNavigation(host);

  // The next score's MusicXML, or why there is none: set by load() for
  // scoreLoaded, which can't await.
  let pendingSourceText = null;
  let pendingUnreadReason = null;

  // A MusicXML document as the next score; the loader detects the format.
  // ALL_TRACKS, or api.load() would render only the first <part>.
  function importDocument(text) {
    pendingSourceText = text;
    pendingUnreadReason = null;
    api.load(new TextEncoder().encode(text), ALL_TRACKS);
  }

  const seam = createEditorSeam(api, host, {
    isDestroyed: () => destroyed,
    importDocument,
    notationChanged(on) {
      if (on && scoreProfiles?.includes("scoretab")) profile = "scoretab";
      reapply();
    },
  });

  applyTitleFonts(api, fonts);

  // The layer's decisions on the host, so a test can assert that a width
  // produced a different layout.
  function publish() {
    if (!host) return;
    host.dataset.scoreLayout = layout.mode;
    host.dataset.scoreBarsPerRow = String(layout.barsPerRow);
    host.dataset.scoreScale = String(layout.scale);
    host.dataset.scorePreset = preset;
    host.dataset.scoreTheme = theme.name;
    host.dataset.scoreProfile = profile;
    // "" once a score has loaded with nothing to offer; absent before. Deleted
    // because `host` outlives the view across a score switch.
    if (scoreProfiles != null) host.dataset.scoreProfiles = scoreProfiles.join(",");
    else delete host.dataset.scoreProfiles;
    // Read this before trusting scoreRenderMs/scoreRenders, which only advance
    // on success.
    host.dataset.scoreRenderOk = String(renderOk);
    if (lastRenderMs != null) {
      host.dataset.scoreRenderMs = lastRenderMs.toFixed(1);
      host.dataset.scoreRenders = String(renderCount);
    }
  }

  // Horizontal layout draws partials wider than its surface and clips the last
  // bar, so the paper is grown to the drawing after each render, and reset first.
  function resetSurfaceFit() {
    if (!host) return;
    const surface = host.querySelector(".at-surface");
    if (surface) surface.style.overflow = "";
    host.style.width = "";
    host.style.maxWidth = "";
  }

  function growPaperToDrawing() {
    if (!host || layout.mode !== "horizontal") return;
    const drawn = [...host.querySelectorAll("svg")].reduce((w, s) => Math.max(w, s.getBoundingClientRect().width), 0);
    if (!drawn) return;
    const surface = host.querySelector(".at-surface");
    if (surface) surface.style.overflow = "visible";
    const style = getComputedStyle(host);
    const padding = Number.parseFloat(style.paddingLeft) + Number.parseFloat(style.paddingRight);
    // never narrower than the stage, or a short score would stop mid-screen
    const width = `${Math.max(Math.ceil(drawn + (Number.isFinite(padding) ? padding : 0)), stageWidth())}px`;
    if (host.style.width === width) return;
    // An explicit width, not max-content: the surface clips its own overflow,
    // so content sizing would measure the short width again.
    host.style.maxWidth = "none";
    host.style.width = width;
  }

  // Partials land after the render reports finished, so fitting follows them.
  // childList only, so style writes don't retrigger it.
  let fitQueued = false;
  const partialWatcher = new MutationObserver(() => {
    if (fitQueued) return;
    fitQueued = true;
    requestAnimationFrame(() => {
      fitQueued = false;
      if (destroyed) return;
      if (layout.mode === "horizontal") growPaperToDrawing();
      bracketArtificials(api, host, artificials);
    });
  });

  // The loaded score's artificial harmonics, by ordinal (artificial-harmonics.js).
  let artificials = [];
  if (host) partialWatcher.observe(host, { childList: true, subtree: true });

  publish();
  onLayout(layout);

  api.renderStarted.on(() => {
    renderStartedAt = performance.now();
    renderInFlight = true;
    renderingProfile = profile;
    seam.renderStarted();
  });
  api.postRenderFinished.on(() => {
    renderInFlight = false;
    renderOk = true;
    lastRenderMs = performance.now() - renderStartedAt;
    renderCount += 1;
    appliedProfile = renderingProfile;
    publish();
    growPaperToDrawing();
    onProfileApplied(renderingProfile);
    // The tick lookup exists only after a render (or midiLoad, below), so the
    // cursor bar is published here; a missing data-cursor-bar would read as bar 0.
    transport.lookupReady();
    seam.renderFinished();
    bracketArtificials(api, host, artificials);
    onRendered();
  });

  api.scoreLoaded.on((loadedScore) => {
    // First, so the midi built after this returns sees the navigation. The
    // pending document is consumed whatever happens next.
    const sourceText = pendingSourceText;
    const unreadReason = pendingUnreadReason;
    pendingSourceText = null;
    pendingUnreadReason = null;
    applyLoadedNavigation(host, loadedScore, sourceText, unreadReason);
    artificials = artificialOrdinals(sourceText);
    // Before supportedProfiles(): a tab staff holding a note tab can't place
    // must be disqualified before canDraw is asked.
    const tabWithheld = disqualifyUnstrungTabStaves(loadedScore);
    // Also before: the editor's notation staff makes "score"/"scoretab"
    // drawable for a tab-only file.
    seam.scoreLoaded(loadedScore);
    // Present only when a staff was withheld.
    if (host) {
      if (tabWithheld.length) {
        host.dataset.scoreTabWithheld = String(tabWithheld.length);
        console.info(
          `score-render: ${tabWithheld.length} staff(es) declared as tablature carry a note ` +
            "with no fretted position - drawing them as tablature would crash the renderer's " +
            "paint, so tablature is turned off for just those staves. This is not Fermata's " +
            "own transcription shape; it happens on a directly uploaded file whose tab staff " +
            "is under-specified.",
        );
      } else {
        delete host.dataset.scoreTabWithheld;
      }
    }
    // Every track the render resolved to (load() asks for ALL_TRACKS); the
    // score's own tracks are a fallback.
    const tracks = api.tracks?.length ? api.tracks : loadedScore.tracks;
    scoreProfiles = supportedProfiles(tracks);
    unrenderable = scoreProfiles.length === 0;
    // Nothing to draw: the host is put out of sight now, so the render that
    // follows is skipped at width 0 instead of crashing inside the renderer.
    if (host) host.style.display = unrenderable ? "none" : "";
    // A profile this score can't draw makes the renderer throw; corrected before
    // the first render, which starts once every scoreLoaded listener returns.
    if (!unrenderable && !scoreProfiles.includes(profile)) {
      profile = scoreProfiles[0];
      api.settings.display.staveProfile = STAVE_PROFILE[profile];
      api.updateSettings();
    }
    // Edit mode wants both staves (tab to click a fret on, notation to watch
    // the pitch move) when the score supports them.
    if (seam.notationShown && scoreProfiles.includes("scoretab") && profile !== "scoretab") {
      profile = "scoretab";
      api.settings.display.staveProfile = STAVE_PROFILE[profile];
      api.updateSettings();
    }
    metronome.scoreLoaded(loadedScore);
    onScoreTempo(loadedScore?.tempo ?? null, tempoProvenance(loadedScore));
    onFacts(scoreFacts(loadedScore, tracks));
    // For the browser specs: the staff's tuning pitches, not its tuningName,
    // which a file can keep after its strings were changed.
    if (host) {
      const tuning = tracks?.[0]?.staves?.[0]?.tuning;
      host.dataset.scoreTuning = tuning && tuning.length ? tuning.join(",") : "";
      host.dataset.scoreTracks = String(tracks?.length ?? 0);
    }
    publish();
    onProfiles(scoreProfiles, unrenderable, tabWithheld.length);
    transport.scoreLoaded();
  });

  api.midiLoaded.on(() => onReady());
  api.playerReady.on(() => onSoundReady());
  if (soundWanted) loadSound().catch(() => {});
  // The tick lookup is built with the midi, which can come after the first
  // render while the player starts up; postRenderFinished covers the other order.
  api.midiLoad.on(() => transport.lookupReady());
  api.playerStateChanged.on((e) => {
    const isPlaying = e.state === 1;
    transport.setPlaying(isPlaying);
    metronome.setPlaying(isPlaying);
    onPlaying(isPlaying);
  });
  api.playerPositionChanged.on((e) => {
    // originalTempo is the score's own tempo at the playhead - see
    // createScoreMetronome's positionChanged.
    metronome.positionChanged(e.originalTempo);
    transport.positionChanged(e.currentTick, e.isSeek);
  });
  api.error.on((e) => {
    seam.renderFailed(e);
    if (renderInFlight) {
      renderInFlight = false;
      renderOk = false;
      publish();
    }
    // Keyed on the error, not renderInFlight: a failed resize render can leave
    // that flag set without reaching api.error.
    const isPredictedEmptyStaffSystemCrash =
      unrenderable && typeof e?.stack === "string" && e.stack.includes("StaffSystem") && e.stack.includes("addBars");
    if (isPredictedEmptyStaffSystemCrash) {
      // The caller already knows via onProfiles(profiles, true).
      console.debug("score-render: suppressed the predicted render failure for an unrenderable score.", e);
      return;
    }
    onError(e?.message || "failed to load score");
  });
  // Fires at the end of each loop pass, not only the final stop, which is what
  // makes it usable as "one clean pass done".
  api.playerFinished.on(() => onPassComplete());

  // A fresh renderer starts at its own transport defaults, so carry over
  // whatever the caller was already using.
  if (initialTransport.speed != null) api.playbackSpeed = initialTransport.speed;
  if (initialTransport.looping != null) api.isLooping = initialTransport.looping;

  // A tier change gets a full render of our own: the renderer's resize rarely re-lays
  // out. The stage is watched, as the host is the score's width in horizontal layout.
  // alphaTab's own observer no-ops once the width equals renderer.width, set below.
  let resizePending = false;
  const observer = new ResizeObserver(() => {
    const next = layoutForWidth(stageWidth(), preset);
    if (next === layout) return;
    layout = next;
    if (resizePending) return;
    resizePending = true;
    // out of the observer callback: rendering inside it would measure and
    // mutate layout in the same frame the browser is still resolving
    queueMicrotask(() => {
      resizePending = false;
      if (destroyed) return;
      reapply();
      onLayout(layout);
    });
  });
  if (scroller ?? host) observer.observe(scroller ?? host);

  // The staff palette is read from <html> as colour objects, so a change of app
  // theme (data-theme) needs a redraw: only when a colour actually changed.
  const appTheme = new MutationObserver(() => {
    if (destroyed) return;
    const next = readScoreTheme(theme.name);
    if (Object.keys(next.colors).every((key) => next[key] === theme[key])) return;
    theme = next;
    reapply();
  });
  appTheme.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });

  function reapply() {
    // An unrenderable score's render is ours to skip; publish() still reports
    // the theme or preset just set.
    if (unrenderable) {
      publish();
      return;
    }
    // before anything measures it: the host carries the previous layout's
    // width when that layout was horizontal
    resetSurfaceFit();
    // and tell the renderer that width directly, so the render below cannot
    // use a stale one
    api.renderer.width = host?.clientWidth ?? 0;
    applyDisplay(api, theme, layout, profile);
    api.render();
    publish();
  }

  function load(next) {
    if (!next) return;
    // Cleared on every path so a second load never reads the first document's
    // marks; alphaTex needs none.
    pendingSourceText = null;
    pendingUnreadReason = null;
    if (next.kind === "alphatex") {
      // "all", not the default first-track-only render: an alphaTeX document
      // can declare more than one `\track`.
      api.tex(next.text, "all");
    } else if (next.kind === "musicxml") {
      importDocument(next.text);
    } else if (next.kind === "file") {
      // Every step re-checks `destroyed`: a late response must not reach a
      // torn-down view's callbacks.
      fetch(next.url)
        // fetch() itself rejects only when nothing answered at all
        .catch(() => {
          throw new FileLoadError(0);
        })
        .then((r) => {
          // An error body must not reach the importer, which could only say it
          // found no compatible importer for it.
          if (!r.ok) throw new FileLoadError(r.status);
          return r.arrayBuffer();
        })
        .then(async (buf) => {
          if (destroyed) return;
          const bytes = new Uint8Array(buf);
          // Awaited before api.load(): opening a container is async, and
          // scoreLoaded fires synchronously inside api.load().
          const document = await readMusicXml(bytes);
          if (destroyed) return;
          pendingSourceText = document.text;
          pendingUnreadReason = document.unread;
          onSourceText(document.text);
          // ALL_TRACKS: a library file or upload can have any number of tracks.
          api.load(bytes, ALL_TRACKS);
        })
        .catch((e) => {
          if (destroyed) return;
          // The second argument says a fresh fetch may fix it.
          if (e instanceof FileLoadError) onError(e.message, true);
          else onError(String(e));
        });
    }
  }

  load(source);

  return {
    /** Fetch the score's file again, after it could not be loaded. */
    reload: () => load(source),
    get layout() {
      return layout;
    },
    get theme() {
      return theme;
    },
    get profile() {
      return profile;
    },
    /** Which SCORE_PROFILES the loaded score can draw: null before a load,
     * possibly empty after. A copy. */
    get supportedProfiles() {
      return scoreProfiles ? [...scoreProfiles] : scoreProfiles;
    },
    get preset() {
      return preset;
    },
    /** Milliseconds of renderer work in the last render, not time to pixels. */
    get lastRenderMs() {
      return lastRenderMs;
    },

    /** The played MIDI as `{ bytes, trackCount, title }` (SMF Type 1, so
     * trackCount equals data-score-tracks), or null when nothing rendered. */
    exportMidi() {
      if (destroyed || unrenderable || !renderOk) return null;
      const score = api.score;
      if (!score) return null;
      try {
        const { MidiFile, MidiFileFormat, AlphaSynthMidiFileHandler, MidiFileGenerator } = alphaTab.midi;
        const midiFile = new MidiFile();
        midiFile.format = MidiFileFormat.MultiTrack;
        // true: smf1Mode, as downloadMidi() uses it, so a bend is a channel-wide pitch-bend event.
        const handler = new AlphaSynthMidiFileHandler(midiFile, true);
        new MidiFileGenerator(score, api.settings, handler).generate();
        return {
          bytes: midiFile.toBinary(),
          trackCount: midiFile.tracks.length,
          title: score.title ?? "",
        };
      } catch (e) {
        console.warn("score-render: exportMidi() failed to generate a MIDI file.", e);
        throw new Error("the MIDI generator couldn't handle this score", { cause: e });
      }
    },

    setProfile(next) {
      // Keyed on appliedProfile: `profile` is set before the render, so a
      // failed switch would look like a no-op next time.
      if (!scoreProfiles?.includes(next) || next === appliedProfile) return;
      profile = next;
      reapply();
    },
    /** Gig mode wants "stand" at the same width a desk session wants "desk". */
    setPreset(next) {
      if (!LAYOUT_PRESETS.includes(next) || next === preset) return;
      preset = next;
      layout = layoutForWidth(stageWidth(), preset);
      reapply();
      onLayout(layout);
    },
    setTheme(next) {
      const resolved = readScoreTheme(next);
      if (resolved.name === theme.name) return;
      theme = resolved;
      reapply();
    },

    setSpeed(v) {
      api.playbackSpeed = v;
    },
    setLooping(v) {
      api.isLooping = v;
    },
    // The metronome pre-filled from this score; neither mode follows setSpeed().
    metronome: metronome.control,
    playPause: transport.playPause,
    /** Fetch the sound if it isn't loaded; resolves once play starts at once,
     * rejects if it couldn't be loaded (onError has said why). */
    loadSound,
    stop: transport.stop,
    moveCursorBeat: transport.moveCursorBeat,
    moveCursorBar: transport.moveCursorBar,
    nudgeLoopBoundary: transport.nudgeLoopBoundary,
    /** The loop by whole bars: `setLoopBars(start, end)`,
     * `moveLoopEnd(which, bar)` and `loopEdges()` - see transport.js. */
    setLoopBars: transport.setLoopBars,
    moveLoopEnd: transport.moveLoopEnd,
    loopEdges: transport.loopEdges,
    /** The meter, the tempo and the place in the bar a count-in into the
     * music from the cursor clicks - see transport.js. */
    countInAt: transport.countInAt,
    /** How long the player takes to start sounding, in ms, or null. */
    get playerStartupMs() {
      return transport.startupMs;
    },
    /** Choosing a loop by touch: `begin(x, y)`, `extend(x, y)`, `commit()`,
     * `cancel()` and `anchorRect()`, in client coordinates - see transport.js. */
    loopSelect: transport.loopSelect,

    /** The note editor's view surface - see editor-seam.js. */
    editor: seam.editor,

    /** Where each bar is drawn, relative to the drawing surface - see
     * bar-boxes.js. Re-read after onRendered. */
    barBoxes: () => readBarBoxes(api),
    /** The drawing surface's client rectangle, which barBoxes are within. */
    surfaceRect: () => surfaceRectOf(host),

    destroy() {
      destroyed = true;
      compact?.removeEventListener("change", onCompactChange);
      seam.destroy();
      observer.disconnect();
      appTheme.disconnect();
      partialWatcher.disconnect();
      transport.destroy();
      metronome.destroy();
      api.destroy();
    },
  };
}
