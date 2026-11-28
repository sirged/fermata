// Key-aware spelling: a re-spelling changes <step>, <alter> and <accidental>,
// never the sounding MIDI, and the divergence guard (Rule 10) stays green.
import { test, expect } from "@playwright/test";

import { EDITOR_MUSICXML, keyedEditorScore } from "./fixtures/editor-score.js";
import { fretInput, openEditor, selectNote } from "./support/editor.js";
import { staffWrap as wrap } from "./support/score.js";

const stringSelect = (page) => page.locator(".edit-fields label", { hasText: "String" }).locator("select");
const accidentalSelect = (page) => page.locator(".edit-fields label", { hasText: "Accidental" }).locator("select");
const enharmonicButton = (page) => page.locator(".edit-fields .enharmonic");

// Types a fret for the note already selected.
async function typeFret(page, value) {
  await fretInput(page).fill(String(value));
  await fretInput(page).blur();
}

// A persisted note's spelling by Rule 17 id, with the MIDI that spelling implies,
// computed in the page rather than read from the app.
async function spellingById(page, xml, id) {
  return page.evaluate(
    ({ xml, id }) => {
      const STEP = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 };
      const doc = new DOMParser().parseFromString(xml, "application/xml");
      const note = [...doc.getElementsByTagName("note")].find((n) => n.getAttribute("id") === id);
      if (!note) return null;
      const pitch = [...note.children].find((c) => c.tagName === "pitch");
      const step = pitch?.getElementsByTagName("step")[0]?.textContent ?? null;
      const alterEl = pitch ? [...pitch.children].find((c) => c.tagName === "alter") : null;
      const alter = alterEl ? Number(alterEl.textContent) : 0;
      const octave = Number(pitch?.getElementsByTagName("octave")[0]?.textContent);
      const accEl = [...note.children].find((c) => c.tagName === "accidental");
      const midi = step != null ? 12 * (octave + 1) + STEP[step] + alter : null;
      return { step, alter, octave, accidental: accEl ? accEl.textContent.trim() : null, midi };
    },
    { xml, id },
  );
}

async function save(page) {
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "false");
}

// The selected note's sounding MIDI as the app publishes it.
async function selectedMidi(page) {
  return Number(await wrap(page).getAttribute("data-editor-selected-midi"));
}

test.describe("note editor - key-aware spelling (#185)", () => {
  test("a flat key spells a recomputed black key with a flat, same sound as the sharp", async ({ page }) => {
    // A flat major (fifths -4). MIDI 66 is F sharp / G flat; the key wants G flat.
    const { saved } = await openEditor(page, keyedEditorScore(-4), 8);
    await selectNote(page, 0); // E4, string 1 fret 0
    await typeFret(page, 2); // E4 + 2 = MIDI 66

    await expect(wrap(page)).toHaveAttribute("data-editor-selected-midi", "66");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-step", "G");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-alter", "-1");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-accidental", "flat");
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");

    await save(page);
    await expect.poll(() => saved.content).not.toBeNull();
    const n = await spellingById(page, saved.content, "n1-1-0-0");
    // Spelled a flat, and it sounds MIDI 66 - the very pitch F#4 (also 66) sounds.
    expect(n).toMatchObject({ step: "G", alter: -1, accidental: "flat", octave: 4, midi: 66 });
    expect(12 * (4 + 1) + 5 + 1).toBe(66); // F#4 = MIDI 66: same sound, different spelling
  });

  test("a sharp key spells a recomputed black key with a sharp, same sound as the flat", async ({ page }) => {
    // D major (fifths +2). MIDI 68 is G sharp / A flat; the key wants G sharp.
    const { saved } = await openEditor(page, keyedEditorScore(2), 8);
    await selectNote(page, 0); // E4, string 1 fret 0
    await typeFret(page, 4); // E4 + 4 = MIDI 68

    await expect(wrap(page)).toHaveAttribute("data-editor-selected-midi", "68");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-step", "G");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-alter", "1");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-accidental", "sharp");
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");

    await save(page);
    await expect.poll(() => saved.content).not.toBeNull();
    const n = await spellingById(page, saved.content, "n1-1-0-0");
    expect(n).toMatchObject({ step: "G", alter: 1, accidental: "sharp", octave: 4, midi: 68 });
    expect(12 * (4 + 1) + 9 - 1).toBe(68); // Ab4 = MIDI 68: same sound, different spelling
  });

  test("an accidental in force carries within the bar and resets at the barline", async ({ page }) => {
    // C major. Give note 1 (F#4) a printed flat, so G flat is in force on G4.
    const { saved } = await openEditor(page, EDITOR_MUSICXML, 8);
    await selectNote(page, 1);
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-midi", "66");
    await accidentalSelect(page).selectOption("-1"); // spell it G flat
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-step", "G");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-accidental", "flat");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-midi", "66");

        // Same sound later in the bar: carries the flat, no fresh accidental.
    await selectNote(page, 3); // A4, string 1 fret 5
    await typeFret(page, 2); // E4 + 2 = MIDI 66
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-midi", "66");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-step", "G");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-alter", "-1");
    await expect(wrap(page)).not.toHaveAttribute("data-editor-selected-accidental"); // carries, none printed
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");

        // Same sound in the next measure: the barline reset the flat.
    await selectNote(page, 4); // measure 2, B3 string 2 fret 0
    await typeFret(page, 7); // B3 + 7 = MIDI 66
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-midi", "66");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-step", "F");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-alter", "1");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-accidental", "sharp");
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");

    await save(page);
    await expect.poll(() => saved.content).not.toBeNull();
    const carried = await spellingById(page, saved.content, "n1-1-3-0");
    const reset = await spellingById(page, saved.content, "n2-1-0-0");
    expect(carried).toMatchObject({ step: "G", alter: -1, accidental: null, midi: 66 });
    expect(reset).toMatchObject({ step: "F", alter: 1, accidental: "sharp", midi: 66 });
  });
});

test.describe("note editor - explicit accidental (#185)", () => {
  test("an explicit accidental writes a consistent alter and accidental, same sound", async ({ page }) => {
    const { saved } = await openEditor(page, EDITOR_MUSICXML, 8);
    await selectNote(page, 1); // F#4, MIDI 66
    const before = await selectedMidi(page);
    expect(before).toBe(66);

    await accidentalSelect(page).selectOption("-1");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-step", "G");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-alter", "-1");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-accidental", "flat");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-midi", "66"); // sound unchanged
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "true");

    await save(page);
    await expect.poll(() => saved.content).not.toBeNull();
    let n = await spellingById(page, saved.content, "n1-1-1-0");
    expect(n).toMatchObject({ step: "G", alter: -1, accidental: "flat", midi: 66 });

    await selectNote(page, 1);
    await accidentalSelect(page).selectOption("1");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-step", "F");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-alter", "1");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-accidental", "sharp");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-midi", "66");
    await save(page);
    n = await spellingById(page, saved.content, "n1-1-1-0");
    expect(n).toMatchObject({ step: "F", alter: 1, accidental: "sharp", midi: 66 });
  });

  test("an accidental that cannot spell the pitch is refused", async ({ page }) => {
    await openEditor(page, EDITOR_MUSICXML, 8);
    await selectNote(page, 1); // F#4 - no natural spelling of this black key
    await accidentalSelect(page).selectOption("0"); // ask for a natural

    await expect(wrap(page)).toHaveAttribute("data-editor-warn", /spelling/);
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-step", "F"); // unchanged
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-alter", "1");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-midi", "66");
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "false");
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");
  });
});

test.describe("note editor - enharmonic cycle (#185)", () => {
  test("cycling the enharmonic spelling keeps the sounding pitch and round-trips", async ({ page }) => {
    const { saved } = await openEditor(page, EDITOR_MUSICXML, 8);
    await selectNote(page, 1); // F#4, MIDI 66
    expect(await selectedMidi(page)).toBe(66);
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-step", "F");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-alter", "1");

    await enharmonicButton(page).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-step", "G");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-alter", "-1");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-accidental", "flat");
    expect(await selectedMidi(page)).toBe(66); // MIDI unchanged
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");
    await expect.poll(() => page.evaluate(() => window.__scoreEditor?.noteCount() ?? 0)).toBe(8);

    await enharmonicButton(page).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-step", "F");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-alter", "1");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-accidental", "sharp");
    expect(await selectedMidi(page)).toBe(66);
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");

    await enharmonicButton(page).click(); // back to G flat
    await save(page);
    await expect.poll(() => saved.content).not.toBeNull();
    const n = await spellingById(page, saved.content, "n1-1-1-0");
    expect(n).toMatchObject({ step: "G", alter: -1, accidental: "flat", midi: 66 });
  });
});

test.describe("note editor - existing operations stay green (#185)", () => {
  test("a fret edit spells key-aware and the guard stays green alongside a cycle and an accidental", async ({ page }) => {
    await openEditor(page, keyedEditorScore(-4), 8); // A flat major
    await selectNote(page, 0);
    await typeFret(page, 2); // MIDI 66 -> G flat in this key
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-alter", "-1");
    await selectNote(page, 1);
    await enharmonicButton(page).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");

        // Fret 5 on string 1 is A4 (69); A flat major flats A, so the A natural is
        // written with a natural sign.
    await selectNote(page, 2);
    await typeFret(page, 5);
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "5");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-midi", "69");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-step", "A");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-alter", "0");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-accidental", "natural");
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");
    await expect.poll(() => page.evaluate(() => window.__scoreEditor?.noteCount() ?? 0)).toBe(8);
  });
});
