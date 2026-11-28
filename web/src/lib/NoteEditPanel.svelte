<script>
  // The note editor's panel (#10). `barTools` false leaves the bar row out (the
  // proof desk mustn't change the bar count); `onCancel` adds a Cancel.
  import { DURATION_TYPES } from "./editor/document.js";

  let { session, barTools = true, onCancel = null } = $props();

  // Labelled by the major key: only <fifths> is written, with no <mode>.
  const KEY_OPTIONS = [
    { fifths: -7, label: "7♭ (C♭)" },
    { fifths: -6, label: "6♭ (G♭)" },
    { fifths: -5, label: "5♭ (D♭)" },
    { fifths: -4, label: "4♭ (A♭)" },
    { fifths: -3, label: "3♭ (E♭)" },
    { fifths: -2, label: "2♭ (B♭)" },
    { fifths: -1, label: "1♭ (F)" },
    { fifths: 0, label: "0 (C)" },
    { fifths: 1, label: "1♯ (G)" },
    { fifths: 2, label: "2♯ (D)" },
    { fifths: 3, label: "3♯ (A)" },
    { fifths: 4, label: "4♯ (E)" },
    { fifths: 5, label: "5♯ (B)" },
    { fifths: 6, label: "6♯ (F♯)" },
    { fifths: 7, label: "7♯ (C♯)" },
  ];
  // A bar already carrying a meter not listed keeps it as its own option.
  const TIME_OPTIONS = [
    "2/4",
    "3/4",
    "4/4",
    "5/4",
    "6/4",
    "2/2",
    "3/2",
    "3/8",
    "5/8",
    "6/8",
    "7/8",
    "9/8",
    "12/8",
  ];

  // Blurs the control first, so the editor's keys act on the selection again:
  // left on a <select>, the next arrow would change it.
  function fromPanel(fn) {
    return (e) => {
      const el = e.currentTarget;
      const value = el.value;
      if (document.activeElement === el) el.blur();
      return fn(value, el);
    };
  }
</script>

<div class="edit-panel">
  {#if session.leavePrompt && session.dirty}
    <div class="leave-prompt" role="alertdialog" aria-label="Unsaved note edits">
      <span class="hint warn">Your note edits aren't saved yet.</span>
      <div class="leave-prompt-actions">
        <button class="primary" disabled={session.saving} onclick={session.saveAndExitEdit}>Save and finish</button>
        <button class="ghost" disabled={session.saving} onclick={session.discardAndExitEdit}>Discard changes</button>
        <button class="ghost" onclick={() => (session.leavePrompt = false)}>Keep editing</button>
      </div>
    </div>
  {/if}
  {#if session.editError}
    <p class="hint warn">{session.editError}</p>
  {:else if session.selectedRest != null}
    <!-- A rest is reached with the arrows, not a click (#238). -->
    <div class="edit-fields">
      <span class="hint">Rest ({session.selectedRest.type ?? "?"}{"".padStart(session.selDots, "·")}), voice {session.selectedRest.voice}</span>
      <label title="The string a typed digit will fret this rest onto, turning it into a note">
        String
        <select value={String(session.selRestString)} onchange={fromPanel(session.changeRestString)}>
          {#each Array.from({ length: session.editStringCount }, (_, i) => i + 1) as s}
            <option value={String(s)}>{s}</option>
          {/each}
        </select>
      </label>
      <span class="edit-hint">Type a fret digit to turn this rest into a note.</span>
    </div>
  {:else if session.selectedOrdinal == null}
    <!-- The shift+arrow hint is a title, not text (#251): a second line here would
      push the staff down between measuring a note-head and clicking it. -->
    <p
      class="edit-hint"
      title="Shift+← / Shift+→ extends the selection along the run, so a duration change or a delete can act on a whole phrase at once. Escape collapses it again."
    >Click a note on the staff to select it, then change its fret, string or duration. Arrow to a rest to select it.</p>
  {:else}
    <div class="edit-fields">
      {#if session.isRange()}
        <!-- A shift+arrow run (#251): Fret, Tie and Voice act on the anchor alone. -->
        <span class="hint" title="Shift+← / Shift+→ extends the selection along the run; Escape collapses it">
          {session.selRange.length} notes selected
        </span>
      {/if}
      <label title={session.isRange() ? "The fret applies to the anchor note only — one fret is one fretted position" : null}>
        Fret{session.isRange() ? " (anchor)" : ""}
        <input
          type="number"
          min="0"
          max="36"
          value={session.selFret}
          onchange={fromPanel(session.changeFret)}
        />
      </label>
      <label>
        String
        <select value={String(session.selString)} onchange={fromPanel(session.changeString)}>
          {#each Array.from({ length: session.editStringCount }, (_, i) => i + 1) as s}
            <option value={String(s)}>{s}</option>
          {/each}
        </select>
      </label>
      <label>
        Duration
        <select value={session.selType ?? ""} onchange={fromPanel(session.changeDuration)}>
          {#if !DURATION_TYPES.includes(session.selType)}
            <option value={session.selType ?? ""} disabled>{session.selType ?? "—"}</option>
          {/if}
          {#each DURATION_TYPES as t}
            <option value={t}>{t}</option>
          {/each}
        </select>
      </label>
      <label title="Augmentation dots — a dot adds half the note's value again (a dotted quarter is 1.5× a quarter)">
        Dots
        <select value={String(session.selDots)} onchange={fromPanel(session.changeDots)}>
          <option value="0">none</option>
          <option value="1">dotted</option>
          <option value="2">double</option>
        </select>
      </label>
      <label title="How this note is spelled — a flat, a natural or a sharp — for the same sounding pitch. The key signature and any accidental already in the bar choose the default; this overrides it.">
        Accidental
        <select value={String(session.selAlter ?? 0)} onchange={fromPanel(session.changeAccidental)}>
          {#if session.selAlter != null && ![-1, 0, 1].includes(session.selAlter)}
            <option value={String(session.selAlter)} disabled>{session.selAlter > 0 ? "𝄪" : "𝄫"}</option>
          {/if}
          <option value="-1">♭ flat</option>
          <option value="0">♮ natural</option>
          <option value="1">♯ sharp</option>
        </select>
      </label>
      <button
        class="enharmonic"
        onclick={() => session.cycleEnharmonic(1)}
        title="Cycle the enharmonic spelling (F♯ ↔ G♭) — the same sounding pitch, spelled the other way"
      >
        ♯/♭
      </button>
      <button
        class="tie-toggle"
        class:on={session.selTieStart}
        onclick={session.toggleTie}
        title="Tie this note to the next — they must be the same pitch and directly follow one another, so the two read as one held note. Over a selection it ties the anchor only."
      >
        {session.selTieStart ? "Tied →" : "Tie →"}
      </button>
      <label title="Move this note to another voice — the second voice (and its backup) is created if it does not exist yet. Over a selection it moves the anchor only, and collapses the selection to it.">
        Voice{session.isRange() ? " (anchor)" : ""}
        <select value={String(session.selVoice ?? "")} onchange={fromPanel(session.changeVoice)}>
          {#if session.selVoice != null && !session.selVoiceOptions.includes(session.selVoice)}
            <option value={String(session.selVoice)}>{session.selVoice}</option>
          {/if}
          {#each session.selVoiceOptions as vopt}
            <option value={String(vopt)}>{vopt}</option>
          {/each}
        </select>
      </label>
    </div>
  {/if}
  <div class="edit-actions">
    {#if session.editMode && session.selectedOrdinal != null && !session.divergenceOk}
      <!-- See divergenceOk. -->
      <span class="hint warn" title="The staff and the saved document disagree about this note.">
        ⚠ out of sync
      </span>
    {/if}
    {#if session.editWarn}<span class="hint warn">{session.editWarn}</span>{/if}
    {#if session.saveError}<span class="hint warn">{session.saveError}</span>{/if}
    <button class="ghost" disabled={!session.undoStack.length} onclick={session.undo} title="Undo">Undo</button>
    <button class="ghost" disabled={!session.redoStack.length} onclick={session.redo} title="Redo">Redo</button>
    {#if onCancel}
      <button class="ghost edit-cancel" disabled={session.saving} onclick={onCancel}>Cancel</button>
    {/if}
    <button class="primary" disabled={!session.dirty || session.saving} onclick={session.saveEdits}>
      {session.saving ? "Saving…" : "Save"}
    </button>
  </div>
  {#if barTools && !session.editError}
    <!-- The selection's bar (#300). Always rendered, disabled when nothing is
      selected, so the panel's height doesn't change and move the staff. -->
    <div class="edit-fields bar-fields">
      <span class="hint">
        {#if session.selBar}Bar {session.selBar.number ?? session.selBar.index + 1} of {session.selBar.count}{:else}Bar —{/if}
      </span>
      <label title="The key signature written at this bar. It carries forward to the bars after it, until one states its own. No note is re-spelled: the notes already written keep the spelling they carry.">
        Key
        <select
          disabled={!session.selBar}
          value={String(session.selBar?.fifths ?? 0)}
          onchange={fromPanel(session.changeKey)}
        >
          {#each KEY_OPTIONS as k}
            <option value={String(k.fifths)}>{k.label}</option>
          {/each}
        </select>
      </label>
      <label title="The time signature written at this bar, carried forward like the key. A meter this bar's music does not already add up to is refused, naming the bar and both sums — the notes are never re-barred to fit.">
        Time
        <select
          class="meter"
          disabled={!session.selBar}
          value={session.selBar?.beats != null ? `${session.selBar.beats}/${session.selBar.beatType}` : ""}
          onchange={fromPanel(session.changeTime)}
        >
          {#if session.selBar?.beats == null}
            <!-- No meter anywhere; choosing one writes it at this bar. -->
            <option value="" disabled>—</option>
          {:else if !TIME_OPTIONS.includes(`${session.selBar.beats}/${session.selBar.beatType}`)}
            <option value={`${session.selBar.beats}/${session.selBar.beatType}`}>
              {session.selBar.beats}/{session.selBar.beatType}
            </option>
          {/if}
          {#each TIME_OPTIONS as t}
            <option value={t}>{t}</option>
          {/each}
        </select>
      </label>
      <button
        class="bar-insert"
        disabled={!session.selBar}
        onclick={session.insertBarAfter}
        title="Insert an empty bar after this one — one whole-bar rest in each voice this bar is written in"
      >
        + Bar
      </button>
      <button
        class="bar-delete"
        disabled={!session.selBar}
        onclick={session.deleteBar}
        title="Delete this bar, and the music in it"
      >
        − Bar
      </button>
    </div>
  {/if}
  {#if session.saveConflict}
    <!-- A save the server refused (#267); nothing was written and the edits are
      still here. -->
    <div class="save-conflict" role="status">
      <span class="hint warn">
        {#if session.saveConflict.source}
          This score's notes changed somewhere else after you opened them
          here, so nothing was saved.
        {:else}
          The edit you opened here was thrown away somewhere else, so
          nothing was saved.
        {/if}
      </span>
      <div class="save-conflict-actions">
        {#if session.canReload}
          <button
            class="ghost"
            disabled={!!session.resolvingConflict}
            onclick={session.loadStoredEdit}
            title="Show what is stored now. What you have typed here goes."
          >
            {session.resolvingConflict === "load" ? "Loading…" : "Load what is stored"}
          </button>
        {/if}
        <button
          class="ghost"
          disabled={!!session.resolvingConflict}
          onclick={session.saveOverStoredEdit}
          title="Save what is here on top of the stored version, replacing it."
        >
          {session.resolvingConflict === "overwrite" ? "Saving…" : "Save mine over it"}
        </button>
      </div>
    </div>
  {/if}
</div>

<style>
  .edit-panel {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 12px 16px;
    padding: 10px 16px;
    border-bottom: 1px solid var(--line);
    background: var(--bg-raised);
  }

  .edit-hint {
    margin: 0;
    color: var(--ink-dim);
    font-size: 13px;
  }

  .edit-fields {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 12px;
  }

  .edit-fields label {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: 12.5px;
    color: var(--ink-dim);
  }

  .edit-fields input {
    width: 64px;
  }
  /* The bar row (#300), separated by a hairline: this note, then this bar. */
  .edit-fields.bar-fields {
    /* A full line in every state, so the wrapping row's height doesn't change
      with the selection and move the staff under an aimed note-head. */
    flex: 0 0 100%;
    padding-top: 8px;
    border-top: 1px solid var(--line);
  }
  .bar-fields button {
    font-size: 12.5px;
    padding: 2px 8px;
  }

  .edit-fields .tie-toggle,
  .edit-fields .enharmonic {
    align-self: center;
    padding: 5px 12px;
  }

  .edit-fields .tie-toggle.on {
    background: var(--brass);
    color: var(--ink-on-brass);
    font-weight: 600;
  }

  .edit-actions {
    display: flex;
    align-items: center;
    gap: 8px;
    margin-left: auto;
  }

  .edit-panel .hint {
    margin: 0;
    font-size: 12.5px;
    color: var(--ink-dim);
  }

  /* Full width, so the two choices stay readable on a tablet. */
  .save-conflict {
    flex-basis: 100%;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
    margin-top: 6px;
  }

  .save-conflict-actions {
    display: flex;
    gap: 8px;
    margin-left: auto;
  }

  .leave-prompt {
    flex-basis: 100%;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
  }

  .leave-prompt-actions {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    margin-left: auto;
  }

  .edit-panel .hint.warn {
    color: var(--danger);
  }

  .edit-panel .ghost {
    background: none;
    border-color: transparent;
    color: var(--ink-dim);
  }

  .edit-panel .ghost:hover {
    border-color: var(--line);
    color: var(--ink);
  }
</style>
