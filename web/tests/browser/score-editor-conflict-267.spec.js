// Two pages on one score: the second save gets the server's 409, not a silent
// overwrite. updated_at is sub-second, as two saves can land in one second.
import crypto from "node:crypto";

import { expect, test } from "@playwright/test";

import { EDITOR_MUSICXML } from "./fixtures/editor-score.js";
import { setFret } from "./support/editor.js";
import { emptyTheLibrary, uploadScore } from "./support/library.js";
import { openScore, scoreWrap as wrap } from "./support/score.js";

const conflict = (page) => page.locator(".save-conflict");

// A random name: one library serves the run, and a fresh worker after a failure
// resets any counter (as in score-editor-native-262.spec.js).
function uniqueName() {
  return `conflict-editor-${crypto.randomUUID()}.musicxml`;
}

/** A real score with a hand edit already stored: without a stored row a page
 * holds no stamp, so its first save is unconditional. */
async function uploadEditedScore(request) {
  const score = await uploadScore(request, uniqueName(), Buffer.from(EDITOR_MUSICXML, "utf-8"));
  expect(score.file_type).toBe("musicxml");

  const saved = await request.put(`/api/scores/${score.id}/transcription`, {
    data: { content: EDITOR_MUSICXML },
  });
  expect(saved.ok(), await saved.text()).toBe(true);
  const row = await saved.json();
  expect(row.source).toBe("edited");
  return { score, row };
}

async function storedRow(request, id) {
  const res = await request.get(`/api/scores/${id}/transcription`);
  expect(res.ok(), await res.text()).toBe(true);
  return res.json();
}

// This file puts real scores in the shared throwaway library, and later specs'
// "this is a throwaway instance" checks would see rows they never made.
test.afterEach(async ({ request }) => {
  await emptyTheLibrary(request);
});

// Opens a score whose stored transcription is a hand edit, in edit mode.
async function openEditor(page, id) {
  await openScore(page, id);
  await expect(page.locator(".staff-source")).toHaveAttribute("data-staff-source", "edited");
  await page.getByRole("button", { name: "Edit notes" }).click();
  await expect(wrap(page)).toHaveAttribute("data-editor-active", "true");
}

const save = (page) => page.getByRole("button", { name: "Save", exact: true }).click();

test.describe("two pages editing one score (#267)", () => {
  test("the second page is told the score changed, and the first page's edit stands", async ({
    page,
    context,
    request,
  }) => {
    const { score } = await uploadEditedScore(request);
    const pageB = await context.newPage();
        // Both pages load the row before either saves.
    await openEditor(page, score.id);
    await openEditor(pageB, score.id);

    await setFret(page, 0, 7);
    await save(page);
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "false");
    await expect(wrap(page)).not.toHaveAttribute("data-editor-conflict", /.+/);

    await setFret(pageB, 0, 9);
    await save(pageB);

    await expect(wrap(pageB)).toHaveAttribute("data-editor-conflict", "edited");
    await expect(conflict(pageB)).toContainText("changed somewhere else");
    await expect(conflict(pageB)).toContainText("nothing was saved");
    await expect(
      pageB.getByRole("button", { name: "Load what is stored" }),
    ).toBeVisible();
    await expect(pageB.getByRole("button", { name: "Save mine over it" })).toBeVisible();
        // B's work is still in front of B.
    await expect(wrap(pageB)).toHaveAttribute("data-editor-active", "true");
    await expect(wrap(pageB)).toHaveAttribute("data-editor-selected-fret", "9");

    const stored = await storedRow(request, score.id);
    expect(stored.content).toContain("<fret>7</fret>");
    expect(stored.content).not.toContain("<fret>9</fret>");

        // The refusal didn't touch updated_at, so A can keep saving.
    await setFret(page, 1, 4);
    await save(page);
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "false");
    await expect(wrap(page)).not.toHaveAttribute("data-editor-conflict", /.+/);
    await pageB.close();
  });

  test("one page can save over and over", async ({ page, request }) => {
    const { score } = await uploadEditedScore(request);
    await openEditor(page, score.id);

        // Each save must carry the stamp its own previous save returned, not the
        // one the page loaded.
    for (const [ordinal, fret] of [[0, 3], [1, 5], [2, 7]]) {
      await setFret(page, ordinal, fret);
      await save(page);
      await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "false");
      await expect(wrap(page)).not.toHaveAttribute("data-editor-conflict", /.+/);
    }

    const stored = await storedRow(request, score.id);
    expect(stored.content).toContain("<fret>3</fret>");
    expect(stored.content).toContain("<fret>5</fret>");
    expect(stored.content).toContain("<fret>7</fret>");
  });

  test("loading what is stored replaces the working document with it", async ({
    page,
    context,
    request,
  }) => {
    const { score } = await uploadEditedScore(request);
    const pageB = await context.newPage();
    await openEditor(page, score.id);
    await openEditor(pageB, score.id);

    await setFret(page, 0, 7);
    await save(page);
    await setFret(pageB, 0, 9);
    await save(pageB);
    await expect(wrap(pageB)).toHaveAttribute("data-editor-conflict", "edited");

    await pageB.getByRole("button", { name: "Load what is stored" }).click();
        // B now shows A's version: fret 7 where B had set 9.
    await expect(wrap(pageB)).not.toHaveAttribute("data-editor-conflict", /.+/, {
      timeout: 20_000,
    });
    await expect(wrap(pageB)).toHaveAttribute("data-editor-active", "true");
    const point = await pageB.evaluate(() => window.__scoreEditor.headPoint(0));
    await pageB.mouse.click(point.x, point.y);
    await expect(wrap(pageB)).toHaveAttribute("data-editor-selected-fret", "7");
    await expect(wrap(pageB)).toHaveAttribute("data-editor-divergence-ok", "true");

        // Ordinal 1 is fret 2 in the fixture, so 4 is a real change and Save is live.
    await setFret(pageB, 1, 4);
    await save(pageB);
    await expect(wrap(pageB)).toHaveAttribute("data-editor-dirty", "false");
    await expect(wrap(pageB)).not.toHaveAttribute("data-editor-conflict", /.+/);
    const stored = await storedRow(request, score.id);
    expect(stored.content).toContain("<fret>7</fret>");
    expect(stored.content).toContain("<fret>4</fret>");
    await pageB.close();
  });

  // B's working document is exactly what A stored, so loading it changes
  // nothing on screen - and B's notes must then count as saved.
  test("loading a stored version identical to the one here leaves it counted as saved", async ({
    page,
    context,
    request,
  }) => {
    const { score } = await uploadEditedScore(request);
    const pageB = await context.newPage();
    await openEditor(page, score.id);
    await openEditor(pageB, score.id);

    await setFret(page, 0, 7);
    await save(page);
    await setFret(pageB, 0, 7);
    await save(pageB);
    await expect(wrap(pageB)).toHaveAttribute("data-editor-conflict", "edited");

    await pageB.getByRole("button", { name: "Load what is stored" }).click();
    await expect(wrap(pageB)).not.toHaveAttribute("data-editor-conflict", /.+/, { timeout: 20_000 });
    await expect(wrap(pageB)).toHaveAttribute("data-editor-dirty", "false");
    // Undo then redo comes back to the stored notes, which is nothing unsaved.
    await pageB.getByRole("button", { name: "Undo" }).click();
    await expect(wrap(pageB)).toHaveAttribute("data-editor-dirty", "true");
    await pageB.getByRole("button", { name: "Redo" }).click();
    await expect(wrap(pageB)).toHaveAttribute("data-editor-dirty", "false");
    await pageB.close();
  });

  test("saving mine over it replaces the other version, deliberately", async ({
    page,
    context,
    request,
  }) => {
    const { score } = await uploadEditedScore(request);
    const pageB = await context.newPage();
    await openEditor(page, score.id);
    await openEditor(pageB, score.id);

    await setFret(page, 0, 7);
    await save(page);
    await setFret(pageB, 0, 9);
    await save(pageB);
    await expect(wrap(pageB)).toHaveAttribute("data-editor-conflict", "edited");

    await pageB.getByRole("button", { name: "Save mine over it" }).click();
    await expect(wrap(pageB)).not.toHaveAttribute("data-editor-conflict", /.+/, {
      timeout: 20_000,
    });
    await expect(wrap(pageB)).toHaveAttribute("data-editor-dirty", "false");

    const stored = await storedRow(request, score.id);
    expect(stored.content).toContain("<fret>9</fret>");
    expect(stored.content).not.toContain("<fret>7</fret>");

    // B holds the new stamp too, so its next save is not refused by its own.
    await setFret(pageB, 1, 4);
    await save(pageB);
    await expect(wrap(pageB)).toHaveAttribute("data-editor-dirty", "false");
    await expect(wrap(pageB)).not.toHaveAttribute("data-editor-conflict", /.+/);
    await pageB.close();
  });
});
