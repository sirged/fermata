// What the header shows about the reverse-proxy identity (#16, #293). Display only.

/** What to show for `GET /api/me`, or null when proxy auth is off. */
export function identityLabel(me) {
  if (!me || !me.enabled) return null;
  return me.username || "no identity on this request";
}
