// Feeds the score's playhead, bar and tempo to the general metronome engine.
// alphaTab's own metronome stays muted (view.js) so the two never both sound.
import { createMetronomeEngine } from "../metronome-engine.js";
import { barAtTick } from "../metronome.js";

const METRONOME_DATASET = [
  "metronomeClicks",
  "metronomeAccent",
  "metronomeLevel",
  "metronomeNumerator",
  "metronomeDenominator",
  "metronomePhase",
  "metronomeBpm",
];

/** Where `score.tempo` came from: "start", "later" (so it's still the 120 fallback)
 * or "none". alphaTab marks its synthesised 120 `isVisible = false`. */
export function tempoProvenance(score) {
  const bars = score?.masterBars ?? [];
  const opening = (bars[0]?.tempoAutomations ?? [])[0];
  if (opening && (opening.isVisible !== false || !!score?.tempoLabel)) return "start";
  for (const bar of bars) {
    if ((bar?.tempoAutomations ?? []).some((a) => a?.isVisible !== false)) return "later";
  }
  return "none";
}

/** An engine fed by this renderer; each click is published on `host` as
 * `data-metronome-*` for the tests. */
export function createScoreMetronome(api, host, onTempo) {
  // `host` survives a score switch, so clear the previous score's readings.
  if (host) for (const key of METRONOME_DATASET) delete host.dataset[key];

  // `level` is "downbeat" | "beat" | "tick" (clickLevel); `metronomeAccent` is
  // `level !== "tick"` for readers that only ask whether a click was accented.
  function publishClick(level, numerator, denominator, phase) {
    if (!host) return;
    host.dataset.metronomeClicks = String((Number(host.dataset.metronomeClicks) || 0) + 1);
    host.dataset.metronomeLevel = level;
    host.dataset.metronomeAccent = String(level !== "tick");
    host.dataset.metronomeNumerator = String(numerator);
    host.dataset.metronomeDenominator = String(denominator);
    host.dataset.metronomePhase = String(phase);
  }

  // ready: false - a rate reported before a score loads would be a proportion
  // of nothing.
  const engine = createMetronomeEngine({
    onTempo: (bpm, limit) => {
      if (host) host.dataset.metronomeBpm = String(bpm);
      onTempo(bpm, limit);
    },
    onClick: publishClick,
    ready: false,
  });

  let playing = false;
  // Shut from the start rather than relying on a renderer event to close it.
  engine.setRunning(false);

  // Mapped once per tickCache instance (rebuilt each render), not on each of
  // the ~40 scheduling checks a second.
  let cachedTickCache = null;
  let cachedBars = [];

  function currentBars() {
    const cache = api.tickCache;
    if (cache !== cachedTickCache) {
      cachedTickCache = cache;
      // On the generated MIDI's timeline (api.tickPosition's), so repeats and
      // unplayed endings are already accounted for.
      cachedBars = (cache?.masterBars ?? []).map((mb) => ({
        startTick: mb.start,
        endTick: mb.end,
        numerator: mb.masterBar.timeSignatureNumerator,
        denominator: mb.masterBar.timeSignatureDenominator,
      }));
    }
    return cachedBars;
  }

  // Asked fresh on every scheduled click, so each click's phase comes from the
  // playhead rather than from when the click started.
  engine.setPulseSource(() => {
    const tick = api.tickPosition ?? 0;
    return { tick, bar: barAtTick(currentBars(), tick) };
  });

  return {
    // The engine's own settings vocabulary, without the renderer-facing hooks.
    control: {
      prime: engine.prime,
      currentLimit: engine.currentLimit,
      setEnabled: engine.setEnabled,
      setMode: engine.setMode,
      setProportion: engine.setProportion,
      setBpm: engine.setBpm,
      setSubdivision: engine.setSubdivision,
      setAccent: engine.setAccent,
      currentRate: engine.currentRate,
    },
    scoreLoaded(loadedScore) {
      if (loadedScore?.tempo != null) engine.setBaseTempo(loadedScore.tempo);
      // The first bar's meter, for display before api.tickCache exists (built
      // during rendering); the pulse source wins once it does.
      const first = loadedScore?.masterBars?.[0];
      if (first) {
        engine.setMeter(first.timeSignatureNumerator ?? 4, first.timeSignatureDenominator ?? 4);
      }
      // Last: this opens reporting and forces the next report through.
      engine.setReady(true);
    },
    // originalTempo is the score's own tempo at the playhead, unaffected by
    // playbackSpeed, so a tempo change mid-piece is followed.
    positionChanged(originalTempo) {
      if (Number.isFinite(originalTempo) && originalTempo > 0) engine.setBaseTempo(originalTempo);
    },
    // alphaTab's own count-in is never on (count-in.js counts in), so a rising
    // edge is the music.
    setPlaying(isPlayingNow) {
      if (isPlayingNow) {
        if (playing) return; // a redundant event
        playing = true;
        engine.setRunning(true);
        return;
      }
      playing = false;
      engine.setRunning(false);
    },
    destroy: engine.destroy,
  };
}
