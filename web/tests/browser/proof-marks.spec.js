// Bars to check, marked on the staff, from defective_bars.pdf: of eight 4/4 bars
// 1, 3, 5, 7 run over and 2, 6 under. A mark's bar is read via data-cursor-bar.
import fs from "node:fs";

import { expect, test } from "@playwright/test";

import { stubEditorApi } from "./fixtures/editor-score.js";
import { engravedFixture } from "./support/files.js";
import { SCAN_DEADLINE_MS, emptyTheLibrary, refuseUnlessThrowaway, scores, uploadScore } from "./support/library.js";
import { playButton, staffHost, staffWrap } from "./support/score.js";
import { dispatchPointers } from "./support/pointers.js";

const SCORE_NAME = "proof-marks-fixture.pdf";
const OWN_PATH = `Uploads/${SCORE_NAME}`;
const PDF = fs.readFileSync(engravedFixture("defective_bars.pdf"));
const TO_CHECK = ["1", "2", "3", "5", "6", "7"];

const marks = (page) => page.locator(".proof-mark");
const mark = (page, bar) => page.locator(`.proof-mark[data-proof-bar="${bar}"]`);
const done = (page, bar) => page.locator(`.proof-done[data-proof-bar="${bar}"]`);
const popover = (page) => page.locator(".proof-popover");
const toggle = (page) => page.getByRole("button", { name: "Show bars to check", exact: true });
const progress = (page) => page.locator(".proof-progress");
const notice = (page) => page.locator(".proof-notice");

const markedBars = (page) =>
  page.evaluate(() => [...document.querySelectorAll(".proof-mark")].map((m) => m.dataset.proofBar));

async function sleep(ms) {
  await new Promise((resolve) => setTimeout(resolve, ms));
}

/** Uploads and waits until transcribed with no pass left to start: a scan's
 * bulk pass landing mid-test would change the transcription under the page. */
async function uploadTranscribed(request) {
  const score = await uploadScore(request, SCORE_NAME, PDF, { mimeType: "application/pdf" });
  const deadline = Date.now() + SCAN_DEADLINE_MS;
  for (;;) {
    const scan = await (await request.get("/api/scan/status")).json();
    if (!scan.scanning && scan.transcribe_batch_started !== null) break;
    if (Date.now() > deadline) throw new Error("the scan never decided about a bulk pass");
    await sleep(100);
  }
  for (;;) {
    const batch = await (await request.get("/api/transcribe/batch/status")).json();
    if (!batch.running) break;
    if (Date.now() > deadline) throw new Error("the bulk transcription pass never finished");
    await sleep(100);
  }
  const existing = await request.get(`/api/scores/${score.id}/transcription`);
  if (existing.status() === 404) {
    const made = await request.post(`/api/scores/${score.id}/transcribe`, { data: {} });
    expect(made.ok(), await made.text()).toBe(true);
  }
  const proof = await (await request.get(`/api/scores/${score.id}/proof`)).json();
  expect(proof.bars.filter((b) => b.status === "to_check").map((b) => String(b.bar))).toEqual(TO_CHECK);
  return score;
}

/** Opens the score on its staff alone (or beside the PDF, which the proof desk
 * covers unless it is chosen) and waits for it to draw. */
async function openStaff(page, id, layout = "staff") {
  await page.addInitScript((l) => {
    localStorage.setItem("fermata.layout", l);
    localStorage.setItem("fermata.proofView", "page");
  }, layout);
  await page.goto(`/#/score/${id}`);
  await expect(staffHost(page)).toHaveAttribute("data-score-render-ok", "true", { timeout: 30_000 });
  await expect(playButton(page)).toBeEnabled({ timeout: 30_000 });
}

async function serverStatus(request, id, bar) {
  const proof = await (await request.get(`/api/scores/${id}/proof`)).json();
  return proof.bars.find((b) => b.bar === bar)?.status;
}

/** Each mark's measures under it, from note-head points, not the bar boxes marks
 * use. Needs the editor on and the harness requested before load. */
function measuresUnderMarks(page) {
  return page.evaluate((band) => {
    const editor = window.__scoreEditor;
    const doc = window.__scoreEditorHarness;
    const out = {};
    for (const m of document.querySelectorAll(".proof-mark")) {
      const r = m.getBoundingClientRect();
      const measures = new Set();
      for (let o = 0; o < editor.noteCount(); o++) {
        const p = editor.headPoint(o);
        if (p && p.x > r.left && p.x < r.right && p.y > r.bottom && p.y < r.bottom + band) {
          measures.add(String(doc.noteAt(o).measure));
        }
      }
      out[m.dataset.proofBar] = [...measures].sort();
    }
    return out;
  }, NOTE_BAND);
}

// How far under a mark its bar's notes are looked for: the top staff of its
// system, well short of the system below.
const NOTE_BAND = 110;
const EVERY_MARK_OVER_ITS_BAR = Object.fromEntries(TO_CHECK.map((bar) => [bar, [bar]]));

test.describe("bars to check, marked on the staff", () => {
  test.use({ viewport: { width: 1280, height: 900 } });

  test.beforeEach(async ({ request }) => {
    await refuseUnlessThrowaway(request, { allowed: (s) => s.path === OWN_PATH });
    await emptyTheLibrary(request);
  });

  test.afterEach(async ({ request }) => {
    await emptyTheLibrary(request);
    expect(await scores(request)).toEqual([]);
  });

  test("marks every bar to check, and the toggle hides them", async ({ page, request }) => {
    const score = await uploadTranscribed(request);
    await openStaff(page, score.id);

    await expect(marks(page)).toHaveCount(TO_CHECK.length);
    expect(await markedBars(page)).toEqual(TO_CHECK);
    await expect(progress(page)).toHaveText("0 of 6 bars checked");
    await expect(toggle(page)).toHaveAttribute("aria-pressed", "true");
    // Over the staff, one line of marks per system: bars 1 to 6 on the first
    // at this width, 7 on the second.
    const tops = new Set();
    const paper = await staffHost(page).boundingBox();
    for (const bar of TO_CHECK) {
      const box = await mark(page, bar).boundingBox();
      expect(box.x).toBeGreaterThanOrEqual(paper.x);
      expect(box.x + box.width).toBeLessThanOrEqual(paper.x + paper.width);
      tops.add(Math.round(box.y));
    }
    expect(tops.size).toBe(2);

    // Off: no mark, no progress - and still off after a reload.
    await toggle(page).click();
    await expect(toggle(page)).toHaveAttribute("aria-pressed", "false");
    await expect(marks(page)).toHaveCount(0);
    await expect(progress(page)).toHaveCount(0);
    await page.reload();
    await expect(staffHost(page)).toHaveAttribute("data-score-render-ok", "true", { timeout: 30_000 });
    await expect(toggle(page)).toHaveAttribute("aria-pressed", "false");
    await expect(page.locator(".proof-layer")).toHaveCount(0);

    await toggle(page).click();
    await expect(marks(page)).toHaveCount(TO_CHECK.length);
    await expect(progress(page)).toHaveText("0 of 6 bars checked");
  });

  test("answering a bar settles its mark and moves the progress", async ({ page, request }) => {
    const score = await uploadTranscribed(request);
    await openStaff(page, score.id);
    await expect(marks(page)).toHaveCount(TO_CHECK.length);

    await mark(page, 2).click();
    await expect(popover(page)).toBeVisible();
    await expect(page.locator(".proof-question")).toHaveText("Bar 2 reads as 3 of 4 beats. Does it match the page?");
    // The bar as printed, cut from the PDF page.
    const crop = page.locator(".proof-crop");
    await expect(crop).toBeVisible({ timeout: 15_000 });
    await expect.poll(() => crop.evaluate((img) => img.naturalWidth)).toBeGreaterThan(50);
    // Inverted as the PDF reader shows its pages, which by default it does.
    await expect(crop).toHaveClass(/\binverted\b/);
    // Bar 6 reads the same, so the two can be answered together.
    await expect(page.getByRole("button", { name: "Apply to all 2 like this", exact: true })).toBeVisible();

    await page.getByRole("button", { name: "Looks right", exact: true }).click();
    await expect(popover(page)).toHaveCount(0);
    await expect(mark(page, 2)).toHaveCount(0);
    await expect(done(page, 2)).toHaveAttribute("data-proof-status", "confirmed");
    await expect(marks(page)).toHaveCount(TO_CHECK.length - 1);
    await expect(progress(page)).toHaveText("1 of 6 bars checked");
    await expect.poll(() => serverStatus(request, score.id, 2)).toBe("confirmed");

    // A bar with two issues asks about both at once.
    await mark(page, 3).click();
    await expect(page.locator(".proof-question")).toHaveText("Bar 3 has 2 things to check. Does it match the page?");
    await expect(page.locator(".proof-items li")).toHaveText([
      "Voice 2 reads as 5 of 4 beats.",
      "Voice 1 reads as 3 of 4 beats, padded with 1 beat of silence.",
    ]);
    // Its issues are not all one kind, so no group answer can settle it.
    await expect(page.getByRole("button", { name: /^Apply to all/ })).toHaveCount(0);

    // Moved to the trash somewhere else, the score answers no more - and the
    // page says that, not that the transcription changed.
    const trashed = await request.delete(`/api/scores/${score.id}`);
    expect(trashed.ok(), await trashed.text()).toBe(true);
    await page.getByRole("button", { name: "Looks right", exact: true }).click();
    await expect(notice(page)).toHaveText("This score was moved to the trash, so that answer wasn't saved.");
    await expect(mark(page, 3)).toHaveCount(1);
  });

  test("a group answer says how many bars it skipped", async ({ page, request }) => {
    const score = await uploadTranscribed(request);
    await openStaff(page, score.id);
    await expect(marks(page)).toHaveCount(TO_CHECK.length);

    // Bars 3 and 7 share bar 1's issue but have another too, so the group
    // answer settles 1 and 5 only, and says so before it is given.
    await mark(page, 1).click();
    await expect(page.locator(".proof-question")).toHaveText("Bar 1 reads as 5 of 4 beats. Does it match the page?");
    await expect(page.locator(".proof-group-left")).toHaveText(
      "2 others like this have something else to check too, so they stay marked.",
    );
    await page.getByRole("button", { name: "Apply to all 2 like this", exact: true }).click();
    await expect(notice(page)).toHaveText("Marked 2 bars as right. Skipped 2 that have something else to check.");
    expect(await markedBars(page)).toEqual(["2", "3", "6", "7"]);
    await expect(done(page, 1)).toHaveAttribute("data-proof-status", "confirmed");
    await expect(done(page, 5)).toHaveAttribute("data-proof-status", "confirmed");
    await expect(progress(page)).toHaveText("2 of 6 bars checked");
    await expect.poll(() => serverStatus(request, score.id, 5)).toBe("confirmed");
    expect(await serverStatus(request, score.id, 3)).toBe("to_check");
  });

  test("an answer the server refuses as stale is not lost silently", async ({ page, request }) => {
    const score = await uploadTranscribed(request);
    await openStaff(page, score.id);
    await expect(marks(page)).toHaveCount(TO_CHECK.length);
    await expect(page.locator(".source-badge").first()).toHaveText("From the PDF");

    // Somewhere else, the transcription is saved again after this page read
    // its bars: an edit, here with the same notes.
    const stored = await (await request.get(`/api/scores/${score.id}/transcription`)).json();
    const saved = await request.put(`/api/scores/${score.id}/transcription`, { data: { content: stored.content } });
    expect(saved.ok(), await saved.text()).toBe(true);
    // And the page's next read of the bars is slow, so the stale state it
    // holds lasts long enough to answer on, if the page lets it be.
    await page.route(`**/api/scores/${score.id}/proof`, async (route) => {
      if (route.request().method() === "GET") await new Promise((resolve) => setTimeout(resolve, 1500));
      await route.continue();
    });

    await mark(page, 2).click();
    await page.getByRole("button", { name: "Looks right", exact: true }).click();
    await expect(notice(page)).toHaveText(
      "This transcription changed since its bars were loaded, so that answer wasn't saved. The marks show it as it is now.",
    );
    // The popover is put away once the bars have been read again, not
    // before: an answer given straight after is made on the new state.
    await expect(popover(page)).toHaveCount(0);
    const answered = page.waitForResponse(
      (r) => r.url().endsWith(`/api/scores/${score.id}/proof`) && r.request().method() === "PATCH",
    );
    await mark(page, 2).click();
    await page.getByRole("button", { name: "Looks right", exact: true }).click();
    expect((await answered).status()).toBe(200);

    // Refreshed: the staff is the edit now, and the answer is recorded.
    await expect(page.locator(".source-badge").first()).toHaveText("Edited");
    await expect(done(page, 2)).toHaveAttribute("data-proof-status", "confirmed");
    await expect(progress(page)).toHaveText("1 of 6 bars checked");
    await expect(notice(page)).toHaveText("");
  });

  test("marks follow their bars through a redraw and a resize", async ({ page, request }) => {
    const score = await uploadTranscribed(request);
    await page.addInitScript(() => (window.__fermataEditorHarness = true));
    await openStaff(page, score.id);
    await expect(marks(page)).toHaveCount(TO_CHECK.length);
    const before = await mark(page, 7).boundingBox();

    // The note editor draws the notation staff over the tablature: a redraw
    // that moves every bar down the page.
    await page.getByRole("button", { name: "Edit notes", exact: true }).click();
    await expect(staffWrap(page)).toHaveAttribute("data-editor-active", "true");
    await expect.poll(async () => (await mark(page, 7).boundingBox())?.y).toBeGreaterThan(before.y);
    await expect.poll(() => measuresUnderMarks(page)).toEqual(EVERY_MARK_OVER_ITS_BAR);

    // A tablet width lays the bars out two to a line.
    const wide = await mark(page, 6).boundingBox();
    await page.setViewportSize({ width: 760, height: 900 });
    await expect(staffHost(page)).toHaveAttribute("data-score-bars-per-row", "2");
    await expect.poll(async () => (await mark(page, 6).boundingBox())?.y).not.toBe(wide.y);
    expect(await markedBars(page)).toEqual(TO_CHECK);
    await expect.poll(() => measuresUnderMarks(page)).toEqual(EVERY_MARK_OVER_ITS_BAR);

    // Back out of the editor, the marks answer clicks again.
    await page.getByRole("button", { name: "Done editing", exact: true }).click();
    await expect(staffWrap(page)).toHaveAttribute("data-editor-active", "false");
    await expect(mark(page, 6)).toBeEnabled();
    await mark(page, 6).click();
    await expect(page.locator(".proof-question")).toHaveText("Bar 6 reads as 3 of 4 beats. Does it match the page?");
  });

  test("the marks and the popover work from the keyboard", async ({ page, request }) => {
    const score = await uploadTranscribed(request);
    // Beside the PDF, whose reader turns pages on Space and the arrows: keys
    // pressed on a mark or in the popover must stay theirs.
    await openStaff(page, score.id, "side");
    await expect(marks(page)).toHaveCount(TO_CHECK.length);

    // One mark in the tab order; the arrows move along the rest.
    await expect(page.locator('.proof-mark[tabindex="0"]')).toHaveCount(1);
    await mark(page, 1).focus();
    await page.keyboard.press("ArrowRight");
    await expect(mark(page, 2)).toBeFocused();
    await expect(mark(page, 2)).toHaveAttribute("tabindex", "0");
    await page.keyboard.press("End");
    await expect(mark(page, 7)).toBeFocused();
    await page.keyboard.press("Home");
    await expect(mark(page, 1)).toBeFocused();
    await page.keyboard.press("ArrowRight");

    // Enter opens it with the first answer focused; Escape closes it and
    // gives focus back to the mark.
    await page.keyboard.press("Enter");
    await expect(popover(page)).toBeVisible();
    await expect(page.getByRole("button", { name: "Looks right", exact: true })).toBeFocused();
    await page.keyboard.press("Escape");
    await expect(popover(page)).toHaveCount(0);
    await expect(mark(page, 2)).toBeFocused();

    // Space opens it too, and plays nothing.
    await page.keyboard.press(" ");
    await expect(popover(page)).toBeVisible();
    await expect(playButton(page)).toHaveText(/Play/);

    // Tab goes round the popover's own buttons, not off to the page behind it.
    await page.keyboard.press("Shift+Tab");
    await expect(page.getByRole("button", { name: "Apply to all 2 like this", exact: true })).toBeFocused();
    await page.keyboard.press("Tab");
    await expect(page.getByRole("button", { name: "Looks right", exact: true })).toBeFocused();

    // Skip moves on to the next bar to check, answering nothing.
    await page.keyboard.press("Tab");
    await expect(page.getByRole("button", { name: "Skip", exact: true })).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(popover(page)).toHaveCount(0);
    await expect(mark(page, 3)).toBeFocused();
    await expect(progress(page)).toHaveText("0 of 6 bars checked");

    // Looks right from the keyboard answers, and moves on too.
    await page.keyboard.press("Enter");
    await expect(page.getByRole("button", { name: "Looks right", exact: true })).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(done(page, 3)).toHaveAttribute("data-proof-status", "confirmed");
    await expect(mark(page, 5)).toBeFocused();
    await expect(progress(page)).toHaveText("1 of 6 bars checked");
    await expect(playButton(page)).toHaveText(/Play/);
  });

  test("Fix opens the note editor on the bar", async ({ page, request }) => {
    const score = await uploadTranscribed(request);
    await openStaff(page, score.id);
    await expect(marks(page)).toHaveCount(TO_CHECK.length);

    await mark(page, 6).click();
    await page.getByRole("button", { name: "Fix", exact: true }).click();
    await expect(popover(page)).toHaveCount(0);
    await expect(staffWrap(page)).toHaveAttribute("data-editor-active", "true");
    await expect(staffWrap(page)).toHaveAttribute("data-editor-bar-index", "5");
    // The marks stay in sight while editing, and let clicks through to the
    // notes under them.
    await expect(mark(page, 6)).toBeDisabled();

    // A bar added in the editor puts every bar after it one along, so until
    // the drawing has the proof's number of bars again no mark is drawn.
    await page.getByRole("button", { name: "+ Bar", exact: true }).click();
    await expect(page.locator(".proof-layer")).toHaveAttribute("data-proof-aligned", "false");
    await expect(marks(page)).toHaveCount(0);
    await page.getByRole("button", { name: "Undo", exact: true }).click();
    await expect(page.locator(".proof-layer")).toHaveAttribute("data-proof-aligned", "true");
    await expect(marks(page)).toHaveCount(TO_CHECK.length);
  });
});

// A stubbed score of `bars` measures of quarter notes, so a bar far down the
// page can be asked about.
function longScore(bars) {
  const tuning = ["E2", "A2", "D3", "G3", "B3", "E4"]
    .map((p, i) => `<staff-tuning line="${i + 1}"><tuning-step>${p[0]}</tuning-step><tuning-octave>${p[1]}</tuning-octave></staff-tuning>`)
    .join("");
  const attributes =
    "<attributes><divisions>480</divisions><key><fifths>0</fifths></key>" +
    "<time><beats>4</beats><beat-type>4</beat-type></time><clef><sign>TAB</sign><line>5</line></clef>" +
    `<staff-details><staff-lines>6</staff-lines>${tuning}</staff-details></attributes>`;
  const pitches = [
    ["E", 0, 0],
    ["F", 1, 2],
    ["G", 0, 3],
    ["A", 0, 5],
  ];
  const measures = [];
  for (let m = 1; m <= bars; m++) {
    const notes = pitches
      .map(
        ([step, alter, fret], k) =>
          `<note id="n${m}-1-${k}-0"><pitch><step>${step}</step>${alter ? `<alter>${alter}</alter>` : ""}` +
          "<octave>4</octave></pitch><duration>480</duration><voice>1</voice><type>quarter</type>" +
          `<notations><technical><string>1</string><fret>${fret}</fret></technical></notations></note>`,
      )
      .join("");
    measures.push(`<measure number="${m}">${m === 1 ? attributes : ""}${notes}</measure>`);
  }
  return (
    '<?xml version="1.0" encoding="UTF-8"?>\n<score-partwise version="4.0"><part-list>' +
    '<score-part id="P1"><part-name>Guitar</part-name></score-part></part-list>' +
    `<part id="P1">${measures.join("")}</part></score-partwise>`
  );
}

function longProof(bars, toCheck) {
  const issue = (bar) => ({
    bar,
    measure_index: bar - 1,
    kind: "rhythm_from_spacing",
    pattern_key: "rhythm_from_spacing",
  });
  return {
    score_id: 1,
    source: "extracted",
    transcription_updated_at: "2026-01-01 00:00:00.000",
    issues_recorded: true,
    bars_readable: true,
    bars_total: bars,
    bars_with_issues: toCheck.length,
    counts: { unchecked: bars - toCheck.length, to_check: toCheck.length, fixed: 0, confirmed: 0, checked: 0 },
    bars: Array.from({ length: bars }, (_, i) => {
      const bar = i + 1;
      const open = toCheck.includes(bar);
      return {
        bar,
        measure_index: i,
        status: open ? "to_check" : "unchecked",
        origin: open ? "extraction" : null,
        reviewed_by: null,
        note: null,
        updated_at: null,
        extracted_bar: bar,
        adds_up: true,
        region: null,
        issues: open ? [issue(bar)] : [],
      };
    }),
    groups: [
      {
        pattern_key: "rhythm_from_spacing",
        kind: "rhythm_from_spacing",
        issues: toCheck.length,
        bars: toCheck,
        open_bars: toCheck,
        answerable_bars: toCheck,
        example: issue(toCheck[0]),
      },
    ],
  };
}

test.describe("bars to check on a long score", () => {
  test.use({ viewport: { width: 1280, height: 900 } });

  test("Fix on a bar far down the score opens the editor with that bar in view", async ({ page }) => {
    const BARS = 400;
    await stubEditorApi(page, longScore(BARS));
    await page.route("**/api/scores/1/proof", (route) => route.fulfill({ json: longProof(BARS, [381]) }));
    await openStaff(page, 1);
    await expect(mark(page, 381)).toHaveCount(1);

    await mark(page, 381).click();
    await page.getByRole("button", { name: "Fix", exact: true }).click();
    await expect(staffWrap(page)).toHaveAttribute("data-editor-bar-index", "380");
    // Once the staff stops moving (the renderer scrolls to its own cursor at
    // bar 1 after the editor draws), the selected note is on screen.
    const placement = () =>
      page.evaluate(() => {
        const head = document.querySelector(".staff-render .note-selection.anchor");
        const pane = document.querySelector(".staff-render .score-scroll");
        if (!head || !pane) return { scrollTop: null, where: "nothing selected" };
        const h = head.getBoundingClientRect();
        const p = pane.getBoundingClientRect();
        const where =
          h.top >= p.top && h.bottom <= p.bottom
            ? "in view"
            : `out of view: the note at ${Math.round(h.top)}, the pane ${Math.round(p.top)} to ${Math.round(p.bottom)}`;
        return { scrollTop: pane.scrollTop, where };
      });
    await expect
      .poll(
        async () => {
          const first = await placement();
          await new Promise((resolve) => setTimeout(resolve, 400));
          const then = await placement();
          return first.scrollTop === then.scrollTop ? then.where : "still scrolling";
        },
        { timeout: 15_000 },
      )
      .toBe("in view");
  });
});

// A tap on a mark while a loop is armed asks its question without ending the loop.
test.describe("bars to check under a finger", () => {
  test.use({ hasTouch: true, viewport: { width: 1024, height: 768 } });

  // Long enough past the 500 ms a long press takes, on a loaded runner too.
  const HOLD = 700;
  const scroller = (page) => page.locator(".score-scroll");
  const onScore = (page, steps) => dispatchPointers(page, steps, { inside: ".score-scroll" });
  async function centre(locator) {
    const b = await locator.boundingBox();
    return { x: b.x + b.width / 2, y: b.y + b.height / 2 };
  }

  test("a tap on a mark while a loop is armed asks its question and keeps the loop armed", async ({ page }) => {
    await stubEditorApi(page, longScore(8));
    await page.route("**/api/scores/1/proof", (route) => route.fulfill({ json: longProof(8, [2, 5]) }));
    await openStaff(page, 1);
    await expect(marks(page)).toHaveCount(2);

    // A long press on bar 1's tablature arms a loop.
    await expect(staffHost(page)).toHaveAttribute("data-cursor-bar", "0");
    const bar = await page.locator(".at-cursor-bar").boundingBox();
    await onScore(page, [
      { type: "down", x: bar.x + 0.4 * bar.width, y: bar.y + 0.7 * bar.height },
      { type: "up", wait: HOLD },
    ]);
    await expect(scroller(page)).toHaveAttribute("data-loop-arming", "true");

    const five = await centre(mark(page, 5));
    await page.touchscreen.tap(five.x, five.y);
    await expect(popover(page)).toHaveAttribute("data-proof-open-bar", "5");
    await expect(scroller(page)).toHaveAttribute("data-loop-arming", "true");
    await expect(staffHost(page)).not.toHaveAttribute("data-loop-start-tick");
  });
});
