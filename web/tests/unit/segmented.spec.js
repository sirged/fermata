// Which option a key chooses in a segmented control and where Tab lands
// (src/lib/ui/segmented.js), at the edges: nothing chosen, disabled options.
import { expect, test } from "@playwright/test";

import { stepChoice, tabStop } from "../../src/lib/ui/segmented.js";

const options = (...values) => values.map((v) => (typeof v === "object" ? v : { value: v }));
const ABC = options("a", "b", "c");

test("arrows step to the neighbouring option and wrap round, as in a radio group", () => {
  expect(stepChoice(ABC, "a", "ArrowRight")).toBe("b");
  expect(stepChoice(ABC, "b", "ArrowDown")).toBe("c");
  expect(stepChoice(ABC, "c", "ArrowRight")).toBe("a");
  expect(stepChoice(ABC, "b", "ArrowLeft")).toBe("a");
  expect(stepChoice(ABC, "a", "ArrowUp")).toBe("c");
  expect(stepChoice(ABC, "b", "Home")).toBe("a");
  expect(stepChoice(ABC, "b", "End")).toBe("c");
});

test("with nothing chosen, Right picks the first option and Left the last", () => {
  for (const none of [undefined, null, "not an option"]) {
    expect(stepChoice(ABC, none, "ArrowRight")).toBe("a");
    expect(stepChoice(ABC, none, "ArrowDown")).toBe("a");
    expect(stepChoice(ABC, none, "ArrowLeft")).toBe("c");
    expect(stepChoice(ABC, none, "ArrowUp")).toBe("c");
  }
});

test("disabled options are stepped over, including at the ends", () => {
  const some = options({ value: "a", disabled: true }, "b", { value: "c", disabled: true }, "d");
  expect(stepChoice(some, "b", "ArrowRight")).toBe("d");
  expect(stepChoice(some, "d", "ArrowRight")).toBe("b");
  expect(stepChoice(some, "b", "ArrowLeft")).toBe("d");
  expect(stepChoice(some, "b", "Home")).toBe("b");
  expect(stepChoice(some, "b", "End")).toBe("d");
  expect(stepChoice(some, undefined, "ArrowRight")).toBe("b");
  expect(stepChoice(some, undefined, "ArrowLeft")).toBe("d");
  // From a chosen option that has since been disabled, the arrows still move on.
  expect(stepChoice(some, "c", "ArrowRight")).toBe("d");
  expect(stepChoice(some, "c", "ArrowLeft")).toBe("b");
});

test("a key the control does not use, or nothing to choose, moves nothing", () => {
  expect(stepChoice(ABC, "a", "Enter")).toBeNull();
  expect(stepChoice(ABC, "a", "x")).toBeNull();
  expect(stepChoice(options({ value: "a", disabled: true }), "a", "ArrowRight")).toBeNull();
  expect(stepChoice([], undefined, "ArrowRight")).toBeNull();
});

test("Tab lands on the chosen option, or the first that can be chosen", () => {
  expect(tabStop(ABC, "b")).toBe("b");
  expect(tabStop(ABC, undefined)).toBe("a");
  expect(tabStop(ABC, "not an option")).toBe("a");
});

test("a chosen option that is disabled does not take the tab stop away", () => {
  const some = options({ value: "a", disabled: true }, { value: "b", disabled: true }, "c");
  expect(tabStop(some, "b")).toBe("c");
  expect(tabStop(some, undefined)).toBe("c");
  expect(tabStop(options({ value: "a", disabled: true }), "a")).toBeUndefined();
});
