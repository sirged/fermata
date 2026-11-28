// Small wording helpers shared by every screen: counts, clocks, bar spans and
// lists. No runes and no imports, so all of it is unit-tested directly.

/** The word for `n` of something: "bar" for one, "bars" for any other count. */
export function pluralWord(n, one, many = `${one}s`) {
  return n === 1 ? one : many;
}

/** "1 bar", "3 bars"; `zero` replaces the whole phrase for none ("no days"). */
export function plural(n, one, many = `${one}s`, { zero } = {}) {
  if (n === 0 && zero != null) return zero;
  return `${n} ${pluralWord(n, one, many)}`;
}

/** A running clock: "0:59", "59:59", then "1:00:00" from an hour on. */
export function clockLabel(seconds) {
  const total = Math.max(0, Math.floor(Number(seconds) || 0));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  const pad = (n) => String(n).padStart(2, "0");
  return h ? `${h}:${pad(m)}:${pad(s)}` : `${m}:${pad(s)}`;
}

/** "bar 4", "bars 12-16", or with `caps` "Bars 12–16" (en dash); "" with no
 * start. `noun` counts something else the same way ("page"). */
export function barSpan(from, to, { caps = false, noun = "bar" } = {}) {
  if (from == null) return "";
  const one = caps ? capitalise(noun) : noun;
  if (to == null || to === from) return `${one} ${from}`;
  return caps ? `${one}s ${from}–${to}` : `${one}s ${from}-${to}`;
}

/** "a", "a and b", "a, b and c"; past `max` items the rest are counted:
 * "a, b, c and 9 more". */
export function joinList(items, { max = Infinity } = {}) {
  const words = (items ?? []).map(String);
  if (words.length > max) return `${words.slice(0, max).join(", ")} and ${words.length - max} more`;
  if (words.length <= 1) return words.join("");
  return `${words.slice(0, -1).join(", ")} and ${words.at(-1)}`;
}

/** `text` with its first letter upper case. */
export function capitalise(text) {
  const s = String(text ?? "");
  return s ? s[0].toUpperCase() + s.slice(1) : "";
}
