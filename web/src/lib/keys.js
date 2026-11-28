// Keyboard helpers shared by the score page's window-level shortcuts.

/** Whether a keydown aimed at `el` belongs to a field being typed into, so a
 * single-key shortcut must leave it alone. */
export function isTypingTarget(el) {
  const tag = el?.tagName;
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || !!el?.isContentEditable;
}

/** Whether a keydown carries Ctrl, Cmd or Alt, so it belongs to the browser
 * or the system rather than to a single-key shortcut. Shift does not count. */
export function hasCommandModifier(e) {
  return !!(e?.ctrlKey || e?.metaKey || e?.altKey);
}
