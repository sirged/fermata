// Artificial harmonics drawn with the fret in angle brackets, `<19>` (Rule 19).
// alphaTab 1.9 brackets only natural ones, so the drawn fret text is wrapped here.
import { surfaceRectOf } from "./bar-boxes.js";
import { noteBounds, soundingNotes } from "./editor-seam.js";

/** The sounding-note ordinals of `text`'s artificial harmonics. */
export function artificialOrdinals(text) {
  const out = [];
  if (!text || !text.includes("<artificial")) return out;
  const doc = new DOMParser().parseFromString(text, "application/xml");
  let ordinal = 0;
  for (const note of doc.getElementsByTagName("note")) {
    if (note.getElementsByTagName("rest").length) continue;
    const harmonic = note.getElementsByTagName("harmonic")[0];
    if (harmonic?.getElementsByTagName("artificial").length) out.push(ordinal);
    ordinal += 1;
  }
  return out;
}

/** Bracket the drawn frets of the notes at `ordinals` in `api`'s render on
 *  `host`. Call after each render, and after a partial drawn later. */
export function bracketArtificials(api, host, ordinals) {
  if (!host || !ordinals.length) return;
  const notes = [...soundingNotes(api.score)];
  const wanted = new Map();
  for (const ordinal of ordinals) {
    if (notes[ordinal]) wanted.set(notes[ordinal], { fret: notes[ordinal].fret, rects: [] });
  }
  const surface = surfaceRectOf(host);
  if (!surface) return;
  for (const nb of noteBounds(api.renderer?.boundsLookup ?? api.boundsLookup)) {
    const b = nb.noteHeadBounds;
    const want = b && wanted.get(nb.note);
    if (want) want.rects.push({ left: surface.left + b.x, top: surface.top + b.y, width: b.w, height: b.h });
  }
  bracketFrets(host, [...wanted.values()]);
}

/** Bracket the `<text>` reading `fret` inside one of each note's client-space
 * `rects`. Wrapped text no longer matches, so repeating is harmless. */
function bracketFrets(host, notes) {
  if (!host || !notes.length) return;
  const texts = [...host.querySelectorAll("svg text")];
  const paper = paperOf(host);
  for (const { fret, rects } of notes) {
    const label = String(fret);
    for (const text of texts) {
      if (text.textContent !== label) continue;
      const r = text.getBoundingClientRect();
      const cx = r.left + r.width / 2;
      const cy = r.top + r.height / 2;
      if (!rects.some((b) => cx >= b.left && cx <= b.left + b.width && cy >= b.top && cy <= b.top + b.height)) continue;
      const before = text.getComputedTextLength();
      text.textContent = `<${label}>`;
      // Keep it centred where alphaTab centred the plain number.
      const x = Number(text.getAttribute("x"));
      if (Number.isFinite(x)) text.setAttribute("x", String(x - (text.getComputedTextLength() - before) / 2));
      // alphaTab's gap in the staff line is the plain number's width; the
      // paper behind the brackets widens it.
      if (paper) {
        const box = text.getBBox();
        const gap = document.createElementNS("http://www.w3.org/2000/svg", "rect");
        for (const [k, v] of Object.entries({ x: box.x, y: box.y, width: box.width, height: box.height, fill: paper }))
          gap.setAttribute(k, String(v));
        text.before(gap);
      }
    }
  }
}

// The colour the staff is drawn on: the nearest painted background behind it.
function paperOf(el) {
  for (let node = el; node instanceof Element; node = node.parentElement) {
    const colour = getComputedStyle(node).backgroundColor;
    if (colour && colour !== "transparent" && !/rgba\(.*,\s*0\)$/.test(colour)) return colour;
  }
  return null;
}
