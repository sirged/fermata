<script>
  // One bar's review status (proof.py's names) as a shape and a colour, so it
  // reads without colour. `decorative` hides it when words beside it say the same.
  import { statusInfo } from "./bar-status.js";

  let { status = "unchecked", size = 12, label = null, decorative = false, class: className = "", ...rest } = $props();

  const info = $derived(statusInfo(status));
</script>

<svg
  class={["ui-status-mark", `shape-${info.shape}`, className]}
  width={size}
  height={size}
  viewBox="0 0 12 12"
  role={decorative ? undefined : "img"}
  aria-label={decorative ? undefined : (label ?? info.label)}
  aria-hidden={decorative ? "true" : undefined}
  focusable="false"
  data-status={status}
  data-shape={info.shape}
  {...rest}
>
  {#if info.shape === "triangle"}
    <path d="M6 1.4 10.9 10H1.1Z" fill="currentColor" />
  {:else if info.shape === "diamond"}
    <path d="M6 1 11 6 6 11 1 6Z" fill="currentColor" />
  {:else if info.shape === "tick"}
    <path
      d="M1.8 6.4 4.7 9.2 10.4 2.9"
      fill="none"
      stroke="currentColor"
      stroke-width="2.2"
      stroke-linecap="round"
      stroke-linejoin="round"
    />
  {:else}
    <circle cx="6" cy="6" r="3.9" fill="none" stroke="currentColor" stroke-width="1.7" />
  {/if}
</svg>

<style>
  .ui-status-mark {
    flex: none;
    display: inline-block;
    vertical-align: middle;
  }

  .shape-ring {
    color: var(--status-unchecked);
  }

  .shape-triangle {
    color: var(--status-to-check);
  }

  .shape-diamond {
    color: var(--status-fixed);
  }

  .shape-tick {
    color: var(--status-confirmed);
  }
</style>
