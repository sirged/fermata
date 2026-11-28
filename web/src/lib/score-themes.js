// The staff themes as plain data, so the settings can name a theme without
// loading the notation library (render/layout-theme.js resolves the tokens).

/** Staff themes; must match SETTINGS_CHOICES["staff_theme"] in routes/settings.py
 * (checked by server/tests/test_settings_api.py). */
export const SCORE_THEMES = ["parchment", "noir", "print"];

/** Each theme's paper and four renderer colours as `[css property, fallback]`.
 * Fallbacks stay hex: they go straight to the renderer's parser. */
export const THEME_TOKENS = {
  parchment: {
    surface: ["--score-surface", "#f7f2e6"],
    ink: ["--score-ink", "#241d0f"],
    inkSoft: ["--score-ink-soft", "#6f6045"],
    line: ["--score-line", "#b3a284"],
    accent: ["--score-accent", "#8a6a24"],
  },
  // Maximum contrast for a dim room or a bright stage: true black.
  noir: {
    surface: ["--score-noir-surface", "#000000"],
    ink: ["--score-noir-ink", "#f5f3ea"],
    inkSoft: ["--score-noir-ink-soft", "#9a9488"],
    line: ["--score-noir-line", "#4a4438"],
    accent: ["--score-noir-accent", "#e6c377"],
  },
  // The printed-page look: black ink on white, most legible under harsh light.
  print: {
    surface: ["--score-print-surface", "#ffffff"],
    ink: ["--score-print-ink", "#14110a"],
    inkSoft: ["--score-print-ink-soft", "#6b6558"],
    line: ["--score-print-line", "#c9c3b3"],
    accent: ["--score-print-accent", "#8a6a24"],
  },
};
