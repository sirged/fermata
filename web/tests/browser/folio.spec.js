// A piece's folio: its Read, Play, Proof and Practice tabs, and the Read tab's
// stand. Real uploads; only the Proof count is stubbed.
import { expect, test } from "@playwright/test";

import {
  CLEAN_CONFIDENCE,
  MIN_PDF,
  SCORE,
  proofResponse,
  stubScoreApi,
  transcriptionResponse,
} from "./fixtures/transcription-warnings.js";
import { distinctCopy } from "./support/files.js";
import { folioTab } from "./support/folio.js";
import { emptyTheLibrary, refuseUnlessThrowaway, uploadScore } from "./support/library.js";
import { pdfCanvases, pdfHud, settleStamp, settlesPast, uploadPdf } from "./support/pdf.js";

const PDF_NAME = "folio-fixture.pdf";
const XML_NAME = "folio-fixture.musicxml";
const OWN_PATHS = [PDF_NAME, XML_NAME].map((name) => `Uploads/${name}`);

const header = (page) => page.locator(".viewer > header");
const bar = (page) => page.locator(".hud");
const pane = (page) => page.locator(".pages");

const uploadXml = (request) =>
  uploadScore(request, XML_NAME, distinctCopy(XML_NAME), { mimeType: "application/xml" });

async function openRead(page, id, pages) {
  await page.goto(`/#/score/${id}/read`);
  await expect(pdfCanvases(page)).toHaveCount(pages, { timeout: 30_000 });
  await expect(pdfHud(page)).toHaveText(`1 / ${pages}`);
}

async function centreOf(page) {
  const box = await pane(page).boundingBox();
  return { x: box.x + box.width / 2, y: box.y + box.height / 2, box };
}

test.use({ viewport: { width: 1180, height: 820 } });

test.beforeEach(async ({ request }) => {
  await refuseUnlessThrowaway(request, {
    allowed: (s) => OWN_PATHS.includes(s.path),
    because: "this file empties the library",
  });
  await emptyTheLibrary(request);
});

test.afterEach(async ({ request }) => {
  const sessions = (await (await request.get("/api/practice/sessions?limit=1000")).json()).sessions;
  for (const session of sessions) await request.delete(`/api/practice/sessions/${session.id}`);
  for (const setlist of await (await request.get("/api/setlists")).json()) {
    await request.delete(`/api/setlists/${setlist.id}`);
  }
  await emptyTheLibrary(request);
});

test("each tab shows its view of a PDF and is lit while it does, and the bare URL opens the view last chosen", async ({
  page,
  request,
}) => {
  const pdf = await uploadPdf(request, PDF_NAME, 3);
  await openRead(page, pdf.id, 3);
  await expect(folioTab(page, "read")).toHaveClass(/\bon\b/);
  await expect(folioTab(page, "read")).toHaveAttribute("aria-current", "page");
  // The stand: the page alone, dark in either look, nothing in a row above it.
  await expect(page.locator(".compare > .toolbar")).toHaveCount(0);
  await expect(page.locator(".viewer")).toHaveAttribute("data-theme", "practice");
  // One page with four tabs: moving between them reads the score again never.
  const scoreReads = [];
  page.on("request", (r) => {
    if (r.method() === "GET" && new URL(r.url()).pathname === `/api/scores/${pdf.id}`) scoreReads.push(r.url());
  });

  await folioTab(page, "play").click();
  await expect(page).toHaveURL(new RegExp(`#/score/${pdf.id}/play$`));
  await expect(folioTab(page, "play")).toHaveClass(/\bon\b/);
  await expect(folioTab(page, "read")).not.toHaveClass(/\bon\b/);
  await expect(page.locator(".staff-pane")).toBeVisible();
  await expect(pdfCanvases(page).first()).toBeHidden();
  await expect(page.locator(".viewer")).not.toHaveAttribute("data-theme", /./);

  await folioTab(page, "proof").click();
  await expect(page).toHaveURL(new RegExp(`#/score/${pdf.id}/proof$`));
  await expect(page.locator(".panes.side")).toBeVisible();
  await expect(pdfCanvases(page).first()).toBeVisible();
  await expect(page.locator(".staff-pane")).toBeVisible();

  await folioTab(page, "practice").click();
  await expect(page).toHaveURL(new RegExp(`#/score/${pdf.id}/practice$`));
  await expect(page.locator(".score-progress")).toBeVisible();
  await expect(page.locator(".compare")).toHaveCount(0);
  // Still the folio: its header, and no app nav.
  await expect(header(page).locator(".title")).toHaveText(pdf.title);
  await expect(page.getByRole("navigation", { name: "Main" })).toHaveCount(0);
  await folioTab(page, "proof").click();
  await expect(page.locator(".panes.side")).toBeVisible();
  await expect(pdfCanvases(page)).toHaveCount(3, { timeout: 30_000 });
  expect(scoreReads).toEqual([]);

  await page.goto(`/#/score/${pdf.id}`);
  await expect(folioTab(page, "proof")).toHaveClass(/\bon\b/);
  await expect(page.locator(".panes.side")).toBeVisible();
  // And the bare URL is renamed for that tab, in place.
  await expect(page).toHaveURL(new RegExp(`#/score/${pdf.id}/proof$`));
});

test("Back from another tab comes back to the view the bare URL opened, and shows it", async ({ page, request }) => {
  const pdf = await uploadPdf(request, PDF_NAME, 3);
  await page.addInitScript(() => localStorage.setItem("fermata.layout", "side"));
  await page.goto("/#/metronome");
  await page.evaluate((id) => (location.hash = `#/score/${id}`), pdf.id);
  await expect(page.locator(".panes.side")).toBeVisible();
  await expect(page).toHaveURL(new RegExp(`#/score/${pdf.id}/proof$`));

  await folioTab(page, "read").click();
  await expect(folioTab(page, "read")).toHaveClass(/\bon\b/);
  await expect(page.locator(".panes.side")).toHaveCount(0);

  await page.goBack();
  await expect(page).toHaveURL(new RegExp(`#/score/${pdf.id}/proof$`));
  await expect(folioTab(page, "proof")).toHaveClass(/\bon\b/);
  await expect(page.locator(".panes.side")).toBeVisible();
  // One more Back leaves the piece: the score was one entry, not two.
  await page.goBack();
  await expect(page).toHaveURL(/#\/metronome$/);

  // A display-only PDF opens on its page without becoming the view others open on.
  expect((await request.patch(`/api/scores/${pdf.id}`, { data: { display_only: true } })).ok()).toBe(true);
  await page.evaluate((id) => (location.hash = `#/score/${id}`), pdf.id);
  await expect(folioTab(page, "read")).toHaveClass(/\bon\b/);
  expect(await page.evaluate(() => localStorage.getItem("fermata.layout"))).toBe("side");
});

test("a notation file has Play and Practice, and a Read or Proof URL shows it in Play", async ({
  page,
  request,
}) => {
  const xml = await uploadXml(request);
  for (const tab of ["read", "proof"]) {
    await page.goto(`/#/score/${xml.id}/${tab}`);
    await expect(page.locator(".folio-tab")).toHaveText(["Play", "Practice"]);
    await expect(folioTab(page, "play")).toHaveClass(/\bon\b/);
    await expect(page.locator(".at-host")).toBeVisible({ timeout: 30_000 });
  }
});

test("the practice timer runs on from one tab to the next, and Practice shows the session once it is stopped", async ({
  page,
  request,
}) => {
  const xml = await uploadXml(request);
  await page.clock.install();
  await page.goto(`/#/score/${xml.id}/play`);
  const timer = page.locator("button.timer");
  await timer.click();
  await expect(timer).toHaveClass(/\bon\b/);
  await page.clock.runFor("00:30");

  await folioTab(page, "practice").click();
  await expect(page.locator(".score-progress .nothing-yet")).toBeVisible();
  await expect(timer).toHaveClass(/\bon\b/);
  await expect(timer).toContainText("0:30");

  await timer.click();
  await expect(timer).not.toHaveClass(/\bon\b/);
  await expect(page.locator(".score-progress .headline")).toHaveText(/^1 session\b/);
  const sessions = (await (await request.get("/api/practice/sessions")).json()).sessions;
  expect(sessions.map((s) => s.score_id)).toEqual([xml.id]);
});

test("on the stand a tap in the middle of the page hides the chrome and another brings it back, moving nothing", async ({
  page,
  request,
}) => {
  const pdf = await uploadPdf(request, PDF_NAME, 3);
  await openRead(page, pdf.id, 3);
  await expect(header(page)).toBeVisible();
  await expect(bar(page)).toBeVisible();
  await expect(page.getByTitle("Next page")).toBeVisible();
  const first = page.locator('.pdf-page[data-page="1"]');
  const before = await first.boundingBox();
  const { x, y, box } = await centreOf(page);

  await page.mouse.click(x, y);
  await expect(header(page)).toBeHidden();
  await expect(bar(page)).toBeHidden();
  await expect(page.getByTitle("Next page")).toBeHidden();
  // The chrome floats over the page: taking it away moves nothing.
  expect(await first.boundingBox()).toEqual(before);
  await expect(pdfHud(page)).toHaveText("1 / 3");

  await page.mouse.click(x, y);
  await expect(header(page)).toBeVisible();
  await expect(bar(page)).toBeVisible();
  expect(await first.boundingBox()).toEqual(before);

  // A mouse click to one side of the page turns nothing outside gig mode.
  await page.mouse.click(box.x + box.width * 0.85, y);
  await expect(pdfHud(page)).toHaveText("1 / 3");
  await expect(header(page)).toBeVisible();
});

test.describe("on a touch screen", () => {
  test.use({ hasTouch: true });

  test("the stand opens with the page bare; a tap in the middle shows the chrome and a tap at a side turns", async ({
    page,
    request,
  }) => {
    const pdf = await uploadPdf(request, PDF_NAME, 3);
    // One page at a time: a touch screen this wide would show a spread.
    await page.addInitScript(() => localStorage.setItem("fermata.pdfSpreadMode", "off"));
    await openRead(page, pdf.id, 3);
    await expect(header(page)).toBeHidden();
    await expect(bar(page)).toBeHidden();
    await expect(page.getByTitle("Next page")).toBeHidden();

    const { x, y, box } = await centreOf(page);
    await page.touchscreen.tap(x, y);
    await expect(header(page)).toBeVisible();
    await expect(bar(page)).toBeVisible();

    await page.touchscreen.tap(box.x + box.width * 0.85, y);
    await expect(pdfHud(page)).toHaveText("2 / 3");
    await page.touchscreen.tap(box.x + box.width * 0.15, y);
    await expect(pdfHud(page)).toHaveText("1 / 3");
  });

  test("on a bare stand the keyboard reaches the chrome, and a screen reader finds the switch for it", async ({
    page,
    request,
  }) => {
    const pdf = await uploadPdf(request, PDF_NAME, 3);
    await page.addInitScript(() => localStorage.setItem("fermata.pdfSpreadMode", "off"));
    await openRead(page, pdf.id, 3);
    await expect(header(page)).toBeHidden();
    await expect(page.getByRole("button", { name: "Show controls" })).toHaveCount(1);

    // Tab brings the chrome up, and goes on through it to the way back and
    // to Perform.
    await page.keyboard.press("Tab");
    await expect(header(page)).toBeVisible();
    await expect(bar(page)).toBeVisible();
    const reached = new Set();
    for (let i = 0; i < 40 && reached.size < 2; i += 1) {
      await page.keyboard.press("Tab");
      const at = await page.evaluate(() => {
        const a = document.activeElement;
        if (a?.matches(".viewer > header .back")) return "back";
        if (a?.matches(".hud .tool") && a.textContent.includes("Perform")) return "perform";
        return null;
      });
      if (at) reached.add(at);
    }
    expect([...reached].sort()).toEqual(["back", "perform"]);

    // The switch, from the keyboard: the chrome comes up with the focus on its
    // first control.
    const { x, y } = await centreOf(page);
    await page.touchscreen.tap(x, y);
    await expect(header(page)).toBeHidden();
    const toggle = page.locator(".chrome-toggle");
    await expect(toggle).toHaveText("Show controls");
    await toggle.focus();
    await page.keyboard.press("Enter");
    await expect(header(page)).toBeVisible();
    await expect(header(page).locator(".back")).toBeFocused();
  });

  test("leaving Perform puts the stand back bare if it was bare", async ({ page, request }) => {
    const pdf = await uploadPdf(request, PDF_NAME, 3);
    await page.addInitScript(() => localStorage.setItem("fermata.pdfSpreadMode", "off"));
    await page.addInitScript(() => {
      Element.prototype.requestFullscreen = () => Promise.reject(new Error("denied"));
    });
    await openRead(page, pdf.id, 3);
    await expect(header(page)).toBeHidden();
    await page.keyboard.press("f");
    // Perform shows its own bar, with the way out.
    await expect(bar(page).getByRole("button", { name: "Leave Perform" })).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(header(page)).toHaveCount(1);
    await expect(header(page)).toBeHidden();
    await expect(bar(page)).toBeHidden();

    // Showing, it stays showing.
    const { x, y } = await centreOf(page);
    await page.touchscreen.tap(x, y);
    await expect(header(page)).toBeVisible();
    await page.keyboard.press("f");
    await bar(page).getByRole("button", { name: "Leave Perform" }).click();
    await expect(header(page)).toBeVisible();
  });
});

test("Dim dims the page, inverted or not, and is remembered", async ({ page, request }) => {
  const pdf = await uploadPdf(request, PDF_NAME, 2);
  await openRead(page, pdf.id, 2);
  const filter = () => page.locator('.pdf-page[data-page="1"]').evaluate((el) => getComputedStyle(el).filter);
  const dim = page.getByRole("button", { name: "Dim" });
  await expect(pane(page)).not.toHaveClass(/\bdim\b/);
  await expect.poll(filter).not.toContain("brightness");

  await dim.click();
  await expect(dim).toHaveAttribute("aria-pressed", "true");
  await expect(pane(page)).toHaveClass(/\bdim\b/);
  // Inverted by default, and dimmed on top of that.
  await expect.poll(filter).toMatch(/invert.*brightness\(0\.72\)/);

  await page.getByTitle("Invert for practice in the dark").click();
  await expect.poll(filter).toBe("brightness(0.72)");

  // It is a choice for the stand, where its button is: beside the staff in
  // Proof, which has none, the page is not dimmed.
  await folioTab(page, "proof").click();
  await expect(page.locator(".panes.side")).toBeVisible();
  await expect(pane(page)).not.toHaveClass(/\bdim\b/);
  await expect.poll(filter).toBe("none");
  await folioTab(page, "read").click();
  await expect(pane(page)).toHaveClass(/\bdim\b/);

  await page.reload();
  await expect(pdfCanvases(page)).toHaveCount(2, { timeout: 30_000 });
  await expect(pane(page)).toHaveClass(/\bdim\b/);
  await dim.click();
  await expect(pane(page)).not.toHaveClass(/\bdim\b/);
  await expect.poll(filter).toBe("none");
});

test("Half page on the stand turns half a page at a time, and leaving gig mode puts back the stand's choice", async ({
  page,
  request,
}) => {
  const pdf = await uploadPdf(request, PDF_NAME, 3);
  await openRead(page, pdf.id, 3);
  await settlesPast(page, null);
  const half = page.getByRole("button", { name: "Half page" });
  await expect(half).toHaveAttribute("aria-pressed", "false");
  const scrollTop = () => pane(page).evaluate((el) => el.scrollTop);
  const pageHeight = (await page.locator('.pdf-page[data-page="1"]').boundingBox()).height;

  await half.click();
  await expect(half).toHaveAttribute("aria-pressed", "true");
  let stamp = await settleStamp(page);
  const from = await scrollTop();
  await page.keyboard.press("ArrowRight");
  await settlesPast(page, stamp);
  // Half the page and half the gap after it, the step Perform turns by.
  expect(Math.abs((await scrollTop()) - from - (pageHeight + 18) / 2)).toBeLessThanOrEqual(2);

  // Off again: a turn is a whole page.
  await half.click();
  stamp = await settleStamp(page);
  await page.keyboard.press("ArrowRight");
  await settlesPast(page, stamp);
  await expect(pdfHud(page)).toHaveText("2 / 3");

  // Gig mode turns half pages on for itself, and leaving it puts the stand's
  // choice - off - back.
  await page.evaluate(() => {
    Element.prototype.requestFullscreen = () => Promise.reject(new Error("denied"));
  });
  await page.keyboard.press("f");
  await expect(page.getByTitle("Half-page turns")).toHaveAttribute("aria-pressed", "true");
  await page.keyboard.press("Escape");
  await expect(half).toHaveAttribute("aria-pressed", "false");
});

test("back on Read from Practice, the stand opens on the page left", async ({ page, request }) => {
  const pdf = await uploadPdf(request, PDF_NAME, 4);
  await openRead(page, pdf.id, 4);
  await page.keyboard.press("ArrowRight");
  await page.keyboard.press("ArrowRight");
  await expect(pdfHud(page)).toHaveText("3 / 4");
  await folioTab(page, "practice").click();
  await expect(page.locator(".score-progress")).toBeVisible();
  await folioTab(page, "read").click();
  await expect(pdfCanvases(page)).toHaveCount(4, { timeout: 30_000 });
  await expect(pdfHud(page)).toHaveText("3 / 4");
});

test("the page strip turns to the page tapped, and marks it", async ({ page, request }) => {
  const pdf = await uploadPdf(request, PDF_NAME, 4);
  await openRead(page, pdf.id, 4);
  const tiles = page.locator(".strip .tile");
  await expect(tiles).toHaveText(["1", "2", "3", "4"]);
  await expect(tiles.nth(0)).toHaveAttribute("aria-current", "page");
  await page.getByRole("button", { name: "Page 3", exact: true }).click();
  await expect(pdfHud(page)).toHaveText("3 / 4");
  await expect(tiles.nth(2)).toHaveAttribute("aria-current", "page");
  await expect(tiles.nth(0)).not.toHaveAttribute("aria-current", "page");
});

test("walking a setlist, the last page offers the next piece, and opening it keeps the tab", async ({
  page,
  request,
}) => {
  const pdf = await uploadPdf(request, PDF_NAME, 2);
  const xml = await uploadXml(request);
  expect((await request.patch(`/api/scores/${xml.id}`, { data: { title: "Bravo", composer: "C. Composer" } })).ok()).toBe(
    true,
  );
  const set = await (await request.post("/api/setlists", { data: { name: "Stage" } })).json();
  for (const score of [pdf, xml]) {
    expect((await request.post(`/api/setlists/${set.id}/scores`, { data: { score_id: score.id } })).ok()).toBe(true);
  }

  await page.goto(`/#/score/${pdf.id}/read?setlist=${set.id}`);
  await expect(pdfCanvases(page)).toHaveCount(2, { timeout: 30_000 });
  await expect(header(page).locator(".back")).toHaveText("Stage");
  const nextUp = page.locator(".next-up");
  await expect(nextUp).toHaveCount(0);

  await page.keyboard.press("End");
  await expect(pdfHud(page)).toHaveText("2 / 2");
  await expect(nextUp).toBeVisible();
  await expect(nextUp).toContainText("Next up · Stage");
  await expect(nextUp.locator(".next-up-title")).toHaveText("Bravo");
  await expect(nextUp).toContainText("C. Composer");

  await nextUp.getByRole("button", { name: "Open" }).click();
  await expect(page).toHaveURL(new RegExp(`#/score/${xml.id}/read\\?setlist=${set.id}$`));
  await expect(header(page).locator(".title")).toHaveText("Bravo");
  await expect(folioTab(page, "play")).toHaveClass(/\bon\b/);
});

test("the Proof tab counts the bars still to check: the score's own count, then the marks' once they are read", async ({
  page,
}) => {
  const transcription = transcriptionResponse({ warnings: [], confidence: CLEAN_CONFIDENCE });
  await stubScoreApi(page, null);
  await page.route("**/api/scores/1", (route) => route.fulfill({ json: { ...SCORE, bars_to_check: 5 } }));
  await page.goto("/#/score/1/read");
  const proof = folioTab(page, "proof");
  await expect(proof.locator(".count")).toHaveText("5");
  await expect(proof).toHaveAttribute("aria-label", "Proof, 5 bars to check");

  await page.unrouteAll();
  await stubScoreApi(page, transcription);
  await page.route("**/api/scores/1", (route) => route.fulfill({ json: { ...SCORE, bars_to_check: 5 } }));
  await page.route("**/api/scores/1/proof", (route) =>
    route.fulfill({
      json: { ...proofResponse(transcription), counts: { unchecked: 0, to_check: 1, fixed: 0, confirmed: 2, checked: 2 } },
    }),
  );
  await page.reload();
  // Read loads no marks; Proof reads them.
  await expect(proof.locator(".count")).toHaveText("5");
  await proof.click();
  await expect(proof.locator(".count")).toHaveText("1");
  await expect(proof).toHaveAttribute("aria-label", "Proof, 1 bar to check");
});

// A bare score URL is renamed for the tab shown once the view settles; stubbed
// so the test decides when it settles and whether a move is under way.
const TRANSCRIPTION = transcriptionResponse({ warnings: [], confidence: CLEAN_CONFIDENCE });

async function stubPdf(page, id, { transcription = null, hasTranscription = !!transcription, delay = 0 } = {}) {
  const row = { ...SCORE, id, title: `Score ${id}`, has_transcription: hasTranscription };
  await page.route(`**/api/scores/${id}`, (route) => route.fulfill({ json: row }));
  await page.route(`**/api/scores/${id}/file`, (route) => route.fulfill({ body: MIN_PDF, contentType: "application/pdf" }));
  await page.route(`**/api/scores/${id}/transcription/analysis`, (route) => route.fulfill({ json: { extractable: true } }));
  await page.route(`**/api/scores/${id}/proof`, (route) =>
    transcription
      ? route.fulfill({ json: { ...proofResponse(transcription), score_id: id } })
      : route.fulfill({ status: 404, json: { detail: "no transcription for this score" } }),
  );
  await page.route(`**/api/scores/${id}/transcription`, async (route) => {
    if (route.request().method() !== "GET") return route.fallback();
    if (delay) await new Promise((resolve) => setTimeout(resolve, delay));
    if (!transcription) return route.fulfill({ status: 404, json: { detail: "not found" } });
    return route.fulfill({ json: transcription });
  });
  return row;
}

const stubSetlist = (page, id, scores) =>
  page.route(`**/api/setlists/${id}`, (route) =>
    route.fulfill({ json: { id, name: "Stage", scores: scores.map((score, position) => ({ position, score })) } }),
  );

// Holds score 1's transcription lookup until window.__land(), so the view
// settles in the test's next step, before the router hears of a move.
async function holdTranscription(page) {
  await page.addInitScript(() => {
    const real = window.fetch;
    window.__land = null;
    window.fetch = (input, init) => {
      const url = String(input?.url ?? input);
      if (!/\/api\/scores\/1\/transcription$/.test(url) || (init?.method && init.method !== "GET")) return real(input, init);
      return real(input, init)
        .then((response) => response.json())
        .then(
          (json) =>
            new Promise((resolve) => {
              window.__land = () => resolve({ ok: true, status: 200, json: () => Promise.resolve(json) });
            }),
        );
    };
  });
}

test("a bare PDF whose transcription is found late is named for Proof, where it settles, not Read", async ({
  page,
}) => {
  // The row says there is a transcription; the lookup is slow.
  await stubPdf(page, 1, { transcription: TRANSCRIPTION, delay: 1200 });
  await page.goto("/#/metronome");
  await page.evaluate(() => (location.hash = "#/score/1"));
  await expect(page.locator(".pdf-page")).toHaveCount(1, { timeout: 30_000 });
  await expect(page).toHaveURL(/#\/score\/1\/proof$/);
  await expect(folioTab(page, "proof")).toHaveClass(/\bon\b/);
  await expect(page.locator(".panes.side")).toBeVisible();
});

test("walking on from a PDF with no transcription to one with, Read goes on saying what is shown", async ({
  page,
}) => {
  const a = await stubPdf(page, 1);
  const b = await stubPdf(page, 2, { transcription: TRANSCRIPTION });
  await stubSetlist(page, 9, [a, b]);
  await page.goto("/#/score/1?setlist=9");
  await expect(page).toHaveURL(/#\/score\/1\/read\?setlist=9$/);
  await expect(page.locator(".setlist-walk .walk-next")).toBeEnabled();

  await page.keyboard.press("]");
  await expect(page).toHaveURL(/#\/score\/2\/read\?setlist=9$/);
  // Read loads no staff, so nothing moves the view off the page.
  await expect(page.locator(".pdf-page")).toHaveCount(1, { timeout: 30_000 });
  await expect(page.locator(".staff-pane")).toHaveCount(0);
  await expect(folioTab(page, "read")).toHaveClass(/\bon\b/);
  await expect(page.locator(".panes.side")).toHaveCount(0);
  await expect(page.locator(".viewer.stand")).toHaveCount(1);
});

test("a link followed just as the view settles is not pulled back onto the score", async ({ page }) => {
  await stubPdf(page, 1, { transcription: TRANSCRIPTION });
  await holdTranscription(page);
  await page.goto("/#/metronome");
  await page.evaluate(() => (location.hash = "#/score/1"));
  await expect.poll(() => page.evaluate(() => typeof window.__land)).toBe("function");

  // The reader follows a link; in the same moment the lookup lands, so the
  // view settles after the address has moved and before the page hears of it.
  await page.evaluate(() => {
    location.hash = "#/settings";
    window.__land();
  });
  await expect(page.getByRole("heading", { level: 1, name: "Settings" })).toBeVisible();
  await page.waitForTimeout(300);
  await expect(page).toHaveURL(/#\/settings$/);
  await expect(page.locator(".viewer")).toHaveCount(0);
});

test("a move to the score's walk just as its view settles keeps the walk", async ({ page }) => {
  const row = await stubPdf(page, 1, { transcription: TRANSCRIPTION });
  await stubSetlist(page, 9, [row]);
  await holdTranscription(page);
  await page.goto("/#/metronome");
  await page.evaluate(() => (location.hash = "#/score/1"));
  await expect.poll(() => page.evaluate(() => typeof window.__land)).toBe("function");

  // Still this score's bare URL, but a move all the same: renaming now would
  // rename the entry being moved to, and lose the walk it names.
  await page.evaluate(() => {
    location.hash = "#/score/1?setlist=9";
    window.__land();
  });
  await expect(page.locator(".setlist-walk")).toBeVisible();
  await expect(page).toHaveURL(/#\/score\/1\/proof\?setlist=9$/);
});
