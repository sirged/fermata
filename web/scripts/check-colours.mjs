// Fails the build on a raw colour outside src/styles/tokens.css, or a --palette-* token
// used outside it. Read through the Svelte parser, so comments and page text never count.
// A colour that must stay raw is listed in ALLOWED (file, count, reason) or marked on its
// line or the line above with /* colour-ok: why */; a wrong count or a bare marker fails.
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { parse, parseCss } from "svelte/compiler";

const here = path.dirname(fileURLToPath(import.meta.url));

/** The one file raw colours belong in, relative to the web root. */
export const TOKENS_FILE = "src/styles/tokens.css";

/** The primitive tier's prefix: only the tokens file may name one. */
export const PRIMITIVE_PREFIX = "--palette-";

/** File (from the web root) -> how many raw colours and why. With `mirrors`, each
 * must equal that token's default-theme value, so a copy can't drift. */
export const ALLOWED = {
  "index.html": {
    count: 1,
    mirrors: "--bg",
    reason: "the theme-color meta is read by the browser before any CSS loads, so it cannot name a token",
  },
  "public/manifest.webmanifest": {
    count: 2,
    mirrors: "--bg",
    reason: "an installed app's splash screen and title bar colours; a manifest is JSON and cannot name a token",
  },
  "src/lib/score-themes.js": {
    count: 15,
    reason:
      "the notation renderer's fallbacks, used when a --score-* token cannot be read; they go straight " +
      "to the renderer's colour parser, which takes hex or comma rgb() and nothing that needs CSS to resolve",
  },
};

const HEX_BODY = "(?:[0-9a-f]{8}|[0-9a-f]{6}|[0-9a-f]{3,4})(?![\\w-])";
// Not a url(#id) reference to an SVG element.
const HEX = new RegExp(`(?<!url\\(\\s*["']?)#${HEX_BODY}`, "gi");
// A # written into a data URI.
const ENCODED_HEX = new RegExp(`%23${HEX_BODY}`, "gi");
const COLOUR_FUNCTION = /(?<![\w-])(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\(/gi;
const WORD = /(?<![\w-])[a-z]+(?![\w-])/gi;
const ALLOW = /colour-ok\b(:\s*\S)?/;

// CSS Color 4's named colours, and its system colours (with the deprecated ones
// browsers still honour, bar Background, which is also a property name).
const NAMED = new Set(
  (
    "aliceblue antiquewhite aqua aquamarine azure beige bisque black blanchedalmond blue " +
    "blueviolet brown burlywood cadetblue chartreuse chocolate coral cornflowerblue cornsilk " +
    "crimson cyan darkblue darkcyan darkgoldenrod darkgray darkgreen darkgrey darkkhaki " +
    "darkmagenta darkolivegreen darkorange darkorchid darkred darksalmon darkseagreen " +
    "darkslateblue darkslategray darkslategrey darkturquoise darkviolet deeppink deepskyblue " +
    "dimgray dimgrey dodgerblue firebrick floralwhite forestgreen fuchsia gainsboro ghostwhite " +
    "gold goldenrod gray green greenyellow grey honeydew hotpink indianred indigo ivory khaki " +
    "lavender lavenderblush lawngreen lemonchiffon lightblue lightcoral lightcyan " +
    "lightgoldenrodyellow lightgray lightgreen lightgrey lightpink lightsalmon lightseagreen " +
    "lightskyblue lightslategray lightslategrey lightsteelblue lightyellow lime limegreen linen " +
    "magenta maroon mediumaquamarine mediumblue mediumorchid mediumpurple mediumseagreen " +
    "mediumslateblue mediumspringgreen mediumturquoise mediumvioletred midnightblue mintcream " +
    "mistyrose moccasin navajowhite navy oldlace olive olivedrab orange orangered orchid " +
    "palegoldenrod palegreen paleturquoise palevioletred papayawhip peachpuff peru pink plum " +
    "powderblue purple rebeccapurple red rosybrown royalblue saddlebrown salmon sandybrown " +
    "seagreen seashell sienna silver skyblue slateblue slategray slategrey snow springgreen " +
    "steelblue tan teal thistle tomato turquoise violet wheat white whitesmoke yellow yellowgreen " +
    "accentcolor accentcolortext activetext buttonborder buttonface buttontext canvas canvastext " +
    "field fieldtext graytext highlight highlighttext linktext mark marktext selecteditem " +
    "selecteditemtext visitedtext activeborder activecaption appworkspace buttonhighlight " +
    "buttonshadow captiontext inactiveborder inactivecaption inactivecaptiontext infobackground " +
    "infotext menu menutext scrollbar threeddarkshadow threedface threedhighlight " +
    "threedlightshadow threedshadow window windowframe windowtext"
  ).split(" "),
);

// SVG attributes that take a paint, where `fill="white"` is a colour.
const PAINT_ATTRIBUTES = new Set(["fill", "stroke", "color", "stop-color", "flood-color", "lighting-color"]);

// Properties a colour can be written into, for spotting CSS inside a string.
const COLOUR_PROPERTY =
  /^(?:--[\w-]+|color|fill|stroke|filter|outline(?:-color)?|box-shadow|text-shadow|caret-color|accent-color|scrollbar-color|stop-color|flood-color|lighting-color|background(?:-[a-z-]+)?|border(?:-[a-z-]+)?|column-rule(?:-color)?|text-decoration(?:-color)?|text-emphasis(?:-color)?)$/;

// Calls whose string arguments are selectors, where "#add" is an id.
const SELECTOR_CALLS = new Set(["querySelector", "querySelectorAll", "closest", "matches", "getElementById"]);

// Keys of the parser's output that are not part of what the source says.
const SKIPPED_KEYS = new Set(["leadingComments", "trailingComments", "comments", "metadata", "parent", "loc", "name_loc"]);

// A colour function's text up to its closing bracket, or to the end of `text`.
function functionAt(text, start) {
  let depth = 0;
  for (let i = text.indexOf("(", start); i < text.length; i++) {
    if (text[i] === "(") depth++;
    else if (text[i] === ")" && --depth === 0) return text.slice(start, i + 1);
  }
  return text.slice(start);
}

/** Colours in CSS text (a declaration value, a style attribute), as
 * [offset, colour] in order. */
export function cssColours(text) {
  const found = [];
  for (const m of text.matchAll(HEX)) found.push([m.index, m[0]]);
  for (const m of text.matchAll(ENCODED_HEX)) found.push([m.index, m[0]]);
  for (const m of text.matchAll(COLOUR_FUNCTION)) {
    const call = functionAt(text, m.index);
    // Built from a token - rgb(from var(--ink) r g b / 50%), rgba(var(--x), .5).
    // Only the first argument counts: rgba(0, 0, 0, var(--a)) is still black.
    if (/^[\w-]+\(\s*(?:from\s+)?var\(/i.test(call)) continue;
    found.push([m.index, call]);
  }
  for (const m of text.matchAll(WORD)) {
    if (NAMED.has(m[0].toLowerCase())) found.push([m.index, m[0]]);
  }
  return found.sort((a, b) => a[0] - b[0]);
}

/** Colours in a string not known to be CSS. `whole`: a string that is only a colour
 * counts (not so for an href or a selector). */
export function stringColours(text, { whole = true } = {}) {
  // An SVG data URI: every fill in it is a colour.
  if (/data:image\/svg/i.test(text)) return cssColours(text);
  if (whole) {
    const trimmed = text.trim();
    const lead = text.indexOf(trimmed);
    if (new RegExp(`^#${HEX_BODY}$`, "i").test(trimmed)) return [[lead, trimmed]];
    // A colour function, or color-mix() and the like, read as CSS.
    if (/^(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color|color-mix|light-dark)\(.*\)$/is.test(trimmed)) {
      return cssColours(trimmed).map(([at, c]) => [lead + at, c]);
    }
  }
  // CSS written as a string: `color: white`, `--x: #fff; border: ...`.
  const found = [];
  const declaration = /(?:^|[;{\s])((--[\w-]+|[a-z][a-z-]*)\s*:)([^;{}]*)/g;
  for (const m of text.matchAll(declaration)) {
    if (!COLOUR_PROPERTY.test(m[2])) continue;
    const valueAt = m.index + m[0].length - m[3].length;
    for (const [at, c] of cssColours(m[3])) found.push([valueAt + at, c]);
  }
  return found;
}

// The same text with CSS comments turned into spaces, so offsets still point
// into the original.
function blankCssComments(text) {
  return text.replace(/\/\*[\s\S]*?\*\//g, (c) => c.replace(/[^\n]/g, " "));
}

function primitives(text) {
  return [...text.matchAll(/--palette-[\w-]*/g)].map((m) => [m.index, m[0]]);
}

// Every raw colour and primitive token in a parsed tree, as offsets into `source`;
// `base` is where `source` starts in the parsed text.
function collect(source, tree, base = 0) {
  const hits = [];
  const add = (start, found, kind = "colour") => {
    for (const [at, value] of found) hits.push({ offset: start + at, value, kind });
  };
  // `ctx`: "css" (style or paint attribute), "attribute" (any other, or a selector
  // argument, where a lone "#add" is an id), or "code".
  const scanString = (start, text, ctx) => {
    add(start, ctx === "css" ? cssColours(text) : stringColours(text, { whole: ctx !== "attribute" }));
    add(start, primitives(text), "primitive");
  };
  const visit = (node, ctx) => {
    if (Array.isArray(node)) {
      for (const n of node) visit(n, ctx);
      return;
    }
    if (!node || typeof node !== "object") return;
    // A "Block" here is a CSS rule's body; script comments are in SKIPPED_KEYS.
    switch (node.type) {
      case "Comment":
        return;
      case "Declaration": {
        // Read from the source rather than the parsed value, so a colour on
        // the second line of a long box-shadow reports that line.
        const raw = blankCssComments(source.slice(node.start - base, node.end - base));
        const colon = raw.indexOf(":");
        add(node.start - base + colon + 1, cssColours(raw.slice(colon + 1)));
        add(node.start - base, primitives(raw), "primitive");
        return;
      }
      case "Attribute":
      case "StyleDirective": {
        const css = node.type === "StyleDirective" || node.name === "style" || PAINT_ATTRIBUTES.has(node.name);
        const parts = Array.isArray(node.value) ? node.value : [node.value];
        for (const part of parts) {
          if (part?.type === "Text") {
            // Another attribute's text is read only for an SVG data URI.
            if (css) scanString(part.start - base, part.data, "css");
            else add(part.start - base, /data:image\/svg/i.test(part.data) ? cssColours(part.data) : []);
          } else visit(part, css ? "css" : "attribute");
        }
        return;
      }
      // <meta name="theme-color" content="..."> holds a colour in `content`.
      case "RegularElement": {
        const named = (a, re) =>
          a.type === "Attribute" && Array.isArray(a.value) && a.value.some((p) => p.type === "Text" && re.test(p.data));
        if (node.name === "meta" && node.attributes.some((a) => a.name === "name" && named(a, /colou?r/i))) {
          for (const a of node.attributes) {
            if (a.name !== "content" || !Array.isArray(a.value)) continue;
            for (const part of a.value) if (part.type === "Text") scanString(part.start - base, part.data, "css");
          }
        }
        break;
      }
      case "CallExpression": {
        const callee = node.callee;
        const name = callee?.type === "MemberExpression" ? callee.property?.name : callee?.name;
        if (SELECTOR_CALLS.has(name)) {
          visit(callee, ctx);
          visit(node.arguments, "attribute");
          return;
        }
        break;
      }
      // The visible text of a page.
      case "Text":
        return;
      case "Literal":
        // The source text inside the quotes, so offsets point into the file.
        if (typeof node.value === "string") {
          scanString(node.start - base + 1, source.slice(node.start - base + 1, node.end - base - 1), ctx);
        }
        return;
      case "TemplateElement":
        scanString(node.start - base, node.value.raw, ctx);
        return;
    }
    for (const [key, value] of Object.entries(node)) {
      if (!SKIPPED_KEYS.has(key) && value && typeof value === "object") visit(value, ctx);
    }
  };
  visit(tree, "code");
  return hits;
}

// String literals in JSON, unescaped, with where each starts.
function jsonStrings(text) {
  return [...text.matchAll(/"(?:[^"\\]|\\.)*"/g)].map((m) => [m.index + 1, JSON.parse(m[0])]);
}

/** Raw colours and primitive tokens in one file's text, found the way its
 * kind is parsed. */
export function coloursIn(file, text) {
  if (file.endsWith(".css")) return collect(text, parseCss(text));
  if (file.endsWith(".svelte") || file.endsWith(".html")) return collect(text, parse(text, { modern: true }));
  if (file.endsWith(".webmanifest")) {
    return jsonStrings(text).flatMap(([at, value]) =>
      stringColours(value).map(([offset, colour]) => ({ offset: at + offset, value: colour, kind: "colour" })),
    );
  }
  // JavaScript or TypeScript, parsed as a component's script so one parser
  // covers both.
  const prefix = file.endsWith(".ts") ? '<script lang="ts">' : "<script>";
  const tree = parse(`${prefix}${text}</script>`, { modern: true });
  return collect(text, tree.instance, prefix.length);
}

// A colour as six lowercase hex digits (or eight, with alpha), for comparing
// a copy with its token.
function hexKey(colour) {
  let h = colour.replace(/^#/, "").toLowerCase();
  if (h.length === 3 || h.length === 4) h = [...h].map((c) => c + c).join("");
  return h.length === 8 && h.endsWith("ff") ? h.slice(0, 6) : h;
}

/** The default theme's value for each token in the tokens file, with var()
 * resolved: every declaration in a rule whose selector includes :root. */
export function defaultTokens(tokensText) {
  const values = new Map();
  for (const rule of parseCss(tokensText).children) {
    if (rule.type !== "Rule") continue;
    const selectors = tokensText.slice(rule.prelude.start, rule.prelude.end).split(",").map((s) => s.trim());
    if (!selectors.includes(":root")) continue;
    for (const d of rule.block.children) if (d.type === "Declaration") values.set(d.property, d.value.trim());
  }
  const resolve = (value, depth = 0) =>
    depth > 20 ? value : value.replace(/var\((--[\w-]+)\)/g, (m, n) => (values.has(n) ? resolve(values.get(n), depth + 1) : m));
  return new Map([...values].map(([k, v]) => [k, resolve(v)]));
}

function lineOf(text, offset) {
  let line = 1;
  for (let i = 0; i < offset; i++) if (text.charCodeAt(i) === 10) line++;
  return line;
}

function walk(dir, pattern, out = []) {
  if (!fs.existsSync(dir)) return out;
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) walk(full, pattern, out);
    else if (pattern.test(entry.name)) out.push(full);
  }
  return out;
}

/** Every disallowed raw colour or primitive token under `webRoot` (src/, index.html,
 * public/*.webmanifest), and every allowance that no longer fits. */
export function checkColours(webRoot, { allowed = ALLOWED } = {}) {
  const files = [
    ...walk(path.join(webRoot, "src"), /\.(svelte|js|ts|css|html)$/),
    ...walk(path.join(webRoot, "public"), /\.webmanifest$/),
  ];
  const entry = path.join(webRoot, "index.html");
  if (fs.existsSync(entry)) files.push(entry);
  const tokensPath = path.join(webRoot, TOKENS_FILE);
  const tokens = fs.existsSync(tokensPath) ? defaultTokens(fs.readFileSync(tokensPath, "utf8")) : new Map();

  const problems = [];
  const counted = new Set();
  for (const full of files.sort()) {
    const rel = path.relative(webRoot, full).split(path.sep).join("/");
    if (rel === TOKENS_FILE) continue;
    const text = fs.readFileSync(full, "utf8");
    const lines = text.split("\n");
    let hits;
    try {
      hits = coloursIn(rel, text);
    } catch (err) {
      problems.push(`${rel}: could not be parsed to look for colours: ${err.message}`);
      continue;
    }

    // Allow-comments, on the line or the line above.
    const used = new Set();
    hits = hits.filter((hit) => {
      const line = lineOf(text, hit.offset);
      const at = [line, line - 1].find((n) => n >= 1 && ALLOW.test(lines[n - 1]));
      if (at == null) return true;
      used.add(at);
      return false;
    });
    lines.forEach((content, i) => {
      const m = content.match(ALLOW);
      if (!m) return;
      if (!m[1]) problems.push(`${rel}:${i + 1}: colour-ok needs a reason after it ("colour-ok: why")`);
      else if (!used.has(i + 1)) problems.push(`${rel}:${i + 1}: colour-ok with no raw colour on its line or the next`);
    });

    for (const hit of hits.filter((h) => h.kind === "primitive")) {
      problems.push(
        `${rel}:${lineOf(text, hit.offset)}: primitive token ${hit.value} - use a semantic token; ` +
          `only ${TOKENS_FILE} names a ${PRIMITIVE_PREFIX}* value`,
      );
    }
    const colours = hits.filter((h) => h.kind === "colour");
    const allowance = allowed[rel];
    if (allowance) counted.add(rel);
    if (allowance && colours.length === allowance.count) {
      const want = allowance.mirrors && tokens.get(allowance.mirrors);
      for (const hit of allowance.mirrors ? colours : []) {
        if (!want || hexKey(hit.value) !== hexKey(want)) {
          problems.push(
            `${rel}:${lineOf(text, hit.offset)}: ${hit.value} is a copy of ${allowance.mirrors}, which is ` +
              `${want || "not defined"} in ${TOKENS_FILE} - update the copy to match`,
          );
        }
      }
      continue;
    }
    if (allowance) {
      problems.push(
        `${rel}: ${colours.length} raw colour(s), but the allowlist in scripts/check-colours.mjs expects ` +
          `${allowance.count} (${allowance.reason}) - use a token, or update the entry`,
      );
    }
    for (const hit of colours) {
      problems.push(`${rel}:${lineOf(text, hit.offset)}: raw colour ${hit.value} - use a token from ${TOKENS_FILE}`);
    }
  }
  for (const rel of Object.keys(allowed)) {
    if (!counted.has(rel)) problems.push(`${rel}: listed in the colour allowlist but not found`);
  }
  return { problems, files: files.length };
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const webRoot = path.resolve(process.argv[2] ?? path.join(here, ".."));
  const problems = fs.existsSync(path.join(webRoot, TOKENS_FILE))
    ? checkColours(webRoot).problems
    : [`${TOKENS_FILE} is missing, so there is nowhere for colours to come from`];
  if (problems.length) {
    console.error("colour check failed:\n  " + problems.join("\n  "));
    process.exit(1);
  }
  const allowedCount = Object.values(ALLOWED).reduce((n, a) => n + a.count, 0);
  console.log(`colour check passed (${allowedCount} raw colours allowed, in ${Object.keys(ALLOWED).length} files)`);
}
