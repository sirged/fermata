<script>
  // Marks over the bars to check, and the popover that asks about one: a layer of
  // its own in the scroller's space, so marks survive redraws and scroll free.
  import { tick, untrack } from "svelte";
  import { barQuestion } from "./proof-questions.js";
  import { groupFor } from "./proof-desk.js";
  import { onOutsidePress } from "./gestures/index.js";

  let {
    // The score view: barBoxes() and surfaceRect() (render/bar-boxes.js).
    view = null,
    // The scrolling stage and the renderer's host in it, watched for size changes
    // that move the drawing without a render.
    scroller = null,
    host = null,
    // Bumped after every finished render.
    renderTick = 0,
    // GET /api/scores/{id}/proof, or a PATCH's answer to it.
    proof = null,
    // False while the note editor owns staff clicks: marks stay drawn but let clicks through.
    interactive = true,
    // The score is in the trash, where nothing can be answered.
    readOnly = false,
    // async (region) => `{ src, inverted }` (the bar as printed, and whether the
    // reader inverts pages), or null.
    crop = null,
    // async ({ status, bars } | { status, pattern_key }) => the new proof state,
    // or null when not recorded (the caller says why).
    onAnswer = null,
    // (bar) => open the editor at that bar.
    onFix = null,
  } = $props();

  // A mark's target ends MARK_GAP px above the top staff line (clear of fret
  // numbers) and is a finger's 24 px tall; only a 4 px rule at its foot is drawn.
  const MARK_GAP = 8;
  const MARK_HEIGHT = 24;
  const POPOVER_WIDTH = 320;

  let layer = $state(null);
  let popover = $state(null);
  // Where the drawing surface sits in the scroller's scroll space.
  let origin = $state({ x: 0, y: 0, width: 0 });
  let boxes = $state.raw([]);

  function measureOrigin() {
    if (!view || !scroller) return;
    const surface = view.surfaceRect();
    if (!surface) return;
    const sr = scroller.getBoundingClientRect();
    const next = {
      x: surface.left - sr.left + scroller.scrollLeft,
      y: surface.top - sr.top + scroller.scrollTop,
      width: surface.width,
    };
    if (next.x !== origin.x || next.y !== origin.y || next.width !== origin.width) origin = next;
  }

  $effect(() => {
    void renderTick;
    const v = view;
    untrack(() => {
      measureOrigin();
      boxes = v ? v.barBoxes() : [];
    });
  });

  // A wider stage re-centres the paper, and horizontal layout grows it after the render, neither with a render of its own.
  $effect(() => {
    if (!scroller) return;
    const observer = new ResizeObserver(() => measureOrigin());
    observer.observe(scroller);
    if (host) observer.observe(host);
    return () => observer.disconnect();
  });

  let rows = $derived(new Map((proof?.bars ?? []).map((b) => [b.bar, b])));

  // A drawing with a bar more or fewer than the proof state (an edit in progress)
  // would shift every later mark, so none is drawn until they agree.
  let aligned = $derived(!!proof && boxes.length > 0 && boxes.length === proof.bars_total);

  let marks = $derived.by(() => {
    if (!aligned) return [];
    const out = [];
    for (const b of boxes) {
      const row = rows.get(b.bar);
      if (!row || row.status === "unchecked") continue;
      // From the staff, not the bar box, which can end just above the top line.
      const top = Math.max(0, b.staff.y - MARK_GAP - MARK_HEIGHT);
      out.push({
        bar: b.bar,
        status: row.status,
        left: b.real.x,
        width: b.real.width,
        top,
        // The foot of the bar's system: the popover hangs below it so the bar stays in sight.
        below: b.real.y + b.real.height,
      });
    }
    return out;
  });
  let toCheck = $derived(marks.filter((m) => m.status === "to_check"));

  // The one mark in the tab order; the arrow keys move along the rest.
  let focusBar = $state(null);
  let tabStop = $derived(toCheck.some((m) => m.bar === focusBar) ? focusBar : (toCheck[0]?.bar ?? null));

  async function focusMark(bar) {
    if (bar == null) return;
    focusBar = bar;
    await tick();
    layer?.querySelector(`.proof-mark[data-proof-bar="${bar}"]`)?.focus();
  }

  function after(bar) {
    return toCheck.find((m) => m.bar > bar)?.bar ?? toCheck.find((m) => m.bar !== bar)?.bar ?? null;
  }

  function onMarkKey(e, bar) {
    const i = toCheck.findIndex((m) => m.bar === bar);
    let target;
    switch (e.key) {
      case "ArrowRight":
      case "ArrowDown":
        target = toCheck[i + 1];
        break;
      case "ArrowLeft":
      case "ArrowUp":
        target = toCheck[i - 1];
        break;
      case "Home":
        target = toCheck[0];
        break;
      case "End":
        target = toCheck[toCheck.length - 1];
        break;
      case "Enter":
      case " ":
        // The button's own activation opens it; kept from the window, where Space plays or turns the page.
        e.stopPropagation();
        return;
      default:
        return;
    }
    e.preventDefault();
    e.stopPropagation();
    if (target) focusMark(target.bar);
  }

  // ------------------------------------------------------------- popover

  let openBar = $state(null);
  let openRow = $derived(openBar != null ? (rows.get(openBar) ?? null) : null);
  let openMark = $derived(openBar != null ? (toCheck.find((m) => m.bar === openBar) ?? null) : null);
  let question = $derived(openRow ? barQuestion(openBar, openRow.issues) : null);
  let cropped = $state(null);
  let cropPending = $state(false);
  let busy = $state(false);

  // The bar's group when one answer would settle it and reach another bar (see
  // groupFor in proof-desk.js).
  let group = $derived(openRow ? groupFor(proof, openBar) : null);

  // Under the bar, kept inside both the paper and the visible stage.
  let popoverLeft = $derived.by(() => {
    if (!openMark) return 0;
    const stage = scroller ? scroller.scrollLeft + scroller.clientWidth - origin.x : origin.width;
    const right = Math.min(origin.width, stage) - POPOVER_WIDTH - 8;
    return Math.max(0, Math.min(openMark.left, right));
  });

  // A bar answered somewhere else, or no longer drawn, has nothing to ask.
  $effect(() => {
    if (openBar != null && (!openMark || !interactive)) untrack(() => (openBar = null));
  });

  // A press anywhere else puts it away, leaving focus where the press sends it.
  $effect(() => {
    if (openBar == null) return;
    return onOutsidePress(() => popover, () => (openBar = null), ".proof-mark");
  });

  // Which opening is showing, so a late answer doesn't close a newer one.
  let opened = 0;

  function openPopover(bar) {
    if (!interactive) return;
    opened += 1;
    openBar = bar;
    focusBar = bar;
    cropped = null;
    const region = rows.get(bar)?.region;
    cropPending = !!(crop && region);
    if (cropPending) {
      crop(region).then(async (result) => {
        if (openBar !== bar) return;
        cropped = result;
        cropPending = false;
        // The picture makes the popover taller; keep it in view again.
        await tick();
        await popover
          ?.querySelector("img")
          ?.decode?.()
          .catch(() => {});
        if (openBar === bar) showPopover();
      });
    }
    tick().then(() => {
      popover?.querySelector("button:not([disabled])")?.focus({ preventScroll: true });
      showPopover();
    });
  }

  // Scroll so the bar and the popover under its system are both in sight, or the
  // bar and as much of the popover as fits.
  function showPopover() {
    if (!popover || !openMark || !scroller) return;
    // The mark first, for the panes around the staff and a sideways scroll.
    layer?.querySelector(`.proof-mark[data-proof-bar="${openMark.bar}"]`)?.scrollIntoView({
      block: "nearest",
      inline: "nearest",
    });
    const top = origin.y + openMark.top;
    const bottom = origin.y + popover.offsetTop + popover.offsetHeight;
    const room = scroller.clientHeight;
    let to = scroller.scrollTop;
    if (bottom - top > room || top < to) to = top - 8;
    else if (bottom > to + room) to = bottom - room + 8;
    if (to !== scroller.scrollTop) scroller.scrollTo({ top: Math.max(0, to) });
  }

  function closePopover(returnTo) {
    openBar = null;
    focusMark(returnTo);
  }

  async function answer(selection) {
    if (!onAnswer || busy || openBar == null) return;
    const bar = openBar;
    const asked = opened;
    busy = true;
    try {
      const state = await onAnswer({ status: "confirmed", ...selection });
      // Answered: on to the next bar. Not recorded: back to this one.
      if (opened === asked) closePopover(state ? after(bar) : bar);
    } finally {
      busy = false;
    }
  }

  function skip() {
    const bar = openBar;
    closePopover(after(bar) ?? bar);
  }

  function fix() {
    const bar = openBar;
    openBar = null;
    onFix?.(bar);
  }

  function onPopoverKey(e) {
    // Keys typed here are the popover's; the window's shortcuts (Space, arrows, Escape) stay out.
    e.stopPropagation();
    if (e.key === "Escape") {
      e.preventDefault();
      closePopover(openBar);
      return;
    }
    // Tab cycles the popover's buttons until it is answered or put away.
    if (e.key === "Tab") {
      const buttons = [...(popover?.querySelectorAll("button:not([disabled])") ?? [])];
      if (!buttons.length) return;
      const at = buttons.indexOf(document.activeElement);
      const next = e.shiftKey ? (at <= 0 ? buttons.length - 1 : at - 1) : (at + 1) % buttons.length;
      e.preventDefault();
      buttons[next].focus();
    }
  }
</script>

<!-- data-gesture-ignore: a press here is a tap, not a gesture on the staff. -->
<div
  class="proof-layer"
  data-gesture-ignore
  bind:this={layer}
  style="left:{origin.x}px; top:{origin.y}px;"
  data-proof-marks={marks.length}
  data-proof-to-check={toCheck.length}
  data-proof-aligned={aligned}
>
  {#if toCheck.length}
    <div class="proof-marks" role="group" aria-label="Bars to check">
      {#each toCheck as m (m.bar)}
        <button
          class="proof-mark"
          class:open={openBar === m.bar}
          data-gesture-ignore
          data-proof-bar={m.bar}
          data-proof-status={m.status}
          style="left:{m.left}px; top:{m.top}px; width:{m.width}px; height:{MARK_HEIGHT}px;"
          tabindex={interactive && m.bar === tabStop ? 0 : -1}
          disabled={!interactive}
          aria-label={`Bar ${m.bar}: check it against the page`}
          aria-haspopup="dialog"
          aria-expanded={openBar === m.bar}
          title={`Bar ${m.bar}: check it against the page`}
          onclick={() => openPopover(m.bar)}
          onkeydown={(e) => onMarkKey(e, m.bar)}
        ></button>
      {/each}
    </div>
  {/if}
  {#each marks as m (m.bar)}
    {#if m.status !== "to_check"}
      <div
        class="proof-done"
        data-proof-bar={m.bar}
        data-proof-status={m.status}
        style="left:{m.left}px; top:{m.top}px; width:{m.width}px; height:{MARK_HEIGHT}px;"
      ></div>
    {/if}
  {/each}

  {#if openMark && question}
    <div
      class="proof-popover"
      bind:this={popover}
      role="dialog"
      aria-labelledby="proof-question"
      data-gesture-ignore
      data-proof-open-bar={openBar}
      style="left:{popoverLeft}px; top:{openMark.below + 4}px; width:{POPOVER_WIDTH}px;"
      onkeydown={onPopoverKey}
      tabindex="-1"
    >
      <p class="proof-question" id="proof-question">{question.text}</p>
      {#if question.items.length}
        <ul class="proof-items">
          {#each question.items as item}
            <li>{item}</li>
          {/each}
        </ul>
      {/if}
      {#if cropped}
        <img
          class="proof-crop"
          class:inverted={cropped.inverted}
          src={cropped.src}
          alt={`Bar ${openBar} as printed, page ${openRow?.region?.page}`}
        />
      {:else if cropPending}
        <p class="proof-crop-pending">Loading the page…</p>
      {/if}
      {#if readOnly}
        <p class="proof-hint">This score is in the trash, so its bars can't be answered.</p>
      {/if}
      <div class="proof-actions">
        <button class="primary" disabled={busy || readOnly} onclick={() => answer({ bars: [openBar] })}>
          Looks right
        </button>
        <button disabled={busy} onclick={skip}>Skip</button>
        <button disabled={busy || readOnly || !onFix} onclick={fix}>Fix</button>
      </div>
      {#if group}
        <button class="proof-group" disabled={busy || readOnly} onclick={() => answer({ pattern_key: group.key })}>
          Apply to all {group.reach.length} like this
        </button>
        {#if group.left}
          <p class="proof-hint proof-group-left">
            {group.left}
            {group.left === 1
              ? "other like this has something else to check too, so it stays marked."
              : "others like this have something else to check too, so they stay marked."}
          </p>
        {/if}
      {/if}
    </div>
  {/if}
</div>

<style>
  /* Sized to nothing: marks are placed against its corner (the drawing surface's)
     and only they take pointer events. Above the renderer's cursor (z-index 1000). */
  .proof-layer {
    position: absolute;
    width: 0;
    height: 0;
    z-index: 1001;
    pointer-events: none;
  }

  .proof-mark,
  .proof-done {
    position: absolute;
    margin: 0;
    padding: 0;
    border: none;
    border-radius: 0;
    background: none;
    box-sizing: border-box;
  }

  /* Only a short rule just above the staff is visible; the target covers nothing. */
  .proof-mark {
    pointer-events: auto;
    cursor: pointer;
    transition: none;
  }

  .proof-mark::after,
  .proof-done::after {
    content: "";
    position: absolute;
    left: 6px;
    right: 6px;
    bottom: 0;
    height: 4px;
    border-radius: 2px;
    background: var(--score-accent);
  }

  .proof-mark::after {
    opacity: 0.7;
  }

  .proof-mark:hover::after,
  .proof-mark.open::after {
    opacity: 0.9;
  }

  .proof-mark:active {
    transform: none;
  }

  .proof-mark:focus-visible {
    outline: 2px solid var(--brass-bright);
    outline-offset: 1px;
    border-radius: 3px;
  }

  /* Under the note editor, a click on a mark reaches the note under it. */
  .proof-mark:disabled {
    pointer-events: none;
    cursor: default;
  }

  .proof-done {
    pointer-events: none;
  }

  .proof-done::after {
    height: 2px;
    opacity: 0.18;
  }

  /* The staff's own accent, so a mark matches the paper's ink in any theme. */
  :global(.at-host[data-score-theme="noir"]) ~ .proof-layer .proof-mark::after,
  :global(.at-host[data-score-theme="noir"]) ~ .proof-layer .proof-done::after {
    background: var(--score-noir-accent);
  }

  :global(.at-host[data-score-theme="print"]) ~ .proof-layer .proof-mark::after,
  :global(.at-host[data-score-theme="print"]) ~ .proof-layer .proof-done::after {
    background: var(--score-print-accent);
  }

  /* A card over the staff: the question, then the answers, "looks right" in the accent. */
  .proof-popover {
    position: absolute;
    z-index: 3;
    max-width: calc(100vw - 32px);
    pointer-events: auto;
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
    padding: var(--space-4);
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: var(--radius-lg);
    box-shadow: var(--shadow-popover-strong);
    color: var(--ink);
    font: var(--weight-regular) var(--text-sm) / var(--leading-ui) var(--font-ui);
  }

  .proof-popover:focus {
    outline: none;
  }

  .proof-question,
  .proof-hint,
  .proof-crop-pending {
    margin: 0;
  }

  .proof-question {
    font-size: var(--text-md);
    font-weight: var(--weight-semibold);
  }

  .proof-items {
    margin: 0;
    padding-left: 18px;
    color: var(--ink-dim);
    font-size: 12.5px;
  }

  .proof-hint,
  .proof-crop-pending {
    color: var(--ink-dim);
    font-size: 12.5px;
  }

  /* As the reader shows its pages in the dark. */
  .proof-crop.inverted {
    filter: invert(0.92) hue-rotate(180deg);
  }

  .proof-crop {
    display: block;
    max-width: 100%;
    max-height: 180px;
    object-fit: contain;
    align-self: flex-start;
    background: var(--pdf-page);
    border-radius: 4px;
  }

  .proof-actions {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
  }

  .proof-actions button,
  .proof-group {
    min-height: var(--target-sm);
    border-radius: var(--radius-sm);
  }

  .proof-group {
    align-self: flex-start;
  }
</style>
