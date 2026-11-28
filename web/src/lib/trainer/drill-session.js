// The practice session a drill run is logged under, opened at the first answer. One
// idempotency key per run, so every create resends the first body; later changes PATCH.
import { SESSIONS_URL, newClientKey, sendKeepalive } from "../api.js";

/** Writes for a page that may be going away, by keepalive fetch: not sendBeacon, as a page that stays needs the row's id. */
export const unloadTransport = {
  patch(url, body) {
    sendKeepalive("PATCH", url, body).catch(() => {});
  },
  post(url, body) {
    return sendKeepalive("POST", url, body)
      .then((response) => (response.ok ? response.json() : null))
      .catch(() => null);
  },
};

/** What changes on an existing row: the time and note (and preset). */
function patchFrom(fields) {
  const patch = { seconds: fields.seconds, note: fields.note };
  if (fields.preset_id != null) patch.preset_id = fields.preset_id;
  return patch;
}

/** A session for one drill run; `fields` is the POST /api/practice/sessions body. `open`
 * resolves with the id or null (retried next call); `close` writes the final time, logging
 * one if none was opened; `leave` is close without waiting; `{ create: false }` only updates. */
export function drillSession(api, transport = unloadTransport, makeKey = newClientKey) {
  let opening = null;
  let knownId = null;
  // The first create's body, key included.
  let firstBody = null;
  // A session deleted mid-run takes its time with it; `offset` is the run's seconds
  // it held, `written` the run's seconds at the last write.
  let offset = 0;
  let written = 0;

  /** `fields` with the run's time counted from after any deleted session. */
  function since(fields) {
    return offset ? { ...fields, seconds: fields.seconds - offset } : fields;
  }

  /** The body to create with, and whether it's stale (to be patched after). */
  function creation(fields) {
    if (firstBody) return { body: firstBody, stale: true };
    firstBody = { ...fields, client_key: makeKey() };
    return { body: firstBody, stale: false };
  }

  /** The run's session was deleted by hand (410 or 404): go on under a new key,
   * without its time. */
  function startAfresh() {
    const created = firstBody ? offset + firstBody.seconds : offset;
    offset = Math.max(written, created);
    firstBody = null;
    knownId = null;
  }

  /** Create (or find) the row and patch in newer `fields`; null when there's no time since a deleted session. */
  async function create(runFields, afresh = false) {
    const fields = since(runFields);
    if (fields.seconds < 1) return null;
    const { body, stale } = creation(fields);
    let session;
    try {
      session = await api.logSession(body);
    } catch (e) {
      if (e?.status !== 410 || afresh) throw e;
      startAfresh();
      return create(runFields, true);
    }
    written = Math.max(written, offset + body.seconds);
    if (!stale || session?.id == null) return session;
    const patched = await api.patchSession(session.id, patchFrom(fields));
    written = runFields.seconds;
    return patched;
  }

  // A creation in flight, which everything else waits on rather than starting a second.
  function track(created) {
    const attempt = created
      .then((id) => {
        if (opening !== attempt) return id;
        if (id == null) opening = null;
        else knownId = id;
        return id;
      });
    opening = attempt;
    return attempt;
  }

  function open(fields) {
    if (opening) return opening;
    return track(
      Promise.resolve()
        .then(() => create(fields))
        .then((session) => session?.id ?? null)
        .catch(() => null),
    );
  }

  /** A tracked creation whose failure is passed on, so the caller can retry. */
  async function createTracked(fields, afresh = false) {
    let stored = null;
    let failure = null;
    await track(
      Promise.resolve()
        .then(() => create(fields, afresh))
        .then((session) => {
          stored = session;
          return session?.id ?? null;
        })
        .catch((e) => {
          failure = e;
          return null;
        }),
    );
    if (failure) throw failure;
    return stored;
  }

  async function close(fields) {
    const id = opening ? await opening : null;
    if (id == null) return createTracked(fields);
    try {
      const patched = await api.patchSession(id, patchFrom(since(fields)));
      written = fields.seconds;
      return patched;
    } catch (e) {
      // Deleted by hand since: carry on afresh, once.
      if (e?.status !== 404) throw e;
      startAfresh();
      return createTracked(fields, true);
    }
  }

  function leave(runFields, { create: createIfNone = true } = {}) {
    const fields = since(runFields);
    if (knownId != null) {
      transport.patch(`${SESSIONS_URL}/${knownId}`, patchFrom(fields));
      written = runFields.seconds;
    } else if (opening) {
      opening.then((id) => {
        if (id != null) transport.patch(`${SESSIONS_URL}/${id}`, patchFrom(fields));
      });
    } else if (createIfNone && fields.seconds >= 1) {
      const { body, stale } = creation(fields);
      track(
        transport.post(SESSIONS_URL, body).then((row) => {
          const id = row?.id ?? null;
          if (id != null && stale) transport.patch(`${SESSIONS_URL}/${id}`, patchFrom(fields));
          return id;
        }),
      );
    }
  }

  return { open, close, leave, id: () => knownId };
}
