// Real fret spacing (#287): spacing shrinks fret over fret, fret 12 sits at
// half the scale length, and the last drawn fret lands at the board's width.
import { expect, test } from "@playwright/test";

import { fretMarkerX, fretX, hitRadius } from "../../src/lib/trainer/neck-geometry.js";

const WIDTH = 1200;

// Neck.svelte's per-fret unit, which sizes the whole board: hitRadius's clamp
// matters only at the width a real neck draws.
const FRET_WIDTH = 62;
const boardWidth = (fretCount) => fretCount * FRET_WIDTH;

test("fret spacing strictly decreases toward the body - a real neck, not a diagram", () => {
  const count = 24;
  const gaps = [];
  for (let n = 1; n <= count; n++) {
    gaps.push(fretX(n, count, WIDTH) - fretX(n - 1, count, WIDTH));
  }
  for (let i = 1; i < gaps.length; i++) {
    expect(gaps[i], `gap at fret ${i + 1} vs fret ${i}`).toBeLessThan(gaps[i - 1]);
  }
  expect(gaps[0]).toBeGreaterThan(gaps[11]);
});

test("the twelfth fret sits at half the open-string (unfretted scale) length when 24 frets are drawn", () => {
  const count = 24;
  // Fret n sits at 1 - 2^(-n/12) of the scale length, so the scale length is
  // WIDTH / (1 - 2^(-count/12)).
  const scaleLength = WIDTH / (1 - Math.pow(2, -count / 12));
  expect(Math.abs(fretX(12, count, WIDTH) - scaleLength / 2)).toBeLessThan(1);
});

test("the last drawn fret lands exactly at the total width, whatever the fret count", () => {
  for (const count of [1, 12, 22, 24]) {
    expect(Math.abs(fretX(count, count, WIDTH) - WIDTH)).toBeLessThan(1e-9);
  }
  // The nut (fret 0) is unmoved - still the origin.
  expect(fretX(0, 24, WIDTH)).toBe(0);
});

test("a marker centre sits midway between the two fret wires it lies between", () => {
  const count = 24;
  for (const fret of [1, 5, 12, 24]) {
    const expected = (fretX(fret - 1, count, WIDTH) + fretX(fret, count, WIDTH)) / 2;
    expect(fretMarkerX(fret, count, WIDTH)).toBeCloseTo(expected, 9);
  }
});

// Hit circles shrink with the frets, or neighbours overlap on a 22- or 24-fret
// neck and a tap near the edge hits the wrong fret (#287).

test("adjacent hit circles never overlap, at every fret count real instruments ship", () => {
  for (const count of [12, 22, 24]) {
    const width = boardWidth(count);
    for (let n = 1; n < count; n++) {
      const xHere = fretMarkerX(n, count, width);
      const xNext = fretMarkerX(n + 1, count, width);
      const rHere = hitRadius(n, count, width);
      const rNext = hitRadius(n + 1, count, width);
      expect(
        xNext - xHere,
        `frets ${n} and ${n + 1} of ${count}: centre gap ${xNext - xHere} vs radii ${rHere} + ${rNext}`,
      ).toBeGreaterThan(rHere + rNext);
    }
  }
});

test("at 12 frets, spacing is generous enough that the hit radius is not clamped", () => {
  const count = 12;
  const width = boardWidth(count);
  // Every fret but the last, whose narrowest cell sits at the clamp's edge.
  for (let n = 1; n < count; n++) {
    expect(hitRadius(n, count, width), `fret ${n} of ${count}`).toBe(22);
  }
});

test("at 22 and 24 frets, the high frets DO get clamped below the unclamped 22", () => {
  for (const count of [22, 24]) {
    const width = boardWidth(count);
    expect(hitRadius(count, count, width)).toBeLessThan(22);
  }
});

// A fixed radius must fail the disjointness check at 22 and 24 frets.
function fixedHitRadius() {
  return 22;
}

test("a fixed (unclamped) hit radius fails the disjointness claim at 22 and 24 frets", () => {
  for (const count of [22, 24]) {
    const width = boardWidth(count);
    let sawOverlap = false;
    for (let n = 1; n < count; n++) {
      const xHere = fretMarkerX(n, count, width);
      const xNext = fretMarkerX(n + 1, count, width);
      const gap = xNext - xHere;
      if (gap <= fixedHitRadius() + fixedHitRadius()) sawOverlap = true;
    }
    expect(sawOverlap, `fret count ${count}`).toBe(true);
  }
});

// Linear spacing must fail the geometry checks above.
function linearFretX(fret, fretCount, width) {
  const count = Math.max(1, fretCount);
  return (width * fret) / count;
}

test("a linear (constant-spacing) layout fails both the decreasing-gap and the twelfth-fret claims", () => {
  const count = 24;
  const gaps = [];
  for (let n = 1; n <= count; n++) {
    gaps.push(linearFretX(n, count, WIDTH) - linearFretX(n - 1, count, WIDTH));
  }
  const strictlyDecreasing = gaps.every((g, i) => i === 0 || g < gaps[i - 1]);
  expect(strictlyDecreasing).toBe(false);

  const scaleLength = WIDTH / (1 - Math.pow(2, -count / 12));
  expect(Math.abs(linearFretX(12, count, WIDTH) - scaleLength / 2)).toBeGreaterThan(1);
});
