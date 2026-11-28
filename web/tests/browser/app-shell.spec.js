// The app shell's one nav (bottom bar on a phone, left rail above that) on every
// screen but the viewer, with screens moved over for it; and the trainers hub.
import { expect, test } from "@playwright/test";

import { localDay } from "../../src/lib/practice.js";

const PLACES = ["Library", "Setlists", "Practice", "Trainers", "Proof", "Settings"];

const mainNav = (page) => page.getByRole("navigation", { name: "Main" });
const navLink = (page, name) => mainNav(page).getByRole("link", { name, exact: true });

// The insets a notch, rounded corners and a home indicator take, as the
// browser reports them to env(safe-area-inset-*).
async function safeArea(page, insets) {
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("Emulation.setSafeAreaInsetsOverride", {
    insets: { top: 0, left: 0, bottom: 0, right: 0, ...insets },
  });
}

// A question about a long timer session, left by an earlier page and
// confirmed by the server, so the app asks it on whatever page is open.
async function stageSessionQuestion(page) {
  const seconds = 9 * 3600;
  const check = {
    key: "77:1",
    id: 4343,
    scoreId: 77,
    localDate: localDay(),
    title: null,
    total: seconds,
    unseen: 8 * 3600,
    stored: seconds,
    seen: 3600,
    createdAt: Date.now(),
  };
  await page.addInitScript((c) => localStorage.setItem("fermata.sessionChecks", JSON.stringify([c])), check);
  await page.route(
    (url) => url.pathname === "/api/practice/sessions",
    (route) => {
      if (route.request().method() !== "GET") return route.fallback();
      return route.fulfill({
        json: {
          sessions: [{ id: 4343, score_id: 77, local_date: check.localDate, seconds, started_at: "2026-01-01 00:00:00" }],
        },
      });
    },
  );
}

test.describe("on a phone", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("the nav is a bar along the bottom, an icon and a label for each place, and the library ends above it", async ({ page }) => {
    await page.goto("/#/");
    const nav = mainNav(page);
    await expect(nav).toBeVisible();
    await expect(nav.getByRole("link")).toHaveText(PLACES);
    for (const name of PLACES) await expect(navLink(page, name).locator("svg")).toBeVisible();
    await expect(navLink(page, "Library")).toHaveAttribute("aria-current", "page");

    // Across the full width, on the bottom edge.
    const bar = await nav.boundingBox();
    expect(bar.x).toBe(0);
    expect(bar.width).toBe(390);
    expect(bar.y + bar.height).toBe(844);
    expect(bar.height).toBeGreaterThanOrEqual(56);

    // The library fills the height left above the bar, not the window.
    const layout = await page.locator(".layout").boundingBox();
    expect(layout.y + layout.height).toBeLessThanOrEqual(bar.y + 0.5);
    expect(layout.y + layout.height).toBeGreaterThan(bar.y - 2);
    // And the page itself does not scroll to show what the bar would hide.
    expect(await page.evaluate(() => document.documentElement.scrollHeight)).toBeLessThanOrEqual(844);

    // The page reaches the screen's edges, so the bar's safe-area padding has
    // something to keep clear of.
    await expect(page.locator('meta[name="viewport"]')).toHaveAttribute("content", /viewport-fit=cover/);
    // Measured against the height that is showing, not the largest the
    // browser could show with its toolbar away.
    const screenHeight = await page
      .locator(".app-shell")
      .evaluate((el) => getComputedStyle(el).getPropertyValue("--screen-height"));
    expect(screenHeight).toContain("100dvh");
  });

  test("the bar and the screen keep clear of the home indicator", async ({ page }) => {
    await safeArea(page, { bottom: 34 });
    await page.goto("/#/");
    const bar = await mainNav(page).boundingBox();
    expect(bar.y + bar.height).toBe(844);
    // The bar grows by the inset, and its places sit above it.
    const places = await mainNav(page).locator("ul").boundingBox();
    expect(places.y + places.height).toBeLessThanOrEqual(844 - 34 + 0.5);
    expect(places.height).toBeGreaterThanOrEqual(56);
    const layout = await page.locator(".layout").boundingBox();
    expect(layout.y + layout.height).toBeLessThanOrEqual(bar.y + 0.5);
  });

  test("the session question sits above the bar, not under it", async ({ page }) => {
    await stageSessionQuestion(page);
    await page.goto("/#/");
    const question = page.locator(".session-check");
    await expect(question).toBeVisible({ timeout: 15_000 });
    const box = await question.boundingBox();
    const bar = await mainNav(page).boundingBox();
    expect(box.y + box.height).toBeLessThanOrEqual(bar.y + 0.5);
  });

  test("a page taller than the screen scrolls far enough to show its foot above the bar", async ({ page }) => {
    await page.goto("/#/fretboard");
    await expect(page.locator("h1")).toHaveText("Fret to note");
    await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
    const bar = await mainNav(page).boundingBox();
    const foot = await page.locator(".page").evaluate((el) => {
      const kids = [...el.querySelectorAll("*")].filter((k) => k.getBoundingClientRect().height > 0);
      return Math.max(...kids.map((k) => k.getBoundingClientRect().bottom));
    });
    expect(foot).toBeLessThanOrEqual(bar.y + 0.5);
  });

  test("the small controls a finger aims at are at least 44 px: Settings' own and the bar strip's", async ({ page }) => {
    const atLeast44 = async (locator, label) => {
      const box = await locator.boundingBox();
      expect(box.height, `${label}: height`).toBeGreaterThanOrEqual(44);
      expect(box.width, `${label}: width`).toBeGreaterThanOrEqual(44);
    };
    await page.goto("/#/settings");
    await atLeast44(page.locator(".settings a.back"), "back link");
    for (const sel of [".week-option", ".look-card", ".theme-card"]) await atLeast44(page.locator(sel).first(), sel);

    await page.goto("/#/ui");
    await atLeast44(page.getByRole("toolbar", { name: "Bars" }).first().locator("[data-bar]").first(), "bar");
  });
});

test.describe("on a tablet", () => {
  test.use({ viewport: { width: 1180, height: 820 } });

  test("the nav is a labelled rail down the left, Settings at its foot, and the screen starts beside it", async ({ page }) => {
    await page.goto("/#/");
    const rail = await mainNav(page).boundingBox();
    expect(rail.x).toBe(0);
    expect(rail.y).toBe(0);
    expect(rail.height).toBe(820);
    expect(rail.width).toBeGreaterThanOrEqual(80);
    expect(rail.width).toBeLessThanOrEqual(100);
    for (const name of PLACES) await expect(navLink(page, name)).toBeVisible();
    // The library keeps its own sections for now; they are named apart from the main nav.
    await expect(page.getByRole("navigation", { name: "Library sections" })).toBeVisible();

    const settings = await navLink(page, "Settings").boundingBox();
    const trainers = await navLink(page, "Trainers").boundingBox();
    expect(settings.y).toBeGreaterThan(820 / 2);
    expect(settings.y).toBeGreaterThan(trainers.y + trainers.height + 100);

    // Beside the rail, full height, and nothing pushed off the right.
    const layout = await page.locator(".layout").boundingBox();
    expect(layout.x).toBeGreaterThanOrEqual(rail.x + rail.width - 0.5);
    expect(layout.height).toBe(820);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(1180);
  });

  test("the session question starts beside the rail, not under it", async ({ page }) => {
    // Portrait, where the question spans the width rather than sitting
    // centred well clear of the rail.
    await page.setViewportSize({ width: 768, height: 1024 });
    await stageSessionQuestion(page);
    await page.goto("/#/");
    const question = page.locator(".session-check");
    await expect(question).toBeVisible({ timeout: 15_000 });
    const box = await question.boundingBox();
    const rail = await mainNav(page).boundingBox();
    expect(box.x).toBeGreaterThanOrEqual(rail.x + rail.width - 0.5);
  });

  test("the rail clears a side inset, and the screen beside it the home indicator", async ({ page }) => {
    await safeArea(page, { left: 24, bottom: 20 });
    await page.goto("/#/");
    const rail = await mainNav(page).boundingBox();
    expect(rail.x).toBe(0);
    // Its places start past the inset...
    const library = await navLink(page, "Library").boundingBox();
    expect(library.x).toBeGreaterThanOrEqual(24);
    // ...and the screen past the rail, ending above the home indicator.
    const layout = await page.locator(".layout").boundingBox();
    expect(layout.x).toBeGreaterThanOrEqual(rail.x + rail.width - 0.5);
    expect(rail.width).toBeGreaterThanOrEqual(88 + 24 - 0.5);
    expect(layout.y + layout.height).toBeLessThanOrEqual(820 - 20 + 0.5);
    const settings = await navLink(page, "Settings").boundingBox();
    expect(settings.y + settings.height).toBeLessThanOrEqual(820 - 20 + 0.5);
  });

  test("the viewer's chrome keeps clear of a notch and the home indicator, in a window and in gig mode", async ({ page }) => {
    await safeArea(page, { top: 30, left: 44, right: 44, bottom: 21 });
    await page.goto("/#/demo");
    const header = page.locator(".viewer > header");
    await expect(header).toBeVisible();
    const top = await header.boundingBox();
    expect(top.y).toBeGreaterThanOrEqual(30);
    expect(top.x).toBeGreaterThanOrEqual(44);
    expect(top.x + top.width).toBeLessThanOrEqual(1180 - 44 + 0.5);

    await page.keyboard.press("f");
    const hud = page.locator(".gig-hud");
    await expect(hud).toBeVisible();
    const box = await hud.boundingBox();
    expect(box.y + box.height).toBeLessThanOrEqual(820 - 21 - 18 + 0.5);
    await page.keyboard.press("Escape");
    await expect(header).toBeVisible();
  });

  test("each place in the nav opens its screen and is lit while there", async ({ page }) => {
    await page.goto("/#/");
    const screens = {
      Setlists: { hash: "#/setlists", heading: "Setlists" },
      Practice: { hash: "#/practice", heading: "Practice" },
      Trainers: { hash: "#/trainers", heading: "Trainers" },
      Proof: { hash: "#/proof", heading: "Proof queue" },
      Settings: { hash: "#/settings", heading: "Settings" },
      Library: { hash: "#/", heading: "Library" },
    };
    for (const [name, { hash, heading }] of Object.entries(screens)) {
      await navLink(page, name).click();
      await expect(page).toHaveURL(new RegExp(`${hash.replace(/[/#]/g, "\\$&")}$`));
      await expect(page.getByRole("heading", { level: 1, name: heading, exact: true })).toBeVisible();
      await expect(navLink(page, name)).toHaveAttribute("aria-current", "page");
      await expect(mainNav(page).locator('[aria-current="page"]')).toHaveCount(1);
    }
  });

  test("the score viewer has no nav, in a window or in gig mode, and leaving it brings the nav back", async ({ page }) => {
    await page.goto("/#/");
    await expect(mainNav(page)).toBeVisible();

    await page.goto("/#/demo");
    await expect(page.locator(".viewer")).toBeVisible();
    await expect(page.locator("header .title")).toBeVisible();
    await expect(mainNav(page)).toHaveCount(0);
    // The viewer still has the whole window.
    expect((await page.locator(".viewer").boundingBox()).x).toBe(0);

    await page.keyboard.press("f");
    await expect.poll(() => page.evaluate(() => document.fullscreenElement?.className ?? "")).toContain("viewer");
    await expect(page.locator(".gig-hud")).toBeVisible();
    await expect(mainNav(page)).toHaveCount(0);
    await page.keyboard.press("Escape");
    await expect.poll(() => page.evaluate(() => document.fullscreenElement)).toBeNull();

    await page.locator("a.back").click();
    await expect(mainNav(page)).toBeVisible();
    await expect(navLink(page, "Library")).toHaveAttribute("aria-current", "page");
  });
});

test("the trainers hub links to each trainer, and the trainer it opens is lit as one", async ({ page }) => {
  await page.goto("/#/trainers");
  await expect(page.getByRole("heading", { level: 1, name: "Trainers" })).toBeVisible();
  await expect(page.getByRole("main")).toContainText("Short drills");
  const trainers = {
    metronome: { href: "#/metronome", heading: "Metronome" },
    "ear-training": { href: "#/ear-training", heading: "Hear a note, name it" },
    fretboard: { href: "#/fretboard", heading: "Fret to note" },
    chords: { href: "#/chords", heading: "Chord flash cards" },
  };
  const cards = page.locator(".trainer-card");
  await expect(cards).toHaveCount(Object.keys(trainers).length);

  for (const [id, { href, heading }] of Object.entries(trainers)) {
    const card = page.locator(`.trainer-card[data-trainer="${id}"]`);
    await expect(card).toHaveAttribute("href", href);
    await expect(card).toContainText(heading);
    await card.click();
    await expect(page.getByRole("heading", { level: 1, name: heading })).toBeVisible();
    await expect(navLink(page, "Trainers")).toHaveAttribute("aria-current", "page");
    await page.goBack();
    await expect(page.getByRole("heading", { level: 1, name: "Trainers" })).toBeVisible();
  }
});
