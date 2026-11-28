<script>
  // One piece in the library: a grid cover or a list row. It's a link, so it opens
  // in a new tab; the library decides what a plain click does.
  import { api } from "./api.js";
  import { prefetchViewer } from "./screens.js";
  import { scoreHref } from "./folio.js";
  import Icon from "./ui/Icon.svelte";
  import StatusMark from "./ui/StatusMark.svelte";
  import { fileLabel, playedDay, proofStatus } from "./library-view.js";

  let { score, view = "grid", organising = false, chosen = false, current = false, onopen, onfavourite } = $props();

  const KIND_LABEL = { notation: "notation", tab: "tab", both: "notation + tab", unknown: "" };

  const status = $derived(proofStatus(score));
  const byline = $derived([score.composer, score.source].filter(Boolean).join(" · ") || score.collection || "");
  const kind = $derived(KIND_LABEL[score.content_kind] ?? "");
  // A PDF whose thumbnail isn't ready gets the typeset cover rather than a blank page.
  let thumbFailed = $state(false);
  const showsThumb = $derived(score.file_type === "pdf" && !thumbFailed);

  // lastPracticed is a local day (YYYY-MM-DD), counted in calendar days: a UTC
  // instant would put evening practice on the next day west of Greenwich.
  function practicedAgo(lastPracticed) {
    if (!lastPracticed) return "";
    const [year, month, day] = String(lastPracticed).slice(0, 10).split("-").map(Number);
    if (!year || !month || !day) return "";
    const then = new Date(year, month - 1, day);
    if (!Number.isFinite(then.getTime())) return "";
    const startOfDay = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate());
    const days = Math.round((startOfDay(new Date()) - startOfDay(then)) / 86400000);
    if (days <= 0) return "practiced today";
    if (days === 1) return "practiced 1d ago";
    return `practiced ${days}d ago`;
  }
</script>

{#snippet missing()}
  <!-- The file isn't where it was last seen; history and tags stay attached and
       the next scan clears this once it's back. Amber: nothing is lost. -->
  <span
    class="missing-flag"
    title="Fermata cannot find this file. Nothing about the score has been lost - put the file back and scan again."
  >
    file missing
  </span>
{/snippet}

{#snippet favourite()}
  <button
    type="button"
    class="fav"
    class:on={score.favorite}
    aria-pressed={score.favorite ? "true" : "false"}
    aria-label="Favourite"
    title={score.favorite ? "Favourite - press to take it off" : "Make it a favourite"}
    onclick={(e) => onfavourite?.(score, e)}
  >
    <Icon name="star" size={view === "list" ? 20 : 16} />
  </button>
{/snippet}

<a
  class={["card", view === "list" ? "row" : "tile"]}
  class:is-missing={score.missing_since}
  class:selectable={organising}
  class:selected={chosen}
  class:current
  aria-current={current ? "true" : undefined}
  href={scoreHref(score.id)}
  data-score-id={score.id}
  onclick={(e) => onopen?.(score, e)}
  onpointerenter={(e) => {
    // Mouse only: on a phone nearly every scroll starts on a piece, and the viewer is the largest chunk.
    if (e.pointerType === "mouse") prefetchViewer();
  }}
>
  <div class="sheet">
    {#if organising}
      <!-- The whole piece is the target, for use at arm's length on a stand. -->
      <span class="select-mark">{#if chosen}<Icon name="check" size={view === "list" ? 26 : 44} stroke={2.5} />{/if}</span>
    {/if}
    {#if showsThumb}
      <img src={api.thumbUrl(score.id)} alt="" loading="lazy" onerror={() => (thumbFailed = true)} />
    {:else}
      <div class="sheet-icon" aria-hidden="true">
        {#if view === "grid"}
          <span class="cover-type">{fileLabel(score)}</span>
          <span class="cover-title">{score.title}</span>
          {#if score.composer}<span class="cover-by">{score.composer}</span>{/if}
        {/if}
        <span class="cover-clef">𝄞</span>
      </div>
    {/if}
    {#if view === "grid"}{@render favourite()}{/if}
    {#if score.has_transcription}
      <!-- Only that a transcription exists, however made: what the filter narrows to. -->
      <span class="transcribed-mark" title="This score has a transcription">
        <Icon name="music" size={view === "list" ? 11 : 13} label="Has a transcription" />
      </span>
    {/if}
    {#if kind && view === "grid"}
      <span class="kind">{kind}</span>
    {/if}
    {#if score.missing_since && view === "grid"}{@render missing()}{/if}
  </div>

  <div class="meta">
    <div class="title">{score.title}</div>
    {#if byline}<div class="sub">{byline}</div>{/if}
    {#if status.text}
      <div class="status-line" data-status={status.status ?? "none"}>
        {#if status.status}<StatusMark status={status.status} size={11} decorative />{/if}
        <span>{status.text}</span>
        {#if score.missing_since && view === "list"}{@render missing()}{/if}
      </div>
    {:else if score.missing_since && view === "list"}
      {@render missing()}
    {/if}
    {#if view === "grid" && score.last_practiced}
      <div class="practiced">{practicedAgo(score.last_practiced)}</div>
    {/if}
  </div>

  {#if view === "list"}
    <div class="row-end">
      {#if score.last_practiced}
        <span class="practiced" title={practicedAgo(score.last_practiced)}>{playedDay(score.last_practiced)}</span>
      {/if}
      {@render favourite()}
    </div>
  {/if}
</a>

<style>
  .card {
    position: relative;
    display: block;
    color: var(--ink);
    text-decoration: none;
    border-radius: var(--radius-md);
    -webkit-tap-highlight-color: transparent;
  }

  .card:focus-visible {
    outline: 2px solid var(--focus-ring);
    outline-offset: 4px;
  }

  /* ---- The grid */

  .sheet {
    position: relative;
    aspect-ratio: 3 / 4;
    background: var(--paper);
    border-radius: var(--radius-xs);
    overflow: hidden;
    box-shadow: var(--shadow-sheet), 0 0 0 1px var(--line-soft);
    transition:
      transform 0.18s ease,
      box-shadow 0.18s ease;
  }

  .tile:hover .sheet {
    transform: translateY(-3px);
    box-shadow: var(--shadow-sheet-lifted), 0 0 0 1px var(--line-soft);
  }

  .tile.current .sheet {
    box-shadow: var(--shadow-sheet-lifted), 0 0 0 2px var(--accent);
  }

  .sheet img {
    display: block;
    width: 100%;
    height: 100%;
    object-fit: cover;
    object-position: top;
  }

  /* A typeset title page for a file with no page to show. */
  .sheet-icon {
    position: absolute;
    inset: 0;
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    padding: 14% 12%;
    color: var(--score-ink);
    text-align: left;
  }

  .cover-type {
    font: var(--weight-semibold) 10px / 1 var(--font-ui);
    letter-spacing: var(--tracking-overline);
    text-transform: uppercase;
    color: var(--paper-ink-soft);
  }

  .cover-title {
    font: var(--weight-semibold) clamp(15px, 1.6vw, 21px) / var(--leading-tight) var(--font-display);
    overflow-wrap: anywhere;
    display: -webkit-box;
    -webkit-line-clamp: 4;
    line-clamp: 4;
    -webkit-box-orient: vertical;
    overflow: hidden;
  }

  .cover-by {
    font: italic var(--weight-regular) 13px / 1.3 var(--font-display);
    color: var(--paper-ink-soft);
  }

  .cover-clef {
    margin-top: auto;
    align-self: flex-end;
    font-size: 44px;
    line-height: 1;
    color: var(--paper-ink-soft);
  }

  .fav {
    position: absolute;
    top: 6px;
    right: 6px;
    display: grid;
    place-items: center;
    width: var(--target-sm);
    height: var(--target-sm);
    padding: 0;
    border: 0;
    border-radius: var(--radius-pill);
    background: var(--badge-bg-soft);
    color: var(--ink-faint);
    cursor: pointer;
    opacity: 0;
    transition: opacity 0.15s;
  }

  .fav :global(svg) {
    fill: none;
  }

  .tile:hover .fav,
  .fav:focus-visible,
  .fav.on {
    opacity: 1;
  }

  /* No hover to reveal it, so the star rests quietly in view. */
  @media (hover: none) {
    .fav {
      opacity: 1;
    }
  }

  .fav.on {
    color: var(--accent-strong);
  }

  .fav.on :global(svg) {
    fill: currentColor;
  }

  .fav:focus-visible {
    outline: 2px solid var(--focus-ring);
    outline-offset: 1px;
  }

  .transcribed-mark {
    position: absolute;
    left: 6px;
    top: 6px;
    display: grid;
    place-items: center;
    width: 24px;
    height: 24px;
    border-radius: var(--radius-pill);
    background: var(--badge-bg);
    color: var(--accent-strong);
  }

  .kind {
    position: absolute;
    left: 6px;
    bottom: 6px;
    font: var(--weight-semibold) 11px / 1 var(--font-ui);
    letter-spacing: 0.04em;
    background: var(--badge-bg);
    color: var(--accent-strong);
    padding: 4px 8px;
    border-radius: var(--radius-pill);
  }

  .missing-flag {
    position: absolute;
    right: 6px;
    bottom: 6px;
    font: var(--weight-semibold) 11px / 1 var(--font-ui);
    letter-spacing: 0.04em;
    background: var(--badge-bg-strong);
    color: var(--caution);
    border: 1px solid var(--caution-line);
    padding: 3px 8px;
    border-radius: var(--radius-pill);
  }

  /* Dimmed, not hidden: the score is still here and still opens. */
  .is-missing .sheet img,
  .is-missing .sheet-icon {
    opacity: 0.45;
  }

  .is-missing .title {
    color: var(--ink-dim);
  }

  /* Chosen in Organise, and still so under the pointer. */
  .card.selected .sheet,
  .card.selected:hover .sheet {
    box-shadow: var(--shadow-sheet), 0 0 0 3px var(--accent-strong);
  }

  .select-mark {
    position: absolute;
    inset: 0;
    z-index: 1;
    display: grid;
    place-items: center;
    color: var(--accent-strong);
    background: var(--veil);
  }

  .meta {
    padding: var(--space-3) 2px 0;
    min-width: 0;
  }

  .title {
    font: var(--weight-semibold) var(--text-lg) / var(--leading-tight) var(--font-display);
    overflow-wrap: anywhere;
  }

  .sub {
    margin-top: 3px;
    font: italic var(--weight-regular) var(--text-md) / 1.3 var(--font-display);
    color: var(--ink-dim);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .status-line {
    display: flex;
    align-items: center;
    gap: 6px;
    margin-top: 6px;
    font: var(--weight-medium) var(--text-sm) / 1.3 var(--font-ui);
    color: var(--ink-dim);
  }

  .status-line[data-status="none"] {
    color: var(--ink-muted);
  }

  .practiced {
    margin-top: 3px;
    font: var(--weight-medium) var(--text-xs) / 1.3 var(--font-ui);
    color: var(--ink-muted);
  }

  /* ---- The list */

  .row {
    display: grid;
    grid-template-columns: 52px minmax(0, 1fr) auto;
    align-items: center;
    gap: var(--space-4);
    padding: var(--space-2) var(--space-3);
    border-radius: var(--radius-md);
  }

  .row:hover {
    background: var(--surface);
  }

  .row.current {
    background: var(--surface);
    box-shadow: inset 3px 0 0 var(--accent);
  }

  .row .sheet {
    aspect-ratio: 3 / 4;
    width: 52px;
    border-radius: 3px;
  }

  .row .cover-clef {
    margin: auto;
    align-self: center;
    font-size: 26px;
  }

  .row .sheet-icon {
    padding: 0;
  }

  .row .transcribed-mark {
    width: 18px;
    height: 18px;
    left: 3px;
    top: 3px;
  }

  .row .missing-flag {
    position: static;
    padding: 2px 7px;
  }

  .row .meta {
    padding: 0;
    display: grid;
    grid-template-columns: minmax(0, 1fr);
    gap: 2px;
  }

  .row .title {
    font: var(--weight-semibold) var(--text-lg) / 1.25 var(--font-ui);
  }

  .row .sub {
    margin: 0;
    font: var(--weight-regular) var(--text-sm) / 1.3 var(--font-ui);
  }

  .row .status-line {
    margin: 0;
  }

  .row-end {
    display: flex;
    align-items: center;
    gap: var(--space-2);
  }

  .row-end .practiced {
    margin: 0;
    font-size: var(--text-sm);
    font-variant-numeric: var(--figures-readout);
    white-space: nowrap;
  }

  .row .fav {
    position: static;
    opacity: 1;
    background: transparent;
    color: var(--ink-muted);
    width: var(--target-md);
    height: var(--target-md);
  }

  .row .fav.on {
    color: var(--accent-strong);
  }

  .row.selected {
    background: var(--accent-wash);
  }

  .row.selected .sheet {
    box-shadow: 0 0 0 2px var(--accent-strong);
  }
</style>
