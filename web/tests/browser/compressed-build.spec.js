// The server sends the build's brotli or gzip copy as asked. Browsers ask for
// brotli from 127.0.0.1 but gzip alone over plain HTTP elsewhere; test two asks so.
import { expect, test } from "@playwright/test";

const SOUNDFONT = "/soundfont/sonivox.sf2";

/** How each answer from the build came. A stored copy's ETag is strong; gzip
 * made on the fly has a weak one. */
function recordEncodings(page) {
  const seen = new Map();
  page.on("response", async (response) => {
    const { pathname } = new URL(response.url());
    if (pathname !== "/" && pathname !== SOUNDFONT && !/^\/assets\/.+\.(js|mjs|css)$/.test(pathname)) return;
    const headers = await response.allHeaders();
    const encoding = headers["content-encoding"] ?? "identity";
    seen.set(pathname, headers.etag?.startsWith("W/") ? `${encoding} made as sent` : encoding);
  });
  return seen;
}

/** Opens the library, then sounds a string so alphaTab fetches the soundfont;
 * the count moves once the synthesiser has voiced it. Saves nothing. */
async function openTheApp(page) {
  await page.goto("/");
  await expect(page.locator(".build-tag")).toBeVisible();
  await page.goto("/#/settings");
  await page.selectOption(".start select", "guitar-standard");
  await page.locator(".editor .strings li").first().locator("button.play").click();
  await expect(page.locator("section[data-instrument-count]")).toHaveAttribute("data-audition-count", "1", {
    timeout: 30_000,
  });
}

function assets(seen, encoding) {
  return [...seen].filter(([path, sent]) => path.startsWith("/assets/") && sent === encoding);
}

test("the app arrives as the build's brotli copies and still runs", async ({ page }) => {
  const seen = recordEncodings(page);

  await openTheApp(page);

  await expect.poll(() => seen.get("/")).toBe("br");
  await expect.poll(() => seen.get(SOUNDFONT)).toBe("br");
  expect(assets(seen, "br").length).toBeGreaterThan(1);
  // Only a file too small to be worth a copy differs, and it comes as it is.
  expect([...seen].filter(([, sent]) => sent !== "br" && sent !== "identity")).toEqual([]);
});

test("a browser that asks for gzip alone gets the gzip copies and still runs", async ({ browser }) => {
  const context = await browser.newContext({ extraHTTPHeaders: { "Accept-Encoding": "gzip, deflate" } });
  const page = await context.newPage();
  const seen = recordEncodings(page);

  await openTheApp(page);

  await expect.poll(() => seen.get("/")).toBe("gzip");
  await expect.poll(() => seen.get(SOUNDFONT)).toBe("gzip");
  expect(assets(seen, "gzip").length).toBeGreaterThan(1);
  expect([...seen].filter(([, sent]) => sent !== "gzip" && sent !== "identity")).toEqual([]);
  await context.close();
});
