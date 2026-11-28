<script>
  // Asks about a timer session too long to take on trust, on whichever page is
  // open (see sessionChecks.js). The session is already stored.
  import { untrack } from "svelte";
  import { api, ApiError } from "./api.js";
  import { formatDuration, shortDate } from "./practice.js";
  import {
    CHECKS_CHANGED,
    PRACTICE_GAP_SECONDS,
    SESSION_SETTLED,
    attachSessionId,
    confirmCheckedSession,
    findCheckedSession,
    inGigMode,
    pendingChecks,
    serverSkewMs,
    settleCheck,
  } from "./sessionChecks.js";

  // A beacon sent as the last page closed can land after this page asks, so a
  // session not found yet is looked for again a few times.
  const LOOKUP_ATTEMPTS = 5;
  const LOOKUP_DELAY_MS = 1000;
  // A confirm that couldn't reach the server is retried with a growing wait, so
  // a restarting server is neither hammered nor given up on.
  const CONFIRM_RETRY_MS = 1000;
  const CONFIRM_RETRY_MAX_MS = 60_000;
  const confirmFailures = new Map();
  let confirmTimer = null;

  function retryConfirm(key) {
    const failures = (confirmFailures.get(key) ?? 0) + 1;
    confirmFailures.set(key, failures);
    if (confirmTimer != null) return;
    const delay = Math.min(CONFIRM_RETRY_MS * 2 ** (failures - 1), CONFIRM_RETRY_MAX_MS);
    confirmTimer = setTimeout(() => {
      confirmTimer = null;
      resolve();
    }, delay);
  }

  let checks = $state([]);
  // Checks whose session has been seen on the server since this page loaded;
  // nothing is offered for any other.
  let confirmed = $state([]);
  let gig = $state(inGigMode());
  let minutes = $state("");
  let busy = $state(false);
  let error = $state("");
  let shownKey = null;
  const attempts = new Map();

  let ready = $derived(checks.filter((c) => c.id != null && confirmed.includes(c.key)));
  let current = $derived(ready[0] ?? null);

  $effect(() => {
    if (current && current.key !== shownKey) {
      shownKey = current.key;
      minutes = String(Math.max(1, Math.round(current.seen / 60)));
      error = "";
    }
  });

  // How far the server's clock runs ahead of this device's, from the last
  // listing's Date header - see sessionChecks.serverSkewMs.
  let skewMs = 0;

  /** This check's piece and day, as stored, with the listing's Date header. */
  async function sessionsFor(check) {
    const { sessions, date } = await api.sessionsWithDate({
      score_id: check.scoreId,
      start: check.localDate,
      end: check.localDate,
      limit: 1000,
    });
    skewMs = serverSkewMs(date);
    return sessions;
  }

  /** Drop a check whose session is gone or is no longer that session -
   * without a word, since there is nothing left to ask about. */
  function forget(check) {
    confirmed = confirmed.filter((key) => key !== check.key);
    settleCheck(check.key);
  }

  let resolving = false;
  let again = false;

  async function resolve() {
    if (resolving) {
      again = true;
      return;
    }
    resolving = true;
    try {
      const list = pendingChecks();
      checks = list;
      const claimed = new Set(list.filter((c) => c.id != null).map((c) => c.id));
      for (const check of list) {
        if (check.id != null) {
          if (confirmed.includes(check.key)) continue;
          try {
            if (confirmCheckedSession(await sessionsFor(check), check)) {
              confirmed = [...confirmed, check.key];
            } else {
              forget(check);
            }
            confirmFailures.delete(check.key);
          } catch {
            // Not confirmed, so not offered until a later try gets an answer.
            retryConfirm(check.key);
          }
          continue;
        }
        const tried = attempts.get(check.key) ?? 0;
        if (tried >= LOOKUP_ATTEMPTS) continue;
        attempts.set(check.key, tried + 1);
        try {
          const rows = await sessionsFor(check);
          const found = findCheckedSession(rows, check, claimed, skewMs);
          if (found) {
            claimed.add(found.id);
            confirmed = [...confirmed, check.key];
            attachSessionId(check.key, found.id);
            continue;
          }
        } catch {
          // Looked for again below, or on the next load.
        }
        setTimeout(resolve, LOOKUP_DELAY_MS);
      }
      checks = pendingChecks();
    } finally {
      resolving = false;
    }
    if (again) {
      again = false;
      resolve();
    }
  }

  // Untracked: resolve() rewrites `checks`, and a run that depended on it
  // would start itself again.
  $effect(() => {
    untrack(resolve);
    const refresh = () => {
      gig = inGigMode();
      resolve();
    };
    window.addEventListener(CHECKS_CHANGED, refresh);
    // Another tab answering the same question.
    window.addEventListener("storage", refresh);
    return () => {
      window.removeEventListener(CHECKS_CHANGED, refresh);
      window.removeEventListener("storage", refresh);
      clearTimeout(confirmTimer);
      confirmTimer = null;
    };
  });

  function settled(check, detail) {
    settleCheck(check.key);
    window.dispatchEvent(new CustomEvent(SESSION_SETTLED, { detail: { id: check.id, ...detail } }));
  }

  /** Change the stored session, after checking again that the row under this
   * id is still that session: ids are reused after a delete. */
  async function act(work) {
    const check = current;
    if (!check) return;
    busy = true;
    error = "";
    try {
      if (!confirmCheckedSession(await sessionsFor(check), check)) {
        forget(check);
        return;
      }
      await work(check);
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) {
        forget(check);
      } else {
        error = e?.message ?? "Could not change that session.";
      }
    } finally {
      busy = false;
    }
  }

  function keep() {
    if (current) settleCheck(current.key);
  }

  function trim(seconds) {
    if (!Number.isFinite(seconds) || seconds < 60) {
      error = "Enter a number of minutes to keep, or discard the session.";
      return;
    }
    if (seconds > current.stored) {
      error = `That is longer than the ${formatDuration(current.stored)} saved.`;
      return;
    }
    return act(async (check) => {
      await api.patchSession(check.id, { seconds });
      settled(check, { seconds });
    });
  }

  function discard() {
    return act(async (check) => {
      await api.deleteSession(check.id);
      settled(check, { deleted: true });
    });
  }
</script>

<!-- Held during gig mode. The hidden marker tells "held" from "not ready yet". -->
{#if current && gig}
  <span class="session-check-held" data-session={current.id} hidden></span>
{/if}
{#if current && !gig}
  <section class="session-check" data-session={current.id} aria-label="Check a long practice session">
    <p class="check-text">
      Practice on {#if current.title}<span class="check-piece">{current.title}</span> on
      {/if}{shortDate(current.localDate)} ran {formatDuration(current.total)}{#if current.unseen >= PRACTICE_GAP_SECONDS},
        and for {formatDuration(current.unseen)} of it the timer could not run - the page was
        suspended in the background, or the device was asleep{/if}.
      {#if current.total > current.stored}
        One session holds at most {formatDuration(current.stored)}, so that much was saved.
      {:else}
        All of it was saved.
      {/if}
      {#if ready.length > 1}
        <span class="check-label">({ready.length - 1} more to check after this one.)</span>
      {/if}
    </p>
    <div class="check-row">
      <button class="keep-all" onclick={keep} disabled={busy}>
        Keep {formatDuration(current.stored)}
      </button>
      {#if current.unseen >= PRACTICE_GAP_SECONDS && current.seen >= 60}
        <button class="keep-seen" onclick={() => trim(current.seen)} disabled={busy}>
          Keep {formatDuration(current.seen)}, the time the timer was seen running
        </button>
      {/if}
      <span class="check-label">or keep</span>
      <input
        class="check-minutes"
        type="number"
        min="1"
        max={Math.floor(current.stored / 60)}
        bind:value={minutes}
      />
      <span class="check-label">minutes</span>
      <button
        class="keep-minutes"
        onclick={() => trim(Math.round(Number(minutes) * 60))}
        disabled={busy}
      >
        Keep that
      </button>
      <button class="ghost discard-session" onclick={discard} disabled={busy}>
        Discard it
      </button>
    </div>
    {#if error}
      <p class="check-label check-error">{error}</p>
    {/if}
  </section>
{/if}

<style>
  /* Over whatever page is open: the question outlives the viewer it was
     raised in. Not styled as a failure. */
  .session-check {
    position: fixed;
    /* Clear of the app's nav where there is one (AppShell.svelte). */
    left: calc(16px + var(--nav-clearance-left, 0px));
    right: 16px;
    bottom: calc(16px + var(--nav-clearance-bottom, 0px));
    /* Above the page, below any dialog and its backdrop (20 and up). */
    z-index: 10;
    max-width: 760px;
    margin: 0 auto;
    display: flex;
    flex-direction: column;
    gap: 8px;
    padding: 12px 16px;
    border: 1px solid var(--line);
    border-radius: 8px;
    background: var(--bg-raised);
    box-shadow: var(--shadow-popover);
  }

  .check-text {
    margin: 0;
    font-size: 14px;
    color: var(--brass-bright);
    font-variant-numeric: tabular-nums;
  }

  .check-row {
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
  }

  .check-piece {
    font-weight: 600;
  }

  .check-label {
    font-size: 13px;
    color: var(--ink-dim);
  }

  .check-error {
    margin: 0;
  }

  .check-minutes {
    width: 76px;
  }
</style>
