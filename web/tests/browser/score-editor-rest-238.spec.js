// Turning a rest back into a note. A rest can't be clicked (editor-seam.js maps
// sounding notes only), so rests are reached with the arrow keys.
import { test, expect } from "@playwright/test";

import { EDITOR_MUSICXML } from "./fixtures/editor-score.js";
import { POLY_MUSICXML } from "./fixtures/editor-poly.js";
import { openEditor, selectNote } from "./support/editor.js";
import { renderedOk, staffWrap as wrap } from "./support/score.js";
import { openTab } from "./support/folio.js";

const restStringSelect = (page) => page.locator(".edit-fields label", { hasText: "String" }).locator("select");

// Backspace a note into a rest: the only way to make one here, as EDITOR_MUSICXML has none.
async function deleteNoteToRest(page, ordinal, expectedRests, expectedNotes) {
  await selectNote(page, ordinal);
  await page.keyboard.press("Backspace");
  await expect.poll(() => page.evaluate(() => window.__scoreEditorHarness.restCount())).toBe(expectedRests);
    // Wait for the render's count too: deleteNote rebuilds the model before the
    // re-render, so a head position read too early is the old layout's.
  await expect.poll(() => page.evaluate(() => window.__scoreEditor?.noteCount() ?? -1)).toBe(expectedNotes);
}

// One <note> by position among all <note> elements (a rest has no Rule 17 id),
// read in the page's DOMParser.
async function noteElementAt(page, xml, index) {
  return page.evaluate(
    ({ xml, index }) => {
      const doc = new DOMParser().parseFromString(xml, "application/xml");
      const el = [...doc.getElementsByTagName("note")][index];
      if (!el) return null;
      const pitch = el.getElementsByTagName("pitch")[0];
      const technical = el.getElementsByTagName("technical")[0];
      return {
                // Child element order: <note> is an ordered sequence the server's XSD
                // check reads, and this suite stubs the server.
        children: [...el.children].map((c) => c.tagName),
        isRest: !!el.getElementsByTagName("rest")[0],
        duration: Number(el.getElementsByTagName("duration")[0]?.textContent) || 0,
        voice: el.getElementsByTagName("voice")[0]?.textContent ?? null,
        type: el.getElementsByTagName("type")[0]?.textContent ?? null,
        dots: [...el.children].filter((c) => c.tagName === "dot").length,
        step: pitch?.getElementsByTagName("step")[0]?.textContent ?? null,
        alter: pitch ? Number(pitch.getElementsByTagName("alter")[0]?.textContent ?? 0) : null,
        octave: pitch ? Number(pitch.getElementsByTagName("octave")[0]?.textContent) : null,
        string: technical ? Number(technical.getElementsByTagName("string")[0]?.textContent) : null,
        fret: technical ? Number(technical.getElementsByTagName("fret")[0]?.textContent) : null,
      };
    },
    { xml, index },
  );
}

// Per-voice sum of note and rest <duration> in a measure, chord members once (Rule 8).
async function measureShape(page, xml, measureNumber) {
  return page.evaluate(
    ({ xml, measureNumber }) => {
      const doc = new DOMParser().parseFromString(xml, "application/xml");
      const m = [...doc.getElementsByTagName("measure")].find(
        (el) => el.getAttribute("number") === String(measureNumber),
      );
      const voices = {};
      for (const child of m.children) {
        if (child.tagName !== "note") continue;
        if (child.getElementsByTagName("chord")[0]) continue;
        const v = child.getElementsByTagName("voice")[0]?.textContent ?? "?";
        const d = Number(child.getElementsByTagName("duration")[0]?.textContent) || 0;
        voices[v] = (voices[v] ?? 0) + d;
      }
      return voices;
    },
    { xml, measureNumber },
  );
}

const docText = (page) => page.evaluate(() => window.__scoreEditorHarness.text());

test.describe("note editor - a rest back to a note (#238)", () => {
  test("arrow keys reach a rest and step off it again, including across a barline", async ({ page }) => {
    await openEditor(page, EDITOR_MUSICXML, 8, { harness: true });
        // Two rests: ordinal 1, then the old ordinal 3, which is 2 after the first delete.
    await deleteNoteToRest(page, 1, 1, 7);
    await deleteNoteToRest(page, 2, 2, 6);

    await expect.poll(() => page.evaluate(() => window.__scoreEditorHarness.count())).toBe(6);
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");

        // The note-to-note step would skip past this rest.
    await selectNote(page, 0);
    await page.keyboard.press("ArrowRight");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-rest", "0");
    await expect(wrap(page)).not.toHaveAttribute("data-editor-selected", /.*/);
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-rest-duration", "480");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-rest-type", "quarter");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-rest-voice", "1");

    await page.keyboard.press("ArrowRight");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected", "1");
    await page.keyboard.press("ArrowLeft");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-rest", "0");

        // Measure 2's first note is ordinal 2 now; ArrowLeft crosses the barline
        // onto measure 1's last element, the second rest.
    await selectNote(page, 2);
    await page.keyboard.press("ArrowLeft");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-rest", "1");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-rest-duration", "480");
  });

  test("a digit on a selected rest makes a note that keeps the rest's duration, type, dots and voice, and the bar still sums", async ({
    page,
  }) => {
    await openEditor(page, EDITOR_MUSICXML, 8, { harness: true });
    await deleteNoteToRest(page, 1, 1, 7);

    const withRest = await measureShape(page, await docText(page), 1);
    expect(withRest).toEqual({ 1: 1920 });
    const restEl = await noteElementAt(page, await docText(page), 1);
    expect(restEl).toMatchObject({ isRest: true, duration: 480, voice: "1", type: "quarter", dots: 0 });

    await selectNote(page, 0);
    await page.keyboard.press("ArrowRight");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-rest", "0");

        // The new note is selected, at the rest's position (ordinal 1).
    await page.keyboard.press("5");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected", "1");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "5");
    await expect.poll(() => page.evaluate(() => window.__scoreEditorHarness.count())).toBe(8);
    await expect.poll(() => page.evaluate(() => window.__scoreEditorHarness.restCount())).toBe(0);

    const noteEl = await noteElementAt(page, await docText(page), 1);
    expect(noteEl).toMatchObject({ isRest: false, duration: 480, voice: "1", type: "quarter", dots: 0 });
    expect(noteEl.step, "the converted rest has a pitch").not.toBeNull();
    expect(noteEl.fret).toBe(5);

    const afterConversion = await measureShape(page, await docText(page), 1);
    expect(afterConversion).toEqual(withRest);

    const audit = await page.evaluate(() => window.__scoreEditorHarness.audit());
    expect(audit.divergences, JSON.stringify(audit.divergences)).toEqual([]);
    expect(audit.ok).toBe(true);
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");
  });

  test("the new note's pitch is the tuning's pitch for the chosen string and fret", async ({ page }) => {
    await openEditor(page, EDITOR_MUSICXML, 8, { harness: true });
    await deleteNoteToRest(page, 1, 1, 7);
    await selectNote(page, 0);
    await page.keyboard.press("ArrowRight");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-rest", "0");

        // Rule 5's mirror: <string>3 reads line 4, G3 (MIDI 55), so fret 5 is C4.
        // The same fret on string 1 would be A4.
    await restStringSelect(page).selectOption("3");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-rest-string", "3");
    await page.keyboard.press("5");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected", "1");

    await expect(wrap(page)).toHaveAttribute("data-editor-selected-string", "3");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "5");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-midi", "60");

    const noteEl = await noteElementAt(page, await docText(page), 1);
    expect(noteEl).toMatchObject({ string: 3, fret: 5, step: "C", alter: 0, octave: 4 });

    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");
    const audit = await page.evaluate(() => window.__scoreEditorHarness.audit());
    expect(audit.ok, JSON.stringify(audit.divergences)).toBe(true);
  });

  test("the converted note deletes back to a rest, with the bar summing and the render agreeing both ways", async ({
    page,
  }) => {
    await openEditor(page, EDITOR_MUSICXML, 8, { harness: true });
    await deleteNoteToRest(page, 1, 1, 7);
    const withRest = await measureShape(page, await docText(page), 1);

    await selectNote(page, 0);
    await page.keyboard.press("ArrowRight");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-rest", "0");
    await page.keyboard.press("7");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected", "1");
    await expect.poll(() => page.evaluate(() => window.__scoreEditorHarness.count())).toBe(8);
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");

    await page.keyboard.press("Backspace");
    await expect.poll(() => page.evaluate(() => window.__scoreEditorHarness.restCount())).toBe(1);
    await expect.poll(() => page.evaluate(() => window.__scoreEditorHarness.count())).toBe(7);

    const backToRest = await noteElementAt(page, await docText(page), 1);
    expect(backToRest).toMatchObject({ isRest: true, duration: 480, voice: "1", type: "quarter" });
    expect(await measureShape(page, await docText(page), 1)).toEqual(withRest);

    const audit = await page.evaluate(() => window.__scoreEditorHarness.audit());
    expect(audit.divergences, JSON.stringify(audit.divergences)).toEqual([]);
    expect(audit.ok).toBe(true);
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");

    await selectNote(page, 0);
    await page.keyboard.press("ArrowRight");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-rest", "0");
  });

  test("a converted rest saves through the transcription path and is still a note after a reload", async ({ page }) => {
    const { saved } = await openEditor(page, EDITOR_MUSICXML, 8, { harness: true });
    await deleteNoteToRest(page, 1, 1, 7);
    await selectNote(page, 0);
    await page.keyboard.press("ArrowRight");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-rest", "0");
    await restStringSelect(page).selectOption("2");
    await page.keyboard.press("9");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected", "1");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "9");

    await page.getByRole("button", { name: "Save", exact: true }).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "false");
    await expect.poll(() => saved.content).not.toBeNull();

        // String 2 fret 9 (B3 + 9), still 480 long in voice 1.
    const persisted = await noteElementAt(page, saved.content, 1);
    expect(persisted).toMatchObject({ isRest: false, duration: 480, voice: "1", type: "quarter", string: 2, fret: 9 });
    expect(await measureShape(page, saved.content, 1)).toEqual({ 1: 1920 });
        // MusicXML's child order for a pitched note, which the server's schema check
        // enforces. MIDI 68 is spelt A flat in C major, so an <accidental> is written.
    expect(persisted.children).toEqual(["pitch", "duration", "voice", "type", "accidental", "notations"]);
        // Rule 11: every <octave> inside MusicXML's 0-9.
    expect(saved.content).not.toMatch(/<octave>(1\d|\d\d\d)<\/octave>/);

        // The stub serves the saved content after the reload.
    await page.reload();
    await page.waitForSelector(".staff-render");
    await openTab(page, "play");
    await renderedOk(page);
    await page.getByRole("button", { name: "Edit notes" }).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-active", "true");
    await expect.poll(() => page.evaluate(() => window.__scoreEditor?.noteCount() ?? 0)).toBe(8);
    await expect.poll(() => page.evaluate(() => window.__scoreEditorHarness.restCount())).toBe(0);
    await selectNote(page, 1);
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "9");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-string", "2");
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");
  });

    // Rests are numbered across the whole document; the polyphonic fixture has
    // two, in different measures and voices.
  test("rests are addressed in document order across measures and voices", async ({ page }) => {
    await openEditor(page, POLY_MUSICXML, 52, { harness: true });

    const rests = await page.evaluate(() => {
      const h = window.__scoreEditorHarness;
      return Array.from({ length: h.restCount() }, (_, i) => h.restAt(i));
    });
    expect(rests).toHaveLength(2);
    // Measure 3, voice 1: a quarter rest. Measure 8, voice 2: a half rest.
    expect(rests[0]).toMatchObject({ restOrdinal: 0, measure: 3, voice: 1, type: "quarter", duration: 480 });
    expect(rests[1]).toMatchObject({ restOrdinal: 1, measure: 8, voice: 2, type: "half", duration: 960 });
        // Both fall on beat 3 of their bar, 960 divisions in.
    expect(rests[0].onset).toBe(960);
    expect(rests[1].onset).toBe(960);
    // Out of range is null on both sides rather than a throw or a wrap-around.
    const edges = await page.evaluate(() => {
      const h = window.__scoreEditorHarness;
      return { below: h.restAt(-1), above: h.restAt(h.restCount()) };
    });
    expect(edges.below).toBeNull();
    expect(edges.above).toBeNull();
  });
});
