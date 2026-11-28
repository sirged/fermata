/*! Icons for Icon.svelte, on a 24-unit grid, stroked in currentColor.

Most are Lucide icons (https://lucide.dev), copied here as their SVG
elements so the app carries only the ones it draws. Lucide's licence:

ISC License

Copyright (c) for portions of Lucide are held by Cole Bemis 2013-2022 as part
of Feather (MIT). All other copyright (c) for Lucide are held by Lucide
Contributors 2022.

Permission to use, copy, modify, and/or distribute this software for any
purpose with or without fee is hereby granted, provided that the above
copyright notice and this permission notice appear in all copies.

THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES WITH
REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF MERCHANTABILITY
AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR ANY SPECIAL, DIRECT,
INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES WHATSOEVER RESULTING FROM
LOSS OF USE, DATA OR PROFITS, WHETHER IN AN ACTION OF CONTRACT, NEGLIGENCE OR
OTHER TORTIOUS ACTION, ARISING OUT OF OR IN CONNECTION WITH THE USE OR
PERFORMANCE OF THIS SOFTWARE.

The ones marked "drawn here" are Fermata's own, made in the same style
because Lucide has nothing for them.
*/

// Each icon is a list of [element, attributes]. Elements rather than an
// HTML string, so nothing is ever set through innerHTML.
const path = (d) => ["path", { d }];
const circle = (cx, cy, r, extra = {}) => ["circle", { cx, cy, r, ...extra }];
const line = (x1, y1, x2, y2) => ["line", { x1, y1, x2, y2 }];
const rect = (x, y, width, height, rx = 0) => ["rect", { x, y, width, height, rx }];
const polyline = (points) => ["polyline", { points }];
const polygon = (points) => ["polygon", { points }];
// A solid dot, for the drawn-here glyphs.
const dot = (cx, cy, r) => circle(cx, cy, r, { fill: "currentColor", stroke: "none" });

export const ICONS = {
  // Navigation.
  library: [path("m16 6 4 14"), path("M12 6v14"), path("M8 8v12"), path("M4 4v16")],
  setlists: [
    path("M21 15V6"),
    path("M18.5 18a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5Z"),
    path("M12 12H3"),
    path("M16 6H3"),
    path("M12 18H3"),
  ],
  practice: [line(10, 2, 14, 2), line(12, 14, 15, 11), circle(12, 14, 8)],
  settings: [path("M20 7h-9"), path("M14 17H5"), circle(17, 17, 3), circle(7, 7, 3)],
  proof: [path("m3 17 2 2 4-4"), path("m3 7 2 2 4-4"), path("M13 6h8"), path("M13 12h8"), path("M13 18h8")],
  // Drawn here: a short neck seen from above - frets, and two finger dots.
  trainers: [
    rect(2.5, 7, 19, 10, 2),
    path("M8 7v10"),
    path("M13 7v10"),
    path("M18 7v10"),
    dot(10.5, 12, 1.2),
    dot(15.5, 9.6, 1.2),
  ],

  // Trainers.
  // Drawn here: a pyramid metronome, its arm swung right.
  metronome: [path("M8.6 3.5h6.8l3.6 17H5z"), path("M12 16.5 17.2 6.6"), path("M6.6 16.5h10.8")],
  ear: [path("M6 8.5a6.5 6.5 0 1 1 13 0c0 6-6 6-6 10a3.5 3.5 0 1 1-7 0"), path("M15 8.5a2.5 2.5 0 0 0-5 0v1a2 2 0 1 1 0 4")],
  // Drawn here: the same neck as `trainers`, with one note found on it.
  fretboard: [
    rect(2.5, 6, 19, 12, 2),
    path("M2.5 10h19"),
    path("M2.5 14h19"),
    path("M9 6v12"),
    path("M15.5 6v12"),
    dot(12.25, 12, 1.6),
  ],
  // Drawn here: a chord box - six strings, four frets, three fingers.
  chord: [
    rect(5, 3.5, 14, 17, 1.5),
    path("M5 8h14"),
    path("M5 12.5h14"),
    path("M5 16.5h14"),
    path("M9.7 3.5v17"),
    path("M14.3 3.5v17"),
    dot(9.7, 10.2, 1.5),
    dot(14.3, 14.5, 1.5),
    dot(5, 14.5, 1.5),
  ],

  // Actions.
  search: [circle(11, 11, 8), path("m21 21-4.3-4.3")],
  plus: [path("M5 12h14"), path("M12 5v14")],
  minus: [path("M5 12h14")],
  x: [path("M18 6 6 18"), path("m6 6 12 12")],
  check: [path("M20 6 9 17l-5-5")],
  "chevron-left": [path("m15 18-6-6 6-6")],
  "chevron-right": [path("m9 18 6-6-6-6")],
  "chevron-down": [path("m6 9 6 6 6-6")],
  "arrow-right": [path("M5 12h14"), path("m12 5 7 7-7 7")],
  star: [polygon("12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2")],
  pencil: [
    path(
      "M21.174 6.812a1 1 0 0 0-3.986-3.987L3.842 16.174a2 2 0 0 0-.5.83l-1.321 4.352a.5.5 0 0 0 .623.622l4.353-1.32a2 2 0 0 0 .83-.497z",
    ),
    path("m15 5 4 4"),
  ],
  upload: [path("M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"), polyline("17 8 12 3 7 8"), line(12, 3, 12, 15)],
  download: [path("M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"), polyline("7 10 12 15 17 10"), line(12, 15, 12, 3)],
  sort: [path("m3 16 4 4 4-4"), path("M7 20V4"), path("M11 4h10"), path("M11 8h7"), path("M11 12h4")],
  more: [circle(12, 12, 1), circle(19, 12, 1), circle(5, 12, 1)],
  maximize: [polyline("15 3 21 3 21 9"), polyline("9 21 3 21 3 15"), line(21, 3, 14, 10), line(3, 21, 10, 14)],
  minimize: [polyline("4 14 10 14 10 20"), polyline("20 10 14 10 14 4"), line(14, 10, 21, 3), line(3, 21, 10, 14)],

  // The library's views and upkeep.
  grid: [rect(3, 3, 7, 7, 1), rect(14, 3, 7, 7, 1), rect(14, 14, 7, 7, 1), rect(3, 14, 7, 7, 1)],
  list: [path("M3 6h.01"), path("M3 12h.01"), path("M3 18h.01"), path("M8 6h13"), path("M8 12h13"), path("M8 18h13")],
  filter: [path("M3 6h18"), path("M7 12h10"), path("M10 18h4")],
  refresh: [
    path("M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8"),
    path("M21 3v5h-5"),
    path("M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16"),
    path("M8 16H3v5"),
  ],
  copy: [rect(8, 8, 14, 14, 2), path("M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2")],
  trash: [
    path("M3 6h18"),
    path("M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6"),
    path("M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"),
    path("M10 11v6"),
    path("M14 11v6"),
  ],
  tag: [
    path(
      "M12.586 2.586A2 2 0 0 0 11.172 2H4a2 2 0 0 0-2 2v7.172a2 2 0 0 0 .586 1.414l8.704 8.704a2.426 2.426 0 0 0 3.42 0l6.58-6.58a2.426 2.426 0 0 0 0-3.42z",
    ),
    dot(7.5, 7.5, 1.25),
  ],
  hourglass: [
    path("M5 22h14"),
    path("M5 2h14"),
    path("M17 22v-4.172a2 2 0 0 0-.586-1.414L12 12l-4.414 4.414A2 2 0 0 0 7 17.828V22"),
    path("M7 2v4.172a2 2 0 0 0 .586 1.414L12 12l4.414-4.414A2 2 0 0 0 17 6.172V2"),
  ],

  // Transport.
  play: [polygon("6 3 20 12 6 21 6 3")],
  pause: [rect(14, 4, 4, 16, 1), rect(6, 4, 4, 16, 1)],
  "skip-back": [polygon("19 20 9 12 19 4 19 20"), line(5, 19, 5, 5)],
  repeat: [path("m17 2 4 4-4 4"), path("M3 11v-1a4 4 0 0 1 4-4h14"), path("m7 22-4-4 4-4"), path("M21 13v1a4 4 0 0 1-4 4H3")],
  volume: [
    path(
      "M11 4.702a.705.705 0 0 0-1.203-.498L6.413 7.587A1.4 1.4 0 0 1 5.416 8H3a1 1 0 0 0-1 1v6a1 1 0 0 0 1 1h2.416a1.4 1.4 0 0 1 .997.413l3.383 3.384A.705.705 0 0 0 11 19.298z",
    ),
    path("M16 9a5 5 0 0 1 0 6"),
    path("M19.364 18.364a9 9 0 0 0 0-12.728"),
  ],
  clock: [circle(12, 12, 10), polyline("12 6 12 12 16 14")],
  stop: [rect(6, 6, 12, 12, 2)],

  // The stand.
  // Drawn here: a page with its lower half marked off, for half-page turns.
  "half-page": [rect(5, 2.5, 14, 19, 2), path("M5 12h14"), path("M8.5 15.5h7"), path("M8.5 18.5h4")],

  // Things.
  "book-open": [
    path("M12 7v14"),
    path(
      "M3 18a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h5a4 4 0 0 1 4 4 4 4 0 0 1 4-4h5a1 1 0 0 1 1 1v13a1 1 0 0 1-1 1h-6a3 3 0 0 0-3 3 3 3 0 0 0-3-3z",
    ),
  ],
  music: [path("M9 18V5l12-2v13"), circle(6, 18, 3), circle(18, 16, 3)],
  // Drawn here: a quarter note, for "♩ = 96" where the interface face has no
  // glyph of its own; drawn filled.
  crotchet: [path("M8 19.5c-1.9.7-3.6.2-3.9-1-.3-1.2 1-2.7 2.9-3.4 1.9-.7 3.6-.2 3.9 1 .3 1.2-1 2.7-2.9 3.4Z"), path("M10.9 16.2V3.5")],
  file: [path("M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"), path("M14 2v4a2 2 0 0 0 2 2h4")],
  columns: [rect(3, 3, 18, 18, 2), path("M12 3v18")],
  folder: [
    path(
      "M20 20a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2Z",
    ),
  ],
  target: [circle(12, 12, 10), circle(12, 12, 6), circle(12, 12, 2)],
  info: [circle(12, 12, 10), path("M12 16v-4"), path("M12 8h.01")],
  moon: [path("M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z")],
  sun: [
    circle(12, 12, 4),
    path("M12 2v2"),
    path("M12 20v2"),
    path("m4.93 4.93 1.41 1.41"),
    path("m17.66 17.66 1.41 1.41"),
    path("M2 12h2"),
    path("M20 12h2"),
    path("m6.34 17.66-1.41 1.41"),
    path("m19.07 4.93-1.41 1.41"),
  ],
};

export const ICON_NAMES = Object.keys(ICONS);
