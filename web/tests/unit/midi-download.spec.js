// What Download MIDI does with each exportMidi() answer, including null, which
// no browser test can reach (the button waits for a render).
import { expect, test } from "@playwright/test";

import { MIDI_FAILED, MIDI_NOT_READY, midiDownload } from "../../src/lib/midi-download.js";

test("with nothing drawn yet, there is no MIDI to download and waiting is the advice", () => {
  for (const answer of [null, undefined]) {
    expect(midiDownload(() => answer)).toEqual({ error: MIDI_NOT_READY });
  }
  expect(MIDI_NOT_READY).toBe(
    "There is no MIDI to download yet. Try again once the score has finished drawing.",
  );
});

test("a generator that throws is said to be past retrying, and a file is named from the title", () => {
  expect(
    midiDownload(() => {
      throw new Error("generator failed");
    }),
  ).toEqual({ error: MIDI_FAILED });
  expect(MIDI_FAILED).toContain("Trying again won't help");

  const bytes = new Uint8Array([0x4d, 0x54, 0x68, 0x64]);
  expect(midiDownload(() => ({ bytes, trackCount: 1, title: "Study: no. 3" }))).toEqual({
    filename: "Study no. 3.mid",
    bytes,
  });
});
