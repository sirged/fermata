// What scripts/check-colours.mjs flags, on fixture trees in a temp directory. A
// line that must be flagged carries `expect-flag` in a comment; no other may be.
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { expect, test } from "@playwright/test";

import { ALLOWED, checkColours, TOKENS_FILE } from "../../scripts/check-colours.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const webRoot = path.join(here, "..", "..");
const made = [];

test.afterAll(() => {
  for (const dir of made) fs.rmSync(dir, { recursive: true, force: true });
});

function tree(files) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "fermata-colours-"));
  made.push(root);
  for (const [rel, text] of Object.entries(files)) {
    fs.mkdirSync(path.dirname(path.join(root, rel)), { recursive: true });
    fs.writeFileSync(path.join(root, rel), text);
  }
  return root;
}

// "file:line" for every line carrying the marker.
function marked(files) {
  const out = [];
  for (const [rel, text] of Object.entries(files)) {
    text.split("\n").forEach((line, i) => {
      if (line.includes("expect-flag")) out.push(`${rel}:${i + 1}`);
    });
  }
  return out.sort();
}

// "file:line" for every problem the check reported against a line.
function flagged(problems) {
  return [...new Set(problems.map((p) => p.match(/^([^:]+:\d+):/)?.[1]).filter(Boolean))].sort();
}

const TOKENS = `:root {
  --palette-a: #16130e;
  --palette-b: rgba(0, 0, 0, 0.5);
}

:root,
[data-theme="practice"] {
  --bg: var(--palette-a);
  --ink: var(--palette-a);
}
`;

const COMPONENT = `<script>
  // See #123: a reference in a comment, not a colour; nor is rgb(1, 2, 3) here.
  /* #fff in a block comment */
  const swatch = "#c9a45c"; // expect-flag
  const status = "red";
  const medal = "gold";
  const label = "White on black";
  const note = "see #123 for the details";
  const link = "https://example.org/page#fade";
  const target = document.querySelector("#add");
  const near = target.closest("#bad");
  const tokenised = \`background:var(--ink)\`;
  const raw = \`border: 1px solid #333\`; // expect-flag
  const named = \`color: white\`; // expect-flag
  const mixed = "color-mix(in srgb, red 50%, transparent)"; // expect-flag
  const mixedCss = \`background: color-mix(in srgb, var(--ink) 50%, gold)\`; // expect-flag
  const fromToken = "color-mix(in srgb, var(--ink) 50%, transparent)";
  const shade = "rgba(0, 0, 0, 0.5)"; // expect-flag
  const icon = "data:image/svg+xml,<svg fill='%23fff'/>"; // expect-flag
  const primitive = "var(--palette-a)"; // expect-flag
</script>

<p style="color: red">Visible text #123 and &#8212; are not colours.</p> <!-- expect-flag -->
<a href="#add" title="Item #123" aria-label="Step #1000" id="fade" data-tone="#ffffff">a</a>
<a href={"#add"} title={"Item #123"}>b</a>
<svg><rect fill="#abc" stroke="currentColor" /></svg> <!-- expect-flag -->
<svg><use href="#bad" /><path fill="url(#ace)" /></svg>
<img src="data:image/svg+xml,%3Csvg fill='%23abc'/%3E" alt="#123" /> <!-- expect-flag -->
<span style:color="blue"></span> <!-- expect-flag -->
<span style={\`width:\${10}px; color:var(--ink)\`}></span>

<style>
  /* #c9a45c in a comment */
  #add,
  #bad {
    color: var(--ink);
    background: transparent;
    border-color: currentColor;
    white-space: nowrap;
    transition: background 0.15s, color 0.15s;
  }

  .a {
    color: #241d0f; /* expect-flag */
    background: rgba(32, 27, 19, 0.92); /* expect-flag */
    outline-color: rebeccapurple; /* expect-flag */
    fill: hsl(40 50% 50%); /* expect-flag */
    border-color: CanvasText; /* expect-flag */
    background-color: ButtonFace; /* expect-flag */
    mask: url("data:image/svg+xml,<svg fill='%23000'/>"); /* expect-flag */
    color: var(--palette-a); /* expect-flag */
    fill: url(#ace);
  }

  .b {
    box-shadow:
      0 2px 4px var(--shadow),
      0 10px 24px rgba(0, 0, 0, 0.35); /* expect-flag */
    background: linear-gradient(var(--ink), transparent);
    color: rgb(from var(--ink) r g b / 50%);
    border-color: rgba(var(--ink-rgb), 0.5);
    outline-color: rgba(0, 0, 0, var(--alpha)); /* expect-flag */
    border-color: oklch(70% 0.1 80); /* expect-flag */
    caret-color: color-mix(in srgb, var(--ink) 40%, red); /* expect-flag */
  }

  @media (max-width: 600px) {
    .c {
      background: Black; /* expect-flag */
    }
  }
</style>
`;

const STYLESHEET = `/* #000 in a comment */
.d {
  color: var(--ink);
  background: #000; /* expect-flag */
}
`;

const MODULE = `// See #456 and #abc: references in a comment, not colours.
export const THEME = {
  surface: ["--score-surface", "#f7f2e6"], // expect-flag
  name: "noir",
};
export const pattern = /^['"]|['"]$/g;
export const later = "#c96a5c"; // expect-flag
`;

const TYPED = `export const accent: string = "#e6c377"; // expect-flag
export function pick(kind: "red" | "gold"): string {
  return kind;
}
`;

const PAGE = `<!doctype html>
<html lang="en">
  <head>
    <meta name="theme-color" content="#16130e" /> <!-- expect-flag -->
    <link rel="icon" href="/icon.png#abc" />
  </head>
  <body></body>
</html>
`;

test("flags raw colours and primitives where they take effect, and not ids, links, references, words or comments", () => {
  const files = {
    [TOKENS_FILE]: TOKENS,
    "src/lib/Component.svelte": COMPONENT,
    "src/app.css": STYLESHEET,
    "src/lib/themes.js": MODULE,
    "src/lib/typed.ts": TYPED,
    "index.html": PAGE,
  };
  const { problems } = checkColours(tree(files), { allowed: {} });
  expect(flagged(problems)).toEqual(marked(files));
});

test("a raw colour added to a clean tree fails the check, and taking it out again passes", () => {
  const clean = `<style>\n  .a {\n    color: var(--ink);\n  }\n</style>\n`;
  const root = tree({ [TOKENS_FILE]: TOKENS, "src/lib/A.svelte": clean });
  expect(checkColours(root, { allowed: {} }).problems).toEqual([]);

  fs.writeFileSync(path.join(root, "src/lib/A.svelte"), clean.replace("var(--ink)", "#f0e8d6"));
  expect(checkColours(root, { allowed: {} }).problems).toEqual([
    `src/lib/A.svelte:3: raw colour #f0e8d6 - use a token from ${TOKENS_FILE}`,
  ]);
});

test("an allowlisted file passes at exactly its count, and fails above it, below it, or when it is gone", () => {
  const module = (n) => `export const F = [${Array.from({ length: n }, () => '"#ffffff"').join(", ")}];\n`;
  const allowed = { "src/lib/fallbacks.js": { count: 2, reason: "a parser that cannot read tokens" } };

  const exact = tree({ [TOKENS_FILE]: TOKENS, "src/lib/fallbacks.js": module(2) });
  expect(checkColours(exact, { allowed }).problems).toEqual([]);

  const more = tree({ [TOKENS_FILE]: TOKENS, "src/lib/fallbacks.js": module(3) });
  const moreProblems = checkColours(more, { allowed }).problems;
  expect(moreProblems[0]).toContain("src/lib/fallbacks.js: 3 raw colour(s), but the allowlist");
  expect(moreProblems[0]).toContain("expects 2");

  const fewer = tree({ [TOKENS_FILE]: TOKENS, "src/lib/fallbacks.js": module(1) });
  expect(checkColours(fewer, { allowed }).problems[0]).toContain("1 raw colour(s), but the allowlist");

  const gone = tree({ [TOKENS_FILE]: TOKENS });
  expect(checkColours(gone, { allowed }).problems).toEqual([
    "src/lib/fallbacks.js: listed in the colour allowlist but not found",
  ]);
});

test("the manifest and the theme-color meta are checked, and must match the token they copy", () => {
  const manifest = (c) => JSON.stringify({ name: "x", background_color: c, theme_color: c }, null, 2);
  const meta = (c) => `<!doctype html>\n<html>\n  <head>\n    <meta name="theme-color" content="${c}" />\n  </head>\n</html>\n`;
  const allowed = {
    "index.html": { count: 1, mirrors: "--bg", reason: "read before any CSS" },
    "public/manifest.webmanifest": { count: 2, mirrors: "--bg", reason: "a manifest is JSON" },
  };

  // --bg resolves through a var() to #16130e, so the copies match.
  const matching = { [TOKENS_FILE]: TOKENS, "index.html": meta("#16130e"), "public/manifest.webmanifest": manifest("#16130E") };
  expect(checkColours(tree(matching), { allowed }).problems).toEqual([]);

  // The token moves on and the copies do not.
  const moved = tree({ ...matching, [TOKENS_FILE]: TOKENS.replace("--palette-a: #16130e", "--palette-a: #101010") });
  expect(flagged(checkColours(moved, { allowed }).problems)).toEqual([
    "index.html:4",
    "public/manifest.webmanifest:3",
    "public/manifest.webmanifest:4",
  ]);
  expect(checkColours(moved, { allowed }).problems[0]).toContain("is a copy of --bg, which is #101010");

  // Not allowlisted, the manifest's colours are raw colours like any other.
  expect(flagged(checkColours(tree(matching), { allowed: {} }).problems)).toEqual([
    "index.html:4",
    "public/manifest.webmanifest:3",
    "public/manifest.webmanifest:4",
  ]);
});

test("an allow-comment lets one raw colour through, and needs a reason and a colour under it", () => {
  const files = {
    [TOKENS_FILE]: TOKENS,
    "src/lib/A.svelte": `<script>
  // colour-ok: a third-party widget reads this string before any CSS loads
  const widget = "#123456";
  const inline = "#abcdef"; // colour-ok: the same widget, on the same line
</script>

<style>
  .a {
    color: #f0e8d6; /* colour-ok */
    background: var(--ink); /* colour-ok: nothing here to allow */
  }
</style>
`,
  };
  expect(checkColours(tree(files), { allowed: {} }).problems).toEqual([
    `src/lib/A.svelte:9: colour-ok needs a reason after it ("colour-ok: why")`,
    "src/lib/A.svelte:10: colour-ok with no raw colour on its line or the next",
  ]);
});

test("the app's own source has no raw colour or primitive outside the tokens file and the allowlist", () => {
  expect(fs.existsSync(path.join(webRoot, TOKENS_FILE))).toBe(true);
  expect(checkColours(webRoot).problems).toEqual([]);
  // Every allowance says why.
  for (const entry of Object.values(ALLOWED)) expect(entry.reason.length).toBeGreaterThan(20);
});
