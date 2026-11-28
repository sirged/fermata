// Moving a note between voices keeps its onset, adding the <backup> and second
// voice when needed.
import { test, expect } from "@playwright/test";

import { EDITOR_MUSICXML, CHORD_MUSICXML } from "./fixtures/editor-score.js";
import { fretInput, openEditor, selectNote } from "./support/editor.js";
import { staffWrap as wrap } from "./support/score.js";

const voiceSelect = (page) => page.locator(".edit-fields label", { hasText: "Voice" }).locator("select");

// Per-voice sum of note and rest <duration> in a measure, chord members once
// (Rule 8). Returns { voices: {n: sum}, backups: [durations], soundingVoices }.
async function measureShape(page, xml, measureNumber) {
  return page.evaluate(
    ({ xml, measureNumber }) => {
      const doc = new DOMParser().parseFromString(xml, "application/xml");
      const measures = [...doc.getElementsByTagName("measure")];
      const m = measures.find((el) => el.getAttribute("number") === String(measureNumber));
      const voices = {};
      const backups = [];
      const soundingVoices = new Set();
      for (const child of m.children) {
        if (child.tagName === "backup") {
          const d = Number(child.getElementsByTagName("duration")[0]?.textContent);
          backups.push(d);
          continue;
        }
        if (child.tagName !== "note") continue;
        const chord = !!child.getElementsByTagName("chord")[0];
        const rest = !!child.getElementsByTagName("rest")[0];
        const v = child.getElementsByTagName("voice")[0]?.textContent ?? "?";
        const d = Number(child.getElementsByTagName("duration")[0]?.textContent) || 0;
        if (!rest) soundingVoices.add(v);
        if (!chord) voices[v] = (voices[v] ?? 0) + d;
      }
      return { voices, backups, soundingVoices: [...soundingVoices] };
    },
    { xml, measureNumber },
  );
}

test.describe("note editor - move a note between voices", () => {
  test("a note moved to voice 2 keeps its onset and the guard stays green", async ({ page }) => {
    await openEditor(page, EDITOR_MUSICXML, 8);
        // Note 2: G4, string 1 fret 3, voice 1, onset 960 (beat 3).
    await selectNote(page, 2);
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-voice", "1");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-onset", "960");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "3");

    await voiceSelect(page).selectOption("2");

        // Its voice block now follows voice 1's, so the ordinal moves 2 -> 3.
    await expect(wrap(page)).toHaveAttribute("data-editor-selected", "3");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-voice", "2");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-onset", "960");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "3");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-midi", "67");
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "true");
        // The renderer's own read of the voice, independent of the document's.
    const rv = await page.evaluate(() => window.__scoreEditor.viewInfo(3).voice);
    expect(rv).toBe(2);
    await expect.poll(() => page.evaluate(() => window.__scoreEditor?.noteCount() ?? 0)).toBe(8);
  });

  test("the measure's arithmetic round-trips after the move", async ({ page }) => {
    const { saved } = await openEditor(page, EDITOR_MUSICXML, 8);
    await selectNote(page, 2);
    await voiceSelect(page).selectOption("2");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-voice", "2");

    await page.getByRole("button", { name: "Save", exact: true }).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "false");
    await expect.poll(() => saved.content).not.toBeNull();

        // Both voices fill the 4/4 bar, padded with rests (Rule 8).
    const shape = await measureShape(page, saved.content, 1);
    expect(shape.voices["1"]).toBe(1920);
    expect(shape.voices["2"]).toBe(1920);
        // One whole-measure backup before voice 2 (Rule 6).
    expect(shape.backups).toEqual([1920]);

    const again = await measureShape(page, saved.content, 1);
    expect(again).toEqual(shape);
  });

  test("moving into a not-yet-existing voice introduces the second voice and its backup", async ({ page }) => {
    const { saved } = await openEditor(page, EDITOR_MUSICXML, 8);
    const before = await measureShape(page, EDITOR_MUSICXML, 1);
    expect(before.soundingVoices).toEqual(["1"]);
    expect(before.backups).toEqual([]);

    await selectNote(page, 2);
    await voiceSelect(page).selectOption("2");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-voice", "2");
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "false");
    await expect.poll(() => saved.content).not.toBeNull();

    const after = await measureShape(page, saved.content, 1);
    expect(after.soundingVoices.sort()).toEqual(["1", "2"]);
    expect(after.backups).toEqual([1920]);
    const movedFret = await page.evaluate((xml) => {
      const doc = new DOMParser().parseFromString(xml, "application/xml");
      const m = [...doc.getElementsByTagName("measure")].find((el) => el.getAttribute("number") === "1");
      for (const n of m.getElementsByTagName("note")) {
        if (n.getElementsByTagName("rest")[0]) continue;
        if ((n.getElementsByTagName("voice")[0]?.textContent ?? "") === "2") {
          return n.getElementsByTagName("fret")[0]?.textContent ?? null;
        }
      }
      return null;
    }, saved.content);
    expect(movedFret).toBe("3");
  });

    // The moved member leaves alone in the new voice; the rest of the chord
    // keeps sounding at that onset in the source voice.
  test("a chord member moved out splits the chord and keeps sounding in the new voice", async ({ page }) => {
    await openEditor(page, CHORD_MUSICXML, 5);
        // Ordinal 1 is the chord's second note (B3, string 2 fret 0, onset 0).
    await selectNote(page, 1);
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-voice", "1");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-onset", "0");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-midi", "59");

    await voiceSelect(page).selectOption("2");

    await expect(wrap(page)).toHaveAttribute("data-editor-selected-voice", "2");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-onset", "0");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-midi", "59");
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");
    await expect.poll(() => page.evaluate(() => window.__scoreEditor?.noteCount() ?? 0)).toBe(5);

        // The chord's head (E4) is still at onset 0 in voice 1, as ordinal 0.
    await selectNote(page, 0);
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-voice", "1");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-onset", "0");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-midi", "64");
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");
  });

  test("after a move, a fret edit on another note still works and the guard stays green", async ({ page }) => {
    await openEditor(page, EDITOR_MUSICXML, 8);
    await selectNote(page, 2);
    await voiceSelect(page).selectOption("2");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-voice", "2");

        // Fret 5 on string 1 is A4 (69).
    await selectNote(page, 0);
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-voice", "1");
    await fretInput(page).fill("5");
    await fretInput(page).blur();
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "5");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-midi", "69");
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");
  });
});
