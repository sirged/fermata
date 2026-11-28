// Loads tests/spec-floors/: one { file, count, rootSkips?, reason } JSON per
// spec, named browser-<spec>.json or unit-<spec>.json. rootSkips counts tests
// that can't run as root (root reads a chmod 000 file).
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const floorsDir = path.join(path.dirname(fileURLToPath(import.meta.url)), "spec-floors");

export function loadSpecFloors() {
  const entries = [];
  for (const name of fs.readdirSync(floorsDir).sort()) {
    const fullPath = path.join(floorsDir, name);
    // Every file here counts, so anything that isn't a lowercase ".json" file
    // fails loudly rather than being skipped.
    if (!fs.statSync(fullPath).isFile() || !name.endsWith(".json")) {
      throw new Error(
        `tests/spec-floors/${name} is not a readable, lowercase-".json" file. Every file under tests/spec-floors/ ` +
          `is expected to be one and to count toward the floor - rename it, or move it out of this directory.`,
      );
    }
    let parsed;
    try {
      parsed = JSON.parse(fs.readFileSync(fullPath, "utf8"));
    } catch (e) {
      throw new Error(`tests/spec-floors/${name} is not valid JSON: ${e.message}`);
    }
    if (
      typeof parsed !== "object" ||
      parsed === null ||
      Array.isArray(parsed) ||
      typeof parsed.file !== "string" ||
      !Number.isInteger(parsed.count) ||
      parsed.count <= 0 ||
      typeof parsed.reason !== "string" ||
      !parsed.reason
    ) {
      throw new Error(
        `tests/spec-floors/${name} must contain a JSON object with a string "file", a positive integer "count", ` +
          `and a non-empty string "reason".`,
      );
    }
    const rootSkips = parsed.rootSkips ?? 0;
    if (!Number.isInteger(rootSkips) || rootSkips < 0 || rootSkips > parsed.count) {
      throw new Error(
        `tests/spec-floors/${name}: "rootSkips", when present, must be an integer from 0 to "count".`,
      );
    }
    const count = parsed.count - (runningAsRoot() ? rootSkips : 0);
    entries.push({ file: parsed.file, count, reason: parsed.reason, source: name });
  }
  if (entries.length === 0) {
    throw new Error("tests/spec-floors/ has no entries - the floor would silently accept zero tests running.");
  }
  return entries;
}

// process.getuid does not exist on Windows, which has no uid 0 to worry about.
function runningAsRoot() {
  return typeof process.getuid === "function" && process.getuid() === 0;
}
