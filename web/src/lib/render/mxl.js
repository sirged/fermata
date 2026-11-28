// The MusicXML text in a loaded file's bytes, opening an `.mxl` ZIP so the
// navigation reader sees its words; where that fails the reason is published.

const ZIP_SIGNATURE = [0x50, 0x4b, 0x03, 0x04]; // "PK\x03\x04"
const ZIP_EOCD_SIGNATURE = 0x06054b50;
const ZIP_CENTRAL_SIGNATURE = 0x02014b50;
// The end-of-central-directory record is the only fixed point: streamed writers
// zero the sizes in the entry headers.
const ZIP_EOCD_MIN_SIZE = 22;
const ZIP_MAX_COMMENT = 0xffff;

// Published on the host when the document couldn't be read, so a score missing
// its al Coda/al Fine readings for that reason can be told apart.
export const NAVIGATION_UNREAD_CONTAINER = "compressed-container";
export const NAVIGATION_UNREAD_NOT_MUSICXML = "not-musicxml";

/** Whether these bytes open like a ZIP - the only cheap test there is. */
function looksLikeZip(bytes) {
  return bytes.length >= 4 && ZIP_SIGNATURE.every((b, i) => bytes[i] === b);
}

/** A ZIP's entries as `{name, method, start, compressedSize}`, or null. */
function zipEntries(bytes) {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  let eocd = -1;
  const earliest = Math.max(0, bytes.length - ZIP_EOCD_MIN_SIZE - ZIP_MAX_COMMENT);
  for (let i = bytes.length - ZIP_EOCD_MIN_SIZE; i >= earliest; i--) {
    if (view.getUint32(i, true) === ZIP_EOCD_SIGNATURE) {
      eocd = i;
      break;
    }
  }
  if (eocd < 0) return null;
  const count = view.getUint16(eocd + 10, true);
  let offset = view.getUint32(eocd + 16, true);
  const entries = [];
  for (let i = 0; i < count; i++) {
    if (offset + 46 > bytes.length) return null;
    if (view.getUint32(offset, true) !== ZIP_CENTRAL_SIGNATURE) return null;
    const method = view.getUint16(offset + 10, true);
    const compressedSize = view.getUint32(offset + 20, true);
    const nameLength = view.getUint16(offset + 28, true);
    const extraLength = view.getUint16(offset + 30, true);
    const commentLength = view.getUint16(offset + 32, true);
    const localOffset = view.getUint32(offset + 42, true);
    const name = new TextDecoder("utf-8").decode(bytes.subarray(offset + 46, offset + 46 + nameLength));
    // The local header's name and extra lengths can differ from the central
    // directory's, so they are re-read.
    if (localOffset + 30 > bytes.length) return null;
    const localNameLength = view.getUint16(localOffset + 26, true);
    const localExtraLength = view.getUint16(localOffset + 28, true);
    entries.push({
      name,
      method,
      start: localOffset + 30 + localNameLength + localExtraLength,
      compressedSize,
    });
    offset += 46 + nameLength + extraLength + commentLength;
  }
  return entries;
}

/** One entry's bytes, inflated if it was deflated. Null if unreadable. */
async function readZipEntry(bytes, entry) {
  const raw = bytes.subarray(entry.start, entry.start + entry.compressedSize);
  if (entry.method === 0) return raw; // stored
  if (entry.method !== 8) return null; // anything but deflate is not worth guessing at
  if (typeof DecompressionStream === "undefined") return null;
  const stream = new Blob([raw]).stream().pipeThrough(new DecompressionStream("deflate-raw"));
  return new Uint8Array(await new Response(stream).arrayBuffer());
}

/** `{isMusicXmlContainer, text}`: a Guitar Pro 7 file is a ZIP too, so not being
 * a container isn't a failure. The first `.xml` is a fallback for the manifest's. */
async function musicXmlFromContainer(bytes) {
  const entries = zipEntries(bytes);
  if (!entries) return { isMusicXmlContainer: false, text: null };
  const decoder = new TextDecoder("utf-8", { fatal: false });
  const manifest = entries.find((e) => e.name === "META-INF/container.xml");
  const scoreLike = entries.filter((e) => !e.name.startsWith("META-INF/") && /\.(musicxml|xml)$/i.test(e.name));
  if (!manifest && scoreLike.length === 0) return { isMusicXmlContainer: false, text: null };
  let rootName = null;
  if (manifest) {
    const manifestBytes = await readZipEntry(bytes, manifest);
    if (manifestBytes) {
      const doc = new DOMParser().parseFromString(decoder.decode(manifestBytes), "application/xml");
      rootName = doc.querySelector("rootfile")?.getAttribute("full-path") ?? null;
    }
  }
  const entry = (rootName && entries.find((e) => e.name === rootName)) || scoreLike[0];
  if (!entry) return { isMusicXmlContainer: true, text: null };
  const scoreBytes = await readZipEntry(bytes, entry);
  return { isMusicXmlContainer: true, text: scoreBytes ? decoder.decode(scoreBytes) : null };
}

/** `{text, unread}`, at most one set: `unread` is why a document couldn't be
 * reached; both null for non-MusicXML bytes. */
export async function readMusicXml(bytes) {
  try {
    if (looksLikeZip(bytes)) {
      const container = await musicXmlFromContainer(bytes);
      // Only an archive holding MusicXML can be a container this failed to open.
      if (!container.isMusicXmlContainer) return { text: null, unread: null };
      const text = container.text;
      if (text && text.includes("<score-partwise")) return { text, unread: null };
      return { text: null, unread: NAVIGATION_UNREAD_CONTAINER };
    }
    const text = new TextDecoder("utf-8", { fatal: false }).decode(bytes);
    if (text.includes("<score-partwise")) return { text, unread: null };
      // The navigation reader handles part-wise only, so time-wise is reported.
    if (text.includes("<score-timewise")) return { text: null, unread: NAVIGATION_UNREAD_NOT_MUSICXML };
    return { text: null, unread: null };
  } catch (e) {
    console.warn("score-render: could not read the loaded file as a MusicXML document.", e);
    return { text: null, unread: NAVIGATION_UNREAD_NOT_MUSICXML };
  }
}
