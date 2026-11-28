<script>
  // #/ui: every shared part in both looks, side by side, so a change to one
  // can be reviewed in each without switching the setting. Not in the nav.
  import UiGalleryPanel from "./UiGalleryPanel.svelte";
  import { APP_THEMES, APP_THEME_LABELS } from "./theme.js";
</script>

<main class="gallery">
  <header>
    <h1>Parts</h1>
    <p class="lede">The shared parts in lib/ui, in each look.</p>
  </header>
  <div class="panels">
    {#each APP_THEMES as theme (theme)}
      <UiGalleryPanel {theme} title={APP_THEME_LABELS[theme]} />
    {/each}
  </div>
</main>

<style>
  .gallery {
    padding: var(--space-6) var(--space-4) var(--space-9);
  }

  header {
    max-width: 1400px;
    margin: 0 auto var(--space-5);
  }

  h1 {
    font-size: var(--text-3xl);
  }

  .lede {
    margin: var(--space-1) 0 0;
    color: var(--ink-dim);
  }

  .panels {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(min(100%, 520px), 1fr));
    gap: var(--space-5);
    max-width: 1400px;
    margin: 0 auto;
  }
</style>
