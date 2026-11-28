<script>
  // The head of a piece's folio: the way back, the piece, its tabs and the page's
  // actions. Viewer.svelte owns everything it shows; this lays it out.
  import Icon from "./ui/Icon.svelte";

  let {
    back, // { href, label }
    title,
    subtitle = "",
    tabs = [], // [{ id, label, href, count?, countLabel?, className? }]
    current = null,
    floating = false, // over the page, as on the stand, so nothing pushes the music down
    concealed = false, // floating only
    barHeight = $bindable(0), // the bar alone
    height = $bindable(0), // the whole header, details row and all
    walk = null,
    actions = null,
    details = null,
  } = $props();
</script>

<header class="folio-header" class:floating class:concealed class:walking={!!walk} bind:clientHeight={height}>
  <div class="folio-bar" bind:clientHeight={barHeight}>
    <a class="back" href={back.href} title={`Back to ${back.label}`}>
      <Icon name="chevron-left" size={22} stroke={2.2} />
      <span class="back-label">{back.label}</span>
    </a>
    <div class="titles">
      <!-- No empty heading while the title loads or when there is none. -->
      {#if title}<h1 class="title">{title}</h1>{/if}
      {#if subtitle}<span class="sub">{subtitle}</span>{/if}
    </div>
    {@render walk?.()}
    {#if tabs.length}
      <nav class="folio-tabs" aria-label="This score">
        {#each tabs as tab (tab.id)}
          <a
            class={["folio-tab", tab.className, { on: tab.id === current }]}
            href={tab.href}
            data-tab={tab.id}
            aria-current={tab.id === current ? "page" : undefined}
            aria-label={tab.count ? `${tab.label}, ${tab.countLabel ?? tab.count}` : undefined}
          >
            {tab.label}
            {#if tab.count}<b class="count">{tab.count}</b>{/if}
          </a>
        {/each}
      </nav>
    {/if}
    {#if actions}
      <div class="actions">{@render actions()}</div>
    {/if}
  </div>
  {@render details?.()}
</header>

<style>
  .folio-header {
    flex: none;
    position: relative;
    z-index: 6;
    background: var(--bg-raised);
    border-bottom: 1px solid var(--line-soft);
  }

  /* On the stand: over the page, translucent, and out of the way on a tap. */
  .floating {
    position: absolute;
    top: 0;
    left: 0;
    right: 0;
    padding-top: env(safe-area-inset-top);
    background: var(--bar-bg);
    backdrop-filter: blur(14px);
    transition:
      transform 0.18s ease-out,
      opacity 0.18s ease-out,
      visibility 0s linear 0s;
  }

  .floating.concealed {
    transform: translateY(-100%);
    opacity: 0;
    visibility: hidden;
    transition:
      transform 0.18s ease-in,
      opacity 0.18s ease-in,
      visibility 0s linear 0.18s;
  }

  @media (prefers-reduced-motion: reduce) {
    .floating,
    .floating.concealed {
      transition: none;
    }
  }

  .folio-bar {
    --bar-pad-left: var(--space-2);
    --bar-pad-right: var(--space-4);
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    column-gap: var(--space-4);
    min-height: var(--target-lg);
    padding: 0 var(--bar-pad-right) 0 var(--bar-pad-left);
  }

  .back {
    flex: none;
    display: inline-flex;
    align-items: center;
    gap: 2px;
    height: var(--target-md);
    padding: 0 var(--space-3) 0 var(--space-1);
    border-radius: var(--radius-md);
    color: var(--ink-dim);
    font: var(--weight-semibold) var(--text-md) / 1 var(--font-ui);
    white-space: nowrap;
    max-width: 14rem;
  }

  .back-label {
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .back:hover {
    color: var(--ink);
  }

  .back:focus-visible,
  .folio-tab:focus-visible {
    outline: 2px solid var(--focus-ring);
    outline-offset: -2px;
  }

  .titles {
    flex: 1;
    min-width: 0;
    display: flex;
    align-items: baseline;
    column-gap: var(--space-3);
    padding: var(--space-2) 0;
    overflow: hidden;
  }

  .title {
    font-family: var(--font-display);
    font-size: var(--text-xl);
    font-weight: var(--weight-semibold);
    line-height: var(--leading-tight);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    min-width: 0;
  }

  .sub {
    font-family: var(--font-display);
    font-style: italic;
    font-size: var(--text-md);
    color: var(--ink-dim);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    min-width: 0;
    flex-shrink: 1000;
  }

  .folio-tabs {
    flex: none;
    display: flex;
    align-self: stretch;
  }

  .folio-tab {
    position: relative;
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
    min-height: var(--target-md);
    padding: 0 var(--space-4);
    color: var(--ink-dim);
    font: var(--weight-semibold) var(--text-md) / 1 var(--font-ui);
    white-space: nowrap;
  }

  .folio-tab:hover {
    color: var(--ink);
  }

  .folio-tab.on {
    color: var(--ink);
  }

  .folio-tab.on::after {
    content: "";
    position: absolute;
    left: var(--space-3);
    right: var(--space-3);
    bottom: -1px;
    height: 2px;
    border-radius: 1px;
    background: var(--accent);
  }

  /* A count, not an alarm: the same quiet figure wherever it is shown. */
  .count {
    min-width: 22px;
    padding: 3px 6px;
    border-radius: var(--radius-pill);
    background: var(--surface-strong);
    color: var(--ink-dim);
    font: var(--weight-semibold) var(--text-xs) / 1 var(--font-ui);
    font-variant-numeric: var(--figures-readout);
    text-align: center;
  }

  .actions {
    flex: none;
    display: flex;
    align-items: center;
    gap: var(--space-2);
    margin-left: auto;
  }

  /* Narrower, or with a setlist walk in the bar: the tabs take a row of their
     own, so none is pushed out of reach. */
  @media (max-width: 1279px) {
    .walking .folio-tabs {
      order: 10;
      flex-basis: calc(100% + var(--bar-pad-left) + var(--bar-pad-right));
      margin: 0 calc(-1 * var(--bar-pad-right)) 0 calc(-1 * var(--bar-pad-left));
      border-top: 1px solid var(--line-soft);
    }

    .walking .folio-tab {
      flex: 1;
      justify-content: center;
      padding: 0 var(--space-2);
    }
  }

  @media (max-width: 959px) {
    .folio-tabs {
      order: 10;
      flex-basis: calc(100% + var(--bar-pad-left) + var(--bar-pad-right));
      margin: 0 calc(-1 * var(--bar-pad-right)) 0 calc(-1 * var(--bar-pad-left));
      border-top: 1px solid var(--line-soft);
    }

    .folio-tab {
      flex: 1;
      justify-content: center;
      padding: 0 var(--space-2);
    }
  }

  @media (max-width: 599px) {
    .folio-bar {
      --bar-pad-right: var(--space-3);
      column-gap: var(--space-2);
    }

    .back {
      padding-right: var(--space-1);
    }

    .back-label {
      position: absolute;
      width: 1px;
      height: 1px;
      overflow: hidden;
      clip-path: inset(50%);
      white-space: nowrap;
    }

    .titles {
      flex-direction: column;
      align-items: flex-start;
      row-gap: 2px;
    }

    .title {
      font-size: var(--text-lg);
      max-width: 100%;
    }

    .sub {
      font-size: var(--text-sm);
      max-width: 100%;
    }
  }
</style>
