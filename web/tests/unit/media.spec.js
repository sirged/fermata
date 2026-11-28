// The debounce the screens' refetching effects share.
import { expect, test } from "@playwright/test";

import { debounced } from "../../src/lib/media.svelte.js";

test("only the last of a burst runs, once its wait is over", async () => {
  const ran = [];
  let cancel = debounced(() => ran.push("a"), 20);
  cancel();
  cancel = debounced(() => ran.push("b"), 20);
  expect(ran).toEqual([]);
  await new Promise((r) => setTimeout(r, 40));
  expect(ran).toEqual(["b"]);
  cancel();
});
