# How scores are rendered

Fermata renders interactive notation and tablature with
[alphaTab](https://alphatab.net) 1.9. Everything the renderer is told lives in
one directory, [`web/src/lib/render/`](../web/src/lib/render/), and components
reach it through one facade,
[`web/src/lib/score-render.js`](../web/src/lib/score-render.js). No component
imports the renderer or names one of its types; only `render/` imports alphaTab.

| Module | What it decides |
| --- | --- |
| `profiles.js` | which staves a score can be drawn with, and the tab staves withheld |
| `layout-theme.js` | the layout for a width and preset; colours and fonts |
| `pitch-playback.js` | one pitch or chord with no score in play |
| `score-metronome.js` | the metronome's pre-fill from a score |
| `navigation.js` | D.C., D.S., To Coda and Fine given the page's reading |
| `mxl.js` | the MusicXML document inside a file's bytes, `.mxl` included |
| `transport.js` | cursor stepping, seeking, stop, the loop |
| `editor-seam.js` | the note editor's view of the render |
| `bar-boxes.js` | where each bar is drawn, for marks laid over the staff |
| `artificial-harmonics.js` | an artificial harmonic's drawn fret, in angle brackets |
| `sound.js` | fetching the sound a renderer plays with, on the first play |
| `view.js` | `createScoreView`, which wires the above to one renderer |
| `excerpt.js` | a few bars drawn on their own, for the proof desk |
| `config.js` | what every renderer instance is constructed with |

The theme names and their CSS tokens are plain data in
`web/src/lib/score-themes.js`, outside the seam, so the settings store can name
a theme without loading the renderer.

That directory is the sole seam, which means things that are not about the
renderer have to be turned out of it when they are found there. The metronome
was one: see "The metronome is not alphaTab's" below for where it went and what
it left behind.

### Loaded only where it is drawn

alphaTab is about 300 kB of gzipped JavaScript, and pdf.js another 130 kB. Every
screen is loaded on demand (`web/src/lib/screens.js`), so the library page
fetches neither. The score viewer fetches each of its parts the first time it
is shown (`web/src/lib/viewer-parts.js`): the staff brings alphaTab and the
PDF reader brings pdf.js, so Read carries no renderer and Play no PDF reader
until they are used. The sound is fetched later still, on the first press of
play (`render/sound.js`), since it is the biggest download a score has; once a
page has fetched it, later views load it straight away. The ear trainer, the chord cards
and the instrument editor need only the synthesiser: they call
`prepareAudition()` from `web/src/lib/audition.svelte.js` while mounting, which
loads `render/pitch-playback.js` (and alphaTab with it) when the page is
entered, and their play controls stay disabled, beside a "Loading sound…" line
(`SoundStatus.svelte`), until it has arrived. iOS starts audio only inside a
user gesture: a tap that had to wait for the import would build the synthesiser
after the gesture ended, its AudioContext would start suspended, and the tap
would be silent while reporting a note handed over. So before the module loads,
`playPitch` and `playChord` reject without sounding anything.

`npm run build` fails if the entry chunk, anything `index.html` modulepreloads,
or any screen chunk, the Viewer's included, reaches the alphaTab core or pdf.js
by static import (`web/scripts/check-assets.mjs`).

This document is for the contributor who looks at that dependency and asks why
it is not VexFlow.

## What was compared

Three candidates were built side by side, all rendering the same file — a
four-bar polyphonic guitar study emitted by Fermata's own MusicXML writer, with
two voices in every bar, a chord, dotted values, a rest and an accidental — and
each given a working "select a note and change its fret" control. The point was
not engraving quality, which all three have. It was **how much of an editor
each one already is**, because score editing is on the roadmap and the browser
library is the part that would have to support it.

| | alphaTab | OpenSheetMusicDisplay | VexFlow |
| --- | --- | --- | --- |
| Reads MusicXML | native | native | none — a reader had to be written |
| Tab staff | native | native | from primitives |
| Notation staff from a TAB-only file | native, one flag | not possible — the file had to be rewritten into two staves | by hand |
| Note under the cursor | native event | hand-built | hand-built |
| Editable model | native and writable | none — read-only getters | ours by construction |
| Incremental re-render | native | none — full reparse and redraw | per measure, if you build it |
| Playback | native synthesiser and soundfont | none | none |
| Writes MusicXML back | no | no | no |
| Lines of integration code | **159** | 374 | 312 |

Measured re-render, Chrome at 1500×1000, medians of five, three independent
runs: alphaTab 2.0–2.5 ms incremental, OSMD 10.0–11.4 ms (its only edit path is
a full reparse), VexFlow 1.9–2.1 ms per measure and 6.2–7.3 ms whole-score.
First render: alphaTab 157–188 ms, OSMD 20–40 ms, VexFlow 25–32 ms. alphaTab's
first render is paying for a font and a soundfont, once.

One finding decided more than the table did. OSMD's tab notes never enter the
DOM, so a glyph-to-note mapping has to be reconstructed by hand from layout
geometry. That mapping agreed with the source on 29 of 29 notes before any
edit — and on roughly 7 of 19 after a single duration change, because the bar
no longer added up, OSMD regrouped its voice entries, and every ordinal after
the edit slid. Nothing threw and nothing warned; the next click would select
the wrong note. That is the characteristic failure of a hand-built bridge
between a drawn glyph and a source note, and it is not a gap that more code
closes.

## Why alphaTab

It is the only one of the three that is an editor substrate rather than a
viewer: the only one with a writable model, the only one with a documented
incremental re-render, the only one that hands over the note under the cursor,
and the only one that makes a sound. An edit is `note.fret = 4`.

VexFlow stayed credible throughout and remains the realistic alternative. It is
MIT, its model would be entirely ours, and it needed no transform of our
single-TAB-staff MusicXML. What it asks for is the rest of an engraving
application: system and page breaking, responsive measure widths, ties and slurs
across barlines, repeats, multi-voice rest placement, a real MusicXML reader,
and an entire audio stack. Choosing VexFlow is choosing to own the editor's
model and layout — which is defensible precisely because Fermata's model is
already on the server as MusicXML, and it is the reason the rendering layer is
built as a seam rather than spread through the components.

OSMD is the weakest fit here, and not for engraving reasons. It is
architecturally a viewer: read-only notes, no incremental render, no note
events, no audio, and the mapping problem above.

Re-checked in November 2026, at the move to 1.9, and the answer held. Nothing
else reads notation and tablature from MusicXML, imports Guitar Pro and plays
the score with a following cursor, under a licence this project can ship.
OSMD's audio player is a sponsors-only add-on and it reads no Guitar Pro;
Verovio has no player of its own and calls its MusicXML tablature import
preliminary; webmscore is GPL and has had no release since January 2023; vexml
(MIT) comes closest on features but is young, has one main contributor, and
makes no sound. alphaTab itself releases every one to three months.

## Licence

alphaTab is **MPL-2.0** — file-level copyleft. Linking it from an MIT project is
fine; only modifications to alphaTab's own files would have to be published
under MPL-2.0. It bundles third-party code under MIT and BSD-3-Clause
(TinySoundFont, SFZero, the Haxe standard library, SharpZipLib, NVorbis, and
libvorbis-derived code), listed in the package's own `LICENSE.header`.

**The attribution mark stays.** Since 1.9 the renderer draws a small
"♪ alphaTab.net" mark on any score longer than ten bars or with more than two
tracks. There is no setting to remove it, and its author asks that it stay
visible; Fermata leaves it alone. (Up to 1.8 this layer patched out the
"rendered by alphaTab" line the renderer drew instead, by replacing a private
method at runtime. 1.9 removed that method, and nothing has replaced the
patch.) The author has said a future release will move to an attribution
licence - CPAL-1.0 is the likely one - under which the mark becomes a
condition of the licence rather than a request.

## What the renderer does natively

MusicXML and Guitar Pro import, notation and tablature staves, page and
horizontal layout, system breaking, a synthesiser with a bundled soundfont, a
following playback cursor, drag-to-select a bar range, looping, a metronome
(which this layer never turns on - see below), a count-in (which it does not
use either - see the count-in below), and an incremental re-render.

## What this layer adds

`score-render.js` exports `createScoreView(host, options)`, `createExcerpt` and
the two messages for a score it can't draw, all defined in `render/`. Its vocabulary is
Fermata's — profiles, widths, presets, themes — not the renderer's.

### One place that configures the renderer

`createScoreView` constructs the renderer for a score view; the only others are
`excerpt.js`'s few bars for the proof desk and `pitch-playback.js`'s hidden one
for sounding a single pitch. Profiles
(`"score"`, `"tab"`, `"scoretab"`), sources (`{kind:"alphatex"}`,
`{kind:"musicxml"}`, `{kind:"file", url}`), transport state, fonts, colours and
layout all flow through it. The view it returns exposes `reload` (fetch the
file again after it couldn't be loaded), `setProfile`,
`setPreset`, `setTheme`, `setSpeed`, `setLooping`, `playPause`,
`loadSound` (fetch the sound now; play fetches it itself on the first press),
`stop`, `moveCursorBeat` and `moveCursorBar` (step the cursor a beat or a bar
without playing), `nudgeLoopBoundary` (grow or shrink the loop by a beat),
`setLoopBars` / `moveLoopEnd` / `loopEdges` (the loop by whole
bars, one end moved with the other left where it is, and where its ends sit
inside their bars, for the handles drawn on the staff), `loopSelect` (a loop
chosen by touch), `countInAt` (the meter,
tempo and place in the bar a count-in from the cursor clicks - see the
count-in below), `exportMidi` (the score's MIDI as bytes, null when nothing honest can be
exported yet, and an error if the MIDI generator fails) and `destroy`, and
reports `layout`, `theme`, `profile`, `supportedProfiles`, `preset`,
`lastRenderMs` and `playerStartupMs`. `barBoxes()` says where each bar is drawn, in the drawing
surface's own pixels (`surfaceRect()` places that surface on screen), and
`onRendered` fires after every render, whatever caused it; `onPosition`
reports the bar and beat the transport's readout stands at, `onLoop` the bars
the loop covers, and `onFacts` what the first staff says about itself (its
tuning, capo, first meter and number of bars), so anything laid
over the staff - the proof marks on the bars to check - re-reads the
boxes rather than drawing in the renderer's own colours. The note editor works
through its `editor` object (`render/editor-seam.js`), which deals in note
ordinals and document text rather than renderer types. The editor itself is
`createNoteSession` in `web/src/lib/editor/session.svelte.js`: its state, its
operations and its keys, with its panel in `NoteEditPanel.svelte` and its
selection outlines in `NoteSelectionMarks.svelte`. It is handed the render
through getters (the seam, the bar boxes, the surface, the scroller), read when
used, because the view is rebuilt under it. `TabViewer.svelte` and the proof
desk each run one: `createExcerpt` builds the same seam and returns it as its
`editor`, and a
windowed render of a few bars keeps the whole document's note and bar
numbering, so the same session edits it (its `within` keeps the arrows among
the bars shown). The view also exposes `metronome`,
a plain metronome handle pre-filled from the score - see below, and note that
it is a handle rather than a set of view methods precisely because the click is
not a renderer setting. `onScoreTempo` reports the score's own declared tempo;
`onMetronomeTempo(bpm, limit)` reports the click's live value, which changes on
its own while playing rather than only when asked for, together with whether
the countable-range clamp rather than the setting is what decided it.

Which profiles a caller may ask for is score-dependent, not fixed: a score
does not necessarily support all of `SCORE_PROFILES`, and `createScoreView`
does not just trust whatever `profile` it was given. `onProfiles(profiles)`
fires once the loaded score's own content has been inspected, with the
subset it can actually be drawn under (possibly empty - see
`supportedProfiles()`); `onProfileApplied(profile)` fires separately, once a
render with that profile has actually finished, which is what a caller
should wait for before treating a profile switch as visible on screen rather
than merely requested.

### The metronome is not alphaTab's — and no longer lives here

alphaTab has its own metronome (`api.metronomeVolume`), and this layer never
turns it on. It stays permanently muted, set once at construction. The reason
is structural, not a style choice: the renderer generates its metronome as a
track in the same MIDI file as the notes, ticking at the score's own tempo and
scaled by `playbackSpeed` exactly like every other event in that file. There is
no setting anywhere in alphaTab's public API that lets the click run at a
different tempo than the notes beside it — the two are the same timeline. That
is fine until practice wants them to disagree, which is normal and constant: a
click at full tempo over a passage slowed to 70% for a hard bar, or a fixed BPM
that has nothing to do with what the score happens to declare.

So the click is a second, wholly independent Web Audio path — and **that is
precisely why it does not belong in this layer.** It was written here, and for a
while it lived here, but nothing about it is renderer-specific: it never touches
alphaTab's synthesiser, its generated MIDI, or its notion of tempo. Having it
inside the one layer allowed to know the renderer's vocabulary made this seam
look wider than it is, and it stopped every other part of the application from
using a click at all.

The metronome is now a general tool in three files that know nothing about
scores or this renderer:

- [`web/src/lib/metronome-engine.js`](../web/src/lib/metronome-engine.js) — the
  click itself: tempo, meter, subdivision, an accent, start and stop, over the
  lookahead scheduler. It has its own header covering the scheduling
  properties, which were moved rather than rewritten.
- [`web/src/lib/metronome.js`](../web/src/lib/metronome.js) — the arithmetic
  underneath, still pure and import-free.
- [`web/src/lib/Metronome.svelte`](../web/src/lib/Metronome.svelte) — the
  interface, used by the score viewer, the practice page and the standalone
  `#/metronome` page alike, each pre-filling it from its own context.

#### What is left here, and why it has to be

`createScoreView` exposes a `metronome` handle — a plain metronome
(`setEnabled`, `setMode`, `setProportion`, `setBpm`, `setSubdivision`,
`setAccent`, `prime`, `currentRate`), not a set of `setMetronome*` methods on
the view, because the click is not a renderer setting and never was. What this
file contributes is the **pre-fill and the live playhead behind it** —
`createScoreMetronome`, which is the only part that genuinely needs the
renderer's vocabulary. Three things, and nothing else:

1. **The playhead and the bar sounding at it.** Time signature and bar position
   (for subdivision and which click is accented) come from
   `api.tickCache.masterBars` — alphaTab's own lookup from generated-MIDI tick
   to the `MasterBar` sounding there — mapped into the plain
   `{startTick, endTick, numerator, denominator}` shape `metronome.js` defines,
   and handed to the engine as a `pulseSource` it calls fresh on every
   scheduled click. It has to be `tickCache`, not a hand-built index:
   `api.tickPosition` lives on the generated MIDI's timeline, which expands
   repeats and skips unplayed alternate endings, so the notated bar order and
   the played tick order are different timelines the moment a score has one
   repeat sign in it. An earlier version summed `MasterBar.calculateDuration()`
   itself; past the first repeat, every position it answered for was the wrong
   bar — the wrong meter, the wrong accent grouping, silently.
2. **The score's own tempo at the playhead**, from `playerPositionChanged`'s
   `originalTempo` — the tempo alphaTab is internally playing at *before*
   `playbackSpeed` is applied — so a piece that changes tempo mid-stream is
   tracked continuously rather than resolved once when playback starts. The
   score's tempo is also reported outwards, once per load, as `onScoreTempo`,
   so an interface can say "70% of what" rather than showing a bare
   percentage.
3. **When real playback is under way**, from `playerStateChanged`. alphaTab's
   own count-in is never on (the page counts in itself - see the count-in
   below), so its Playing state is the music.

Because the engine takes the playhead rather than reaching for one, the
properties that used to be described here are now described where the code is.
Two are worth restating from this side, since they are claims about the
renderer:

- **The accent's phase is derived from the playhead every time, not carried as
  a counter.** A `clickIndex` that only resets when the scheduler starts drifts
  out of alignment the moment the metronome is switched on mid-bar, the
  transport seeks, a loop whose length is not a whole number of click periods
  wraps, or the meter changes mid-score. Recomputing "which slot of the current
  bar is this" from `api.tickPosition` on every click means all four are the
  ordinary case, not a special one to detect. One consequence worth knowing:
  when the click's own rate doesn't evenly divide the bar's real duration (any
  proportion other than 100%, or a fixed BPM), the accent does not recur at a
  fixed spacing measured in clicks — it recurs at a fixed spacing measured in
  the music's own bars, landing on or just after each real downbeat. That is
  the point, not a rounding error. (A metronome with no playhead at all — the
  standalone page — necessarily counts instead, because every one of those four
  failure modes is a statement about a playhead moving independently of the
  click, and none can arise when the click is the only timeline.)
- **One imprecision, stated rather than quietly lived with.**
  `api.tickPosition` answers "where is the playhead right now", not "where will
  it be when this click — queued up to `METRONOME_SCHEDULE_AHEAD_S` ahead —
  actually sounds". When the click's rate does not match the music's, an
  individual click landing close to a bar or beat boundary can occasionally
  read one slot early. It never accumulates: the very next click reads the
  playhead fresh again, so the cost is a single click's accent placed a slot
  off near a boundary, not a drift that persists through the piece.

#### Two modes, and the one number

- `"proportion"` (the default over a piece) clicks a proportion of the score's
  own tempo *at the playhead*. That quarter-note-based proportion is converted
  onto the **current bar's** own click unit (`unit/4`: an eighth-note meter
  clicks twice as often as a quarter-note one) before anything is displayed or
  scheduled.
- `"bpm"` clicks the typed number directly, as the click rate itself, in every
  meter — the meter's own beat unit plays no part in the rate, only in which
  clicks get accented. That is deliberately not the same convention as
  `"proportion"`: it is what a physical metronome's dial means. 120 in
  fixed-BPM mode clicks 120 times a minute in 6/8 exactly as it would in 4/4.
  It is also the only mode a metronome with no piece behind it has, since a
  percentage of nothing means nothing.

Either way, **the number reported to a caller (`onMetronomeTempo`, and so the
on-screen readout) is the same number that gets scheduled: clicks per minute,
full stop.** `effectiveClickRate` in `metronome.js` is the one function that
produces it, rounded once in `resolve()` and used unrounded nowhere else. An
earlier version reported the quarter-note figure instead — 96 for a 6/8 piece
marked "quarter = 96" — while the eighth-note clicks it actually scheduled
sounded 192 times a minute; showing the number a listener would have to convert
in their head, rather than the number they are hearing, is exactly the
"displayed and sounded disagree" failure this project keeps having to re-learn
not to ship. The clamp (`MAX_METRONOME_BPM`) is applied to this same,
already-converted rate for the same reason: clamping the quarter-note figure
first and converting second would let a compound or unusually fine meter
(4/128, or even a plain 6/8 at a fast marking) push the actual clicked rate far
past what the constant — or the click's own envelope length — could survive. A
subdivision setting is folded into that conversion's *inputs* rather than
multiplied onto its output, so the clamp still lands on the rate actually
scheduled.

**And the clamp says so when it bites.** Showing the true rate is most of the
answer but not all of it: 15% of a piece marked 120 is 18 clicks a minute,
which `MIN_METRONOME_BPM` correctly refuses, so the click runs at 20 — and a
control still reading "15%" beside a readout of "20" is a percentage that has
quietly stopped being a percentage. Without a reason the disagreement reads as
a bug rather than as a floor. So `rawClickRate` in `metronome.js` exposes the
same arithmetic *before* the clamp (`effectiveClickRate` is defined in terms of
it, so there is one formula and no way for the three numbers to drift), the
engine compares the two, and `onMetronomeTempo(bpm, limit)` carries `"slowest"`
/ `"fastest"` / `null` alongside the rate. The interface renders that as
visible text next to the number — not a `title`, because a phone at a music
stand has no pointer to hover with, and that is exactly the moment the reader
is holding an instrument instead of a mouse. It is stated, not warned about:
nothing has gone wrong when a click reaches the end of its range.

The reported value is de-duplicated on the rate **and** the limit, because the
limit can move while the rate does not: a raw rate of 19.9 and one of 15 both
clamp to 20, and only the second is a setting the click has stopped honouring.

Compound grouping (accent every third click) applies to 6/8-style meters
written in sixteenths too (9/16, 12/16, ...), not only eighths —
`metronomePattern` checks the denominator against both. x/4 meters are left
alone even when the numerator is divisible by three (6/4): unlike 6/8, which is
unambiguously two dotted-quarter pulses, 6/4 is genuinely ambiguous between two
dotted-half pulses and six plain quarters, with no default worth guessing.

#### The count-in

The Play tab clicks the count-in itself (`lib/count-in.js`), one bar or two
as its loop card is set, in the metronome's own sound, and starts the player
with alphaTab's own count-in off as the last bar ends. It clicks the meter and
the tempo of the bar the music starts in - the cursor's bar, from the tick
cache, a tempo change written at that bar's start included (`countInAt` in
`render/transport.js`) - at the playback speed. A start partway into a bar is
counted in to its own place in the bar: the bars, then the beats of the bar
before the cursor. alphaTab's own count-in is not used: it is one bar long,
and it clicks the synthesizer's tempo after the seek, in which a change
written at exactly the bar it starts from has not yet been applied, so a loop
that starts where the tempo changes would be counted in at the old tempo.

The hand-over is scheduled on the audio clock, not a timer: a silent source in
the count-in's own audio context is set to end on the beat after the last
click, and its `ended` event starts the player. alphaTab does not sound the
moment it is asked - starting builds its audio graph and renders its first
samples - so it is asked early by how long it takes to start sounding
(`startupMs` in `render/transport.js`, `playerStartupMs` on the view,
published on the score host as `data-player-startup-ms`). Each start is timed
from `playPause` to the player's first position report that is not a seek;
with alphaTab's own count-in never on, that is all start-up. The lead is the
quickest of the first starts - the first, which builds the audio graph, is
often slow - and from the third on the median of the last five; before any,
60 ms is assumed, and it is never more than 300 ms.

If the count-in's audio context never runs - the browser holds it suspended
and refuses to resume it - the source never ends, so a timer 250 ms behind the
hand-over starts the player instead, whichever comes first. A start made some
other way during the count-in (a double click's play from here) calls the
count-in off, and the hand-over never pauses a player that is playing.

What this does not achieve, and is not measured: the count-in and the player
are assumed to have the same latency to the speakers (both are Web Audio
contexts on the same device), the `ended` event still waits for the page's
main thread, and the player's start-up varies from one start to the next. So
the music can land early or late on its beat by that variation - on a quiet
desktop a few milliseconds, on a busy or slow device more. The browser tests
check that every count-in click is the page's own, at the bar's meter and
tempo, and that the hand-over is scheduled on the audio clock a beat after the
last click less the lead; nothing here listens to the output to measure where
the clicks and the music actually land.

### Responsive layout

The layer picks `layoutMode`, `barsPerRow` and `scale` from the width of the
**scrolling stage** — not the window, because a side-by-side PDF comparison
hands the staff half a desktop and half a desktop should lay out like the tablet
it is that wide. Breakpoints are `PHONE_MAX_WIDTH` (620) and `TABLET_MAX_WIDTH`
(1100).

Two details of this are load-bearing and were both got wrong first time round.

**The width comes from the stage, never from the host.** The host is also the
renderer's own container, and in horizontal layout it grows to fit the score
(see the quirks below) — so measuring it would feed the layout's output back
into its input: a wide score reads as a wide screen, flips to the desktop tier,
shrinks, reads as narrow, and oscillates. A `ResizeObserver` on the stage, whose
width never depends on the layout chosen, is what drives the decision.

**A tier change is a full render of the layer's own.** The renderer's answer to
a width change is resize-*optimised* rather than a re-layout, and it is not
enough:

- it rebuilds the layout only when `layoutMode` itself changed;
- otherwise it asks the layout to resize, and `HorizontalScreenLayout` declines
  — `supportsResize` is `false` and `doResize()` is empty — so **nothing is
  drawn at all**. Crossing 620px in the `stand` preset is horizontal to
  horizontal with only a scale change, which is exactly this case;
- and the vertical layouts regroup systems only when `barsPerRow` is auto.
  `_resizeAndRenderScore` tests `getBarsPerSystem(0) > 0` against the *new*
  value and, when set, keeps the grouping it already has and merely refits
  widths — so phone (1 bar) to tablet (2 bars) would stay one stretched bar per
  row.

Relying on that path meant the layer could announce a new scale it had not
drawn. It now renders the tier change itself, from a microtask so the renderer's
new width is already assigned, and before the next paint so no intermediate
state is visible. On a 360-bar score that render is 29–61 ms; on a normal one it
is 1–4 ms.

There are two presets, because the same width wants different answers depending
on where the screen is:

| | phone (≤620) | tablet (≤1100) | desktop |
| --- | --- | --- | --- |
| `desk` | page, 1 bar/row, scale 1.15 | page, 2 bars/row, scale 1.05 | page, auto bars/row, scale 1.00 |
| `stand` | horizontal, scale 1.30 | horizontal, scale 1.20 | page, 2 bars/row, scale 1.15 |

`desk` is a pointer and a whole window: more bars on screen at once is worth
more than size. `stand` is Perform — a tablet propped on a music stand, read
from a metre away with both hands busy — so glyphs get bigger and the layout
becomes one endless system scrolled sideways, which is what horizontal layout
exists for: no page breaks to lose your place at, and a single scroll axis a
thumb or a pedal can drive.

The layer's decisions are reflected onto the host element as `data-score-*`
attributes, so what it chose is readable in devtools and assertable in a test
rather than only visible in a screenshot.

On a compact window (`COMPACT_WINDOW` in `web/src/lib/media.svelte.js`: under
600 px wide or under 480 px tall) Play is the staff alone. The view turns off
the score's title, credits and tuning block, since the folio header names the
score, and `TabViewer.svelte` puts the facts strip and the staff's options
behind one More button, in a sheet. A transcription's notes and warnings are in
that sheet too; on a wider window they have a sheet of their own, behind their
own button, and are never laid above the staff.

### Theming

The staff is drawn from Fermata's own palette. The tokens live in
`web/src/styles/tokens.css` with the rest of the app's colours, and the layer
reads them from the live stylesheet, so the palette has one home:

```
--score-surface  --score-ink  --score-ink-soft  --score-line  --score-accent
--score-noir-surface  --score-noir-ink  --score-noir-ink-soft  ...
--score-print-surface  --score-print-ink  --score-print-ink-soft  ...
```

Three themes: `parchment` (warm paper, dark ink - the default, whichever look
the app is in), `noir` (true black with near-white ink, for a dim room
or a bright stage) and `print` (black ink on white, the printed-page look,
most legible under harsh light). The PDF reader has to invert a fixed page; a
rendered staff can simply be drawn in whichever of these it needs.

The staff theme is a user setting stored on the server (`/api/settings`), not
browser-local, so it follows a person between devices - see
`web/src/lib/settings.svelte.js` and the settings view
(`web/src/lib/Settings.svelte`).

The palette is read when the view is built, when the staff theme changes, and
again whenever `data-theme` on `<html>` changes, since an app theme may set its
own `--score-*` values: `render/view.js` watches that attribute and redraws
only if a colour actually moved.

Values must stay in a form the renderer's colour parser accepts: hex, or the
**comma-separated** `rgb()`/`rgba()` form. It splits the function body on
commas, so the modern space-separated syntax — `rgb(36 29 15)` — is not one of
them; it parses to `null`, and a null colour draws as nothing at all. Some
malformed input makes it throw instead. So the layer does not try to recognise
the syntax itself: it hands each token to the parser, catches both answers, and
falls back to a built-in default for anything the parser will not take. A
mistyped token gives a readable staff, not an invisible one. A token may point
at a primitive with `var()`: the stylesheet resolves it, and the layer reads
the resolved value. `oklch()`, named colours and the space-separated syntax
are what to avoid, and `web/tests/browser/design-tokens.spec.js` checks every
`--score-*` token resolves to a readable form that matches its fallback.

**Exactly what the renderer exposes** — this is the whole surface:

| Resource | What it colours |
| --- | --- |
| `mainGlyphColor` | every glyph of voice 1: note heads, stems, beams, rests, clefs, fret numbers |
| `secondaryGlyphColor` | the same for voice 2 and up |
| `staffLineColor` | staff and tab lines |
| `barSeparatorColor` | barlines, braces and brackets |
| `barNumberColor` | bar numbers |
| `scoreInfoColor` | title, subtitle, words |
| `tablatureFont`, `graceFont`, `numberedNotationFont`, `numberedNotationGraceFont` | the four font resources settable through settings |
| `elementFonts` | per-element fonts (title, subtitle, words, bar numbers, markers, …), reachable only through the resource object, not through settings |
| `engravingSettings` | SMuFL metrics — stem thickness, staff line thickness, beam spacing, and ~80 more |

**What is therefore out of reach of configuration:**

- **There is no separate note-head, stem or beam colour.** Every one of them
  follows `mainGlyphColor` or `secondaryGlyphColor` according to which voice the
  note belongs to. Anything finer means writing colours into the score model
  (`note.style.colors` and friends) after every load — per-document overrides,
  not configuration.
- **There is no background colour, and no background at all.** The surface the
  renderer draws on is transparent and it emits no background rectangle. The
  paper behind the staff is ours, in CSS.
- **Cursors and the range selection ship with no colour.** The renderer creates
  `.at-cursor-bar`, `.at-cursor-beat` and the selection divs with position only,
  which means they are invisible until styled. They are styled in
  `TabViewer.svelte` from the same tokens, through `--staff-accent`, which
  follows the staff theme the score host carries — before this layer they were not
  styled at all.
- One hardcoded exception found in the source: a tab bend spanning more than one
  note is forced to the secondary colour regardless of voice.

### A harmonic is its bracketed fret

A harmonic is drawn as tablature prints it: the fret in angle brackets, `<12>`,
with no "N.H." or "A.H." label over the tab. alphaTab's own harmonic band
(`NotationElement.EffectHarmonics`) is turned off in both the score view and
the excerpt. alphaTab 1.9 brackets a natural harmonic's fret itself, but an
artificial one is written as a lone `<artificial/>` at its printed fret
([Rule 19](musicxml-tab-profile.md#harmonics-rule-19)), which the importer reads
as a plain note. So `render/artificial-harmonics.js` finds those notes'
ordinals in the document text (`artificialOrdinals`) and, after every render
and after every partial drawn later, wraps their drawn fret in brackets
(`bracketArtificials`), widening the gap in the staff line behind it with the
paper's colour.

### Horizontal layout, and where the paper ends

Two things the layer has to correct in horizontal layout, both of which are
invisible in page layout and so easy to ship broken:

- The renderer draws the whole score as one system, far wider than any sensible
  card. Left alone, the staff scrolls off the paper onto the page background —
  and with the parchment theme that is dark ink on a dark page, effectively
  invisible. `noir` hides the problem too, since its surface is close enough
  to the page's own dark background; `print`'s white surface would have made
  it obvious immediately.
- The renderer sizes its drawing surface from the total width it *reports*, but
  draws partials wider than that and clips the excess with `overflow: hidden`.
  On a real transcription that hid 53 of 316 glyphs — the last bar and the final
  barline — with no scroll position that could reach them.

So after a horizontal render the layer measures what was actually drawn and sets
the host's width and the surface's overflow to match. Because the host is also
the renderer's container, that width is cleared again before any render, or the
renderer would measure the last score's width instead of the screen's. Partials
arrive after the render reports itself finished — and more of them arrive as the
score is scrolled — so the measurement follows a `MutationObserver` on the host
rather than the render event.

### The renderer runs on the main thread

By default alphaTab runs layout and drawing in a Web Worker. The layer turns
that off (`core.useWorkers: false`, the `RENDER_IN_WORKER` constant) because the
main thread measured faster. Same scores, same machine:

| | main thread | in a worker |
| --- | --- | --- |
| First paint, navigation to first staff on screen | 267–403 ms | 504–621 ms |
| First render, as the library reports it | 6.9–16 ms | 7.9–13.5 ms |
| Profile switch, library work | 0.5–1.0 ms | 0.2–0.6 ms |
| Profile switch, to pixels | 16–35 ms | 17–36 ms |

The worker costs 130–260 ms of startup and buys nothing measurable back. The
cost it is meant to avoid is a main-thread stall on a long score, so that was
measured too: a **360-bar** score renders in 69 ms of library work and 103 ms
wall to first paint, a tier change re-renders in 29–61 ms, and the longest
main-thread task across the whole run is **102 ms**, with none over 250 ms —
because the renderer chunks the work into partials and only draws the ones on
screen. That is the trade this one constant represents, if it ever bites.

### The form the page carries

A transcription writes its `D.C.`, `D.S.`, `To Coda` and `Fine` the way
[Rule 16](musicxml-tab-profile.md#navigation-marks-rule-16) says to — the
`<sound>` nested inside its `<direction>`, which is where the MusicXML
specification's own examples put it. Since 1.9 the renderer's importer reads
that `<sound>`, nested or measure-level, and builds the targets and the jumps on
the master bars itself. It reads only the attribute, though. `dalsegno` always
becomes the plain `JumpDalSegno` and `dacapo` the plain `JumpDaCapo`, because
"al Coda" and "al Fine" exist only in the `<words>` beside the `<sound>`. And it
builds a jump whether or not its target is where the player will look for it.

So the layer reads the words back out of the document the score was imported
from, swaps each plain jump for the compound one its words spell out, and takes
off the model every jump that cannot be played the way the page prints it — all
from inside the `scoreLoaded` handler. **The timing is the whole thing**: the
api triggers `scoreLoaded` and generates the midi only once every listener has
returned, so the midi, its tick lookup, the drawn cursor, the loop range and the
metronome's bar counting are all built from a score that knows its form.
Changing the directions later would mean a played timeline and a drawn one that
disagree.

Measured on the committed `navigation.pdf` transcription (segno@1, To Coda@2,
D.S. al Coda@4, coda@6, Fine@7, D.C. al Fine@8), through the same loader the
web player uses:

| | played bar order |
| --- | --- |
| as imported by 1.9 | `1 2 3 4 1 2 3 4 5 6 7 8` |
| with the words read here | `1 2 3 4 1 2 6 7 8 1 2 3 4 5 6 7` |
| as imported by 1.8, which read no nested `<sound>` | `1 2 3 4 5 6 7 8` |

The first row is the plain D.S. taken back to the segno and played to the end,
through the To Coda and past the Fine; the D.C. at bar 8 is then never reached,
because a pass that has jumped once does not jump again.

None of the form is implemented here. The renderer's `MidiPlaybackController`
takes each D.C. or D.S. once; treats a To Coda and a Fine as the place an "al
Coda" or "al Fine" pass stops, and as nothing on their own; plays every repeat
after a jump as its final pass — no repeating, and only the last alternate
ending; and takes a jump on the closing bar of a repeat only once the repeat is
done.

**A jump that cannot be played as printed is declined** — taken off the model,
so its bar plays straight through — rather than kept in some degraded form,
because every degraded form is worse than doing nothing. A D.S. whose only segno
lies later is taken *forwards* (the renderer's target search falls back to
looking ahead) and silently truncates the piece: a six-bar score plays
`1 2 5 6`. A "D.C. al Fine" on a score with no Fine plays the piece twice and
stops nowhere near where the page says to. A To Coda whose only coda lies
earlier sends the "al Coda" pass backwards to replay what it has just played.
So a To Coda needs a coda strictly after it, a D.S. a segno at or before it,
"al Coda" a coda somewhere and "al Fine" a Fine somewhere. The extraction side
already refuses to write a `<sound>` whose target it did not read off the same
page, so on our own transcriptions this is mostly a second opinion — except
for a D.C., whose `dacapo` is written unconditionally because the start of the
score is always there, so a "D.C. al Fine" whose Fine could not be read
arrives with a live jump and no target. `.musicxml` and `.mxl` are also library
file types a person can upload, and those reach this code with no extractor in
between.

The check runs over every jump on the score, whichever `<sound>` it came from:
a measure-level To Coda with its coda behind it is declined exactly like a
nested one. Under 1.8 that pairing was the one case the layer could not guard,
and the cost was a hang rather than a wrong order: the importer's own To Coda
jumped backwards and re-armed the D.S. that sent it there, and the midi
generator never returned. 1.9 takes each jump once, so the check now prevents
wrong orders rather than hangs.

### The instruction is printed once

The importer prints a `<direction>`'s `<words>` as beat text on the **next beat
it creates**, from a single one-entry slot — unless they are only the label of
the jump the same `<sound>` makes ("D.S. al Coda", "To Coda", "Fine" and the
usual spellings), which the direction draws itself. Words it does not recognise
("D.S. al Coda 2", "Fine, 2nd time") still become beat text. Rule 16 writes an
instruction after its measure's notes, so that echo lands a bar late, beside a
direction that already prints the instruction on the right bar — so it goes.

Which beat it is on is **counted off the document**, not assumed: one beat per
`<note>` that is not a `<chord>` continuation, so a direction written part-way
through a measure echoes onto an interior beat of that same bar, and one written
before a `<backup>` onto the first beat of the next voice. Both shapes are
common in third-party MusicXML. Only that beat and the rest of its bar are
looked at, only an exact text match is cleared, and only one beat ever is.

Words the importer took for a label are not searched for at all, because there
is no echo to find, and a search would find an annotation with the same words a
bar on and erase it instead (the first 1.9 version of this layer did exactly
that). The importer's list of labels is private, so the layer keeps a copy of it
(`SOUND_LABELS`); the browser suite's drawn-label tests are what notice the two
drifting apart.

A declined jump takes its drawn label with it, and words the importer took for
that label are then printed nowhere. So the layer puts them back, as beat text
on the bar the instruction belongs to, and the page still shows what it prints.

One case cannot be separated and is not tried: an annotation on the very beat
the echo lands on. The importer's slot holds one string, so the second
assignment overwrites the first before any beat is created and only one text
ever reaches the model. There is nothing left to tell apart.

### What the attributes say

| attribute | meaning |
| --- | --- |
| `data-playback-bars` | the played bar order, 1-based, off the renderer's own tick lookup |
| `data-playing-bar` | the bar the player last reported being in |
| `data-score-jumps` | every navigation direction on the score once this layer is done, `"<bar>:<DirectionName>"` in bar order |
| `data-score-jumps-skipped` | how many jumps were declined |
| `data-score-jumps-unread` | present only when a MusicXML document was there and could not be read |

`data-playback-bars` is published when a render finishes and again when the midi
is generated. Since 1.9 the second can come after the first: while the player
is still starting up the renderer draws first and builds the midi once the
player is ready.

`data-playing-bar` is deliberately not folded into `data-cursor-bar`: the
cursor is a rehearsal mark a player put somewhere, and playback must not drag
it along.

`data-score-jumps` lists the targets and jumps alike, whichever reader put each
one there, because that is the form playback runs on. A Guitar Pro file is
listed as imported: it carries its jumps in the renderer's own vocabulary, and
the layer leaves it alone.

`data-score-jumps-skipped` is **not** the transcription's
`nav_marks_unresolved`, and the two routinely disagree: that counter is about
bars whose instruction went out *without* a `<sound>`, this one about jumps
that arrived *with* one and were declined. A words-only instruction — the shape
the extractor writes when it could not read the target off the page — makes no
jump and is counted by neither. Measured on one library score, score_af in the
server test pins: `nav_marks_unresolved` 1, `skipped` 0.

`data-score-jumps-unread` exists because a document the layer could not read
still plays. The importer reads its jumps anyway and the layer still holds them
to their targets, but without the words it cannot give a D.S. or D.C. its "al
Coda" or "al Fine" reading — so a plain D.S. there may be a misread "D.S. al
Coda", and the attribute says so rather than letting it look like a document
whose words were read. `.mxl` — a MusicXML score inside a ZIP — is a library
file type a person can upload, and the renderer imports one with its own
reader; this layer opens the container itself (manifest first, then the named
root file, inflated through `DecompressionStream`) so a container's words are
read like any other document's. Where even that fails, or where the document is
MusicXML but not part-wise, the reason is published rather than swallowed.

A Guitar Pro 7 file is *also* a ZIP, holds no manifest and no `.xml` entry, and
the renderer reads its jumps perfectly well on its own — so an archive with
nothing MusicXML-shaped in it is not a failure to report, and says nothing. The
"first `.xml` outside `META-INF`" fallback for a manifest-less container is
kept as a second opinion rather than a live path: the renderer refuses such a
container outright, so a file that needs the fallback is one it will not import
either, and there would be no score to put directions on.

### What this changes elsewhere

**Double-clicking a bar seeks its first played occurrence.** That was already
true of a repeated bar (see `playFromBeat` — a repeat is a notation symbol, not
a second copy of the bars, so a click has only one drawn beat to mean), and
jumps make multi-pass bars the common case rather than the exception: the bars
between a segno and its D.S. are played two or three times over. Clicking one
lands on its first pass, which is the natural reading of clicking the one
drawing of it there is.

**Repeats inside a jump are not replayed, unconditionally.** alphaTab plays
every repeat after a jump as its final pass, so a D.S. or D.C. plays its return
*senza repetizione*, taking only the last alternate ending. That matches the
usual engraving convention — but it is a fixed behaviour, not a choice: there
is no *con repetizione* vocabulary anywhere in this pipeline. MusicXML has no
attribute for it, the extractor reads none off the page, and the renderer
offers no direction that means it. A score that prints "with repeats" on its
D.S. will play without them, and nothing in the chain can currently say
otherwise.

**A jump printed inside an earlier ending is never reached after the jump.**
The same rule skips every alternate ending but the last on the pass after a
jump, so a To Coda printed at the end of ending 1 is never reached and the "al
Coda" pass runs on to the end of the piece instead. Measured across the
library's transcriptions at the 1.9 upgrade, 6 of 257 lose their coda this way —
five print their To Coda inside an earlier ending, one its D.C. — where 1.8
played them as printed. score_s is one, pinned in the server tests. Against
that, 46 played wrongly under 1.8 and as printed now, almost all from two 1.8
mistakes: it played every ending back to back after a jump, and took a jump on
the closing bar of a repeat before playing the repeat. Fixing the six would
mean patching the renderer's private playback controller, so the rule is left
to the renderer.

### Sounding one pitch, and the one number it must never report

`playPitch` makes a single note audible with no score in play. The synthesiser
is the renderer's, so this seam belongs here; everything above it — a tuning
check, an ear exercise — does not.

**It resolves with the note actually sounded, read back off the note-on event it
handed over, or `null`.** Not a success flag, and above all not the note it was
asked for. That distinction is the whole contract, and it is here because the
alternative has already cost this project a defect: the instruments editor once
auditioned the open string instead of the capo'd one, and every assertion passed,
because they all read the row rather than what crossed this boundary.

The same function then made the same mistake one layer down. It used to end
`return noteOn ? noteOn.noteKey : key` — substituting the **input** when no
note-on could be found. The cost of that is worth stating precisely, because it
is a general lesson about what a green suite means:

| what was broken | noticed, with the fallback | noticed, returning `null` |
| --- | --- | --- |
| `playPitch` made unavailable — the path cannot run | **15** | **15** |
| the note-on never emitted — it runs and sounds nothing | **0** | **15** |

Every caller and every assertion saw the number it expected, because the
function still returned one. A suite that fails loudly on a **missing**
dependency while silently accepting that dependency **doing nothing** inspires
confidence in proportion to what it does not cover, and fifteen-to-zero is a
measure of how convincing that can feel.

The two columns now agree, and on the *same tests*: those in
`tests/browser/ear-training.spec.js` and `tests/browser/instruments.spec.js`
that ask for a pitch to be sounded. That is the shape to
want: the audio path has one set of watchers, and both ways of breaking it trip
all of them.

Note what this coverage is and is not. They all notice **indirectly** — the
drill and the editor stop working. Nothing asserts the contract at this boundary
directly, and nothing can: there is no input for which the requested note and the
note-on's key differ, which is precisely why the fallback was invisible, so no
test can reach the distinguishing state without changing this source. The
guarantee is held by the code shape and by mutation testing, not by an assertion.

So: no fallback, and no other value substituted for a result anywhere in that
function. If a caller cannot tell why it got `null` — an unplayable pitch and a
note that never reached the synth both answer `null` — it should say what
happened rather than name a cause it did not check. Both call sites do.

Note also that **the voice and the note length are parameters**, not properties
of this module. They default to what checking a tuning wants; a caller with a
different task passes its own rather than inheriting constants chosen for that
one. In the soundfont shipped here, the tuning check's nylon guitar (program 24)
has three sample zones for the whole keyboard, which costs nothing across one
instrument's strings and stretches a single recording by up to two octaves
across four.

### Asking the renderer what it can draw

Not every score can be drawn under every profile. A score with no tablature has
no tab staff to draw, and asking for one throws inside the renderer: the staff
system is built with zero staves, and adding its first bar dereferences a staff
group that was never created.

The profile buttons therefore offer only what the loaded score can actually
draw. The tempting way to decide that is to restate the renderer's rules —
standard notation for one profile, a tuned tab staff for another — but a
restatement is only correct until the library changes its mind, and a wrong
answer either hides a profile that works or offers one that crashes. Neither
failure announces itself.

So the question is put to the library instead. Two static fields on
`Environment` carry the answer:

- `staveProfiles`, a `Map` from each profile to the set of staff ids it draws.
  As of 1.9 the default and combined profiles map to all four ids, the notation
  profile to `score` alone, and both tab profiles to `tab` alone.
- `defaultRenderers`, the bar-renderer factories, each exposing a `staffId` and
  a `canCreate(track, staff)` predicate.

A profile is drawable when some factory whose `staffId` the profile includes
says it can create a renderer — which is the same test the renderer itself
applies when it builds a staff system. Because it is the deciding code rather
than a description of it, it cannot quietly disagree with the renderer.

Three things about this are worth knowing before an upgrade.

**It reaches past the public API.**
Both fields are plain public statics, so they are reachable at runtime in the
bundle the app imports, but they are tagged internal and so absent from the type
definitions. The layer checks that both are present and shaped as expected, and
falls back to restating the rules — with a warning — if they are not. That way a
version that moves them degrades to a maintained approximation instead of
returning nonsense.

**One staff is not enough to decide.** The renderer only fails when *no* staff
is created across every track and staff in the system, so the answer has to be
OR-ed over every pair being rendered. Deciding from the first staff alone gets a
multi-track score wrong — a score whose second track carries the tablature would
be told it has none.

**The percussion case is not the library's to catch, as of 1.9.** No factory
declines a percussion staff (the base factory's `hideOnPercussionTrack` is
never set), and `Staff.finish` gives a percussion staff six zero tunings
rather than clearing them; it turns tablature off only for a staff with no
tuning. A MusicXML percussion clef turns tablature off, but a `<staff-tuning>`
parsed after it turns it back on, so such a staff passes the tab factory's
check. Its notes carry no fretted position, so the unfretted-note check below
withholds it: `web/test-fixtures/unrenderable.musicxml` is that file, and it
loads with `data-score-tab-withheld` "1".

**The unfretted-note case is not handled by the library, so this layer handles
it first (issue #165).** `canCreate` for the tab factory checks only
`staff.showTablature && staff.tuning.length > 0` — nothing about whether the
staff's individual *notes* carry a usable fretted position. Under 1.8 a staff
could pass that check and still crash paint: the tab renderer indexed a
per-line array by `tuning.length - note.string` with no bounds check, and
alphaTab caught the exception internally and only logged it. In 1.9 the tab
renderer bounds-checks that line (`TabBarRenderer._buildGapCache`), and a note
whose `<string>` was never read keeps the model's default `NaN`, which
`note.isStringed` rejects; either way such a note has no honest place on the
tab. So the menu this section describes is not purely `canCreate`'s own
answer: before `supportedProfiles` is asked anything,
`disqualifyUnstrungTabStaves` walks every staff already flagged
`showTablature` and turns that flag off for any whose notes are not all within
range (`1 <= note.string <= tuning.length`) — the lever `Staff.finish` uses
for a staff with no tuning, thrown by this layer instead of the library.
`canCreate` then answers "no" for `tab` on that staff before it is ever
asked. The disqualified
count is disclosed rather than left silent — `host.dataset.scoreTabWithheld`
and a distinct viewer notice (`tabWithheldMessage`, render/profiles.js) —
because "no notation or tablature" (this score never had either) and "had
tablature, withheld it" (one bad note took an otherwise-good staff down with
it) are different facts about the file, and only one of them is true.

### The resize handler that cannot be turned off

The library registers its own resize handler in its constructor, throttled at a
hardcoded 10 ms. There is no setting to disable it, the unsubscribe function it
returns is discarded, and the container class that owns the event is not
exported — so a consumer running its own `ResizeObserver`, as this layer does,
cannot switch the library's off through any public route.

It is quiescent rather than absent: the handler returns immediately unless the
container's width differs from the width the renderer last used. That is the
only lever available, and it is why the observer here measures the scrolling
stage and not the host element. Measuring the host let a re-layout change the
host's width, which woke this handler, which triggered another re-layout — an
oscillation that was not obvious from either side alone, because each half looks
correct in isolation. Anyone changing the observer needs to know there is a
second one they cannot see.

## Keeping it replaceable

The reason this is a seam and not a scattering of settings is that VexFlow
remains a credible alternative, and it stays credible because the authoritative
model lives on the server as MusicXML — the browser library is a view, not the
source of truth. So:

- Components pass and read Fermata's vocabulary. `layout.mode` is `"page"` or
  `"horizontal"`, not an enum from the library. `profile` is `"scoretab"`, not a
  stave-profile constant. Themes are token names.
- Loading is expressed as a source shape (`alphatex`, `musicxml`, `file`), not as
  the byte-loader call the library happens to want.
- The transport is `setSpeed` / `setLooping` / `playPause` /
  `stop`, not volume fields and boolean properties on a live api object.
- The metronome is not in this layer at all any more, and that is the clearest
  single measure of where the boundary actually is. What remains is
  `createScoreMetronome` (`render/score-metronome.js`): the pre-fill, plus a
  `pulseSource` that answers "where is the playhead and which bar is sounding
  there" in plain numbers.
  Replacing the renderer means rewriting that function - not the click.
- The renderer's event names, enums, settings tree, colour objects, font objects
  and prototype quirks all stop at `render/`.

If replacing the renderer would mean touching anything other than `render/`,
`score-render.js` and the `--score-*` tokens, the boundary has drifted and
should be pulled back.
