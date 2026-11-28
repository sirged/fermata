// Ending a note-editing session, and leaving the page, with unsaved edits.
import { test, expect } from "@playwright/test";

import { EDITOR_MUSICXML, stubEditorApi } from "./fixtures/editor-score.js";
import { chooseLayout, enterEditor, fretInput, openEditor, selectNote } from "./support/editor.js";
import { folioTab } from "./support/folio.js";
import { staffWrap as wrap } from "./support/score.js";

const prompt = (page) => page.getByRole("alertdialog", { name: "Unsaved note edits" });

// Note 0 starts at fret 0; this leaves it at fret 3, unsaved.
async function editFirstNote(page) {
  await selectNote(page, 0);
  await fretInput(page).fill("3");
  await fretInput(page).blur();
  await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "3");
  await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "true");
}

// The staff's own fret for note 0 and the document's, read in a fresh session.
async function reopenAndRead(page) {
  await enterEditor(page);
  await selectNote(page, 0);
  return {
    render: await page.evaluate(() => window.__scoreEditor.viewInfo(0).fret),
    doc: await wrap(page).getAttribute("data-editor-selected-fret"),
    inSync: await wrap(page).getAttribute("data-editor-divergence-ok"),
    dirty: await wrap(page).getAttribute("data-editor-dirty"),
  };
}

test.describe("Done editing with unsaved edits", () => {
  test("asks first, and discarding redraws the staff from the saved notes", async ({ page }) => {
    const handle = await openEditor(page);
    await editFirstNote(page);
    await page.getByRole("button", { name: "Done editing" }).click();
    await expect(prompt(page)).toBeVisible();
    await expect(wrap(page)).toHaveAttribute("data-editor-active", "true");
    await prompt(page).getByRole("button", { name: "Discard changes" }).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-active", "false");
    expect(handle.saved.content).toBeNull();
    expect(await reopenAndRead(page)).toEqual({ render: 0, doc: "0", inSync: "true", dirty: "false" });
  });

  test("saving from the prompt stores the edit and ends the session", async ({ page }) => {
    const handle = await openEditor(page);
    await editFirstNote(page);
    await page.getByRole("button", { name: "Done editing" }).click();
    await prompt(page).getByRole("button", { name: "Save and finish" }).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-active", "false");
    expect(handle.saved.content).toContain("<fret>3</fret>");
    expect(await reopenAndRead(page)).toEqual({ render: 3, doc: "3", inSync: "true", dirty: "false" });
  });

  test("keep editing leaves the session and its edits as they were", async ({ page }) => {
    await openEditor(page);
    await editFirstNote(page);
    await page.getByRole("button", { name: "Done editing" }).click();
    await prompt(page).getByRole("button", { name: "Keep editing" }).click();
    await expect(prompt(page)).toHaveCount(0);
    await expect(wrap(page)).toHaveAttribute("data-editor-active", "true");
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "true");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "3");
  });

  test("with everything saved it ends the session without asking", async ({ page }) => {
    await openEditor(page);
    await editFirstNote(page);
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "false");
    await page.getByRole("button", { name: "Done editing" }).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-active", "false");
    await expect(prompt(page)).toHaveCount(0);
  });
});

test.describe("what counts as unsaved", () => {
  test("an undo back to the saved notes leaves nothing to ask about", async ({ page }) => {
    await openEditor(page);
    await editFirstNote(page);
    await page.getByRole("button", { name: "Undo" }).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "0");
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "false");
    await page.getByRole("button", { name: "Done editing" }).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-active", "false");
    await expect(prompt(page)).toHaveCount(0);
  });

  test("after a save, unsaved means different from what was saved", async ({ page }) => {
    await openEditor(page);
    await editFirstNote(page);
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "false");
    await page.getByRole("button", { name: "Undo" }).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "true");
    await page.getByRole("button", { name: "Redo" }).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "false");
    let asked = false;
    page.on("dialog", (d) => {
      asked = true;
      d.dismiss();
    });
    await page.getByRole("link", { name: "Library", exact: true }).click();
    await expect(page.locator(".staff-render")).toHaveCount(0);
    expect(asked).toBe(false);
  });
});

test.describe("replacing the transcription under unsaved note edits", () => {
  // Answers the next confirm with `accept`, and returns what it asked.
  function answerNext(page, accept) {
    return new Promise((resolve) => {
      page.once("dialog", async (d) => {
        resolve(d.message());
        await (accept ? d.accept() : d.dismiss());
      });
    });
  }

  test("saving the source asks first, and declining keeps the note edits", async ({ page }) => {
    const handle = await openEditor(page);
    await editFirstNote(page);
    await page.getByRole("button", { name: "Edit source", exact: true }).click();
    await page.locator(".editor-input").fill(EDITOR_MUSICXML.replace("<fret>2</fret>", "<fret>4</fret>"));

    let asked = answerNext(page, false);
    await page.getByRole("button", { name: "Save & render" }).click();
    expect(await asked).toContain("note edits aren't saved");
    await expect(page.locator(".editor-input")).toBeVisible();
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "true");
    expect(handle.saved.content).toBeNull();

    asked = answerNext(page, true);
    await page.getByRole("button", { name: "Save & render" }).click();
    await asked;
    await expect(page.locator(".editor-input")).toHaveCount(0);
    expect(handle.saved.content).toContain("<fret>4</fret>");
  });

  test("loading what is stored into the source editor asks first", async ({ page }) => {
    await openEditor(page);
    await editFirstNote(page);
    // The source save is refused: somebody else saved in between.
    await page.route("**/api/scores/1/transcription", (route) =>
      route.request().method() === "PUT"
        ? route.fulfill({ status: 409, json: { detail: { message: "changed elsewhere", source: "edited" } } })
        : route.fallback(),
    );
    await page.getByRole("button", { name: "Edit source", exact: true }).click();
    let asked = answerNext(page, true);
    await page.getByRole("button", { name: "Save & render" }).click();
    await asked;
    const conflict = page.locator(".editor-conflict");
    await expect(conflict).toBeVisible();

    asked = answerNext(page, false);
    await conflict.getByRole("button", { name: "Load what is stored" }).click();
    expect(await asked).toContain("note edits aren't saved");
    await expect(conflict).toBeVisible();
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "true");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "3");
  });

  test("Revert to extracted asks first, and names unsaved note edits when there are some", async ({ page }) => {
    await openEditor(page);
    await editFirstNote(page);
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "false");
    const revert = page.getByRole("button", { name: "Revert to extracted", exact: true });
    const deletes = [];
    page.on("request", (r) => {
      if (r.method() === "DELETE") deletes.push(r.url());
    });

    let asked = answerNext(page, false);
    await revert.click();
    const plain = await asked;
    expect(plain).toContain("Throw away the edited transcription");
    expect(plain).not.toContain("note edits");

    await fretInput(page).fill("5");
    await fretInput(page).blur();
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "true");
    asked = answerNext(page, false);
    await revert.click();
    expect(await asked).toContain("note edits aren't saved");
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "true");
    await expect(page.locator(".source-badge.edited")).toBeVisible();
    expect(deletes).toEqual([]);
  });
});

test.describe("leaving the page with unsaved edits", () => {
  test("going to another page asks, and declining stays on the score", async ({ page }) => {
    await openEditor(page);
    await editFirstNote(page);
    page.once("dialog", (d) => d.dismiss());
    await page.getByRole("link", { name: "Library", exact: true }).click();
    await expect(page).toHaveURL(/#\/score\/1\/play$/);
    await expect(wrap(page)).toHaveAttribute("data-editor-active", "true");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "3");

    page.once("dialog", (d) => d.accept());
    await page.getByRole("link", { name: "Library", exact: true }).click();
    await expect(page.locator(".staff-render")).toHaveCount(0);
  });

  // Read, Play and Proof stay on screen together; Practice replaces them.
  test("another view of the same score keeps the edits without asking, and Practice asks", async ({ page }) => {
    await openEditor(page);
    await editFirstNote(page);
    const asked = [];
    page.on("dialog", (d) => {
      asked.push(d.message());
      d.dismiss();
    });
    await folioTab(page, "proof").click();
    await expect(page).toHaveURL(/#\/score\/1\/proof$/);
    await expect(folioTab(page, "proof")).toHaveClass(/\bon\b/);
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "true");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "3");
    expect(asked).toEqual([]);

    await folioTab(page, "practice").click();
    await expect.poll(() => asked.length).toBe(1);
    await expect(page).toHaveURL(/#\/score\/1\/proof$/);
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "true");
  });

  // The metronome page, then the score: a history with a page of the app
  // behind the score, to see where Back leads after a declined move.
  async function openEditorAfterMetronome(page) {
    await stubEditorApi(page, EDITOR_MUSICXML);
    await page.goto("/#/metronome");
    await page.evaluate(() => (location.hash = "#/score/1/play"));
    await chooseLayout(page, { layout: null });
    await enterEditor(page);
    await editFirstNote(page);
  }

  test("declining Back stays on the score, and Back still leads where it did", async ({ page }) => {
    await openEditorAfterMetronome(page);
    page.once("dialog", (d) => d.dismiss());
    await page.goBack();
    await expect(page).toHaveURL(/#\/score\/1\/play$/);
    await expect(wrap(page)).toHaveAttribute("data-editor-active", "true");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "3");

    page.once("dialog", (d) => d.accept());
    await page.goBack();
    await expect(page).toHaveURL(/#\/metronome$/);
    await expect(page.locator(".staff-render")).toHaveCount(0);
  });

  test("declining a link leaves Back leading to the page before the score", async ({ page }) => {
    await openEditorAfterMetronome(page);
    page.once("dialog", (d) => d.dismiss());
    await page.getByRole("link", { name: "Library", exact: true }).click();
    await expect(page).toHaveURL(/#\/score\/1\/play$/);
    await expect(wrap(page)).toHaveAttribute("data-editor-active", "true");

    page.once("dialog", (d) => d.accept());
    await page.goBack();
    await expect(page).toHaveURL(/#\/metronome$/);
    await expect(page.locator(".staff-render")).toHaveCount(0);
  });

  async function editHere(page) {
    await chooseLayout(page, { layout: null });
    await enterEditor(page);
    await editFirstNote(page);
  }

  test("declining Forward goes back to the score, and Forward still leads on", async ({ page }) => {
    await stubEditorApi(page, EDITOR_MUSICXML);
    await page.goto("/#/score/1/play");
    await page.evaluate(() => (location.hash = "#/metronome"));
    await expect(page.locator(".staff-render")).toHaveCount(0);
    await page.goBack();
    await editHere(page);

    page.once("dialog", (d) => d.dismiss());
    await page.goForward();
    await expect(page).toHaveURL(/#\/score\/1\/play$/);
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "3");

    page.once("dialog", (d) => d.accept());
    await page.goForward();
    await expect(page).toHaveURL(/#\/metronome$/);
    await expect(page.locator(".staff-render")).toHaveCount(0);
  });

  // The score, the library, the score again, then back two: the same hash at
  // both ends, so only the history position tells the two score entries apart.
  test("after going back past a same-page visit, declining Forward stays on the right entry", async ({ page }) => {
    await stubEditorApi(page, EDITOR_MUSICXML);
    await page.goto("/#/score/1/play");
    await page.evaluate(() => (location.hash = "#/"));
    await expect(page.locator(".staff-render")).toHaveCount(0);
    await page.evaluate(() => (location.hash = "#/score/1/play"));
    await page.waitForSelector(".staff-render");
    await page.evaluate(() => history.go(-2));
    await expect.poll(() => page.evaluate(() => history.state?.fermataHistoryIndex)).toBe(0);
    await editHere(page);

    page.once("dialog", (d) => d.dismiss());
    await page.goForward();
    await expect(page).toHaveURL(/#\/score\/1\/play$/);
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "3");

    // From the first score entry, Forward leads to the library.
    page.once("dialog", (d) => d.accept());
    await page.goForward();
    await expect(page).toHaveURL(/#\/$/);
    await expect(page.locator(".staff-render")).toHaveCount(0);
  });

  test("declining a typed address stays on the score, and Back still leads where it did", async ({ page }) => {
    await openEditorAfterMetronome(page);
    page.once("dialog", (d) => d.dismiss());
    await page.goto("/#/settings", { waitUntil: "commit" });
    await expect(page).toHaveURL(/#\/score\/1\/play$/);
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "3");

    page.once("dialog", (d) => d.accept());
    await page.goBack();
    await expect(page).toHaveURL(/#\/metronome$/);
    await expect(page.locator(".staff-render")).toHaveCount(0);
  });

  test("closing the tab asks while edits are unsaved, and not otherwise", async ({ page }) => {
    await openEditor(page);
    await editFirstNote(page);
    const asked = page.waitForEvent("dialog");
    await page.close({ runBeforeUnload: true });
    const dialog = await asked;
    expect(dialog.type()).toBe("beforeunload");
    await dialog.dismiss();
    expect(page.isClosed()).toBe(false);

    await page.getByRole("button", { name: "Save", exact: true }).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "false");
    let askedAgain = false;
    page.on("dialog", (d) => {
      askedAgain = true;
      d.accept();
    });
    await page.close({ runBeforeUnload: true });
    await expect.poll(() => page.isClosed()).toBe(true);
    expect(askedAgain).toBe(false);
  });
});
