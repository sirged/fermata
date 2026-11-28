// dispatchPointers fires synthetic pointer events with exact timing and no
// browser follow-up (no scroll, zoom or pointercancel); realTouch goes through
// DevTools touch input, which the browser handles as a finger, touch-action too.

// Dispatches `steps` ({ type, id = 1, x, y, wait = 0 }; type down, move, up,
// cancel, leave or wait) to the element under each pointer's "down", across
// calls too, or to a step's `target` selector ("leave" needs one; it doesn't
// bubble). With `inside`, a "down" outside that element throws.
export async function dispatchPointers(page, steps, { pointerType = "touch", inside = null } = {}) {
  await page.evaluate(
    async ({ steps, pointerType, inside }) => {
      window.__testPointers ??= { targets: new Map(), at: new Map(), primary: null };
      const { targets, at } = window.__testPointers;
      for (const step of steps) {
        if (step.wait) await new Promise((resolve) => setTimeout(resolve, step.wait));
        if (step.type === "wait") continue;
        const id = step.id ?? 1;
        const point = { x: step.x ?? at.get(id)?.x ?? 0, y: step.y ?? at.get(id)?.y ?? 0 };
        at.set(id, point);
        if (step.type === "down") {
          if (targets.size === 0) window.__testPointers.primary = id;
          const under = document.elementFromPoint(point.x, point.y) ?? document.body;
          if (inside && !document.querySelector(inside)?.contains(under)) {
            throw new Error(`the press at ${point.x},${point.y} lands on <${under.localName}>, outside ${inside}`);
          }
          targets.set(id, under);
        }
        const leave = step.type === "leave";
        // a pointer that is not down has nothing to move or lift
        if (!leave && !targets.has(id)) continue;
        let target = step.target ? document.querySelector(step.target) : targets.get(id);
        // A captured touch whose element leaves the page loses the capture,
        // and its events go to whatever is under it from then on.
        if (!target.isConnected) {
          target = document.elementFromPoint(point.x, point.y) ?? document.body;
          targets.set(id, target);
        }
        const pressed = step.type === "down" || step.type === "move";
        target.dispatchEvent(
          new PointerEvent(`pointer${step.type}`, {
            bubbles: !leave,
            cancelable: step.type !== "cancel" && !leave,
            composed: true,
            pointerId: id,
            pointerType,
            isPrimary: id === window.__testPointers.primary,
            clientX: point.x,
            clientY: point.y,
            button: step.type === "move" || leave ? -1 : 0,
            buttons: pressed ? 1 : 0,
            width: 10,
            height: 10,
            pressure: pressed ? 0.5 : 0,
          }),
        );
        if (step.type === "up" || step.type === "cancel") targets.delete(id);
      }
    },
    { steps, pointerType, inside },
  );
}

// One finger: down at `from`, hold `hold` ms, move to `to` over `ms` in `moves`
// even steps, and lift.
export function stroke(from, to, ms, { id = 1, moves = 8, hold = 0 } = {}) {
  const steps = [{ type: "down", id, ...from }];
  for (let i = 1; i <= moves; i += 1) {
    steps.push({
      type: "move",
      id,
      x: from.x + ((to.x - from.x) * i) / moves,
      y: from.y + ((to.y - from.y) * i) / moves,
      wait: (i === 1 ? hold : 0) + ms / moves,
    });
  }
  steps.push({ type: "up", id, ...to });
  return steps;
}

/** The browser's own touch handling, and its page zoom. */
export async function realTouch(page) {
  const cdp = await page.context().newCDPSession(page);
  const send = (type, touchPoints) => cdp.send("Input.dispatchTouchEvent", { type, touchPoints });
  const frame = () => page.waitForTimeout(16);
  return {
    /** One finger from `from` to `to`, after holding still for `hold` ms. */
    async drag(from, to, { steps = 12, hold = 0 } = {}) {
      await send("touchStart", [from]);
      if (hold) await page.waitForTimeout(hold);
      for (let i = 1; i <= steps; i += 1) {
        await send("touchMove", [
          { x: from.x + ((to.x - from.x) * i) / steps, y: from.y + ((to.y - from.y) * i) / steps },
        ]);
        await frame();
      }
      await send("touchEnd", []);
    },
    /** Two fingers either side of `centre`, spreading from `from` px apart to `to`. */
    async pinch(centre, from, to, { steps = 15 } = {}) {
      const fingers = (gap) => [
        { x: centre.x - gap / 2, y: centre.y, id: 1 },
        { x: centre.x + gap / 2, y: centre.y, id: 2 },
      ];
      await send("touchStart", fingers(from));
      for (let i = 1; i <= steps; i += 1) {
        await send("touchMove", fingers(from + ((to - from) * i) / steps));
        await frame();
      }
      await send("touchEnd", []);
    },
    /** Pinch-zooms the page to `scale`, as a pinch would leave it. */
    zoom: (scale) => cdp.send("Emulation.setPageScaleFactor", { pageScaleFactor: scale }),
  };
}
