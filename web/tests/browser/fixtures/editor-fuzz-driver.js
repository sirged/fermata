// The seeded random-edits fuzz driver (#189), shared so the fuzz-189 and
// native-262 specs replay the same sequence. It drives and reports; specs assert.

// Runs `n` seeded edits through the harness, awaiting each re-render, and stops
// at the first step where the divergence flag or the model audit goes red.
export function runSeededEdits(page, { seed, n }) {
  return page.evaluate(
    async ({ seed, n }) => {
      function mulberry32(a) {
        return function () {
          a |= 0;
          a = (a + 0x6d2b79f5) | 0;
          let t = Math.imul(a ^ (a >>> 15), 1 | a);
          t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
          return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
        };
      }
      const rng = mulberry32(seed);
      const pick = (arr) => arr[Math.floor(rng() * arr.length)];
      const h = window.__scoreEditorHarness;
      const stringCount = h.stringCount();
            // restToNote takes a rest ordinal (h.restCount()); deletes supply the
            // rests. Duration and dots shift later onsets, which the audit checks.
      const OPS = [
        "fret",
        "string",
        "accidental",
        "enharmonic",
        "tie",
        "voice",
        "delete",
        "restToNote",
        "rangeString",
        "duration",
        "dots",
      ];
      const DURATIONS = ["whole", "half", "quarter", "eighth", "16th"];
      const opCounts = {};
      let applied = 0;
      let refused = 0;
      let firstBadStep = -1;
      let firstBad = null;
      let firstAuditBadStep = -1;
      let firstAuditBad = null;
      let restSkipped = 0;
            // The widest range a rangeString covered: an extension stops at a rest, a
            // voice change and the document edge.
      let rangeWidest = 0;
      const steps = [];
      for (let i = 0; i < n; i++) {
        const op = pick(OPS);
        let ordinal;
        let arg = null;
        if (op === "restToNote") {
          const restCount = h.restCount();
          if (restCount === 0) {
                        // No rest yet; an earlier delete supplies one.
            restSkipped += 1;
            continue;
          }
          ordinal = Math.floor(rng() * restCount);
          arg = { string: 1 + Math.floor(rng() * stringCount), fret: Math.floor(rng() * 13) };
        } else {
          const count = h.count();
          if (count === 0) break;
          ordinal = Math.floor(rng() * count);
          if (op === "rangeString") arg = { k: Math.floor(rng() * 4), string: 1 + Math.floor(rng() * stringCount) };
          else if (op === "fret") arg = Math.floor(rng() * 13);
          else if (op === "string") arg = 1 + Math.floor(rng() * stringCount);
          else if (op === "accidental") arg = pick([-2, -1, 0, 1, 2]);
          else if (op === "enharmonic") arg = pick([-1, 1]);
          else if (op === "voice") arg = 1 + Math.floor(rng() * 3);
          else if (op === "duration") arg = pick(DURATIONS);
          else if (op === "dots") arg = Math.floor(rng() * 3);
        }
        const r = await h.apply(ordinal, op, arg);
        if (op === "rangeString" && r.range && r.range.length > rangeWidest) rangeWidest = r.range.length;
        opCounts[op] = (opCounts[op] ?? 0) + 1;
        if (r.applied) applied += 1;
        if (r.refused) refused += 1;
        steps.push({ i, op, ordinal, arg, applied: r.applied, refused: r.refused, divergenceOk: r.divergenceOk });
        if (r.divergenceOk === false && firstBadStep < 0) {
          firstBadStep = i;
          firstBad = { step: steps[steps.length - 1], audit: h.audit() };
          break;
        }
        const stepAudit = h.audit();
        if (!stepAudit.ok && firstAuditBadStep < 0) {
          firstAuditBadStep = i;
          firstAuditBad = { step: steps[steps.length - 1], divergences: stepAudit.divergences };
          break;
        }
      }
      return {
        seed,
        n,
        applied,
        refused,
        opCounts,
        restSkipped,
        rangeWidest,
        firstBadStep,
        firstBad,
        firstAuditBadStep,
        firstAuditBad,
        finalText: h.text(),
        finalCount: h.count(),
        renderCount: window.__scoreEditor.noteCount(),
        audit: h.audit(),
      };
    },
    { seed, n },
  );
}

// Changes ordinal 0's fret in the document only, skipping the re-render; returns
// the note before, whether it applied, and the audit after.
export function plantStaleDivergence(page) {
  return page.evaluate(() => {
    const h = window.__scoreEditorHarness;
    const before = h.noteAt(0);
    const changed = h.corrupt(
      0,
      "fret",
      (before.fret + 5) % 13 === before.fret ? before.fret + 1 : (before.fret + 5) % 13,
    );
    const audit = h.audit();
    return { before, changed: changed.changed, audit };
  });
}

// Heals a planted divergence with a real edit to a different fret: re-applying
// the current one is a no-op that skips the reload.
export function healStaleDivergence(page) {
  return page.evaluate(async () => {
    const h = window.__scoreEditorHarness;
    const now = h.noteAt(0);
    const other = (now.fret + 1) % 13;
    await h.apply(0, "fret", other);
    return { audit: h.audit(), applied: h.noteAt(0).fret === other };
  });
}
