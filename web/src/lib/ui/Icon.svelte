<script>
  // One icon from icons.js in the text colour. Without a `label` it is hidden
  // from assistive tech; `size` is px, `stroke` on the 24-unit grid.
  import { ICONS } from "./icons.js";

  let { name, size = 20, label = null, stroke = 1.75, class: className = "", ...rest } = $props();

  const parts = $derived(ICONS[name] ?? []);
</script>

<svg
  class={["ui-icon", className]}
  width={size}
  height={size}
  viewBox="0 0 24 24"
  fill="none"
  stroke="currentColor"
  stroke-width={stroke}
  stroke-linecap="round"
  stroke-linejoin="round"
  role={label ? "img" : undefined}
  aria-label={label || undefined}
  aria-hidden={label ? undefined : "true"}
  focusable="false"
  data-icon={name}
  {...rest}
>
  {#each parts as [tag, attributes], i (i)}
    <svelte:element this={tag} {...attributes} />
  {/each}
</svg>

<style>
  .ui-icon {
    flex: none;
    display: block;
  }
</style>
