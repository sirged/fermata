// The proof queue (nav count and #/proof) from real engraved PDFs: six bars to
// check in defective_bars, fewer in tuplet_and_tie; a plain PDF stays untranscribed.
import { expect, test } from "@playwright/test";

import { buildMultiPagePdf } from "./support/files.js";
import { emptyTheLibrary, refuseUnlessThrowaway, scores, uploadScore } from "./support/library.js";
import { serverStatus, transcriptionsSettled, uploadTranscribed } from "./support/proof.js";

const OWN_PATH = /^Uploads\/proof-queue-/;

const mainNav = (page) => page.getByRole("navigation", { name: "Main" });
const proofLink = (page) => mainNav(page).locator('[data-nav="proof"]');
const pieces = (page) => page.locator(".queue-piece");
const piece = (page, score) => page.locator(`.queue-piece[data-score-id="${score.id}"]`);

async function makeQueue(request) {
  const many = await uploadTranscribed(request, "proof-queue-many.pdf", "defective_bars.pdf");
  const few = await uploadTranscribed(request, "proof-queue-few.pdf", "tuplet_and_tie.pdf");
  const blank = await uploadScore(request, "proof-queue-blank.pdf", buildMultiPagePdf(1), { mimeType: "application/pdf" });
  await transcriptionsSettled(request);
  const fewLeft = (await (await request.get(`/api/scores/${few.id}/proof`)).json()).counts.to_check;
  expect(fewLeft).toBeGreaterThan(0);
  expect(fewLeft).toBeLessThan(6);
  return { many, few, blank, fewLeft };
}

test.beforeEach(async ({ request }) => {
  await refuseUnlessThrowaway(request, { allowed: (s) => OWN_PATH.test(s.path) });
  await emptyTheLibrary(request);
});

test.afterEach(async ({ request }) => {
  await emptyTheLibrary(request);
  expect(await scores(request)).toEqual([]);
});

test.describe("on a desk", () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test("Proof in the nav counts the pieces to check, and its screen lists them most first", async ({
    page,
    request,
  }) => {
    const { many, few, blank, fewLeft } = await makeQueue(request);
    await page.goto("/#/");
    await expect(proofLink(page).locator(".nav-count")).toHaveText("2");
    await expect(proofLink(page)).toHaveAttribute("aria-label", "Proof, 2 scores to check");

    await proofLink(page).click();
    await expect(page).toHaveURL(/#\/proof$/);
    await expect(proofLink(page)).toHaveAttribute("aria-current", "page");
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Proof queue");
    const totals = page.locator(".totals");
    await expect(totals.locator(".total").nth(0)).toHaveText("Scores to check 2");
    await expect(totals.locator(".total").nth(1)).toHaveText(`Bars to check ${6 + fewLeft}`);
    await expect(totals.locator(".total").nth(2)).toHaveText("Bars checked 0");

    // Most to check first; only the first carries the accent.
    await expect(pieces(page)).toHaveCount(2);
    await expect(pieces(page).nth(0)).toHaveAttribute("data-score-id", String(many.id));
    await expect(pieces(page).nth(1)).toHaveAttribute("data-score-id", String(few.id));
    await expect(piece(page, many).locator(".piece-counts")).toHaveText("6 bars to check");
    await expect(piece(page, many).getByRole("progressbar")).toHaveAttribute("aria-valuetext", "0 of 6 bars checked");
    await expect(piece(page, many).locator(".check-next")).toHaveClass(/variant-primary/);
    await expect(piece(page, few).locator(".check-next")).not.toHaveClass(/variant-primary/);

    // The PDF with no tab yet, a step from making one.
    const noTab = page.locator(`.no-tab[data-score-id="${blank.id}"]`);
    await expect(noTab).toBeVisible();
    await expect(noTab.getByRole("link", { name: /^Make a tab of / })).toHaveAttribute(
      "href",
      `#/score/${blank.id}/proof`,
    );
  });

  test("Check next opens the piece's desk, and an answer there moves the queue and the count", async ({
    page,
    request,
  }) => {
    const { many } = await makeQueue(request);
    await page.goto("/#/proof");
    await piece(page, many).getByRole("link", { name: /^Check next in / }).click();
    await expect(page).toHaveURL(new RegExp(`#/score/${many.id}/proof$`));
    const desk = page.locator("[data-proof-desk]");
    await expect(desk).toHaveAttribute("data-desk-bar", "1", { timeout: 30_000 });

    // Every bar but one answered on the desk.
    for (const bar of [1, 2, 3, 5, 6]) {
      await expect(desk).toHaveAttribute("data-desk-bar", String(bar));
      await page.keyboard.press("y");
      await expect.poll(() => serverStatus(request, many.id, bar)).toBe("confirmed");
    }
    // Back to the library, where the nav is: its count was read again.
    await page.locator(".folio-header a.back").click();
    await expect(proofLink(page).locator(".nav-count")).toHaveText("2");
    await proofLink(page).click();
    await expect(piece(page, many).locator(".piece-counts")).toHaveText("1 bar to check · 5 checked");
    await expect(piece(page, many).getByRole("progressbar")).toHaveAttribute("aria-valuenow", "5");
    // Now the fewest to check, it is last.
    await expect(pieces(page).last()).toHaveAttribute("data-score-id", String(many.id));

    // The last one answered, the piece leaves the queue and the count drops.
    await piece(page, many).getByRole("link", { name: /^Check next in / }).click();
    await expect(desk).toHaveAttribute("data-desk-bar", "7", { timeout: 30_000 });
    await page.keyboard.press("y");
    await expect.poll(() => serverStatus(request, many.id, 7)).toBe("confirmed");
    await page.locator(".folio-header a.back").click();
    await expect(proofLink(page).locator(".nav-count")).toHaveText("1");
    await proofLink(page).click();
    await expect(pieces(page)).toHaveCount(1);
    await expect(page.locator(".totals .total").nth(3)).toHaveText("Scores done 1");
  });

  test("Make a tab opens the piece where its tab is made", async ({ page, request }) => {
    const blank = await uploadScore(request, "proof-queue-only.pdf", buildMultiPagePdf(1), { mimeType: "application/pdf" });
    await transcriptionsSettled(request);
    await page.goto("/#/proof");
    await expect(page.locator(".queue-empty")).toHaveText(
      "Nothing to check. When Fermata reads a tab with doubt, its bars show here.",
    );
    await expect(proofLink(page).locator(".nav-count")).toHaveCount(0);
    await page.getByRole("link", { name: /^Make a tab of / }).click();
    await expect(page).toHaveURL(new RegExp(`#/score/${blank.id}/proof$`));
    // The page beside an empty staff pane that offers to make the tab, or
    // says why it can't.
    await expect(page.locator(".panes.side")).toBeVisible({ timeout: 30_000 });
    await expect(page.locator(".staff-pane .empty-state h3")).toBeVisible();
  });
});

test.describe("on a phone", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("Proof sits in the bar along the bottom with its count, and the list fits the screen", async ({
    page,
    request,
  }) => {
    await makeQueue(request);
    await page.goto("/#/proof");
    await expect(proofLink(page)).toBeVisible();
    await expect(proofLink(page).locator(".nav-count")).toHaveText("2");
    await expect(pieces(page)).toHaveCount(2);
    const next = pieces(page).first().locator(".check-next");
    const box = await next.boundingBox();
    expect(box.height).toBeGreaterThanOrEqual(48);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  });
});
