// Note-editor fixtures in the emitter's shape, monophonic so a click lands on a
// known note: bar 1 is string 1 frets 0 2 3 5 (E4 F#4 G4 A4), bar 2 string 2
// frets 0 1 3 5 (B3 C4 D4 E4). <string> 1 reads <staff-tuning line="6"> (Rule 5).

export const SCORE = {
  id: 1,
  title: "Editor Test Score",
  file_type: "pdf",
  has_transcription: true,
  favorite: false,
  content_kind: "tab",
  tags: [],
};

export const MIN_PDF = Buffer.from(
  "%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n" +
    "2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n" +
    "3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]>>endobj\n" +
    "xref\n0 4\n0000000000 65535 f \n0000000009 00000 n \n0000000052 00000 n \n0000000101 00000 n \n" +
    "trailer<</Size 4/Root 1 0 R>>\nstartxref\n164\n%%EOF",
  "utf-8",
);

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

function note(id, step, alter, octave, string, fret) {
  const alterEl = alter ? `<alter>${alter}</alter>` : "";
  return `      <note id="${id}">
        <pitch><step>${step}</step>${alterEl}<octave>${octave}</octave></pitch>
        <duration>480</duration>
        <voice>1</voice>
        <type>quarter</type>
        <notations><technical><string>${string}</string><fret>${fret}</fret></technical></notations>
      </note>`;
}

// The two-measure score above with a given <fifths>, for the key-aware spelling
// tests (#185). Notes are spelt as in C major whatever the key.
export function keyedEditorScore(fifths) {
  return `<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="4.0">
  <part-list>
    <score-part id="P1"><part-name>Guitar</part-name></score-part>
  </part-list>
  <part id="P1">
    <measure number="1">
      <attributes>
        <divisions>480</divisions>
        <key><fifths>${fifths}</fifths></key>
        <time><beats>4</beats><beat-type>4</beat-type></time>
        <clef><sign>TAB</sign><line>5</line></clef>${STAFF_DETAILS}
      </attributes>
${note("n1-1-0-0", "E", 0, 4, 1, 0)}
${note("n1-1-1-0", "F", 1, 4, 1, 2)}
${note("n1-1-2-0", "G", 0, 4, 1, 3)}
${note("n1-1-3-0", "A", 0, 4, 1, 5)}
    </measure>
    <measure number="2">
${note("n2-1-0-0", "B", 0, 3, 2, 0)}
${note("n2-1-1-0", "C", 0, 4, 2, 1)}
${note("n2-1-2-0", "D", 0, 4, 2, 3)}
${note("n2-1-3-0", "E", 0, 4, 2, 5)}
    </measure>
  </part>
</score-partwise>`;
}

export const EDITOR_MUSICXML = keyedEditorScore(0);

// One bar opening on a chord (ordinals 0 E4 and 1 B3), for splitting a chord
// with a voice move (#182).
export const CHORD_MUSICXML = `<?xml version="1.0" encoding="UTF-8"?>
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
      <note id="n1-1-0-0">
        <pitch><step>E</step><octave>4</octave></pitch>
        <duration>480</duration>
        <voice>1</voice>
        <type>quarter</type>
        <notations><technical><string>1</string><fret>0</fret></technical></notations>
      </note>
      <note id="n1-1-0-1">
        <chord/>
        <pitch><step>B</step><octave>3</octave></pitch>
        <duration>480</duration>
        <voice>1</voice>
        <type>quarter</type>
        <notations><technical><string>2</string><fret>0</fret></technical></notations>
      </note>
${note("n1-1-1-0", "G", 0, 4, 1, 3)}
${note("n1-1-2-0", "D", 0, 4, 2, 3)}
${note("n1-1-3-0", "A", 0, 4, 1, 5)}
    </measure>
  </part>
</score-partwise>`;

// One note on <string>7</string>, which the staff lacks (#165): loading it in
// edit mode must not crash the paint (the disqualifyUnstrungTabStaves guard).
export const UNSTRUNG_MUSICXML = EDITOR_MUSICXML.replace(
  '<technical><string>1</string><fret>0</fret></technical>',
  '<technical><string>7</string><fret>0</fret></technical>',
);

export function transcriptionBody(content) {
  return {
    id: 1,
    score_id: 1,
    format: "musicxml",
    content,
    source: "extracted",
    confidence: JSON.stringify({ warnings: [], confidence: {} }),
    warnings: [],
  };
}

// Stubs score 1's /api routes. A PUT is served back as a source='edited' row,
// so save-and-reload round-trips; `saved.content` is the last PUT body.
export async function stubEditorApi(page, initialContent) {
  const saved = { content: null };
  let current = transcriptionBody(initialContent);

  await page.route("**/api/scores/1", (route) => route.fulfill({ json: SCORE }));
  await page.route("**/api/scores/1/file", (route) =>
    route.fulfill({ body: MIN_PDF, contentType: "application/pdf" }),
  );
  await page.route("**/api/scores/1/practice", (route) =>
    route.fulfill({ json: { total_seconds: 0, sessions: [] } }),
  );
  await page.route("**/api/scores/1/transcription/analysis", (route) =>
    route.fulfill({ json: { extractable: true } }),
  );
  await page.route("**/api/scores/1/transcription", async (route) => {
    const method = route.request().method();
    if (method === "PUT") {
      const body = JSON.parse(route.request().postData() || "{}");
      saved.content = body.content;
      current = { ...transcriptionBody(body.content), source: "edited", confidence: null };
      return route.fulfill({ json: current });
    }
    if (method === "DELETE") {
      return route.fulfill({ json: { ...transcriptionBody(initialContent), source: "extracted" } });
    }
    return route.fulfill({ json: current });
  });

  return { saved };
}
