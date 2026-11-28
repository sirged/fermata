<script>
  // One piece's practice record (#57); the server counts every number (#32).
  // Nothing styled as an error: no --danger here, which a test checks.
  import { api } from "./api.js";
  import Card from "./ui/Card.svelte";
  import { scoreHref } from "./folio.js";
  import {
    allTimeStatement,
    dayBars,
    formatDuration,
    goalStatements,
    lastPractisedStatement,
    localDay,
    modeLabel,
    periodLabel,
    presetLabel,
    ratingStatement,
    rangeLabel,
    shortDate,
    splitBars,
    targetStatement,
    tempoChart,
    tempoLabel,
    tempoStatement,
    uncountableStatement,
    windowStatement,
  } from "./practice.js";

  let { id } = $props();

  const HISTORY_DAYS = 90;

  // The browser's date, not the server's, read once per load (see Practice.svelte).
  const today = localDay();

  let data = $state(null);
  let loading = $state(true);
  let error = $state("");
  // Drill scopes (#236), so a session's preset_id shows as its saved name (#276).
  let presets = $state([]);

  async function refresh() {
    error = "";
    try {
      data = await api.scoreProgress(id, HISTORY_DAYS, today);
      // Not awaited: presets only name scopes, so a slow or failed read mustn't hold up or blank the history.
      api.trainerPresets()
        .then((nextPresets) => {
          presets = nextPresets;
        })
        .catch(() => {
          presets = [];
        });
    } catch (e) {
      error = e?.message ?? "Could not load this score's practice history.";
    } finally {
      loading = false;
    }
  }

  $effect(() => {
    refresh();
  });

  // Bars scale within this window only, as elsewhere in the app.
  let presetsById = $derived(Object.fromEntries(presets.map((p) => [p.id, p.name])));
  let windowBars = $derived(dayBars(data?.window?.days ?? []));
  let chart = $derived(tempoChart(data?.tempo));
  // Joins the points in session order; not a fit, so it claims no direction.
  let tempoPath = $derived(chart.points.map((p) => `${p.x},${p.y}`).join(" "));
  let modeBars = $derived(splitBars(data?.modes ?? []));
  let ratingBars = $derived(splitBars(data?.ratings?.counts ?? [], (r) => r.sessions));
</script>

<!-- The folio's Practice tab, under the folio's header (Viewer.svelte). A
     trashed piece is still counted but has no score link. -->
<div class="score-progress">
  <main>
    {#if error}
      <p class="notice" role="status">{error}</p>
    {/if}

    {#if loading}
      <p class="quiet">Loading…</p>
    {:else if !data}
      <p class="quiet">
        This score's practice history could not be loaded, so nothing below is shown rather
        than shown wrongly. Reload to try again.
      </p>
    {:else if !data.practised}
      <!-- Never played: the server says so (`practised`) rather than leaving a page of noughts to imply it. -->
      <Card as="section" class="nothing-yet">
        {#if data.deleted}
          <span class="deleted-mark" title="This score is in the trash. The practice still counts.">deleted</span>
        {/if}
        <p class="statement-text">
          No practice logged against this score yet. Open it and start the practice timer, and
          this page fills in as you go — the time, the days, the tempo you played it at, and
          whatever you wrote down.
        </p>
        {#if !data.deleted}
          <p class="actions"><a class="open-score" href={scoreHref(data.score_id)}>Open {data.title}</a></p>
        {/if}
      </Card>
    {:else}
      <Card as="section" class="all-time">
        <div class="overline">
          <span>All told</span>
          {#if data.deleted}
            <span class="deleted-mark" title="This score is in the trash. The practice still counts.">deleted</span>
          {/if}
        </div>
        <p class="headline" data-seconds={data.all_time.seconds}>
          {allTimeStatement(data.all_time)}
        </p>
        <p class="quiet last-practised">{lastPractisedStatement(data.all_time)}</p>
        <p class="actions">
          {#if data.deleted}
            <span class="quiet deleted-note">
              This score is in the trash, so there is nothing to open. Every hour above was
              still spent and is still counted.
            </span>
          {:else}
            <a class="open-score" href={scoreHref(data.score_id)}>Open {data.title}</a>
            <a class="all-practice" href="#/practice">All your practice</a>
          {/if}
        </p>
      </Card>

      <Card as="section" class="window">
        <div class="section-head">
          <h2>The last {HISTORY_DAYS} days</h2>
          <span class="quiet">{periodLabel(data.start, data.end)}</span>
        </div>
        <p class="statement-text window-total">{windowStatement(data.window, HISTORY_DAYS)}</p>
        <!-- One bar per day sent, empty days included. -->
        <div class="history-strip" aria-label={`practice on this score over ${HISTORY_DAYS} days`}>
          {#each windowBars as bar (bar.date)}
            <div
              class="history-day"
              class:has-practice={bar.seconds > 0}
              data-day={bar.date}
              data-seconds={bar.seconds}
              style={`--fill:${Math.round(bar.fill * 100)}%`}
            ></div>
          {/each}
        </div>
        <div class="strip-ends quiet">
          <span>{shortDate(data.start)}</span>
          <span>{shortDate(data.end)}</span>
        </div>
      </Card>

      <Card as="section" class="tempo">
        <div class="section-head">
          <h2>Tempo, session by session</h2>
        </div>
        <p class="statement-text tempo-total">{tempoStatement(data.tempo)}</p>
        {#if targetStatement(data.tempo)}
          <p class="statement-text tempo-target">{targetStatement(data.tempo)}</p>
        {/if}

        {#if data.tempo.count}
          <!-- Every value printed beside its dot; nothing only on hover. -->
          <svg
            class="tempo-chart"
            viewBox={`0 0 ${chart.width} ${chart.height}`}
            role="img"
            aria-label={tempoStatement(data.tempo)}
          >
            {#if chart.target}
              <line
                class="target-line"
                x1={chart.pad}
                x2={chart.width - chart.pad}
                y1={chart.target.y}
                y2={chart.target.y}
              />
              <!-- Left and below the line: the newest points sit on the target at the right
                   with their values above, so a label there would cover them. -->
              <text class="target-label" x={chart.pad} y={chart.target.y + 15}>
                target {chart.target.bpm}
              </text>
            {/if}
            {#if chart.points.length > 1}
              <polyline class="tempo-line" points={tempoPath} />
            {/if}
            {#each chart.points as point (point.session_id)}
              <circle
                class="tempo-point"
                class:reached={point.reached_target === true}
                cx={point.x}
                cy={point.y}
                r="7"
                data-bpm={point.tempo_bpm}
                data-day={point.date}
              />
              {#if point.label}
                <!-- Thinned when packed too tight; the list below has every point, and the newest is always labelled. -->
                <text class="tempo-value" x={point.x} y={point.y - 14}>{point.tempo_bpm}</text>
              {/if}
            {/each}
          </svg>
          <ul class="tempo-days quiet">
            {#each data.tempo.points as point (point.session_id)}
              <li data-tempo-day={point.date}>
                {shortDate(point.date)} · {point.tempo_bpm} bpm
              </li>
            {/each}
          </ul>
        {/if}
      </Card>

      <div class="pair">
        <Card as="section" class="modes">
          <div class="section-head">
            <h2>Section work and run-throughs</h2>
          </div>
          {#if modeBars.length}
            <ul class="split">
              {#each modeBars as row (row.mode ?? "unstated")}
                <li data-mode={row.mode ?? "unstated"}>
                  <span class="split-label">{modeLabel(row.mode)}</span>
                  <span class="split-track">
                    <span class="split-bar" style={`width:${Math.round(row.fill * 100)}%`}></span>
                  </span>
                  <span class="split-value">{formatDuration(row.seconds)}</span>
                </li>
              {/each}
            </ul>
          {:else}
            <p class="quiet">No practice on this score in this window to split up.</p>
          {/if}
        </Card>

        <Card as="section" class="ratings">
          <div class="section-head">
            <h2>How it went</h2>
            <span class="quiet">your own sense of it, session by session</span>
          </div>
          <p class="statement-text rating-total">{ratingStatement(data.ratings)}</p>
          {#if data.ratings.rated}
            <ul class="split ratings-split">
              {#each ratingBars as row (row.rating)}
                <li data-rating={row.rating}>
                  <span class="split-label">{row.rating}</span>
                  <span class="split-track">
                    <span class="split-bar" style={`width:${Math.round(row.fill * 100)}%`}></span>
                  </span>
                  <span class="split-value">{row.sessions}</span>
                </li>
              {/each}
            </ul>
          {/if}
        </Card>
      </div>

      {#if data.goals.length}
        <Card as="section" class="goals">
          <div class="section-head">
            <h2>Goals about this score</h2>
          </div>
          <ul class="goal-list">
            {#each data.goals as goal (goal.id)}
              <li class="goal" data-goal-week={goal.period_start}>
                <div class="goal-head">
                  <span class="goal-label">{periodLabel(goal.period_start, goal.period_end)}</span>
                  {#if goal.intent}<span class="quiet goal-intent">{goal.intent}</span>{/if}
                </div>
                {#if uncountableStatement(goal)}
                  <p class="statement-text uncountable">{uncountableStatement(goal)}</p>
                {:else}
                  <ul class="statements">
                    {#each goalStatements(goal) as statement (statement.key)}
                      <li class="statement" class:reached={statement.met}>
                        <span class="tick" aria-hidden="true">{statement.met ? "✓" : ""}</span>
                        <span class="statement-text">{statement.text}</span>
                      </li>
                    {/each}
                  </ul>
                {/if}
                {#if goal.reflection}
                  <p class="quiet goal-reflection">{goal.reflection}</p>
                {/if}
              </li>
            {/each}
          </ul>
        </Card>
      {/if}

      <Card as="section" class="sessions">
        <div class="section-head">
          <h2>Session by session</h2>
          {#if data.sessions_truncated}
            <span class="quiet truncated">
              the most recent {data.sessions.length} of {data.session_total}
            </span>
          {/if}
        </div>
        {#if data.sessions.length}
          <ul class="session-list">
            {#each data.sessions as session (session.id)}
              <li class="session" data-session={session.id}>
                <span class="session-day">
                  <span class="day-date">{session.local_date}</span>
                  <!-- "assumed": the day was worked out from the UTC timestamp, not recorded. -->
                  {#if session.local_date_source && session.local_date_source !== "recorded"}
                    <span class="day-inferred">assumed</span>
                  {/if}
                </span>
                <span class="session-length">{formatDuration(session.seconds)}</span>
                <span class="quiet session-extra">
                  {[
                    modeLabel(session.mode),
                    rangeLabel(session),
                    tempoLabel(session),
                    presetLabel(session, presetsById),
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </span>
                {#if session.note}
                  <p class="session-note">{session.note}</p>
                {/if}
              </li>
            {/each}
          </ul>
          {#if data.sessions.some((s) => s.local_date_source && s.local_date_source !== "recorded")}
            <p class="quiet day-note">
              A day marked <span class="day-inferred">assumed</span> was taken from the session's
              own timestamp rather than recorded when the practice happened.
            </p>
          {/if}
        {:else}
          <p class="quiet">
            Nothing logged against this score in the last {HISTORY_DAYS} days.
          </p>
        {/if}
      </Card>
    {/if}
  </main>
</div>

<style>
  .score-progress {
    flex: 1;
    min-height: 0;
    display: flex;
    flex-direction: column;
  }

  main {
    flex: 1;
    overflow-y: auto;
    display: flex;
    flex-direction: column;
    gap: var(--space-4);
    width: 100%;
    max-width: 880px;
    margin: 0 auto;
    padding: var(--space-6) var(--space-5) var(--space-9);
  }

  .score-progress :global(.ui-card) {
    min-width: 0;
  }

  .pair {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
    gap: var(--space-4);
  }

  .overline {
    display: flex;
    align-items: center;
    gap: var(--space-3);
    margin-bottom: var(--space-2);
    color: var(--ink-muted);
    font: var(--weight-bold) var(--text-xs) / 1 var(--font-ui);
    letter-spacing: var(--tracking-overline);
    text-transform: uppercase;
  }

  .section-head {
    display: flex;
    flex-wrap: wrap;
    align-items: baseline;
    column-gap: var(--space-3);
    row-gap: 2px;
    margin-bottom: var(--space-3);
  }

  h2 {
    font-size: var(--text-lg);
    font-weight: var(--weight-semibold);
  }

  .quiet {
    color: var(--ink-dim);
    font-size: var(--text-sm);
  }

  /* Not var(--danger): nothing on this page is an error. */
  .notice {
    margin: 0;
    padding: var(--space-3) var(--space-4);
    background: var(--surface);
    border: 1px solid var(--line);
    border-left: 3px solid var(--accent);
    border-radius: var(--radius-sm);
    font-size: var(--text-sm);
  }

  .deleted-mark {
    display: inline-block;
    font: var(--weight-semibold) 11px / 1 var(--font-ui);
    letter-spacing: 0.04em;
    text-transform: none;
    color: var(--caution);
    border: 1px solid var(--caution-line);
    border-radius: var(--radius-pill);
    padding: 3px 8px;
  }

  .headline {
    margin: 0 0 6px;
    font-family: var(--font-display);
    font-size: var(--text-3xl);
    font-weight: var(--weight-semibold);
    line-height: var(--leading-tight);
    font-variant-numeric: var(--figures-readout);
  }

  .last-practised {
    margin: 0 0 var(--space-4);
  }

  .actions {
    display: flex;
    gap: var(--space-5);
    align-items: baseline;
    flex-wrap: wrap;
    margin: 0;
    font-size: var(--text-md);
    font-weight: var(--weight-semibold);
  }

  .actions a {
    color: var(--accent-strong);
  }

  .actions a:hover {
    text-decoration: underline;
  }

  .statement-text {
    font-variant-numeric: var(--figures-readout);
    font-size: var(--text-md);
    margin: 0 0 var(--space-3);
  }

  .statements {
    list-style: none;
    padding: 0;
    margin: 6px 0 0;
    display: flex;
    flex-direction: column;
    gap: 5px;
  }

  /* Reached or not, the same style; the tick is the only difference. */
  .statement {
    display: flex;
    align-items: baseline;
    gap: var(--space-2);
    font-size: var(--text-sm);
  }

  .statement .tick {
    width: 1em;
    color: var(--accent-strong);
  }

  /* Deliberately the same as unreached, not a green. */
  .statement.reached .statement-text {
    color: var(--ink);
  }

  /* One column per day, so a quiet fortnight shows as a gap. */
  .history-strip {
    display: flex;
    align-items: flex-end;
    gap: 1px;
    height: 84px;
    padding: var(--space-1);
    background: var(--bg-raised);
    border: 1px solid var(--line-soft);
    border-radius: var(--radius-sm);
  }

  .history-day {
    flex: 1;
    min-width: 2px;
    height: var(--fill);
    background: var(--ink-muted);
    border-radius: 1px 1px 0 0;
  }

  /* Today in the accent. */
  .history-day.has-practice:last-child {
    background: var(--accent);
  }

  /* An empty day keeps its column as a floor. */
  .history-day:not(.has-practice) {
    height: 2px;
    background: var(--line);
  }

  .strip-ends {
    display: flex;
    justify-content: space-between;
    margin-top: var(--space-1);
  }

  .tempo-chart {
    display: block;
    width: 100%;
    height: auto;
    background: var(--bg-raised);
    border: 1px solid var(--line-soft);
    border-radius: var(--radius-sm);
    margin: var(--space-2) 0 var(--space-3);
  }

  .tempo-line {
    fill: none;
    stroke: var(--ink-muted);
    stroke-width: 2;
    stroke-linejoin: round;
  }

  .tempo-point {
    fill: var(--ink-dim);
  }

  /* Additive: a reached session is marked; one that wasn't is drawn as usual. */
  .tempo-point.reached {
    fill: var(--accent);
    stroke: var(--accent);
    stroke-width: 4;
  }

  .tempo-value {
    fill: var(--ink);
    font-size: 15px;
    font-weight: var(--weight-semibold);
    font-variant-numeric: var(--figures-readout);
    text-anchor: middle;
  }

  .target-line {
    stroke: var(--ink-muted);
    stroke-width: 1.5;
    stroke-dasharray: 5 5;
  }

  .target-label {
    fill: var(--ink-dim);
    font-size: 12px;
    text-anchor: start;
  }

  .tempo-days {
    list-style: none;
    padding: 0;
    margin: 0;
    display: flex;
    flex-wrap: wrap;
    gap: 4px 14px;
    font-variant-numeric: var(--figures-readout);
  }

  .split {
    list-style: none;
    padding: 0;
    margin: 0;
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    font-size: var(--text-sm);
  }

  .split li {
    display: grid;
    grid-template-columns: minmax(5rem, 8rem) 1fr 4.5rem;
    gap: var(--space-3);
    align-items: center;
  }

  .split-track {
    height: 14px;
    background: var(--bg-raised);
    border: 1px solid var(--line-soft);
    border-radius: var(--radius-xs);
    overflow: hidden;
  }

  .split-bar {
    display: block;
    height: 100%;
    background: var(--ink-muted);
  }

  .split-value {
    text-align: right;
    font-variant-numeric: var(--figures-readout);
    color: var(--ink-dim);
  }

  .ratings-split .split-label {
    font-variant-numeric: var(--figures-readout);
  }

  .goal-list,
  .session-list {
    list-style: none;
    padding: 0;
    margin: 0;
    display: flex;
    flex-direction: column;
  }

  .goal-list {
    gap: var(--space-3);
  }

  .goal {
    background: var(--bg-raised);
    border: 1px solid var(--line-soft);
    border-radius: var(--radius-md);
    padding: var(--space-3) var(--space-4);
  }

  .goal-head {
    display: flex;
    justify-content: space-between;
    gap: var(--space-3);
  }

  .goal-label {
    font-family: var(--font-display);
    font-size: var(--text-md);
  }

  .goal-reflection {
    margin: var(--space-2) 0 0;
  }

  .session-list {
    font-size: var(--text-sm);
  }

  .session {
    display: grid;
    grid-template-columns: 7.5rem 4.5rem 1fr;
    gap: var(--space-3);
    align-items: baseline;
    padding: var(--space-3) 0;
    border-bottom: 1px solid var(--line-soft);
  }

  .session:last-child {
    border-bottom: 0;
  }

  .session-day,
  .session-length {
    color: var(--ink-dim);
    font-variant-numeric: var(--figures-readout);
  }

  .session-length {
    color: var(--ink);
    font-weight: var(--weight-semibold);
  }

  /* Keeps the badge beside the date on a narrow track. */
  .session-day {
    white-space: nowrap;
  }

  .day-inferred {
    font-size: 11px;
    font-variant-numeric: normal;
    color: var(--ink-muted);
  }

  .day-note {
    margin: var(--space-3) 0 0;
    font-size: var(--text-xs);
  }

  .session-note {
    grid-column: 2 / -1;
    margin: 4px 0 0;
    font-family: var(--font-display);
    font-style: italic;
    font-size: var(--text-md);
    line-height: var(--leading-body);
    max-width: 60ch;
  }

  .session-extra {
    font-variant-numeric: var(--figures-readout);
  }

  :global(.nothing-yet) .statement-text {
    color: var(--ink-dim);
    max-width: 56ch;
    line-height: 1.6;
  }

  .uncountable {
    color: var(--ink-dim);
    max-width: 52ch;
  }

  @media (max-width: 599px) {
    main {
      padding: var(--space-4) var(--space-4) var(--space-8);
    }

    .headline {
      font-size: var(--text-2xl);
    }

    .session {
      grid-template-columns: 1fr auto;
    }

    .session-extra {
      grid-column: 1 / -1;
    }

    .session-note {
      grid-column: 1 / -1;
    }
  }
</style>
