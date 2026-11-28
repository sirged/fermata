// Sound a pitch or chord with no score, through an off-screen renderer built
// lazily. A one-shot midi file, since loading a score would force a render.
import * as alphaTab from "@coderline/alphatab";
import { DEFAULT_REFERENCE_HZ, referencePitchBend } from "../pitch.js";
import { FONT_DIRECTORY, RENDER_IN_WORKER, SOUNDFONT_URL, toError } from "./config.js";

const AUDITION_CHANNEL = 0;
// 0-based midi program: 24 is nylon guitar (musicxml.py's 1-based 25). Its
// soundfont has three sample zones: fine for one instrument, poor over octaves.
const AUDITION_PROGRAM = 24;
const AUDITION_VELOCITY = 100;
// Long enough to hear against a plucked string, short enough that clicking
// down six isn't a wait.
const AUDITION_SECONDS = 1.6;
// The renderer's division, and a tempo making a quarter note half a second.
const TICKS_PER_QUARTER = 960;
const MICROSECONDS_PER_QUARTER = 500_000;
const TICKS_PER_SECOND = TICKS_PER_QUARTER / (MICROSECONDS_PER_QUARTER / 1_000_000);

const MIN_MIDI = 0;
const MAX_MIDI = 127;
// Generous for a cold cache on a slow link, but finite so a stall can be retried.
const SOUNDFONT_TIMEOUT_MS = 45_000;

// Pitch-wheel range in semitones either way: covers 300-600 Hz references.
const AUDITION_BEND_RANGE = 12;

let auditionApi = null;
let auditionHost = null;
let auditionReady = null;

// Back to unbuilt on any failure, so the next click retries rather than every
// play button staying dead on a cached rejection.
function resetAudition() {
  try {
    auditionApi?.destroy();
  } catch {
    // a half-built renderer may not survive teardown; the host still goes
  }
  auditionHost?.remove();
  auditionApi = null;
  auditionHost = null;
  auditionReady = null;
}

function auditionPlayer() {
  if (auditionReady) return auditionReady;

  const host = document.createElement("div");
  host.style.cssText = "position:absolute; left:-9999px; top:0; width:0; height:0; overflow:hidden";
  document.body.appendChild(host);
  auditionHost = host;

  let api;
  try {
    api = new alphaTab.AlphaTabApi(host, {
      core: { fontDirectory: FONT_DIRECTORY, useWorkers: RENDER_IN_WORKER },
      player: {
        // EnabledSynthesizer: the automatic mode decides from the loaded score,
        // so with no score it builds no player.
        playerMode: alphaTab.PlayerMode.EnabledSynthesizer,
        soundFont: SOUNDFONT_URL,
      },
    });
  } catch (e) {
    // The host is already in the document; don't leave an orphan per retry.
    resetAudition();
    return Promise.reject(e instanceof Error ? e : new Error(String(e)));
  }
  auditionApi = api;

  // AlphaSynth builds presets only once a midi is loaded, which playOneTimeMidiFile
  // never does, so a primer naming all 128 programs is loaded first.
  const ready = new Promise((resolve, reject) => {
    api.soundFontLoaded.on(() => {
      const primer = new alphaTab.midi.MidiFile();
      primer.division = TICKS_PER_QUARTER;
      for (let program = 0; program <= MAX_MIDI; program++) {
        primer.addEvent(new alphaTab.midi.ProgramChangeEvent(0, 0, AUDITION_CHANNEL, program));
      }
      primer.addEvent(new alphaTab.midi.EndOfTrackEvent(0, 1));
      api.player.loadMidiFile(primer);
    });
    api.playerReady.on(() => resolve(api.player));
    // Not api.error where avoidable: it fires for render complaints too.
    const failed = api.player?.soundFontLoadFailed;
    if (failed) {
      failed.on((e) => reject(toError(e, "the synthesiser's soundfont couldn't be loaded")));
    } else {
      api.error.on((e) => reject(toError(e, "the synthesiser couldn't be loaded")));
    }
    // A stalled fetch would otherwise leave the cached promise pending forever.
    setTimeout(() => reject(new Error("the synthesiser took too long to load")), SOUNDFONT_TIMEOUT_MS);
  }).catch((e) => {
    // Guarded on identity so a late failure can't tear down a newer attempt.
    if (auditionApi === api) resetAudition();
    throw e;
  });

  auditionReady = ready;
  return ready;
}

/** Events setting the bend range and a bend from A440 to `referenceHz`, or null
 * if out of reach. Sent every time, since the channel keeps the last bend. */
function referenceTuningEvents(referenceHz) {
  const bend = referencePitchBend(referenceHz, AUDITION_BEND_RANGE);
  if (bend == null) return null;
  const { ControlChangeEvent, ControllerType, PitchBendEvent } = alphaTab.midi;
  const cc = (controller, value) => new ControlChangeEvent(0, 0, AUDITION_CHANNEL, controller, value);
  return [
    cc(ControllerType.RegisteredParameterCourse, 0),
    cc(ControllerType.RegisteredParameterFine, 0),
    cc(ControllerType.DataEntryCoarse, AUDITION_BEND_RANGE),
    cc(ControllerType.DataEntryFine, 0),
    // Closes the parameter, so no later data entry is read as part of it.
    cc(ControllerType.RegisteredParameterCourse, 127),
    cc(ControllerType.RegisteredParameterFine, 127),
    new PitchBendEvent(0, 0, AUDITION_CHANNEL, bend),
  ];
}

// A one-shot file sounding `keys` together from tick 0, against `tuning`.
function auditionFile(keys, voice, seconds, tuning) {
  const {
    MidiFile,
    TempoChangeEvent,
    ProgramChangeEvent,
    ControlChangeEvent,
    ControllerType,
    NoteOnEvent,
    NoteOffEvent,
    EndOfTrackEvent,
  } = alphaTab.midi;
  const end = Math.round(Math.max(0.1, Number(seconds) || AUDITION_SECONDS) * TICKS_PER_SECOND);
  const file = new MidiFile();
  file.division = TICKS_PER_QUARTER;
  file.addEvent(new TempoChangeEvent(0, MICROSECONDS_PER_QUARTER));
  file.addEvent(new ProgramChangeEvent(0, 0, AUDITION_CHANNEL, Math.round(Number(voice)) || 0));
  // Channel volume is whatever last played left, so it is set.
  file.addEvent(new ControlChangeEvent(0, 0, AUDITION_CHANNEL, ControllerType.VolumeCoarse, 127));
  for (const event of tuning) file.addEvent(event);
  for (const key of keys) file.addEvent(new NoteOnEvent(0, 0, AUDITION_CHANNEL, key, AUDITION_VELOCITY));
  for (const key of keys) file.addEvent(new NoteOffEvent(0, end, AUDITION_CHANNEL, key, 0));
  file.addEvent(new EndOfTrackEvent(0, end + 1));
  return file;
}

// The notes actually handed to the synthesiser, read off the file's events.
function handedOver(file) {
  return file.events.filter((e) => e instanceof alphaTab.midi.NoteOnEvent).map((e) => e.noteKey);
}

/** Sound one MIDI note. Resolves with the note handed over, or null if none was,
 * never the input; rejects if the synthesiser couldn't load. */
export async function playPitch(
  midi,
  { voice = AUDITION_PROGRAM, seconds = AUDITION_SECONDS, referenceHz = DEFAULT_REFERENCE_HZ } = {},
) {
  const key = Math.round(Number(midi));
  if (!Number.isFinite(key) || key < MIN_MIDI || key > MAX_MIDI) return null;
  const tuning = referenceTuningEvents(referenceHz);
  if (!tuning) return null;
  const player = await auditionPlayer();
  if (!player) return null;
  const file = auditionFile([key], voice, seconds, tuning);
  // Replaces any audition still sounding, as clicking down the strings should.
  player.playOneTimeMidiFile(file);
  return handedOver(file)[0] ?? null;
}

/** Sound MIDI notes together. Resolves with those handed over (out-of-range ones
 * left out, not clamped), or null as playPitch does. */
export async function playChord(
  midis,
  { voice = AUDITION_PROGRAM, seconds = AUDITION_SECONDS, referenceHz = DEFAULT_REFERENCE_HZ } = {},
) {
  const keys = (midis ?? [])
    .map((m) => Math.round(Number(m)))
    .filter((key) => Number.isFinite(key) && key >= MIN_MIDI && key <= MAX_MIDI);
  const tuning = referenceTuningEvents(referenceHz);
  if (!tuning) return null;
  const player = await auditionPlayer();
  if (!player) return null;
  const file = auditionFile(keys, voice, seconds, tuning);
  player.playOneTimeMidiFile(file);
  return handedOver(file);
}
