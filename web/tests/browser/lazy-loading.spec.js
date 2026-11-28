// Screens and the audition synthesiser load as their own chunks (lib/screens.js,
// lib/audition.svelte.js): the states while one is on its way, or never arrives.
import { expect, test } from "@playwright/test";

import { stubPlayScore } from "./fixtures/play-score.js";
import { openTab } from "./support/folio.js";
import { refuseUnlessThrowaway } from "./support/library.js";
import { playButton } from "./support/score.js";

const AUDITION_CHUNK = /\/assets\/pitch-playback-[^/]+\.js$/;
const SETTINGS_CHUNK = /\/assets\/Settings-[^/]+\.js$/;

const soundStatus = (page) => page.locator(".sound-status");

/** Holds every audition-chunk request until the returned release() is called. */
async function holdAuditionChunk(page) {
  let release;
  const held = new Promise((resolve) => (release = resolve));
  await page.route(AUDITION_CHUNK, async (route) => {
    await held;
    await route.continue();
  });
  return release;
}

test.beforeEach(async ({ request }) => {
  // These write nothing, but refuse a backend that isn't the throwaway one.
  await refuseUnlessThrowaway(request);
  // An install has one set of instruments, and the chord cards adopt one left
  // behind by an earlier spec - whose range may offer no drill at all.
  for (const instrument of await (await request.get("/api/instruments")).json()) {
    await request.delete(`/api/instruments/${instrument.id}`);
  }
});

test("the ear trainer's Start waits for the sound, and says why", async ({ page }) => {
  const release = await holdAuditionChunk(page);
  await page.goto("/#/ear-training");

  const start = page.locator(".start-drill");
  await expect(start).toBeVisible();
  await expect(start).toBeDisabled();
  await expect(soundStatus(page)).toHaveAttribute("data-sound", "loading");
  await expect(soundStatus(page)).toHaveText("Loading sound…");

  release();
  await expect(start).toBeEnabled({ timeout: 30_000 });
  await expect(soundStatus(page)).toHaveAttribute("data-sound", "ready");
  await expect(soundStatus(page)).toHaveText("");
});

test("the chord cards' Hear it waits for the sound, and says why", async ({ page }) => {
  const release = await holdAuditionChunk(page);
  await page.goto("/#/chords");

  // Starting needs no sound; hearing the chord does.
  await page.locator(".start-drill").click();
  const hear = page.locator(".hear-it");
  await expect(hear).toBeVisible();
  await expect(hear).toBeDisabled();
  await expect(soundStatus(page)).toHaveText("Loading sound…");

  release();
  await expect(hear).toBeEnabled({ timeout: 30_000 });
  await expect(soundStatus(page)).toHaveAttribute("data-sound", "ready");
});

test("the instrument editor's string buttons wait for the sound, and say why", async ({ page }) => {
  const release = await holdAuditionChunk(page);
  await page.goto("/#/settings");
  await page.selectOption(".start select", "guitar-standard");

  const play = page.locator(".editor .strings li button.play");
  await expect(play).toHaveCount(6);
  for (let i = 0; i < 6; i++) await expect(play.nth(i)).toBeDisabled();
  await expect(soundStatus(page)).toHaveText("Loading sound…");

  release();
  for (let i = 0; i < 6; i++) await expect(play.nth(i)).toBeEnabled({ timeout: 30_000 });
  await expect(soundStatus(page)).toHaveAttribute("data-sound", "ready");
});

test("a screen whose chunk does not load offers a reload, and the reload works", async ({ page }) => {
  await page.route(SETTINGS_CHUNK, (route) => route.abort());
  await page.goto("/#/settings");

  const alert = page.getByRole("alert").filter({ hasText: "This page could not be loaded" });
  await expect(alert).toBeVisible();
  const reload = alert.getByRole("button", { name: "Reload" });
  await expect(reload).toBeVisible();
  await expect(page.locator("section[data-instrument-count]")).toHaveCount(0);

  await page.unroute(SETTINGS_CHUNK);
  await reload.click();
  await expect(page.locator("section[data-instrument-count]")).toBeVisible({ timeout: 30_000 });
  await expect(page).toHaveURL(/#\/settings$/);
  await expect(page.getByRole("alert").filter({ hasText: "This page could not be loaded" })).toHaveCount(0);
});

// A PDF's Read tab needs neither the notation renderer nor the sound; Play
// fetches the renderer when it opens, and the sound on the first press of play.
test("Read loads no renderer or sound, and Play's first press fetches the sound and plays", async ({ page }) => {
  await stubPlayScore(page);
  const fetched = [];
  page.on("request", (r) => fetched.push(new URL(r.url()).pathname));
  const heavy = () => fetched.filter((p) => /alphaTab\.core|TabViewer|Bravura|sonivox|\/transcription$/.test(p));

  await page.goto("/#/score/1/read");
  await expect(page.locator("canvas.pdf-page").first()).toBeVisible({ timeout: 30_000 });
  expect(heavy()).toEqual([]);

  await openTab(page, "play");
  await expect(playButton(page)).toBeEnabled({ timeout: 30_000 });
  expect(fetched.some((p) => p.includes("sonivox"))).toBe(false);

  await playButton(page).click();
  await expect(playButton(page)).toHaveText(/Pause/, { timeout: 30_000 });
  expect(fetched.some((p) => p.includes("sonivox"))).toBe(true);
  await playButton(page).click();
});
