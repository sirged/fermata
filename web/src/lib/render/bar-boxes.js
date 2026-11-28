// Where each bar is drawn, in drawing-surface pixels; re-read after each render.

function boundsOf(api) {
  return api?.renderer?.boundsLookup ?? api?.boundsLookup ?? null;
}

function box(b) {
  return b ? { x: b.x, y: b.y, width: b.w, height: b.h } : null;
}

/** Each drawn bar as `{ bar, system, real, staff }`: `bar` from 1 in document
 * order, `system` the line from 0, `real` the whole bar, `staff` its staff lines. */
export function readBarBoxes(api) {
  const out = [];
  for (const system of boundsOf(api)?.staffSystems ?? []) {
    for (const master of system.bars ?? []) {
      const real = box(master.realBounds);
      if (!real) continue;
      out.push({
        bar: master.index + 1,
        system: system.index ?? 0,
        real,
        staff: box(master.lineAlignedBounds) ?? real,
      });
    }
  }
  return out;
}

/** The drawing surface's client rectangle, which the boxes are relative to. */
export function surfaceRectOf(host) {
  const surface = host?.querySelector(".at-surface") ?? host;
  return surface ? surface.getBoundingClientRect() : null;
}
