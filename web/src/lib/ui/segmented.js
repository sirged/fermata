// Keys and the tab stop for Segmented.svelte. A disabled option is never
// chosen by a key and never holds the tab stop.

const STEPS = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 };

/** The value `key` moves the choice to, or null. Arrows wrap, as in a radio
 * group; with nothing chosen, Right picks the first and Left the last. */
export function stepChoice(options, value, key) {
  const enabled = options.filter((o) => !o.disabled);
  if (!enabled.length) return null;
  if (key === "Home") return enabled[0].value;
  if (key === "End") return enabled.at(-1).value;
  const step = STEPS[key];
  if (!step) return null;
  const at = options.findIndex((o) => o.value === value);
  if (at === -1) return (step > 0 ? enabled[0] : enabled.at(-1)).value;
  const n = options.length;
  for (let i = 1; i <= n; i++) {
    const next = options[(((at + step * i) % n) + n) % n];
    if (!next.disabled) return next.value;
  }
  return null;
}

/** The value Tab lands on: the chosen option, else the first enabled one;
 * undefined when none is, so the control is skipped. */
export function tabStop(options, value) {
  const chosen = options.find((o) => o.value === value && !o.disabled);
  return (chosen ?? options.find((o) => !o.disabled))?.value;
}
