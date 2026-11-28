// Touch gestures as Svelte attachments, on pointer events alone so mouse, pen and
// finger share the handlers; the thresholds and arithmetic are in ./recognize.js.
import {
  LONG_PRESS_DELAY,
  LONG_PRESS_MAX_MOVE,
  TAP_MAX_MOVE,
  atScreenEdge,
  distance,
  isTap,
  swipeDirection,
} from "./recognize.js";

export * from "./recognize.js";

const PASSIVE = { passive: true };

// A press on one of these belongs to the control or the overlay under the
// finger, not to a gesture on what lies beneath it.
const LEFT_ALONE =
  'button, a, input, select, textarea, [role="button"], [role="dialog"], [data-gesture-ignore]';

/** Whether a press on `target` is one gestures leave alone. */
export function isGestureExempt(target) {
  return !!target?.closest?.(LEFT_ALONE);
}

/** Call `cb(e)` for a press outside `node` (or its getter) and `exempt`, captured first; returns the undo. */
export function onOutsidePress(node, cb, exempt = null, doc = globalThis.document) {
  const away = (e) => {
    const inside = typeof node === "function" ? node() : node;
    if (inside?.contains?.(e.target)) return;
    if (exempt && e.target?.closest?.(exempt)) return;
    cb(e);
  };
  const options = { capture: true, passive: true };
  doc.addEventListener("pointerdown", away, options);
  return () => doc.removeEventListener("pointerdown", away, options);
}

/** Whether the page is pinch-zoomed in. */
export function isPinchZoomed() {
  return (window.visualViewport?.scale ?? 1) > 1.01;
}

function listen(node, handlers, options = PASSIVE) {
  for (const [type, fn] of Object.entries(handlers)) node.addEventListener(type, fn, options);
  return () => {
    for (const [type, fn] of Object.entries(handlers)) node.removeEventListener(type, fn, options);
  };
}

// The pointers down on an element. A primary pointer going down means no other is,
// which forgets any lifted where this element never heard.
function pointersDown() {
  const ids = new Set();
  return {
    down(e) {
      if (e.isPrimary) ids.clear();
      ids.add(e.pointerId);
      return ids.size;
    },
    up(e) {
      ids.delete(e.pointerId);
    },
  };
}

const sampleOf = (e) => ({ x: e.clientX, y: e.clientY, t: e.timeStamp });

/** Horizontal swipes (finger or pen, not from a screen edge) and taps (any pointer).
 * Nothing fires from a second finger until all are up. Leaves double-tap zoom off so
 * taps aren't delayed (two quick taps are two turns in gig mode). */
export function swipe({ onSwipe = () => {}, onTap = null, zoomed = isPinchZoomed } = {}) {
  return (node) => {
    const pointers = pointersDown();
    let track = null;
    function end(e) {
      pointers.up(e);
      if (track?.id === e.pointerId) track = null;
    }
    const viewport = window.visualViewport;
    const before = node.style.touchAction;
    function fitTouchAction() {
      node.style.touchAction = zoomed() ? "manipulation" : "pan-y pinch-zoom";
    }
    fitTouchAction();
    viewport?.addEventListener("resize", fitTouchAction, PASSIVE);
    const off = listen(node, {
      pointerdown(e) {
        if (pointers.down(e) > 1 || isGestureExempt(e.target)) {
          track = null;
          return;
        }
        if (e.pointerType === "mouse" && e.button !== 0) return;
        const s = sampleOf(e);
        track = {
          id: e.pointerId,
          swipes: e.pointerType !== "mouse" && !atScreenEdge(e.clientX, window.innerWidth),
          start: s,
          samples: [s],
          wandered: false,
        };
      },
      pointermove(e) {
        if (track?.id !== e.pointerId) return;
        const s = sampleOf(e);
        // the first sample and the recent ones are all the sums need
        if (track.samples.push(s) > 64) track.samples.splice(1, 32);
        // a finger that strayed is not a tap, even if it comes back
        if (distance(track.start, s) > TAP_MAX_MOVE) track.wandered = true;
      },
      pointerup(e) {
        const t = track?.id === e.pointerId ? track : null;
        end(e);
        if (!t) return;
        const s = sampleOf(e);
        t.samples.push(s);
        const direction = t.swipes ? swipeDirection(t.samples, { zoomed: zoomed() }) : null;
        if (direction) onSwipe(direction, e);
        else if (onTap && isTap(t.start, s, t.wandered)) onTap(e);
      },
      // the browser took the gesture (a scroll, a pinch), or it left the element
      pointercancel: end,
      pointerleave: end,
    });
    return () => {
      off();
      viewport?.removeEventListener("resize", fitTouchAction, PASSIVE);
      node.style.touchAction = before;
    };
  };
}

/** A finger or pen held still: `onPress({ x, y, pointerId, target })` after `delay` ms.
 * Drift past `tolerance` px, a second finger, lifting or leaving calls it off. */
export function longPress({
  onPress,
  delay = LONG_PRESS_DELAY,
  tolerance = LONG_PRESS_MAX_MOVE,
  enabled = () => true,
  pointerTypes = ["touch", "pen"],
} = {}) {
  return (node) => {
    const pointers = pointersDown();
    let pending = null;
    let pressedId = null;
    function stop() {
      clearTimeout(pending?.timer);
      pending = null;
    }
    function end(e) {
      pointers.up(e);
      if (pending?.id === e.pointerId) stop();
      if (pressedId === e.pointerId) pressedId = null;
    }
    const offPointers = listen(node, {
      pointerdown(e) {
        stop();
        if (pointers.down(e) > 1 || isGestureExempt(e.target)) return;
        if (!pointerTypes.includes(e.pointerType) || !enabled()) return;
        const press = { x: e.clientX, y: e.clientY, pointerId: e.pointerId, target: e.target };
        const timer = setTimeout(() => {
          pending = null;
          pressedId = press.pointerId;
          onPress(press);
        }, delay);
        pending = { id: e.pointerId, at: press, timer };
      },
      pointermove(e) {
        if (pending?.id === e.pointerId && distance(pending.at, { x: e.clientX, y: e.clientY }) > tolerance) stop();
      },
      pointerup: end,
      pointercancel: end,
      pointerleave: end,
    });
    const offMenu = listen(
      node,
      {
        contextmenu(e) {
          if (pending || pressedId != null) e.preventDefault();
        },
      },
      {},
    );
    return () => {
      stop();
      offPointers();
      offMenu();
    };
  };
}
