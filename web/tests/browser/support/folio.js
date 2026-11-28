// A piece's folio tabs (Read, Play, Proof, Practice; src/lib/folio.js). They
// are drawn only outside gig mode.
import { expect } from "@playwright/test";

/** The link to one tab: "read", "play", "proof" or "practice". The one on
 * screen carries the class `on`. */
export const folioTab = (page, tab) => page.locator(`.folio-tab[data-tab="${tab}"]`);

// Clicks a tab's link and waits for it to be lit: a tab is a navigation, so
// the view changes a moment after the click.
export async function openTab(page, tab) {
  await folioTab(page, tab).click();
  await expect(folioTab(page, tab)).toHaveClass(/\bon\b/);
}

// Brings up the stand's chrome, if hidden, by a tap mid page. On a touch
// screen the stand opens with the page bare.
export async function showStandChrome(page) {
  await expect(page.locator(".viewer.stand")).toHaveCount(1);
  if (!(await page.locator(".hud").evaluate((el) => el.classList.contains("concealed")))) return;
  const box = await page.locator(".pages").boundingBox();
  await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2);
  await expect(page.locator(".hud")).toBeVisible();
}

/** The button that opens a piece's details row - favourite, tags, kind,
 * key, difficulty, tempo and setlists - under the folio header. */
export const detailsToggle = (page) => page.getByRole("button", { name: "Score details" });

/** Opens the details row, if it is not open already. */
export async function openDetails(page) {
  const toggle = detailsToggle(page);
  // A compact Play's header shows while the score loads, then slides away:
  // wait for the score and ask the switch rather than read its visibility.
  const show = page.getByRole("button", { name: "Show controls" });
  await expect(page.locator(".folio-tab[aria-current='page']")).toBeAttached();
  if (await show.count()) {
    await show.focus();
    await page.keyboard.press("Enter");
    await expect(toggle).toBeVisible();
  }
  if ((await toggle.getAttribute("aria-expanded")) !== "true") await toggle.click();
}
