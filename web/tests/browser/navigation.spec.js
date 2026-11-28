// Playback follows D.C., D.S., To Coda and Fine. data-playback-bars comes from
// api.tickCache.masterBars, built with the sounding midi; orders are written out.
import { expect, test } from "@playwright/test";
import {
  stubNavigationAnnotationScore,
  stubNavigationBackwardsCodaScore,
  stubNavigationContainerScore,
  stubNavigationEchoAndAnnotationScore,
  stubNavigationLateSegnoScore,
  stubNavigationMidbarMarkScore,
  stubNavigationMixedBackwardScore,
  stubNavigationMixedForwardScore,
  stubNavigationRepeatScore,
  stubNavigationTwoVoiceMarkScore,
  stubNavigationScore,
  stubNavigationTimewiseScore,
  stubNavigationUnresolvedScore,
  stubNavigationUnstrungTabScore,
  stubNavigationTabOnlyInvalidStringScore,
  UNRECOGNISED_FINE,
} from "./fixtures/navigation-score.js";
import { tabWithheldMessage, UNRENDERABLE_MESSAGE } from "../../src/lib/score-render.js";
import { openScore, playButton, scoreHost as host } from "./support/score.js";

// Published only once a render has finished.
async function playbackBars(page) {
  return await host(page).getAttribute("data-playback-bars");
}

test.describe("navigation marks reach playback", () => {
  test("the committed navigation transcription plays the form it carries", async ({ page }) => {
    await stubNavigationScore(page);
    await openScore(page, 11);
    // segno@1, To Coda@2, D.S. al Coda@4, coda@6, Fine@7, D.C. al Fine@8.
    await expect
      .poll(() => playbackBars(page), { timeout: 30_000 })
      .toBe("1 2 3 4 1 2 6 7 8 1 2 3 4 5 6 7");
  });

  test("the directions played are the ones the document names", async ({ page }) => {
    await stubNavigationScore(page);
    await openScore(page, 11);
    // The importer builds a plain D.S. and D.C.; "al Coda" and "al Fine" are
    // read by this layer off the words beside each `<sound>`.
    await expect(host(page)).toHaveAttribute(
      "data-score-jumps",
      "1:TargetSegno 2:JumpDaCoda 4:JumpDalSegnoAlCoda 6:TargetCoda 7:TargetFine 8:JumpDaCapoAlFine",
    );
    await expect(host(page)).toHaveAttribute("data-score-jumps-skipped", "0");
  });

  test("a D.S. composes with the repeat structure it jumps across", async ({ page }) => {
    await stubNavigationRepeatScore(page);
    await openScore(page, 12);
    // Bars 1-3 repeat; alphaTab plays a repeat after a jump as its final pass,
    // the usual convention, so it isn't taken after the D.S.
    await expect
      .poll(() => playbackBars(page), { timeout: 30_000 })
      .toBe("1 2 3 1 2 3 4 5 6 1 2 3 4 7 8");
  });

  test("a jump naming a target the score does not draw is declined, and still printed", async ({ page }) => {
    const consoleErrors = [];
    page.on("console", (m) => {
      if (m.type() === "error") consoleErrors.push(m.text());
    });
    page.on("pageerror", (e) => consoleErrors.push(String(e)));
    await stubNavigationUnresolvedScore(page);
    await openScore(page, 13);
    // Bar 3's D.S. carries no <sound>; bar 5's D.C. al Fine is declined, as
    // the score has no Fine.
    await expect.poll(() => playbackBars(page), { timeout: 30_000 }).toBe("1 2 3 4 5 6");
    await expect(host(page)).toHaveAttribute("data-score-jumps", "");
    await expect(host(page)).toHaveAttribute("data-score-jumps-skipped", "1");
    // The importer printed no words for the D.C. because its direction would
    // draw them; with the direction declined, the words are put back.
    const drawn = await page.evaluate(() =>
      [...document.querySelectorAll(".at-host svg text")].map((t) => t.textContent),
    );
    expect(drawn.filter((t) => t === "D.C. al Fine")).toHaveLength(1);
    expect(consoleErrors).toEqual([]);
  });

  test("an instruction the renderer draws itself is not also printed a bar late", async ({ page }) => {
    await stubNavigationRepeatScore(page);
    await openScore(page, 12);
    // The renderer draws the To Coda and the D.S. al Coda at the end of the
    // bars they belong to; no copy of the words is drawn a bar late.
    const drawn = await page.evaluate(() =>
      [...document.querySelectorAll(".at-host svg text")].map((t) => t.textContent),
    );
    expect(drawn.filter((t) => t === "To Coda")).toHaveLength(1);
    expect(drawn.filter((t) => t === "D.S. al Coda")).toHaveLength(1);
    // A plain D.S. draws "D.S.", so one "D.S. al Coda" is also the proof that
    // the drawn instruction carries this layer's reading.
    await expect(host(page)).toHaveAttribute(
      "data-score-jumps",
      "1:TargetSegno 4:JumpDaCoda 6:JumpDalSegnoAlCoda 7:TargetCoda",
    );
  });

  test("a coda before the To Coda that names it is declined, not jumped back to", async ({ page }) => {
    await stubNavigationBackwardsCodaScore(page);
    await openScore(page, 14);
    // The To Coda is declined. The D.S. al Coda is kept - its own target is
    // behind it - and with no To Coda to stop at, its pass plays on to the end.
    await expect.poll(() => playbackBars(page), { timeout: 30_000 }).toBe("1 2 3 4 5 6 1 2 3 4 5 6");
    await expect(host(page)).toHaveAttribute(
      "data-score-jumps",
      "1:TargetSegno 2:TargetCoda 6:JumpDalSegnoAlCoda",
    );
    await expect(host(page)).toHaveAttribute("data-score-jumps-skipped", "1");
  });

  test("a segno after the D.S. that names it is declined, not jumped forward to", async ({ page }) => {
    await stubNavigationLateSegnoScore(page);
    await openScore(page, 15);
    // alphaTab's target search falls forward when it finds nothing behind, so
    // as imported this would jump forward and play `1 2 5 6`.
    await expect.poll(() => playbackBars(page), { timeout: 30_000 }).toBe("1 2 3 4 5 6");
    await expect(host(page)).toHaveAttribute("data-score-jumps", "5:TargetSegno");
    await expect(host(page)).toHaveAttribute("data-score-jumps-skipped", "1");
  });

  // Both documents below mix a nested D.S. al Coda with a measure-level To
  // Coda that has no words beside it.
  test("a measure-level To Coda with its coda ahead of it still plays the form", async ({ page }) => {
    await stubNavigationMixedForwardScore(page);
    await openScore(page, 19);
    await expect.poll(() => playbackBars(page), { timeout: 30_000 }).toBe("1 2 3 4 5 6 1 2 3 4 7 8");
    await expect(host(page)).toHaveAttribute(
      "data-score-jumps",
      "1:TargetSegno 4:JumpDaCoda 6:JumpDalSegnoAlCoda 7:TargetCoda",
    );
  });

  test("a measure-level To Coda is held to the same coda as a nested one", async ({ page }) => {
    await stubNavigationMixedBackwardScore(page);
    await openScore(page, 20);
    // As with the nested backwards coda: the To Coda goes, the D.S. al Coda
    // plays on to the end.
    await expect.poll(() => playbackBars(page), { timeout: 30_000 }).toBe("1 2 3 4 5 6 1 2 3 4 5 6 7 8");
    await expect(host(page)).toHaveAttribute(
      "data-score-jumps",
      "1:TargetSegno 2:TargetCoda 6:JumpDalSegnoAlCoda",
    );
    await expect(host(page)).toHaveAttribute("data-score-jumps-skipped", "1");
  });

  test("an instruction written part-way through its bar is drawn once", async ({ page }) => {
    await stubNavigationMidbarMarkScore(page);
    await openScore(page, 21);
    // Words not taken as the Fine's label become text on the next beat the
    // importer creates: here inside the mark's own bar.
    const drawn = await page.evaluate(() =>
      [...document.querySelectorAll(".at-host svg text")].map((t) => t.textContent),
    );
    expect(drawn.filter((t) => t === UNRECOGNISED_FINE)).toHaveLength(0);
    expect(drawn.filter((t) => t === "Fine")).toHaveLength(1);
    await expect(host(page)).toHaveAttribute("data-score-jumps", "2:TargetFine");
  });

  test("an instruction written before a backup is drawn once", async ({ page }) => {
    await stubNavigationTwoVoiceMarkScore(page);
    await openScore(page, 22);
    // Here the next beat the importer creates is the first beat of the bar's
    // second voice, so the echo's slot is counted off the document.
    const drawn = await page.evaluate(() =>
      [...document.querySelectorAll(".at-host svg text")].map((t) => t.textContent),
    );
    expect(drawn.filter((t) => t === UNRECOGNISED_FINE)).toHaveLength(0);
    expect(drawn.filter((t) => t === "Fine")).toHaveLength(1);
    await expect(host(page)).toHaveAttribute("data-score-jumps", "2:TargetFine");
  });

  test("a words-only annotation sharing a mark's text survives the echo being cleared", async ({ page }) => {
    await stubNavigationEchoAndAnnotationScore(page);
    await openScore(page, 25);
    // The mark's echo on bar 3's first beat goes; the separate words-only
    // annotation part-way through bar 3 stays.
    const drawn = await page.evaluate(() =>
      [...document.querySelectorAll(".at-host svg text")].map((t) => t.textContent),
    );
    expect(drawn.filter((t) => t === UNRECOGNISED_FINE)).toHaveLength(1);
    expect(drawn.filter((t) => t === "Fine")).toHaveLength(1);
    await expect(host(page)).toHaveAttribute("data-score-jumps", "2:TargetFine");
  });

  test("an annotation is not taken for the echo of a label that was never printed", async ({ page }) => {
    await stubNavigationAnnotationScore(page);
    await openScore(page, 16);
    // The mark's "Fine" is its own Fine's label, so no echo was printed; the
    // same words part-way through bar 3 are an annotation and stay.
    const drawn = await page.evaluate(() =>
      [...document.querySelectorAll(".at-host svg text")].map((t) => t.textContent),
    );
    expect(drawn.filter((t) => t === "Fine")).toHaveLength(2);
    await expect(host(page)).toHaveAttribute("data-score-jumps", "2:TargetFine");
  });

  test("a compressed .mxl container's jumps are read, not silently skipped", async ({ page }) => {
    await stubNavigationContainerScore(page);
    await openScore(page, 17);
    // The plain-XML fixture inside a real ZIP with its manifest: this layer
    // has to open the container to read the words that make the D.S. "al Coda".
    await expect
      .poll(() => playbackBars(page), { timeout: 30_000 })
      .toBe("1 2 3 4 1 2 6 7 8 1 2 3 4 5 6 7");
    expect(await host(page).getAttribute("data-score-jumps-unread")).toBeNull();
  });

  test("a document whose marks were not read says so", async ({ page }) => {
    await stubNavigationTimewiseScore(page);
    await openScore(page, 18);
    // A timewise measure position isn't a master bar index, so this layer
    // doesn't index it and the importer's plain reading stands.
    await expect(host(page)).toHaveAttribute("data-score-jumps-unread", "not-musicxml");
    await expect(host(page)).toHaveAttribute("data-score-jumps", "1:TargetSegno 4:JumpDalSegno");
    await expect.poll(() => playbackBars(page), { timeout: 30_000 }).toBe("1 2 3 4 1 2 3 4");
  });

  test("stepping the cursor by bar follows the played order across a jump", async ({ page }) => {
    await stubNavigationScore(page);
    await openScore(page, 11);
    await expect.poll(() => playbackBars(page), { timeout: 30_000 }).toBe("1 2 3 4 1 2 6 7 8 1 2 3 4 5 6 7");

    // No click first: a click moves alphaTab's playhead (the key handler is on
    // the window). data-cursor-bar is the notated bar (0-based), -tick playback.
    const bars = [];
    const ticks = [];
    for (let i = 0; i < 5; i++) {
      bars.push(await host(page).getAttribute("data-cursor-bar"));
      ticks.push(Number(await host(page).getAttribute("data-cursor-tick")));
      if (i < 4) await page.keyboard.press("ArrowDown");
    }
    expect(bars).toEqual(["0", "1", "2", "3", "0"]);
    // Strictly increasing, including the step back to bar 1.
    for (let i = 1; i < ticks.length; i++) {
      expect(ticks[i]).toBeGreaterThan(ticks[i - 1]);
    }
  });

  test("the player actually sounds the jump, not just the schedule", async ({ page }) => {
    // Recorded by a MutationObserver, not polled: a bar lasts two seconds and
    // a poll's escalating interval can step over one.
    await page.addInitScript(() => {
      window.__playingBars = [];
      new MutationObserver((records) => {
        for (const r of records) {
          const value = r.target.getAttribute("data-playing-bar");
          if (value != null && value !== window.__playingBars[window.__playingBars.length - 1]) {
            window.__playingBars.push(value);
          }
        }
        // `document`, not documentElement: an init script runs before the
        // root element exists.
      }).observe(document, {
        subtree: true,
        attributes: true,
        attributeFilter: ["data-playing-bar"],
      });
    });
    await stubNavigationScore(page);
    await openScore(page, 11);
    await playButton(page).click();
    // 1-4, back to the segno, out at the To Coda into the coda. data-playing-bar
    // comes from the player's own position reports.
    await expect
      .poll(async () => (await page.evaluate(() => window.__playingBars)).slice(0, 7).join(" "), {
        timeout: 90_000,
      })
      .toBe("1 2 3 4 1 2 6");
  });
});

/** Console errors and page exceptions: alphaTab logs paint exceptions, so a
 * page that draws almost nothing can still look ready. */
function watchForErrors(page) {
  const consoleErrors = [];
  const pageErrors = [];
  page.on("console", (m) => {
    if (m.type() === "error") consoleErrors.push(m.text());
  });
  page.on("pageerror", (e) => pageErrors.push(String(e)));
  return { consoleErrors, pageErrors };
}

async function drawnGlyphCount(page) {
  return await page.evaluate(() => document.querySelectorAll(".at-host svg text").length);
}

/** `data-score-profiles` as a list; [] when it is "" (nothing drawable). */
async function dataScoreProfiles(page) {
  const raw = await host(page).getAttribute("data-score-profiles");
  return raw ? raw.split(",") : [];
}

/** How many staves disqualifyUnstrungTabStaves() withheld, or null for none. */
async function dataScoreTabWithheld(page) {
  return await host(page).getAttribute("data-score-tab-withheld");
}

/** The empty-state notice's text, or null when there is none. */
async function noticeText(page) {
  const notice = page.locator(".notice");
  return (await notice.count()) ? await notice.textContent() : null;
}

test.describe("a TAB staff without a fretted position does not crash the renderer", () => {
  test("the real navigation.pdf transcription renders clean, with tab glyphs drawn", async ({
    page,
  }) => {
    // Every TAB-staff note in the committed transcription carries <string>
    // and <fret>.
    const errors = watchForErrors(page);
    await stubNavigationScore(page);
    await openScore(page, 11);
    await page.waitForTimeout(1000);
    expect(errors.consoleErrors).toEqual([]);
    expect(errors.pageErrors).toEqual([]);
    // A broken render draws about 12 glyphs; this fixture draws no SVG <path>,
    // so the glyph count is what tells a broken render apart.
    expect(await drawnGlyphCount(page)).toBeGreaterThan(40);
    expect(await dataScoreTabWithheld(page)).toBeNull();
  });

  test("a staff whose tab notes are not all fretted degrades instead of crashing", async ({
    page,
  }) => {
    // navigation.pdf's engraving source: a notation staff over a tab staff
    // whose notes carry no <string>/<fret>, which an uploaded file may have.
    const errors = watchForErrors(page);
    await stubNavigationUnstrungTabScore(page);
    await openScore(page, 23);
    await page.waitForTimeout(1000);
    expect(errors.consoleErrors).toEqual([]);
    expect(errors.pageErrors).toEqual([]);
    // The notation staff still draws in full.
    expect(await drawnGlyphCount(page)).toBeGreaterThan(40);
    // Tab dropped from the offered profiles, notation kept.
    const profiles = await dataScoreProfiles(page);
    expect(profiles).not.toContain("tab");
    expect(profiles).toContain("score");
    expect(await dataScoreTabWithheld(page)).toBe("1");
    // Notation is left to draw, so there is no notice.
    expect(await noticeText(page)).toBeNull();
  });

  test("a TAB-only score with one out-of-range string degrades and discloses why, not the generic empty-score notice", async ({
    page,
  }) => {
    // String 7 on the only, six-line staff leaves no profile. Not openScore(),
    // whose waits need a visible view: data-score-profiles turning "" syncs.
    const errors = watchForErrors(page);
    await stubNavigationTabOnlyInvalidStringScore(page);
    await page.goto("/#/score/24");
    await expect(host(page)).toHaveAttribute("data-score-profiles", "", { timeout: 30_000 });
    await page.waitForTimeout(500);
    expect(errors.consoleErrors).toEqual([]);
    expect(errors.pageErrors).toEqual([]);
    expect(await dataScoreTabWithheld(page)).toBe("1");
    expect(await dataScoreProfiles(page)).toEqual([]);
    const text = await noticeText(page);
    expect(text).toBe(tabWithheldMessage(1));
    expect(text).not.toBe(UNRENDERABLE_MESSAGE);
  });
});
