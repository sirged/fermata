// The note editor's keyboard: which pane owns the keys, focus after a panel
// control, and the undo and delete shortcuts.
import { test, expect } from "@playwright/test";

import { EDITOR_MUSICXML, stubEditorApi } from "./fixtures/editor-score.js";
import { durationSelect, enterEditor, fretInput, openEditor, selectNote } from "./support/editor.js";
import { buildMultiPagePdf } from "./support/files.js";
import { staffHost as host, staffWrap as wrap } from "./support/score.js";
import { folioTab } from "./support/folio.js";

test.describe("which pane owns the keys", () => {
  test("in side-by-side the editor answers the keys while it is on, the PDF after", async ({ page }) => {
    await stubEditorApi(page, EDITOR_MUSICXML);
    await page.route("**/api/scores/1/file", (route) =>
      route.fulfill({ body: buildMultiPagePdf(2), contentType: "application/pdf" }),
    );
    await page.goto("/#/score/1");
    await expect(folioTab(page, "proof")).toHaveClass(/\bon\b/);
    await expect(host(page)).toHaveAttribute("data-score-render-ok", "true");
    await expect(page.locator(".pdf-page")).toHaveCount(2);
    await expect(page.locator(".hud span")).toHaveText("1 / 2");

    await enterEditor(page);
    await selectNote(page, 0);
    await page.keyboard.press("ArrowRight");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected", "1");
    await page.keyboard.press("5");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "5");
    await page.keyboard.press("Backspace");
    await expect.poll(() => page.evaluate(() => window.__scoreEditor.noteCount())).toBe(7);
    await expect(page.locator(".hud span")).toHaveText("1 / 2");

    await page.getByRole("button", { name: "Done editing" }).click();
    await page.getByRole("button", { name: "Discard changes" }).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-active", "false");
    await page.keyboard.press("ArrowRight");
    await expect(page.locator(".hud span")).toHaveText("2 / 2");
  });
});

test.describe("undo, redo and delete keys", () => {
  for (const mod of ["Control", "Meta"]) {
    test(`${mod}+Z undoes an edit and ${mod}+Shift+Z redoes it`, async ({ page }) => {
      await openEditor(page);
      await selectNote(page, 0);
      await page.keyboard.press("5");
      await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "5");
      await page.keyboard.press(`${mod}+z`);
      await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "0");
      await expect(wrap(page)).toHaveAttribute("data-editor-can-redo", "true");
      await page.keyboard.press(`${mod}+Shift+z`);
      await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "5");
      await expect(wrap(page)).toHaveAttribute("data-editor-can-redo", "false");
      await expect.poll(() => page.evaluate(() => window.__scoreEditor.viewInfo(0)?.fret)).toBe(5);
    });
  }

  test("Delete deletes the selected note, as Backspace does", async ({ page }) => {
    await openEditor(page);
    await selectNote(page, 2);
    await page.keyboard.press("Delete");
    await expect.poll(() => page.evaluate(() => window.__scoreEditor.noteCount())).toBe(7);
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "true");
  });
});

test.describe("focus after a panel control", () => {

  test("after choosing a duration, the arrows move the selection, not the duration", async ({ page }) => {
    await openEditor(page);
    await selectNote(page, 0);
    await durationSelect(page).focus();
    await durationSelect(page).selectOption("half");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-type", "half");
    expect(await page.evaluate(() => document.activeElement?.tagName)).not.toBe("SELECT");
    await page.keyboard.press("ArrowRight");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected", "1");
    // Down a bar keeps the place in the bar: the second note of bar 2.
    await page.keyboard.press("ArrowDown");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected", "5");
    await page.keyboard.press("ArrowUp");
    await page.keyboard.press("ArrowLeft");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected", "0");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-type", "half");
  });

  test("after entering a fret with Enter, the arrows move the selection", async ({ page }) => {
    await openEditor(page);
    await selectNote(page, 0);
    await fretInput(page).fill("4");
    await fretInput(page).press("Enter");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "4");
    await page.keyboard.press("ArrowRight");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected", "1");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "2");
  });
});
