// Export and import from Settings (#58). Never POST trainer or chord attempts:
// with no DELETE route they'd leak into later specs; edit an exported manifest.
import fs from "node:fs";

import { expect, test } from "@playwright/test";

import { buildZip, readZip } from "./fixtures/zip.js";

const exportButton = (page) => page.getByTestId("export-button");
const fileInput = (page) => page.getByTestId("import-file-input");
const importError = (page) => page.getByTestId("import-error");
const importPreview = (page) => page.getByTestId("import-preview");
const importRenames = (page) => page.getByTestId("import-renames");
const importCleaned = (page) => page.getByTestId("import-cleaned");

// Every table a manifest must carry (portability.py's EXPORT_TABLE_NAMES), empty.
function emptyTables() {
  return {
    instruments: [],
    tags: [],
    scores: [],
    score_tags: [],
    transcriptions: [],
    practice_sessions: [],
    practice_goals: [],
    settings: [],
    setlists: [],
    setlist_scores: [],
    trainer_attempts: [],
    trainer_chord_attempts: [],
    trainer_scope_presets: [],
    trainer_scope_preset_strings: [],
  };
}

test("exporting the library downloads a real archive", async ({ page }) => {
  await page.goto("/#/settings");
  // The download event fires only once the server answers; the click resolving doesn't mean that.
  const downloadPromise = page.waitForEvent("download");
  await exportButton(page).click();
  const download = await downloadPromise;
  expect(download.suggestedFilename()).toMatch(/^fermata-export-[0-9]+\.zip$/);
  // path() waits for the download to finish.
  const path = await download.path();
  expect(path).not.toBeNull();
});

test("choosing a file that is not a Fermata archive shows a clear error", async ({ page }) => {
  await page.goto("/#/settings");
  await fileInput(page).setInputFiles({
    name: "not-an-archive.zip",
    mimeType: "application/zip",
    buffer: Buffer.from("this is plainly not a zip file"),
  });
  await expect(importError(page)).toBeVisible();
  await expect(importError(page)).toContainText("zip");
  await expect(importPreview(page)).toHaveCount(0);
});

test("choosing a real exported archive shows what it actually holds", async ({ page }) => {
  await page.goto("/#/settings");
  const downloadPromise = page.waitForEvent("download");
  await exportButton(page).click();
  const download = await downloadPromise;
  const archivePath = await download.path();

  await fileInput(page).setInputFiles(archivePath);
  await expect(importPreview(page)).toBeVisible();
  await expect(importPreview(page)).toContainText("This archive holds");
  await expect(importPreview(page)).toContainText("written");
  await expect(importPreview(page)).toContainText("schema version");
  // tags_reused is always 0 on a dry run, so the zero-fold must hide it.
  await expect(importPreview(page)).not.toContainText("reused");
  // Offered, so this is a real preview, but not clicked (see the file header).
  await expect(page.getByTestId("import-confirm")).toBeVisible();
});

test("a preview names the newer tables too, when the archive actually carries them", async ({
  page,
  request,
}) => {
  // #284. Trainer rows go into the exported manifest (no DELETE route). The
  // upload answers { saved, replaced } (#293), so the score row is polled for.
  const uploadName = "data-portability-seed.musicxml";
  await request.post("/api/upload?folder=Uploads", {
    multipart: {
      file: {
        name: uploadName,
        mimeType: "application/xml",
        buffer: Buffer.from(
          '<?xml version="1.0"?><score-partwise><part-list>' +
            '<score-part id="P1"><part-name>Seed</part-name></score-part>' +
            "</part-list><part id=\"P1\"></part></score-partwise>",
        ),
      },
    },
  });
  let score;
  await expect(async () => {
    const found = (await (await request.get("/api/scores")).json()).find(
      (s) => s.path === `Uploads/${uploadName}`,
    );
    expect(found, `${uploadName} never appeared in the library`).toBeTruthy();
    score = found;
  }).toPass({ timeout: 30_000 });
  const setlist = await (
    await request.post("/api/setlists", { data: { name: "Data portability setlist check" } })
  ).json();
  const preset = await (
    await request.post("/api/trainer/presets", {
      data: {
        name: "Data portability preset check",
        start_fret: 0,
        end_fret: 4,
        strings: [1, 2],
      },
    })
  ).json();
  const attemptsBefore = (await (await request.get("/api/trainer/attempts")).json()).total;
  const chordAttemptsBefore = (
    await (await request.get("/api/trainer/chord-attempts")).json()
  ).total;
  try {
    await request.post(`/api/setlists/${setlist.id}/scores`, { data: { score_id: score.id } });

    await page.goto("/#/settings");
    const downloadPromise = page.waitForEvent("download");
    await exportButton(page).click();
    const download = await downloadPromise;
    const archivePath = await download.path();

    // Add one attempt to each trainer table and re-pack the same files/
    // entries, which still match the hashes the manifest claims.
    const entries = readZip(fs.readFileSync(archivePath));
    const manifestEntry = entries.find((e) => e.name === "manifest.json");
    const manifest = JSON.parse(manifestEntry.data.toString("utf-8"));
    manifest.tables.trainer_attempts.push({
      owner: "local",
      session_id: null,
      drill: "fret_to_note",
      direction: "position_to_note",
      target_string: 6,
      target_fret: 3,
      target_note: "G",
      given_string: null,
      given_fret: null,
      given_note: "G",
      correct: 1,
      response_ms: null,
    });
    manifest.tables.trainer_chord_attempts.push({
      owner: "local",
      session_id: null,
      drill: "chord_flashcards",
      direction: "shape_to_name",
      target_root: "C",
      target_quality: "major",
      target_shape: JSON.stringify([{ string: 5, fret: 3 }]),
      given_root: "C",
      given_quality: "major",
      given_notes: null,
      given_shape: null,
      correct: 1,
      response_ms: null,
    });
    manifestEntry.data = Buffer.from(JSON.stringify(manifest), "utf-8");
    const editedArchive = buildZip(entries);

    await fileInput(page).setInputFiles({
      name: "edited-export.zip",
      mimeType: "application/zip",
      buffer: editedArchive,
    });
    const preview = importPreview(page);
    await expect(preview).toBeVisible();
    await expect(preview).toContainText("setlist");
    await expect(preview).toContainText("setlist entr"); // entry/entries
    await expect(preview).toContainText("saved drill scope");
    await expect(preview).toContainText("drill scope string set");
    await expect(preview).toContainText("fret-to-note drill attempt");
    await expect(preview).toContainText("chord drill attempt");
  } finally {
    await request.delete(`/api/trainer/presets/${preset.id}`);
    await request.delete(`/api/setlists/${setlist.id}`);
    await request.delete(`/api/scores/${score.id}`);
    await request.delete(`/api/trash/${score.id}`);
  }
  expect((await (await request.get("/api/trainer/attempts")).json()).total).toBe(attemptsBefore);
  expect((await (await request.get("/api/trainer/chord-attempts")).json()).total).toBe(
    chordAttemptsBefore,
  );
});

test("previewing an archive that carries only scores names just that, with every other count folded away", async ({
  page,
}) => {
  // #284. The shared library's export always has several nonzero counts, so
  // only `tables` of a real manifest is replaced, with one scores row.
  await page.goto("/#/settings");
  const downloadPromise = page.waitForEvent("download");
  await exportButton(page).click();
  const download = await downloadPromise;
  const real = JSON.parse(
    readZip(fs.readFileSync(await download.path()))
      .find((e) => e.name === "manifest.json")
      .data.toString("utf-8"),
  );

  const onlyScores = {
    ...real,
    tables: {
      instruments: [],
      tags: [],
      // file_included: false, so no files/ entry is needed.
      scores: [
        {
          id: 1,
          path: "Uploads/only-scores-preview.musicxml",
          hash: "0".repeat(40),
          deleted_at: null,
          file_included: false,
        },
      ],
      score_tags: [],
      transcriptions: [],
      practice_sessions: [],
      practice_goals: [],
      settings: [],
      setlists: [],
      setlist_scores: [],
      trainer_attempts: [],
      trainer_chord_attempts: [],
      trainer_scope_presets: [],
      trainer_scope_preset_strings: [],
    },
  };
  const archive = buildZip([
    { name: "manifest.json", data: Buffer.from(JSON.stringify(onlyScores), "utf-8") },
  ]);

  await fileInput(page).setInputFiles({
    name: "only-scores.zip",
    mimeType: "application/zip",
    buffer: archive,
  });
  await expect(importPreview(page)).toBeVisible();
  // The whole sentence, so a broken fold can't pass as a substring.
  const expected =
    `This archive holds 1 score - nothing else was in the archive, written ` +
    `${real.exported_at} by Fermata ${real.fermata_version}. Read from a schema version ` +
    `${real.schema_version} archive into this Fermata's own schema version ` +
    `${real.schema_version}.`;
  await expect(page.getByTestId("import-counts")).toHaveText(expected);
});

test("previewing an archive that collides with a preset already here shows the rename", async ({
  page,
  request,
}) => {
  // A preset still present when its own export is previewed collides with itself.
  const created = await (
    await request.post("/api/trainer/presets", {
      data: {
        name: "Data portability rename check",
        start_fret: 0,
        end_fret: 4,
        strings: [6],
      },
    })
  ).json();
  try {
    await page.goto("/#/settings");
    const downloadPromise = page.waitForEvent("download");
    await exportButton(page).click();
    const download = await downloadPromise;
    const archivePath = await download.path();

    await fileInput(page).setInputFiles(archivePath);
    await expect(importPreview(page)).toBeVisible();
    await expect(importRenames(page)).toBeVisible();
    // The line names the reason (#260): a collision, not a cleaned name (#268).
    await expect(importRenames(page)).toContainText(
      "Data portability rename check → Data portability rename check (imported) " +
        "(that name was already taken)",
    );
  } finally {
    await request.delete(`/api/trainer/presets/${created.id}`);
  }
});

test("a row a normaliser only tidies is reported before AND after the import, and a clean archive says nothing", async ({
  page,
  request,
}) => {
  // ImportOut.cleaned (#286): only a hand-built manifest can carry a dirty
  // instruments row, as the API normalises them.
  await page.goto("/#/settings");
  const downloadPromise = page.waitForEvent("download");
  await exportButton(page).click();
  const download = await downloadPromise;
  const real = JSON.parse(
    readZip(fs.readFileSync(await download.path()))
      .find((e) => e.name === "manifest.json")
      .data.toString("utf-8"),
  );

  const instrumentName = "Data portability cleaning check";
  const baseRow = {
    id: 1,
    owner: "local",
    kind: "string",
    name: instrumentName,
    fretted: 1,
    string_count: 6,
    fret_count: 19,
    capo: 0,
    reference_pitch: 440.0,
    created_at: "2024-01-01T00:00:00",
    updated_at: "2024-01-01T00:00:00",
  };

  // Python's json.dumps spacing (", "): the server compares the stored text,
  // so JS's compact form would count a clean row as cleaned.
  function pyJsonStringArray(items) {
    return `[${items.map((item) => JSON.stringify(item)).join(", ")}]`;
  }

  function archiveWith(stringPitches) {
    const manifest = {
      ...real,
      tables: {
        ...emptyTables(),
        instruments: [{ ...baseRow, string_pitches: pyJsonStringArray(stringPitches) }],
      },
    };
    return buildZip([
      { name: "manifest.json", data: Buffer.from(JSON.stringify(manifest), "utf-8") },
    ]);
  }

  const cleanArchive = archiveWith(["E2", "A2", "D3", "G3", "B3", "E4"]);
  await fileInput(page).setInputFiles({
    name: "clean-instrument.zip",
    mimeType: "application/zip",
    buffer: cleanArchive,
  });
  await expect(importPreview(page)).toBeVisible();
  await expect(importCleaned(page)).toHaveCount(0);

  // Lowercase is tidied, not refused. Choosing a file resets the previous preview.
  const dirtyArchive = archiveWith(["e2", "A2", "D3", "G3", "B3", "E4"]);
  await fileInput(page).setInputFiles({
    name: "dirty-instrument.zip",
    mimeType: "application/zip",
    buffer: dirtyArchive,
  });
  await expect(importPreview(page)).toBeVisible();
  await expect(importCleaned(page)).toHaveText(
    "1 instrument row was tidied to the stored form.",
  );

  let insertedId;
  try {
    await page.getByTestId("import-confirm").click();
    await expect(page.getByTestId("import-success")).toBeVisible();
    await expect(importCleaned(page)).toHaveText(
      "1 instrument row was tidied to the stored form.",
    );

    const stored = (await (await request.get("/api/instruments")).json()).find(
      (i) => i.name === instrumentName,
    );
    expect(stored, `${instrumentName} never appeared in the library`).toBeTruthy();
    insertedId = stored.id;
    expect(stored.string_pitches[0]).toBe("E2");
  } finally {
    if (insertedId !== undefined) {
      await request.delete(`/api/instruments/${insertedId}`);
    }
  }
});

test("previewing an archive this library already holds says the import would be refused", async ({
  page,
  request,
}) => {
  // The library's own export holds a session already here, which would count twice.
  const logged = await request.post("/api/practice/sessions", {
    data: { activity: "technique", seconds: 300 },
  });
  expect(logged.ok(), await logged.text()).toBe(true);
  const session = await logged.json();
  try {
    await page.goto("/#/settings");
    const downloadPromise = page.waitForEvent("download");
    await exportButton(page).click();
    const download = await downloadPromise;

    await fileInput(page).setInputFiles(await download.path());
    await expect(importPreview(page)).toBeVisible();
    await expect(page.getByTestId("import-refused")).toContainText("imported here before");
    await expect(page.getByTestId("import-confirm")).toBeDisabled();
  } finally {
    await request.delete(`/api/practice/sessions/${session.id}`);
  }
});
