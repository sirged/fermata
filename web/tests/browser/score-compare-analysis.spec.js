// The score page's sentence for a score with no tab to extract (#294), built
// from TranscriptionAnalysisOut.
import { test, expect } from "@playwright/test";
import { stubScoreApi } from "./fixtures/transcription-warnings.js";

test.describe("ScoreCompare transcription-analysis sentence", () => {
  test("a non-extractable pdf shows one sentence built from the reason and the staff counts", async ({
    page,
  }) => {
    await stubScoreApi(page, null, {
      analysis: {
        extractable: false,
        reason:
          "no 6-line tab staff groups found - pages are vector but appear to be standard-notation only (fingering numbers are not fret numbers)",
        vector: true,
        tab_staff_count: 0,
        standard_staff_count: 2,
        page_count: 3,
      },
    });
    await page.goto("/#/score/1");

    await expect(page.locator(".empty-state h3")).toHaveText("No tab to extract");
    const text = await page.locator(".empty-state p").first().innerText();
    expect(text).toContain(
      "No 6-line tab staff groups found - pages are vector but appear to be standard-notation only (fingering numbers are not fret numbers)",
    );
    expect(text).toContain("2 standard staves");
    expect(text).toContain("vector PDF");
    await expect(page.locator('button:has-text("Transcribe this PDF")')).toHaveCount(0);
  });

  test("a raster scan (page_count > 0, vector: false) shows only the reason - staff counts are never appended, because tabextract/pipeline.py's raster branch never calls _detect_staves", async ({
    page,
  }) => {
    // A raster score returns before staves are counted, so the 0 is a placeholder.
    await stubScoreApi(page, null, {
      analysis: {
        extractable: false,
        reason: "the pages are scanned images, not vector engraving - pdf is a raster scan, and only vector-engraved scores can be read",
        vector: false,
        tab_staff_count: 0,
        standard_staff_count: 0,
        page_count: 3,
      },
    });
    await page.goto("/#/score/1");

    // The analysis loads after the page's "No staff transcription yet" fallback.
    await expect(page.locator(".empty-state h3")).toHaveText("No tab to extract");
    const text = await page.locator(".empty-state p").first().innerText();
    expect(text).toBe("The pages are scanned images, not vector engraving - pdf is a raster scan, and only vector-engraved scores can be read");
    expect(text).not.toContain("standard staff");
    expect(text).not.toContain("standard staves");
    expect(text).not.toContain("PDF");
  });

  test("a vector pdf with no tab staff shows the reason plus the measured standard-staff count", async ({
    page,
  }) => {
    // vector: true means the staff counts were measured.
    await stubScoreApi(page, null, {
      analysis: {
        extractable: false,
        reason:
          "no 6-line tab staff groups found - pages are vector but appear to be standard-notation only (fingering numbers are not fret numbers)",
        vector: true,
        tab_staff_count: 0,
        standard_staff_count: 2,
        page_count: 3,
      },
    });
    await page.goto("/#/score/1");

    await expect(page.locator(".empty-state h3")).toHaveText("No tab to extract");
    const text = await page.locator(".empty-state p").first().innerText();
    expect(text).toContain("2 standard staves");
    expect(text).toContain("vector PDF");
  });

  test("a corrupt pdf that was never analysed shows the reason alone, with no unmeasured staff/vector clause", async ({
    page,
  }) => {
    // page_count: 0 means the file never opened, so the other fields are placeholders.
    await stubScoreApi(page, null, {
      analysis: {
        extractable: false,
        reason: "could not open pdf: corrupt xref table",
        vector: false,
        tab_staff_count: 0,
        standard_staff_count: 0,
        page_count: 0,
      },
    });
    await page.goto("/#/score/1");

    // innerText() doesn't retry, so wait for the analysis to replace the fallback.
    await expect(page.locator(".empty-state h3")).toHaveText("No tab to extract");
    const text = await page.locator(".empty-state p").first().innerText();
    expect(text).toBe("Could not open pdf: corrupt xref table");
    expect(text).not.toContain("standard staff");
    expect(text).not.toContain("standard staves");
    expect(text).not.toContain("PDF");
    expect(text).not.toContain("(");
  });

  test("a score that is extractable, or one whose analysis has not loaded, still offers the transcribe button instead", async ({
    page,
  }) => {
    await stubScoreApi(page, null, {
      analysis: { extractable: true, reason: null, vector: true, tab_staff_count: 2, standard_staff_count: 0, page_count: 2 },
    });
    await page.goto("/#/score/1");

    await expect(page.locator(".empty-state h3")).toHaveText("No staff transcription yet");
    await expect(page.locator('button:has-text("Transcribe this PDF")')).toBeVisible();
  });
});
