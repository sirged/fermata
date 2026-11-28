<script>
  // The head of every trainer's page and the metronome's: a way back, a title and a lede.
  import Icon from "../ui/Icon.svelte";

  let { title, lede = null } = $props();
</script>

<header class="trainer-head">
  <a class="back" href="#/trainers"><Icon name="chevron-left" size={18} />Trainers</a>
  <h1>{title}</h1>
  {#if lede}<p class="lede">{lede}</p>{/if}
</header>

<style>
  .trainer-head {
    width: 100%;
    max-width: 760px;
    margin: 0 auto;
    padding: var(--space-6) var(--space-4) 0;
  }

  .back {
    display: inline-flex;
    align-items: center;
    gap: var(--space-1);
    min-height: var(--target-sm);
    margin: calc(-1 * var(--space-3)) 0 var(--space-1) calc(-1 * var(--space-1));
    color: var(--ink-dim);
    font-weight: var(--weight-semibold);
  }

  .back:hover {
    color: var(--accent-strong);
  }

  .back:focus-visible {
    outline: 2px solid var(--focus-ring);
    outline-offset: 2px;
    border-radius: var(--radius-xs);
  }

  h1 {
    font-size: var(--text-3xl);
    line-height: var(--leading-tight);
  }

  .lede {
    margin: var(--space-2) 0 0;
    max-width: 60ch;
    color: var(--ink-dim);
    line-height: var(--leading-body);
  }
</style>
