<script>
  // A setlist walk's controls inside a gig HUD, which hides the header they
  // normally sit in. Viewer.svelte builds `walk`.
  let { walk = null } = $props();
</script>

{#if walk}
  <span class="gig-walk" data-gig-walk={walk.position}>
    <button
      class="gig-walk-prev"
      disabled={!walk.prev}
      onclick={walk.onPrev}
      aria-label={walk.prev ? `Previous: ${walk.prev.title}` : "No earlier score"}
      title={walk.prev ? `Previous: ${walk.prev.title}` : "No earlier score"}
      aria-keyshortcuts="["
    >
      ‹
    </button>
    <span class="gig-walk-position" title={walk.name}>{walk.position}</span>
    <button
      class="gig-walk-next"
      disabled={!walk.next}
      onclick={walk.onNext}
      title={walk.next ? `Next: ${walk.next.title}` : "This is the last score"}
      aria-keyshortcuts="]"
    >
      {walk.next ? `Next: ${walk.next.title}` : "Last score"}
    </button>
  </span>
{/if}

<style>
  .gig-walk {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
    min-width: 0;
  }

  /* Targets a hand finds at a stand: as tall as the HUD's other controls,
     outlined so they read as buttons over the page. */
  .gig-walk button {
    min-height: var(--target-sm);
    padding: 0 var(--space-3);
    border: 1px solid var(--control-line);
    border-radius: var(--radius-sm);
    background: var(--surface);
    color: var(--ink);
    font: var(--weight-semibold) var(--text-sm) / 1 var(--font-ui);
  }

  .gig-walk button:hover:not(:disabled) {
    border-color: var(--accent);
  }

  .gig-walk button:focus-visible {
    outline: 2px solid var(--focus-ring);
    outline-offset: 2px;
  }

  .gig-walk button:disabled {
    opacity: 0.45;
    cursor: default;
  }

  .gig-walk .gig-walk-prev {
    min-width: var(--target-sm);
    font-size: var(--text-xl);
  }

  .gig-walk-position {
    font: var(--weight-semibold) var(--text-sm) / 1 var(--font-ui);
    color: var(--ink-dim);
    font-variant-numeric: var(--figures-readout);
    white-space: nowrap;
  }

  .gig-walk-next {
    max-width: 14rem;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
</style>
