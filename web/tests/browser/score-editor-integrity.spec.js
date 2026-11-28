// The note editor's model, written MusicXML and staff agreeing across edits.
// Real panel and alphaTab render; only HTTP is stubbed (fixtures/editor-score.js).
import { test, expect } from "@playwright/test";

import { OVERLAP_MUSICXML, slur, withSlurs } from "./fixtures/editor-poly.js";
import { CHORD_MUSICXML, EDITOR_MUSICXML } from "./fixtures/editor-score.js";
import { noteOrderErrors, schemaErrors } from "./fixtures/musicxml-schema.js";
import { dotsSelect, durationSelect, openEditor, selectNote, setFret, tieButton } from "./support/editor.js";
import { staffHost as host, staffWrap as wrap } from "./support/score.js";

test.describe("note timing after a length change", () => {
  // Notes 0 and 1 are both string 1 fret 0 once note 1 is re-fretted, so the
  // tie is valid exactly when the editor knows where note 1 now starts.
  test("a tie is accepted right after the first note is shortened", async ({ page }) => {
    await openEditor(page, EDITOR_MUSICXML, 8);
    await setFret(page, 1, 0);
    await selectNote(page, 0);
    await durationSelect(page).selectOption("eighth");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-type", "eighth");
    await tieButton(page).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-tie-start", "true");
    await expect(wrap(page)).not.toHaveAttribute("data-editor-warn", /.+/);
    const audit = await page.evaluate(() => window.__scoreEditor.audit());
    expect(audit.divergences).toEqual([]);
  });

  test("a tie is accepted right after the first note is dotted", async ({ page }) => {
    await openEditor(page, EDITOR_MUSICXML, 8);
    await setFret(page, 1, 0);
    await selectNote(page, 0);
    await dotsSelect(page).selectOption("1");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-dots", "1");
    await tieButton(page).click();
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-tie-start", "true");
    await expect(wrap(page)).not.toHaveAttribute("data-editor-warn", /.+/);
    await selectNote(page, 1);
    // A dotted quarter is 720 at 480 divisions, so note 1 now starts there.
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-onset", "720");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-tie-stop", "true");
  });
});

// What the editor has written, read back through the test harness.
async function written(page) {
  return page.evaluate(() => {
    const h = window.__scoreEditorHarness;
    const text = h.text();
    const doc = new DOMParser().parseFromString(text, "application/xml");
    const notes = [...doc.getElementsByTagName("note")].map((n) => ({
      id: n.getAttribute("id"),
      tags: [...n.children].map((c) => c.tagName),
      ties: [...n.children].filter((c) => c.tagName === "tie").map((c) => c.getAttribute("type")),
      tied: [...n.getElementsByTagName("tied")].map((c) => c.getAttribute("type")),
      notations: [...n.children]
        .filter((c) => c.tagName === "notations")
        .flatMap((c) => [...c.children].map((x) => x.tagName)),
      fret: n.getElementsByTagName("fret")[0]?.textContent ?? null,
      lyric: n.getElementsByTagName("text")[0]?.textContent ?? null,
      step: n.getElementsByTagName("step")[0]?.textContent ?? null,
      duration: Number(n.getElementsByTagName("duration")[0]?.textContent),
    }));
    return { text, notes, rests: h.restCount(), count: h.count(), audit: h.audit() };
  });
}

async function expectValid(page, text) {
  expect(await noteOrderErrors(page, text)).toEqual([]);
  const invalid = schemaErrors(text);
  if (invalid) expect(invalid).toEqual([]);
}

test.describe("deleting a chord note", () => {
  // CHORD_MUSICXML's first beat is E4 (head, ordinal 0) with B3 (member,
  // ordinal 1) on top, followed by three single notes.
  test("a chord member is removed, leaving the rest of the chord sounding", async ({ page }) => {
    await openEditor(page, CHORD_MUSICXML, 5, { harness: true });
    await selectNote(page, 1);
    await page.keyboard.press("Backspace");
    await expect.poll(() => page.evaluate(() => window.__scoreEditor.noteCount())).toBe(4);
    const w = await written(page);
    expect(w.rests).toBe(0);
    expect(w.notes.map((n) => n.id)).toEqual(["n1-1-0-0", "n1-1-1-0", "n1-1-2-0", "n1-1-3-0"]);
    expect(w.notes[0].step).toBe("E");
    expect(w.notes.every((n) => !n.tags.includes("chord"))).toBe(true);
    expect(w.audit.divergences).toEqual([]);
    await expectValid(page, w.text);
  });

  test("deleting a chord's head makes the next member the head", async ({ page }) => {
    await openEditor(page, CHORD_MUSICXML, 5, { harness: true });
    await selectNote(page, 0);
    await page.keyboard.press("Backspace");
    await expect.poll(() => page.evaluate(() => window.__scoreEditor.noteCount())).toBe(4);
    const w = await written(page);
    expect(w.rests).toBe(0);
    expect(w.notes[0]).toMatchObject({ id: "n1-1-0-0", step: "B", duration: 480 });
    expect(w.notes[0].tags[0]).toBe("pitch");
    // The bar still holds four beats: the promoted head moves the cursor.
    expect(w.notes.reduce((sum, n) => sum + n.duration, 0)).toBe(1920);
    expect(w.audit.divergences).toEqual([]);
    await expectValid(page, w.text);
  });

  // The head carries what belongs to the whole beat - a stem, a beam, a
  // fermata and a lyric - which the member taking its place must keep.
  test("a deleted head's beam, lyric, stem and fermata move to the new head", async ({ page }) => {
    const decorated = CHORD_MUSICXML.replace(
      "<type>quarter</type>\n        <notations><technical><string>1</string><fret>0</fret></technical></notations>",
      '<type>quarter</type><stem>up</stem><beam number="1">begin</beam>' +
        "<notations><fermata/><technical><string>1</string><fret>0</fret></technical></notations>" +
        "<lyric><text>la</text></lyric>",
    );
    expect(decorated).not.toBe(CHORD_MUSICXML);
    await openEditor(page, decorated, 5, { harness: true });
    await apply(page, 0, "delete");
    const w = await written(page);
    expect(w.count).toBe(4);
    expect(w.notes[0]).toMatchObject({ id: "n1-1-0-0", step: "B", fret: "0", lyric: "la" });
    expect(w.notes[0].tags).toEqual(expect.arrayContaining(["stem", "beam", "lyric"]));
    expect(w.notes[0].notations).toEqual(expect.arrayContaining(["technical", "fermata"]));
    expect(w.audit.divergences).toEqual([]);
    await expectValid(page, w.text);
  });

  test("a deleted head's slur and lyric line join the new head's own other ones", async ({ page }) => {
    const headTech = "<technical><string>1</string><fret>0</fret></technical>";
    const memberTech = "<technical><string>2</string><fret>0</fret></technical>";
    const decorated = CHORD_MUSICXML.replace(
      `<notations>${headTech}</notations>`,
      `<notations><slur number="1" type="start"/>${headTech}</notations><lyric number="1"><text>la</text></lyric>`,
    ).replace(
      `<notations>${memberTech}</notations>`,
      `<notations><slur number="2" type="start"/>${memberTech}</notations><lyric number="2"><text>lo</text></lyric>`,
    );
    expect(decorated.match(/<slur /g)).toHaveLength(2);
    await openEditor(page, decorated, 5, { harness: true });
    await apply(page, 0, "delete");
    const heir = await page.evaluate(() => {
      const d = new DOMParser().parseFromString(window.__scoreEditorHarness.text(), "application/xml");
      const note = [...d.getElementsByTagName("note")].find((x) => x.getAttribute("id") === "n1-1-0-0");
      return {
        slurs: [...note.getElementsByTagName("slur")].map((s) => s.getAttribute("number")).sort(),
        lyrics: [...note.getElementsByTagName("lyric")].map((l) => l.getAttribute("number")).sort(),
      };
    });
    expect(heir).toEqual({ slurs: ["1", "2"], lyrics: ["1", "2"] });
    await expectValid(page, await page.evaluate(() => window.__scoreEditorHarness.text()));
  });

  test("deleting a whole chord leaves one rest of its length", async ({ page }) => {
    await openEditor(page, CHORD_MUSICXML, 5, { harness: true });
    await selectNote(page, 0);
    await page.keyboard.press("Shift+ArrowRight");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-count", "2");
    await page.keyboard.press("Backspace");
    await expect.poll(() => page.evaluate(() => window.__scoreEditor.noteCount())).toBe(3);
    const w = await written(page);
    expect(w.rests).toBe(1);
    expect(w.notes.length).toBe(4);
    expect(w.notes[0].tags.slice(0, 2)).toEqual(["rest", "duration"]);
    expect(w.notes[0].duration).toBe(480);
    expect(w.audit.divergences).toEqual([]);
    await expectValid(page, w.text);
  });
});

// One shipped edit through the harness, which calls the panel's own handler.
async function apply(page, ordinal, op, arg = null) {
  const r = await page.evaluate(({ o, op, arg }) => window.__scoreEditorHarness.apply(o, op, arg), {
    o: ordinal,
    op,
    arg,
  });
  expect(r.applied, JSON.stringify(r)).toBe(true);
  return r;
}

test.describe("deleting a tied note", () => {
  // EDITOR_MUSICXML: notes 0-3 on string 1 in bar 1, 4-7 on string 2 in bar 2;
  // re-fretting makes neighbours tie-able through the real Tie control.
  const byId = (w, id) => w.notes.find((n) => n.id === id);

  test("deleting the first note of a tie drops the stop on its partner", async ({ page }) => {
    await openEditor(page, EDITOR_MUSICXML, 8, { harness: true });
    await apply(page, 1, "fret", 0);
    await apply(page, 0, "tie");
    await selectNote(page, 0);
    await page.keyboard.press("Backspace");
    await expect.poll(() => page.evaluate(() => window.__scoreEditor.noteCount())).toBe(7);
    const w = await written(page);
    expect(byId(w, "n1-1-0-0")).toMatchObject({ ties: [], tied: [] });
    expect(byId(w, "n1-1-0-0").tags[0]).toBe("rest");
    expect(byId(w, "n1-1-1-0")).toMatchObject({ ties: [], tied: [] });
    expect(w.audit.divergences).toEqual([]);
    await expectValid(page, w.text);
  });

  test("deleting the middle of a tied chain drops the tie on both neighbours", async ({ page }) => {
    await openEditor(page, EDITOR_MUSICXML, 8, { harness: true });
    await apply(page, 1, "fret", 0);
    await apply(page, 2, "fret", 0);
    await apply(page, 0, "tie");
    await apply(page, 1, "tie");
    await apply(page, 1, "delete");
    const w = await written(page);
    expect(w.count).toBe(7);
    for (const id of ["n1-1-0-0", "n1-1-1-0", "n1-1-2-0"]) {
      expect(byId(w, id), id).toMatchObject({ ties: [], tied: [] });
    }
    expect(w.audit.divergences).toEqual([]);
  });

  test("deleting the second note of a tie across a barline drops the start", async ({ page }) => {
    await openEditor(page, EDITOR_MUSICXML, 8, { harness: true });
    // Note 4 (bar 2, beat 1) onto note 3's position: string 1, fret 5.
    await apply(page, 4, "string", 1);
    await apply(page, 4, "fret", 5);
    await apply(page, 3, "tie");
    await apply(page, 4, "delete");
    const w = await written(page);
    expect(w.count).toBe(7);
    expect(byId(w, "n1-1-3-0")).toMatchObject({ ties: [], tied: [] });
    expect(byId(w, "n2-1-0-0")).toMatchObject({ ties: [], tied: [] });
    expect(w.audit.divergences).toEqual([]);
  });

  // One bar whose first note is tied to the second; `stopPitch` is the second
  // note's pitch, the tie's own end.
  const n = (id, step, octave, fret, extra = "", tied = "") =>
    `<note id="${id}"><pitch><step>${step}</step><octave>${octave}</octave></pitch>` +
    `<duration>480</duration>${extra}<voice>1</voice><type>quarter</type>` +
    `<notations>${tied}<technical><string>1</string><fret>${fret}</fret></technical></notations></note>`;
  function tiedBar({
    first = n("n1-1-0-0", "E", 4, 0, '<tie type="start"/>', '<tied type="start"/>'),
    between = "",
    stopPitch = { step: "E", octave: 4, fret: 0 },
  } = {}) {
    const tuning = ["E2", "A2", "D3", "G3", "B3", "E4"]
      .map((p, i) => `<staff-tuning line="${i + 1}"><tuning-step>${p[0]}</tuning-step><tuning-octave>${p[1]}</tuning-octave></staff-tuning>`)
      .join("");
    return (
      `<?xml version="1.0" encoding="UTF-8"?><score-partwise version="4.0">` +
      `<part-list><score-part id="P1"><part-name>Guitar</part-name></score-part></part-list><part id="P1">` +
      `<measure number="1"><attributes><divisions>480</divisions><key><fifths>0</fifths></key>` +
      `<time><beats>4</beats><beat-type>4</beat-type></time><clef><sign>TAB</sign><line>5</line></clef>` +
      `<staff-details><staff-lines>6</staff-lines>${tuning}</staff-details></attributes>` +
      first +
      between +
      n("n1-1-1-0", stopPitch.step, stopPitch.octave, stopPitch.fret, '<tie type="stop"/>', '<tied type="stop"/>') +
      n("n1-1-2-0", "G", 4, 3) +
      n("n1-1-3-0", "A", 4, 5) +
      `</measure></part></score-partwise>`
    );
  }

  test("a grace note between two tied notes does not hide the tie's other end", async ({ page }) => {
    const grace =
      '<note id="g1"><grace/><pitch><step>G</step><octave>4</octave></pitch><voice>1</voice>' +
      "<type>eighth</type><notations><technical><string>1</string><fret>3</fret></technical></notations></note>";
    await openEditor(page, tiedBar({ between: grace }), 5, { harness: true });
    await apply(page, 0, "delete");
    const w = await written(page);
    expect(byId(w, "n1-1-0-0")).toMatchObject({ ties: [], tied: [] });
    expect(byId(w, "n1-1-1-0")).toMatchObject({ ties: [], tied: [] });
    await expectValid(page, w.text);
  });

  // The grace note is itself the tie's start here: G4, then a grace E4 tied
  // into the E4 that follows it.
  test("deleting a note tied from a grace note drops the grace note's start", async ({ page }) => {
    const graceStart =
      '<note id="g1"><grace/><pitch><step>E</step><octave>4</octave></pitch><tie type="start"/>' +
      "<voice>1</voice><type>eighth</type><notations><tied type=\"start\"/>" +
      "<technical><string>1</string><fret>0</fret></technical></notations></note>";
    await openEditor(page, tiedBar({ first: n("n1-1-0-0", "G", 4, 3), between: graceStart }), 5, { harness: true });
    // Ordinals: 0 the G4, 1 the grace E4, 2 the E4 the tie stops on.
    await apply(page, 2, "delete");
    const w = await written(page);
    expect(byId(w, "g1")).toMatchObject({ ties: [], tied: [] });
    expect(byId(w, "n1-1-1-0")).toMatchObject({ ties: [], tied: [] });
    await expectValid(page, w.text);
  });

  test("a tie whose ends do not sound alike is still dropped from both", async ({ page }) => {
    await openEditor(page, tiedBar({ stopPitch: { step: "F", octave: 4, fret: 1 } }), 4, { harness: true });
    await apply(page, 0, "delete");
    const w = await written(page);
    expect(byId(w, "n1-1-0-0")).toMatchObject({ ties: [], tied: [] });
    expect(byId(w, "n1-1-1-0")).toMatchObject({ ties: [], tied: [] });
    await expectValid(page, w.text);
  });
});

test.describe("a chord's length", () => {
  // MusicXML has the notes of a chord share one duration, so a length set on
  // any one of them is the chord's.
  test("a duration or dots change on one chord note changes every note of the chord", async ({ page }) => {
    await openEditor(page, CHORD_MUSICXML, 5, { harness: true });
    const chord = async () =>
      (await written(page)).notes.slice(0, 2).map((n) => ({ duration: n.duration, dots: n.tags.filter((t) => t === "dot").length }));

    await apply(page, 1, "duration", "eighth");
    expect(await chord()).toEqual([
      { duration: 240, dots: 0 },
      { duration: 240, dots: 0 },
    ]);
    await apply(page, 0, "dots", "1");
    expect(await chord()).toEqual([
      { duration: 360, dots: 1 },
      { duration: 360, dots: 1 },
    ]);
    const w = await written(page);
    expect(w.audit.divergences).toEqual([]);
    await expectValid(page, w.text);
  });
});

test.describe("deleting a slurred note", () => {
  // EDITOR_MUSICXML's notes 0-3 are string 1 frets 0, 2, 3 and 5.
  const START = '<slur number="1" type="start"/>';
  const STOP = '<slur number="1" type="stop"/>';
  const slurred = (marks) =>
    Object.entries(marks).reduce(
      (xml, [fret, slur]) =>
        xml.replace(
          `<notations><technical><string>1</string><fret>${fret}</fret>`,
          `<notations>${slur}<technical><string>1</string><fret>${fret}</fret>`,
        ),
      EDITOR_MUSICXML,
    );
  // Each note's slur ends, by id, as "type number".
  const slurs = (page) =>
    page.evaluate(() => {
      const d = new DOMParser().parseFromString(window.__scoreEditorHarness.text(), "application/xml");
      return Object.fromEntries(
        [...d.getElementsByTagName("note")].map((n) => [
          n.getAttribute("id"),
          [...n.getElementsByTagName("slur")].map((s) => `${s.getAttribute("type")} ${s.getAttribute("number")}`),
        ]),
      );
    });

  test("a deleted slur end moves to the nearest note still inside the slur", async ({ page }) => {
    await openEditor(page, slurred({ 0: START, 3: STOP }), 8, { harness: true });
    await apply(page, 2, "delete");
    expect(await slurs(page)).toMatchObject({
      "n1-1-0-0": ["start 1"],
      "n1-1-1-0": ["stop 1"],
      "n1-1-2-0": [],
    });
    await expectValid(page, await page.evaluate(() => window.__scoreEditorHarness.text()));
  });

  test("a deleted slur start moves to the next note inside the slur", async ({ page }) => {
    await openEditor(page, slurred({ 0: START, 3: STOP }), 8, { harness: true });
    await apply(page, 0, "delete");
    expect(await slurs(page)).toMatchObject({
      "n1-1-0-0": [],
      "n1-1-1-0": ["start 1"],
      "n1-1-2-0": ["stop 1"],
    });
    await expectValid(page, await page.evaluate(() => window.__scoreEditorHarness.text()));
  });

  test("a slur left with no note inside it goes from both ends", async ({ page }) => {
    await openEditor(page, slurred({ 0: START, 2: STOP }), 8, { harness: true });
    await apply(page, 1, "delete");
    const left = await slurs(page);
    expect(Object.values(left).flat()).toEqual([]);
    await expectValid(page, await page.evaluate(() => window.__scoreEditorHarness.text()));
  });

  test("two numbered slurs keep their own ends when a note inside both is deleted", async ({ page }) => {
    // Slur 1 over notes 0-2, slur 2 over notes 1-3; note 1 starts slur 2.
    const xml = withSlurs(EDITOR_MUSICXML, {
      "n1-1-0-0": slur("start", 1),
      "n1-1-1-0": slur("start", 2),
      "n1-1-2-0": slur("stop", 1),
      "n1-1-3-0": slur("stop", 2),
    });
    await openEditor(page, xml, 8, { harness: true });
    await apply(page, 1, "delete");
    expect(await slurs(page)).toMatchObject({
      "n1-1-0-0": ["start 1"],
      "n1-1-1-0": [],
      "n1-1-2-0": ["stop 1", "start 2"],
      "n1-1-3-0": ["stop 2"],
    });
    await expectValid(page, await page.evaluate(() => window.__scoreEditorHarness.text()));
  });

  test("a slur from one voice into another goes from both ends when one end is deleted", async ({ page }) => {
    // OVERLAP_MUSICXML: voice 1 is n1-1-0-0 and n1-1-1-0, voice 2 n1-2-0-0
    // and n1-2-1-0. The slur runs from voice 1's second note to voice 2's.
    const xml = withSlurs(OVERLAP_MUSICXML, { "n1-1-1-0": slur("start"), "n1-2-1-0": slur("stop") });
    await openEditor(page, xml, 4, { harness: true });
    await apply(page, 1, "delete");
    expect(Object.values(await slurs(page)).flat()).toEqual([]);
    await expectValid(page, await page.evaluate(() => window.__scoreEditorHarness.text()));
  });
});

test.describe("redrawing the staff after an edit", () => {
  // alphaTab skips drawing a staff with no width, so with it hidden both
  // redraws are pending when the second edit starts.
  test("an edit superseded by another while the staff is hidden still finishes", async ({ page }) => {
    await openEditor(page, EDITOR_MUSICXML, 8, { harness: true });
    const outcome = await page.evaluate(async () => {
      const h = window.__scoreEditorHarness;
      const staff = document.querySelector(".staff-render .at-host");
      staff.style.display = "none";
      const both = Promise.all([h.apply(0, "fret", 3), h.apply(1, "fret", 4)]);
      await new Promise((r) => setTimeout(r, 300));
      staff.style.display = "";
      const timeout = new Promise((r) => setTimeout(() => r("still waiting"), 10_000));
      return Promise.race([both.then(() => "finished"), timeout]);
    });
    expect(outcome).toBe("finished");
    await expect.poll(() => page.evaluate(() => window.__scoreEditor.viewInfo(1)?.fret)).toBe(4);
    const w = await written(page);
    expect(w.audit.divergences).toEqual([]);
  });

  // The soundfont is held then refused while an edit waits to be drawn.
  test("a player error while an edit waits to be drawn does not undo the edit", async ({ page }) => {
    let releaseSoundfont;
    const held = new Promise((r) => (releaseSoundfont = r));
    await page.route("**/soundfont/**", async (route) => {
      await held;
      await route.fulfill({ status: 404, body: "" });
    });
    await openEditor(page, EDITOR_MUSICXML, 8, { harness: true });
    await page.evaluate(() => {
      document.querySelector(".staff-render .at-host").style.display = "none";
      window.__pendingEdit = window.__scoreEditorHarness.apply(0, "fret", 3);
    });
    // The sound is only fetched once play is pressed.
    await page.locator(".player button.primary").click();
    releaseSoundfont();
    await expect(page.locator(".staff-render p.error")).toBeVisible();
    const outcome = await page.evaluate(async () => {
      document.querySelector(".staff-render .at-host").style.display = "";
      return window.__pendingEdit;
    });
    expect(outcome.applied).toBe(true);
    await expect(wrap(page)).not.toHaveAttribute("data-editor-warn", /couldn't be drawn/);
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "3");
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "true");
    await expect.poll(() => page.evaluate(() => window.__scoreEditor.viewInfo(0)?.fret)).toBe(3);
  });

  // The renderer is handed bytes it cannot import, once, by swapping the
  // encoder the reload uses for a single call.
  test("an edit the staff cannot draw is put back, and says so", async ({ page }) => {
    await openEditor(page, EDITOR_MUSICXML, 8, { harness: true });
    await selectNote(page, 0);
    await page.evaluate(() => {
      const encode = TextEncoder.prototype.encode;
      TextEncoder.prototype.encode = function () {
        TextEncoder.prototype.encode = encode;
        return encode.call(this, "<not-a-score/>");
      };
    });
    await page.keyboard.press("7");
    await expect(wrap(page)).toHaveAttribute("data-editor-warn", /couldn't be drawn/);
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "0");
    await expect(wrap(page)).toHaveAttribute("data-editor-dirty", "false");
    await expect(wrap(page)).toHaveAttribute("data-editor-can-undo", "false");
    await expect(host(page)).toHaveAttribute("data-score-render-ok", "true");
    await expect.poll(() => page.evaluate(() => window.__scoreEditor.viewInfo(0)?.fret)).toBe(0);
    const w = await written(page);
    expect(w.audit.divergences).toEqual([]);
  });

  // "1" then a quick "2" is fret 12 - unless the "1" was taken back, in which
  // case the "2" starts afresh.
  test("a quick second digit after a digit that was taken back starts a new fret", async ({ page }) => {
    await openEditor(page, EDITOR_MUSICXML, 8, { harness: true });
    await selectNote(page, 0);
    await page.evaluate(() => {
      const encode = TextEncoder.prototype.encode;
      TextEncoder.prototype.encode = function () {
        TextEncoder.prototype.encode = encode;
        return encode.call(this, "<not-a-score/>");
      };
    });
    await page.keyboard.press("1");
    await page.keyboard.press("2");
    await expect(wrap(page)).toHaveAttribute("data-editor-selected-fret", "2");
    await expect.poll(() => page.evaluate(() => window.__scoreEditor.viewInfo(0)?.fret)).toBe(2);
  });
});
