"""Regenerate the engraved test fixtures in server/tests/fixtures/engraved (see its README).

Engraves with MuseScore ($MUSESCORE). --check compares only; --musicxml skips engraving;
--report prints what the extractor reads; --derived [NAME ...] needs no MuseScore."""
import argparse
import contextlib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

FIXTURE_DIR = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "engraved"

DIVISIONS = 4  # per quarter note: enough for the 16ths most fixtures stop at

TYPE_QUARTERS = {"whole": 4.0, "half": 2.0, "quarter": 1.0, "eighth": 0.5,
                 "16th": 0.25, "32nd": 0.125, "64th": 0.0625}

# Divisions for the fixture being written: four rounds a 32nd to zero, but raising
# it for all would change every committed file that --check compares.
_divisions = DIVISIONS


@contextlib.contextmanager
def divisions(per_quarter):
    """Write the fixture inside this block with finer divisions."""
    global _divisions
    was, _divisions = _divisions, per_quarter
    try:
        yield
    finally:
        _divisions = was


STANDARD_TUNING = [("E", 3), ("A", 3), ("D", 4), ("G", 4), ("B", 4), ("E", 5)]
DROP_D_TUNING = [("D", 3), ("A", 3), ("D", 4), ("G", 4), ("B", 4), ("E", 5)]
# DADGAD (D2 A2 D3 G3 A3 D4): differs from standard on three strings (#80).
DADGAD_TUNING = [("D", 3), ("A", 3), ("D", 4), ("G", 4), ("A", 4), ("D", 5)]
# Written an octave up: under an octave-change clef MuseScore reads the tuning as
# written pitch, so E3..E5 engraves standard E2..E4. Bar pitches are written too.


def _dotted_quarters(typ, dots):
    """`typ` with `dots` dots, in quarters: each dot adds half the previous one."""
    return TYPE_QUARTERS[typ] * (2 - 0.5 ** dots)


def rest(typ, dots=0, staff=1, voice=1):
    quarters = _dotted_quarters(typ, dots)
    return (f"<note><rest/><duration>{int(round(quarters * _divisions))}</duration>"
            f"<voice>{voice}</voice><type>{typ}</type>{'<dot/>' * dots}"
            f"<staff>{staff}</staff></note>")


def note(pitch, typ, dots=0, staff=1, voice=1, chord=False, tie=None,
         tuplet=None, head=None, notations=()):
    step, octave = pitch[0], pitch[1]
    # MusicXML pitch is absolute: an F in D major with no <alter> is F natural.
    alter = f"<alter>{pitch[2]}</alter>" if len(pitch) > 2 else ""
    quarters = _dotted_quarters(typ, dots)
    if tuplet:
        quarters = quarters * tuplet[1] / tuplet[0]
    out = ["<note>"]
    if chord:
        out.append("<chord/>")
    out.append(f"<pitch><step>{step}</step>{alter}<octave>{octave}</octave></pitch>")
    out.append(f"<duration>{int(round(quarters * _divisions))}</duration>")
    if tie:
        out.append(f'<tie type="{tie}"/>')
    out.append(f"<voice>{voice}</voice><type>{typ}</type>")
    out.append("<dot/>" * dots)
    if tuplet:
        out.append(f"<time-modification><actual-notes>{tuplet[0]}</actual-notes>"
                   f"<normal-notes>{tuplet[1]}</normal-notes></time-modification>")
    if head:
        out.append(f"<notehead>{head}</notehead>")
    out.append(f"<staff>{staff}</staff>")
    marks = list(notations)
    if tie:
        marks.append(f'<tied type="{tie}"/>')
    if marks:
        out.append("<notations>" + "".join(marks) + "</notations>")
    out.append("</note>")
    return "".join(out)


def backup(quarters):
    return f"<backup><duration>{int(round(quarters * _divisions))}</duration></backup>"


def mirror_to_tab(body):
    """The same notes again on the tab staff, which needs its own copy (voices 1-3 become 5-7)."""
    return (body.replace("<staff>1</staff>", "<staff>2</staff>")
                .replace("<voice>1</voice>", "<voice>5</voice>")
                .replace("<voice>2</voice>", "<voice>6</voice>")
                .replace("<voice>3</voice>", "<voice>7</voice>"))


def staff_details(tuning, number=2):
    lines = "".join(
        f'<staff-tuning line="{i + 1}"><tuning-step>{step}</tuning-step>'
        f"<tuning-octave>{octave}</tuning-octave></staff-tuning>"
        for i, (step, octave) in enumerate(tuning))
    return (f'<staff-details number="{number}"><staff-lines>{len(tuning)}</staff-lines>'
            f"{lines}</staff-details>")


def time_signature(time, printed=True):
    """A `<time>` element; `printed=False` declares the meter without engraving it."""
    show = "" if printed else ' print-object="no"'
    return (f"<time{show}><beats>{time[0]}</beats>"
            f"<beat-type>{time[1]}</beat-type></time>")


def attributes(fifths=0, time=(4, 4), staves=2, tuning=STANDARD_TUNING,
               octave_clef=True, tab=True, time_printed=True):
    out = [f"<attributes><divisions>{_divisions}</divisions>",
           f"<key><fifths>{fifths}</fifths></key>",
           time_signature(time, printed=time_printed)]
    if staves > 1:
        out.append(f"<staves>{staves}</staves>")
    number = ' number="1"' if staves > 1 else ""
    if tab and staves == 1:
        out.append(staff_details(tuning, number=1))
        out.append("<clef><sign>TAB</sign><line>5</line></clef>")
    else:
        change = "<clef-octave-change>-1</clef-octave-change>" if octave_clef else ""
        out.append(f"<clef{number}><sign>G</sign><line>2</line>{change}</clef>")
        if tab:
            out.append(staff_details(tuning))
            out.append('<clef number="2"><sign>TAB</sign><line>5</line></clef>')
    out.append("</attributes>")
    return "".join(out)


def scaling(millimeters):
    """A `<defaults><scaling>` block: `millimeters` (a string, kept byte-exact) is the
    staff height, since 40 tenths is a five-line staff."""
    return (f"  <defaults><scaling><millimeters>{millimeters}</millimeters>"
            "<tenths>40</tenths></scaling></defaults>\n")


def score(part_name, measures, program=25, defaults=""):
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE score-partwise PUBLIC "-//Recordare//DTD MusicXML 4.0 Partwise//EN"'
        ' "http://www.musicxml.org/dtds/partwise.dtd">\n'
        '<score-partwise version="4.0">\n'
        + defaults
        + "  <part-list>\n"
        f'    <score-part id="P1"><part-name>{part_name}</part-name>\n'
        '      <score-instrument id="P1-I1">'
        f"<instrument-name>{part_name}</instrument-name></score-instrument>\n"
        '      <midi-instrument id="P1-I1"><midi-channel>1</midi-channel>'
        f"<midi-program>{program}</midi-program></midi-instrument>\n"
        "    </score-part>\n"
        "  </part-list>\n"
        '  <part id="P1">\n'
        + "".join(f'    <measure number="{i + 1}">{m}</measure>\n'
                  for i, m in enumerate(measures))
        + "  </part>\n</score-partwise>\n")


# Every fixture is at least eight bars: MuseScore justifies a system only when
# more music follows, and a short unjustified staff can't be told from a beam.

def _bar(seq, quarters):
    """One measure of the same notes on the notation staff and the tab."""
    body = "".join(seq)
    return body + backup(quarters) + mirror_to_tab(body)


def fixture_notation_and_tab():
    """Notation over tab in D major: a dotted note, a chord, beamed 16ths, a whole note."""
    quarter, eighth, half, whole, s16 = "quarter", "eighth", "half", "whole", "16th"
    f_sharp4 = ("F", 4, 1)
    b1 = _bar([note(("E", 4), quarter), note(f_sharp4, eighth),
               note(("G", 4), eighth), note(("A", 4), half)], 4.0)
    b2 = _bar([note(("B", 4), half, dots=1), note(("A", 4), quarter)], 4.0)
    b3 = _bar([note(("G", 4), s16), note(f_sharp4, s16), note(("E", 4), s16),
               note(("D", 4), s16), note(("E", 4), half), note(f_sharp4, quarter)], 4.0)
    b4 = _bar([note(("D", 4), whole), note(("A", 4), whole, chord=True),
               note(("D", 5), whole, chord=True)], 4.0)
    measures = [attributes(fifths=2) + b1, b2, b3, b4]
    # A second page, so per-page totals must accumulate.
    measures += ['<print new-page="yes"/>' + b1, b2, b3, b4]
    return score("Guitar", measures)


def fixture_tab_only():
    """Tab with no notation staff: no rhythm to read, so the spacing fallback."""
    bar = "".join([note(("E", 4), "quarter", staff=1), note(("F", 4), "eighth", staff=1),
                   note(("G", 4), "eighth", staff=1), note(("A", 4), "half", staff=1)])
    # Twelve bars: tab alone fits six to a system, and eight would leave a
    # short unjustified last system.
    measures = [attributes(staves=1) + bar] + [bar] * 11
    return score("Guitar", measures)


def fixture_two_voices():
    """Quarters stems up over eighths stems down; each voice fills the bar alone."""
    upper = "".join(note(("E", 5), "quarter", voice=1) for _ in range(4))
    lower = "".join(note(("E", 4), "eighth", voice=2) for _ in range(8))
    body = upper + backup(4.0) + lower
    bar = body + backup(4.0) + mirror_to_tab(body)
    return score("Guitar", [attributes() + bar] + [bar] * 7)


def fixture_unison_voices():
    """`two_voices` in unison: one notehead drawn twice, each copy bound to its own stem."""
    upper = "".join(note(("E", 4), "quarter", voice=1) for _ in range(4))
    lower = "".join(note(("E", 4), "eighth", voice=2) for _ in range(8))
    body = upper + backup(4.0) + lower
    bar = body + backup(4.0) + mirror_to_tab(body)
    return score("Guitar", [attributes() + bar] + [bar] * 7)


def fixture_unison_in_chord():
    """`unison_voices` with the upper voice a chord on the unison: three noteheads but
    two digits per onset, so the shared digit must serve both voices."""
    upper = "".join(note(("A", 4), "quarter", voice=1)
                    + note(("E", 4), "quarter", voice=1, chord=True) for _ in range(4))
    lower = "".join(note(("E", 4), "eighth", voice=2) for _ in range(8))
    notation = upper + backup(4.0) + lower
    # Not mirror_to_tab: the lower voice's on-beat eighths are the chord's own digit.
    tab_upper = "".join(note(("A", 4), "quarter", voice=5, staff=2)
                        + note(("E", 4), "quarter", voice=5, staff=2, chord=True)
                        for _ in range(4))
    tab_lower = "".join(
        (rest("eighth", staff=2, voice=6) if i % 2 == 0
         else note(("E", 4), "eighth", voice=6, staff=2))
        for i in range(8))
    tab = tab_upper + backup(4.0) + tab_lower
    bar = notation + backup(4.0) + tab
    return score("Guitar", [attributes() + bar] + [bar] * 7)


def fixture_three_voices():
    """Melody (stems up), arpeggio (stems down) and a stemless whole-note bass, which
    reaches voice assignment as its own group rather than a stem direction."""
    melody = "".join(note(("E", 5), "quarter", voice=1) for _ in range(4))
    arpeggio = "".join(note(("E", 4), "eighth", voice=2) for _ in range(8))
    bass = note(("E", 3), "whole", voice=3)
    body = melody + backup(4.0) + arpeggio + backup(4.0) + bass
    bar = body + backup(4.0) + mirror_to_tab(body)
    return score("Guitar", [attributes() + bar] + [bar] * 7)


def fixture_tuplet_and_tie():
    """A triplet (undetected, so its bar reports overfull) and a tie across a barline,
    twice: the second tie falls at a system break and is matched at neither end."""
    trip = [note(("E", 4), "eighth", tuplet=(3, 2),
                 notations=('<tuplet type="start"/>',)),
            note(("F", 4), "eighth", tuplet=(3, 2)),
            note(("G", 4), "eighth", tuplet=(3, 2),
                 notations=('<tuplet type="stop"/>',))]
    b1 = _bar(trip + [note(("A", 4), "quarter"), note(("B", 4), "half")], 4.0)
    b2 = _bar([note(("E", 4), "half"), note(("G", 4), "half", tie="start")], 4.0)
    b3 = _bar([note(("G", 4), "half", tie="stop"), note(("A", 4), "half")], 4.0)
    b4 = _bar([note(("B", 4), "quarter")] * 4, 4.0)
    return score("Guitar", [attributes() + b1, b2, b3, b4, b1, b2, b3, b4])


def fixture_drop_d():
    """Drop D named on the page, with a metronome mark; both are read from text."""
    words = ('<direction placement="above"><direction-type>'
             "<words>Drop D</words></direction-type></direction>")
    metronome = ('<direction placement="above"><direction-type><metronome>'
                 "<beat-unit>quarter</beat-unit><per-minute>88</per-minute>"
                 "</metronome></direction-type><sound tempo=\"88\"/></direction>")
    bar = _bar([note(("D", 4), "quarter"), note(("E", 4), "quarter"),
                note(("F", 4), "quarter"), note(("G", 4), "quarter")], 4.0)
    first = attributes(tuning=DROP_D_TUNING) + metronome + words + bar
    return score("Guitar", [first] + [bar] * 7)


def fixture_dadgad():
    """DADGAD named on the page; open strings 6, 5, 4 and 2, so read as standard the
    6th and 2nd would sound a whole tone sharp."""
    words = ('<direction placement="above"><direction-type>'
             "<words>DADGAD</words></direction-type></direction>")
    bar = _bar([note(("D", 3), "quarter"), note(("A", 3), "quarter"),
                note(("D", 4), "quarter"), note(("A", 4), "quarter")], 4.0)
    first = attributes(tuning=DADGAD_TUNING) + words + bar
    return score("Guitar", [first] + [bar] * 7)


def fixture_defective_bars():
    """Bars over and under their meter, and one bar with a voice over beside a
    voice under."""
    over = _bar([note(("E", 4), "quarter")] * 5, 5.0)
    short = _bar([note(("E", 4), "quarter")] * 3, 3.0)
    upper = "".join(note(("E", 5), "quarter", voice=1) for _ in range(5))
    lower = "".join(note(("E", 4), "quarter", voice=2) for _ in range(3))
    both_body = upper + backup(5.0) + lower
    both = both_body + backup(5.0) + mirror_to_tab(both_body)
    exact = _bar([note(("E", 4), "quarter")] * 4, 4.0)
    measures = [over, short, both, exact]
    return score("Guitar", [attributes() + measures[0]] + measures[1:] + measures)


def barline(location, style=None, repeat=None, ending=None):
    """One `<barline>`, children in schema order (Rule 15); `ending` comes from `ending()`."""
    parts = [f'<barline location="{location}">']
    if style:
        parts.append(f"<bar-style>{style}</bar-style>")
    if ending:
        parts.append(ending)
    if repeat:
        parts.append(f'<repeat direction="{repeat}"/>')
    parts.append("</barline>")
    return "".join(parts)


def ending(number, type):
    return f'<ending number="{number}" type="{type}"/>'


def repeat_forward():
    """A forward repeat: left barline, heavy-light."""
    return barline("left", style="heavy-light", repeat="forward")


def repeat_backward():
    """A backward repeat: right barline, light-heavy."""
    return barline("right", style="light-heavy", repeat="backward")


def fixture_volta():
    """A repeat with "1." / "2." brackets, whose joined strokes can read as a 7th staff line."""
    bar = _bar([note(("E", 4), "quarter"), note(("F", 4), "quarter"),
                note(("G", 4), "quarter"), note(("A", 4), "quarter")], 4.0)
    first = ('<barline location="left"><ending number="1" type="start"/></barline>' + bar
             + '<barline location="right"><bar-style>light-heavy</bar-style>'
               '<ending number="1" type="stop"/><repeat direction="backward"/></barline>')
    second = ('<barline location="left"><ending number="2" type="start"/></barline>' + bar
              + '<barline location="right"><ending number="2" type="stop"/></barline>')
    return score("Guitar", [attributes() + bar, bar, bar, first, second, bar, bar, bar])


def fixture_repeat_structure():
    """What volta.pdf doesn't cover (Rule 15): a forward repeat, three endings (one two
    bars long, one open-hook), a light-light and a light-heavy final barline."""
    bar = _bar([note(("E", 4), "quarter"), note(("F", 4), "quarter"),
                note(("G", 4), "quarter"), note(("A", 4), "quarter")], 4.0)
    m1 = repeat_forward() + bar
    m3 = (barline("left", ending=ending(1, "start")) + bar
          + barline("right", style="light-heavy", repeat="backward",
                    ending=ending(1, "stop")))
    m4 = barline("left", ending=ending(2, "start")) + bar
    m5 = bar + barline("right", ending=ending(2, "discontinue"))
    m6 = bar + barline("right", style="light-light")
    m7 = (barline("left", ending=ending(3, "start")) + bar
          + barline("right", ending=ending(3, "stop")))
    m8 = bar + barline("right", style="light-heavy")
    return score("Guitar", [attributes() + m1, bar, m3, m4, m5, m6, m7, m8])


def fixture_adjacent_endings():
    """An open-hook ending with the next bracket starting at the same barline, whose
    opening hook isn't this one's close. First in the piece: MuseScore breaks after bar 5."""
    bar = _bar([note(("E", 4), "quarter"), note(("F", 4), "quarter"),
                note(("G", 4), "quarter"), note(("A", 4), "quarter")], 4.0)
    m1 = repeat_forward() + bar
    m3 = (barline("left", ending=ending(1, "start")) + bar
          + barline("right", ending=ending(1, "discontinue")))
    m4 = (barline("left", ending=ending(2, "start")) + bar
          + barline("right", style="light-heavy", repeat="backward",
                    ending=ending(2, "stop")))
    m6 = (barline("left", ending=ending(3, "start")) + bar
          + barline("right", ending=ending(3, "stop")))
    m8 = bar + barline("right", style="light-heavy")
    return score("Guitar", [attributes() + m1, bar, m3, m4, bar, m6, bar, m8])


def direction(words=None, symbol=None, sound=None):
    """One navigation `<direction>` (Rule 16): `symbol` "segno" or "coda", or printed
    `words`; `sound` holds playback attributes such as {"dacapo": "yes"}."""
    inner = f"<{symbol}/>" if symbol else f"<words>{words}</words>"
    attrs = "".join(f' {k}="{v}"' for k, v in sorted((sound or {}).items()))
    tail = f"<sound{attrs}/>" if attrs else ""
    return (f'<direction placement="above"><direction-type>{inner}'
            f"</direction-type>{tail}</direction>")


def fixture_navigation():
    """Segno, To Coda, D.S. al Coda, coda, Fine and D.C. al Fine (Rule 16), no repeats.
    Signs head bars 1 and 6; instructions end bars 2, 4 and 7, where MuseScore runs the
    text into the next bar. D.C. al Fine is a beat early: text past the page edge is cut."""
    seq = [note(("E", 4), "quarter"), note(("F", 4), "quarter"),
           note(("G", 4), "quarter"), note(("A", 4), "quarter")]
    bar = _bar(seq, 4.0)
    m1 = direction(symbol="segno", sound={"segno": "segno"}) + bar
    m2 = bar + direction(words="To Coda", sound={"tocoda": "coda"})
    m4 = bar + direction(words="D.S. al Coda", sound={"dalsegno": "segno"})
    m6 = direction(symbol="coda", sound={"coda": "coda"}) + bar
    m7 = bar + direction(words="Fine", sound={"fine": "yes"})
    # A beat inside the bar; not mirrored to the tab, which would engrave it twice.
    m8 = ("".join(seq[:3]) + direction(words="D.C. al Fine", sound={"dacapo": "yes"})
          + seq[3] + backup(4.0) + mirror_to_tab("".join(seq))
          + barline("right", style="light-heavy"))
    return score("Guitar", [attributes() + m1, m2, bar, m4, bar, m6, m7, m8])


def fixture_harmonics_dense():
    """Two diamond noteheads, unmapped in SMUFL_CODE_MAP and too few for the
    unknown-glyph ratio: they must be reported however few there are."""
    def system(harmonics):
        upper = [note(("E", 5), "eighth", voice=1) for _ in range(8)]
        for index in harmonics:
            upper[index] = note(("E", 5), "eighth", voice=1, head="diamond")
        lower = [note(("E", 4), "quarter", voice=2) for _ in range(4)]
        body = "".join(upper) + backup(4.0) + "".join(lower)
        return body + backup(4.0) + mirror_to_tab(body)

    plain = system(())
    # Two in the whole score, not per bar, so the ratio stays under its threshold.
    return score("Guitar", [attributes() + system((3, 6))] + [plain] * 7)


def fixture_tab_only_short_last_system():
    """Eight bars of tab, six then two: the unjustified short system is still read
    (tabextract.SHORT_STAFF_LEN_RATIO)."""
    bar = "".join([note(("E", 4), "quarter", staff=1), note(("F", 4), "eighth", staff=1),
                   note(("G", 4), "eighth", staff=1), note(("A", 4), "half", staff=1)])
    return score("Guitar", [attributes(staves=1) + bar] + [bar] * 7)


def fixture_notation_only():
    """Notation with no tab, on a plain treble clef: not extractable, since
    fingering numbers are not fret numbers."""
    bar = "".join([note(("E", 4), "quarter"), note(("F", 4), "eighth"),
                   note(("G", 4), "eighth"), note(("A", 4), "half")])
    measures = [attributes(staves=1, tab=False, octave_clef=False) + bar] + [bar] * 7
    return score("Flute", measures, program=74)


def fixture_rests_and_flags():
    """Every rest value and flag the SMuFL map calibrates; rests keep the notes flagged,
    not beamed."""
    b1 = _bar([rest("quarter"), note(("E", 4), "quarter"), note(("G", 4), "half")], 4.0)
    b2 = _bar([rest("eighth"), note(("E", 4), "eighth"),
               rest("16th"), note(("F", 4), "16th"),
               rest("16th"), note(("G", 4), "16th"),
               note(("A", 4), "half")], 4.0)
    b3 = _bar([rest("whole")], 4.0)
    b4 = _bar([rest("half"), note(("B", 4), "half")], 4.0)
    b5 = _bar(sum(([note(("E", 4), "32nd"), rest("32nd")] for _ in range(4)), [])
              + [note(("G", 4), "quarter"), note(("A", 4), "half")], 4.0)
    b6 = _bar([note(("E", 4), "quarter")] * 4, 4.0)
    return score("Guitar", [attributes() + b1, b2, b3, b4, b5, b6, b1, b2])


def fixture_thirty_second_beams():
    """32nds beamed (bars 1-3, 6-8) and flagged (bar 4); no 64ths, as the emitter stops
    at a 32nd. One bar per system: packed tighter, a beamed pair reads as a chord."""
    with divisions(16):
        system = '<print new-system="yes"/>'
        b1 = _bar([note(("E", 4), "eighth", dots=1), note(("F", 4), "32nd"),
                   note(("G", 4), "32nd"), note(("A", 4), "quarter"),
                   note(("B", 4), "half")], 4.0)
        b2 = _bar([note(("E", 4), "32nd"), note(("F", 4), "32nd"),
                   rest("16th"), rest("eighth"), note(("A", 4), "quarter"),
                   note(("B", 4), "half")], 4.0)
        b3 = _bar([note(("E", 4), "32nd"), note(("F", 4), "32nd"),
                   note(("G", 4), "32nd"), note(("A", 4), "32nd"),
                   rest("eighth"), rest("quarter"), note(("B", 4), "half")], 4.0)
        # A 32nd either side of a beat: no beam crosses it, so each is flagged.
        b4 = _bar([rest("eighth"), rest("16th"), rest("32nd"),
                   note(("E", 4), "32nd"), note(("F", 4), "32nd"),
                   rest("32nd"), rest("16th"), rest("eighth"),
                   note(("B", 4), "half")], 4.0)
        b5 = _bar([note(("E", 4), "quarter")] * 4, 4.0)
        bars = [b1, b2, b3, b4, b5, b1, b2, b3]
        return score("Guitar", [attributes() + bars[0]]
                     + [system + b for b in bars[1:]])


def fixture_multidigit_meter():
    """12/8: a two-digit numerator. Missing the '1' would read a plausible but
    wrong 2/8, which twelve eighths a bar would then show as overfull."""
    bar = _bar([note(("E", 4), "eighth"), note(("F", 4), "eighth"),
                note(("G", 4), "eighth"), note(("A", 4), "eighth"),
                note(("B", 4), "eighth"), note(("A", 4), "eighth"),
                note(("G", 4), "eighth"), note(("F", 4), "eighth"),
                note(("E", 4), "eighth"), note(("D", 4), "eighth"),
                note(("E", 4), "eighth"), note(("D", 4), "eighth")], 6.0)
    return score("Guitar", [attributes(time=(12, 8)) + bar] + [bar] * 7)


def fixture_four_sharps_in_three_four():
    """Four sharps before a 3/4 meter, putting its digits about 10.5 staff
    spaces from the staff's left edge; 3/4 so a missed meter can't pass as 4/4."""
    bar = _bar([note(("E", 4), "quarter"), note(("F", 4, 1), "eighth"),
                note(("G", 4, 1), "eighth"), note(("A", 4), "quarter")], 3.0)
    last = _bar([note(("E", 4), "half", dots=1)], 3.0)
    return score("Guitar", [attributes(fifths=4, time=(3, 4)) + bar]
                 + [bar] * 6 + [last])


def fixture_hidden_opening_meter():
    """An invisible opening 4/4, then a printed 3/4 later: reported as a change, not
    taken as the opening meter."""
    four = _bar([note(("E", 4), "quarter"), note(("F", 4), "quarter"),
                 note(("G", 4), "quarter"), note(("A", 4), "quarter")], 4.0)
    three = _bar([note(("E", 4), "quarter"), note(("F", 4), "quarter"),
                  note(("G", 4), "quarter")], 3.0)
    change = ('<print new-system="yes"/><attributes>'
              + time_signature((3, 4)) + "</attributes>")
    measures = ([attributes(time_printed=False) + four] + [four] * 3
                + [change + three] + [three] * 3)
    return score("Guitar", measures)


def fixture_hidden_opening_meter_matches_the_default():
    """An invisible opening 4/4, then a printed 4/4: neither the unread-meter nor the
    meter-change warning fires."""
    four = _bar([note(("E", 4), "quarter"), note(("F", 4), "quarter"),
                 note(("G", 4), "quarter"), note(("A", 4), "quarter")], 4.0)
    change = ('<print new-system="yes"/><attributes>'
              + time_signature((4, 4)) + "</attributes>")
    measures = ([attributes(time_printed=False) + four] + [four] * 3
                + [change + four] + [four] * 3)
    return score("Guitar", measures)


def fixture_mid_system_meter_change():
    """A meter change part-way along a system: bars before it keep the old
    meter. The explicit system break keeps 4/4 and 2/4 on the first system."""
    four = _bar([note(("E", 4), "quarter"), note(("F", 4), "quarter"),
                 note(("G", 4), "quarter"), note(("A", 4), "quarter")], 4.0)
    two = _bar([note(("B", 4), "quarter"), note(("A", 4), "quarter")], 2.0)
    to_two = "<attributes>" + time_signature((2, 4)) + "</attributes>"
    back = ('<print new-system="yes"/><attributes>'
            + time_signature((4, 4)) + "</attributes>")
    measures = [attributes() + four, four, to_two + two, two,
                back + four, four, four, four]
    return score("Guitar", measures)


def fixture_mid_system_key_and_meter_change():
    """A change to four sharps and 3/4 at one barline mid-system: the sharps
    push the meter's digits right of the barline, as at a staff's start."""
    four = _bar([note(("E", 4), "quarter"), note(("F", 4), "quarter"),
                 note(("G", 4), "quarter"), note(("A", 4), "quarter")], 4.0)
    three = _bar([note(("F", 4, 1), "quarter"), note(("G", 4, 1), "quarter"),
                  note(("A", 4), "quarter")], 3.0)
    to_three_sharps = ("<attributes><key><fifths>4</fifths></key>"
                        + time_signature((3, 4)) + "</attributes>")
    measures = [attributes() + four, four, to_three_sharps + three,
                three, three, three, three, three]
    return score("Guitar", measures)


def fixture_stacked_dotted_chord():
    """A dotted-half chord E4 G4 A4: the second pushes G4's head off its dot's column,
    and A4 must not take that dot as a second one."""
    bar = _bar([note(("E", 4), "half", dots=1),
                note(("G", 4), "half", dots=1, chord=True),
                note(("A", 4), "half", dots=1, chord=True),
                note(("E", 4), "quarter")], 4.0)
    return score("Guitar", [attributes() + bar] + [bar] * 7)


def fixture_double_dotted_note():
    """A double-dotted half alternating with single-dotted ones; the second dot is
    beyond the notehead's reach, so it is read as following the first."""
    two = _bar([note(("G", 4), "half", dots=2),
                note(("E", 4), "eighth")], 4.0)
    one = _bar([note(("G", 4), "half", dots=1),
                note(("E", 4), "quarter")], 4.0)
    return score("Guitar", [attributes() + two, one] + [two, one] * 3)


def fixture_seconds_interval_dots():
    """Dotted seconds stem up and stem down: one head moves off the column while both
    dots stay in it."""
    low = _bar([note(("G", 3), "half", dots=1),
                note(("A", 3), "half", dots=1, chord=True),
                note(("E", 4), "quarter")], 4.0)
    high = _bar([note(("F", 5), "half", dots=1),
                 note(("G", 5), "half", dots=1, chord=True),
                 note(("E", 4), "quarter")], 4.0)
    return score("Guitar", [attributes() + low, high] + [low, high] * 3)


def fixture_double_dotted_in_chord():
    """A double-dotted half on a line under quarters a second above: its dots sit level
    with the upper noteheads but belong to the half."""
    bar = _bar([note(("G", 4), "quarter", voice=1),
                note(("G", 4), "quarter", voice=1),
                note(("G", 4), "quarter", voice=1),
                note(("G", 4), "quarter", voice=1),
                backup(4.0),
                note(("F", 4), "half", dots=2, voice=2),
                note(("F", 4), "eighth", voice=2)], 4.0)
    return score("Guitar", [attributes() + bar] + [bar] * 7)


# One score at four staff sizes (#86), where a small gap must not merge the staves.
# 32 bars, so even 1.8mm fills a system (#152); strings keep the MusicXML byte-exact.
STAFF_SIZE_BARS = 32
STAFF_SIZE_MM = ("7.0", "4.0", "2.5", "1.8")


def _staff_size_fixture(millimeters):
    bar = _bar([note(("E", 4), "quarter"), note(("F", 4), "quarter"),
                note(("G", 4), "quarter"), note(("A", 4), "quarter")], 4.0)
    measures = [attributes() + bar] + [bar] * (STAFF_SIZE_BARS - 1)
    return score("Guitar", measures, defaults=scaling(millimeters))


FIXTURES = {
    "notation_and_tab": fixture_notation_and_tab,
    "stacked_dotted_chord": fixture_stacked_dotted_chord,
    "double_dotted_note": fixture_double_dotted_note,
    "seconds_interval_dots": fixture_seconds_interval_dots,
    "double_dotted_in_chord": fixture_double_dotted_in_chord,
    "four_sharps_in_three_four": fixture_four_sharps_in_three_four,
    "hidden_opening_meter": fixture_hidden_opening_meter,
    "hidden_opening_meter_matches_the_default": fixture_hidden_opening_meter_matches_the_default,
    "mid_system_meter_change": fixture_mid_system_meter_change,
    "mid_system_key_and_meter_change": fixture_mid_system_key_and_meter_change,
    "multidigit_meter": fixture_multidigit_meter,
    "rests_and_flags": fixture_rests_and_flags,
    "thirty_second_beams": fixture_thirty_second_beams,
    "tab_only": fixture_tab_only,
    "tab_only_short_last_system": fixture_tab_only_short_last_system,
    "two_voices": fixture_two_voices,
    "unison_voices": fixture_unison_voices,
    "unison_in_chord": fixture_unison_in_chord,
    "three_voices": fixture_three_voices,
    "tuplet_and_tie": fixture_tuplet_and_tie,
    "drop_d": fixture_drop_d,
    "dadgad": fixture_dadgad,
    "defective_bars": fixture_defective_bars,
    "volta": fixture_volta,
    "repeat_structure": fixture_repeat_structure,
    "adjacent_endings": fixture_adjacent_endings,
    "navigation": fixture_navigation,
    "harmonics_dense": fixture_harmonics_dense,
    "notation_only": fixture_notation_only,
    # Staff heights of #86; the underscore stands for the decimal point.
    "staff_size_7_0mm": lambda: _staff_size_fixture("7.0"),
    "staff_size_4_0mm": lambda: _staff_size_fixture("4.0"),
    "staff_size_2_5mm": lambda: _staff_size_fixture("2.5"),
    "staff_size_1_8mm": lambda: _staff_size_fixture("1.8"),
}

# Rasterised, standing in for a scan, which extraction must refuse.
RASTER_FROM = "notation_and_tab"
RASTER_NAME = "raster_scan"
RASTER_DPI = 96

# Synthesised: an unembedded text font drawing A-H whose ToUnicode CMap claims
# SMuFL codepoints. Extraction must refuse it.
FAKE_FONT_NAME = "fake_music_font"
FAKE_FONT_CODES = (0xE0A4, 0xE0A3, 0xE052, 0xE084, 0xE0A4, 0xE0A4, 0xE0A4, 0xE1E7)
FAKE_FONT_LETTERS = "ABCDEFGH"

# Derived: harmonics as single guillemets round the fret (U+2039/U+203A, Rule 19), drawn
# onto an engraved page because MuseScore can't engrave them.
HARMONIC_BRACKETS_FROM = "notation_and_tab"
HARMONIC_BRACKETS_NAME = "harmonic_brackets"
HARMONIC_BRACKETS_CHARS = ("‹", "›")
HARMONIC_BRACKETS_SIZE_RATIO = 1.64
HARMONIC_BRACKETS_GAP_LEFT = 0.06     # tab-staff line spacings
HARMONIC_BRACKETS_GAP_RIGHT = 0.12
# Rise of the mark's centre over the digit's, same unit: they don't share a baseline.
HARMONIC_BRACKETS_RISE = 0.31
# (page index, digit index in reading order: left to right, then down a column).
HARMONIC_BRACKETS_AT = ((0, 0), (0, 5), (0, 13), (1, 0))

# The same page with five frets rewritten and bracketed, so the frets set each label
# (Rule 19): naturals 12, 7, 5 (in a chord); artificials 17, 14 (after a plain 2).
HARMONIC_KINDS_NAME = "harmonic_kinds"
HARMONIC_KINDS_AT = ((0, 0, "12"), (0, 5, "7"), (0, 13, "5"), (1, 0, "17"),
                     (1, 11, "14"))
# Base 14 Helvetica stands in for the engraver's own sans digits.
HARMONIC_KINDS_FONT = "helv"

# Derived: the 12/8's '2' remapped to a codepoint SMUFL_CODE_MAP lacks (#129), so the
# meter is refused, not read as 1/8. If that codepoint is ever mapped, pick another.
UNMAPPED_DIGIT_FROM = "multidigit_meter"
UNMAPPED_DIGIT_NAME = "unmapped_meter_digit"
UNMAPPED_DIGIT_FONT = "Leland"
UNMAPPED_DIGIT_REPLACES = 0xE082   # digit2
UNMAPPED_DIGIT_CODE = 0xE09E

# Which tool made each committed PDF, asserted by a test: another engraver
# version moves the coordinates the tests measure.
ENGRAVER_CREATOR = "MuseScore Studio Version: 4.6.3"
SYNTHESISED_CREATOR = "fermata engrave_fixtures.py"
SYNTHESISED = (RASTER_NAME, FAKE_FONT_NAME, UNMAPPED_DIGIT_NAME,
               HARMONIC_BRACKETS_NAME, HARMONIC_KINDS_NAME)


MUSESCORE_CANDIDATES = (
    r"C:\Program Files\MuseScore 4\bin\MuseScore4.exe",
    "/usr/bin/mscore",
    "/usr/bin/musescore",
    "/Applications/MuseScore 4.app/Contents/MacOS/mscore",
)


def find_musescore():
    named = os.environ.get("MUSESCORE")
    if named:
        return named if Path(named).is_file() else None
    for name in ("mscore", "musescore", "MuseScore4"):
        found = shutil.which(name)
        if found:
            return found
    for path in MUSESCORE_CANDIDATES:
        if Path(path).is_file():
            return path
    return None


def write_musicxml(check_only=False):
    FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
    drifted = []
    for name, build in sorted(FIXTURES.items()):
        path = FIXTURE_DIR / f"{name}.musicxml"
        wanted = build()
        if check_only:
            have = path.read_text(encoding="utf-8") if path.is_file() else None
            if have != wanted:
                drifted.append(name)
            continue
        path.write_text(wanted, encoding="utf-8")
        print(f"  wrote {path.name} ({len(wanted)} bytes)")
    return drifted


# Also given a committed transcription for the browser tests, which can't run Python;
# the engraving source isn't conforming and crashes alphaTab (#165).
TRANSCRIPTION_FIXTURES = ("navigation", HARMONIC_KINDS_NAME)

# musicxml.build writes today's date; pinned so regenerating doesn't drift.
_TRANSCRIPTION_ENCODING_DATE = "2026-08-29"

_ENCODING_DATE_RE = re.compile(r"<encoding-date>[^<]*</encoding-date>")


def write_transcriptions(check_only=False):
    """Regenerate each `<name>.transcription.musicxml` from its PDF; run after engrave()."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from fermata import tabextract

    drifted = []
    for name in TRANSCRIPTION_FIXTURES:
        pdf = FIXTURE_DIR / f"{name}.pdf"
        if not pdf.is_file():
            raise SystemExit(f"{pdf} is missing - engrave the fixtures first")
        result = tabextract.extract(pdf)
        if not result.extractable:
            raise SystemExit(f"{name}.pdf did not extract: {result.reason}")
        wanted = _ENCODING_DATE_RE.sub(
            f"<encoding-date>{_TRANSCRIPTION_ENCODING_DATE}</encoding-date>", result.musicxml)
        path = FIXTURE_DIR / f"{name}.transcription.musicxml"
        if check_only:
            have = path.read_text(encoding="utf-8") if path.is_file() else None
            if have != wanted:
                drifted.append(f"{name}.transcription.musicxml")
            continue
        path.write_text(wanted, encoding="utf-8")
        print(f"  wrote {path.name} ({len(wanted)} bytes)")
    return drifted


def engrave(musescore):
    for name in sorted(FIXTURES):
        src = FIXTURE_DIR / f"{name}.musicxml"
        pdf = FIXTURE_DIR / f"{name}.pdf"
        subprocess.run([musescore, "-o", str(pdf), str(src)], check=True,
                       capture_output=True, timeout=300)
        if not pdf.is_file() or pdf.stat().st_size == 0:
            raise SystemExit(f"{musescore} produced no PDF for {name}")
        print(f"  engraved {pdf.name} ({pdf.stat().st_size} bytes)")


def synthesise_fake_music_font():
    """Draw a plausible-looking staff whose only music credential is a lie."""
    import pymupdf as fitz

    doc = fitz.open()
    page = doc.new_page(width=612, height=792)
    xs = (90, 140, 215, 265, 340, 390, 465, 515)
    for i in range(5):
        page.draw_line((60, 120 + i * 5.125), (560, 120 + i * 5.125), width=0.5)
    for i in range(6):
        page.draw_line((60, 180 + i * 7.4), (560, 180 + i * 7.4), width=0.5)
    for x in (60, 185, 310, 435, 560):
        page.draw_line((x, 120), (x, 120 + 4 * 5.125), width=0.6)
        page.draw_line((x, 180), (x, 180 + 5 * 7.4), width=0.6)
    for i, x in enumerate(xs):
        page.insert_text((x, 180 + (i % 6) * 7.4 + 2.5), str(i % 5), fontsize=7, fontname="helv")
    for letter, x in zip(FAKE_FONT_LETTERS, xs):
        page.insert_text((x, 130), letter, fontsize=18, fontname="tiro")
    raw = FIXTURE_DIR / f"{FAKE_FONT_NAME}.raw.pdf"
    doc.save(raw)
    doc.close()

    doc = fitz.open(raw)
    entries = "\n".join(f"<{ord(l):04X}> <{c:04X}>"
                        for l, c in zip(FAKE_FONT_LETTERS, FAKE_FONT_CODES))
    cmap = (
        "/CIDInit /ProcSet findresource begin\n12 dict begin\nbegincmap\n"
        "/CMapName /Fake-UCS def\n/CMapType 2 def\n"
        "1 begincodespacerange\n<0000> <00FF>\nendcodespacerange\n"
        f"{len(FAKE_FONT_CODES)} beginbfchar\n{entries}\nendbfchar\nendcmap\nend\nend\n"
    ).encode()
    cm_xref = doc.get_new_xref()
    doc.update_object(cm_xref, f"<</Length {len(cmap)}>>")
    doc.update_stream(cm_xref, cmap)

    patched = 0
    for xref in range(1, doc.xref_length()):
        obj = doc.xref_object(xref, compressed=True)
        if "/Type/Font" in obj.replace(" ", "") and "Times" in obj:
            doc.update_object(xref, obj.rstrip()[:-2] + f"/ToUnicode {cm_xref} 0 R>>")
            patched += 1
    if patched != 1:
        raise SystemExit(f"expected one text font to patch, found {patched}")
    path = FIXTURE_DIR / f"{FAKE_FONT_NAME}.pdf"
    doc.set_metadata({"creator": SYNTHESISED_CREATOR,
                      "title": "a text font claiming its letters are music symbols"})
    doc.save(path)
    doc.close()
    raw.unlink(missing_ok=True)
    print(f"  synthesised {path.name} ({path.stat().st_size} bytes)")


def unmap_a_meter_digit():
    """Re-cut one fixture so a meter digit is unmapped (see UNMAPPED_DIGIT_FROM)."""
    import re

    import pymupdf as fitz

    src = FIXTURE_DIR / f"{UNMAPPED_DIGIT_FROM}.pdf"
    doc = fitz.open(src)
    patched = 0
    for xref in range(1, doc.xref_length()):
        obj = doc.xref_object(xref, compressed=True)
        if f"/BaseFont/{UNMAPPED_DIGIT_FONT}" not in obj.replace(" ", ""):
            continue
        found = re.search(r"/ToUnicode (\d+) 0 R", obj)
        if not found:
            continue
        cmap_xref = int(found.group(1))
        text = doc.xref_stream(cmap_xref).decode("latin-1")
        rewritten = text.replace(f"<{UNMAPPED_DIGIT_REPLACES:04X}>",
                                 f"<{UNMAPPED_DIGIT_CODE:04X}>")
        if rewritten == text:
            continue
        raw = rewritten.encode("latin-1")
        doc.update_object(cmap_xref, f"<</Length {len(raw)}>>")
        doc.update_stream(cmap_xref, raw)
        patched += 1
    if patched != 1:
        raise SystemExit(
            f"expected one {UNMAPPED_DIGIT_FONT} ToUnicode CMap carrying "
            f"U+{UNMAPPED_DIGIT_REPLACES:04X}, patched {patched}")
    path = FIXTURE_DIR / f"{UNMAPPED_DIGIT_NAME}.pdf"
    doc.set_metadata({
        "creator": SYNTHESISED_CREATOR,
        "title": (f"{UNMAPPED_DIGIT_FROM} with one meter digit remapped to the "
                  f"uncalibrated U+{UNMAPPED_DIGIT_CODE:04X}"),
    })
    doc.save(path)
    doc.close()
    print(f"  re-cut {path.name} ({path.stat().st_size} bytes)")


def _ordered_fret_numbers(page):
    """Every fret number on `page` as (tab staff, token), in HARMONIC_BRACKETS_AT's order."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from fermata import tabextract

    staves, _anomalies = tabextract.staves._detect_staves(page)
    tabs = [s for s in staves if s.kind == "tab"]
    tokens = tabextract.frets._extract_digit_tokens(page)
    by_staff, _unmatched = tabextract.frets._assign_tokens_to_tab_staves(tokens, tabs)
    ordered = []
    for index in sorted(by_staff):
        # By x, then y: a chord's members share a column.
        for token in sorted(by_staff[index], key=lambda t: (t.bbox[0], t.bbox[1])):
            ordered.append((tabs[index], token))
    return ordered


def _pick_fret_numbers(doc, at, source):
    """{page index: [(staff, token), ...]} for the (page, digit index) pairs in `at`."""
    wanted = {}
    for page_index, digit_index in at:
        ordered = _ordered_fret_numbers(doc[page_index])
        if digit_index >= len(ordered):
            raise SystemExit(
                f"{source} page {page_index + 1} has only {len(ordered)} fret "
                f"numbers; asked for #{digit_index}")
        wanted.setdefault(page_index, []).append(ordered[digit_index])
    return wanted


def _draw_brackets(doc, wanted):
    """Wrap each (staff, token) in `wanted` in guillemets; returns how many were drawn."""
    import pymupdf as fitz

    opening, closing = HARMONIC_BRACKETS_CHARS
    # A TextWriter: insert_text encodes Latin-1, and a base-14 Times then
    # draws a middle dot for a guillemet.
    font = fitz.Font("tiro")
    drawn = 0
    for page_index, picked in sorted(wanted.items()):
        page = doc[page_index]
        # The engraved content stream ends with a scaling transform in force;
        # wrapping it in q/Q puts appended text back in page coordinates.
        page.wrap_contents()
        writer = fitz.TextWriter(page.rect)
        for staff, token in picked:
            x0, _y0, x1, _y1 = token.bbox
            size = (token.size or 9.0) * HARMONIC_BRACKETS_SIZE_RATIO
            # Text is placed by baseline; the box centre sits
            # size*(ascender + descender)/2 above it (descender is negative).
            centre = token.yc - staff.spacing * HARMONIC_BRACKETS_RISE
            baseline = centre + size * (font.ascender + font.descender) / 2
            # Gaps are to the marks' inner edges, so the opening mark's width
            # comes off its insertion point (its left edge).
            left = (x0 - staff.spacing * HARMONIC_BRACKETS_GAP_LEFT
                    - font.text_length(opening, fontsize=size))
            right = x1 + staff.spacing * HARMONIC_BRACKETS_GAP_RIGHT
            writer.append((left, baseline), opening, font=font, fontsize=size)
            writer.append((right, baseline), closing, font=font, fontsize=size)
            drawn += 1
        writer.write_text(page)
    return drawn


def bracket_some_fret_numbers():
    """Re-cut one fixture with some fret numbers in guillemets (HARMONIC_BRACKETS_FROM)."""
    import pymupdf as fitz

    doc = fitz.open(FIXTURE_DIR / f"{HARMONIC_BRACKETS_FROM}.pdf")
    wanted = _pick_fret_numbers(doc, HARMONIC_BRACKETS_AT, HARMONIC_BRACKETS_FROM)
    drawn = _draw_brackets(doc, wanted)
    if drawn != len(HARMONIC_BRACKETS_AT):
        raise SystemExit(
            f"expected to bracket {len(HARMONIC_BRACKETS_AT)} fret numbers, drew {drawn}")
    path = FIXTURE_DIR / f"{HARMONIC_BRACKETS_NAME}.pdf"
    doc.set_metadata({
        "creator": SYNTHESISED_CREATOR,
        "title": (f"{HARMONIC_BRACKETS_FROM} with {drawn} fret numbers wrapped in "
                  "the guillemets that mark a harmonic"),
    })
    doc.save(path)
    doc.close()
    print(f"  re-cut {path.name} ({path.stat().st_size} bytes)")


def rewrite_and_bracket_fret_numbers():
    """Re-cut one fixture with frets rewritten and bracketed (HARMONIC_KINDS_AT)."""
    import pymupdf as fitz

    doc = fitz.open(FIXTURE_DIR / f"{HARMONIC_BRACKETS_FROM}.pdf")
    at = [(page_index, digit_index) for page_index, digit_index, _text in HARMONIC_KINDS_AT]
    picked = _pick_fret_numbers(doc, at, HARMONIC_BRACKETS_FROM)
    texts = {}
    for page_index, _digit_index, text in HARMONIC_KINDS_AT:
        texts.setdefault(page_index, []).append(text)
    font = fitz.Font(HARMONIC_KINDS_FONT)
    centres = {}
    for page_index, chosen in sorted(picked.items()):
        page = doc[page_index]
        for _staff, token in chosen:
            # Only the middle of the old digit: a chord neighbour's box overlaps it.
            x0, _y0, x1, _y1 = token.bbox
            inset = (x1 - x0) * 0.3
            page.add_redact_annot(
                fitz.Rect(x0 + inset, token.yc - 1, x1 - inset, token.yc + 1), fill=False)
        page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE,
                              graphics=fitz.PDF_REDACT_LINE_ART_NONE)
        page.wrap_contents()
        writer = fitz.TextWriter(page.rect)
        for (_staff, token), text in zip(chosen, texts[page_index]):
            size = token.size or 9.0
            xc = (token.bbox[0] + token.bbox[2]) / 2
            baseline = token.yc + size * (font.ascender + font.descender) / 2
            left = xc - font.text_length(text, fontsize=size) / 2
            writer.append((left, baseline), text, font=font, fontsize=size)
            centres.setdefault(page_index, []).append((text, xc, token.yc))
        writer.write_text(page)
    # Find the new numbers by position, not reading order, which a wider
    # number can shift inside a chord.
    doc = fitz.open("pdf", doc.tobytes())
    wanted = {}
    for page_index, drawn_here in sorted(centres.items()):
        ordered = _ordered_fret_numbers(doc[page_index])
        for text, xc, yc in drawn_here:
            found = [(staff, token) for staff, token in ordered
                     if token.text == text
                     and abs((token.bbox[0] + token.bbox[2]) / 2 - xc) < 1.0
                     and abs(token.yc - yc) < 1.5]
            if len(found) != 1:
                raise SystemExit(f"the rewritten {text} on page {page_index + 1} "
                                 f"reads back {len(found)} times, not once")
            wanted.setdefault(page_index, []).append(found[0])
    drawn = _draw_brackets(doc, wanted)
    if drawn != len(HARMONIC_KINDS_AT):
        raise SystemExit(
            f"expected to bracket {len(HARMONIC_KINDS_AT)} fret numbers, drew {drawn}")
    path = FIXTURE_DIR / f"{HARMONIC_KINDS_NAME}.pdf"
    doc.set_metadata({
        "creator": SYNTHESISED_CREATOR,
        "title": (f"{HARMONIC_BRACKETS_FROM} with {drawn} fret numbers rewritten as "
                  "harmonic touch frets and bracketed"),
    })
    doc.save(path, garbage=3, deflate=True)
    doc.close()
    print(f"  re-cut {path.name} ({path.stat().st_size} bytes)")


def rasterise():
    """Flatten one engraved fixture to a page-sized image in a PDF wrapper."""
    import pymupdf as fitz

    src = fitz.open(FIXTURE_DIR / f"{RASTER_FROM}.pdf")
    out = fitz.open()
    for page in src:
        pix = page.get_pixmap(dpi=RASTER_DPI)
        new = out.new_page(width=page.rect.width, height=page.rect.height)
        new.insert_image(new.rect, pixmap=pix)
    path = FIXTURE_DIR / f"{RASTER_NAME}.pdf"
    out.set_metadata({"creator": SYNTHESISED_CREATOR,
                      "title": f"{RASTER_FROM} rasterised at {RASTER_DPI} dpi"})
    out.save(path, deflate=True)
    print(f"  rasterised {path.name} ({path.stat().st_size} bytes)")


def report():
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from fermata import tabextract

    for name in sorted(list(FIXTURES) + [RASTER_NAME]):
        pdf = FIXTURE_DIR / f"{name}.pdf"
        if not pdf.is_file():
            print(f"{name}: MISSING")
            continue
        r = tabextract.extract(pdf)
        print(f"\n{name}: extractable={r.extractable} reason={r.reason}")
        if not r.extractable:
            continue
        print(f"  pages={r.pages_processed} staves tab/std={r.tab_staff_count}/"
              f"{r.standard_staff_count} bars={r.bars} notes={r.notes} beats={r.beats}")
        print(f"  ts={r.time_signature} ({r.time_signature_source}) "
              f"key={r.key_fifths} ({r.key_signature_source}) tempo={r.tempo} "
              f"tuning={r.tuning_label}")
        print(f"  rhythm={r.rhythm_provenance} bars over/short/defective/measured="
              f"{r.bars_overfull}/{r.bars_short}/{r.bars_defective}/{r.bars_measured}")
        for w in r.warnings:
            print(f"    ! {w}")


def synthesise(names=()):
    """Rebuild the derived fixtures (all, or those named), then the transcriptions,
    since one is of a derived page."""
    builders = {
        RASTER_NAME: rasterise,
        FAKE_FONT_NAME: synthesise_fake_music_font,
        UNMAPPED_DIGIT_NAME: unmap_a_meter_digit,
        HARMONIC_BRACKETS_NAME: bracket_some_fret_numbers,
        HARMONIC_KINDS_NAME: rewrite_and_bracket_fret_numbers,
    }
    unknown = set(names) - set(builders)
    if unknown:
        raise SystemExit(f"not a derived fixture: {', '.join(sorted(unknown))}")
    for name, build in builders.items():
        if not names or name in names:
            build()
    print("transcriptions:")
    write_transcriptions()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--musicxml", action="store_true")
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--derived", nargs="*", metavar="NAME")
    args = ap.parse_args()

    if args.check:
        drifted = write_musicxml(check_only=True)
        drifted += write_transcriptions(check_only=True)
        if drifted:
            raise SystemExit(
                "these fixtures' committed MusicXML no longer matches this script: "
                + ", ".join(drifted))
        print("every committed fixture MusicXML matches this script")
        return

    if args.derived is not None:
        synthesise(args.derived)
        return

    print("MusicXML:")
    write_musicxml()
    if args.musicxml:
        return

    musescore = find_musescore()
    if musescore is None:
        raise SystemExit(
            "no MuseScore found - set $MUSESCORE to its executable. The committed "
            "PDFs are unchanged; only the MusicXML was rewritten.")
    print(f"engraving with {musescore}:")
    engrave(musescore)
    synthesise()
    if args.report:
        report()


if __name__ == "__main__":
    main()
