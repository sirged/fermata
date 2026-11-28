<script>
  // A folio part whose chunk didn't arrive (viewer-parts.js), with a retry.
  import { PART_LOAD_MESSAGE } from "./viewer-parts.js";

  let { onRetry } = $props();
</script>

<div class="part-error" role="alert">
  <p>{PART_LOAD_MESSAGE}</p>
  <button onclick={onRetry}>Try again</button>
</div>

<style>
  .part-error {
    margin: auto;
    padding: var(--space-5);
    text-align: center;
    color: var(--ink-dim);
  }
</style>
