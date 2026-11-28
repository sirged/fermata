// Handing the reader a file the page made: an export, a MIDI file.

// Some Safari and Firefox versions cancel a download whose URL is revoked
// straight after the click, so the URL is kept this long first.
export const REVOKE_AFTER_MS = 60_000;

/** Save `blob` as `name` through a temporary link. */
export function saveBlob(blob, name, { urls = globalThis.URL, doc = globalThis.document } = {}) {
  const url = urls.createObjectURL(blob);
  const a = doc.createElement("a");
  a.href = url;
  a.download = name;
  doc.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => urls.revokeObjectURL(url), REVOKE_AFTER_MS);
}
