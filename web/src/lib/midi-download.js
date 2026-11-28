// What one press of Download MIDI makes: a file, or what to say instead.
import { midiFilename } from "./filename.js";

// Nothing is drawn yet, so waiting is the fix.
export const MIDI_NOT_READY = "There is no MIDI to download yet. Try again once the score has finished drawing.";
// The generator itself failed, which waiting does not change.
export const MIDI_FAILED = "Couldn't turn this score into a MIDI file. Trying again won't help.";

/** `exportMidi` gives null or undefined while nothing is drawn and throws when
 * the generator fails. Returns `{ filename, bytes }` or `{ error }`. */
export function midiDownload(exportMidi) {
  let exported;
  try {
    exported = exportMidi();
  } catch {
    return { error: MIDI_FAILED };
  }
  if (!exported) return { error: MIDI_NOT_READY };
  return { filename: midiFilename(exported.title ?? ""), bytes: exported.bytes };
}
