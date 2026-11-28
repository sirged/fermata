// The multi-note selection fixture (#251), three 4/4 bars. Bar 1 opens with a
// quarter and two 16ths (ordinals 0-2), so retyping them to eighths keeps 1920
// (setDurationType doesn't refill); bar 2 has a rest after ordinal 8; bar 3
// opens with a 3:2 triplet (10-12), which setDurationType refuses.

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

function note(id, step, alter, octave, duration, type, string, fret) {
  const alterEl = alter ? `<alter>${alter}</alter>` : "";
  return `      <note id="${id}">
        <pitch><step>${step}</step>${alterEl}<octave>${octave}</octave></pitch>
        <duration>${duration}</duration>
        <voice>1</voice>
        <type>${type}</type>
        <notations><technical><string>${string}</string><fret>${fret}</fret></technical></notations>
      </note>`;
}

// A 3:2 tuplet member: <time-modification> goes after <accidental> and before
// <notations>. `tuplet` ("start", "stop" or null) marks the bracket ends.
function tripletNote(id, step, alter, octave, string, fret, tuplet) {
  const alterEl = alter ? `<alter>${alter}</alter>` : "";
  const bracket = tuplet ? `<tuplet type="${tuplet}"/>` : "";
  return `      <note id="${id}">
        <pitch><step>${step}</step>${alterEl}<octave>${octave}</octave></pitch>
        <duration>160</duration>
        <voice>1</voice>
        <type>eighth</type>
        <time-modification><actual-notes>3</actual-notes><normal-notes>2</normal-notes></time-modification>
        <notations>${bracket}<technical><string>${string}</string><fret>${fret}</fret></technical></notations>
      </note>`;
}

export const RANGE_MUSICXML = `<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="4.0">
  <part-list>
    <score-part id="P1"><part-name>Guitar</part-name></score-part>
  </part-list>
  <part id="P1">
    <measure number="1">
      <attributes>
        <divisions>480</divisions>
        <key><fifths>0</fifths></key>
        <time><beats>4</beats><beat-type>4</beat-type></time>
        <clef><sign>TAB</sign><line>5</line></clef>${STAFF_DETAILS}
      </attributes>
${note("n1-1-0-0", "E", 0, 4, 480, "quarter", 1, 0)}
${note("n1-1-1-0", "F", 1, 4, 120, "16th", 1, 2)}
${note("n1-1-2-0", "G", 0, 4, 120, "16th", 1, 3)}
${note("n1-1-3-0", "A", 0, 4, 480, "quarter", 1, 5)}
${note("n1-1-4-0", "B", 0, 3, 480, "quarter", 2, 0)}
${note("n1-1-5-0", "C", 0, 4, 120, "16th", 2, 1)}
${note("n1-1-6-0", "D", 0, 4, 120, "16th", 2, 3)}
    </measure>
    <measure number="2">
${note("n2-1-0-0", "E", 0, 4, 480, "quarter", 1, 0)}
${note("n2-1-1-0", "F", 1, 4, 480, "quarter", 1, 2)}
      <note id="n2-1-2-0">
        <rest/>
        <duration>480</duration>
        <voice>1</voice>
        <type>quarter</type>
      </note>
${note("n2-1-3-0", "A", 0, 4, 480, "quarter", 1, 5)}
    </measure>
    <measure number="3">
${tripletNote("n3-1-0-0", "E", 0, 4, 1, 0, "start")}
${tripletNote("n3-1-1-0", "F", 1, 4, 1, 2, null)}
${tripletNote("n3-1-2-0", "G", 0, 4, 1, 3, "stop")}
${note("n3-1-3-0", "A", 0, 4, 480, "quarter", 1, 5)}
${note("n3-1-4-0", "B", 0, 3, 960, "half", 2, 0)}
    </measure>
  </part>
</score-partwise>`;

export const RANGE_NOTE_COUNT = 15;
export const RANGE_REST_COUNT = 1;
export const TRIPLET_ORDINALS = [10, 11, 12];
export const MEASURE_DURATION = 1920;
