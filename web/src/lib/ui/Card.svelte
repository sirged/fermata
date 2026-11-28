<script>
  // A panel that groups one thing. tone: "plain", "accent" (the one card holding
  // the next action) or "sunk" (a well inside another panel).
  let { as = "div", href = null, tone = "plain", pad = "md", class: className = "", children, ...rest } = $props();

  const tag = $derived(href ? "a" : as);
</script>

<svelte:element
  this={tag}
  {href}
  class={["ui-card", `tone-${tone}`, `pad-${pad}`, { link: !!href }, className]}
  {...rest}
>
  {@render children?.()}
</svelte:element>

<style>
  .ui-card {
    display: block;
    border-radius: var(--radius-lg);
    background: var(--surface);
    border: 1px solid var(--line-soft);
    color: var(--ink);
    padding: var(--space-4) 18px;
  }

  .pad-sm {
    padding: var(--space-3) var(--space-4);
  }

  .pad-lg {
    padding: var(--space-6);
    border-radius: var(--radius-xl);
  }

  .tone-accent {
    background: var(--accent-wash);
    border-color: var(--accent-line);
  }

  .tone-sunk {
    background: var(--bg-raised);
  }

  .link {
    text-decoration: none;
    cursor: pointer;
    transition: border-color 0.15s;
  }

  .link:hover {
    border-color: var(--accent-line);
  }

  .link:focus-visible {
    outline: 2px solid var(--focus-ring);
    outline-offset: 2px;
  }
</style>
