// Multi-note selection: the run stops at a rest or voice change, fret, tie and
// voice stay anchor-only, and one refused note rolls the gesture back.
import { test, expect } from "@playwright/test";

import { POLY_MUSICXML } from "./fixtures/editor-poly.js";
import {
  MEASURE_DURATION,
  RANGE_MUSICXML,
  RANGE_NOTE_COUNT,
  RANGE_REST_COUNT,
} from "./fixtures/editor-range.js";
import { openEditor, selectNote } from "./support/editor.js";
import { renderedOk, staffWrap as wrap } from "./support/score.js";
import { openTab } from "./support/folio.js";

const marks = (page) => page.locator(".staff-render .note-selection");

// Each measure's voice-1 <duration> total by MusicXML's time-cursor walk (chord
// members don't advance, backup rewinds), as { "1": 1920, ... }.
const measureSums = (page) =>
  page.evaluate(() => {
    const xml = window.__scoreEditorHarness.text();
    const doc = new DOMParser().parseFromString(xml, "application/xml");
    const out = {};
    for (const m of doc.getElementsByTagName("measure")) {
      let cursor = 0;
      let total = 0;
      for (const child of m.children) {
        const dur = Number(child.getElementsByTagName("duration")[0]?.textContent ?? NaN);
        if (child.tagName === "backup") {
          cursor -= Number.isFinite(dur) ? dur : 0;
          continue;
        }
        if (child.tagName === "forward") {
          cursor += Number.isFinite(dur) ? dur : 0;
        } else if (child.tagName === "note") {
          if ([...child.children].some((c) => c.tagName === "chord")) continue;
          cursor += Number.isFinite(dur) ? dur : 0;
        } else {
          continue;
        }
        if (cursor > total) total = cursor;
      }
      out[m.getAttribute("number")] = total;
    }
    return out;
  });

// <type>, <duration> and tuplet flag of every note in document order, rests included.
const written = (page) =>
  page.evaluate(() => {
    const xml = window.__scoreEditorHarness.text();
    const doc = new DOMParser().parseFromString(xml, "application/xml");
    return [...doc.getElementsByTagName("note")].map((n) => ({
      id: n.getAttribute("id"),
      rest: !!n.getElementsByTagName("rest").length,
      type: n.getElementsByTagName("type")[0]?.textContent ?? null,
      duration: Number(n.getElementsByTagName("duration")[0]?.textContent ?? NaN),
      tuplet: !!n.getElementsByTagName("time-modification").length,
    }));
  });

test.describe("note editor - selecting and editing a run of notes", () => {
  test("shift+ArrowRight extends the selection to the next note, and the render marks both heads", async ({
    page,
  }) => {
    await openEditor(page, RANGE_MUSICXML, RANGE_NOTE_COUNT, { harness: true });
    await selectNote(page, 0);
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-count", "1");
    await expect(marks(page)).toHaveCount(1);

    await page.keyboard.press("Shift+ArrowRight");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected", "0"); // the anchor did not move
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-extent", "1");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-count", "2");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-ordinals", "0,1");
    // One marker per selected ordinal, at different places on the staff.
    await expect(marks(page)).toHaveCount(2);
    await expect(marks(page).nth(0)).toHaveAttribute("data-editor-selected-head", "0");
    await expect(marks(page).nth(1)).toHaveAttribute("data-editor-selected-head", "1");
    const boxes = await marks(page).evaluateAll((els) =>
      els.map((e) => ({ left: e.style.left, top: e.style.top })),
    );
    expect(boxes[0].left).not.toBe(boxes[1].left);

    await page.keyboard.press("Shift+ArrowLeft");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-count", "1");
    await expect(marks(page)).toHaveCount(1);

    // Ordinal 0 is the first note, so extending back from it changes nothing.
    await page.keyboard.press("Shift+ArrowLeft");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-count", "1");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected", "0");
  });

  test("the extension crosses a bar line within the voice and stops at a rest", async ({ page }) => {
    await openEditor(page, RANGE_MUSICXML, RANGE_NOTE_COUNT, { harness: true });
    // Ordinal 6 is measure 1's last note; 7 and 8 open measure 2.
    await selectNote(page, 6);
    await page.keyboard.press("Shift+ArrowRight");
    await page.keyboard.press("Shift+ArrowRight");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-ordinals", "6,7,8");
    await expect(marks(page)).toHaveCount(3);
    const measures = await page.evaluate(() =>
      window.__scoreEditorHarness.range().map((o) => window.__scoreEditorHarness.noteAt(o).measure),
    );
    expect(measures).toEqual([1, 2, 2]);

    // A rest follows ordinal 8, so the run ends there; ordinal 9 is never reached.
    await page.keyboard.press("Shift+ArrowRight");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-ordinals", "6,7,8");
    await page.keyboard.press("Shift+ArrowRight");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-ordinals", "6,7,8");
    await expect(marks(page)).toHaveCount(3);
  });

  test("the extension stops at a voice change", async ({ page }) => {
    await openEditor(page, POLY_MUSICXML, 52, { harness: true });
    const out = await page.evaluate(() => {
      const h = window.__scoreEditorHarness;
      h.select(0);
      let range = h.range();
      for (let i = 0; i < 60; i++) {
        const next = h.extend(1);
        if (next.length === range.length) break;
        range = next;
      }
      return {
        range,
        voices: [...new Set(range.map((o) => h.noteAt(o).voice))],
        nextVoice: h.noteAt(range[range.length - 1] + 1)?.voice ?? null,
        anchorVoice: h.noteAt(0).voice,
      };
    });
    expect(out.range.length).toBeGreaterThan(1);
    expect(out.voices).toEqual([out.anchorVoice]);
    // Next in document order is another voice, or a rest.
    expect(out.nextVoice === null || out.nextVoice !== out.anchorVoice).toBe(true);
  });

  test("a duration change over three notes changes all three in one undo step, and the bar still sums", async ({
    page,
  }) => {
    await openEditor(page, RANGE_MUSICXML, RANGE_NOTE_COUNT, { harness: true });
    const before = await measureSums(page);
    expect(before["1"]).toBe(MEASURE_DURATION);

    // A quarter and two 16ths (720) are three eighths, so the measure still sums.
    await selectNote(page, 0);
    await page.keyboard.press("Shift+ArrowRight");
    await page.keyboard.press("Shift+ArrowRight");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-ordinals", "0,1,2");

    await page.locator(".edit-fields label", { hasText: "Duration" }).locator("select").selectOption("eighth");
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "true");
    await expect.poll(async () => (await written(page)).slice(0, 3).map((n) => n.type)).toEqual([
      "eighth",
      "eighth",
      "eighth",
    ]);
    const afterNotes = await written(page);
    expect(afterNotes.slice(0, 3).map((n) => n.duration)).toEqual([240, 240, 240]);
    expect(afterNotes[3].duration).toBe(480);
    expect((await measureSums(page))["1"]).toBe(MEASURE_DURATION);
    const audit = await page.evaluate(() => window.__scoreEditorHarness.audit());
    expect(audit.ok, JSON.stringify(audit.divergences)).toBe(true);

    await page.getByRole("button", { name: "Undo" }).click();
    await expect.poll(async () => (await written(page)).slice(0, 3).map((n) => n.type)).toEqual([
      "quarter",
      "16th",
      "16th",
    ]);
    expect((await written(page)).slice(0, 3).map((n) => n.duration)).toEqual([480, 120, 120]);
    await expect(wrap(page)).toHaveAttribute("data-editor-can-undo", "false");
    expect((await measureSums(page))["1"]).toBe(MEASURE_DURATION);
  });

  // Done-when: "delete over a selection turns each into a rest".
  test("Backspace over a selection turns every selected note into a rest, and one undo brings them all back", async ({
    page,
  }) => {
    await openEditor(page, RANGE_MUSICXML, RANGE_NOTE_COUNT, { harness: true });
    const sumsBefore = await measureSums(page);

    await selectNote(page, 3);
    await page.keyboard.press("Shift+ArrowRight");
    await page.keyboard.press("Shift+ArrowRight");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-ordinals", "3,4,5");
    const ids = await page.evaluate(() =>
      window.__scoreEditorHarness.range().map((o) => window.__scoreEditorHarness.noteAt(o).id),
    );
    expect(ids).toEqual(["n1-1-3-0", "n1-1-4-0", "n1-1-5-0"]);

    await page.keyboard.press("Backspace");
    await expect.poll(() => page.evaluate(() => window.__scoreEditorHarness.count())).toBe(RANGE_NOTE_COUNT - 3);
    expect(await page.evaluate(() => window.__scoreEditorHarness.restCount())).toBe(RANGE_REST_COUNT + 3);
    const nowRests = (await written(page)).filter((n) => ids.includes(n.id));
    expect(nowRests.map((n) => n.rest)).toEqual([true, true, true]);
    // Each kept its own duration.
    expect(nowRests.map((n) => n.duration)).toEqual([480, 480, 120]);
    expect(await measureSums(page)).toEqual(sumsBefore);
    const audit = await page.evaluate(() => window.__scoreEditorHarness.audit());
    expect(audit.ok, JSON.stringify(audit.divergences)).toBe(true);

    await page.getByRole("button", { name: "Undo" }).click();
    await expect.poll(() => page.evaluate(() => window.__scoreEditorHarness.count())).toBe(RANGE_NOTE_COUNT);
    await expect(wrap(page)).toHaveAttribute("data-editor-can-undo", "false");
    expect(await measureSums(page)).toEqual(sumsBefore);
  });

  // A bar edit collapses a range; undo must not, though both rebuild the model
  // and re-resolve the selection.
  test("a range survives a plain undo, and is still the same run of notes", async ({ page }) => {
    await openEditor(page, RANGE_MUSICXML, RANGE_NOTE_COUNT, { harness: true });

    await selectNote(page, 3);
    await page.keyboard.press("Shift+ArrowRight");
    await page.keyboard.press("Shift+ArrowRight");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-ordinals", "3,4,5");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-extent", "5");

    await page.keyboard.press("Backspace");
    await expect.poll(() => page.evaluate(() => window.__scoreEditorHarness.count())).toBe(RANGE_NOTE_COUNT - 3);

    await page.getByRole("button", { name: "Undo" }).click();
    await expect.poll(() => page.evaluate(() => window.__scoreEditorHarness.count())).toBe(RANGE_NOTE_COUNT);
    await expect(wrap(page)).toHaveAttribute("data-editor-selected", "3");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-extent", "5");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-count", "3");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-ordinals", "3,4,5");
    await expect(marks(page)).toHaveCount(3);

    // Still a working range: the next operation acts on all three.
    await page.keyboard.press("Backspace");
    await expect.poll(() => page.evaluate(() => window.__scoreEditorHarness.count())).toBe(RANGE_NOTE_COUNT - 3);
  });

  test("a tuplet member's duration type is refused, the same way its dots already were", async ({ page }) => {
    await openEditor(page, RANGE_MUSICXML, RANGE_NOTE_COUNT, { harness: true });
    const before = await written(page);
    // Ordinal 10 is the first 3:2 triplet member: written eighth, sounding 160.
    expect(before[11].tuplet).toBe(true); // document order includes the rest
    await selectNote(page, 10);
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-type", "eighth");

    await page.locator(".edit-fields label", { hasText: "Duration" }).locator("select").selectOption("quarter");
    await expect(wrap(page)).toHaveAttribute(
      "data-editor-warn",
      "That duration can't be written for this note.",
    );
    const after = await written(page);
    expect(after).toEqual(before);
    expect((await measureSums(page))["3"]).toBe(MEASURE_DURATION);
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "false");

    await page.locator(".edit-fields label", { hasText: "Dots" }).locator("select").selectOption("1");
    await expect(wrap(page)).toHaveAttribute(
      "data-editor-warn",
      "That dotted value can't be written for this note.",
    );
    expect(await written(page)).toEqual(before);
  });

  test("a range duration change containing a tuplet member is refused whole, leaving every note untouched", async ({
    page,
  }) => {
    await openEditor(page, RANGE_MUSICXML, RANGE_NOTE_COUNT, { harness: true });
    const before = await written(page);

    // Ordinals 12 and 13: the last triplet member and a plain quarter, which alone
    // would take the change.
    await selectNote(page, 12);
    await page.keyboard.press("Shift+ArrowRight");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-ordinals", "12,13");

    await page.locator(".edit-fields label", { hasText: "Duration" }).locator("select").selectOption("half");
    await expect(wrap(page)).toHaveAttribute(
      "data-editor-warn",
      "That duration can't be written for this note. Nothing in the selection of 2 notes was changed.",
    );
    expect(await written(page)).toEqual(before);
    expect((await measureSums(page))["3"]).toBe(MEASURE_DURATION);
    await expect(wrap(page)).toHaveAttribute("data-editor-can-undo", "false");
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "false");

    await expect(wrap(page)).toHaveAttribute("data-editor-selected-ordinals", "12,13");
  });

  // setString keeps the fret and recomputes the pitch.
  test("a string change moves every note in the selection in one undo step", async ({ page }) => {
    await openEditor(page, RANGE_MUSICXML, RANGE_NOTE_COUNT, { harness: true });
    await selectNote(page, 0);
    await page.keyboard.press("Shift+ArrowRight");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-ordinals", "0,1");
    const before = await page.evaluate(() =>
      [0, 1]
        .map((o) => window.__scoreEditorHarness.noteAt(o))
        .map((n) => ({ string: n.string, fret: n.fret, midi: n.midi })),
    );
    expect(before).toEqual([
      { string: 1, fret: 0, midi: 64 },
      { string: 1, fret: 2, midi: 66 },
    ]);

    const stringSelect = page.locator(".edit-fields label", { hasText: "String" }).locator("select");
    await stringSelect.selectOption("2");
    await expect
      .poll(() =>
        page.evaluate(() =>
          window.__scoreEditorHarness.range().map((o) => window.__scoreEditorHarness.noteAt(o).string),
        ),
      )
      .toEqual([2, 2]);
    // Re-pitched from string 2's open B3 (59).
    expect(
      await page.evaluate(() =>
        window.__scoreEditorHarness.range().map((o) => window.__scoreEditorHarness.noteAt(o).midi),
      ),
    ).toEqual([59, 61]);
    const audit = await page.evaluate(() => window.__scoreEditorHarness.audit());
    expect(audit.ok, JSON.stringify(audit.divergences)).toBe(true);

    await page.getByRole("button", { name: "Undo" }).click();
    await expect
      .poll(() => page.evaluate(() => [0, 1].map((o) => window.__scoreEditorHarness.noteAt(o).string)))
      .toEqual([1, 1]);
    await expect(wrap(page)).toHaveAttribute("data-editor-can-undo", "false");
  });

  test("Escape collapses a range to its anchor, and a plain arrow collapses and moves", async ({ page }) => {
    await openEditor(page, RANGE_MUSICXML, RANGE_NOTE_COUNT, { harness: true });
    await selectNote(page, 3);
    await page.keyboard.press("Shift+ArrowRight");
    await page.keyboard.press("Shift+ArrowRight");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-ordinals", "3,4,5");

    await page.keyboard.press("Escape");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-count", "1");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected", "3"); // the ANCHOR stays selected
    await expect(marks(page)).toHaveCount(1);

    await page.keyboard.press("Shift+ArrowRight");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-count", "2");
    await page.keyboard.press("ArrowRight");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected", "4");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-count", "1");
    await expect(marks(page)).toHaveCount(1);
  });

  test("a typed fret acts on the anchor alone, leaving the range standing", async ({ page }) => {
    await openEditor(page, RANGE_MUSICXML, RANGE_NOTE_COUNT, { harness: true });
    await selectNote(page, 0);
    await page.keyboard.press("Shift+ArrowRight");
    await page.keyboard.press("Shift+ArrowRight");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-ordinals", "0,1,2");
    const before = await page.evaluate(() =>
      [0, 1, 2].map((o) => window.__scoreEditorHarness.noteAt(o).fret),
    );
    expect(before).toEqual([0, 2, 3]);

    await page.keyboard.press("7");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "7");
    // Only the anchor moved; the other two notes in the range kept their frets,
    // and the selection is still all three.
    expect(
      await page.evaluate(() => [0, 1, 2].map((o) => window.__scoreEditorHarness.noteAt(o).fret)),
    ).toEqual([7, 2, 3]);
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-ordinals", "0,1,2");
  });

  test("a range edit saves through the transcription PUT and survives a reload", async ({ page }) => {
    const { saved } = await openEditor(page, RANGE_MUSICXML, RANGE_NOTE_COUNT, { harness: true });
    await selectNote(page, 0);
    await page.keyboard.press("Shift+ArrowRight");
    await page.keyboard.press("Shift+ArrowRight");
    await page.locator(".edit-fields label", { hasText: "Duration" }).locator("select").selectOption("eighth");
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "true");

    await page.getByRole("button", { name: "Save", exact: true }).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "false");
    expect(saved.content, "the editor PUT a body").toBeTruthy();
    expect(saved.content).toContain("<duration>240</duration>");
    expect((saved.content.match(/<duration>240<\/duration>/g) ?? []).length).toBe(3);
    // Rule 11: every <octave> inside MusicXML's 0-9.
    for (const m of saved.content.matchAll(/<octave>(-?\d+)<\/octave>/g)) {
      expect(Number(m[1])).toBeGreaterThanOrEqual(0);
      expect(Number(m[1])).toBeLessThanOrEqual(9);
    }
    // The tuplet members keep <duration> 160.
    expect((saved.content.match(/<duration>160<\/duration>/g) ?? []).length).toBe(3);

    await page.reload();
    await page.waitForSelector(".staff-render");
    await openTab(page, "play");
    await renderedOk(page);
    await page.getByRole("button", { name: "Edit notes" }).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-active", "true");
    await expect
      .poll(() => page.evaluate(() => window.__scoreEditorHarness?.count() ?? 0))
      .toBe(RANGE_NOTE_COUNT);
    expect((await written(page)).slice(0, 3).map((n) => n.type)).toEqual(["eighth", "eighth", "eighth"]);
    expect((await measureSums(page))["1"]).toBe(MEASURE_DURATION);
  });
});
