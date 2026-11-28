// "Download MIDI" end to end. SMF header: "MThd", a 32-bit length (6), a
// 16-bit format, a 16-bit track count.
import fs from "node:fs";

import { expect, test } from "@playwright/test";

import { downloadedBytes, testFixture } from "./support/files.js";
import { emptyTheLibrary, refuseUnlessThrowaway, uploadScore } from "./support/library.js";
import { openScore, scoreHost as host } from "./support/score.js";

const FIXTURE = testFixture("midi-export-fixture.musicxml");
const SCORE_NAME = "midi-export-fixture.musicxml";
const UNRENDERABLE_FIXTURE = testFixture("unrenderable.musicxml");
const UNRENDERABLE_NAME = "unrenderable-for-midi-export.musicxml";

const EXPECTED_TRACKS = "2";
const EXPECTED_FILENAME = "Fermata MIDI exportfixture.mid";

const OWN_PATHS = [`Uploads/${SCORE_NAME}`, `Uploads/${UNRENDERABLE_NAME}`];

const downloadButton = (page) => page.getByRole("button", { name: "Download MIDI", exact: true });

const uploadFixture = (request, fixturePath, name) => uploadScore(request, name, fs.readFileSync(fixturePath));

test.describe("Download MIDI", () => {
  test.beforeEach(async ({ request }) => {
    await refuseUnlessThrowaway(request, { allowed: (s) => OWN_PATHS.includes(s.path) });
  });

  test.afterEach(async ({ request }) => {
    await emptyTheLibrary(request);
  });

  test("downloads a real MIDI file whose header and track count match the render, with a sanitised filename", async ({
    page,
    request,
  }) => {
    const consoleErrors = [];
    page.on("console", (m) => {
      if (m.type() === "error") consoleErrors.push(m.text());
    });
    page.on("pageerror", (e) => consoleErrors.push(String(e)));

    const score = await uploadFixture(request, FIXTURE, SCORE_NAME);
    await openScore(page, score.id);

    // The renderer's track count, which the SMF header is checked against.
    await expect(host(page)).toHaveAttribute("data-score-tracks", EXPECTED_TRACKS);

    const button = downloadButton(page);
    await expect(button).toBeEnabled({ timeout: 10_000 });

    const downloadPromise = page.waitForEvent("download");
    await button.click();
    const download = await downloadPromise;

    // Chromium reports the suggested filename with U+00A0 for each space; the
    // <a download> the page sets has plain spaces.
    expect(download.suggestedFilename().replace(/\u00a0/g, " ")).toBe(EXPECTED_FILENAME);

    const bytes = await downloadedBytes(download, "downloaded.mid");

    expect(bytes.length, "the downloaded file is suspiciously small").toBeGreaterThan(100);
    expect(bytes.subarray(0, 4).toString("ascii"), "missing the MThd header").toBe("MThd");
    // Bytes 8-9: the SMF format (big-endian uint16) - 1 == MidiFileFormat.MultiTrack.
    const format = bytes.readUInt16BE(8);
    expect(format, "expected MidiFileFormat.MultiTrack (1), not the Type-0 default").toBe(1);
    // Bytes 10-11: the track count.
    const headerTrackCount = bytes.readUInt16BE(10);
    expect(headerTrackCount, "the SMF header's track count").toBe(Number(EXPECTED_TRACKS));

    expect(consoleErrors).toEqual([]);
  });

  test("the control is disabled for a score that fails to render", async ({ page, request }) => {
    const score = await uploadFixture(request, UNRENDERABLE_FIXTURE, UNRENDERABLE_NAME);
    // Not openScore(): no profile accepts these staves, so the view is hidden;
    // data-score-profiles turning "" is the sync point.
    await page.goto(`/#/score/${score.id}`);
    await expect(host(page)).toHaveAttribute("data-score-profiles", "", { timeout: 30_000 });

    await expect(downloadButton(page)).toBeDisabled();
  });
});
