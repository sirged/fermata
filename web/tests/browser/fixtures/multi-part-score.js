// Route stub for score-multi-part.spec.js (#93), serving the committed
// web/test-fixtures/multi-part.musicxml through the real importer.
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const WEB_ROOT = path.join(here, "..", "..", "..");

// Two <part>s, so two alphaTab tracks (multi-staff.musicxml is one part with
// two staves, which doesn't exercise a second track).
export const MULTI_PART_MUSICXML = fs.readFileSync(path.join(WEB_ROOT, "test-fixtures", "multi-part.musicxml"), "utf-8");

function scoreMeta(id, title) {
    // A file_type other than "pdf" routes Viewer.svelte straight to TabViewer.
  return {
    id,
    title,
    composer: "",
    source: "",
    file_type: "musicxml",
    has_transcription: false,
    favorite: false,
    content_kind: "notation",
    tags: [],
  };
}

/** Score id 30: the two-part fixture above. */
export async function stubMultiPartScore(page) {
  await page.route(`**/api/scores/30`, (route) => route.fulfill({ json: scoreMeta(30, "Two-part fixture") }));
  await page.route(`**/api/scores/30/file`, (route) =>
    route.fulfill({ body: MULTI_PART_MUSICXML, contentType: "application/vnd.recordare.musicxml+xml" }),
  );
  await page.route(`**/api/scores/30/practice`, (route) =>
    route.fulfill({ json: { total_seconds: 0, sessions: [] } }),
  );
}
