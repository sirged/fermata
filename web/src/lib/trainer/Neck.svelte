<script>
  // The interactive fretboard (#25): an SVG display with no drill logic.
  import { DEFAULT_FRET_COUNT, inlayDots, noteAt, pitchClass, posKey } from "./neck.js";
  import { fretMarkerX, fretX, hitRadius } from "./neck-geometry.js";

  let {
    strings = [], // [{ number, midi }], any order; string 1 draws at the top
    fretCount = DEFAULT_FRET_COUNT,
    startFret = 0,
    markers = [], // [{ string, fret, kind }]: 'target', 'correct', 'incorrect' or 'hint'
    highlightNote = null, // a pitch class marked 'hint' wherever it sounds; a marker wins
    interactive = false,
    onTap = null, // (stringNumber, fret, note), for playable positions
  } = $props();

  const sorted = $derived([...strings].sort((a, b) => a.number - b.number));

  // ---- geometry, in SVG user units -----------------------------------------
  const NUT_GAP = 44; // space left of the nut wire, for open-string markers
  // Sizes only the board's total width; frets are placed by fretX (#287).
  const FRET_WIDTH = 62;
  const STRING_GAP = 34;
  const MARGIN = 22;
  const DOT_R = 5;
  const MARKER_R = 14;

  const boardWidth = $derived(Math.max(1, fretCount) * FRET_WIDTH);
  const width = $derived(NUT_GAP + boardWidth + MARGIN);
  const height = $derived(MARGIN * 2 + Math.max(0, sorted.length - 1) * STRING_GAP);

  function stringY(index) {
    return MARGIN + index * STRING_GAP;
  }

  // Every wire and marker takes its x from neck-geometry.js.
  function fretWireX(fret) {
    return NUT_GAP + fretX(fret, fretCount, boardWidth);
  }

  function positionX(fret) {
    return fret === 0 ? NUT_GAP / 2 : NUT_GAP + fretMarkerX(fret, fretCount, boardWidth);
  }

  // The invisible tap target: fixed at the open string, clamped elsewhere so
  // neighbours never overlap (hitRadius). The drawn mark keeps MARKER_R.
  function positionHitR(fret) {
    return fret === 0 ? MARKER_R + 8 : hitRadius(fret, fretCount, boardWidth);
  }

  const fretWires = $derived(
    Array.from({ length: Math.max(1, fretCount) + 1 }, (_, i) => i),
  );

  const drawnFrets = $derived(
    Array.from(
      { length: Math.max(0, fretCount - Math.max(0, startFret) + 1) },
      (_, i) => Math.max(0, startFret) + i,
    ),
  );

  const dotFrets = $derived(drawnFrets.filter((f) => f > 0 && inlayDots(f) > 0));

  // Keyed by position; the last of two for one spot wins.
  const explicit = $derived(
    new Map((markers ?? []).map((m) => [posKey(m.string, m.fret), m.kind])),
  );

  const highlighted = $derived(
    highlightNote
      ? new Set(
          sorted.flatMap((s) =>
            drawnFrets
              .filter((fret) => {
                const midi = noteAt(sorted, s.number, fret);
                return midi != null && pitchClass(midi) === highlightNote;
              })
              .map((fret) => posKey(s.number, fret)),
          ),
        )
      : new Set(),
  );

  function markerFor(stringNumber, fret) {
    const key = posKey(stringNumber, fret);
    // An explicit marker wins over the highlight.
    return explicit.get(key) ?? (highlighted.has(key) ? "hint" : null);
  }

  function tap(stringNumber, fret, note) {
    if (!interactive || typeof onTap !== "function") return;
    onTap(stringNumber, fret, note);
  }
</script>

<div class="neck" data-string-count={sorted.length} data-fret-count={fretCount}>
  <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label="Fretboard">
    <!-- the fingerboard itself -->
    <rect
      class="board"
      x={NUT_GAP}
      y={MARGIN - STRING_GAP / 2}
      width={boardWidth}
      height={Math.max(0, sorted.length - 1) * STRING_GAP + STRING_GAP}
    />

    <!-- inlay dots, centred vertically (or symmetric around centre for a
         double dot at 12/24) -->
    {#each dotFrets as fret (fret)}
      {#if inlayDots(fret) === 1}
        <circle
          class="inlay"
          cx={positionX(fret)}
          cy={MARGIN + (Math.max(0, sorted.length - 1) * STRING_GAP) / 2}
          r={DOT_R}
        />
      {:else}
        <circle class="inlay" cx={positionX(fret)} cy={MARGIN + STRING_GAP * 0.9} r={DOT_R} />
        <circle
          class="inlay"
          cx={positionX(fret)}
          cy={MARGIN + Math.max(0, sorted.length - 1) * STRING_GAP - STRING_GAP * 0.9}
          r={DOT_R}
        />
      {/if}
    {/each}

    <!-- fret wires; the nut (fret 0) drawn thicker -->
    {#each fretWires as fret (fret)}
      <line
        class="wire"
        class:nut={fret === 0}
        data-fret={fret}
        x1={fretWireX(fret)}
        x2={fretWireX(fret)}
        y1={MARGIN - STRING_GAP / 2}
        y2={MARGIN + Math.max(0, sorted.length - 1) * STRING_GAP + STRING_GAP / 2}
      />
    {/each}

    <!-- strings -->
    {#each sorted as string, i (string.number)}
      <line
        class="string"
        x1={NUT_GAP - 6}
        x2={fretWireX(Math.max(1, fretCount))}
        y1={stringY(i)}
        y2={stringY(i)}
      />
      <text class="string-label" x={4} y={stringY(i) + 4}>{string.number}</text>
    {/each}

    <!-- positions: one tappable target per (string, drawn fret) -->
    {#each sorted as string, i (string.number)}
      {#each drawnFrets as fret (fret)}
        {@const midi = noteAt(sorted, string.number, fret)}
        {#if midi != null}
          {@const note = pitchClass(midi)}
          {@const kind = markerFor(string.number, fret)}
          <!-- A static role, so a11y_no_noninteractive_tabindex holds; tabindex
               -1 keeps a display-only neck out of tab order. -->
          <g
            class="position"
            class:interactive
            data-string={string.number}
            data-fret={fret}
            data-note={note}
            data-marker={kind ?? ""}
            role="button"
            aria-label={`String ${string.number}, fret ${fret}`}
            aria-disabled={!interactive}
            tabindex={interactive ? 0 : -1}
            onclick={() => tap(string.number, fret, note)}
            onkeydown={(e) => {
              if (interactive && (e.key === "Enter" || e.key === " ")) {
                e.preventDefault();
                tap(string.number, fret, note);
              }
            }}
          >
            <!-- An invisible hit area larger than what is drawn. -->
            <circle class="hit" cx={positionX(fret)} cy={stringY(i)} r={positionHitR(fret)} />
            {#if kind}
              <circle class="mark {kind}" cx={positionX(fret)} cy={stringY(i)} r={MARKER_R} />
            {/if}
            <!-- Not on a 'target': that would answer the question. -->
            {#if kind && kind !== "target"}
              <text class="note-label {kind ?? ''}" x={positionX(fret)} y={stringY(i) + 4}
                >{note}</text
              >
            {/if}
          </g>
        {/if}
      {/each}
    {/each}
  </svg>
</div>

<style>
  .neck {
    width: 100%;
  }

  svg {
    display: block;
    width: 100%;
    height: auto;
  }

  .board {
    fill: var(--surface-strong);
    stroke: var(--line);
  }

  .wire {
    stroke: var(--ink-dim);
    stroke-width: 1.5;
  }

  .wire.nut {
    stroke: var(--ink);
    stroke-width: 4;
  }

  .string {
    stroke: var(--ink-dim);
    stroke-width: 1.5;
  }

  .string-label {
    fill: var(--ink-dim);
    font-size: 11px;
    font-variant-numeric: tabular-nums;
  }

  .inlay {
    fill: var(--line);
  }

  .position.interactive {
    cursor: pointer;
  }

  .hit {
    fill: transparent;
    /* No stroke: a touch target, not a drawn element. */
  }

  .position.interactive:focus-visible .hit {
    fill: none;
    stroke: var(--focus-ring);
    stroke-width: 2;
  }

  .mark {
    stroke-width: 2;
  }

  /* The position being asked about, in the accent the app uses for "here". */
  .mark.target {
    fill: var(--bg-raised);
    stroke: var(--accent-strong);
    stroke-width: 3;
  }

  .mark.correct {
    fill: var(--accent);
    stroke: var(--accent-strong);
  }

  /* Not --danger: a wrong answer is information, not a fault. */
  .mark.incorrect {
    fill: var(--bg-raised);
    stroke: var(--ink-dim);
  }

  /* A revealed or highlighted position: quiet, only to notice. */
  .mark.hint {
    fill: var(--line);
    stroke: var(--ink-dim);
    stroke-width: 1.5;
  }

  .note-label {
    fill: var(--ink);
    font-size: 12px;
    font-weight: 600;
    text-anchor: middle;
    pointer-events: none;
    font-variant-numeric: tabular-nums;
  }

  /* Ink on the accent fill, as a primary button pairs them. */
  .note-label.correct {
    fill: var(--ink-on-accent);
  }

  .note-label.target {
    fill: var(--accent-strong);
  }
</style>
