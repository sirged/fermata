// Harmonics on the staff: the committed harmonic_kinds transcription
// (fixtures/harmonic-score.js), through the real importer and renderer.
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";

import { expect, test } from "@playwright/test";

import { HARMONIC_KINDS_MUSICXML, HARMONIC_KINDS_NOTES } from "./fixtures/harmonic-score.js";
import { openEditor, openStubbedScore } from "./support/editor.js";
import { emptyTheLibrary } from "./support/library.js";
import { uploadTranscribed } from "./support/proof.js";
import { renderedOk, staffHost } from "./support/score.js";

// The owner's dev set of real pieces: local, never committed, so this check
// runs only where FERMATA_DEV_LIBRARY names it. Pieces are found by hash.
const DEV_LIBRARY = process.env.FERMATA_DEV_LIBRARY;

function devPiece(hashPrefix) {
  const walk = (dir) =>
    fs.readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
      const p = path.join(dir, e.name);
      if (e.isDirectory()) return walk(p);
      return p.endsWith(".pdf") ? [p] : [];
    });
  for (const file of walk(DEV_LIBRARY)) {
    const bytes = fs.readFileSync(file);
    if (crypto.createHash("sha256").update(bytes).digest("hex").startsWith(hashPrefix)) return bytes;
  }
  throw new Error(`no dev-set piece ${hashPrefix}`);
}

test("every harmonic is drawn as its printed fret in brackets, with no label", async ({ page }) => {
  await openStubbedScore(page, HARMONIC_KINDS_MUSICXML);
  const brackets = ["<12>", "<7>", "<5>", "<17>", "<14>"];
  const read = () => staffHost(page).locator("svg text").allTextContents();
  // The brackets land on a later frame than the first draw.
  const missing = async () => {
    const drawn = await read();
    return brackets.filter((f) => !drawn.includes(f));
  };
  await expect.poll(missing, { timeout: 15_000 }).toEqual([]);
  const texts = await read();
  // An artificial's plain fret is replaced by the bracketed one.
  for (const plain of ["17", "14", "N.H.", "A.H."]) expect(texts).not.toContain(plain);
});

test("the editor reads a harmonic at its written pitch, as the document does", async ({ page }) => {
  await openEditor(page, HARMONIC_KINDS_MUSICXML, HARMONIC_KINDS_NOTES);
  // Bar 1's first note: the 12th-fret natural on D, written and sounding D4.
  // The 7th-fret one on G is written D4 and sounds D5.
  const first = await page.evaluate(() => window.__scoreEditor.viewInfo(0));
  expect(first).toMatchObject({ mxString: 4, fret: 12, midi: 62 });
  const audit = await page.evaluate(() => window.__scoreEditor.audit());
  expect(audit.divergences).toEqual([]);
  expect(audit.ok).toBe(true);
  expect(audit.renderCount).toBe(HARMONIC_KINDS_NOTES);
});

test("a real piece's artificial harmonics are drawn as their printed frets in brackets", async ({ page, request }) => {
  test.skip(!DEV_LIBRARY, "needs FERMATA_DEV_LIBRARY");
  test.setTimeout(120_000);
  await emptyTheLibrary(request);
  try {
    await realPieceBrackets(page, request);
  } finally {
    await emptyTheLibrary(request);
  }
});

async function realPieceBrackets(page, request) {
  // dev_c: bar 48 prints <20> <19> <19> <26> under "art. harm.".
  const score = await uploadTranscribed(request, "dev-c.pdf", devPiece("ec6da4694f"));
  await page.goto(`/#/score/${score.id}/play`);
  await renderedOk(page, { timeout: 60_000 });
  const box = await staffHost(page).boundingBox();
  await page.mouse.move(box.x + box.width / 2, box.y + 200);
  const texts = () => staffHost(page).locator("svg text").allTextContents();
  // Systems off screen are drawn as they are scrolled to.
  await expect
    .poll(
      async () => {
        await page.mouse.wheel(0, 600);
        return (await texts()).includes("<26>");
      },
      { timeout: 60_000 },
    )
    .toBe(true);
  const drawn = await texts();
  for (const fret of ["<20>", "<26>"]) expect(drawn).toContain(fret);
  expect(drawn.filter((t) => t === "<19>").length).toBeGreaterThanOrEqual(2);
  for (const label of ["A.H.", "N.H."]) expect(drawn).not.toContain(label);
  // The proof desk draws bar 49, to check, with bar 48 beside it, the same way.
  await page.goto(`/#/score/${score.id}/proof`);
  const desk = page.locator("[data-proof-desk]");
  await desk.getByRole("toolbar", { name: "Bars of this score" }).locator('[data-bar="49"]').click();
  await expect(desk).toHaveAttribute("data-desk-bar", "49");
  const reading = desk.locator(".excerpt-host svg text");
  await expect.poll(() => reading.allTextContents(), { timeout: 30_000 }).toContain("<20>");
  expect(await reading.allTextContents()).toContain("<26>");
}
