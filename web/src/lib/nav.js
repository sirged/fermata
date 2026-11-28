// The global nav: its items, which one each page belongs to, and pages without it.

export const NAV_ITEMS = [
  { id: "library", label: "Library", href: "#/", icon: "library" },
  { id: "setlists", label: "Setlists", href: "#/setlists", icon: "setlists" },
  { id: "practice", label: "Practice", href: "#/practice", icon: "practice" },
  { id: "trainers", label: "Trainers", href: "#/trainers", icon: "trainers" },
  // Proof: the pieces with bars still to check. AppShell shows how many.
  { id: "proof", label: "Proof", href: "#/proof", icon: "proof" },
  { id: "settings", label: "Settings", href: "#/settings", icon: "settings" },
];

// The nav item lit for each page (App.svelte's page names). A page not here
// shows the nav with nothing lit.
const ITEM_FOR_PAGE = {
  library: "library",
  setlists: "setlists",
  setlist: "setlists",
  practice: "practice",
  trainers: "trainers",
  metronome: "trainers",
  "ear-training": "trainers",
  fretboard: "trainers",
  chords: "trainers",
  proof: "proof",
  settings: "settings",
};

// The score viewer, for a score and for the demo, has the whole screen: on a
// music stand every pixel goes to the page, and gig mode lives inside it.
const WITHOUT_NAV = new Set(["score", "demo"]);

/** The id of the nav item `page` belongs to, or null. */
export function navItemFor(page) {
  return ITEM_FOR_PAGE[page] ?? null;
}

/** Whether `page` shows the global nav. */
export function showsNav(page) {
  return !WITHOUT_NAV.has(page);
}
