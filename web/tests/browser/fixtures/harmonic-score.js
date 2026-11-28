// The committed extractor output for engraved/harmonic_kinds.pdf: natural
// harmonics at frets 12, 7, 5 (bars 1, 2, 4), artificial at 17, 14 (bars 5, 7).
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const ENGRAVED_DIR = path.join(here, "..", "..", "..", "..", "server", "tests", "fixtures", "engraved");

export const HARMONIC_KINDS_MUSICXML = fs.readFileSync(
  path.join(ENGRAVED_DIR, "harmonic_kinds.transcription.musicxml"),
  "utf-8",
);

/** How many sounding notes the transcription holds. */
export const HARMONIC_KINDS_NOTES =
  (HARMONIC_KINDS_MUSICXML.match(/<note\b/g) ?? []).length - (HARMONIC_KINDS_MUSICXML.match(/<rest\b/g) ?? []).length;
