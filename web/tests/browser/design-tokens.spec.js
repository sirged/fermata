// The design tokens (src/styles/tokens.css) as resolved: the app theme on
// <html>, each staff theme on the score host, and the palette handed to the renderer.
import { expect, test } from "@playwright/test";

import { SCORE_THEMES, THEME_TOKENS } from "../../src/lib/score-themes.js";
import { playButton } from "./support/score.js";

// The practice theme's colours, for the semantic tokens most of the app uses.
const PRACTICE = {
  "--bg": "#14110e",
  "--bg-raised": "#1a1713",
  "--surface": "#221e19",
  "--line": "#3d362b",
  "--ink": "#f3ecde",
  "--ink-dim": "#bfb4a0",
  "--ink-on-brass": "#241d0f",
  "--brass": "#c9a45c",
  "--brass-bright": "#e6c377",
  "--paper": "#f7f2e6",
  "--caution": "#e8b45c",
  "--danger": "#ce7062",
};

// The forms the renderer's colour parser reads: hex, or comma-separated rgb().
const RENDERER_READABLE = /^(?:#(?:[0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})|rgba?\(\s*\d+\s*,\s*\d+\s*,\s*\d+\s*(?:,\s*[\d.]+\s*)?\))$/i;

const host = (page) => page.locator(".at-host");
const themePicker = (page) => page.locator(".theme-picker");

// Each colour as the browser computes it, so "#000" and "#000000" agree.
function computed(page, colours) {
  return page.evaluate((list) => {
    const probe = document.createElement("i");
    document.body.append(probe);
    const out = list.map((c) => {
      probe.style.color = "";
      probe.style.color = c;
      return getComputedStyle(probe).color;
    });
    probe.remove();
    return out;
  }, colours);
}

// The fills the renderer gave its rectangles, staff lines among them.
const staffFills = (page) =>
  host(page)
    .locator("svg rect[fill]")
    .evaluateAll((rects) => rects.map((r) => r.getAttribute("fill")));

async function openDemo(page) {
  await page.goto("/#/demo");
  await expect(playButton(page)).toBeEnabled({ timeout: 15_000 });
}

// The score host painted in `theme`'s surface, its cursors in its accent, and
// the staff redrawn with its line colour.
async function expectStaffIn(page, theme) {
  await expect(host(page)).toHaveAttribute("data-score-theme", theme);
  const { surface, accent, line } = THEME_TOKENS[theme];
  const [wantSurface, wantAccent, wantLine] = await computed(page, [surface[1], accent[1], line[1]]);
  await expect.poll(() => host(page).evaluate((el) => getComputedStyle(el).backgroundColor)).toBe(wantSurface);
  const [staffAccent] = await tokensOn(host(page), ["--staff-accent"]);
  expect((await computed(page, [staffAccent]))[0], `${theme}: the cursor colour`).toBe(wantAccent);
  await expect.poll(async () => computed(page, await staffFills(page))).toContain(wantLine);
}

function tokensOn(locator, names) {
  return locator.evaluate((el, list) => {
    const style = getComputedStyle(el);
    return list.map((n) => style.getPropertyValue(n).trim());
  }, names);
}

test("the page carries the practice theme, and its semantic tokens resolve to its colours", async ({ page }) => {
  await page.goto("/#/settings");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "practice");

  const names = Object.keys(PRACTICE);
  const raw = await tokensOn(page.locator("html"), names);
  for (const [i, name] of names.entries()) expect(raw[i], `${name} is defined`).not.toBe("");
  // Resolved through var(), the way every component reads them.
  const viaVar = await computed(page, names.map((n) => `var(${n})`));
  const expected = await computed(page, Object.values(PRACTICE));
  expect(Object.fromEntries(names.map((n, i) => [n, viaVar[i]]))).toEqual(
    Object.fromEntries(names.map((n, i) => [n, expected[i]])),
  );
  // And they reach the page itself.
  const bodyBackground = await page.evaluate(() => getComputedStyle(document.body).backgroundColor);
  expect(bodyBackground).toBe((await computed(page, [PRACTICE["--bg"]]))[0]);
});

test("each staff theme hands the renderer colours it can read, and paints the score host in them", async ({ page }) => {
  await openDemo(page);
  // staff_theme is a server setting shared by the whole suite, so the theme
  // this started on is put back at the end.
  const start = await host(page).getAttribute("data-score-theme");
  expect(SCORE_THEMES).toContain(start);

  try {
    for (const theme of SCORE_THEMES) {
      const tokens = THEME_TOKENS[theme];
      const names = Object.values(tokens).map(([name]) => name);
      const fallbacks = Object.values(tokens).map(([, fallback]) => fallback);

      // What render/layout-theme.js reads from <html> must parse for the
      // renderer and match its fallback.
      const values = await tokensOn(page.locator("html"), names);
      for (const [i, name] of names.entries()) {
        expect(values[i], `${theme}: ${name} must be hex or comma rgb() for the renderer`).toMatch(RENDERER_READABLE);
      }
      expect(await computed(page, values), `${theme}: tokens match the renderer's fallbacks`).toEqual(
        await computed(page, fallbacks),
      );

      await themePicker(page).selectOption(theme);
      await expectStaffIn(page, theme);
    }
  } finally {
    await themePicker(page).selectOption(start);
    await expect(host(page)).toHaveAttribute("data-score-theme", start);
  }
});

test("T cycles the staff theme, and the host and the drawn staff follow each one", async ({ page }) => {
  await openDemo(page);
  const start = await host(page).getAttribute("data-score-theme");
  let at = SCORE_THEMES.indexOf(start);
  // Three presses go round the ring and back to where it began.
  for (let i = 0; i < SCORE_THEMES.length; i++) {
    await page.keyboard.press("t");
    at = (at + 1) % SCORE_THEMES.length;
    await expectStaffIn(page, SCORE_THEMES[at]);
  }
  expect(SCORE_THEMES[at]).toBe(start);
});

test("the settings swatches are drawn from each staff theme's own tokens", async ({ page }) => {
  await page.goto("/#/settings");
  const cards = page.locator(".theme-card");
  await expect(cards).toHaveCount(SCORE_THEMES.length);
  for (const [i, theme] of SCORE_THEMES.entries()) {
    const { surface, ink, line } = THEME_TOKENS[theme];
    const want = await computed(page, [surface[1], ink[1], line[1], line[1]]);
    const swatch = cards.nth(i).locator(".swatch");
    const got = await swatch.evaluate((el) => {
      const s = getComputedStyle(el);
      const rule = getComputedStyle(el.querySelector(".swatch-line"));
      return [s.backgroundColor, s.color, s.borderTopColor, rule.backgroundColor];
    });
    expect(got, `${theme}: surface, ink, border and rule`).toEqual(want);
  }
});

test("switching data-theme at runtime redraws the staff and repaints its host from the new theme", async ({ page }) => {
  await openDemo(page);
  const theme = await host(page).getAttribute("data-score-theme");
  // A theme that exists only for this test: every staff theme's line and
  // surface in colours no real theme uses.
  await page.addStyleTag({
    content: `:root[data-theme="token-check"] {
      --score-line: #102030; --score-noir-line: #102030; --score-print-line: #102030;
      --score-surface: #203040; --score-noir-surface: #203040; --score-print-surface: #203040;
    }`,
  });
  const [testLine, testSurface] = await computed(page, ["#102030", "#203040"]);

  await page.evaluate(() => (document.documentElement.dataset.theme = "token-check"));
  await expect.poll(async () => computed(page, await staffFills(page))).toContain(testLine);
  await expect.poll(() => host(page).evaluate((el) => getComputedStyle(el).backgroundColor)).toBe(testSurface);

  // And back: the practice theme's colours return.
  await page.evaluate(() => (document.documentElement.dataset.theme = "practice"));
  await expectStaffIn(page, theme);
  expect(await computed(page, await staffFills(page))).not.toContain(testLine);
});

test("in gig mode's fullscreen the page and the staff still resolve their tokens", async ({ page }) => {
  await openDemo(page);
  const theme = await host(page).getAttribute("data-score-theme");
  await page.keyboard.press("f");
  await expect.poll(() => page.evaluate(() => document.fullscreenElement?.className ?? "")).toContain("viewer");

  const names = Object.keys(PRACTICE);
  const inFullscreen = await page.evaluate((list) => {
    const style = getComputedStyle(document.fullscreenElement);
    return list.map((n) => style.getPropertyValue(n).trim());
  }, names);
  expect(await computed(page, inFullscreen)).toEqual(await computed(page, Object.values(PRACTICE)));
  await expectStaffIn(page, theme);

  await page.keyboard.press("Escape");
  await expect.poll(() => page.evaluate(() => document.fullscreenElement)).toBeNull();
});
