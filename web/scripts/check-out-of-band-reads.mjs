// Flags a browser test that acts on the page, then reads through the request context
// with nothing ordering the read after the action's write. A line scan of tests/browser/,
// biased toward flagging: a false positive takes `// out-of-band-ok: <reason>` on the
// read's line or the line above. Pinned by tests/unit/out-of-band-check.spec.js.
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));

// A page action a later read might race. A bare `.type()` is a getter (a
// console message's type), so `.type(` needs an argument.
const ACTION_RE =
  /\.(?:click|fill|press|check|uncheck|selectOption|dragTo|setInputFiles|dispatchEvent)\(|\.type\((?!\s*\))/;
// Orders a later read after the action: a retrying assertion, a wait, or a reload/goto.
const BARRIER_RE =
  /\b(await expect\(|\.toPass\(|expect\.poll\(|waitForResponse\(|waitForFunction\(|waitForLoadState\(|waitForSelector\(|waitForURL\(|page\.reload\(|page\.goto\()/;
// A read through Playwright's APIRequestContext, unordered against the page.
const READ_RE = /\brequest\.(get|post|patch|put|delete)\(/;
// A retrying block: reads inside are retried until they pass.
const RETRY_BLOCK_RE = /(expect\.poll\(|expect\(async \(\)|expect\(async function)/;
// The same poll split over two lines.
const EXPECT_AT_END_RE = /\bexpect\s*$/;
const POLL_AT_START_RE = /^\s*\.poll\(/;
const TEST_BOUNDARY_RE = /^\s*test(\.\w+)?\(/;
// A function declaration, or a const bound to a function expression or arrow
// (a parenthesised parameter list is confirmed by arrowAt).
const DECLARATION_RE = /^\s*(?:export\s+)?(?:async\s+)?function\s*\*?\s*(\w+)\s*\(/;
const FUNCTION_EXPRESSION_RE = /^\s*(?:export\s+)?(?:const|let)\s+(\w+)\s*=\s*(?:async\s+)?function\b/;
const BARE_ARROW_RE = /^\s*(?:export\s+)?(?:const|let)\s+(\w+)\s*=\s*(?:async\s+)?\w+\s*=>/;
const ARROW_START_RE = /^\s*(?:export\s+)?(?:const|let)\s+(\w+)\s*=\s*(?:async\s*)?\(/;
// A top-level declaration in a support file, bounding units of other code.
const HELPER_BOUNDARY_RE = /^(?:export\s+)?(?:async\s+)?function\s+(\w+)|^(?:export\s+)?(?:const|let)\s+(\w+)\s*=/;
const ACK_RE = /\/\/\s*out-of-band-ok\b/;
const IMPORT_RE = /import\s*\{([^}]*)\}\s*from\s*["']([^"']+)["']/g;

/** A line with string literals emptied and any `//` comment dropped, for
 *  bracket counting. Regex literals and multi-line templates are left as is. */
function codeOf(line) {
  const code = line
    .replace(/"(?:[^"\\]|\\.)*"/g, '""')
    .replace(/'(?:[^'\\]|\\.)*'/g, "''")
    .replace(/`(?:[^`\\$]|\\.)*`/g, "``");
  const comment = code.indexOf("//");
  return comment === -1 ? code : code.slice(0, comment);
}

function netBrackets(line) {
  const code = codeOf(line);
  const opens = (code.match(/[{(]/g) ?? []).length;
  const closes = (code.match(/[})]/g) ?? []).length;
  return opens - closes;
}

const indentOf = (line) => line.match(/^\s*/)[0].length;

/** Whether the parenthesis ARROW_START_RE ended on, at line `start`, closes
 *  onto `=>` within a few lines: an arrow's parameter list, not a call or a
 *  parenthesised value. */
function arrowAt(lines, start, open) {
  let depth = 0;
  for (let i = start; i < Math.min(lines.length, start + 30); i++) {
    const code = codeOf(lines[i]);
    for (let c = i === start ? open : 0; c < code.length; c++) {
      if (code[c] === "(") depth += 1;
      else if (code[c] === ")" && --depth === 0) {
        const after = [code.slice(c + 1), ...lines.slice(i + 1, i + 3).map(codeOf)].join(" ");
        return /^\s*=>/.test(after);
      }
    }
  }
  return false;
}

/** The name of the function defined at line `i`, or null. */
function definitionAt(lines, i) {
  const line = lines[i];
  const named = line.match(DECLARATION_RE) ?? line.match(FUNCTION_EXPRESSION_RE) ?? line.match(BARE_ARROW_RE);
  if (named) return named[1];
  const arrow = codeOf(line).match(ARROW_START_RE);
  return arrow && arrowAt(lines, i, arrow[0].length - 1) ? arrow[1] : null;
}

/** The last line of the definition starting at `start`: where its brackets close,
 *  unless the next line continues it. A line back at its own indent ends it anyway,
 *  so a miscounted bracket can't swallow the tests after it. */
function definitionEnd(lines, start) {
  const indent = indentOf(lines[start]);
  let depth = 0;
  for (let i = start; i < lines.length; i++) {
    const line = lines[i];
    if (i > start && line.trim() !== "" && indentOf(line) <= indent && !/^\s*[)\]}.?]/.test(line)) return i - 1;
    depth += netBrackets(line);
    if (depth > 0 || /=>\s*$/.test(codeOf(line))) continue;
    const next = lines.slice(i + 1).find((l) => l.trim() !== "");
    if (next !== undefined && /^\s*\??\./.test(next)) continue;
    return i;
  }
  return lines.length - 1;
}

/** Splits a file into the lines that run where they sit (`flow`) and one
 *  unit per function it defines, nested ones included. */
function splitUnits(lines) {
  const owner = new Array(lines.length).fill(-1);
  const defs = [];
  const walk = (from, to, parent) => {
    for (let i = from; i <= to; i++) {
      const name = definitionAt(lines, i);
      if (!name) continue;
      const end = Math.min(definitionEnd(lines, i), to);
      const index = defs.length;
      defs.push({ name, topLevel: parent === -1, indices: [] });
      for (let j = i; j <= end; j++) owner[j] = index;
      walk(i + 1, end, index);
      i = end;
    }
  };
  walk(0, lines.length - 1, -1);
  const flow = [];
  owner.forEach((o, i) => (o === -1 ? flow : defs[o].indices).push(i));
  return { flow, defs };
}

/** `flow` cut into units where `boundary` matches, named by its capture; lines
 *  before the first are an unnamed unit, checked but never called. */
function flowUnits(lines, flow, boundary) {
  let current = { name: null, topLevel: true, indices: [] };
  const units = [current];
  for (const i of flow) {
    const m = lines[i].match(boundary);
    if (m) {
      current = { name: m[1] ?? m[2], topLevel: true, indices: [] };
      units.push(current);
    }
    current.indices.push(i);
  }
  return units;
}

/** `import { a as b } from "<support>/..."`: local name b -> helper a. */
function supportAliases(file, text, supportDir) {
  const aliases = new Map();
  for (const m of text.matchAll(IMPORT_RE)) {
    const target = path.resolve(path.dirname(file), m[2]);
    if (!target.startsWith(supportDir + path.sep)) continue;
    for (const part of m[1].split(",")) {
      const [imported, local] = part.trim().split(/\s+as\s+/);
      if (imported && local) aliases.set(local.trim(), imported.trim());
    }
  }
  return aliases;
}

/** A regex matching a call (not the definition) of any helper in `facts` that
 *  `wanted` accepts, by name or local alias. */
function callsTo(facts, aliases, wanted) {
  const names = [...facts].filter(([, fact]) => wanted(fact)).map(([name]) => name);
  for (const [local, imported] of aliases) {
    if (facts.has(imported) && wanted(facts.get(imported))) names.push(local);
  }
  if (names.length === 0) return null;
  return new RegExp(`(?<!function\\s+)\\b(${names.join("|")})\\(`);
}

function callsFor(facts, aliases, { barriers }) {
  return {
    read: callsTo(facts, aliases, (f) => f.reads),
    action: callsTo(facts, aliases, (f) => f.end === "action"),
    barrier: barriers ? callsTo(facts, aliases, (f) => f.end === "barrier") : null,
  };
}

// Scans `indices` of `lines` in order; `boundary` resets the state (null: only at the
// start). `calls` holds regexes for helper calls that read, end on an action or a barrier.
function scanUnit(lines, indices, label, { boundary, calls }) {
  const problems = [];

  let sinceBarrier = false;
  let inRetryBlock = false;
  let retryDepth = 0;
  let last = "neutral";
  let reads = false;

  for (const i of indices) {
    const line = lines[i];
    const lineNo = i + 1;

    if (boundary?.test(line)) {
      sinceBarrier = false;
      inRetryBlock = false;
      retryDepth = 0;
      last = "neutral";
      reads = false;
    }

    if (inRetryBlock) {
      retryDepth += netBrackets(line);
      if (retryDepth <= 0) {
        inRetryBlock = false;
        sinceBarrier = false; // the retry block itself is a barrier
        last = "barrier";
      }
      continue;
    }

    if (RETRY_BLOCK_RE.test(line) || (POLL_AT_START_RE.test(line) && i > 0 && EXPECT_AT_END_RE.test(codeOf(lines[i - 1])))) {
      retryDepth = netBrackets(line);
      inRetryBlock = retryDepth > 0;
      sinceBarrier = false;
      last = "barrier";
      continue;
    }

    const lineBarrier = BARRIER_RE.test(line);
    if (lineBarrier) {
      sinceBarrier = false;
      last = "barrier";
    }

    const inlineRead = READ_RE.test(line);
    const helperRead = calls.read?.exec(line)?.[1] ?? null;
    if (inlineRead || helperRead) {
      reads = true;
      // The marker may sit on the read's line or the line above.
      const acknowledged = ACK_RE.test(line) || (i > 0 && ACK_RE.test(lines[i - 1]));
      if (sinceBarrier && !acknowledged) {
        const what = inlineRead ? "a request.* read" : `a call to ${helperRead}(), which reads through request.*,`;
        problems.push(
          `${label}:${lineNo}: ${what} follows a page ` +
            "action with nothing ordering it after that action's write. Add a " +
            "barrier (await expect(...), waitForResponse(...), or reload/goto) between the " +
            "action and this read, or mark it `// out-of-band-ok: <reason>` if the read " +
            "genuinely cannot race (e.g. it runs before any action in this test).",
        );
      }
      // An inline read is no barrier, and nothing else on its line counts.
      if (inlineRead) continue;
    }

    if (calls.barrier?.test(line)) {
      sinceBarrier = false;
      last = "barrier";
    } else if ((ACTION_RE.test(line) || calls.action?.test(line)) && !lineBarrier) {
      sinceBarrier = true;
      last = "action";
    }
  }

  return { problems, fact: { end: sinceBarrier ? "action" : last, reads } };
}

/** Two definitions sharing a name in one file are classed together, the
 *  stricter way: either reading reads, either ending on an action does. */
function merge(a, b) {
  if (!a) return b;
  const end = a.end === "action" || b.end === "action" ? "action" : a.end === b.end ? a.end : "neutral";
  return { end, reads: a.reads || b.reads };
}

/** Classes every helper `files` define (reads? ends on an action, a barrier or neither?)
 *  until a pass changes nothing; the cap turns a call cycle into a failure. A helper
 *  ending on a barrier is neutral in a test, since that barrier waits for its own work,
 *  so moving code into a helper can add a flag but never remove one. */
function classify(files, known, aliasesOf) {
  let own = new Map(files.map((f) => [f.file, new Map()]));
  let shared = new Map();
  for (let pass = 0; ; pass += 1) {
    if (pass > 50) throw new Error("check-out-of-band-reads: the helpers never settled into one class each");
    const nextOwn = new Map();
    const nextShared = new Map();
    const problems = [];
    for (const f of files) {
      const visible = new Map([...known, ...shared, ...own.get(f.file)]);
      const calls = callsFor(visible, aliasesOf(f.file), { barriers: true });
      const facts = new Map();
      for (const def of f.units.defs) {
        const result = scanUnit(f.lines, def.indices, f.label, { boundary: null, calls });
        problems.push(...result.problems);
        if (def.name === null) continue;
        facts.set(def.name, merge(facts.get(def.name), result.fact));
        if (def.topLevel) nextShared.set(def.name, merge(nextShared.get(def.name), result.fact));
      }
      nextOwn.set(f.file, facts);
    }
    const same = (a, b) => a.size === b.size && [...a].every(([name, x]) => b.get(name)?.end === x.end && b.get(name)?.reads === x.reads);
    const settled = same(nextShared, shared) && files.every((f) => same(nextOwn.get(f.file), own.get(f.file)));
    own = nextOwn;
    shared = nextShared;
    if (settled) return { shared, own, problems };
  }
}

/** Runs the check over a tests/browser-shaped directory (*.spec.js and support/*.js). */
export function checkOutOfBandReads(browserDir) {
  const supportDir = path.join(browserDir, "support");
  const load = (dir, test) =>
    fs.existsSync(dir)
      ? fs
          .readdirSync(dir)
          .filter(test)
          .sort()
          .map((name) => {
            const file = path.join(dir, name);
            const text = fs.readFileSync(file, "utf8");
            const lines = text.split("\n");
            return { file, text, lines, units: splitUnits(lines), label: path.relative(browserDir, file) };
          })
      : [];
  const specs = load(browserDir, (f) => f.endsWith(".spec.js"));
  const support = load(supportDir, (f) => f.endsWith(".js"));
  // Support code outside every definition found is checked too.
  for (const f of support) f.units.defs.push(...flowUnits(f.lines, f.units.flow, HELPER_BOUNDARY_RE));
  const aliases = new Map([...specs, ...support].map((f) => [f.file, supportAliases(f.file, f.text, supportDir)]));
  const aliasesOf = (file) => aliases.get(file) ?? new Map();

  const shared = classify(support, new Map(), aliasesOf);
  const problems = [...shared.problems];
  const specHelpers = new Map();
  for (const spec of specs) {
    const local = classify([spec], shared.shared, aliasesOf);
    problems.push(...local.problems);
    const facts = local.own.get(spec.file);
    specHelpers.set(spec.label, facts);
    const calls = callsFor(new Map([...shared.shared, ...facts]), aliasesOf(spec.file), { barriers: false });
    problems.push(...scanUnit(spec.lines, spec.units.flow, spec.label, { boundary: TEST_BOUNDARY_RE, calls }).problems);
  }
  return { problems, specCount: specs.length, supportCount: support.length, helpers: shared.shared, specHelpers };
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const browserDir = path.resolve(process.argv[2] ?? path.join(here, "..", "tests", "browser"));
  const { problems, specCount, supportCount, helpers, specHelpers } = checkOutOfBandReads(browserDir);
  if (process.env.OUT_OF_BAND_LIST_HELPERS) {
    const list = (facts, prefix) => {
      for (const [name, fact] of [...facts].sort()) console.log(`${fact.end}\t${fact.reads ? "reads" : "-"}\t${prefix}${name}`);
    };
    list(helpers, "");
    for (const [label, facts] of specHelpers) list(facts, `${label}: `);
  }
  if (problems.length) {
    console.error("out-of-band read check failed:\n  " + problems.join("\n  "));
    process.exit(1);
  }
  console.log(`out-of-band read check passed (${specCount} browser spec files, ${supportCount} support files)`);
}
