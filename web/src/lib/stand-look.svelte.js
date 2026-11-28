// The stand's look, dark (page inverted) or light. Follows the app theme until
// picked on the stand, then kept per device. Separate so it doesn't load PDF.js.
import { getSettings } from "./settings.svelte.js";
import { readPref, writeFlag } from "./storage.js";

const KEY = "fermata.pdfDarkMode";

const settings = getSettings();
const stored = readPref(KEY, null, ["on", "off"]);
const look = $state({ chosen: stored == null ? null : stored === "on" });

export const standLook = {
  /** Whether the stand is dark right now. */
  get dark() {
    return look.chosen ?? settings.app_theme !== "paper";
  },
  /** The app theme the stand is drawn in. */
  get theme() {
    return this.dark ? "practice" : "paper";
  },
  toggle() {
    look.chosen = !this.dark;
    writeFlag(KEY, look.chosen);
  },
};
