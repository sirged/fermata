// A few bars drawn on their own for the proof desk, windowed by display.startBar
// and barCount so moving bars is a render and keeps the document's numbering.
import * as alphaTab from "@coderline/alphatab";
import { SCORE_THEMES } from "../score-themes.js";
import { artificialOrdinals, bracketArtificials } from "./artificial-harmonics.js";
import { readBarBoxes, surfaceRectOf } from "./bar-boxes.js";
import { FONT_DIRECTORY, SOUNDFONT_URL, toError } from "./config.js";
import { createEditorSeam } from "./editor-seam.js";
import { LAYOUT_MODE, applyTitleFonts, fontsFor, readScoreTheme, themeColors } from "./layout-theme.js";
import { ALL_TRACKS, STAVE_PROFILE, disqualifyUnstrungTabStaves, supportedProfiles } from "./profiles.js";
import { soundLoader } from "./sound.js";

// What a few bars have no use for: the title block, tuning box and track names,
// and the "N.H." band (a harmonic is marked by its bracketed fret alone).
const HIDDEN_ELEMENTS = [
  "ScoreTitle",
  "ScoreSubTitle",
  "ScoreArtist",
  "ScoreAlbum",
  "ScoreWords",
  "ScoreMusic",
  "ScoreWordsAndMusic",
  "ScoreCopyright",
  "GuitarTuning",
  "TrackNames",
  "ChordDiagrams",
  "EffectHarmonics",
];

/** Draw bars of a score on `host`. `opts.onRendered({ from, count, document })`
 * names the load() it drew, by the number load() returned. */
export function createExcerpt(host, opts = {}) {
  const { theme: initialTheme = SCORE_THEMES[0], scale = 0.8, onRendered = () => {}, onError = () => {}, onPlaying = () => {} } =
    opts;
  let theme = readScoreTheme(initialTheme);
  const fonts = fontsFor(document.documentElement);
  let range = { from: 1, count: 1 };
  let loaded = false;
  // Which load() the score came from and what the render under way draws, so a
  // caller can tell a drawing of what it asked for from a stale one.
  let documents = 0;
  // The document's artificial harmonics, by ordinal (artificial-harmonics.js).
  let artificials = [];
  let drawing = null;
  let destroyed = false;

  const api = new alphaTab.AlphaTabApi(host, {
    // No lazy loading: on a phone the bars often start below the fold. Note
    // bounds locate harmonic frets to bracket.
    core: { fontDirectory: FONT_DIRECTORY, useWorkers: false, enableLazyLoading: false, includeNoteBounds: true },
    player: { enablePlayer: false, enableCursor: false, enableUserInteraction: false, scrollMode: alphaTab.ScrollMode.Off },
    display: {
      staveProfile: STAVE_PROFILE.scoretab,
      layoutMode: LAYOUT_MODE.page,
      barsPerRow: 1,
      startBar: 1,
      barCount: 1,
      // The bars fill the width, as one system of a page would.
      lastSystemFillThreshold: 0,
      padding: [12, 8],
      scale,
      resources: { ...themeColors(theme), tablatureFont: fonts.tablature, graceFont: fonts.grace },
    },
  });
  for (const name of HIDDEN_ELEMENTS) {
    const element = alphaTab.NotationElement[name];
    if (element !== undefined) api.settings.notation.elements.set(element, false);
  }
  applyTitleFonts(api, fonts);
  // An edit's redraw is the same document, so it keeps the load's number.
  const seam = createEditorSeam(api, host, {
    isDestroyed: () => destroyed,
    importDocument(text) {
      artificials = artificialOrdinals(text);
      api.load(new TextEncoder().encode(text), ALL_TRACKS);
    },
    // Notation is always drawn here, so turning it off puts it straight back.
    notationChanged(on) {
      if (on) return;
      for (const track of api.score?.tracks ?? []) {
        for (const staff of track?.staves ?? []) staff.showStandardNotation = true;
      }
    },
  });
  api.metronomeVolume = 0;
  api.countInVolume = 0;

  api.scoreLoaded.on((score) => {
    // Before the first render, which follows this handler at once.
    disqualifyUnstrungTabStaves(score);
    for (const track of score?.tracks ?? []) {
      for (const staff of track?.staves ?? []) staff.showStandardNotation = true;
    }
    const tracks = api.tracks?.length ? api.tracks : score.tracks;
    const profiles = supportedProfiles(tracks);
    if (!profiles.length) {
      loaded = false;
      onError("This transcription has nothing that can be drawn.");
      return;
    }
    const profile = profiles.includes("scoretab") ? "scoretab" : profiles[0];
    api.settings.display.staveProfile = STAVE_PROFILE[profile];
    applyRange();
    loaded = true;
  });
  api.renderStarted.on(() => {
    drawing = { ...range, document: documents };
    seam.renderStarted();
  });
  api.postRenderFinished.on(() => {
    if (destroyed) return;
    seam.renderFinished();
    bracketArtificials(api, host, artificials);
    if (drawing) onRendered(drawing);
  });
  api.error.on((e) => {
    seam.renderFailed(e);
    if (!destroyed) onError(toError(e, "couldn't draw these bars").message);
  });
  api.playerStateChanged.on((e) => onPlaying(e.state === 1));

  function applyRange() {
    const display = api.settings.display;
    display.startBar = range.from;
    display.barCount = range.count;
    display.barsPerRow = range.count;
    api.updateSettings();
  }

  // The staff palette follows the app's look, as the score view's does.
  const appTheme = new MutationObserver(() => {
    if (destroyed) return;
    const next = readScoreTheme(theme.name);
    if (Object.keys(next.colors).every((key) => next[key] === theme[key])) return;
    theme = next;
    redraw();
  });
  appTheme.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });

  function redraw() {
    Object.assign(api.settings.display.resources, themeColors(theme));
    applyRange();
    if (loaded) api.render();
  }

  // Made on the first play (the soundfont is a megabyte); a retry refetches it.
  const ensurePlayer = soundLoader(api, () => {
    if (api.player) {
      api.loadSoundFont(SOUNDFONT_URL);
      return;
    }
    api.settings.player.enablePlayer = true;
    api.settings.player.soundFont = SOUNDFONT_URL;
    api.updateSettings();
  });

  return {
    /** Load `{ kind: "musicxml" | "alphatex", text }`; returns its document number. */
    load(source) {
      loaded = false;
      documents += 1;
      artificials = source?.kind === "musicxml" ? artificialOrdinals(source.text) : [];
      if (!source?.text) return documents;
      if (source.kind === "alphatex") api.tex(source.text, "all");
      else api.load(new TextEncoder().encode(source.text), ALL_TRACKS);
      return documents;
    },
    /** Draw `count` bars from bar `from` (1-based), on one line. */
    show(from, count) {
      const next = { from: Math.max(1, from), count: Math.max(1, count) };
      if (next.from === range.from && next.count === range.count) return;
      range = next;
      if (!loaded) return;
      applyRange();
      api.render();
    },
    get range() {
      return { ...range };
    },
    get loaded() {
      return loaded;
    },
    /** Where each drawn bar is on the drawing surface (bar-boxes.js). */
    barBoxes: () => readBarBoxes(api),
    surfaceRect: () => surfaceRectOf(host),
    /** The strings `bar`'s notes are on, 1 the highest; null before a load. */
    strings(bar) {
      const score = api.score;
      if (!score) return null;
      const out = new Set();
      for (const track of score.tracks ?? []) {
        for (const staff of track.staves ?? []) {
          const count = staff.tuning?.length ?? 0;
          if (!count) continue;
          for (const voice of staff.bars?.[bar - 1]?.voices ?? []) {
            for (const beat of voice.beats ?? []) {
              for (const note of beat.notes ?? []) {
                // The renderer counts strings from the lowest.
                if (note.string > 0 && note.string <= count) out.add(count - note.string + 1);
              }
            }
          }
        }
      }
      return [...out].sort((a, b) => a - b);
    },
    /** Play `bar` once; rejects if there's no such bar or no sound. */
    async playBar(bar) {
      await ensurePlayer();
      if (destroyed) return;
      const lookup = (api.tickCache?.masterBars ?? []).find((mb) => mb.masterBar?.index === bar - 1);
      if (!lookup) throw new Error(`bar ${bar} isn't in this transcription`);
      api.isLooping = false;
      api.playbackRange = { startTick: lookup.start, endTick: lookup.end };
      api.tickPosition = lookup.start;
      api.play();
    },
    stop() {
      if (api.isReadyForPlayback) api.stop();
    },
    setTheme(name) {
      const next = readScoreTheme(name);
      if (next.name === theme.name) return;
      theme = next;
      redraw();
    },
    destroy() {
      destroyed = true;
      seam.destroy();
      appTheme.disconnect();
      api.destroy();
    },
    editor: seam.editor,
  };
}
