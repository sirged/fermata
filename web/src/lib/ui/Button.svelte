<script>
  // A button, or a link drawn as one when `href` is given.
  import Icon from "./Icon.svelte";
  import Kbd from "./Kbd.svelte";

  let {
    variant = "secondary", // "primary" is kept for a screen's next action
    size = "md",
    icon = null,
    iconEnd = null,
    kbd = null, // a shortcut hint, announced as aria-keyshortcuts
    full = false,
    href = null,
    type = "button",
    class: className = "",
    children,
    ...rest
  } = $props();

  const classes = $derived(["ui-btn", `variant-${variant}`, `size-${size}`, { full }, className]);
  const iconSize = $derived(size === "lg" ? 22 : 20);
</script>

{#snippet content()}
  {#if icon}<Icon name={icon} size={iconSize} />{/if}
  {#if children}<span class="ui-btn-label">{@render children()}</span>{/if}
  {#if iconEnd}<Icon name={iconEnd} size={iconSize} />{/if}
  <!-- Announced as the button's shortcut, not read as part of its name. -->
  {#if kbd}<Kbd keys={kbd} aria-hidden="true" />{/if}
{/snippet}

{#if href}
  <a {href} class={classes} aria-keyshortcuts={kbd || undefined} {...rest}>{@render content()}</a>
{:else}
  <button {type} class={classes} aria-keyshortcuts={kbd || undefined} {...rest}>{@render content()}</button>
{/if}

<style>
  .ui-btn {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: var(--space-2);
    height: var(--target-md);
    padding: 0 18px;
    border-radius: var(--radius-md);
    border: 1px solid var(--control-line);
    background: var(--surface);
    color: var(--ink);
    font: var(--weight-semibold) var(--text-md) / 1 var(--font-ui);
    white-space: nowrap;
    text-decoration: none;
    cursor: pointer;
  }

  .ui-btn:hover {
    border-color: var(--accent);
  }

  .ui-btn:focus-visible {
    outline: 2px solid var(--focus-ring);
    outline-offset: 2px;
  }

  .ui-btn:disabled,
  .ui-btn[aria-disabled="true"] {
    opacity: 0.5;
    cursor: default;
    border-color: var(--control-line);
  }

  .size-sm {
    height: var(--target-sm);
    padding: 0 14px;
    font-size: var(--text-sm);
    border-radius: var(--radius-sm);
  }

  .size-lg {
    height: 56px;
    padding: 0 22px;
    font-size: 16px;
    border-radius: var(--radius-lg);
  }

  .full {
    width: 100%;
  }

  .variant-primary {
    background: var(--accent);
    border-color: var(--accent);
    color: var(--ink-on-accent);
  }

  .variant-primary:hover {
    background: var(--accent-strong);
    border-color: var(--accent-strong);
  }

  .variant-ghost {
    background: transparent;
    border-color: transparent;
    color: var(--ink-dim);
  }

  .variant-ghost:hover {
    color: var(--ink);
    border-color: var(--control-line);
  }

  /* A hint takes the button's ink; only its outline fades, as faded text
     would fall short of 4.5:1 on the accent. */
  .variant-primary :global(.ui-kbd) {
    color: inherit;
    background: transparent;
    border-color: color-mix(in srgb, currentColor 45%, transparent);
  }

  .ui-btn-label {
    overflow: hidden;
    text-overflow: ellipsis;
  }
</style>
