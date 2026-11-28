// Sorts the server's transcription warnings into this score's facts and shared
// caveats. scripts/check-warning-patterns.mjs checks them against the server's wording.

// _TUPLET_WARNING and _TIE_WARNING: the same on every score, so kept out of
// the per-score list and its count.
export const STANDING_LIMITS = [
  { test: /tuplets? \(triplets and similar\) are not detected/i, label: "tuplets aren't detected" },
  {
    test: /a tie is written only where the curve joining its two notes was matched/i,
    label: "a tie across a system break isn't matched",
  },
];

// The bar-conformance sentences. Never total their counts: a bar with one voice
// over and one under counts in both; bars_defective is the total.
export const BAR_RE =
  /^(\d+) of (\d+) bar\(s\) hold (?:more|less) than (?:its|their) time signature allows/i;
