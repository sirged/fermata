<script>
  import { flushSync, setContext, untrack } from "svelte";
  import { api, ApiError, newClientKey } from "./api.js";
  import { formatDuration, localDay } from "./practice.js";
  import { numberOrNull } from "./numbers.js";
  import { clockLabel } from "./format.js";
  import {
    PRACTICE_GAP_SECONDS,
    SESSION_SETTLED,
    attachSessionId,
    measureSession,
    setGigMode,
    settleCheck,
    stashCheck,
  } from "./sessionChecks.js";
  import { keySignatureLabel } from "./provenance.js";
  import { hasCommandModifier, isTypingTarget } from "./keys.js";
  import { loadPart } from "./viewer-parts.js";
  import PartError from "./PartError.svelte";
  import ScoreProgress from "./ScoreProgress.svelte";
  import AddToSetlist from "./AddToSetlist.svelte";
  import FolioHeader from "./FolioHeader.svelte";
  import Icon from "./ui/Icon.svelte";
  import { PLAY_FACTS, STAND, TAB_LABELS, currentTab, folioHref, layoutForTab, scoreRoute, tabsFor } from "./folio.js";
  import { replaceHash } from "./leave-guard.js";
  import { setlistHref, walkHref, walkStep } from "./setlist-walk.js";
  import { standLook } from "./stand-look.svelte.js";
  import { compactWindow } from "./media.svelte.js";
  import { holdAwake } from "./wake-lock.js";

  // `tab`: the folio tab the URL names (lib/folio.js), or null for the bare score
  // URL. `setlist`: the setlist being walked (lib/setlist-walk.js), or null.
  let { id: idProp = null, demo: demoProp = false, tab: tabProp = null, setlist: setlistProp = null } = $props();
  // Held as values, so moving to another tab (a new route, same score and walk)
  // reloads nothing and doesn't stop the practice timer.
  let id = $derived(idProp);
  let demo = $derived(demoProp);
  let tab = $derived(tabProp);
  let setlist = $derived(setlistProp);

  let score = $state(null);
  // Why the score couldn't be opened: { kind: "missing" | "unreachable" | "refused", detail }, or null.
  let error = $state(null);
  // Bumped by the error's Try again, to ask for the score afresh.
  let scoreAsks = $state(0);
  // Bumped by a part's Try again, so its chunk is asked for afresh.
  let partRetries = $state(0);
  // A refused tempo change, shown beside the tempo control. Not `error`, which
  // replaces the whole score view: a tempo typo mustn't hide the score.
  let tempoError = $state("");
  // A refused or failed change to any other header field, shown the same way.
  let editError = $state("");
  let editingTags = $state(false);
  // A trashed score can be read and played, but the server refuses every change, so none is offered.
  let trashed = $derived(!!score?.deleted_at);
  let tagsDraft = $state("");

  let viewerEl;
  let gigMode = $state(false);
  // Gig mode keeps the screen awake; null while it is not held.
  let releaseAwake = null;

  function acquireWakeLock() {
    releaseAwake ??= holdAwake();
  }

  function releaseWakeLock() {
    releaseAwake?.();
    releaseAwake = null;
  }

  // Stops a stale enter/exit continuation applying after a later call changed gig
  // mode (F then Escape while requestFullscreen is pending).
  let gigOp = 0;
  // Enters still waiting for fullscreen. After Escape then F, the browser's late
  // report that the old fullscreen ended mustn't switch gig mode off again.
  let entering = 0;

  // Whether the stand's chrome showed before Perform (which shows it, as the way
  // out is in it), so leaving restores it.
  let chromeBeforeGig = null;

  function leftGigMode() {
    if (chromeBeforeGig != null) chromeShown = chromeBeforeGig;
    chromeBeforeGig = null;
  }

  async function enterGigMode() {
    const op = ++gigOp;
    if (!gigMode) chromeBeforeGig = chromeShown;
    gigMode = true;
    chromeShown = true;
    entering += 1;
    try {
      await viewerEl?.requestFullscreen?.();
    } catch {
      // fullscreen denied or unavailable; gig mode still works windowed
    } finally {
      entering -= 1;
    }
    if (op !== gigOp) {
      // Superseded while fullscreen engaged: undo only if gig mode ended up off, since
      // a newer enter may have taken over.
      if (!gigMode && document.fullscreenElement === viewerEl) {
        document.exitFullscreen().catch(() => {});
      }
      return;
    }
    acquireWakeLock();
  }

  async function exitGigMode() {
    const op = ++gigOp;
    if (gigMode) leftGigMode();
    gigMode = false;
    if (document.fullscreenElement === viewerEl) {
      try {
        await document.exitFullscreen();
      } catch {
        // ignore
      }
    }
    // An enter that came in while fullscreen was closing holds the lock now.
    if (op !== gigOp) return;
    releaseWakeLock();
  }

  function toggleGigMode() {
    if (gigMode) exitGigMode();
    else enterGigMode();
  }

  function onFullscreenChange() {
    // The browser can drop fullscreen itself (Escape, an OS gesture); an exit
    // mid-request is ignored, leaving gig mode on windowed.
    if (entering > 0) return;
    if (gigMode && document.fullscreenElement !== viewerEl) {
      leftGigMode();
      gigMode = false;
      releaseWakeLock();
    }
  }

  function onVisibilityChange() {
    if (document.visibilityState !== "visible") return;
    refreshScore();
  }

  // Bumped by every write that replaces `score`, so an older refresh can't put back the row it replaced.
  let scoreWrites = 0;

  // The score as stored now: another tab may have restored or edited it while this
  // one was hidden. The player keys on id and file hash, so an unchanged file isn't reloaded.
  async function refreshScore() {
    if (demo || score == null) return;
    const wanted = score.id;
    const writes = scoreWrites;
    try {
      const fresh = await api.score(wanted);
      if (score?.id === wanted && writes === scoreWrites) score = fresh;
    } catch {
      // The row on screen stays; coming back to the tab asks again.
    }
  }

  function onKey(e) {
    // A keyboard user can't reach hidden controls, so Tab brings the stand's chrome up first.
    if (e.key === "Tab" && chromeConcealed) {
      chromeShown = true;
      flushSync();
      return;
    }
    const typing = isTypingTarget(e.target);
    if (walkKey(e, typing)) return;
    if (hasCommandModifier(e)) return; // don't hijack Ctrl+F / Cmd+F
    if (e.repeat) return; // OS key auto-repeat must not spam toggleGigMode
    // #92: Escape closes one thing per press, checked before the typing guard
    // since it is often pressed from inside the field it should close.
    if (e.key === "Escape") {
      if (gigMode) {
        e.preventDefault();
        exitGigMode();
      } else if (editingTags) {
        e.preventDefault();
        // Discards the draft (startTagEdit re-seeds from score.tags), as Cancel on a form does.
        editingTags = false;
      } else if (addingToSetlist) {
        e.preventDefault();
        addingToSetlist = false;
      } else if (lastSession && detail) {
        e.preventDefault();
        dismissDetail();
      }
      return;
    }
    if (typing) return;
    // The Practice tab is a page of figures, not something to perform from.
    if (shownTab === "practice") return;
    if (e.key === "f" || e.key === "F") {
      e.preventDefault();
      toggleGigMode();
    }
  }

  $effect(() => {
    return () => releaseWakeLock();
  });

  function openError(e) {
    if (e instanceof ApiError && e.status === 404) return { kind: "missing", detail: "" };
    if (e instanceof ApiError) return { kind: "refused", detail: e.message };
    return { kind: "unreachable", detail: e?.message ?? String(e) };
  }

  $effect(() => {
    if (demo || id == null) return;
    void scoreAsks;
    const wanted = id;
    let live = true;
    // The tag editor goes now (it would save its draft onto this score); the score
    // stays until the next arrives, so the staff pane is switched, not remounted.
    error = null;
    editError = "";
    editingTags = false;
    // Most scores are PDFs, so their view (and the PDF-only tabs' page) is fetched alongside.
    loadPart("compare").catch(() => {});
    const opening = untrack(() => tab);
    if (opening === "read" || opening === "proof") loadPart("pdf").catch(() => {});
    api
      .score(wanted)
      .then((s) => {
        if (!live) return;
        scoreWrites += 1;
        score = s;
      })
      .catch((e) => {
        if (live) error = openError(e);
      });
    return () => {
      live = false;
    };
  });

  // The setlist walk, re-read on every step and before each move so a member
  // removed since is stepped over.
  let walk = $state(null);
  let walkError = $state("");
  // Where this score last stood, so it can still be stepped on from after being removed (see walkStep).
  let lastPosition = $state(null);

  function adoptWalk(fresh) {
    walk = fresh;
    walkError = "";
    const index = fresh.scores.findIndex((m) => m.score.id === id);
    if (index >= 0) lastPosition = { id, index };
  }

  function walkFailed(e) {
    if (e instanceof ApiError && e.status === 404) {
      walk = null;
      walkError = "That setlist is gone.";
    } else {
      walkError = "Couldn't load the setlist.";
    }
  }

  $effect(() => {
    const wanted = setlist;
    void id;
    if (wanted == null) {
      walk = null;
      walkError = "";
      lastPosition = null;
      return;
    }
    let live = true;
    if (untrack(() => walk?.id) !== wanted) walk = null;
    api
      .setlist(wanted)
      .then((s) => {
        if (live) untrack(() => adoptWalk(s));
      })
      .catch((e) => {
        if (live) walkFailed(e);
      });
    return () => {
      live = false;
    };
  });

  let step = $derived(
    walk ? walkStep(walk.scores, id, lastPosition?.id === id ? lastPosition.index : null) : null,
  );

  // One step on (1) or back (-1), from the setlist as it stands now.
  let walking = false;
  async function walkTo(direction) {
    if (setlist == null || walking) return;
    const wanted = setlist;
    const from = id;
    walking = true;
    try {
      adoptWalk(await api.setlist(wanted));
    } catch (e) {
      walkFailed(e);
      if (!walk) return;
    } finally {
      walking = false;
    }
    if (setlist !== wanted || id !== from || !step) return;
    const target = direction > 0 ? step.next : step.prev;
    // A tab named in the URL goes along to the next piece.
    if (target) location.hash = tab ? folioHref(target.id, tab, wanted) : walkHref(wanted, target.id);
  }

  function walkTitle(target, skipped, which) {
    if (!target) return which === "next" ? "This is the last score you can open" : "This is the first score you can open";
    const over = skipped ? ` (skips ${skipped} that can't be opened)` : "";
    return `${which === "next" ? "Next" : "Previous"}: ${target.title}${over}`;
  }

  let walkPosition = $derived(
    step ? (step.index >= 0 ? `${step.index + 1} of ${step.total}` : "not in this setlist any more") : "",
  );

  // The walk in the gig HUDs: gig mode hides the header, and a stand tablet has no keyboard.
  let gigWalk = $derived(
    setlist != null && step
      ? {
          position: walkPosition,
          name: walk.name,
          next: step.next,
          prev: step.prev,
          onNext: () => walkTo(1),
          onPrev: () => walkTo(-1),
        }
      : null,
  );

  // Next and previous piece: brackets, since page-turn pedals send the other keys.
  // AltGr reports as Ctrl+Alt and Option as Alt, and layouts type brackets with both.
  function walkKey(e, typing) {
    if (setlist == null || typing || e.repeat) return false;
    if (e.key !== "]" && e.key !== "[") return false;
    // Cmd+[ is the browser's Back, so Meta is never taken. Ctrl only as part
    // of AltGr; Alt alone is how macOS and iPadOS layouts type a bracket.
    const altGraph = e.getModifierState?.("AltGraph") ?? false;
    if (e.metaKey || (e.ctrlKey && !altGraph)) return false;
    e.preventDefault();
    walkTo(e.key === "]" ? 1 : -1);
    return true;
  }

  // Closed on a move to another score, which it would otherwise go on adding.
  let addingToSetlist = $state(false);
  $effect(() => {
    void id;
    return () => (addingToSetlist = false);
  });

  // ------------------------------------------------------------- the folio
  // The view ScoreCompare reports; a bare score URL lands on that view's tab (lib/folio.js).
  let layout = $state(null);
  // The score id whose view is final; a bare-URL PDF turns side by side once a
  // transcription is found.
  let settledFor = $state(null);
  let displayOnly = $derived(!!score?.display_only && !demo);
  let shownTab = $derived(score && !demo ? currentTab(tab, score.file_type, layout, displayOnly) : null);
  // The view a URL tab asks for; null for the bare URL (the last chosen). A display-only PDF always shows its page.
  let askedView = $derived(displayOnly ? "pdf" : tab && shownTab ? layoutForTab(shownTab) : null);
  let viewShown = $derived(layout ?? askedView);

  // Once its view is known, the bare URL is renamed for that tab in place, so Back
  // returns to a URL that names it.
  $effect(() => {
    if (tab || demo || !score || score.id !== id || !shownTab) return;
    if (score.file_type === "pdf" && (layout == null || settledFor !== score.id)) return;
    // Only while the address is still this score's bare URL: anything else is a move not yet seen.
    const here = scoreRoute(location.hash);
    if (here?.id !== score.id || here.tab !== null) return;
    replaceHash(folioHref(score.id, shownTab, setlist));
  });

  // The page on the stand: a PDF's Read tab, and gig mode over a PDF from any view.
  let isStand = $derived(
    !demo &&
      score?.file_type === "pdf" &&
      shownTab !== "practice" &&
      (viewShown === "pdf" || (gigMode && viewShown === "side")),
  );

  // The stand's chrome (header, page arrows, strip, options) toggles on a middle
  // tap. It starts showing with a fine pointer, and bare on touch.
  const coarsePointer = typeof matchMedia === "function" && matchMedia("(pointer: coarse)").matches;
  let chromeShown = $state(!coarsePointer);
  // Play on a compact window works like the stand: the header floats over the staff and toggles on a tap.
  let compactPlay = $derived(compactWindow.current && shownTab === "play" && !gigMode && !demo);
  let concealable = $derived(isStand || compactPlay);
  let chromeConcealed = $derived(concealable && !chromeShown);
  // It opens with the header out of the way, whatever the pointer.
  $effect(() => {
    if (compactPlay) chromeShown = false;
  });

  // The chrome's switch for keyboard and screen reader: always present on the stand,
  // seen only when focused. Showing the chrome focuses its first control.
  function toggleChromeByKey() {
    chromeShown = !chromeShown;
    if (!chromeShown) return;
    flushSync();
    viewerEl?.querySelector(gigMode ? ".hud button" : ":scope > header .back")?.focus();
  }

  setContext(STAND, {
    get active() {
      return isStand;
    },
    get chrome() {
      return chromeShown;
    },
    toggleChrome() {
      chromeShown = !chromeShown;
    },
    showChrome() {
      chromeShown = true;
    },
    // Kept on the score so the Read tab reopens there after Practice.
    notePage(n) {
      if (score && !demo) score.last_page = n;
    },
  });

  // Measured, so the stand's first page starts below the header bar.
  let headerBar = $state(0);
  let headerHeight = $state(0);

  // The score's own count, until the marks are re-read on this page.
  let proofCount = $state(null);
  $effect(() => {
    void id;
    proofCount = null;
  });
  let toCheck = $derived(proofCount ?? score?.bars_to_check ?? 0);

  // The facts strip's "bars to check" links to the Proof tab, except on that tab.
  setContext(PLAY_FACTS, {
    get toCheck() {
      return score && !demo && shownTab !== "proof" && tabsFor(score.file_type, displayOnly).includes("proof") ? toCheck : 0;
    },
    get proofHref() {
      return score && !demo ? folioHref(score.id, "proof", setlist) : null;
    },
  });

  let folioTabs = $derived(
    score && !demo
      ? tabsFor(score.file_type, displayOnly).map((t) => ({
          id: t,
          label: TAB_LABELS[t],
          href: folioHref(score.id, t, setlist),
          count: t === "proof" ? toCheck : null,
          countLabel: `${toCheck} ${toCheck === 1 ? "bar" : "bars"} to check`,
          // Where the timer's time ends up: the piece's history.
          className: t === "practice" ? "history-link" : null,
        }))
      : [],
  );

  let backLink = $derived(
    setlist != null
      ? { href: setlistHref(setlist), label: walk?.name ?? "Setlist" }
      : { href: "#/", label: "Library" },
  );

  // The detail controls sit in a row opened on demand, so the folio head stays one line on the stand.
  let detailsOpen = $state(false);

  // Bumped per stored session, so the Practice tab re-reads its figures.
  let sessionsLogged = $state(0);

  // Gig mode belongs to the views of the score, not to its figures.
  $effect(() => {
    if (shownTab === "practice" && untrack(() => gigMode)) exitGigMode();
  });

  // #262: a native MusicXML score's edit is a source='edited' row shown through
  // TabViewer's `tex`; the file itself is never written.
  let staffEdit = $state(null);
  // "loading" until the lookup lands. On "error" an edited row may exist, so the
  // editor mustn't open seeded from the file.
  let staffEditState = $state("loading");
  let staffEditError = $state("");
  let revertingStaffEdit = $state(false);
  // Bumped by the retry button; besides the score id, the one thing the lookup effect tracks.
  let staffEditAttempt = $state(0);

  // A primitive, so the lookup doesn't refetch on every `score` reassignment.
  let staffScoreId = $derived(score && !demo && score.file_type === "musicxml" ? score.id : null);

  $effect(() => {
    const id = staffScoreId;
    // Tracked on purpose: pressing "Try again" re-runs this effect.
    void staffEditAttempt;
    let live = true;
    // No request without a row: Chromium logs the 404, failing the clean-console
    // specs. Untracked, so a save doesn't re-run this and close the editor.
    const mayHaveRow = untrack(() => id != null && score?.has_transcription === true);
    untrack(() => {
      staffEdit = null;
      staffEditError = "";
      staffEditState = mayHaveRow ? "loading" : "ready";
    });
    if (!mayHaveRow) return;
    api
      .transcription(id)
      .then((t) => {
        if (!live) return;
        // Only an edit is preferred over the file - see the note above.
        staffEdit = t?.source === "edited" ? t : null;
        staffEditState = "ready";
      })
      .catch((e) => {
        if (!live) return;
        staffEdit = null;
        if (e instanceof ApiError && e.status === 404) {
          // The row went away meanwhile (a revert elsewhere, a purge): the file it is.
          staffEditState = "ready";
          return;
        }
        // Any other failure isn't "no edit": an editor seeded from the file could
        // overwrite a stored edit, so `editable` stays off until a retry lands.
        staffEditError = e?.message ?? "Couldn't check whether this score has an edit stored.";
        staffEditState = "error";
      });
    return () => {
      live = false;
    };
  });

  // Retry by bumping the lookup effect's dependency, so there's one fetch path.
  function retryStaffEdit() {
    staffEditAttempt += 1;
  }

  // The note editor's save, as a source='edited' row. The #267 precondition is the
  // row's `updated_at`, adopted from the response so a second save isn't refused.
  async function saveStaffEdit(content, { overwrite = false } = {}) {
    let expected = staffEdit?.updated_at ?? null;
    if (overwrite) {
      // Chosen to replace what's stored: save on top of what's stored now, keeping
      // the precondition, so a third save landed since is refused rather than lost.
      const current = await currentStoredEdit();
      expected = current?.updated_at ?? null;
    }
    const res = await api.saveTranscription(score.id, content, expected);
    staffEdit = { ...res, content, source: "edited" };
  }

  /** The stored edit right now, or null (reverted, never edited, or only an extraction). */
  async function currentStoredEdit() {
    try {
      const t = await api.transcription(score.id);
      return t?.source === "edited" ? t : null;
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) return null;
      throw e;
    }
  }

  // "Load what is stored" beside a refused save: re-flows the row (or its absence)
  // through `staffEdit`, which TabViewer's edit session re-seeds from.
  async function reloadStaffEdit() {
    staffEdit = await currentStoredEdit();
  }

  // Asked before reverting, which deletes the edit for good; names unsaved note
  // edits when there are some, as a PDF's Revert to extracted does.
  const REVERT_STAFF_EDIT_QUESTION =
    "Throw away your edit of this score and show the file again? The edit can't be brought back.";
  const REVERT_STAFF_EDIT_UNSAVED_QUESTION =
    "Your note edits aren't saved. Show the file again and lose them along with the stored edit? " +
    "Neither can be brought back.";
  let staffNotesUnsaved = $state(false);

  function askRevertStaffEdit() {
    const question = staffNotesUnsaved ? REVERT_STAFF_EDIT_UNSAVED_QUESTION : REVERT_STAFF_EDIT_QUESTION;
    if (window.confirm(question)) revertStaffEdit();
  }

  // DELETE removes only the edited row; a native score has no extraction under it,
  // so the server's 404 is success here: the file is what shows.
  async function revertStaffEdit() {
    revertingStaffEdit = true;
    staffEditError = "";
    try {
      const t = await api.deleteTranscription(score.id);
      staffEdit = t?.source === "edited" ? t : null;
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) {
        staffEdit = null;
      } else {
        staffEditError = e?.message ?? "Couldn't throw that edit away.";
      }
    } finally {
      revertingStaffEdit = false;
    }
  }

  const PRACTICE_MIN_SECONDS = 10;

  let practiceStart = $state(null);
  let practiceElapsed = $state(0);
  let practiceInterval;
  let practiceScoreId = null;
  // Last tick, and time lost between ticks too far apart to be anything but a
  // suspended tab or sleeping device (see sessionChecks.js's PRACTICE_GAP_SECONDS).
  let practiceLastTick = 0;
  let practiceUnseenMs = 0;

  // The session just logged, for adding detail to: it is stored when the timer
  // stops and patched afterwards, so no form stands between and loses sessions.
  let lastSession = $state(null);
  let detail = $state(null);
  let savingDetail = $state(false);
  let detailError = $state("");
  // A session the server wouldn't take, shown until dismissed.
  let practiceError = $state("");

  function blankDetail() {
    return {
      rating: null,
      mode: "",
      from_bar: "",
      to_bar: "",
      tempo_bpm: "",
      target_tempo_bpm: "",
      note: "",
    };
  }

  const RATING_LABELS = {
    1: "rough",
    2: "getting there",
    3: "steady",
    4: "solid",
    5: "as I want it",
  };

  async function saveDetail() {
    if (!lastSession) return;
    savingDetail = true;
    detailError = "";
    try {
      await api.patchSession(lastSession.id, {
        rating: detail.rating,
        mode: detail.mode || null,
        from_bar: numberOrNull(detail.from_bar),
        to_bar: numberOrNull(detail.to_bar),
        tempo_bpm: numberOrNull(detail.tempo_bpm),
        target_tempo_bpm: numberOrNull(detail.target_tempo_bpm),
        note: detail.note.trim() || null,
      });
      lastSession = null;
      detail = null;
      sessionsLogged += 1;
    } catch (e) {
      detailError = e?.message ?? "Couldn't save that.";
    } finally {
      savingDetail = false;
    }
  }

  function dismissDetail() {
    // The session stays; closing only declines to say more, and mustn't read as losing it.
    lastSession = null;
    detail = null;
    detailError = "";
  }

  /** Count time since the last tick as unseen when it's too long for anything but a suspended or sleeping page. */
  function notePracticeGap(now) {
    const gap = now - practiceLastTick;
    if (gap > PRACTICE_GAP_SECONDS * 1000) practiceUnseenMs += gap;
    practiceLastTick = now;
  }

  function startPractice() {
    if (!score) return;
    practiceScoreId = score.id;
    practiceStart = Date.now();
    practiceElapsed = 0;
    practiceLastTick = practiceStart;
    practiceUnseenMs = 0;
    practiceInterval = setInterval(() => {
      const now = Date.now();
      notePracticeGap(now);
      practiceElapsed = Math.floor((now - practiceStart) / 1000);
    }, 1000);
  }

  // Gig mode hides the header's timer, so the gig HUDs show a running session.
  let practiceLabel = $derived(practiceStart != null ? clockLabel(practiceElapsed) : null);

  /** Store a stopped session; `leaving` (the page unloading) sends it by
   * sendBeacon, since the browser cancels a normal fetch. */
  function storePractice(scoreId, body, leaving, checkKey = null) {
    const url = api.practiceUrl(scoreId);
    if (leaving && navigator.sendBeacon) {
      // A check stashed for this session finds it on the next load instead.
      navigator.sendBeacon(url, new Blob([JSON.stringify(body)], { type: "application/json" }));
      return;
    }
    api
      .logPractice(scoreId, body)
      .then((result) => {
        if (checkKey && result?.session) attachSessionId(checkKey, result.session.id);
        // Only for the score still on screen; a flush from navigating away has nowhere to show it.
        if (result?.session && score?.id === scoreId) {
          lastSession = result.session;
          detail = blankDetail();
          sessionsLogged += 1;
        }
      })
      .catch((e) => {
        // Nothing was stored, so there is nothing to ask about.
        if (checkKey) settleCheck(checkKey);
        // Said, not swallowed: a timer that stops and stores nothing is the worst
        // failure here, and nothing else would show it.
        practiceError =
          `That session (${formatDuration(body.seconds)}) couldn't be saved: ` +
          `${e?.message ?? "the server did not answer"}.`;
      });
  }

  /** Stop the timer and store what it measured. Don't wire it to onclick: the
   * event would be taken as `leaving`. */
  function flushPractice(leaving = false) {
    if (practiceStart == null) return;
    const startedAt = practiceStart;
    const now = Date.now();
    // The last stretch too: a device stopped right after waking hasn't ticked since it slept.
    notePracticeGap(now);
    const { stored: seconds, check } = measureSession(
      (now - startedAt) / 1000,
      practiceUnseenMs / 1000,
    );
    const scoreId = practiceScoreId;
    clearInterval(practiceInterval);
    practiceStart = null;
    practiceElapsed = 0;
    practiceScoreId = null;
    if (seconds >= PRACTICE_MIN_SECONDS && scoreId != null) {
      practiceError = "";
      // The browser's day the timer started: 23:40 to 00:20 belongs to the earlier day and its week's goal.
      const localDate = localDay(startedAt);
      let checkKey = null;
      // Stashed before the write, so the question survives an unmount or a lost answer.
      if (check) {
        // Guarded: asking the question must never stop the session being stored.
        try {
          checkKey = `${scoreId}:${startedAt}`;
          const title = score?.id === scoreId ? score.title : null;
          stashCheck({ ...check, key: checkKey, id: null, scoreId, localDate, title, createdAt: now });
        } catch {
          checkKey = null;
        }
      }
      // One key whichever way it's sent, so a retried create whose answer was lost isn't logged twice.
      const body = { seconds, activity: "piece", local_date: localDate, client_key: newClientKey() };
      storePractice(scoreId, body, leaving, checkKey);
    }
  }

  // The session check holds its question during gig mode, or it would cover the
  // gig controls when fullscreen is refused.
  $effect(() => {
    setGigMode(gigMode);
    return () => setGigMode(false);
  });

  // A checked session trimmed or discarded app-wide: the detail panel mustn't
  // keep naming a length or row that's gone.
  $effect(() => {
    const onSettled = (event) => {
      const { id, seconds, deleted } = event.detail ?? {};
      if (lastSession?.id !== id) return;
      if (deleted) dismissDetail();
      else if (seconds != null) lastSession = { ...lastSession, seconds };
    };
    window.addEventListener(SESSION_SETTLED, onSettled);
    return () => window.removeEventListener(SESSION_SETTLED, onSettled);
  });

  // The route swaps `id` rather than remounting, so flush on a score change, and
  // dismiss what describes the previous score (#8).
  $effect(() => {
    void id;
    return () => {
      flushPractice();
      dismissDetail();
      tempoError = "";
    };
  });

  $effect(() => {
    const onLeave = () => flushPractice(true);
    window.addEventListener("beforeunload", onLeave);
    // pagehide too: a mobile browser backgrounding a tab fires only that.
    window.addEventListener("pagehide", onLeave);
    return () => {
      window.removeEventListener("beforeunload", onLeave);
      window.removeEventListener("pagehide", onLeave);
    };
  });

  // Every header field saves here. A failure is said beside the header and the
  // control reset to the server's value; a reply for a score no longer open is dropped.
  async function patchScore(body, restore = () => {}) {
    const id = score.id;
    try {
      const updated = await api.patch(id, body);
      if (score?.id !== id) return false;
      scoreWrites += 1;
      score = updated;
      editError = "";
      return true;
    } catch (e) {
      if (score?.id !== id) return false;
      editError = e?.message ?? "Couldn't save that.";
      restore();
      return false;
    }
  }

  function setKind(ev) {
    return patchScore({ content_kind: ev.target.value }, () => (ev.target.value = score.content_kind));
  }

  // Mirrors the server's ranges (api_models MIN/MAX_KEY_FIFTHS, MIN/MAX_DIFFICULTY).
  // Fifths 0 gets its own wording: "no key signature" would read as unset.
  function keyOptionLabel(fifths) {
    return fifths === 0 ? "No sharps or flats (0)" : keySignatureLabel(fifths);
  }

  const KEY_OPTIONS = [
    ["", "Key: unset"],
    ...Array.from({ length: 15 }, (_, i) => i - 7).map((fifths) => [
      String(fifths),
      keyOptionLabel(fifths),
    ]),
  ];
  const DIFFICULTY_OPTIONS = [
    ["", "Difficulty: unset"],
    ...[1, 2, 3, 4, 5].map((n) => [String(n), "★".repeat(n) + "☆".repeat(5 - n)]),
  ];

  // Each clears to `null` from an empty input (see ScorePatch): the way to remove a
  // wrong entry, or a key the extractor filled in.
  function setKey(ev) {
    const v = ev.target.value;
    return patchScore({ key: v === "" ? null : Number(v) }, () => (ev.target.value = score.key ?? ""));
  }

  function setDifficulty(ev) {
    const v = ev.target.value;
    return patchScore(
      { difficulty: v === "" ? null : Number(v) },
      () => (ev.target.value = score.difficulty ?? ""),
    );
  }

  // Mirrors api_models.MIN_TEMPO_BPM / MAX_TEMPO_BPM. A number input's min/max
  // don't stop typing 500, so it's checked here before sending.
  const MIN_TEMPO_BPM = 20;
  const MAX_TEMPO_BPM = 400;

  async function setTempo(ev) {
    // numberOrNull rounds (76.5 saves as 77), as a session's tempo_bpm does, rather
    // than sending a value the server refuses as not whole.
    const value = numberOrNull(ev.target.value);
    if (value !== null && (value < MIN_TEMPO_BPM || value > MAX_TEMPO_BPM)) {
      // Refused before sending and the box reset to the server's value. Via
      // ev.target.value: the input isn't bound to `score.tempo`.
      tempoError = `Tempo must be between ${MIN_TEMPO_BPM} and ${MAX_TEMPO_BPM} - it has not been changed.`;
      ev.target.value = score.tempo ?? "";
      return;
    }
    try {
      const updated = await api.patch(score.id, { tempo: value });
      scoreWrites += 1;
      score = updated;
      tempoError = "";
    } catch (e) {
      // Reaching here means the mirrored bounds disagree with the server's: report it
      // like any failed patch and reset the box.
      tempoError = e?.message ?? "Couldn't save that.";
      ev.target.value = score.tempo ?? "";
    }
  }

  function toggleFavorite() {
    return patchScore({ favorite: !score.favorite });
  }

  const DISCARD_EDITS_QUESTION =
    "This score's transcription has your own edits. Stop transcribing it and throw the " +
    "transcription and your edits away? They can't be brought back.";

  // Marking removes the transcription; the server refuses when that would take a
  // hand edit, and the question is asked then.
  async function setDisplayOnly(ev) {
    const on = ev.target.checked;
    const restore = () => (ev.target.checked = !!score.display_only);
    const id = score.id;
    let updated;
    try {
      updated = await api.patch(id, { display_only: on });
    } catch (e) {
      if (score?.id !== id) return;
      if (e?.status !== 409 || e.detail?.error !== "has_edited_transcription") {
        editError = e?.message ?? "Couldn't save that.";
        return restore();
      }
      if (!window.confirm(DISCARD_EDITS_QUESTION)) return restore();
      return patchScore({ display_only: true, discard_edits: true }, restore);
    }
    if (score?.id !== id) return;
    scoreWrites += 1;
    score = updated;
    editError = "";
  }

  function startTagEdit() {
    tagsDraft = score.tags.join(", ");
    editingTags = true;
  }

  async function saveTags() {
    // A refused save keeps the editor open with what was typed.
    if (await patchScore({ tags: tagsDraft.split(",").map((t) => t.trim()).filter(Boolean) })) {
      editingTags = false;
    }
  }
</script>

<svelte:window onkeydown={onKey} onfullscreenchange={onFullscreenChange} onvisibilitychange={onVisibilityChange} />

{#snippet walkSteps()}
  {#if setlist != null && step}
    <!-- "2 of 5" counts every member, as the setlist page numbers them; next and
         previous step over the ones that can't be opened. -->
    <nav class="setlist-walk" aria-label="Setlist" data-setlist-id={setlist}>
      <button
        class="walk-prev"
        disabled={!step.prev}
        onclick={() => walkTo(-1)}
        title={walkTitle(step.prev, step.skippedPrev, "prev")}
        aria-label="Previous score"
        aria-keyshortcuts="["
      >
        <Icon name="chevron-left" size={20} />
      </button>
      <span class="walk-position">
        {walkPosition}
        <span class="walk-name">· {walk.name}</span>
      </span>
      <button
        class="walk-next"
        disabled={!step.next}
        onclick={() => walkTo(1)}
        title={walkTitle(step.next, step.skippedNext, "next")}
        aria-label="Next score"
        aria-keyshortcuts="]"
      >
        <Icon name="chevron-right" size={20} />
      </button>
    </nav>
  {:else if setlist != null && walkError}
    <span class="walk-position">{walkError}</span>
  {/if}
{/snippet}

{#snippet headerActions()}
  <button
    class="timer"
    class:on={practiceStart != null}
    disabled={trashed && practiceStart == null}
    onclick={() => (practiceStart != null ? flushPractice() : startPractice())}
    title={practiceStart != null ? "Stop practice timer" : "Start practice timer"}
  >
    {#if practiceStart != null}
      <i class="timer-dot" aria-hidden="true"></i>
      <span class="timer-time">{clockLabel(practiceElapsed)}</span>
      <Icon name="stop" size={16} />
    {:else}
      <Icon name="play" size={16} />
      <span>Timer</span>
    {/if}
  </button>
  {#if !isStand && shownTab !== "practice"}
    <!-- On the stand this is one of the stand's own options. -->
    <button
      class="perform"
      onclick={enterGigMode}
      title="Perform: full screen, and the screen kept on (F)"
      aria-keyshortcuts="f"
    >
      <Icon name="maximize" size={18} />
      <span class="perform-label">Perform</span>
    </button>
  {/if}
  <button
    class="details-toggle"
    class:on={detailsOpen}
    onclick={() => (detailsOpen = !detailsOpen)}
    aria-expanded={detailsOpen}
    aria-controls="piece-details"
    aria-label="Score details"
    title="Score details: favourite, tags, kind, key, difficulty and tempo"
  >
    <Icon name="info" size={20} />
  </button>
{/snippet}

{#snippet pieceDetails()}
  {#if detailsOpen}
    <div class="controls" id="piece-details">
      <button
        class="fav"
        class:on={score.favorite}
        onclick={toggleFavorite}
        disabled={trashed}
        aria-pressed={score.favorite}
        aria-label="Favourite"
        title={score.favorite ? "A favourite" : "Mark as a favourite"}
      >
        <Icon name="star" size={18} />
      </button>
      {#if editingTags}
        <input
          class="tags-input"
          bind:value={tagsDraft}
          placeholder="tag, another tag"
          onkeydown={(e) => e.key === "Enter" && saveTags()}
        />
        <button onclick={saveTags}>Save</button>
      {:else}
        <button class="tags" onclick={startTagEdit} disabled={trashed}>
          {score.tags.length ? score.tags.join(" · ") : "+ tags"}
        </button>
      {/if}
      <select value={score.content_kind} onchange={setKind} disabled={trashed} title="Content type">
        <option value="unknown">unsorted</option>
        <option value="notation">notation</option>
        <option value="tab">tab</option>
        <option value="both">notation + tab</option>
      </select>
      <select
        class="key-select"
        value={score.key === null || score.key === undefined ? "" : String(score.key)}
        onchange={setKey}
        disabled={trashed}
        title="Key signature - filled in from a transcription's decoded key when one is transcribed, or set by hand"
      >
        {#each KEY_OPTIONS as [value, label]}
          <option {value}>{label}</option>
        {/each}
      </select>
      <select
        class="difficulty-select"
        value={score.difficulty === null || score.difficulty === undefined ? "" : String(score.difficulty)}
        onchange={setDifficulty}
        disabled={trashed}
        title="How hard this score is - nothing here infers one, so it is always set by hand"
      >
        {#each DIFFICULTY_OPTIONS as [value, label]}
          <option {value}>{label}</option>
        {/each}
      </select>
      <label class="tempo-field">
        <input
          class="tempo-input"
          type="number"
          min={MIN_TEMPO_BPM}
          max={MAX_TEMPO_BPM}
          placeholder="—"
          value={score.tempo ?? ""}
          onchange={setTempo}
          disabled={trashed}
          title="Tempo (manual - the decoder's own reading has no confidence figure to trust)"
        />
        <span>bpm</span>
      </label>
      {#if score.file_type === "pdf"}
        <label
          class="display-only-field"
          title="Show this PDF as its pages and never transcribe it. Any transcription it has is removed."
        >
          <input type="checkbox" checked={!!score.display_only} onchange={setDisplayOnly} disabled={trashed} />
          <span>Don't transcribe this PDF</span>
        </label>
      {/if}
      <button
        class="add-to-setlist-open"
        class:on={addingToSetlist}
        onclick={() => (addingToSetlist = !addingToSetlist)}
        disabled={trashed}
        title="Add this score to a setlist"
      >
        <Icon name="setlists" size={18} />
        Add to setlist
      </button>
    </div>
  {/if}
{/snippet}

<!-- The folio is the main landmark, except on Practice, whose ScoreProgress is its own <main>. -->
<svelte:element
  this={shownTab === "practice" ? "div" : "main"}
  class="viewer"
  class:stand={isStand}
  data-theme={isStand ? standLook.theme : undefined}
  style:--stand-top={isStand && !gigMode ? `${headerBar}px` : null}
  style:--stand-header={isStand && !gigMode ? `${headerHeight}px` : null}
  bind:this={viewerEl}
>
  {#if concealable}
    <button class="chrome-toggle" onclick={toggleChromeByKey} aria-expanded={chromeShown}>
      {chromeShown ? "Hide controls" : "Show controls"}
    </button>
  {/if}
  {#if !gigMode}
    {#if demo}
      <FolioHeader back={{ href: "#/", label: "Library" }} title="Notation & Tab Demo" subtitle="bundled sample" />
    {:else}
      <FolioHeader
        back={backLink}
        title={score?.title ?? ""}
        subtitle={score ? [score.composer, score.source].filter(Boolean).join(" · ") : ""}
        tabs={folioTabs}
        current={shownTab}
        floating={concealable}
        concealed={chromeConcealed}
        bind:barHeight={headerBar}
        bind:height={headerHeight}
        walk={setlist != null ? walkSteps : null}
        actions={score ? headerActions : null}
        details={score ? pieceDetails : null}
      />
    {/if}
  {/if}

  <!-- The header's passing notices: an opened panel, an unsaved edit or session,
       the session just logged. Over the page on the stand, above it elsewhere. -->
  {#if !gigMode && !demo}
    <div class="folio-notices" class:floating={concealable} class:concealed={chromeConcealed}>
      {#if addingToSetlist && score}
        <section class="add-to-setlist-panel">
          <AddToSetlist scoreIds={[score.id]} onDone={() => (addingToSetlist = false)} />
        </section>
      {/if}

      {#if practiceError}
        <p class="practice-error" role="status">
          {practiceError}
          <button class="dismiss" onclick={() => (practiceError = "")}>Dismiss</button>
        </p>
      {/if}

      {#if tempoError}
        <p class="tempo-error" role="status">
          {tempoError}
          <button class="dismiss" onclick={() => (tempoError = "")}>Dismiss</button>
        </p>
      {/if}

      {#if editError}
        <p class="edit-error" role="status">
          {editError}
          <button class="dismiss" onclick={() => (editError = "")}>Dismiss</button>
        </p>
      {/if}

      {#if trashed && shownTab !== "practice"}
        <p class="trash-notice" role="status">
          This score is in the trash. You can read and play it, but practice on it is not recorded and
          nothing about it can be changed until it is put back from the trash.
        </p>
      {/if}

      {#if lastSession && detail}
        <!-- Every field optional; closing keeps the session exactly as logged. -->
        <section class="session-detail" data-session={lastSession.id}>
          <div class="detail-head">
            <span class="detail-title">
              Logged {formatDuration(lastSession.seconds)} on {lastSession.local_date}
            </span>
            <button class="close-detail" onclick={dismissDetail} title="Close" aria-label="Close">
              <Icon name="x" size={18} />
            </button>
          </div>

          <div class="detail-row">
            <span class="detail-label">How it went</span>
            {#each [1, 2, 3, 4, 5] as value}
              <button
                class="rating"
                class:on={detail.rating === value}
                data-rating={value}
                title={RATING_LABELS[value]}
                aria-pressed={detail.rating === value}
                onclick={() => (detail.rating = detail.rating === value ? null : value)}
              >
                {value}
              </button>
            {/each}
            <span class="detail-hint">
              {detail.rating ? RATING_LABELS[detail.rating] : "optional"}
            </span>
          </div>

          <div class="detail-row">
            <select bind:value={detail.mode} class="detail-mode" title="What kind of work">
              <option value="">unstated</option>
              <option value="section">section work</option>
              <option value="run_through">run-through</option>
            </select>
            <span class="detail-label">bars</span>
            <input class="detail-bar" type="number" min="1" placeholder="from" bind:value={detail.from_bar} />
            <input class="detail-bar" type="number" min="1" placeholder="to" bind:value={detail.to_bar} />
            <span class="detail-label">tempo</span>
            <input class="detail-tempo" type="number" min="20" max="400" placeholder="bpm" bind:value={detail.tempo_bpm} />
            <span class="detail-label">aiming at</span>
            <input
              class="detail-target-tempo"
              type="number"
              min="20"
              max="400"
              placeholder="bpm"
              bind:value={detail.target_tempo_bpm}
            />
          </div>

          <div class="detail-row">
            <input
              class="detail-note"
              type="text"
              maxlength="2000"
              placeholder="what to pick up next time"
              bind:value={detail.note}
            />
            <button class="save-detail primary" onclick={saveDetail} disabled={savingDetail}>
              {savingDetail ? "Saving…" : "Save"}
            </button>
          </div>

          {#if detailError}
            <p class="detail-hint">{detailError}</p>
          {/if}
        </section>
      {/if}
    </div>
  {/if}

  {#if error}
    <div class="error" role="alert" data-error={error.kind}>
      <!-- The page's heading while there is no score title to be it. -->
      <svelte:element this={score ? "p" : "h1"} class="error-what">
        {#if error.kind === "missing"}
          This score isn't in your library any more.
        {:else}
          {error.kind === "unreachable" ? "Couldn't reach Fermata." : "Couldn't open this score."}
        {/if}
      </svelte:element>
      {#if error.kind === "missing"}
        <a class="error-action" href="#/">Go to the library</a>
      {:else}
        {#if error.detail}<p class="error-detail">{error.detail}</p>{/if}
        <button class="error-action" onclick={() => scoreAsks++}>Try again</button>
      {/if}
    </div>
  {:else if demo}
    {#key partRetries}
      {#await loadPart("staff") then TabViewer}
        <TabViewer demo={true} {gigMode} onToggleGig={toggleGigMode} />
      {:catch}
        <PartError onRetry={() => partRetries++} />
      {/await}
    {/key}
  {:else if score}
    {#if shownTab === "practice"}
      {#key sessionsLogged}
        <ScoreProgress id={score.id} />
      {/key}
    {:else if score.file_type === "pdf"}
      <!-- Redrawn when the mark changes: marking drops the transcription the views hold. -->
      {#key `${partRetries}:${displayOnly}`}
      {#await loadPart("compare") then ScoreCompare}
      <ScoreCompare
        {score}
        {trashed}
        {gigMode}
        setlistWalk={gigWalk}
        onToggleGig={toggleGigMode}
        {practiceLabel}
        onStopPractice={() => flushPractice()}
        onPatchScore={patchScore}
        view={askedView}
        onLayout={(l, settled) => {
          layout = l;
          settledFor = settled ? untrack(() => score?.id) : null;
        }}
        onProofCount={(n) => (proofCount = n)}
      />
      {:catch}
        <PartError onRetry={() => partRetries++} />
      {/await}
      {/key}
    {:else}
      <!-- Which document is on screen (#262), stated both ways so "no line" never
           means both "the file" and "not looked up yet". -->
      {#if !gigMode && staffScoreId != null && staffEditState !== "loading"}
        <div class="staff-source" data-staff-source={staffEditState === "error" ? "unknown" : staffEdit ? "edited" : "file"}>
          {#if staffEditState === "error"}
            <!-- Not dressed up as either: the staff draws the file, but this page doesn't
                 know it's the right document, so the editor stays shut. -->
            <span class="staff-source-what">Couldn't tell whether this score has an edit stored.</span>
            <span class="staff-source-error">{staffEditError}</span>
            <button class="staff-source-retry" onclick={retryStaffEdit}>Try again</button>
          {:else if staffEdit}
            <span class="staff-source-what">Showing your edit of this score.</span>
            <span class="staff-source-why">
              The file in your library is untouched — the edit is stored alongside it.
            </span>
            <button
              class="staff-source-revert"
              onclick={askRevertStaffEdit}
              disabled={revertingStaffEdit || trashed}
            >
              {revertingStaffEdit ? "Throwing it away…" : "Revert to the file"}
            </button>
            {#if staffEditError}
              <span class="staff-source-error">{staffEditError}</span>
            {/if}
          {:else}
            <span class="staff-source-what">Showing the file as it is in your library.</span>
            {#if staffEditError}
              <span class="staff-source-error">{staffEditError}</span>
            {/if}
          {/if}
        </div>
      {/if}
      {#key partRetries}
      {#await loadPart("staff") then TabViewer}
      <TabViewer
        {score}
        tex={staffEdit?.content ?? null}
        format={staffEdit?.format ?? "musicxml"}
        staffSource={staffEdit ? "edited" : "file"}
        editable={staffScoreId != null && staffEditState === "ready" && !trashed}
        onSaveEdit={staffScoreId != null ? saveStaffEdit : null}
        onReloadEdit={staffScoreId != null ? reloadStaffEdit : null}
        onUnsavedChange={(unsaved) => (staffNotesUnsaved = unsaved)}
        {gigMode}
        setlistWalk={gigWalk}
        onToggleGig={toggleGigMode}
        {practiceLabel}
        onStopPractice={() => flushPractice()}
      />
      {:catch}
        <PartError onRetry={() => partRetries++} />
      {/await}
      {/key}
    {/if}
  {/if}
</svelte:element>

<style>
  .viewer {
    position: relative;
    display: flex;
    flex-direction: column;
    height: 100vh;
    /* Clear of a notch or rounded corner, windowed and fullscreen; the HUDs lift
       themselves clear of the home indicator. */
    padding: env(safe-area-inset-top) env(safe-area-inset-right) 0 env(safe-area-inset-left);
    background: var(--bg);
    color: var(--ink);
  }

  @supports (height: 100dvh) {
    .viewer {
      height: 100dvh;
    }
  }

  /* Out of sight until the keyboard reaches it, and then over the page. */
  .chrome-toggle {
    position: absolute;
    z-index: 8;
    top: calc(env(safe-area-inset-top) + var(--space-2));
    left: var(--space-2);
    width: 1px;
    height: 1px;
    padding: 0;
    border: 0;
    overflow: hidden;
    clip-path: inset(50%);
    white-space: nowrap;
  }

  .chrome-toggle:focus {
    width: auto;
    height: var(--target-sm);
    padding: 0 var(--space-4);
    clip-path: none;
    border-radius: var(--radius-pill);
    background: var(--accent);
    color: var(--ink-on-accent);
    font: var(--weight-semibold) var(--text-sm) / 1 var(--font-ui);
    outline: 2px solid var(--focus-ring);
    outline-offset: 2px;
  }


  .setlist-walk {
    flex: none;
    display: flex;
    align-items: center;
    gap: 2px;
    white-space: nowrap;
  }

  .setlist-walk button {
    display: inline-grid;
    place-items: center;
    width: var(--target-sm);
    height: var(--target-sm);
    padding: 0;
    border-radius: var(--radius-sm);
    border: 1px solid transparent;
    background: transparent;
    color: var(--ink-dim);
  }

  .setlist-walk button:hover:not(:disabled) {
    color: var(--ink);
    border-color: var(--control-line);
  }

  .setlist-walk button:disabled {
    opacity: 0.4;
    cursor: default;
  }

  .walk-position {
    color: var(--ink-dim);
    font-size: var(--text-sm);
    font-weight: var(--weight-semibold);
    font-variant-numeric: var(--figures-readout);
    white-space: nowrap;
  }

  .walk-name {
    font-weight: var(--weight-medium);
  }

  /* A phone: the walk takes a line of its own under the piece. */
  @media (max-width: 599px) {
    .setlist-walk {
      order: 5;
      flex-basis: 100%;
      justify-content: center;
    }
  }

  .timer {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
    height: var(--target-sm);
    padding: 0 var(--space-4) 0 var(--space-3);
    border-radius: var(--radius-pill);
    border: 1px solid var(--control-line);
    background: var(--surface);
    color: var(--ink);
    font: var(--weight-semibold) var(--text-sm) / 1 var(--font-ui);
    white-space: nowrap;
  }

  .timer.on {
    padding-right: var(--space-3);
    border-color: var(--accent-line);
  }

  .timer-dot {
    width: 9px;
    height: 9px;
    border-radius: 50%;
    background: var(--accent);
  }

  .timer-time {
    min-width: 3.2em;
    font-size: var(--text-md);
    font-weight: var(--weight-bold);
    font-variant-numeric: var(--figures-readout);
  }

  .perform,
  .details-toggle {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: var(--space-2);
    height: var(--target-sm);
    min-width: var(--target-sm);
    padding: 0 var(--space-3);
    border-radius: var(--radius-md);
    border: 1px solid transparent;
    background: transparent;
    color: var(--ink-dim);
    font: var(--weight-semibold) var(--text-sm) / 1 var(--font-ui);
  }

  .details-toggle {
    padding: 0;
  }

  .perform:hover,
  .details-toggle:hover {
    color: var(--ink);
    border-color: var(--control-line);
  }

  .details-toggle.on {
    background: var(--chip-on-bg);
    border-color: var(--chip-on-line);
    color: var(--chip-on-ink);
  }

  @media (max-width: 599px) {
    .perform-label {
      position: absolute;
      width: 1px;
      height: 1px;
      overflow: hidden;
      clip-path: inset(50%);
      white-space: nowrap;
    }

    .timer {
      padding: 0 var(--space-3);
    }
  }

  /* Wraps rather than shrinks, so nothing is squeezed out of reach. */
  .controls {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
    padding: var(--space-2) var(--space-4) var(--space-3);
    border-top: 1px solid var(--line-soft);
  }

  .controls button,
  .controls select,
  .controls input {
    height: var(--target-sm);
    border-radius: var(--radius-sm);
    border-color: var(--control-line);
  }

  .controls button {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    background: transparent;
    color: var(--ink-dim);
  }

  .controls button:hover:not(:disabled) {
    color: var(--ink);
  }

  .controls button:disabled,
  .controls select:disabled,
  .controls input:disabled {
    opacity: 0.5;
    cursor: default;
  }

  .fav {
    width: var(--target-sm);
    justify-content: center;
    padding: 0;
  }

  .fav.on,
  .add-to-setlist-open.on {
    background: var(--chip-on-bg);
    border-color: var(--chip-on-line);
    color: var(--chip-on-ink);
  }

  .fav.on :global(svg) {
    fill: currentColor;
  }

  .tags {
    max-width: 18rem;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .tags-input {
    width: 220px;
  }

  .tempo-field {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    color: var(--ink-dim);
    font-size: var(--text-sm);
  }

  .tempo-input {
    width: 4.5em;
  }

  .display-only-field {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    color: var(--ink-dim);
    font-size: var(--text-sm);
  }

  .controls .display-only-field input {
    height: auto;
    accent-color: var(--accent);
  }


  .folio-notices {
    flex: none;
    display: flex;
    flex-direction: column;
  }

  .folio-notices:empty {
    display: none;
  }

  /* On the stand: cards over the page under the header, hidden with the chrome. */
  .folio-notices.floating {
    position: absolute;
    z-index: 5;
    top: calc(var(--stand-header, 0px) + var(--space-2));
    right: var(--space-4);
    left: var(--space-4);
    max-width: 40rem;
    margin-left: auto;
    gap: var(--space-2);
  }

  .folio-notices.floating.concealed {
    visibility: hidden;
  }

  .folio-notices > * {
    margin: 0;
    padding: var(--space-3) var(--space-4);
    background: var(--bg-raised);
    border-bottom: 1px solid var(--line-soft);
  }

  .folio-notices.floating > * {
    border: 1px solid var(--line);
    border-radius: var(--radius-lg);
    box-shadow: var(--shadow-popover-strong);
  }

  .add-to-setlist-panel {
    max-width: 32rem;
  }

  .folio-notices.floating .add-to-setlist-panel {
    max-width: none;
  }

  /* This one is a failure (a session that didn't save), so it may look like one. */
  .practice-error,
  .tempo-error,
  .edit-error,
  .trash-notice {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: var(--space-3);
    font-size: var(--text-sm);
    color: var(--danger);
  }

  .trash-notice {
    color: var(--ink-dim);
  }

  .dismiss {
    background: transparent;
    border-color: var(--control-line);
    color: var(--ink-dim);
  }

  /* Not an alert: a session was recorded. */
  .session-detail {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
  }

  .detail-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-3);
  }

  .detail-title {
    font-family: var(--font-display);
    font-size: var(--text-lg);
    font-variant-numeric: var(--figures-readout);
  }

  .close-detail {
    display: inline-grid;
    place-items: center;
    width: var(--target-sm);
    height: var(--target-sm);
    padding: 0;
    background: transparent;
    border-color: transparent;
    color: var(--ink-dim);
  }

  .close-detail:hover {
    border-color: var(--control-line);
    color: var(--ink);
  }

  .detail-row {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    flex-wrap: wrap;
  }

  .detail-label,
  .detail-hint {
    font-size: var(--text-sm);
    color: var(--ink-dim);
  }

  .rating {
    width: var(--target-sm);
    height: var(--target-sm);
    padding: 0;
    border-color: var(--control-line);
    font-weight: var(--weight-semibold);
    font-variant-numeric: var(--figures-readout);
  }

  .rating.on {
    background: var(--chip-on-bg);
    border-color: var(--chip-on-line);
    color: var(--chip-on-ink);
  }

  .detail-bar,
  .detail-tempo,
  .detail-target-tempo {
    width: 76px;
  }

  .detail-note {
    flex: 1;
    min-width: 200px;
  }

  .error {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: var(--space-3);
    margin: 60px var(--space-4) 0;
    text-align: center;
  }

  .error-what {
    margin: 0;
    font-size: var(--text-lg);
    font-weight: 400;
  }

  .error-detail {
    color: var(--ink-dim);
    font-size: var(--text-sm);
  }

  /* Says which document is drawn (#262). flex-shrink: 0 so the staff can't
     squeeze it to nothing; it wraps instead (#106). */
  .staff-source {
    display: flex;
    flex-wrap: wrap;
    align-items: baseline;
    gap: 8px;
    flex-shrink: 0;
    padding: 6px 16px;
    border-bottom: 1px solid var(--line-soft);
    background: var(--bg-raised);
    font-size: 13px;
  }

  .staff-source-what {
    color: var(--ink);
  }

  .staff-source-why {
    color: var(--ink-dim);
  }

  .staff-source-error {
    color: var(--danger);
  }

  /* Plain: offered beside the failure it undoes, not competing with the score. */
  .staff-source-retry {
    font-size: 13px;
  }
</style>
