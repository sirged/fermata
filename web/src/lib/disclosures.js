// One row per transcription counter (#155, #294); keys are checked against
// web/tests/disclosure-keys.json, which the server tests keep in step.
export const DISCLOSURE_ROWS = [
  { key: "repeats_unread", label: "Repeat signs not read", barsKey: "repeats_unread_bars", family: "structural" },
  { key: "endings_unread", label: "Ending brackets (1st and 2nd time) not read", barsKey: "endings_unread_bars", family: "structural" },
  { key: "endings_truncated", label: "Ending brackets cut short", barsKey: "endings_truncated_bars", family: "structural" },
  // 0 or 1, set on any gap in the volta numbers read: shown as presence, not a count.
  { key: "endings_incomplete", label: "Ending numbers have gaps", kind: "flag", family: "structural" },
  // Includes plain final or double barlines that couldn't be anchored, and the
  // bars are the nearest ones, not where the mark was drawn.
  {
    key: "form_marks_unanchored",
    label: "Repeat, ending or barline marks not tied to a bar",
    barsKey: "form_marks_unanchored_bars",
    barsLabel: "near bar",
    family: "structural",
  },
  // Counted per bar: two instructions ending on one bar count once.
  {
    key: "nav_marks_unresolved",
    label: "Bars whose D.C., D.S. or coda mark points nowhere in this transcription",
    barsKey: "nav_marks_unresolved_bars",
    family: "structural",
  },
  // No barsKey: a mark tied to no bar has no bar number (Rule 16, #134).
  { key: "nav_marks_unanchored", label: "D.C., D.S. or coda marks not tied to a bar", family: "structural" },
  // A staff-sized group of lines that was neither 5 nor 6 lines; listed by page.
  { key: "systems_unread", label: "Groups of staff lines not read as a system", barsKey: "systems_unread_pages", barUnit: "page", family: "structural" },
  // Counted once per coincident group, not per notehead.
  { key: "coincident_unsplit_pairs", label: "Notes at the same spot not split into voices", family: "structural" },
  { key: "staves_coincident_unsplit", label: "Staves with notes at the same spot not split into voices", family: "structural" },
  { key: "unison_digits_shared", label: "Notes given another note's fret number", family: "structural" },
  { key: "dots_unassigned", label: "Rhythm dots not given to a note", family: "structural" },
  {
    key: "dots_unassigned_no_candidate",
    label: "Rhythm dots with no note or rest nearby",
    family: "structural",
  },
  // The dot reached candidates, but each already had a dot or was a duplicate.
  {
    key: "dots_unassigned_eliminated",
    label: "Rhythm dots whose nearby notes already had one",
    family: "structural",
  },
  { key: "staves_dots_unassigned", label: "Staves with a rhythm dot not given to a note", family: "structural" },
  // Quarter or shorter only: a missing stem there loses the duration, while a
  // half or whole note carries no flag or beam to lose.
  { key: "notes_no_stem", label: "Notes read with no stem (quarter or shorter)", family: "structural" },
  { key: "staves_no_stem", label: "Staves with a note read with no stem", family: "structural" },
  // No stem, flag or beam found anywhere on the staff, so durations came from
  // notehead shapes alone (#91).
  { key: "staves_stemless", label: "Staves where no stems were found at all", family: "structural" },
  // How durations were obtained (#117): from note spacing, which a justified
  // system distorts, rather than from flags, beams, dots and rests.
  {
    key: "staves_spacing_rhythm",
    label: "Staves whose rhythm came from note spacing, not from the printed notes",
    barsKey: "spacing_bars",
    family: "structural",
  },
  {
    key: "staves_degraded_rhythm",
    label: "Staves with something on them left unread",
    barsKey: "degraded_bars",
    family: "structural",
  },
  // A time signature refused for an unknown digit glyph (#129). No barsKey:
  // the bars it would govern were barred by another meter.
  {
    key: "meter_digits_unreadable",
    label: "Time signatures with a digit that couldn't be read",
    family: "structural",
  },
  // Counted per unmatched tie end (#81). Both ends are erased, so the held
  // note is played twice while the bar still adds up.
  {
    key: "tie_ends_unpaired",
    label: "Ties with only one end found",
    barsKey: "tie_ends_unpaired_bars",
    family: "structural",
  },
  // Not missing notes: a chord member whose digit went to a neighbour counts.
  { key: "noteheads_unmatched", label: "Notes with no fret number of their own", family: "structural" },
  // Fingerings and bar numbers land here too: a ceiling on lost frets.
  { key: "digits_unassigned", label: "Numbers by the tab not placed on a string", family: "structural" },
  // Rule 8 bar counters (#294). Overfull and short keep no bar lists.
  { key: "bars_overfull", label: "Bars with more beats than the time signature allows", family: "bar" },
  { key: "bars_short", label: "Bars with fewer beats than the time signature requires", family: "bar" },
  { key: "bars_padded", label: "Bars padded to length", barsKey: "padded_bars", family: "bar" },
  { key: "bars_unread", label: "Bars that couldn't be read", barsKey: "unread_bars", family: "bar" },
  // Bars a first-bar pickup excused from Rule 8, which can include the short
  // final bar that pairs with it: so not labelled "pickup bars".
  { key: "bars_anacrusis", label: "Short first bars counted as a pickup", barsKey: "anacrusis_bars", family: "bar" },
];

const BAR_FAMILY = "bar";

// Required, not defaulted, so a bar row that forgot it fails rather than
// being misfiled as structural.
function familyOf(row) {
  if (!row.family) {
    throw new Error(`disclosure row "${row.key}" has no family`);
  }
  return row.family;
}

/** The rows for a transcription: 0 is hidden, null shows "not measured", and a
 * family with every counter missing renders nothing (older blobs lack one). */
export function disclosureRows(t) {
  if (!t) return [];
  const isMeasured = (row) => t[row.key] !== null && t[row.key] !== undefined;
  const familyHasMeasurement = {
    [BAR_FAMILY]: DISCLOSURE_ROWS.some((row) => familyOf(row) === BAR_FAMILY && isMeasured(row)),
    structural: DISCLOSURE_ROWS.some((row) => familyOf(row) === "structural" && isMeasured(row)),
  };
  if (!familyHasMeasurement[BAR_FAMILY] && !familyHasMeasurement.structural) return [];

  const rows = [];
  for (const row of DISCLOSURE_ROWS) {
    if (!familyHasMeasurement[familyOf(row)]) continue;
    const value = t[row.key];
    if (value === 0) continue;
    const measured = isMeasured(row);
    const barsRaw = row.barsKey ? t[row.barsKey] : null;
    rows.push({
      key: row.key,
      label: row.label,
      kind: row.kind ?? "count",
      measured,
      value: measured ? value : null,
      barUnit: row.barUnit ?? "bar",
      barsLabel: row.barsLabel ?? null,
      bars: measured && Array.isArray(barsRaw) ? barsRaw : [],
    });
  }
  return rows;
}
