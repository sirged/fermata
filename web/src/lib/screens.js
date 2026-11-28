// The app's screens, each its own lazily loaded chunk, so the first page doesn't
// carry the notation renderer or the PDF reader.

const LOADERS = {
  library: () => import("./Library.svelte"),
  viewer: () => import("./Viewer.svelte"),
  settings: () => import("./Settings.svelte"),
  practice: () => import("./Practice.svelte"),
  metronome: () => import("./MetronomePage.svelte"),
  earTraining: () => import("./EarTraining.svelte"),
  fretToNote: () => import("./trainer/FretToNote.svelte"),
  chordFlashCards: () => import("./trainer/ChordFlashCards.svelte"),
  setlists: () => import("./Setlists.svelte"),
  trainers: () => import("./Trainers.svelte"),
  proofQueue: () => import("./ProofQueue.svelte"),
  uiGallery: () => import("./UiGallery.svelte"),
};

const pending = new Map();

/** Screen `name`'s component, loading its chunk; a failed load isn't cached. */
export function loadScreen(name) {
  let attempt = pending.get(name);
  if (!attempt) {
    attempt = LOADERS[name]().then(
      (module) => module.default,
      (e) => {
        if (pending.get(name) === attempt) pending.delete(name);
        throw e;
      },
    );
    pending.set(name, attempt);
  }
  return attempt;
}

/** Start fetching the score viewer early (hover or touch on a link to one);
 * errors are left to the navigation. */
export function prefetchViewer() {
  loadScreen("viewer").catch(() => {});
}
