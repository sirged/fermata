// Bar review statuses (server/fermata/proof.py's) and the arithmetic behind a
// strip of bars (BarStrip.svelte), kept out of the components for testing.

export const BAR_STATUSES = ["unchecked", "to_check", "fixed", "confirmed"];

export const STATUS_INFO = {
  unchecked: { label: "Unchecked", shape: "ring", colour: "--status-unchecked" },
  to_check: { label: "To check", shape: "triangle", colour: "--status-to-check" },
  fixed: { label: "Fixed", shape: "diamond", colour: "--status-fixed" },
  confirmed: { label: "Confirmed", shape: "tick", colour: "--status-confirmed" },
};

/** How `status` is drawn and named; an unknown one as unchecked. */
export function statusInfo(status) {
  return STATUS_INFO[status] ?? STATUS_INFO.unchecked;
}

/** Bars as [{ bar, status }], from a plain list of statuses (bar 1 first) or a
 * list of { bar, status }. */
export function normaliseBars(bars) {
  if (!Array.isArray(bars)) return [];
  return bars.map((entry, i) =>
    entry && typeof entry === "object"
      ? { bar: Number(entry.bar ?? i + 1), status: entry.status ?? "unchecked" }
      : { bar: i + 1, status: entry ?? "unchecked" },
  );
}

/** How many bars are in each status, with every status present. */
export function countStatuses(bars) {
  const counts = Object.fromEntries(BAR_STATUSES.map((s) => [s, 0]));
  for (const { status } of normaliseBars(bars)) {
    counts[BAR_STATUSES.includes(status) ? status : "unchecked"] += 1;
  }
  return counts;
}

/** What a screen reader says for one bar: "Bar 12, to check", and ", current"
 * for the bar the reader is on. */
export function barLabel(bar, status, { current = false } = {}) {
  const words = `Bar ${bar}, ${statusInfo(status).label.toLowerCase()}`;
  return current ? `${words}, current` : words;
}

/** The index a key moves to from `index` (no wrapping; Page keys step `page`),
 * or null for a key the strip does not handle. */
export function stepIndex(index, key, length, page = 8) {
  if (length <= 0) return null;
  const at = Math.min(Math.max(index, 0), length - 1);
  const to = {
    ArrowRight: at + 1,
    ArrowDown: at + 1,
    ArrowLeft: at - 1,
    ArrowUp: at - 1,
    PageDown: at + page,
    PageUp: at - page,
    Home: 0,
    End: length - 1,
  }[key];
  if (to === undefined) return null;
  return Math.min(Math.max(to, 0), length - 1);
}

/** Whether bar `bar` gets its number written under the strip: the first,
 * every `every`th after it (1, 9, 17 ... for 8), the last, and the current. */
export function showsNumber(bar, { first = 1, last = bar, every = 8, current = null } = {}) {
  if (bar === current || bar === first || bar === last) return true;
  return every > 0 && (bar - first) % every === 0;
}

/** The least scroll that brings an item fully into view with `margin` px to
 * spare, or null when it is in view. Positions are in the scrolled content. */
export function scrollToReveal({ start, end, viewStart, viewSize, margin = 0, maxScroll = Infinity }) {
  const clamp = (v) => Math.min(Math.max(v, 0), maxScroll);
  if (start - margin < viewStart) return clamp(start - margin);
  if (end + margin > viewStart + viewSize) {
    // An item wider than the box lines up its start rather than its end.
    if (end - start + 2 * margin > viewSize) return clamp(start - margin);
    return clamp(end + margin - viewSize);
  }
  return null;
}

/** The next bar after `from` (or the first, if none is given) whose status is
 * `status`, wrapping round to the start; null when there is none. */
export function nextBarWith(bars, status, from = null) {
  const list = normaliseBars(bars);
  if (!list.length) return null;
  const start = from == null ? -1 : list.findIndex((b) => b.bar === from);
  for (let step = 1; step <= list.length; step++) {
    const entry = list[(start + step + list.length) % list.length];
    if (entry.status === status) return entry.bar;
  }
  return null;
}
