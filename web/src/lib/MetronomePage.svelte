<script>
  // The metronome on its own, with no piece to open: one more call site of
  // Metronome.svelte, not a second implementation.
  import Metronome from "./Metronome.svelte";
  import TrainerHeader from "./trainer/TrainerHeader.svelte";

  // With no piece to read a tempo from, the last setting is the context, so
  // this is the one site that remembers (per device, in localStorage).
  const REMEMBER_KEY = "fermata:metronome:standalone";

  let enabled = $state(false);
</script>

<div class="page">
  <TrainerHeader title="Metronome" lede="A steady click, with accents and subdivisions." />

  <main>
    <div class="stand">
      <Metronome bind:enabled prominent={true} remember={REMEMBER_KEY} />
    </div>

    <p class="quiet">
      Set the tempo, the time signature and how finely each beat is clicked. The first click
      of each bar is accented unless you turn that off. What you leave here is what you will
      find next time on this device.
    </p>
  </main>
</div>

<style>
  .page {
    min-height: var(--screen-height, 100vh);
    display: flex;
    flex-direction: column;
  }

  /* Centred: a page whose content is one number belongs where a glance lands. */
  main {
    flex: 1;
    width: 100%;
    max-width: 760px;
    margin: 0 auto;
    display: flex;
    flex-direction: column;
    align-items: stretch;
    justify-content: center;
    gap: var(--space-5);
    padding: var(--space-6) var(--space-4) var(--space-9);
  }

  .stand {
    padding: var(--space-7) var(--space-5);
    background: var(--surface);
    border: 1px solid var(--line-soft);
    border-radius: var(--radius-xl);
  }

  .quiet {
    max-width: 52ch;
    margin: 0 auto;
    text-align: center;
    color: var(--ink-dim);
    font-size: var(--text-sm);
    line-height: var(--leading-body);
  }
</style>
