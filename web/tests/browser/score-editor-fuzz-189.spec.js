// After each of N seeded edits the model must match the re-imported MusicXML on
// every note (auditAllNotes). FERMATA_FUZZ_SEED and FERMATA_FUZZ_N override.
import { test, expect } from "@playwright/test";

import { POLY_MUSICXML, POLY_SLURRED_MUSICXML } from "./fixtures/editor-poly.js";
import {
  healStaleDivergence,
  plantStaleDivergence,
  runSeededEdits,
} from "./fixtures/editor-fuzz-driver.js";
import { noteOrderErrors, schemaErrors } from "./fixtures/musicxml-schema.js";
import { openEditor } from "./support/editor.js";
import { staffWrap as wrap } from "./support/score.js";

const SEED = Number(process.env.FERMATA_FUZZ_SEED ?? 0x1a2b3c);
// The op is drawn before the ordinal, modulo the menu's length, so a longer
// menu is a different sequence. At 60 steps this seed draws no wide rangeString.
const N = Number(process.env.FERMATA_FUZZ_N ?? 80);
// Further seeds at N, so a document the default seed never writes can't go invalid unseen.
const SWEEP_SEEDS = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13];

// Slur numbers with unequal starts and stops: a delete must not strand one end.
function unpairedSlurs(text) {
  const balance = new Map();
  for (const [tag] of text.matchAll(/<slur\b[^>]*>/g)) {
    const number = /number="(\d+)"/.exec(tag)?.[1] ?? "1";
    const type = /type="(\w+)"/.exec(tag)?.[1];
    if (type === "start") balance.set(number, (balance.get(number) ?? 0) + 1);
    if (type === "stop") balance.set(number, (balance.get(number) ?? 0) - 1);
  }
  return [...balance].filter(([, n]) => n !== 0).map(([number, n]) => `slur ${number}: ${n > 0 ? "start" : "stop"} x${Math.abs(n)}`);
}

test.describe("note editor - N-random-edits divergence fuzz guard", () => {
  test(`${N} seeded random edits keep the model and the render identical (seed ${SEED})`, async ({ page }) => {
    await openEditor(page, POLY_SLURRED_MUSICXML, 52, { harness: true });

    const result = await runSeededEdits(page, { seed: SEED, n: N });

    expect(
      result.firstBadStep,
      `per-edit divergence flag went red. seed=${SEED} step=${result.firstBadStep} ` +
        `detail=${JSON.stringify(result.firstBad)}`,
    ).toBe(-1);
    expect(
      result.firstAuditBadStep,
      `the whole-model audit went red mid-run. seed=${SEED} step=${result.firstAuditBadStep} ` +
        `detail=${JSON.stringify(result.firstAuditBad)}`,
    ).toBe(-1);

        // A run that refused everything would prove nothing.
    expect(result.applied, "no edit applied - the sequence exercised nothing").toBeGreaterThan(5);
    const structural = (result.opCounts.voice ?? 0) + (result.opCounts.delete ?? 0);
    expect(structural, "no voice-move or delete was attempted").toBeGreaterThan(0);
        // POLY_MUSICXML starts with two rests and deletes make more.
    expect(
      result.opCounts.restToNote ?? 0,
      `restToNote was never attempted (restSkipped=${result.restSkipped})`,
    ).toBeGreaterThan(0);
    expect(
      result.opCounts.rangeString ?? 0,
      `rangeString was never attempted (opCounts=${JSON.stringify(result.opCounts)})`,
    ).toBeGreaterThan(0);
        // A run of one-note ranges exercises nothing the single-note op doesn't.
    expect(
      result.rangeWidest,
      `no rangeString gesture covered more than one note (opCounts=${JSON.stringify(result.opCounts)})`,
    ).toBeGreaterThan(1);

    expect(
      result.audit.divergences,
      `after ${N} edits the re-import diverged from the render. seed=${SEED} ` +
        `divergences=${JSON.stringify(result.audit.divergences)}`,
    ).toEqual([]);
    expect(result.audit.ok).toBe(true);
    expect(result.audit.docCount).toBe(result.audit.renderCount);
    expect(result.renderCount).toBe(result.finalCount);

        // Schema child order always; full validation when a local schema is configured.
    expect(await noteOrderErrors(page, result.finalText)).toEqual([]);
    const invalid = schemaErrors(result.finalText);
    if (invalid) expect(invalid, `seed=${SEED}`).toEqual([]);
    expect(unpairedSlurs(result.finalText), `seed=${SEED}`).toEqual([]);

    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");
  });

  for (const seed of SWEEP_SEEDS) {
    test(`seed ${seed}: ${N} edits keep the model, the render and the schema order`, async ({ page }) => {
      await openEditor(page, POLY_SLURRED_MUSICXML, 52, { harness: true });
      const result = await runSeededEdits(page, { seed, n: N });
      expect(result.firstBadStep, `seed=${seed} ${JSON.stringify(result.firstBad)}`).toBe(-1);
      expect(result.firstAuditBadStep, `seed=${seed} ${JSON.stringify(result.firstAuditBad)}`).toBe(-1);
      expect(result.audit.divergences, `seed=${seed}`).toEqual([]);
      expect(await noteOrderErrors(page, result.finalText), `seed=${seed}`).toEqual([]);
      const invalid = schemaErrors(result.finalText);
      if (invalid) expect(invalid, `seed=${seed}`).toEqual([]);
      expect(unpairedSlurs(result.finalText), `seed=${seed}`).toEqual([]);
    });
  }

    // The guard can fail: a document edit with the re-render skipped must go red
    // and name the note, and a real edit must heal it.
  test("the audit reds and names a note when the render is left stale against the document", async ({ page }) => {
    await openEditor(page, POLY_MUSICXML, 52, { harness: true });

    const clean = await page.evaluate(() => window.__scoreEditorHarness.audit());
    expect(clean.ok, `baseline audit should be clean: ${JSON.stringify(clean.divergences)}`).toBe(true);

    const planted = await plantStaleDivergence(page);

    expect(planted.changed, "the planted document edit should have applied").toBe(true);
    expect(planted.audit.ok).toBe(false);
    const named = planted.audit.divergences.filter((d) => d.ordinal === 0 && (d.field === "fret" || d.field === "midi"));
    expect(
      named.length,
      `the audit should name ordinal 0's fret/midi divergence, got ${JSON.stringify(planted.audit.divergences)}`,
    ).toBeGreaterThan(0);
    const fretDiv = named.find((d) => d.field === "fret");
    expect(fretDiv.render).toBe(planted.before.fret); // the screen still shows the old fret
    expect(fretDiv.doc).not.toBe(planted.before.fret); // the document holds the new one

        // Healing uses a different fret: re-applying the current one is a no-op
        // that skips the reload.
    const healed = await healStaleDivergence(page);
    expect(healed.applied).toBe(true);
    expect(healed.audit.ok, `after a real reload the audit should be clean: ${JSON.stringify(healed.audit.divergences)}`).toBe(true);
  });

  test("a single fret edit on the polyphonic score keeps the per-selection guard green", async ({ page }) => {
    await openEditor(page, POLY_MUSICXML, 52, { harness: true });
    const r = await page.evaluate(async () => {
      const h = window.__scoreEditorHarness;
      const res = await h.apply(0, "fret", 7);
      return { res, audit: h.audit() };
    });
    expect(r.res.applied).toBe(true);
    expect(r.res.divergenceOk).toBe(true);
    expect(r.audit.ok, JSON.stringify(r.audit.divergences)).toBe(true);
    await expect(wrap(page)).toHaveAttribute("data-editor-divergence-ok", "true");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "7");
  });

    // alphaTab draws a tie-stop note at a fret derived from its start, so a tie
    // between two positions that only sound alike renders the wrong position.
  test("a tie between two same-pitch but different-position notes is refused", async ({ page }) => {
    await openEditor(page, POLY_MUSICXML, 52, { harness: true });
    const out = await page.evaluate(async () => {
      const h = window.__scoreEditorHarness;
            // Notes 0 (string 1 fret 0) and 1 moved to string 2 fret 5: both E4 (64).
      await h.apply(1, "string", 2);
      await h.apply(1, "fret", 5);
      const n0 = h.noteAt(0);
      const n1 = h.noteAt(1);
      const tie = await h.apply(0, "tie", null);
      return { n0, n1, tie, after0: h.noteAt(0), audit: h.audit() };
    });
    expect(out.n0.midi).toBe(64);
    expect(out.n1.midi).toBe(64); // same sounding pitch
    expect(out.n0.string).not.toBe(out.n1.string); // different position
    expect(out.tie.refused).toBe(true); // the tie is refused
    expect(out.tie.applied).toBe(false);
    expect(out.after0.tieStart).toBe(false); // nothing was written
    expect(out.audit.ok, JSON.stringify(out.audit.divergences)).toBe(true);
  });

  test("moving a tied note to another position breaks the tie", async ({ page }) => {
    await openEditor(page, POLY_MUSICXML, 52, { harness: true });
    const out = await page.evaluate(async () => {
      const h = window.__scoreEditorHarness;
      await h.apply(1, "fret", 0);
      const tie = await h.apply(0, "tie", null);
      const tiedStart = h.noteAt(0).tieStart;
      const tiedStop = h.noteAt(1).tieStop;
      await h.apply(1, "fret", 5);
      return {
        tie,
        tiedStart,
        tiedStop,
        after0Start: h.noteAt(0).tieStart,
        after1Stop: h.noteAt(1).tieStop,
        audit: h.audit(),
      };
    });
    expect(out.tie.applied).toBe(true); // the tie was created (same position)
    expect(out.tiedStart).toBe(true);
    expect(out.tiedStop).toBe(true);
    expect(out.after0Start).toBe(false);
    expect(out.after1Stop).toBe(false);
    expect(out.audit.ok, JSON.stringify(out.audit.divergences)).toBe(true);
  });
});
