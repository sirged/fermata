// The PDF reader holding on to the right document. Each test purges what it
// uploaded, so the library is empty for the specs after this one.
import fs from "node:fs";
import path from "node:path";

import { expect, test } from "@playwright/test";

import { emptyTheLibrary, refuseUnlessThrowaway } from "./support/library.js";
import { openDetails } from "./support/folio.js";
import {
  atRest,
  expectInView,
  openPdf as openScore,
  pdfCanvases as canvases,
  pdfHud as hud,
  storedPage,
  uploadPdf as upload,
} from "./support/pdf.js";

const NAME_A = "viewer-reader-a.pdf";
const NAME_B = "viewer-reader-b.pdf";
const OWN_PATHS = [`Uploads/${NAME_A}`, `Uploads/${NAME_B}`];

// The score's file, whatever version of it the URL names.
const isFileOf = (id) => (url) => new URL(url).pathname === `/api/scores/${id}/file`;

test.describe("the PDF reader keeps the right document", () => {
  test.use({ viewport: { width: 1280, height: 800 } });

  test.beforeEach(async ({ request }) => {
    await refuseUnlessThrowaway(request, { allowed: (s) => OWN_PATHS.includes(s.path) });
    await emptyTheLibrary(request);
  });

  test.afterEach(async ({ request }) => {
    await emptyTheLibrary(request);
  });

  test("a header edit leaves one set of pages and the page being read", async ({ page, request }) => {
    const score = await upload(request, NAME_A, 4);
    const errors = [];
    page.on("pageerror", (e) => errors.push(String(e)));
    const fileVersions = [];
    page.on("request", (r) => {
      if (isFileOf(score.id)(r.url())) fileVersions.push(new URL(r.url()).searchParams.get("v"));
    });
    await openScore(page, score.id, 4);
    // Asked for under the file's content hash, so a changed file is a new URL.
    expect(fileVersions.length).toBeGreaterThan(0);
    expect(new Set(fileVersions)).toEqual(new Set([score.hash]));
    await page.keyboard.press("ArrowRight");
    await page.keyboard.press("ArrowRight");
    await expect(hud(page)).toHaveText("3 / 4");
    const requestsBefore = fileVersions.length;

    await openDetails(page);
    await page.locator("button.fav").click();
    await expect(page.locator("button.fav")).toHaveClass(/\bon\b/);
    await page.getByRole("button", { name: "+ tags" }).click();
    await page.locator("input.tags-input").fill("one");
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await expect(page.getByRole("button", { name: "one", exact: true })).toBeVisible();
    await atRest(page);

    await expect(canvases(page)).toHaveCount(4);
    await expect(hud(page)).toHaveText("3 / 4");
    await expectInView(page, 3);
    // The document was not fetched again for an edit that did not touch it.
    expect(fileVersions.length).toBe(requestsBefore);
    expect(errors).toEqual([]);
  });

  test("moving straight to another score shows only that score's pages", async ({ page, request }) => {
    const a = await upload(request, NAME_A, 4);
    const b = await upload(request, NAME_B, 2);
    const errors = [];
    page.on("pageerror", (e) => errors.push(String(e)));
    await openScore(page, a.id, 4);
    await page.keyboard.press("ArrowRight");
    await expect(hud(page)).toHaveText("2 / 4");

    // A typed URL or a setlist link: the hash changes on the same page.
    await page.evaluate((id) => (location.hash = `#/score/${id}`), b.id);
    await expect(page.locator("header .title")).toHaveText(b.title);
    await expect(canvases(page)).toHaveCount(2, { timeout: 30_000 });
    await expect(hud(page)).toHaveText("1 / 2");
    await atRest(page);
    await expect(canvases(page)).toHaveCount(2);
    await expect(hud(page)).toHaveText("1 / 2");
    await expectInView(page, 1);

    // And back through history to the first one.
    await page.goBack();
    await expect(page.locator("header .title")).toHaveText(a.title);
    await expect(canvases(page)).toHaveCount(4, { timeout: 30_000 });
    await expect(hud(page)).toHaveText(/ \/ 4$/);
    await atRest(page);
    await expect(canvases(page)).toHaveCount(4);
    expect(errors).toEqual([]);
  });

  test("a page turned just before leaving the score is still stored", async ({ page, request }) => {
    const score = await upload(request, NAME_A, 4);
    await openScore(page, score.id, 4);
    await page.keyboard.press("ArrowRight");
    await page.keyboard.press("ArrowRight");
    await expect(hud(page)).toHaveText("3 / 4");
    // Well inside the write's 1.2s debounce.
    await page.locator("a.back").click();
    await expect(canvases(page)).toHaveCount(0);
    await expect.poll(() => storedPage(request, score.id), { timeout: 10_000 }).toBe(3);
  });

  test("a page turned just before the tab goes away is still stored", async ({ page, request }) => {
    const score = await upload(request, NAME_A, 4);
    await openScore(page, score.id, 4);
    await page.keyboard.press("ArrowRight");
    await expect(hud(page)).toHaveText("2 / 4");
    await page.goto("about:blank");
    await expect.poll(() => storedPage(request, score.id), { timeout: 10_000 }).toBe(2);
  });

  test("a score whose file is missing says so instead of showing a blank pane", async ({ page, request }) => {
    const score = await upload(request, NAME_A, 2);
    const onDisk = path.join(process.env.FERMATA_TEST_LIBRARY_DIR, score.path);
    const errors = [];
    page.on("pageerror", (e) => errors.push(String(e)));
    fs.renameSync(onDisk, `${onDisk}.away`);
    try {
      await page.goto(`/#/score/${score.id}`);
      await expect(page.locator(".load-error")).toContainText("can't find this score's file", {
        timeout: 30_000,
      });
      await expect(page.locator(".hud span").first()).toHaveText("–");
      await expect(page.getByTitle("Next page")).toBeDisabled();
      await expect(canvases(page)).toHaveCount(0);
    } finally {
      fs.renameSync(`${onDisk}.away`, onDisk);
    }
    expect(errors).toEqual([]);
  });

  test("a file request that never reaches the server says so in plain words", async ({ page, request }) => {
    const score = await upload(request, NAME_A, 2);
    await page.route((url) => isFileOf(score.id)(url.href), (route) => route.abort("internetdisconnected"));
    await page.goto(`/#/score/${score.id}`);
    await expect(page.locator(".load-error")).toContainText("Couldn't reach Fermata", { timeout: 30_000 });
  });

  test("a stored page past the end of the file opens on the last page", async ({ page, request }) => {
    const score = await upload(request, NAME_A, 4);
    // The stored value is stubbed rather than written: the server may refuse
    // a page past the end, and this is about what the reader does with one.
    await page.route(`**/api/scores/${score.id}`, async (route) => {
      if (route.request().method() !== "GET") return route.fallback();
      const response = await route.fetch();
      route.fulfill({ response, json: { ...(await response.json()), last_page: 9 } });
    });
    await page.goto(`/#/score/${score.id}`);
    await expect(canvases(page)).toHaveCount(4, { timeout: 30_000 });
    await expect(hud(page)).toHaveText("4 / 4");
    await expectInView(page, 4);
    await atRest(page);
    await expect(hud(page)).toHaveText("4 / 4");
  });

  test("ArrowDown and ArrowUp turn like the side arrows; Home and End go to the ends", async ({
    page,
    request,
  }) => {
    const score = await upload(request, NAME_A, 4);
    await openScore(page, score.id, 4);
    for (const [key, text] of [
      ["ArrowDown", "2 / 4"],
      ["ArrowDown", "3 / 4"],
      ["ArrowUp", "2 / 4"],
      ["End", "4 / 4"],
      ["Home", "1 / 4"],
    ]) {
      await page.keyboard.press(key);
      await expect(hud(page)).toHaveText(text);
      await expectInView(page, Number(text[0]));
    }
  });

  test("Ctrl, Alt and Meta presses are left to the browser; Shift+Space turns back", async ({
    page,
    request,
  }) => {
    const score = await upload(request, NAME_A, 4);
    await openScore(page, score.id, 4);
    await page.keyboard.press("ArrowRight");
    await page.keyboard.press("ArrowRight");
    await expect(hud(page)).toHaveText("3 / 4");
    // Dispatched rather than pressed: a real Alt+Left would leave the page.
    for (const mod of ["altKey", "ctrlKey", "metaKey"]) {
      for (const key of ["ArrowLeft", "ArrowRight", " ", "PageDown"]) {
        const prevented = await page.evaluate(
          ([k, m]) => {
            const ev = new KeyboardEvent("keydown", { key: k, [m]: true, bubbles: true, cancelable: true });
            window.dispatchEvent(ev);
            return ev.defaultPrevented;
          },
          [key, mod],
        );
        expect(prevented, `${mod} + ${JSON.stringify(key)}`).toBe(false);
      }
    }
    await atRest(page);
    await expect(hud(page)).toHaveText("3 / 4");
    await page.keyboard.press("Shift+Space");
    await expect(hud(page)).toHaveText("2 / 4");
    await page.keyboard.press("Shift+ArrowRight");
    await atRest(page);
    await expect(hud(page)).toHaveText("2 / 4");
  });

  test("keys typed into an editable element neither turn the page nor open gig mode", async ({
    page,
    request,
  }) => {
    const score = await upload(request, NAME_A, 4);
    await openScore(page, score.id, 4);
    await page.evaluate(() => {
      const el = document.createElement("div");
      el.contentEditable = "true";
      el.id = "editable-probe";
      el.textContent = "x";
      document.body.appendChild(el);
    });
    await page.locator("#editable-probe").focus();
    await page.keyboard.press("ArrowRight");
    await page.keyboard.press("f");
    await atRest(page);
    await expect(hud(page)).toHaveText("1 / 4");
    await expect(page.locator("header")).toBeVisible();
    await page.locator("#editable-probe").evaluate((el) => el.blur());
    await page.keyboard.press("ArrowRight");
    await expect(hud(page)).toHaveText("2 / 4");
  });

  test("in the Paper look the stand is light and the page as printed until the reader picks dark", async ({
    page,
    request,
  }) => {
    const score = await upload(request, NAME_A, 2);
    await page.route("**/api/settings", async (route) => {
      if (route.request().method() !== "GET") return route.fallback();
      const real = await route.fetch();
      await route.fulfill({ response: real, json: { ...(await real.json()), app_theme: "paper" } });
    });
    const stand = page.locator(".viewer.stand");
    await openScore(page, score.id, 2);
    await expect(stand).toHaveAttribute("data-theme", "paper");
    await expect(page.locator(".pages")).not.toHaveClass(/\bdark\b/);

    await page.getByTitle("Dark stand").click();
    await expect(stand).toHaveAttribute("data-theme", "practice");
    await expect(page.locator(".pages")).toHaveClass(/\bdark\b/);

    await page.reload();
    await expect(canvases(page)).toHaveCount(2, { timeout: 30_000 });
    await expect(stand).toHaveAttribute("data-theme", "practice");
    await expect(page.locator(".pages")).toHaveClass(/\bdark\b/);
  });

  test("turning the inversion off is remembered on the next visit", async ({ page, request }) => {
    const score = await upload(request, NAME_A, 2);
    const invert = page.getByTitle("Invert for practice in the dark");
    await openScore(page, score.id, 2);
    await expect(page.locator(".pages")).toHaveClass(/\bdark\b/);
    await invert.click();
    await expect(page.locator(".pages")).not.toHaveClass(/\bdark\b/);

    await page.goto("/#/");
    await page.reload();
    await openScore(page, score.id, 2);
    await expect(page.locator(".pages")).not.toHaveClass(/\bdark\b/);

    await invert.click();
    await expect(page.locator(".pages")).toHaveClass(/\bdark\b/);
    await page.reload();
    await expect(canvases(page)).toHaveCount(2, { timeout: 30_000 });
    await expect(page.locator(".pages")).toHaveClass(/\bdark\b/);
  });
});
