// What scripts/check-out-of-band-reads.mjs flags, on fixture trees in a temp
// directory, reads moved into helpers included. A line that must be flagged
// ends in `// expect-flag`; no other may be.
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { expect, test } from "@playwright/test";

import { checkOutOfBandReads } from "../../scripts/check-out-of-band-reads.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const made = [];

test.afterAll(() => {
  for (const dir of made) fs.rmSync(dir, { recursive: true, force: true });
});

// Shaped like the real support/ helpers: polls, a cleanup, an upload that posts
// before it waits, and a poll that reads only inside a retrying block.
const LIBRARY = `import { expect } from "@playwright/test";

export async function scanSettled(request) {
  for (;;) {
    const status = await (await request.get("/api/scan/status")).json();
    if (!status.scanning) return status;
  }
}

export async function emptyTheLibrary(request) {
  await scanSettled(request);
  for (const score of await (await request.get("/api/scores")).json()) {
    await request.delete("/api/scores/" + score.id);
  }
}

export async function uploadScore(request, name) {
  const res = await request.post("/api/upload", { data: name });
  await expect(async () => {
    expect((await request.get("/api/scores")).ok()).toBe(true);
  }).toPass();
  return res;
}

export async function waitForRow(request) {
  await expect(async () => {
    expect((await request.get("/api/scores")).ok()).toBe(true);
  }).toPass();
  await scanSettled(request);
}

export async function pollsOnly(request) {
  await expect.poll(async () => (await request.get("/api/scan/status")).json()).toEqual({});
}
`;

const PAGE = `import { expect } from "@playwright/test";

import { scanSettled as settled, waitForRow } from "./library.js";

export async function clickSave(page) {
  await page.locator("button.save").click();
}

export async function clickThenWait(page) {
  await page.locator("button.save").click();
  await expect(page.locator(".saved")).toBeVisible();
}

export async function clickThenRead(page, request) {
  await clickSave(page);
  await settled(request); // expect-flag
}

export async function clickThenWaitForRow(page, request) {
  await page.locator("button.save").click();
  await waitForRow(request); // expect-flag
}
`;

const spec = (body) => `import { expect, test } from "@playwright/test";\n\n${body}`;

function tree(files) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "fermata-out-of-band-"));
  made.push(dir);
  const all = { "support/library.js": LIBRARY, "support/page.js": PAGE, ...files };
  for (const [name, text] of Object.entries(all)) {
    fs.mkdirSync(path.dirname(path.join(dir, name)), { recursive: true });
    fs.writeFileSync(path.join(dir, name), text);
  }
  const marked = [];
  for (const [name, text] of Object.entries(all)) {
    text.split("\n").forEach((line, i) => {
      if (line.includes("// expect-flag")) marked.push(`${name}:${i + 1}`);
    });
  }
  return { dir, marked: marked.sort() };
}

function expectFlags(files) {
  const { dir, marked } = tree(files);
  const { problems } = checkOutOfBandReads(dir);
  const flagged = problems.map((p) => p.match(/^(.+?:\d+):/)[1]).sort();
  expect(flagged).toEqual(marked);
}

test("a read straight after a click is flagged, and a barrier or a new test clears it", () => {
  expectFlags({
    "inline.spec.js": spec(`test("one", async ({ page, request }) => {
  await request.get("/api/scores");
  await page.locator("button").click();
  await request.get("/api/scores"); // expect-flag
  await expect(page.locator(".done")).toBeVisible();
  await request.get("/api/scores");
  await page.locator("button").click();
  // out-of-band-ok: acknowledged
  await request.get("/api/scores");
});

test("two", async ({ request }) => {
  await request.get("/api/scores");
});
`),
  });
});

test("a call to a support helper that reads is checked like a read", () => {
  expectFlags({
    "helpers.spec.js": spec(`test("status", async ({ page, request }) => {
  await scanSettled(request);
  await page.locator("button").click();
  await scanSettled(request); // expect-flag
});

test("cleanup", async ({ page, request }) => {
  await page.locator("button").click();
  await emptyTheLibrary(request); // expect-flag
});

test("upload", async ({ page, request }) => {
  await page.locator("button").click();
  await uploadScore(request, "a.pdf"); // expect-flag
});

test("after a barrier", async ({ page, request }) => {
  await page.locator("button").click();
  await expect(page.locator(".done")).toBeVisible();
  await scanSettled(request);
  await emptyTheLibrary(request);
});
`),
  });
});

test("a read-only helper added to support/ is checked where it is called", () => {
  expectFlags({
    "support/extra.js": `export async function fetchScores(request) {
  return (await request.get("/api/scores")).json();
}
`,
    "extra.spec.js": spec(`test("new helper", async ({ page, request }) => {
  await page.locator("button").fill("x");
  const scores = await fetchScores(request); // expect-flag
});
`),
  });
});

test("a helper that acts through one helper and reads through another is flagged inside support/", () => {
  // The two flags are in PAGE itself: clickThenRead and clickThenWaitForRow.
  expectFlags({
    "calls.spec.js": spec(`test("calls them", async ({ page, request }) => {
  await clickThenRead(page, request);
  await request.get("/api/scores"); // expect-flag
});
`),
  });
});

test("an aliased import is followed to the helper it names", () => {
  expectFlags({
    "alias.spec.js": spec(`import { clickSave as save } from "./support/page.js";
import { scanSettled as settle } from "./support/library.js";

test("aliased action", async ({ page, request }) => {
  await save(page);
  await request.get("/api/scores"); // expect-flag
});

test("aliased read", async ({ page, request }) => {
  await page.locator("button").click();
  await settle(request); // expect-flag
});
`),
  });
});

test("a helper that ends on a barrier does not clear an earlier action in a spec", () => {
  expectFlags({
    "barrier.spec.js": spec(`test("neutral at the call site", async ({ page, request }) => {
  await page.locator("button").click();
  await clickThenWait(page);
  await request.get("/api/scores"); // expect-flag
});
`),
  });
});

test("a helper that reads only inside a retrying block is not a read", () => {
  // Nor, called from a spec, a barrier: the read after it still follows the
  // click with nothing in the spec itself ordering the two.
  expectFlags({
    "poll.spec.js": spec(`test("polls", async ({ page, request }) => {
  await page.locator("button").click();
  await pollsOnly(request);
  await request.get("/api/scores"); // expect-flag
});
`),
  });
});

test("a spec's own helper is classed like a support one, and only within that spec", () => {
  expectFlags({
    "own.spec.js": spec(`async function stored(request) {
  return (await request.get("/api/scores")).json();
}

const save = async (page) => {
  await page.locator("button.save").click();
};

test("reads", async ({ page, request }) => {
  await stored(request);
  await page.locator("button").click();
  await stored(request); // expect-flag
});

test("acts", async ({ page, request }) => {
  await save(page);
  await request.get("/api/scores"); // expect-flag
});

test("waits", async ({ page, request }) => {
  await save(page);
  await expect(page.locator(".saved")).toBeVisible();
  await stored(request);
});
`),
    "other.spec.js": spec(`test("the same name, defined elsewhere", async ({ page, request }) => {
  await page.locator("button").click();
  await stored(request);
});
`),
  });
});

test("defining a helper runs none of it, and a helper nested in a test is classed too", () => {
  expectFlags({
    "nested.spec.js": spec(`test("nested", async ({ page, request }) => {
  await request.get("/api/scores");
  const settle = async () => {
    await page.locator("button").click();
    await request.get("/api/scores"); // expect-flag
  };
  await request.get("/api/scores");
  await settle();
  await request.get("/api/scores"); // expect-flag
});
`),
  });
});

test("a poll split over two lines is a retrying block", () => {
  expectFlags({
    "split.spec.js": spec(`async function stored(request) {
  return (await request.get("/api/scores")).json();
}

test("split polls", async ({ page, request }) => {
  await page.locator("button").click();
  await expect
    .poll(() => stored(request), { timeout: 1000 })
    .toEqual([]);
  await page.locator("button").click();
  await expect
    .poll(async () => {
      return (await request.get("/api/scores")).json();
    })
    .toEqual([]);
  await stored(request);
});
`),
  });
});

test("a poll on one line ends on that line", () => {
  expectFlags({
    "oneline.spec.js": spec(`test("one line", async ({ page, request }) => {
  await expect.poll(() => page.evaluate(() => 1)).toBe(1);
  await page.locator("button").click();
  await request.get("/api/scores"); // expect-flag
});
`),
  });
});

test("typing into the page is an action, reading a message's type is not", () => {
  expectFlags({
    "type.spec.js": spec(`test("console", async ({ page, request }) => {
  const errors = [];
  page.on("console", (m) => {
    if (m.type() === "error") errors.push(m.text());
  });
  await request.get("/api/scores");
  await page.locator("input").type("12");
  await request.get("/api/scores"); // expect-flag
});
`),
  });
});

test("a bracket in a string or a comment does not end a helper early", () => {
  expectFlags({
    "brackets.spec.js": spec(`async function stored(request) {
  const brace = "}"; // and one in a comment: }
  return (await request.get("/api/scores")).json();
}

test("calls it", async ({ page, request }) => {
  await page.locator("button").click();
  await stored(request); // expect-flag
});
`),
  });
});

test("a bracket miscounted in a regex cannot make a helper swallow the tests after it", () => {
  // Swallowed, the second test's read would follow the first test's click.
  expectFlags({
    "regex.spec.js": spec(`function opens(text) {
  return /\\(/.test(text);
}

test("one", async ({ page }) => {
  await page.locator("button").click();
});

test("two", async ({ request }) => {
  await request.get("/api/scores");
});
`),
  });
});

// Each of these shapes in support/ is checked inside, and, where a call can
// name it, classed where it is called.
const callsAfterClick = (name) =>
  spec(`test("calls it", async ({ page, request }) => {
  await page.locator("button").click();
  await ${name}(page, request); // expect-flag
});
`);

test("a support helper bound to a function expression is checked", () => {
  expectFlags({
    "support/shapes.js": `export const viaFunction = async function (page, request) {
  await page.locator("button").click();
  await request.get("/api/scores"); // expect-flag
};
`,
    "shapes.spec.js": callsAfterClick("viaFunction"),
  });
});

test("the methods of a support object are checked", () => {
  expectFlags({
    "support/shapes.js": `export const api = {
  async save(page, request) {
    await page.locator("button").click();
    await request.get("/api/scores"); // expect-flag
  },
};
`,
  });
});

test("a support arrow helper whose parameters hold a call is checked", () => {
  expectFlags({
    "support/shapes.js": `export const settled = async (page, request, deadline = Date.now() + 1000) => {
  await page.locator("button").click();
  await request.get("/api/scores"); // expect-flag
};
`,
    "shapes.spec.js": callsAfterClick("settled"),
  });
});

test("a support arrow helper whose parameters span lines is checked", () => {
  expectFlags({
    "support/shapes.js": `export const formatted = async (
  page,
  request,
) => {
  await page.locator("button").click();
  await request.get("/api/scores"); // expect-flag
};
`,
    "shapes.spec.js": callsAfterClick("formatted"),
  });
});

test("the real specs' own helpers are classed the way their code reads", () => {
  const { specHelpers } = checkOutOfBandReads(path.join(here, "..", "browser"));
  const own = specHelpers.get("fretboard-trainer.spec.js");
  expect(own?.get("sessionsNow")?.reads, "sessionsNow reads through request.*").toBe(true);
  expect(own?.get("setVisibility")?.end, "setVisibility ends on an action").toBe("action");
});

test("the real support helpers are classed the way their code reads", () => {
  const { helpers } = checkOutOfBandReads(path.join(here, "..", "browser"));
  const fact = (name) => helpers.get(name) ?? null;
  for (const name of ["scanSettled", "scanAndWait", "emptyTheLibrary", "waitForScore", "uploadScore"]) {
    expect(fact(name)?.reads, `${name} reads through request.*`).toBe(true);
  }
  for (const name of ["settledHeadPoint", "selectNote", "setFret", "openEditor", "openScore"]) {
    expect(fact(name)?.end, `${name} ends on a barrier`).toBe("barrier");
    expect(fact(name)?.reads, `${name} reads nothing through request.*`).toBe(false);
  }
});
