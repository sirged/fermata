// Auditioning a pitch or chord through the renderer's synthesiser, loaded on
// demand. iOS starts audio only inside a gesture, so playPitch and playChord
// call the loaded module synchronously or reject with AuditionNotReady.

/** What a play control says when the synthesiser itself couldn't load. */
export const SYNTH_LOAD_ERROR = "The synthesiser couldn't be loaded.";

class AuditionState {
  /** "idle" | "loading" | "ready" | "failed" */
  status = $state("idle");
  get ready() {
    return this.status === "ready";
  }
}

const audition = new AuditionState();

let loaded = null;
let loading = null;

/** The audition state: `status` "idle" | "loading" | "ready" | "failed", and
 * `ready`. */
export function getAudition() {
  return audition;
}

/** Thrown (as a rejection) by playPitch/playChord before the module has
 * arrived - nothing was sounded. */
export class AuditionNotReady extends Error {
  constructor() {
    super(
      audition.status === "failed"
        ? "The sound couldn't be loaded."
        : "The sound is still loading - try again in a moment.",
    );
    this.name = "AuditionNotReady";
  }
}

/** Start loading the audition module (again after a failure, which isn't
 * cached). Never rejects: the state says how it went. */
export function prepareAudition() {
  if (loaded || loading) return;
  audition.status = "loading";
  loading = import("./render/pitch-playback.js").then(
    (module) => {
      loaded = module;
      loading = null;
      audition.status = "ready";
    },
    (e) => {
      console.warn("could not load the audition synthesiser", e);
      loading = null;
      audition.status = "failed";
    },
  );
}

/** Sound one MIDI pitch - see playPitch in render/pitch-playback.js. Rejects
 * with AuditionNotReady, sounding nothing, before the module has loaded. */
export function playPitch(midi, options) {
  if (loaded) return loaded.playPitch(midi, options);
  prepareAudition();
  return Promise.reject(new AuditionNotReady());
}

/** Sound several MIDI pitches at once - see playChord in
 * render/pitch-playback.js. Rejects like playPitch before the module loads. */
export function playChord(midis, options) {
  if (loaded) return loaded.playChord(midis, options);
  prepareAudition();
  return Promise.reject(new AuditionNotReady());
}
