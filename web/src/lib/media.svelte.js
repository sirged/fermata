// The window sizes the screens lay out by (MediaQuery; read `.current`), and a
// debounce for effects that refetch as a filter is typed.
import { MediaQuery } from "svelte/reactivity";

/** A phone: the proof desk keeps its answers at the foot of the screen. */
export const narrowScreen = new MediaQuery("(max-width: 599px)");

/** Material 3's compact window: under 600 wide, or under 480 tall (a phone
 * held either way). Play shows the staff alone there. */
export const COMPACT_WINDOW = "(max-width: 599px), (max-height: 479px)";
export const compactWindow = new MediaQuery(COMPACT_WINDOW);

/** Room for the library's detail pane beside the list. */
export const wideScreen = new MediaQuery("(min-width: 1000px)");

/** Run `fn` after `ms` unless the returned cancel is called first. Return it
 * from an $effect, and only the last of a burst of changes runs. */
export function debounced(fn, ms) {
  const timer = setTimeout(fn, ms);
  return () => clearTimeout(timer);
}
