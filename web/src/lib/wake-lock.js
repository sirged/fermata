// Keeping the screen awake (gig mode, a practice timer). The system drops the
// lock whenever the page is hidden, so it is asked for again on return.

/** Hold the screen awake until the returned `release()` is called (it
 * resolves once the lock is let go). */
export function holdAwake({ nav = globalThis.navigator, doc = globalThis.document } = {}) {
  let wanted = true;
  let lock = null;

  async function request() {
    if (!wanted || lock || !nav?.wakeLock) return;
    let next;
    try {
      next = await nav.wakeLock.request("screen");
    } catch {
      return;
    }
    // Released while the request was out, or another request got there first.
    if (!wanted || lock) {
      next.release().catch(() => {});
      return;
    }
    lock = next;
    next.addEventListener?.("release", () => {
      if (lock === next) lock = null;
    });
  }

  const onVisible = () => {
    if (doc.visibilityState === "visible") request();
  };
  doc?.addEventListener?.("visibilitychange", onVisible);
  request();

  return async function release() {
    if (!wanted) return;
    wanted = false;
    doc?.removeEventListener?.("visibilitychange", onVisible);
    const held = lock;
    lock = null;
    try {
      await held?.release();
    } catch {
      // already released
    }
  };
}
