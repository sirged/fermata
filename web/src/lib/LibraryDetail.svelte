<script>
  // The library's detail pane for the chosen piece, keyed on it by the library so
  // a new piece never shows the last one's figures.
  import { api } from "./api.js";
  import { formatDuration, localDay } from "./practice.js";
  import { keySignatureLabel } from "./provenance.js";
  import BarStrip from "./ui/BarStrip.svelte";
  import Button from "./ui/Button.svelte";
  import Chip from "./ui/Chip.svelte";
  import Icon from "./ui/Icon.svelte";
  import IconButton from "./ui/IconButton.svelte";
  import StatusMark from "./ui/StatusMark.svelte";
  import { STATUS_INFO } from "./ui/bar-status.js";
  import { TAB_LABELS, folioHref, scoreHref } from "./folio.js";
  import { setlistHref } from "./setlist-walk.js";
  import { dayPhrase, fileLabel, lastWorkedOn, loopLabel, pieceFigures } from "./library-view.js";

  let { score, onfavourite, oncollection, ontag, ontranscribe } = $props();

  // Each part loads and fails on its own, so a slow one doesn't hold up the rest.
  let proof = $state(null);
  let proofFailed = $state(false);
  let progress = $state(null);
  let progressFailed = $state(false);
  let setlists = $state([]);

  const id = $derived(score.id);
  const hasTab = $derived(score.has_transcription && !score.display_only);
  const isPdf = $derived(score.file_type === "pdf");

  $effect(() => {
    const scoreId = id;
    let live = true;
    api.scoreProgress(scoreId, 30, localDay()).then(
      (p) => live && (progress = p),
      () => live && (progressFailed = true),
    );
    api.scoreSetlists(scoreId).then(
      (s) => live && (setlists = s),
      () => {},
    );
    return () => (live = false);
  });

  // Re-read when the list's counts move, so the strip agrees with the line under the cover.
  $effect(() => {
    const scoreId = id;
    void score.bars_to_check, score.bars_checked;
    if (!hasTab) return;
    let live = true;
    api.proof(scoreId).then(
      (p) => {
        if (!live) return;
        proof = p;
        proofFailed = false;
      },
      () => live && (proofFailed = true),
    );
    return () => (live = false);
  });

  const counts = $derived(proof?.counts ?? null);
  const barsTotal = $derived(proof?.bars_total ?? null);
  const strip = $derived((proof?.bars ?? []).map((b) => ({ bar: b.bar, status: b.status })));
  const figures = $derived(pieceFigures(score, barsTotal));
  const badge = $derived(isPdf && hasTab ? "PDF + tab" : fileLabel(score));
  const source = $derived([score.source, score.series].filter(Boolean).join(" · "));

  // Bars and tempo from one sitting, never one from each of two.
  const lastWork = $derived(lastWorkedOn(progress?.sessions));
  const lastPlayed = $derived(progress?.all_time?.last_practised ?? null);

  function legend(c) {
    return ["confirmed", "fixed", "to_check", "unchecked"]
      .filter((status) => c[status] > 0)
      .map((status) => ({ status, label: STATUS_INFO[status].label, count: c[status] }));
  }
</script>

<div class="detail" data-score-id={score.id}>
  <div class="detail-top">
    <span class="badge"><Icon name="file" size={15} />{badge}</span>
    {#if score.key != null}<span class="badge">{keySignatureLabel(score.key)}</span>{/if}
    <IconButton
      icon="star"
      label="Favourite"
      class={["detail-fav", { on: score.favorite }]}
      pressed={!!score.favorite}
      onclick={() => onfavourite?.(score)}
    />
  </div>

  <div class="detail-head">
    <a class="detail-cover" href={scoreHref(score.id)} tabindex="-1" aria-hidden="true">
      {#if isPdf}
        <img src={api.thumbUrl(score.id)} alt="" />
      {:else}
        <span class="detail-clef">𝄞</span>
      {/if}
    </a>
    <div class="detail-words">
      <h2 class="detail-title">{score.title}</h2>
      {#if score.composer}<p class="detail-by">{score.composer}</p>{/if}
      {#if source}<p class="detail-source">{source}</p>{/if}
      {#if score.tags.length}
        <div class="detail-tags">
          {#each score.tags as tag (tag)}
            <Chip label={tag} icon="tag" onclick={() => ontag?.(tag)} title="Show scores tagged {tag}" />
          {/each}
        </div>
      {/if}
      {#if figures.length}
        <dl class="figures">
          {#each figures as f (f.label)}
            <div><dt>{f.label}</dt><dd>{f.value}</dd></div>
          {/each}
        </dl>
      {/if}
    </div>
  </div>

  <!-- Links to the folio's tabs (lib/folio.js), so opening in a new tab works.
       A notation file has only its staff. -->
  <div class="detail-actions">
    {#if isPdf}
      <Button variant="primary" size="lg" icon="book-open" href={folioHref(score.id, "read")} class="open-stand">
        {TAB_LABELS.read}
      </Button>
      {#if hasTab}
        <Button size="lg" icon="music" href={folioHref(score.id, "play")} class="open-score">{TAB_LABELS.play}</Button>
        <Button size="lg" icon="columns" href={folioHref(score.id, "proof")} class="open-side">{TAB_LABELS.proof}</Button>
      {/if}
    {:else}
      <Button variant="primary" size="lg" icon="music" href={folioHref(score.id, "play")} class="open-score">
        {TAB_LABELS.play}
      </Button>
    {/if}
    <Button size="lg" icon="practice" href={folioHref(score.id, "practice")} class="open-practice">
      {TAB_LABELS.practice}
    </Button>
  </div>

  <!-- A display-only PDF is never transcribed, so it has no tab to make. -->
  {#if isPdf && !score.display_only}
    <section class="panel tab-panel" aria-labelledby="tab-head-{score.id}">
      <header class="panel-head">
        <h3 class="overline" id="tab-head-{score.id}">Tab from the PDF</h3>
        {#if counts && barsTotal}
          <span class="panel-aside"><b>{counts.checked}</b> of {barsTotal} checked</span>
        {/if}
      </header>
      {#if !hasTab}
        <div class="tab-line">
          <p class="tab-state">No tab yet</p>
          <Button size="sm" icon="music" class="detail-transcribe" onclick={() => ontranscribe?.(score)}>
            Make a tab
          </Button>
        </div>
      {:else if proof && counts}
        <div class="tab-line">
          {#if counts.to_check > 0}
            <p class="tab-state">
              <StatusMark status="to_check" size={16} decorative />
              {counts.to_check} bar{counts.to_check === 1 ? "" : "s"} to check
            </p>
            <Button iconEnd="arrow-right" class="start-checking" href={folioHref(score.id, "proof")}>
              Start checking
            </Button>
          {:else if counts.checked === barsTotal}
            <p class="tab-state">
              <StatusMark status="confirmed" size={16} decorative />
              All {barsTotal} bars checked
            </p>
          {:else}
            <p class="tab-state">
              <StatusMark status="unchecked" size={16} decorative />
              {counts.unchecked} bar{counts.unchecked === 1 ? "" : "s"} not checked yet
            </p>
            <Button iconEnd="arrow-right" class="start-checking" href={folioHref(score.id, "proof")}>
              Start checking
            </Button>
          {/if}
        </div>
        {#if strip.length}
          <BarStrip bars={strip} label="Bars of the tab" onselect={() => (location.hash = folioHref(score.id, "proof"))} />
        {/if}
        <ul class="legend">
          {#each legend(counts) as item (item.status)}
            <li><StatusMark status={item.status} size={12} decorative />{item.label} <b>{item.count}</b></li>
          {/each}
        </ul>
      {:else if proofFailed}
        <p class="panel-note">The bars couldn't be loaded.</p>
      {:else}
        <p class="panel-note" role="status">Loading the bars…</p>
      {/if}
    </section>
  {/if}

  <section class="panel practice-panel" aria-labelledby="practice-head-{score.id}">
    <header class="panel-head">
      <h3 class="overline" id="practice-head-{score.id}">Practice · last 30 days</h3>
      {#if lastPlayed}
        <span class="panel-aside">Last played {dayPhrase(lastPlayed)}</span>
      {/if}
    </header>
    {#if progress}
      {#if progress.window.sessions}
        <dl class="figures practice-figures">
          <div><dt>{progress.window.sessions === 1 ? "session" : "sessions"}</dt><dd>{progress.window.sessions}</dd></div>
          <div><dt>played</dt><dd>{formatDuration(progress.window.seconds)}</dd></div>
          {#if lastWork?.tempo_bpm}
            <div class="last-work">
              <dt>{lastWork.from_bar != null ? loopLabel({ ...lastWork, tempo_bpm: null }) : "last tempo"}</dt>
              <dd>{lastWork.tempo_bpm} bpm</dd>
            </div>
          {:else if lastWork}
            <div class="last-work"><dt>last loop</dt><dd>{loopLabel(lastWork)}</dd></div>
          {/if}
        </dl>
      {:else}
        <p class="panel-note">{progress.practised ? "Not played in the last 30 days." : "Not played yet."}</p>
      {/if}
    {:else if progressFailed}
      <p class="panel-note">Practice couldn't be loaded.</p>
    {:else}
      <p class="panel-note" role="status">Loading practice…</p>
    {/if}
  </section>

  {#if score.collection || setlists.length}
    <div class="also-in">
      <h3 class="overline">Also in</h3>
      <div class="also-chips">
        {#if score.collection}
          <Chip label={score.collection} icon="folder" onclick={() => oncollection?.(score.collection)} />
        {/if}
        {#each setlists as setlist (setlist.id)}
          <Chip label={setlist.name} icon="setlists" href={setlistHref(setlist.id)} />
        {/each}
      </div>
    </div>
  {/if}
</div>

<style>
  .detail {
    display: flex;
    flex-direction: column;
    gap: var(--space-5);
  }

  .detail-top {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    flex-wrap: wrap;
  }

  .badge {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    height: 32px;
    padding: 0 12px;
    border-radius: var(--radius-sm);
    border: 1px solid var(--control-line);
    color: var(--ink-dim);
    font: var(--weight-bold) var(--text-xs) / 1 var(--font-ui);
    letter-spacing: 0.08em;
    text-transform: uppercase;
  }

  .detail-top :global(.detail-fav) {
    margin-left: auto;
  }

  .detail-top :global(.detail-fav.on) {
    color: var(--accent-strong);
    background: transparent;
    border-color: transparent;
  }

  .detail-top :global(.detail-fav.on svg) {
    fill: currentColor;
  }

  .detail-head {
    display: grid;
    grid-template-columns: minmax(110px, 38%) minmax(0, 1fr);
    gap: var(--space-5);
    align-items: start;
  }

  .detail-cover {
    display: grid;
    place-items: center;
    aspect-ratio: 3 / 4;
    border-radius: var(--radius-xs);
    overflow: hidden;
    background: var(--paper);
    box-shadow: var(--shadow-sheet), 0 0 0 1px var(--line-soft);
  }

  .detail-cover img {
    width: 100%;
    height: 100%;
    object-fit: cover;
    object-position: top;
  }

  .detail-clef {
    font-size: 64px;
    color: var(--paper-ink-soft);
  }

  .detail-words {
    min-width: 0;
  }

  .detail-title {
    margin: 0;
    font: var(--weight-semibold) var(--text-3xl) / var(--leading-tight) var(--font-display);
    color: var(--ink);
    overflow-wrap: anywhere;
  }

  .detail-by {
    margin: var(--space-2) 0 0;
    font: var(--weight-semibold) var(--text-lg) / 1.3 var(--font-ui);
    color: var(--ink);
  }

  .detail-source {
    margin: 2px 0 0;
    font: var(--weight-regular) var(--text-md) / 1.35 var(--font-ui);
    color: var(--ink-dim);
  }

  .detail-tags {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    margin-top: var(--space-3);
  }

  .figures {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2) var(--space-6);
    margin: var(--space-4) 0 0;
  }

  .figures div {
    display: flex;
    flex-direction: column-reverse;
    gap: 2px;
  }

  .figures dd {
    margin: 0;
    font: var(--weight-bold) var(--readout-sm) / 1.1 var(--font-ui);
    font-variant-numeric: var(--figures-readout);
    color: var(--ink);
  }

  .figures dt {
    font: var(--weight-medium) var(--text-sm) / 1.2 var(--font-ui);
    color: var(--ink-dim);
  }

  .detail-actions {
    display: flex;
    gap: var(--space-2);
    flex-wrap: wrap;
  }

  .detail-actions :global(.ui-btn) {
    flex: 1 1 auto;
    padding: 0 var(--space-4);
  }

  .detail-actions :global(.open-stand) {
    flex-grow: 3;
  }

  .panel {
    border-radius: var(--radius-lg);
    background: var(--surface);
    border: 1px solid var(--line-soft);
    padding: var(--space-4) var(--space-5);
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
  }

  .panel-head {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: var(--space-3);
    flex-wrap: wrap;
  }

  .overline {
    margin: 0;
    font: var(--weight-bold) var(--text-xs) / 1.2 var(--font-ui);
    letter-spacing: var(--tracking-overline);
    text-transform: uppercase;
    color: var(--ink-dim);
  }

  .panel-aside {
    font: var(--weight-medium) var(--text-sm) / 1.2 var(--font-ui);
    color: var(--ink-dim);
    font-variant-numeric: var(--figures-readout);
  }

  .panel-aside b {
    color: var(--ink);
  }

  .tab-line {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-3);
    flex-wrap: wrap;
  }

  .tab-state {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    margin: 0;
    font: var(--weight-semibold) var(--text-xl) / 1.2 var(--font-ui);
    color: var(--ink);
  }

  .legend {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-1) var(--space-5);
    margin: 0;
    padding: 0;
    list-style: none;
    font: var(--weight-medium) var(--text-sm) / 1.3 var(--font-ui);
    color: var(--ink-dim);
  }

  .legend li {
    display: inline-flex;
    align-items: center;
    gap: 6px;
  }

  .legend b {
    color: var(--ink);
    font-variant-numeric: var(--figures-readout);
  }

  .panel-note {
    margin: 0;
    color: var(--ink-dim);
    font-size: var(--text-md);
  }

  .practice-figures {
    margin: 0;
    gap: var(--space-2) var(--space-7);
  }

  .practice-figures dd {
    font-size: var(--readout-md);
  }

  .also-in {
    display: flex;
    align-items: center;
    gap: var(--space-3);
    flex-wrap: wrap;
  }

  .also-chips {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
  }
</style>
