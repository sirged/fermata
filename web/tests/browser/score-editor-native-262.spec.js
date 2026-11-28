// Editing a native MusicXML score on the real server: the library file is never
// written, and DELETE's 404 with no extraction reads as a successful revert.
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";

import { expect, test } from "@playwright/test";

import {
  healStaleDivergence,
  plantStaleDivergence,
  runSeededEdits,
} from "./fixtures/editor-fuzz-driver.js";
import { POLY_MUSICXML } from "./fixtures/editor-poly.js";
import { EDITOR_MUSICXML } from "./fixtures/editor-score.js";
import { enterEditor, selectNote, setFret } from "./support/editor.js";
import { emptyTheLibrary, libraryDir, uploadScore } from "./support/library.js";
import { openScore, scoreHost as host, scoreWrap as wrap } from "./support/score.js";

const FOLDER = "Uploads";
const sourceLine = (page) => page.locator(".staff-source");
const metronomeButton = (page) => page.locator('button:has-text("Click")');
const baseNote = (page) => page.locator(".metronome-base");

// A printed tempo on bar one (<metronome> plus the <sound tempo> alphaTab
// reads); 92 so it can't be confused with the renderer's 120 fallback.
const MARKED_TEMPO = 92;
const TEMPO_MUSICXML = EDITOR_MUSICXML.replace(
  "      </attributes>\n",
  `      </attributes>
      <direction placement="above">
        <direction-type>
          <metronome><beat-unit>quarter</beat-unit><per-minute>${MARKED_TEMPO}</per-minute></metronome>
        </direction-type>
        <sound tempo="${MARKED_TEMPO}" />
      </direction>
`,
);

// Every upload needs its own name on the shared server. Random, not a counter:
// a fresh worker after a failure re-imports this module.
function uniqueName() {
  return `native-editor-${crypto.randomUUID()}.musicxml`;
}

function libraryPath(name) {
  return path.join(libraryDir(), FOLDER, name);
}

// The bytes on disk, not what the API returns, which could be rebuilt from the row.
function fileHash(name) {
  return crypto.createHash("sha256").update(fs.readFileSync(libraryPath(name))).digest("hex");
}

async function uploadFixture(request, content = EDITOR_MUSICXML) {
  const name = uniqueName();
  const score = await uploadScore(request, name, Buffer.from(content, "utf-8"), { folder: FOLDER });
  expect(score.file_type, "the fixture was indexed as a native MusicXML score").toBe("musicxml");
  return { name, score };
}

// The only editor spec that puts real scores in the shared library; left there,
// they'd fail later specs' "this is the throwaway instance" checks.
test.afterEach(async ({ request }) => {
  await emptyTheLibrary(request);
});

test.describe("editing a native MusicXML score (#262)", () => {
  test("the file's own notes open in the editor, with no transcription row anywhere", async ({
    page,
    request,
  }) => {
    const { score } = await uploadFixture(request);
    const before = await request.get(`/api/scores/${score.id}/transcription`);
    expect(before.status()).toBe(404);

    await openScore(page, score.id);
    await expect(sourceLine(page)).toHaveAttribute("data-staff-source", "file");
    await expect(sourceLine(page)).toContainText("Showing the file as it is in your library");
    await expect(wrap(page)).toHaveAttribute("data-editor-available", "true");

    await page.getByRole("button", { name: "Edit notes" }).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-active", "true");
    await expect(wrap(page)).not.toHaveAttribute("data-editor-error", /.+/);

    // The file's own document: eight notes, ordinal 3 on string 1 fret 5.
    expect(await page.evaluate(() => window.__scoreEditor.noteCount())).toBe(8);
    await selectNote(page, 3);
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-string", "1");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "5");
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");
  });

  test("a fret change saves as an edited row, survives a reload, and never touches the file", async ({
    page,
    request,
  }) => {
    const { name, score } = await uploadFixture(request);
    const hashBefore = fileHash(name);
    // Checks the hash helper reads the uploaded file.
    expect(hashBefore).toBe(
      crypto.createHash("sha256").update(Buffer.from(EDITOR_MUSICXML, "utf-8")).digest("hex"),
    );

    await openScore(page, score.id);
    await page.getByRole("button", { name: "Edit notes" }).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-active", "true");
    await setFret(page, 0, 7);

    await page.getByRole("button", { name: "Save", exact: true }).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "false");

    const stored = await (await request.get(`/api/scores/${score.id}/transcription`)).json();
    expect(stored.source).toBe("edited");
    expect(stored.format).toBe("musicxml");
    expect(stored.content).toContain("<fret>7</fret>");
    // Rule 11: every <octave> inside MusicXML's 0-9.
    expect(stored.content).not.toMatch(/<octave>(1\d|\d\d\d)<\/octave>/);

    expect(fileHash(name), "the library file was rewritten by the save").toBe(hashBefore);
    expect(fs.readFileSync(libraryPath(name), "utf-8")).toBe(EDITOR_MUSICXML);

    await expect(sourceLine(page)).toHaveAttribute("data-staff-source", "edited");
    await expect(sourceLine(page)).toContainText("Showing your edit of this score");

    // After a full reload, rebuilt from the server's answer.
    await page.reload();
    await openScore(page, score.id);
    await expect(sourceLine(page)).toHaveAttribute("data-staff-source", "edited");
    await page.getByRole("button", { name: "Edit notes" }).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-active", "true");
    await selectNote(page, 0);
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "7");
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");
    expect(fileHash(name)).toBe(hashBefore);
  });

  test("revert throws the edit away and the file's own notes come back", async ({
    page,
    request,
  }) => {
    const { name, score } = await uploadFixture(request);
    const hashBefore = fileHash(name);

    await openScore(page, score.id);
    await page.getByRole("button", { name: "Edit notes" }).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-active", "true");
    await setFret(page, 0, 9);
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await expect(sourceLine(page)).toHaveAttribute("data-staff-source", "edited");

    page.once("dialog", (d) => d.accept());
    await page.getByRole("button", { name: "Revert to the file" }).click();
    await expect(sourceLine(page)).toHaveAttribute("data-staff-source", "file", { timeout: 20_000 });
    await expect(sourceLine(page)).toContainText("Showing the file as it is in your library");
    await expect(page.getByRole("button", { name: "Revert to the file" })).toHaveCount(0);

    // Gone from the server: DELETE's 404 (no extraction underneath) counts as success.
    const after = await request.get(`/api/scores/${score.id}/transcription`);
    expect(after.status()).toBe(404);

    expect(fileHash(name)).toBe(hashBefore);
    await expect(host(page)).toHaveAttribute("data-score-render-ok", "true", { timeout: 30_000 });
    await expect(wrap(page)).toHaveAttribute("data-editor-available", "true");
    // Revert was pressed with the editor open, so the session re-seeds from the
    // file: fret 0 again and nothing to undo.
    await expect(wrap(page)).toHaveAttribute("data-editor-active", "true");
    await expect(wrap(page)).toHaveAttribute("data-editor-can-undo", "false");
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "false");
    await selectNote(page, 0);
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "0");
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");
  });

  test("revert asks first, and declining keeps the edit", async ({ page, request }) => {
    const { score } = await uploadFixture(request);
    await openScore(page, score.id);
    await page.getByRole("button", { name: "Edit notes" }).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-active", "true");
    await setFret(page, 0, 9);
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await expect(sourceLine(page)).toHaveAttribute("data-staff-source", "edited");

    const asked = page.waitForEvent("dialog");
    const click = page.getByRole("button", { name: "Revert to the file" }).click();
    const dialog = await asked;
    expect(dialog.type()).toBe("confirm");
    expect(dialog.message()).not.toContain("note edits");
    await dialog.dismiss();
    await click;

    await expect(sourceLine(page)).toHaveAttribute("data-staff-source", "edited");
    const stored = await request.get(`/api/scores/${score.id}/transcription`);
    expect(stored.status()).toBe(200);
    expect((await stored.json()).content).toContain("<fret>9</fret>");
  });

  test("revert names unsaved note edits when there are some", async ({ page, request }) => {
    const { score } = await uploadFixture(request);
    await openScore(page, score.id);
    await page.getByRole("button", { name: "Edit notes" }).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-active", "true");
    await setFret(page, 0, 9);
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await expect(sourceLine(page)).toHaveAttribute("data-staff-source", "edited");
    await setFret(page, 0, 7);
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "true");

    const asked = page.waitForEvent("dialog");
    const click = page.getByRole("button", { name: "Revert to the file" }).click();
    const dialog = await asked;
    expect(dialog.message()).toContain("note edits aren't saved");
    await dialog.dismiss();
    await click;
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "true");
    await expect(sourceLine(page)).toHaveAttribute("data-staff-source", "edited");
  });

  // An edit of a native file is a transcription row too, but a printed tempo
  // must stay "marked".
  test("a printed tempo is still called marked after the file has been edited", async ({
    page,
    request,
  }) => {
    expect(TEMPO_MUSICXML, "the tempo direction was not injected").not.toBe(EDITOR_MUSICXML);
    const { score } = await uploadFixture(request, TEMPO_MUSICXML);

    await openScore(page, score.id);
    await expect(sourceLine(page)).toHaveAttribute("data-staff-source", "file");

    await metronomeButton(page).click();
    await expect(baseNote(page)).toContainText(String(MARKED_TEMPO));
    await expect(baseNote(page)).toHaveText(/marked/);
    await expect(baseNote(page)).not.toContainText("transcribed");
    await expect(baseNote(page).locator(".mark")).toHaveCount(0);

    await page.getByRole("button", { name: "Edit notes" }).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-active", "true");
    await setFret(page, 0, 7);
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "false");
    await expect(sourceLine(page)).toHaveAttribute("data-staff-source", "edited");

    // The marking survived the save, so "transcribed" below would be about
    // provenance, not a missing tempo (which reads "assumed 120 bpm").
    const stored = await (await request.get(`/api/scores/${score.id}/transcription`)).json();
    expect(stored.source).toBe("edited");
    expect(stored.content).toContain(`<sound tempo="${MARKED_TEMPO}"`);

    await expect(baseNote(page)).toContainText(String(MARKED_TEMPO));
    await expect(baseNote(page)).toHaveText(/marked/);
    await expect(baseNote(page)).not.toContainText("transcribed");
    await expect(baseNote(page).locator(".mark")).toHaveCount(0);
  });

  // Opening on a failed lookup would seed from the file, and the next Save
  // would overwrite the stored edit.
  test("a lookup the server will not answer says so, and offers no editor", async ({
    page,
    request,
  }) => {
    const { score } = await uploadFixture(request);
    // A real stored edit, which also makes has_transcription true, so the viewer
    // asks for the row.
    const put = await request.put(`/api/scores/${score.id}/transcription`, {
      data: { content: EDITOR_MUSICXML.replace("<fret>0</fret>", "<fret>7</fret>") },
    });
    expect(put.ok(), await put.text()).toBe(true);

    // Only the row lookup fails; the score still loads.
    await page.route("**/api/scores/*/transcription", (route) =>
      route.request().method() === "GET"
        ? route.fulfill({ status: 500, contentType: "application/json", body: '{"detail":"boom"}' })
        : route.fallback(),
    );

    await openScore(page, score.id);
    await expect(sourceLine(page)).toHaveAttribute("data-staff-source", "unknown");
    await expect(sourceLine(page)).toContainText("Couldn't tell whether this score has an edit stored");
    await expect(sourceLine(page)).not.toContainText("Showing the file as it is in your library");
    await expect(sourceLine(page)).not.toContainText("Showing your edit of this score");

    await expect(wrap(page)).toHaveAttribute("data-editor-available", "false");
    await expect(page.getByRole("button", { name: "Edit notes" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Save", exact: true })).toHaveCount(0);

    const retry = page.getByRole("button", { name: "Try again" });
    await expect(retry).toHaveCount(1);
    await page.unroute("**/api/scores/*/transcription");
    await retry.click();
    // The retry re-asks and gets the stored edit.
    await expect(sourceLine(page)).toHaveAttribute("data-staff-source", "edited");
    await expect(wrap(page)).toHaveAttribute("data-editor-available", "true");
  });
});

// score-editor-fuzz-189's guard on the same document uploaded as a native file;
// same seed and N, so the same op sequence replays.
const SEED = Number(process.env.FERMATA_FUZZ_SEED ?? 0x1a2b3c);
const N = Number(process.env.FERMATA_FUZZ_N ?? 80);
const POLY_NOTES = 52;

async function openNativeFuzzEditor(page, request) {
  await page.addInitScript(() => {
    window.__fermataEditorHarness = true;
  });
  const { score } = await uploadFixture(request, POLY_MUSICXML);
  await openScore(page, score.id);
  await expect(wrap(page)).toHaveAttribute("data-editor-available", "true");
  // The full note count: a half-read file would fuzz a shorter score.
  await enterEditor(page, POLY_NOTES, { harness: true });
  return score;
}

test.describe("the fuzz guard over a native MusicXML score (#262)", () => {
  test(`${N} seeded random edits on the uploaded file keep the model and the render identical (seed ${SEED})`, async ({
    page,
    request,
  }) => {
    await openNativeFuzzEditor(page, request);
    const result = await runSeededEdits(page, { seed: SEED, n: N });

    expect(
      result.firstBadStep,
      `per-edit divergence flag went red. seed=${SEED} step=${result.firstBadStep} ` +
        `detail=${JSON.stringify(result.firstBad)}`,
    ).toBe(-1);
    expect(result.applied, "no edit applied - the sequence exercised nothing").toBeGreaterThan(5);
    expect(
      (result.opCounts.voice ?? 0) + (result.opCounts.delete ?? 0),
      "no voice-move or delete was attempted",
    ).toBeGreaterThan(0);
    expect(
      result.audit.divergences,
      `after ${N} edits the re-import diverged from the render. seed=${SEED} ` +
        `divergences=${JSON.stringify(result.audit.divergences)}`,
    ).toEqual([]);
    expect(result.audit.ok).toBe(true);
    expect(result.audit.docCount).toBe(result.audit.renderCount);
    expect(result.renderCount).toBe(result.finalCount);
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");
  });

  // The guard isn't green by construction on this input: a planted divergence (the
  // document changed, re-render skipped) must go red and name the note, then heal.
  test("the audit reds and names a note when the file-backed render is left stale", async ({
    page,
    request,
  }) => {
    await openNativeFuzzEditor(page, request);

    const clean = await page.evaluate(() => window.__scoreEditorHarness.audit());
    expect(clean.ok, `baseline audit should be clean: ${JSON.stringify(clean.divergences)}`).toBe(true);

    const planted = await plantStaleDivergence(page);
    expect(planted.changed, "the planted document edit should have applied").toBe(true);
    expect(planted.audit.ok).toBe(false);
    const named = planted.audit.divergences.filter(
      (d) => d.ordinal === 0 && (d.field === "fret" || d.field === "midi"),
    );
    expect(
      named.length,
      `the audit should name ordinal 0's fret/midi divergence, got ${JSON.stringify(planted.audit.divergences)}`,
    ).toBeGreaterThan(0);
    const fretDiv = named.find((d) => d.field === "fret");
    expect(fretDiv.render).toBe(planted.before.fret);
    expect(fretDiv.doc).not.toBe(planted.before.fret);

    const healed = await healStaleDivergence(page);
    expect(healed.applied).toBe(true);
    expect(
      healed.audit.ok,
      `after a real reload the audit should be clean: ${JSON.stringify(healed.audit.divergences)}`,
    ).toBe(true);
  });
});
