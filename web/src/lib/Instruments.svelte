<script>
  import {
    DEFAULT_REFERENCE_HZ,
    auditionPitch,
    definitionFrom,
    draftFretProblem,
    draftFrom,
    draftNameProblem,
    draftPitchProblem,
    draftReference,
    draftStrings,
    formatFrequency,
    getInstruments,
    isPlayable,
    loadInstruments,
    playedPitch,
    removeInstrument,
    resizeStrings,
    saveInstrument,
  } from "./instruments.svelte.js";
  import { getAudition, prepareAudition } from "./audition.svelte.js";
  import SoundStatus from "./SoundStatus.svelte";

  const instruments = getInstruments();
  loadInstruments();
  // On entering the page, not on the first click, and the string buttons
  // wait for it - see audition.svelte.js.
  const audition = getAudition();
  prepareAudition();

  // The definition being edited, or null. A copy: nothing touches the saved
  // instrument until Save.
  let draft = $state(null);
  let presetKey = $state("");
  let saving = $state(false);
  // A save failure shows beside Save; a delete failure at section level, since
  // Delete works with no editor open.
  let editorError = $state("");
  let listError = $state("");
  // Which row has a delete in flight, so a double-click sends one DELETE.
  let removing = $state(null);
  // Which row is asking "delete this?": an instrument was typed in by hand, and
  // the scores that name it stop naming one.
  let confirmingDelete = $state(null);
  // What was last sounded and how many times, published as data-audition-* so
  // tests can see a click reached the synthesiser.
  let auditioned = $state(null);
  let auditions = $state(0);
  let auditionError = $state("");
  let notice = $state("");
  let retrying = $state(false);

  // The bounds a save is checked against, as the server serves them; its 422
  // has the last word.
  const limits = $derived(instruments.limits);

  // For the draft only: a saved instrument's strings come from the server.
  const reference = $derived(draftReference(draft, limits));
  const referenceInvalid = $derived(!!draft && reference === null);
  const strings = $derived(draftStrings(draft, limits));
  const unreachable = $derived(strings.filter((s) => s.midi != null && !isPlayable(s, limits)).length);
  const draftCapo = $derived((draft?.fretted && Number(draft.capo)) || 0);
  const fretProblem = $derived(draftFretProblem(draft, limits));
  const nameProblem = $derived(draftNameProblem(draft, limits));
  const pitchProblem = $derived(draftPitchProblem(draft, limits));
  // Save only for a draft the server would store; each reason it isn't is said
  // beside its field.
  const savable = $derived(
    !!draft &&
      !!limits &&
      !nameProblem &&
      !pitchProblem &&
      unreachable === 0 &&
      !fretProblem &&
      !referenceInvalid,
  );

  // The readout names the last thing sounded, so any change on screen clears it.
  function clearAudition() {
    auditioned = null;
    auditionError = "";
  }

  function startFromPreset(key) {
    presetKey = key;
    const preset = instruments.presets.find((p) => p.key === key);
    if (!preset) return;
    draft = draftFrom(preset);
    editorError = "";
    clearAudition();
  }

  function edit(instrument) {
    draft = draftFrom(instrument);
    presetKey = "";
    editorError = "";
    clearAudition();
  }

  function cancel() {
    draft = null;
    presetKey = "";
    editorError = "";
    clearAudition();
  }

  function setStringCount(count) {
    const { min_strings: least, max_strings: most } = limits;
    const wanted = Math.max(least, Math.min(most, Math.round(count) || least));
    draft.string_pitches = resizeStrings(draft.string_pitches, wanted);
  }

  function setFretted(fretted) {
    draft.fretted = fretted;
    // Fret fields are dropped, not hidden: the server rejects a fret count on
    // an unfretted definition.
    if (fretted) {
      draft.fret_count = draft.fret_count ?? 22;
      draft.capo = draft.capo ?? 0;
    } else {
      draft.fret_count = null;
      draft.capo = null;
    }
  }

  async function save() {
    if (saving || !savable) return;
    saving = true;
    editorError = "";
    listError = "";
    try {
      await saveInstrument(draft.id, definitionFrom(draft));
      draft = null;
      presetKey = "";
      clearAudition();
    } catch (e) {
      editorError = e?.message || "Could not save that.";
    } finally {
      saving = false;
    }
  }

  async function remove(instrument) {
    if (removing != null) return;
    removing = instrument.id;
    listError = "";
    notice = "";
    try {
      const unlinked = await removeInstrument(instrument.id);
      if (draft?.id === instrument.id) draft = null;
      clearAudition();
      // Said out loud rather than done silently: those scores were written for
      // this instrument, and they no longer name one.
      if (unlinked === 1) notice = "1 score no longer names an instrument.";
      else if (unlinked > 1) notice = `${unlinked} scores no longer name an instrument.`;
    } catch (e) {
      listError = e?.message || "Could not delete that.";
    } finally {
      removing = null;
      confirmingDelete = null;
    }
  }

  async function retryLoad() {
    retrying = true;
    try {
      await loadInstruments();
    } finally {
      retrying = false;
    }
  }

  // Plays the sounding pitch, capo included. What is published is built from
  // the note that came back, not the row passed in.
  async function play(string, instrument = null) {
    if (!isPlayable(string, limits)) return;
    auditionError = "";
    // One reference for both what is sounded and what the readout prints, so
    // the frequency on screen is the one heard.
    const hz = (instrument ? instrument.reference_pitch : reference) ?? DEFAULT_REFERENCE_HZ;
    try {
      const sounded = await auditionPitch(string.sounding_midi, hz);
      if (sounded == null) {
        // Null can mean an unplayable pitch or a note that never arrived, so
        // no cause is named.
        auditionError = "That string was not sounded.";
        return;
      }
      auditioned = {
        number: string.number,
        instrument: instrument ? instrument.name : draft?.name?.trim(),
        ...playedPitch(sounded, hz),
      };
      auditions += 1;
    } catch (e) {
      auditionError = e?.message || "The synthesiser could not be loaded.";
    }
  }

  function plural(count, word) {
    return `${count} ${word}${count === 1 ? "" : "s"}`;
  }

  /** "A440", "A415.5" - trimmed rather than rounded, so a reference of 415.6
   * does not read back as a tuning nobody uses. */
  function referenceLabel(hz) {
    return `A${Number(Number(hz).toFixed(2))}`;
  }

  function summary(instrument) {
    const parts = [plural(instrument.string_count, "string")];
    if (instrument.fretted) {
      parts.push(plural(instrument.fret_count, "fret"));
      if (instrument.capo) parts.push(`capo ${instrument.capo}`);
    } else {
      parts.push("unfretted");
    }
    parts.push(referenceLabel(instrument.reference_pitch));
    return parts.join(" · ");
  }
</script>

<!-- The sounding half of a string row, shared by saved and draft strings (the
     same shape) so the capo rule is written once. -->
{#snippet soundingOf(string, capo, instrument)}
  {#if capo > 0 && string.sounding_pitch}
    <span class="arrow" aria-hidden="true">→</span>
    <span class="string-sounding">{string.sounding_pitch}</span>
  {/if}
  {#if string.midi == null}
    <span class="string-bad">not a pitch name</span>
  {:else if string.sounding_frequency == null}
    <!-- the name is fine; the reference pitch is what cannot be used -->
    <span class="string-hz string-unknown">—</span>
  {:else}
    <span class="string-hz">{formatFrequency(string.sounding_frequency)}</span>
  {/if}
  <button
    class="play"
    disabled={!isPlayable(string, limits) || !audition.ready}
    aria-label={`Play string ${string.number}`}
    onclick={() => play(string, instrument)}
  >
    ▶
  </button>
{/snippet}

{#snippet capoLegend(capo)}
  {#if capo > 0}
    <p class="capo-note">
      Nominal tuning → sounding pitch, with the capo at fret {capo}. The stored tuning is the
      open one; what you hear is what the capo makes.
    </p>
  {/if}
{/snippet}

<section
  data-instrument-count={instruments.list.length}
  data-instrument-draft={draft ? (draft.id ?? "new") : ""}
  data-audition-count={auditions}
  data-audition-midi={auditioned?.midi ?? ""}
  data-audition-pitch={auditioned?.pitch ?? ""}
>
  <h2>Instruments</h2>
  <p class="hint">
    What you play, and how it is tuned. The same guitar in standard and in dropped D is two
    instruments here, because the tuning is what a score, a fretboard and playback all need to
    know. Play any string on its own to check a tuning by ear.
  </p>
  <SoundStatus />

  <!-- One readout for the section: a string plays from a saved row or the editor. -->
  <!-- Retryable: a preset is the only way to start a definition. -->
  {#if instruments.error}
    <p class="error load">
      {instruments.error}
      <button onclick={retryLoad} disabled={retrying}>
        {retrying ? "Trying…" : "Try again"}
      </button>
    </p>
  {/if}

  {#if auditionError}
    <p class="error audition">{auditionError}</p>
  {:else if auditioned}
    <p class="sounding">
      Sounding{auditioned.instrument ? ` ${auditioned.instrument},` : ""} string
      {auditioned.number} — {auditioned.pitch}, {formatFrequency(auditioned.frequency)}
    </p>
  {/if}

  {#if listError}
    <p class="error load">{listError}</p>
  {/if}

  {#if notice}
    <p class="notice">{notice}</p>
  {/if}

  {#if instruments.list.length}
    <ul class="owned">
      {#each instruments.list as instrument (instrument.id)}
        <li data-instrument-id={instrument.id}>
          <div class="owned-head">
            <div class="owned-text">
              <span class="owned-name">{instrument.name}</span>
              <span class="owned-summary">{summary(instrument)}</span>
            </div>
            <div class="owned-actions">
              <button onclick={() => edit(instrument)}>Tune</button>
              {#if confirmingDelete === instrument.id}
                <span class="confirm-delete">
                  Delete {instrument.name}? Your scores are kept.
                  <button
                    class="danger confirm-delete-yes"
                    disabled={removing != null}
                    onclick={() => remove(instrument)}
                  >
                    {removing === instrument.id ? "Deleting…" : "Delete"}
                  </button>
                  <button class="confirm-delete-no" onclick={() => (confirmingDelete = null)}>
                    Keep
                  </button>
                </span>
              {:else}
                <button
                  class="danger delete-instrument"
                  disabled={removing != null}
                  onclick={() => (confirmingDelete = instrument.id)}
                >
                  Delete
                </button>
              {/if}
            </div>
          </div>
          {@render capoLegend(instrument.capo ?? 0)}
          <ul class="strings">
            {#each instrument.strings as string (string.number)}
              <li
                data-string={string.number}
                data-frequency={string.sounding_frequency}
                data-sounding-midi={string.sounding_midi}
              >
                <span class="string-number">{string.number}</span>
                <span class="string-pitch-fixed">{string.pitch}</span>
                {@render soundingOf(string, instrument.capo ?? 0, instrument)}
              </li>
            {/each}
          </ul>
        </li>
      {/each}
    </ul>
  {:else if instruments.loaded && !instruments.error}
    <p class="empty">No instruments yet. Start from one of the presets below.</p>
  {/if}

  {#if !draft}
    {#if instruments.presets.length}
      <div class="start">
        <label>
          Start from
          <select value={presetKey} onchange={(e) => startFromPreset(e.currentTarget.value)}>
            <option value="">Choose a preset…</option>
            {#each instruments.presets as preset (preset.key)}
              <option value={preset.key}>{preset.name}</option>
            {/each}
          </select>
        </label>
      </div>
    {/if}
  {:else}
    <div class="editor">
      <div class="row">
        <label class="grow">
          Name
          <!-- No maxlength: it counts UTF-16 units where the server counts
               characters; draftNameProblem checks the length. -->
          <input
            type="text"
            bind:value={draft.name}
            placeholder="My guitar"
          />
        </label>
        <label class="narrow">
          Strings
          <input
            type="number"
            min={limits?.min_strings}
            max={limits?.max_strings}
            value={draft.string_pitches.length}
            onchange={(e) => setStringCount(Number(e.currentTarget.value))}
          />
        </label>
        <label class="narrow">
          Reference (Hz)
          <input
            type="number"
            min={limits?.min_reference_hz}
            max={limits?.max_reference_hz}
            step="0.5"
            bind:value={draft.reference_pitch}
          />
        </label>
      </div>

      {#if nameProblem}
        <p class="error name-problem">{nameProblem}</p>
      {/if}

      <div class="row">
        <label class="check">
          <input
            type="checkbox"
            checked={draft.fretted}
            onchange={(e) => setFretted(e.currentTarget.checked)}
          />
          Fretted
        </label>
        {#if draft.fretted}
          <label class="narrow">
            Frets
            <input
              type="number"
              min={limits?.min_frets}
              max={limits?.max_frets}
              bind:value={draft.fret_count}
            />
          </label>
          <label class="narrow">
            Capo
            <input
              type="number"
              min="0"
              max={(Number(draft.fret_count) || limits?.max_frets) - 1}
              bind:value={draft.capo}
            />
          </label>
        {:else}
          <p class="fretless">
            No frets, so no fret numbers and no tablature — the strings below are the reference
            a note is found against.
          </p>
        {/if}
      </div>

      {@render capoLegend(draftCapo)}

      <ul class="strings">
        {#each strings as string (string.number)}
          <li
            data-string={string.number}
            data-frequency={string.sounding_frequency ?? ""}
            data-sounding-midi={string.sounding_midi ?? ""}
          >
            <span class="string-number">{string.number}</span>
            <input
              class="string-pitch"
              type="text"
              spellcheck="false"
              aria-label={`String ${string.number} pitch`}
              value={string.pitch}
              oninput={(e) =>
                (draft.string_pitches[strings.length - string.number] = e.currentTarget.value)}
            />
            {@render soundingOf(string, draftCapo, null)}
          </li>
        {/each}
      </ul>

      {#if pitchProblem}
        <p class="error pitch-problem">{pitchProblem}</p>
      {/if}

      {#if referenceInvalid}
        <p class="error">
          The reference pitch must be between {limits?.min_reference_hz} and
          {limits?.max_reference_hz} Hz. Leave it empty for
          {limits?.default_reference_hz ?? DEFAULT_REFERENCE_HZ}.
        </p>
      {/if}

      {#if fretProblem}
        <p class="error fret-problem">{fretProblem}</p>
      {/if}

      {#if unreachable > 0}
        <p class="error">
          The capo puts {unreachable === 1 ? "a string" : `${unreachable} strings`} above the
          highest note that can be played.
        </p>
      {/if}

      {#if editorError}
        <p class="error">{editorError}</p>
      {/if}

      <div class="actions">
        <button class="primary" disabled={saving || !savable} onclick={save}>
          {draft.id == null ? "Save instrument" : "Save changes"}
        </button>
        <button onclick={cancel}>Cancel</button>
      </div>
    </div>
  {/if}
</section>

<style>
  h2 {
    font-size: 15px;
    margin-bottom: 6px;
  }

  .hint {
    color: var(--ink-dim);
    font-size: 13px;
    margin: 0 0 18px;
    line-height: 1.5;
  }

  .empty {
    color: var(--ink-dim);
    font-size: 13px;
    margin: 0 0 14px;
  }

  .owned {
    list-style: none;
    margin: 0 0 16px;
    padding: 0;
    display: flex;
    flex-direction: column;
    gap: 8px;
  }

  .owned > li {
    padding: 10px 14px;
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: var(--radius);
  }

  .owned-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
  }

  .owned-text {
    display: flex;
    flex-direction: column;
    min-width: 0;
  }

  .owned-name {
    font-family: var(--font-display);
  }

  .owned-summary {
    color: var(--ink-dim);
    font-size: 12px;
  }

  .owned-actions {
    display: flex;
    gap: 8px;
    flex-shrink: 0;
  }

  .confirm-delete {
    display: inline-flex;
    align-items: center;
    gap: 8px;
    font-size: 13px;
    color: var(--ink-dim);
  }

  .owned .strings {
    margin-top: 10px;
  }

  button.danger:hover {
    border-color: var(--danger);
    color: var(--danger);
  }

  .start {
    margin-bottom: 8px;
  }

  .editor {
    padding: 16px;
    background: var(--bg-raised);
    border: 1px solid var(--line);
    border-radius: var(--radius);
  }

  .row {
    display: flex;
    flex-wrap: wrap;
    align-items: flex-end;
    gap: 12px;
    margin-bottom: 14px;
  }

  label {
    display: flex;
    flex-direction: column;
    gap: 4px;
    font-size: 12px;
    color: var(--ink-dim);
  }

  label.grow {
    flex: 1;
    min-width: 160px;
  }

  label.narrow {
    width: 96px;
  }

  label.check {
    flex-direction: row;
    align-items: center;
    gap: 8px;
    font-size: 14px;
    color: var(--ink);
  }

  label.check input {
    width: 16px;
    height: 16px;
    padding: 0;
    accent-color: var(--brass);
  }

  .fretless {
    flex: 1;
    min-width: 200px;
    margin: 0;
    font-size: 12px;
    color: var(--ink-dim);
  }

  .capo-note {
    margin: 0 0 12px;
    font-size: 12px;
    color: var(--ink-dim);
    line-height: 1.5;
  }

  .strings {
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    flex-direction: column;
    gap: 6px;
  }

  .strings li {
    display: flex;
    align-items: center;
    gap: 10px;
  }

  .string-number {
    width: 20px;
    text-align: right;
    color: var(--ink-dim);
    font-size: 12px;
    flex-shrink: 0;
  }

  .string-pitch {
    width: 72px;
    text-align: center;
    font-family: var(--font-display);
  }

  .string-pitch-fixed {
    width: 44px;
    font-family: var(--font-display);
  }

  .arrow {
    color: var(--ink-dim);
    font-size: 12px;
  }

  .string-sounding {
    width: 44px;
    color: var(--brass-bright);
    font-family: var(--font-display);
  }

  .string-hz {
    /* tabular so a column of frequencies lines up on the decimal point */
    font-variant-numeric: tabular-nums;
    color: var(--ink-dim);
    font-size: 13px;
    min-width: 92px;
  }

  .string-unknown {
    color: var(--ink-dim);
    opacity: 0.6;
  }

  .string-bad {
    color: var(--danger);
    font-size: 12px;
    min-width: 92px;
  }

  .play {
    padding: 4px 10px;
    line-height: 1;
  }

  .play:disabled {
    opacity: 0.4;
    cursor: default;
  }

  .sounding {
    margin: 0 0 14px;
    font-size: 13px;
    color: var(--brass);
  }

  .error {
    color: var(--danger);
    font-size: 13px;
    margin: 14px 0 0;
  }

  .error.audition,
  .error.load {
    margin: 0 0 14px;
  }

  .error.load {
    display: flex;
    align-items: center;
    gap: 10px;
  }

  .notice {
    margin: 0 0 14px;
    font-size: 13px;
    color: var(--ink-dim);
  }

  .actions {
    display: flex;
    gap: 10px;
    margin-top: 18px;
  }
</style>
