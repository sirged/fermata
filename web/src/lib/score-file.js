// What to say when a score's own file can't be loaded, the same in both panes.

export const FILE_MISSING_MESSAGE =
  "Fermata can't find this score's file. Nothing about the score has been lost - put the file back and scan again.";

export const FILE_UNREACHABLE_MESSAGE =
  "Couldn't reach Fermata to load this score's file. Check the connection, then try again.";

export const FILE_FAILED_MESSAGE = "Couldn't load this score's file. Try again in a moment.";

/** The sentence for a file request that failed: `status` is the HTTP status
 * when the server answered, 0 or undefined when nothing came back at all. */
export function fileLoadMessage(status) {
  if (status === 404) return FILE_MISSING_MESSAGE;
  if (!status) return FILE_UNREACHABLE_MESSAGE;
  return FILE_FAILED_MESSAGE;
}

/** Thrown for a file response that is not ok, so the status survives the
 * promise chain to the one place that words it. */
export class FileLoadError extends Error {
  constructor(status) {
    super(fileLoadMessage(status));
    this.name = "FileLoadError";
    this.status = status;
  }
}
