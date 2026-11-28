// disclosureRows() called directly. disclosures.js has no runes and no imports
// so this can import it; the screen is score-compare-disclosures.spec.js's job.
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { expect, test } from "@playwright/test";

import { DISCLOSURE_ROWS, disclosureRows } from "../../src/lib/disclosures.js";

// The vendored API key list, checked against the server by
// test_disclosure_keys.py. Read with fs, not a JSON import assertion.
const VENDORED_KEYS = JSON.parse(
  fs.readFileSync(
    path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "disclosure-keys.json"),
    "utf8",
  ),
);

// Every counter present, as a current extraction stores it.
function baseTranscription(overrides = {}) {
  const t = {};
  for (const row of DISCLOSURE_ROWS) {
    t[row.key] = 0;
    if (row.barsKey) t[row.barsKey] = [];
  }
  return { ...t, ...overrides };
}

test("a counter that is exactly 0 is hidden - a clean transcription shows no disclosure rows at all", () => {
  expect(disclosureRows(baseTranscription())).toEqual([]);
});

test("every counter the issue lists renders its own row with its label and value when non-zero", () => {
  for (const row of DISCLOSURE_ROWS) {
    const t = baseTranscription({ [row.key]: 3 });
    if (row.barsKey) t[row.barsKey] = [4, 9, 12];
    const rows = disclosureRows(t);
    const found = rows.find((r) => r.key === row.key);
    expect(found, `${row.key} did not produce a row`).toBeTruthy();
    expect(found.label).toBe(row.label);
    expect(found.measured).toBe(true);
    expect(found.value).toBe(3);
    expect(rows).toHaveLength(1);
  }
});

test("a bar list rides along as the row's detail, and an empty one renders none", () => {
  const withBars = disclosureRows(
    baseTranscription({ repeats_unread: 2, repeats_unread_bars: [5, 8] }),
  );
  expect(withBars).toEqual([
    expect.objectContaining({ key: "repeats_unread", value: 2, bars: [5, 8], barUnit: "bar" }),
  ]);

  // A counter with no bars field at all (e.g. coincident_unsplit_pairs) never
  // claims one.
  const noBars = disclosureRows(baseTranscription({ coincident_unsplit_pairs: 4 }));
  expect(noBars).toEqual([
    expect.objectContaining({ key: "coincident_unsplit_pairs", value: 4, bars: [] }),
  ]);
});

test("systems_unread's list is pages, not bars, and says so", () => {
  const rows = disclosureRows(
    baseTranscription({ systems_unread: 1, systems_unread_pages: [7] }),
  );
  expect(rows).toEqual([
    expect.objectContaining({ key: "systems_unread", barUnit: "page", bars: [7] }),
  ]);
});

test("a null counter beside real measured siblings renders as 'not measured', distinct from zero", () => {
  // A row from before nav_marks (#134) was computed.
  const t = baseTranscription({ repeats_unread: 3, nav_marks_unresolved: null });
  const rows = disclosureRows(t);
  const navRow = rows.find((r) => r.key === "nav_marks_unresolved");
  expect(navRow).toBeTruthy();
  expect(navRow.measured).toBe(false);
  expect(navRow.value).toBeNull();
  expect(navRow.value).not.toBe(0);

  const repeatsRow = rows.find((r) => r.key === "repeats_unread");
  expect(repeatsRow.measured).toBe(true);
  expect(repeatsRow.value).toBe(3);
});

test("a row with every counter null (a hand edit, or one wholly predating the counters) shows nothing at all", () => {
  // A saved edit nulls every field; a list of "not measured" lines would be noise.
  const allNull = {};
  for (const row of DISCLOSURE_ROWS) allNull[row.key] = null;
  expect(disclosureRows(allNull)).toEqual([]);
});

test("no transcription at all renders no rows", () => {
  expect(disclosureRows(null)).toEqual([]);
  expect(disclosureRows(undefined)).toEqual([]);
});

test("undefined is treated the same as null for both the per-row and per-family gates", () => {
  const t = baseTranscription({ repeats_unread: 5 });
  delete t.nav_marks_unresolved;
  const navRow = disclosureRows(t).find((r) => r.key === "nav_marks_unresolved");
  expect(navRow.measured).toBe(false);
});

// DISCLOSURE_ROWS is checked both ways against disclosure-keys.json. Each
// family is gated on its own (#294): an old row can carry one and not the other.
const BAR_KEYS = DISCLOSURE_ROWS.filter((row) => row.family === "bar").map((row) => row.key);
const STRUCTURAL_KEYS = DISCLOSURE_ROWS.filter((row) => row.family !== "bar").map((row) => row.key);

test("a legacy blob with bar counters but no structural ones renders exactly the bar rows", () => {
  const t = {};
  for (const key of STRUCTURAL_KEYS) t[key] = null; // never computed on this old blob
  for (const key of BAR_KEYS) t[key] = 2; // measured, and non-zero so it would render
  for (const row of DISCLOSURE_ROWS) {
    if (row.barsKey) t[row.barsKey] = row.family === "bar" ? [1, 2] : [];
  }

  const rows = disclosureRows(t);
  const renderedKeys = rows.map((r) => r.key).sort();
  expect(renderedKeys).toEqual([...BAR_KEYS].sort());
  for (const row of rows) {
    expect(row.measured).toBe(true);
    expect(row.value).toBe(2);
  }
});

test("the converse legacy blob - structural counters measured, bars null - renders exactly the structural rows", () => {
  const t = {};
  for (const key of BAR_KEYS) t[key] = null; // never computed on this old blob
  for (const key of STRUCTURAL_KEYS) t[key] = 2; // measured, and non-zero so it would render
  for (const row of DISCLOSURE_ROWS) {
    if (row.barsKey) t[row.barsKey] = row.family !== "bar" ? [3] : [];
  }

  const rows = disclosureRows(t);
  const renderedKeys = rows.map((r) => r.key).sort();
  expect(renderedKeys).toEqual([...STRUCTURAL_KEYS].sort());
  for (const row of rows) {
    expect(row.measured).toBe(true);
    expect(row.value).toBe(2);
  }
});

test("family is required on every row - a row with no family throws rather than silently defaulting to structural", () => {
  // DISCLOSURE_ROWS is the shared array, so the bad row is pushed and popped.
  const bad = { key: "__test_row_with_no_family__" };
  DISCLOSURE_ROWS.push(bad);
  try {
    expect(() => disclosureRows({ __test_row_with_no_family__: 1 })).toThrow();
  } finally {
    DISCLOSURE_ROWS.pop();
  }
});

test("DISCLOSURE_ROWS carries exactly the vendored disclosure-keys.json key set - no more, no fewer", () => {
  const configKeys = DISCLOSURE_ROWS.map((row) => row.key).sort();
  const vendoredKeys = [...VENDORED_KEYS].sort();
  const missing = vendoredKeys.filter((k) => !configKeys.includes(k));
  const stale = configKeys.filter((k) => !vendoredKeys.includes(k));
  expect(missing, `disclosure-keys.json lists key(s) DISCLOSURE_ROWS has no row for: ${missing}`).toEqual([]);
  expect(stale, `DISCLOSURE_ROWS has row(s) no longer in disclosure-keys.json: ${stale}`).toEqual([]);
  // Also catches a duplicate key, which the two filters above would miss.
  expect(configKeys).toEqual(vendoredKeys);
});
