<script>
  // Which positions get answered incorrectly, and how often (#235), grouped
  // by position-counts.js. Counts only.
  import { api } from "../api.js";
  import {
    ATTEMPT_FETCH_LIMIT,
    NO_POSITIONS_STATEMENT,
    positionCounts,
    positionStatement,
    truncationStatement,
  } from "./position-counts.js";

  // `refreshToken`: any value the caller changes to make this refetch.
  let { drill = "fret_to_note", refreshToken = 0 } = $props();

  let rows = $state([]);
  let loaded = $state(false);
  let loadError = $state("");
  // How much of the record the fetch got, so a list capped at
  // ATTEMPT_FETCH_LIMIT says so.
  let truncated = $state(false);
  let returnedCount = $state(0);
  let total = $state(0);

  async function load() {
    try {
      const response = await api.trainerAttempts({
        drill,
        correct: false,
        limit: ATTEMPT_FETCH_LIMIT,
      });
      rows = positionCounts(response.attempts);
      returnedCount = response.attempts.length;
      total = response.total;
      truncated = response.truncated;
      loadError = "";
    } catch (e) {
      loadError = e?.message || "The positions answered incorrectly could not be loaded.";
    } finally {
      loaded = true;
    }
  }

  $effect(() => {
    // Read only so the effect re-runs when it changes.
    refreshToken;
    load();
  });
</script>

<section
  class="position-counts"
  data-loaded={loaded ? "1" : "0"}
  data-row-count={rows.length}
  data-truncated={truncated ? "1" : "0"}
  aria-live="polite"
>
  <h2>Positions answered incorrectly</h2>
  {#if loadError}
    <p class="notice load-error">{loadError}</p>
  {:else if !loaded}
    <p class="quiet">Loading…</p>
  {:else}
    {#if rows.length === 0}
      <p class="quiet empty-state">{NO_POSITIONS_STATEMENT}</p>
    {:else}
      {#if truncated}
        <p class="quiet truncated">{truncationStatement({ returned: returnedCount, total })}</p>
      {/if}
      <ol>
        {#each rows as row (`${row.string}:${row.fret}`)}
          <li data-string={row.string} data-fret={row.fret} data-count={row.count}>
            {positionStatement(row)}
          </li>
        {/each}
      </ol>
    {/if}
  {/if}
</section>

<style>
  .position-counts {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    padding: var(--space-4) var(--space-5);
    background: var(--bg-raised);
    border: 1px solid var(--line-soft);
    border-radius: var(--radius-lg);
  }

  h2 {
    margin: 0;
    font: var(--weight-semibold) var(--text-xs) / 1.2 var(--font-ui);
    letter-spacing: var(--tracking-overline);
    text-transform: uppercase;
    color: var(--ink-dim);
  }

  .quiet,
  .empty-state {
    margin: 0;
    color: var(--ink-dim);
    font-size: var(--text-sm);
    line-height: var(--leading-body);
  }

  ol {
    margin: 0;
    padding: 0 0 0 var(--space-5);
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
  }

  li {
    font-size: var(--text-md);
    color: var(--ink);
    font-variant-numeric: tabular-nums;
  }

  .notice {
    margin: 0;
    font-size: var(--text-sm);
    color: var(--ink);
    background: var(--surface);
    border: 1px solid var(--line-soft);
    border-radius: var(--radius-sm);
    padding: var(--space-2) var(--space-3);
  }
</style>
