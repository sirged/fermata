<script>
  // Setlists: ordered collections of scores. The order is the server's: a move
  // sends the whole new order and renders the reply.
  import { tick } from "svelte";
  import { api, ApiError } from "./api.js";
  import { formatDuration, shortDate } from "./practice.js";
  import { firstPlayable, playable, setlistHref, titleDisambiguators, walkHref } from "./setlist-walk.js";
  import { readJson, writeJson } from "./storage.js";
  import Button from "./ui/Button.svelte";
  import Card from "./ui/Card.svelte";
  import Dialog from "./ui/Dialog.svelte";
  import Icon from "./ui/Icon.svelte";

  // null on the list page, a setlist id on a detail page.
  let { id = null } = $props();

  let setlists = $state([]); // list view
  let detail = $state(null); // detail view
  let loading = $state(true);
  let error = $state("");

  // List view: the name being typed for a new setlist.
  let newName = $state("");
  let creating = $state(false);
  // Why the server refused the name typed (create or rename), said under it.
  let nameError = $state("");

  // Detail view state.
  let renaming = $state(false);
  let nameDraft = $state("");
  let confirmingDelete = $state(false);
  // Why a delete the dialog asked for was refused, said in the dialog.
  let deleteError = $state("");
  // What the last deletion did, through sessionStorage: destroy() navigates to
  // #/setlists, which mounts this component afresh.
  let deleteNotice = $state("");
  const DELETED_KEY = "fermata:setlist-deleted";
  let busy = $state(false); // a membership/order write is in flight
  let adding = $state(false); // the add-scores panel is open
  let candidates = $state([]); // library scores not already in this setlist
  let candidateSearch = $state("");

  async function load() {
    loading = true;
    error = "";
    try {
      if (id == null) {
        setlists = await api.setlists();
      } else {
        detail = await api.setlist(id);
        nameDraft = detail.name;
      }
    } catch (e) {
      error = e instanceof ApiError && e.message ? e.message : "Could not load setlists.";
    } finally {
      loading = false;
    }
  }

  // Re-run whenever the route id changes (navigating list <-> detail without a
  // full reload).
  $effect(() => {
    id;
    load();
    if (id == null) {
      deleteNotice = readJson(DELETED_KEY, "", { session: true });
      writeJson(DELETED_KEY, null, { session: true });
    }
  });

  // --- List view ------------------------------------------------------------

  async function create() {
    const name = newName.trim();
    if (!name || creating) return;
    creating = true;
    error = "";
    nameError = "";
    try {
      const made = await api.createSetlist(name);
      newName = "";
      // Straight into the new setlist, which is where you add scores.
      location.hash = setlistHref(made.id);
    } catch (e) {
      const why = e instanceof ApiError && e.message ? e.message : "Could not create the setlist.";
      if (e instanceof ApiError && e.status === 422) nameError = why;
      else error = why;
    } finally {
      creating = false;
    }
  }

  // --- Detail view ----------------------------------------------------------

  // Where "Start practising" begins: the first member that can be opened. A
  // reorder is still expressed against ALL members (see move()).
  const startAt = $derived(firstPlayable(detail?.scores));
  // Members that can't be opened: in the trash, or their file is missing.
  const unplayable = $derived((detail?.scores ?? []).filter((m) => !playable(m.score)));
  const trashedCount = $derived(unplayable.filter((m) => m.score.deleted_at).length);
  // Pieces sharing a title, told apart by where they are, across the members
  // and the add list together.
  const where = $derived(
    titleDisambiguators([...(detail?.scores ?? []).map((m) => m.score), ...candidates]),
  );

  function memberIds() {
    return (detail?.scores ?? []).map((m) => m.score.id);
  }

  async function rename() {
    const name = nameDraft.trim();
    if (!name) return;
    busy = true;
    error = "";
    nameError = "";
    try {
      detail = await api.renameSetlist(id, name);
      renaming = false;
    } catch (e) {
      const why = e instanceof ApiError && e.message ? e.message : "Could not rename the setlist.";
      if (e instanceof ApiError && e.status === 422) nameError = why;
      else error = why;
    } finally {
      busy = false;
    }
  }

  async function remove(scoreId) {
    if (busy) return;
    busy = true;
    error = "";
    try {
      detail = await api.removeFromSetlist(id, scoreId);
    } catch (e) {
      error = e instanceof ApiError && e.message ? e.message : "Could not remove that score.";
    } finally {
      busy = false;
    }
  }

  // Move the member at `index` to `target`, both 0-based. Disabling the buttons
  // drops focus, so it returns to the moved row's `control` button.
  async function move(index, target, control) {
    if (busy) return;
    const ids = memberIds();
    if (target < 0 || target >= ids.length || target === index) return;
    const [moved] = ids.splice(index, 1);
    ids.splice(target, 0, moved);
    busy = true;
    error = "";
    try {
      detail = await api.reorderSetlist(id, ids);
    } catch (e) {
      error = e instanceof ApiError && e.message ? e.message : "Could not reorder the setlist.";
    } finally {
      busy = false;
    }
    await tick();
    const row = document.querySelector(`.member[data-score-id="${moved}"] .member-controls`);
    const same = row?.querySelector(`.${control}`);
    (same && !same.disabled ? same : row?.querySelector("button:not(:disabled)"))?.focus();
  }

  // Take every member that can't be opened out of this setlist. The scores
  // themselves are untouched, exactly as with Remove.
  async function removeUnplayable() {
    if (busy) return;
    busy = true;
    error = "";
    try {
      const gone = unplayable.map((m) => m.score.id);
      for (const scoreId of gone) detail = await api.removeFromSetlist(id, scoreId);
    } catch (e) {
      error = e instanceof ApiError && e.message ? e.message : "Couldn't remove those scores.";
    } finally {
      busy = false;
    }
  }

  async function destroy() {
    if (busy) return;
    busy = true;
    error = "";
    deleteError = "";
    try {
      const result = await api.deleteSetlist(id);
      const kept = result.scores_untouched;
      writeJson(
        DELETED_KEY,
        `That setlist is gone. ${kept} score${kept === 1 ? "" : "s"} ${
          kept === 1 ? "stays" : "stay"
        } in your library, untouched.`,
        { session: true },
      );
      location.hash = "#/setlists";
    } catch (e) {
      // Said in the dialog that asked: the page behind it is under the scrim.
      deleteError = e instanceof ApiError && e.message ? e.message : "Couldn't delete the setlist.";
      busy = false;
    }
  }

  async function openAdd() {
    adding = true;
    error = "";
    try {
      const all = await api.scores();
      const inSetlist = new Set(memberIds());
      // api.scores() already excludes trashed scores, so a candidate is always
      // a live score not already a member.
      candidates = all.filter((s) => !inSetlist.has(s.id));
    } catch (e) {
      error = e instanceof ApiError && e.message ? e.message : "Could not load your library.";
    }
  }

  async function add(scoreId) {
    if (busy) return;
    busy = true;
    error = "";
    try {
      detail = await api.addToSetlist(id, scoreId);
      candidates = candidates.filter((s) => s.id !== scoreId);
    } catch (e) {
      error = e instanceof ApiError && e.message ? e.message : "Could not add that score.";
    } finally {
      busy = false;
    }
  }

  const shownCandidates = $derived(
    candidateSearch.trim()
      ? candidates.filter((s) =>
          `${s.title} ${s.composer ?? ""}`.toLowerCase().includes(candidateSearch.trim().toLowerCase()),
        )
      : candidates,
  );

  // The whole setlist's practice, for the line under its name.
  const practisedInAll = $derived(
    (detail?.scores ?? []).reduce((sum, m) => sum + (m.score.practice_seconds || 0), 0),
  );

  function pieces(count) {
    return `${count} ${count === 1 ? "score" : "scores"}`;
  }

  function memberProgress(score) {
    const total = formatDuration(score.practice_seconds || 0);
    if (score.practice_seconds) {
      return score.last_practiced
        ? `${total} · last played ${shortDate(score.last_practiced)}`
        : total;
    }
    return "not practised yet";
  }
</script>

{#if id == null}
  <!-- ================= LIST VIEW ================= -->
  <div class="setlists" data-setlist-count={setlists.length}>
    <header class="page-head">
      <h1>Setlists</h1>
      <p class="lede">Scores in the order you mean to play them: a gig set, a lesson plan, a rotation.</p>
    </header>

    <main>
      {#if error}
        <p class="notice" role="status">{error}</p>
      {/if}
      {#if deleteNotice}
        <p class="notice" role="status" data-testid="setlist-delete-notice">{deleteNotice}</p>
      {/if}

      <form
        class="create-setlist"
        onsubmit={(e) => {
          e.preventDefault();
          create();
        }}
      >
        <input
          class="new-name"
          type="text"
          placeholder="Name a new setlist…"
          aria-label="Name a new setlist"
          aria-invalid={nameError ? "true" : undefined}
          aria-describedby={nameError ? "new-name-error" : undefined}
          bind:value={newName}
        />
        <Button type="submit" variant="primary" icon="plus" class="create" disabled={!newName.trim() || creating}>
          {creating ? "Creating…" : "Create"}
        </Button>
        {#if nameError}
          <p class="name-error" id="new-name-error" role="alert">{nameError}</p>
        {/if}
      </form>

      {#if loading}
        <p class="quiet">Loading…</p>
      {:else if setlists.length === 0}
        <Card tone="sunk" class="empty">
          <p class="empty-text">
            No setlists yet. A setlist is an ordered group of scores to work through: a gig set,
            a lesson plan, a practice rotation. Name one above to start.
          </p>
        </Card>
      {:else}
        <ul class="setlist-list">
          {#each setlists as s (s.id)}
            <li class="setlist-row">
              <Card href={setlistHref(s.id)} class="setlist-link">
                <span class="setlist-icon"><Icon name="setlists" size={22} /></span>
                <span class="setlist-text">
                  <span class="setlist-name">{s.name}</span>
                  <span class="setlist-count">{s.score_count} {s.score_count === 1 ? "score" : "scores"}</span>
                </span>
                <span class="setlist-go"><Icon name="chevron-right" /></span>
              </Card>
            </li>
          {/each}
        </ul>
      {/if}
    </main>
  </div>
{:else}
  <!-- ================= DETAIL VIEW ================= -->
  <div class="setlist-detail">
    <header class="page-head">
      <a class="back" href="#/setlists"><Icon name="chevron-left" size={18} />Setlists</a>
      {#if renaming}
        <form
          class="rename"
          onsubmit={(e) => {
            e.preventDefault();
            rename();
          }}
        >
          <input
            class="name-draft"
            type="text"
            aria-label="Setlist name"
            aria-invalid={nameError ? "true" : undefined}
            aria-describedby={nameError ? "name-draft-error" : undefined}
            bind:value={nameDraft}
          />
          <Button type="submit" variant="primary" class="save-name" disabled={!nameDraft.trim() || busy}>Save</Button>
          <Button
            variant="ghost"
            class="cancel-name"
            onclick={() => {
              renaming = false;
              nameDraft = detail?.name ?? "";
              nameError = "";
            }}>Cancel</Button
          >
          {#if nameError}
            <p class="name-error" id="name-draft-error" role="alert">{nameError}</p>
          {/if}
        </form>
      {:else}
        <div class="title-row">
          <h1 class="setlist-title">{detail?.name ?? "Setlist"}</h1>
          {#if detail}
            <Button size="sm" variant="ghost" icon="pencil" class="rename-setlist" onclick={() => (renaming = true)}>
              Rename
            </Button>
          {/if}
        </div>
      {/if}
      {#if detail}
        <p class="lede setlist-summary">
          {[pieces(detail.scores.length), practisedInAll ? `${formatDuration(practisedInAll)} practised in all` : ""]
            .filter(Boolean)
            .join(" · ")}
        </p>
      {/if}
    </header>

    <main>
      {#if error}
        <p class="notice" role="status">{error}</p>
      {/if}

      {#if loading}
        <p class="quiet">Loading…</p>
      {:else if !detail}
        <p class="quiet">This setlist couldn't be loaded. Reload to try again.</p>
      {:else}
        <div class="detail-actions">
          {#if startAt}
            <Button href={walkHref(id, startAt.id)} variant="primary" size="lg" icon="play" class="start-practising">
              Start practising
            </Button>
          {/if}
          <Button icon="plus" class="add-scores" onclick={openAdd} disabled={adding}>Add scores</Button>
          <Button variant="ghost" class="delete-setlist" onclick={() => (confirmingDelete = true)}>
            Delete setlist
          </Button>
        </div>

        {#if unplayable.length}
          <p class="notice unplayable-notice" role="status" data-unplayable={unplayable.length}>
            <span>
              {unplayable.length === 1 ? "1 score here can't be opened" : `${unplayable.length} scores here can't be opened`}
              ({[
                trashedCount ? `${trashedCount} in the trash` : "",
                unplayable.length - trashedCount ? `${unplayable.length - trashedCount} with the file missing` : "",
              ]
                .filter(Boolean)
                .join(", ")}). Start practising and Next step over {unplayable.length === 1 ? "it" : "them"}.
            </span>
            <Button size="sm" class="remove-unplayable" onclick={removeUnplayable} disabled={busy}>
              Remove {unplayable.length === 1 ? "it" : "them"} from this setlist
            </Button>
          </p>
        {/if}

        {#if adding}
          <Card as="section" class="add-panel">
            <div class="add-panel-head">
              <h2>Add scores</h2>
              <Button size="sm" class="close-add" onclick={() => (adding = false)}>Done</Button>
            </div>
            <label class="search-field">
              <Icon name="search" size={18} />
              <input
                class="candidate-search"
                type="text"
                placeholder="Search your library…"
                aria-label="Search your library"
                bind:value={candidateSearch}
              />
            </label>
            {#if shownCandidates.length === 0}
              <p class="quiet">
                {candidates.length === 0
                  ? "Every score in your library is already in this setlist."
                  : "No scores match that search."}
              </p>
            {:else}
              <ul class="candidates">
                {#each shownCandidates as s (s.id)}
                  <li class="add-candidate" data-score-id={s.id}>
                    <span class="candidate-text">
                      <span class="candidate-title">{s.title}</span>
                      {#if s.composer}<span class="candidate-composer">{s.composer}</span>{/if}
                      {#if where.has(s.id)}
                        <span class="candidate-where">{where.get(s.id)}</span>
                      {/if}
                    </span>
                    <Button size="sm" icon="plus" class="add-candidate-btn" onclick={() => add(s.id)} disabled={busy}
                      >Add</Button
                    >
                  </li>
                {/each}
              </ul>
            {/if}
          </Card>
        {/if}

        {#if detail.scores.length === 0}
          <Card tone="sunk" class="empty">
            <p class="empty-text">This setlist is empty. Add scores to build the order you want to work through.</p>
          </Card>
        {:else}
          <ol class="members" data-member-count={detail.scores.length}>
            {#each detail.scores as m, i (m.score.id)}
              <li
                class="member"
                class:deleted={!!m.score.deleted_at}
                class:missing={!!m.score.missing_since}
                data-score-id={m.score.id}
              >
                <span class="member-order">{i + 1}</span>
                <span class="member-body">
                  <span class="member-line">
                    {#if m.score.deleted_at}
                      <span class="member-title">{m.score.title}</span>
                      <span class="member-mark member-deleted" title="This score is in the trash.">in trash</span>
                    {:else}
                      <a class="member-title member-open" href={walkHref(id, m.score.id)}>{m.score.title}</a>
                      {#if m.score.missing_since}
                        <span
                          class="member-mark member-missing"
                          title="Fermata can't find this file. Put it back and scan again.">file missing</span
                        >
                      {/if}
                    {/if}
                  </span>
                  {#if where.has(m.score.id)}
                    <span class="member-where">{where.get(m.score.id)}</span>
                  {/if}
                  <span class="member-progress">{memberProgress(m.score)}</span>
                </span>
                <span class="member-controls">
                  <span class="reorder" role="group" aria-label={`Move ${m.score.title}`}>
                    <button
                      class="reorder-top"
                      title="Move to top"
                      aria-label={`Move ${m.score.title} to the top`}
                      onclick={() => move(i, 0, "reorder-top")}
                      disabled={busy || i === 0}>⤒</button
                    >
                    <button
                      class="reorder-up"
                      title="Move up"
                      aria-label={`Move ${m.score.title} up`}
                      onclick={() => move(i, i - 1, "reorder-up")}
                      disabled={busy || i === 0}>↑</button
                    >
                    <button
                      class="reorder-down"
                      title="Move down"
                      aria-label={`Move ${m.score.title} down`}
                      onclick={() => move(i, i + 1, "reorder-down")}
                      disabled={busy || i === detail.scores.length - 1}>↓</button
                    >
                    <button
                      class="reorder-bottom"
                      title="Move to bottom"
                      aria-label={`Move ${m.score.title} to the bottom`}
                      onclick={() => move(i, detail.scores.length - 1, "reorder-bottom")}
                      disabled={busy || i === detail.scores.length - 1}>⤓</button
                    >
                  </span>
                  <Button
                    size="sm"
                    variant="ghost"
                    class="remove-member"
                    title="Remove from setlist"
                    aria-label={`Remove ${m.score.title} from this setlist`}
                    onclick={() => remove(m.score.id)}
                    disabled={busy}>Remove</Button
                  >
                </span>
              </li>
            {/each}
          </ol>
        {/if}
      {/if}
    </main>

    <!-- Deleting asks first, and says what is kept. -->
    <Dialog
      bind:open={confirmingDelete}
      title="Delete this setlist?"
      class="confirm-delete"
      onclose={() => (deleteError = "")}
    >
      <p class="confirm-text">
        The setlist goes; your scores are kept, every one of them, in the library as they are.
      </p>
      {#if deleteError}
        <p class="delete-error" role="alert">{deleteError}</p>
      {/if}
      {#snippet actions()}
        <Button class="confirm-delete-no" onclick={() => (confirmingDelete = false)}>Keep</Button>
        <Button class="confirm-delete-yes" onclick={destroy} disabled={busy}>Delete</Button>
      {/snippet}
    </Dialog>
  </div>
{/if}

<style>
  .setlists,
  .setlist-detail {
    max-width: 880px;
    margin: 0 auto;
    padding: var(--space-7) var(--space-4) var(--space-9);
    color: var(--ink);
  }

  .page-head {
    margin-bottom: var(--space-6);
  }

  h1 {
    font-size: var(--text-4xl);
    line-height: var(--leading-tight);
    overflow-wrap: anywhere;
  }

  .setlist-title {
    font-size: var(--text-3xl);
  }

  .lede {
    margin: var(--space-2) 0 0;
    color: var(--ink-dim);
  }

  .back {
    display: inline-flex;
    align-items: center;
    gap: var(--space-1);
    min-height: var(--target-sm);
    margin: calc(-1 * var(--space-4)) 0 var(--space-2) calc(-1 * var(--space-1));
    color: var(--ink-dim);
    font-weight: var(--weight-semibold);
  }

  .back:hover {
    color: var(--accent-strong);
  }

  .title-row {
    display: flex;
    align-items: center;
    gap: var(--space-3);
    flex-wrap: wrap;
  }

  main {
    display: flex;
    flex-direction: column;
    gap: var(--space-4);
  }

  .quiet {
    margin: 0;
    color: var(--ink-dim);
  }

  .notice {
    margin: 0;
    display: flex;
    align-items: center;
    gap: var(--space-3);
    flex-wrap: wrap;
    background: var(--surface);
    border: 1px solid var(--line);
    border-left: 3px solid var(--caution);
    border-radius: var(--radius-sm);
    padding: var(--space-3) var(--space-4);
  }

  .notice > span {
    flex: 1 1 240px;
  }

  .empty-text {
    margin: 0;
    max-width: 52ch;
    color: var(--ink-dim);
    line-height: var(--leading-body);
  }

  input[type="text"] {
    min-height: var(--target-md);
    border-radius: var(--radius-md);
    background: var(--bg-raised);
    font-size: var(--text-md);
    padding: 0 var(--space-4);
  }

  /* --- list view --- */
  .create-setlist {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
  }

  .create-setlist input {
    flex: 1;
    min-width: 0;
  }

  .name-error {
    flex-basis: 100%;
    margin: 0;
    color: var(--danger);
    font-size: var(--text-sm);
  }

  .setlist-list {
    list-style: none;
    margin: 0;
    padding: 0;
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(min(100%, 320px), 1fr));
    gap: var(--space-3);
  }

  .setlist-list :global(.setlist-link) {
    display: flex;
    align-items: center;
    gap: var(--space-4);
    min-height: 80px;
    height: 100%;
  }

  .setlist-icon {
    flex: none;
    display: grid;
    place-items: center;
    width: var(--target-md);
    height: var(--target-md);
    border-radius: var(--radius-md);
    background: var(--surface-strong);
    color: var(--ink);
  }

  .setlist-text {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 2px;
  }

  .setlist-name {
    font: var(--weight-semibold) var(--text-xl) / var(--leading-tight) var(--font-display);
    color: var(--ink);
    overflow-wrap: anywhere;
  }

  .setlist-count {
    color: var(--ink-dim);
    font-size: var(--text-sm);
    font-variant-numeric: tabular-nums;
  }

  .setlist-go {
    color: var(--ink-muted);
  }

  /* --- detail view --- */
  .rename {
    display: flex;
    gap: var(--space-2);
    flex-wrap: wrap;
  }

  .rename input {
    flex: 1 1 240px;
    font: var(--weight-semibold) var(--text-xl) / 1.2 var(--font-display);
  }

  .detail-actions {
    display: flex;
    gap: var(--space-2);
    align-items: center;
    flex-wrap: wrap;
  }

  /* Destroying is never the accent: a quiet button in the colour of
     something that cannot be undone. */
  .detail-actions :global(.delete-setlist) {
    margin-left: auto;
    color: var(--danger);
  }

  .detail-actions :global(.delete-setlist:hover) {
    border-color: var(--danger);
    color: var(--danger);
  }

  .members {
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
  }

  .member {
    display: grid;
    grid-template-columns: auto minmax(0, 1fr) auto;
    align-items: center;
    gap: var(--space-2) var(--space-4);
    padding: var(--space-3) var(--space-3) var(--space-3) var(--space-4);
    background: var(--surface);
    border: 1px solid var(--line-soft);
    border-radius: var(--radius-lg);
  }

  .member.deleted {
    opacity: 0.7;
  }

  .member-order {
    min-width: 2ch;
    text-align: right;
    font: var(--weight-bold) var(--readout-sm) / 1 var(--font-ui);
    font-variant-numeric: var(--figures-readout);
    color: var(--ink-muted);
  }

  .member-body {
    display: flex;
    flex-direction: column;
    gap: 2px;
    min-width: 0;
  }

  .member-line {
    display: flex;
    align-items: baseline;
    gap: var(--space-2);
    flex-wrap: wrap;
  }

  .member-title {
    font: var(--weight-semibold) var(--text-xl) / var(--leading-tight) var(--font-display);
    color: var(--ink);
    overflow-wrap: anywhere;
  }

  a.member-open:hover {
    color: var(--accent-strong);
  }

  /* A member that can't be opened: said in words with a mark beside the
     title, in the caution ink rather than an error's. */
  .member-mark {
    font: var(--weight-semibold) var(--text-xs) / 1 var(--font-ui);
    letter-spacing: 0.04em;
    text-transform: uppercase;
    color: var(--caution);
    border: 1px solid var(--caution-line);
    border-radius: var(--radius-pill);
    padding: 3px 8px;
  }

  .member-where,
  .candidate-where {
    font-size: var(--text-sm);
    color: var(--ink-dim);
    overflow-wrap: anywhere;
  }

  .member-progress {
    font-size: var(--text-sm);
    color: var(--ink-dim);
    font-variant-numeric: tabular-nums;
  }

  .member-controls {
    display: flex;
    align-items: center;
    gap: var(--space-1);
  }

  .reorder {
    display: inline-flex;
    padding: 2px;
    gap: 2px;
    border-radius: var(--radius-md);
    border: 1px solid var(--control-line);
    background: var(--bg-raised);
  }

  .reorder button {
    width: var(--target-sm);
    height: 36px;
    padding: 0;
    border: 0;
    border-radius: var(--radius-sm);
    background: transparent;
    color: var(--ink);
    font-size: var(--text-lg);
    line-height: 1;
  }

  .reorder button:hover:not(:disabled) {
    background: var(--surface-active);
  }

  .reorder button:focus-visible {
    outline: 2px solid var(--focus-ring);
    outline-offset: 1px;
  }

  .reorder button:disabled {
    opacity: 0.35;
    cursor: default;
  }

  /* On a phone the controls take a row of their own under the title. */
  @media (max-width: 599px) {
    .member {
      grid-template-columns: auto minmax(0, 1fr);
    }

    .member-controls {
      grid-column: 2;
      justify-content: space-between;
    }
  }

  /* --- adding --- */
  main :global(.add-panel) {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
  }

  .add-panel-head {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: var(--space-3);
  }

  .add-panel-head h2 {
    font-size: var(--text-xl);
  }

  .search-field {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    padding-left: var(--space-4);
    border: 1px solid var(--control-line);
    border-radius: var(--radius-md);
    background: var(--bg-raised);
    color: var(--ink-dim);
  }

  .search-field:focus-within {
    border-color: var(--accent);
  }

  .search-field input {
    flex: 1;
    min-width: 0;
    border: 0;
    background: transparent;
    padding-left: 0;
  }

  .search-field input:focus {
    outline: none;
  }

  .candidates {
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    flex-direction: column;
    max-height: 24rem;
    overflow-y: auto;
  }

  .add-candidate {
    display: flex;
    align-items: center;
    gap: var(--space-3);
    padding: var(--space-2) 0;
    border-bottom: 1px solid var(--line-soft);
  }

  .add-candidate:last-child {
    border-bottom: 0;
  }

  .candidate-text {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-wrap: wrap;
    align-items: baseline;
    gap: 2px var(--space-2);
  }

  .candidate-title {
    font-weight: var(--weight-semibold);
    color: var(--ink);
  }

  .candidate-composer {
    font-size: var(--text-sm);
    color: var(--ink-dim);
  }

  .setlist-detail :global(.confirm-delete-yes) {
    color: var(--danger);
  }

  .setlist-detail :global(.confirm-delete-yes:hover) {
    border-color: var(--danger);
  }

  .confirm-text {
    margin: 0;
  }

  .delete-error {
    margin: var(--space-3) 0 0;
    padding: var(--space-2) var(--space-3);
    border-left: 3px solid var(--caution);
    border-radius: var(--radius-sm);
    background: var(--surface);
    color: var(--ink);
  }
</style>
