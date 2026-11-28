// The spec-floor comparison shared by tests/minimum-tests.js and
// scripts/run-browser-tests.mjs. executedByFile maps a web/-relative spec path
// to tests run and not skipped; entries naming the same file are summed.
export function checkSpecFloors(executedByFile, entries) {
  const claimedByFile = new Map();
  for (const entry of entries) {
    claimedByFile.set(entry.file, (claimedByFile.get(entry.file) ?? 0) + entry.count);
  }

  const problems = [];

  // A file that ran with no entry.
  for (const [file, executed] of executedByFile) {
    if (!claimedByFile.has(file)) {
      problems.push(
        `${file} ran ${executed} test(s) but has no entry under tests/spec-floors/ - add one for whatever added those tests.`,
      );
    }
  }

  // An entry whose file ran fewer tests than it claims.
  for (const [file, claimed] of claimedByFile) {
    const executed = executedByFile.get(file) ?? 0;
    if (executed < claimed) {
      problems.push(
        `${file}: tests/spec-floors/ entries claim ${claimed}, only ${executed} ran - the file may be deleted, ` +
          `unwired from the runner, have some of its tests conditionally skipped, or otherwise run fewer than ` +
          `it used to.`,
      );
    }
  }

  const totalClaimed = sumValues(claimedByFile);
  const totalExecuted = sumValues(executedByFile);

  return { ok: problems.length === 0, problems, totalClaimed, totalExecuted };
}

function sumValues(map) {
  let total = 0;
  for (const value of map.values()) total += value;
  return total;
}
