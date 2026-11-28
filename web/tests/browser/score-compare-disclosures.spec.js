// The disclosures panel on the score page (#155). Payloads are stubbed, as in
// score-compare-warnings.spec.js; server/tests cover the numbers themselves.
import { test, expect } from "@playwright/test";
import {
  CLEAN_CONFIDENCE,
  transcriptionResponse,
  stubScoreApi,
  zeroDisclosures,
} from "./fixtures/transcription-warnings.js";
import { openTab } from "./support/folio.js";
import { openNotes } from "./support/score.js";

// The staff's notes open, with the counts' summary line opened when there is one.
async function openStaff(page) {
  await openNotes(page);
  const summary = page.locator(".disclosures summary");
  if (await summary.count()) await summary.click();
}

test.describe("ScoreCompare structural disclosures", () => {
  test("a non-zero disclosure renders its label and value, with its bar list beside it", async ({
    page,
  }) => {
    await stubScoreApi(
      page,
      transcriptionResponse({
        warnings: [],
        confidence: CLEAN_CONFIDENCE,
        disclosures: {
          ...zeroDisclosures(),
          repeats_unread: 2,
          repeats_unread_bars: [12, 19],
        },
      }),
    );
    await page.goto("/#/score/1");
    await openStaff(page);

    const row = page.locator('[data-disclosure="repeats_unread"]');
    await expect(row).toBeVisible();
    await expect(row).toContainText("Repeat signs not read");
    await expect(row.locator(".disclosure-value")).toHaveText("2");
    await expect(row.locator(".disclosure-bars")).toHaveText("bars 12, 19");
    // Every other counter is a measured zero.
    await expect(page.locator(".disclosure-row")).toHaveCount(1);
  });

  test("multiple non-zero disclosures across different families each get their own row", async ({
    page,
  }) => {
    await stubScoreApi(
      page,
      transcriptionResponse({
        warnings: [],
        confidence: CLEAN_CONFIDENCE,
        disclosures: {
          ...zeroDisclosures(),
          endings_truncated: 1,
          endings_truncated_bars: [30],
          nav_marks_unresolved: 3,
          nav_marks_unresolved_bars: [4, 5, 6],
          coincident_unsplit_pairs: 2,
          staves_coincident_unsplit: 1,
          unison_digits_shared: 5,
          notes_no_stem: 7,
          staves_no_stem: 2,
        },
      }),
    );
    await page.goto("/#/score/1");
    await openStaff(page);

    await expect(page.locator('[data-disclosure="endings_truncated"] .disclosure-value')).toHaveText("1");
    await expect(page.locator('[data-disclosure="nav_marks_unresolved"] .disclosure-value')).toHaveText("3");
    await expect(page.locator('[data-disclosure="nav_marks_unresolved"] .disclosure-bars')).toHaveText(
      "bars 4, 5, 6",
    );
    await expect(page.locator('[data-disclosure="coincident_unsplit_pairs"] .disclosure-value')).toHaveText("2");
    await expect(page.locator('[data-disclosure="staves_coincident_unsplit"] .disclosure-value')).toHaveText("1");
    await expect(page.locator('[data-disclosure="unison_digits_shared"] .disclosure-value')).toHaveText("5");
    await expect(page.locator('[data-disclosure="notes_no_stem"] .disclosure-value')).toHaveText("7");
    await expect(page.locator('[data-disclosure="staves_no_stem"] .disclosure-value')).toHaveText("2");
    await expect(page.locator(".disclosure-row")).toHaveCount(7);
  });

  test("systems_unread's list reads as pages, not bars", async ({ page }) => {
    await stubScoreApi(
      page,
      transcriptionResponse({
        warnings: [],
        confidence: CLEAN_CONFIDENCE,
        disclosures: { ...zeroDisclosures(), systems_unread: 1, systems_unread_pages: [9] },
      }),
    );
    await page.goto("/#/score/1");
    await openStaff(page);
    await expect(page.locator('[data-disclosure="systems_unread"] .disclosure-bars')).toHaveText("page 9");
  });

  test("zero-valued counters are absent from the DOM entirely, not shown as a wall of zeros", async ({
    page,
  }) => {
    await stubScoreApi(
      page,
      transcriptionResponse({
        warnings: [],
        confidence: CLEAN_CONFIDENCE,
        disclosures: { ...zeroDisclosures(), repeats_unread: 4, repeats_unread_bars: [1] },
      }),
    );
    await page.goto("/#/score/1");
    await openStaff(page);

    await expect(page.locator('[data-disclosure="repeats_unread"]')).toBeVisible();
    await expect(page.locator(".disclosure-row")).toHaveCount(1);
    for (const key of [
      "endings_unread",
      "endings_truncated",
      "form_marks_unanchored",
      "nav_marks_unresolved",
      "nav_marks_unanchored",
      "dots_unassigned",
      "notes_no_stem",
    ]) {
      await expect(page.locator(`[data-disclosure="${key}"]`)).toHaveCount(0);
    }
  });

  test("a transcription where every disclosure is a real zero shows no disclosures panel at all", async ({
    page,
  }) => {
    await stubScoreApi(
      page,
      transcriptionResponse({
        warnings: [],
        confidence: CLEAN_CONFIDENCE,
        disclosures: zeroDisclosures(),
      }),
    );
    await page.goto("/#/score/1");
    await openStaff(page);
    await expect(page.locator(".disclosures")).toHaveCount(0);
  });

  test("a legacy counter that was never computed for this row renders 'not measured', never '0'", async ({
    page,
  }) => {
    // An older row: nav_marks_unresolved (#134) was never computed, so it is
    // null, not zero.
    const disclosures = { ...zeroDisclosures(), repeats_unread: 6, repeats_unread_bars: [2, 3] };
    delete disclosures.nav_marks_unresolved;
    delete disclosures.nav_marks_unresolved_bars;
    await stubScoreApi(
      page,
      transcriptionResponse({ warnings: [], confidence: CLEAN_CONFIDENCE, disclosures }),
    );
    await page.goto("/#/score/1");
    await openStaff(page);

    const navRow = page.locator('[data-disclosure="nav_marks_unresolved"]');
    await expect(navRow).toBeVisible();
    await expect(navRow.locator(".disclosure-value")).toHaveText("not measured");
    await expect(navRow.locator(".disclosure-value")).not.toHaveText("0");
    await expect(navRow.locator(".disclosure-bars")).toHaveCount(0);
    await expect(page.locator('[data-disclosure="repeats_unread"] .disclosure-value')).toHaveText("6");
    await expect(page.locator(".disclosure-row")).toHaveCount(2);
  });

  test("an edited row with no confidence at all (every counter null) shows no disclosures panel", async ({
    page,
  }) => {
    const extracted = transcriptionResponse({
      warnings: [],
      confidence: CLEAN_CONFIDENCE,
      disclosures: { ...zeroDisclosures(), repeats_unread: 3, repeats_unread_bars: [1] },
    });
    await stubScoreApi(page, extracted, { editRevert: true });
    await page.goto("/#/score/1");
    await openStaff(page);
    await expect(page.locator(".disclosures")).toBeVisible();
    await page.keyboard.press("Escape");

    await page.locator('button:has-text("Edit source")').click();
    await page.locator(".editor-input").fill("<score-partwise><!-- fixed it --></score-partwise>");
    await page.locator('button:has-text("Save & render")').click();
    await expect(page.locator(".editor-input")).toHaveCount(0);

    // A saved edit nulls every field; the panel goes away rather than listing
    // every counter as "not measured".
    await expect(page.locator(".disclosures")).toHaveCount(0);

    page.once("dialog", (dialog) => dialog.accept());
    await page.locator('button:has-text("Revert to extracted")').click();
    await openStaff(page);
    await expect(page.locator('[data-disclosure="repeats_unread"] .disclosure-value')).toHaveText("3");
  });

  test("endings_incomplete renders as a flag - present, never a bare count", async ({ page }) => {
    // A 0/1 fact, not a count, so no "1" is shown.
    await stubScoreApi(
      page,
      transcriptionResponse({
        warnings: [],
        confidence: CLEAN_CONFIDENCE,
        disclosures: { ...zeroDisclosures(), endings_incomplete: 1 },
      }),
    );
    await page.goto("/#/score/1");
    await openStaff(page);

    const row = page.locator('[data-disclosure="endings_incomplete"]');
    await expect(row).toBeVisible();
    await expect(row).toContainText("Ending numbers have gaps");
    await expect(row.locator(".disclosure-value")).toHaveCount(0);
    await expect(row).not.toContainText("1");
  });

  test("an unmeasured flag still says 'not measured', the same as any other unmeasured counter", async ({
    page,
  }) => {
    const disclosures = { ...zeroDisclosures(), repeats_unread: 4 };
    delete disclosures.endings_incomplete;
    await stubScoreApi(
      page,
      transcriptionResponse({ warnings: [], confidence: CLEAN_CONFIDENCE, disclosures }),
    );
    await page.goto("/#/score/1");
    await openStaff(page);

    const row = page.locator('[data-disclosure="endings_incomplete"]');
    await expect(row.locator(".disclosure-value")).toHaveText("not measured");
  });

  test("form_marks_unanchored's bar list is prefixed 'near bars' - a nearest-bar fallback, not the mark's real bar", async ({
    page,
  }) => {
    // An unanchored mark has no bar, so the list gives the nearest ones.
    await stubScoreApi(
      page,
      transcriptionResponse({
        warnings: [],
        confidence: CLEAN_CONFIDENCE,
        disclosures: {
          ...zeroDisclosures(),
          form_marks_unanchored: 2,
          form_marks_unanchored_bars: [8, 14],
        },
      }),
    );
    await page.goto("/#/score/1");
    await openStaff(page);

    const row = page.locator('[data-disclosure="form_marks_unanchored"]');
    await expect(row).toContainText("Repeat, ending or barline marks not tied to a bar");
    await expect(row.locator(".disclosure-bars")).toHaveText("near bars 8, 14");
  });

  test("the counts wait behind a summary line and keep list semantics under list-style:none", async ({
    page,
  }) => {
    await stubScoreApi(
      page,
      transcriptionResponse({
        warnings: [],
        confidence: CLEAN_CONFIDENCE,
        disclosures: { ...zeroDisclosures(), repeats_unread: 2 },
      }),
    );
    await page.goto("/#/score/1");
    await openStaff(page);

    await expect(page.locator("details.disclosures")).toHaveAttribute("open", "");
    await expect(page.locator(".disclosures summary.disclosures-title")).toHaveText(
      "What the transcription couldn't place (1)",
    );
    // list-style:none drops list semantics in Safari/VoiceOver; role="list" restores them.
    await expect(page.locator(".disclosures ul")).toHaveAttribute("role", "list");
  });

  test("a spacing-derived staff reaches the reader as its own row, with the bars it produced", async ({
    page,
  }) => {
    // #117. Durations inferred from notehead spacing are only as good as the
    // engraver's spacing, which a justified system's isn't.
    await stubScoreApi(
      page,
      transcriptionResponse({
        warnings: [],
        confidence: CLEAN_CONFIDENCE,
        disclosures: {
          ...zeroDisclosures(),
          staves_spacing_rhythm: 2,
          spacing_bars: [3, 4, 5],
          staves_degraded_rhythm: 1,
          degraded_bars: [9],
        },
      }),
    );
    await page.goto("/#/score/1");
    await openStaff(page);

    const spacing = page.locator('[data-disclosure="staves_spacing_rhythm"]');
    await expect(spacing).toBeVisible();
    await expect(spacing).toContainText(
      "Staves whose rhythm came from note spacing, not from the printed notes",
    );
    await expect(spacing.locator(".disclosure-value")).toHaveText("2");
    await expect(spacing.locator(".disclosure-bars")).toHaveText("bars 3, 4, 5");

    const degraded = page.locator('[data-disclosure="staves_degraded_rhythm"]');
    await expect(degraded).toContainText(
      "Staves with something on them left unread",
    );
    await expect(degraded.locator(".disclosure-bars")).toHaveText("bar 9");
  });

  test("a printed meter refused over an unrecognised digit glyph gets a row of its own", async ({
    page,
  }) => {
    // #129. No bar list: the refused meter's bars were barred by another meter.
    await stubScoreApi(
      page,
      transcriptionResponse({
        warnings: [],
        confidence: CLEAN_CONFIDENCE,
        disclosures: { ...zeroDisclosures(), meter_digits_unreadable: 1 },
      }),
    );
    await page.goto("/#/score/1");
    await openStaff(page);

    const row = page.locator('[data-disclosure="meter_digits_unreadable"]');
    await expect(row).toContainText(
      "Time signatures with a digit that couldn't be read",
    );
    await expect(row.locator(".disclosure-value")).toHaveText("1");
    await expect(row.locator(".disclosure-bars")).toHaveCount(0);
    await expect(page.locator(".disclosure-row")).toHaveCount(1);
  });

  test("a tie the engraving draws and this transcription could not write gets a row, with the bars it happened in", async ({
    page,
  }) => {
    // #81. An unpaired tie end leaves the bar adding up but strikes the note
    // twice, so only this row says so.
    await stubScoreApi(
      page,
      transcriptionResponse({
        warnings: [],
        confidence: CLEAN_CONFIDENCE,
        disclosures: {
          ...zeroDisclosures(),
          tie_ends_unpaired: 4,
          tie_ends_unpaired_bars: [19, 22, 24, 28],
        },
      }),
    );
    await page.goto("/#/score/1");
    await openStaff(page);

    const row = page.locator('[data-disclosure="tie_ends_unpaired"]');
    await expect(row).toBeVisible();
    await expect(row).toContainText("Ties with only one end found");
    await expect(row.locator(".disclosure-value")).toHaveText("4");
    await expect(row.locator(".disclosure-bars")).toHaveText("bars 19, 22, 24, 28");
  });

  test("a transcription that wrote every tie it found shows no tie row at all", async ({
    page,
  }) => {
    // A measured zero is hidden.
    await stubScoreApi(
      page,
      transcriptionResponse({
        warnings: [],
        confidence: CLEAN_CONFIDENCE,
        disclosures: { ...zeroDisclosures(), repeats_unread: 1, repeats_unread_bars: [3] },
      }),
    );
    await page.goto("/#/score/1");
    await openStaff(page);
    await expect(page.locator(".disclosures")).toBeVisible();
    await expect(page.locator('[data-disclosure="tie_ends_unpaired"]')).toHaveCount(0);
  });

  test("the five Rule 8 bar counters each get their own row, with a bar list only where the API keeps one", async ({
    page,
  }) => {
    // #294. bars_overfull and bars_short have no *_bars list on the API; the
    // other three do.
    await stubScoreApi(
      page,
      transcriptionResponse({
        warnings: [],
        confidence: CLEAN_CONFIDENCE,
        disclosures: {
          ...zeroDisclosures(),
          bars_overfull: 3,
          bars_short: 2,
          bars_padded: 1,
          padded_bars: [5],
          bars_unread: 4,
          unread_bars: [7, 8, 9, 10],
          bars_anacrusis: 1,
          anacrusis_bars: [1],
        },
      }),
    );
    await page.goto("/#/score/1");
    await openStaff(page);

    const overfull = page.locator('[data-disclosure="bars_overfull"]');
    await expect(overfull).toContainText("Bars with more beats than the time signature allows");
    await expect(overfull.locator(".disclosure-value")).toHaveText("3");
    await expect(overfull.locator(".disclosure-bars")).toHaveCount(0);

    const short = page.locator('[data-disclosure="bars_short"]');
    await expect(short).toContainText("Bars with fewer beats than the time signature requires");
    await expect(short.locator(".disclosure-value")).toHaveText("2");
    await expect(short.locator(".disclosure-bars")).toHaveCount(0);

    const padded = page.locator('[data-disclosure="bars_padded"]');
    await expect(padded).toContainText("Bars padded to length");
    await expect(padded.locator(".disclosure-value")).toHaveText("1");
    await expect(padded.locator(".disclosure-bars")).toHaveText("bar 5");

    const unread = page.locator('[data-disclosure="bars_unread"]');
    await expect(unread).toContainText("Bars that couldn't be read");
    await expect(unread.locator(".disclosure-value")).toHaveText("4");
    await expect(unread.locator(".disclosure-bars")).toHaveText("bars 7, 8, 9, 10");

    const anacrusis = page.locator('[data-disclosure="bars_anacrusis"]');
    await expect(anacrusis).toContainText("Short first bars counted as a pickup");
    await expect(anacrusis.locator(".disclosure-value")).toHaveText("1");
    await expect(anacrusis.locator(".disclosure-bars")).toHaveText("bar 1");

    await expect(page.locator(".disclosure-row")).toHaveCount(5);
  });

  test("a zero Rule 8 bar counter follows the same hidden-row convention as any other counter", async ({
    page,
  }) => {
    await stubScoreApi(
      page,
      transcriptionResponse({
        warnings: [],
        confidence: CLEAN_CONFIDENCE,
        disclosures: { ...zeroDisclosures(), repeats_unread: 1, repeats_unread_bars: [2] },
      }),
    );
    await page.goto("/#/score/1");
    await openStaff(page);

    for (const key of ["bars_overfull", "bars_short", "bars_padded", "bars_unread", "bars_anacrusis"]) {
      await expect(page.locator(`[data-disclosure="${key}"]`)).toHaveCount(0);
    }
    await expect(page.locator(".disclosure-row")).toHaveCount(1);
  });

  test("gig mode drops the disclosures panel along with the rest of the review chrome", async ({
    page,
  }) => {
    await stubScoreApi(
      page,
      transcriptionResponse({
        warnings: [],
        confidence: CLEAN_CONFIDENCE,
        disclosures: { ...zeroDisclosures(), repeats_unread: 2, repeats_unread_bars: [1, 2] },
      }),
    );
    await page.goto("/#/score/1");
    await page.waitForSelector(".staff-render");
    await openTab(page, "play");
    await page.getByRole("button", { name: "Perform", exact: true }).click();
    await expect(page.locator(".disclosures")).toHaveCount(0);
  });
});
