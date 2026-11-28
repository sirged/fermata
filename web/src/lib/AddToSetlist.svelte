<script>
  // Putting scores into a setlist, existing or new. One already in it is left
  // where it is, so adding twice never errors or moves anything.
  import { api, ApiError } from "./api.js";
  import { setlistHref } from "./setlist-walk.js";

  let { scoreIds = [], onDone = () => {} } = $props();

  let setlists = $state(null); // null until loaded
  let loadError = $state("");
  let newName = $state("");
  let busy = $state(false);
  let error = $state("");
  // Why the server refused the new setlist's name, said under the field.
  let nameError = $state("");
  // What the last add did, and where: { setlist, added, already }.
  let result = $state(null);

  async function load() {
    loadError = "";
    try {
      setlists = await api.setlists();
    } catch (e) {
      loadError = e instanceof ApiError && e.message ? e.message : "Couldn't load your setlists.";
      setlists = [];
    }
  }

  $effect(() => {
    load();
  });

  // Two setlists may share a name, so a repeated one also says when it was made.
  const repeatedNames = $derived.by(() => {
    const seen = new Map();
    for (const s of setlists ?? []) {
      const key = s.name.trim().toLowerCase();
      seen.set(key, (seen.get(key) ?? 0) + 1);
    }
    return new Set([...seen].filter(([, n]) => n > 1).map(([key]) => key));
  });

  function made(setlist) {
    return String(setlist.created_at ?? "").slice(0, 10);
  }

  async function addTo(setlist) {
    if (busy || !scoreIds.length) return;
    busy = true;
    error = "";
    result = null;
    let added = 0;
    try {
      // Asked first rather than read from a refusal: the same 409 also means
      // "that score is in the trash", and the two are different answers.
      const current = new Set((await api.setlist(setlist.id)).scores.map((m) => m.score.id));
      for (const scoreId of scoreIds) {
        if (current.has(scoreId)) continue;
        await api.addToSetlist(setlist.id, scoreId);
        added += 1;
      }
      result = { setlist, added, already: scoreIds.length - added };
    } catch (e) {
      const reason = e instanceof ApiError && e.message ? e.message : "Couldn't add to that setlist.";
      // What went in before the stop stays in, so it is said rather than
      // left for the person to discover.
      error = added
        ? `${reason} ${added} score${added === 1 ? " was" : "s were"} added to ${setlist.name} before that.`
        : reason;
    } finally {
      busy = false;
    }
    await load();
  }

  async function createAndAdd() {
    const name = newName.trim();
    if (!name || busy) return;
    busy = true;
    error = "";
    nameError = "";
    let created;
    try {
      created = await api.createSetlist(name);
      newName = "";
    } catch (e) {
      const why = e instanceof ApiError && e.message ? e.message : "Couldn't create the setlist.";
      if (e instanceof ApiError && e.status === 422) nameError = why;
      else error = why;
      busy = false;
      return;
    }
    busy = false;
    await addTo(created);
  }

  function resultText(r) {
    const added = `${r.added} score${r.added === 1 ? "" : "s"}`;
    if (!r.already) return `Added ${added} to ${r.setlist.name}.`;
    const already = r.already === 1 ? "1 was already there" : `${r.already} were already there`;
    return r.added ? `Added ${added} to ${r.setlist.name}; ${already}.` : `Already in ${r.setlist.name}.`;
  }
</script>

<div class="add-to-setlist" data-setlist-count={setlists?.length ?? ""}>
  <div class="head">
    <span class="title">
      {scoreIds.length === 1 ? "Add to a setlist" : `Add ${scoreIds.length} scores to a setlist`}
    </span>
    <button type="button" class="ghost close-add-to-setlist" onclick={onDone}>Done</button>
  </div>

  {#if loadError}
    <p class="message" role="status">{loadError}</p>
  {/if}
  {#if error}
    <p class="message add-to-setlist-error" role="status">{error}</p>
  {/if}
  {#if result}
    <p class="message added-to-setlist" role="status">
      {resultText(result)}
      <a href={setlistHref(result.setlist.id)}>Open it</a>
    </p>
  {/if}

  {#if setlists === null}
    <p class="quiet">Loading…</p>
  {:else if setlists.length}
    <ul class="choices">
      {#each setlists as s (s.id)}
        <li>
          <button
            type="button"
            class="setlist-choice"
            data-setlist-id={s.id}
            disabled={busy || !scoreIds.length}
            onclick={() => addTo(s)}
          >
            <span class="name">{s.name}</span>
            <span class="quiet">
              {s.score_count} score{s.score_count === 1 ? "" : "s"}{#if repeatedNames.has(s.name.trim().toLowerCase())}
                · made {made(s)}{/if}
            </span>
          </button>
        </li>
      {/each}
    </ul>
  {:else}
    <p class="quiet">No setlists yet. Name one below.</p>
  {/if}

  <form
    class="new-setlist"
    onsubmit={(e) => {
      e.preventDefault();
      createAndAdd();
    }}
  >
    <input
      class="new-setlist-name"
      type="text"
      placeholder="New setlist…"
      aria-label="New setlist name"
      aria-invalid={nameError ? "true" : undefined}
      aria-describedby={nameError ? "new-setlist-name-error" : undefined}
      bind:value={newName}
    />
    <button type="submit" class="create-setlist-and-add" disabled={!newName.trim() || busy || !scoreIds.length}>
      Create and add
    </button>
    {#if nameError}
      <p class="message name-error" id="new-setlist-name-error" role="alert">{nameError}</p>
    {/if}
  </form>
</div>

<style>
  .add-to-setlist {
    display: flex;
    flex-direction: column;
    gap: 10px;
  }

  .head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
  }

  .title {
    font-family: var(--font-display);
    font-size: 16px;
  }

  .ghost {
    background: none;
    border-color: transparent;
    color: var(--ink-dim);
  }

  .ghost:hover {
    border-color: var(--line);
    color: var(--ink);
  }

  .quiet {
    color: var(--ink-dim);
    font-size: 13px;
  }

  .message {
    margin: 0;
    font-size: 14px;
  }

  .choices {
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    flex-direction: column;
    gap: 4px;
    max-height: 16rem;
    overflow-y: auto;
  }

  .setlist-choice {
    width: 100%;
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    gap: 12px;
    text-align: left;
  }

  .new-setlist {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
  }

  .name-error {
    flex-basis: 100%;
    color: var(--danger);
  }

  .new-setlist-name {
    flex: 1;
    min-width: 0;
  }
</style>
