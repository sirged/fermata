<script>
  // Practice: the week planned and the weeks had. Nothing is styled as an error
  // (no --danger here, which a test checks) and nothing compares weeks.
  import { onDestroy, tick, untrack } from "svelte";
  import { api, newClientKey } from "./api.js";
  import Metronome from "./Metronome.svelte";
  import {
    ACTIVITY_LABELS,
    activityLabel,
    dayBars,
    dayDate,
    formatDuration,
    goalScopeLabel,
    goalStatements,
    localDay,
    periodLabel,
    formatDays,
    formatMinutes,
    modeLabel,
    periodStatement,
    presetLabel,
    rangeLabel,
    sessionSubject,
    tempoLabel,
    timeLeftStatement,
    uncountableStatement,
  } from "./practice.js";
  import {
    PRACTICE_GAP_SECONDS,
    PRACTICE_LONG_SECONDS,
    SESSION_SETTLED,
    measureSession,
    settleChecksForSession,
  } from "./sessionChecks.js";
  import {
    MAX_BACKDATE_DAYS,
    UNSAVED_CHANGED,
    dropUnsaved,
    forgetLetGo,
    keepUnsaved,
    letGoCounts,
    sending,
    unsavedSessions,
  } from "./unsaved-sessions.js";
  import { holdAwake } from "./wake-lock.js";
  import { clockLabel } from "./format.js";
  import { scoreHref } from "./folio.js";
  import { numberOrNull } from "./numbers.js";
  import Button from "./ui/Button.svelte";
  import Card from "./ui/Card.svelte";
  import Chip from "./ui/Chip.svelte";
  import Icon from "./ui/Icon.svelte";
  import Segmented from "./ui/Segmented.svelte";
  import Sheet from "./ui/Sheet.svelte";

  const REVIEW_WEEKS = 8;
  const HISTORY_DAYS = 90;

  const TABS = [
    { id: "today", label: "Today", href: "#/practice" },
    { id: "goals", label: "Goals", href: "#/practice/goals" },
    { id: "history", label: "History", href: "#/practice/history" },
    { id: "reviews", label: "Reviews", href: "#/practice/reviews" },
  ];

  function tabFromHash(hash) {
    const name = /^#\/practice\/([a-z]+)/.exec(hash)?.[1];
    return TABS.some((t) => t.id === name) ? name : "today";
  }

  // From the address, so App.svelte keeps one route and a tab change doesn't
  // remount the page (a running session keeps going).
  let tab = $state(tabFromHash(location.hash));
  $effect(() => {
    const follow = () => (tab = tabFromHash(location.hash));
    window.addEventListener("hashchange", follow);
    return () => window.removeEventListener("hashchange", follow);
  });

  // The browser's date, re-read on every refresh so a page left open overnight
  // asks about today; not while a goal form is open, which it would change under.
  let today = $state(localDay());

  let current = $state(null);
  let review = $state(null);
  let history = $state(null);
  // A rolling last 7 days, not the calendar "This week", which can name a
  // different span near a week boundary.
  let summary = $state(null);
  let scores = $state([]);
  let sessions = $state([]);
  // Drill scopes, so a session's preset_id shows as its saved name.
  let presets = $state([]);
  // Sessions ever logged: history stops at 90 days, so "nothing logged yet"
  // can't be judged from it.
  let sessionsEver = $state(0);
  let loading = $state(true);
  let error = $state("");

  // The goal form, to set a first goal or adjust one; a sheet over the tab that opened it.
  let editing = $state(false);
  let form = $state(blankForm());
  let saving = $state(false);

  // Drafts keyed by goal id, so several weeks can be written about at once.
  let reflections = $state({});

  // Practice that is not a piece: timed here, or logged afterwards.
  let otherActivity = $state("technique");
  let otherMinutes = $state(15);
  let otherNote = $state("");
  let logging = $state(false);

  // A click while working through a goal, pre-filled from the page's one known tempo.
  let metronomeOn = $state(false);

  // The last session's target tempo, else the tempo reached. Derived because
  // sessions arrive late; Metronome.svelte adopts a late pre-fill.
  const practisedTempo = $derived.by(() => {
    for (const session of sessions ?? []) {
      const t = session.target_tempo_bpm ?? session.tempo_bpm;
      if (Number.isFinite(t) && t > 0) return t;
    }
    return null;
  });

  function blankForm() {
    return {
      id: null,
      target_days: 4,
      use_days: true,
      target_minutes: 150,
      use_minutes: true,
      scope: "all",
      score_id: null,
      activity: "technique",
      intent: "",
    };
  }

  async function refresh() {
    error = "";
    if (!editing) today = localDay();
    try {
      const [nextCurrent, nextReview, nextHistory, nextSummary, nextScores, nextEver] =
        await Promise.all([
          api.currentGoal(today),
          api.practiceReview(REVIEW_WEEKS, today),
          api.practiceHistory(HISTORY_DAYS, today),
          api.practiceSummary(today),
          api.scores(),
          api.sessions({ limit: 1 }),
        ]);
      sessionsEver = nextEver.total;
      current = nextCurrent;
      review = nextReview;
      history = nextHistory;
      summary = nextSummary;
      scores = nextScores;
      // Not awaited: presets only name scopes, and a failure mustn't blank the history.
      api.trainerPresets()
        .then((nextPresets) => {
          presets = nextPresets;
        })
        .catch(() => {
          presets = [];
        });
      // After the first call: the server decides which seven days "this week" is.
      const shown = nextCurrent.goal ?? nextCurrent;
      sessions = (
        await api.sessions({
          start: shown.period_start ?? nextCurrent.week_start,
          end: shown.period_end ?? nextCurrent.week_end,
        })
      ).sessions;
    } catch (e) {
      error = e?.message ?? "Couldn't load your practice history.";
    } finally {
      loading = false;
    }
  }

  // Untracked, so only an explicit refresh reloads the page.
  $effect(() => {
    untrack(refresh);
  });

  // A long session trimmed or discarded from the app-wide check changes every total here.
  $effect(() => {
    const onSettled = () => refresh();
    window.addEventListener(SESSION_SETTLED, onSettled);
    return () => window.removeEventListener(SESSION_SETTLED, onSettled);
  });

  let goal = $derived(current?.goal ?? null);
  let statements = $derived(goalStatements(goal));
  let presetsById = $derived(Object.fromEntries(presets.map((p) => [p.id, p.name])));
  // The goal's dates when there is a goal, else the canonical week: they differ
  // after the week-start preference changes.
  let periodStart = $derived(goal?.period_start ?? current?.week_start);
  let periodEnd = $derived(goal?.period_end ?? current?.week_end);
  // Usually seven; the week after a week-start change is only the days the goal
  // before it doesn't hold, and a goal can't ask for more days than that.
  let periodDays = $derived(
    periodStart && periodEnd
      ? Math.round((dayDate(periodEnd) - dayDate(periodStart)) / 86_400_000) + 1
      : 7,
  );
  // The review's first week contains today; a week with no goal gets its facts from it.
  let thisWeek = $derived(review?.weeks?.[0] ?? null);
  let pastWeeks = $derived((review?.weeks ?? []).slice(1));
  // Nothing practised and nothing planned: a greeting, not fourteen statements of absence.
  let nothingYet = $derived(
    !!review && !goal && !sessionsEver && !(review.weeks ?? []).some((w) => w.goal),
  );
  // A scoped goal's own days, else the week's (also for a deleted piece's goal,
  // whose days are placeholder zeros).
  let weekBars = $derived(
    dayBars(
      goal && goal.progress.countable !== false
        ? goal.progress.days
        : (thisWeek?.facts?.days ?? []),
    ),
  );
  // Progress to a minutes target for the meter under it: capped at full, same colour either way.
  let minutesShare = $derived(
    goal?.target_minutes && goal.progress.countable !== false
      ? Math.min(1, (goal.progress.minutes ?? 0) / goal.target_minutes)
      : null,
  );
  let todaySessions = $derived(sessions.filter((s) => s.local_date === today));
  let todaySeconds = $derived(todaySessions.reduce((sum, s) => sum + (s.seconds ?? 0), 0));

  const LONG_DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
  const LONG_MONTHS = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
  ];

  /** "Friday 27 November", for the line over the page title. */
  function longDay(day) {
    const date = dayDate(day);
    return `${LONG_DAYS[date.getDay()]} ${date.getDate()} ${LONG_MONTHS[date.getMonth()]}`;
  }

  /** A statement split at its first " of ", so its leading figure can be drawn large. */
  function splitStatement(text) {
    const at = text.indexOf(" of ");
    return at === -1 ? [text, ""] : [text.slice(0, at), text.slice(at + 1)];
  }

  function startEditing() {
    form = goal
      ? {
          id: goal.id,
          target_days: Math.min(goal.target_days ?? 4, periodDays),
          use_days: goal.target_days != null,
          target_minutes: goal.target_minutes ?? 150,
          use_minutes: goal.target_minutes != null,
          scope: goal.scope,
          score_id: goal.score_id,
          activity: goal.activity ?? "technique",
          intent: goal.intent ?? "",
        }
      : { ...blankForm(), target_days: Math.min(4, periodDays) };
    error = "";
    editing = true;
  }

  async function saveGoal() {
    if (!form.use_days && !form.use_minutes) {
      error = "Choose a number of days, an amount of time, or both.";
      return;
    }
    saving = true;
    error = "";
    try {
      // POST even when adjusting: it replaces the week's targets, so one path and
      // never two goals for one week.
      await api.setGoal(
        {
          // Both dates, so a shortened week is set as the days shown, not seven from its first.
          period_start: periodStart,
          period_end: periodEnd,
          target_days: form.use_days ? Math.round(Number(form.target_days)) : null,
          target_minutes: form.use_minutes ? Math.round(Number(form.target_minutes)) : null,
          scope: form.scope,
          score_id: form.scope === "score" ? Number(form.score_id) || null : null,
          activity: form.scope === "activity" ? form.activity : null,
          intent: form.intent.trim() || null,
        },
        today,
      );
      editing = false;
      await refresh();
    } catch (e) {
      error = e?.message ?? "Couldn't save that goal.";
    } finally {
      saving = false;
    }
  }

  async function removePastGoal(week) {
    saving = true;
    error = "";
    try {
      await api.deleteGoal(week.goal.id);
      await refresh();
    } catch (e) {
      error = e?.message ?? "Couldn't remove that goal.";
    } finally {
      saving = false;
    }
  }

  async function removeGoal() {
    if (!goal) return;
    saving = true;
    try {
      await api.deleteGoal(goal.id);
      editing = false;
      await refresh();
    } catch (e) {
      error = e?.message ?? "Couldn't remove that goal.";
    } finally {
      saving = false;
    }
  }

  function draft(week) {
    const g = week.goal;
    return (
      reflections[g.id] ?? {
        realistic: g.realistic ?? "",
        reflection: g.reflection ?? "",
      }
    );
  }

  function setDraft(week, patch) {
    reflections = { ...reflections, [week.goal.id]: { ...draft(week), ...patch } };
  }

  async function saveReflection(week) {
    const d = draft(week);
    saving = true;
    error = "";
    try {
      await api.patchGoal(
        week.goal.id,
        { realistic: d.realistic || null, reflection: d.reflection.trim() || null },
        today,
      );
      await refresh();
    } catch (e) {
      error = e?.message ?? "Couldn't save that.";
    } finally {
      saving = false;
    }
  }

  // Correcting sessions by hand: one row open at a time, editing what PATCH
  // takes or confirming a delete. A patch can't change a session's piece.
  let editingSessionId = $state(null);
  let sessionDraft = $state(null);
  let deletingSessionId = $state(null);
  let sessionBusy = $state(false);

  const MODE_LABELS = { section: "section work", run_through: "run-through" };

  // A word for a number, never a verdict on the person.
  const RATING_LABELS = {
    1: "rough",
    2: "getting there",
    3: "steady",
    4: "solid",
    5: "as I want it",
  };
  const RATING_OPTIONS = [1, 2, 3, 4, 5].map((n) => ({ value: n, label: String(n) }));

  function startSessionEdit(session) {
    error = "";
    deletingSessionId = null;
    editingSessionId = session.id;
    const minutes = Math.round((session.seconds / 60) * 10) / 10;
    sessionDraft = {
      minutes,
      minutesShown: minutes,
      local_date: session.local_date,
      mode: session.mode ?? "",
      rating: session.rating == null ? "" : String(session.rating),
      from_bar: session.from_bar ?? "",
      to_bar: session.to_bar ?? "",
      tempo_bpm: session.tempo_bpm ?? "",
      target_tempo_bpm: session.target_tempo_bpm ?? "",
      note: session.note ?? "",
    };
  }

  function closeSessionEdit() {
    editingSessionId = null;
    sessionDraft = null;
  }

  function askDeleteSession(session) {
    error = "";
    closeSessionEdit();
    deletingSessionId = session.id;
  }

  /** Only what changed, so an untouched length keeps its exact seconds instead of the rounded minutes shown. */
  function sessionPatch(session, d) {
    const patch = {};
    if (Number(d.minutes) !== d.minutesShown || d.minutes === "" || d.minutes == null) {
      patch.seconds = d.minutes === "" || d.minutes == null ? null : Math.round(Number(d.minutes) * 60);
    }
    if (d.local_date !== session.local_date) patch.local_date = d.local_date || null;
    const mode = d.mode || null;
    if (mode !== (session.mode ?? null)) patch.mode = mode;
    const rating = d.rating === "" ? null : Number(d.rating);
    if (rating !== (session.rating ?? null)) patch.rating = rating;
    for (const field of ["from_bar", "to_bar", "tempo_bpm", "target_tempo_bpm"]) {
      const value = numberOrNull(d[field]);
      if (value !== (session[field] ?? null)) patch[field] = value;
    }
    const note = String(d.note ?? "").trim() || null;
    if (note !== (session.note ?? null)) patch.note = note;
    return patch;
  }

  async function saveSession(session) {
    const patch = sessionPatch(session, sessionDraft);
    if (!Object.keys(patch).length) {
      closeSessionEdit();
      return;
    }
    sessionBusy = true;
    error = "";
    try {
      await api.patchSession(session.id, patch);
      settleChecksForSession(session.id);
      closeSessionEdit();
      await refresh();
    } catch (e) {
      error = e?.message ?? "Couldn't save that session.";
    } finally {
      sessionBusy = false;
    }
  }

  async function deleteSession(session) {
    sessionBusy = true;
    error = "";
    try {
      await api.deleteSession(session.id);
      settleChecksForSession(session.id);
      deletingSessionId = null;
      await refresh();
    } catch (e) {
      error = e?.message ?? "Couldn't delete that session.";
    } finally {
      sessionBusy = false;
    }
  }

  // The last log that couldn't be saved, with its idempotency key, so a resend
  // of the unchanged form is deduped by the server.
  let pendingOther = null;

  async function logOther() {
    logging = true;
    error = "";
    const fields = {
      activity: otherActivity,
      seconds: Math.round(Number(otherMinutes) * 60),
      note: otherNote.trim() || null,
    };
    const same =
      pendingOther &&
      Object.entries(fields).every(([name, value]) => pendingOther[name] === value);
    const body = same
      ? pendingOther
      : {
          ...fields,
          // Today at logging time: practice logged next morning belongs to that morning.
          local_date: localDay(),
          client_key: newClientKey(),
        };
    try {
      await api.logSession(body);
      pendingOther = null;
      otherNote = "";
      await refresh();
    } catch (e) {
      pendingOther = body;
      error = e?.message ?? "Couldn't log that.";
    } finally {
      logging = false;
    }
  }

  // A timer for practice that isn't a piece. A long tick gap could be a sleeping
  // device or a locked phone, so the sheet asks whether to count it.

  // Shorter than this is an accidental start; the viewer's timer uses the same floor.
  const LIVE_MIN_SECONDS = 10;
  const LIVE_GAP_MS = PRACTICE_GAP_SECONDS * 1000;
  const LIVE_FIELDS = ["seconds", "rating", "note"];

  // { activity, startedAt, localDate, lastTick, unseenMs, stoppedAt, unseenAtStop,
  //   answeredMs, countedMs }; stoppedAt is when Save was pressed, for a retry.
  let live = $state(null);
  let liveNow = $state(Date.now());
  let closing = $state(false);
  let closeDraft = $state({ rating: null, note: "" });
  // Whether to count time the timer couldn't see; only the person who was there knows.
  let countAll = $state(false);
  let closeBusy = $state(false);
  let closeError = $state("");
  let liveNotice = $state("");
  let confirmingDiscard = $state(false);
  // Once a save is sent: { body, maybe }; maybe holds, per field, every value
  // this page may have left on the stored session.
  let liveSave = $state.raw(null);
  // Sessions from earlier visits not yet on the server, or that it refused.
  let unsavedCount = $state(0);
  let sendingUnsaved = $state(false);
  let letGo = $state({ expired: 0, changed: 0 });

  /** Seconds from the start to `at`, less `unseenMs` (measureSession's arithmetic). */
  function countedSeconds(at, unseenMs) {
    const { stored, check } = measureSession((at - live.startedAt) / 1000, unseenMs / 1000);
    return check ? check.seen : stored;
  }

  let liveUnseenMs = $derived(live ? (live.stoppedAt ? live.unseenAtStop : live.unseenMs) : 0);
  let livePendingMs = $derived(live ? liveUnseenMs - live.answeredMs : 0);
  let liveGap = $derived(livePendingMs >= LIVE_GAP_MS);
  let liveAt = $derived(live ? (live.stoppedAt ?? liveNow) : 0);
  // The time seen plus any gap already said to count; and that plus the gap being asked about.
  let liveSeenSeconds = $derived(live ? countedSeconds(liveAt, liveUnseenMs - live.countedMs) : 0);
  let liveAllSeconds = $derived(live ? countedSeconds(liveAt, live.answeredMs - live.countedMs) : 0);
  // What Save would store.
  let liveSeconds = $derived(countAll && liveGap ? liveAllSeconds : liveSeenSeconds);
  let liveGapNote = $derived(
    liveGap ? `The timer couldn't run for ${formatDuration(livePendingMs / 1000)}.` : "",
  );

  /** Count time since the last tick as unseen when it's too long for anything but a sleeping or hidden page. */
  function noteLiveGap(now) {
    const gap = now - live.lastTick;
    if (gap > LIVE_GAP_MS) live.unseenMs += gap;
    live.lastTick = now;
  }

  $effect(() => {
    if (!live) return;
    const timer = setInterval(() => {
      const now = Date.now();
      if (live) noteLiveGap(now);
      liveNow = now;
    }, 1000);
    return () => clearInterval(timer);
  });

  // Keep the screen awake while a session runs: a locked screen stops the timer
  // seeing time.
  $effect(() => {
    if (!live) return;
    return untrack(holdAwake);
  });

  /** "09:23", the local time a session began. */
  function timeOfDay(ms) {
    const at = new Date(ms);
    return `${String(at.getHours()).padStart(2, "0")}:${String(at.getMinutes()).padStart(2, "0")}`;
  }

  function startLive() {
    liveNotice = "";
    closeError = "";
    liveSave = null;
    confirmingDiscard = false;
    countAll = false;
    closeDraft = { rating: null, note: "" };
    const startedAt = Date.now();
    liveNow = startedAt;
    // The day it began on, as in the viewer: 23:40 to 00:20 is the earlier day's practice.
    live = {
      activity: otherActivity,
      startedAt,
      localDate: localDay(new Date(startedAt)),
      lastTick: startedAt,
      unseenMs: 0,
      stoppedAt: null,
      unseenAtStop: 0,
      answeredMs: 0,
      countedMs: 0,
    };
  }

  /** The length to store. `seenOnly` is for leaving the page, where nobody can
   * answer for a gap not yet asked about. */
  function liveStoredSeconds(seenOnly) {
    const at = live.stoppedAt ?? Date.now();
    const unseen = live.stoppedAt ? live.unseenAtStop : live.unseenMs;
    const pending = unseen - live.answeredMs;
    const countPending = countAll && !seenOnly && pending >= LIVE_GAP_MS;
    return countedSeconds(at, unseen - live.countedMs - (countPending ? pending : 0));
  }

  /** This session's create request, plus any patch and what it expects to find;
   * null for a session too short to keep that was never sent. */
  function liveEntry(now = Date.now(), { seenOnly = false } = {}) {
    if (!live.stoppedAt) noteLiveGap(now);
    const fields = {
      seconds: liveStoredSeconds(seenOnly),
      rating: closeDraft.rating ?? null,
      note: closeDraft.note.trim() || null,
    };
    if (liveSave) {
      const patch = {};
      const expected = {};
      for (const name of LIVE_FIELDS) {
        const maybe = liveSave.maybe[name];
        if (maybe.length === 1 && maybe[0] === fields[name]) continue;
        patch[name] = fields[name];
        expected[name] = maybe;
      }
      return Object.keys(patch).length
        ? { body: liveSave.body, patch, expected }
        : { body: liveSave.body, patch: null, expected: null };
    }
    if (fields.seconds < LIVE_MIN_SECONDS) return null;
    return {
      body: { activity: live.activity, local_date: live.localDate, ...fields, client_key: newClientKey() },
      patch: null,
      expected: null,
    };
  }

  /** Keep the first save's request before sending it, as the session's one create. */
  function keepLiveSave(body) {
    liveSave = { body, maybe: Object.fromEntries(LIVE_FIELDS.map((name) => [name, [body[name]]])) };
  }

  /** After an attempt whose answer didn't arrive: its patch may be on the stored session. */
  function mayHaveLanded(patch) {
    if (!liveSave || !patch) return;
    const maybe = { ...liveSave.maybe };
    for (const [name, value] of Object.entries(patch)) {
      if (!maybe[name].includes(value)) maybe[name] = [...maybe[name], value];
    }
    liveSave = { ...liveSave, maybe };
  }

  /** Send an entry's create, then its patch. Resolves "saved", "deleted" or
   * "changed" (the patch would overwrite a change made elsewhere). */
  async function deliver(entry) {
    let stored;
    try {
      stored = await api.logSession(entry.body);
    } catch (e) {
      if (e?.status === 410) return "deleted";
      throw e;
    }
    if (entry.patch) {
      try {
        await api.patchSession(stored.id, { ...entry.patch, expected: entry.expected });
      } catch (e) {
        if (e?.status === 409) return "changed";
        if (e?.status === 404) return "deleted";
        throw e;
      }
    }
    return "saved";
  }

  /** Deliver a kept entry and forget it once the server answers. */
  async function deliverKept(entry) {
    const key = entry.body.client_key;
    sending.add(key);
    try {
      const outcome = await deliver(entry);
      dropUnsaved(key, outcome === "changed" ? "changed" : null);
      return outcome;
    } finally {
      sending.delete(key);
      window.dispatchEvent(new Event(UNSAVED_CHANGED));
    }
  }

  function finishLive() {
    closeError = "";
    confirmingDiscard = false;
    liveNow = Date.now();
    closing = true;
  }

  function keepGoing() {
    // The clock never stopped: a sent save stays the one create, and the next save patches the longer length.
    if (live) {
      live.stoppedAt = null;
      live.unseenAtStop = 0;
    }
    // An unsaved choice isn't an answer; the next ask starts from the time seen.
    countAll = false;
    closeError = "";
    confirmingDiscard = false;
    closing = false;
  }

  async function saveLive() {
    if (!live || closeBusy) return;
    const now = Date.now();
    if (!live.stoppedAt) {
      noteLiveGap(now);
      live.stoppedAt = now;
      live.unseenAtStop = live.unseenMs;
      // Save answers the gap asked about, and only that one; a later gap is asked
      // about again, and isn't counted on the way out.
      const pending = live.unseenAtStop - live.answeredMs;
      if (countAll && pending >= LIVE_GAP_MS) live.countedMs += pending;
      live.answeredMs = live.unseenAtStop;
      countAll = false;
    }
    const entry = liveEntry(now);
    if (!entry) {
      live = null;
      closing = false;
      liveNotice = "That was under ten seconds, so it wasn't saved.";
      return;
    }
    // Kept before sending, so leaving meanwhile resends this request, not a second session.
    if (!liveSave) keepLiveSave(entry.body);
    closeBusy = true;
    closeError = "";
    try {
      const outcome = await deliver(entry);
      live = null;
      liveSave = null;
      closing = false;
      if (outcome === "deleted") {
        liveNotice = "That session had been deleted elsewhere meanwhile, so it wasn't saved again.";
      } else if (outcome === "changed") {
        liveNotice = "That session had been changed elsewhere meanwhile, so it was left as it is there.";
      }
      await refresh();
    } catch (e) {
      mayHaveLanded(entry.patch);
      closeError = `${e?.message ?? "Couldn't save that session."} Try again, and it is stored once.`;
    } finally {
      closeBusy = false;
    }
  }

  function discardLive() {
    live = null;
    liveSave = null;
    confirmingDiscard = false;
    closing = false;
    liveNotice = "Discarded. Nothing of that session was saved.";
  }

  // A button that removes itself hands focus on, not to the page under the modal.
  let closeBodyEl = $state();

  async function focusInSheet(selector) {
    await tick();
    closeBodyEl?.querySelector(selector)?.focus();
  }

  function clearRating() {
    closeDraft.rating = null;
    focusInSheet('[role="radio"]');
  }

  function askDiscard() {
    confirmingDiscard = true;
    focusInSheet(".discard-no");
  }

  function keepFromDiscard() {
    confirmingDiscard = false;
    focusInSheet(".discard-live");
  }

  /** Store a still-running session when the page goes away (`leaving`: by beacon),
   * kept until confirmed and resent on the next visit. */
  function flushLive(leaving) {
    if (!live) return;
    const entry = liveEntry(Date.now(), { seenOnly: true });
    live = null;
    liveSave = null;
    if (!entry) return;
    keepUnsaved(entry);
    if (leaving && navigator.sendBeacon) {
      // A beacon only creates; any patch follows on the next load.
      navigator.sendBeacon(
        "/api/practice/sessions",
        new Blob([JSON.stringify(entry.body)], { type: "application/json" }),
      );
      return;
    }
    // If this doesn't arrive it stays kept, and the practice page retries.
    deliverKept(entry).catch(() => {});
  }

  /** Send every kept session not already on its way, then count the unconfirmed. */
  async function sendUnsaved() {
    const waiting = unsavedSessions().filter((entry) => !sending.has(entry.body.client_key));
    if (!waiting.length) {
      countUnsaved();
      return;
    }
    sendingUnsaved = true;
    let answered = 0;
    for (const entry of waiting) {
      try {
        await deliverKept(entry);
        answered += 1;
      } catch {
        // Still kept; counted below.
      }
    }
    sendingUnsaved = false;
    countUnsaved();
    if (answered) await refresh();
  }

  function countUnsaved() {
    unsavedCount = unsavedSessions().filter((entry) => !sending.has(entry.body.client_key)).length;
    letGo = letGoCounts();
  }

  $effect(() => {
    untrack(sendUnsaved);
    window.addEventListener(UNSAVED_CHANGED, countUnsaved);
    return () => window.removeEventListener(UNSAVED_CHANGED, countUnsaved);
  });

  $effect(() => {
    const onLeave = () => flushLive(true);
    window.addEventListener("beforeunload", onLeave);
    window.addEventListener("pagehide", onLeave);
    return () => {
      window.removeEventListener("beforeunload", onLeave);
      window.removeEventListener("pagehide", onLeave);
    };
  });

  onDestroy(() => flushLive(false));
</script>

{#snippet sessionRow(session)}
  <li class="session" data-session={session.id}>
    <span class="session-day">
      <span class="day-date">{session.local_date}</span>
      <!-- "assumed" when the day was worked out from the UTC timestamp, not
           recorded (provenance.js); the note under the list explains it once. -->
      {#if session.local_date_source && session.local_date_source !== "recorded"}
        <span class="day-inferred">assumed</span>
      {/if}
    </span>
    <span class="session-main">
      <span class="session-what" class:orphaned={session.score_missing}>
        {#if session.score_title && session.score_deleted}
          <!-- Still counted, but the piece is in the trash, so no link. -->
          <span class="deleted-piece" title="This score is in the trash. The practice still counts.">
            {session.score_title} <span class="deleted-mark">deleted</span>
          </span>
        {:else if session.score_title}
          <a href={scoreHref(session.score_id)}>{session.score_title}</a>
        {:else}
          {sessionSubject(session)}
        {/if}
      </span>
      <span class="quiet session-extra">
        {#if session.seconds >= PRACTICE_LONG_SECONDS}
          <!-- A length a forgotten timer reaches: marked to find and fix, not styled as a fault. -->
          <span
            class="session-long"
            title="Over four hours. If a timer was left running, edit the length or delete the session."
          >long session</span>
        {/if}
        {[
          session.mode ? modeLabel(session.mode) : "",
          rangeLabel(session),
          tempoLabel(session),
          presetLabel(session, presetsById),
          session.note,
        ]
          .filter(Boolean)
          .join(" · ")}
      </span>
    </span>
    <span class="session-side">
      <span class="session-length">{formatDuration(session.seconds)}</span>
      {#if session.rating}
        <span
          class="session-rating"
          role="img"
          aria-label={`How it went: ${session.rating} of 5, ${RATING_LABELS[session.rating] ?? ""}`}
          title={RATING_LABELS[session.rating]}
        >
          {#each [1, 2, 3, 4, 5] as n}<span class="dot" class:on={n <= session.rating}></span>{/each}
        </span>
      {/if}
    </span>
    <span class="session-actions" class:confirming={deletingSessionId === session.id}>
      {#if deletingSessionId === session.id}
        <span class="session-delete-question">
          Delete this session of {formatDuration(session.seconds)}? It can't be brought back.
        </span>
        <Button size="sm" class="session-delete-yes" onclick={() => deleteSession(session)} disabled={sessionBusy}>
          Delete
        </Button>
        <Button size="sm" variant="ghost" class="session-delete-no" onclick={() => (deletingSessionId = null)} disabled={sessionBusy}>
          Keep
        </Button>
      {:else if editingSessionId !== session.id}
        <Button
          size="sm"
          variant="ghost"
          class="session-edit"
          onclick={() => startSessionEdit(session)}
          disabled={session.score_deleted}
          title={session.score_deleted
            ? "This score is in the trash. Put it back to edit this session."
            : "Change this session"}
        >
          Edit
        </Button>
        <Button size="sm" variant="ghost" class="session-delete" onclick={() => askDeleteSession(session)}>
          Delete
        </Button>
      {/if}
    </span>
    {#if editingSessionId === session.id && sessionDraft}
      <form
        class="session-editor"
        onsubmit={(e) => {
          e.preventDefault();
          saveSession(session);
        }}
      >
        <label>
          <span class="field-label">Minutes</span>
          <input class="edit-minutes" type="number" min="1" max="1440" step="any" bind:value={sessionDraft.minutes} />
        </label>
        <label>
          <span class="field-label">Day</span>
          <input class="edit-day" type="date" bind:value={sessionDraft.local_date} />
        </label>
        <label>
          <span class="field-label">How it went</span>
          <select class="edit-rating" bind:value={sessionDraft.rating}>
            <option value="">not rated</option>
            {#each [1, 2, 3, 4, 5] as n}
              <option value={String(n)}>{n}</option>
            {/each}
          </select>
        </label>
        <label>
          <span class="field-label">Kind of work</span>
          <select class="edit-mode" bind:value={sessionDraft.mode}>
            <option value="">unstated</option>
            {#each Object.entries(MODE_LABELS) as [value, label]}
              <option {value}>{label}</option>
            {/each}
          </select>
        </label>
        <div class="pair">
          <span class="field-label">Bars</span>
          <span class="pair-fields">
            <input class="edit-from-bar" type="number" min="1" placeholder="from" aria-label="From bar" bind:value={sessionDraft.from_bar} />
            <input class="edit-to-bar" type="number" min="1" placeholder="to" aria-label="To bar" bind:value={sessionDraft.to_bar} />
          </span>
        </div>
        <div class="pair">
          <span class="field-label">Tempo, and aiming at</span>
          <span class="pair-fields">
            <input class="edit-tempo" type="number" min="20" max="400" placeholder="bpm" aria-label="Tempo" bind:value={sessionDraft.tempo_bpm} />
            <input class="edit-target-tempo" type="number" min="20" max="400" placeholder="bpm" aria-label="Aiming at" bind:value={sessionDraft.target_tempo_bpm} />
          </span>
        </div>
        <label class="wide">
          <span class="field-label">Note</span>
          <input class="edit-note" type="text" maxlength="2000" bind:value={sessionDraft.note} />
        </label>
        <div class="actions">
          <Button type="submit" variant="primary" size="sm" class="session-save" disabled={sessionBusy}>
            {sessionBusy ? "Saving…" : "Save"}
          </Button>
          <Button size="sm" variant="ghost" class="session-cancel" onclick={closeSessionEdit} disabled={sessionBusy}>
            Cancel
          </Button>
        </div>
      </form>
    {/if}
  </li>
{/snippet}

{#snippet sessionList(list)}
  <ul class="session-list">
    {#each list as session (session.id)}
      {@render sessionRow(session)}
    {/each}
  </ul>
  {#if list.some((s) => s.local_date_source && s.local_date_source !== "recorded")}
    <!-- Once, and only when a row carries the word. -->
    <p class="quiet day-note">
      A day marked <span class="day-inferred">assumed</span> was taken from the session's own
      timestamp rather than recorded when the practice happened.
    </p>
  {/if}
{/snippet}

{#snippet greeting()}
  <Card class="nothing-yet">
    <p class="statement-text">
      Nothing logged yet. Open a score and start the practice timer, or time a stretch of
      technique here. This page fills in as you go, and its weeks will show what you did
      against what you meant to do.
    </p>
  </Card>
{/snippet}

<div class="practice" data-tab={tab}>
  <header class="practice-head">
    <p class="overline today-label">{longDay(today)}</p>
    <div class="title-row">
      <h1>Practice</h1>
      {#if live && tab !== "today"}
        <a class="live-pill" href="#/practice" title="A session is running">
          <span class="live-dot" aria-hidden="true"></span>
          <span class="live-pill-time">{clockLabel(liveSeconds)}</span>
          {activityLabel(live.activity)}
        </a>
      {/if}
    </div>
    <nav class="practice-tabs" aria-label="Practice">
      {#each TABS as t (t.id)}
        <a
          class="practice-tab"
          href={t.href}
          data-tab={t.id}
          aria-current={tab === t.id ? "page" : undefined}>{t.label}</a
        >
      {/each}
    </nav>
  </header>

  <main>
    {#if error && !editing}
      <p class="notice" role="status">{error}</p>
    {/if}

    {#if unsavedCount}
      <p class="notice unsaved-notice" role="status" data-unsaved={unsavedCount}>
        <span>
          {unsavedCount === 1
            ? "A session timed here hasn't reached the server yet."
            : `${unsavedCount} sessions timed here haven't reached the server yet.`}
          It's kept on this device and sent again each time this page opens.
        </span>
        <Button size="sm" class="retry-unsaved" onclick={sendUnsaved} disabled={sendingUnsaved}>
          {sendingUnsaved ? "Sending…" : "Try again"}
        </Button>
      </p>
    {/if}

    {#if letGo.expired || letGo.changed}
      <p class="notice let-go-notice" role="status">
        <span>
          {#if letGo.expired}
            {letGo.expired === 1 ? "A session timed here" : `${letGo.expired} sessions timed here`}
            couldn't be sent before {letGo.expired === 1 ? "its day was" : "their days were"} more
            than {MAX_BACKDATE_DAYS} days back, the furthest the server takes, so
            {letGo.expired === 1 ? "it was" : "they were"} let go.
          {/if}
          {#if letGo.changed}
            {letGo.changed === 1 ? "A change made here" : `${letGo.changed} changes made here`}
            to a session wasn't applied, because that session had since been changed
            elsewhere; it was left as it is there.
          {/if}
        </span>
        <Button size="sm" variant="ghost" class="dismiss-let-go" onclick={forgetLetGo}>Dismiss</Button>
      </p>
    {/if}

    {#if loading}
      <p class="quiet">Loading…</p>
    {:else if !current || !review || !history || !summary}
      <!-- The load didn't complete; everything below needs all four answers. -->
      <p class="quiet">
        Your practice history couldn't be loaded, so nothing is shown rather than shown wrongly.
        Reload to try again.
      </p>
    {:else if tab === "today"}
      <div class="today">
        <section class="week" data-week={periodStart} aria-labelledby="week-title">
          <div class="card-head">
            <h2 id="week-title" class="overline">This week</h2>
            <span class="quiet period">{periodLabel(periodStart, periodEnd)}</span>
          </div>

          {#if goal}
            <p class="intent">
              <span class="scope">{goalScopeLabel(goal)}</span>
              {#if goal.intent}<span class="intent-text">— {goal.intent}</span>{/if}
            </p>

            {#if uncountableStatement(goal)}
              <p class="statement-text uncountable">{uncountableStatement(goal)}</p>
            {:else}
              <ul class="statements">
                {#each statements as statement (statement.key)}
                  {@const [figure, rest] = splitStatement(statement.text)}
                  <li class="statement" class:reached={statement.met} data-statement={statement.key}>
                    <span class="tick" aria-hidden="true">{statement.met ? "✓" : ""}</span>
                    <span class="statement-text"><span class="figure">{figure}</span> {rest}</span>
                  </li>
                {/each}
              </ul>
            {/if}
          {:else}
            <p class="statement-text no-goal">
              No goal set for this week. {periodStatement(thisWeek?.facts, true)}.
            </p>
          {/if}

          <div class="strip" aria-label="practice each day this week">
            {#each weekBars as bar (bar.date)}
              <div class="day" class:is-today={bar.date === today} data-day={bar.date} data-seconds={bar.seconds}>
                <div class="bar-track">
                  <div class="bar" style={`height:${Math.round(bar.fill * 100)}%`}></div>
                </div>
                <span class="day-label">{bar.label}</span>
                <span class="day-value">{bar.seconds ? formatDuration(bar.seconds) : "—"}</span>
              </div>
            {/each}
          </div>

          {#if minutesShare != null}
            <div class="meter" aria-hidden="true">
              <span style={`width:${Math.round(minutesShare * 100)}%`}></span>
            </div>
          {/if}

          <div class="card-foot">
            {#if goal && timeLeftStatement(goal.progress)}
              <p class="quiet days-left">{timeLeftStatement(goal.progress)}</p>
            {/if}
            <Button size="sm" class="edit-goal" icon={goal ? "pencil" : "target"} onclick={startEditing}>
              {goal ? "Adjust goal" : "Set a goal"}
            </Button>
          </div>
        </section>

        <section class="away" aria-labelledby="away-title">
          {#if live}
            <Card tone="accent" class="live-session" data-activity={live.activity}>
              <div class="live-head">
                <span class="live-dot" aria-hidden="true"></span>
                <h2 id="away-title" class="live-title">{activityLabel(live.activity)}</h2>
                <span class="live-clock" role="timer" aria-label="Time so far">{clockLabel(liveSeconds)}</span>
              </div>
              <p class="quiet live-note">Started at {timeOfDay(live.startedAt)}. The clock keeps going until you save.</p>
              {#if liveGapNote}
                <p class="quiet live-note live-gap">{liveGapNote} You'll be asked whether to count it when you finish.</p>
              {/if}
              <div class="actions">
                <Button variant="primary" class="finish-session" icon="check" onclick={finishLive}>Finish</Button>
              </div>
            </Card>
          {:else}
            <Card class="start-card">
              <h2 id="away-title" class="overline">Practice away from a score</h2>
              <div class="start-row">
                <label class="field">
                  <span class="field-label">What you're working on</span>
                  <select bind:value={otherActivity} class="other-activity">
                    {#each Object.entries(ACTIVITY_LABELS) as [value, label]}
                      {#if value !== "piece"}
                        <option {value}>{label}</option>
                      {/if}
                    {/each}
                  </select>
                </label>
                <Button variant="primary" class="start-session" icon="play" onclick={startLive}>Start a session</Button>
              </div>
              {#if liveNotice}
                <p class="quiet live-notice" role="status">{liveNotice}</p>
              {/if}
              <div class="log-other">
                <p class="field-label">Already done? Log it</p>
                <div class="log-row">
                  <label class="minutes-field">
                    <input class="other-minutes" type="number" min="1" max="1440" bind:value={otherMinutes} aria-label="Minutes" />
                    <span class="quiet">min</span>
                  </label>
                  <input
                    class="other-note"
                    type="text"
                    maxlength="2000"
                    placeholder="note (optional)"
                    aria-label="Note"
                    bind:value={otherNote}
                  />
                  <Button class="log-other-button" onclick={logOther} disabled={logging}>
                    {logging ? "Saving…" : "Log it"}
                  </Button>
                </div>
              </div>
              <p class="hint">
                A score is timed in its viewer, and
                <a class="ear-training-link" href="#/ear-training">hear a note, name it</a> logs its
                own time. This is for everything else.
              </p>
            </Card>
          {/if}
        </section>

        <section class="sessions today-sessions" aria-labelledby="today-title">
          <div class="section-head">
            <h2 id="today-title" class="overline">Today</h2>
            {#if todaySessions.length}
              <span class="quiet">
                {formatDuration(todaySeconds)} · {todaySessions.length}
                {todaySessions.length === 1 ? "session" : "sessions"}
              </span>
            {/if}
          </div>
          {#if nothingYet}
            {@render greeting()}
          {:else if todaySessions.length}
            {@render sessionList(todaySessions)}
          {:else}
            <p class="quiet empty-today">Nothing logged today yet.</p>
          {/if}
          <a class="more-link" href="#/practice/history">The whole week, session by session <Icon name="arrow-right" size={16} /></a>
        </section>

        <section class="metronome-section" aria-labelledby="metronome-title">
          <h2 id="metronome-title" class="overline">Metronome</h2>
          <p class="hint">
            {#if practisedTempo != null}
              Set to {practisedTempo} bpm, the tempo your most recent session was working
              towards. Change it to whatever today needs.
            {:else}
              For technique, scales, or working a passage from memory. Nothing here is tied to a
              score.
            {/if}
          </p>
          <!-- Not keyed on practisedTempo: a remount would lose a hand-set tempo and
               restart the click. The control adopts a late pre-fill while untouched. -->
          <Metronome bind:enabled={metronomeOn} prominent={true} quiet={true} initialBpm={practisedTempo} />
        </section>
      </div>
    {:else if tab === "goals"}
      <div class="goals">
        <Card as="section" pad="lg" class="goal-plan">
          <div class="card-head">
            <h2 class="overline">This week's goal</h2>
            <span class="quiet period">{periodLabel(periodStart, periodEnd)}</span>
          </div>
          {#if goal}
            <p class="goal-scope">
              <span class="scope">{goalScopeLabel(goal)}</span>
              {#if goal.intent}<span class="intent-text">— {goal.intent}</span>{/if}
            </p>
            <ul class="targets">
              {#if goal.target_days != null}
                <li><span class="field-label">Days of practice</span><span class="target-figure">{goal.target_days}</span></li>
              {/if}
              {#if goal.target_minutes != null}
                <li><span class="field-label">Time in total</span><span class="target-figure">{formatMinutes(goal.target_minutes)}</span></li>
              {/if}
            </ul>
            {#if uncountableStatement(goal)}
              <p class="statement-text uncountable">{uncountableStatement(goal)}</p>
            {:else}
              <ul class="statements compact">
                {#each statements as statement (statement.key)}
                  <li class="statement" class:reached={statement.met}>
                    <span class="tick" aria-hidden="true">{statement.met ? "✓" : ""}</span>
                    <span class="statement-text">{statement.text}</span>
                  </li>
                {/each}
              </ul>
            {/if}
            {#if timeLeftStatement(goal.progress)}
              <p class="quiet">{timeLeftStatement(goal.progress)}</p>
            {/if}
          {:else}
            <p class="statement-text">
              No goal set for these days. A goal is a number of days, an amount of time, or both,
              for any practice, one score, or one kind of work.
            </p>
          {/if}
          <div class="actions plan-actions">
            <Button variant={goal ? "secondary" : "primary"} class="plan-goal" icon={goal ? "pencil" : "target"} onclick={startEditing}>
              {goal ? "Adjust this goal" : "Set a goal for this week"}
            </Button>
          </div>
        </Card>

        <Card as="section" class="goal-notes" tone="sunk">
          <h2 class="overline">How goals are counted</h2>
          <ul class="goal-notes-list">
            <li>A day counts once there is any practice in it, timed or logged.</li>
            <li>Time adds up every session in the week, against whatever the goal is about.</li>
            <li>When the week ends it moves to Reviews, which asks whether the goal was realistic.</li>
            <li>No week is set against another one.</li>
          </ul>
        </Card>
      </div>
    {:else if tab === "history"}
      <div class="history">
        <!-- A rolling seven days, not "This week" (see `summary`). -->
        <Card as="section" class="last7">
          <div class="card-head">
            <h2 class="overline">Last 7 days</h2>
            <span class="quiet">today and the six before it</span>
          </div>
          <p class="statement-text totals last7-totals">
            {#if summary.week_seconds}
              {formatDuration(summary.week_seconds)} across {summary.week_sessions}
              session{summary.week_sessions === 1 ? "" : "s"}.
            {:else}
              No practice recorded in the last 7 days.
            {/if}
          </p>
          {#if summary.top_scores.length}
            <ul class="spent last7-scores">
              {#each summary.top_scores as row (row.id)}
                <li>
                  {#if row.deleted}
                    <span class="deleted-piece" title="This score is in the trash. The practice still counts.">
                      {row.title} <span class="deleted-mark">deleted</span>
                    </span>
                  {:else}
                    <a href={scoreHref(row.id)}>{row.title}</a>
                  {/if}
                  <span class="quiet">{formatDuration(row.practice_seconds)}</span>
                </li>
              {/each}
            </ul>
          {/if}
        </Card>

        {#if nothingYet}
          {@render greeting()}
        {:else}
          <Card as="section" class="where">
            <div class="card-head">
              <h2 class="overline">Where the time went</h2>
              <span class="quiet">the last {HISTORY_DAYS} days</span>
            </div>
            <p class="statement-text totals">
              {formatDays(history?.days_practised)} of practice, {formatDuration(history?.seconds)} in total.
            </p>
            <div class="columns">
              <div>
                <h3>By score</h3>
                {#if history?.by_score?.length}
                  <ul class="spent by-score">
                    {#each history.by_score as row (row.score_id)}
                      <li>
                        {#if row.deleted}
                          <!-- In the trash but the hours still count, so listed without a link. -->
                          <span class="deleted-piece" title="This score is in the trash. The practice still counts.">
                            {row.title} <span class="deleted-mark">deleted</span>
                          </span>
                        {:else}
                          <a href={scoreHref(row.score_id)}>{row.title}</a>
                        {/if}
                        <span class="quiet">{formatDuration(row.seconds)}</span>
                      </li>
                    {/each}
                  </ul>
                {:else}
                  <p class="quiet">No practice against a score in this window.</p>
                {/if}
              </div>
              <div>
                <h3>By kind of work</h3>
                {#if history?.by_activity?.length}
                  <ul class="spent by-activity">
                    {#each history.by_activity as row (row.activity)}
                      <li>
                        <span>{activityLabel(row.activity)}</span>
                        <span class="quiet">{formatDuration(row.seconds)}</span>
                      </li>
                    {/each}
                  </ul>
                {:else}
                  <p class="quiet">Nothing recorded in this window.</p>
                {/if}
              </div>
            </div>
          </Card>

          <Card as="section" class="sessions week-sessions">
            <div class="card-head">
              <h2 class="overline">This week, session by session</h2>
              <span class="quiet period">{periodLabel(periodStart, periodEnd)}</span>
            </div>
            {#if sessions.length}
              {@render sessionList(sessions)}
            {:else}
              <p class="quiet">Nothing logged in this period yet.</p>
            {/if}
          </Card>
        {/if}
      </div>
    {:else if tab === "reviews"}
      {#if nothingYet}
        {@render greeting()}
      {:else}
        <section class="review" aria-labelledby="review-title">
          <div class="section-head">
            <h2 id="review-title" class="overline">Recent weeks</h2>
            <span class="quiet">what happened, and room to say why</span>
          </div>

          <ul class="weeks">
            {#each pastWeeks as week (week.period_start)}
              <li class="past-week" data-week={week.period_start}>
                <div class="week-head">
                  <span class="week-label">{periodLabel(week.period_start, week.period_end)}</span>
                  <span class="week-facts">{periodStatement(week.facts, false)}</span>
                </div>

                {#if week.goal}
                  {#if uncountableStatement(week.goal)}
                    <p class="statement-text uncountable">{uncountableStatement(week.goal)}</p>
                  {:else}
                    <ul class="statements compact">
                      {#each goalStatements(week.goal) as statement (statement.key)}
                        <li class="statement" class:reached={statement.met}>
                          <span class="tick" aria-hidden="true">{statement.met ? "✓" : ""}</span>
                          <span class="statement-text">{statement.text}</span>
                        </li>
                      {/each}
                    </ul>
                  {/if}

                  <div class="reflection">
                    <p class="question">Was this goal realistic?</p>
                    <div class="answers">
                      {#each ["yes", "no"] as answer}
                        <Chip
                          class="answer"
                          selected={draft(week).realistic === answer}
                          data-answer={answer}
                          onclick={() => setDraft(week, { realistic: answer })}
                        >
                          {answer === "yes" ? "Yes" : "Not for this week"}
                        </Chip>
                      {/each}
                    </div>
                    <textarea
                      class="reflection-text"
                      rows="2"
                      maxlength="2000"
                      placeholder="anything worth remembering about this week"
                      aria-label="Anything worth remembering about this week"
                      value={draft(week).reflection}
                      oninput={(e) => setDraft(week, { reflection: e.target.value })}
                    ></textarea>
                    <div class="actions">
                      <Button size="sm" class="save-reflection" onclick={() => saveReflection(week)} disabled={saving}>
                        Save
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        class="remove-past-goal"
                        onclick={() => removePastGoal(week)}
                        disabled={saving}
                        title="Forget this goal. The practice stays."
                      >
                        Remove goal
                      </Button>
                    </div>
                  </div>
                {:else}
                  <p class="quiet no-goal">No goal was set for these days.</p>
                {/if}
              </li>
            {/each}
          </ul>
        </section>
      {/if}
    {/if}

    <Sheet
      bind:open={editing}
      class="goal-sheet"
      title={form.id ? "Adjust this week's goal" : "Set a goal for this week"}
      onclose={() => (error = "")}
    >
      {#if editing}
        <div class="goal-form">
          <p class="quiet">{periodLabel(periodStart, periodEnd)}</p>
          {#if error}
            <p class="notice" role="status">{error}</p>
          {/if}

          <label class="form-row">
            <input type="checkbox" bind:checked={form.use_days} />
            <span>Days of practice</span>
            <select bind:value={form.target_days} disabled={!form.use_days} class="days-target" aria-label="Days of practice">
              {#each Array.from({ length: periodDays }, (_, i) => i + 1) as n}
                <option value={n}>{n}</option>
              {/each}
            </select>
          </label>

          <label class="form-row">
            <input type="checkbox" bind:checked={form.use_minutes} />
            <span>Minutes in total</span>
            <input
              class="minutes-target"
              type="number"
              min="1"
              max="10080"
              aria-label="Minutes in total"
              bind:value={form.target_minutes}
              disabled={!form.use_minutes}
            />
          </label>

          <label class="form-row">
            <span>On</span>
            <select bind:value={form.scope} class="scope-select">
              <option value="all">any practice</option>
              <option value="score">one score</option>
              <option value="activity">a kind of work</option>
            </select>
            {#if form.scope === "score"}
              <select bind:value={form.score_id} class="score-select" aria-label="Which score">
                <option value={null}>choose a score…</option>
                {#each scores as s (s.id)}
                  <option value={s.id}>{s.title}</option>
                {/each}
              </select>
            {:else if form.scope === "activity"}
              <select bind:value={form.activity} class="activity-select" aria-label="Which kind of work">
                {#each Object.entries(ACTIVITY_LABELS) as [value, label]}
                  <option {value}>{label}</option>
                {/each}
              </select>
            {/if}
          </label>

          <label class="form-row wide">
            <span>What you mean to work on</span>
            <input
              class="intent-input"
              type="text"
              maxlength="200"
              placeholder="the awkward middle section"
              bind:value={form.intent}
            />
          </label>
        </div>
      {/if}
      {#snippet actions()}
        {#if form.id}
          <Button variant="ghost" class="remove-goal" onclick={removeGoal} disabled={saving}>Remove</Button>
        {/if}
        <Button class="cancel-goal" onclick={() => (editing = false)} disabled={saving}>Cancel</Button>
        <Button variant="primary" class="save-goal" onclick={saveGoal} disabled={saving}>
          {saving ? "Saving…" : "Save goal"}
        </Button>
      {/snippet}
    </Sheet>

    <Sheet bind:open={closing} class="close-session" title="Close session" onclose={keepGoing}>
      {#if closing && live}
        <div class="close-body" bind:this={closeBodyEl}>
          <div class="close-summary">
            <span class="close-what">{activityLabel(live.activity)}</span>
            <span class="close-length">
              <span class="close-clock">{clockLabel(liveSeconds)}</span>
              <span class="quiet">from {timeOfDay(live.startedAt)}</span>
            </span>
          </div>
          {#if liveGap}
            <!-- A locked screen stops the clock like sleep; only the person knows which. -->
            <fieldset class="count-choice">
              <legend class="close-gap">{liveGapNote} Count that time?</legend>
              <label>
                <input type="radio" name="count-choice" value={false} bind:group={countAll} />
                <span>Count the time the timer saw ({clockLabel(liveSeenSeconds)})</span>
              </label>
              <label>
                <input type="radio" name="count-choice" value={true} bind:group={countAll} />
                <span>Count all of it ({clockLabel(liveAllSeconds)})</span>
              </label>
            </fieldset>
          {/if}
          <div class="rating-head">
            <span class="field-label">How did it go?</span>
            <span class="quiet" id="close-rating-hint">1 rough · 5 as I want it</span>
          </div>
          <Segmented
            class="close-rating"
            label="How did it go"
            options={RATING_OPTIONS}
            aria-describedby="close-rating-hint"
            bind:value={closeDraft.rating}
          />
          {#if closeDraft.rating != null}
            <Button size="sm" variant="ghost" class="clear-rating" onclick={clearRating}>
              No rating
            </Button>
          {/if}
          <input
            class="close-note"
            type="text"
            maxlength="2000"
            placeholder="what to pick up next time"
            aria-label="Note"
            bind:value={closeDraft.note}
          />
          {#if closeError}
            <p class="notice close-error" role="alert">{closeError}</p>
          {/if}
          <!-- Discard a forgotten or accidental timer; not once a save has gone out,
               since the session may be stored and the list is where to fix it. -->
          {#if !liveSave}
            {#if confirmingDiscard}
              <div class="discard-question" role="group" aria-label="Discard this session">
                <span>Discard this session? Nothing of it is saved.</span>
                <Button size="sm" class="discard-yes" onclick={discardLive}>Discard</Button>
                <Button size="sm" variant="ghost" class="discard-no" onclick={keepFromDiscard}>
                  Back
                </Button>
              </div>
            {:else}
              <Button size="sm" variant="ghost" class="discard-live" onclick={askDiscard}>
                Discard this session
              </Button>
            {/if}
          {/if}
        </div>
      {/if}
      {#snippet actions()}
        <Button class="keep-going" onclick={keepGoing} disabled={closeBusy}>Keep going</Button>
        <Button variant="primary" class="save-session" onclick={saveLive} disabled={closeBusy}>
          {closeBusy ? "Saving…" : closeError ? "Try again" : "Save session"}
        </Button>
      {/snippet}
    </Sheet>
  </main>
</div>

<style>
  .practice {
    max-width: 1120px;
    margin: 0 auto;
    padding: 0 var(--space-4) var(--space-9);
  }


  .practice-head {
    padding-top: var(--space-6);
  }

  .overline {
    margin: 0;
    font: var(--weight-semibold) var(--text-xs) / 1.2 var(--font-ui);
    letter-spacing: var(--tracking-overline);
    text-transform: uppercase;
    color: var(--ink-dim);
  }

  .today-label {
    margin-bottom: var(--space-2);
  }

  .title-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-3);
    flex-wrap: wrap;
  }

  h1 {
    font-size: var(--text-4xl);
    line-height: var(--leading-tight);
  }

  /* Sticky, so the tabs stay in reach at the foot of a long history. */
  .practice-tabs {
    position: sticky;
    top: 0;
    z-index: 5;
    display: flex;
    gap: var(--space-1);
    margin: var(--space-4) calc(-1 * var(--space-4)) 0;
    padding: 0 var(--space-4);
    background: var(--bar-bg);
    border-bottom: 1px solid var(--line-soft);
    backdrop-filter: blur(14px);
    overflow-x: auto;
    scrollbar-width: none;
  }

  .practice-tab {
    flex: none;
    display: inline-flex;
    align-items: center;
    min-height: var(--target-md);
    padding: 0 var(--space-3);
    color: var(--ink-muted);
    font: var(--weight-semibold) var(--text-lg) / 1 var(--font-ui);
    border-bottom: 3px solid transparent;
    margin-bottom: -1px;
  }

  .practice-tab:hover {
    color: var(--ink);
  }

  .practice-tab:focus-visible {
    outline: 2px solid var(--focus-ring);
    outline-offset: -2px;
    border-radius: var(--radius-xs);
  }

  .practice-tab[aria-current="page"] {
    color: var(--ink);
    border-bottom-color: var(--accent);
  }

  .live-pill {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
    min-height: var(--target-sm);
    padding: 0 var(--space-4);
    border-radius: var(--radius-pill);
    border: 1px solid var(--accent-line);
    background: var(--accent-wash);
    color: var(--ink);
    font: var(--weight-semibold) var(--text-sm) / 1 var(--font-ui);
  }

  .live-pill-time {
    font-variant-numeric: var(--figures-readout);
  }

  .live-dot {
    flex: none;
    width: 10px;
    height: 10px;
    border-radius: 50%;
    background: var(--accent);
    box-shadow: 0 0 0 4px var(--accent-wash);
  }

  main {
    display: flex;
    flex-direction: column;
    gap: var(--space-6);
    padding-top: var(--space-6);
  }


  h2 {
    font-size: var(--text-lg);
  }

  h2.overline {
    font-family: var(--font-ui);
  }

  h3 {
    margin-bottom: var(--space-2);
    font: var(--weight-semibold) var(--text-sm) / 1.3 var(--font-ui);
    color: var(--ink-dim);
  }

  .card-head,
  .section-head {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: var(--space-3);
    flex-wrap: wrap;
    margin-bottom: var(--space-3);
  }

  .quiet {
    color: var(--ink-dim);
    font-size: var(--text-sm);
  }

  .hint {
    margin: 0;
    color: var(--ink-dim);
    font-size: var(--text-sm);
    line-height: var(--leading-body);
  }

  .field-label {
    margin: 0;
    font: var(--weight-semibold) var(--text-sm) / 1.3 var(--font-ui);
    color: var(--ink-dim);
  }

  .actions {
    display: flex;
    gap: var(--space-2);
    align-items: center;
    flex-wrap: wrap;
  }

  /* Not var(--danger): a message here is information, never a fault. */
  .notice {
    margin: 0;
    background: var(--surface);
    border: 1px solid var(--line);
    border-left: 3px solid var(--accent);
    border-radius: var(--radius-sm);
    padding: var(--space-3) var(--space-4);
    font-size: var(--text-md);
  }

  /* A trashed piece: dimmed, not struck through; the practice still happened. */
  .deleted-piece {
    color: var(--ink-dim);
  }

  .deleted-mark {
    font-size: var(--text-xs);
    letter-spacing: 0.04em;
    color: var(--caution);
    border: 1px solid var(--caution-line);
    border-radius: var(--radius-pill);
    padding: 1px 7px;
    margin-left: var(--space-1);
  }

  .statement-text {
    font-variant-numeric: tabular-nums;
  }


  .today {
    display: grid;
    gap: var(--space-5);
    grid-template-columns: minmax(0, 1fr);
    grid-template-areas: "week" "away" "list" "metronome";
  }

  .today > .week {
    grid-area: week;
  }

  .today > .away {
    grid-area: away;
  }

  .today > .today-sessions {
    grid-area: list;
  }

  .today > .metronome-section {
    grid-area: metronome;
  }

  @media (min-width: 1000px) {
    .today {
      grid-template-columns: minmax(0, 1.35fr) minmax(320px, 1fr);
      grid-template-areas: "week away" "list metronome";
      align-items: start;
    }
  }

  .week {
    background: var(--surface);
    border: 1px solid var(--line-soft);
    border-radius: var(--radius-lg);
    padding: var(--space-5);
  }

  .intent {
    margin: 0 0 var(--space-3);
    font-size: var(--text-md);
  }

  .scope {
    color: var(--accent-strong);
    font-weight: var(--weight-semibold);
  }

  .intent-text {
    color: var(--ink-dim);
  }

  .statements {
    list-style: none;
    padding: 0;
    margin: 0 0 var(--space-2);
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2) var(--space-6);
  }

  /* One style for every statement, reached or not; the tick is the only difference. */
  .statement {
    display: flex;
    align-items: baseline;
    gap: var(--space-2);
    font-size: var(--text-md);
    color: var(--ink-dim);
  }

  .statement .tick {
    width: 1em;
    color: var(--accent-strong);
  }

  /* A no-op on purpose: a reached target looks the same as an unreached one, not green. */
  .statement.reached .statement-text {
    color: var(--ink-dim);
  }

  .figure {
    font: var(--weight-bold) var(--readout-lg) / 1.1 var(--font-ui);
    font-variant-numeric: var(--figures-readout);
    color: var(--ink);
    letter-spacing: -0.01em;
  }

  .statements.compact {
    flex-direction: column;
    gap: var(--space-1);
  }

  .statements.compact .statement {
    font-size: var(--text-md);
    color: var(--ink);
  }

  .statements.compact .statement.reached .statement-text {
    color: var(--ink);
  }

  .no-goal {
    margin: 0;
    color: var(--ink-dim);
  }

  .strip {
    display: grid;
    grid-template-columns: repeat(7, 1fr);
    gap: var(--space-2);
    margin: var(--space-4) 0 var(--space-3);
  }

  .day {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: var(--space-1);
  }

  .bar-track {
    width: 100%;
    height: 56px;
    display: flex;
    align-items: flex-end;
    background: var(--surface-strong);
    border-radius: var(--radius-sm);
    overflow: hidden;
  }

  .bar {
    width: 100%;
    background: var(--accent);
    border-radius: var(--radius-xs) var(--radius-xs) 0 0;
  }

  .day.is-today .bar-track {
    box-shadow: inset 0 0 0 1px var(--accent-line);
  }

  .day-label {
    font: var(--weight-semibold) var(--text-xs) / 1.2 var(--font-ui);
    color: var(--ink-dim);
  }

  .day.is-today .day-label {
    color: var(--accent-strong);
  }

  .day-value {
    font-size: var(--text-xs);
    color: var(--ink-dim);
    font-variant-numeric: tabular-nums;
  }

  .meter {
    height: 6px;
    border-radius: var(--radius-pill);
    background: var(--surface-strong);
    overflow: hidden;
    margin-bottom: var(--space-3);
  }

  .meter span {
    display: block;
    height: 100%;
    background: var(--accent);
    border-radius: inherit;
  }

  .card-foot {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-3);
    flex-wrap: wrap;
  }

  .card-foot :global(.edit-goal) {
    margin-left: auto;
  }

  .days-left {
    margin: 0;
  }

  .uncountable {
    margin: 0 0 var(--space-3);
    max-width: 52ch;
    color: var(--ink-dim);
  }

  .away :global(.start-card),
  .away :global(.live-session) {
    display: flex;
    flex-direction: column;
    gap: var(--space-4);
  }

  .start-row {
    display: flex;
    align-items: flex-end;
    gap: var(--space-3);
    flex-wrap: wrap;
  }

  .field {
    flex: 1 1 180px;
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
  }

  .field select,
  .log-row input,
  .goal-form select,
  .goal-form input[type="text"],
  .goal-form input[type="number"],
  .session-editor input,
  .session-editor select,
  .close-note,
  .reflection-text {
    min-height: var(--target-sm);
    border-radius: var(--radius-sm);
    background: var(--bg-raised);
    font-size: var(--text-md);
  }

  .log-other {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    padding-top: var(--space-4);
    border-top: 1px solid var(--line-soft);
  }

  .log-row {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    flex-wrap: wrap;
  }

  .minutes-field {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
  }

  .other-minutes {
    width: 76px;
  }

  .other-note {
    flex: 1 1 140px;
    min-width: 0;
  }

  .live-notice {
    margin: 0;
  }

  .live-head {
    display: flex;
    align-items: center;
    gap: var(--space-3);
  }

  .live-title {
    flex: 1;
    min-width: 0;
    font-size: var(--text-2xl);
  }

  .live-clock {
    font: var(--weight-bold) var(--readout-lg) / 1 var(--font-ui);
    font-variant-numeric: var(--figures-readout);
    color: var(--ink);
  }

  .live-note {
    margin: 0;
  }

  .empty-today {
    margin: 0;
  }

  .more-link {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
    margin-top: var(--space-3);
    min-height: var(--target-sm);
    font-weight: var(--weight-semibold);
    font-size: var(--text-sm);
    color: var(--accent-strong);
  }

  .metronome-section {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
    padding: var(--space-5);
    border-radius: var(--radius-lg);
    border: 1px solid var(--line-soft);
    background: var(--bg-raised);
  }

  .metronome-section .hint {
    margin-bottom: var(--space-2);
  }


  .session-list {
    list-style: none;
    padding: 0;
    margin: 0;
    display: flex;
    flex-direction: column;
  }

  .session {
    display: grid;
    grid-template-columns: auto minmax(0, 1fr) auto auto;
    grid-template-areas: "day main side actions";
    gap: var(--space-1) var(--space-4);
    align-items: start;
    padding: var(--space-3) 0;
    border-bottom: 1px solid var(--line-soft);
  }

  .session:last-child {
    border-bottom: 0;
  }

  /* On a phone the date sits over the title, so the title keeps the width. */
  @media (max-width: 599px) {
    .session {
      grid-template-columns: minmax(0, 1fr) auto;
      grid-template-areas:
        "day day"
        "main side"
        "actions actions";
    }
  }

  /* nowrap keeps the badge beside the date it qualifies. */
  .session-day {
    grid-area: day;
    padding-top: 3px;
    white-space: nowrap;
    color: var(--ink-dim);
    font-size: var(--text-sm);
    font-variant-numeric: tabular-nums;
  }

  .day-inferred {
    font-size: var(--text-xs);
    font-variant-numeric: normal;
    margin-left: var(--space-1);
    padding: 1px 6px;
    border-radius: var(--radius-pill);
    border: 1px solid var(--line);
  }

  .day-note {
    margin: var(--space-3) 0 0;
    font-size: var(--text-xs);
  }

  .session-main {
    grid-area: main;
    display: flex;
    flex-direction: column;
    gap: 2px;
    min-width: 0;
  }

  .session-what {
    font-size: var(--text-lg);
    font-weight: var(--weight-semibold);
    color: var(--ink);
    overflow-wrap: anywhere;
  }

  .session-what a {
    color: var(--ink);
  }

  .session-what a:hover {
    color: var(--accent-strong);
  }

  /* Dimmer only because there's no piece to open: this is practice that happened. */
  .session-what.orphaned {
    color: var(--ink-dim);
  }

  .session-extra {
    overflow-wrap: anywhere;
  }

  .session-long {
    color: var(--accent-strong);
    margin-right: var(--space-2);
  }

  .session-side {
    grid-area: side;
    display: flex;
    flex-direction: column;
    align-items: flex-end;
    gap: var(--space-1);
  }

  .session-length {
    font: var(--weight-bold) var(--text-lg) / 1.2 var(--font-ui);
    font-variant-numeric: var(--figures-readout);
    color: var(--ink);
    white-space: nowrap;
  }

  .session-rating {
    display: inline-flex;
    gap: 3px;
  }

  .session-rating .dot {
    width: 7px;
    height: 7px;
    border-radius: 50%;
    border: 1px solid var(--ink-dim);
  }

  .session-rating .dot.on {
    background: var(--ink-dim);
  }

  .session-actions {
    grid-area: actions;
    display: flex;
    align-items: center;
    justify-content: flex-end;
    gap: var(--space-1);
    margin: -6px calc(-1 * var(--space-2)) 0 0;
  }

  .session-actions.confirming {
    grid-area: auto / 1 / auto / -1;
    flex-wrap: wrap;
    justify-content: flex-start;
    margin: var(--space-2) 0 0;
    padding: var(--space-2) var(--space-3);
    border-radius: var(--radius-md);
    background: var(--bg-raised);
  }

  .session-delete-question {
    flex: 1 1 100%;
    color: var(--ink);
    font-size: var(--text-sm);
  }

  .session-editor {
    grid-area: auto / 1 / auto / -1;
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
    gap: var(--space-3) var(--space-4);
    padding: var(--space-3);
    margin-top: var(--space-2);
    border-radius: var(--radius-md);
    background: var(--bg-raised);
    border: 1px solid var(--line-soft);
  }

  .session-editor label,
  .session-editor .pair {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
  }

  .session-editor .pair-fields {
    display: flex;
    gap: var(--space-2);
  }

  .session-editor .pair-fields input {
    width: 0;
    flex: 1;
  }

  .session-editor .wide,
  .session-editor .actions {
    grid-column: 1 / -1;
  }


  .goals {
    display: grid;
    gap: var(--space-5);
    max-width: 760px;
  }

  .goal-scope {
    margin: 0 0 var(--space-4);
    font-size: var(--text-xl);
    font-family: var(--font-display);
  }

  .targets {
    list-style: none;
    margin: 0 0 var(--space-4);
    padding: 0;
    display: flex;
    gap: var(--space-7);
    flex-wrap: wrap;
  }

  .targets li {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
  }

  .target-figure {
    font: var(--weight-bold) var(--readout-md) / 1.1 var(--font-ui);
    font-variant-numeric: var(--figures-readout);
  }

  .plan-actions {
    margin-top: var(--space-4);
  }

  .goal-notes-list {
    margin: var(--space-3) 0 0;
    padding-left: var(--space-5);
    color: var(--ink-dim);
    line-height: var(--leading-body);
  }


  .history {
    display: grid;
    gap: var(--space-5);
  }

  .totals {
    margin: 0 0 var(--space-4);
    font-size: var(--text-lg);
  }

  .columns {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
    gap: var(--space-6);
  }

  .spent {
    list-style: none;
    padding: 0;
    margin: 0;
    display: flex;
    flex-direction: column;
    font-size: var(--text-md);
  }

  .spent li {
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    gap: var(--space-3);
    padding: var(--space-2) 0;
    border-bottom: 1px solid var(--line-soft);
  }

  .spent li:last-child {
    border-bottom: 0;
  }

  .spent a {
    color: var(--ink);
  }

  .spent a:hover {
    color: var(--accent-strong);
  }


  .weeks {
    list-style: none;
    padding: 0;
    margin: 0;
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(min(100%, 420px), 1fr));
    gap: var(--space-4);
  }

  .past-week {
    background: var(--surface);
    border: 1px solid var(--line-soft);
    border-radius: var(--radius-lg);
    padding: var(--space-4) var(--space-5);
  }

  .week-head {
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    gap: var(--space-3);
    margin-bottom: var(--space-3);
    flex-wrap: wrap;
  }

  .week-label {
    font-family: var(--font-display);
    font-size: var(--text-xl);
  }

  .week-facts {
    color: var(--ink-dim);
    font-size: var(--text-sm);
    font-variant-numeric: tabular-nums;
  }

  .reflection {
    margin-top: var(--space-3);
    padding-top: var(--space-3);
    border-top: 1px solid var(--line-soft);
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
  }

  .question {
    margin: 0;
    font-size: var(--text-md);
    font-weight: var(--weight-semibold);
    color: var(--ink);
  }

  .answers {
    display: flex;
    gap: var(--space-2);
    flex-wrap: wrap;
  }

  .reflection-text {
    width: 100%;
    resize: vertical;
    font: inherit;
    color: var(--ink);
    padding: var(--space-2) var(--space-3);
  }


  .goal-form {
    display: flex;
    flex-direction: column;
    gap: var(--space-4);
    color: var(--ink);
  }

  .goal-form > .quiet {
    margin: calc(-1 * var(--space-3)) 0 0;
  }

  .form-row {
    display: flex;
    align-items: center;
    gap: var(--space-3);
    flex-wrap: wrap;
    font-size: var(--text-md);
  }

  .form-row input[type="checkbox"] {
    width: 20px;
    height: 20px;
    accent-color: var(--accent);
  }

  .form-row.wide {
    align-items: stretch;
    flex-direction: column;
    gap: var(--space-2);
  }

  .minutes-target {
    width: 96px;
  }

  .close-body {
    display: flex;
    flex-direction: column;
    gap: var(--space-4);
    color: var(--ink);
  }

  .close-summary {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: var(--space-3);
    flex-wrap: wrap;
  }

  .close-what {
    font-family: var(--font-display);
    font-style: italic;
    font-size: var(--text-lg);
  }

  .close-length {
    display: flex;
    flex-direction: column;
    align-items: flex-end;
  }

  .close-clock {
    font: var(--weight-bold) var(--readout-md) / 1.1 var(--font-ui);
    font-variant-numeric: var(--figures-readout);
  }

  .rating-head {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: var(--space-3);
    margin-bottom: calc(-1 * var(--space-2));
  }

  /* Five big squares a thumb can find. */
  .close-body :global(.close-rating) {
    display: flex;
    width: 100%;
  }

  .close-body :global(.close-rating .ui-segment) {
    flex: 1;
    justify-content: center;
    height: var(--target-lg);
    font-size: var(--text-2xl);
    font-variant-numeric: var(--figures-readout);
  }

  .close-note {
    width: 100%;
    min-height: var(--target-md);
  }

  .count-choice {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    margin: 0;
    padding: var(--space-3) var(--space-4);
    border: 1px solid var(--line-soft);
    border-radius: var(--radius-md);
    background: var(--bg-raised);
  }

  .close-gap {
    padding: 0;
    margin-bottom: var(--space-1);
    color: var(--ink);
    font-size: var(--text-md);
  }

  .count-choice label {
    display: flex;
    align-items: center;
    gap: var(--space-3);
    min-height: var(--target-sm);
    font-size: var(--text-md);
    font-variant-numeric: var(--figures-readout);
    cursor: pointer;
  }

  .count-choice input {
    flex: none;
    width: 20px;
    height: 20px;
    margin: 0;
    accent-color: var(--accent);
  }

  .let-go-notice {
    display: flex;
    align-items: center;
    gap: var(--space-3);
    flex-wrap: wrap;
  }

  .let-go-notice > span {
    flex: 1 1 260px;
  }

  .close-body :global(.clear-rating),
  .close-body :global(.discard-live) {
    align-self: flex-start;
    margin: calc(-1 * var(--space-2)) 0 0 calc(-1 * var(--space-3));
  }

  .discard-question {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: var(--space-2);
    padding: var(--space-2) var(--space-3);
    border-radius: var(--radius-md);
    background: var(--bg-raised);
    font-size: var(--text-sm);
  }

  .discard-question > span {
    flex: 1 1 100%;
  }

  .unsaved-notice {
    display: flex;
    align-items: center;
    gap: var(--space-3);
    flex-wrap: wrap;
  }

  .unsaved-notice > span {
    flex: 1 1 260px;
  }

  :global(.close-session .ui-dialog-actions) {
    flex-wrap: nowrap;
  }

  :global(.close-session .ui-dialog-actions .keep-going) {
    flex: 1;
  }

  :global(.close-session .ui-dialog-actions .save-session) {
    flex: 2;
  }
</style>
