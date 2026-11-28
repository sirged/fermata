// Search, favourites, tags, duplicates and thumbnails. Sorts before zz*.spec.js,
// which expect an empty library, so each test purges its rows.
import fs from "node:fs";

import { expect, test } from "@playwright/test";

import { testFixture } from "./support/files.js";
import { emptyTheLibrary, refuseUnlessThrowaway, scores, uploadScore as upload } from "./support/library.js";
import { openDetails } from "./support/folio.js";

const XML_FIXTURE = testFixture("multi-part.musicxml");

// A one-page PDF; `tag` makes the bytes (and so the hash) differ per file.
function buildPdf(tag) {
  const objects = [
    "1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n",
    "2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n",
    "3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]>>endobj\n",
  ];
  let body = `%PDF-1.4\n% ${tag}\n`;
  const offsets = [0];
  for (const obj of objects) {
    offsets.push(body.length);
    body += obj;
  }
  const xrefStart = body.length;
  const total = objects.length + 1;
  let xref = `xref\n0 ${total}\n0000000000 65535 f \n`;
  for (let i = 1; i < total; i++) xref += `${String(offsets[i]).padStart(10, "0")} 00000 n \n`;
  body += xref + `trailer<</Size ${total}/Root 1 0 R>>\nstartxref\n${xrefStart}\n%%EOF`;
  return Buffer.from(body, "utf-8");
}

async function getScore(request, id) {
  const res = await request.get(`/api/scores/${id}`);
  expect(res.ok()).toBe(true);
  return res.json();
}

const cards = (page) => page.locator("a.card");
const cardFor = (page, title) => cards(page).filter({ hasText: title });

test.describe("library basics against the real build", () => {
  test.beforeEach(async ({ request }) => {
    await refuseUnlessThrowaway(request);
  });

  test.afterEach(async ({ request }) => {
    await emptyTheLibrary(request);
  });

  test("search narrows the grid by title and by composer and shows the empty state on a miss", async ({ page, request }) => {
    const a = await upload(request, "Quillfeather Study.pdf", buildPdf("search-a"));
    const b = await upload(request, "Marrowbeam Sketch.pdf", buildPdf("search-b"));
    const patched = await request.patch(`/api/scores/${a.id}`, { data: { composer: "Osric Vandermeer" } });
    expect(patched.ok()).toBe(true);
    expect(b.title).not.toBe(a.title);

    await page.goto("/#/");
    await expect(cards(page)).toHaveCount(2);
    const search = page.getByPlaceholder("Find a score, composer, key or tag…");

    await search.fill(a.title);
    await expect(cards(page)).toHaveCount(1);
    await expect(cards(page).first()).toContainText(a.title);

    await search.fill("");
    await expect(cards(page)).toHaveCount(2);
    await search.fill("Vandermeer");
    await expect(cards(page)).toHaveCount(1);
    await expect(cards(page).first()).toContainText(a.title);

    await search.fill("zzqxj-no-such-score");
    await expect(cards(page)).toHaveCount(0);
    await expect(page.locator(".empty")).toBeVisible();
  });

  test("a favourite toggled on a card survives a reload, reads back from the API and is the only card under the favourites filter", async ({ page, request }) => {
    const a = await upload(request, "Quillfeather Study.pdf", buildPdf("fav-a"));
    const b = await upload(request, "Marrowbeam Sketch.pdf", buildPdf("fav-b"));
    expect(a.favorite).toBeFalsy();

    await page.goto("/#/");
    await expect(cards(page)).toHaveCount(2);
    await cardFor(page, a.title).locator("button.fav").click();
    await expect(cardFor(page, a.title).locator("button.fav")).toHaveClass(/\bon\b/);

    await page.reload();
    await expect(cards(page)).toHaveCount(2);
    await expect(cardFor(page, a.title).locator("button.fav")).toHaveClass(/\bon\b/);
    await expect(cardFor(page, b.title).locator("button.fav")).not.toHaveClass(/\bon\b/);
    expect((await getScore(request, a.id)).favorite).toBe(true);
    expect((await getScore(request, b.id)).favorite).toBeFalsy();

    await page.getByRole("button", { name: /^Favourites/ }).click();
    await expect(cards(page)).toHaveCount(1);
    await expect(cards(page).first()).toContainText(a.title);
  });

  test("a tag added on the score page reads back from the API, filters the grid, and is gone from the API once removed", async ({ page, request }) => {
    const a = await upload(request, "Quillfeather Study.pdf", buildPdf("tag-a"));
    const b = await upload(request, "Marrowbeam Sketch.pdf", buildPdf("tag-b"));

    await page.goto(`/#/score/${a.id}`);
    await openDetails(page);
    await page.getByRole("button", { name: "+ tags" }).click();
    await page.getByPlaceholder("tag, another tag").fill("qzv-orphan-tag-308");
    await page.getByRole("button", { name: "Save" }).click();
    await expect.poll(async () => (await getScore(request, a.id)).tags).toEqual(["qzv-orphan-tag-308"]);
    expect((await getScore(request, b.id)).tags).toEqual([]);

    await page.goto("/#/");
    await expect(cards(page)).toHaveCount(2);
    await page.locator(".tag-cloud .chip", { hasText: "qzv-orphan-tag-308" }).click();
    await expect(cards(page)).toHaveCount(1);
    await expect(cards(page).first()).toContainText(a.title);

    await page.goto(`/#/score/${a.id}`);
    await openDetails(page);
    await page.getByRole("button", { name: /qzv-orphan-tag-308/ }).click();
    await page.getByPlaceholder("tag, another tag").fill("");
    await page.getByRole("button", { name: "Save" }).click();
    await expect.poll(async () => (await getScore(request, a.id)).tags).toEqual([]);

    // No score carries it now, so the library must not offer it as a filter.
    expect((await (await request.get("/api/tags")).json()).map((t) => t.name)).not.toContain(
      "qzv-orphan-tag-308",
    );
    await page.goto("/#/");
    await expect(cards(page)).toHaveCount(2);
    await expect(page.locator(".tag-cloud .chip", { hasText: "qzv-orphan-tag-308" })).toHaveCount(0);
  });

  test("two uploads with identical bytes form one group in the duplicates view, and trashing one drops the group from the view (trashed through the API)",async ({ page, request }) => {
    const bytes = buildPdf("duplicate-bytes");
    const a = await upload(request, "Quillfeather Study.pdf", bytes);
    const b = await upload(request, "Quillfeather Copy.pdf", bytes);
    expect(a.id).not.toBe(b.id);
    expect(a.hash).toBe(b.hash);

    await page.goto("/#/");
    await page.getByRole("button", { name: /Duplicates/ }).click();
    await expect(page.locator(".dupe-group")).toHaveCount(1);
    await expect(page.locator(".dupe-head")).toContainText("2 copies");
    await expect(page.locator(".dupe-path")).toHaveCount(2);
    await expect(page.locator(".dupe-path", { hasText: "Quillfeather Study.pdf" })).toHaveCount(1);
    await expect(page.locator(".dupe-path", { hasText: "Quillfeather Copy.pdf" })).toHaveCount(1);
    const groups = await (await request.get("/api/duplicates")).json();
    expect(groups).toHaveLength(1);
    expect(groups[0].scores.map((s) => s.id).sort()).toEqual([a.id, b.id].sort());

    expect((await request.delete(`/api/scores/${b.id}`)).ok()).toBe(true);
    expect(await (await request.get("/api/duplicates")).json()).toEqual([]);
    await page.reload();
    await page.getByRole("button", { name: /Duplicates/ }).click();
    await expect(page.locator(".dupe-group")).toHaveCount(0);
    await expect(page.locator(".empty")).toContainText("No duplicates found");
  });

  test("a PDF card shows a thumbnail image that the API serves as a PNG", async ({ page, request }) => {
    const pdf = await upload(request, "Quillfeather Study.pdf", buildPdf("thumb-pdf"));

    await page.goto("/#/");
    const img = cardFor(page, pdf.title).locator(".sheet img");
    await expect(img).toHaveCount(1);
    await expect(img).toHaveAttribute("src", `/api/scores/${pdf.id}/thumb`);
    await expect.poll(() => img.evaluate((e) => e.complete && e.naturalWidth > 0)).toBe(true);
    await expect.poll(async () => (await page.request.get(`/api/scores/${pdf.id}/thumb`)).status(), { timeout: 15_000 }).toBe(200);
    const res = await page.request.get(`/api/scores/${pdf.id}/thumb`);
    expect(res.headers()["content-type"]).toContain("image/png");
  });

  test("pinning current behaviour, not a requirement: a MusicXML card has no image and shows the clef placeholder", async ({ page, request }) => {
    const xml = await upload(request, "Tindle Drift.musicxml", fs.readFileSync(XML_FIXTURE));

    await page.goto("/#/");
    const card = cardFor(page, xml.title);
    await expect(card).toHaveCount(1);
    await expect(card.locator(".sheet img")).toHaveCount(0);
    await expect(card.locator(".sheet-icon")).toBeVisible();
    // The server agrees: there is no thumbnail to fetch for it.
    expect((await page.request.get(`/api/scores/${xml.id}/thumb`)).status()).toBe(404);
  });

  test("the duplicates and trash views say they are loading, say so when they fail, and can try again", async ({ page }) => {
    // Each request is held so the moment before it answers can be checked: an
    // empty-state sentence there would claim something unchecked.
    for (const [route, sidebar, errorClass, emptyText] of [
      ["**/api/duplicates", /Duplicates/, ".duplicates-error", "No duplicates found"],
      ["**/api/trash", /Trash/, ".trash-error", "The trash is empty"],
    ]) {
      let release;
      const held = new Promise((resolve) => (release = resolve));
      await page.route(route, async (r) => {
        await held;
        await r.fulfill({ status: 500, json: { detail: "the database is locked" } });
      });
      await page.goto("/#/");
      await page.getByRole("button", { name: sidebar }).click();

      await expect(page.locator(".empty")).toHaveText("Loading…");
      await expect(page.getByText(emptyText)).toHaveCount(0);

      release();
      await expect(page.locator(errorClass)).toContainText("the database is locked");
      await expect(page.getByText(emptyText)).toHaveCount(0);

      await page.unroute(route);
      await page.locator(`${errorClass} button`).click();
      await expect(page.locator(".empty")).toContainText(emptyText);
    }
  });

  test("a favourite, a scan or a move dialog that fails says so instead of failing silently", async ({ page, request }) => {
    const score = await upload(request, "Quillfeather Study.pdf", buildPdf("fail-fav"));
    await page.route("**/api/scores/*", (route) =>
      route.request().method() === "PATCH"
        ? route.fulfill({ status: 500, json: { detail: "the database is locked" } })
        : route.fallback(),
    );
    await page.goto("/#/");
    const fav = cardFor(page, score.title).locator("button.fav");

    await fav.click();
    await expect(page.locator(".notice")).toContainText("the database is locked");
    await expect(fav).not.toHaveClass(/\bon\b/);
    expect((await getScore(request, score.id)).favorite).toBeFalsy();
    await page.locator(".notice-dismiss").click();

    await page.route("**/api/scan", (route) =>
      route.request().method() === "POST"
        ? route.fulfill({ status: 500, json: { detail: "scanning is unavailable" } })
        : route.fallback(),
    );
    await page.getByRole("button", { name: "Scan library" }).click();
    await expect(page.locator(".notice")).toContainText("scanning is unavailable");
    await expect(page.getByRole("button", { name: "Scan library" })).toBeEnabled();

    await page.route("**/api/library/folders", (route) =>
      route.fulfill({ status: 500, json: { detail: "the folders could not be listed" } }),
    );
    await page.locator(".organise-toggle").click();
    await cardFor(page, score.title).click();
    await page.locator(".move-open").click();
    await expect(page.locator(".dialog.move .alert-error")).toContainText(
      "the folders could not be listed",
    );
    await page.locator(".dialog.move .dialog-cancel").click();
  });

  test("the library is empty once every seeded row is trashed and purged", async ({ request }) => {
    expect(await scores(request)).toEqual([]);
    expect(await (await request.get("/api/trash")).json()).toEqual([]);
    expect(await (await request.get("/api/tags")).json()).toEqual([]);
  });
});
