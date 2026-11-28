// The touch gestures' arithmetic, free of the DOM. Distances are CSS px, times ms;
// a sample is { x, y, t } with t an event's timeStamp.

// A tap moves less than this and lifts within TAP_MAX_TIME.
export const TAP_MAX_MOVE = 10;
export const TAP_MAX_TIME = 500;

// A swipe needs both distance and speed: a finger that covers the distance
// slowly is panning, or reading along a line, not turning a page.
export const SWIPE_MIN_DISTANCE = 60;
// Measured over the last SWIPE_VELOCITY_WINDOW before the finger lifts, so a
// finger that rests and then lifts has stopped, however fast it began.
export const SWIPE_MIN_VELOCITY = 0.3;
export const SWIPE_VELOCITY_WINDOW = 100;
// How far off horizontal a swipe may run, as |dy| / |dx| (about 31 degrees).
export const SWIPE_MAX_SLOPE = 0.6;
// A swipe starting this close to a side of the screen is left alone: it can be
// Safari's Back or the system's own.
export const SWIPE_EDGE_GUARD = 20;

// While a selection is dragged, a finger this close to an edge scrolls the area,
// faster nearer the edge, up to EDGE_SCROLL_MAX px a frame.
export const EDGE_SCROLL_ZONE = 48;
export const EDGE_SCROLL_MAX = 20;

// A long press holds this long without drifting more than LONG_PRESS_MAX_MOVE.
export const LONG_PRESS_DELAY = 500;
export const LONG_PRESS_MAX_MOVE = 10;

export function distance(a, b) {
  return Math.hypot(b.x - a.x, b.y - a.y);
}

/** Horizontal speed in px/ms at the last sample, signed like dx. */
export function releaseVelocity(samples, window = SWIPE_VELOCITY_WINDOW) {
  const last = samples[samples.length - 1];
  let first = last;
  for (let i = samples.length - 2; i >= 0; i--) {
    first = samples[i];
    if (last.t - first.t >= window) break;
  }
  const dt = last.t - first.t;
  return dt > 0 ? (last.x - first.x) / dt : 0;
}

/** "left", "right" or null for the samples; never while pinch-zoomed, when a drag pans. */
export function swipeDirection(samples, { zoomed = false } = {}) {
  if (zoomed || samples.length < 2) return null;
  const start = samples[0];
  const end = samples[samples.length - 1];
  const dx = end.x - start.x;
  const dy = end.y - start.y;
  if (Math.abs(dx) < SWIPE_MIN_DISTANCE || Math.abs(dy) > Math.abs(dx) * SWIPE_MAX_SLOPE) return null;
  const v = releaseVelocity(samples);
  if (Math.sign(v) !== Math.sign(dx) || Math.abs(v) < SWIPE_MIN_VELOCITY) return null;
  return dx < 0 ? "left" : "right";
}

/** Whether a press at `x` starts within SWIPE_EDGE_GUARD of a screen `width` wide. */
export function atScreenEdge(x, width) {
  return x < SWIPE_EDGE_GUARD || x > width - SWIPE_EDGE_GUARD;
}

/** This frame's scroll along one axis for a finger at `p` in `lo..hi`: negative toward `lo`, 0 off the edges. */
export function edgeScrollStep(p, lo, hi) {
  const into = (depth) => Math.ceil(Math.min(1, depth / EDGE_SCROLL_ZONE) * EDGE_SCROLL_MAX);
  if (p < lo + EDGE_SCROLL_ZONE) return -into(lo + EDGE_SCROLL_ZONE - p);
  if (p > hi - EDGE_SCROLL_ZONE) return into(p - (hi - EDGE_SCROLL_ZONE));
  return 0;
}

/** Whether a press that never strayed past TAP_MAX_MOVE lifted soon enough. */
export function isTap(start, end, wandered = false) {
  return !wandered && distance(start, end) <= TAP_MAX_MOVE && end.t - start.t <= TAP_MAX_TIME;
}
