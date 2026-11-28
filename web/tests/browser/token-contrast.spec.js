// WCAG 2 contrast of tokens drawn on each other, as resolved: text 4.5:1,
// meaningful graphics and control borders 3:1.
import { expect, test } from "@playwright/test";

const LOOKS = ["practice", "paper"];

// [foreground, background...]: each colour drawn over the ones after it, so a
// translucent token is measured as it really shows - over what lies beneath.
const TEXT = [
  ["--ink", "--bg"],
  ["--ink", "--bg-raised"],
  ["--ink", "--surface"],
  ["--ink", "--surface-strong"],
  ["--ink-dim", "--bg"],
  ["--ink-dim", "--bg-raised"],
  ["--ink-dim", "--surface"],
  ["--ink-dim", "--surface-strong"],
  ["--ink-muted", "--bg"],
  ["--ink-muted", "--bg-raised"],
  ["--ink-muted", "--surface"],
  ["--ink-muted", "--surface-strong"],
  ["--ink-on-accent", "--accent"],
  ["--ink-on-accent", "--accent-strong"],
  ["--accent-strong", "--bg"],
  ["--accent-strong", "--bg-raised"],
  ["--caution", "--bg"],
  ["--caution", "--bg-raised"],
  ["--caution", "--surface"],
  ["--danger", "--bg"],
  ["--danger", "--bg-raised"],
  ["--danger", "--surface"],
  ["--chip-on-ink", "--chip-on-bg", "--bg"],
  ["--segment-on-ink", "--segment-on-bg"],
  // Practice, setlists and trainers: a goal's scope and today's day on a
  // card, a chip on a card, and the right answer marked in a drill.
  ["--accent-strong", "--surface"],
  ["--chip-on-ink", "--chip-on-bg", "--surface"],
  ["--accent-strong", "--accent-wash", "--surface"],
  // The proof desk: a line on the page's white where no crop could be cut.
  ["--score-ink-soft", "--pdf-page"],
  // The Play tab: a transport toggle that is on, on the transport's bar, and
  // the bar number on a loop handle's flag, over the staff.
  ["--chip-on-ink", "--chip-on-bg", "--bg-raised"],
  ["--staff-surface", "--staff-accent"],
];

const GRAPHICS = [
  // Where a field or button is.
  ["--control-line", "--bg"],
  ["--control-line", "--bg-raised"],
  ["--control-line", "--surface"],
  // A primary button against the page.
  ["--accent", "--bg"],
  ["--focus-ring", "--bg"],
  ["--focus-ring", "--surface"],
  // A bar's status mark, on its cell.
  ["--status-unchecked", "--surface"],
  ["--status-to-check", "--status-to-check-wash", "--bg"],
  ["--status-fixed", "--surface"],
  ["--status-confirmed", "--surface"],
  ["--status-unchecked", "--bg"],
  ["--status-to-check", "--bg"],
  ["--status-fixed", "--bg"],
  ["--status-confirmed", "--bg"],
  // The current place in the nav.
  ["--nav-on-icon", "--nav-on-wash", "--bg"],
  // An unset favourite star at rest, on its badge, on a score's cover sheet.
  ["--ink-faint", "--badge-bg-soft", "--paper"],
  // A day's practice, and the week's time towards its goal, on their track.
  ["--accent", "--surface-strong"],
  // A piece's bars checked on the proof queue, on their track.
  ["--status-confirmed", "--surface-strong"],
  // The bar asked about, marked on the page and on the reading's staff.
  ["--score-accent", "--pdf-page"],
  ["--score-accent", "--score-surface"],
  ["--score-noir-accent", "--score-noir-surface"],
  ["--score-print-accent", "--score-print-surface"],
  // A loop's handles and the first tap's marker, on the staff.
  ["--staff-accent", "--staff-surface"],
];

// Every pair's ratio in `look`, worked out in the page.
function ratios(page, look, pairs) {
  return page.evaluate(
    ({ look, pairs }) => {
      const host = document.createElement("div");
      host.dataset.theme = look;
      const probe = document.createElement("i");
      host.append(probe);
      document.body.append(host);
      const rgba = (token) => {
        // An undefined token would quietly measure the inherited colour.
        if (!getComputedStyle(host).getPropertyValue(token).trim()) throw new Error(`${token} is not defined in ${look}`);
        probe.style.color = "";
        probe.style.color = `var(${token})`;
        const m = getComputedStyle(probe).color.match(/[\d.]+/g).map(Number);
        return { r: m[0], g: m[1], b: m[2], a: m[3] ?? 1 };
      };
      const over = (top, under) => ({
        r: top.r * top.a + under.r * (1 - top.a),
        g: top.g * top.a + under.g * (1 - top.a),
        b: top.b * top.a + under.b * (1 - top.a),
        a: 1,
      });
      const luminance = ({ r, g, b }) => {
        const lin = (c) => {
          c /= 255;
          return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
        };
        return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
      };
      const out = pairs.map((pair) => {
        // Flatten from the bottom up.
        const colours = pair.map(rgba);
        let backdrop = colours.at(-1);
        for (let i = colours.length - 2; i >= 1; i--) backdrop = over(colours[i], backdrop);
        const front = over(colours[0], backdrop);
        const [hi, lo] = [luminance(front), luminance(backdrop)].sort((x, y) => y - x);
        // Rounded down, so a pair just under its line is never rounded onto it.
        return [pair.join(" on "), Math.floor(((hi + 0.05) / (lo + 0.05)) * 1000) / 1000];
      });
      host.remove();
      return out;
    },
    { look, pairs },
  );
}

for (const look of LOOKS) {
  test(`${look}: text reaches 4.5:1 on every surface it is drawn on`, async ({ page }) => {
    await page.goto("/#/ui");
    const low = (await ratios(page, look, TEXT)).filter(([, ratio]) => ratio < 4.5);
    expect(low, "pairs under 4.5:1").toEqual([]);
  });

  test(`${look}: control borders, status marks and other graphics reach 3:1`, async ({ page }) => {
    await page.goto("/#/ui");
    const low = (await ratios(page, look, GRAPHICS)).filter(([, ratio]) => ratio < 3);
    expect(low, "pairs under 3:1").toEqual([]);
  });
}

// The colour a token resolves to in the page's current look.
const tokenColour = (page, token) =>
  page.evaluate((t) => {
    const probe = document.createElement("i");
    probe.style.color = `var(${t})`;
    document.body.append(probe);
    const colour = getComputedStyle(probe).color;
    probe.remove();
    return colour;
  }, token);

const borderColours = (page, selectors) =>
  page.evaluate((list) => list.map((sel) => getComputedStyle(document.querySelector(sel)).borderTopColor), selectors);

test("fields and the redone library's controls are outlined in the control border, and a screen not yet redone keeps the quieter rule on its plain buttons", async ({ page }) => {
  await page.goto("/#/");
  await expect(page.locator("header.filter-row .search")).toBeVisible();
  await page.locator("button.filters-toggle").click();
  for (const look of LOOKS) {
    await page.evaluate((l) => (document.documentElement.dataset.theme = l), look);
    const field = await tokenColour(page, "--control-line");
    const rule = await tokenColour(page, "--line");
    expect(field, `${look}: the two borders differ, or this proves nothing`).not.toBe(rule);
    // Polled: a button eases its border colour over a moment.
    await expect
      .poll(() => borderColours(page, ["header.filter-row .search", "select.key-filter"]), {
        message: `${look}: the search field and a filter`,
      })
      .toEqual([field, field]);
    await expect
      .poll(() => borderColours(page, ["button.organise-toggle", "button.upload-open"]), {
        message: `${look}: Organise and Upload`,
      })
      .toEqual([field, field]);
  }
  await page.evaluate(() => (document.documentElement.dataset.theme = "practice"));

  // Settings is not redone yet, so its plain buttons keep the rule app.css
  // gives every button.
  await page.goto("/#/settings");
  await expect(page.getByTestId("export-button")).toBeVisible();
  for (const look of LOOKS) {
    await page.evaluate((l) => (document.documentElement.dataset.theme = l), look);
    const rule = await tokenColour(page, "--line");
    await expect
      .poll(() => borderColours(page, ['[data-testid="export-button"]']), { message: `${look}: Export` })
      .toEqual([rule]);
  }
  await page.evaluate(() => (document.documentElement.dataset.theme = "practice"));
});

// An element's text contrast as rendered: its colour faded by its own and its
// ancestors' opacity, over the backgrounds beneath down to the first solid one.
function renderedContrast(locator) {
  return locator.evaluate((el) => {
    const parse = (c) => {
      const m = c.match(/[\d.]+/g).map(Number);
      return { r: m[0], g: m[1], b: m[2], a: m[3] ?? 1 };
    };
    const over = (top, under) => ({
      r: top.r * top.a + under.r * (1 - top.a),
      g: top.g * top.a + under.g * (1 - top.a),
      b: top.b * top.a + under.b * (1 - top.a),
      a: 1,
    });
    const luminance = ({ r, g, b }) => {
      const lin = (c) => {
        c /= 255;
        return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
      };
      return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
    };
    let opacity = 1;
    for (let n = el; n; n = n.parentElement) opacity *= Number(getComputedStyle(n).opacity);
    const layers = [];
    for (let n = el; n; n = n.parentElement) {
      const bg = parse(getComputedStyle(n).backgroundColor);
      if (bg.a > 0) layers.push(bg);
      if (bg.a >= 1) break;
    }
    let backdrop = layers.pop() ?? { r: 255, g: 255, b: 255, a: 1 };
    while (layers.length) backdrop = over(layers.pop(), backdrop);
    const ink = parse(getComputedStyle(el).color);
    const front = over({ ...ink, a: ink.a * opacity }, backdrop);
    const [hi, lo] = [luminance(front), luminance(backdrop)].sort((x, y) => y - x);
    return Math.floor(((hi + 0.05) / (lo + 0.05)) * 1000) / 1000;
  });
}

test("as drawn: a key hint on a primary button reaches 4.5:1 in each look", async ({ page }) => {
  await page.goto("/#/ui");
  for (const look of LOOKS) {
    const hint = page.locator(`[data-gallery="${look}"] .ui-btn.variant-primary .ui-kbd`).first();
    await expect(hint).toBeVisible();
    expect(await renderedContrast(hint), `${look}: the hint on Looks right`).toBeGreaterThanOrEqual(4.5);
  }
});

test("as drawn: the library's build tag reaches 4.5:1 in each look", async ({ page }) => {
  await page.goto("/#/");
  const tag = page.locator(".build-tag");
  await expect(tag).toBeVisible();
  for (const look of LOOKS) {
    await page.evaluate((l) => (document.documentElement.dataset.theme = l), look);
    expect(await renderedContrast(tag), `${look}: the build tag`).toBeGreaterThanOrEqual(4.5);
  }
  await page.evaluate(() => (document.documentElement.dataset.theme = "practice"));
});

test("as drawn: a setlist's Delete reaches 4.5:1 in each look", async ({ page, request }) => {
  const created = await (await request.post("/api/setlists", { data: { name: "Contrast check" } })).json();
  try {
    await page.goto(`/#/setlists/${created.id}`);
    const del = page.locator(".delete-setlist");
    await expect(del).toBeVisible();
    for (const look of LOOKS) {
      await page.evaluate((l) => (document.documentElement.dataset.theme = l), look);
      // Polled: the button eases its colours over a moment.
      await expect.poll(() => renderedContrast(del), { message: `${look}: Delete` }).toBeGreaterThanOrEqual(4.5);
    }
  } finally {
    await request.delete(`/api/setlists/${created.id}`);
  }
});
