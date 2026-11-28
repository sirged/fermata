// The count-in, in the metronome's sound at the starting bar's meter and tempo;
// the player then starts with its own count-in off. The hand-over is on the
// audio clock, `leadMs` early for the player's start-up.
import {
  METRONOME_ACCENT_GAIN,
  METRONOME_ACCENT_HZ,
  METRONOME_CLICK_SECONDS,
  METRONOME_TICK_GAIN,
  METRONOME_TICK_HZ,
} from "./metronome-engine.js";

// From now until the first click, so the first is not scheduled in the past.
const LEAD_SECONDS = 0.05;
// A backstop timer: a context the browser holds suspended never ends the silent
// source, so the player would never start.
const BACKSTOP_MS = 250;

/** One bar of clicks at a time. `play` must be called inside the gesture that
 * starts playback, which is what lets it make a sound at all. */
export function createCountInBar() {
  let ctx = null;
  let marker = null;
  let backstop = null;
  let oscillators = [];

  function cancel() {
    clearTimeout(backstop);
    backstop = null;
    if (marker) {
      marker.onended = null;
      marker.disconnect();
      marker = null;
    }
    const now = ctx?.currentTime ?? 0;
    for (const osc of oscillators.splice(0)) {
      try {
        osc.stop(now);
      } catch {
        // already ended
      }
    }
  }

  return {
    /** Click `bars` bars at `bpm` (quarters a minute) plus `beatsIn` beats, then
     * call `onDone` `leadMs` early. Returns `{ end, handOver, beat }` in audio
     * seconds, or false where the page has no audio. */
    play({ bpm, numerator, denominator, bars = 1, beatsIn = 0, leadMs = 0, onDone }) {
      cancel();
      try {
        ctx ??= new (window.AudioContext || window.webkitAudioContext)();
      } catch {
        return false;
      }
      ctx.resume().catch(() => {});
      const seconds = 60 / bpm / (denominator / 4);
      const first = ctx.currentTime + LEAD_SECONDS;
      const beats = bars * numerator + Math.max(0, beatsIn);
      for (let i = 0; i < beats - 1e-6; i++) {
        const time = first + i * seconds;
        const accent = i % numerator === 0;
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.frequency.value = accent ? METRONOME_ACCENT_HZ : METRONOME_TICK_HZ;
        osc.connect(gain);
        gain.connect(ctx.destination);
        gain.gain.setValueAtTime(0, time);
        gain.gain.linearRampToValueAtTime(accent ? METRONOME_ACCENT_GAIN : METRONOME_TICK_GAIN, time + 0.001);
        gain.gain.exponentialRampToValueAtTime(0.0001, time + METRONOME_CLICK_SECONDS);
        osc.start(time);
        osc.stop(time + METRONOME_CLICK_SECONDS + 0.02);
        oscillators.push(osc);
      }
      const end = first + beats * seconds;
      const handOver = Math.max(first, end - Math.max(0, leadMs) / 1000);
      // Silent, only there to end on time; routed through a muted gain so the
      // graph runs it.
      const mute = ctx.createGain();
      mute.gain.value = 0;
      const source = ctx.createConstantSource();
      source.connect(mute);
      mute.connect(ctx.destination);
      // Whichever comes first - the source ending, or the timer behind it -
      // starts the player, once.
      const handOff = () => {
        if (marker !== source) return;
        marker = null;
        clearTimeout(backstop);
        backstop = null;
        oscillators = [];
        source.onended = null;
        source.disconnect();
        onDone();
      };
      source.onended = handOff;
      marker = source;
      source.start();
      source.stop(handOver);
      backstop = setTimeout(handOff, (handOver - ctx.currentTime) * 1000 + BACKSTOP_MS);
      return { end, handOver, beat: seconds };
    },
    /** Whether a bar is being clicked now. */
    get running() {
      return marker != null;
    },
    cancel,
    destroy() {
      cancel();
      ctx?.close().catch(() => {});
      ctx = null;
    },
  };
}
