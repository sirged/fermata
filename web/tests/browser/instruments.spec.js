// The instruments editor on the real build: alphaTab building a player with no
// score, an HTTP soundfont and a hand-built MidiFile is what no mock would show.
import { expect, test } from "@playwright/test";

import { refuseUnlessThrowaway } from "./support/library.js";

const section = (page) => page.locator("section[data-instrument-count]");
const ownedRows = (page) => page.locator(".owned > li");
const editor = (page) => page.locator(".editor");
const editorRows = (page) => page.locator(".editor .strings li");
const savedRows = (page) => page.locator(".owned .strings li");
const editorLabels = (page) => page.locator(".editor label");
const presetPicker = (page) => page.locator(".start select");
const emptyNotice = (page) => page.locator(".empty");
// One error selector, proved by one test to match something, so a toHaveCount(0)
// can't pass silently after a class rename.
const errors = (page) => section(page).locator(".error");

/** A string row as the interface presents it, from either the editor (where the
 * nominal pitch is an input) or a saved instrument (where it is text). */
function readRows(locator) {
  return locator.evaluateAll((rows) =>
    rows.map((r) => ({
      number: r.dataset.string,
      pitch:
        r.querySelector(".string-pitch")?.value.trim() ??
        r.querySelector(".string-pitch-fixed")?.textContent.trim() ??
        null,
      sounding: r.querySelector(".string-sounding")?.textContent.trim() ?? null,
      hz: r.querySelector(".string-hz")?.textContent.trim() ?? null,
      frequency: r.dataset.frequency,
    })),
  );
}

const STANDARD_AT_A440 = [
  { number: "6", pitch: "E2", hz: "82.41 Hz" },
  { number: "5", pitch: "A2", hz: "110.00 Hz" },
  { number: "4", pitch: "D3", hz: "146.83 Hz" },
  { number: "3", pitch: "G3", hz: "196.00 Hz" },
  { number: "2", pitch: "B3", hz: "246.94 Hz" },
  { number: "1", pitch: "E4", hz: "329.63 Hz" },
];

test.beforeEach(async ({ page, request }) => {
    // Refuse anything but the throwaway instance: the cleanup deletes
    // instruments, and a real install has a non-empty library.
  await refuseUnlessThrowaway(request, { because: "these tests delete instruments" });

    // One set of instruments per install, so each test starts from none.
  const existing = await (await request.get("/api/instruments")).json();
  for (const instrument of existing) {
    await request.delete(`/api/instruments/${instrument.id}`);
  }

  await page.addInitScript(() => {
    window.__audioContexts = 0;
    for (const name of ["AudioContext", "webkitAudioContext"]) {
      const Original = window[name];
      if (!Original) continue;
      window[name] = class extends Original {
        constructor(...args) {
          super(...args);
          window.__audioContexts += 1;
        }
      };
    }
  });

    // Peak on the node alphaTab feeds the destination: a soundfont with no
    // voiceable presets renders zeros (#120). --mute-audio mutes only the device.
  await page.addInitScript(() => {
    window.__audioPeak = 0;
    const tap = (node, ctx) => {
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 2048;
      node.connect(analyser);
      const frame = new Float32Array(analyser.fftSize);
      setInterval(() => {
        analyser.getFloatTimeDomainData(frame);
        for (const sample of frame) {
          window.__audioPeak = Math.max(window.__audioPeak, Math.abs(sample));
        }
      }, 25);
    };
    const Worklet = window.AudioWorkletNode;
    if (Worklet) {
      window.AudioWorkletNode = class extends Worklet {
        constructor(ctx, name, options) {
          super(ctx, name, options);
          tap(this, ctx);
        }
      };
    }
        // The fallback when AudioWorklet is unavailable.
    for (const proto of [window.AudioContext?.prototype, window.OfflineAudioContext?.prototype]) {
      if (!proto?.createScriptProcessor) continue;
      const original = proto.createScriptProcessor;
      proto.createScriptProcessor = function (...args) {
        const node = original.apply(this, args);
        tap(node, this);
        return node;
      };
    }
  });

  await page.goto("/#/settings");
  await expect(section(page)).toBeVisible();
});

async function choosePreset(page, key) {
  await page.selectOption(".start select", key);
  await expect(editor(page)).toBeVisible();
}

/** Delete the first saved instrument: Delete, then the confirmation. */
async function deleteFirst(page) {
  await ownedRows(page).first().locator(".delete-instrument").click();
  await ownedRows(page).first().locator(".confirm-delete-yes").click();
}

test("every preset is offered", async ({ page }) => {
  // Polled: the presets arrive after the section is shown, and one read can
  // land before they do.
  const values = () =>
    page.locator(".start select option").evaluateAll((options) =>
      options.map((o) => o.value).filter(Boolean),
    );
  await expect.poll(values).toEqual([
    "guitar-standard",
    "guitar-drop-d",
    "guitar-dadgad",
    "guitar-open-g",
    "guitar-seven-string",
    "bass-four-string",
    "bass-five-string",
    "ukulele",
    "violin",
    "viola",
    "cello",
  ]);
});

test("a preset loads, with a note name and a frequency for every string", async ({ page }) => {
  await choosePreset(page, "guitar-standard");
  await expect(page.locator('.editor input[type="text"]').first()).toHaveValue(
    "Guitar (standard)",
  );
  await expect(editorRows(page)).toHaveCount(6);
  const rows = await readRows(editorRows(page));
  expect(rows.map((r) => ({ number: r.number, pitch: r.pitch, hz: r.hz }))).toEqual(
    STANDARD_AT_A440,
  );
  // string numbers run opposite to list order, as everywhere else
  expect(rows.map((r) => r.number)).toEqual(["6", "5", "4", "3", "2", "1"]);
});

test("the reference pitch moves every string", async ({ page }) => {
  await choosePreset(page, "guitar-standard");
  const reference = page.locator('.editor label:has-text("Reference") input');
  await reference.fill("415");
  // A415, a common Baroque pitch: concert A is 103.75, and the low E follows
  // it down rather than staying at 82.41.
  await expect(editorRows(page).first().locator(".string-hz")).toHaveText("77.72 Hz");
  await expect(editorRows(page).nth(1).locator(".string-hz")).toHaveText("103.75 Hz");
});

test("a string is heard at the reference pitch it is shown at, not at A440", async ({ page }) => {
    // The sounding frequency at each reference, read off a fine spectrum of the
    // rendered audio rather than the readout: at A440, then at A415.
  await page.addInitScript(() => {
    window.__analysers = [];
    const Worklet = window.AudioWorkletNode;
    if (Worklet) {
      window.AudioWorkletNode = class extends Worklet {
        constructor(ctx, name, options) {
          super(ctx, name, options);
          const analyser = ctx.createAnalyser();
          analyser.fftSize = 32768;
          analyser.smoothingTimeConstant = 0;
          this.connect(analyser);
          window.__analysers.push({ analyser, ctx });
        }
      };
    }
    // The strongest frequency between two bounds, interpolated between bins.
    window.__peakHz = (low, high) => {
      let best = null;
      for (const { analyser, ctx } of window.__analysers) {
        const bins = new Float32Array(analyser.frequencyBinCount);
        analyser.getFloatFrequencyData(bins);
        const perBin = ctx.sampleRate / analyser.fftSize;
        for (let i = Math.ceil(low / perBin); i <= Math.floor(high / perBin); i++) {
          if (!best || bins[i] > best.db) {
            const [a, b, c] = [bins[i - 1], bins[i], bins[i + 1]];
            const shift = (a - c) / (2 * (a - 2 * b + c)) || 0;
            best = { db: b, hz: (i + shift) * perBin };
          }
        }
      }
      return best;
    };
  });
  await page.reload();
  await expect(section(page)).toBeVisible();

  const peakNow = () => page.evaluate(() => window.__peakHz(280, 370));

    // Until the last note has left the analyser's window.
  async function untilQuiet() {
    await expect
      .poll(async () => (await peakNow())?.db ?? -Infinity, { intervals: [100], timeout: 15_000 })
      .toBeLessThan(-120);
  }

    // Read once two readings in a row agree: the peak has settled.
  async function heardHz(count) {
    await untilQuiet();
    await editorRows(page).last().locator("button.play").click();
    await expect(section(page)).toHaveAttribute("data-audition-count", String(count), {
      timeout: 30_000,
    });
    let last = null;
    let settled = null;
    await expect
      .poll(
        async () => {
          const peak = await peakNow();
          const steady = peak && peak.db > -90 && last && Math.abs(peak.hz - last.hz) < 0.3;
          last = peak;
          if (steady) settled = peak;
          return Boolean(steady);
        },
        { message: "the note reached the analyser and held still", intervals: [100], timeout: 10_000 },
      )
      .toBe(true);
    return settled.hz;
  }

  await choosePreset(page, "guitar-standard");
  const at440 = await heardHz(1);
  expect(at440).toBeGreaterThan(325);
  expect(at440).toBeLessThan(334);

  await page.locator('.editor label:has-text("Reference") input').fill("415");
  await expect(editorRows(page).last().locator(".string-hz")).toHaveText("310.90 Hz");
  const at415 = await heardHz(2);
  await expect(page.locator(".sounding")).toContainText("310.90 Hz");
  // 415/440 = 0.943; A440 itself would read 1.
  expect(at415 / at440).toBeGreaterThan(0.935);
  expect(at415 / at440).toBeLessThan(0.952);
});

test("clicking a string reaches the synthesiser", async ({ page }) => {
  const soundfontRequests = [];
  page.on("request", (r) => {
    if (/soundfont|\.sf2/.test(r.url())) soundfontRequests.push(r.url());
  });

  await choosePreset(page, "guitar-standard");
  await expect(section(page)).toHaveAttribute("data-audition-count", "0");

  await editorRows(page).first().locator("button.play").click();

    // Generous timeout: the soundfont is about a megabyte.
  await expect(section(page)).toHaveAttribute("data-audition-count", "1", { timeout: 30_000 });
  await expect(section(page)).toHaveAttribute("data-audition-midi", "40");
  await expect(section(page)).toHaveAttribute("data-audition-pitch", "E2");
  await expect(page.locator(".sounding")).toContainText("E2");
  await expect(errors(page)).toHaveCount(0);

  expect(soundfontRequests.length).toBeGreaterThan(0);
  expect(await page.evaluate(() => window.__audioContexts)).toBeGreaterThan(0);
});

test("a string audition is actually audible - not a note-on handed to a synth with nothing to voice it", async ({
  page,
}) => {
    // data-audition-midi is the note handed to the synth even when nothing
    // sounded (#120), so only the audio-peak tap from beforeEach proves a sample.
  await choosePreset(page, "guitar-standard");
  await editorRows(page).first().locator("button.play").click();
  await expect
    .poll(() => page.evaluate(() => window.__audioPeak), {
      message: "expected a non-zero sample to have reached the audio graph",
      timeout: 10_000,
    })
    .toBeGreaterThan(0.01);
});

test("a definition saves and survives a reload", async ({ page, request }) => {
  await choosePreset(page, "guitar-standard");
  await page.locator('.editor input[type="text"]').first().fill("Reload guitar");
  await page.locator(".actions button.primary").click();

  await expect(section(page)).toHaveAttribute("data-instrument-count", "1");
  await expect(ownedRows(page).first().locator(".owned-summary")).toHaveText(
    "6 strings · 22 frets · A440",
  );

  await page.reload();
  await expect(ownedRows(page).first().locator(".owned-name")).toHaveText("Reload guitar");

  // and it is the same tuning, not merely the same name
  const rows = await readRows(savedRows(page));
  expect(rows.map((r) => ({ number: r.number, pitch: r.pitch, hz: r.hz }))).toEqual(
    STANDARD_AT_A440,
  );

    // A saved instrument's numbers come from the server, so they must match the API.
  const [saved] = await (await request.get("/api/instruments")).json();
  expect(saved.strings.map((s) => s.frequency.toFixed(2))).toEqual(
    rows.map((r) => Number(r.frequency).toFixed(2)),
  );
  expect(rows.map((r) => r.hz)).toEqual(saved.strings.map((s) => `${s.frequency.toFixed(2)} Hz`));
});

test("an empty fret count or a capo past the last fret is refused before Save", async ({
  page,
}) => {
  await choosePreset(page, "guitar-standard");
  const save = page.locator(".actions button.primary");
  const frets = page.locator('.editor label:has-text("Frets") input');
  const capo = page.locator('.editor label:has-text("Capo") input');
  let posts = 0;
  page.on("request", (r) => {
    if (r.method() === "POST" && r.url().endsWith("/api/instruments")) posts += 1;
  });
  await expect(save).toBeEnabled();

    // The server refuses a fretted instrument with no fret count.
  await frets.fill("");
  await expect(page.locator(".fret-problem")).toContainText("fret count");
  await expect(save).toBeDisabled();

  await frets.fill("12");
  await expect(page.locator(".fret-problem")).toHaveCount(0);
  await capo.fill("14");
  await expect(page.locator(".fret-problem")).toContainText("capo");
  await expect(save).toBeDisabled();

  // On the last fret it leaves only the open strings.
  await capo.fill("12");
  await expect(page.locator(".fret-problem")).toContainText("leaves nothing to fret");
  await expect(save).toBeDisabled();

  await capo.fill("11");
  await expect(page.locator(".fret-problem")).toHaveCount(0);
  await expect(save).toBeEnabled();
  expect(posts).toBe(0);
});

test("a name or a string the server would refuse is said in the editor, and nothing is sent", async ({
  page,
}) => {
  await choosePreset(page, "guitar-standard");
  const save = page.locator(".actions button.primary");
  const name = page.locator('.editor input[type="text"]').first();
  const lowString = editorRows(page).first().locator(".string-pitch");
  const writes = [];
  page.on("request", (r) => {
    if (r.url().includes("/api/instruments") && r.method() !== "GET") writes.push(r.method());
  });

    // Invisible characters only: the server strips them and refuses the empty name.
  await name.fill("​‍");
  await expect(page.locator(".name-problem")).toHaveText("Give the instrument a name.");
  await expect(save).toBeDisabled();

    // Eighty astral symbols are 160 UTF-16 units; the server counts characters.
  const clefs = "\u{1D11E}".repeat(80);
  await name.fill(clefs);
  await expect(name).toHaveValue(clefs);
  await expect(page.locator(".name-problem")).toHaveCount(0);

  await name.fill("Dropped D guitar");
  await expect(page.locator(".name-problem")).toHaveCount(0);
  await lowString.fill("H2");
  await expect(page.locator(".pitch-problem")).toHaveText(
    'String 6: "H2" is not a pitch name, such as E2, F#2 or Eb3.',
  );
  await expect(save).toBeDisabled();
  await lowString.fill("C-1");
  await expect(page.locator(".pitch-problem")).toContainText("outside the range");
  await expect(save).toBeDisabled();
  expect(writes).toEqual([]);

  await lowString.fill("D2");
  await expect(errors(page)).toHaveCount(0);
  await save.click();
  await expect(section(page)).toHaveAttribute("data-instrument-count", "1");
  await expect(ownedRows(page).first().locator(".owned-name")).toHaveText("Dropped D guitar");
  await expect(savedRows(page).first().locator(".string-pitch-fixed")).toHaveText("D2");
  expect(writes).toEqual(["POST"]);
});

test("the editor holds a draft to the bounds the server serves, not to its own", async ({
  page,
}) => {
    // Served bounds narrower than the real ones, so the editor must read them.
  await page.route("**/api/instruments/limits", async (route) => {
    const response = await route.fetch();
    route.fulfill({ response, json: { ...(await response.json()), max_frets: 20, max_strings: 8 } });
  });
  await page.reload();
  await choosePreset(page, "guitar-standard");
  const save = page.locator(".actions button.primary");
  const frets = page.locator('.editor label:has-text("Frets") input');
  await expect(page.locator(".fret-problem")).toHaveText(
    "The fret count must be a whole number from 1 to 20.",
  );
  await expect(save).toBeDisabled();
  await expect(frets).toHaveAttribute("max", "20");
  await expect(page.locator('.editor label:has-text("Strings") input')).toHaveAttribute("max", "8");

  await frets.fill("20");
  await expect(page.locator(".fret-problem")).toHaveCount(0);
  await expect(save).toBeEnabled();
});

test("a capo changes what is sounded, not what is stored", async ({ page, request }) => {
  await choosePreset(page, "guitar-standard");
  await page.locator('.editor label:has-text("Capo") input').fill("5");

    // Both the nominal tuning and what the capo makes sound.
  await expect(page.locator(".editor .capo-note")).toContainText("capo at fret 5");
  const rows = await readRows(editorRows(page));
  expect(rows.map((r) => `${r.pitch}->${r.sounding}`)).toEqual([
    "E2->A2",
    "A2->D3",
    "D3->G3",
    "G3->C4",
    "B3->E4",
    "E4->A4",
  ]);
  // the frequency shown is the one you hear
  expect(rows[0].hz).toBe("110.00 Hz");

  // and it is the sounding pitch that plays
  await editorRows(page).first().locator("button.play").click();
  await expect(section(page)).toHaveAttribute("data-audition-midi", "45", { timeout: 30_000 });
  await expect(section(page)).toHaveAttribute("data-audition-pitch", "A2");

  await page.locator('.editor input[type="text"]').first().fill("Capo guitar");
  await page.locator(".actions button.primary").click();
  await expect(section(page)).toHaveAttribute("data-instrument-count", "1");

  // Storage is the open, non-capo tuning - what <staff-tuning> records.
  const [saved] = await (await request.get("/api/instruments")).json();
  expect(saved.string_pitches).toEqual(["E2", "A2", "D3", "G3", "B3", "E4"]);
  expect(saved.capo).toBe(5);
  expect(saved.strings[0].pitch).toBe("E2");
  expect(saved.strings[0].sounding_pitch).toBe("A2");
});

test("an unfretted instrument has no fret fields and plays every string", async ({ page }) => {
  await choosePreset(page, "violin");
    // The base selector is proved to match first.
  await expect(editorLabels(page)).not.toHaveCount(0);
  await expect(editorLabels(page).filter({ hasText: "Frets" })).toHaveCount(0);
  await expect(editorLabels(page).filter({ hasText: "Capo" })).toHaveCount(0);
  await expect(editorLabels(page).filter({ hasText: "Strings" })).toHaveCount(1);
  await expect(page.locator(".editor .fretless")).toContainText("no tablature");

  const rows = await readRows(editorRows(page));
  expect(rows.map((r) => `${r.pitch} ${r.hz}`)).toEqual([
    "G3 196.00 Hz",
    "D4 293.66 Hz",
    "A4 440.00 Hz",
    "E5 659.26 Hz",
  ]);

  for (const [index, midi] of [55, 62, 69, 76].entries()) {
    await editorRows(page).nth(index).locator("button.play").click();
    await expect(section(page)).toHaveAttribute("data-audition-midi", String(midi), {
      timeout: 30_000,
    });
  }
  await expect(section(page)).toHaveAttribute("data-audition-count", "4");
});

test("a saved instrument's strings play without opening the editor", async ({ page }) => {
    // A saved row's audition is one click away, capo'd to cover the boundary from
    // the saved-row side.
  await choosePreset(page, "guitar-standard");
  await page.locator('.editor label:has-text("Capo") input').fill("3");
    // choosePreset asserted the editor visible, so going to zero is real.
  await expect(editor(page)).toBeVisible();
  await page.locator(".actions button.primary").click();
  await expect(section(page)).toHaveAttribute("data-instrument-count", "1");
  await expect(editor(page)).toHaveCount(0);

  // string 6 is nominally E2 (40) and sounds G2 (43) with the capo at fret 3
  await savedRows(page).first().locator("button.play").click();
  await expect(section(page)).toHaveAttribute("data-audition-midi", "43", { timeout: 30_000 });
  await expect(section(page)).toHaveAttribute("data-audition-pitch", "G2");
  await expect(page.locator(".sounding")).toContainText("G2");
});

test("the audition readout does not outlive what it describes", async ({ page }) => {
  await choosePreset(page, "violin");
  await page.locator(".actions button.primary").click();
  await expect(section(page)).toHaveAttribute("data-instrument-count", "1");

  await savedRows(page).first().locator("button.play").click();
  const readout = page.locator(".sounding");
  await expect(readout).toContainText("G3", { timeout: 30_000 });
    // Names which instrument sounded: one guitar may be saved in two tunings.
  await expect(readout).toContainText("Violin");

  await deleteFirst(page);
  await expect(section(page)).toHaveAttribute("data-instrument-count", "0");
  await expect(readout).toHaveCount(0);
});

test("a failed delete says so", async ({ page }) => {
  await choosePreset(page, "ukulele");
  await page.locator(".actions button.primary").click();
  await expect(ownedRows(page)).toHaveCount(1);

  await page.route("**/api/instruments/*", (route) =>
    route.request().method() === "DELETE" ? route.abort("failed") : route.continue(),
  );
  await deleteFirst(page);

    // Delete works with no editor open, so the error can't live inside the editor.
  await expect(errors(page)).toHaveCount(1);
  await expect(ownedRows(page)).toHaveCount(1);
});

test("a reference pitch outside the bounds is refused rather than silently defaulted", async ({
  page,
  request,
}) => {
  await choosePreset(page, "guitar-standard");
  await page.locator('.editor label:has-text("Reference") input').fill("-100");

  await expect(errors(page)).toContainText("between 300 and 600");
  await expect(editorRows(page).first().locator(".string-hz")).toHaveText("—");
  await expect(page.locator(".actions button.primary")).toBeDisabled();

  await page.locator('.editor label:has-text("Reference") input').fill("415");
  await expect(errors(page)).toHaveCount(0);
  await expect(editorRows(page).first().locator(".string-hz")).toHaveText("77.72 Hz");
  await page.locator(".actions button.primary").click();
    // Wait for the save to land: the read below goes through the request context,
    // which isn't ordered against the click.
  await expect(section(page)).toHaveAttribute("data-instrument-count", "1");

  const [saved] = await (await request.get("/api/instruments")).json();
  expect(saved.reference_pitch).toBe(415);
});

test("a failed load is retryable", async ({ page }) => {
    // A cached rejection would leave the section empty until a full reload.
  let failing = true;
  await page.route("**/api/instruments/presets", (route) =>
    failing ? route.abort("failed") : route.continue(),
  );
  await page.reload();

  const failure = errors(page).filter({ has: page.locator("button") });
  await expect(failure).toBeVisible();
  await expect(errors(page)).toHaveCount(1);
    // Both selectors are proved visible elsewhere in this suite.
  await expect(presetPicker(page)).toHaveCount(0);
  await expect(emptyNotice(page)).toHaveCount(0);

  failing = false;
  await failure.locator("button").click();
  await expect(presetPicker(page)).toBeVisible();
  await expect(failure).toHaveCount(0);
  await expect(presetPicker(page).locator("option")).toHaveCount(12);
});

test("a definition can be deleted", async ({ page }) => {
  await choosePreset(page, "ukulele");
  await page.locator(".actions button.primary").click();
  await expect(section(page)).toHaveAttribute("data-instrument-count", "1");

  await deleteFirst(page);
  await expect(section(page)).toHaveAttribute("data-instrument-count", "0");
  await expect(emptyNotice(page)).toBeVisible();
});

test("Delete asks first, and Keep leaves the instrument where it was", async ({
  page,
  request,
}) => {
  await choosePreset(page, "ukulele");
  await page.locator(".actions button.primary").click();
  await expect(section(page)).toHaveAttribute("data-instrument-count", "1");

  let deletes = 0;
  page.on("request", (r) => {
    if (r.method() === "DELETE" && r.url().includes("/api/instruments/")) deletes += 1;
  });
  await ownedRows(page).first().locator(".delete-instrument").click();
  await expect(ownedRows(page).first().locator(".confirm-delete")).toContainText(
    "Your scores are kept",
  );
  await ownedRows(page).first().locator(".confirm-delete-no").click();
  await expect(ownedRows(page).first().locator(".confirm-delete")).toHaveCount(0);
  await expect(ownedRows(page).first().locator(".delete-instrument")).toBeVisible();
  expect(deletes).toBe(0);
  expect(await (await request.get("/api/instruments")).json()).toHaveLength(1);
});
