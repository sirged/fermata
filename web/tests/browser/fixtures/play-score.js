// A tab score for play-tab.spec.js, served as a PDF's transcription so the folio
// has a Proof tab; the facts strip reads back its tuning, capo, meter and tempo.
import { MIN_PDF } from "./transcription-warnings.js";

const STEPS = [
  ["C", 0],
  ["C", 1],
  ["D", 0],
  ["E", -1],
  ["E", 0],
  ["F", 0],
  ["F", 1],
  ["G", 0],
  ["A", -1],
  ["A", 0],
  ["B", -1],
  ["B", 0],
];

const NAMES = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 };

// "D2" -> 38
function midiOf(name) {
  const m = /^([A-G])(\d)$/.exec(name);
  return 12 * (Number(m[2]) + 1) + NAMES[m[1]];
}

function pitchOf(midi) {
  const [step, alter] = STEPS[midi % 12];
  const alterEl = alter ? `<alter>${alter}</alter>` : "";
  return `<pitch><step>${step}</step>${alterEl}<octave>${Math.floor(midi / 12) - 1}</octave></pitch>`;
}

// The same eight frets a bar, string by string, varied bar to bar so the
// staff reads as music rather than as one bar copied.
const PATTERN = [
  [6, 0],
  [3, 2],
  [2, 3],
  [1, 0],
  [3, 2],
  [2, 3],
  [1, 2],
  [2, 3],
];

function tempoMark(tempo) {
  return `
      <direction placement="above">
        <direction-type><metronome><beat-unit>quarter</beat-unit><per-minute>${tempo}</per-minute></metronome></direction-type>
        <sound tempo="${tempo}" />
      </direction>`;
}

// `bars` bars of eighths on a TAB staff. `change` ({ at, beats, beatType,
// tempo }) gives bar `at` (1-based) onward its own meter and tempo.
export function playMusicXml({
  bars = 24,
  tempo = 96,
  capo = 2,
  tuning = ["D2", "A2", "D3", "G3", "B3", "E4"],
  beats = 4,
  beatType = 4,
  change = null,
} = {}) {
  const lines = tuning
    .map(
      (n, i) =>
        `<staff-tuning line="${i + 1}"><tuning-step>${n[0]}</tuning-step><tuning-octave>${n[1]}</tuning-octave></staff-tuning>`,
    )
    .join("\n          ");
  const open = tuning.map(midiOf);
  const measures = [];
  for (let b = 0; b < bars; b++) {
    const changed = change && b + 1 >= change.at;
    const perBar = changed ? (change.beats * 8) / change.beatType : (beats * 8) / beatType;
    const notes = [];
    for (let i = 0; i < perBar; i++) {
      const [string, base] = PATTERN[i % PATTERN.length];
      const fret = base + ((b * 2 + i) % 3);
      const midi = open[6 - string] + fret;
      notes.push(`      <note>
        ${pitchOf(midi)}
        <duration>240</duration>
        <voice>1</voice>
        <type>eighth</type>
        <notations><technical><string>${string}</string><fret>${fret}</fret></technical></notations>
      </note>`);
    }
    const head =
      b === 0
        ? `
      <attributes>
        <divisions>480</divisions>
        <key><fifths>0</fifths></key>
        <time><beats>${beats}</beats><beat-type>${beatType}</beat-type></time>
        <clef><sign>TAB</sign><line>5</line></clef>
        <staff-details>
          <staff-lines>6</staff-lines>
          ${lines}${capo ? `\n          <capo>${capo}</capo>` : ""}
        </staff-details>
      </attributes>${
        tempo
          ? `
      <direction placement="above">
        <direction-type><metronome><beat-unit>quarter</beat-unit><per-minute>${tempo}</per-minute></metronome></direction-type>
        <sound tempo="${tempo}" />
      </direction>`
          : ""
      }`
        : change && b + 1 === change.at
          ? `
      <attributes>
        <time><beats>${change.beats}</beats><beat-type>${change.beatType}</beat-type></time>
      </attributes>${tempoMark(change.tempo)}`
          : "";
    measures.push(`    <measure number="${b + 1}">${head}
${notes.join("\n")}
    </measure>`);
  }
  return `<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="4.0">
  <part-list>
    <score-part id="P1"><part-name>Guitar</part-name></score-part>
  </part-list>
  <part id="P1">
${measures.join("\n")}
  </part>
</score-partwise>`;
}

export const PLAY_SCORE = {
  id: 1,
  title: "Test Score",
  file_type: "pdf",
  has_transcription: true,
  favorite: false,
  content_kind: "tab",
  tags: [],
};

/** The proof queue for `bars` bars, `toCheck` of them still to check. */
export function playProof(bars, toCheck) {
  const list = Array.from({ length: bars }, (_, i) => ({
    bar: i + 1,
    status: i < toCheck ? "to_check" : "unchecked",
    issues: [],
  }));
  return {
    score_id: 1,
    source: "extracted",
    transcription_updated_at: "2026-01-01 00:00:00.000",
    issues_recorded: true,
    bars_readable: true,
    bars_total: bars,
    bars_with_issues: toCheck,
    counts: { unchecked: bars - toCheck, to_check: toCheck, fixed: 0, confirmed: 0, checked: 0 },
    bars: list,
    groups: [],
  };
}

/** Stubs every /api route score 1's Play tab reads: a PDF whose
 * transcription is `content`, with `toCheck` bars still to check. */
export async function stubPlayScore(page, { content = playMusicXml(), bars = 24, toCheck = 3, warnings = [] } = {}) {
  await page.route("**/api/scores/1", (route) => route.fulfill({ json: { ...PLAY_SCORE, bars_to_check: toCheck } }));
  await page.route("**/api/scores/1/file", (route) => route.fulfill({ body: MIN_PDF, contentType: "application/pdf" }));
  await page.route("**/api/scores/1/practice", (route) => route.fulfill({ json: { total_seconds: 0, sessions: [] } }));
  await page.route("**/api/scores/1/transcription/analysis", (route) =>
    route.fulfill({ json: { extractable: true } }),
  );
  await page.route("**/api/scores/1/proof", (route) => route.fulfill({ json: playProof(bars, toCheck) }));
  await page.route("**/api/scores/1/transcription", (route) => {
    if (route.request().method() !== "GET") return route.continue();
    return route.fulfill({
      json: {
        id: 1,
        score_id: 1,
        format: "musicxml",
        content,
        source: "extracted",
        confidence: JSON.stringify({ warnings, confidence: {} }),
        warnings,
      },
    });
  });
}
