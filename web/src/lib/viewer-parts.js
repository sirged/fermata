// The folio's heavy parts, each fetched when first shown; a failed load is
// forgotten so the next attempt fetches again.

const LOADERS = {
  compare: () => import("./ScoreCompare.svelte"),
  staff: () => import("./TabViewer.svelte"),
  pdf: () => import("./PdfViewer.svelte"),
  desk: () => import("./ProofDesk.svelte"),
};

const pending = new Map();

/** The component for part `name` ("compare", "staff", "pdf" or "desk"). */
export function loadPart(name) {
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

/** What to say when a part's chunk didn't arrive. */
export const PART_LOAD_MESSAGE = "Couldn't load this view. Check the connection, then try again.";
