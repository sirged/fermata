<script>
  // How far through something is: a thin bar, filled in proportion. `valueText`
  // is the figures in words; "value of max" by default.
  let { value = 0, max = 1, label, valueText = null, tone = "accent", class: className = "", ...rest } = $props();

  const done = $derived(max > 0 ? Math.min(1, Math.max(0, value / max)) : 0);
</script>

<div
  class={["ui-progress", `tone-${tone}`, className]}
  role="progressbar"
  aria-label={label}
  aria-valuemin="0"
  aria-valuemax={max}
  aria-valuenow={value}
  aria-valuetext={valueText ?? `${value} of ${max}`}
  {...rest}
>
  <span class="done" style:width="{done * 100}%"></span>
</div>

<style>
  .ui-progress {
    position: relative;
    height: 8px;
    border-radius: var(--radius-pill);
    background: var(--surface-strong);
    overflow: hidden;
  }

  .done {
    position: absolute;
    inset: 0 auto 0 0;
    border-radius: inherit;
    background: var(--accent);
  }

  .tone-status .done {
    background: var(--status-confirmed);
  }
</style>
