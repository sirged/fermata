// Unsaved work a hash move would lose: a view registers a message while it holds
// some, and the router asks with it first.
const guards = new Set();

/** Register `message`; returns the function that withdraws it. `tabs`: the
 * work is lost on a move to another tab of the same piece too. */
export function guardLeaving(message, { tabs = false } = {}) {
  const guard = { message, tabs };
  guards.add(guard);
  return () => guards.delete(guard);
}

/** The message of a registered guard, or null when nothing would be lost.
 * `sameView`: the move keeps the views on screen (another tab of the piece). */
export function leavingMessage(sameView = false) {
  for (const guard of guards) if (!sameView || guard.tabs) return guard.message;
  return null;
}

// Each entry's position in history.state, so a declined move travels back
// rather than rewriting an entry (which would change Back and Forward).
const INDEX_KEY = "fermataHistoryIndex";

function indexOf(state) {
  const n = state?.[INDEX_KEY];
  return Number.isInteger(n) ? n : null;
}

function stamp(index) {
  history.replaceState({ ...(history.state ?? {}), [INDEX_KEY]: index }, "");
}

// The router now following the hash: { settled(), renamed() }.
let router = null;

/** Replace the shown entry with `hash`, adding no entry or hashchange; returns
 * whether it did. Skipped mid-move, when it would rename the target entry. */
export function replaceHash(hash) {
  if (location.hash === hash) return false;
  if (router && !router.settled()) return false;
  history.replaceState(history.state, "", hash);
  router?.renamed();
  return true;
}

/** Call `onRoute` after each hash change, asking first while a view has unsaved
 * work. `keeps(from, to)` marks a move that keeps the view mounted. Returns unlisten. */
export function followHash(onRoute, keeps = () => false) {
  let shownIndex = indexOf(history.state);
  if (shownIndex == null) {
    shownIndex = 0;
    stamp(0);
  }
  let shownHash = location.hash;
  let returning = false;
  // Back or Forward between entries with the same hash fires no hashchange,
  // only this.
  const onPop = () => {
    if (location.hash !== shownHash) return;
    const here = indexOf(history.state);
    if (here != null) shownIndex = here;
  };
  const onHash = () => {
    if (returning) {
      returning = false;
      // The hash change of going back after a declined move - recognised by
      // arriving exactly where it was meant to, not by being the next one.
      if (location.hash === shownHash && indexOf(history.state) === shownIndex) return;
    }
    // null for an entry this move just created; a number for one it reached.
    const arrived = indexOf(history.state);
    const message = leavingMessage(keeps(shownHash, location.hash));
    if (message && location.hash !== shownHash && !window.confirm(message)) {
      const delta = arrived == null ? -1 : shownIndex - arrived;
      if (delta !== 0) {
        returning = true;
        history.go(delta);
      }
      return;
    }
    shownIndex = arrived ?? shownIndex + 1;
    if (arrived == null) stamp(shownIndex);
    shownHash = location.hash;
    onRoute();
  };
  const self = {
    settled: () => location.hash === shownHash,
    renamed: () => {
      shownHash = location.hash;
      onRoute();
    },
  };
  router = self;
  window.addEventListener("popstate", onPop);
  window.addEventListener("hashchange", onHash);
  return () => {
    if (router === self) router = null;
    window.removeEventListener("popstate", onPop);
    window.removeEventListener("hashchange", onHash);
  };
}
