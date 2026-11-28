// Writes a verified .br and .gz copy beside each compressible file in dist/ for
// server/fermata/serving.py. EXTENSIONS match its COMPRESSIBLE_TYPES (test_serving.py);
// MANIFEST holds each file's and copy's SHA-1, so a file replaced after the build
// never gets a stale copy.
import { createHash } from "node:crypto";
import { readdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, extname, join, relative, sep } from "node:path";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";
import zlib from "node:zlib";

export const EXTENSIONS = [
  ".html",
  ".js",
  ".mjs",
  ".css",
  ".json",
  ".webmanifest",
  ".svg",
  ".xml",
  ".otf",
  ".ttf",
  ".sf2",
];

// The server's own threshold: below it a copy saves less than its headers cost.
export const MINIMUM_SIZE = 512;

export const MANIFEST = "precompressed.json";

const BROTLI_MODES = { ".otf": zlib.constants.BROTLI_MODE_FONT, ".ttf": zlib.constants.BROTLI_MODE_FONT };
const brotli = promisify(zlib.brotliCompress);
const gzip = promisify(zlib.gzip);
const sha1 = (bytes) => createHash("sha1").update(bytes).digest("hex");

function filesUnder(dir) {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const full = join(dir, entry.name);
    return entry.isDirectory() ? filesUnder(full) : [full];
  });
}

/** Writes `file`'s copies and returns what the manifest says of them, or null
 * when it gets none. */
async function precompress(file) {
  const plain = readFileSync(file);
  if (plain.length < MINIMUM_SIZE) return null;
  const ext = extname(file);
  const copies = [
    {
      suffix: "br",
      // Through the thread pool, so files compress side by side.
      bytes: await brotli(plain, {
        params: {
          [zlib.constants.BROTLI_PARAM_QUALITY]: zlib.constants.BROTLI_MAX_QUALITY,
          [zlib.constants.BROTLI_PARAM_MODE]: BROTLI_MODES[ext] ?? zlib.constants.BROTLI_MODE_TEXT,
          [zlib.constants.BROTLI_PARAM_SIZE_HINT]: plain.length,
        },
      }),
      decompress: zlib.brotliDecompressSync,
    },
    {
      suffix: "gz",
      bytes: await gzip(plain, { level: zlib.constants.Z_BEST_COMPRESSION, memLevel: 9 }),
      decompress: zlib.gunzipSync,
    },
  ];
  const entry = { sha1: sha1(plain) };
  const sizes = {};
  for (const { suffix, bytes, decompress } of copies) {
    if (bytes.length >= plain.length) continue;
    if (!decompress(bytes).equals(plain)) throw new Error(`${file}.${suffix} does not decompress to ${file}`);
    writeFileSync(`${file}.${suffix}`, bytes);
    entry[suffix] = sha1(bytes);
    sizes[suffix] = bytes.length;
  }
  return entry.br || entry.gz ? { entry, size: plain.length, sizes } : null;
}

/** Writes the copies and the manifest for the build in `dist`. */
export async function precompressDist(dist) {
  const files = filesUnder(dist).filter(
    (file) => EXTENSIONS.includes(extname(file)) && relative(dist, file) !== MANIFEST,
  );
  const results = await Promise.all(files.map(async (file) => ({ file, made: await precompress(file) })));
  const manifest = { files: {} };
  const totals = { files: 0, plain: 0, br: 0, gz: 0 };
  for (const { file, made } of results.sort((a, b) => a.file.localeCompare(b.file))) {
    if (made == null) continue;
    manifest.files[relative(dist, file).split(sep).join("/")] = made.entry;
    totals.files += 1;
    totals.plain += made.size;
    totals.br += made.sizes.br ?? 0;
    totals.gz += made.sizes.gz ?? 0;
  }
  writeFileSync(join(dist, MANIFEST), `${JSON.stringify(manifest, null, 1)}\n`);
  return totals;
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const dist = join(dirname(dirname(fileURLToPath(import.meta.url))), "dist");
  const totals = await precompressDist(dist);
  if (totals.files === 0) {
    console.error(`precompress: nothing to compress in ${relative(process.cwd(), dist)}`);
    process.exit(1);
  }
  const kb = (n) => `${Math.round(n / 1024)} kB`;
  console.log(
    `precompressed ${totals.files} files: ${kb(totals.plain)} as ${kb(totals.br)} brotli, ${kb(totals.gz)} gzip`,
  );
}
