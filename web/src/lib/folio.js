// A score's folio: its tabs, their URLs (`#/score/<id>/<tab>`; the bare URL
// opens the view last chosen), and which tabs each kind of file has.

export const FOLIO_TABS = ["read", "play", "proof", "practice"];

// Context key for the stand's state (page on the stand, chrome showing),
// shared with the PDF reader.
export const STAND = Symbol("stand");

// Context key for what the player knows beyond the staff: bars still to check
// and where the Proof tab is.
export const PLAY_FACTS = Symbol("play facts");

export const TAB_LABELS = { read: "Read", play: "Play", proof: "Proof", practice: "Practice" };

const LAYOUT_FOR_TAB = { read: "pdf", play: "staff", proof: "side" };
const TAB_FOR_LAYOUT = { pdf: "read", staff: "play", side: "proof" };

/** A hash's score, tab (or null) and setlist, or null for a non-score URL. An
 * unknown tab opens as the bare URL would. */
export function scoreRoute(hash) {
  const m = String(hash ?? "").match(/^#\/score\/(\d+)(?:\/([a-z]+))?/);
  if (!m) return null;
  const tab = FOLIO_TABS.includes(m[2]) ? m[2] : null;
  return { id: Number(m[1]), tab };
}

/** The tabs a score of `fileType` has, in order. */
export function tabsFor(fileType, displayOnly = false) {
  if (fileType !== "pdf") return ["play", "practice"];
  return displayOnly ? ["read", "practice"] : FOLIO_TABS;
}

/** The view (ScoreCompare's layout) a tab shows, or null for one that is
 * not a view of the score. */
export function layoutForTab(tab) {
  return LAYOUT_FOR_TAB[tab] ?? null;
}

/** The tab on screen: the URL's when this file has it, else Play or Read, and
 * with none named the one the last chosen view belongs to. */
export function currentTab(tab, fileType, layout, displayOnly = false) {
  if (tab && tabsFor(fileType, displayOnly).includes(tab)) return tab;
  if (displayOnly && fileType === "pdf") return "read";
  if (tab || fileType !== "pdf") return "play";
  return TAB_FOR_LAYOUT[layout] ?? "read";
}

/** Whether moving from `from` to `to` keeps the score's views mounted: the
 * same score, between Read, Play, Proof and the bare URL. */
export function keepsViews(from, to) {
  const a = scoreRoute(from);
  const b = scoreRoute(to);
  const views = (r) => r.tab === null || layoutForTab(r.tab) !== null;
  return !!a && !!b && a.id === b.id && views(a) && views(b);
}

/** The bare URL of score `id`, which opens the view last chosen. */
export function scoreHref(id) {
  return `#/score/${id}`;
}

/** The URL of `tab` for score `id`, inside the walk through `setlist` when
 * there is one. */
export function folioHref(id, tab, setlist = null) {
  const walk = setlist != null ? `?setlist=${setlist}` : "";
  return `${scoreHref(id)}/${tab}${walk}`;
}
