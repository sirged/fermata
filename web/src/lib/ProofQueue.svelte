<script>
  // Scores with bars still to check (most first) and PDFs with no tab yet, from
  // the same GET /api/proof read as the nav's count (proof-queue.svelte.js).
  import { api } from "./api.js";
  import Button from "./ui/Button.svelte";
  import Icon from "./ui/Icon.svelte";
  import ProgressBar from "./ui/ProgressBar.svelte";
  import { folioHref } from "./folio.js";
  import { getProofQueue, refreshProofQueue } from "./proof-queue.svelte.js";

  const queue = getProofQueue();
  let loadState = $state(queue.data ? "ready" : "loading");

  $effect(() => {
    refreshProofQueue().then(() => (loadState = queue.data ? "ready" : "error"));
  });

  function retry() {
    loadState = "loading";
    refreshProofQueue().then(() => (loadState = queue.data ? "ready" : "error"));
  }

  let data = $derived(queue.data);
  let pieces = $derived(data?.pieces ?? []);
  let untranscribed = $derived(data?.untranscribed ?? []);

  // A long list of PDFs with no tab is shown a few at a time.
  const UNTRANSCRIBED_SHOWN = 6;
  let showAll = $state(false);
  let untranscribedShown = $derived(showAll ? untranscribed : untranscribed.slice(0, UNTRANSCRIBED_SHOWN));

  const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;

  // Covers that could not be drawn give way to a plain page.
  let noCover = $state(new Set());
</script>

<main class="proof-queue" aria-labelledby="proof-queue-title">
  <header class="queue-head">
    <h1 id="proof-queue-title">Proof queue</h1>
    <p class="lede">The bars Fermata read with doubt, score by score. Check each against its page.</p>
    {#if data}
      <dl class="totals" data-pieces={data.pieces_to_check} data-bars={data.bars_to_check}>
        <div class="total">
          <dt>Scores to check</dt>
          <dd>{data.pieces_to_check}</dd>
        </div>
        <div class="total">
          <dt>Bars to check</dt>
          <dd>{data.bars_to_check}</dd>
        </div>
        <div class="total">
          <dt>Bars checked</dt>
          <dd>{data.bars_checked}</dd>
        </div>
        {#if data.pieces_checked}
          <div class="total">
            <dt>Scores done</dt>
            <dd>{data.pieces_checked}</dd>
          </div>
        {/if}
      </dl>
    {/if}
  </header>

  {#if loadState === "loading" && !data}
    <p class="queue-state" role="status">Loading the queue…</p>
  {:else if loadState === "error" && !data}
    <div class="queue-state" role="alert">
      <p>The queue couldn't be loaded.</p>
      <Button size="sm" icon="refresh" onclick={retry}>Try again</Button>
    </div>
  {:else}
    <section class="queue-section" aria-labelledby="queue-to-check">
      <h2 id="queue-to-check" class="overline">To check · most first</h2>
      {#if pieces.length}
        <ol class="queue-list">
          {#each pieces as piece, i (piece.id)}
            {@const asked = piece.bars_checked + piece.bars_to_check}
            <li class="queue-piece" data-score-id={piece.id}>
              <span class="cover" aria-hidden="true">
                {#if noCover.has(piece.id)}
                  <Icon name="file" size={22} />
                {:else}
                  <img
                    src={api.thumbUrl(piece.id)}
                    alt=""
                    loading="lazy"
                    onerror={() => (noCover = new Set([...noCover, piece.id]))}
                  />
                {/if}
              </span>
              <div class="piece-text">
                <a class="piece-title" href={folioHref(piece.id, "proof")}>{piece.title}</a>
                {#if piece.composer}<span class="piece-sub">{piece.composer}</span>{/if}
                <div class="piece-progress">
                  <ProgressBar
                    tone="status"
                    value={piece.bars_checked}
                    max={asked}
                    label={`${piece.title}: bars checked`}
                    valueText={`${piece.bars_checked} of ${plural(asked, "bar", "bars")} checked`}
                  />
                  <span class="piece-counts">
                    <b class="to-check">{plural(piece.bars_to_check, "bar", "bars")} to check</b>
                    {#if piece.bars_checked}<span> · {piece.bars_checked} checked</span>{/if}
                  </span>
                </div>
              </div>
              <Button
                class="check-next"
                href={folioHref(piece.id, "proof")}
                variant={i === 0 ? "primary" : "secondary"}
                iconEnd="arrow-right"
                aria-label={`Check next in ${piece.title}`}>Check next</Button
              >
            </li>
          {/each}
        </ol>
      {:else}
        <p class="queue-empty">
          {data?.pieces_checked
            ? "Nothing left to check. Every bar Fermata marked has an answer."
            : "Nothing to check. When Fermata reads a tab with doubt, its bars show here."}
        </p>
      {/if}
    </section>

    {#if untranscribed.length}
      <section class="queue-section make-tabs" aria-labelledby="queue-no-tab">
        <h2 id="queue-no-tab" class="overline">No tab yet · {untranscribed.length}</h2>
        <p class="section-note">
          These PDFs have no transcription. Make a tab from one, and its bars to check join the queue.
        </p>
        <ul class="tab-list">
          {#each untranscribedShown as piece (piece.id)}
            <li class="no-tab" data-score-id={piece.id}>
              <span class="no-tab-text">
                <span class="no-tab-title">{piece.title}</span>
                {#if piece.composer}<span class="piece-sub">{piece.composer}</span>{/if}
              </span>
              <Button
                class="make-tab"
                size="sm"
                icon="music"
                href={folioHref(piece.id, "proof")}
                aria-label={`Make a tab of ${piece.title}`}>Make a tab</Button
              >
            </li>
          {/each}
        </ul>
        {#if untranscribed.length > UNTRANSCRIBED_SHOWN}
          <Button variant="ghost" size="sm" onclick={() => (showAll = !showAll)} aria-expanded={showAll}>
            {showAll ? "Show fewer" : `Show all ${untranscribed.length}`}
          </Button>
        {/if}
      </section>
    {/if}
  {/if}
</main>

<style>
  .proof-queue {
    max-width: 920px;
    margin: 0 auto;
    padding: var(--space-7) var(--space-5) var(--space-9);
    display: flex;
    flex-direction: column;
    gap: var(--space-7);
  }

  .queue-head {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
  }

  h1 {
    margin: 0;
    font-size: var(--text-3xl);
    line-height: var(--leading-tight);
  }

  .lede {
    margin: 0;
    color: var(--ink-dim);
  }

  .totals {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-3);
    margin: var(--space-3) 0 0;
  }

  .total {
    display: flex;
    flex-direction: column-reverse;
    gap: 2px;
    min-width: 128px;
    padding: var(--space-3) var(--space-4);
    border: 1px solid var(--line-soft);
    border-radius: var(--radius-lg);
    background: var(--surface);
  }

  .total dt {
    font-size: var(--text-sm);
    color: var(--ink-dim);
  }

  .total dd {
    margin: 0;
    font: var(--weight-bold) var(--readout-md) / 1.1 var(--font-ui);
    font-variant-numeric: var(--figures-readout);
  }

  .queue-section {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
  }

  .overline {
    margin: 0;
    font: var(--weight-semibold) var(--text-xs) / 1.2 var(--font-ui);
    letter-spacing: var(--tracking-overline);
    text-transform: uppercase;
    color: var(--ink-muted);
  }

  .queue-list,
  .tab-list {
    margin: 0;
    padding: 0;
    list-style: none;
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
  }

  .queue-piece {
    display: flex;
    align-items: center;
    gap: var(--space-4);
    padding: var(--space-3) var(--space-4);
    border: 1px solid var(--line-soft);
    border-radius: var(--radius-lg);
    background: var(--surface);
  }

  .cover {
    flex: none;
    display: grid;
    place-items: center;
    width: 48px;
    height: 64px;
    border-radius: var(--radius-xs);
    background: var(--paper);
    color: var(--paper-ink-soft);
    overflow: hidden;
    box-shadow: var(--shadow-sheet);
  }

  .cover img {
    width: 100%;
    height: 100%;
    object-fit: cover;
  }

  .piece-text {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 2px;
  }

  .piece-title {
    font: var(--weight-semibold) var(--text-lg) / var(--leading-tight) var(--font-display);
    color: var(--ink);
    text-decoration: none;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .piece-title:hover {
    text-decoration: underline;
  }

  .piece-title:focus-visible {
    outline: 2px solid var(--focus-ring);
    outline-offset: 2px;
  }

  .piece-sub {
    font-size: var(--text-sm);
    color: var(--ink-dim);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .piece-progress {
    display: flex;
    align-items: center;
    gap: var(--space-3);
    margin-top: var(--space-2);
  }

  .piece-progress :global(.ui-progress) {
    flex: 0 1 220px;
  }

  .piece-counts {
    font-size: var(--text-sm);
    color: var(--ink-dim);
    white-space: nowrap;
  }

  .to-check {
    color: var(--ink);
    font-weight: var(--weight-semibold);
  }

  .queue-empty,
  .section-note,
  .queue-state {
    margin: 0;
    color: var(--ink-dim);
  }

  .queue-state {
    display: flex;
    flex-direction: column;
    align-items: flex-start;
    gap: var(--space-3);
  }

  .no-tab {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-4);
    padding: var(--space-2) var(--space-2) var(--space-2) var(--space-4);
    border: 1px solid var(--line-soft);
    border-radius: var(--radius-md);
    background: var(--bg-raised);
  }

  .no-tab-text {
    min-width: 0;
    display: flex;
    flex-direction: column;
  }

  .no-tab-title {
    font-weight: var(--weight-semibold);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .make-tabs :global(.ui-btn.variant-ghost) {
    align-self: flex-start;
  }

  /* A phone: the piece's text over its progress, and Check next under both. */
  @media (max-width: 599px) {
    .proof-queue {
      padding: var(--space-5) var(--space-4) var(--space-7);
      gap: var(--space-6);
    }

    .queue-piece {
      flex-wrap: wrap;
      align-items: flex-start;
    }

    .queue-piece :global(.check-next) {
      flex: 1 1 100%;
    }

    .total {
      flex: 1 1 calc(50% - var(--space-3));
      min-width: 0;
    }
  }
</style>
