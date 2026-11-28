// The transcription warnings summary, with `/api/scores/1*` stubbed: what the
// page does with a payload.
import { test, expect } from "@playwright/test";
import {
  ASSUMED_PROVENANCE,
  INCOMPLETE_TUNING_PROVENANCE,
  READ_PROVENANCE,
  SCORE,
  NINE_WARNINGS,
  NINE_WARNINGS_EXPECTED_SUMMARY,
  CAPPED_CONFIDENCE,
  CLEAN_CONFIDENCE,
  TWO_VOICE_WARNINGS,
  TWO_VOICE_CONFIDENCE,
  STANDING_LIMITS_ONLY_WARNINGS,
  transcriptionResponse,
  stubScoreApi,
  editedTranscriptionResponse,
} from "./fixtures/transcription-warnings.js";
import { openTab } from "./support/folio.js";
import { openNotes } from "./support/score.js";

test.describe("ScoreCompare warnings summary", () => {
  test("states the bar count and capped confidence over the full list in the notes, and keeps the staff in view", async ({
    page,
  }) => {
    const consoleErrors = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });

    await stubScoreApi(
      page,
      transcriptionResponse({
        warnings: NINE_WARNINGS,
        confidence: CAPPED_CONFIDENCE,
        bars: { defective: 3, measured: 50, overfull: 3, short: 0 },
      }),
    );
    await page.goto("/#/score/1");
    await openNotes(page);

    await expect(page.locator(".warn-text")).toHaveText(NINE_WARNINGS_EXPECTED_SUMMARY);
    await expect(page.locator(".warnings-detail")).toBeVisible();

    // Readable without hovering: touch devices have no tooltip.
    await expect(page.locator(".warnings-detail")).toContainText(
      "treat those specific notes as low confidence",
    );

    // The summary keeps the staff above the fold.
    const staffBox = await page.locator(".staff-render").boundingBox();
    expect(staffBox.y).toBeLessThan(page.viewportSize().height);

    expect(consoleErrors).toEqual([]);
  });

  test("says nothing about bars when bars_defective/bars_measured are absent, even though the warning prose describes a bar wrong in both directions", async ({
    page,
  }) => {
    // Summing the two sentences (7 + 6) would claim 13 of 12 bars.
    await stubScoreApi(
      page,
      transcriptionResponse({ warnings: TWO_VOICE_WARNINGS, confidence: TWO_VOICE_CONFIDENCE }),
    );
    await page.goto("/#/score/1");
    await openNotes(page);

    const summary = await page.locator(".warn-text").innerText();
    expect(summary).not.toMatch(/\d+ of \d+ bars? don't add up/);
    expect(summary).toBe("rhythm confidence low overall · 2 more");

    const detail = await page.locator(".warnings-detail").innerText();
    expect(detail).toContain("7 of 12");
    expect(detail).toContain("6 of 12");
  });

  test("prefers the structured bars_defective/bars_measured over the warning prose when both are present", async ({
    page,
  }) => {
    // The prose ("2 of 999") disagrees, so a pass means the fields were read.
    await stubScoreApi(
      page,
      transcriptionResponse({
        warnings: ["2 of 999 bar(s) hold more than their time signature allows."],
        confidence: CAPPED_CONFIDENCE,
        bars: { defective: 7, measured: 40 },
      }),
    );
    await page.goto("/#/score/1");
    await openNotes(page);
    await expect(page.locator(".warn-text")).toContainText("7 of 40 bars don't add up");
  });

  test("saving a hand edit clears the stale bar figures and warnings instead of preserving them, and reverting restores the real ones", async ({
    page,
  }) => {
    const extracted = transcriptionResponse({
      warnings: NINE_WARNINGS,
      confidence: CAPPED_CONFIDENCE,
      bars: { defective: 3, measured: 50, overfull: 3, short: 0 },
    });
    await stubScoreApi(page, extracted, { editRevert: true });
    await page.goto("/#/score/1");
    await openNotes(page);
    await expect(page.locator(".warn-text")).toHaveText(NINE_WARNINGS_EXPECTED_SUMMARY);
    await page.keyboard.press("Escape");

    await page.locator('button:has-text("Edit source")').click();
    await page.locator(".editor-input").fill("<score-partwise><!-- fixed the bars --></score-partwise>");
    await page.locator('button:has-text("Save & render")').click();
    await expect(page.locator(".editor-input")).toHaveCount(0);

    // Not the pre-edit "3 of 50": the save response nulls every figure.
    await expect(page.locator(".warnings")).toHaveCount(0);
    await expect(page.locator(".standing-footnote")).toHaveCount(0);
    await expect(page.locator(".source-badge.edited")).toBeVisible();

    page.once("dialog", (dialog) => dialog.accept());
    await page.locator('button:has-text("Revert to extracted")').click();
    await openNotes(page);
    await expect(page.locator(".warn-text")).toHaveText(NINE_WARNINGS_EXPECTED_SUMMARY);
  });

  test("still surfaces warnings nested under confidence.warnings, the shape GET /transcription can return", async ({
    page,
  }) => {
    await stubScoreApi(
      page,
      transcriptionResponse({
        warnings: NINE_WARNINGS,
        confidence: CAPPED_CONFIDENCE,
        bars: { defective: 3, measured: 50, overfull: 3, short: 0 },
        nestWarningsOnly: true, // no top-level `warnings` key
      }),
    );
    await page.goto("/#/score/1");
    await openNotes(page);
    await expect(page.locator(".warnings")).toBeVisible();
    await expect(page.locator(".warn-text")).toHaveText(NINE_WARNINGS_EXPECTED_SUMMARY);
  });

  test("renders nothing intrusive when there are no warnings", async ({ page }) => {
    await stubScoreApi(
      page,
      transcriptionResponse({ warnings: [], confidence: CLEAN_CONFIDENCE }),
    );
    await page.goto("/#/score/1");
    await page.waitForSelector(".staff-render");
    await expect(page.locator(".warnings")).toHaveCount(0);
    await expect(page.locator(".standing-footnote")).toHaveCount(0);
  });

  test("shows a quiet footnote, not the warnings box, when only standing limitations apply", async ({
    page,
  }) => {
    await stubScoreApi(
      page,
      transcriptionResponse({ warnings: STANDING_LIMITS_ONLY_WARNINGS, confidence: CLEAN_CONFIDENCE }),
    );
    await page.goto("/#/score/1");
    await openNotes(page);
    await expect(page.locator(".warnings")).toHaveCount(0);
    await expect(page.locator(".standing-footnote")).toHaveText(
      "Standing limits: tuplets aren't detected; a tie across a system break isn't matched.",
    );
  });

  test("gig mode drops the warnings block entirely and the score fills the view", async ({
    page,
  }) => {
    await stubScoreApi(
      page,
      transcriptionResponse({
        warnings: NINE_WARNINGS,
        confidence: CAPPED_CONFIDENCE,
        bars: { defective: 3, measured: 50, overfull: 3, short: 0 },
      }),
    );
    await page.goto("/#/score/1");
    await page.waitForSelector(".staff-render");
    // Open the Play tab first, so gig mode shows the staff.
    await openTab(page, "play");
    await page.getByRole("button", { name: "Perform", exact: true }).click();

    await expect(page.locator(".warnings")).toHaveCount(0);
    await expect(page.locator(".standing-footnote")).toHaveCount(0);

    const viewport = page.viewportSize();
    const scoreBox = await page.locator(".staff-render").boundingBox();
    expect(scoreBox.height / viewport.height).toBeGreaterThan(0.95);
  });

  test("gig mode shows a small mark, with the specific fact in its title, only when something is actually unverified", async ({
    page,
  }) => {
    await stubScoreApi(
      page,
      transcriptionResponse({
        warnings: NINE_WARNINGS,
        confidence: CAPPED_CONFIDENCE,
        bars: { defective: 3, measured: 50, overfull: 3, short: 0 },
      }),
    );
    await page.goto("/#/score/1");
    await page.waitForSelector(".staff-render");
    await openTab(page, "play");
    await page.getByRole("button", { name: "Perform", exact: true }).click();

    const mark = page.locator(".gig-mark");
    await expect(mark).toHaveCount(1);
    await expect(mark).toHaveAttribute(
      "title",
      "3 of 50 bars don't add up · rhythm confidence: medium",
    );
  });

  test("gig mode shows no mark on a clean score", async ({ page }) => {
    await stubScoreApi(
      page,
      transcriptionResponse({ warnings: [], confidence: CLEAN_CONFIDENCE }),
    );
    await page.goto("/#/score/1");
    await page.waitForSelector(".staff-render");
    await openTab(page, "play");
    await page.getByRole("button", { name: "Perform", exact: true }).click();
    await expect(page.locator(".gig-mark")).toHaveCount(0);
  });

  test("gig mode shows no mark when only standing limitations apply", async ({ page }) => {
    await stubScoreApi(
      page,
      transcriptionResponse({ warnings: STANDING_LIMITS_ONLY_WARNINGS, confidence: CLEAN_CONFIDENCE }),
    );
    await page.goto("/#/score/1");
    await page.waitForSelector(".staff-render");
    await openTab(page, "play");
    await page.getByRole("button", { name: "Perform", exact: true }).click();
    await expect(page.locator(".gig-mark")).toHaveCount(0);
  });

  // What was read, and what was assumed (#103).

  test("a meter nobody read says so beside the staff, first and naming the value it qualifies", async ({
    page,
  }) => {
    await stubScoreApi(
      page,
      transcriptionResponse({
        warnings: [],
        confidence: CLEAN_CONFIDENCE,
        provenance: ASSUMED_PROVENANCE,
      }),
    );
    await page.goto("/#/score/1");
    await openNotes(page);

    const assumed = page.locator(".provenance .prov-assumed");
    await expect(assumed).toBeVisible();
    await expect(assumed).toContainText("Assumed, not read from the page");
    await expect(assumed).toContainText("4/4");
    await expect(assumed).toContainText("no key signature");
    // Visible text, not a title: a tablet on a music stand has no pointer.
    await expect(assumed).not.toHaveAttribute("title", /.+/);
    const order = await page
      .locator(".provenance .prov-line > span")
      .evaluateAll((els) => els.map((el) => el.className));
    expect(order[0], JSON.stringify(order)).toBe("prov-assumed");
    // Inside .provenance, which matched above, so a missing block can't pass this.
    await expect(page.locator(".provenance .prov-read")).toHaveCount(0);
    // Nothing about an assumed standard tuning: it's most of the library, so
    // the mark would stop meaning anything. The staff shows the tuning.
    await expect(page.locator(".provenance .prov-tuning")).toHaveCount(0);
    await expect(page.locator(".provenance")).not.toContainText("tuning");
    // The provenance line isn't a warning.
    await expect(page.locator(".warnings")).toHaveCount(0);
  });

  test("a meter that WAS read says that instead, so the assumed wording means something", async ({
    page,
  }) => {
    await stubScoreApi(
      page,
      transcriptionResponse({
        warnings: [],
        confidence: CLEAN_CONFIDENCE,
        provenance: READ_PROVENANCE,
      }),
    );
    await page.goto("/#/score/1");
    await openNotes(page);

    const read = page.locator(".provenance .prov-read");
    await expect(read).toBeVisible();
    await expect(read).toContainText("Read from the page");
    await expect(read).toContainText("6/8");
    await expect(read).toContainText("2 sharps");
    await expect(page.locator(".provenance .prov-assumed")).toHaveCount(0);
  });

  test("a recognised tuning name is reported as a name, never as a tuning that was read", async ({
    page,
  }) => {
    // The extractor recognises the words "Drop D", not the strings' pitches.
    await stubScoreApi(
      page,
      transcriptionResponse({
        warnings: [],
        confidence: CLEAN_CONFIDENCE,
        provenance: READ_PROVENANCE,
      }),
    );
    await page.goto("/#/score/1");
    await openNotes(page);

    const tuning = page.locator(".provenance .prov-tuning");
    await expect(tuning).toBeVisible();
    await expect(tuning).toContainText("the page names Drop D");
    await expect(tuning).toContainText("Nothing else about the tuning was read");
    // Not in the read clause, which matched on this fixture in the test above.
    await expect(page.locator(".provenance .prov-read")).not.toContainText("Drop D");
    // A recognised name is a partial reading, not an assumption.
    await expect(tuning.locator(".mark")).toHaveCount(0);
  });

  test("a printed tuning instruction the extractor discards is stated, because the tuning is then not what sounds", async ({
    page,
  }) => {
    // A half-step-down or capo instruction makes the recorded tuning wrong.
    await stubScoreApi(
      page,
      transcriptionResponse({
        warnings: [],
        confidence: CLEAN_CONFIDENCE,
        provenance: INCOMPLETE_TUNING_PROVENANCE,
      }),
    );
    await page.goto("/#/score/1");
    await openNotes(page);

    const tuning = page.locator(".provenance .prov-tuning");
    await expect(tuning).toBeVisible();
    await expect(tuning).toContainText("the page names Drop D");
    await expect(tuning).toContainText("capo 2");
    await expect(tuning).toContainText("which Fermata does not read");
    await expect(tuning).toContainText("the pitches sounded are not the pitches printed");
    await expect(tuning.locator(".mark")).toHaveCount(1);
    await expect(page.locator(".provenance .prov-read")).toContainText("6/8");
  });

  test("a transcription that records no provenance claims neither - it says nothing rather than something safe-sounding", async ({
    page,
  }) => {
    // A hand-edited or older row has measured nothing.
    await stubScoreApi(
      page,
      transcriptionResponse({ warnings: NINE_WARNINGS, confidence: CAPPED_CONFIDENCE }),
    );
    await page.goto("/#/score/1");
    await openNotes(page);
    // The warnings render, so the pane itself is there.
    await expect(page.locator(".warnings-summary")).toBeVisible();
    await expect(page.locator(".provenance")).toHaveCount(0);
  });

  test("gig mode keeps a mark for an assumed meter and for a tuning instruction nobody read", async ({
    page,
  }) => {
    // Gig mode drops the warnings but keeps one small mark for these.
    await stubScoreApi(
      page,
      transcriptionResponse({
        warnings: [],
        confidence: CLEAN_CONFIDENCE,
        provenance: { ...ASSUMED_PROVENANCE, tuning_label: "Drop D", tuning_unread: ["capo 2"] },
      }),
    );
    await page.goto("/#/score/1");
    await page.waitForSelector(".staff-render");
    await openTab(page, "play");
    await page.getByRole("button", { name: "Perform", exact: true }).click();

    const mark = page.locator(".gig-mark");
    await expect(mark).toHaveCount(1);
    await expect(mark).toHaveAttribute(
      "title",
      "assumed: 4/4, no key signature \u00b7 tuning instruction not read",
    );
  });

  test("gig mode shows no mark for a tuning that is merely assumed standard", async ({ page }) => {
    // Most of the library is assumed standard. The test above proves the selector
    // matches, on a fixture differing only in the tuning.
    await stubScoreApi(
      page,
      transcriptionResponse({
        warnings: [],
        confidence: CLEAN_CONFIDENCE,
        provenance: {
          ...ASSUMED_PROVENANCE,
          time_signature_source: "glyph-decoded",
          key_signature_source: "glyph-decoded",
        },
      }),
    );
    await page.goto("/#/score/1");
    await page.waitForSelector(".staff-render");
    await openTab(page, "play");
    await page.getByRole("button", { name: "Perform", exact: true }).click();
    await expect(page.locator(".gig-mark")).toHaveCount(0);
  });

  test("the #/demo route still renders with no console errors", async ({ page }) => {
    const consoleErrors = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(String(err)));
    await page.goto("/#/demo");
    await page.waitForTimeout(2000);
    expect(consoleErrors).toEqual([]);
  });
});
