// The proof queue, shared by the nav's count and the Proof screen. Re-read when a
// page with the nav opens; a failed read keeps the old data.
import { api } from "./api.js";

const queue = $state({ data: null });
let pending = null;

/** The queue as last read: `queue.data` is the response, null before any. */
export function getProofQueue() {
  return queue;
}

/** Read the queue again. Resolves once it is read, or could not be; a read
 * already under way is shared. */
export function refreshProofQueue() {
  if (!pending) {
    pending = api
      .proofQueue()
      .then(
        (data) => {
          if (data && Array.isArray(data.pieces)) queue.data = data;
        },
        () => {},
      )
      .finally(() => (pending = null));
  }
  return pending;
}
