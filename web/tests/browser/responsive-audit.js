// Responsive-layout checks shared by specs (#106): no clipping, and every
// control reachable by a real click. Not named *.spec.js, so Playwright never
// collects it.
import { expect } from "@playwright/test";

// Desktop (1280, 1024), portrait tablet on a stand (834, 768) and phone (430).
export const WIDTHS = [1280, 1024, 834, 768, 430];

/** Audits every button/select/input under `selector` for a horizontal page
 * scrollbar and for a control clipped by an ancestor's overflow. Returns, by
 * name, the clipped fraction (0 visible, 1 hidden) of anything over 40% cut. */
export async function clippingAudit(page, selector) {
  return page.evaluate((sel) => {
    function clippedFraction(node) {
      const rect = node.getBoundingClientRect();
      if (rect.width === 0 || rect.height === 0) return 1;
      let visible = { left: rect.left, right: rect.right, top: rect.top, bottom: rect.bottom };
      let ancestor = node.parentElement;
      while (ancestor) {
        const cs = getComputedStyle(ancestor);
        if (cs.overflow !== "visible" || cs.overflowX !== "visible" || cs.overflowY !== "visible") {
          const ar = ancestor.getBoundingClientRect();
          visible = {
            left: Math.max(visible.left, ar.left),
            right: Math.min(visible.right, ar.right),
            top: Math.max(visible.top, ar.top),
            bottom: Math.min(visible.bottom, ar.bottom),
          };
        }
        ancestor = ancestor.parentElement;
      }
      visible.left = Math.max(visible.left, 0);
      visible.top = Math.max(visible.top, 0);
      visible.right = Math.min(visible.right, window.innerWidth);
      visible.bottom = Math.min(visible.bottom, window.innerHeight);
      const visArea = Math.max(0, visible.right - visible.left) * Math.max(0, visible.bottom - visible.top);
      const fullArea = rect.width * rect.height;
      return fullArea === 0 ? 1 : 1 - visArea / fullArea;
    }

    const root = document.querySelector(sel);
    if (!root) return { pageOverflow: 0, clipped: [], rootMissing: true };
    const clipped = [];
    for (const el of root.querySelectorAll("button, select, input")) {
      const frac = clippedFraction(el);
      if (frac > 0.4) {
        clipped.push({ text: (el.textContent || el.tagName).trim().slice(0, 24), clippedFraction: frac });
      }
    }
    return {
      pageOverflow: Math.max(0, document.documentElement.scrollWidth - window.innerWidth),
      clipped,
    };
  }, selector);
}

/** Clicks the way a finger lands: asserts elementFromPoint at the control's
 * centre is the control or inside it, then clicks that point with page.mouse.
 * locator.click() would still fire a control covered by its neighbour. */
export async function tap(page, locator, label) {
  const box = await locator.boundingBox();
  expect(box, `${label}: no bounding box (detached or display:none)`).not.toBeNull();
  const x = box.x + box.width / 2;
  const y = box.y + box.height / 2;
  const handle = await locator.elementHandle();
  const hit = await page.evaluate(
    ({ x, y, el }) => {
      const found = document.elementFromPoint(x, y);
      return !!found && (found === el || el.contains(found) || found.contains(el));
    },
    { x, y, el: handle },
  );
  expect(hit, `${label} is not the real hit-test target at its own center - something else covers it`).toBe(true);
  await page.mouse.click(x, y);
}
