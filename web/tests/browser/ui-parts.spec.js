// The shared parts in src/lib/ui/, through the #/ui gallery in each look; the
// bar strip's arithmetic is in tests/unit/bar-status.spec.js.
import { expect, test } from "@playwright/test";

const LOOKS = ["practice", "paper"];
const panel = (page, look) => page.locator(`[data-gallery="${look}"]`);

test.beforeEach(async ({ page }) => {
  await page.goto("/#/ui");
  await expect(page.getByRole("heading", { level: 1, name: "Parts" })).toBeVisible();
});

test("the gallery draws every part in each look, and is not in the nav", async ({ page }) => {
  for (const look of LOOKS) {
    const p = panel(page, look);
    await expect(p).toHaveAttribute("data-theme", look);
    // The panel is painted in its own look's page colour.
    const [bg, want] = await p.evaluate((el) => {
      const probe = document.createElement("i");
      el.append(probe);
      probe.style.color = getComputedStyle(el).getPropertyValue("--bg");
      const out = [getComputedStyle(el).backgroundColor, getComputedStyle(probe).color];
      probe.remove();
      return out;
    });
    expect(bg, `${look}: panel background`).toBe(want);

    await expect(p.locator(".ui-btn").first()).toBeVisible();
    await expect(p.locator(".ui-btn.variant-primary").first()).toBeVisible();
    await expect(p.locator(".ui-btn.variant-ghost").first()).toBeVisible();
    await expect(p.locator(".ui-icon-btn").first()).toBeVisible();
    await expect(p.getByRole("radiogroup", { name: "View" })).toBeVisible();
    await expect(p.locator(".ui-chip").first()).toBeVisible();
    await expect(p.locator(".ui-card").first()).toBeVisible();
    await expect(p.locator(".ui-status-mark")).not.toHaveCount(0);
    await expect(p.getByRole("toolbar", { name: "Bars" })).toBeVisible();
    await expect(p.locator(".ui-kbd").first()).toBeVisible();
    await expect(p.locator(".icons .ui-icon")).not.toHaveCount(0);
    // Every icon draws something.
    const empty = await p
      .locator(".icons .ui-icon")
      .evaluateAll((svgs) => svgs.filter((s) => s.getBBox().width === 0).map((s) => s.dataset.icon));
    expect(empty).toEqual([]);
  }
  await expect(page.getByRole("navigation", { name: "Main" }).locator('a[href^="#/ui"]')).toHaveCount(0);
  await expect(page.getByRole("main")).toHaveCount(1);
});

test("a status mark pairs a shape with each status and says which it is", async ({ page }) => {
  const marks = panel(page, "paper").locator('.ui-status-mark[role="img"]');
  await expect(marks).toHaveCount(4);
  const seen = await marks.evaluateAll((els) =>
    els.map((el) => [el.dataset.status, el.dataset.shape, el.getAttribute("aria-label"), getComputedStyle(el).color]),
  );
  expect(seen.map(([status, shape, label]) => [status, shape, label])).toEqual([
    ["unchecked", "ring", "Unchecked"],
    ["to_check", "triangle", "To check"],
    ["fixed", "diamond", "Fixed"],
    ["confirmed", "tick", "Confirmed"],
  ]);
  // Four different colours as well as four shapes.
  expect(new Set(seen.map((s) => s[3])).size).toBe(4);
});

for (const look of LOOKS) {
  test(`${look}: the bar strip keeps the current bar in view, reports a chosen bar, and moves by keys`, async ({ page }) => {
    const p = panel(page, look);
    const strip = p.getByRole("toolbar", { name: "Bars" });
    const scroller = strip.locator(".scroller");
    const current = strip.locator('[aria-current="true"]');
    const inView = (bar) =>
      scroller.evaluate((el, n) => {
        const box = el.getBoundingClientRect();
        const cell = el.querySelector(`[data-bar="${n}"]`).getBoundingClientRect();
        return cell.left >= box.left - 0.5 && cell.right <= box.right + 0.5;
      }, bar);

    // The gallery starts on bar 42 of 63, beyond the strip's first screenful.
    await expect(current).toHaveAttribute("data-bar", "42");
    await expect(current).toHaveAccessibleName("Bar 42, unchecked, current");
    await expect.poll(() => inView(42)).toBe(true);
    expect(await scroller.evaluate((el) => el.scrollWidth > el.clientWidth)).toBe(true);

    // A click chooses a bar.
    await strip.locator('[data-bar="44"]').click();
    await expect(p.locator("[data-chosen-bar]")).toHaveAttribute("data-chosen-bar", "44");
    await expect(current).toHaveAttribute("data-bar", "44");

    // A jump far off screen is brought into view.
    await p.getByRole("button", { name: /Next bar to check/ }).click();
    await expect(current).toHaveAttribute("data-bar", "46");
    await strip.locator('[data-bar="46"]').focus();
    await page.keyboard.press("Home");
    await expect(strip.locator('[data-bar="1"]')).toBeFocused();
    await expect.poll(() => inView(1)).toBe(true);
    await page.keyboard.press("End");
    await expect(strip.locator('[data-bar="63"]')).toBeFocused();
    await expect.poll(() => inView(63)).toBe(true);
    await page.keyboard.press("ArrowLeft");
    await page.keyboard.press("PageUp");
    await expect(strip.locator('[data-bar="54"]')).toBeFocused();
    // Only the focused bar is in the tab order.
    await expect(strip.locator('button[tabindex="0"]')).toHaveCount(1);
    await page.keyboard.press("Enter");
    await expect(p.locator("[data-chosen-bar]")).toHaveAttribute("data-chosen-bar", "54");
    await expect(current).toHaveAttribute("data-bar", "54");
  });
}

test("a segmented control is one radio group the arrow keys move through", async ({ page }) => {
  const group = panel(page, "practice").getByRole("radiogroup", { name: "View" });
  await expect(group.getByRole("radio", { name: "Play" })).toHaveAttribute("aria-checked", "true");
  await group.getByRole("radio", { name: "Play" }).focus();
  await page.keyboard.press("ArrowRight");
  await expect(group.getByRole("radio", { name: "Proof" })).toHaveAttribute("aria-checked", "true");
  await expect(group.getByRole("radio", { name: "Proof" })).toBeFocused();
  await page.keyboard.press("ArrowRight");
  await expect(group.getByRole("radio", { name: "Read" })).toHaveAttribute("aria-checked", "true");
  await expect(group.getByRole("radio", { checked: true })).toHaveCount(1);
  await expect(group.locator('[role="radio"][tabindex="0"]')).toHaveCount(1);
});

for (const look of LOOKS) {
  test(`${look}: a dialog takes focus, Esc closes it, and focus goes back to what opened it`, async ({ page }) => {
    const p = panel(page, look);
    const opener = p.getByRole("button", { name: "Open dialog" });
    const dialog = page.getByRole("dialog", { name: "Stop the timer?" }).filter({ visible: true });

    await opener.click();
    await expect(dialog).toBeVisible();
    await expect.poll(() => dialog.evaluate((el) => el.contains(document.activeElement))).toBe(true);
    // Modal: the page behind is inert.
    expect(await page.evaluate(() => document.querySelector("dialog[open]").matches(":modal"))).toBe(true);
    // Drawn in the look it was opened from.
    expect(await dialog.evaluate((el) => el.closest("[data-theme]").dataset.theme)).toBe(look);

    await page.keyboard.press("Escape");
    await expect(dialog).toBeHidden();
    await expect(opener).toBeFocused();
    await expect(p.locator(".closed-with")).toHaveText("Dialog closed");

    // The close button and a tap on the backdrop close it too, the same way.
    await opener.click();
    await expect(dialog).toBeVisible();
    await dialog.getByRole("button", { name: "Close" }).click();
    await expect(dialog).toBeHidden();
    await expect(opener).toBeFocused();

    await opener.click();
    await expect(dialog).toBeVisible();
    const box = await dialog.boundingBox();
    await page.mouse.click(box.x + box.width / 2, Math.max(4, box.y - 20));
    await expect(dialog).toBeHidden();
    await expect(opener).toBeFocused();

    // A button inside that closes it by setting `open` hands focus back too.
    await opener.click();
    await dialog.getByRole("button", { name: "Keep going" }).click();
    await expect(dialog).toBeHidden();
    await expect(opener).toBeFocused();
  });

  test(`${look}: a sheet rises from the bottom edge, takes focus, and Esc hands focus back`, async ({ page }) => {
    const p = panel(page, look);
    const opener = p.getByRole("button", { name: "Open sheet" });
    const sheet = page.getByRole("dialog", { name: "Close session" }).filter({ visible: true });

    await opener.click();
    await expect(sheet).toBeVisible();
    await expect.poll(() => sheet.evaluate((el) => el.contains(document.activeElement))).toBe(true);
    const viewport = page.viewportSize();
    await expect.poll(async () => {
      const box = await sheet.boundingBox();
      return Math.round(box.y + box.height);
    }).toBe(viewport.height);

    await page.keyboard.press("Escape");
    await expect(sheet).toBeHidden();
    await expect(opener).toBeFocused();
    await expect(p.locator(".closed-with")).toHaveText("Sheet closed");
  });

  // A modal dialog removed from the page leaves focus on nothing, so the
  // component must hand it back itself.
  test(`${look}: a sheet taken off the page while open still hands focus back`, async ({ page }) => {
    const p = panel(page, look);
    const opener = p.getByRole("button", { name: "Open sheet" });
    const sheet = page.getByRole("dialog", { name: "Close session" });

    await opener.click();
    await expect(sheet).toBeVisible();
    await expect.poll(() => sheet.evaluate((el) => el.contains(document.activeElement))).toBe(true);
    await sheet.getByRole("button", { name: "Save session" }).click();
    await expect(page.locator("dialog.kind-sheet")).toHaveCount(0);
    await expect(p.locator(".closed-with")).toHaveText("Session saved");
    await expect(opener).toBeFocused();
    // And the page is usable again: nothing is left inert behind a modal.
    await opener.click();
    await expect(sheet).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.locator("dialog.kind-sheet")).toHaveCount(0);
    await expect(opener).toBeFocused();
  });
}
