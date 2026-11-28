// Bar-scoped editing (key, meter, insert and delete bar), in the browser since
// editor/document.js parses with DOMParser; only HTTP is stubbed.
import { test, expect } from "@playwright/test";

import { EDITOR_MUSICXML, CHORD_MUSICXML } from "./fixtures/editor-score.js";
import { chooseLayout, enterEditor, openEditor, openStubbedScore, selectNote } from "./support/editor.js";
import { renderedOk, staffWrap as wrap } from "./support/score.js";

const barFields = (page) => page.locator(".edit-fields.bar-fields");
const keySelect = (page) => barFields(page).locator("label", { hasText: "Key" }).locator("select");
const timeSelect = (page) => barFields(page).locator("select.meter");
const insertBar = (page) => barFields(page).locator("button.bar-insert");
const deleteBar = (page) => barFields(page).locator("button.bar-delete");
const undoButton = (page) => page.locator(".edit-actions button", { hasText: "Undo" });
const saveButton = (page) => page.locator(".edit-actions button.primary");

// As openEditor, but waiting only on the model: for a staff that draws no
// note-head bounds (the unstrung-staff guard).
async function openEditorNoHeads(page, content, expected) {
  const handle = await openStubbedScore(page, content, { harness: true });
  await page.getByRole("button", { name: "Edit notes" }).click();
  await expect(wrap(page)).toHaveAttribute("data-editor-active", "true");
  await expect.poll(() => page.evaluate(() => window.__scoreEditorHarness?.count() ?? 0)).toBe(expected);
  return handle;
}

const modelText = (page) => page.evaluate(() => window.__scoreEditorHarness.text());
const measureCount = (page) => page.evaluate(() => window.__scoreEditorHarness.measureCount());
const everyNote = (page) =>
  page.evaluate(() => {
    const h = window.__scoreEditorHarness;
    return Array.from({ length: h.count() }, (_, i) => h.noteAt(i));
  });
// alphaTab's own read of a bar, independent of the document model.
const renderedBar = (page, index) => page.evaluate((i) => window.__scoreEditor.barInfo(i), index);

// Bar 2's notes doubled in length (1920 vs 3840 divisions), and bar 2 states no
// attributes, so it inherits a meter set at bar 1.
const LONG_SECOND_BAR = EDITOR_MUSICXML.replace(
  /<measure number="2">[\s\S]*?<\/measure>/,
  (m) =>
    m
      .replace(/<duration>480<\/duration>/g, "<duration>960</duration>")
      .replace(/<type>quarter<\/type>/g, "<type>half</type>"),
);

const TUNING_BLOCK = EDITOR_MUSICXML.match(/<staff-details>[\s\S]*?<\/staff-details>/)[0];

// Bar 2 restates only its line count, not the six <staff-tuning> elements
// inside bar 1's <staff-details>.
const PARTIAL_STAFF_DETAILS = EDITOR_MUSICXML.replace(
  '<measure number="2">',
  '<measure number="2">\n      <attributes><staff-details><staff-lines>6</staff-lines></staff-details></attributes>',
);

// The tuning in the last bar only: deleting that bar leaves nowhere to migrate it.
const TUNING_IN_LAST_BAR = EDITOR_MUSICXML.replace(
  TUNING_BLOCK,
  "<staff-details><staff-lines>6</staff-lines></staff-details>",
).replace('<measure number="2">', `<measure number="2">\n      <attributes>${TUNING_BLOCK}</attributes>`);

// Bar 2 opens a repeated section (Rule 15).
const FORWARD_REPEAT = EDITOR_MUSICXML.replace(
  '<measure number="2">',
  '<measure number="2">\n      <barline location="left"><bar-style>heavy-light</bar-style>' +
    '<repeat direction="forward"/></barline>',
);

const FINAL_BARLINE = EDITOR_MUSICXML.replace(
  "</measure>\n  </part>",
  '  <barline location="right"><bar-style>light-heavy</bar-style></barline>\n    </measure>\n  </part>',
);

const EXCERPT_FROM_BAR_40 = EDITOR_MUSICXML.replace('<measure number="1">', '<measure number="40">').replace(
  '<measure number="2">',
  '<measure number="41">',
);

// Bar 2 restates tunings 2 and 4, so an unordered merge shows (2,4,1,3,5,6).
// Not 5: the surviving notes' <string>2</string> reads line 5 (Rule 5).
const PARTIAL_TUNINGS = EDITOR_MUSICXML.replace(
  '<measure number="2">',
  '<measure number="2">\n      <attributes><staff-details>' +
    '<staff-tuning line="2"><tuning-step>G</tuning-step><tuning-octave>2</tuning-octave></staff-tuning>' +
    '<staff-tuning line="4"><tuning-step>A</tuning-step><tuning-octave>3</tuning-octave></staff-tuning>' +
    "</staff-details></attributes>",
);

// One division to the quarter, as a third-party import may write (ours writes
// 480): a beat of an eighth-note meter is half a division.
const COARSE_DIVISIONS = EDITOR_MUSICXML.replace(
  "<divisions>480</divisions>",
  "<divisions>1</divisions>",
).replaceAll("<duration>480</duration>", "<duration>1</duration>");

function measureNumbers(xml) {
  return [...xml.matchAll(/<measure number="(-?\d+)"/g)].map((m) => Number(m[1]));
}

// Read off the text, so it fails on the document, not only on the model's read.
function printedPitches(xml) {
  return [...xml.matchAll(/<pitch>(.*?)<\/pitch>/gs)].map((m) => m[1].replace(/\s+/g, ""));
}

test.describe("bar-scoped editing", () => {
  test("a key change is written at the selected bar and no note's printed pitch changes", async ({ page }) => {
    await openEditor(page, EDITOR_MUSICXML, 8, { harness: true });
    const before = await modelText(page);
    const notesBefore = await everyNote(page);
    expect(printedPitches(before)).toHaveLength(8);

    await selectNote(page, 0);
    await expect(wrap(page)).toHaveAttribute("data-editor-bar-index", "0");
    await expect(wrap(page)).toHaveAttribute("data-editor-bar-fifths", "0");

    await keySelect(page).selectOption("3");
    await expect(wrap(page)).toHaveAttribute("data-editor-bar-fifths", "3");

    const after = await modelText(page);
    expect(after).toContain("<fifths>3</fifths>");
    expect(after).not.toContain("<fifths>0</fifths>");
    // Written once, at the selected bar; the next bar inherits.
    expect(after.match(/<fifths>/g)).toHaveLength(1);
    expect(printedPitches(after)).toEqual(printedPitches(before));
    expect(await everyNote(page)).toEqual(notesBefore);

    // Bar 2 states no key of its own, so this is the inherited one.
    await expect.poll(() => renderedBar(page, 0).then((b) => b.keySignature)).toBe(3);
    await expect.poll(() => renderedBar(page, 1).then((b) => b.keySignature)).toBe(3);
  });

  test("one undo returns the key signature, in a single step", async ({ page }) => {
    await openEditor(page, EDITOR_MUSICXML, 8, { harness: true });
    const before = await modelText(page);
    await selectNote(page, 0);
    await keySelect(page).selectOption("-2");
    await expect(wrap(page)).toHaveAttribute("data-editor-bar-fifths", "-2");
    await expect(wrap(page)).toHaveAttribute("data-editor-can-undo", "true");

    await undoButton(page).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-can-undo", "false");
    await expect(wrap(page)).toHaveAttribute("data-editor-bar-fifths", "0");
    expect(await modelText(page)).toBe(before);
    await expect.poll(() => renderedBar(page, 0).then((b) => b.keySignature)).toBe(0);
  });

  test("an inserted bar appears after the selected one, holding a whole-bar rest per voice", async ({ page }) => {
    await openEditor(page, EDITOR_MUSICXML, 8, { harness: true });
    const notesBefore = await everyNote(page);
    await selectNote(page, 0);
    await expect(wrap(page)).toHaveAttribute("data-editor-bar-count", "2");

    await insertBar(page).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-bar-count", "3");
    await expect.poll(() => measureCount(page)).toBe(3);
    await expect.poll(() => page.evaluate(() => window.__scoreEditor.barCount())).toBe(3);

    // One whole-bar rest (4 x 480 divisions) in the preceding bar's voice.
    await expect.poll(() => page.evaluate(() => window.__scoreEditorHarness.restCount())).toBe(1);
    const rest = await page.evaluate(() => window.__scoreEditorHarness.restAt(0));
    expect(rest).toMatchObject({ duration: 1920, voice: 1, measure: 2, type: "whole" });

    // Only the bar number of the notes after the insertion changed.
    const notesAfter = await everyNote(page);
    expect(notesAfter).toHaveLength(8);
    expect(notesAfter.map((n) => ({ ...n, measure: null, id: null }))).toEqual(
      notesBefore.map((n) => ({ ...n, measure: null, id: null })),
    );
    expect(notesAfter.map((n) => n.measure)).toEqual([1, 1, 1, 1, 3, 3, 3, 3]);

    const drawn = await renderedBar(page, 1);
    expect(drawn).toMatchObject({ beats: 4, beatType: 4, keySignature: 0 });
  });

  test("an inserted bar leaves the bars a numbered run, and their note ids with them", async ({ page }) => {
    await openEditor(page, EDITOR_MUSICXML, 8, { harness: true });
    expect(measureNumbers(await modelText(page))).toEqual([1, 2]);
    await selectNote(page, 0);
    await insertBar(page).click();
    await expect.poll(() => measureCount(page)).toBe(3);

    const after = await modelText(page);
    expect(measureNumbers(after)).toEqual([1, 2, 3]);
    // Rule 17 ids carry the bar number, so the moved bar's ids are re-derived.
    expect(after).toContain('id="n1-1-0-0"');
    expect(after).toContain('id="n3-1-0-0"');
    expect(after).not.toContain('id="n2-1-3-0"'); // the old bar 2's last note id
  });

  test("the inserted bar can be selected and deleted, leaving the document as it was", async ({ page }) => {
    await openEditor(page, EDITOR_MUSICXML, 8, { harness: true });
    const before = await modelText(page);

    await selectNote(page, 3); // the last note of bar 1
    await insertBar(page).click();
    await expect.poll(() => measureCount(page)).toBe(3);

    // A bar of silence has no note-head to click (the positional map indexes
    // sounding notes only), so the arrow key steps onto its rest.
    await page.keyboard.press("ArrowRight");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-rest", "0");
    await expect(wrap(page)).toHaveAttribute("data-editor-bar-index", "1");
    await expect(wrap(page)).toHaveAttribute("data-editor-bar-number", "2");

    await deleteBar(page).click();
    await expect.poll(() => measureCount(page)).toBe(2);
    await expect.poll(() => page.evaluate(() => window.__scoreEditorHarness.restCount())).toBe(0);
    await expect.poll(() => page.evaluate(() => window.__scoreEditor.barCount())).toBe(2);
    expect(await modelText(page)).toBe(before);
  });

  test("one undo returns an inserted bar, in a single step", async ({ page }) => {
    await openEditor(page, EDITOR_MUSICXML, 8, { harness: true });
    const before = await modelText(page);
    await selectNote(page, 0);
    await insertBar(page).click();
    await expect.poll(() => measureCount(page)).toBe(3);

    await undoButton(page).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-can-undo", "false");
    await expect.poll(() => measureCount(page)).toBe(2);
    await expect.poll(() => page.evaluate(() => window.__scoreEditor.barCount())).toBe(2);
    expect(await modelText(page)).toBe(before);
  });

  test("a time signature the bar's content does not sum to is refused, naming the bar and both sums", async ({
    page,
  }) => {
    await openEditor(page, EDITOR_MUSICXML, 8, { harness: true });
    const before = await modelText(page);
    await selectNote(page, 0);
    await expect(wrap(page)).toHaveAttribute("data-editor-bar-beats", "4");

    await timeSelect(page).selectOption("3/4");
    await expect(wrap(page)).toHaveAttribute("data-editor-warn", /Bar 1/);
    const warn = await wrap(page).getAttribute("data-editor-warn");
    // Said in beats: "1920" means nothing without knowing the divisions.
    expect(warn).toContain("4 quarter-notes");
    expect(warn).toContain("3/4 holds 3");
    expect(warn).not.toContain("1920");

    expect(await modelText(page)).toBe(before);
    await expect(wrap(page)).toHaveAttribute("data-editor-can-undo", "false");
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "false");
    await expect(wrap(page)).toHaveAttribute("data-editor-bar-beats", "4");
    expect(await renderedBar(page, 0)).toMatchObject({ beats: 4, beatType: 4 });
  });

  test("a bar that inherits the new meter is checked too, not only the selected one", async ({ page }) => {
    // 2/2 fits bar 1; bar 2 holds twice that and inherits the meter, so the
    // refusal names bar 2.
    await openEditor(page, LONG_SECOND_BAR, 8, { harness: true });
    const before = await modelText(page);
    await selectNote(page, 0);

    await timeSelect(page).selectOption("2/2");
    const warn = await wrap(page).getAttribute("data-editor-warn");
    expect(warn).toContain("Bar 2");
    expect(warn).toContain("4 half-notes");
    expect(warn).toContain("2/2 holds 2");
    expect(await modelText(page)).toBe(before);
    await expect(wrap(page)).toHaveAttribute("data-editor-can-undo", "false");
  });

  test("a bar that states its own meter is left out of the check, and out of the change", async ({ page }) => {
    // A meter carries forward only until restated, so bar 2 is out of scope.
    const content = LONG_SECOND_BAR.replace(
      '<measure number="2">',
      '<measure number="2">\n      <attributes><time><beats>4</beats><beat-type>4</beat-type></time></attributes>',
    );
    await openEditor(page, content, 8, { harness: true });
    await selectNote(page, 0);

    await timeSelect(page).selectOption("2/2");
    await expect(wrap(page)).toHaveAttribute("data-editor-bar-beats", "2");
    const after = await modelText(page);
    expect(after.match(/<time>/g)).toHaveLength(2);
    await expect.poll(() => renderedBar(page, 1)).toMatchObject({ beats: 4, beatType: 4 });
  });

  test("a time signature the bar's content does fit is applied, and undone in one step", async ({ page }) => {
    await openEditor(page, EDITOR_MUSICXML, 8, { harness: true });
    const before = await modelText(page);
    const notesBefore = await everyNote(page);
    await selectNote(page, 0);

    // 2/2 is the same 1920 divisions as 4/4.
    await timeSelect(page).selectOption("2/2");
    await expect(wrap(page)).toHaveAttribute("data-editor-bar-beats", "2");
    await expect(wrap(page)).toHaveAttribute("data-editor-bar-beat-type", "2");
    const after = await modelText(page);
    expect(after).toContain("<beats>2</beats>");
    expect(after).toContain("<beat-type>2</beat-type>");
    expect(after.match(/<time>/g)).toHaveLength(1);
    expect(await everyNote(page)).toEqual(notesBefore);
    await expect.poll(() => renderedBar(page, 0)).toMatchObject({ beats: 2, beatType: 2 });
    await expect.poll(() => renderedBar(page, 1)).toMatchObject({ beats: 2, beatType: 2 });

    await undoButton(page).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-can-undo", "false");
    await expect(wrap(page)).toHaveAttribute("data-editor-bar-beats", "4");
    expect(await modelText(page)).toBe(before);
  });

  test("the only bar in a transcription cannot be deleted", async ({ page }) => {
    await openEditor(page, CHORD_MUSICXML, 5, { harness: true });
    const before = await modelText(page);
    await selectNote(page, 0);
    await expect(wrap(page)).toHaveAttribute("data-editor-bar-count", "1");

    await deleteBar(page).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-warn", /only bar/);
    await expect.poll(() => measureCount(page)).toBe(1);
    expect(await modelText(page)).toBe(before);
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "false");
  });

  test("deleting the opening bar keeps the transcription openable", async ({ page }) => {
    // The opening bar declares divisions, key, meter, clef and tuning (Rule 4); they
    // move to the next bar, or the document can't be opened ("no string tuning").
    await openEditor(page, EDITOR_MUSICXML, 8, { harness: true });
    await selectNote(page, 0);
    await deleteBar(page).click();

    await expect.poll(() => measureCount(page)).toBe(1);
    await expect.poll(() => page.evaluate(() => window.__scoreEditorHarness.count())).toBe(4);
    expect(await page.evaluate(() => window.__scoreEditorHarness.stringCount())).toBe(6);
    const after = await modelText(page);
    expect(after).toContain("<staff-tuning line=");
    expect(after).toContain("<divisions>480</divisions>");
    expect(after).toContain("<beats>4</beats>");
    expect(measureNumbers(after)).toEqual([1]);
    await renderedOk(page);
    await expect.poll(() => renderedBar(page, 0)).toMatchObject({ beats: 4, beatType: 4 });
  });

  test("an attribute the next bar only partly restates is still carried forward", async ({ page }) => {
    // The six tunings are merged into bar 2's own <staff-details>.
    await openEditor(page, PARTIAL_STAFF_DETAILS, 8, { harness: true });
    await selectNote(page, 0);
    await deleteBar(page).click();

    await expect.poll(() => measureCount(page)).toBe(1);
    await expect.poll(() => page.evaluate(() => window.__scoreEditorHarness.count())).toBe(4);
    expect(await page.evaluate(() => window.__scoreEditorHarness.stringCount())).toBe(6);
    const after = await modelText(page);
    expect(after.match(/<staff-tuning line=/g)).toHaveLength(6);
    expect(after.match(/<staff-details>/g)).toHaveLength(1);
    expect(after).toContain("<staff-lines>6</staff-lines>");
    await renderedOk(page);
  });

  test("a bar edit that would leave an unopenable transcription is refused, not written", async ({ page }) => {
    // A result the model can't be rebuilt from is put back and refused. No
    // <staff-tuning> means no note heads, so select through the harness.
    await openEditorNoHeads(page, TUNING_IN_LAST_BAR, 8);
    const before = await modelText(page);
    expect(before).toContain("<staff-tuning line=");

    // Bar 2 is the last bar and the only one declaring the tuning.
    await page.evaluate(() => window.__scoreEditorHarness.select(4));
    await expect(wrap(page)).toHaveAttribute("data-editor-selected", "4");
    await expect(wrap(page)).toHaveAttribute("data-editor-bar-index", "1");
    await deleteBar(page).click();

    await expect(wrap(page)).toHaveAttribute("data-editor-warn", /can't open/);
    expect(await modelText(page)).toBe(before);
    await expect.poll(() => measureCount(page)).toBe(2);
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "false");
    await expect(wrap(page)).toHaveAttribute("data-editor-can-undo", "false");
    expect(await page.evaluate(() => window.__scoreEditorHarness.stringCount())).toBe(6);
    expect(await everyNote(page)).toHaveLength(8);
    await expect(wrap(page)).toHaveAttribute("data-editor-selected", "4");
    await expect(wrap(page)).toHaveAttribute("data-editor-bar-index", "1");
  });

  test("a multi-note selection is collapsed by a structural edit, not carried over it", async ({ page }) => {
    // A range is a span of ordinals and a bar deletion renumbers them, so a carried
    // range would cover notes never selected.
    await openEditor(page, EDITOR_MUSICXML, 8, { harness: true });
    await selectNote(page, 2);
    for (let i = 0; i < 3; i++) await page.keyboard.press("Shift+ArrowRight");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-count", "4");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-ordinals", "2,3,4,5");

    await deleteBar(page).click(); // the anchor's own bar
    await expect.poll(() => measureCount(page)).toBe(1);
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-count", "1");
    await expect(wrap(page)).not.toHaveAttribute("data-editor-selected-extent", /.+/);

    const notesBefore = await everyNote(page);
    await page.keyboard.press("Backspace");
    await expect.poll(() => page.evaluate(() => window.__scoreEditorHarness.restCount())).toBe(1);
    expect(await everyNote(page)).toHaveLength(notesBefore.length - 1);
  });

  test("a bar carrying a repeat is refused, naming it, rather than losing the repeat with the bar", async ({
    page,
  }) => {
    // A <barline> belongs to <measure>, so deleting the bar that opens a repeat
    // would make its closing half repeat from the start of the piece.
    await openEditor(page, FORWARD_REPEAT, 8, { harness: true });
    const before = await modelText(page);
    await selectNote(page, 4);
    await expect(wrap(page)).toHaveAttribute("data-editor-bar-index", "1");

    await deleteBar(page).click();
    const warn = await wrap(page).getAttribute("data-editor-warn");
    expect(warn).toContain("Bar 2");
    expect(warn).toContain("repeat");
    expect(await modelText(page)).toBe(before);
    await expect.poll(() => measureCount(page)).toBe(2);
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "false");
  });

  test("a bar carrying only a plain final barline is still deletable", async ({ page }) => {
    // A final double bar carries no repeat or ending.
    await openEditor(page, FINAL_BARLINE, 8, { harness: true });
    await selectNote(page, 4);
    await deleteBar(page).click();
    await expect.poll(() => measureCount(page)).toBe(1);
    await expect.poll(() => page.evaluate(() => window.__scoreEditorHarness.count())).toBe(4);
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "true");
  });

  test("an excerpt keeps the numbers its bars already had", async ({ page }) => {
    // Renumbering from 1 would make the panel name a different bar than the page.
    await openEditor(page, EXCERPT_FROM_BAR_40, 8, { harness: true });
    await selectNote(page, 0);
    await expect(wrap(page)).toHaveAttribute("data-editor-bar-number", "40");

    await insertBar(page).click();
    await expect.poll(() => measureCount(page)).toBe(3);
    expect(measureNumbers(await modelText(page))).toEqual([40, 41, 42]);
    await expect(wrap(page)).toHaveAttribute("data-editor-bar-number", "40");
  });

  test("a refused meter leaves the control reading the bar's real meter", async ({ page }) => {
    // The bar didn't change, so nothing re-applies the binding: the <select> would
    // keep the refused value.
    await openEditor(page, EDITOR_MUSICXML, 8, { harness: true });
    await selectNote(page, 0);
    await timeSelect(page).selectOption("3/4");
    await expect(wrap(page)).toHaveAttribute("data-editor-warn", /Bar 1/);

    await expect(timeSelect(page)).toHaveValue("4/4");
    await selectNote(page, 4);
    await expect(timeSelect(page)).toHaveValue("4/4");
    await selectNote(page, 0);
    await expect(timeSelect(page)).toHaveValue("4/4");
  });

  test("a bar restating some of the tunings keeps the ones it did not restate", async ({ page }) => {
    // A <staff-tuning> is one per string, keyed by line, so the other four must come
    // across. Losing them is silent: a two-string staff still parses and draws.
    await openEditor(page, PARTIAL_TUNINGS, 8, { harness: true });
    await selectNote(page, 0);
    await deleteBar(page).click();

    await expect.poll(() => measureCount(page)).toBe(1);
    expect(await page.evaluate(() => window.__scoreEditorHarness.stringCount())).toBe(6);
    const after = await modelText(page);
    expect(after.match(/<staff-tuning line=/g)).toHaveLength(6);
    // Bar 2's own two win; the other four keep their values.
    expect(after).toContain('<staff-tuning line="2"><tuning-step>G</tuning-step>');
    expect(after).toContain('<staff-tuning line="4"><tuning-step>A</tuning-step>');
    expect(after).toContain('<staff-tuning line="1"><tuning-step>E</tuning-step>');
    expect(after).toContain('<staff-tuning line="3"><tuning-step>D</tuning-step>');
    expect(after).toContain('<staff-tuning line="5"><tuning-step>B</tuning-step>');
    expect(after).toContain('<staff-tuning line="6"><tuning-step>E</tuning-step>');
    expect(after.match(/<staff-details>/g)).toHaveLength(1);
    // Lowest string first, as the profile writes them (Rule 5). Nothing else holds
    // this order: the schema allows either and the model reads a map.
    expect([...after.matchAll(/<staff-tuning line="(\d)"/g)].map((m) => Number(m[1]))).toEqual([
      1, 2, 3, 4, 5, 6,
    ]);
    // The model and the render agree on the remaining notes.
    await selectNote(page, 0);
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");
    const audit = await page.evaluate(() => window.__scoreEditorHarness.audit());
    expect(audit.ok, JSON.stringify(audit.divergences)).toBe(true);
  });

  test("the refusal counts in beats even where a beat is a fraction of a division", async ({ page }) => {
    // One division to the quarter: an eighth is half a division, so the refusal
    // must still count in beats on both sides.
    await openEditor(page, COARSE_DIVISIONS, 8, { harness: true });
    await selectNote(page, 0);
    await expect(wrap(page)).toHaveAttribute("data-editor-bar-beats", "4");

    await timeSelect(page).selectOption("6/8");
    const warn = await wrap(page).getAttribute("data-editor-warn");
    expect(warn).toContain("Bar 1");
    expect(warn).toContain("8 eighth-notes");
    expect(warn).toContain("6/8 holds 6");
    expect(warn).not.toContain("division");

    // A meter the divisions can't express gets its own sentence, which names them.
    await timeSelect(page).selectOption("7/8");
    const other = await wrap(page).getAttribute("data-editor-warn");
    expect(other).toContain("7/8");
    expect(other).toContain("divisions (1 per quarter note)");

    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "false");
    await expect(wrap(page)).toHaveAttribute("data-editor-bar-beats", "4");
  });

  test("a structurally edited document survives the save and re-import", async ({ page }) => {
    const handle = await openEditor(page, EDITOR_MUSICXML, 8, { harness: true });
    await selectNote(page, 0);
    await keySelect(page).selectOption("3");
    await expect(wrap(page)).toHaveAttribute("data-editor-bar-fifths", "3");
    await timeSelect(page).selectOption("2/2");
    await expect(wrap(page)).toHaveAttribute("data-editor-bar-beats", "2");
    await insertBar(page).click();
    await expect.poll(() => measureCount(page)).toBe(3);

    await saveButton(page).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "false");
    expect(handle.saved.content).toContain("<fifths>3</fifths>");

    // Re-imported from what was persisted, not from the model in memory.
    await page.reload();
    await chooseLayout(page);
    await enterEditor(page, 8, { harness: true });
    await expect.poll(() => measureCount(page)).toBe(3);
    const reopened = await page.evaluate(() => window.__scoreEditorHarness.measureAt(0));
    expect(reopened).toMatchObject({ index: 0, number: 1, count: 3, fifths: 3, beats: 2, beatType: 2 });
    await expect.poll(() => renderedBar(page, 0)).toMatchObject({ keySignature: 3, beats: 2, beatType: 2 });
    await expect.poll(() => page.evaluate(() => window.__scoreEditorHarness.restCount())).toBe(1);
  });
});
