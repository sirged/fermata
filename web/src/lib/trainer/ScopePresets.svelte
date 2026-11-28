<script>
  // Named drill scopes (#236), saved and picked through /api/trainer/presets.
  // Presets have no drill column, so either drill's are offered.
  import { api } from "../api.js";
  import Button from "../ui/Button.svelte";
  import { presetFromScope, scopeFromPreset } from "./constraints.js";

  let {
    // The instrument's strings, to spell out "every string" (presetFromScope).
    strings = [],
    // The scope as it stands right now, which is what Save stores.
    scope = {},
    // The preset in force, or null. Held by the parent, which knows when a
    // hand-turned control has left it.
    selectedId = null,
    // Locked mid-drill, like every scope control.
    disabled = false,
    onSelect = () => {},
  } = $props();

  let presets = $state([]);
  let loaded = $state(false);
  let name = $state("");
  let saving = $state(false);
  let problem = $state("");
  // Why the server refused the name typed, said under the field.
  let nameError = $state("");
  // What removing a preset reported: the sessions it covered.
  let notice = $state("");
  // The saved scope asking "remove this?": Remove asks first, as it can't be undone.
  let confirmingRemove = $state(null);

  async function load() {
    try {
      presets = await api.trainerPresets();
      problem = "";
    } catch (e) {
      problem = e?.message || "Saved scopes could not be loaded.";
    } finally {
      loaded = true;
    }
  }

  $effect(() => {
    load();
  });

  async function save() {
    const typed = name.trim();
    if (!typed || saving || disabled) return;
    saving = true;
    problem = "";
    nameError = "";
    notice = "";
    try {
      const saved = await api.createTrainerPreset(presetFromScope(typed, strings, scope));
      presets = [saved, ...presets];
      name = "";
      // The saved scope is the one in force, so it is selected at once.
      onSelect(scopeFromPreset(saved), saved.id);
    } catch (e) {
      const why = e?.message || "That scope could not be saved.";
      // Only a refusal about the name belongs under the name; a fret or
      // string refusal is also a 422.
      if (e?.status === 422 && /^a preset\b/.test(why)) nameError = why;
      else problem = why;
    } finally {
      saving = false;
    }
  }

  function choose(preset) {
    if (disabled) return;
    onSelect(scopeFromPreset(preset), preset.id);
  }

  async function remove(preset) {
    if (disabled) return;
    problem = "";
    notice = "";
    try {
      const result = await api.deleteTrainerPreset(preset.id);
      presets = presets.filter((p) => p.id !== preset.id);
      if (selectedId === preset.id) onSelect(null, null);
      // Sessions under a removed scope keep their day, length and activity.
      const kept = result?.sessions_kept ?? 0;
      notice =
        `${preset.name} is gone. ${kept} session${kept === 1 ? "" : "s"} logged under it ` +
        `kept their time.`;
    } catch (e) {
      problem = e?.message || "That scope could not be removed.";
    } finally {
      confirmingRemove = null;
    }
  }

  /** What a saved scope covers: its strings, fret range and key. Not
   * scopeLabel, which needs a live instrument to know what "every string" is. */
  function presetLabel(preset) {
    const parts = [];
    const named = preset.strings ?? [];
    if (named.length && named.length !== (strings ?? []).length) {
      parts.push(`string${named.length === 1 ? "" : "s"} ${named.join(", ")}`);
    }
    parts.push(`frets ${preset.start_fret}-${preset.end_fret}`);
    if (preset.key_root) {
      parts.push(`key of ${preset.key_root} ${preset.key_quality ?? "major"}`);
    }
    return parts.join(", ");
  }
</script>

<div class="presets" data-preset-count={presets.length} data-selected-preset={selectedId ?? ""}>
  <div class="row save-row">
    <label>
      <span>Save this scope as</span>
      <input
        class="preset-name"
        type="text"
        bind:value={name}
        {disabled}
        placeholder="A name for it"
        aria-invalid={nameError ? "true" : undefined}
        aria-describedby={nameError ? "preset-name-error" : undefined}
      />
    </label>
    <Button class="save-preset" onclick={save} disabled={disabled || saving || !name.trim()}>
      {saving ? "Saving…" : "Save"}
    </Button>
    {#if nameError}
      <p class="name-error" id="preset-name-error" role="alert">{nameError}</p>
    {/if}
  </div>

  {#if loaded && presets.length}
    <ul class="preset-list">
      {#each presets as preset (preset.id)}
        <li class="preset" data-preset-id={preset.id}>
          <button
            class="preset-choice"
            class:active={selectedId === preset.id}
            data-preset-name={preset.name}
            {disabled}
            onclick={() => choose(preset)}
          >
            <span class="preset-title">{preset.name}</span>
            <span class="preset-scope">{presetLabel(preset)}</span>
          </button>
          {#if confirmingRemove === preset.id}
            <span class="confirm-remove">
              Remove {preset.name}? Practice logged under it keeps its time.
              <Button size="sm" class="confirm-remove-yes" {disabled} onclick={() => remove(preset)}>
                Remove
              </Button>
              <Button size="sm" variant="ghost" class="confirm-remove-no" onclick={() => (confirmingRemove = null)}>
                Keep
              </Button>
            </span>
          {:else}
            <Button
              size="sm"
              variant="ghost"
              class="delete-preset"
              {disabled}
              aria-label={`Remove ${preset.name}`}
              onclick={() => (confirmingRemove = preset.id)}
            >
              Remove
            </Button>
          {/if}
        </li>
      {/each}
    </ul>
  {:else if loaded}
    <p class="quiet no-presets">
      No scope has been saved yet. Set the strings, the frets and the key you want, give it a
      name, and it will be here in this drill and in the other one.
    </p>
  {/if}

  {#if notice}
    <p class="notice preset-notice">{notice}</p>
  {/if}

  {#if problem}
    <p class="notice preset-problem">{problem}</p>
  {/if}
</div>

<style>
  .presets {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
  }

  .row {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    flex-wrap: wrap;
  }

  .name-error {
    flex-basis: 100%;
    margin: 0;
    color: var(--danger);
    font-size: var(--text-sm);
  }

  .save-row label {
    flex: 1 1 260px;
    display: flex;
    align-items: center;
    gap: var(--space-2);
    font-size: var(--text-md);
  }

  input[type="text"] {
    flex: 1;
    min-width: 12ch;
    min-height: var(--target-md);
    padding: 0 var(--space-3);
    border-radius: var(--radius-sm);
    background: var(--bg-raised);
    color: var(--ink);
    font: inherit;
    font-size: var(--text-md);
  }

  .preset-list {
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
  }

  .preset {
    display: flex;
    align-items: center;
    gap: var(--space-2);
  }

  .confirm-remove {
    display: inline-flex;
    align-items: center;
    flex-wrap: wrap;
    gap: var(--space-2);
    font-size: var(--text-sm);
    color: var(--ink-dim);
  }

  /* A saved scope: its name and what it covers, chosen like a chip. */
  .preset-choice {
    flex: 1;
    min-height: var(--target-md);
    display: flex;
    flex-direction: column;
    align-items: flex-start;
    gap: 2px;
    padding: var(--space-2) var(--space-4);
    text-align: left;
    border-radius: var(--radius-md);
    border: 1px solid var(--control-line);
    background: var(--bg-raised);
    color: var(--ink);
    font: inherit;
    cursor: pointer;
  }

  .preset-choice:hover:enabled {
    border-color: var(--accent-line);
  }

  .preset-choice:focus-visible {
    outline: 2px solid var(--focus-ring);
    outline-offset: 2px;
  }

  .preset-choice:disabled {
    opacity: 0.55;
    cursor: default;
  }

  .preset-choice.active {
    background: var(--chip-on-bg);
    border-color: var(--chip-on-line);
    color: var(--chip-on-ink);
  }

  .preset-title {
    font-size: var(--text-md);
    font-weight: var(--weight-semibold);
  }

  .preset-scope {
    font-size: var(--text-sm);
    color: var(--ink-dim);
    font-variant-numeric: tabular-nums;
  }

  .preset-choice.active .preset-scope {
    color: inherit;
  }

  .quiet {
    margin: 0;
    color: var(--ink-dim);
    font-size: var(--text-sm);
    line-height: var(--leading-body);
  }

  .notice {
    margin: 0;
    font-size: var(--text-md);
    color: var(--ink);
    background: var(--bg-raised);
    border: 1px solid var(--line-soft);
    border-radius: var(--radius-md);
    padding: var(--space-2) var(--space-3);
  }
</style>
