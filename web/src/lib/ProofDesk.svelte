<script>
  // The proof desk: one bar at a time, as printed above as read. ScoreCompare owns
  // the proof state; keys are deskKey's, or the note editor's while Fix is open.
  import { tick, untrack } from "svelte";
  import NoteEditPanel from "./NoteEditPanel.svelte";
  import NoteSelectionMarks from "./NoteSelectionMarks.svelte";
  import { UNSAVED_LEAVE_MESSAGE, createNoteSession } from "./editor/session.svelte.js";
  import BarStrip from "./ui/BarStrip.svelte";
  import Button from "./ui/Button.svelte";
  import IconButton from "./ui/IconButton.svelte";
  import Kbd from "./ui/Kbd.svelte";
  import Segmented from "./ui/Segmented.svelte";
  import StatusMark from "./ui/StatusMark.svelte";
  import { BAR_STATUSES, statusInfo } from "./ui/bar-status.js";
  import { hasCommandModifier, isTypingTarget } from "./keys.js";
  import { debounced, narrowScreen } from "./media.svelte.js";
  import { deskQuestion } from "./proof-questions.js";
  import {
    barPlace,
    capoNote,
    deskKey,
    deskProgress,
    firstBar,
    groupFor,
    groupWords,
    kindLabels,
    neighbourhood,
    nextToCheck,
    previousToCheck,
    queuePosition,
    recentAnswers,
    shortDay,
    stringRuns,
    thumbBars,
    tuningWords,
    voicesOf,
  } from "./proof-desk.js";
  import { createExcerpt } from "./score-render.js";

  let {
    // GET /api/scores/{id}/proof, or a PATCH's answer to it.
    proof,
    // The transcription on screen: what to draw, plus tuning and dates for the folio panel.
    transcription = null,
    // Bindable, so the place is kept while the whole page is looked at.
    bar = $bindable(null),
    // What the last answer came to, or why it was not kept.
    notice = "",
    // The score is in the trash, where nothing can be answered.
    readOnly = false,
    // async (region, { width, focus }) => { src, mark } | null: the bars as
    // printed, with where `focus` sits among them.
    crop = null,
    // The reading's staff theme; the page crop is inverted only when the reading is white on black.
    staffTheme = "parchment",
    // async (selection) => the new proof state, or null when not recorded (the caller says why).
    onAnswer = null,
    // (bar) => fix on the whole page instead: for a document the note editor
    // can't take, or while `pageEdits`.
    onFix = null,
    // The whole page's note editor holds unsaved edits, so a fix goes there.
    pageEdits = false,
    // async (content, bar, { overwrite }) => the proof state once saved and
    // recorded, or null. Throws when the save is refused.
    onSaveFix = null,
    // async () => the stored transcription again, after a refused save.
    onReloadFix = null,
    // (view) => "page" to show the whole page instead.
    onView = null,
  } = $props();


  let rows = $derived(new Map((proof?.bars ?? []).map((b) => [b.bar, b])));
  let inverted = $derived(staffTheme === "noir");

  // A bar the state lacks (a fresh desk, an edit removed bars) gives way to the first to check.
  $effect(() => {
    const has = rows.has(bar);
    if (!has) untrack(() => (bar = firstBar(proof)));
  });

  let row = $derived(rows.get(bar) ?? null);
  let status = $derived(row?.status ?? "unchecked");
  let position = $derived(queuePosition(proof, bar));
  let place = $derived(barPlace(proof, bar));
  let question = $derived(row ? deskQuestion(bar, row.issues) : null);
  let group = $derived(status === "to_check" ? groupFor(proof, bar) : null);
  let groupText = $derived(groupWords(group));
  let progress = $derived(deskProgress(proof));
  let thisYear = new Date().getFullYear();
  let answers = $derived(recentAnswers(proof, { thisYear }));
  let settled = $derived(status === "fixed" || status === "confirmed");

  let overline = $derived.by(() => {
    if (position.index != null) return `To check · ${position.index} of ${position.total}`;
    const label = statusInfo(status).label;
    if (position.total) return `${label} · ${position.total} still to check`;
    return proof?.counts?.checked ? `${label} · nothing left to check` : label;
  });

  // Asked each time, never carried over, and only while the whole group is in sight.
  let applyAll = $state(false);
  $effect(() => {
    if (!allShown) untrack(() => (applyAll = false));
  });
  $effect(() => {
    void bar;
    untrack(() => (applyAll = false));
  });

  function go(to) {
    if (to == null || (notes.editMode && !leaveFix())) return;
    bar = to;
  }


  let compareWidth = $state(0);
  // Three bars side by side where there is room, the bar alone on a phone.
  let reach = $derived(compareWidth >= 560 ? 1 : 0);
  let hood = $derived(neighbourhood(proof, bar, reach));
  let shown = $derived.by(() => {
    if (hood) return hood.bars;
    const total = proof?.bars_total ?? 1;
    return { from: Math.max(1, (bar ?? 1) - reach), to: Math.min(total, (bar ?? 1) + reach) };
  });
  // Widths in 80 px steps, so a resize doesn't redraw crops at every pixel.
  let cropWidth = $derived(Math.max(240, Math.ceil(compareWidth / 80) * 80));

  // Shown only while it is still of the bar asked about: an old picture kept
  // while the next is cut would be answered as if it were this bar.
  let cropKey = $derived(hood ? `${proof?.score_id}|${bar}|${hood.bars.from}-${hood.bars.to}` : null);
  let drawn = $state.raw(null);
  let cropMissed = $state(null);
  let pageCrop = $derived(drawn && drawn.key === cropKey ? drawn : null);
  let cropState = $derived(pageCrop ? "ready" : !hood || cropMissed === cropKey ? "none" : "loading");
  let cropGen = 0;
  $effect(() => {
    const key = cropKey;
    const region = hood?.region;
    const focus = hood?.focus;
    const width = cropWidth;
    const what = { bar, page: region?.page, range: `${shown.from}-${shown.to}`, several: shown.to > shown.from };
    if (!crop || !region || !compareWidth) return;
    const gen = ++cropGen;
    crop(region, { width, focus }).then(
      (result) => {
        if (gen !== cropGen) return;
        if (result) drawn = { key, ...what, ...result };
        else cropMissed = key;
      },
      () => {
        if (gen === cropGen) cropMissed = key;
      },
    );
  });

  // The reading, drawn by a renderer of its own.
  let loadedFrom = null;
  let excerptHost = $state(null);
  let excerpt = $state.raw(null);
  let renderTick = $state(0);
  let readingError = $state("");
  let playing = $state(false);
  let playError = $state("");

  // Until these agree, the screen shows the previous bars, marked as such.
  let drawnReading = $state.raw(null);
  let readingDocument = $state(0);
  let readingCurrent = $derived(
    !!drawnReading &&
      drawnReading.document === readingDocument &&
      drawnReading.from === shown.from &&
      drawnReading.count === shown.to - shown.from + 1,
  );

  $effect(() => {
    const host = excerptHost;
    if (!host) return;
    const view = createExcerpt(host, {
      theme: untrack(() => staffTheme),
      onRendered: (what) => {
        drawnReading = what;
        renderTick++;
        readingError = "";
      },
      onError: (message) => (readingError = message),
      onPlaying: (on) => (playing = on),
    });
    loadedFrom = null;
    excerpt = view;
    return () => {
      excerpt = null;
      view.destroy();
    };
  });

  // Reloaded only when the transcription itself changes.
  $effect(() => {
    const t = transcription;
    const from = shown.from;
    const count = shown.to - shown.from + 1;
    if (!excerpt || !t?.content) return;
    excerpt.show(from, count);
    const key = `${t.source}|${t.updated_at}|${t.content.length}`;
    if (key !== loadedFrom) {
      loadedFrom = key;
      readingError = "";
      readingDocument = excerpt.load({ kind: t.format === "alphatex" ? "alphatex" : "musicxml", text: t.content });
    }
  });

  $effect(() => {
    excerpt?.setTheme(staffTheme);
  });

  // The bar asked about, outlined in the reading as it is on the page.
  let readingFrame = $state(null);
  let readingMark = $state(null);
  let strings = $state(null);
  $effect(() => {
    void renderTick;
    const at = bar;
    untrack(() => {
      const view = excerpt;
      const frame = readingFrame;
      if (!view || !frame) return;
      strings = view.strings(at);
      const box = view.barBoxes().find((b) => b.bar === at);
      const surface = view.surfaceRect();
      if (!box || !surface) {
        readingMark = null;
        return;
      }
      const fr = frame.getBoundingClientRect();
      readingMark = {
        left: surface.left - fr.left + box.real.x,
        top: surface.top - fr.top + box.real.y,
        width: box.real.width,
        height: box.real.height,
      };
    });
  });


  let busy = $state(false);

  async function confirm() {
    if (busy || readOnly || settled || !onAnswer || !row) return;
    const at = bar;
    const selection = applyAll && group ? { pattern_key: group.key } : { bars: [at] };
    busy = true;
    try {
      const state = await onAnswer({ status: "confirmed", ...selection });
      // On to the next bar, unless nothing was kept or the reader has moved on.
      if (state && bar === at) go(nextToCheck(state, at));
    } finally {
      busy = false;
    }
  }

  function skip() {
    go(nextToCheck(proof, bar));
  }


  // The note editor on the reading; its arrows stay among the bars shown.
  let fixing = null;
  let fixedState = null;
  const notes = createNoteSession({
    seam: () => excerpt?.editor ?? null,
    barBoxes: () => excerpt?.barBoxes() ?? [],
    surfaceRect: () => excerpt?.surfaceRect() ?? null,
    scroller: () => readingFrame,
    text: () => transcription?.content ?? null,
    format: () => transcription?.format ?? "musicxml",
    editable: () => !readOnly && !!onSaveFix,
    save: () => (onSaveFix ? saveFix : null),
    reload: () => onReloadFix,
    within: (index) => index + 1 >= shown.from && index + 1 <= shown.to,
    onEnter: () => excerpt?.stop(),
    onLoadError: (message) => (readingError = message),
    onModeChange: () => {},
    onUnsavedChange: () => {},
    onSaved: afterFix,
    // Another tab of the piece takes the desk, and the edit, off screen.
    guardTabs: true,
  });

  async function saveFix(text, opts) {
    fixedState = await onSaveFix(text, fixing, opts);
  }

  // Saved: on to the next bar, as Looks right does.
  function afterFix() {
    const at = fixing;
    const state = fixedState;
    fixedState = null;
    notes.requestExitEdit();
    if (!notes.editMode && state && bar === at) go(nextToCheck(state, at));
  }

  function leaveFix() {
    if (notes.dirty && !window.confirm(UNSAVED_LEAVE_MESSAGE)) return false;
    notes.discardAndExitEdit();
    return true;
  }

  async function fix() {
    if (readOnly || !onFix || bar == null || notes.editMode) return;
    excerpt?.stop();
    const at = bar;
    if (pageEdits || readingError || !notes.canEditNotes()) {
      onFix(at);
      return;
    }
    // The bar's notes are found in the drawing, so it must be there.
    if (!readingCurrent) return;
    notes.enterEdit();
    if (!notes.editMode) {
      onFix(at);
      return;
    }
    fixing = at;
    scrolledFrom = deskScroll?.scrollTop ?? null;
    // After the session's own setup, which clears the selection.
    await tick();
    notes.selectBar(at);
    // Bring the panel's Save into view, moving the pictures as little as that takes.
    await tick();
    fixPanel?.scrollIntoView({ block: "nearest" });
  }

  // Restored after fixing, so the question is back where it was.
  let deskScroll = $state(null);
  let fixPanel = $state(null);
  let scrolledFrom = null;
  $effect(() => {
    if (notes.editMode) return;
    untrack(() => {
      if (scrolledFrom != null && deskScroll) deskScroll.scrollTop = scrolledFrom;
      scrolledFrom = null;
    });
  });

  // While fixing, the editor's keys (behind the staff handler's guards); the desk's do nothing.
  function editorKey(e) {
    if (isTypingTarget(e.target)) return;
    if (notes.undoKey(e)) {
      e.stopPropagation();
      return;
    }
    if (hasCommandModifier(e)) return;
    if (/^(Arrow|Home$|End$)/.test(e.key) && e.target?.closest?.('[role="radiogroup"]')) return;
    const held = e.repeat && !e.key.startsWith("Arrow");
    if (!held && notes.handleKey(e)) {
      e.stopPropagation();
      return;
    }
    const action = deskKey(e.key);
    const own = ["BUTTON", "INPUT"].includes(e.target?.tagName) || e.target?.getAttribute?.("role");
    if (!action || (action === "play" && own)) return;
    e.preventDefault();
    e.stopPropagation();
  }

  async function togglePlay() {
    if (!excerpt || bar == null) return;
    if (playing) {
      excerpt.stop();
      return;
    }
    playError = "";
    try {
      await excerpt.playBar(bar);
    } catch (e) {
      playError = `Couldn't play this bar: ${e?.message ?? e}`;
    }
  }

  $effect(() => {
    void bar;
    untrack(() => excerpt?.stop());
  });

  const ACTIONS = {
    next: () => go(nextToCheck(proof, bar)),
    previous: () => go(previousToCheck(proof, bar)),
    skip,
    fix,
    confirm,
    play: togglePlay,
  };

  // At the window, ahead of the page's shortcuts (F is Perform elsewhere), for the desk's keys only.
  $effect(() => {
    const onKey = (e) => {
      if (notes.editMode) {
        editorKey(e);
        return;
      }
      if (hasCommandModifier(e)) return;
      // A checkbox or radio keeps focus but isn't a field being typed into.
      const choice = e.target?.tagName === "INPUT" && (e.target.type === "checkbox" || e.target.type === "radio");
      if (isTypingTarget(e.target) && !choice) return;
      // An open dialog (a long-session prompt, say) has the keys.
      if (document.querySelector("dialog[open]")) return;
      const action = deskKey(e.key);
      if (!action) return;
      // Space on a focused button or box presses it.
      const own = ["BUTTON", "INPUT"].includes(e.target?.tagName) || e.target?.getAttribute?.("role");
      if (action === "play" && own) return;
      e.preventDefault();
      e.stopPropagation();
      if (!e.repeat) ACTIONS[action]();
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  });

  const VIEWS = [
    { value: "desk", label: "Bar by bar" },
    { value: "page", label: "Whole page" },
  ];

  // Announced once the moves stop, so N pressed three times says only where it landed.
  let announcement = $derived(bar == null ? "" : `Bar ${bar}${place ? `, ${place.text}` : ""}`);
  let said = $state("");
  $effect(() => {
    const next = announcement;
    return debounced(() => (said = next), 250);
  });

  // A phone keeps the answers at the foot, under the thumb.
  let narrow = $derived(narrowScreen.current);

  let thumbs = $derived(thumbBars(group, bar));
  // One answer goes to the whole group only once all of it is in sight.
  let expandedKey = $state(null);
  let allShown = $derived(!!group && (expandedKey === group.key || thumbs.more === 0));
  let patternBars = $derived(group && expandedKey === group.key ? group.reach : thumbs.shown);

  // Each thumbnail is cut when it comes into view, as its own entry so one arriving redraws nothing else.
  let thumbShots = $state({});
  function whenSeen(b) {
    return (el) => {
      const draw = () => {
        const region = untrack(() => rows.get(b)?.region);
        if (!crop || !region || untrack(() => thumbShots[b])) return;
        crop(region, { width: 160 }).then((shot) => {
          if (shot) thumbShots[b] = shot.src;
        });
      };
      if (typeof IntersectionObserver !== "function") {
        draw();
        return;
      }
      const watch = new IntersectionObserver((entries) => {
        if (!entries.some((e) => e.isIntersecting)) return;
        watch.disconnect();
        draw();
      });
      watch.observe(el);
      return () => watch.disconnect();
    };
  }

  let rowFacts = $derived.by(() => {
    const out = [];
    const kinds = kindLabels(row?.issues);
    out.push({ term: "Kind", value: kinds.length ? kinds.join("; ") : "Nothing marked" });
    const voices = voicesOf(row?.issues);
    if (voices) out.push({ term: "Voice", value: voices });
    if (strings?.length) out.push({ term: strings.length === 1 ? "String" : "Strings", value: stringRuns(strings) });
    if (row?.adds_up != null) out.push({ term: "Adds up", value: row.adds_up ? "Yes" : "No" });
    return out;
  });

  let folioFacts = $derived.by(() => {
    const out = [];
    const tuning = tuningWords(transcription);
    if (tuning) out.push({ term: "Tuning", value: tuning });
    const capo = capoNote(transcription);
    if (capo) out.push({ term: "The page says", value: capo });
    const day = shortDay(transcription?.updated_at, thisYear);
    if (day) out.push({ term: transcription?.source === "edited" ? "Edited" : "Transcribed", value: day });
    return out;
  });
</script>

{#snippet answerButtons(compact)}
  <div class="question-actions" class:compact>
    {#if compact}
      <IconButton
        class="desk-play"
        variant="boxed"
        icon={playing ? "stop" : "volume"}
        label={playing ? "Stop" : "Play bar"}
        onclick={togglePlay}
        disabled={!!readingError}
      />
    {:else}
      <Button
        class="desk-play"
        variant="ghost"
        icon={playing ? "stop" : "volume"}
        kbd="Space"
        onclick={togglePlay}
        disabled={!!readingError}>{playing ? "Stop" : "Play bar"}</Button
      >
    {/if}
    <Button
      class="desk-skip"
      kbd="S"
      disabled={busy || notes.editMode || !position.total || (position.total === 1 && position.index === 1)}
      onclick={skip}>Skip</Button
    >
    <!-- The word alone on a phone, so Looks right keeps its own. -->
    <Button class="desk-fix" icon={compact ? null : "pencil"} kbd="F" disabled={busy || readOnly || !onFix || notes.editMode} onclick={fix}
      >Fix</Button
    >
    <Button
      class="desk-confirm"
      variant="primary"
      icon="check"
      kbd="Y"
      disabled={busy || readOnly || settled || !onAnswer || notes.editMode}
      onclick={confirm}>Looks right</Button
    >
  </div>
{/snippet}

<section
  class="proof-desk"
  aria-label="Proof desk"
  data-proof-desk
  data-desk-bar={bar}
  data-desk-status={status}
  data-desk-playing={playing}
  data-editing={notes.editMode || null}
  data-editor-selected={notes.selectedOrdinal}
  data-editor-bar-index={notes.selBar?.index}
  data-editor-selected-fret={notes.selFret}
  data-editor-dirty={notes.editMode ? notes.dirty : null}
>
  <p class="sr-only desk-announce" aria-live="polite" aria-atomic="true">{said}</p>
  <div class="desk-scroll" bind:this={deskScroll}>
    <div class="desk-main">
      <header class="desk-head">
        <div class="desk-where">
          <p class="overline desk-position">{overline}</p>
          <h2 class="desk-title">
            <span class="desk-bar">Bar {bar}</span>
            {#if place}<span class="desk-place">{place.text}</span>{/if}
          </h2>
        </div>
        <div class="desk-nav">
          <Button
            class="desk-previous"
            icon="chevron-left"
            kbd="P"
            disabled={!position.total || (position.total === 1 && position.index === 1)}
            onclick={ACTIONS.previous}>Previous</Button
          >
          <Button
            class="desk-next"
            iconEnd="chevron-right"
            kbd="N"
            disabled={!position.total || (position.total === 1 && position.index === 1)}
            onclick={ACTIONS.next}>Next</Button
          >
          <Segmented
            class="proof-view-switch"
            label="How to check"
            size="sm"
            options={VIEWS}
            value="desk"
            controlled
            onchange={(v) => (!notes.editMode || leaveFix()) && onView?.(v)}
          />
        </div>
      </header>

      <div class="desk-compare" bind:clientWidth={compareWidth}>
        <figure class="desk-half desk-page">
          <figcaption>
            <span class="overline">On the page</span>
            {#if hood}<span class="caption-note">page {hood.region.page}</span>{/if}
          </figcaption>
          <div class="crop-frame" class:inverted>
            {#if drawn && hood && cropState !== "none"}
              <!-- Sized to the picture, so the mark's fractions are of it. While the next
                   bars are cut, the last picture stays, dimmed and unmarked, so nothing moves. -->
              <span class="crop-pic" class:stale={!pageCrop}>
                <img
                  class="desk-crop"
                  src={drawn.src}
                  alt={pageCrop ? `Bar ${pageCrop.bar} as printed, page ${pageCrop.page}` : ""}
                  aria-hidden={pageCrop ? undefined : "true"}
                  data-desk-crop={pageCrop?.range ?? null}
                />
                {#if !pageCrop}<span class="crop-wait">Loading the page…</span>{/if}
                {#if pageCrop?.mark && pageCrop.several}
                  <span
                    class="bar-mark"
                    aria-hidden="true"
                    style="left:{pageCrop.mark.left * 100}%; top:{pageCrop.mark.top * 100}%; width:{pageCrop.mark
                      .width * 100}%; height:{pageCrop.mark.height * 100}%;"
                  ></span>
                {/if}
              </span>
            {:else if cropState === "loading"}
              <p class="desk-hint">Loading the page…</p>
            {:else}
              <p class="desk-hint">This bar has no place on the page to show. The whole page has it beside the staff.</p>
            {/if}
          </div>
        </figure>
        <figure class="desk-half desk-reading">
          <figcaption>
            <span class="overline">Fermata's reading</span>
            <span class="caption-note">{transcription?.source === "edited" ? "your edit" : "as transcribed from the PDF"}</span>
          </figcaption>
          <!-- Notes are chosen by where they're drawn; the editor's arrow keys reach the same notes. -->
          <!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
          <div
            class="reading-frame"
            class:drawing={!readingCurrent}
            class:editing={notes.editMode}
            bind:this={readingFrame}
            data-score-theme={staffTheme}
            onclick={(e) => notes.editMode && notes.selectAt(e.clientX, e.clientY)}
          >
            <div
              class="excerpt-host"
              bind:this={excerptHost}
              data-desk-reading={readingCurrent ? `${shown.from}-${shown.to}` : null}
              aria-label={`Bars ${shown.from} to ${shown.to} as transcribed`}
              aria-busy={!readingCurrent}
              role="img"
            ></div>
            {#if readingCurrent && readingMark && shown.to > shown.from}
              <span
                class="bar-mark"
                aria-hidden="true"
                style="left:{readingMark.left}px; top:{readingMark.top}px; width:{readingMark.width}px; height:{readingMark.height}px;"
              ></span>
            {/if}
            {#if readingError}<p class="desk-hint warn">{readingError}</p>{/if}
            <NoteSelectionMarks session={notes} />
          </div>
          {#if notes.editMode}
            <div class="desk-fix" bind:this={fixPanel}>
              <NoteEditPanel session={notes} barTools={false} onCancel={notes.discardAndExitEdit} />
            </div>
          {/if}
        </figure>
      </div>

      <section class="desk-question" aria-labelledby="desk-question-text">
        <div class="question-text">
          <h3 id="desk-question-text">{question?.question ?? ""}</h3>
          {#if question?.facts.length === 1}
            <p class="question-facts">{question.facts[0]}</p>
          {:else if question?.facts.length}
            <ul class="question-facts">
              {#each question.facts as item}<li>{item}</li>{/each}
            </ul>
          {:else}
            <p class="question-facts">Nothing was marked in this bar. You can still check it against the page.</p>
          {/if}
          {#if settled}
            <p class="question-settled">
              <StatusMark {status} size={12} decorative />
              {statusInfo(status).label}{#if row?.updated_at && shortDay(row.updated_at, thisYear)}
                · {shortDay(row.updated_at, thisYear)}{/if}
            </p>
          {/if}
          {#if readOnly}
            <p class="question-settled">This score is in the trash, so its bars can't be answered.</p>
          {/if}
        </div>
        {#if !narrow}{@render answerButtons(false)}{/if}
      </section>
      {#if !narrow}<p class="desk-notice" role="status">{playError || notice}</p>{/if}

      <p class="desk-keys">
        <span><Kbd keys="N" /> next bar</span>
        <span><Kbd keys="P" /> previous</span>
        <span><Kbd keys="Space" /> play this bar</span>
        <em>Edit a bar so it adds up, and it clears on its own.</em>
      </p>
    </div>

    <section class="desk-side" aria-label="About this bar">
      {#if group && groupText}
        <section class="side-panel desk-pattern" data-pattern-key={group.key} aria-labelledby="desk-pattern-heading">
          <h3 class="overline" id="desk-pattern-heading">Same pattern</h3>
          <p class="side-title">{groupText.title}</p>
          <p class="side-line">{groupText.line}</p>
          <ul class="pattern-bars">
            {#each patternBars as b (b)}
              <li>
                <button type="button" class="pattern-bar" class:here={b === bar} onclick={() => go(b)}>
                  <span class="thumb" class:inverted {@attach whenSeen(b)}>
                    {#if thumbShots[b]}<img src={thumbShots[b]} alt="" />{/if}
                  </span>
                  <span class="thumb-label"><StatusMark status={rows.get(b)?.status} size={11} decorative /> Bar {b}</span>
                </button>
              </li>
            {/each}
            {#if thumbs.more}
              <li>
                <button
                  type="button"
                  class="pattern-more"
                  aria-expanded={allShown}
                  onclick={() => (expandedKey = allShown ? null : group.key)}
                >
                  {allShown ? "Show fewer" : `+${thumbs.more} more`}
                </button>
              </li>
            {/if}
          </ul>
          <label class="apply-all">
            <input type="checkbox" bind:checked={applyAll} disabled={readOnly || !allShown} />
            Apply my answer to all {group.reach.length}
          </label>
          {#if !allShown}
            <p class="side-line pattern-see-all">Show all {group.reach.length} to answer them together.</p>
          {/if}
          {#if group.left}
            <p class="side-line">
              {group.left}
              {group.left === 1
                ? "other like this has something else to check too, so it stays marked."
                : "others like this have something else to check too, so they stay marked."}
            </p>
          {/if}
        </section>
      {/if}

      <section class="side-panel desk-this-bar" aria-labelledby="desk-this-bar-heading">
        <h3 class="overline" id="desk-this-bar-heading">This bar</h3>
        <dl>
          {#each rowFacts as fact (fact.term)}
            <div class="fact"><dt>{fact.term}</dt><dd>{fact.value}</dd></div>
          {/each}
        </dl>
      </section>

      <section class="side-panel desk-folio" aria-labelledby="desk-folio-heading">
        <h3 class="overline" id="desk-folio-heading">Folio</h3>
        {#if folioFacts.length}
          <dl>
            {#each folioFacts as fact (fact.term)}
              <div class="fact"><dt>{fact.term}</dt><dd>{fact.value}</dd></div>
            {/each}
          </dl>
        {/if}
        {#if answers.length}
          <ul class="answers">
            {#each answers as a (a.text)}
              <li>
                <StatusMark status={a.status} size={12} decorative />
                <span class="answer-text">{a.text}</span>
                {#if a.day}<span class="answer-day">{a.day}</span>{/if}
              </li>
            {/each}
          </ul>
        {:else}
          <p class="side-line">No answers yet.</p>
        {/if}
      </section>
    </section>
  </div>

  <footer class="desk-foot">
    {#if narrow}
      <!-- Not while fixing: the room is the editor's. -->
      {#if !notes.editMode}{@render answerButtons(true)}{/if}
      <p class="desk-notice" role="status">{playError || notice}</p>
    {/if}
    <div class="foot-head">
      <p class="desk-progress" data-checked={progress.checked} data-total={progress.total}>
        <b>{progress.text}</b> <span>{progress.toGoText}</span>
      </p>
      <ul class="legend">
        {#each BAR_STATUSES as s (s)}
          <li data-status={s}>
            <StatusMark status={s} size={12} decorative />
            {statusInfo(s).label}
            <b>{proof?.counts?.[s] ?? 0}</b>
          </li>
        {/each}
      </ul>
    </div>
    <BarStrip bars={proof?.bars ?? []} current={bar} onselect={go} label="Bars of this score" />
  </footer>
</section>

<style>
  .proof-desk {
    flex: 1;
    min-height: 0;
    display: flex;
    flex-direction: column;
    background: var(--bg);
    color: var(--ink);
  }

  .sr-only {
    position: absolute;
    width: 1px;
    height: 1px;
    margin: -1px;
    padding: 0;
    overflow: hidden;
    clip: rect(0 0 0 0);
    white-space: nowrap;
    border: 0;
  }

  .desk-scroll {
    flex: 1;
    min-height: 0;
    overflow-y: auto;
    display: grid;
    grid-template-columns: minmax(0, 1fr);
    align-content: start;
  }

  .desk-main {
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
    padding: var(--space-5) var(--space-4) var(--space-4);
  }

  .overline {
    margin: 0;
    font: var(--weight-semibold) var(--text-xs) / 1.2 var(--font-ui);
    letter-spacing: var(--tracking-overline);
    text-transform: uppercase;
    color: var(--ink-muted);
  }

  .desk-head {
    display: flex;
    flex-wrap: wrap;
    align-items: flex-end;
    justify-content: space-between;
    gap: var(--space-3) var(--space-4);
  }

  .desk-where {
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
  }

  .desk-title {
    margin: 0;
    display: flex;
    flex-wrap: wrap;
    align-items: baseline;
    gap: 0 var(--space-3);
  }

  .desk-bar {
    font: var(--weight-semibold) var(--text-3xl) / var(--leading-tight) var(--font-display);
    font-variant-numeric: var(--figures-readout);
  }

  .desk-place {
    font: italic var(--weight-regular) var(--text-lg) / 1.3 var(--font-display);
    color: var(--ink-dim);
  }

  .desk-nav {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
  }

  .desk-compare {
    display: flex;
    flex-direction: column;
    border: 1px solid var(--line-soft);
    border-radius: var(--radius-lg);
    background: var(--surface);
    overflow: hidden;
  }

  .desk-half {
    margin: 0;
    padding: var(--space-2) var(--space-4) var(--space-3);
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
  }

  .desk-half + .desk-half {
    border-top: 1px dashed var(--line);
  }

  figcaption {
    display: flex;
    flex-wrap: wrap;
    align-items: baseline;
    gap: var(--space-2);
  }

  .caption-note {
    font-size: var(--text-sm);
    color: var(--ink-dim);
  }

  .crop-frame,
  .reading-frame {
    position: relative;
    border-radius: var(--radius-sm);
    overflow: hidden;
  }

  /* A fixed height, loaded or not, so the answers below stay put. */
  .crop-frame {
    min-height: 170px;
    display: flex;
    justify-content: center;
    background: var(--pdf-page);
  }

  .crop-pic {
    position: relative;
    display: block;
    max-width: 100%;
  }

  .crop-pic.stale .desk-crop {
    opacity: 0.25;
  }

  .crop-wait {
    position: absolute;
    inset: 0;
    display: grid;
    place-items: center;
    font-size: var(--text-sm);
    color: var(--score-ink-soft);
  }

  .desk-crop {
    display: block;
    max-width: 100%;
    max-height: 170px;
  }

  /* Inverted as the reader shows pages in the dark, mark and all. */
  .crop-frame.inverted,
  .thumb.inverted {
    filter: invert(0.92) hue-rotate(180deg);
  }

  .reading-frame {
    min-height: 96px;
    background: var(--staff-surface);
  }

  .excerpt-host {
    width: 100%;
  }

  .reading-frame.editing {
    cursor: pointer;
  }

  /* The bars before, still on screen while the ones asked for are drawn. */
  .reading-frame.drawing .excerpt-host {
    opacity: 0.25;
  }

  /* In the staff's own accent, over the page and the reading alike. */
  .bar-mark {
    position: absolute;
    border: 2px dashed var(--score-accent);
    border-radius: 4px;
    background: color-mix(in srgb, var(--score-accent) 10%, transparent);
    pointer-events: none;
  }

  /* The staff theme's accent stays clear of a noir staff's black. */
  .reading-frame .bar-mark {
    border-color: var(--staff-accent);
    background: color-mix(in srgb, var(--staff-accent) 10%, transparent);
  }

  .desk-hint {
    margin: 0;
    padding: var(--space-4);
    align-self: center;
    font-size: var(--text-sm);
    color: var(--ink-dim);
  }

  .crop-frame .desk-hint {
    color: var(--score-ink-soft);
  }

  .desk-hint.warn {
    color: var(--danger);
  }

  .desk-question {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-3) var(--space-4);
    padding: var(--space-4) var(--space-5);
    border: 1px solid var(--line-soft);
    border-radius: var(--radius-lg);
    background: var(--surface);
  }

  .question-text {
    flex: 1 1 280px;
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
  }

  .question-text h3 {
    margin: 0;
    font: var(--weight-semibold) var(--text-2xl) / var(--leading-tight) var(--font-display);
  }

  .question-facts {
    margin: 0;
    padding: 0;
    color: var(--ink-dim);
    font-size: var(--text-md);
    line-height: var(--leading-body);
  }

  ul.question-facts {
    padding-left: 1.2em;
  }

  .question-settled {
    margin: 0;
    display: flex;
    align-items: center;
    gap: var(--space-2);
    font-size: var(--text-sm);
    color: var(--ink-dim);
  }

  .question-actions {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
  }

  .desk-notice {
    margin: 0;
    min-height: 1.4em;
    font-size: var(--text-sm);
    color: var(--ink-dim);
  }

  .desk-notice:empty {
    display: none;
  }

  .desk-keys {
    margin: 0;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2) var(--space-5);
    font-size: var(--text-sm);
    color: var(--ink-dim);
  }

  .desk-keys span {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
  }

  .desk-keys em {
    margin-left: auto;
    font-family: var(--font-display);
  }

  .desk-side {
    min-width: 0;
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
    align-content: start;
    gap: var(--space-4);
    padding: 0 var(--space-4) var(--space-5);
  }

  .side-panel {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    padding: var(--space-4);
    border: 1px solid var(--line-soft);
    border-radius: var(--radius-lg);
    background: var(--surface);
  }

  .side-title {
    margin: 0;
    font: var(--weight-semibold) var(--text-xl) / var(--leading-tight) var(--font-display);
  }

  .side-line {
    margin: 0;
    font-size: var(--text-sm);
    color: var(--ink-dim);
    line-height: var(--leading-ui);
  }

  .pattern-bars {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    margin: var(--space-1) 0 0;
    padding: 0;
    list-style: none;
  }

  .pattern-bar {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    width: 108px;
    min-height: var(--target-md);
    padding: var(--space-1);
    border: 1px solid var(--line);
    border-radius: var(--radius-sm);
    background: var(--bg-raised);
    color: var(--ink);
    cursor: pointer;
  }

  .pattern-bar.here {
    border: 2px solid var(--accent);
  }

  .pattern-bar:focus-visible {
    outline: 2px solid var(--focus-ring);
    outline-offset: 2px;
  }

  .thumb {
    display: block;
    height: 44px;
    border-radius: var(--radius-xs);
    background: var(--pdf-page);
    overflow: hidden;
  }

  .thumb img {
    display: block;
    width: 100%;
    height: 100%;
    object-fit: contain;
  }

  .pattern-more {
    display: grid;
    place-items: center;
    min-width: 88px;
    min-height: var(--target-md);
    height: 100%;
    padding: var(--space-1) var(--space-2);
    border: 1px dashed var(--control-line);
    border-radius: var(--radius-sm);
    background: transparent;
    font: var(--weight-semibold) var(--text-sm) / 1.2 var(--font-ui);
    color: var(--ink);
    cursor: pointer;
  }

  .pattern-more:focus-visible {
    outline: 2px solid var(--focus-ring);
    outline-offset: 2px;
  }

  .thumb-label {
    display: flex;
    align-items: center;
    gap: var(--space-1);
    font: var(--weight-semibold) var(--text-xs) / 1.2 var(--font-ui);
  }

  .apply-all {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    min-height: var(--target-sm);
    font-weight: var(--weight-semibold);
    cursor: pointer;
  }

  .apply-all input {
    width: 20px;
    height: 20px;
    accent-color: var(--accent);
  }

  dl {
    margin: 0;
    display: flex;
    flex-direction: column;
  }

  .fact {
    display: flex;
    justify-content: space-between;
    gap: var(--space-4);
    padding: var(--space-2) 0;
    border-bottom: 1px solid var(--line-soft);
  }

  .fact:last-child {
    border-bottom: 0;
  }

  dt {
    color: var(--ink-dim);
  }

  dd {
    margin: 0;
    text-align: right;
    font-weight: var(--weight-medium);
  }

  .answers {
    margin: var(--space-1) 0 0;
    padding: 0;
    list-style: none;
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
  }

  .answers li {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    font-size: var(--text-sm);
  }

  .answer-day {
    margin-left: auto;
    color: var(--ink-muted);
    font-variant-numeric: var(--figures-readout);
  }

  .desk-foot {
    flex: none;
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    padding: var(--space-3) var(--space-4) var(--space-2);
    border-top: 1px solid var(--line-soft);
    background: var(--bg-raised);
  }

  /* One row at the foot; Looks right takes the rest. */
  .question-actions.compact {
    display: grid;
    grid-template-columns: auto auto auto minmax(0, 1fr);
    gap: var(--space-2);
  }

  .question-actions.compact :global(.ui-btn) {
    padding: 0 var(--space-3);
  }

  .question-actions.compact :global(.ui-kbd) {
    display: none;
  }

  .foot-head {
    display: flex;
    flex-wrap: wrap;
    align-items: baseline;
    justify-content: space-between;
    gap: var(--space-2) var(--space-5);
  }

  .desk-progress {
    margin: 0;
    display: flex;
    align-items: baseline;
    gap: var(--space-2);
  }

  .desk-progress b {
    font: var(--weight-semibold) var(--text-xl) / 1.2 var(--font-display);
    font-variant-numeric: var(--figures-readout);
  }

  .desk-progress span {
    color: var(--ink-dim);
    font-size: var(--text-sm);
  }

  .legend {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-1) var(--space-4);
    margin: 0;
    padding: 0;
    list-style: none;
    font-size: var(--text-sm);
    color: var(--ink-dim);
  }

  .legend li {
    display: inline-flex;
    align-items: center;
    gap: var(--space-1);
  }

  .legend b {
    color: var(--ink);
    font-variant-numeric: var(--figures-readout);
  }

  @media (max-width: 599px) {
    .desk-main {
      padding-top: var(--space-4);
    }

    .desk-bar {
      font-size: var(--text-2xl);
    }

    .desk-nav {
      width: 100%;
    }

    .desk-nav :global(.desk-previous),
    .desk-nav :global(.desk-next) {
      flex: 1;
    }

    .desk-nav :global(.proof-view-switch) {
      width: 100%;
    }

    .desk-nav :global(.proof-view-switch .ui-segment) {
      flex: 1;
      justify-content: center;
    }

    .desk-keys,
    .legend {
      display: none;
    }

    /* The question under the bar's name, in sight with the answers; pictures after. */
    .desk-head {
      order: -2;
    }

    .desk-question {
      order: -1;
      padding: var(--space-3) var(--space-4);
    }

    .crop-frame {
      min-height: 0;
    }

    /* Packed closer so the bar as printed stays in sight above Save. */
    .desk-fix :global(.edit-panel),
    .desk-fix :global(.edit-fields) {
      gap: 8px 12px;
    }

    .desk-fix :global(.edit-panel) {
      padding: 8px 12px;
    }

    .question-text h3 {
      font-size: var(--text-xl);
    }
  }

  @media (pointer: coarse) {
    .proof-desk :global(.ui-kbd),
    .desk-keys {
      display: none;
    }
  }

  @media (min-width: 600px) {
    .reading-frame {
      min-height: 200px;
    }
  }

  /* A short screen keeps the question in sight. */
  @media (max-height: 860px) {
    .desk-crop {
      max-height: 132px;
    }

    .crop-frame {
      min-height: 132px;
    }

    .desk-head {
      gap: var(--space-2) var(--space-4);
    }

    .desk-main {
      padding-top: var(--space-4);
    }
  }

  /* Wide enough for a side column: the panels move there and scroll with the bar. */
  @media (min-width: 1180px) {
    .desk-scroll {
      grid-template-columns: minmax(0, 1fr) 360px;
    }

    .desk-main {
      padding: var(--space-6) var(--space-6) var(--space-5);
    }

    .desk-side {
      grid-template-columns: minmax(0, 1fr);
      padding: var(--space-6) var(--space-5) var(--space-5) 0;
    }

    .desk-foot {
      padding: var(--space-3) var(--space-6) var(--space-2);
    }
  }
</style>
