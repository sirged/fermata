// Two checks on a finished build: the font, soundfont and manifest icons are in dist
// (a missing one fails only silently), and no screen chunk, entry chunk or preload
// statically reaches alphaTab.core-*.js or pdfjs-*.js, which load on demand. Chunks
// are found by name, and one not found fails, or the check would pass on nothing.
import { existsSync, readFileSync, readdirSync } from "node:fs";
import { dirname, join, posix } from "node:path";
import { fileURLToPath } from "node:url";

const webRoot = dirname(dirname(fileURLToPath(import.meta.url)));
const dist = join(webRoot, "dist");
const soundfont = join(dist, "soundfont", "sonivox.sf2");
const fontDir = join(dist, "font");

const problems = [];
if (!existsSync(soundfont)) problems.push("missing dist/soundfont/sonivox.sf2");
if (!existsSync(fontDir) || !readdirSync(fontDir).some((f) => f.startsWith("Bravura"))) {
  problems.push("missing Bravura font files in dist/font/");
}

const manifest = join(dist, "manifest.webmanifest");
if (!existsSync(manifest)) {
  problems.push("missing dist/manifest.webmanifest");
} else {
  let icons = [];
  try {
    icons = JSON.parse(readFileSync(manifest, "utf8")).icons ?? [];
  } catch (err) {
    problems.push(`dist/manifest.webmanifest is not valid JSON: ${err.message}`);
  }
  for (const { src } of icons) {
    if (!existsSync(join(dist, src.replace(/^\//, "")))) problems.push(`manifest icon ${src} is not in dist/`);
  }
}

// ------------------------------------------- where the heavy chunks may go

const HEAVY = [
  { label: "the alphaTab core", pattern: /^assets\/alphaTab\.core-[^/]+\.js$/ },
  { label: "pdf.js", pattern: /^assets\/pdfjs-[^/]+\.js$/ },
];

// Screens allowed to carry them statically: none.
const RENDERER_SCREENS = new Set();

// Static import and export-from statements in a built chunk; not `import(`.
const STATIC_IMPORT = /(?:^|[;}\s])(?:import|export)\s*(?:[^"'();]*?from\s*)?["'](\.{1,2}\/[^"']+)["']/g;
// Rolldown writes these with backticks.
const DYNAMIC_IMPORT = /\bimport\(\s*["'`](\.{1,2}\/[^"'`]+)["'`]\s*\)/g;

function chunkText(file) {
  const full = join(dist, file);
  return existsSync(full) && file.endsWith(".js") ? readFileSync(full, "utf8") : "";
}

function resolveFrom(file, specifier) {
  return posix.normalize(posix.join(posix.dirname(file), specifier));
}

// Every file `start` fetches before anything is asked of it, each with the
// file that pulled it in.
function staticGraph(start, origin) {
  const via = new Map(start.map((f) => [f, origin]));
  const queue = [...start];
  while (queue.length) {
    const file = queue.shift();
    for (const m of chunkText(file).matchAll(STATIC_IMPORT)) {
      const target = resolveFrom(file, m[1]);
      if (via.has(target)) continue;
      via.set(target, file);
      queue.push(target);
    }
  }
  return via;
}

function reportHeavy(graph, whose) {
  for (const [file, from] of graph) {
    const heavy = HEAVY.find((h) => h.pattern.test(file));
    if (heavy) {
      problems.push(
        `${whose} loads ${heavy.label}: ${file}, pulled in by ${from}. Something it reaches by ` +
          "static import reaches the renderer or the PDF reader - load that through " +
          "lib/screens.js or lib/audition.svelte.js instead.",
      );
    }
  }
}

const indexPath = join(dist, "index.html");
if (!existsSync(indexPath)) {
  problems.push("missing dist/index.html");
} else {
  const html = readFileSync(indexPath, "utf8");
  const assets = existsSync(join(dist, "assets")) ? readdirSync(join(dist, "assets")).map((f) => `assets/${f}`) : [];
  for (const heavy of HEAVY) {
    if (!assets.some((f) => heavy.pattern.test(f))) {
      problems.push(
        `cannot find ${heavy.label}'s chunk in dist/assets (expected a name matching ${heavy.pattern}) - ` +
          "its chunk was renamed or merged, so this check cannot see who loads it",
      );
    }
  }

  // The first page: the module script and its modulepreloads.
  const entries = [...html.matchAll(/<script\b[^>]*\btype="module"[^>]*\bsrc="\/([^"]+)"/g)].map((m) => m[1]);
  const preloads = [...html.matchAll(/<link\b[^>]*\brel="modulepreload"[^>]*\bhref="\/([^"]+)"/g)].map((m) => m[1]);
  if (entries.length === 0) problems.push("dist/index.html loads no module script");
  const firstPage = staticGraph([...entries, ...preloads], "index.html");
  reportHeavy(firstPage, "The first page");

  // Each screen: the chunk its loader in lib/screens.js imports.
  const screensSource = readFileSync(join(webRoot, "src", "lib", "screens.js"), "utf8");
  const screenNames = [...screensSource.matchAll(/import\(\s*"\.\/(?:[^"]*\/)?([^"/]+)\.svelte"\s*\)/g)].map((m) => m[1]);
  if (screenNames.length === 0) problems.push("found no screen loaders in src/lib/screens.js");
  const dynamicTargets = new Set();
  for (const file of firstPage.keys()) {
    for (const m of chunkText(file).matchAll(DYNAMIC_IMPORT)) dynamicTargets.add(resolveFrom(file, m[1]));
  }
  for (const name of screenNames) {
    const pattern = new RegExp(`^assets/${name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}-[A-Za-z0-9_-]+\\.js$`);
    const chunks = [...dynamicTargets].filter((f) => pattern.test(f));
    if (chunks.length !== 1) {
      problems.push(
        `expected one chunk for the ${name} screen among the entry's dynamic imports, found ` +
          `${chunks.length ? chunks.join(", ") : "none"} - so this check cannot see what it loads`,
      );
      continue;
    }
    if (RENDERER_SCREENS.has(name)) continue;
    reportHeavy(staticGraph(chunks, `the ${name} screen`), `The ${name} screen`);
  }
}

if (problems.length) {
  console.error("asset check failed:\n  " + problems.join("\n  "));
  process.exit(1);
}
console.log("asset check passed");
