// Files the specs serve or put in the library.
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));

export const WEB_ROOT = path.join(here, "..", "..", "..");

/** A file in web/test-fixtures. */
export const testFixture = (name) => path.join(WEB_ROOT, "test-fixtures", name);

/** A PDF engraved for the server's extraction tests, committed under
 *  server/tests/fixtures/engraved (see server/tests/conftest.py). */
export const engravedFixture = (name) =>
  path.join(WEB_ROOT, "..", "server", "tests", "fixtures", "engraved", name);

// The bytes of a finished Playwright download; its temp folder is removed even
// when the save throws.
export async function downloadedBytes(download, name = "download") {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "fermata-download-"));
  try {
    const file = path.join(dir, name);
    await download.saveAs(file);
    return fs.readFileSync(file);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
}

/** A small MusicXML score with a notation staff and no tablature. */
export const NOTATION_ONLY_FIXTURE = testFixture("notation-only.musicxml");

// The fixture's bytes with `name` appended as an XML comment: the scanner
// relinks by content hash, so identical bytes would read as one renamed score.
export function distinctCopy(name, file = NOTATION_ONLY_FIXTURE) {
  return Buffer.concat([fs.readFileSync(file), Buffer.from(`<!-- ${name} -->\n`)]);
}

// A valid PDF of `pageCount` blank pages (size in points). `unreadable` names a
// page whose kid object is missing, so the document opens but that page can't.
export function buildMultiPagePdf(pageCount, { width = 200, height = 200, unreadable = null } = {}) {
  const objects = ["1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"];
  const kids = Array.from({ length: pageCount }, (_, i) => `${3 + i} 0 R`).join(" ");
  objects.push(`2 0 obj<</Type/Pages/Kids[${kids}]/Count ${pageCount}>>endobj\n`);
  for (let i = 0; i < pageCount; i++) {
    objects.push(
      i + 1 === unreadable
        ? `${3 + i} 0 obj<</Type/Pages/Parent 2 0 R/Kids[999 0 R]/Count 1>>endobj\n`
        : `${3 + i} 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 ${width} ${height}]>>endobj\n`,
    );
  }
  let body = "%PDF-1.4\n";
  const offsets = [0];
  for (const obj of objects) {
    offsets.push(body.length);
    body += obj;
  }
  const xrefStart = body.length;
  const total = objects.length + 1;
  let xref = `xref\n0 ${total}\n0000000000 65535 f \n`;
  for (let i = 1; i < total; i++) xref += `${String(offsets[i]).padStart(10, "0")} 00000 n \n`;
  body += xref + `trailer<</Size ${total}/Root 1 0 R>>\nstartxref\n${xrefStart}\n%%EOF`;
  return Buffer.from(body, "utf-8");
}
