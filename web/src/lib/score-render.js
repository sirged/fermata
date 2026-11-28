// The seam to the notation renderer: only ./render/ imports it (docs/rendering.md).
// Importing this loads the renderer; theme names come from ./score-themes.js.

export { UNRENDERABLE_MESSAGE, tabWithheldMessage } from "./render/profiles.js";
export { createScoreView } from "./render/view.js";
export { createExcerpt } from "./render/excerpt.js";
