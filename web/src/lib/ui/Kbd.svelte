<script>
  // A key, as a shortcut hint: <Kbd keys="N" /> or <Kbd>Ctrl K</Kbd>.
  let { keys = "", class: className = "", children, ...rest } = $props();
</script>

<kbd class={["ui-kbd", className]} {...rest}>
  {#if children}{@render children()}{:else}{keys}{/if}
</kbd>

<style>
  .ui-kbd {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    min-width: 1.75em;
    font: var(--weight-semibold) 11px/1 var(--font-ui);
    color: var(--ink-muted);
    background: var(--bg-raised);
    border: 1px solid var(--line);
    border-bottom-width: 2px;
    border-radius: var(--radius-xs);
    padding: 3px 6px;
    white-space: nowrap;
  }
</style>
