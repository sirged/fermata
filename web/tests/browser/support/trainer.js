// Instruments and practice history for the drill specs. Both are global to the
// suite's server, so a drill spec clears them before each test.
import { expect } from "@playwright/test";

import { localDay } from "../../../src/lib/practice.js";

/** Today in the local calendar, as the practice API takes it. */
export const today = localDay();

/** Deletes every instrument, this week's goals and every practice session. */
export async function resetTrainer(request) {
  const existing = await (await request.get("/api/instruments")).json();
  for (const instrument of existing) await request.delete(`/api/instruments/${instrument.id}`);
  const goals = (await (await request.get(`/api/practice/goals?today=${today}`)).json()).goals;
  for (const goal of goals) await request.delete(`/api/practice/goals/${goal.id}`);
  const sessions = (
    await (await request.get("/api/practice/sessions?limit=1000")).json()
  ).sessions;
  for (const session of sessions) await request.delete(`/api/practice/sessions/${session.id}`);
}

/** Saves an instrument through the real endpoint and returns its row. */
export async function addInstrument(request, definition) {
  const res = await request.post("/api/instruments", { data: definition });
  expect(res.ok(), await res.text()).toBe(true);
  return res.json();
}
