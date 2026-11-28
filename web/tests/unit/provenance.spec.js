// How a transcription's meter, key and tuning are sorted into "read off the
// page" and "assumed" (#103); the wording is the feature.
import { expect, test } from "@playwright/test";

import {
  keySignatureLabel,
  sourceKind,
  transcriptionProvenance,
  tuningStatement,
} from "../../src/lib/provenance.js";

// Nothing could be read: common, since 18% of first pages lose their printed meter.
const ASSUMED_EVERYTHING = {
  time_signature: [4, 4],
  time_signature_source: "not detected (assumed 4/4)",
  key_fifths: 0,
  key_signature_source: "not detected (assumed no key signature)",
  tuning: ["E2", "A2", "D3", "G3", "B3", "E4"],
  tuning_label: null,
  tuning_unread: [],
};

test("what the extractor read and what it assumed end up in different groups", () => {
  const assumed = transcriptionProvenance(ASSUMED_EVERYTHING);
  expect(assumed.read).toEqual([]);
  expect(assumed.assumed).toEqual(["4/4", "no key signature"]);
  expect(assumed.supplied).toEqual([]);

  const read = transcriptionProvenance({
    time_signature: [6, 8],
    time_signature_source: "glyph-decoded",
    key_fifths: -3,
    key_signature_source: "glyph-decoded",
  });
  expect(read.read).toEqual(["6/8", "3 flats"]);
  expect(read.assumed).toEqual([]);

  // A meter the person typed is neither, and saying so confirms it was used.
  const supplied = transcriptionProvenance({
    ...ASSUMED_EVERYTHING,
    time_signature: [3, 4],
    time_signature_source: "manual override",
  });
  expect(supplied.supplied).toEqual(["3/4"]);
  expect(supplied.assumed).toEqual(["no key signature"]);

  // The tuning is in none of them (see tuningStatement).
  for (const tuning of [
    { tuning: ["E2", "A2", "D3", "G3", "B3", "E4"], tuning_label: null },
    { tuning: ["D2", "A2", "D3", "G3", "B3", "E4"], tuning_label: "Drop D" },
  ]) {
    const groups = transcriptionProvenance({ ...ASSUMED_EVERYTHING, ...tuning });
    const said = [...groups.read, ...groups.assumed, ...groups.supplied].join(" ");
    expect(said, JSON.stringify(tuning)).not.toMatch(/tuning|Drop D/);
  }
});

test("a row that records nothing claims nothing, in either direction", () => {
  // A hand-edited or older row has measured nothing, so it claims neither.
  for (const t of [null, undefined, {}, { source: "edited", warnings: [] }]) {
    const groups = transcriptionProvenance(t);
    expect(groups.read, JSON.stringify(t)).toEqual([]);
    expect(groups.assumed, JSON.stringify(t)).toEqual([]);
    expect(groups.supplied, JSON.stringify(t)).toEqual([]);
    expect(tuningStatement(t), JSON.stringify(t)).toBeNull();
  }
});

test("a source string this version does not know is reported as neither, rather than guessed at", () => {
  // An unknown source is neither: "read" may be false, and so may "assumed".
  expect(sourceKind("decoded-by-some-later-method")).toBeNull();
  expect(sourceKind("")).toBeNull();
  expect(sourceKind(null)).toBeNull();
  expect(sourceKind(undefined)).toBeNull();
  expect(sourceKind("glyph-decoded")).toBe("read");
  expect(sourceKind("auto-detected")).toBe("read");
  expect(sourceKind("manual override")).toBe("supplied");
  expect(sourceKind("not detected")).toBe("assumed");
  expect(sourceKind("not detected (assumed 4/4)")).toBe("assumed");

  const groups = transcriptionProvenance({
    ...ASSUMED_EVERYTHING,
    time_signature_source: "decoded-by-some-later-method",
  });
  expect(groups.read).not.toContain("4/4");
  expect(groups.assumed).not.toContain("4/4");
});

test("a recognised tuning name is stated as a name, and never as a tuning that was read", () => {
  // The extractor matches the words "Drop D": a recognised name, not the strings.
  const named = tuningStatement({ ...ASSUMED_EVERYTHING, tuning_label: "Drop D" });
  expect(named.kind).toBe("recognised");
  expect(named.text).toBe("Tuning: the page names Drop D. Nothing else about the tuning was read.");
  expect(named.text).not.toMatch(/\bread from the page\b/i);
});

test("a tuning that came from the assigned instrument is stated plainly, as the strongest source there is", () => {
  // #72: the assigned instrument's tuning wins, and its strings are named so a
  // wrong instrument is easy to spot.
  const fromInstrument = tuningStatement({
    ...ASSUMED_EVERYTHING,
    tuning_source: "instrument",
    tuning: ["D2", "A2", "D3", "G3", "A3", "D4"],
  });
  expect(fromInstrument.kind).toBe("recognised");
  expect(fromInstrument.text).toBe(
    "Tuning: from the instrument assigned when it was transcribed (D2 A2 D3 G3 A3 D4).",
  );
  // No caveat, even over a page that names its own tuning.
  const overLabel = tuningStatement({
    ...ASSUMED_EVERYTHING,
    tuning_source: "instrument",
    tuning: ["D2", "A2", "D3", "G3", "A3", "D4"],
    tuning_label: "Drop D",
  });
  expect(overLabel.kind).toBe("recognised");
  expect(overLabel.text).toMatch(/from the instrument assigned when it was transcribed/);

  // An unread capo or half-step-down instruction still shifts the pitches, so
  // the caveat stays.
  const withCapo = tuningStatement({
    ...ASSUMED_EVERYTHING,
    tuning_source: "instrument",
    tuning: ["D2", "A2", "D3", "G3", "A3", "D4"],
    tuning_unread: ["capo 2"],
  });
  expect(withCapo.kind).toBe("incomplete");
  expect(withCapo.text).toBe(
    "Tuning: from the instrument assigned when it was transcribed (D2 A2 D3 G3 A3 D4), but the page " +
      "also says capo 2, which Fermata does not read — so the pitches sounded are not the " +
      "pitches printed.",
  );
});

test("a printed tuning instruction the extractor discards makes the tuning incomplete, and says which", () => {
  // A half-step-down or capo instruction makes the recorded array wrong.
  const capo = tuningStatement({
    ...ASSUMED_EVERYTHING,
    tuning_label: "Drop D",
    tuning_unread: ["capo 2"],
  });
  expect(capo.kind).toBe("incomplete");
  expect(capo.text).toBe(
    "Tuning: the page names Drop D, and also says capo 2, which Fermata does not read " +
      "— so the pitches sounded are not the pitches printed.",
  );

  // With no name recognised at all, and with more than one instruction.
  const bare = tuningStatement({
    ...ASSUMED_EVERYTHING,
    tuning_unread: ["tune down a half step", "capo 3"],
  });
  expect(bare.kind).toBe("incomplete");
  expect(bare.text).toBe(
    "Tuning: the page says tune down a half step and capo 3, which Fermata does not read " +
      "— so the pitches sounded are not the pitches printed.",
  );
});

test("a tuning with nothing real to say about it says nothing", () => {
  // Standard strings, no name: most of the library, so nothing is said.
  expect(tuningStatement(ASSUMED_EVERYTHING)).toBeNull();
  // #80: unlabelled and not standard can't be an assumption of standard, and
  // nothing records its source.
  expect(
    tuningStatement({ ...ASSUMED_EVERYTHING, tuning: ["C2", "G2", "C3", "F3", "A3", "D4"] }),
  ).toBeNull();
  // Length counts: seven strings whose first six are standard aren't standard.
  expect(
    tuningStatement({ ...ASSUMED_EVERYTHING, tuning: ["E2", "A2", "D3", "G3", "B3", "E4", "A4"] }),
  ).toBeNull();
});

test("a key signature is said the way a person would say it", () => {
  expect(keySignatureLabel(0)).toBe("no key signature");
  expect(keySignatureLabel(1)).toBe("1 sharp");
  expect(keySignatureLabel(4)).toBe("4 sharps");
  expect(keySignatureLabel(-1)).toBe("1 flat");
  expect(keySignatureLabel(-5)).toBe("5 flats");
});
