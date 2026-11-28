// Real fret spacing (#287): fret n of a unit scale sits at u(n) = 1 - 2^(-n/12),
// rescaled so x(n) = width * u(n) / u(fretCount).

/** A fret wire's x-position in `width`'s units: 0 at the nut, `width` at
 * fret `fretCount` (floored at 1). `fret` may be fractional. */
export function fretX(fret, fretCount, width) {
  const count = Math.max(1, fretCount);
  if (fret <= 0) return 0;
  const unscaled = 1 - Math.pow(2, -fret / 12);
  const unscaledTotal = 1 - Math.pow(2, -count / 12);
  return (width * unscaled) / unscaledTotal;
}

/** The centre of the fret-N marker, between wires N-1 and N. Fret 0 (open)
 * is the caller's. */
export function fretMarkerX(fret, fretCount, width) {
  return (fretX(fret - 1, fretCount, width) + fretX(fret, fretCount, width)) / 2;
}

// Must match Neck.svelte's MARKER_R and its hit-circle padding (`MARKER_R + 8`).
const MARKER_R = 14;
const MAX_HIT_R = MARKER_R + 8;

/** A fret's tap radius: at most MAX_HIT_R and 1 short of half its cell (#287). Not for fret 0. */
export function hitRadius(fret, fretCount, width) {
  const cellWidth = fretX(fret, fretCount, width) - fretX(fret - 1, fretCount, width);
  return Math.min(MAX_HIT_R, cellWidth / 2 - 1);
}
