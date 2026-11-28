<script>
  // Hear a note, name it (#61). The question is built from the note playPitch
  // says it sounded, so no sound means no question.
  import { onDestroy } from "svelte";

  import { api, newClientKey } from "./api.js";
  import TrainerHeader from "./trainer/TrainerHeader.svelte";
  import Button from "./ui/Button.svelte";
  import {
    DEFAULT_RANGE,
    DRILL_SECONDS,
    DRILL_VOICE,
    buildChoices,
    instrumentRange,
    loggedStatement,
    pickTarget,
    progressStatement,
    rangeIsAskable,
    rangeSourceStatement,
    rangeStatement,
    referenceStatement,
    roundStatement,
    sessionNote,
  } from "./ear-training.js";
  import { getInstruments, loadInstruments } from "./instruments.svelte.js";
  import { DEFAULT_REFERENCE_HZ, spellMidi } from "./pitch.js";
  import { localDay } from "./practice.js";
  import { getAudition, playPitch, prepareAudition } from "./audition.svelte.js";
  import SoundStatus from "./SoundStatus.svelte";

  const instruments = getInstruments();
  // On entering the page; every control that sounds a note waits for it.
  const audition = getAudition();
  prepareAudition();

  $effect(() => {
    loadInstruments();
  });

  // Which range the drill draws from: "" is the plain default, otherwise an
  // instrument's id as a string (the value a <select> gives back).
  let source = $state("");
  // Latched when the instruments first land, so adoption never overwrites a
  // range picked by hand. Not $state: nothing renders from it.
  let sourceSettled = false;

  // Adopted only when exactly one instrument is defined: among several, which
  // is in hand would be a guess.
  $effect(() => {
    if (!instruments.loaded || sourceSettled) return;
    sourceSettled = true;
    if (instruments.list.length === 1) source = String(instruments.list[0].id);
  });

  const instrument = $derived(instruments.list.find((i) => String(i.id) === source) ?? null);
  const range = $derived(instrument ? instrumentRange(instrument) : DEFAULT_RANGE);
  const askable = $derived(rangeIsAskable(range));

  let running = $state(false);
  // How many notes have been answered, and how many were named as heard. Reset
  // per drill: they describe the stretch of practice that gets logged.
  let asked = $state(0);
  let named = $state(0);
  // { sounded, choices, chosen }. `sounded` is what came back from the
  // synthesiser; `choices` are built around it.
  let round = $state(null);
  let waiting = $state(false);
  let soundError = $state("");
  // Published as data-sounded-* so tests see the audio path ran; replays count
  // here, never in `asked`.
  let sounded = $state(0);
  let lastSounded = $state(null);
  let startedAt = 0;
  let previousTarget = null;

  let logged = $state(null);
  let logError = $state("");
  let logging = $state(false);
  // A drill whose log failed, kept as the whole request (key included) so a
  // retry can't log it twice.
  let unlogged = $state(null);

  function elapsed() {
    // The shortest session the server stores.
    return Math.max(1, Math.round((Date.now() - startedAt) / 1000));
  }

  function drillNote() {
    return sessionNote({
      asked,
      named,
      range,
      instrumentName: instrument?.name ?? "",
    });
  }

  async function sound(midi) {
    soundError = "";
    try {
      // The drill's own voice and length (see DRILL_VOICE), at the
      // instrument's concert A; the plain range is at A440.
      const heard = await playPitch(midi, {
        voice: DRILL_VOICE,
        seconds: DRILL_SECONDS,
        referenceHz: instrument?.reference_pitch ?? DEFAULT_REFERENCE_HZ,
      });
      if (heard == null) {
        // Null means no note reached the synthesiser; the cause isn't known,
        // so none is named.
        soundError = "No note was sounded, so there is nothing to name yet.";
        return null;
      }
      lastSounded = heard;
      sounded += 1;
      return heard;
    } catch (e) {
      // `||`: an Error can have an empty message.
      soundError = e?.message || "The synthesiser could not be loaded.";
      return null;
    }
  }

  async function nextNote() {
    if (!askable) return;
    round = null;
    waiting = true;
    try {
      const heard = await sound(pickTarget(range, previousTarget));
      if (heard == null) return;
      previousTarget = heard;
      // Built around the note that sounded, not the one asked for.
      round = { sounded: heard, choices: buildChoices(heard, range), chosen: null };
    } finally {
      waiting = false;
    }
  }

  // Available after answering too. Counted as a sounding only.
  async function hearAgain() {
    if (round?.sounded == null) return;
    await sound(round.sounded);
  }

  function choose(midi) {
    if (!round || round.chosen != null) return;
    const asHeard = midi === round.sounded;
    round = { ...round, chosen: midi };
    asked += 1;
    if (asHeard) named += 1;
  }

  function start() {
    if (!askable) return;
    running = true;
    startedAt = Date.now();
    asked = 0;
    named = 0;
    sounded = 0;
    lastSounded = null;
    previousTarget = null;
    logged = null;
    logError = "";
    unlogged = null;
    nextNote();
  }

  async function stopAndLog() {
    if (!running) return;
    const seconds = elapsed();
    const heard = sounded;
    running = false;
    round = null;
    waiting = false;
    // Nothing sounded: a mis-click, not practice, so nothing is logged.
    if (!heard) return;
    await send(seconds);
  }

  function send(seconds) {
    return post({
      activity: "ear_training",
      seconds,
      local_date: localDay(),
      note: drillNote(),
      client_key: newClientKey(),
    });
  }

  async function post(body) {
    logging = true;
    logError = "";
    try {
      const session = await api.logSession(body);
      // What the SERVER stored, not what was sent.
      logged = { seconds: session?.seconds ?? body.seconds, id: session?.id ?? null };
      unlogged = null;
    } catch (e) {
      logError = e?.message || "That practice could not be logged.";
      unlogged = body;
    } finally {
      logging = false;
    }
  }

  function retryLog() {
    if (unlogged == null) return;
    post(unlogged);
  }

  // Leaving mid-drill (a route change unmounts this) logs what was done. Fire
  // and forget: nothing is left to show a failure.
  onDestroy(() => {
    if (!running || sounded < 1) return;
    api
      .logSession({
        activity: "ear_training",
        seconds: elapsed(),
        local_date: localDay(),
        note: drillNote(),
      })
      .catch(() => {});
  });
</script>

<div class="page">
  <TrainerHeader title="Hear a note, name it" />

  <main>
    <section
      class="drill"
      data-running={running ? "1" : "0"}
      data-asked={asked}
      data-named={named}
      data-sounded-count={sounded}
      data-sounded-midi={lastSounded ?? ""}
      data-range={`${range?.low ?? ""}-${range?.high ?? ""}`}
    >
      <p class="hint">
        A note sounds; name it from four. The three you did not hear are chosen to be worth
        confusing — a semitone away, the same name an octave out, and one a step or two off —
        because four notes far apart teaches nothing.
      </p>

      <!-- ------------------------------------------------------ the range -->
      <div class="row range-row">
        <label>
          <span>Notes from</span>
          <select class="range-source" bind:value={source} disabled={running}>
            <option value="">C2 to C6</option>
            {#each instruments.list as owned (owned.id)}
              <option value={String(owned.id)}>{owned.name}</option>
            {/each}
          </select>
        </label>
        <span class="quiet range-label">{rangeStatement(range, instrument?.name ?? "")}</span>
      </div>

      {#if instruments.error}
        <p class="notice instruments-error">
          {instruments.error} The drill below uses its plain range instead.
        </p>
      {/if}

      {#if rangeSourceStatement(range)}
        <p class="quiet range-source-note">{rangeSourceStatement(range)}</p>
      {/if}

      {#if referenceStatement(instrument)}
        <p class="quiet reference-note">{referenceStatement(instrument)}</p>
      {/if}

      {#if !askable}
        <p class="statement narrow-range">
          This definition spans {range && range.low === range.high ? "one note" : "too few notes"}, so
          there are not four to choose between. Pick another range above.
        </p>
      {/if}

      <!-- ------------------------------------------------------- the drill -->
      {#if soundError}
        <p class="notice sound-error">
          {soundError}
          <Button size="sm" class="retry-sound" onclick={nextNote} disabled={!audition.ready}>Try again</Button>
        </p>
      {/if}

      {#if running}
        <p class="statement progress">{progressStatement({ asked, named })}</p>

        <!-- Above the choices, its space reserved so answering doesn't move the
             buttons. -->
        <!-- The live region is the slot, not the statement: a region that
             arrives populated announces nothing. -->
        <div class="statement-slot" role="status" aria-live="polite">
          {#if round?.chosen != null}
            <p class="statement round-statement">{roundStatement(round)}</p>
          {/if}
        </div>

        <ul class="choices">
          {#each round?.choices ?? [] as choice (choice)}
            <li>
              <button
                class="choice"
                class:correct={round.chosen != null && choice === round.sounded}
                class:picked={round.chosen === choice && choice !== round.sounded}
                data-midi={choice}
                disabled={round.chosen != null}
                onclick={() => choose(choice)}
              >
                <!-- Empty rather than absent, so the mark can't resize the button. -->
                <span class="tick" aria-hidden="true"
                  >{round.chosen != null && choice === round.sounded ? "✓" : ""}</span
                >
                <span class="choice-pitch">{spellMidi(choice)}</span>
              </button>
            </li>
          {/each}
        </ul>

        <div class="row controls">
          <!-- First, so it doesn't move when Next appears. -->
          <Button icon="volume" class="hear-again" onclick={hearAgain} disabled={round?.sounded == null || !audition.ready}>
            Hear it again
          </Button>
          {#if round?.chosen != null}
            <Button variant="primary" iconEnd="arrow-right" class="next-note" onclick={nextNote} disabled={!audition.ready}>Next note</Button>
          {/if}
          <Button variant="ghost" class="stop-drill" onclick={stopAndLog} disabled={logging}>
            {logging ? "Logging…" : "Stop and log this practice"}
          </Button>
        </div>

        {#if waiting}
          <p class="quiet waiting">Sounding a note…</p>
        {/if}
      {:else}
        {#if askable}
          <div class="row controls">
            <Button variant="primary" size="lg" icon="play" class="start-drill" onclick={start} disabled={!audition.ready}>Start</Button>
            <SoundStatus />
          </div>
        {/if}

        {#if logged}
          <p class="statement logged">
            {loggedStatement(logged.seconds)}
            {progressStatement({ asked, named })}
            <a href="#/practice">Practice &amp; goals →</a>
          </p>
        {/if}

        {#if logError}
          <p class="notice log-error">
            {logError}
            <Button size="sm" class="retry-log" onclick={retryLog} disabled={logging}>
              {logging ? "Trying…" : "Try again"}
            </Button>
          </p>
        {/if}
      {/if}
    </section>

    <p class="quiet footnote">
      The time you spend here is logged as ear training, in the same history as everything
      else, so it counts towards a weekly goal like any other practice. Hearing a note again
      is not counted at all.
    </p>
  </main>
</div>

<style>
  .page {
    min-height: var(--screen-height, 100vh);
    display: flex;
    flex-direction: column;
  }

  main {
    flex: 1;
    width: 100%;
    max-width: 760px;
    margin: 0 auto;
    display: flex;
    flex-direction: column;
    gap: var(--space-5);
    padding: var(--space-5) var(--space-4) var(--space-9);
  }

  .drill {
    display: flex;
    flex-direction: column;
    gap: var(--space-4);
    padding: var(--space-5);
    background: var(--surface);
    border: 1px solid var(--line-soft);
    border-radius: var(--radius-lg);
  }

  .hint,
  .quiet {
    margin: 0;
    color: var(--ink-dim);
    font-size: var(--text-sm);
    line-height: var(--leading-body);
  }

  .hint {
    font-size: var(--text-md);
  }

  .row {
    display: flex;
    align-items: center;
    gap: var(--space-3);
    flex-wrap: wrap;
  }

  .row label {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    font-size: var(--text-md);
  }

  select {
    min-height: var(--target-sm);
    padding: 0 var(--space-3);
    border-radius: var(--radius-sm);
    border: 1px solid var(--control-line);
    background: var(--bg-raised);
    color: var(--ink);
    font: inherit;
    font-size: var(--text-md);
  }

  select:disabled {
    opacity: 0.55;
  }

  /* One style for every statement: nothing is coloured by outcome. */
  .statement {
    margin: 0;
    font-size: var(--text-lg);
    color: var(--ink);
    line-height: var(--leading-body);
  }

  .choices {
    list-style: none;
    margin: 0;
    padding: 0;
    display: grid;
    gap: var(--space-2);
  }

  /* One geometry for every state, so marking an answer can't resize a button. */
  .choice {
    width: 100%;
    min-height: var(--target-lg);
    display: flex;
    align-items: center;
    justify-content: center;
    gap: var(--space-2);
    padding: var(--space-3) var(--space-2);
    background: var(--bg-raised);
    color: var(--ink);
    border: 1px solid var(--control-line);
    border-radius: var(--radius-md);
    font: var(--weight-semibold) var(--text-xl) / 1.1 var(--font-ui);
    font-variant-numeric: var(--figures-readout);
    cursor: pointer;
  }

  .choice:hover:enabled {
    border-color: var(--accent);
  }

  .choice:focus-visible {
    outline: 2px solid var(--focus-ring);
    outline-offset: 2px;
  }

  /* Not dimmed: once one is picked, the answer is being read. */
  .choice:disabled {
    opacity: 1;
    cursor: default;
  }

  .choice.correct {
    border-color: var(--accent);
    background: var(--accent-wash);
    color: var(--accent-strong);
  }

  /* A wrong pick, in ordinary ink, never the fault colour. */
  .choice.picked {
    border-color: var(--ink-dim);
  }

  /* Not an error style: a synthesiser loading, a log to send again. */
  .notice {
    margin: 0;
    display: flex;
    align-items: center;
    gap: var(--space-3);
    flex-wrap: wrap;
    font-size: var(--text-md);
    color: var(--ink);
    background: var(--bg-raised);
    border: 1px solid var(--line-soft);
    border-radius: var(--radius-md);
    padding: var(--space-3) var(--space-4);
  }

  .logged a {
    color: var(--accent-strong);
    font-weight: var(--weight-semibold);
  }

  .footnote {
    max-width: 60ch;
    margin: 0 auto;
    text-align: center;
  }

  .range-row label {
    font-size: var(--text-md);
  }

  /* Two lines held open so the choices don't move when a statement appears. */
  .statement-slot {
    min-height: 52px;
    display: flex;
    align-items: center;
  }

  .choices {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .choice {
    min-height: var(--target-xl);
    font-size: var(--text-2xl);
  }

  .tick {
    display: inline-block;
    width: 1em;
    text-align: center;
    color: var(--accent-strong);
    font-size: var(--text-lg);
  }
</style>
