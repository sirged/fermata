<script>
  // The score last played and where it was left, with Resume as the page's one
  // next action.
  import { api } from "./api.js";
  import { localDay } from "./practice.js";
  import { scoreHref } from "./folio.js";
  import Button from "./ui/Button.svelte";
  import { continueDetail, sessionWhen } from "./library-view.js";

  let { session, score } = $props();

  const detail = $derived(continueDetail(session, score));
  const when = $derived(sessionWhen(session, localDay()));
  const line = $derived([detail, when && `played ${when}`].filter(Boolean).join(" · "));
  let thumbFailed = $state(false);
</script>

<section class="continue" aria-labelledby="continue-title" data-score-id={score.id}>
  <div class="continue-cover" aria-hidden="true">
    {#if score.file_type === "pdf" && !thumbFailed}
      <img src={api.thumbUrl(score.id)} alt="" onerror={() => (thumbFailed = true)} />
    {:else}
      <span class="continue-clef">𝄞</span>
    {/if}
  </div>
  <div class="continue-text">
    <p class="continue-overline">Continue</p>
    <h2 class="continue-title" id="continue-title">{score.title}</h2>
    {#if line}<p class="continue-detail">{line}</p>{/if}
  </div>
  <Button variant="primary" size="lg" icon="play" href={scoreHref(score.id)} class="resume">Resume</Button>
</section>

<style>
  .continue {
    display: grid;
    grid-template-columns: auto minmax(0, 1fr) auto;
    align-items: center;
    gap: var(--space-5);
    padding: var(--space-4) var(--space-5) var(--space-4) var(--space-4);
    border-radius: var(--radius-xl);
    background: var(--accent-wash);
    border: 1px solid var(--accent-line);
  }

  .continue-cover {
    width: 72px;
    aspect-ratio: 3 / 4;
    border-radius: 3px;
    overflow: hidden;
    background: var(--paper);
    box-shadow: var(--shadow-sheet);
    display: grid;
    place-items: center;
  }

  .continue-cover img {
    width: 100%;
    height: 100%;
    object-fit: cover;
    object-position: top;
  }

  .continue-clef {
    font-size: 34px;
    color: var(--paper-ink-soft);
  }

  .continue-overline {
    margin: 0 0 var(--space-1);
    font: var(--weight-bold) var(--text-xs) / 1 var(--font-ui);
    letter-spacing: var(--tracking-overline);
    text-transform: uppercase;
    color: var(--accent-strong);
  }

  .continue-title {
    margin: 0;
    font: var(--weight-semibold) var(--text-2xl) / var(--leading-tight) var(--font-display);
    color: var(--ink);
    overflow-wrap: anywhere;
  }

  .continue-detail {
    margin: var(--space-2) 0 0;
    font: var(--weight-medium) var(--text-md) / 1.35 var(--font-ui);
    color: var(--ink-dim);
    font-variant-numeric: var(--figures-readout);
  }

  /* A phone: a smaller cover and title, and Resume round at the end. */
  @media (max-width: 599px) {
    .continue {
      gap: var(--space-3);
      padding: var(--space-3);
    }

    .continue-cover {
      width: 56px;
    }

    .continue-title {
      font-size: var(--text-xl);
    }

    .continue-detail {
      font-size: var(--text-sm);
    }

    /* Round, thumb-sized; the button keeps its accessible name. */
    .continue :global(.resume) {
      width: var(--target-lg);
      height: var(--target-lg);
      padding: 0;
      border-radius: var(--radius-pill);
    }

    .continue :global(.resume .ui-btn-label) {
      position: absolute;
      width: 1px;
      height: 1px;
      overflow: hidden;
      clip-path: inset(50%);
      white-space: nowrap;
    }
  }
</style>
