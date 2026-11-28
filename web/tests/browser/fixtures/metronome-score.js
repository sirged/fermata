// MusicXML scores and route stubs for the metronome specs. Most use 6/8 at 96
// quarter-note BPM: compound (groups at 1 and 4) and round for the arithmetic.
const DIVISIONS = 480; // ticks per quarter note
const PITCHES = ["C", "D", "E", "F", "G", "A", "B", "C"];

// A null `tempo` emits no tempo direction at all, which alphaTab's
// Score.tempo then reports as 120.
function tempoDirection(tempo) {
  if (tempo == null) return "";
  return `
      <direction placement="above">
        <direction-type>
          <metronome><beat-unit>quarter</beat-unit><per-minute>${tempo}</per-minute></metronome>
        </direction-type>
        <sound tempo="${tempo}" />
      </direction>`;
}

function timeAndTempoBlock(numerator, denominator, tempo) {
  return `
      <attributes>
        <divisions>${DIVISIONS}</divisions>
        <key><fifths>0</fifths></key>
        <time>
          <beats>${numerator}</beats>
          <beat-type>${denominator}</beat-type>
        </time>
        <clef><sign>G</sign><line>2</line></clef>
      </attributes>${tempoDirection(tempo)}`;
}

function notesForBar(numerator, denominator) {
  // One note per click unit, filling the bar exactly.
  const unitDuration = DIVISIONS * (4 / denominator);
  const type = denominator === 8 ? "eighth" : "quarter";
  return Array.from({ length: numerator }, (_, i) => {
    const step = PITCHES[i % PITCHES.length];
    return `
      <note>
        <pitch><step>${step}</step><octave>4</octave></pitch>
        <duration>${unitDuration}</duration>
        <voice>1</voice>
        <type>${type}</type>
      </note>`;
  }).join("");
}

// `measures` bars in one meter unless `change` names a bar to switch at.
// `repeatAfter` and `tempoAt` are 1-based bars: a backward repeat, the tempo.
function buildMusicXml({
  measures,
  numerator,
  denominator,
  tempo,
  repeatAfter = null,
  change = null,
  tempoAt = 1,
}) {
  const bars = [];
  let curNum = numerator;
  let curDen = denominator;
  for (let i = 1; i <= measures; i++) {
    const isFirst = i === 1;
    const isChange = change && i === change.at;
    if (isChange) {
      curNum = change.numerator;
      curDen = change.denominator;
    }
    const attrs = isFirst
      ? timeAndTempoBlock(curNum, curDen, tempoAt === 1 ? tempo : null)
      : (isChange
          ? `
      <attributes>
        <time><beats>${curNum}</beats><beat-type>${curDen}</beat-type></time>
      </attributes>`
          : "") + (i === tempoAt ? tempoDirection(tempo) : "");
    const barline =
      repeatAfter === i
        ? `
      <barline location="right">
        <bar-style>light-heavy</bar-style>
        <repeat direction="backward"/>
      </barline>`
        : "";
    bars.push(`    <measure number="${i}">${attrs}${notesForBar(curNum, curDen)}${barline}
    </measure>`);
  }
  return `<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="4.0" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xsi:noNamespaceSchemaLocation="http://www.musicxml.org/xsd/musicxml.xsd">
  <work><work-title>Metronome test fixture</work-title></work>
  <identification>
    <encoding><software>Fermata test fixture</software><encoding-date>2026-08-20</encoding-date></encoding>
  </identification>
  <part-list>
    <score-part id="P1">
      <part-name>Piano</part-name>
      <score-instrument id="P1-I1"><instrument-name>Piano</instrument-name></score-instrument>
      <midi-instrument id="P1-I1"><midi-channel>1</midi-channel><midi-program>1</midi-program></midi-instrument>
    </score-part>
  </part-list>
  <part id="P1">
${bars.join("\n")}
  </part>
</score-partwise>
`;
}

// 8 bars of 6/8 at 96: long enough for the slowest test's collection window
// without relying on the loop.
export const METRONOME_MUSICXML = buildMusicXml({ measures: 8, numerator: 6, denominator: 8, tempo: 96 });

// 3.75s, which the ~0.446s click period at 70% doesn't divide (the loop-wrap test).
export const METRONOME_MUSICXML_SHORT_LOOP = buildMusicXml({
  measures: 2,
  numerator: 6,
  denominator: 8,
  tempo: 96,
});

// Two bars of 4/4 at 120, repeated, then a bar of 6/8: three notated bars
// that play as five.
export const METRONOME_MUSICXML_REPEAT = buildMusicXml({
  measures: 3,
  numerator: 4,
  denominator: 4,
  tempo: 120,
  repeatAfter: 2,
  change: { at: 3, numerator: 6, denominator: 8 },
});

// A different score (4/4 at 140) for switching a mounted viewer.
export const METRONOME_MUSICXML_OTHER = buildMusicXml({ measures: 4, numerator: 4, denominator: 4, tempo: 140 });

// 6/8 at 144, a jig: 150% asks for 432 clicks a minute, held at 400.
export const METRONOME_MUSICXML_FAST = buildMusicXml({
  measures: 8,
  numerator: 6,
  denominator: 8,
  tempo: 144,
});

// No tempo direction anywhere (#102). 4/4, so the base tempo and the readout
// are one number.
export const METRONOME_MUSICXML_NO_TEMPO = buildMusicXml({
  measures: 8,
  numerator: 4,
  denominator: 4,
  tempo: null,
});

// Marked 88 on bar two only: the renderer still reports 120, but the score
// does declare a tempo.
export const METRONOME_MUSICXML_LATE_TEMPO = buildMusicXml({
  measures: 8,
  numerator: 4,
  denominator: 4,
  tempo: 88,
  tempoAt: 2,
});

function scoreMeta(id, title) {
  // A non-PDF file_type opens straight on the staff view.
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

async function stubOneScore(page, id, meta, xml) {
  await page.route(`**/api/scores/${id}`, (route) => route.fulfill({ json: meta }));
  // By path, so a file URL carrying a hash still matches.
  await page.route((url) => url.pathname === `/api/scores/${id}/file`, (route) =>
    route.fulfill({ body: xml, contentType: "application/vnd.recordare.musicxml+xml" }),
  );
  await page.route(`**/api/scores/${id}/practice`, (route) =>
    route.fulfill({ json: { total_seconds: 0, sessions: [] } }),
  );
}

/** Score id 1: the main 8-bar 6/8 fixture. */
export async function stubMetronomeScore(page) {
  await stubOneScore(page, 1, scoreMeta(1, "Metronome test fixture"), METRONOME_MUSICXML);
}

/** Score id 2: a different score, for switching. */
export async function stubMetronomeScoreOther(page) {
  await stubOneScore(page, 2, scoreMeta(2, "A different metronome fixture"), METRONOME_MUSICXML_OTHER);
}

/** Score id 5: a fast 6/8, for the click's own ceiling on an ordinary meter. */
export async function stubMetronomeScoreFast(page) {
  await stubOneScore(page, 5, scoreMeta(5, "Fast 6/8 metronome fixture"), METRONOME_MUSICXML_FAST);
}

/** Score id 3: the short 2-measure loop used for the loop-wrap phase test. */
export async function stubMetronomeScoreShortLoop(page) {
  await stubOneScore(page, 3, scoreMeta(3, "Short loop metronome fixture"), METRONOME_MUSICXML_SHORT_LOOP);
}

/** Score id 4: repeated 4/4, then 6/8. */
export async function stubMetronomeScoreRepeat(page) {
  await stubOneScore(page, 4, scoreMeta(4, "Repeat metronome fixture"), METRONOME_MUSICXML_REPEAT);
}

/** Score id 6: 4/4 with no tempo direction at all. */
export async function stubMetronomeScoreNoTempo(page) {
  await stubOneScore(page, 6, scoreMeta(6, "No-tempo metronome fixture"), METRONOME_MUSICXML_NO_TEMPO);
}

/** Score id 7: 4/4 whose only tempo direction is on bar two. */
export async function stubMetronomeScoreLateTempo(page) {
  await stubOneScore(
    page,
    7,
    scoreMeta(7, "Late-tempo metronome fixture"),
    METRONOME_MUSICXML_LATE_TEMPO,
  );
}
