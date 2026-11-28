<script>
  // A scrolling row of a piece's bars, one status mark each, keeping the current
  // bar in view. `every`: number every nth bar, and Page Up/Down's jump.
  import StatusMark from "./StatusMark.svelte";
  import { barLabel, normaliseBars, scrollToReveal, showsNumber, stepIndex } from "./bar-status.js";

  let { bars = [], current = null, onselect = null, label = "Bars", every = 8, class: className = "", ...rest } = $props();

  const list = $derived(normaliseBars(bars));
  const first = $derived(list[0]?.bar ?? 1);
  const last = $derived(list.at(-1)?.bar ?? 1);

  // The bar the keyboard is on: follows `current` until the arrows move it.
  let focused = $state(null);
  const tabBar = $derived(
    list.some((b) => b.bar === focused) ? focused : list.some((b) => b.bar === current) ? current : first,
  );

  let scroller = $state();

  function cellFor(bar) {
    return scroller?.querySelector(`[data-bar="${bar}"]`);
  }

  // Scroll just enough to show `bar` with a cell to spare either side.
  function reveal(bar, behavior = "smooth") {
    const cell = cellFor(bar);
    if (!scroller || !cell) return;
    const left = scrollToReveal({
      start: cell.offsetLeft,
      end: cell.offsetLeft + cell.offsetWidth,
      viewStart: scroller.scrollLeft,
      viewSize: scroller.clientWidth,
      margin: cell.offsetWidth,
      maxScroll: scroller.scrollWidth - scroller.clientWidth,
    });
    if (left != null) scroller.scrollTo({ left, behavior });
  }

  // A new current bar comes into view, at once the first time.
  let shownOnce = false;
  $effect(() => {
    const bar = current;
    if (bar == null || !scroller) return;
    reveal(bar, shownOnce ? "smooth" : "instant");
    shownOnce = true;
  });

  function onkeydown(event) {
    const index = list.findIndex((b) => b.bar === tabBar);
    const next = stepIndex(index, event.key, list.length, every);
    if (next == null) return;
    event.preventDefault();
    focused = list[next].bar;
    cellFor(focused)?.focus({ preventScroll: true });
    reveal(focused);
  }
</script>

<div
  class={["ui-bar-strip", className]}
  role="toolbar"
  aria-label={label}
  aria-orientation="horizontal"
  {onkeydown}
  {...rest}
>
  <div class="scroller" bind:this={scroller}>
    <ol class="cells">
      {#each list as { bar, status } (bar)}
        {@const here = bar === current}
        <li class="cell" class:here data-status={status}>
          <button
            type="button"
            class="bar"
            data-bar={bar}
            aria-label={barLabel(bar, status, { current: here })}
            aria-current={here ? "true" : undefined}
            tabindex={bar === tabBar ? 0 : -1}
            onclick={() => {
              focused = bar;
              onselect?.(bar);
            }}
          >
            <StatusMark {status} size={12} decorative />
          </button>
          <span class="num" aria-hidden="true">
            {showsNumber(bar, { first, last, every, current }) ? bar : ""}
          </span>
        </li>
      {/each}
    </ol>
  </div>
</div>

<style>
  .ui-bar-strip {
    min-width: 0;
    --cell: 28px;
  }

  /* Positioned, so a bar's offsetLeft is measured from the strip's own
     start, which is what reveal() scrolls by. */
  .scroller {
    position: relative;
    overflow-x: auto;
    overscroll-behavior-x: contain;
    scrollbar-width: thin;
    padding: 3px 2px 2px;
  }

  .cells {
    display: flex;
    gap: 2px;
    list-style: none;
    margin: 0;
    padding: 0;
    width: max-content;
  }

  .cell {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 6px;
    width: var(--cell);
  }

  .bar {
    display: grid;
    place-items: center;
    width: var(--cell);
    height: 32px;
    padding: 0;
    border-radius: var(--radius-xs);
    border: 1px solid transparent;
    background: var(--surface);
    cursor: pointer;
  }

  .bar:hover {
    border-color: var(--line);
  }

  .bar:focus-visible {
    outline: 2px solid var(--focus-ring);
    outline-offset: 1px;
  }

  .cell[data-status="to_check"] .bar {
    background: var(--status-to-check-wash);
  }

  .here .bar,
  .here .bar:hover {
    border: 2px solid var(--accent);
  }

  .num {
    min-height: 1em;
    font: var(--weight-medium) 11px / 1 var(--font-ui);
    font-variant-numeric: var(--figures-readout);
    color: var(--ink-muted);
  }

  .here .num {
    color: var(--accent-strong);
    font-weight: var(--weight-bold);
  }

  /* A bar a finger can land on without hitting its neighbour. */
  @media (max-width: 599px) {
    .ui-bar-strip {
      --cell: 44px;
    }

    .bar {
      height: 44px;
    }
  }
</style>
