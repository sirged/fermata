// Fixtures for navigation.spec.js (#151): real MusicXML through the real
// importer and player. Built documents cover shapes navigation.pdf lacks.
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import zlib from "node:zlib";

const here = path.dirname(fileURLToPath(import.meta.url));
const ENGRAVED_DIR = path.join(here, "..", "..", "..", "..", "server", "tests", "fixtures", "engraved");

// The committed transcription of navigation.pdf, read at run time so the spec
// can't drift from it.
export const NAVIGATION_MUSICXML = fs.readFileSync(
  path.join(ENGRAVED_DIR, "navigation.transcription.musicxml"),
  "utf-8",
);

/** navigation.pdf's engraving source (#165): tab notes with no `<string>`/`<fret>`. */
export const NAVIGATION_UNSTRUNG_TAB_MUSICXML = fs.readFileSync(
  path.join(ENGRAVED_DIR, "navigation.musicxml"),
  "utf-8",
);

// A lone six-line TAB staff with a note on `<string>7</string>` (#165); its
// withholding leaves no profile, which shows tabWithheldMessage().
export const TAB_ONLY_INVALID_STRING_MUSICXML = `<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="4.0">
  <work><work-title>Tab-only invalid-string fixture</work-title></work>
  <part-list>
    <score-part id="P1"><part-name>Guitar</part-name></score-part>
  </part-list>
  <part id="P1">
    <measure number="1">
      <attributes>
        <divisions>4</divisions>
        <key><fifths>0</fifths></key>
        <time><beats>4</beats><beat-type>4</beat-type></time>
        <clef><sign>TAB</sign><line>5</line></clef>
        <staff-details>
          <staff-lines>6</staff-lines>
          <staff-tuning line="1"><tuning-step>E</tuning-step><tuning-octave>2</tuning-octave></staff-tuning>
          <staff-tuning line="2"><tuning-step>A</tuning-step><tuning-octave>2</tuning-octave></staff-tuning>
          <staff-tuning line="3"><tuning-step>D</tuning-step><tuning-octave>3</tuning-octave></staff-tuning>
          <staff-tuning line="4"><tuning-step>G</tuning-step><tuning-octave>3</tuning-octave></staff-tuning>
          <staff-tuning line="5"><tuning-step>B</tuning-step><tuning-octave>3</tuning-octave></staff-tuning>
          <staff-tuning line="6"><tuning-step>E</tuning-step><tuning-octave>4</tuning-octave></staff-tuning>
        </staff-details>
      </attributes>
      <note><pitch><step>E</step><octave>2</octave></pitch><duration>4</duration><voice>1</voice><type>quarter</type>
        <notations><technical><string>6</string><fret>0</fret></technical></notations></note>
      <note><pitch><step>A</step><octave>2</octave></pitch><duration>4</duration><voice>1</voice><type>quarter</type>
        <notations><technical><string>5</string><fret>0</fret></technical></notations></note>
      <note><pitch><step>D</step><octave>3</octave></pitch><duration>4</duration><voice>1</voice><type>quarter</type>
        <notations><technical><string>7</string><fret>0</fret></technical></notations></note>
      <note><pitch><step>G</step><octave>3</octave></pitch><duration>4</duration><voice>1</voice><type>quarter</type>
        <notations><technical><string>3</string><fret>0</fret></technical></notations></note>
    </measure>
    <measure number="2">
      <note><pitch><step>B</step><octave>3</octave></pitch><duration>4</duration><voice>1</voice><type>quarter</type>
        <notations><technical><string>2</string><fret>0</fret></technical></notations></note>
      <note><pitch><step>E</step><octave>4</octave></pitch><duration>4</duration><voice>1</voice><type>quarter</type>
        <notations><technical><string>1</string><fret>0</fret></technical></notations></note>
      <note><pitch><step>G</step><octave>4</octave></pitch><duration>4</duration><voice>1</voice><type>quarter</type>
        <notations><technical><string>1</string><fret>3</fret></technical></notations></note>
      <note><pitch><step>A</step><octave>4</octave></pitch><duration>4</duration><voice>1</voice><type>quarter</type>
        <notations><technical><string>1</string><fret>5</fret></technical></notations></note>
    </measure>
  </part>
</score-partwise>
`;

const DIVISIONS = 480; // ticks per quarter note
const PITCHES = ["C", "D", "E", "F", "G", "A", "B", "C"];

// Four quarter notes, filling a 4/4 bar. `interior` is spliced in after the
// second note, to put a direction's beat text on an interior beat.
function notesForBar(bar, interior = "") {
  return Array.from({ length: 4 }, (_, i) => {
    const step = PITCHES[(bar + i) % PITCHES.length];
    const note = `
      <note>
        <pitch><step>${step}</step><octave>4</octave></pitch>
        <duration>${DIVISIONS}</duration>
        <voice>1</voice>
        <type>quarter</type>
      </note>`;
    return i === 1 ? note + interior : note;
  }).join("");
}

const OPENING_ATTRIBUTES = `
      <attributes>
        <divisions>${DIVISIONS}</divisions>
        <key><fifths>0</fifths></key>
        <time><beats>4</beats><beat-type>4</beat-type></time>
        <clef><sign>G</sign><line>2</line></clef>
      </attributes>
      <direction placement="above">
        <direction-type>
          <metronome><beat-unit>quarter</beat-unit><per-minute>120</per-minute></metronome>
        </direction-type>
        <sound tempo="120" />
      </direction>`;

// A segno or coda, before the measure's notes: it marks the downbeat (Rule 16).
function sign(symbol) {
  return `
      <direction placement="above">
        <direction-type><${symbol} /></direction-type>
        <sound ${symbol}="${symbol}" />
      </direction>`;
}

// An instruction as `<words>` after the notes, firing at the bar's end (Rule
// 16). `sound` is the nested `<sound>`'s attribute pair, or null for words alone.
function instruction(words, sound) {
  const soundElement = sound === null ? "" : `
        <sound ${sound} />`;
  return `
      <direction placement="above">
        <direction-type><words>${words}</words></direction-type>${soundElement}
      </direction>`;
}

function buildScore(bars) {
  const measures = bars.map((bar, i) => {
    const attrs = i === 0 ? OPENING_ATTRIBUTES : "";
    return `    <measure number="${i + 1}">${attrs}${bar.before ?? ""}${notesForBar(i, bar.interior ?? "")}${bar.after ?? ""}${bar.barline ?? ""}
    </measure>`;
  });
  return `<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="4.0">
  <work><work-title>Navigation test fixture</work-title></work>
  <part-list>
    <score-part id="P1">
      <part-name>Piano</part-name>
      <score-instrument id="P1-I1"><instrument-name>Piano</instrument-name></score-instrument>
      <midi-instrument id="P1-I1"><midi-channel>1</midi-channel><midi-program>1</midi-program></midi-instrument>
    </score-part>
  </part-list>
  <part id="P1">
${measures.join("\n")}
  </part>
</score-partwise>
`;
}

const REPEAT_FORWARD = `
      <barline location="left"><bar-style>heavy-light</bar-style><repeat direction="forward" /></barline>`;
const REPEAT_BACKWARD = `
      <barline location="right"><bar-style>light-heavy</bar-style><repeat direction="backward" /></barline>`;

/** Repeats plus a D.S. al Coda whose segno opens the same bar as the repeat. */
export const NAVIGATION_REPEAT_MUSICXML = buildScore([
  { before: sign("segno"), barline: REPEAT_FORWARD },
  {},
  { barline: REPEAT_BACKWARD },
  { after: instruction("To Coda", 'tocoda="coda"') },
  {},
  { after: instruction("D.S. al Coda", 'dalsegno="segno"') },
  { before: sign("coda") },
  {},
]);

// A words-only D.S. al Coda (bar 3) and a D.C. al Fine with no Fine (bar 5):
// neither target is drawn, so the score plays 1-6 once.
export const NAVIGATION_UNRESOLVED_MUSICXML = buildScore([
  {},
  {},
  { after: instruction("D.S. al Coda", null) },
  {},
  { after: instruction("D.C. al Fine", 'dacapo="yes"') },
  {},
]);

// 1 segno · 2 coda · 3 · 4 To Coda · 5 · 6 D.S. al Coda: as imported, the "al
// Coda" pass searches backwards from bar 4 and jumps to bar 2.
export const NAVIGATION_BACKWARDS_CODA_MUSICXML = buildScore([
  { before: sign("segno") },
  { before: sign("coda") },
  {},
  { after: instruction("To Coda", 'tocoda="coda"') },
  {},
  { after: instruction("D.S. al Coda", 'dalsegno="segno"') },
]);

// The only segno (bar 5) sits after the D.S. closing bar 2; alphaTab's
// `_findJumpTarget` searches back then forward, so as imported this plays 1 2 5 6.
export const NAVIGATION_LATE_SEGNO_MUSICXML = buildScore([
  {},
  { after: instruction("D.S.", 'dalsegno="segno"') },
  {},
  {},
  { before: sign("segno") },
  {},
]);

// A `<sound>` as a direct child of `<measure>`: the importer reads its jump,
// but with no words beside it the jump keeps the plain reading.
function measureLevelSound(attributes) {
  return `
      <sound ${attributes} />`;
}

// A nested D.S. al Coda on bar 6 and a measure-level To Coda on bar 4; `codaBar`
// is 1-based. Exercises checking targets on the importer's score, not our marks.
function buildMixedConventionScore(codaBar) {
  return buildScore([
    { before: sign("segno") },
    codaBar === 2 ? { before: sign("coda") } : {},
    {},
    { after: measureLevelSound('tocoda="coda"') },
    {},
    { after: instruction("D.S. al Coda", 'dalsegno="segno"') },
    codaBar === 7 ? { before: sign("coda") } : {},
    {},
  ]);
}

/** The control: a measure-level To Coda on bar 4 with its coda on bar 7. */
export const NAVIGATION_MIXED_FORWARD_MUSICXML = buildMixedConventionScore(7);

/** The treatment: the same document with the coda on bar 2 instead. */
export const NAVIGATION_MIXED_BACKWARD_MUSICXML = buildMixedConventionScore(2);

// Words the importer doesn't take for the Fine's label, so it still turns them
// into beat text (an echo). Plain "Fine" is recognised and leaves no echo.
export const UNRECOGNISED_FINE = "Fine, 2nd time";

/** An instruction after two of bar 2's notes: its echo lands on an interior beat. */
export const NAVIGATION_MIDBAR_MARK_MUSICXML = buildScore([
  {},
  { interior: instruction(UNRECOGNISED_FINE, 'fine="yes"') },
  {},
  {},
]);

/** An instruction before a `<backup>`: its echo lands on the second voice's first beat. */
export const NAVIGATION_TWO_VOICE_MARK_MUSICXML = `<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="4.0">
  <work><work-title>Navigation test fixture</work-title></work>
  <part-list>
    <score-part id="P1"><part-name>Piano</part-name></score-part>
  </part-list>
  <part id="P1">
    <measure number="1">${OPENING_ATTRIBUTES}${notesForBar(0)}
    </measure>
    <measure number="2">${notesForBar(1)}${instruction(UNRECOGNISED_FINE, 'fine="yes"')}
      <backup><duration>${DIVISIONS * 4}</duration></backup>
      ${[0, 1]
        .map(
          (i) => `<note>
        <pitch><step>${PITCHES[i]}</step><octave>3</octave></pitch>
        <duration>${DIVISIONS * 2}</duration>
        <voice>2</voice>
        <type>half</type>
      </note>`,
        )
        .join("\n      ")}
    </measure>
    <measure number="3">${notesForBar(2)}
    </measure>
  </part>
</score-partwise>
`;

// A Fine mark on bar 2 and a words-only "Fine" mid bar 3: no echo exists, so
// the annotation must not be taken for one.
export const NAVIGATION_ANNOTATION_MUSICXML = buildScore([
  {},
  { after: instruction("Fine", 'fine="yes"') },
  { interior: instruction("Fine", null) },
  {},
]);

/** The same with echoed words: the echo on bar 3 beat 1 goes, the annotation stays. */
export const NAVIGATION_ECHO_AND_ANNOTATION_MUSICXML = buildScore([
  {},
  { after: instruction(UNRECOGNISED_FINE, 'fine="yes"') },
  { interior: instruction(UNRECOGNISED_FINE, null) },
  {},
]);

// No fixture for an annotation on the echo's own beat: the importer's single
// `_nextBeatText` slot lets only one text reach the model.

// A `score-timewise` document with a D.S.: the renderer imports it, but marks
// aren't read from it (no part-wise index) and the viewer must say so.
export const NAVIGATION_TIMEWISE_MUSICXML = `<?xml version="1.0" encoding="UTF-8"?>
<score-timewise version="4.0">
  <part-list>
    <score-part id="P1"><part-name>Piano</part-name></score-part>
  </part-list>
${[0, 1, 2, 3]
  .map(
    (i) => `  <measure number="${i + 1}">
    <part id="P1">${i === 0 ? OPENING_ATTRIBUTES : ""}${i === 0 ? sign("segno") : ""}${notesForBar(i)}${
      i === 3 ? instruction("D.S.", 'dalsegno="segno"') : ""
    }
    </part>
  </measure>`,
  )
  .join("\n")}
</score-timewise>
`;

const CONTAINER_XML = `<?xml version="1.0" encoding="UTF-8"?>
<container><rootfiles><rootfile full-path="score.musicxml"
    media-type="application/vnd.recordare.musicxml+xml"/></rootfiles></container>
`;

/** A `.mxl` ZIP with a container manifest, deflated so the inflate path runs. */
function buildMxl(scoreXml) {
  const files = [
    { name: "META-INF/container.xml", data: Buffer.from(CONTAINER_XML, "utf-8") },
    { name: "score.musicxml", data: Buffer.from(scoreXml, "utf-8") },
  ];
  const locals = [];
  const central = [];
  let offset = 0;
  for (const file of files) {
    const name = Buffer.from(file.name, "utf-8");
    const deflated = zlib.deflateRawSync(file.data);
    const crc = zlib.crc32 ? zlib.crc32(file.data) : crc32(file.data);
    const local = Buffer.alloc(30);
    local.writeUInt32LE(0x04034b50, 0);
    local.writeUInt16LE(20, 4); // version needed
    local.writeUInt16LE(0, 6); // flags - no data descriptor, so sizes are real
    local.writeUInt16LE(8, 8); // deflate
    local.writeUInt32LE(crc, 14);
    local.writeUInt32LE(deflated.length, 18);
    local.writeUInt32LE(file.data.length, 22);
    local.writeUInt16LE(name.length, 26);
    locals.push(local, name, deflated);

    const entry = Buffer.alloc(46);
    entry.writeUInt32LE(0x02014b50, 0);
    entry.writeUInt16LE(20, 4); // version made by
    entry.writeUInt16LE(20, 6); // version needed
    entry.writeUInt16LE(0, 8);
    entry.writeUInt16LE(8, 10);
    entry.writeUInt32LE(crc, 16);
    entry.writeUInt32LE(deflated.length, 20);
    entry.writeUInt32LE(file.data.length, 24);
    entry.writeUInt16LE(name.length, 28);
    entry.writeUInt32LE(offset, 42);
    central.push(entry, name);
    offset += local.length + name.length + deflated.length;
  }
  const centralBuffer = Buffer.concat(central);
  const eocd = Buffer.alloc(22);
  eocd.writeUInt32LE(0x06054b50, 0);
  eocd.writeUInt16LE(files.length, 8);
  eocd.writeUInt16LE(files.length, 10);
  eocd.writeUInt32LE(centralBuffer.length, 12);
  eocd.writeUInt32LE(offset, 16);
  return Buffer.concat([...locals, centralBuffer, eocd]);
}

// zlib.crc32 needs node 22.2; the same polynomial for older runners.
function crc32(buffer) {
  let crc = ~0;
  for (const byte of buffer) {
    crc ^= byte;
    for (let i = 0; i < 8; i++) crc = (crc >>> 1) ^ (0xedb88320 & -(crc & 1));
  }
  return (~crc) >>> 0;
}

function scoreMeta(id, title) {
  // A non-PDF file_type opens straight in the tab viewer.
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

async function stubOneScore(page, id, title, xml) {
  await page.route(`**/api/scores/${id}`, (route) => route.fulfill({ json: scoreMeta(id, title) }));
  await page.route(`**/api/scores/${id}/file`, (route) =>
    route.fulfill({ body: xml, contentType: "application/vnd.recordare.musicxml+xml" }),
  );
  await page.route(`**/api/scores/${id}/practice`, (route) =>
    route.fulfill({ json: { total_seconds: 0, sessions: [] } }),
  );
}

/** Score id 11: the committed navigation.pdf transcription. */
export async function stubNavigationScore(page) {
  await stubOneScore(page, 11, "Navigation fixture", NAVIGATION_MUSICXML);
}

/** Score id 23: navigation.pdf's engraving source, tab notes unfretted (#165). */
export async function stubNavigationUnstrungTabScore(page) {
  await stubOneScore(page, 23, "Navigation unstrung-tab fixture", NAVIGATION_UNSTRUNG_TAB_MUSICXML);
}

/** Score id 24: a lone TAB staff with an out-of-range `<string>7</string>` (#165). */
export async function stubNavigationTabOnlyInvalidStringScore(page) {
  await stubOneScore(page, 24, "Navigation tab-only invalid-string fixture", TAB_ONLY_INVALID_STRING_MUSICXML);
}

/** Score id 12: repeats and a D.S. al Coda in one piece. */
export async function stubNavigationRepeatScore(page) {
  await stubOneScore(page, 12, "Navigation repeat fixture", NAVIGATION_REPEAT_MUSICXML);
}

/** Score id 13: two instructions naming targets the score does not draw. */
export async function stubNavigationUnresolvedScore(page) {
  await stubOneScore(page, 13, "Navigation unresolved fixture", NAVIGATION_UNRESOLVED_MUSICXML);
}

/** Score id 14: a coda before the To Coda that names it. */
export async function stubNavigationBackwardsCodaScore(page) {
  await stubOneScore(page, 14, "Navigation backwards-coda fixture", NAVIGATION_BACKWARDS_CODA_MUSICXML);
}

/** Score id 15: a segno after the D.S. that names it. */
export async function stubNavigationLateSegnoScore(page) {
  await stubOneScore(page, 15, "Navigation late-segno fixture", NAVIGATION_LATE_SEGNO_MUSICXML);
}

/** Score id 16: a words-only annotation sharing a mark's text. */
export async function stubNavigationAnnotationScore(page) {
  await stubOneScore(page, 16, "Navigation annotation fixture", NAVIGATION_ANNOTATION_MUSICXML);
}

/** Score id 25: the same, with words the importer echoes as beat text. */
export async function stubNavigationEchoAndAnnotationScore(page) {
  await stubOneScore(page, 25, "Navigation echo-and-annotation fixture", NAVIGATION_ECHO_AND_ANNOTATION_MUSICXML);
}

/** Score id 19: mixed conventions, coda after the measure-level To Coda. */
export async function stubNavigationMixedForwardScore(page) {
  await stubOneScore(page, 19, "Navigation mixed-convention fixture", NAVIGATION_MIXED_FORWARD_MUSICXML);
}

/** Score id 20: the same, with the coda before the measure-level To Coda. */
export async function stubNavigationMixedBackwardScore(page) {
  await stubOneScore(page, 20, "Navigation backwards mixed fixture", NAVIGATION_MIXED_BACKWARD_MUSICXML);
}

/** Score id 21: an instruction written part-way through its measure. */
export async function stubNavigationMidbarMarkScore(page) {
  await stubOneScore(page, 21, "Navigation mid-bar mark fixture", NAVIGATION_MIDBAR_MARK_MUSICXML);
}

/** Score id 22: an instruction written before a `<backup>`. */
export async function stubNavigationTwoVoiceMarkScore(page) {
  await stubOneScore(page, 22, "Navigation two-voice mark fixture", NAVIGATION_TWO_VOICE_MARK_MUSICXML);
}

/** Score id 18: a part-wise document's other ordering, which is not read. */
export async function stubNavigationTimewiseScore(page) {
  await stubOneScore(page, 18, "Navigation timewise fixture", NAVIGATION_TIMEWISE_MUSICXML);
}

/** Score id 17: the committed navigation transcription as a `.mxl` container. */
export async function stubNavigationContainerScore(page) {
  await page.route(`**/api/scores/17`, (route) => route.fulfill({ json: scoreMeta(17, "Navigation .mxl fixture") }));
  await page.route(`**/api/scores/17/file`, (route) =>
    route.fulfill({ body: buildMxl(NAVIGATION_MUSICXML), contentType: "application/vnd.recordare.musicxml" }),
  );
  await page.route(`**/api/scores/17/practice`, (route) =>
    route.fulfill({ json: { total_seconds: 0, sessions: [] } }),
  );
}
