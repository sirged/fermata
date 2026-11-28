// Numeric input coercion shared by the screens. No runes and no imports.

/** `value` as a whole count: floored, never negative, 0 for anything that is
 * not a number. */
export function wholeCount(value) {
  return Math.max(0, Math.floor(Number(value) || 0));
}

/** A form field as a whole number (the server takes whole numbers), or null when
 * empty or not a number: Number(null) is 0, but empty means unset. */
export function numberOrNull(value) {
  if (value === "" || value == null) return null;
  const n = Number(value);
  return Number.isNaN(n) ? null : Math.round(n);
}

/** `n` modulo `m`, never negative (JS's % keeps the dividend's sign). */
export function mod(n, m) {
  return ((n % m) + m) % m;
}
