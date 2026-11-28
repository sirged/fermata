<script>
  // The loop card over the Play tab's transport: loop, count-in and tempo ladder.
  // TabViewer owns the loop and player; every change goes back by callback.
  import Button from "./ui/Button.svelte";
  import Icon from "./ui/Icon.svelte";
  import Kbd from "./ui/Kbd.svelte";
  import IconButton from "./ui/IconButton.svelte";
  import Segmented from "./ui/Segmented.svelte";
  import { LADDER_LIMITS, ladderProgressText } from "./play-transport.js";

  let {
    // {start, end}, bars from 1, or null with none chosen.
    bars = null,
    // The bar tapped first while choosing, or null.
    pickStart = null,
    // How many bars the score has, for the nudges' far end.
    barCount = 0,
    onNudge = () => {},
    countIn = false,
    countInBars = 1,
    onCountIn = () => {},
    ladder = false,
    onLadder = () => {},
    ladderStart = 60,
    ladderStep = 5,
    ladderTarget = 100,
    ladderPasses = 1,
    onLadderField = () => {},
    // The rungs in percent, and how far the climb has got (play-transport.js).
    rungs = [],
    climb = null,
    // The score's own tempo, to say a percentage as bpm; null without one.
    tempo = null,
    open = true,
    onToggleOpen = () => {},
    // Loops one bar, the one the readout stands at: the way to start a loop
    // without pointing at the staff.
    onLoopBar = () => {},
    readoutBar = 1,
  } = $props();

  const barsText = $derived(
    bars ? (bars.start === bars.end ? `Bar ${bars.start}` : `Bars ${bars.start}–${bars.end}`) : "No bars chosen",
  );
  const pickText = $derived(pickStart != null ? `From bar ${pickStart}: now tap the last bar` : null);
  const countInText = $derived(countIn ? (countInBars === 2 ? "2 bars" : "1 bar") : "Off");

  // A percentage as the tempo it gives, where the score has one to give.
  const asTempo = (pct) => (tempo ? `${Math.round((tempo * pct) / 100)}` : `${pct}%`);
  const unit = $derived(tempo ? " bpm" : "");
  const ladderSummary = $derived(
    `${asTempo(ladderStart)} → ${asTempo(ladderTarget)}${unit}, +${tempo ? Math.round((tempo * ladderStep) / 100) : `${ladderStep}%`} after ${ladderPasses === 1 ? "each pass" : `${ladderPasses} passes`}`,
  );
  const progressText = $derived(ladder && climb ? ladderProgressText(climb, rungs, ladderPasses) : "");
  // A chart of the rungs only while it has room to say something.
  const chart = $derived(rungs.length > 1 && rungs.length <= 12);
  // Each rung's height, from the first's to the last's, so the climb reads
  // as one at a glance.
  const lowest = $derived(rungs[0] ?? 0);
  const highest = $derived(rungs.at(-1) ?? 0);
  const rungHeight = (pct) => Math.round(10 + (24 * (pct - lowest)) / Math.max(1, highest - lowest));

  function field(name, ev) {
    const n = Number(ev.target.value);
    const [lo, hi] = LADDER_LIMITS[name];
    const v = Number.isFinite(n) ? Math.min(hi, Math.max(lo, Math.round(n))) : lo;
    onLadderField(name, v);
    // Snapped back to what was taken, so the box never shows a number that
    // is not in use.
    ev.target.value = String(v);
  }
</script>

{#snippet loopBar()}
  <Button size="sm" class="loop-bar" onclick={onLoopBar} title="Loop bar {readoutBar}, where the readout stands">
    Loop this bar
  </Button>
{/snippet}

{#snippet nudges(which, label)}
  <span class="nudge" role="group" aria-label={`${label} bar`}>
    <span class="nudge-label">{label}</span>
    <IconButton
      icon="minus"
      size="sm"
      variant="boxed"
      class={`nudge-${which}-down`}
      label={`${label} one bar earlier`}
      disabled={!bars || (which === "start" ? bars.start <= 1 : bars.end <= bars.start)}
      onclick={() => onNudge(which, -1)}
    />
    <IconButton
      icon="plus"
      size="sm"
      variant="boxed"
      class={`nudge-${which}-up`}
      label={`${label} one bar later`}
      disabled={!bars || (which === "start" ? bars.start >= bars.end : bars.end >= barCount)}
      onclick={() => onNudge(which, 1)}
    />
  </span>
{/snippet}

<section class="loop-card" class:open aria-label="Loop" data-loop-card={open ? "open" : "folded"}>
  {#if open}
    <header class="card-head">
      <span class="loop-mark"><Icon name="repeat" size={22} /></span>
      <h3 class="loop-bars" aria-live="polite">{barsText}</h3>
      <IconButton icon="chevron-down" size="sm" class="fold" label="Fold the loop card" onclick={onToggleOpen} />
    </header>
    <div class="card-nudges">
      {#if bars}
        {@render nudges("start", "Start")}
        {@render nudges("end", "End")}
      {:else}
        {@render loopBar()}
      {/if}
    </div>
    <p class="loop-hint">
      {#if pickText}<strong>{pickText}.</strong>{:else}
        <Icon name="repeat" size={14} />
        <span>
          Tap a bar, then another, to loop them · drag a handle or use − + to adjust ·
          <Kbd keys="Shift →" /> moves the end a beat
        </span>
      {/if}
    </p>

    <div class="card-row">
      <div class="row-text">
        <span class="row-title">Count-in</span>
        <span class="row-note">Before playback starts</span>
      </div>
      <Segmented
        label="Count-in"
        size="sm"
        class="count-in-length"
        focusOnPress={false}
        value={countIn ? countInBars : 0}
        options={[
          { value: 0, label: "Off" },
          { value: 1, label: "1 bar" },
          { value: 2, label: "2 bars" },
        ]}
        onchange={onCountIn}
      />
    </div>

    <div class="card-row ladder-row">
      <div class="row-text">
        <span class="row-title">Tempo ladder</span>
        <span class="row-note">{ladderSummary}</span>
      </div>
      <Segmented
        label="Tempo ladder"
        size="sm"
        class="ladder-toggle"
        focusOnPress={false}
        value={ladder ? "on" : "off"}
        options={[
          { value: "on", label: "On" },
          { value: "off", label: "Off" },
        ]}
        onchange={(v) => onLadder(v === "on")}
      />
    </div>

    {#if ladder}
      <div class="ladder-controls">
        <label>
          <span>From</span>
          <input type="number" min="13" max="100" step="1" value={ladderStart} onchange={(e) => field("start", e)} />
          <span class="unit">%</span>
        </label>
        <label>
          <span>To</span>
          <input type="number" min="10" max="200" step="1" value={ladderTarget} onchange={(e) => field("target", e)} />
          <span class="unit">%</span>
        </label>
        <label>
          <span>Step</span>
          <input type="number" min="1" max="25" step="1" value={ladderStep} onchange={(e) => field("step", e)} />
          <span class="unit">%</span>
        </label>
        <label title="How many passes at each speed before the next">
          <span>Passes</span>
          <input type="number" min="1" max="10" step="1" value={ladderPasses} onchange={(e) => field("passes", e)} />
        </label>
      </div>
      {#if chart}
        <ol class="rungs" aria-label="Ladder steps">
          {#each rungs as pct, i (i)}
            <li
              class="rung"
              class:done={climb && i < climb.rung}
              class:now={climb && i === climb.rung}
              aria-current={climb && i === climb.rung ? "step" : undefined}
            >
              <span class="rung-bar" style:height={`${rungHeight(pct)}px`}></span>
              <span class="rung-label">{asTempo(pct)}</span>
            </li>
          {/each}
        </ol>
      {/if}
      <p class="ladder-progress">
        <span class="ladder-step" aria-live="polite">{progressText}</span>
        {#if climb?.played}<span class="ladder-played">{climb.played} {climb.played === 1 ? "pass" : "passes"} so far</span>{/if}
      </p>
    {/if}
  {:else}
    <div class="strip">
      <span class="loop-mark"><Icon name="repeat" size={20} /></span>
      <span class="strip-item">
        <span class="strip-label">Loop</span>
        <span class="strip-value loop-bars">{pickText ? `From bar ${pickStart}` : barsText}</span>
      </span>
      {#if bars && pickStart == null}
        {@render nudges("end", "End")}
      {:else if pickStart != null}
        <span class="strip-hint">Now tap the last bar</span>
      {:else}
        <span class="strip-hint">Tap a bar, then another, or</span>
        {@render loopBar()}
      {/if}
      <span class="strip-item">
        <span class="strip-label">Count-in</span>
        <span class="strip-value">{countInText}</span>
      </span>
      {#if ladder}
        <span class="strip-item">
          <span class="strip-label">Ladder</span>
          <span class="strip-value">{asTempo(rungs[climb?.rung ?? 0] ?? ladderStart)}{unit}</span>
        </span>
        <span class="strip-item strip-progress">
          <span class="strip-label">Progress</span>
          <span class="strip-value ladder-step">{progressText}</span>
        </span>
      {/if}
      <IconButton icon="chevron-down" size="sm" class="fold unfold" label="Open the loop card" onclick={onToggleOpen} />
    </div>
  {/if}
</section>

<style>
  .loop-card {
    pointer-events: auto;
    width: min(460px, 100%);
    border-radius: var(--radius-lg);
    border: 1px solid var(--line);
    background: var(--bg-raised);
    box-shadow: var(--shadow-popover-strong);
    color: var(--ink);
    padding: var(--space-3) var(--space-4);
  }

  /* Open in full it can be taller than the staff it floats over; it is
     held to that height (TabViewer) and scrolls inside itself. */
  .loop-card.open {
    min-height: 0;
    overflow-y: auto;
  }

  .loop-card:not(.open) {
    width: auto;
    max-width: 100%;
    padding: var(--space-2) var(--space-3);
  }

  .card-head {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: var(--space-2) var(--space-3);
  }

  .loop-mark {
    display: inline-grid;
    place-items: center;
    color: var(--accent-strong);
  }

  .loop-bars {
    margin: 0;
    font-family: var(--font-display);
    font-size: var(--text-xl);
    font-weight: var(--weight-semibold);
    font-variant-numeric: var(--figures-readout);
    white-space: nowrap;
  }

  .card-nudges {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2) var(--space-5);
    margin-top: var(--space-2);
  }

  .nudge {
    display: inline-flex;
    align-items: center;
    gap: var(--space-1);
  }

  .nudge-label {
    font-size: var(--text-sm);
    color: var(--ink-dim);
    margin-right: var(--space-1);
  }

  .loop-hint {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    margin: var(--space-2) 0 0;
    font-size: var(--text-xs);
    color: var(--ink-dim);
  }

  .loop-hint > :global(.ui-icon) {
    flex: none;
  }

  .loop-hint strong {
    color: var(--ink);
    font-weight: var(--weight-semibold);
  }

  .card-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    flex-wrap: wrap;
    gap: var(--space-2) var(--space-3);
    margin-top: var(--space-2);
    padding-top: var(--space-2);
    border-top: 1px solid var(--line-soft);
  }

  .row-text {
    display: flex;
    flex-direction: column;
    min-width: 0;
  }

  .row-title {
    font-weight: var(--weight-semibold);
  }

  .row-note {
    font-size: var(--text-sm);
    color: var(--ink-dim);
  }

  .ladder-controls {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2) var(--space-3);
    margin-top: var(--space-2);
  }

  .ladder-controls label {
    display: inline-flex;
    align-items: center;
    gap: var(--space-1);
    font-size: var(--text-sm);
    color: var(--ink-dim);
  }

  /* No spin arrows: the room is for the figures, and the keyboard's arrow
     keys still step them. */
  .ladder-controls input {
    appearance: textfield;
    width: 54px;
    min-height: var(--target-sm);
    padding: 0 var(--space-2);
    font-variant-numeric: var(--figures-readout);
  }

  .ladder-controls input::-webkit-inner-spin-button,
  .ladder-controls input::-webkit-outer-spin-button {
    appearance: none;
    margin: 0;
  }

  .rungs {
    display: flex;
    align-items: flex-end;
    gap: var(--space-1);
    margin: var(--space-2) 0 0;
    padding: 0;
    list-style: none;
  }

  .rung {
    flex: 1;
    display: flex;
    flex-direction: column;
    align-items: stretch;
    gap: var(--space-1);
    min-width: 0;
  }

  .rung-bar {
    display: block;
    border-radius: var(--radius-xs);
    border: 1px dashed var(--control-line);
  }

  .rung.done .rung-bar {
    background: var(--ink-muted);
    border: 1px solid var(--ink-muted);
  }

  .rung.now .rung-bar {
    background: var(--accent);
    border: 1px solid var(--accent);
  }

  .rung-label {
    text-align: center;
    font-size: var(--text-xs);
    font-variant-numeric: var(--figures-readout);
    color: var(--ink-dim);
  }

  .rung.now .rung-label {
    color: var(--accent-strong);
    font-weight: var(--weight-bold);
  }

  .ladder-progress {
    display: flex;
    justify-content: space-between;
    flex-wrap: wrap;
    gap: var(--space-2);
    margin: var(--space-2) 0 0;
    font-size: var(--text-sm);
  }

  .ladder-played {
    color: var(--ink-dim);
  }

  .strip {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: var(--space-2) var(--space-4);
  }

  .strip-item {
    display: inline-flex;
    flex-direction: column;
    line-height: var(--leading-tight);
  }

  .strip-label {
    font-size: var(--text-xs);
    letter-spacing: var(--tracking-overline);
    text-transform: uppercase;
    color: var(--ink-dim);
  }

  .strip-value {
    font-weight: var(--weight-semibold);
    font-variant-numeric: var(--figures-readout);
    white-space: nowrap;
  }

  .strip-hint {
    font-size: var(--text-sm);
    color: var(--ink-dim);
  }

  .strip .loop-bars {
    font-family: var(--font-ui);
    font-size: var(--text-md);
  }

  .loop-card :global(.fold) {
    margin-left: auto;
  }

  .loop-card :global(.unfold) {
    transform: rotate(180deg);
  }
</style>
