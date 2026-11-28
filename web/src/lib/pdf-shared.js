// One PDF.js worker for the reader and the bar crops: destroying a document
// could otherwise take down a worker another still uses.
import * as pdfjs from "pdfjs-dist";

pdfjs.GlobalWorkerOptions.workerSrc ||= new URL(
  "pdfjs-dist/build/pdf.worker.min.mjs",
  import.meta.url,
).toString();

let worker = null;

function sharedWorker() {
  if (!worker || worker.destroyed) worker = new pdfjs.PDFWorker();
  return worker;
}

/** Start loading the PDF at `url` on the shared worker. The caller owns the
 * returned loading task and destroys it when done; the worker outlives it. */
export function openPdf(url) {
  // An object, not the bare URL: pdfjs-dist 6 reads a string as no source.
  // No eval or XFA: a score needs neither and both widen a hostile file's reach.
  return pdfjs.getDocument({ url, worker: sharedWorker(), isEvalSupported: false, enableXfa: false });
}

