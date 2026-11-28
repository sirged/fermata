<script>
  // The metronome's interface wherever it appears. The tempo shown comes back
  // from the audio layer, never computed here, so the readout can't hide a bug.
  import { untrack } from "svelte";
  import Icon from "./ui/Icon.svelte";
  import { DEFAULT_METRONOME_BPM, MAX_METRONOME_BPM, MIN_METRONOME_BPM } from "./metronome.js";
  import { readJson, writeJson } from "./storage.js";
  import {
    BPM_PRESETS,
    METER_PRESETS,
    PROPORTION_PRESETS,
    SUBDIVISION_LABELS,
    createMetronomeEngine,
    seedBpmForRate,
  } from "./metronome-engine.js";

  let {
    // Declared, not inferred from `control`: the score viewer passes null on its
    // first render, which would build a second engine.
    ownsClick = true,
    // A metronome-shaped object to drive when ownsClick is false; it may arrive
    // late or be replaced.
    control = null,
    // The live click rate from `control`, clicks per minute.
    tempo = null,
    // "slowest"/"fastest" when the range clamp, not the setting, decided the
    // rate; read only with a `control`.
    limit = null,
    // Bound, so a parent (the viewer's gig HUD) can read it.
    enabled = $bindable(false),
    // True when there is a piece tempo to take a percentage of; otherwise the
    // mode choice isn't offered and the click is a plain BPM.
    proportionBase = false,
    // "marked", "transcribed" or "default" (none declared, #102): only "marked"
    // reads as a marking, and "default" is called "assumed" (provenance.js).
    tempoSource = "marked",
    // With "default" only: true when the score declares a tempo, just not at
    // the start, so "this score has no tempo" would be false.
    tempoElsewhere = false,
    // The piece's own tempo, for "100% of what?". Null when unknown.
    baseTempoLabel = null,
    // Pre-fill; null means not known yet. A late arrival (the practice page
    // gets it from the server) is adopted unless something was set by hand.
    initialBpm = null,
    // A localStorage key to remember the settings under, or null to forget them.
    remember = null,
    // Drops the meter/subdivision/accent row: over a piece the meter comes from
    // the score, and the toolbar is crowded.
    compact = false,
    // The phone-at-a-stand layout: a big tempo number and thumb-sized
    // start/stop and one-bpm controls, settings underneath.
    prominent = false,
    // For a prominent metronome on a page whose next action is something else:
    // Start is drawn as a plain button, so the accent marks one thing.
    quiet = false,
    // The settings a compact caller exposes. Bindable and null by default, so
    // "not supplied" stays distinguishable for the pre-fill chain below.
    mode = $bindable(null),
    proportion = $bindable(null),
    bpm = $bindable(null),
    // A shortcut token to show on the toggle ("N" in the score viewer, #92).
    // Label only: the caller owns the key listener.
    keyHint = null,
    // The toggle's own word, "Metronome" unless the caller names it.
    label = "Metronome",
    // "all", "toggle" or "controls"; two mounts share the bound settings.
    part = "all",
  } = $props();

  // Over a piece nothing persists: yesterday's proportion would be a silent wrong
  // default. Standing alone it persists per device (`remember`).
  const stored = untrack(() => (remember ? readJson(remember) : null));

  function persist() {
    if (!remember) return;
    // Device-local until /api/settings can carry it (then use setSetting()).
    writeJson(remember, { mode, proportion, bpm, subdivision, accent, meter });
  }

  // Fill anything the parent left null; writing through a bound prop lets a
  // parent keep the settings across an unmount (gig mode).
  if (mode == null) mode = stored?.mode ?? (untrack(() => proportionBase) ? "proportion" : "bpm");
  // A percentage, as a player says it ("seventy percent").
  if (proportion == null) proportion = stored?.proportion ?? 100;
  if (bpm == null) bpm = stored?.bpm ?? untrack(() => initialBpm) ?? DEFAULT_METRONOME_BPM;

  // Not bindable: shown only when not compact, and only the compact caller
  // unmounts mid-use.
  let subdivision = $state(stored?.subdivision ?? 1);
  let accent = $state(stored?.accent ?? true);
  let meter = $state(stored?.meter ?? "4/4");

  // An engine of our own for a caller with no transport; it holds no audio until
  // the click is on. `ownsClick` is read once, so it must be right at first render.
  let ownTempo = $state(null);
  let ownLimit = $state(null);
  const ownEngine = untrack(() => ownsClick)
    ? createMetronomeEngine({
        onTempo: (rate, atLimit) => {
          ownTempo = rate;
          ownLimit = atLimit;
        },
      })
    : null;
  const target = $derived(ownEngine ?? control);
  const liveTempo = $derived(ownEngine ? ownTempo : tempo);
  const liveLimit = $derived(ownEngine ? ownLimit : limit);

  // True once anything is set by hand, so a late pre-fill (e.g. after logging
  // a session reloads them) never overwrites a choice.
  let touched = $state(false);

  function meterParts(text) {
    const m = /^\s*(\d+)\s*\/\s*(\d+)\s*$/.exec(String(text ?? ""));
    if (!m) return null;
    return { numerator: Number(m[1]), denominator: Number(m[2]) };
  }

  // The subdivision options for the current meter's click unit (see
  // SUBDIVISION_LABELS); x/4 while the meter doesn't parse.
  const subdivisionLabels = $derived(SUBDIVISION_LABELS(meterParts(meter)?.denominator ?? 4));

  // Every setting, enabled last so the click never starts on stale values.
  function applyAll(c) {
    if (!c) return;
    c.setMode(mode);
    c.setProportion(proportion / 100);
    c.setBpm(bpm);
    c.setSubdivision?.(subdivision);
    c.setAccent?.(accent);
    const parts = meterParts(meter);
    if (parts && !proportionBase) c.setMeter?.(parts.numerator, parts.denominator);
    c.setEnabled(enabled);
  }

  // Tracks `control`'s identity only, re-pushing every setting to a late or
  // replaced one.
  $effect(() => {
    const c = control;
    if (ownEngine || !c) return;
    untrack(() => applyAll(c));
  });

  if (ownEngine) applyAll(ownEngine);

  // A pre-fill arriving after mount; tracks `initialBpm` only, and yields to
  // anything set by hand.
  $effect(() => {
    const next = initialBpm;
    if (next == null) return;
    untrack(() => {
      if (touched || bpm === next) return;
      bpm = next;
      target?.setBpm(next);
    });
  });

  $effect(() => () => ownEngine?.destroy());

  function toggle() {
    enabled = !enabled;
    target?.setEnabled(enabled);
    // Autoplay policy grants audio to this gesture's call stack; a supplied
    // `control` primes on its own Play.
    if (enabled) ownEngine?.prime();
  }

  function clamp(v, lo, hi) {
    return Math.min(hi, Math.max(lo, v));
  }

  function chooseMode(next) {
    // Into fixed BPM, seed from the live rate heard, so the tempo doesn't change.
    if (next === "bpm" && liveTempo != null) {
      bpm = seedBpmForRate(liveTempo, subdivision);
    }
    touched = true;
    mode = next;
    target?.setMode(mode);
    if (mode === "bpm") target?.setBpm(bpm);
    else target?.setProportion(proportion / 100);
    persist();
  }

  function setProportion(next) {
    // Checked before clamping: Number("") is 0, so the preset select's empty
    // "between presets" option would otherwise jump to the bottom.
    const n = Number(String(next).trim());
    if (String(next).trim() === "" || !Number.isFinite(n)) return;
    const clamped = clamp(Math.round(n), PROPORTION_PRESETS[0], PROPORTION_PRESETS.at(-1));
    touched = true;
    proportion = clamped;
    target?.setProportion(clamped / 100);
    persist();
  }

  function setBpm(next) {
    // Checked before the clamp, as in setProportion.
    const n = Number(String(next).trim());
    if (String(next).trim() === "" || !Number.isFinite(n)) return;
    const clamped = clamp(Math.round(n), MIN_METRONOME_BPM, MAX_METRONOME_BPM);
    touched = true;
    bpm = clamped;
    target?.setBpm(clamped);
    persist();
  }

  // One beat per minute; from proportion mode this first switches to fixed BPM,
  // as a percentage step can't hit a round bpm.
  function nudge(step) {
    if (mode !== "bpm") chooseMode("bpm");
    setBpm(bpm + step);
  }

  function chooseSubdivision(next) {
    touched = true;
    subdivision = Number(next);
    target?.setSubdivision?.(subdivision);
    persist();
  }

  function toggleAccent() {
    touched = true;
    accent = !accent;
    target?.setAccent?.(accent);
    persist();
  }

  function chooseMeter(next) {
    touched = true;
    meter = next;
    const parts = meterParts(next);
    if (parts) target?.setMeter?.(parts.numerator, parts.denominator);
    persist();
  }

  // When the range clamp decides the rate, say so in visible text (a phone has
  // no hover), or "15%" beside "20" reads as a bug.
  const limitNote = $derived(
    liveLimit === "slowest"
      ? "at its slowest"
      : liveLimit === "fastest"
        ? "at its fastest"
        : null,
  );
  const limitWhy = $derived(
    liveLimit === "slowest"
      ? `A slower click than ${MIN_METRONOME_BPM} a minute stops being a metronome and starts being a wait, so this is as slow as it goes - the setting above asks for less than the click can sound.`
      : liveLimit === "fastest"
        ? `A faster click than ${MAX_METRONOME_BPM} a minute is not a tempo practice happens at, and one click's tail would run into the next one's attack, so this is as fast as it goes - the setting above asks for more than the click can sound.`
        : null,
  );

  // Only "marked" claims something was read off a page.
  const tempoUnverified = $derived(tempoSource !== "marked");
  // "♩ = 96" is notation for a printed marking; the fallback reads "assumed
  // 120 bpm" so our choice can't be mistaken for one.
  const baseLabel = $derived.by(() => {
    if (!(proportionBase && mode === "proportion" && baseTempoLabel != null)) return null;
    if (tempoSource === "default") return `assumed ${baseTempoLabel} bpm`;
    return `${tempoSource === "transcribed" ? "transcribed" : "marked"} ♩ = ${baseTempoLabel}`;
  });
  const baseAside = $derived(
    tempoSource === "default" ? (tempoElsewhere ? "(none at the start)" : "(none in the score)") : null,
  );
  const baseNote = $derived(baseLabel && [baseLabel, baseAside].filter(Boolean).join(" "));
  const baseMarkLabel = $derived(
    tempoSource !== "default"
      ? `Unverified: tempo ${baseTempoLabel} came from a transcription, not a printed marking`
      : tempoElsewhere
        ? `Unverified: this score marks no tempo at its start, so ${baseTempoLabel} bpm was assumed rather than read`
        : `Unverified: this score declares no tempo, so ${baseTempoLabel} bpm was assumed rather than read`,
  );
</script>

<div class="metronome" class:compact class:prominent>
  {#if prominent}
    <!-- Shown before starting too; falls back to the engine's currentRate()
    until the audio layer reports. -->
    <div class="metronome-big" aria-live="off">
      <span class="metronome-readout-large" title="clicks per minute">{liveTempo ?? target?.currentRate?.() ?? bpm}</span>
      <span class="metronome-unit">bpm</span>
    </div>
    {#if limitNote}
      <span class="metronome-limit" title={limitWhy}>{limitNote}</span>
    {/if}
  {/if}
  {#if part !== "controls"}
    <button
      class="metro-toggle"
      class:on={enabled}
      class:primary={prominent && !quiet && !enabled}
      onclick={toggle}
      title={keyHint ? `Metronome click (${keyHint})` : "Metronome click"}
      aria-keyshortcuts={keyHint}
      aria-pressed={part === "toggle" ? enabled : undefined}
    >
      {#if prominent}
        {enabled ? "■ Stop" : "▶ Start"}
      {:else}
        {#if part === "toggle"}<Icon name="metronome" size={20} />{/if}
        {label}
        {#if enabled && liveTempo != null}
          <span class="metronome-readout" title="clicks per minute">{liveTempo}</span>
        {/if}
      {/if}
    </button>
  {/if}
  <!-- In the toolbar the controls appear once the click is on; where the
  metronome is the content they are always there, so the tempo is set first. -->
  {#if part !== "toggle" && (enabled || prominent)}
    <div class="metronome-controls">
      {#if proportionBase}
        <!-- With no declared tempo the option names what it is a percentage
        of, so it can't contradict the note beside it. -->
        <select
          class="metronome-mode"
          value={mode}
          onchange={(ev) => chooseMode(ev.target.value)}
          title={tempoSource === "default"
            ? "What the metronome counts - the assumed tempo, since this score declares none, or a number set directly"
            : "What the metronome counts - the score's own tempo, or a number set directly"}
        >
          <option value="proportion">
            {tempoSource === "default" ? "% of assumed tempo" : "% of score tempo"}
          </option>
          <option value="bpm">Fixed BPM</option>
        </select>
      {/if}
      {#if mode === "proportion"}
        <!-- A native select: keyboard-steppable, and a full picker on a phone. -->
        <select
          class="metronome-presets"
          value={PROPORTION_PRESETS.includes(proportion) ? proportion : ""}
          onchange={(ev) => setProportion(ev.target.value)}
          title="Tempo, as a proportion of the score's own"
        >
          {#if !PROPORTION_PRESETS.includes(proportion)}
            <!-- typed, or stepped to, a value between the presets -->
            <option value="">{proportion}%</option>
          {/if}
          {#each PROPORTION_PRESETS as p}
            <option value={p}>{p}%</option>
          {/each}
        </select>
        <label>
          <input
            class="metronome-proportion"
            type="number"
            inputmode="numeric"
            min={PROPORTION_PRESETS[0]}
            max={PROPORTION_PRESETS.at(-1)}
            step="5"
            value={proportion}
            onchange={(ev) => {
              setProportion(ev.target.value);
              // Snapped back to what was accepted.
              ev.target.value = String(proportion);
            }}
          />
          %
        </label>
      {:else}
        <select
          class="metronome-presets"
          value={BPM_PRESETS.includes(bpm) ? bpm : ""}
          onchange={(ev) => setBpm(ev.target.value)}
          title="Tempo"
        >
          {#if !BPM_PRESETS.includes(bpm)}
            <option value="">{bpm}</option>
          {/if}
          {#each BPM_PRESETS as p}
            <option value={p}>{p}</option>
          {/each}
        </select>
        <label>
          <input
            class="metronome-bpm"
            type="number"
            inputmode="numeric"
            min={MIN_METRONOME_BPM}
            max={MAX_METRONOME_BPM}
            step="1"
            value={bpm}
            onchange={(ev) => {
              setBpm(ev.target.value);
              ev.target.value = String(bpm);
            }}
          />
          bpm
        </label>
      {/if}
      <span class="metronome-fine">
        <button
          class="metronome-slower"
          onclick={() => nudge(-1)}
          title={mode === "bpm" ? "One bpm slower" : "One bpm slower (takes the tempo over as a fixed number)"}
          aria-label="One beat per minute slower"
        >
          −
        </button>
        <button
          class="metronome-faster"
          onclick={() => nudge(1)}
          title={mode === "bpm" ? "One bpm faster" : "One bpm faster (takes the tempo over as a fixed number)"}
          aria-label="One beat per minute faster"
        >
          +
        </button>
      </span>
      {#if limitNote && !prominent}
        <!-- The prominent layout shows this under the big number instead. -->
        <span class="metronome-limit" title={limitWhy}>{limitNote}</span>
      {/if}
      {#if baseNote}
        <span
          class="metronome-base"
          class:inferred={tempoUnverified}
          title={`The tempo the percentages are of - ${baseNote}`}
        >
          {#if tempoUnverified}
            <!-- The app's unverified mark. -->
            <span class="mark" aria-label={baseMarkLabel}>●</span>
          {/if}
          {baseLabel}{#if baseAside}<span class="metronome-base-aside">{baseAside}</span>{/if}
        </span>
      {/if}
      {#if !compact}
        <select
          class="metronome-meter"
          value={meter}
          onchange={(ev) => chooseMeter(ev.target.value)}
          title="Time signature - which click is accented, and how a bar is subdivided"
        >
          {#if !METER_PRESETS.includes(meter)}
            <option value={meter}>{meter}</option>
          {/if}
          {#each METER_PRESETS as m}
            <option value={m}>{m}</option>
          {/each}
        </select>
        <select
          class="metronome-subdivision"
          value={subdivision}
          onchange={(ev) => chooseSubdivision(ev.target.value)}
          title="How finely each beat is clicked"
        >
          {#each subdivisionLabels as [value, label]}
            <option {value}>{label}</option>
          {/each}
        </select>
        <button
          class="metronome-accent"
          class:on={accent}
          onclick={toggleAccent}
          title="Accent the first click of each bar"
          aria-pressed={accent}
        >
          Accent
        </button>
      {/if}
    </div>
  {/if}
</div>

<style>
  /* display:contents: in the viewer's toolbar the toggle and controls must stay
     siblings of the other transport buttons in one flex row. */
  .metronome {
    display: contents;
  }

  /* The phone-at-a-stand layout: a column. */
  .metronome.prominent {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: var(--space-4);
  }

  .metronome-big {
    display: flex;
    align-items: baseline;
    gap: var(--space-2);
  }

  /* The one number on the screen, read from a stand at arm's length. */
  .metronome-readout-large {
    font-size: 80px;
    line-height: 1;
    font-weight: var(--weight-bold);
    font-variant-numeric: var(--figures-readout);
    letter-spacing: -0.02em;
    color: var(--ink);
  }

  .metronome-unit {
    font-size: var(--text-lg);
    font-weight: var(--weight-semibold);
    color: var(--ink-dim);
  }

  .metronome.prominent > button {
    min-width: 160px;
    min-height: 56px;
    padding: 0 var(--space-6);
    border-radius: var(--radius-lg);
    border-color: var(--control-line);
    font-size: var(--text-lg);
    font-weight: var(--weight-semibold);
  }

  .metronome.prominent > button.primary {
    border-color: var(--accent);
  }

  .metronome.prominent > button.on {
    background: var(--chip-on-bg);
    border-color: var(--chip-on-line);
    color: var(--chip-on-ink);
  }

  .metronome.prominent > button:focus-visible,
  .metronome.prominent .metronome-controls button:focus-visible {
    outline: 2px solid var(--focus-ring);
    outline-offset: 2px;
  }

  /* Where the metronome is the content, its settings sit open on the page. */
  .metronome.prominent .metronome-controls {
    justify-content: center;
    gap: var(--space-2) var(--space-3);
    padding: 0;
    border: 0;
    background: none;
  }

  .metronome.prominent .metronome-controls select,
  .metronome.prominent .metronome-controls input {
    min-height: var(--target-sm);
    border-radius: var(--radius-sm);
    border-color: var(--control-line);
    background: var(--bg-raised);
    font-size: var(--text-md);
  }

  .metronome.prominent .metronome-controls input {
    width: 72px;
    padding: 0 var(--space-2);
  }

  .metronome.prominent .metronome-controls label {
    font-size: var(--text-md);
  }

  .metronome.prominent .metronome-accent {
    min-height: var(--target-sm);
    padding: 0 var(--space-4);
    border-radius: var(--radius-pill);
    border-color: var(--control-line);
    font-weight: var(--weight-semibold);
  }

  .metronome.prominent .metronome-accent.on {
    background: var(--chip-on-bg);
    border-color: var(--chip-on-line);
    color: var(--chip-on-ink);
  }

  .metronome.prominent .metronome-fine {
    gap: var(--space-2);
  }

  .metronome.prominent .metronome-fine button {
    min-width: var(--target-lg);
    min-height: var(--target-lg);
    border-radius: var(--radius-md);
    border-color: var(--control-line);
    font-size: var(--text-2xl);
  }

  button.on {
    color: var(--brass-bright);
    border-color: var(--brass);
  }

  /* The live click rate, inline in the toggle where a glance already goes. */
  .metronome-readout {
    margin-left: 4px;
    font-variant-numeric: tabular-nums;
    opacity: 0.85;
  }

  /* The same shape as the viewer's .ladder-controls beside it; wraps on a
     phone. */
  .metronome-controls {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 8px;
    padding: 4px 8px;
    border: 1px solid var(--line);
    border-radius: 8px;
    background: var(--surface);
  }

  .metronome-controls select {
    font-size: 12px;
  }

  .metronome-controls label {
    display: flex;
    align-items: center;
    gap: 4px;
    font-size: 12px;
    color: var(--ink-dim);
  }

  .metronome-controls input {
    /* three digits: a fixed bpm runs to 208 and beyond */
    width: 52px;
    padding: 2px 4px;
  }

  /* The largest targets here: nudged mid-passage, holding an instrument. */
  .metronome-fine {
    display: inline-flex;
    gap: 2px;
  }

  .metronome-fine button {
    min-width: 40px;
    min-height: 40px;
    padding: 0;
    font-size: 16px;
    line-height: 1;
    font-variant-numeric: tabular-nums;
  }

  /* Stated, not warned: reaching the range's end isn't an error. Sits beside
     (or under) the number it explains. */
  .metronome-limit {
    font-size: 11px;
    color: var(--ink-dim);
    white-space: nowrap;
    font-style: italic;
  }

  .metronome.prominent .metronome-limit {
    font-size: var(--text-sm);
    margin-top: calc(-1 * var(--space-2));
  }

  .metronome-base {
    font-size: 11px;
    color: var(--ink-dim);
    white-space: nowrap;
  }

  /* On one row the undeclared-tempo note would clip the profile buttons. */
  .metronome-base-aside {
    display: block;
  }

  /* Flagged, not warned: the mark plus "transcribed" is the whole signal, as
     ScoreCompare's .gig-mark. */
  .metronome-base .mark {
    font-size: 9px;
    vertical-align: 1px;
    margin-right: 3px;
  }
</style>
