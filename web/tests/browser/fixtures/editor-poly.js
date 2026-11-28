// Polyphonic tab fixtures for the fuzz guard and overlapping-voice selection
// (#189), in the emitter's shape: two voices split by <backup>, chords, ties.
import { spellPitch } from "../../../src/lib/editor/notes.js";

const DIVISIONS = 480;

// Open-string MIDI by <string>, high (1) to low (6). Rule 5: <string> s reads
// <staff-tuning> line stringCount + 1 - s.
const OPEN_MIDI = { 1: 64, 2: 59, 3: 55, 4: 50, 5: 45, 6: 40 };

const STAFF_DETAILS = `
        <staff-details>
          <staff-lines>6</staff-lines>
          <staff-tuning line="1"><tuning-step>E</tuning-step><tuning-octave>2</tuning-octave></staff-tuning>
          <staff-tuning line="2"><tuning-step>A</tuning-step><tuning-octave>2</tuning-octave></staff-tuning>
          <staff-tuning line="3"><tuning-step>D</tuning-step><tuning-octave>3</tuning-octave></staff-tuning>
          <staff-tuning line="4"><tuning-step>G</tuning-step><tuning-octave>3</tuning-octave></staff-tuning>
          <staff-tuning line="5"><tuning-step>B</tuning-step><tuning-octave>3</tuning-octave></staff-tuning>
          <staff-tuning line="6"><tuning-step>E</tuning-step><tuning-octave>4</tuning-octave></staff-tuning>
        </staff-details>`;

const TYPE_DUR = { whole: 1920, half: 960, quarter: 480, eighth: 240, "16th": 120 };

function midiOf(string, fret) {
  return OPEN_MIDI[string] + fret;
}

// One <note>, spelt in C major as the emitter does (spellPitch(midi, 0)).
function noteXml(id, { string, fret, type, chord, tie }) {
  const midi = midiOf(string, fret);
  const p = spellPitch(midi, 0);
  const alterEl = p.alter ? `<alter>${p.alter}</alter>` : "";
  const chordEl = chord ? "<chord/>" : "";
  const tieSound = tie ? tie.map((t) => `<tie type="${t}"/>`).join("") : "";
  const tiedNotation = tie ? tie.map((t) => `<tied type="${t}"/>`).join("") : "";
  const dur = TYPE_DUR[type];
  return `      <note id="${id}">
        ${chordEl}<pitch><step>${p.step}</step>${alterEl}<octave>${p.octave}</octave></pitch>
        <duration>${dur}</duration>${tieSound}
        <voice>{{VOICE}}</voice>
        <type>${type}</type>
        <notations>${tiedNotation}<technical><string>${string}</string><fret>${fret}</fret></technical></notations>
      </note>`;
}

function restXml(dur, type) {
  const typeEl = type ? `<type>${type}</type>` : "";
  return `      <note>
        <rest/>
        <duration>${dur}</duration>
        <voice>{{VOICE}}</voice>
        ${typeEl}
      </note>`;
}

// One voice's notes for a measure, laid from onset 0. Ids follow
// n{measure}-{voice}-{beatIndex}-{chordIndex}. Returns { xml, total }.
function voiceStream(measureNumber, voice, beats) {
  const parts = [];
  let total = 0;
  let beatIndex = 0;
  for (const beat of beats) {
    const dur = TYPE_DUR[beat.type];
    if (beat.rest) {
      parts.push(restXml(dur, beat.type).replaceAll("{{VOICE}}", String(voice)));
      total += dur;
      beatIndex += 1;
      continue;
    }
    beat.notes.forEach((n, chordIndex) => {
      const id = `n${measureNumber}-${voice}-${beatIndex}-${chordIndex}`;
      const tie = chordIndex === 0 ? beat.tie : undefined;
      parts.push(
        noteXml(id, { ...n, type: beat.type, chord: chordIndex > 0, tie }).replaceAll("{{VOICE}}", String(voice)),
      );
    });
    total += dur;
    beatIndex += 1;
  }
  return { xml: parts.join("\n"), total };
}

// One measure, a full-measure <backup> before each later voice (Rule 6). Throws
// when a voice doesn't sum to the measure: the importer would fail quietly.
function measureXml(measureNumber, voices, attributes, measureDur) {
  const chunks = [];
  const voiceNums = Object.keys(voices).map(Number).sort((a, b) => a - b);
  voiceNums.forEach((v, i) => {
    if (i > 0) {
      chunks.push(`      <backup><duration>${measureDur}</duration></backup>`);
    }
    const { xml, total } = voiceStream(measureNumber, v, voices[v]);
    if (total !== measureDur) {
      throw new Error(`fixture measure ${measureNumber} voice ${v} sums to ${total}, not ${measureDur}`);
    }
    chunks.push(xml);
  });
  return `    <measure number="${measureNumber}">${attributes}
${chunks.join("\n")}
    </measure>`;
}

// Eight 4/4 measures, two voices (melody on strings 1-3, bass on 4-6), with
// chords, a within-bar tie and a cross-barline tie: about 50 notes.
function buildPolyScore() {
  const attrs = `
      <attributes>
        <divisions>${DIVISIONS}</divisions>
        <key><fifths>0</fifths></key>
        <time><beats>4</beats><beat-type>4</beat-type></time>
        <clef><sign>TAB</sign><line>5</line></clef>${STAFF_DETAILS}
      </attributes>`;

  const measures = [
    // m1: melody four quarters over two half-note bass notes.
    {
      1: [
        { type: "quarter", notes: [{ string: 1, fret: 0 }] },
        { type: "quarter", notes: [{ string: 1, fret: 2 }] },
        { type: "quarter", notes: [{ string: 1, fret: 3 }] },
        { type: "quarter", notes: [{ string: 2, fret: 1 }] },
      ],
      2: [
        { type: "half", notes: [{ string: 5, fret: 0 }] },
        { type: "half", notes: [{ string: 4, fret: 0 }] },
      ],
    },
    // m2: melody with an opening two-note chord (Rule 7), then eighths; bass a
    // whole note.
    {
      1: [
        { type: "quarter", notes: [{ string: 1, fret: 0 }, { string: 2, fret: 1 }] },
        { type: "quarter", notes: [{ string: 2, fret: 3 }] },
        { type: "eighth", notes: [{ string: 1, fret: 0 }] },
        { type: "eighth", notes: [{ string: 1, fret: 2 }] },
        { type: "quarter", notes: [{ string: 1, fret: 3 }] },
      ],
      2: [{ type: "whole", notes: [{ string: 6, fret: 3 }] }],
    },
    // m3: a within-bar tie in voice 1 (two tied quarters, same string+fret), a
    // rest, then a quarter; bass two half notes.
    {
      1: [
        { type: "quarter", notes: [{ string: 1, fret: 5 }], tie: ["start"] },
        { type: "quarter", notes: [{ string: 1, fret: 5 }], tie: ["stop"] },
        { type: "quarter", rest: true },
        { type: "quarter", notes: [{ string: 2, fret: 0 }] },
      ],
      2: [
        { type: "half", notes: [{ string: 5, fret: 2 }] },
        { type: "half", notes: [{ string: 4, fret: 2 }] },
      ],
    },
    // m4: a cross-barline tie starts here (voice 1's last note ties into m5's
    // first). Melody eighths; bass a whole note.
    {
      1: [
        { type: "eighth", notes: [{ string: 1, fret: 0 }] },
        { type: "eighth", notes: [{ string: 1, fret: 2 }] },
        { type: "eighth", notes: [{ string: 1, fret: 3 }] },
        { type: "eighth", notes: [{ string: 1, fret: 5 }] },
        { type: "eighth", notes: [{ string: 2, fret: 1 }] },
        { type: "eighth", notes: [{ string: 2, fret: 3 }] },
        { type: "quarter", notes: [{ string: 3, fret: 2 }], tie: ["start"] },
      ],
      2: [{ type: "whole", notes: [{ string: 6, fret: 0 }] }],
    },
    // m5: the cross-barline tie stops on the first note; then quarters. Bass two
    // half notes.
    {
      1: [
        { type: "quarter", notes: [{ string: 3, fret: 2 }], tie: ["stop"] },
        { type: "quarter", notes: [{ string: 2, fret: 3 }] },
        { type: "quarter", notes: [{ string: 1, fret: 0 }] },
        { type: "quarter", notes: [{ string: 1, fret: 2 }] },
      ],
      2: [
        { type: "half", notes: [{ string: 5, fret: 3 }] },
        { type: "half", notes: [{ string: 5, fret: 0 }] },
      ],
    },
    // m6: a three-note chord opens the bar (Rule 7), then rests filled around a
    // melody note; bass a whole note.
    {
      1: [
        {
          type: "half",
          notes: [{ string: 1, fret: 0 }, { string: 2, fret: 1 }, { string: 3, fret: 0 }],
        },
        { type: "quarter", notes: [{ string: 1, fret: 3 }] },
        { type: "quarter", notes: [{ string: 1, fret: 5 }] },
      ],
      2: [{ type: "whole", notes: [{ string: 4, fret: 0 }] }],
    },
    // m7: melody eighths; bass quarters walking down.
    {
      1: [
        { type: "eighth", notes: [{ string: 2, fret: 0 }] },
        { type: "eighth", notes: [{ string: 2, fret: 1 }] },
        { type: "eighth", notes: [{ string: 2, fret: 3 }] },
        { type: "eighth", notes: [{ string: 1, fret: 0 }] },
        { type: "quarter", notes: [{ string: 1, fret: 2 }] },
        { type: "quarter", notes: [{ string: 1, fret: 3 }] },
      ],
      2: [
        { type: "quarter", notes: [{ string: 4, fret: 2 }] },
        { type: "quarter", notes: [{ string: 5, fret: 0 }] },
        { type: "quarter", notes: [{ string: 5, fret: 2 }] },
        { type: "quarter", notes: [{ string: 6, fret: 3 }] },
      ],
    },
    // m8: a closing two-note melody chord over a bass half note and a rest.
    {
      1: [
        { type: "half", notes: [{ string: 1, fret: 0 }, { string: 2, fret: 1 }] },
        { type: "half", notes: [{ string: 1, fret: 3 }] },
      ],
      2: [
        { type: "half", notes: [{ string: 5, fret: 0 }] },
        { type: "half", rest: true },
      ],
    },
  ];

  const body = measures
    .map((voices, i) => measureXml(i + 1, voices, i === 0 ? attrs : "", 1920))
    .join("\n");

  return `<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="4.0">
  <part-list>
    <score-part id="P1"><part-name>Guitar</part-name></score-part>
  </part-list>
  <part id="P1">
${body}
  </part>
</score-partwise>`;
}

export const POLY_MUSICXML = buildPolyScore();

/** A slur end, as a note's <notations> carries it. */
export const slur = (type, number = 1) => `<slur number="${number}" type="${type}"/>`;

/** `xml` with slur ends added: `marks` maps a note id to the markup put at
 *  the head of that note's <notations>. */
export function withSlurs(xml, marks) {
  let out = xml;
  for (const [id, mark] of Object.entries(marks)) {
    const at = out.indexOf(`<note id="${id}">`);
    const end = out.indexOf("</note>", at);
    const notations = out.indexOf("<notations>", at);
    if (at < 0 || notations < 0 || notations > end) throw new Error(`no note ${id} with <notations> to slur`);
    const cut = notations + "<notations>".length;
    out = out.slice(0, cut) + mark + out.slice(cut);
  }
  return out;
}

// POLY_MUSICXML with slurs for the fuzz's deletes to land on: nested, from a
// chord, across a barline, in the lower voice, and from upper into lower.
export const POLY_SLURRED_MUSICXML = withSlurs(POLY_MUSICXML, {
  "n1-1-0-0": slur("start", 1),
  "n1-1-1-0": slur("start", 2),
  "n1-1-2-0": slur("stop", 2),
  "n1-1-3-0": slur("stop", 1),
  "n2-1-0-0": slur("start", 1),
  "n2-1-4-0": slur("stop", 1),
  "n4-1-1-0": slur("start", 1),
  "n5-1-1-0": slur("stop", 1),
  "n6-1-2-0": slur("start", 3),
  "n7-2-0-0": slur("start", 1),
  "n7-2-1-0": slur("stop", 3),
  "n7-2-3-0": slur("stop", 1),
});

// One bar where ordinals 0 (voice 1) and 2 (voice 2) are the same E4 at the
// same onset: the overlapping heads hitTestNote's click-cycle resolves.
export const OVERLAP_MUSICXML = (() => {
  const attrs = `
      <attributes>
        <divisions>${DIVISIONS}</divisions>
        <key><fifths>0</fifths></key>
        <time><beats>4</beats><beat-type>4</beat-type></time>
        <clef><sign>TAB</sign><line>5</line></clef>${STAFF_DETAILS}
      </attributes>`;
  const voices = {
    1: [
      { type: "half", notes: [{ string: 1, fret: 0 }] },
      { type: "half", notes: [{ string: 1, fret: 3 }] },
    ],
    2: [
      { type: "half", notes: [{ string: 1, fret: 0 }] },
      { type: "half", notes: [{ string: 4, fret: 0 }] },
    ],
  };
  return `<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="4.0">
  <part-list>
    <score-part id="P1"><part-name>Guitar</part-name></score-part>
  </part-list>
  <part id="P1">
${measureXml(1, voices, attrs, 1920)}
  </part>
</score-partwise>`;
})();
