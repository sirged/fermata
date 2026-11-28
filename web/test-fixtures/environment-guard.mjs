// Checks render/profiles.js degrades safely when alphaTab's Environment internals change
// (run by tests/unit/environment-guard.spec.js, or `node test-fixtures/environment-guard.mjs`).
// Each case re-imports profiles.js itself with a cache-busting query, as it reads Environment
// once at import; a fresh score-render.js would re-export the instance already loaded.
import * as alphaTab from "@coderline/alphatab";

let failures = 0;

function check(name, condition, detail) {
  if (condition) {
    console.log(`PASS: ${name}`);
  } else {
    failures += 1;
    console.error(`FAIL: ${name}${detail ? " - " + detail : ""}`);
  }
}

async function freshProfiles() {
  return import(`../src/lib/render/profiles.js?case=${Math.random()}`);
}

const notationStaff = {
  showStandardNotation: true,
  showTablature: false,
  tuning: [],
  showSlash: false,
  showNumbered: false,
};
const tabStaff = {
  showStandardNotation: false,
  showTablature: true,
  tuning: [0, 5, 10, 15, 19, 24],
  showSlash: false,
  showNumbered: false,
};

// ---------------------------------------------------------------- healthy
{
  const warnings = [];
  const originalWarn = console.warn;
  console.warn = (...args) => warnings.push(args[0]);
  const mod = await freshProfiles();
  console.warn = originalWarn;

  check("healthy library: no fallback warning at import", warnings.length === 0, JSON.stringify(warnings));
  check(
    "healthy library: notation-only staff -> [score, scoretab]",
    JSON.stringify(mod.supportedProfiles([{ staves: [notationStaff] }])) === JSON.stringify(["score", "scoretab"]),
  );
  check(
    "healthy library: tab-only staff -> [tab, scoretab]",
    JSON.stringify(mod.supportedProfiles([{ staves: [tabStaff] }])) === JSON.stringify(["tab", "scoretab"]),
  );
  check(
    "healthy library: one track, two staves -> all three",
    JSON.stringify(mod.supportedProfiles([{ staves: [notationStaff, tabStaff] }])) ===
      JSON.stringify(["score", "tab", "scoretab"]),
  );
  check("healthy library: no tracks -> []", JSON.stringify(mod.supportedProfiles([])) === "[]");
}

// Renamed staff ids: staveProfiles keeps the old ids, defaultRenderers expose
// new ones, and every container-shape check still passes.
{
  const original = alphaTab.Environment.defaultRenderers;
  alphaTab.Environment.defaultRenderers = original.map((f) => ({
    staffId: "renamed-" + f.staffId,
    canCreate: (track, staff) => f.canCreate(track, staff),
  }));

  const warnings = [];
  const originalWarn = console.warn;
  console.warn = (...args) => warnings.push(args[0]);
  const mod = await freshProfiles();
  console.warn = originalWarn;

  check("renamed staff ids: a fallback warning fires", warnings.length > 0);
  const result = mod.supportedProfiles([{ staves: [notationStaff] }]);
  check(
    "renamed staff ids: still answers correctly via the fallback, not []",
    result.includes("score"),
    JSON.stringify(result),
  );

  alphaTab.Environment.defaultRenderers = original;
}

// A canCreate that passes the shape guard but throws when called.
{
  const original = alphaTab.Environment.defaultRenderers;
  alphaTab.Environment.defaultRenderers = original.map((f) => ({
    staffId: f.staffId,
    canCreate: () => {
      throw new TypeError("simulated signature change");
    },
  }));

  const mod = await freshProfiles();

  const warningsFirst = [];
  const originalWarn = console.warn;
  console.warn = (...args) => warningsFirst.push(args[0]);
  const result1 = mod.supportedProfiles([{ staves: [notationStaff] }]);
  console.warn = originalWarn;

  check("throwing canCreate: first call recovers instead of throwing", result1.includes("score"));
  check("throwing canCreate: warns exactly once", warningsFirst.length === 1, JSON.stringify(warningsFirst));

  const warningsSecond = [];
  console.warn = (...args) => warningsSecond.push(args[0]);
  const result2 = mod.supportedProfiles([{ staves: [notationStaff] }]);
  console.warn = originalWarn;

  check("throwing canCreate: second call still answers correctly", result2.includes("score"));
  check("throwing canCreate: does not warn again (permanent, not re-armed)", warningsSecond.length === 0);

  alphaTab.Environment.defaultRenderers = original;
}

// Any other throw inside supportedProfiles() still degrades to an array.
{
  const mod = await freshProfiles();
  const malformedTrack = {
    get staves() {
      throw new Error("boom - unrelated to canCreate");
    },
  };
  let threw = false;
  let result;
  try {
    result = mod.supportedProfiles([malformedTrack]);
  } catch {
    threw = true;
  }
  check("unrelated throw inside supportedProfiles(): does not escape", !threw);
  check("unrelated throw inside supportedProfiles(): still returns an array", Array.isArray(result));
}

console.log(failures === 0 ? "\nAll checks passed." : `\n${failures} check(s) failed.`);
process.exit(failures === 0 ? 0 : 1);
