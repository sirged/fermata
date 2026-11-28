<script>
  // Lays out the rows disclosureRows() selects (#155); the rules are in disclosures.js.
  import { disclosureRows } from "./disclosures.js";

  let { transcription = null } = $props();

  let rows = $derived(disclosureRows(transcription));

  // Plain text, not links. `barsLabel` replaces "bar"/"page" ("near bar" for
  // a nearest-bar list).
  function barsText(row) {
    const unit = row.barsLabel ?? (row.barUnit === "page" ? "page" : "bar");
    const label = row.bars.length === 1 ? unit : `${unit}s`;
    return `${label} ${row.bars.join(", ")}`;
  }

  // A measured flag row is present only when true, so it shows its label
  // alone; an unmeasured one still says "not measured".
  function showsValue(row) {
    return row.kind !== "flag" || !row.measured;
  }
</script>

{#if rows.length}
  <!-- The counts are detail, so they wait behind a summary line. -->
  <details class="disclosures" data-testid="disclosures">
    <summary class="disclosures-title">What the transcription couldn't place ({rows.length})</summary>
    <ul role="list">
      {#each rows as row (row.key)}
        {@const withValue = showsValue(row)}
        <li class="disclosure-row" data-disclosure={row.key}>
          <span class="disclosure-label" class:standalone={!withValue}>{row.label}</span>
          {#if withValue}
            {#if row.measured}
              <span class="disclosure-value">{row.value}</span>
            {:else}
              <span class="disclosure-value not-measured">not measured</span>
            {/if}
          {/if}
          {#if row.measured && row.bars.length}
            <span class="disclosure-bars">{barsText(row)}</span>
          {/if}
        </li>
      {/each}
    </ul>
  </details>
{/if}

<style>
  /* The provenance block's quiet register: a fact, not a fault. */
  .disclosures {
    margin: 10px 16px 0;
    font-size: 11.5px;
    color: var(--ink-dim);
  }

  .disclosures-title {
    margin: 0 0 4px;
    font-weight: 600;
    letter-spacing: 0.01em;
    cursor: pointer;
  }

  .disclosures ul {
    margin: 0;
    padding: 0;
    /* Safari drops list semantics with list-style: none; role="list" restores them. */
    list-style: none;
    display: flex;
    flex-direction: column;
    gap: 2px;
  }

  .disclosure-row {
    display: flex;
    flex-wrap: wrap;
    align-items: baseline;
    gap: 4px 8px;
  }

  .disclosure-label {
    color: var(--ink);
  }

  /* No value, so no trailing colon. */
  .disclosure-label:not(.standalone)::after {
    content: ":";
  }

  .disclosure-value {
    font-weight: 600;
    color: var(--ink);
  }

  .disclosure-value.not-measured {
    font-weight: 400;
    font-style: italic;
    color: var(--ink-dim);
  }

  .disclosure-bars {
    color: var(--ink-dim);
  }
</style>
