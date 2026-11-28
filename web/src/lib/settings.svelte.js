// User preferences, stored on the server so they follow the player; one shared
// live object, so a write shows everywhere at once.
import { api } from "./api.js";
// From score-themes.js, not the renderer layer, so that every page that reads
// a setting does not load the renderer with it.
import { SCORE_THEMES } from "./score-themes.js";
import { APP_THEMES, currentAppTheme } from "./theme.js";

export const STAFF_THEMES = SCORE_THEMES;

export const STAFF_THEME_LABELS = {
  parchment: "Parchment",
  noir: "White on black",
  print: "Black on white",
};

// Each theme's CSS token prefix, so a swatch uses the staff's own values.
export const STAFF_THEME_TOKEN_PREFIX = {
  parchment: "--score",
  noir: "--score-noir",
  print: "--score-print",
};

// Decides the seven days a practice goal counts. Kept in step with
// SETTINGS_CHOICES["week_starts_on"] in routes/settings.py.
export const WEEK_STARTS = ["monday", "sunday"];

export const WEEK_START_LABELS = {
  monday: "Monday",
  sunday: "Sunday",
};

// The app's look - see theme.js, which puts it on the page.
export { APP_THEMES };

// app_theme starts as the look index.html already applied, not the server
// default, so a light page doesn't flip to dark and back while loading.
const DEFAULTS = { staff_theme: STAFF_THEMES[0], week_starts_on: WEEK_STARTS[0], app_theme: APP_THEMES[0] };

const settings = $state({ ...DEFAULTS, app_theme: currentAppTheme() });

// Keys a local write has touched: the initial GET can land after a write, and
// must never undo it.
const written = new Set();

let loadPromise = null;

function load() {
  if (loadPromise) return loadPromise;
  loadPromise = api
    .settings()
    .then((s) => {
      const merged = { ...DEFAULTS, ...s };
      for (const [key, value] of Object.entries(merged)) {
        if (!written.has(key)) settings[key] = value;
      }
    })
    .catch(() => {
      // network down, backend not deployed yet, etc - the defaults already
      // in `settings` are a perfectly usable fresh-install behaviour
    });
  return loadPromise;
}

load();

/** The live settings object. Mutating it directly does not persist a change -
 * use setSetting for that. */
export function getSettings() {
  return settings;
}

/** Write one setting, optimistically, then adopt what the server stored;
 * rolled back if rejected. */
export async function setSetting(key, value) {
  written.add(key);
  settings[key] = value;
  try {
    const saved = await api.putSettings({ [key]: value });
    Object.assign(settings, saved);
  } catch (e) {
    // Roll back to a fresh GET, not the current value (maybe only the
    // pre-load default) or the cached load (maybe older than this write).
    try {
      const fresh = await api.settings();
      settings[key] = fresh[key] ?? DEFAULTS[key];
    } catch {
      // can't even confirm the real value - leave the optimistic write in
      // place rather than snap to a guessed default
    }
    throw e;
  }
}
