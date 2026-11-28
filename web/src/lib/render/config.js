// What every renderer this layer builds is constructed with.

// Where the @coderline/alphatab-vite plugin copies the renderer's assets; it
// wires the worker and worklet URLs itself and leaves these two to the caller.
export const FONT_DIRECTORY = "/font/";
export const SOUNDFONT_URL = "/soundfont/sonivox.sf2";

// Main thread measured faster: a worker adds 130-260 ms before the first staff
// and re-renders no faster (docs/rendering.md).
export const RENDER_IN_WORKER = false;

/** An Error with a usable message. `||`, not `??`: an aborted fetch's empty
 * message would show as nothing, like a click that worked. */
export function toError(e, fallback) {
  if (e instanceof Error && e.message) return e;
  return new Error(e?.message || fallback);
}
