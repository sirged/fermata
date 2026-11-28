<script>
  // A square button holding one icon.
  import Icon from "./Icon.svelte";

  let {
    label, // required: the accessible name and tooltip
    icon,
    variant = "ghost",
    size = "md",
    pressed = null, // true or false makes it a toggle; null, a plain button
    href = null,
    type = "button",
    class: className = "",
    ...rest
  } = $props();

  const classes = $derived(["ui-icon-btn", `variant-${variant}`, `size-${size}`, className]);
  const iconSize = $derived({ sm: 18, md: 22, lg: 26, xl: 30 }[size] ?? 22);
</script>

{#if href}
  <a {href} class={classes} aria-label={label} title={label} {...rest}>
    <Icon name={icon} size={iconSize} />
  </a>
{:else}
  <button
    {type}
    class={classes}
    aria-label={label}
    title={label}
    aria-pressed={pressed == null ? undefined : String(!!pressed)}
    {...rest}
  >
    <Icon name={icon} size={iconSize} />
  </button>
{/if}

<style>
  .ui-icon-btn {
    flex: none;
    display: inline-grid;
    place-items: center;
    width: var(--target-md);
    height: var(--target-md);
    padding: 0;
    border-radius: var(--radius-md);
    border: 1px solid transparent;
    background: transparent;
    color: var(--ink-dim);
    cursor: pointer;
  }

  .ui-icon-btn:hover {
    color: var(--ink);
    border-color: var(--control-line);
  }

  .ui-icon-btn:focus-visible {
    outline: 2px solid var(--focus-ring);
    outline-offset: 2px;
  }

  .ui-icon-btn:disabled {
    opacity: 0.5;
    cursor: default;
  }

  .size-sm {
    width: var(--target-sm);
    height: var(--target-sm);
    border-radius: var(--radius-sm);
  }

  .size-lg {
    width: var(--target-lg);
    height: var(--target-lg);
    border-radius: var(--radius-lg);
  }

  .size-xl {
    width: var(--target-xl);
    height: var(--target-xl);
    border-radius: var(--radius-pill);
  }

  .variant-boxed {
    background: var(--surface);
    border-color: var(--control-line);
    color: var(--ink);
  }

  .variant-primary {
    background: var(--accent);
    border-color: var(--accent);
    color: var(--ink-on-accent);
  }

  .variant-primary:hover {
    background: var(--accent-strong);
    border-color: var(--accent-strong);
    color: var(--ink-on-accent);
  }

  .ui-icon-btn[aria-pressed="true"] {
    background: var(--chip-on-bg);
    border-color: var(--chip-on-line);
    color: var(--chip-on-ink);
  }
</style>
