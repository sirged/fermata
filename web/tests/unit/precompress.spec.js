// What scripts/precompress.mjs writes into a small build: the copies and the
// manifest the server matches them by.
import { createHash, randomBytes } from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import zlib from "node:zlib";

import { expect, test } from "@playwright/test";

import { MANIFEST, precompressDist } from "../../scripts/precompress.mjs";

const SCRIPT = "export const x = 1;\n".repeat(200);
const STYLE = ".a { color: inherit; }\n".repeat(100);

function build(files) {
  const dist = fs.mkdtempSync(path.join(os.tmpdir(), "fermata-precompress-"));
  for (const [rel, content] of Object.entries(files)) {
    fs.mkdirSync(path.dirname(path.join(dist, rel)), { recursive: true });
    fs.writeFileSync(path.join(dist, rel), content);
  }
  return dist;
}

const sha1 = (bytes) => createHash("sha1").update(bytes).digest("hex");

test("each text file gets copies that decompress to it, and the manifest names their hashes", async () => {
  const dist = build({
    "index.html": `<!doctype html>${"<p>shell</p>".repeat(80)}`,
    "assets/a-1.js": SCRIPT,
    "assets/a-1.css": STYLE,
  });
  try {
    await precompressDist(dist);
    const manifest = JSON.parse(fs.readFileSync(path.join(dist, MANIFEST), "utf8"));

    expect(Object.keys(manifest.files).sort()).toEqual(["assets/a-1.css", "assets/a-1.js", "index.html"]);
    for (const [rel, entry] of Object.entries(manifest.files)) {
      const plain = fs.readFileSync(path.join(dist, rel));
      const br = fs.readFileSync(path.join(dist, `${rel}.br`));
      const gz = fs.readFileSync(path.join(dist, `${rel}.gz`));
      expect(zlib.brotliDecompressSync(br).equals(plain)).toBe(true);
      expect(zlib.gunzipSync(gz).equals(plain)).toBe(true);
      expect(entry).toEqual({ sha1: sha1(plain), br: sha1(br), gz: sha1(gz) });
    }
  } finally {
    fs.rmSync(dist, { recursive: true, force: true });
  }
});

test("a small file, a compressed format and incompressible bytes get no copy", async () => {
  const dist = build({
    "assets/tiny.js": "export {};\n",
    "assets/font.woff2": SCRIPT,
    // Random bytes: no copy would be smaller.
    "assets/noise.js": randomBytes(4096),
    "assets/a-1.js": SCRIPT,
  });
  try {
    await precompressDist(dist);
    const manifest = JSON.parse(fs.readFileSync(path.join(dist, MANIFEST), "utf8"));
    const left = fs.readdirSync(path.join(dist, "assets")).sort();

    expect(Object.keys(manifest.files)).toEqual(["assets/a-1.js"]);
    expect(left).toEqual(["a-1.js", "a-1.js.br", "a-1.js.gz", "font.woff2", "noise.js", "tiny.js"]);
  } finally {
    fs.rmSync(dist, { recursive: true, force: true });
  }
});
