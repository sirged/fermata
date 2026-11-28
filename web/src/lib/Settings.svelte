<script>
  import DataPortability from "./DataPortability.svelte";
  import Instruments from "./Instruments.svelte";
  import {
    getSettings,
    setSetting,
    STAFF_THEMES,
    STAFF_THEME_LABELS,
    STAFF_THEME_TOKEN_PREFIX,
    WEEK_STARTS,
    WEEK_START_LABELS,
  } from "./settings.svelte.js";
  import { APP_THEMES, APP_THEME_LABELS, APP_THEME_NOTES } from "./theme.js";

  const settings = getSettings();

  // The theme with a write in flight. The whole picker is disabled meanwhile,
  // so a second write for the key can't race the first.
  let pending = $state(null);
  let error = $state("");

  let weekPending = $state(false);

  // The look has its own pending flag and message, so a slow save of one
  // setting never greys out or explains away another.
  let lookPending = $state(false);
  let lookError = $state("");

  async function chooseLook(look) {
    if (look === settings.app_theme || lookPending) return;
    lookPending = true;
    lookError = "";
    try {
      await setSetting("app_theme", look);
    } catch (e) {
      lookError = e?.message ?? "Could not save that.";
    } finally {
      lookPending = false;
    }
  }

  async function chooseWeekStart(day) {
    if (day === settings.week_starts_on || weekPending) return;
    weekPending = true;
    error = "";
    try {
      await setSetting("week_starts_on", day);
    } catch (e) {
      error = e?.message ?? "Could not save that.";
    } finally {
      weekPending = false;
    }
  }

  async function chooseTheme(theme) {
    if (theme === settings.staff_theme || pending) return;
    pending = theme;
    error = "";
    try {
      await setSetting("staff_theme", theme);
    } catch (e) {
      // setSetting has rolled the value back; say why.
      error = e?.message ?? "Could not save that.";
    } finally {
      pending = null;
    }
  }
</script>

<div class="settings">
  <header>
    <a class="back" href="#/">← Library</a>
    <h1>Settings</h1>
  </header>

  <main>
    <section class="look">
      <h2 id="look-heading">Look</h2>
      <p class="hint">
        How the app around your scores is drawn. The staff theme below decides the score itself.
        Saved to your account, so it follows you to any device.
      </p>
      <div class="look-grid" role="group" aria-labelledby="look-heading">
        {#each APP_THEMES as look (look)}
          <button
            class="look-card"
            class:on={settings.app_theme === look}
            data-look={look}
            aria-pressed={settings.app_theme === look}
            disabled={lookPending}
            onclick={() => chooseLook(look)}
          >
            <!-- Drawn in that look's own tokens, whatever the page is in. -->
            <span class="look-swatch" data-theme={look} aria-hidden="true">
              <span class="look-rail"></span>
              <span class="look-page">
                <span class="look-title">Aa</span>
                <span class="look-line"></span>
                <span class="look-line short"></span>
                <span class="look-action"></span>
              </span>
            </span>
            <span class="look-name">
              <span class="label">{APP_THEME_LABELS[look]}</span>
              <span class="look-note">{APP_THEME_NOTES[look]}</span>
            </span>
          </button>
        {/each}
      </div>
      {#if lookError}
        <p class="error">{lookError}</p>
      {/if}
    </section>

    <section>
      <h2>Staff theme</h2>
      <p class="hint">
        How notation and tab are drawn, wherever a score renders. Saved to your account, so it
        follows you to any device.
      </p>
      <div class="theme-grid">
        {#each STAFF_THEMES as theme}
          {@const prefix = STAFF_THEME_TOKEN_PREFIX[theme]}
          <button
            class="theme-card"
            class:on={settings.staff_theme === theme}
            class:saving={pending === theme}
            disabled={!!pending}
            onclick={() => chooseTheme(theme)}
          >
            <span
              class="swatch"
              style={`background:var(${prefix}-surface); color:var(${prefix}-ink); border-color:var(${prefix}-line)`}
            >
              <span class="swatch-line" style={`background:var(${prefix}-line)`}></span>
              Aa
            </span>
            <span class="label">{STAFF_THEME_LABELS[theme]}</span>
          </button>
        {/each}
      </div>
      {#if error}
        <p class="error">{error}</p>
      {/if}
    </section>

    <section class="week-start">
      <h2>A week starts on</h2>
      <p class="hint">
        Which seven days a practice goal is counted over. Changing this decides the week a
        <em>new</em> goal is for; a goal already set keeps the dates it was set for.
      </p>
      <div class="row">
        {#each WEEK_STARTS as day}
          <button
            class="week-option"
            class:on={settings.week_starts_on === day}
            data-week-start={day}
            disabled={weekPending}
            onclick={() => chooseWeekStart(day)}
          >
            {WEEK_START_LABELS[day]}
          </button>
        {/each}
      </div>
      <p class="hint goals-link">
        <a href="#/practice">Practice &amp; goals →</a>
      </p>
    </section>

    <Instruments />

    <DataPortability />
  </main>
</div>

<style>
  .settings {
    height: var(--screen-height, 100vh);
    display: flex;
    flex-direction: column;
  }

  header {
    display: flex;
    align-items: center;
    gap: 16px;
    padding: 10px 16px;
    border-bottom: 1px solid var(--line);
    background: var(--bg-raised);
  }

  .back {
    color: var(--ink-dim);
    white-space: nowrap;
  }

  .back:hover {
    color: var(--brass-bright);
  }

  header h1 {
    font-size: 18px;
  }

  main {
    flex: 1;
    overflow-y: auto;
    padding: 28px;
    display: flex;
    flex-direction: column;
    gap: 36px;
  }

  /* Instruments are a child component, so the reading measure has to reach
     past this file's scoping to apply to its section as well as this one. */
  main > section,
  main > :global(section) {
    max-width: 640px;
  }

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

  .theme-grid {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 14px;
  }

  .theme-card {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 10px;
    padding: 14px 10px;
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: 10px;
  }

  .theme-card.on {
    border-color: var(--brass);
    box-shadow: 0 0 0 1px var(--brass);
  }

  .theme-card.saving {
    opacity: 0.6;
  }

  .row {
    display: flex;
    gap: 8px;
    align-items: center;
  }

  .week-option.on {
    border-color: var(--brass);
    color: var(--brass-bright);
  }

  .goals-link {
    margin: 14px 0 0;
  }

  .theme-card:disabled {
    cursor: default;
  }

  .error {
    color: var(--danger);
    font-size: 13px;
    margin: 14px 0 0;
  }

  .swatch {
    width: 100%;
    aspect-ratio: 4 / 3;
    display: flex;
    align-items: center;
    justify-content: center;
    position: relative;
    border: 1px solid;
    border-radius: 6px;
    font-family: var(--font-display);
    font-size: 22px;
  }

  .swatch-line {
    position: absolute;
    left: 12%;
    right: 12%;
    top: 30%;
    height: 1px;
  }

  .label {
    font-size: 13px;
    color: var(--ink);
  }

  .look-grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 14px;
  }

  .look-card {
    display: flex;
    flex-direction: column;
    gap: 10px;
    padding: 10px;
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: 10px;
    text-align: left;
  }

  .look-card.on {
    border-color: var(--brass);
    box-shadow: 0 0 0 1px var(--brass);
  }

  .look-card:disabled {
    cursor: default;
  }

  /* A small picture of the look: its rail, its page, a title, two lines of
     text and its accent. */
  .look-swatch {
    display: flex;
    aspect-ratio: 16 / 9;
    overflow: hidden;
    border-radius: 6px;
    border: 1px solid var(--line);
    background: var(--bg);
  }

  .look-rail {
    width: 14%;
    background: var(--bg);
    border-right: 1px solid var(--line-soft);
  }

  .look-page {
    flex: 1;
    display: flex;
    flex-direction: column;
    gap: 7%;
    padding: 9% 10%;
    background: var(--bg-raised);
  }

  .look-title {
    font-family: var(--font-display);
    font-size: 20px;
    line-height: 1;
    color: var(--ink);
  }

  .look-line {
    height: 5px;
    width: 80%;
    border-radius: 3px;
    background: var(--ink-muted);
    opacity: 0.6;
  }

  .look-line.short {
    width: 55%;
  }

  .look-action {
    margin-top: auto;
    width: 40%;
    height: 14px;
    border-radius: 5px;
    background: var(--accent);
  }

  .look-name {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: 8px;
    padding: 0 4px 2px;
  }

  .look-note {
    font-size: 12px;
    color: var(--ink-dim);
  }

  /* A finger's worth on a phone, for this page's own small controls only;
     the shared ones keep their size. */
  @media (max-width: 599px) {
    .back {
      display: inline-flex;
      align-items: center;
      min-height: 44px;
    }

    .week-option,
    .look-card,
    .theme-card {
      min-height: 44px;
      min-width: 44px;
    }
  }
</style>
