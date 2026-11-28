// Holding the screen awake: asked for again when the page comes back, and let
// go however the release and the request interleave.
import { expect, test } from "@playwright/test";

import { holdAwake } from "../../src/lib/wake-lock.js";

/** A navigator whose wake lock hands out sentinels the test can resolve. */
function fakes() {
  const held = [];
  const pending = [];
  const nav = {
    wakeLock: {
      request: () =>
        new Promise((resolve) => {
          pending.push(() => {
            const sentinel = new EventTarget();
            sentinel.released = false;
            sentinel.release = async () => {
              sentinel.released = true;
              sentinel.dispatchEvent(new Event("release"));
            };
            held.push(sentinel);
            resolve(sentinel);
          });
        }),
    },
  };
  const doc = new EventTarget();
  doc.visibilityState = "visible";
  const grant = async () => {
    pending.shift()();
    await new Promise((r) => setTimeout(r));
  };
  return { nav, doc, held, pending, grant };
}

test("a lock is held until released, and asked for again after the page was hidden", async () => {
  const { nav, doc, held, pending, grant } = fakes();
  const release = holdAwake({ nav, doc });
  await grant();
  expect(held).toHaveLength(1);
  // The system lets it go while the page is hidden.
  doc.visibilityState = "hidden";
  await held[0].release();
  doc.visibilityState = "visible";
  doc.dispatchEvent(new Event("visibilitychange"));
  await grant();
  expect(held).toHaveLength(2);
  await release();
  expect(held[1].released).toBe(true);
  doc.dispatchEvent(new Event("visibilitychange"));
  expect(pending).toHaveLength(0);
});

test("a release while the request is still out lets the late lock go at once", async () => {
  const { nav, doc, held, grant } = fakes();
  const release = holdAwake({ nav, doc });
  await release();
  await grant();
  expect(held[0].released).toBe(true);
});

test("without a wake lock nothing is asked for and release still resolves", async () => {
  const doc = new EventTarget();
  const release = holdAwake({ nav: {}, doc });
  await expect(release()).resolves.toBeUndefined();
});
