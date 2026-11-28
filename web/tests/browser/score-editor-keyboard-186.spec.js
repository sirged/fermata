// The note editor's keyboard loop. It claims arrows, digits and Backspace only
// while a note is selected, so profile and transport keys work otherwise.
import { test, expect } from "@playwright/test";

import { EDITOR_MUSICXML } from "./fixtures/editor-score.js";
import { openEditor, openStubbedScore, selectNote } from "./support/editor.js";
import { staffHost as host, staffWrap as wrap } from "./support/score.js";

// The edit panel's Save is also button.primary, so scope to the transport row.
const playButton = (page) => page.locator(".staff-render .player button.primary");

// Longer than TWO_DIGIT_MS (600 ms, editor/session.svelte.js).
const PAST_TWO_DIGIT_WINDOW_MS = 900;

test.describe("note editor keyboard core loop", () => {
  test("arrow keys move the selection note-to-note and bar-to-bar, starting no playback", async ({ page }) => {
    await openEditor(page, EDITOR_MUSICXML);
    await selectNote(page, 0);
        // The cursor's start is captured, not assumed: the arrows must not move it.
    await expect(playButton(page)).toHaveText(/Play/);
    const tick0 = await host(page).getAttribute("data-cursor-tick");
    const bar0 = await host(page).getAttribute("data-cursor-bar");

        // Ordinal 1, fret 2; the transport would have moved the cursor.
    await page.keyboard.press("ArrowRight");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected", "1");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "2");
    await expect(host(page)).toHaveAttribute("data-cursor-tick", tick0 ?? "0");
    await expect(playButton(page)).toHaveText(/Play/);

    await page.keyboard.press("ArrowLeft");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected", "0");

        // Measure 2's first note is ordinal 4, on string 2; the transport's
        // ArrowDown would move the cursor a whole bar.
    await page.keyboard.press("ArrowDown");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected", "4");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-string", "2");
    await expect(host(page)).toHaveAttribute("data-cursor-bar", bar0 ?? "0");

    await page.keyboard.press("ArrowUp");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected", "0");

    await expect(playButton(page)).toHaveText(/Play/);
    await expect(host(page)).toHaveAttribute("data-cursor-tick", tick0 ?? "0");
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");
  });

  test("typing a digit sets the selected note's fret", async ({ page }) => {
    await openEditor(page, EDITOR_MUSICXML);
    await selectNote(page, 0);
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-midi", "64");
    await page.keyboard.press("5");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "5");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-midi", "69");
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "true");
  });

  test("two digits in quick succession set a two-digit fret", async ({ page }) => {
    await openEditor(page, EDITOR_MUSICXML);
    await selectNote(page, 0);
    await page.keyboard.press("1");
    await page.keyboard.press("2");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "12");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-midi", "76");
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");
  });

  test("the two-digit window expiring commits a single-digit fret", async ({ page }) => {
    await openEditor(page, EDITOR_MUSICXML);
    await selectNote(page, 0);
    await page.keyboard.press("1");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "1");
    await page.waitForTimeout(PAST_TWO_DIGIT_WINDOW_MS);
    await page.keyboard.press("2");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "2");
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");
  });

  test("a two-digit fret past the writable bound is refused", async ({ page }) => {
    await openEditor(page, EDITOR_MUSICXML);
        // String 2 (B3 = 59): fret 99 would be octave 12, past MusicXML's 0-9
        // (Rule 11), so the second digit is refused.
    await selectNote(page, 4);
    await page.keyboard.press("9");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "9");
    await page.keyboard.press("9");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "9");
    await expect(wrap(page)).toHaveAttribute("data-editor-warn", /octaves 0–9/);
  });

  test("Backspace deletes the selected note to a rest, re-rendering, guard green", async ({ page }) => {
    const { saved } = await openEditor(page, EDITOR_MUSICXML);
    await selectNote(page, 2);
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "3");
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");

    await page.keyboard.press("Backspace");
        // 8 -> 7 shows the delete re-rendered, not only changed the document.
    await expect.poll(() => page.evaluate(() => window.__scoreEditor?.noteCount() ?? 0)).toBe(7);
        // The next note (old ordinal 3, fret 5) slides into ordinal 2, still selected.
    await expect(wrap(page)).toHaveAttribute("data-editor-selected", "2");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "5");
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "true");

    await page.getByRole("button", { name: "Save", exact: true }).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "false");
    await expect.poll(() => saved.content).toContain("<rest");
  });

  test("a number key still switches the staff profile when no note is selected", async ({ page }) => {
    await openStubbedScore(page, EDITOR_MUSICXML);
        // Not in edit mode. This score has no notation-only profile, so "1" would be
        // a no-op: use "2" and "3".
    await page.keyboard.press("2");
    await expect(host(page)).toHaveAttribute("data-score-profile", "tab");
    await page.keyboard.press("3");
    await expect(host(page)).toHaveAttribute("data-score-profile", "scoretab");
  });

  test("a number key sets the fret, not the profile, when a note is selected", async ({ page }) => {
    await openEditor(page, EDITOR_MUSICXML);
    await expect(host(page)).toHaveAttribute("data-score-profile", "scoretab");
    await selectNote(page, 0);
    await page.keyboard.press("2");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "2");
    await expect(host(page)).toHaveAttribute("data-score-profile", "scoretab");
  });

  test("the transport still plays while a note is selected", async ({ page }) => {
    await openEditor(page, EDITOR_MUSICXML);
    await selectNote(page, 0);
        // Driven by the Play control, not Space: after clicking a note, focus is on a
        // toolbar button, where Space activates that button.
    await expect(playButton(page)).toBeEnabled();
    await playButton(page).click();
    await expect(playButton(page)).toHaveText(/Pause/, { timeout: 10_000 });
    await expect(wrap(page)).toHaveAttribute("data-editor-selected", "0");
    await playButton(page).click();
    await expect(playButton(page)).toHaveText(/Play/);
    await expect(wrap(page)).toHaveAttribute("data-editor-selected", "0");
  });
});
