// Dots and ties. A dotted quarter is 720 at divisions 480, double-dotted 840; a
// tie writes <tie> and <tied>, start then stop, only between equal pitches.
import { test, expect } from "@playwright/test";

import { EDITOR_MUSICXML } from "./fixtures/editor-score.js";
import { dotsSelect, durationSelect, fretInput, openEditor, selectNote, tieButton } from "./support/editor.js";
import { staffWrap as wrap } from "./support/score.js";

// Per-voice sum of note and rest <duration> in a measure, chord members once
// (Rule 8). Returns { voices: {n: sum} }.
async function measureShape(page, xml, measureNumber) {
  return page.evaluate(
    ({ xml, measureNumber }) => {
      const doc = new DOMParser().parseFromString(xml, "application/xml");
      const m = [...doc.getElementsByTagName("measure")].find((el) => el.getAttribute("number") === String(measureNumber));
      const voices = {};
      for (const child of m.children) {
        if (child.tagName !== "note") continue;
        if (child.getElementsByTagName("chord")[0]) continue;
        const v = child.getElementsByTagName("voice")[0]?.textContent ?? "?";
        const d = Number(child.getElementsByTagName("duration")[0]?.textContent) || 0;
        voices[v] = (voices[v] ?? 0) + d;
      }
      return { voices };
    },
    { xml, measureNumber },
  );
}

// A note's rhythm fields by Rule 17 id (setDots and setTie never renumber).
// Only direct-child <tie>s count, where the schema puts the sound half.
async function noteById(page, xml, id) {
  return page.evaluate(
    ({ xml, id }) => {
      const doc = new DOMParser().parseFromString(xml, "application/xml");
      const note = [...doc.getElementsByTagName("note")].find((n) => n.getAttribute("id") === id);
      if (!note) return null;
      const ties = [...note.children].filter((c) => c.tagName === "tie").map((c) => c.getAttribute("type"));
      const notations = [...note.children].find((c) => c.tagName === "notations");
      const tied = notations
        ? [...notations.children].filter((c) => c.tagName === "tied").map((c) => c.getAttribute("type"))
        : [];
      return {
        type: note.getElementsByTagName("type")[0]?.textContent ?? null,
        dots: [...note.children].filter((c) => c.tagName === "dot").length,
        duration: Number(note.getElementsByTagName("duration")[0]?.textContent) || 0,
        ties: ties.sort(),
        tied: tied.sort(),
      };
    },
    { xml, id },
  );
}

async function save(page) {
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "false");
}

test.describe("note editor - dotted durations (#183)", () => {
  test("a dotted quarter writes the dot and a round-tripping duration, and the bar still sums", async ({ page }) => {
    const { saved } = await openEditor(page, EDITOR_MUSICXML, 8);

        // Note 1 to an eighth (240), note 0 dotted (720): 720 + 240 + 480 + 480 = 1920.
    await selectNote(page, 1);
    await durationSelect(page).selectOption("eighth");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-type", "eighth");

    await selectNote(page, 0);
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-type", "quarter");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-dots", "0");
    await dotsSelect(page).selectOption("1");

    await expect(wrap(page)).toHaveAttribute("data-editor-selected-dots", "1");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-type", "quarter");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-midi", "64");
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "true");
    await expect.poll(() => page.evaluate(() => window.__scoreEditor?.noteCount() ?? 0)).toBe(8);

    await save(page);
    await expect.poll(() => saved.content).not.toBeNull();

    const n0 = await noteById(page, saved.content, "n1-1-0-0");
    expect(n0).toMatchObject({ type: "quarter", dots: 1, duration: 720 });

    const shape = await measureShape(page, saved.content, 1);
    expect(shape.voices["1"]).toBe(1920);

    const again = await measureShape(page, saved.content, 1);
    expect(again).toEqual(shape);
  });

  test("a double-dotted quarter writes two dots and 7/4 the duration", async ({ page }) => {
    const { saved } = await openEditor(page, EDITOR_MUSICXML, 8);
    await selectNote(page, 0);
    await dotsSelect(page).selectOption("2");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-dots", "2");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-midi", "64");
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");

    await save(page);
    await expect.poll(() => saved.content).not.toBeNull();
    const n0 = await noteById(page, saved.content, "n1-1-0-0");
    expect(n0).toMatchObject({ type: "quarter", dots: 2, duration: 840 });

    await selectNote(page, 0);
    await dotsSelect(page).selectOption("0");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-dots", "0");
    await save(page);
    const n0b = await noteById(page, saved.content, "n1-1-0-0");
    expect(n0b).toMatchObject({ type: "quarter", dots: 0, duration: 480 });
  });
});

test.describe("note editor - ties (#183)", () => {
  test("a tie to a different pitch is refused and nothing is written", async ({ page }) => {
    await openEditor(page, EDITOR_MUSICXML, 8);
        // Note 0 is E4, note 1 is F#4.
    await selectNote(page, 0);
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-midi", "64");
    await tieButton(page).click();

    await expect(wrap(page)).toHaveAttribute("data-editor-warn", /same pitch/);
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-tie-start", "false");
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "false");
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");
  });

  test("two same-pitch notes are tied and read as one held note", async ({ page }) => {
    const { saved } = await openEditor(page, EDITOR_MUSICXML, 8);
    await selectNote(page, 1);
    await fretInput(page).fill("0");
    await fretInput(page).blur();
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-midi", "64");

    await selectNote(page, 0);
    await tieButton(page).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-tie-start", "true");
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "true");
    await selectNote(page, 1);
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-tie-stop", "true");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-tie-start", "false");
    await expect.poll(() => page.evaluate(() => window.__scoreEditor?.noteCount() ?? 0)).toBe(8);

    await save(page);
    await expect.poll(() => saved.content).not.toBeNull();
    const first = await noteById(page, saved.content, "n1-1-0-0");
    const second = await noteById(page, saved.content, "n1-1-1-0");
    expect(first.ties).toEqual(["start"]);
    expect(first.tied).toEqual(["start"]);
    expect(second.ties).toEqual(["stop"]);
    expect(second.tied).toEqual(["stop"]);
    const shape = await measureShape(page, saved.content, 1);
    expect(shape.voices["1"]).toBe(1920);
  });

  test("a tie can be removed again", async ({ page }) => {
    const { saved } = await openEditor(page, EDITOR_MUSICXML, 8);
    await selectNote(page, 1);
    await fretInput(page).fill("0");
    await fretInput(page).blur();
    await selectNote(page, 0);
    await tieButton(page).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-tie-start", "true");

    await tieButton(page).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-tie-start", "false");
    await save(page);
    await expect.poll(() => saved.content).not.toBeNull();
    const first = await noteById(page, saved.content, "n1-1-0-0");
    const second = await noteById(page, saved.content, "n1-1-1-0");
    expect(first.ties).toEqual([]);
    expect(first.tied).toEqual([]);
    expect(second.ties).toEqual([]);
    expect(second.tied).toEqual([]);
  });

  test("after a dot and a tie, a fret edit still works and the guard stays green", async ({ page }) => {
    await openEditor(page, EDITOR_MUSICXML, 8);
    await selectNote(page, 3);
    await dotsSelect(page).selectOption("1");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-dots", "1");
    await selectNote(page, 1);
    await fretInput(page).fill("0");
    await fretInput(page).blur();
    await selectNote(page, 0);
    await tieButton(page).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-tie-start", "true");

        // Fret 5 on string 1 is A4 (69).
    await selectNote(page, 2);
    await fretInput(page).fill("5");
    await fretInput(page).blur();
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "5");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-midi", "69");
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");
  });
});
