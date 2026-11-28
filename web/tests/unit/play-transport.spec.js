// The Play tab's transport arithmetic and wording: speed steps, the tempo
// ladder's rungs and climb, and how tuning, capo and bars are written.
import { expect, test } from "@playwright/test";

import {
  SPEED_MAX,
  SPEED_MIN,
  barsLabel,
  capoLabel,
  ladderAfterPass,
  ladderProgressText,
  ladderRungs,
  ladderStart,
  playedBpm,
  speedPercent,
  startupEstimate,
  stepSpeed,
  tuningLabel,
} from "../../src/lib/play-transport.js";

test("− and + move the speed by 5%, onto whole steps, and stay in range", () => {
  expect(stepSpeed(1, 1)).toBe(1.05);
  expect(stepSpeed(1, -1)).toBe(0.95);
  expect(stepSpeed(0.75, -1)).toBe(0.7);
  // a speed the ladder left between steps moves to the next step its way
  expect(stepSpeed(0.62, 1)).toBe(0.65);
  expect(stepSpeed(0.62, -1)).toBe(0.6);
  expect(stepSpeed(SPEED_MIN, -1)).toBe(SPEED_MIN);
  expect(stepSpeed(SPEED_MAX, 1)).toBe(SPEED_MAX);
  expect(stepSpeed(SPEED_MAX - 0.02, 1)).toBe(SPEED_MAX);
});

test("the readout's tempo is the score's times the speed, and only with a score tempo", () => {
  expect(playedBpm(96, 0.75)).toBe(72);
  expect(playedBpm(90, 0.6)).toBe(54);
  expect(playedBpm(null, 0.75)).toBeNull();
  expect(playedBpm(0, 1)).toBeNull();
  expect(speedPercent(0.75)).toBe(75);
  expect(speedPercent(1.0500000001)).toBe(105);
});

test("a ladder's rungs run from its start to its target, the target the last even off the step", () => {
  expect(ladderRungs(60, 5, 80)).toEqual([60, 65, 70, 75, 80]);
  expect(ladderRungs(60, 7, 80)).toEqual([60, 67, 74, 80]);
  expect(ladderRungs(60, 5, 60)).toEqual([60]);
  expect(ladderRungs(70, 5, 60)).toEqual([70]);
});

test("the climb steps up a rung after each pass, or after the passes a step asks", () => {
  const rungs = [60, 70, 80];
  let climb = ladderStart();
  expect(climb).toEqual({ rung: 0, pass: 0, played: 0 });
  // one pass a step
  climb = ladderAfterPass(climb, rungs, 1);
  expect(climb).toEqual({ rung: 1, pass: 0, played: 1 });
  // two passes a step
  climb = ladderAfterPass(ladderStart(), rungs, 2);
  expect(climb).toEqual({ rung: 0, pass: 1, played: 1 });
  climb = ladderAfterPass(climb, rungs, 2);
  expect(climb).toEqual({ rung: 1, pass: 0, played: 2 });
  // on the last rung it stays, counting on
  climb = { rung: 2, pass: 0, played: 4 };
  climb = ladderAfterPass(climb, rungs, 2);
  climb = ladderAfterPass(climb, rungs, 2);
  climb = ladderAfterPass(climb, rungs, 2);
  expect(climb.rung).toBe(2);
  expect(climb.played).toBe(7);
});

test("the climb in words names the step and the pass, and the target once there", () => {
  const rungs = [60, 64, 68, 72, 76, 80, 84];
  expect(ladderProgressText({ rung: 3, pass: 0, played: 6 }, rungs, 2)).toBe("Step 4 of 7 · pass 1 of 2");
  expect(ladderProgressText({ rung: 3, pass: 1, played: 7 }, rungs, 2)).toBe("Step 4 of 7 · pass 2 of 2");
  expect(ladderProgressText({ rung: 6, pass: 0, played: 12 }, rungs, 2)).toBe("Step 7 of 7 · at the target");
});

test("a tuning is said as standard, or as its strings from the lowest", () => {
  expect(tuningLabel([40, 45, 50, 55, 59, 64])).toBe("Standard tuning");
  expect(tuningLabel([28, 33, 38, 43])).toBe("Standard tuning");
  expect(tuningLabel([38, 45, 50, 55, 59, 64])).toBe("D A D G B E");
  expect(tuningLabel([39, 44, 49, 54, 58, 63])).toBe("E♭ A♭ D♭ G♭ B♭ E♭");
  expect(tuningLabel([])).toBe("");
  expect(tuningLabel(undefined)).toBe("");
});

test("a capo is written as guitarists write it, and none is nothing", () => {
  expect(capoLabel(2)).toBe("Capo II");
  expect(capoLabel(7)).toBe("Capo VII");
  expect(capoLabel(14)).toBe("Capo 14");
  expect(capoLabel(0)).toBe("");
  expect(capoLabel(undefined)).toBe("");
  expect(barsLabel(1)).toBe("1 bar");
  expect(barsLabel(63)).toBe("63 bars");
});

test("the player's start-up is the quickest of its first starts, then the median of the last few", () => {
  expect(startupEstimate([])).toBeNull();
  // a slow first start does not set it, nor half of it
  expect(startupEstimate([900])).toBe(900);
  expect(startupEstimate([900, 70])).toBe(70);
  expect(startupEstimate([70, 900])).toBe(70);
  // from three on, the median, so one slow start among them does not count
  expect(startupEstimate([900, 70, 80])).toBe(80);
  expect(startupEstimate([70, 80, 900, 75])).toBe(77.5);
  expect(startupEstimate([60, 70, 80, 90, 900])).toBe(80);
});
