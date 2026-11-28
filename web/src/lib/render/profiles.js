// Which staves a score can be drawn with, asked of the renderer before drawing.
import * as alphaTab from "@coderline/alphatab";

/** Which staves a score is drawn with. */
export const SCORE_PROFILES = ["score", "tab", "scoretab"];

// alphaTab's "every track" sentinel: an empty list would draw only the first.
export const ALL_TRACKS = [-1];

export const STAVE_PROFILE = {
  score: alphaTab.StaveProfile.Score,
  tab: alphaTab.StaveProfile.Tab,
  scoretab: alphaTab.StaveProfile.ScoreTab,
};

// A profile no staff takes makes the renderer throw, so only passing ones are
// offered. A copy of the renderer's test, used if its `@internal` API moves.
function mirroredCanDraw(_track, staff, profileKey) {
  const hasTab = staff.showTablature && staff.tuning.length > 0;
  switch (profileKey) {
    case "score":
      return staff.showStandardNotation;
    case "tab":
      return hasTab;
    case "scoretab":
      return staff.showStandardNotation || hasTab || staff.showSlash || staff.showNumbered;
    default:
      return false;
  }
}

/** canDraw(track, staff, profileKey) from the renderer's internals, or null if they've moved. */
function environmentCanDraw() {
  const env = alphaTab.Environment;
  const staveProfiles = env?.staveProfiles;
  const renderers = env?.defaultRenderers;
  const expectedStaveProfiles = [STAVE_PROFILE.score, STAVE_PROFILE.tab, STAVE_PROFILE.scoretab];
  if (
    !(staveProfiles instanceof Map) ||
    !expectedStaveProfiles.every((k) => staveProfiles.get(k) instanceof Set) ||
    !Array.isArray(renderers) ||
    renderers.length === 0 ||
    !renderers.every((f) => typeof f?.staffId === "string" && typeof f?.canCreate === "function")
  ) {
    return null;
  }
  // The container checks pass even if every staffId were renamed, which would
  // make every score read as undrawable, so the two sets must overlap.
  const renderersStaffIds = new Set(renderers.map((f) => f.staffId));
  const allProfileStaffIds = new Set(expectedStaveProfiles.flatMap((k) => [...staveProfiles.get(k)]));
  if (![...allProfileStaffIds].some((id) => renderersStaffIds.has(id))) return null;
  return (track, staff, profileKey) => {
    // undefined only for a profileKey outside SCORE_PROFILES
    const staffIds = staveProfiles.get(STAVE_PROFILE[profileKey]);
    if (!staffIds) return false;
    return renderers.some((f) => staffIds.has(f.staffId) && f.canCreate(track, staff));
  };
}

const delegatedCanDraw = environmentCanDraw();
if (!delegatedCanDraw) {
  console.warn(
    "score-render: alphaTab's Environment.staveProfiles/defaultRenderers are not shaped as " +
      "expected (an internal API this file depends on has likely moved or been renamed) - " +
      "falling back to a hand-mirrored profile-support check, which can silently drift from " +
      "the renderer's own rules after an upgrade. Update environmentCanDraw() in render/profiles.js.",
  );
}

// The shape guard can't tell whether canCreate() is callable; a throw falls back
// to mirroredCanDraw for the rest of the session, warned once.
let canDrawBroken = false;
function canDraw(track, staff, profileKey) {
  if (delegatedCanDraw && !canDrawBroken) {
    try {
      return delegatedCanDraw(track, staff, profileKey);
    } catch (e) {
      canDrawBroken = true;
      console.warn(
        "score-render: alphaTab's canCreate() threw when called, despite passing the shape guard " +
          "(likely a changed parameter list or return contract) - falling back to the hand-mirrored " +
          "profile-support check for the rest of this session.",
        e,
      );
    }
  }
  return mirroredCanDraw(track, staff, profileKey);
}

/** Which of SCORE_PROFILES some (track, staff) pair can draw; may be empty. */
export function supportedProfiles(tracks) {
  // All inside the try: a malformed track degrades like a throwing canCreate().
  try {
    const pairs = (tracks ?? []).flatMap((t) => (t?.staves ?? []).map((s) => [t, s]));
    return SCORE_PROFILES.filter((p) => pairs.some(([t, s]) => canDraw(t, s, p)));
  } catch (e) {
    // A throw escaping here would skip the rest of the scoreLoaded handler,
    // leaving neither profile buttons nor the unrenderable notice.
    console.warn("score-render: supportedProfiles() failed unexpectedly - falling back to the mirrored check.", e);
    try {
      const pairs = (tracks ?? []).flatMap((t) => (t?.staves ?? []).map((s) => [t, s]));
      return SCORE_PROFILES.filter((p) => pairs.some(([t, s]) => mirroredCanDraw(t, s, p)));
    } catch {
      // Offering nothing is the safe way to fail: the caller shows its notice.
      return [];
    }
  }
}

/** Shown when no profile is supported and no tab staff was withheld. */
export const UNRENDERABLE_MESSAGE = "This score has no notation or tablature the staff view can draw.";

/** The notice for a score left with no profile by withheld tablature. */
export function tabWithheldMessage(count) {
  const staves = count === 1 ? "its one tablature staff" : `${count} of its tablature staves`;
  return (
    `This score has tablature, but ${staves} couldn't be drawn: at least one note has no ` +
    "fretted position. Every note on that staff needs a matching string and fret to render it."
  );
}

/** Turn tablature off on staves with a note outside strings 1..tuning.length
 * (unchecked by the importer); returns them. Run before supportedProfiles(). */
export function disqualifyUnstrungTabStaves(score) {
  const disqualified = [];
  for (const track of score?.tracks ?? []) {
    for (const staff of track?.staves ?? []) {
      if (!staff?.showTablature) continue;
      const lines = staff.tuning?.length ?? 0;
      let hasUnfrettedNote = false;
      for (const bar of staff.bars ?? []) {
        for (const voice of bar?.voices ?? []) {
          for (const beat of voice?.beats ?? []) {
            if (beat?.isRest) continue;
            for (const note of beat?.notes ?? []) {
              if (!(note?.string >= 1 && note.string <= lines)) {
                hasUnfrettedNote = true;
                break;
              }
            }
            if (hasUnfrettedNote) break;
          }
          if (hasUnfrettedNote) break;
        }
        if (hasUnfrettedNote) break;
      }
      if (hasUnfrettedNote) {
        staff.showTablature = false;
        disqualified.push(staff);
      }
    }
  }
  return disqualified;
}
