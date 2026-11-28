// The score header: the right score when the id changes, failed edits said
// aloud, a score from the trash. Each test purges what it uploaded.
import { expect, test } from "@playwright/test";

import { EDITOR_MUSICXML } from "./fixtures/editor-score.js";
import { METRONOME_MUSICXML, stubMetronomeScore } from "./fixtures/metronome-score.js";
import { emptyTheLibrary, refuseUnlessThrowaway } from "./support/library.js";
import { folioTab, openDetails } from "./support/folio.js";
import { atRest, pdfCanvases as canvases, pdfHud, uploadPdf } from "./support/pdf.js";

const NAME_A = "viewer-header-a.pdf";
const NAME_B = "viewer-header-b.pdf";
const OWN_PATHS = [`Uploads/${NAME_A}`, `Uploads/${NAME_B}`];

const title = (page) => page.locator("header .title");

const upload = (request, name, pages = 2) => uploadPdf(request, name, pages);

test.describe("the score page header", () => {
  test.use({ viewport: { width: 1280, height: 800 } });

  test.beforeEach(async ({ request }) => {
    await refuseUnlessThrowaway(request, { allowed: (s) => OWN_PATHS.includes(s.path) });
    await emptyTheLibrary(request);
  });

  test.afterEach(async ({ request }) => {
    await emptyTheLibrary(request);
  });

  test("a slow answer for the previous score does not replace the one now open", async ({
    page,
    request,
  }) => {
    const a = await upload(request, NAME_A);
    const b = await upload(request, NAME_B);
    let releaseA;
    const aHeld = new Promise((resolve) => (releaseA = resolve));
    await page.route(`**/api/scores/${a.id}`, async (route) => {
      if (route.request().method() !== "GET") return route.fallback();
      await aHeld;
      return route.fallback();
    });
    // The viewer is its own chunk, so it may not have asked for A by the time
    // goto() returns; without the request there is no slow answer to test.
    const aRequested = page.waitForRequest((r) => r.method() === "GET" && r.url().endsWith(`/api/scores/${a.id}`));
    await page.goto(`/#/score/${a.id}`);
    await aRequested;
    await page.evaluate((id) => (location.hash = `#/score/${id}`), b.id);
    await expect(title(page)).toHaveText(b.title);
    await expect(canvases(page)).toHaveCount(2, { timeout: 30_000 });
    releaseA();
    // Long enough for the held answer to arrive and be applied, if it were.
    await page.waitForResponse((r) => r.url().endsWith(`/api/scores/${a.id}`));
    await atRest(page);
    await expect(title(page)).toHaveText(b.title);
  });

  test("an error opening one score is cleared on moving to another", async ({ page, request }) => {
    const b = await upload(request, NAME_B);
    await page.goto("/#/score/999999");
    await expect(page.locator(".viewer > .error")).toBeVisible();
    await page.evaluate((id) => (location.hash = `#/score/${id}`), b.id);
    await expect(title(page)).toHaveText(b.title);
    await expect(page.locator(".viewer > .error")).toHaveCount(0);
    await expect(canvases(page)).toHaveCount(2, { timeout: 30_000 });
  });

  test("a refused header edit says so and leaves the control showing what is stored", async ({
    page,
    request,
  }) => {
    const a = await upload(request, NAME_A);
    const errors = [];
    page.on("pageerror", (e) => errors.push(String(e)));
    await page.goto(`/#/score/${a.id}`);
    await expect(canvases(page)).toHaveCount(2, { timeout: 30_000 });
    await page.route(`**/api/scores/${a.id}`, (route) =>
      route.request().method() === "PATCH"
        ? route.fulfill({ status: 500, json: { detail: "the database is read-only" } })
        : route.fallback(),
    );

    await openDetails(page);
    await page.locator("button.fav").click();
    await expect(page.locator(".edit-error")).toContainText("the database is read-only");
    await expect(page.locator("button.fav")).not.toHaveClass(/\bon\b/);
    await page.locator(".edit-error button").click();
    await expect(page.locator(".edit-error")).toHaveCount(0);

    await page.locator("select.difficulty-select").selectOption("3");
    await expect(page.locator(".edit-error")).toContainText("the database is read-only");
    await expect(page.locator("select.difficulty-select")).toHaveValue("");

    await page.getByRole("button", { name: "+ tags" }).click();
    await page.locator("input.tags-input").fill("kept");
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await expect(page.locator(".edit-error")).toContainText("the database is read-only");
    // The editor stays open with what was typed.
    await expect(page.locator("input.tags-input")).toHaveValue("kept");
    expect(errors).toEqual([]);
  });

  test("a score opened from the trash says so and offers no edits", async ({ page, request }) => {
    const a = await upload(request, NAME_A);
    expect((await request.delete(`/api/scores/${a.id}`)).ok()).toBe(true);
    const errors = [];
    page.on("pageerror", (e) => errors.push(String(e)));
    const writes = [];
    page.on("request", (r) => {
      if (!["GET", "HEAD"].includes(r.method())) writes.push(`${r.method()} ${r.url()}`);
    });
    // Says the PDF has tab to extract, so the Transcribe button is offered.
    await page.route(`**/api/scores/${a.id}/transcription/analysis`, (route) =>
      route.fulfill({ json: { extractable: true, tab_staff_count: 1, page_count: 2, vector: true } }),
    );
    await page.goto(`/#/score/${a.id}`);
    await expect(canvases(page)).toHaveCount(2, { timeout: 30_000 });
    await expect(page.locator(".trash-notice")).toContainText("in the trash");
    await expect(page.locator(".trash-notice")).toContainText("practice on it is not recorded");
    await openDetails(page);
    await expect(page.locator("button.fav")).toBeDisabled();
    await expect(page.getByRole("button", { name: "+ tags" })).toBeDisabled();
    for (const select of await page.locator("header select").all()) await expect(select).toBeDisabled();
    await expect(page.locator("input.tempo-input")).toBeDisabled();
    await expect(page.locator("button.timer")).toBeDisabled();
    // Reading still works, and turning a page tries no write.
    await page.keyboard.press("ArrowRight");
    await expect(pdfHud(page)).toHaveText("2 / 2");
    // Play offers to transcribe, but not here.
    await folioTab(page, "play").click();
    await expect(page.getByRole("button", { name: "Transcribe this PDF" })).toBeDisabled();
    await folioTab(page, "read").click();
    await expect(canvases(page)).toHaveCount(2);
    // A write on leaving would be sent before the library asks for its list.
    const listed = page.waitForResponse((r) => new URL(r.url()).pathname === "/api/scores");
    await page.locator("a.back").click();
    await listed;
    expect(writes).toEqual([]);

    // With a transcription, an edited one at that: nothing edits or reverts it.
    await page.route(`**/api/scores/${a.id}/transcription`, (route) =>
      route.request().method() === "GET"
        ? route.fulfill({
            json: {
              id: 1,
              score_id: a.id,
              format: "musicxml",
              content: EDITOR_MUSICXML,
              source: "edited",
              confidence: null,
              warnings: [],
            },
          })
        : route.fallback(),
    );
    // The row says so too, and no view has been chosen for this score yet.
    await page.route(`**/api/scores/${a.id}`, async (route) => {
      if (route.request().method() !== "GET") return route.fallback();
      const real = await route.fetch();
      await route.fulfill({ response: real, json: { ...(await real.json()), has_transcription: true } });
    });
    await page.evaluate(() => localStorage.removeItem("fermata.layout"));
    await page.goto(`/#/score/${a.id}`);
    await expect(folioTab(page, "proof")).toHaveClass(/\bon\b/);
    await expect(page.getByRole("button", { name: "Edit source", exact: true })).toBeDisabled();
    await expect(page.getByRole("button", { name: "Revert to extracted", exact: true })).toBeDisabled();
    await expect(page.locator(".staff-pane .wrap")).toHaveAttribute("data-editor-available", "false");
    await expect(page.locator(".staff-pane .at-host")).toHaveAttribute("data-score-render-ok", "true", {
      timeout: 30_000,
    });
    await expect(page.getByRole("button", { name: "Edit notes" })).toHaveCount(0);
    expect(writes).toEqual([]);
    expect(errors).toEqual([]);
  });

  test("a score put back from the trash elsewhere offers its edits again once the tab is shown", async ({
    page,
    request,
  }) => {
    const a = await upload(request, NAME_A);
    expect((await request.delete(`/api/scores/${a.id}`)).ok()).toBe(true);
    await page.goto(`/#/score/${a.id}`);
    await expect(canvases(page)).toHaveCount(2, { timeout: 30_000 });
    await expect(page.locator(".trash-notice")).toBeVisible();
    await openDetails(page);
    await expect(page.locator("button.fav")).toBeDisabled();
    let fileRequests = 0;
    page.on("request", (r) => {
      if (new URL(r.url()).pathname === `/api/scores/${a.id}/file`) fileRequests += 1;
    });

    // Another tab puts it back while this one is in the background.
    expect((await request.post(`/api/trash/${a.id}/restore`)).ok()).toBe(true);
    expect(await page.evaluate(() => document.visibilityState)).toBe("visible");
    const reread = page.waitForResponse(
      (r) => r.request().method() === "GET" && new URL(r.url()).pathname === `/api/scores/${a.id}`,
      { timeout: 15_000 },
    );
    await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange", { bubbles: true })));
    await reread;

    await expect(page.locator(".trash-notice")).toHaveCount(0);
    await expect(page.locator("button.fav")).toBeEnabled();
    await expect(page.locator("button.timer")).toBeEnabled();
    await expect(canvases(page)).toHaveCount(2);
    expect(fileRequests).toBe(0);
  });

  test("a native score with an edit, opened from the trash, offers no revert or editing", async ({
    page,
  }) => {
    await stubMetronomeScore(page);
    await page.route("**/api/scores/1", (route) =>
      route.request().method() === "GET"
        ? route.fulfill({
            json: {
              id: 1,
              title: "Metronome test fixture",
              composer: "",
              source: "",
              file_type: "musicxml",
              has_transcription: true,
              favorite: false,
              content_kind: "notation",
              tags: [],
              deleted_at: "2026-01-01 00:00:00",
            },
          })
        : route.fallback(),
    );
    await page.route("**/api/scores/1/transcription", (route) =>
      route.fulfill({
        json: {
          content: METRONOME_MUSICXML,
          format: "musicxml",
          source: "edited",
          updated_at: "2026-01-01T00:00:00",
        },
      }),
    );
    await page.goto("/#/score/1");
    await expect(page.locator(".staff-source")).toHaveAttribute("data-staff-source", "edited", {
      timeout: 30_000,
    });
    await expect(page.locator(".trash-notice")).toContainText("in the trash");
    await expect(page.getByRole("button", { name: "Revert to the file" })).toBeDisabled();
    await expect(page.locator("button.timer")).toBeDisabled();
    await expect(page.locator(".player button.primary")).toBeEnabled({ timeout: 30_000 });
    await expect(page.locator(".wrap[data-editor-available]")).toHaveAttribute("data-editor-available", "false");
    await expect(page.getByRole("button", { name: "Edit notes" })).toHaveCount(0);
  });
});
