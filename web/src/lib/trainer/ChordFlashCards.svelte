<script>
  // Chord flash cards, both directions (#28), patterned on FretToNote.svelte; a
  // built shape is graded on what the taps sound, not one fingering.
  import { onDestroy } from "svelte";

  import { api } from "../api.js";
  import { getInstruments, loadInstruments } from "../instruments.svelte.js";
  import { localDay } from "../practice.js";
  import { DEFAULT_REFERENCE_HZ } from "../pitch.js";
  import { getAudition, playChord, prepareAudition } from "../audition.svelte.js";
  import SoundStatus from "../SoundStatus.svelte";
  import { ROOTS, chordName } from "./chord-theory.js";
  import {
    NAME_TO_SHAPE,
    SHAPE_TO_NAME,
    answerStatement,
    attemptPayload,
    checkNameAnswer,
    checkShapeAnswer,
    chordChoices,
    familyLabel,
    loggedStatement,
    pickQuestion,
    poolIsAskable,
    progressStatement,
    sessionNote,
    tuningRulesOut,
    tuningStatement,
    FAMILY_LIST,
  } from "./chords.js";
  import {
    KEY_QUALITY_LIST,
    fitFretRange,
    fitStringSelection,
    fittedRangeStatement,
    fittedStringsStatement,
  } from "./constraints.js";
  import { drillSession } from "./drill-session.js";
  import Button from "../ui/Button.svelte";
  import Chip from "../ui/Chip.svelte";
  import Segmented from "../ui/Segmented.svelte";
  import Neck from "./Neck.svelte";
  import TrainerHeader from "./TrainerHeader.svelte";
  import ScopePresets from "./ScopePresets.svelte";
  import {
    DEFAULT_FRET_COUNT,
    fretCountFromInstrument,
    frettedInstruments,
    noteAt,
    stringsFromInstrument,
  } from "./neck.js";

  const instruments = getInstruments();
  // On entering the page, not on the first click, and Hear it waits for it -
  // see audition.svelte.js.
  const audition = getAudition();
  prepareAudition();

  $effect(() => {
    loadInstruments();
  });

  // The instrument, as in FretToNote.svelte: fretted only, adopted only when alone.
  const offered = $derived(frettedInstruments(instruments.list));
  const unfrettedLeftOut = $derived(instruments.list.length > offered.length);
  let source = $state("");
  let sourceSettled = false;
  $effect(() => {
    if (!instruments.loaded || sourceSettled) return;
    sourceSettled = true;
    if (offered.length === 1) source = String(offered[0].id);
  });

  const instrument = $derived(offered.find((i) => String(i.id) === source) ?? null);
  const strings = $derived(stringsFromInstrument(instrument));
  const fretCount = $derived(fretCountFromInstrument(instrument));

  let direction = $state(SHAPE_TO_NAME);
  let family = $state(FAMILY_LIST[0]);

  // Strings and frets, as in FretToNote.svelte (#26).
  let customizedStrings = false;
  let selectedStrings = $state([]);
  $effect(() => {
    if (customizedStrings) return;
    selectedStrings = strings.map((s) => s.number);
  });

  let customizedFretRange = false;
  let startFret = $state(0);
  let endFret = $state(DEFAULT_FRET_COUNT);
  $effect(() => {
    if (customizedFretRange) return;
    startFret = 0;
    endFret = fretCount;
  });

  // The saved scope in force, or null (#236). Any hand-turned control clears it.
  let selectedPresetId = $state(null);

  function handTurned() {
    selectedPresetId = null;
    fretNotice = "";
    stringNotice = "";
  }

  // A range past this neck's frets is pulled onto it (fitFretRange), which
  // drops a saved scope.
  let fretNotice = $state("");
  $effect(() => {
    const fitted = fitFretRange({ startFret, endFret }, fretCount);
    if (fitted.startFret === startFret && fitted.endFret === endFret) return;
    const presetDropped = selectedPresetId != null;
    const from = { startFret, endFret };
    startFret = fitted.startFret;
    endFret = fitted.endFret;
    selectedPresetId = null;
    fretNotice = fittedRangeStatement(fretCount, from, fitted, presetDropped);
  });

  // The same for the strings, as in FretToNote.svelte.
  let stringNotice = $state("");
  $effect(() => {
    const fitted = fitStringSelection(selectedStrings, strings);
    if (!fitted.missing.length || !customizedStrings) return;
    const presetDropped = selectedPresetId != null;
    selectedStrings = fitted.stringNumbers;
    selectedPresetId = null;
    stringNotice = fittedStringsStatement(strings.length, fitted, presetDropped);
  });

  /** Adopt a saved scope, marking each part customized so the effects above
   * don't overwrite it. The chord family is left alone: presets don't hold one. */
  function applyPreset(restored, id) {
    selectedPresetId = id;
    fretNotice = "";
    stringNotice = "";
    if (!restored) return;
    customizedStrings = true;
    customizedFretRange = true;
    selectedStrings = [...restored.stringNumbers];
    startFret = restored.startFret;
    endFret = restored.endFret;
    keyEnabled = Boolean(restored.key);
    if (restored.key) {
      keyRoot = restored.key.root;
      keyQuality = restored.key.quality;
    }
  }

  function toggleString(number) {
    customizedStrings = true;
    handTurned();
    if (selectedStrings.includes(number)) {
      if (selectedStrings.length <= 1) return;
      selectedStrings = selectedStrings.filter((n) => n !== number);
    } else {
      selectedStrings = [...selectedStrings, number];
    }
  }

  function setStartFret(value) {
    customizedFretRange = true;
    handTurned();
    startFret = Number(value);
  }

  function setEndFret(value) {
    customizedFretRange = true;
    handTurned();
    endFret = Number(value);
  }

  // Key scope, off by default.
  let keyEnabled = $state(false);
  let keyRoot = $state("C");
  let keyQuality = $state("major");

  function setKeyEnabled(value) {
    handTurned();
    keyEnabled = value;
  }

  function setKeyRoot(value) {
    handTurned();
    keyRoot = value;
  }

  function setKeyQuality(value) {
    handTurned();
    keyQuality = value;
  }

  const scope = $derived({
    startFret,
    endFret,
    stringNumbers: selectedStrings,
    key: keyEnabled ? { root: keyRoot, quality: keyQuality } : undefined,
  });
  const askable = $derived(poolIsAskable(strings, scope, family));
  const choices = $derived(chordChoices(strings, scope, family));
  // The shapes are standard-tuning fingerings, so when the tuning alone rules out
  // every card, "widen the region" would be the wrong advice.
  const tuningNote = $derived(tuningStatement(strings, fretCount, family));
  const tuningBlocks = $derived(!!tuningNote && tuningRulesOut(strings, fretCount, family));

  let running = $state(false);
  let asked = $state(0);
  let correctCount = $state(0);
  // { question, given, correct }. `given` is null until answered.
  let round = $state(null);
  // name_to_shape only: positions tapped so far, before Check is pressed.
  let tapped = $state([]);
  let questionStartedAt = 0;
  let attemptLogFailures = $state(0);
  let soundError = $state("");
  let sounding = $state(false);

  let startedAt = 0;
  let logged = $state(null);
  let logError = $state("");
  let logging = $state(false);
  let unlogged = $state(null);

  // This run's session (drill-session.js); a new one per Start.
  let session = drillSession(api);

  function elapsed() {
    return Math.max(1, Math.round((Date.now() - startedAt) / 1000));
  }

  function sessionBody(seconds) {
    return { activity: "chords", seconds, local_date: localDay(), ...sessionFields() };
  }

  /** The session's scope fields, as in FretToNote.svelte (see chords.js's sessionNote). */
  function sessionFields() {
    if (selectedPresetId != null) {
      return {
        preset_id: selectedPresetId,
        note: sessionNote({
          asked,
          correct: correctCount,
          direction,
          strings,
          scope: null,
          family,
        }),
      };
    }
    return {
      note: sessionNote({ asked, correct: correctCount, direction, strings, scope, family }),
    };
  }

  function nextQuestion() {
    const previous = round?.question ?? null;
    const question = pickQuestion(strings, scope, family, direction, previous);
    round = question ? { question, given: null, correct: null } : null;
    tapped = [];
    soundError = "";
    questionStartedAt = Date.now();
  }

  async function recordAttempt(question, given, correct) {
    const responseMs = Math.max(0, Date.now() - questionStartedAt);
    try {
      const sessionId = await session.open(sessionBody(elapsed()));
      await api.logChordAttempt(attemptPayload({ sessionId, question, given, responseMs }));
    } catch {
      // Best-effort: the counts and session are the record.
      attemptLogFailures += 1;
    }
  }

  function chooseName(root, quality) {
    if (!round || round.given != null || round.question.direction !== SHAPE_TO_NAME) return;
    const correct = checkNameAnswer(round.question, root, quality);
    const given = { root, quality };
    round = { ...round, given, correct };
    asked += 1;
    if (correct) correctCount += 1;
    recordAttempt(round.question, given, correct);
  }

  function toggleTap(stringNumber, fret) {
    if (!round || round.given != null || round.question.direction !== NAME_TO_SHAPE) return;
    const idx = tapped.findIndex((p) => p.string === stringNumber);
    if (idx >= 0 && tapped[idx].fret === fret) {
      tapped = tapped.filter((_, i) => i !== idx);
    } else if (idx >= 0) {
      tapped = tapped.map((p, i) => (i === idx ? { string: stringNumber, fret } : p));
    } else {
      tapped = [...tapped, { string: stringNumber, fret }];
    }
  }

  function checkShape() {
    if (!round || round.given != null || round.question.direction !== NAME_TO_SHAPE) return;
    if (!tapped.length) return;
    const { correct, notes } = checkShapeAnswer(strings, round.question, tapped);
    const given = { positions: tapped, notes };
    round = { ...round, given, correct };
    asked += 1;
    if (correct) correctCount += 1;
    recordAttempt(round.question, given, correct);
  }

  function neckMarkers() {
    if (!round) return [];
    const { question, given, correct } = round;
    const kind = given == null ? "target" : correct ? "correct" : "incorrect";
    const positions = question.direction === SHAPE_TO_NAME ? (question.shape?.frets ?? []) : tapped;
    return positions.map((p) => ({ string: p.string, fret: p.fret, kind }));
  }

  async function hear() {
    if (!round) return;
    soundError = "";
    sounding = true;
    try {
      const midis = round.question.sound
        .map(({ string, fret }) => noteAt(strings, string, fret))
        .filter((m) => m != null);
      // At the instrument's concert A; the fallback is A440.
      const heard = await playChord(midis, {
        referenceHz: instrument?.reference_pitch ?? DEFAULT_REFERENCE_HZ,
      });
      if (!heard || !heard.length) {
        soundError = "No chord was sounded, so there is nothing to hear yet.";
      }
    } catch (e) {
      soundError = e?.message || "The synthesiser could not be loaded.";
    } finally {
      sounding = false;
    }
  }

  const neckInteractive = $derived(
    running && round != null && round.given == null && direction === NAME_TO_SHAPE,
  );

  function start() {
    if (!askable) return;
    running = true;
    startedAt = Date.now();
    session = drillSession(api);
    asked = 0;
    correctCount = 0;
    attemptLogFailures = 0;
    logged = null;
    logError = "";
    unlogged = null;
    nextQuestion();
  }

  async function stopAndLog() {
    if (!running) return;
    const seconds = elapsed();
    const totalAsked = asked;
    running = false;
    round = null;
    if (!totalAsked) return;
    await send(seconds);
  }

  async function send(seconds) {
    logging = true;
    logError = "";
    try {
      const stored = await session.close(sessionBody(seconds));
      logged = { seconds: stored?.seconds ?? seconds, id: stored?.id ?? null };
      unlogged = null;
    } catch (e) {
      logError = e?.message || "That practice could not be logged.";
      unlogged = seconds;
    } finally {
      logging = false;
    }
  }

  function retryLog() {
    if (unlogged == null) return;
    send(unlogged);
  }

  // Leaving the screen mid-run still logs it, as does a stopped run whose log
  // failed.
  onDestroy(() => {
    const fields = leavingBody();
    if (fields) session.close(fields).catch(() => {});
  });

  // A running drill's time, or a stopped one's whose log is waiting to be retried.
  function leavingBody() {
    if (running && asked >= 1) return sessionBody(elapsed());
    if (unlogged != null) return sessionBody(unlogged);
    return null;
  }

  // Closing, reloading or hiding the page, as in FretToNote.svelte.
  $effect(() => {
    const onLeave = () => {
      const fields = leavingBody();
      if (fields) session.leave(fields);
    };
    const onVisibility = () => {
      if (document.visibilityState !== "hidden") return;
      const fields = leavingBody();
      if (fields) session.leave(fields, { create: false });
    };
    window.addEventListener("beforeunload", onLeave);
    window.addEventListener("pagehide", onLeave);
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      window.removeEventListener("beforeunload", onLeave);
      window.removeEventListener("pagehide", onLeave);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  });
</script>

<div class="page">
  <TrainerHeader title="Chord flash cards" />

  <main>
    <section
      class="drill"
      data-running={running ? "1" : "0"}
      data-asked={asked}
      data-correct={correctCount}
      data-direction={direction}
      data-family={family}
      data-askable={askable ? "1" : "0"}
      data-question-root={round?.question?.root ?? ""}
      data-question-quality={round?.question?.quality ?? ""}
      data-given-correct={round?.given != null ? (round.correct ? "1" : "0") : ""}
      data-tapped-count={tapped.length}
      data-attempt-log-failures={attemptLogFailures}
      data-start-fret={startFret}
      data-end-fret={endFret}
      data-strings={[...selectedStrings].sort((a, b) => a - b).join(",")}
      data-key={keyEnabled ? `${keyRoot} ${keyQuality}` : ""}
      data-preset={selectedPresetId ?? ""}
    >
      <p class="hint">
        Shown a shape, name the chord - or name a chord, tap its notes onto the neck. Both
        directions are different skills, so pick the one to practise.
      </p>

      <div class="setup">
      <!-- ------------------------------------------------------ direction -->
      <Segmented
        class="direction-row"
        label="Direction"
        bind:value={direction}
        options={[
          { value: SHAPE_TO_NAME, label: "Shape → name", class: "direction-choice", disabled: running },
          { value: NAME_TO_SHAPE, label: "Name → shape", class: "direction-choice", disabled: running },
        ]}
      />

      <!-- ------------------------------------------------------ family -->
      <div class="row family-row" role="group" aria-label="Chord family">
        {#each FAMILY_LIST as key (key)}
          <Chip
            class={["family-choice", { active: family === key }]}
            selected={family === key}
            disabled={running}
            onclick={() => (family = key)}
          >
            {familyLabel(key)}
          </Chip>
        {/each}
      </div>

      <!-- ------------------------------------------------------ source & scope -->
      <div class="row scope-row">
        <label>
          <span>Tuning</span>
          <select class="scope-source" bind:value={source} disabled={running}>
            <option value="">Standard guitar</option>
            {#each offered as owned (owned.id)}
              <option value={String(owned.id)}>{owned.name}</option>
            {/each}
          </select>
        </label>
        <label>
          <span>Frets</span>
          <select
            class="scope-start-fret"
            value={startFret}
            disabled={running}
            onchange={(e) => setStartFret(e.currentTarget.value)}
          >
            {#each Array.from({ length: fretCount + 1 }, (_, f) => f) as f (f)}
              <option value={f}>{f}</option>
            {/each}
          </select>
          <span>to</span>
          <select
            class="scope-end-fret"
            value={endFret}
            disabled={running}
            onchange={(e) => setEndFret(e.currentTarget.value)}
          >
            {#each Array.from({ length: fretCount + 1 }, (_, f) => f) as f (f)}
              <option value={f}>{f}</option>
            {/each}
          </select>
        </label>
      </div>

      {#if unfrettedLeftOut}
        <p class="quiet unfretted-note">
          Instruments without frets are not listed, because this drill asks about fret positions.
        </p>
      {/if}

      <div class="row strings-row" role="group" aria-label="Strings">
        <span class="row-label" aria-hidden="true">Strings</span>
        {#each [...strings].sort((a, b) => b.number - a.number) as string (string.number)}
          <Chip
            class={["string-choice", { active: selectedStrings.includes(string.number) }]}
            selected={selectedStrings.includes(string.number)}
            disabled={running}
            onclick={() => toggleString(string.number)}
          >
            {string.number}
          </Chip>
        {/each}
      </div>

      <div class="row key-row">
        <label class="key-toggle">
          <input
            type="checkbox"
            checked={keyEnabled}
            disabled={running}
            class="key-enabled"
            onchange={(e) => setKeyEnabled(e.currentTarget.checked)}
          />
          <span>Key</span>
        </label>
        <select
          class="key-root"
          value={keyRoot}
          disabled={running || !keyEnabled}
          onchange={(e) => setKeyRoot(e.currentTarget.value)}
        >
          {#each ROOTS as root (root)}
            <option value={root}>{root}</option>
          {/each}
        </select>
        <select
          class="key-quality"
          value={keyQuality}
          disabled={running || !keyEnabled}
          onchange={(e) => setKeyQuality(e.currentTarget.value)}
        >
          {#each KEY_QUALITY_LIST as quality (quality)}
            <option value={quality}>{quality}</option>
          {/each}
        </select>
      </div>

      <ScopePresets
        {strings}
        {scope}
        selectedId={selectedPresetId}
        disabled={running}
        onSelect={applyPreset}
      />

      </div>

      {#if fretNotice}
        <p class="quiet fret-range-notice">{fretNotice}</p>
      {/if}
      {#if stringNotice}
        <p class="quiet string-scope-notice">{stringNotice}</p>
      {/if}

      {#if instruments.error}
        <p class="notice instruments-error">
          {instruments.error} The drill below uses the standard guitar instead.
        </p>
      {/if}

      {#if tuningBlocks}
        <p class="statement narrow-scope tuning-note">{tuningNote}</p>
      {:else}
        {#if tuningNote}
          <p class="quiet tuning-note">{tuningNote}</p>
        {/if}
        {#if !askable}
          <p class="statement narrow-scope">
            Nothing is selected to ask about - widen the region, the key, or the chord family.
          </p>
        {/if}
      {/if}

      <!-- ------------------------------------------------------- the drill -->
      {#if running && round}
        <p class="statement progress">{progressStatement({ asked, correct: correctCount })}</p>

        {#if direction === NAME_TO_SHAPE}
          <p class="statement prompt">
            Place <strong>{chordName(round.question.root, round.question.quality)}</strong> on the neck.
          </p>
        {:else}
          <p class="statement prompt">Name the shape shown.</p>
        {/if}

        <div class="row hear-row">
          <Button icon="volume" class="hear-it" onclick={hear} disabled={sounding || !audition.ready}>
            {sounding ? "Sounding…" : "Hear it"}
          </Button>
          <SoundStatus />
        </div>
        {#if soundError}
          <p class="notice sound-error">{soundError}</p>
        {/if}

        <Neck
          {strings}
          {fretCount}
          startFret={0}
          markers={neckMarkers()}
          interactive={neckInteractive}
          onTap={toggleTap}
        />

        <div class="statement-slot" role="status" aria-live="polite">
          {#if round.given != null}
            <p class="statement answer-statement">
              {answerStatement(round.question, round.given, round.correct)}
            </p>
          {/if}
        </div>

        {#if direction === SHAPE_TO_NAME}
          <ul class="choices">
            {#each choices as choice (choice.root + ":" + choice.quality)}
              <li>
                <button
                  class="choice"
                  class:correct={round.given != null && choice.root === round.question.root && choice.quality === round.question.quality}
                  class:picked={round.given?.root === choice.root && round.given?.quality === choice.quality && !(choice.root === round.question.root && choice.quality === round.question.quality)}
                  data-root={choice.root}
                  data-quality={choice.quality}
                  disabled={round.given != null}
                  onclick={() => chooseName(choice.root, choice.quality)}
                >
                  {choice.name}
                </button>
              </li>
            {/each}
          </ul>
        {:else}
          <div class="row controls">
            <Button
              variant="primary"
              icon="check"
              class="check-shape"
              onclick={checkShape}
              disabled={round.given != null || !tapped.length}
            >
              Check
            </Button>
          </div>
        {/if}

        <div class="row controls">
          {#if round.given != null}
            <Button variant="primary" iconEnd="arrow-right" class="next-question" onclick={nextQuestion}>Next question</Button>
          {/if}
          <Button variant="ghost" class="stop-drill" onclick={stopAndLog} disabled={logging}>
            {logging ? "Logging…" : "Stop and log this practice"}
          </Button>
        </div>
      {:else if running && !round}
        <p class="statement narrow-scope">
          Nothing is selected to ask about - widen the region, the key, or the chord family.
        </p>
        <div class="row controls">
          <Button variant="ghost" class="stop-drill" onclick={stopAndLog} disabled={logging}>
            {logging ? "Logging…" : "Stop"}
          </Button>
        </div>
      {:else}
        {#if askable}
          <div class="row controls">
            <Button variant="primary" size="lg" icon="play" class="start-drill" onclick={start}>Start</Button>
          </div>
        {/if}

        {#if logged}
          <p class="statement logged">
            {loggedStatement(logged.seconds)}
            {progressStatement({ asked, correct: correctCount })}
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
      The time you spend here is logged as chord practice, in the same history as everything else.
      Every question is also kept on its own, so which chords need more time is something you can
      look back on, beyond a count for the session it happened in.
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

  /* Not dimmed when disabled: the answer is being read right then. */
  .choice:disabled {
    opacity: 1;
    cursor: default;
  }

  .choice.correct {
    border-color: var(--accent);
    background: var(--accent-wash);
    color: var(--accent-strong);
  }

  /* A wrong pick, in plain ink rather than the fault colour. */
  .choice.picked {
    border-color: var(--ink-dim);
  }

  /* Not an error style: a notice here is information (a loading synthesiser,
     a log to resend). */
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

  /* The drill's settings, then the drill. */
  .setup {
    display: flex;
    flex-direction: column;
    gap: var(--space-4);
    padding-bottom: var(--space-4);
    border-bottom: 1px solid var(--line-soft);
  }

  .key-quality {
    text-transform: capitalize;
  }

  .key-toggle input {
    width: 20px;
    height: 20px;
    accent-color: var(--accent);
  }

  .strings-row {
    gap: var(--space-2);
  }

  .strings-row :global(.string-choice) {
    min-width: var(--target-sm);
    justify-content: center;
    font-variant-numeric: var(--figures-readout);
  }

  .setup :global(.direction-row) {
    align-self: flex-start;
    max-width: 100%;
  }

  .row-label {
    font-size: var(--text-md);
  }

  .prompt {
    font-size: var(--text-xl);
  }

  .statement-slot {
    min-height: 32px;
    display: flex;
    align-items: center;
  }

  .choices {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  @media (min-width: 640px) {
    .choices {
      grid-template-columns: repeat(3, minmax(0, 1fr));
    }
  }

  .family-row {
    gap: var(--space-2);
  }
</style>
