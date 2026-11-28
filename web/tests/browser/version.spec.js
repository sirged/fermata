// The build indicator (#119): an always-visible line in the library sidebar
// naming the build, so a stale build can be spotted.
import { expect, test } from "@playwright/test";

const buildTag = (page) => page.locator(".build-tag");

test("the build indicator is on screen without any interaction", async ({ page, request }) => {
  await page.goto("/");
  const tag = buildTag(page);
  await expect(tag).toBeVisible();

  // Against the endpoint's answer: the suite's server has no build args, so
  // this is the "dev" path.
  const body = await (await request.get("/api/version")).json();
  expect(body.commit).toBe("dev");
  expect(body.built).toBe("dev");
  await expect(tag).toHaveText(`v${body.version} (dev)`);
});

test("the indicator needs no hover - it renders in the initial layout", async ({ page }) => {
  // Visible without a hover, which a tablet can't do: nothing here hovers first.
  await page.goto("/");
  await expect(buildTag(page)).toBeVisible();
  const box = await buildTag(page).boundingBox();
  expect(box).not.toBeNull();
  expect(box.width).toBeGreaterThan(0);
  expect(box.height).toBeGreaterThan(0);
});
