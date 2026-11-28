<script>
  // Why the play controls are disabled while the audition sound loads, with a
  // retry. The live region stays in the DOM so the change is announced.
  import { getAudition, prepareAudition } from "./audition.svelte.js";

  const audition = getAudition();
</script>

<span class="sound-status" role="status" data-sound={audition.status}>
  {#if audition.status === "failed"}
    The sound couldn't be loaded.
    <button class="retry-sound-load" onclick={prepareAudition}>Try again</button>
  {:else if !audition.ready}
    Loading sound…
  {/if}
</span>

<style>
  .sound-status {
    color: var(--ink-dim);
    font-size: 0.9rem;
  }
</style>
