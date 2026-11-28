<script>
  // Every shared part (lib/ui/) in one theme, for the #/ui gallery; each panel
  // keeps its own state, so two can be tried side by side.
  import BarStrip from "./ui/BarStrip.svelte";
  import Button from "./ui/Button.svelte";
  import Card from "./ui/Card.svelte";
  import Chip from "./ui/Chip.svelte";
  import Dialog from "./ui/Dialog.svelte";
  import Icon from "./ui/Icon.svelte";
  import IconButton from "./ui/IconButton.svelte";
  import Kbd from "./ui/Kbd.svelte";
  import ProgressBar from "./ui/ProgressBar.svelte";
  import Segmented from "./ui/Segmented.svelte";
  import Sheet from "./ui/Sheet.svelte";
  import StatusMark from "./ui/StatusMark.svelte";
  import { BAR_STATUSES, countStatuses, nextBarWith, statusInfo } from "./ui/bar-status.js";
  import { ICON_NAMES } from "./ui/icons.js";

  let { theme, title } = $props();

  // A made-up piece of 63 bars: the first forty mostly checked, the rest
  // still open.
  const BARS = Array.from({ length: 63 }, (_, i) => {
    const bar = i + 1;
    if (bar <= 40) return bar % 9 === 5 ? "fixed" : "confirmed";
    return bar % 3 === 0 ? "unchecked" : "to_check";
  });
  const counts = countStatuses(BARS);

  let view = $state("score");
  let rating = $state("4");
  let favourite = $state(false);
  let filter = $state("recent");
  let currentBar = $state(42);
  let dialogOpen = $state(false);
  let sheetOpen = $state(false);
  let closedWith = $state("");
</script>

<section class="panel" data-theme={theme} data-gallery={theme} aria-labelledby={`gallery-${theme}`}>
  <h2 id={`gallery-${theme}`}>{title}</h2>

  <div class="part">
    <h3>Type</h3>
    <p class="display">A score title in Fraunces</p>
    <p class="ui-text">Figtree for everything else: labels, hints and lists.</p>
    <p class="readouts">
      <span class="readout"><b>14</b><small>bar</small></span>
      <span class="readout"><b>72</b><small>bpm</small></span>
      <span class="readout"><b>18:42</b><small>timer</small></span>
    </p>
  </div>

  <div class="part">
    <h3>Button</h3>
    <div class="row">
      <Button variant="primary" icon="play">Resume</Button>
      <Button icon="music">Play</Button>
      <Button variant="ghost" kbd="N">Skip</Button>
    </div>
    <div class="row">
      <Button variant="primary" size="sm" icon="check" kbd="Y">Looks right</Button>
      <Button size="sm" icon="pencil">Fix</Button>
      <Button size="lg" iconEnd="arrow-right">Start checking</Button>
      <Button disabled>Not now</Button>
    </div>
  </div>

  <div class="part">
    <h3>IconButton</h3>
    <div class="row">
      <IconButton icon="sort" label="Sort" />
      <IconButton icon="plus" label="Add" variant="boxed" />
      <IconButton
        icon="star"
        label="Favourite"
        pressed={favourite}
        onclick={() => (favourite = !favourite)}
      />
      <IconButton icon="skip-back" label="Back to the start" size="lg" variant="boxed" />
      <IconButton icon="play" label="Play" size="xl" variant="primary" />
    </div>
  </div>

  <div class="part">
    <h3>Segmented</h3>
    <div class="row">
      <Segmented
        label="View"
        bind:value={view}
        options={[
          { value: "pdf", label: "Read", icon: "book-open" },
          { value: "score", label: "Play", icon: "music" },
          { value: "side", label: "Proof", icon: "columns" },
        ]}
      />
      <Segmented label="How did it go" size="sm" bind:value={rating} options={["1", "2", "3", "4", "5"]} />
    </div>
  </div>

  <div class="part">
    <h3>Chip</h3>
    <div class="row">
      <Chip label="Recent" selected={filter === "recent"} onclick={() => (filter = "recent")} />
      <Chip label="All" count={303} selected={filter === "all"} onclick={() => (filter = "all")} />
      <Chip label="Favourites" icon="star" count={24} selected={filter === "fav"} onclick={() => (filter = "fav")} />
      <Chip label="Studies" count={24} />
    </div>
  </div>

  <div class="part">
    <h3>Card</h3>
    <div class="cards">
      <Card tone="accent">
        <p class="overline">Continue</p>
        <p class="card-title">Page 3 of 4</p>
        <p class="card-note">Last night, 21:10</p>
      </Card>
      <Card>
        <p class="overline muted">Practice · last 30 days</p>
        <p class="card-stats"><b>6</b> sessions <b>2 h 05</b> played</p>
      </Card>
    </div>
  </div>

  <div class="part">
    <h3>StatusMark</h3>
    <ul class="legend">
      {#each BAR_STATUSES as status (status)}
        <li>
          <StatusMark {status} size={14} decorative />
          <span>{statusInfo(status).label}</span>
          <b>{counts[status]}</b>
        </li>
      {/each}
    </ul>
    <div class="row">
      {#each BAR_STATUSES as status (status)}
        <StatusMark {status} size={20} />
      {/each}
    </div>
  </div>

  <div class="part">
    <h3>BarStrip</h3>
    <BarStrip bars={BARS} current={currentBar} onselect={(bar) => (currentBar = bar)} />
    <div class="row strip-foot">
      <span class="chosen" data-chosen-bar={currentBar}>Bar <b>{currentBar}</b></span>
      <Button
        size="sm"
        iconEnd="arrow-right"
        kbd="N"
        onclick={() => (currentBar = nextBarWith(BARS, "to_check", currentBar) ?? currentBar)}
      >
        Next bar to check
      </Button>
    </div>
  </div>

  <div class="part">
    <h3>ProgressBar</h3>
    <div class="progress-demo">
      <ProgressBar tone="status" value={41} max={63} label="Bars checked" valueText="41 of 63 bars checked" />
      <span>41 of 63 bars checked</span>
      <ProgressBar value={3} max={5} label="Days practised" valueText="3 of 5 days" />
      <span>3 of 5 days</span>
    </div>
  </div>

  <div class="part">
    <h3>Kbd</h3>
    <p class="row keys">
      <Kbd keys="N" /> next bar <Kbd keys="P" /> previous <Kbd keys="Space" /> play <Kbd>Ctrl K</Kbd> search
    </p>
  </div>

  <div class="part">
    <h3>Icon</h3>
    <ul class="icons">
      {#each ICON_NAMES as name (name)}
        <li><Icon {name} size={22} /><span>{name}</span></li>
      {/each}
    </ul>
  </div>

  <div class="part">
    <h3>Dialog and Sheet</h3>
    <div class="row">
      <Button class="open-dialog" onclick={() => (dialogOpen = true)}>Open dialog</Button>
      <Button class="open-sheet" onclick={() => (sheetOpen = true)}>Open sheet</Button>
      {#if closedWith}<span class="closed-with">{closedWith}</span>{/if}
    </div>
  </div>

  <Dialog title="Stop the timer?" bind:open={dialogOpen} onclose={() => (closedWith = "Dialog closed")}>
    <p>The time so far is kept. You can log it now or keep going.</p>
    {#snippet actions()}
      <Button onclick={() => (dialogOpen = false)}>Keep going</Button>
      <Button variant="primary" onclick={() => (dialogOpen = false)}>Stop</Button>
    {/snippet}
  </Dialog>

  <!-- The other way to hold one: shown by being there, and closed by being
       taken away once its work is done. -->
  {#if sheetOpen}
    <Sheet
      title="Close session"
      open
      onclose={() => {
        sheetOpen = false;
        closedWith = "Sheet closed";
      }}
    >
      <p>How did it go?</p>
      <Segmented label="How did it go" bind:value={rating} options={["1", "2", "3", "4", "5"]} />
      {#snippet actions()}
        <Button onclick={() => (sheetOpen = false)}>Keep going</Button>
        <Button
          variant="primary"
          onclick={() => {
            sheetOpen = false;
            closedWith = "Session saved";
          }}
        >
          Save session
        </Button>
      {/snippet}
    </Sheet>
  {/if}
</section>

<style>
  .panel {
    min-width: 0;
    padding: var(--space-6) var(--space-5) var(--space-8);
    background: var(--bg);
    color: var(--ink);
    border-radius: var(--radius-xl);
    border: 1px solid var(--line-soft);
  }

  h2 {
    font-size: var(--text-2xl);
    margin-bottom: var(--space-4);
  }

  .progress-demo {
    display: grid;
    grid-template-columns: minmax(120px, 240px) auto;
    align-items: center;
    gap: var(--space-2) var(--space-3);
    font-size: var(--text-sm);
    color: var(--ink-dim);
  }

  .part {
    padding: var(--space-4) 0;
    border-top: 1px solid var(--line-soft);
  }

  h3 {
    font: var(--weight-bold) 11px / 1 var(--font-ui);
    letter-spacing: var(--tracking-overline);
    text-transform: uppercase;
    color: var(--ink-muted);
    margin-bottom: var(--space-3);
  }

  .row {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
    margin: 0 0 var(--space-2);
  }

  p {
    margin: 0;
  }

  .display {
    font: var(--weight-semibold) var(--text-3xl) / var(--leading-tight) var(--font-display);
  }

  .ui-text {
    margin-top: var(--space-2);
    color: var(--ink-dim);
  }

  .readouts {
    display: flex;
    gap: var(--space-6);
    margin-top: var(--space-3);
  }

  .readout {
    display: flex;
    flex-direction: column;
  }

  .readout b {
    font: var(--weight-bold) var(--readout-lg) / 1 var(--font-ui);
    font-variant-numeric: var(--figures-readout);
  }

  .readout small {
    margin-top: var(--space-1);
    font: var(--weight-semibold) 11px / 1 var(--font-ui);
    letter-spacing: 0.06em;
    text-transform: uppercase;
    color: var(--ink-muted);
  }

  .cards {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
    gap: var(--space-3);
  }

  .overline {
    font: var(--weight-bold) 11px / 1 var(--font-ui);
    letter-spacing: var(--tracking-overline);
    text-transform: uppercase;
    color: var(--accent-strong);
  }

  .overline.muted {
    color: var(--ink-muted);
  }

  .card-title {
    margin-top: var(--space-2);
    font: var(--weight-semibold) var(--text-xl) / var(--leading-tight) var(--font-display);
  }

  .card-note {
    color: var(--ink-dim);
    font-size: var(--text-sm);
  }

  .card-stats {
    margin-top: var(--space-2);
    color: var(--ink-dim);
  }

  .card-stats b {
    color: var(--ink);
    font-size: var(--readout-sm);
    font-variant-numeric: var(--figures-readout);
  }

  .legend {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-4);
    margin: 0 0 var(--space-3);
    padding: 0;
    list-style: none;
    color: var(--ink-dim);
    font-size: var(--text-sm);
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

  .strip-foot {
    margin-top: var(--space-3);
    justify-content: space-between;
  }

  .chosen b {
    font-variant-numeric: var(--figures-readout);
  }

  .keys {
    color: var(--ink-dim);
    font-size: var(--text-sm);
  }

  .icons {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(84px, 1fr));
    gap: var(--space-2);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .icons li {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 6px;
    padding: var(--space-2) var(--space-1);
    border-radius: var(--radius-sm);
    background: var(--bg-raised);
    color: var(--ink);
    font-size: 11px;
  }

  .icons span {
    color: var(--ink-muted);
  }

  .closed-with {
    color: var(--ink-muted);
    font-size: var(--text-sm);
  }
</style>
