// A score title as a filesystem-safe download name (#270). The stem leaves room
// under Windows' 255-character component for the extension and a " (1)" suffix.
export const STEM_MAX_LENGTH = 120;

// The fallback Library.svelte shows for an untitled score, so both exports match.
const FALLBACK_STEM = "Untitled";

// Path separators and reserved shell characters.
const RESERVED_CHARS = "/\\:*?\"<>|";

/** A title as a filename stem: reserved and control characters removed,
 * whitespace collapsed, edge dots stripped, capped, "Untitled" when empty. */
export function sanitizeFilename(name) {
  const source = name ?? "";
  let kept = "";
  for (const ch of source) {
    const code = ch.codePointAt(0);
    if (code <= 0x1f || code === 0x7f) continue; // control characters
    if (RESERVED_CHARS.includes(ch)) continue; // path/shell-reserved
    kept += ch;
  }
  const stripped = kept
    .replace(/\s+/g, " ")
    .trim()
    .replace(/^\.+|\.+$/g, "");
  if (!stripped) return FALLBACK_STEM;
  return stripped.slice(0, STEM_MAX_LENGTH);
}

/** sanitizeFilename(name) with ".mid" appended - the full download name. */
export function midiFilename(name) {
  return `${sanitizeFilename(name)}.mid`;
}
