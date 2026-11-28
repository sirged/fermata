"""The rhythm warnings and the frets and rhythm confidence labels, derived
in one place from what the staves resolved to and how the bars added up."""

from __future__ import annotations

from .conformance import _BarConformance
from .rhythm import PROV_GLYPHS, PROV_GLYPHS_DEGRADED, PROV_SPACING
from .wording import _bar_list, _relabel


_TUPLET_WARNING = (
    "tuplets (triplets and similar) are not detected - a note written inside a tuplet "
    "will show its plain written duration rather than the shortened tuplet duration"
)
_TIE_WARNING = (
    "a tie is written only where the curve joining its two notes was matched on one "
    "staff - a tie drawn across a system break is engraved as two partial "
    "curves with its notes on different staves, is not matched, and its second note is "
    "transcribed as a separate re-struck note rather than as one held note"
)

# The rhythm label is the weaker of provenance and arithmetic (see
# docs/musicxml-tab-profile.md); at or above this share of bad bars, "low overall".
_RHYTHM_LOW_RATIO = 0.25


def _quarters_text(quarters) -> str:
    """A quarter-note count as an exact decimal (durations are multiples of a 32nd)."""
    return f"{quarters:.5f}".rstrip("0").rstrip(".")


# Fret confidence: any note missing a fret number (per bar, net of extra digits
# the bar printed) caps it at medium; more than this share caps it at low.
_FRET_MISSING_LOW_SHARE = 0.10
_FRET_HIGH = (
    "high - read directly from vector text spans positioned against detected tab staff lines"
)


def _fret_confidence(discard_note, notes, missing) -> str:
    """The `frets` confidence line - see _FRET_MISSING_LOW_SHARE. `missing` is
    the per-bar net shortfall summed over the score."""
    confidence = discard_note or _FRET_HIGH
    if not missing:
        return confidence
    word = "low" if missing / (notes + missing) > _FRET_MISSING_LOW_SHARE else "medium"
    return _relabel(
        confidence, word,
        f"{missing} more note(s) are shown in the notation than reached the transcription, "
        "because their noteheads had no fret number to match in the tab",
    )


def _rhythm_report(counts, details, conformance=None, unread_bars=(),
                   prov_bars=None, no_stem_notes=0, no_stem_staves=0,
                   staves_stemless=0,
                   dots_unassigned=0, dots_unassigned_no_candidate=0,
                   dots_unassigned_eliminated=0, dots_unassigned_staves=0,
                   coincident_unsplit_pairs=0, coincident_unsplit_staves=0,
                   unison_digits_shared=0, overlong_rests_reduced=0,
                   overlong_rest_bars=(), whole_measure_rests_separated=0,
                   whole_measure_rest_bars=()):
    """(warnings, confidence) for the document's rhythm; `counts`, `details` and
    `prov_bars` are keyed by PROV_*, the rest are ExtractionResult fields."""
    conformance = conformance or _BarConformance(0, 0, 0, 0)
    prov_bars = prov_bars or {}
    overfull, short = conformance.overfull, conformance.short
    defective, bars = conformance.defective, conformance.counted
    padded, padded_bars = conformance.padded, conformance.padded_bars
    inferred_quarters = conformance.inferred_quarters
    glyphs = counts.get(PROV_GLYPHS, 0)
    degraded = counts.get(PROV_GLYPHS_DEGRADED, 0)
    spacing = counts.get(PROV_SPACING, 0)
    spacing_bars = sorted(prov_bars.get(PROV_SPACING) or ())
    degraded_bars = sorted(prov_bars.get(PROV_GLYPHS_DEGRADED) or ())
    warnings = []

    if not glyphs and not degraded:
        warnings.append(
            "note durations are inferred from horizontal spacing between columns, not decoded from "
            "the score - treat as low confidence (no dotted notes or ties modeled)"
        )
        confidence = "low - inferred from note spacing only, no dotted notes or ties modeled"
    else:
        if spacing:
            where = (f" The bars they produced are: {_bar_list(spacing_bars)}."
                     if spacing_bars else "")
            warnings.append(
                f"durations were read from the engraved notation for {glyphs + degraded} staff "
                f"system(s); {spacing} staff system(s) could not be read that way and use a "
                "rougher estimate from note spacing instead - treat those sections as low "
                f"confidence.{where}"
            )
        if degraded:
            where = (f" The bars they produced are: {_bar_list(degraded_bars)}."
                     if degraded_bars else "")
            warnings.append(
                f"{degraded} staff system(s) were read from the engraved notation but not "
                "everything on them could be read - a music-font glyph this decoder has not "
                "been calibrated for, a notehead with no stem this decoder could find, or a "
                "rest whose printed position did not say which value it was - so treat their "
                f"durations as medium confidence.{where}"
            )
        warnings.append(_TUPLET_WARNING)
        warnings.append(_TIE_WARNING)
        if spacing:
            confidence = (
                "mixed - decoded from the score's engraving where a standard-notation staff was "
                "paired with the tab staff; a low-confidence spacing estimate elsewhere"
            )
        elif degraded:
            confidence = (
                "medium - decoded from the score's engraving, but not all of it was read: some "
                "staves carry a music-font glyph outside the decoder's calibrated vocabulary, a "
                "notehead whose stem it could not find, or a rest whose printed position did not "
                "say which value it was"
            )
        else:
            confidence = (
                "high - decoded directly from the notehead/stem/flag/beam/dot glyphs in the score's "
                "own engraving"
            )

    if no_stem_notes:
        # Most such heads join a neighbouring stem in _stem_groups and take its
        # duration, so the sentence claims the quarter floor only for the rest.
        warnings.append(
            f"{no_stem_notes} notehead(s) across {no_stem_staves} staff system(s) were read with "
            "no stem this decoder could find. A note's flags and beams hang off its stem, so for "
            "those notes both the duration and which of a bar's voices they belong to rest on a "
            "guess rather than a reading: where such a head could not be attached to a "
            "neighbouring stem, it was emitted at the plain quarter, the LONGEST duration its "
            "notehead on its own allows"
        )

    if staves_stemless:
        warnings.append(
            f"{staves_stemless} notation staff system(s) decoded noteheads that must carry a "
            "stem but no stem was found anywhere on the staff - the stem/beam vector pass "
            "failed for them, so nothing on them was read from a stem, flag or beam. Their "
            "durations come from the notehead shapes alone: a whole or half note is still its "
            "own value, but no note carries the voice its stem would have said and any shorter "
            "note would have been floored to a quarter"
        )

    if dots_unassigned:
        if dots_unassigned_eliminated:
            reason = (
                f"{dots_unassigned_no_candidate} had no notehead or rest at the position an "
                f"engraver would have placed one next to; {dots_unassigned_eliminated} reached "
                "one, but it had already been given a dot at a different position and could "
                "not take a second"
            )
        else:
            reason = "none had a notehead or rest at the position an engraver would have placed one next to"
        warnings.append(
            f"{dots_unassigned} augmentation dot(s) across {dots_unassigned_staves} staff "
            f"system(s) could not be bound to a note - {reason}. Each was left unattached "
            "rather than bound to the nearest notehead anyway, so no note's duration was "
            "invented from it - but a note nearby may be missing a dot it should have"
        )

    if coincident_unsplit_pairs:
        warnings.append(
            f"{coincident_unsplit_pairs} coincident duplicate notehead pair(s) across "
            f"{coincident_unsplit_staves} staff system(s) - the same notehead glyph drawn "
            "twice at the identical position, which is how a unison shared by two voices is "
            "engraved - had only one candidate stem near them, so nothing here could tell the "
            "two copies apart: both stayed bound to that one stem rather than one going to "
            "each voice, and the other voice's note at that position may be missing"
        )

    if unison_digits_shared:
        warnings.append(
            f"{unison_digits_shared} note(s) were given the fret number printed for a "
            "coincident notehead at the same position rather than one printed for them - a "
            "unison shared between two voices is one plucked string, so the tablature names "
            "it once and the second voice's note has no number of its own. Only done inside "
            "a chord whose every other position the tablature did name, but the string and "
            "fret for those notes are inferred from the twin rather than read for them"
        )

    if overlong_rests_reduced:
        where = (f" The bars are: {_bar_list(sorted(overlong_rest_bars))}."
                 if overlong_rest_bars else "")
        warnings.append(
            f"{overlong_rests_reduced} rest(s) were read at a printed value longer than the whole "
            "bar they sit in - a length the meter cannot hold - and were shortened to the silence "
            "the bar had room for beside the other events in their voice. The rest was engraved, "
            "so it is kept; its duration is inferred from the time signature rather than read from "
            f"the glyph, and may not be what the score printed.{where}"
        )

    if whole_measure_rests_separated:
        where = (f" The bars are: {_bar_list(sorted(whole_measure_rest_bars))}."
                 if whole_measure_rest_bars else "")
        warnings.append(
            f"{whole_measure_rests_separated} whole-measure rest(s) shared a bar with a voice that "
            "already fills it, and were read as a separate voice silent for the whole bar rather "
            "than stacked onto the sounding one. The rest was engraved as a whole rest; that it "
            "belongs to a second voice the tablature drew no stems for is this decoder's reading of "
            f"the page.{where}"
        )

    # The cause of overflow depends on the source: a spacing-only read never
    # saw stems or voices, so its overflow is rounding, not merged voices.
    if bars and overfull:
        if not glyphs and not degraded:
            warnings.append(
                f"{overfull} of {bars} bar(s) hold more than their time signature allows. These "
                "durations were estimated from the horizontal spacing between note columns, not "
                "read from the score's engraving: the spacing between columns is normalised to "
                "the bar and each column is then rounded to a notatable duration on its own, so a "
                "bar's rounded durations can sum to more than it holds (five evenly spaced "
                "columns in 4/4 each round to a quarter and sum to five). The notes are present "
                "but their durations are a rough estimate, so playback timing will drift in those "
                "bars"
            )
        else:
            warnings.append(
                f"{overfull} of {bars} bar(s) hold more than their time signature allows. Music "
                "written in two voices (a melody over a separate bass line) is separated into "
                "concurrent voices where the stems say so, but a bar whose voices the stems do not "
                "separate is still flattened into one, and an undetected tuplet or a missed flag "
                "lands here too - the notes and their individual durations can still be right while "
                "the bar as a whole is not, so playback timing will drift in those bars"
            )
    if bars and short:
        warnings.append(
            f"{short} of {bars} bar(s) hold less than their time signature allows - a note whose "
            "duration was read short, or one dropped for want of a fret number, leaves the bar "
            "with less music in it than the meter says it holds. Where such a bar has more than "
            "one voice the missing part is filled with silence deduced from the meter, at the "
            "front of the voice if that is where it entered late, so the voices still play in time "
            "with each other - that silence is not counted here and is not written as a rest. "
            "Either way the emitted MusicXML falls short by the same amount, so any MusicXML tool "
            "will report those bars too"
        )
    if padded:
        warnings.append(
            f"{padded} of {bars} bar(s) contain silence that was deduced from the time signature "
            "rather than read from a rest printed in the score, "
            f"{_quarters_text(inferred_quarters)} quarter note(s) of it in total. The bars are: "
            f"{_bar_list(padded_bars)}. A voice with a note missing from it is filled out the same "
            "way a genuinely resting voice is, so that the voices of the bar still play in time "
            "with each other; the inferred silence is NOT counted towards those bars adding up, and "
            "is written into the MusicXML as <forward> rather than as a rest so no consumer "
            "mistakes it for one the engraver printed"
        )
    if conformance.anacrusis:
        warnings.append(
            f"{conformance.anacrusis} bar(s) were read as a pickup (anacrusis) and are NOT counted "
            f"against the time signature. The bars are: {_bar_list(conformance.anacrusis_bars)}. A "
            "pickup is a deliberately short measure that opens a piece - normal notation a musician "
            "reads as a lead-in, not a mistake. It is recognised only from the FIRST and LAST bars "
            "together: bar 1 falls short of the meter in every voice AND the final bar is a complete "
            "measure of the same meter (or is itself short by exactly the beats bar 1 is missing, the "
            "classical anacrusis pairing). A first bar that is short for any OTHER reason - one voice "
            "short while another fills the bar, or a final bar that does not complete it - is still "
            "counted as not adding up"
        )
    # Unread bars are kept out of the Rule 8 counts (their rests do add up in
    # the file) but join the confidence downgrade below.
    if unread_bars:
        warnings.append(
            f"{len(unread_bars)} of {bars} bar(s) hold nothing that was read from the score - no "
            "fret number and no rest glyph fell inside them - and are emitted as a whole bar of "
            f"rests so the bar numbering still matches the source. The bars are: "
            f"{_bar_list(unread_bars)}. Those bars add up to their time signature and so pass every "
            "arithmetic check, but nothing in them was read: they are not evidence that the score "
            "was transcribed, and a bar that is genuinely silent in the source cannot be told from "
            "one whose contents were missed"
        )
    # Defective bars union unread ones: a bar can be both, and a sum could put
    # the ratio over 1.
    unreliable = defective + len(set(unread_bars) - set(conformance.defective_bars))
    reason = f"{defective} of {bars} bar(s) do not add up to their time signature"
    if unread_bars:
        reason = (
            f"{unreliable} of {bars} bar(s) either do not add up to their time signature "
            f"({defective}) or hold nothing that was read from the score ({len(unread_bars)})"
        )
    if bars:
        # _relabel keeps the weaker of the provenance and arithmetic words.
        if unreliable / bars >= _RHYTHM_LOW_RATIO:
            confidence = _relabel(confidence, "low overall", reason)
        elif unreliable:
            confidence = _relabel(confidence, "medium", reason)

    # Surface the concrete per-staff reasons behind any downgrade, capped so
    # a long score can't turn the warning list into a wall of text.
    for prov in (PROV_SPACING, PROV_GLYPHS_DEGRADED):
        seen = details.get(prov) or []
        for detail in seen[:3]:
            warnings.append(f"rhythm source: {detail}")
        if len(seen) > 3:
            warnings.append(f"rhythm source: and {len(seen) - 3} further distinct reason(s)")
    return warnings, confidence
