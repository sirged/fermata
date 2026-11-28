<script>
  // A row of options of which exactly one is chosen, as one radio group.
  import Icon from "./Icon.svelte";
  import { stepChoice, tabStop as tabStopFor } from "./segmented.js";

  let {
    options = [], // [{ value, label, icon?, disabled?, class?, title?, keys? }] or strings
    value = $bindable(),
    label, // required: the group's accessible name
    onchange = null,
    size = "md",
    controlled = false, // shows only `value` as the page sets it; a press just asks via onchange
    focusOnPress = true, // false leaves focus put on a pointer press
    class: className = "",
    ...rest
  } = $props();

  const items = $derived(options.map((o) => (typeof o === "object" ? o : { value: o, label: String(o) })));
  // Where Tab lands: the chosen option, or the first that can be chosen.
  const tabStop = $derived(tabStopFor(items, value));

  let group = $state();

  function choose(next) {
    if (next === value) return;
    if (!controlled) value = next;
    onchange?.(next);
  }

  function onkeydown(event) {
    const next = stepChoice(items, value, event.key);
    if (next == null) return;
    event.preventDefault();
    choose(next);
    const index = items.findIndex((o) => o.value === next);
    group?.querySelectorAll('[role="radio"]')[index]?.focus();
  }
</script>

<div
  bind:this={group}
  class={["ui-segmented", `size-${size}`, className]}
  role="radiogroup"
  aria-label={label}
  tabindex="-1"
  {onkeydown}
  {...rest}
>
  {#each items as option (option.value)}
    <button
      type="button"
      role="radio"
      class={["ui-segment", option.class]}
      aria-checked={option.value === value}
      tabindex={option.value === tabStop ? 0 : -1}
      disabled={option.disabled}
      data-value={option.value}
      title={option.title}
      aria-keyshortcuts={option.keys}
      onclick={() => choose(option.value)}
      onmousedown={focusOnPress ? undefined : (e) => e.preventDefault()}
    >
      {#if option.icon}<Icon name={option.icon} size={size === "sm" ? 16 : 18} />{/if}<span>{option.label}</span>
    </button>
  {/each}
</div>

<style>
  .ui-segmented {
    display: inline-flex;
    flex: none;
    gap: 2px;
    padding: 3px;
    border-radius: var(--radius-md);
    background: var(--bg-raised);
    border: 1px solid var(--control-line);
  }

  .ui-segmented:focus {
    outline: none;
  }

  .ui-segment {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
    height: 40px;
    padding: 0 var(--space-4);
    border: 0;
    border-radius: calc(var(--radius-md) - 3px);
    background: transparent;
    color: var(--ink-dim);
    font: var(--weight-semibold) 14px / 1 var(--font-ui);
    white-space: nowrap;
    cursor: pointer;
  }

  .ui-segment:hover {
    color: var(--ink);
  }

  .ui-segment:focus-visible {
    outline: 2px solid var(--focus-ring);
    outline-offset: 1px;
  }

  .ui-segment:disabled {
    opacity: 0.45;
    cursor: default;
  }

  .ui-segment[aria-checked="true"] {
    background: var(--segment-on-bg);
    color: var(--segment-on-ink);
  }

  .size-sm .ui-segment {
    height: 32px;
    padding: 0 var(--space-3);
    font-size: var(--text-sm);
  }
</style>
