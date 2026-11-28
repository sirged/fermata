// Opening the note editor and driving it. The open helpers stub score 1 via
// fixtures/editor-score.js; the selection helpers work on any score view.
import { expect } from "@playwright/test";

import { EDITOR_MUSICXML, stubEditorApi } from "../fixtures/editor-score.js";
import { openTab } from "./folio.js";
import { renderedOk } from "./score.js";

// TabViewer's root, which carries the data-editor-* attributes; matched by that
// attribute so it works beside a PDF and on a native file.
export const editorWrap = (page) => page.locator(".wrap[data-editor-available]");

export const fretInput = (page) => page.locator(".edit-fields input");
export const durationSelect = (page) => page.locator(".edit-fields label", { hasText: "Duration" }).locator("select");
export const dotsSelect = (page) => page.locator(".edit-fields label", { hasText: "Dots" }).locator("select");
export const tieButton = (page) => page.locator(".edit-fields .tie-toggle");

/** Turns on window.__scoreEditorHarness: opt-in, set before load, kept across reloads. */
async function enableHarness(page) {
  await page.addInitScript(() => {
    window.__fermataEditorHarness = true;
  });
}

// Picks folio tab `layout` (or null to stay) and waits for the staff. Defaults
// to Play: in Proof the staff is half width and the arrows go to the PDF pane.
export async function chooseLayout(page, { layout = "play", timeout } = {}) {
  await page.waitForSelector(".staff-render");
  if (layout) await openTab(page, layout);
  await renderedOk(page, { timeout });
}

// Stubs score 1 with `content`, opens it at the tab's URL (one history entry)
// and waits for the render. Returns the stub's handle (`saved.content`).
export async function openStubbedScore(page, content = EDITOR_MUSICXML, { layout = "play", harness = false, timeout } = {}) {
  if (harness) await enableHarness(page);
  const handle = await stubEditorApi(page, content);
  await page.goto(layout ? `/#/score/1/${layout}` : "/#/score/1");
  await chooseLayout(page, { layout: null, timeout });
  return handle;
}

// Enters edit mode and waits for all `expected` notes: edit mode re-renders,
// so this is the barrier later reads wait behind.
export async function enterEditor(page, expected = 8, { harness = false } = {}) {
  await page.getByRole("button", { name: "Edit notes" }).click();
  await expect(editorWrap(page)).toHaveAttribute("data-editor-active", "true");
  await expect.poll(() => page.evaluate(() => window.__scoreEditor?.noteCount() ?? 0)).toBe(expected);
  if (harness) {
    await expect.poll(() => page.evaluate(() => window.__scoreEditorHarness?.count() ?? 0)).toBe(expected);
  }
}

/** openStubbedScore on the full-width staff, then enterEditor. */
export async function openEditor(page, content = EDITOR_MUSICXML, expected = 8, { harness = false } = {}) {
  const handle = await openStubbedScore(page, content, { harness });
  await enterEditor(page, expected, { harness });
  return handle;
}

// Note `ordinal`'s head point once it holds still across two reads: the panel's
// reflow moves the staff after alphaTab's postRenderFinished.
export async function settledHeadPoint(page, ordinal) {
  let prev = null;
  let point = null;
  // `expect.poll(` on one line, so the out-of-band check sees a retrying block.
  await expect.poll(
    async () => {
      point = await page.evaluate((o) => window.__scoreEditor?.headPoint(o) ?? null, ordinal);
      const key = point ? `${Math.round(point.x)},${Math.round(point.y)}` : null;
      const stable = key != null && key === prev;
      prev = key;
      return stable;
    },
    { message: `note ${ordinal} has a clickable head that holds still` },
  ).toBe(true);
  return point;
}

/** Clicks note `ordinal`'s head and checks exactly that note is selected. */
export async function selectNote(page, ordinal) {
  const point = await settledHeadPoint(page, ordinal);
  await page.mouse.click(point.x, point.y);
  await expect(editorWrap(page)).toHaveAttribute("data-editor-selected", String(ordinal));
}

/** Selects note `ordinal` and types `fret` into the panel's fret field. */
export async function setFret(page, ordinal, fret) {
  await selectNote(page, ordinal);
  await fretInput(page).fill(String(fret));
  await fretInput(page).blur();
  await expect(editorWrap(page)).toHaveAttribute("data-editor-selected-fret", String(fret));
}
