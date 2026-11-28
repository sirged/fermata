<script>
  // A pill for a filter or a tag: "Recent", "Studies 24".
  import Icon from "./Icon.svelte";

  let {
    label = "",
    count = null,
    selected = null, // true or false makes it a toggle; null, a plain button
    icon = null,
    href = null,
    class: className = "",
    children,
    ...rest
  } = $props();

  const classes = $derived(["ui-chip", { on: !!selected }, className]);
</script>

{#snippet content()}
  {#if icon}<Icon name={icon} size={16} />{/if}
  <span class="ui-chip-label">{#if children}{@render children()}{:else}{label}{/if}</span>
  {#if count != null}<span class="ui-chip-count">{count}</span>{/if}
{/snippet}

{#if href}
  <a {href} class={classes} aria-current={selected ? "true" : undefined} {...rest}>{@render content()}</a>
{:else}
  <button
    type="button"
    class={classes}
    aria-pressed={selected == null ? undefined : String(!!selected)}
    {...rest}
  >
    {@render content()}
  </button>
{/if}

<style>
  .ui-chip {
    flex: none;
    display: inline-flex;
    align-items: center;
    gap: 7px;
    height: var(--target-sm);
    padding: 0 15px;
    border-radius: var(--radius-pill);
    border: 1px solid var(--control-line);
    background: transparent;
    color: var(--ink-dim);
    font: var(--weight-semibold) 14px / 1 var(--font-ui);
    white-space: nowrap;
    text-decoration: none;
    cursor: pointer;
  }

  .ui-chip:hover {
    color: var(--ink);
    border-color: var(--accent-line);
  }

  .ui-chip:focus-visible {
    outline: 2px solid var(--focus-ring);
    outline-offset: 2px;
  }

  .ui-chip-count {
    color: var(--ink-muted);
    font-weight: var(--weight-medium);
    font-variant-numeric: var(--figures-readout);
  }

  .on {
    background: var(--chip-on-bg);
    border-color: var(--chip-on-line);
    color: var(--chip-on-ink);
  }

  .on:hover {
    color: var(--chip-on-ink);
    border-color: var(--chip-on-line);
  }

  .on .ui-chip-count {
    color: inherit;
    opacity: 0.75;
  }
</style>
