// The proof desk on a folio's Proof tab, from a real engraved PDF uploaded and
// transcribed (support/proof.js). Each test empties the library afterwards.
import { expect, test } from "@playwright/test";

import { stubEditorApi } from "./fixtures/editor-score.js";
import { CLEAN_CONFIDENCE, stubScoreApi, transcriptionResponse } from "./fixtures/transcription-warnings.js";
import { folioTab } from "./support/folio.js";
import { emptyTheLibrary, refuseUnlessThrowaway, scores } from "./support/library.js";
import { DEFECTIVE_TO_CHECK, groupedProof, plainScore, serverStatus, uploadTranscribed } from "./support/proof.js";
import { staffWrap } from "./support/score.js";

const OWN_PATH = /^Uploads\/proof-desk-/;

const desk = (page) => page.locator("[data-proof-desk]");
const deskButton = (page, name) => desk(page).getByRole("button", { name, exact: true });
const strip = (page) => desk(page).getByRole("toolbar", { name: "Bars of this score" });
const announced = (page) => desk(page).locator(".desk-announce");
const viewSwitch = (page) => page.getByRole("radiogroup", { name: "How to check" });

/** The writes to score `id` from here on, as "METHOD path". */
function recordWrites(page, id) {
  const writes = [];
  page.on("request", (r) => {
    const path = new URL(r.url()).pathname;
    if (r.method() !== "GET" && path.startsWith(`/api/scores/${id}/`)) writes.push(`${r.method()} ${path}`);
  });
  return writes;
}

async function openDesk(page, id) {
  await page.goto(`/#/score/${id}/proof`);
  await expect(desk(page)).toBeVisible({ timeout: 30_000 });
}

test.describe("the proof desk", () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test.beforeEach(async ({ request }) => {
    await refuseUnlessThrowaway(request, { allowed: (s) => OWN_PATH.test(s.path) });
    await emptyTheLibrary(request);
  });

  test.afterEach(async ({ request }) => {
    await emptyTheLibrary(request);
    expect(await scores(request)).toEqual([]);
  });

  test("opens on the first bar to check, the bars as printed over the bars as read", async ({ page, request }) => {
    const score = await uploadTranscribed(request, "proof-desk-open.pdf");
    await openDesk(page, score.id);

    await expect(desk(page)).toHaveAttribute("data-desk-bar", "1");
    await expect(desk(page).locator(".desk-position")).toHaveText("To check · 1 of 6");
    await expect(desk(page).locator(".desk-bar")).toHaveText("Bar 1");
    await expect(desk(page).locator(".desk-place")).toHaveText("page 1, first system");
    await expect(page.locator("#desk-question-text")).toHaveText("Does bar 1 match the page?");
    await expect(desk(page).locator(".question-facts")).toHaveText("Bar 1 reads as 5 of 4 beats.");
    // Where the desk is, for a screen reader, said again whenever it moves.
    await expect(announced(page)).toHaveText("Bar 1, page 1, first system");
    await expect(announced(page)).toHaveAttribute("aria-live", "polite");
    await expect(announced(page)).toHaveAttribute("aria-atomic", "true");

    // On the page: bars 1 and 2, the first bar of the system and the one
    // after it, cut from the PDF with bar 1 marked among them.
    const crop = desk(page).locator(".desk-crop");
    await expect(crop).toHaveAttribute("data-desk-crop", "1-2", { timeout: 15_000 });
    await expect.poll(() => crop.evaluate((img) => img.naturalWidth)).toBeGreaterThan(100);
    const pic = await desk(page).locator(".crop-pic").boundingBox();
    const mark = await desk(page).locator(".crop-pic .bar-mark").boundingBox();
    expect(mark.x).toBeGreaterThanOrEqual(pic.x - 1);
    expect(mark.x + mark.width).toBeLessThan(pic.x + pic.width - 20);
    // A light page beside the light reading, though the reader shows its own
    // pages dark.
    expect(await page.evaluate(() => localStorage.getItem("fermata.pdfDarkMode"))).toBeNull();
    await expect(desk(page).locator(".crop-frame")).not.toHaveClass(/\binverted\b/);
    // The same two bars as Fermata read them, drawn, with bar 1 marked.
    const reading = desk(page).locator(".excerpt-host");
    await expect(reading).toHaveAttribute("data-desk-reading", "1-2");
    await expect(reading.locator("svg").first()).toBeVisible({ timeout: 15_000 });
    await expect(desk(page).locator(".reading-frame .bar-mark")).toBeVisible();

    // What was found in this bar, and the folio's facts, each under a heading.
    await expect(desk(page).getByRole("heading", { level: 3, name: "This bar", exact: true })).toBeVisible();
    await expect(desk(page).getByRole("heading", { level: 3, name: "Folio", exact: true })).toBeVisible();
    const thisBar = desk(page).locator(".desk-this-bar");
    await expect(thisBar.locator(".fact")).toHaveText(["KindRhythm · too many beats", "Voice1", "String4", "Adds upNo"]);
    await expect(desk(page).locator(".desk-folio .fact").first()).toHaveText("TuningE2 A2 D3 G3 B3 E4");

    // Every bar along the foot, and how far checking has got over the six
    // that were asked about.
    await expect(strip(page).locator(".bar")).toHaveCount(8);
    await expect(strip(page).locator('[aria-current="true"]')).toHaveAttribute("data-bar", "1");
    await expect(desk(page).locator(".desk-progress")).toHaveText("0 of 6 bars checked 6 to go");
    await expect(desk(page).locator('.legend [data-status="to_check"] b')).toHaveText("6");

    // The page and the staff wait behind the desk, the marks with them.
    await expect(page.locator(".panes.side")).toBeHidden();
    await expect(page.locator(".proof-mark").first()).toBeHidden();
    await expect(folioTab(page, "proof")).toHaveClass(/\bon\b/);
  });

  test("moves between the bars to check by key and by button, and Looks right answers and moves on", async ({
    page,
    request,
  }) => {
    const score = await uploadTranscribed(request, "proof-desk-answer.pdf");
    await openDesk(page, score.id);
    await expect(desk(page)).toHaveAttribute("data-desk-bar", "1");

    await page.keyboard.press("n");
    await expect(desk(page)).toHaveAttribute("data-desk-bar", "2");
    await expect(announced(page)).toHaveText("Bar 2, page 1, first system");
    await page.keyboard.press("p");
    await expect(desk(page)).toHaveAttribute("data-desk-bar", "1");
    // Round the ends, the bars still to check only.
    await page.keyboard.press("p");
    await expect(desk(page)).toHaveAttribute("data-desk-bar", "7");
    await deskButton(page, "Next").click();
    await expect(desk(page)).toHaveAttribute("data-desk-bar", "1");
    await page.keyboard.press("s");
    await expect(desk(page)).toHaveAttribute("data-desk-bar", "2");
    await deskButton(page, "Skip").click();
    await expect(desk(page)).toHaveAttribute("data-desk-bar", "3");
    await expect(desk(page).locator(".question-facts li")).toHaveText([
      "Voice 2 reads as 5 of 4 beats.",
      "Voice 1 reads as 3 of 4 beats, padded with 1 beat of silence.",
    ]);
    // Nothing is answered by moving.
    await expect(desk(page).locator(".desk-progress")).toHaveText("0 of 6 bars checked 6 to go");

    // A bar nobody was asked about, chosen from the strip.
    await strip(page).locator('[data-bar="4"]').click();
    await expect(desk(page)).toHaveAttribute("data-desk-bar", "4");
    await expect(desk(page).locator(".desk-position")).toHaveText("Unchecked · 6 still to check");
    await expect(desk(page).locator(".question-facts")).toHaveText(
      "Nothing was marked in this bar. You can still check it against the page.",
    );

    await strip(page).locator('[data-bar="2"]').click();
    await page.keyboard.press("y");
    await expect(desk(page)).toHaveAttribute("data-desk-bar", "3");
    await expect.poll(() => serverStatus(request, score.id, 2)).toBe("confirmed");
    await expect(announced(page)).toHaveText("Bar 3, page 1, first system");
    await expect(desk(page).locator(".desk-progress")).toHaveText("1 of 6 bars checked 5 to go");
    await expect(strip(page).locator('[data-bar="2"]')).toHaveAttribute("aria-label", "Bar 2, confirmed");
    await expect(desk(page).locator(".desk-folio .answers li")).toHaveText([/You confirmed 1 bar \d+ \w{3}$/]);
    // The Proof tab's count follows.
    await expect(folioTab(page, "proof").locator(".count")).toHaveText("5");

    // A settled bar is not answered again.
    await strip(page).locator('[data-bar="2"]').click();
    await expect(deskButton(page, "Looks right")).toBeDisabled();
    await expect(desk(page).locator(".question-settled")).toContainText("Confirmed");
  });

  test("one answer can go to every bar that reads the same", async ({ page, request }) => {
    const score = await uploadTranscribed(request, "proof-desk-group.pdf");
    await openDesk(page, score.id);

    // Bar 1's issue is shared by 1, 3, 5 and 7; 3 and 7 have another as well,
    // so one answer reaches 1 and 5 and leaves 3 and 7 marked.
    const pattern = desk(page).locator(".desk-pattern");
    await expect(pattern.getByRole("heading", { level: 3, name: "Same pattern" })).toBeVisible();
    await expect(pattern.locator(".side-title")).toHaveText("Bar 5 reads the same rhythm");
    await expect(pattern.locator(".pattern-bar")).toHaveText(["Bar 1", "Bar 5"]);
    await expect(pattern.locator(".pattern-bar img").first()).toBeVisible({ timeout: 15_000 });
    await expect(pattern.locator(".side-line").last()).toHaveText(
      "2 others like this have something else to check too, so they stay marked.",
    );
    const all = pattern.getByRole("checkbox", { name: "Apply my answer to all 2" });
    await expect(all).not.toBeChecked();
    // Ticked with the mouse, the box keeps the focus, and Y still answers.
    await all.click();
    await expect(all).toBeChecked();
    await expect(all).toBeFocused();
    await page.keyboard.press("y");
    await expect(desk(page).locator(".desk-notice")).toHaveText(
      "Marked 2 bars as right. Skipped 2 that have something else to check.",
    );
    await expect.poll(() => serverStatus(request, score.id, 5)).toBe("confirmed");
    expect(await serverStatus(request, score.id, 1)).toBe("confirmed");
    expect(await serverStatus(request, score.id, 3)).toBe("to_check");
    await expect(desk(page)).toHaveAttribute("data-desk-bar", "2");
    // Bar 2 reads like bar 6. Asked afresh, never carried over: had the tick
    // stayed, the next Y would answer both without either being looked at.
    const again = pattern.getByRole("checkbox", { name: "Apply my answer to all 2" });
    await expect(again).not.toBeChecked();
    // Space on the focused box ticks it, and N still moves on from it.
    await again.focus();
    await page.keyboard.press(" ");
    await expect(again).toBeChecked();
    await page.keyboard.press("n");
    await expect(desk(page)).toHaveAttribute("data-desk-bar", "3");
    await expect(desk(page).locator(".desk-pattern")).toHaveCount(0);
  });

  test("Fix edits the bar where it is, and Save records it fixed and moves on as Looks right does", async ({
    page,
    request,
  }) => {
    const score = await uploadTranscribed(request, "proof-desk-fix.pdf");
    await openDesk(page, score.id);
    await strip(page).locator('[data-bar="6"]').click();
    await expect(desk(page).locator(".excerpt-host")).toHaveAttribute("data-desk-reading", "6-7", { timeout: 15_000 });
    const staffHost = page.locator(".panes .at-host");
    const staffRenders = await staffHost.getAttribute("data-score-renders");
    const writes = recordWrites(page, score.id);

    // F is Fix here, not Perform: the note editor opens on the reading, on
    // bar 6's first note, with the page's bar beside it.
    await page.keyboard.press("f");
    await expect(desk(page)).toHaveAttribute("data-editing", "true");
    await expect(desk(page)).toHaveAttribute("data-editor-bar-index", "5");
    await expect(desk(page)).toHaveAttribute("data-desk-bar", "6");
    await expect(desk(page).locator(".desk-crop")).toBeVisible();
    await expect(viewSwitch(page).getByRole("radio", { name: "Bar by bar" })).toHaveAttribute("aria-checked", "true");
    await expect(page.locator(".panes.behind")).toHaveCount(1);
    const panel = desk(page).locator(".desk-reading .edit-panel");
    await expect(panel).toBeVisible();
    // The bar count stays as the page has it.
    await expect(panel.locator(".bar-fields")).toHaveCount(0);
    // The selection is drawn on bar 6 as the reading draws it.
    const barBox = await desk(page).locator(".reading-frame .bar-mark").boundingBox();
    const head = await desk(page).locator(".note-selection.anchor").boundingBox();
    expect(head.x).toBeGreaterThanOrEqual(barBox.x);
    expect(head.x + head.width).toBeLessThanOrEqual(barBox.x + barBox.width);

    // The arrows stay among the bars shown, 6 and 7 (the start of a system):
    // each move that would leave them is refused, as the next one shows.
    await page.keyboard.press("ArrowUp");
    await page.keyboard.press("ArrowDown");
    await expect(desk(page)).toHaveAttribute("data-editor-bar-index", "6");
    await page.keyboard.press("ArrowDown");
    await page.keyboard.press("ArrowUp");
    await expect(desk(page)).toHaveAttribute("data-editor-bar-index", "5");
    // The desk's own keys stand down; a digit is a fret.
    await page.keyboard.press("s");
    await page.keyboard.press("y");
    const fret = await desk(page).getAttribute("data-editor-selected-fret");
    const digit = fret === "3" ? "4" : "3";
    await page.keyboard.press(digit);
    await expect(desk(page)).toHaveAttribute("data-editor-selected-fret", digit);
    await expect(desk(page)).toHaveAttribute("data-editor-dirty", "true");
    await expect(desk(page)).toHaveAttribute("data-desk-bar", "6");
    // None of it drew the whole score again.
    expect(await staffHost.getAttribute("data-score-renders")).toBe(staffRenders);

    // A fret question isn't one an edit answers, so the desk says fixed.
    await panel.getByRole("button", { name: "Save", exact: true }).click();
    await expect(desk(page)).toHaveAttribute("data-desk-bar", "7");
    await expect(desk(page)).not.toHaveAttribute("data-editing", /.*/);
    expect(await serverStatus(request, score.id, 6)).toBe("fixed");
    expect(writes).toEqual([`PUT /api/scores/${score.id}/transcription`, `PATCH /api/scores/${score.id}/proof`]);
  });

  test("Cancel sends nothing and puts the reading back, and leaving with edits asks first", async ({
    page,
    request,
  }) => {
    const score = await uploadTranscribed(request, "proof-desk-cancel.pdf");
    await openDesk(page, score.id);
    const reading = desk(page).locator(".excerpt-host");
    await expect(reading.locator("svg").first()).toBeVisible({ timeout: 15_000 });
    const drawn = () => reading.evaluate((el) => el.textContent);
    const before = await drawn();
    const writes = recordWrites(page, score.id);

    await page.keyboard.press("f");
    await expect(desk(page)).toHaveAttribute("data-editor-bar-index", "0");
    const fret = await desk(page).getAttribute("data-editor-selected-fret");
    await page.keyboard.press(fret === "3" ? "4" : "3");
    await expect(desk(page)).toHaveAttribute("data-editor-dirty", "true");
    await expect.poll(drawn).not.toBe(before);

    // Neither the whole page nor another tab is taken without asking.
    const asked = [];
    page.on("dialog", (d) => {
      asked.push(d.message());
      d.dismiss();
    });
    await viewSwitch(page).getByRole("radio", { name: "Whole page" }).click();
    await folioTab(page, "play").click();
    await expect.poll(() => asked.length).toBe(2);
    await expect(desk(page)).toHaveAttribute("data-editing", "true");
    await expect(folioTab(page, "proof")).toHaveClass(/\bon\b/);

    await desk(page).getByRole("button", { name: "Cancel", exact: true }).click();
    await expect(desk(page)).not.toHaveAttribute("data-editing", /.*/);
    await expect(desk(page)).toHaveAttribute("data-desk-bar", "1");
    await expect(page.locator("#desk-question-text")).toHaveText("Does bar 1 match the page?");
    await expect.poll(drawn).toBe(before);
    expect(writes).toEqual([]);

    // With the whole page's note editor holding edits, Fix goes there.
    await viewSwitch(page).getByRole("radio", { name: "Whole page" }).click();
    await page.locator('.proof-mark[data-proof-bar="2"]').click();
    await page.getByRole("button", { name: "Fix", exact: true }).click();
    await expect(staffWrap(page)).toHaveAttribute("data-editor-bar-index", "1");
    await page.keyboard.press(fret === "3" ? "4" : "3");
    await expect(staffWrap(page)).toHaveAttribute("data-editor-dirty", "true");
    await viewSwitch(page).getByRole("radio", { name: "Bar by bar" }).click();
    await page.keyboard.press("f");
    await expect(desk(page)).toHaveCount(0);
    await expect(staffWrap(page)).toHaveAttribute("data-editor-dirty", "true");
    await expect(page.locator(".editor-input")).toHaveCount(0);
  });

  test("the whole page is a choice that is kept, with the marks answering in place there", async ({
    page,
    request,
  }) => {
    const score = await uploadTranscribed(request, "proof-desk-page.pdf");
    await openDesk(page, score.id);

    await viewSwitch(page).getByRole("radio", { name: "Whole page" }).click();
    await expect(desk(page)).toHaveCount(0);
    await expect(page.locator(".panes.side")).toBeVisible();
    await expect(page.locator(".proof-mark")).toHaveCount(DEFECTIVE_TO_CHECK.length);
    await page.locator('.proof-mark[data-proof-bar="2"]').click();
    await expect(page.locator(".proof-question")).toHaveText("Bar 2 reads as 3 of 4 beats. Does it match the page?");

    await page.reload();
    await expect(page.locator(".panes.side")).toBeVisible({ timeout: 30_000 });
    await expect(page.locator(".proof-mark")).toHaveCount(DEFECTIVE_TO_CHECK.length);
    await expect(desk(page)).toHaveCount(0);

    await viewSwitch(page).getByRole("radio", { name: "Bar by bar" }).click();
    await expect(desk(page)).toBeVisible();
    await expect(page.locator(".panes.side")).toBeHidden();
  });

  test("Play bar plays the bar once, and Space does the same", async ({ page, request }) => {
    const score = await uploadTranscribed(request, "proof-desk-play.pdf");
    await openDesk(page, score.id);
    await expect(desk(page).locator(".excerpt-host svg").first()).toBeVisible({ timeout: 15_000 });

    await deskButton(page, "Play bar").click();
    await expect(desk(page)).toHaveAttribute("data-desk-playing", "true", { timeout: 30_000 });
    // One bar of 4/4, then it stops by itself.
    await expect(desk(page)).toHaveAttribute("data-desk-playing", "false", { timeout: 15_000 });

    await page.keyboard.press(" ");
    await expect(desk(page)).toHaveAttribute("data-desk-playing", "true", { timeout: 15_000 });
    // Moving to another bar stops it at once, well inside the two seconds the
    // bar would otherwise go on for.
    await page.keyboard.press("n");
    await expect(desk(page)).toHaveAttribute("data-desk-playing", "false", { timeout: 800 });
  });

  test("every count of the bars checked agrees: the desk, its foot, the whole page and the queue", async ({
    page,
    request,
  }) => {
    const score = await uploadTranscribed(request, "proof-desk-counts.pdf");
    await openDesk(page, score.id);
    const position = desk(page).locator(".desk-position");
    const foot = desk(page).locator(".desk-progress");
    await expect(position).toHaveText("To check · 1 of 6");
    await expect(foot).toHaveText("0 of 6 bars checked 6 to go");

    await page.keyboard.press("y");
    await expect(desk(page)).toHaveAttribute("data-desk-bar", "2");
    await expect(position).toHaveText("To check · 1 of 5");
    await expect(foot).toHaveText("1 of 6 bars checked 5 to go");
    await expect(folioTab(page, "proof").locator(".count")).toHaveText("5");
    // A bar nobody was asked about, checked anyway, joins both figures.
    await strip(page).locator('[data-bar="4"]').click();
    await page.keyboard.press("y");
    await expect.poll(() => serverStatus(request, score.id, 4)).toBe("confirmed");
    await expect(foot).toHaveText("2 of 7 bars checked 5 to go");

    await viewSwitch(page).getByRole("radio", { name: "Whole page" }).click();
    await expect(page.locator(".proof-progress")).toHaveText("2 of 7 bars checked");
    await viewSwitch(page).getByRole("radio", { name: "Bar by bar" }).click();

    await page.goto("/#/proof");
    const piece = page.locator(`.queue-piece[data-score-id="${score.id}"]`);
    await expect(piece.getByRole("progressbar")).toHaveAttribute("aria-valuetext", "2 of 7 bars checked");
    await expect(piece.locator(".piece-counts")).toHaveText("5 bars to check · 2 checked");
    await expect(page.locator(".totals .total").nth(1)).toHaveText("Bars to check 5");
    await expect(page.locator(".totals .total").nth(2)).toHaveText("Bars checked 2");
  });

  test("the page shown is always the bars asked about, never the last bars while the next are cut", async ({
    page,
    request,
  }) => {
    const score = await uploadTranscribed(request, "proof-desk-crop.pdf");
    await openDesk(page, score.id);
    const crop = desk(page).locator(".desk-crop");
    await expect(crop).toHaveAttribute("data-desk-crop", "1-2", { timeout: 15_000 });
    // Every state the desk passes through, as it is drawn: the bar asked
    // about, and the bars the picture beside it was cut for.
    await page.evaluate(() => {
      const d = document.querySelector("[data-proof-desk]");
      window.__states = [];
      const record = () => {
        const img = d.querySelector(".desk-crop");
        window.__states.push({ bar: d.dataset.deskBar, range: img?.dataset.deskCrop ?? null, alt: img?.alt ?? null });
      };
      new MutationObserver(record).observe(d, { attributes: true, childList: true, subtree: true });
    });
    await page.keyboard.press("n");
    await expect(desk(page)).toHaveAttribute("data-desk-bar", "2");
    await expect(crop).toHaveAttribute("data-desk-crop", "1-3", { timeout: 15_000 });
    await expect(crop).toHaveAttribute("alt", "Bar 2 as printed, page 1");
    const states = await page.evaluate(() => window.__states);
    expect(states.some((s) => s.bar === "2" && s.range === null)).toBe(true);
    expect(states.filter((s) => s.bar === "2" && s.range !== null && s.range !== "1-3")).toEqual([]);
  });

  test("another score opens on its own first bar to check, in the desk", async ({ page, request }) => {
    const a = await uploadTranscribed(request, "proof-desk-first.pdf");
    const b = await uploadTranscribed(request, "proof-desk-second.pdf", "tuplet_and_tie.pdf");
    const other = await (await request.get(`/api/scores/${b.id}/proof`)).json();
    const first = other.bars.find((x) => x.status === "to_check").bar;
    // A bar of the first score that the second has too, and is not where it
    // starts.
    const away = DEFECTIVE_TO_CHECK.find((x) => x !== first && x <= other.bars_total);
    await openDesk(page, a.id);
    await strip(page).locator(`[data-bar="${away}"]`).click();
    await expect(desk(page)).toHaveAttribute("data-desk-bar", String(away));
    // A bar being fixed, with an edit, is left only once that is agreed to.
    await page.keyboard.press("f");
    await expect(desk(page)).toHaveAttribute("data-editing", "true");
    await page.keyboard.press("3");
    await expect(desk(page)).toHaveAttribute("data-editor-dirty", "true");
    const asked = page.waitForEvent("dialog").then((d) => d.accept());
    await page.evaluate((id) => (location.hash = `#/score/${id}/proof`), b.id);
    await asked;
    await expect(desk(page)).toHaveAttribute("data-desk-bar", String(first), { timeout: 30_000 });
    await expect(desk(page)).not.toHaveAttribute("data-editing", /.*/);
  });

  test("the page beside the reading is drawn in the reading's own colours", async ({ page, request }) => {
    const score = await uploadTranscribed(request, "proof-desk-noir.pdf");
    // The staff drawn white on black: the page beside it is turned the same.
    await page.route("**/api/settings", async (route) => {
      if (route.request().method() !== "GET") return route.fallback();
      const real = await route.fetch();
      await route.fulfill({ response: real, json: { ...(await real.json()), staff_theme: "noir" } });
    });
    await openDesk(page, score.id);
    await expect(desk(page).locator(".reading-frame")).toHaveAttribute("data-score-theme", "noir");
    await expect(desk(page).locator(".crop-frame")).toHaveClass(/\binverted\b/);
  });

  test("a move leaves the page and the answers where they are, the last picture dimmed until the next is cut", async ({
    page,
    request,
  }) => {
    const score = await uploadTranscribed(request, "proof-desk-steady.pdf");
    await openDesk(page, score.id);
    await expect(desk(page).locator(".desk-crop")).toHaveAttribute("data-desk-crop", "1-2", { timeout: 15_000 });
    await expect(desk(page).locator(".excerpt-host")).toHaveAttribute("data-desk-reading", "1-2", { timeout: 15_000 });
    // Slowed, so the next bars take frames to cut, as on a slow tablet.
    const cdp = await page.context().newCDPSession(page);
    await cdp.send("Emulation.setCPUThrottlingRate", { rate: 6 });
    await page.evaluate(() => {
      const d = document.querySelector("[data-proof-desk]");
      window.__frames = [];
      const tick = () => {
        const img = d.querySelector(".desk-crop");
        window.__frames.push({
          bar: d.dataset.deskBar,
          crop: Math.round(d.querySelector(".crop-frame").getBoundingClientRect().height),
          answer: Math.round(d.querySelector(".desk-confirm").getBoundingClientRect().y),
          picture: !!img,
          range: img?.dataset.deskCrop ?? null,
          alt: img?.getAttribute("alt") ?? null,
          stale: !!d.querySelector(".crop-pic.stale"),
          mark: !!d.querySelector(".crop-pic .bar-mark"),
          hidden: img?.getAttribute("aria-hidden") ?? null,
        });
        if (!window.__stop) requestAnimationFrame(tick);
      };
      requestAnimationFrame(tick);
    });
    await page.keyboard.press("n");
    await expect(desk(page).locator(".desk-crop")).toHaveAttribute("data-desk-crop", "1-3", { timeout: 30_000 });
    await expect(desk(page).locator(".excerpt-host")).toHaveAttribute("data-desk-reading", "1-3", { timeout: 30_000 });
    await page.evaluate(() => (window.__stop = true));
    await cdp.send("Emulation.setCPUThrottlingRate", { rate: 1 });
    const frames = await page.evaluate(() => window.__frames);
    // The picture's frame and the answers under it never moved.
    expect(new Set(frames.map((f) => f.crop)).size).toBe(1);
    expect(new Set(frames.map((f) => f.answer)).size).toBe(1);
    // While bar 2's bars were cut, bar 1's picture stayed - dimmed, unmarked,
    // unnamed and hidden from a screen reader - and never passed for bar 2's.
    const moved = frames.filter((f) => f.bar === "2");
    expect(moved.every((f) => f.picture)).toBe(true);
    const waiting = moved.filter((f) => f.range === null);
    expect(waiting.length).toBeGreaterThan(0);
    expect(waiting.every((f) => f.stale && !f.mark && f.hidden === "true" && f.alt === "")).toBe(true);
    expect(moved.filter((f) => f.range !== null && f.range !== "1-3")).toEqual([]);
  });

  test("moving several bars at once says only the bar it lands on", async ({ page, request }) => {
    const score = await uploadTranscribed(request, "proof-desk-say.pdf");
    await openDesk(page, score.id);
    await expect(announced(page)).toHaveText("Bar 1, page 1, first system");
    await page.evaluate(() => {
      const say = document.querySelector("[data-proof-desk] .desk-announce");
      window.__said = [];
      new MutationObserver(() => window.__said.push(say.textContent)).observe(say, {
        childList: true,
        characterData: true,
        subtree: true,
      });
    });
    for (const key of ["n", "n", "n"]) await page.keyboard.press(key);
    await expect(desk(page)).toHaveAttribute("data-desk-bar", "5");
    await expect(announced(page)).toHaveText(/^Bar 5, page \d+, \w+ system$/);
    const said = await page.evaluate(() => window.__said);
    expect(said).toHaveLength(1);
    expect(said[0]).toMatch(/^Bar 5,/);
  });

  test.describe("on a phone", () => {
    test.use({ viewport: { width: 390, height: 844 } });

    test("the bar is shown on its own, and its answers are within reach", async ({ page, request }) => {
      const score = await uploadTranscribed(request, "proof-desk-phone.pdf");
      await openDesk(page, score.id);
      await expect(desk(page).locator(".excerpt-host")).toHaveAttribute("data-desk-reading", "1-1", { timeout: 15_000 });
      await expect(desk(page).locator(".desk-crop")).toHaveAttribute("data-desk-crop", "1-1", { timeout: 15_000 });
      // At the foot of the screen, without a scroll, and nothing over them.
      for (const name of ["Play bar", "Skip", "Fix", "Looks right"]) {
        const button = deskButton(page, name);
        await expect(button).toBeInViewport({ ratio: 1 });
        const box = await button.boundingBox();
        expect(box.height, name).toBeGreaterThanOrEqual(48);
        const onTop = await button.evaluate((el) => {
          const r = el.getBoundingClientRect();
          return el.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2));
        });
        expect(onTop, name).toBe(true);
      }
      expect(await desk(page).locator(".desk-scroll").evaluate((el) => el.scrollTop)).toBe(0);
      // Nothing wider than the screen.
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
      await deskButton(page, "Looks right").click();
      await expect(desk(page)).toHaveAttribute("data-desk-bar", "2");
    });

    test("on a small phone the question is in sight above the pictures, with its answers", async ({
      browser,
      request,
    }) => {
      const score = await uploadTranscribed(request, "proof-desk-small.pdf");
      const context = await browser.newContext({ viewport: { width: 375, height: 667 }, hasTouch: true, isMobile: true });
      const page = await context.newPage();
      try {
        await openDesk(page, score.id);
        await expect(page.locator("#desk-question-text")).toHaveText("Does bar 1 match the page?");
        await expect(page.locator("#desk-question-text")).toBeInViewport({ ratio: 1 });
        await expect(desk(page).locator(".question-facts")).toBeInViewport({ ratio: 1 });
        await expect(deskButton(page, "Looks right")).toBeInViewport({ ratio: 1 });
        const question = await desk(page).locator(".desk-question").boundingBox();
        const pictures = await desk(page).locator(".desk-compare").boundingBox();
        expect(question.y + question.height).toBeLessThanOrEqual(pictures.y);
        // The reading starts below the fold, and is drawn all the same, ready
        // for the moment it is scrolled to.
        await expect(desk(page).locator(".reading-frame")).not.toBeInViewport({ ratio: 1 });
        await expect(desk(page).locator(".excerpt-host")).toHaveAttribute("data-desk-reading", "1-1", { timeout: 15_000 });
        await expect(desk(page).locator(".excerpt-host svg").first()).toBeAttached({ timeout: 15_000 });
        expect(await desk(page).locator(".desk-scroll").evaluate((el) => el.scrollTop)).toBe(0);
      } finally {
        await context.close();
      }
    });

    test("at a narrow width with a mouse, the answers' labels fit without their key hints", async ({ page, request }) => {
      await page.setViewportSize({ width: 360, height: 640 });
      const score = await uploadTranscribed(request, "proof-desk-narrow.pdf");
      await openDesk(page, score.id);
      const row = desk(page).locator(".desk-foot .question-actions");
      await expect(row.locator(".ui-kbd")).toHaveCount(3);
      for (const hint of await row.locator(".ui-kbd").all()) await expect(hint).toBeHidden();
      for (const name of ["Skip", "Fix", "Looks right"]) {
        const label = deskButton(page, name).locator(".ui-btn-label");
        await expect(label).toHaveText(name);
        expect(await label.evaluate((el) => el.scrollWidth <= el.clientWidth), name).toBe(true);
      }
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
    });
  });
});

test.describe("a long group", () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test("is shown three bars at a time, and answered together only once all of it is in sight", async ({ page }) => {
    const BARS = 8;
    const every = Array.from({ length: BARS }, (_, i) => i + 1);
    await stubEditorApi(page, plainScore(BARS));
    const answers = [];
    await page.route("**/api/scores/1/proof", (route) => {
      if (route.request().method() !== "PATCH") return route.fulfill({ json: groupedProof(BARS, every) });
      answers.push(JSON.parse(route.request().postData()));
      return route.fulfill({
        json: { ...groupedProof(BARS, []), answered_bars: every, skipped_bars: [], skipped: 0 },
      });
    });
    await openDesk(page, 1);

    const pattern = desk(page).locator(".desk-pattern");
    await expect(pattern.locator(".side-title")).toHaveText("Bars 2, 3, 4 and 4 more have the same thing to check");
    await expect(pattern.locator(".pattern-bar")).toHaveText(["Bar 1", "Bar 2", "Bar 3"]);
    // Only the bars in sight are cut from the page.
    await expect(pattern.locator(".pattern-bar img")).toHaveCount(3, { timeout: 15_000 });
    const all = pattern.getByRole("checkbox", { name: "Apply my answer to all 8" });
    await expect(all).toBeDisabled();
    await expect(all).not.toBeChecked();
    await expect(pattern.locator(".pattern-see-all")).toHaveText("Show all 8 to answer them together.");

    const more = pattern.getByRole("button", { name: "+5 more" });
    await expect(more).toHaveAttribute("aria-expanded", "false");
    await more.click();
    await expect(pattern.locator(".pattern-bar")).toHaveCount(8);
    await expect(all).toBeEnabled();
    await expect(all).not.toBeChecked();
    await expect(pattern.locator(".pattern-see-all")).toHaveCount(0);
    const last = pattern.locator(".pattern-bar").last();
    await last.scrollIntoViewIfNeeded();
    await expect(last.locator("img")).toBeVisible({ timeout: 15_000 });

    // Folded again, the box goes with what went out of sight.
    await all.check();
    await pattern.getByRole("button", { name: "Show fewer" }).click();
    await expect(pattern.locator(".pattern-bar")).toHaveCount(3);
    await expect(all).toBeDisabled();
    await expect(all).not.toBeChecked();

    await pattern.getByRole("button", { name: "+5 more" }).click();
    await all.check();
    await deskButton(page, "Looks right").click();
    await expect.poll(() => answers.length).toBe(1);
    expect(answers[0]).toMatchObject({ status: "confirmed", pattern_key: "rhythm_from_spacing" });
  });
});

test.describe("a group longer than the screen", () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test("cuts a thumbnail from the page only once it is scrolled into view", async ({ page }) => {
    const BARS = 32;
    const every = Array.from({ length: BARS }, (_, i) => i + 1);
    await stubEditorApi(page, plainScore(BARS));
    await page.route("**/api/scores/1/proof", (route) => route.fulfill({ json: groupedProof(BARS, every) }));
    await openDesk(page, 1);
    const pattern = desk(page).locator(".desk-pattern");
    await pattern.getByRole("button", { name: "+29 more" }).click();
    await expect(pattern.locator(".pattern-bar")).toHaveCount(BARS);

    // The first ones, in sight, are drawn; the last, below the fold, is not,
    // even once the rest have had time to be.
    const first = pattern.locator(".pattern-bar").first();
    const last = pattern.locator(".pattern-bar").last();
    await expect(first.locator("img")).toBeVisible({ timeout: 15_000 });
    await expect(last).not.toBeInViewport();
    await page.waitForTimeout(1000);
    await expect(last.locator("img")).toHaveCount(0);
    await last.scrollIntoViewIfNeeded();
    await expect(last.locator("img")).toBeVisible({ timeout: 15_000 });
  });
});

test.describe("a transcription the note editor can't take", () => {
  test.use({ viewport: { width: 1280, height: 900 } });

  test("is fixed on the whole page, in the source editor", async ({ page }) => {
    await stubScoreApi(page, transcriptionResponse({ warnings: [], confidence: CLEAN_CONFIDENCE }));
    await page.route("**/api/scores/1/proof", (route) => route.fulfill({ json: groupedProof(3, [1, 2, 3]) }));
    await openDesk(page, 1);
    await deskButton(page, "Fix").click();
    await expect(desk(page)).toHaveCount(0);
    await expect(page.locator(".panes.side")).toBeVisible();
    await expect(page.locator(".editor-input")).toBeVisible();
  });
});

test.describe("a transcription the desk has no bars for", () => {
  test.use({ viewport: { width: 1280, height: 900 } });

  test("shows the whole page, the staff beside the PDF", async ({ page }) => {
    // These rows record no issues and no regions, so the proof state has no
    // bars to walk.
    await stubScoreApi(page, transcriptionResponse({ warnings: [], confidence: CLEAN_CONFIDENCE }));
    await page.goto("/#/score/1/proof");
    await expect(page.locator(".panes.side")).toBeVisible({ timeout: 30_000 });
    await expect(desk(page)).toHaveCount(0);
    await expect(viewSwitch(page)).toHaveCount(0);
  });
});
