// One bar of a PDF page, drawn beside its question. `bar_regions` are PDF points
// on the page before /Rotate (as PyMuPDF reads it): cut unturned, then turned.

// The barlines either side, so a crop shows where the bar starts and ends.
const PAD_POINTS = 6;
// Caps on a crop: device pixels per CSS pixel, and total pixels (it sits in a
// popover, or a card no wider than the screen).
const MAX_RATIO = 2;
const MAX_PIXELS = 1_500_000;

// The unturned-page box a crop of `region` is cut from: the box plus padding,
// clipped to the page. null when empty or not a box.
function cutBox(region, view) {
  if (!region || !Array.isArray(view)) return null;
  const { x0, y0, x1, y1 } = region;
  if (![x0, y0, x1, y1].every(Number.isFinite) || x1 <= x0 || y1 <= y0) return null;
  const pageW = view[2] - view[0];
  const pageH = view[3] - view[1];
  const left = Math.max(0, x0 - PAD_POINTS);
  const right = Math.min(pageW, x1 + PAD_POINTS);
  const top = Math.max(0, y0);
  const bottom = Math.min(pageH, y1);
  if (right <= left || bottom <= top) return null;
  return { left, right, top, bottom };
}

function quarterTurns(rotate) {
  return (((Math.round(rotate / 90) * 90) % 360) + 360) % 360;
}

/** How to draw `region` (unturned points) of a page with box `view` turned by
 * `rotate`, at `width` CSS px and `ratio`: `{ scale, offsetX, offsetY, width,
 * height, turn, outWidth, outHeight }`, or null when empty or off the page. */
export function cropPlan({ region, view, rotate = 0, width = 300, ratio = 1 }) {
  const box = cutBox(region, view);
  if (!box) return null;
  const { left, right, top, bottom } = box;
  const turn = quarterTurns(rotate);
  const quarter = turn === 90 || turn === 270;
  // Turned a quarter, the box's height is what lies across the screen.
  const across = quarter ? bottom - top : right - left;
  let scale = (width / across) * Math.min(ratio || 1, MAX_RATIO);
  const pixels = (right - left) * (bottom - top) * scale * scale;
  if (pixels > MAX_PIXELS) scale *= Math.sqrt(MAX_PIXELS / pixels);
  const w = Math.max(1, Math.round((right - left) * scale));
  const h = Math.max(1, Math.round((bottom - top) * scale));
  return {
    scale,
    offsetX: -left * scale,
    offsetY: -top * scale,
    width: w,
    height: h,
    turn,
    outWidth: quarter ? h : w,
    outHeight: quarter ? w : h,
  };
}

/** Where `focus` sits in the turned crop of `region`, as 0-1 fractions `{ left,
 * top, width, height }`; null when they don't meet. */
export function markWithin({ region, focus, view, rotate = 0 }) {
  const box = cutBox(region, view);
  if (!box || !focus) return null;
  const { x0, y0, x1, y1 } = focus;
  if (![x0, y0, x1, y1].every(Number.isFinite) || x1 <= x0 || y1 <= y0) return null;
  const w = box.right - box.left;
  const h = box.bottom - box.top;
  const clamp = (v) => Math.min(1, Math.max(0, v));
  const u0 = clamp((x0 - box.left) / w);
  const u1 = clamp((x1 - box.left) / w);
  const v0 = clamp((y0 - box.top) / h);
  const v1 = clamp((y1 - box.top) / h);
  if (u1 <= u0 || v1 <= v0) return null;
  // The same turns turned() makes, on the unit square.
  const turned = {
    0: [u0, v0, u1, v1],
    90: [1 - v1, u0, 1 - v0, u1],
    180: [1 - u1, 1 - v1, 1 - u0, 1 - v0],
    270: [v0, 1 - u1, v1, 1 - u0],
  }[quarterTurns(rotate)];
  const [l, t, r, b] = turned;
  return { left: l, top: t, width: r - l, height: b - t };
}

/** Holds the last parsed page between crops so the next bar on it is quick:
 * `keep(page)`, `release()`, `held`. */
export function createPageKeeper() {
  let kept = null;
  return {
    keep(page) {
      if (kept && kept !== page) kept.cleanup();
      kept = page;
    },
    release() {
      kept?.cleanup();
      kept = null;
    },
    get held() {
      return kept ? 1 : 0;
    },
  };
}

// The document crops are cut from, its drawn crops (newest last) and its kept page.
let current = null;
const crops = new Map();
const CROPS_KEPT = 40;
const pages = createPageKeeper();

async function openDocument(url) {
  if (current?.url !== url) {
    closeCropDocument();
    const { openPdf } = await import("./pdf-shared.js");
    if (current?.url !== url) {
      const task = openPdf(url);
      current = { url, task };
      // A document that would not open is not kept, so a later try opens it again.
      task.promise.catch(() => {
        if (current?.task === task) current = null;
      });
    }
  }
  return current.task.promise;
}

/** Let go of the crop document and its crops: on a new score, or when the view goes. */
export function closeCropDocument() {
  crops.clear();
  pages.release();
  if (!current) return;
  const { task } = current;
  current = null;
  task.destroy().catch(() => {});
}

function turned(canvas, plan) {
  if (!plan.turn) return canvas;
  const out = document.createElement("canvas");
  out.width = plan.outWidth;
  out.height = plan.outHeight;
  const ctx = out.getContext("2d");
  if (plan.turn === 90) ctx.translate(plan.outWidth, 0);
  else if (plan.turn === 180) ctx.translate(plan.outWidth, plan.outHeight);
  else ctx.translate(0, plan.outHeight);
  ctx.rotate((plan.turn * Math.PI) / 180);
  ctx.drawImage(canvas, 0, 0);
  canvas.width = canvas.height = 0;
  return out;
}

/** A PNG data URL of `region` of the PDF at `url`, or null. Never rejects. */
export async function cropBar(url, region, { width = 300 } = {}) {
  return (await draw(url, region, width))?.dataUrl ?? null;
}

/** The same crop with `focus` marked: `{ src, mark }` (mark as markWithin gives,
 * or null), or null when the crop can't be drawn. */
export async function cropBars(url, region, { width = 300, focus = null } = {}) {
  const drawn = await draw(url, region, width);
  if (!drawn) return null;
  return { src: drawn.dataUrl, mark: markWithin({ region, focus, view: drawn.view, rotate: drawn.rotate }) };
}

// One crop: its data URL plus the page's unturned box and turn, for placing a bar inside it.
async function draw(url, region, width) {
  if (!url || !region || !Number.isInteger(region.page)) return null;
  const key = `${url}|${region.page}|${region.x0},${region.y0},${region.x1},${region.y1}|${width}`;
  if (crops.has(key)) return crops.get(key);
  try {
    const doc = await openDocument(url);
    if (region.page < 1 || region.page > doc.numPages) return null;
        // The next bar asked about is usually on the same page, and parsing is most of the wait.
    const page = await doc.getPage(region.page);
    pages.keep(page);
    const plan = cropPlan({
      region,
      view: page.view,
      rotate: page.rotate,
      width,
      ratio: globalThis.devicePixelRatio || 1,
    });
    if (!plan) return null;
    const viewport = page.getViewport({
      scale: plan.scale,
      rotation: 0,
      offsetX: plan.offsetX,
      offsetY: plan.offsetY,
    });
    const canvas = document.createElement("canvas");
    canvas.width = plan.width;
    canvas.height = plan.height;
        // canvasContext rather than canvas (as PdfViewer does): it keeps drawing on
        // this thread and the canvas readable.
    await page.render({ canvasContext: canvas.getContext("2d"), viewport }).promise;
    const out = turned(canvas, plan);
    const drawn = { dataUrl: out.toDataURL("image/png"), view: [...page.view], rotate: page.rotate };
    out.width = out.height = 0;
    if (current?.url === url) {
      crops.set(key, drawn);
      while (crops.size > CROPS_KEPT) crops.delete(crops.keys().next().value);
    }
    return drawn;
  } catch (e) {
    console.warn("pdf-crop: couldn't draw the bar's crop", e);
    return null;
  }
}
