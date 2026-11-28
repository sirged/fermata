// The app's look (src/lib/theme.js), a server setting cached on the device for
// first paint. Shared by the suite, so each test that changes it puts practice back.
import { expect, test } from "@playwright/test";

// A few semantic tokens in each look, as tokens.css sets them.
const LOOKS = {
  practice: { "--bg": "#14110e", "--bg-raised": "#1a1713", "--ink": "#f3ecde", "--brass": "#c9a45c", "--line": "#3d362b" },
  paper: { "--bg": "#f4efe6", "--bg-raised": "#fbf8f2", "--ink": "#1f1b16", "--brass": "#a4472a", "--line": "#c2b5a0" },
};

const SCORE_TOKENS = ["--score-surface", "--score-ink", "--score-line", "--score-accent", "--score-noir-surface", "--score-print-ink"];

const lookCard = (page, look) => page.locator(`.look-card[data-look="${look}"]`);

// Each colour as the browser computes it, so "#000" and "rgb(0, 0, 0)" agree.
function computed(page, colours) {
  return page.evaluate((list) => {
    const probe = document.createElement("i");
    document.documentElement.append(probe);
    const out = list.map((c) => {
      probe.style.color = "";
      probe.style.color = c;
      return getComputedStyle(probe).color;
    });
    probe.remove();
    return out;
  }, colours);
}

const tokensOnRoot = (page, names) =>
  page.evaluate((list) => {
    const style = getComputedStyle(document.documentElement);
    return list.map((n) => style.getPropertyValue(n).trim());
  }, names);

const bodyBackground = (page) => page.evaluate(() => getComputedStyle(document.body).backgroundColor);

async function expectLook(page, look) {
  await expect(page.locator("html")).toHaveAttribute("data-theme", look);
  const names = Object.keys(LOOKS[look]);
  expect(await computed(page, await tokensOnRoot(page, names)), `${look}: semantic tokens`).toEqual(
    await computed(page, Object.values(LOOKS[look])),
  );
  expect(await bodyBackground(page)).toBe((await computed(page, [LOOKS[look]["--bg"]]))[0]);
}

async function resetLook(request) {
  await request.put("/api/settings", { data: { app_theme: "practice" } });
}

test.afterEach(async ({ request }) => {
  await resetLook(request);
});

test("Settings offers the two looks, with the practice room on by default", async ({ page }) => {
  await page.goto("/#/settings");
  await expectLook(page, "practice");
  await expect(page.getByRole("heading", { name: "Look" })).toBeVisible();
  await expect(lookCard(page, "practice")).toContainText("Practice room");
  await expect(lookCard(page, "practice")).toContainText("Dark");
  await expect(lookCard(page, "paper")).toContainText("Paper");
  await expect(lookCard(page, "paper")).toContainText("Light");
  await expect(lookCard(page, "practice")).toHaveAttribute("aria-pressed", "true");
  await expect(lookCard(page, "paper")).toHaveAttribute("aria-pressed", "false");
  // Each card's picture is drawn in its own look's tokens.
  const swatches = await page.locator(".look-swatch").evaluateAll((els) => els.map((el) => getComputedStyle(el).backgroundColor));
  expect(swatches).toEqual(await computed(page, [LOOKS.practice["--bg"], LOOKS.paper["--bg"]]));
});

test("choosing Paper turns the page light at once, keeps it on the account, and a reload opens in it", async ({ page, request, browser }) => {
  await page.goto("/#/settings");
  await lookCard(page, "paper").click();
  await expectLook(page, "paper");
  await expect(lookCard(page, "paper")).toHaveAttribute("aria-pressed", "true");
  // The browser's own chrome follows the page.
  await expect(page.locator('meta[name="theme-color"]')).toHaveAttribute("content", LOOKS.paper["--bg"]);

  await expect.poll(async () => (await (await request.get("/api/settings")).json()).app_theme).toBe("paper");

  await page.reload();
  await expectLook(page, "paper");
  await expect(page.locator('meta[name="theme-color"]')).toHaveAttribute("content", LOOKS.paper["--bg"]);

  // Another device - nothing kept locally - takes the look from the account.
  const other = await browser.newContext();
  try {
    const elsewhere = await other.newPage();
    await elsewhere.goto("/#/");
    await expect(elsewhere.locator("html")).toHaveAttribute("data-theme", "paper");
    await expect.poll(() => bodyBackground(elsewhere)).toBe((await computed(page, [LOOKS.paper["--bg"]]))[0]);
  } finally {
    await other.close();
  }

  // And back.
  await page.goto("/#/settings");
  await lookCard(page, "practice").click();
  await expectLook(page, "practice");
  await expect(page.locator('meta[name="theme-color"]')).toHaveAttribute("content", LOOKS.practice["--bg"]);
});

test("a page opens in the saved look before any of the app's own code has run", async ({ page }) => {
  await page.goto("/#/settings");
  await lookCard(page, "paper").click();
  await expectLook(page, "paper");

  // Hold back the app's entry script, so whatever the page looks like now
  // comes from index.html and the stylesheet alone.
  let release;
  const held = new Promise((resolve) => (release = resolve));
  await page.route(/\/assets\/index-[^/]+\.js$/, async (route) => {
    await held;
    await route.continue();
  });
  try {
    await page.reload({ waitUntil: "commit" });
    await expect(page.locator("html")).toHaveAttribute("data-theme", "paper");
    await expect.poll(() => bodyBackground(page)).toBe((await computed(page, [LOOKS.paper["--bg"]]))[0]);
    // The browser's own chrome too, which the meta's written-out colour
    // would otherwise keep dark.
    await expect(page.locator('meta[name="theme-color"]')).toHaveAttribute("content", LOOKS.paper["--bg"]);
    // The app has not mounted: nothing is drawn in #app yet.
    expect(await page.locator("#app").innerHTML()).toBe("");
  } finally {
    release();
  }
  await expect(page.getByRole("heading", { level: 1, name: "Settings" })).toBeVisible();
  await expectLook(page, "paper");
});

// Every value the page's data-theme takes from here on, as it changes.
async function recordLooks(page) {
  await page.addInitScript(() => {
    window.__looks = [];
    new MutationObserver((records) => {
      for (const r of records) {
        if (r.target === document.documentElement) window.__looks.push(r.target.getAttribute("data-theme"));
      }
    }).observe(document, { attributes: true, attributeFilter: ["data-theme"], subtree: true });
  });
}

const looksSeen = (page) => page.evaluate(() => window.__looks);
const keptLook = (page) => page.evaluate(() => localStorage.getItem("fermata.theme"));

// A device that last showed paper, with paper on the account.
async function openOnPaper(page, request) {
  await request.put("/api/settings", { data: { app_theme: "paper" } });
  await page.goto("/#/settings");
  await expectLook(page, "paper");
  expect(await keptLook(page)).toBe("paper");
}

test("while the setting is loading, a paper page stays paper, on screen and on the device", async ({ page, request }) => {
  await openOnPaper(page, request);
  await recordLooks(page);
  let release;
  const held = new Promise((resolve) => (release = resolve));
  await page.route("**/api/settings", async (route) => {
    if (route.request().method() === "GET") await held;
    await route.fallback();
  });
  const isSettingsRead = (r) => new URL(r.url()).pathname === "/api/settings" && r.request().method() === "GET";
  try {
    await page.reload();
    // The app is up while the setting is still on its way.
    await expect(page.getByRole("heading", { level: 1, name: "Settings" })).toBeVisible();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "paper");
    expect(await keptLook(page)).toBe("paper");
  } finally {
    const answered = page.waitForResponse(isSettingsRead);
    release();
    await answered;
  }
  await expectLook(page, "paper");
  expect(await keptLook(page)).toBe("paper");
  // Never anything but paper, from the first change to the last.
  const seen = await looksSeen(page);
  expect(seen.length).toBeGreaterThan(0);
  expect(seen.every((look) => look === "paper"), JSON.stringify(seen)).toBe(true);
});

test("when the setting cannot be loaded, the page keeps the look it opened in", async ({ page, request }) => {
  await openOnPaper(page, request);
  await recordLooks(page);
  await page.route("**/api/settings", (route) =>
    route.request().method() === "GET" ? route.abort() : route.fallback(),
  );
  const refused = page.waitForEvent("requestfailed", (r) => new URL(r.url()).pathname === "/api/settings");
  await page.reload();
  await refused;
  await expect(page.getByRole("heading", { level: 1, name: "Settings" })).toBeVisible();
  await expectLook(page, "paper");
  expect(await keptLook(page)).toBe("paper");
  const seen = await looksSeen(page);
  expect(seen.every((look) => look === "paper"), JSON.stringify(seen)).toBe(true);
});

test("the staff themes are the same whichever look the app is in", async ({ page }) => {
  await page.goto("/#/settings");
  const practice = await tokensOnRoot(page, SCORE_TOKENS);
  await lookCard(page, "paper").click();
  await expectLook(page, "paper");
  expect(await tokensOnRoot(page, SCORE_TOKENS)).toEqual(practice);

  // The demo's staff is painted in its staff theme, not the page's.
  await page.goto("/#/demo");
  const host = page.locator(".at-host");
  await expect(host).toHaveAttribute("data-score-theme", /.+/);
  const theme = await host.getAttribute("data-score-theme");
  const surfaceToken = theme === "parchment" ? "--score-surface" : `--score-${theme}-surface`;
  const [surface] = await tokensOnRoot(page, [surfaceToken]);
  await expect.poll(() => host.evaluate((el) => getComputedStyle(el).backgroundColor)).toBe((await computed(page, [surface]))[0]);
  expect((await computed(page, [surface]))[0]).not.toBe((await computed(page, [LOOKS.paper["--bg"]]))[0]);
});
