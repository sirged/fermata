// The staff pane's player: what survives a header edit, and what's said when
// the file can't load. Stubbed metronome fixture (score 1).
import { expect, test } from "@playwright/test";

import { METRONOME_MUSICXML_OTHER, stubMetronomeScore } from "./fixtures/metronome-score.js";
import { playButton, scoreHost as host } from "./support/score.js";
import { openDetails } from "./support/folio.js";

const loadError = (page) => page.locator(".wrap > .error");

async function cursorTick(page) {
  return Number(await host(page).getAttribute("data-cursor-tick"));
}

// The header's PATCH answered with whatever the edit asked for, as the server
// would; the stub fixture's own route answers every method with the bare row.
async function stubPatch(page) {
  const row = {
    id: 1,
    title: "Metronome test fixture",
    composer: "",
    source: "",
    file_type: "musicxml",
    has_transcription: false,
    favorite: false,
    content_kind: "notation",
    tags: [],
  };
  await page.route("**/api/scores/1", (route) => {
    if (route.request().method() !== "PATCH") return route.fallback();
    Object.assign(row, route.request().postDataJSON());
    return route.fulfill({ json: { ...row } });
  });
}

test.describe("the score player", () => {
  test("a header edit mid-practice leaves the player playing where it was", async ({ page }) => {
    await stubMetronomeScore(page);
    await stubPatch(page);
    let fileRequests = 0;
    page.on("request", (r) => {
      if (new URL(r.url()).pathname === "/api/scores/1/file") fileRequests += 1;
    });
    await page.goto("/#/score/1");
    await expect(playButton(page)).toBeEnabled({ timeout: 30_000 });
    await expect(host(page)).toHaveAttribute("data-score-render-ok", "true");
    const requestsBefore = fileRequests;

    await page.keyboard.press("ArrowRight");
    await page.keyboard.press("ArrowRight");
    await expect.poll(() => cursorTick(page)).toBeGreaterThan(0);
    await playButton(page).click();
    await expect(playButton(page)).toHaveText(/Pause/);
    const tickPlaying = await cursorTick(page);

    await openDetails(page);
    await page.locator("button.fav").click();
    await expect(page.locator("button.fav")).toHaveClass(/\bon\b/);
    await page.getByRole("button", { name: "+ tags" }).click();
    await page.locator("input.tags-input").fill("warm-up");
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await expect(page.getByRole("button", { name: "warm-up", exact: true })).toBeVisible();

    await expect(playButton(page)).toHaveText(/Pause/);
    expect(await cursorTick(page)).toBeGreaterThanOrEqual(tickPlaying);
    expect(fileRequests).toBe(requestsBefore);
  });

    // Score "first", whose file changes on disk before the favourite lands.
    // Returns each file request's `v`, in order.
  async function stubHashedScore(page) {
    await stubMetronomeScore(page);
    const row = {
      id: 1,
      title: "Metronome test fixture",
      composer: "",
      source: "",
      file_type: "musicxml",
      has_transcription: false,
      favorite: false,
      content_kind: "notation",
      tags: [],
      hash: "first",
    };
    await page.route("**/api/scores/1", (route) => {
      if (route.request().method() === "PATCH") {
        Object.assign(row, route.request().postDataJSON(), { hash: "second" });
      }
      return route.fulfill({ json: { ...row } });
    });
    const versions = [];
    page.on("request", (r) => {
      const url = new URL(r.url());
      if (url.pathname === "/api/scores/1/file") versions.push(url.searchParams.get("v"));
    });
    return versions;
  }

  test("a header edit whose reply carries a new file hash rebuilds the player", async ({ page }) => {
    const versions = await stubHashedScore(page);
    await page.goto("/#/score/1");
    await expect(playButton(page)).toBeEnabled({ timeout: 30_000 });
    expect(versions.length).toBe(1);

    await openDetails(page);
    await page.locator("button.fav").click();
    await expect(page.locator("button.fav")).toHaveClass(/\bon\b/);
    await expect.poll(() => versions.length).toBe(2);
    await expect(playButton(page)).toBeEnabled({ timeout: 30_000 });
    await expect(host(page)).toHaveAttribute("data-score-render-ok", "true");
  });

  test("the file is asked for under its content hash, so a changed file is a new URL", async ({ page }) => {
    const versions = await stubHashedScore(page);
    await page.goto("/#/score/1");
    await expect(playButton(page)).toBeEnabled({ timeout: 30_000 });
    expect(versions).toEqual(["first"]);

    await openDetails(page);
    await page.locator("button.fav").click();
    await expect.poll(() => versions).toEqual(["first", "second"]);
  });

  test("a score whose file is missing says so in plain words", async ({ page }) => {
    await stubMetronomeScore(page);
    await page.route("**/api/scores/1/file", (route) =>
      route.fulfill({ status: 404, json: { detail: "file missing from library" } }),
    );
    await page.goto("/#/score/1");
    await expect(loadError(page)).toHaveText(/can't find this score's file/, { timeout: 30_000 });
    await expect(loadError(page)).not.toContainText("importer");
    await expect(playButton(page)).toBeDisabled();
  });

  test("a file request that never reaches the server says so in plain words", async ({ page }) => {
    await stubMetronomeScore(page);
    await page.route("**/api/scores/1/file", (route) => route.abort("internetdisconnected"));
    await page.goto("/#/score/1");
    await expect(loadError(page)).toHaveText(/Couldn't reach Fermata/, { timeout: 30_000 });
    await expect(loadError(page)).not.toContainText("TypeError");
    // Once the server answers again, Try again loads the file.
    await page.unroute("**/api/scores/1/file");
    await page.getByRole("button", { name: "Try again" }).click();
    await expect(playButton(page)).toBeEnabled({ timeout: 30_000 });
    await expect(loadError(page)).toHaveCount(0);
  });

  test("a file answer arriving after the player moved to another source is dropped", async ({ page }) => {
    await stubMetronomeScore(page);
    // A score with an edit stored: the file is asked for first, then the
    // edit arrives and the player is rebuilt from it.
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
            },
          })
        : route.fallback(),
    );
    let releaseFile;
    const fileHeld = new Promise((resolve) => (releaseFile = resolve));
    let fileAsked;
    const fileSeen = new Promise((resolve) => (fileAsked = resolve));
    // A failure, so a stale answer would put an error on screen if it got
    // through.
    await page.route("**/api/scores/1/file", async (route) => {
      fileAsked();
      await fileHeld;
      return route.abort("internetdisconnected");
    });
    await page.route("**/api/scores/1/transcription", async (route) => {
      await fileSeen;
      return route.fulfill({
        json: {
          content: METRONOME_MUSICXML_OTHER,
          format: "musicxml",
          source: "edited",
          updated_at: "2026-01-01T00:00:00",
        },
      });
    });
    await page.goto("/#/score/1");
    await expect(page.locator(".staff-source")).toHaveAttribute("data-staff-source", "edited", {
      timeout: 30_000,
    });
    await expect(playButton(page)).toBeEnabled({ timeout: 30_000 });
    const answered = page.waitForEvent("requestfailed", (r) => r.url().endsWith("/api/scores/1/file"));
    releaseFile();
    await answered;
    await page.evaluate(
      () => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))),
    );
    await expect(loadError(page)).toHaveCount(0);
    await expect(playButton(page)).toBeEnabled();
  });

  test("the gig HUD's controls show plain text and name their keys once", async ({ page }) => {
    await stubMetronomeScore(page);
    await page.goto("/#/score/1");
    await expect(playButton(page)).toBeEnabled({ timeout: 30_000 });
    await page.keyboard.press("f");
    const hud = page.locator(".gig-hud");
    await expect(hud).toBeVisible();
    const play = hud.locator("button.primary");
    await expect(play).toBeEnabled();
    await expect(play).toHaveText("Play");
    await expect(play).toHaveAttribute("title", "Play or pause (Space)");
    await expect(hud.getByRole("button", { name: "Stop — back to the start", exact: true })).toHaveAttribute(
      "aria-keyshortcuts",
      "Backspace",
    );
    await expect(hud.getByRole("button", { name: "Leave Perform", exact: true })).toHaveAttribute(
      "title",
      "Leave Perform (Esc)",
    );
    expect(await hud.innerText()).not.toContain("((");
  });

    // The browser reports leaving fullscreen a moment after Escape; an F inside
    // that moment must keep gig mode on.
  test("Esc and then F at once leaves gig mode on", async ({ page }) => {
    await stubMetronomeScore(page);
    await page.goto("/#/score/1");
    await expect(playButton(page)).toBeEnabled({ timeout: 30_000 });
    const header = page.locator(".viewer > header");
    const viewerIsFullscreen = () => page.evaluate(() => document.fullscreenElement?.classList.contains("viewer") ?? false);

    for (let round = 0; round < 3; round++) {
      await page.keyboard.press("f");
      await expect.poll(viewerIsFullscreen).toBe(true);
      await expect(header).toHaveCount(0);

      await page.keyboard.press("Escape");
      await page.keyboard.press("f");
      // Once the viewer is fullscreen again, the report that the earlier
      // fullscreen ended has already come and gone.
      await expect.poll(viewerIsFullscreen).toBe(true);
      await expect(header).toHaveCount(0);
      await expect(page.locator(".gig-hud")).toBeVisible();

      await page.keyboard.press("Escape");
      await expect(header).toHaveCount(1);
      await expect.poll(viewerIsFullscreen).toBe(false);
    }
  });

  test("Download MIDI keeps the file's URL alive past the click", async ({ page }) => {
    await stubMetronomeScore(page);
    await page.goto("/#/score/1");
    await expect(playButton(page)).toBeEnabled({ timeout: 30_000 });
    await page.evaluate(() => {
      window.__revoked = [];
      const real = URL.revokeObjectURL.bind(URL);
      URL.revokeObjectURL = (url) => {
        window.__revoked.push(url);
        real(url);
      };
    });
    const download = page.waitForEvent("download");
    await page.getByRole("button", { name: "Download MIDI", exact: true }).click();
    expect((await download).suggestedFilename()).toMatch(/\.mid$/);
    await page.evaluate(() => new Promise((resolve) => setTimeout(resolve, 500)));
    expect(await page.evaluate(() => window.__revoked)).toEqual([]);
    await expect(page.locator(".midi-error")).toHaveCount(0);
  });

  test("Download MIDI says so when no file could be made", async ({ page }) => {
    await stubMetronomeScore(page);
    await page.goto("/#/score/1");
    await expect(playButton(page)).toBeEnabled({ timeout: 30_000 });
    const downloads = [];
    page.on("download", (d) => downloads.push(d));
    // Refusing to construct a Uint8Array during the click makes exportMidi() throw.
    await page.evaluate(() => {
      const Real = Uint8Array;
      window.Uint8Array = new Proxy(Real, {
        construct() {
          throw new Error("no bytes for this test");
        },
      });
      try {
        [...document.querySelectorAll("button")].find((b) => b.textContent.trim() === "Download MIDI").click();
      } finally {
        window.Uint8Array = Real;
      }
    });
    await expect(page.locator(".midi-error")).toContainText("Couldn't turn this score into a MIDI file");
    await expect(page.locator(".midi-error")).toContainText("Trying again won't help");
    expect(downloads).toEqual([]);
  });
});
