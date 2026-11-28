// Polyphonic selection: a cross-voice unison draws two heads in one place, and
// repeated clicks cycle through them (editor-seam.js hitTestNote).
import { test, expect } from "@playwright/test";

import { OVERLAP_MUSICXML, POLY_MUSICXML } from "./fixtures/editor-poly.js";
import { openEditor, settledHeadPoint } from "./support/editor.js";
import { staffWrap as wrap } from "./support/score.js";

// These click several times at a headPoint() spot, so wait for the layout to
// settle after edit mode; noteCount() is already right before it.
async function openSettledEditor(page, content, expected) {
  await openEditor(page, content, expected);
  await settledHeadPoint(page, 0);
}

async function selectedOrdinal(page) {
  const v = await wrap(page).getAttribute("data-editor-selected");
  return v == null ? null : Number(v);
}

test.describe("note editor - polyphonic selection", () => {
  test("a note in each voice selects with the divergence guard green", async ({ page }) => {
    await openSettledEditor(page, POLY_MUSICXML, 52);

    const p0 = await page.evaluate(() => window.__scoreEditor.headPoint(0));
    expect(p0).toBeTruthy();
    await page.mouse.click(p0.x, p0.y);
    await expect(wrap(page)).toHaveAttribute("data-editor-selected", "0");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-voice", "1");
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");

        // A voice 2 note reads voice 2 from both the document and the renderer.
    const v2 = await page.evaluate(() => {
      const h = window.__scoreEditor;
      for (let i = 0; i < h.noteCount(); i++) {
        if (h.viewInfo(i)?.voice === 2) return i;
      }
      return -1;
    });
    expect(v2).toBeGreaterThan(-1);
    const pv2 = await page.evaluate((i) => window.__scoreEditor.headPoint(i), v2);
    await page.mouse.click(pv2.x, pv2.y);
    await expect(wrap(page)).toHaveAttribute("data-editor-selected", String(v2));
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-voice", "2");
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");
  });

  test("overlapping-voice note heads are each reachable by click-cycling", async ({ page }) => {
    await openSettledEditor(page, OVERLAP_MUSICXML, 4);

        // Ordinals 0 (voice 1) and 2 (voice 2) are the unison; check it overlaps.
    const geom = await page.evaluate(() => {
      const h = window.__scoreEditor;
      return {
        p0: h.headPoint(0),
        p2: h.headPoint(2),
        v0: h.viewInfo(0),
        v2: h.viewInfo(2),
        hit: h.hitTest(h.headPoint(0).x, h.headPoint(0).y),
      };
    });
    expect(geom.v0.midi).toBe(64); // E4
    expect(geom.v2.midi).toBe(64); // E4 - the unison
    expect(geom.v0.voice).toBe(1);
    expect(geom.v2.voice).toBe(2);
    expect(Math.abs(geom.p0.x - geom.p2.x)).toBeLessThanOrEqual(3);
    expect(Math.abs(geom.p0.y - geom.p2.y)).toBeLessThanOrEqual(3);

    const spot = geom.p0;
    await page.mouse.click(spot.x, spot.y);
    await expect(wrap(page)).toHaveAttribute("data-editor-selected", /^(0|2)$/);
    const first = await selectedOrdinal(page);
    expect([0, 2]).toContain(first);
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");
    const firstVoice = await wrap(page).getAttribute("data-editor-selected-voice");

    await page.mouse.click(spot.x, spot.y);
    await expect
      .poll(() => selectedOrdinal(page), "a second click at the same spot should cycle to the other overlapping note")
      .not.toBe(first);
    const second = await selectedOrdinal(page);
    expect([0, 2]).toContain(second);
    expect(second).not.toBe(first);
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");
    const secondVoice = await wrap(page).getAttribute("data-editor-selected-voice");

    expect(new Set([first, second])).toEqual(new Set([0, 2]));
    expect(new Set([firstVoice, secondVoice])).toEqual(new Set(["1", "2"]));

    await page.mouse.click(spot.x, spot.y);
    await expect.poll(() => selectedOrdinal(page)).toBe(first);
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");
  });

    // Cycling is tied to the spot: clicking elsewhere and back starts afresh.
  test("moving the click elsewhere resets the overlap cycle", async ({ page }) => {
    await openSettledEditor(page, OVERLAP_MUSICXML, 4);
    const spot = await page.evaluate(() => window.__scoreEditor.headPoint(0));
    const other = await page.evaluate(() => window.__scoreEditor.headPoint(1));

    await page.mouse.click(spot.x, spot.y);
    const first = await selectedOrdinal(page);
    await page.mouse.click(other.x, other.y);
    await expect(wrap(page)).toHaveAttribute("data-editor-selected", "1");
    await page.mouse.click(spot.x, spot.y);
    await expect.poll(() => selectedOrdinal(page)).toBe(first);
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");
  });
});
