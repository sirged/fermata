// The app theme, a server setting; index.html reads a local copy before first
// paint. Kept in step with routes/settings.py (test_settings_api.py checks).
import { writePref } from "./storage.js";

export const APP_THEMES = ["practice", "paper"];

export const APP_THEME_LABELS = {
  practice: "Practice room",
  paper: "Paper",
};

// What each look is, said plainly next to its name.
export const APP_THEME_NOTES = {
  practice: "Dark",
  paper: "Light",
};

/** The localStorage key index.html reads before the first paint. */
export const APP_THEME_KEY = "fermata.theme";

/** The look the page is in right now: the one index.html put on from the
 * local copy, or the default. */
export function currentAppTheme() {
  const shown = typeof document === "undefined" ? null : document.documentElement.dataset.theme;
  return APP_THEMES.includes(shown) ? shown : APP_THEMES[0];
}

/** Put `theme` on the page, remember it on this device, and repaint the
 * browser's chrome to match. An unknown name is ignored. */
export function applyAppTheme(theme) {
  if (!APP_THEMES.includes(theme)) return;
  const root = document.documentElement;
  if (root.dataset.theme !== theme) root.dataset.theme = theme;
  // Where storage is refused, the server copy still holds the choice.
  writePref(APP_THEME_KEY, theme);
  syncThemeColor();
}

/** Point the theme-color meta at the page's current --bg. index.html can only
 * carry the default theme's, since the browser reads it before any CSS. */
export function syncThemeColor() {
  const meta = document.querySelector('meta[name="theme-color"]');
  if (!meta) return;
  const bg = getComputedStyle(document.documentElement).getPropertyValue("--bg").trim();
  if (bg && meta.getAttribute("content") !== bg) meta.setAttribute("content", bg);
}
