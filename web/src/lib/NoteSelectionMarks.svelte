<script>
  // The note editor's selection outlines, a run's anchor (#251) stronger. Goes in
  // the session's scroller(), which must be positioned.
  let { session } = $props();
</script>

{#if session.editMode}
  {#each session.overlays as mark (mark.ordinal)}
    <div
      class="note-selection"
      class:anchor={mark.anchor}
      data-editor-selected-head={mark.ordinal}
      style="left:{mark.left}px; top:{mark.top}px; width:{mark.width}px; height:{mark.height}px;"
    ></div>
  {/each}
{/if}

<style>
  /* Not interactive: a click passes through to select another note. */
  .note-selection {
    position: absolute;
    z-index: 1;
    border: 2px solid var(--brass-bright);
    border-radius: 4px;
    background: var(--selection-wash);
    pointer-events: none;
    box-sizing: border-box;
  }

  .note-selection.anchor {
    background: var(--selection-wash-strong);
  }
</style>
