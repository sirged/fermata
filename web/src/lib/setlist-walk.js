// Walking a setlist in the viewer: `#/score/<id>?setlist=<setlist>` is the whole
// state, since a setlist holds a score at most once.
import { scoreHref } from "./folio.js";

/** Whether a member can be opened and played: not in the trash, and its file
 * is where the library last saw it. A walk steps over the others. */
export function playable(score) {
  return !!score && !score.deleted_at && !score.missing_since;
}

/** The setlist page of setlist `id`. */
export function setlistHref(id) {
  return `#/setlists/${id}`;
}

/** The viewer URL for `scoreId` inside a walk through setlist `setlistId`. */
export function walkHref(setlistId, scoreId) {
  return `${scoreHref(scoreId)}?setlist=${setlistId}`;
}

/** The setlist a score URL walks through, or null for a plain score URL. */
export function setlistFromHash(hash) {
  const query = String(hash ?? "").split("?")[1];
  if (!query) return null;
  const raw = new URLSearchParams(query).get("setlist") ?? "";
  return /^[1-9]\d{0,15}$/.test(raw) ? Number(raw) : null;
}

/** The first member a walk can start on, or null when none can be opened. */
export function firstPlayable(members) {
  return (members ?? []).find((m) => playable(m.score))?.score ?? null;
}

/** A walk's place on `currentId`: `index` in the whole order (-1 if not a member)
 * of `total`, and the nearest openable `next`/`prev` with counts skipped. With
 * `lastIndex`, a score removed mid-walk steps on from where it stood. */
export function walkStep(members, currentId, lastIndex = null) {
  const list = members ?? [];
  const index = list.findIndex((m) => m.score.id === currentId);
  const step = { index, total: list.length, next: null, prev: null, skippedNext: 0, skippedPrev: 0 };
  let from;
  let to;
  if (index >= 0) {
    from = index + 1;
    to = index - 1;
  } else if (Number.isInteger(lastIndex) && lastIndex >= 0) {
    from = lastIndex;
    to = lastIndex - 1;
  } else {
    return step;
  }
  for (let i = from; i < list.length; i++) {
    if (playable(list[i].score)) {
      step.next = list[i].score;
      step.skippedNext = i - from;
      break;
    }
  }
  for (let i = Math.min(to, list.length - 1); i >= 0; i--) {
    if (playable(list[i].score)) {
      step.prev = list[i].score;
      step.skippedPrev = Math.min(to, list.length - 1) - i;
      break;
    }
  }
  return step;
}

/** A setlist name or a title as compared for sameness: trimmed, any case. */
export function nameKey(name) {
  return String(name ?? "").trim().toLowerCase();
}

function folderOf(path) {
  const cut = path.lastIndexOf("/");
  return cut < 0 ? "" : path.slice(0, cut);
}

/** By score id, what tells apart scores sharing a title: the folder, or the whole
 * path when that is shared. Unique titles get no entry. */
export function titleDisambiguators(scores) {
  const groups = new Map();
  for (const score of scores ?? []) {
    const title = nameKey(score.title);
    if (!groups.has(title)) groups.set(title, []);
    groups.get(title).push(score);
  }
  const labels = new Map();
  for (const group of groups.values()) {
    if (group.length < 2) continue;
    const paths = group.map((s) => s.deleted_from ?? s.path ?? "");
    const folders = paths.map(folderOf);
    group.forEach((score, i) => {
      const folder = folders[i];
      const shared = folders.filter((f) => f === folder).length > 1;
      labels.set(score.id, folder && !shared ? `${folder}/` : paths[i]);
    });
  }
  return labels;
}
