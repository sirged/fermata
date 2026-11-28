// The note editor on the real render; window.__scoreEditor is the app's
// read-only geometry hook, so a click lands on a known note.
import { test, expect } from "@playwright/test";

import { EDITOR_MUSICXML, UNSTRUNG_MUSICXML, stubEditorApi } from "./fixtures/editor-score.js";
import { chooseLayout, durationSelect, enterEditor, fretInput, openEditor, selectNote } from "./support/editor.js";
import { staffHost as host, staffWrap as wrap } from "./support/score.js";
import { openTab } from "./support/folio.js";

test.describe("note editor", () => {
  test("edit mode is reachable from the score view and draws both staves", async ({ page }) => {
    await openEditor(page, EDITOR_MUSICXML);
        // 8 notes with a tab and a notation head each: 16 bounds, 8 if the notation
        // staff weren't drawn.
    await expect
      .poll(() => page.evaluate(() => window.__scoreEditor?.boundsCount() ?? 0))
      .toBe(16);
    await expect(host(page)).toHaveAttribute("data-score-profile", "scoretab");
  });

  test("clicking a note selects that exact note", async ({ page }) => {
    await openEditor(page, EDITOR_MUSICXML);
        // Ordinal 2 is string 1, fret 3, id n1-1-2-0.
    await selectNote(page, 2);
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "3");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-string", "1");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-note-id", "n1-1-2-0");
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");
  });

  test("changing the fret moves both the tab and the sounding pitch", async ({ page }) => {
    await openEditor(page, EDITOR_MUSICXML);
    await selectNote(page, 0);
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-midi", "64");
    await fretInput(page).fill("5");
    await fretInput(page).blur();
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "5");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-midi", "69");
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "true");
    await expect
      .poll(() => page.evaluate(() => window.__scoreEditor?.boundsCount() ?? 0))
      .toBe(16);
  });

  test("moving a note to another string re-pitches it", async ({ page }) => {
    await openEditor(page, EDITOR_MUSICXML);
        // Note 0 to string 2 at fret 0: B3 (59).
    await selectNote(page, 0);
    await page.locator(".edit-fields label", { hasText: "String" }).locator("select").selectOption("2");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-string", "2");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-midi", "59");
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");
  });

  test("changing the duration is applied to the document", async ({ page }) => {
    await openEditor(page, EDITOR_MUSICXML);
    await selectNote(page, 0);
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-type", "quarter");
    await durationSelect(page).selectOption("half");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-type", "half");
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");
  });

  test("an out-of-range fret is refused, never written, and says why", async ({ page }) => {
    await openEditor(page, EDITOR_MUSICXML);
        // Fret 68 on string 1 is octave 10, past MusicXML's 0-9 (Rule 11). The
        // divergence guard wouldn't catch it: render and document would agree.
    await selectNote(page, 0);
    await fretInput(page).fill("68");
    await fretInput(page).blur();
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "0");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-midi", "64");
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "false");
    await expect(wrap(page)).toHaveAttribute("data-editor-warn", /octaves 0–9/);
  });

  test("a fret at the very top of the writable range is accepted", async ({ page }) => {
    await openEditor(page, EDITOR_MUSICXML);
        // Fret 67 on string 1 is B9 (131), the highest writable pitch.
    await selectNote(page, 0);
    await fretInput(page).fill("67");
    await fretInput(page).blur();
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "67");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-midi", "131");
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "true");
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");
  });

  test("undo restores the previous value and redo re-applies it", async ({ page }) => {
    await openEditor(page, EDITOR_MUSICXML);
    await selectNote(page, 0);
    await fretInput(page).fill("7");
    await fretInput(page).blur();
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "7");
    await expect(wrap(page)).toHaveAttribute("data-editor-can-undo", "true");

    await page.getByRole("button", { name: "Undo" }).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "0");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-midi", "64");
    await expect(wrap(page)).toHaveAttribute("data-editor-can-redo", "true");

    await page.getByRole("button", { name: "Redo" }).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "7");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-midi", "71");
  });

  test("the divergence guard stays green across several edits", async ({ page }) => {
    await openEditor(page, EDITOR_MUSICXML);
    await selectNote(page, 3);
    await fretInput(page).fill("4");
    await fretInput(page).blur();
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");
    await selectNote(page, 5);
    await page.locator(".edit-fields label", { hasText: "String" }).locator("select").selectOption("3");
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");
    await durationSelect(page).selectOption("eighth");
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");
  });

  test("a saved edit persists and is there after a reload", async ({ page }) => {
    const { saved } = await openEditor(page, EDITOR_MUSICXML);
    await selectNote(page, 0);
    await fretInput(page).fill("7");
    await fretInput(page).blur();
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "7");

    await page.getByRole("button", { name: "Save", exact: true }).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "false");
    await expect.poll(() => saved.content).toContain("<fret>7</fret>");
        // Rule 11: every <octave> inside MusicXML's 0-9.
    expect(saved.content).not.toMatch(/<octave>(1\d|\d\d\d)<\/octave>/);

        // The stub serves the saved content after the reload.
    await page.reload();
    await chooseLayout(page);
    await enterEditor(page);
    await selectNote(page, 0);
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "7");
  });

  test("the source PDF page sits alongside the staff for correcting an import", async ({ page }) => {
    await stubEditorApi(page, EDITOR_MUSICXML);
    await page.goto("/#/score/1");
    await page.waitForSelector(".staff-render");
    await openTab(page, "proof");
    await expect(page.locator(".panes.side")).toBeVisible();
    await expect(page.locator(".pane.staff-pane")).toBeVisible();
    await expect(page.locator(".pane").first()).toBeVisible();
  });

  test("an under-strung note does not crash the render", async ({ page }) => {
        // A note on a string the staff lacks: the staff is withheld with a notice
        // (disqualifyUnstrungTabStaves), not a paint crash.
    await stubEditorApi(page, UNSTRUNG_MUSICXML);
    await page.goto("/#/score/1");
    await page.waitForSelector(".staff-render");
    await openTab(page, "play");
    await expect(page.locator(".staff-render .notice")).toBeVisible();
    await expect(page.locator(".staff-render .wrap")).toBeVisible();
  });
});
