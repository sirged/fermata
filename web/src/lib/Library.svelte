<script>
  import { untrack } from "svelte";

  import { api, TRASH_STATUS } from "./api.js";
  import AddToSetlist from "./AddToSetlist.svelte";
  import { identityLabel } from "./identity.js";
  import { hasCommandModifier, isTypingTarget } from "./keys.js";
  import { debounced, wideScreen } from "./media.svelte.js";
  import { readPref, writePref } from "./storage.js";
  import LibraryContinue from "./LibraryContinue.svelte";
  import LibraryDetail from "./LibraryDetail.svelte";
  import LibraryPiece from "./LibraryPiece.svelte";
  import {
    SORTS,
    activeFilterCount,
    continueCandidates,
    knownSort,
    playedGroup,
    sortScores,
  } from "./library-view.js";
  import { localDay } from "./practice.js";
  import { scoreHref } from "./folio.js";
  import { keySignatureLabel } from "./provenance.js";
  import Button from "./ui/Button.svelte";
  import Chip from "./ui/Chip.svelte";
  import Icon from "./ui/Icon.svelte";
  import IconButton from "./ui/IconButton.svelte";
  import Kbd from "./ui/Kbd.svelte";
  import Segmented from "./ui/Segmented.svelte";
  import StatusMark from "./ui/StatusMark.svelte";

  let scores = $state([]);
  let collections = $state([]);
  let tags = $state([]);
  let search = $state("");
  let collection = $state("");
  let kind = $state("");
  let tag = $state("");
  let favorite = $state(false);
  let practiced = $state("");
  let transcribed = $state("");
  // #8: strings, so "0" (no sharps or flats) survives api.scores()'s truthy check.
  let key = $state("");
  let difficulty = $state("");
  // Pieces with bars still to check, narrowed here: the server already sends every count.
  let toProof = $state(false);
  let filtersOpen = $state(false);

  // Grid or list and the order, kept per device.
  const VIEW_KEY = "fermata.libraryView";
  const SORT_KEY = "fermata.librarySort";
  let view = $state(readPref(VIEW_KEY, "grid", ["grid", "list"]));
  let sort = $state(knownSort(readPref(SORT_KEY, "title")));
  $effect(() => {
    writePref(VIEW_KEY, view);
  });
  $effect(() => {
    writePref(SORT_KEY, sort);
  });

  // The whole library, for the chip counts, which mustn't shrink as a search narrows the list.
  let totals = $state(null);
  // The piece last played, for the Continue card, and its session.
  let resume = $state(null);
  let scan = $state(null);
  let loading = $state(true);
  // A refresh's query was rejected (#299). Checked before `scores.length`, so the
  // previous answer never sits under a filter it doesn't describe.
  let loadError = $state("");
  let uploadInput;
  let showDuplicates = $state(false);
  let duplicates = $state([]);
  let duplicatesLoading = $state(false);
  let duplicatesError = $state("");

  // Managing the library (#56), the only part that writes to someone's files:
  // Organise is a mode so a stray tap can't start it, and nothing is a drag.
  let organising = $state(false);
  let selected = $state([]);
  let notice = $state("");
  let busy = $state(false);
  // Uploads refused because a file already has the path (#293), one per file
  // awaiting a decision. `file` is kept so Replace can resend it unasked.
  let uploadConflicts = $state([]);

  let folders = $state([]);
  let moveOpen = $state(false);
  let moveError = $state("");
  let targetFolder = $state(null);
  let newFolderName = $state("");
  let movePlan = $state(null);
  let renamingFolder = $state(false);
  let renameTo = $state("");
  let renamePlan = $state(null);

  let deleteOpen = $state(false);
  let deleteError = $state("");
  // The selection going into a setlist - see AddToSetlist.svelte.
  let setlistOpen = $state(false);

  let showTrash = $state(false);
  let trashItems = $state([]);
  let trashLoading = $state(false);
  let trashError = $state("");
  let destroyConfirmId = $state(null);

  const selectedScores = $derived(scores.filter((s) => selected.includes(s.id)));
  const blockedLines = $derived((movePlan ?? []).filter((line) => line.status === "blocked"));

  function toggleSelected(score, ev) {
    if (!organising) return;
    ev.preventDefault();
    ev.stopPropagation();
    selected = selected.includes(score.id)
      ? selected.filter((id) => id !== score.id)
      : [...selected, score.id];
  }

  function leaveOrganising() {
    organising = false;
    selected = [];
    moveOpen = false;
    deleteOpen = false;
    setlistOpen = false;
    transcribeOpen = false;
    stopTranscribePoll();
  }

  async function loadFolders() {
    folders = await api.folders();
  }

  async function openMove() {
    moveError = "";
    movePlan = null;
    renamingFolder = false;
    renamePlan = null;
    targetFolder = null;
    newFolderName = "";
    try {
      await loadFolders();
    } catch (err) {
      // Opened anyway: the dialog can still say what went wrong, and Cancel.
      folders = [];
      moveError = err?.message ?? "Fermata could not list your folders.";
    }
    moveOpen = true;
  }

  // The preview is the server's dry run of the same move; a browser-side plan would be a different operation's.
  async function previewMove(folder) {
    targetFolder = folder;
    moveError = "";
    movePlan = null;
    try {
      const result = await api.moveScores(selected, folder, true);
      movePlan = result.moves;
    } catch (err) {
      moveError = err?.message ?? "Fermata could not work out what that would do.";
    }
  }

  async function applyMove() {
    if (targetFolder === null || blockedLines.length) return;
    busy = true;
    moveError = "";
    try {
      const result = await api.moveScores(selected, targetFolder, false);
      notice = `Moved ${result.moved} score${result.moved === 1 ? "" : "s"} to ${
        targetFolder || "the library root"
      }.`;
      moveOpen = false;
      leaveOrganising();
      await refresh();
    } catch (err) {
      moveError = err?.message ?? "Fermata could not move those.";
    } finally {
      busy = false;
    }
  }

  async function createFolder() {
    const name = newFolderName.trim();
    if (!name) return;
    moveError = "";
    try {
      const path = targetFolder ? `${targetFolder}/${name}` : name;
      const created = await api.createFolder(path);
      newFolderName = "";
      await loadFolders();
      await previewMove(created.created);
    } catch (err) {
      moveError = err?.message ?? "Fermata could not create that folder.";
    }
  }

  async function previewFolderRename() {
    renamePlan = null;
    moveError = "";
    try {
      const result = await api.renameFolder(targetFolder, renameTo.trim(), true);
      renamePlan = result.moves;
    } catch (err) {
      moveError = err?.message ?? "Fermata could not work out what that would do.";
    }
  }

  async function applyFolderRename() {
    busy = true;
    moveError = "";
    try {
      const from = targetFolder;
      const result = await api.renameFolder(from, renameTo.trim(), false);
      notice = `Renamed ${from} to ${result.to_path}; ${result.moved} score${
        result.moved === 1 ? "" : "s"
      } moved with it.`;
      moveOpen = false;
      leaveOrganising();
      await refresh();
    } catch (err) {
      moveError = err?.message ?? "Fermata could not rename that folder.";
    } finally {
      busy = false;
    }
  }

  // ScoreDeleteOut's four `_kept` counts summed over the selection, plus files
  // moved (#284). Per-score facts are left out: the trash list shows each in place.
  function trashReceipt(receipts) {
    let sessions = 0;
    let transcriptions = 0;
    let tags = 0;
    let goals = 0;
    let filesMoved = 0;
    for (const result of receipts) {
      sessions += result.practice_sessions_kept;
      transcriptions += result.transcriptions_kept;
      tags += result.tags_kept;
      goals += result.goals_kept;
      if (result.file_moved) filesMoved += 1;
    }
    const count = receipts.length;
    const movedNote =
      filesMoved === count
        ? "every file moved to Trash"
        : filesMoved === 0
          ? "no file needed moving"
          : `${filesMoved} of ${count} file${count === 1 ? "" : "s"} moved to Trash`;
    return (
      `Moved ${count} score${count === 1 ? "" : "s"} to the trash - ${movedNote}. ` +
      `${sessions} practice session${sessions === 1 ? "" : "s"}, ${transcriptions} ` +
      `transcription${transcriptions === 1 ? "" : "s"}, ${tags} tag${tags === 1 ? "" : "s"} ` +
      `and ${goals} goal${goals === 1 ? "" : "s"} are still attached - nothing was destroyed. ` +
      `They are in Trash until you say otherwise.`
    );
  }

  // One line per reason, naming its first score: after a lock timeout every score
  // left fails for the same reason, and a line each would bury it.
  function notMovedLines(notMoved) {
    const byReason = new Map();
    for (const r of notMoved) {
      const group = byReason.get(r.reason);
      if (group) group.push(r);
      else byReason.set(r.reason, [r]);
    }
    const nameOf = (r) =>
      r.title ?? scores.find((s) => s.id === r.score_id)?.title ?? `Score #${r.score_id}`;
    return [...byReason].map(([reason, group]) =>
      group.length === 1
        ? `${nameOf(group[0])} - ${reason}`
        : `${nameOf(group[0])} and ${group.length - 1} more - ${reason}`,
    );
  }

  // One request, answered per score: a failure stays selected with its reason,
  // the rest leave the selection, so pressing again retries only what's left.
  async function applyDelete() {
    busy = true;
    deleteError = "";
    try {
      const { results } = await api.trashScores(selected);
      const receipts = results
        .filter((r) => r.status === TRASH_STATUS.trashed)
        .map((r) => r.receipt);
      const notMoved = results.filter((r) => r.status === TRASH_STATUS.notMoved);
      const alreadyGone = results.length - receipts.length - notMoved.length;
      const notMovedIds = new Set(notMoved.map((r) => r.score_id));
      selected = selected.filter((id) => notMovedIds.has(id));

      const goneNote = alreadyGone
        ? ` ${alreadyGone} of the chosen scores ${alreadyGone === 1 ? "was" : "were"} ` +
          "already in the trash or no longer there."
        : "";
      if (receipts.length) notice = trashReceipt(receipts) + goneNote;
      else if (alreadyGone) notice = `Nothing needed moving.${goneNote}`;

      if (notMoved.length) {
        deleteError =
          (notMoved.length === 1
            ? "1 score could not be moved to the trash and is still selected: "
            : `${notMoved.length} scores could not be moved to the trash and are still selected: `) +
          notMovedLines(notMoved).join("; ");
      } else {
        deleteOpen = false;
        leaveOrganising();
      }
      await refresh();
    } catch (err) {
      const message = err?.message ?? "Fermata could not delete those.";
      // A request with no usable answer may still have trashed some, so the trash is
      // read back (not the grid: its filters can hide a live, chosen score).
      try {
        const inTrash = new Set((await api.trash()).map((s) => s.id));
        selected = selected.filter((id) => !inTrash.has(id));
      } catch {
        // Nothing more is known, so the selection stays as it was.
      }
      await refresh();
      if (selected.length) {
        deleteError = message;
      } else {
        notice = `${message} - but every chosen score is in the trash now.`;
        deleteOpen = false;
        leaveOrganising();
      }
    } finally {
      busy = false;
    }
  }

  // As refresh(): a failure replaces the list rather than leaving an old answer standing.
  async function loadTrash() {
    trashLoading = true;
    try {
      trashItems = await api.trash();
      trashError = "";
    } catch (err) {
      trashError = err?.message ?? "Fermata could not load the trash.";
    } finally {
      trashLoading = false;
    }
  }

  $effect(() => {
    if (!showTrash) return;
    loadTrash();
  });

  async function restore(score) {
    busy = true;
    try {
      const result = await api.restoreScore(score.id);
      // `file_restored` false means the file was gone from the trash and the score
      // came back flagged missing (#284).
      notice = !result.file_restored
        ? `${score.title} is back in your library, but there was no file in Trash to restore - ` +
          `it will show as missing until a file turns up at ${result.restored_to}.`
        : result.restored_to === result.restored_from
          ? `${score.title} is back at ${result.restored_to}.`
          : `${score.title} is back, at ${result.restored_to} - something else had taken ` +
            `${result.restored_from}, and Fermata did not overwrite it.`;
      await loadTrash();
      await refresh();
    } catch (err) {
      notice = err?.message ?? "Fermata could not put that back.";
    } finally {
      busy = false;
    }
  }

  async function destroy(score) {
    busy = true;
    try {
      const result = await api.destroyScore(score.id);
      // ScorePurgeOut's kept and destroyed facts (#284), so removing the file on disk
      // reads differently from finding none there.
      const fileNote = result.file_deleted
        ? "its file is deleted too"
        : "it had no file on disk to delete";
      notice =
        `${result.title} is gone for good, with ${result.tags_destroyed} tag${
          result.tags_destroyed === 1 ? "" : "s"
        } and ${result.transcriptions_destroyed} transcription${
          result.transcriptions_destroyed === 1 ? "" : "s"
        } - ${fileNote}. ${result.practice_sessions_kept} practice session${
          result.practice_sessions_kept === 1 ? "" : "s"
        } and ${result.goals_kept} goal${result.goals_kept === 1 ? "" : "s"} stayed in your history.`;
      destroyConfirmId = null;
      await loadTrash();
      await refresh();
    } catch (err) {
      notice = err?.message ?? "Fermata could not destroy that.";
    } finally {
      busy = false;
    }
  }
  // Which build is running (#119), fetched once quietly so a stale deployment is
  // obvious; null renders as nothing.
  let buildInfo = $state(null);
  const buildLabel = $derived(
    buildInfo
      ? buildInfo.commit === "dev"
        ? `v${buildInfo.version} (dev)`
        : `v${buildInfo.version} (${buildInfo.commit}, ${buildInfo.built})`
      : "",
  );

  // The identity a trusted reverse proxy vouched for (#16), fetched once like
  // buildInfo; nothing while proxy auth is off.
  let me = $state(null);
  const identity = $derived(identityLabel(me));

  const KINDS = [
    ["", "All"],
    ["notation", "Notation"],
    ["tab", "Tab"],
    ["both", "Notation + Tab"],
    ["unknown", "Unsorted"],
  ];

  // A scanned library transcribes itself (#190): "Transcribed" is what a bulk pass
  // could read, "Not transcribed" the non-extractable plus anything not reached yet.
  const TRANSCRIBED = [
    ["", "Any transcription"],
    ["yes", "Transcribed"],
    ["no", "Not transcribed"],
  ];

  // Mirrors the server's ranges (api_models MIN/MAX_KEY_FIFTHS, MIN/MAX_DIFFICULTY).
  // "No key signature" under "Any key" would read as no filter, so 0 gets its own words.
  function keyFilterLabel(fifths) {
    return fifths === 0 ? "No sharps or flats (0)" : keySignatureLabel(fifths);
  }

  const KEY_FILTERS = [
    ["", "Any key"],
    ...Array.from({ length: 15 }, (_, i) => i - 7).map((fifths) => [
      String(fifths),
      keyFilterLabel(fifths),
    ]),
  ];
  const DIFFICULTY_FILTERS = [
    ["", "Any difficulty"],
    ...[1, 2, 3, 4, 5].map((n) => [String(n), "★".repeat(n) + "☆".repeat(5 - n)]),
  ];

  // Whether anything narrows the server's list; with nothing set it is the whole library and doubles as the totals.
  function narrowed() {
    return !!(search || collection || kind || tag || favorite || practiced || transcribed || key || difficulty);
  }

  // `keepTotals` for a filter change, which leaves the held totals true.
  async function refresh({ keepTotals = false } = {}) {
    loading = true;
    const wantTotals = narrowed() && !(keepTotals && totals);
    try {
      let all;
      [scores, collections, tags, all] = await Promise.all([
        // The browser's `today` (see api.js), so practiced=recent/neglected window on the
        // practice page's day, not the server's UTC date (#299).
        api.scores({
          search,
          collection,
          kind,
          tag,
          favorite,
          practiced,
          transcribed,
          key,
          difficulty,
          today: localDay(),
        }),
        api.collections(),
        api.tags(),
        wantTotals ? api.scores({}) : null,
      ]);
      if (!narrowed()) totals = scores;
      else if (all) totals = all;
      loadError = "";
    } catch (err) {
      // A skewed clock sends a `today` the server rejects with 422 (#299); uncaught,
      // `scores` would keep the previous query's answer under the current filter.
      loadError = err?.message ?? "Fermata could not load the library.";
    } finally {
      loading = false;
    }
  }

  $effect(() => {
    // re-query whenever a filter changes
    void search, collection, kind, tag, favorite, practiced, transcribed, key, difficulty;
    return debounced(() => refresh({ keepTotals: true }), 150);
  });

  async function loadDuplicates() {
    duplicatesLoading = true;
    try {
      duplicates = await api.duplicates();
      duplicatesError = "";
    } catch (err) {
      duplicatesError = err?.message ?? "Fermata could not look for duplicates.";
    } finally {
      duplicatesLoading = false;
    }
  }

  $effect(() => {
    if (!showDuplicates) return;
    loadDuplicates();
  });

  // Quiet extras; a failure leaves them blank, as while loading.
  $effect(() => {
    api.version().then(
      (v) => (buildInfo = v),
      (err) => console.error("build version did not load", err),
    );
  });

  $effect(() => {
    api.me().then(
      (m) => (me = m),
      (err) => console.error("signed-in identity did not load", err),
    );
  });

  // The scan poll (#223, #250), always on so a scan started elsewhere shows.
  // `finished_at` is watched too: a small scan can start and end between polls.
  let scanPollTimer;
  let scanPollCancelled = true;
  let wasScanning = false;
  let lastScanFinishedAt;

  async function pollScan() {
    clearTimeout(scanPollTimer);
    let nextDelay = 15000;
    try {
      const status = await api.scanStatus();
      if (scanPollCancelled) return;
      scan = status;
      if (status.scanning) {
        wasScanning = true;
        nextDelay = 1500;
      } else {
        const finishedAt = status.finished_at ?? null;
        const landed = lastScanFinishedAt !== undefined && finishedAt !== lastScanFinishedAt;
        if (wasScanning || landed) {
          refresh();
          // A tracked scan just finished: the likeliest moment an automatic transcription
          // pass (#190) began, so check now rather than wait out the batch poll's interval.
          nudgeBackgroundBatchPoll();
        }
        wasScanning = false;
        lastScanFinishedAt = finishedAt;
      }
    } catch (err) {
      console.error("scan status check did not complete", err);
    } finally {
      if (!scanPollCancelled) {
        scanPollTimer = setTimeout(pollScan, nextDelay);
      }
    }
  }

  // Check now, for a scan this page just started. Callers pass 800ms: sooner
  // reads a status the scan thread hasn't written yet.
  function nudgeScanPoll(delay = 0) {
    if (scanPollCancelled) return;
    clearTimeout(scanPollTimer);
    scanPollTimer = setTimeout(pollScan, delay);
  }

  $effect(() => {
    scanPollCancelled = false;
    pollScan();
    return () => {
      scanPollCancelled = true;
      clearTimeout(scanPollTimer);
    };
  });

  // A bulk pass this page didn't start (#190). `transcribeOpen` is read with
  // `untrack`, or opening the dialog would restart the loop.
  let backgroundBatchTimer;
  let backgroundBatchCancelled = true;
  let wasBackgroundBatchRunning = false;

  async function pollBackgroundBatch() {
    clearTimeout(backgroundBatchTimer);
    let nextDelay = 15000;
    try {
      if (!untrack(() => transcribeOpen)) {
        const status = await api.transcribeBatchStatus();
        if (backgroundBatchCancelled) return;
        if (status.running) {
          backgroundBatch = status;
          wasBackgroundBatchRunning = true;
          nextDelay = 3000;
        } else {
          if (closedPass) {
            // Matched by start time: a later pass from elsewhere isn't the one asked about.
            if (closedPass.startedAt == null || closedPass.startedAt === status.started_at) {
              notice = `The transcription pass finished: ${batchCounts(status)}`;
            }
            closedPass = null;
            refresh();
          } else if (wasBackgroundBatchRunning) refresh();
          wasBackgroundBatchRunning = false;
          backgroundBatch = null;
        }
      }
    } catch (err) {
      console.error("background transcription status check did not complete", err);
    } finally {
      if (!backgroundBatchCancelled) {
        backgroundBatchTimer = setTimeout(pollBackgroundBatch, nextDelay);
      }
    }
  }

  function nudgeBackgroundBatchPoll() {
    if (backgroundBatchCancelled) return;
    clearTimeout(backgroundBatchTimer);
    backgroundBatchTimer = setTimeout(pollBackgroundBatch, 0);
  }

  $effect(() => {
    backgroundBatchCancelled = false;
    pollBackgroundBatch();
    return () => {
      backgroundBatchCancelled = true;
      clearTimeout(backgroundBatchTimer);
    };
  });

  async function triggerScan() {
    try {
      await api.scan();
    } catch (err) {
      notice = err?.message ?? "Fermata could not start a scan.";
      return;
    }
    scan = { ...(scan ?? {}), scanning: true };
    // Set here, not left to the poll: a small library's scan can finish before the
    // first check, and this click must still end in a refresh.
    wasScanning = true;
    nudgeScanPoll(800);
  }

  // Bulk transcription (#55): start a pass, poll its status. Every score is shown,
  // skipped and failed too: the server promises no silent skip.
  let transcribeOpen = $state(false);
  let transcribeTarget = $state(null); // { kind: "ids", ids } | { kind: "collection", collection }
  let transcribeReconvert = $state(false);
  let transcribeError = $state("");
  let transcribeStatus = $state(null);
  let transcribePollTimer;
  // Bumped to retire a poll loop, so an in-flight check can't write into a closed dialog.
  let transcribePollRun = 0;
  // Set after several unanswered checks in a row; shown without blocking, as the pass runs anyway.
  let transcribePollError = $state("");
  // A pass this page didn't start, running now (#190), polled apart from the
  // dialog so a refused Start (see `!result.started`) isn't the first sign of it.
  let backgroundBatch = $state(null);
  // A pass started here whose dialog was closed, so the background poll can report how it went.
  let closedPass = null;

  function batchCounts(status) {
    return (
      `${status.transcribed} transcribed, ${status.already_transcribed} already had one, ` +
      `${status.non_extractable} not extractable, ` +
      (status.display_only ? `${status.display_only} not for transcribing, ` : "") +
      `${status.errored} errored.`
    );
  }

  const OUTCOME_LABEL = {
    already_transcribed: "already had one",
    non_extractable: "not extractable",
    display_only: "not for transcribing",
    errored: "error",
    transcribed: "transcribed",
  };

  function transcribeLineDetail(line) {
    if (line.outcome === "transcribed") {
      return line.bars_defective
        ? `${line.bars_defective} bar${line.bars_defective === 1 ? "" : "s"} do not add up`
        : "";
    }
    return line.reason ?? "";
  }

  function openTranscribeSelected() {
    transcribeTarget = { kind: "ids", ids: [...selected] };
    transcribeError = "";
    transcribeStatus = null;
    transcribePollError = "";
    transcribeReconvert = false;
    transcribeOpen = true;
  }

  function openTranscribeCollection(name) {
    transcribeTarget = { kind: "collection", collection: name };
    transcribeError = "";
    transcribeStatus = null;
    transcribePollError = "";
    transcribeReconvert = false;
    transcribeOpen = true;
  }

  // An unanswered check retries with a growing wait rather than ending: the pass
  // runs on regardless (a server restart is the usual cause).
  const TRANSCRIBE_POLL_MS = 800;
  const TRANSCRIBE_RETRY_MS = 1000;
  const TRANSCRIBE_RETRY_MAX_MS = 8000;
  const TRANSCRIBE_FAILURES_BEFORE_SAYING_SO = 3;

  function pollTranscribeBatch() {
    stopTranscribePoll();
    const run = transcribePollRun;
    let failures = 0;
    const poll = async () => {
      let delay = TRANSCRIBE_POLL_MS;
      try {
        const status = await api.transcribeBatchStatus();
        if (run !== transcribePollRun) return;
        transcribeStatus = status;
        failures = 0;
        transcribePollError = "";
        if (!status.running) {
          refresh();
          return;
        }
      } catch (err) {
        if (run !== transcribePollRun) return;
        failures += 1;
        console.error("transcription status check did not complete", err);
        if (failures >= TRANSCRIBE_FAILURES_BEFORE_SAYING_SO) {
          transcribePollError =
            "Fermata cannot reach the server to check on this pass, and keeps trying. The " +
            "pass itself carries on regardless - you can close this and come back.";
        }
        delay = Math.min(TRANSCRIBE_RETRY_MS * 2 ** (failures - 1), TRANSCRIBE_RETRY_MAX_MS);
      }
      transcribePollTimer = setTimeout(poll, delay);
    };
    transcribePollTimer = setTimeout(poll, 500);
  }

  function stopTranscribePoll() {
    transcribePollRun += 1;
    clearTimeout(transcribePollTimer);
  }

  $effect(() => () => stopTranscribePoll());

  async function startTranscribeBatch() {
    if (!transcribeTarget) return;
    busy = true;
    transcribeError = "";
    try {
      const opts = { reconvert: transcribeReconvert };
      if (transcribeTarget.kind === "collection") opts.collection = transcribeTarget.collection;
      const ids = transcribeTarget.kind === "ids" ? transcribeTarget.ids : null;
      const result = await api.transcribeBatch(ids, opts);
      if (!result.started) {
        // Refused: a pass is already running and its status came back, not one for this
        // selection. Adopting it would show someone else's progress as this one's (#190).
        transcribeError =
          `a pass over ${result.total} score${result.total === 1 ? "" : "s"} is already ` +
          "running in the background - your selection was not started. Try again once it " +
          "finishes.";
        return;
      }
      closedPass = null;
      if (!transcribeOpen) {
        // Closed some other way while starting (leaving Organise): the background poll reports it.
        closedPass = { startedAt: result.started_at ?? null };
        nudgeBackgroundBatchPoll();
        return;
      }
      transcribeStatus = result;
      pollTranscribeBatch();
    } catch (err) {
      transcribeError = err?.message ?? "Fermata could not start that.";
    } finally {
      busy = false;
    }
  }

  // Closing leaves a pass running: the background poll reports it and refreshes when it ends.
  function closeTranscribe() {
    stopTranscribePoll();
    transcribePollError = "";
    if (transcribeStatus && !transcribeStatus.running) {
      notice = batchCounts(transcribeStatus);
    } else if (transcribeStatus?.running) {
      notice =
        "The transcription pass carries on in the background - the library updates when it " +
        "finishes.";
      closedPass = { startedAt: transcribeStatus.started_at ?? null };
    }
    transcribeOpen = false;
    if (organising) leaveOrganising();
    // Checked now rather than after the background poll's idle wait.
    nudgeBackgroundBatchPoll();
  }

  // A scan refused because the missing files look like a mount problem needs a
  // person to say "I meant it", or the refusal repeats on every scan.
  let acknowledging = $state(false);
  let acknowledgeError = $state("");

  async function acknowledgeRemovals() {
    if (!scan?.acknowledge_token) return;
    acknowledging = true;
    acknowledgeError = "";
    try {
      await api.acknowledgeScan(scan.acknowledge_token);
      scan = { ...scan, scanning: true, refused: false };
      wasScanning = true;
      nudgeScanPoll(800);
    } catch (err) {
      // Usually the library changed while this was on screen, making the token stale on purpose.
      acknowledgeError =
        err?.message ?? "Fermata could not confirm that. Scan again and re-read the message.";
    } finally {
      acknowledging = false;
    }
  }

  async function onUpload(ev) {
    const files = [...ev.target.files];
    ev.target.value = "";
    // Cleared here: an all-409 batch adds no receipts, and the last upload's "Saved
    // as ..." would otherwise sit beside this batch's conflict.
    notice = "";
    // Collected so the uploads that landed don't wait on a decision about a 409 (#293).
    const receipts = [];
    const conflicts = [];
    for (const f of files) {
      try {
        const result = await api.upload(f);
        receipts.push(result.replaced ? `Replaced ${result.saved}` : `Saved as ${result.saved}`);
      } catch (err) {
        if (err?.status === 409) {
          conflicts.push({ file: f, message: err.message });
        } else {
          receipts.push(err?.message ?? `Fermata could not upload ${f.name}.`);
        }
      }
    }
    if (receipts.length) notice = receipts.join(" ");
    if (conflicts.length) uploadConflicts = [...uploadConflicts, ...conflicts];
    setTimeout(refresh, 1200);
  }

  async function replaceUpload(conflict) {
    try {
      const result = await api.upload(conflict.file, "Uploads", true);
      notice = `Replaced ${result.saved}`;
    } catch (err) {
      notice = err?.message ?? "Fermata could not replace that file.";
    } finally {
      uploadConflicts = uploadConflicts.filter((c) => c !== conflict);
      await refresh();
    }
  }

  function dismissUploadConflict(conflict) {
    uploadConflicts = uploadConflicts.filter((c) => c !== conflict);
  }

  async function toggleFavorite(score, ev = null) {
    ev?.preventDefault();
    ev?.stopPropagation();
    try {
      const updated = await api.patch(score.id, { favorite: !score.favorite });
      scores = scores.map((s) => (s.id === score.id ? updated : s));
      if (totals) totals = totals.map((s) => (s.id === score.id ? updated : s));
    } catch (err) {
      notice = err?.message ?? `Fermata could not change whether ${score.title} is a favourite.`;
    }
  }

  // --- Browsing -----------------------------------------------------------------

  const allOn = $derived(
    !collection && !favorite && !practiced && !tag && !toProof && !showDuplicates && !showTrash,
  );

  function showAll() {
    collection = "";
    favorite = false;
    practiced = "";
    tag = "";
    toProof = false;
    showDuplicates = false;
    showTrash = false;
  }

  // Back from Duplicates or Trash to the library, keeping its filters.
  function toLibrary() {
    showDuplicates = false;
    showTrash = false;
  }

  function chooseCollection(name) {
    collection = collection === name ? "" : name;
    toLibrary();
  }

  function chooseTag(name) {
    tag = tag === name ? "" : name;
    toLibrary();
  }

  const totalCount = $derived(totals?.length ?? null);
  const favouriteCount = $derived(totals ? totals.filter((s) => s.favorite).length : null);
  const toProofCount = $derived(totals ? totals.filter((s) => s.bars_to_check > 0).length : null);
  const filterCount = $derived(activeFilterCount({ kind, transcribed, key, difficulty }));
  const activeCollection = $derived(collections.find((c) => c.collection === collection) ?? null);

  function clearFilters() {
    kind = "";
    transcribed = "";
    key = "";
    difficulty = "";
  }

  const shown = $derived(sortScores(toProof ? scores.filter((s) => s.bars_to_check > 0) : scores, sort));
  const groups = $derived.by(() => {
    if (sort !== "played") return [{ label: null, items: shown }];
    const out = [];
    for (const score of shown) {
      const label = playedGroup(score.last_practiced, localDay());
      if (out.at(-1)?.label === label) out.at(-1).items.push(score);
      else out.push({ label, items: [score] });
    }
    return out;
  });

  // Only while the piece is still in the library.
  const showContinue = $derived(
    !!resume &&
      allOn &&
      !narrowed() &&
      !organising &&
      !loadError &&
      (!totals || totals.some((s) => s.id === resume.score.id)),
  );

  // The piece in the wide-screen pane: the one chosen, or the first, so it's never blank.
  let chosenId = $state(null);
  const paneScore = $derived(shown.find((s) => s.id === chosenId) ?? shown[0] ?? null);
  const paneOn = $derived(wideScreen.current && !showTrash && !showDuplicates);

  // Said aloud: a pointer's first press only shows a piece, which nothing else tells a screen reader.
  let paneAnnouncement = $state("");

  // Beside the detail pane a pointer's first press shows the piece and a second
  // opens it; Enter (detail 0) opens at once. New-tab clicks are the browser's.
  function openPiece(score, ev) {
    if (organising) {
      toggleSelected(score, ev);
      return;
    }
    if (ev.button > 0 || ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey) return;
    if (paneOn && paneScore?.id !== score.id && ev.detail !== 0) {
      ev.preventDefault();
      chosenId = score.id;
      paneAnnouncement = `Showing ${score.title}`;
    }
  }

  // "/" goes to search from anywhere on the page, but not from under a dialog.
  let searchInput = $state();
  function onkeydown(ev) {
    if (ev.key !== "/" || hasCommandModifier(ev) || isTypingTarget(ev.target)) return;
    if (showTrash || showDuplicates) return;
    if (moveOpen || deleteOpen || transcribeOpen || setlistOpen) return;
    ev.preventDefault();
    searchInput?.focus();
  }

  // Read once. Piece sessions only, so drills don't push the last piece out of
  // the window; if its file has gone, the one before is offered.
  const CONTINUE_SESSIONS = 20;
  const CONTINUE_PIECES_TRIED = 5;
  async function loadContinue() {
    try {
      const { sessions } = await api.sessions({ limit: CONTINUE_SESSIONS, activity: "piece" });
      for (const session of continueCandidates(sessions).slice(0, CONTINUE_PIECES_TRIED)) {
        const score = await api.score(session.score_id);
        if (!score.deleted_at && !score.missing_since) {
          resume = { session, score };
          return;
        }
      }
    } catch (err) {
      // A quiet extra: without it the page is the library alone.
      console.error("the last piece played did not load", err);
    }
  }
  $effect(() => {
    loadContinue();
  });

  // A wheel over an overflowing chip row scrolls it sideways until its end, then the page.
  function sideways(node) {
    const onwheel = (ev) => {
      if (Math.abs(ev.deltaX) > Math.abs(ev.deltaY)) return;
      const max = node.scrollWidth - node.clientWidth;
      if (max <= 0) return;
      const next = Math.min(max, Math.max(0, node.scrollLeft + ev.deltaY));
      if (next === node.scrollLeft) return;
      ev.preventDefault();
      node.scrollLeft = next;
    };
    node.addEventListener("wheel", onwheel, { passive: false });
    return { destroy: () => node.removeEventListener("wheel", onwheel) };
  }

  // Making a tab for the piece in the detail pane: the same pass and dialog as Organise.
  function openTranscribeOne(score) {
    transcribeTarget = { kind: "ids", ids: [score.id] };
    transcribeError = "";
    transcribeStatus = null;
    transcribePollError = "";
    transcribeReconvert = false;
    transcribeOpen = true;
  }
</script>

<svelte:window {onkeydown} />

{#snippet notes()}
  {#if scan?.refused}
    <!-- The scan declined to change anything because what it saw didn't look like
         this library: someone with nearly every file gone must see that. -->
    <div class="alert" role="alert">
      <div class="alert-head">Fermata did not update your library</div>
      <p class="alert-body">{scan.refused_reason}</p>
      {#if scan.unmatched_count}
        <details class="alert-paths">
          <summary>
            {scan.unmatched_count} file{scan.unmatched_count === 1 ? "" : "s"} not found
            {#if scan.unmatched_count > scan.unmatched_paths.length}
              (first {scan.unmatched_paths.length} shown)
            {/if}
          </summary>
          <ul>
            {#each scan.unmatched_paths as path}
              <li>{path}</li>
            {/each}
          </ul>
        </details>
      {/if}
      {#if scan.acknowledge_token}
        <div class="alert-actions">
          <Button size="sm" onclick={acknowledgeRemovals} disabled={acknowledging}>
            {acknowledging ? "Confirming…" : "Yes, I meant to do that"}
          </Button>
          <Button size="sm" onclick={triggerScan} disabled={scan.scanning || acknowledging}>Scan again</Button>
        </div>
        <p class="alert-note">
          Confirming never deletes anything. Files that have moved are matched back to
          their own score; anything Fermata cannot find is marked as missing and keeps
          its practice history, tags and transcriptions.
        </p>
      {/if}
      {#if acknowledgeError}
        <p class="alert-error">{acknowledgeError}</p>
      {/if}
    </div>
  {/if}

  {#if scan && (scan.scanning || scan.added || scan.updated)}
    <!-- What a scan did, once it added or changed something or while it runs. -->
    <p class="scan-note" data-testid="scan-added-updated">
      {scan.scanning ? "So far" : "Last scan"}: {scan.added} score{scan.added === 1 ? "" : "s"} added,
      {scan.updated} updated.
    </p>
  {/if}

  {#if !scan?.scanning && scan?.errors > 0}
    <!-- Files the scan couldn't read, so a bad file doesn't look like a clean scan. -->
    <p class="scan-note scan-error" data-testid="scan-errors" role="alert">
      Last scan: {scan.errors} file{scan.errors === 1 ? "" : "s"} could not be read - {scan.last_error}
    </p>
  {/if}

  {#if !scan?.scanning && scan?.restored}
    <!-- Files found again where they went missing (a remount recovered); the count
         resets when a scan starts, so it's the last scan's. -->
    <p class="scan-note" data-testid="scan-restored">
      Last scan: {scan.restored} score{scan.restored === 1 ? "" : "s"} found again
      {scan.restored === 1 ? "at the path it" : "at the paths they"} went missing from.
    </p>
  {/if}

  {#if !scan?.scanning && scan?.transcribe_batch_note}
    <p class="scan-note">Last scan: {scan.transcribe_batch_note}.</p>
  {/if}

  {#if backgroundBatch && !transcribeOpen}
    <!-- A pass this page didn't start; quiet, and the dialog's progress takes over while open. -->
    <p class="scan-note">
      Transcribing {backgroundBatch.total} score{backgroundBatch.total === 1 ? "" : "s"} in
      the background…
    </p>
  {/if}

  {#if notice}
    <!-- A receipt for a change to the library: dismissed by hand, never on a timer. -->
    <p class="notice" role="status">
      <span class="notice-text">{notice}</span>
      <Button size="sm" variant="ghost" class="notice-dismiss" onclick={() => (notice = "")}>Dismiss</Button>
    </p>
  {/if}

  {#each uploadConflicts as conflict (conflict.file)}
    <!-- The file is untouched until Replace is pressed. -->
    <p class="notice upload-conflict" role="status">
      <span class="notice-text">{conflict.message}</span>
      <Button size="sm" variant="primary" class="conflict-replace" onclick={() => replaceUpload(conflict)}>Replace</Button>
      <Button size="sm" variant="ghost" class="notice-dismiss" onclick={() => dismissUploadConflict(conflict)}>
        Dismiss
      </Button>
    </p>
  {/each}
{/snippet}

<div class="layout" class:with-pane={paneOn}>
  <main class="library-main">
    <div class="lib-head">
      <h1>Library</h1>
      <div class="head-actions">
        <Button size="sm" icon="upload" class="upload-open" onclick={() => uploadInput.click()}>Upload</Button>
        <input
          bind:this={uploadInput}
          type="file"
          accept=".pdf,.musicxml,.mxl,.gp,.gp3,.gp4,.gp5,.gpx"
          multiple
          hidden
          onchange={onUpload}
        />
        <Button
          size="sm"
          icon="refresh"
          class={["scan-start", { scanning: scan?.scanning }]}
          onclick={triggerScan}
          disabled={scan?.scanning}
        >
          {scan?.scanning ? `Scanning ${scan.processed}/${scan.total}…` : "Scan library"}
        </Button>
      </div>
    </div>

    {@render notes()}

    {#if !showTrash && !showDuplicates}
      <header class="filter-row">
        <div class="search-field">
          <span class="search-icon"><Icon name="search" size={22} /></span>
          <input
            bind:this={searchInput}
            class="search"
            type="search"
            autocapitalize="off"
            autocorrect="off"
            spellcheck="false"
            placeholder="Find a score, composer, key or tag…"
            aria-label="Search the library"
            bind:value={search}
          />
          {#if search}
            <span class="search-end">
              <IconButton
                icon="x"
                label="Clear search"
                size="sm"
                class="search-clear"
                onclick={() => {
                  search = "";
                  searchInput?.focus();
                }}
              />
            </span>
          {:else}
            <span class="search-aside">
              {#if totalCount != null}
                <span class="search-count">{totalCount} score{totalCount === 1 ? "" : "s"}</span>
              {/if}
              <Kbd keys="/" title="Press / to search" />
            </span>
          {/if}
        </div>
      </header>
    {/if}

    <!-- A chip reached by Tab is scrolled into view; a pointer press leaves the row put. -->
    <nav
      class="sections"
      aria-label="Library sections"
      use:sideways
      onfocusin={(e) => {
        if (e.target.matches?.(":focus-visible")) e.target.scrollIntoView({ block: "nearest", inline: "nearest" });
      }}
    >
      <Chip class="side-item" label="All" count={totalCount} selected={allOn} onclick={showAll} />
      <Chip
        class="side-item"
        icon="clock"
        label="Recent"
        title="Practised in the last 14 days"
        selected={practiced === "recent"}
        onclick={() => {
          practiced = practiced === "recent" ? "" : "recent";
          toLibrary();
        }}
      />
      <Chip
        class="side-item"
        icon="star"
        label="Favourites"
        count={favouriteCount}
        selected={favorite}
        onclick={() => {
          favorite = !favorite;
          toLibrary();
        }}
      />
      <Chip
        class="side-item to-proof"
        count={toProofCount}
        title="Scores with bars still to check against the page"
        selected={toProof}
        onclick={() => {
          toProof = !toProof;
          toLibrary();
        }}
      >
        <span class="chip-mark"><StatusMark status="to_check" size={12} decorative /></span>To proof
      </Chip>
      <Chip
        class="side-item"
        icon="hourglass"
        label="Needs attention"
        title="Not played in 30 days, or never"
        selected={practiced === "neglected"}
        onclick={() => {
          practiced = practiced === "neglected" ? "" : "neglected";
          toLibrary();
        }}
      />
      <Chip
        class="side-item"
        icon="copy"
        label="Duplicates"
        selected={showDuplicates}
        onclick={() => {
          showDuplicates = !showDuplicates;
          showTrash = false;
        }}
      />
      <!-- Deleted scores are here and nowhere else, one press from coming back. -->
      <Chip
        class="side-item trash-link"
        icon="trash"
        label="Trash"
        selected={showTrash}
        onclick={() => {
          showTrash = !showTrash;
          showDuplicates = false;
          leaveOrganising();
        }}
      />
      {#if collections.length}
        <span class="divider" aria-hidden="true"></span>
        {#each collections as c (c.collection)}
          <Chip
            class="side-item collection-chip"
            icon="folder"
            selected={collection === c.collection}
            onclick={() => chooseCollection(c.collection)}
          >
            {c.collection}
            <span class="collection-count">{c.count}</span>
            {#if c.missing}
              <!-- Files on record but not on disk, so a partly gone folder isn't counted whole. -->
              <span class="missing-count" title="{c.missing} file(s) not found in your library folder">
                {c.missing} missing
              </span>
            {/if}
          </Chip>
        {/each}
      {/if}
      {#if tags.length}
        <span class="divider" aria-hidden="true"></span>
        <span class="tag-cloud" role="group" aria-label="Tags">
          {#each tags as t (t.name)}
            <Chip class="chip" icon="tag" label={t.name} selected={tag === t.name} onclick={() => chooseTag(t.name)} />
          {/each}
        </span>
      {/if}
    </nav>

    {#if showTrash}
      <div class="view-row">
        <span class="result-count">{trashItems.length} in the trash</span>
      </div>
      <p class="trash-intro">
        These scores have been deleted. Their files are in a trash folder inside your library
        and their practice history, tags and transcriptions are still attached — putting one
        back leaves it exactly as it was.
      </p>
      {#if trashError}
        <p class="empty load-error trash-error" role="alert">
          {trashError}
          <Button size="sm" onclick={loadTrash}>Try again</Button>
        </p>
      {:else if trashLoading && !trashItems.length}
        <p class="empty">Loading…</p>
      {:else if !trashItems.length}
        <p class="empty">The trash is empty.</p>
      {:else}
        <div class="trash-list">
          {#each trashItems as score (score.id)}
            <div class="trash-row">
              <div class="trash-what">
                <div class="trash-title">{score.title}</div>
                <div class="trash-path">was {score.deleted_from}</div>
                <div class="trash-kept">
                  {Math.round(score.practice_seconds / 60)} min practised{score.tags.length
                    ? `, ${score.tags.length} tag${score.tags.length === 1 ? "" : "s"}`
                    : ""}{score.has_transcription ? ", transcription kept" : ""}
                </div>
              </div>
              <div class="trash-actions">
                <Button size="sm" class="trash-restore" disabled={busy} onclick={() => restore(score)}>
                  Put it back
                </Button>
                {#if destroyConfirmId === score.id}
                  <!-- The second press names what goes (file, transcription) and what stays (practice hours). -->
                  <Button size="sm" class="trash-destroy-confirm" disabled={busy} onclick={() => destroy(score)}>
                    Destroy the file{score.has_transcription ? " and its transcription" : ""} —
                    your practice history stays
                  </Button>
                  <Button size="sm" variant="ghost" class="trash-destroy-cancel" onclick={() => (destroyConfirmId = null)}>
                    Keep it
                  </Button>
                {:else}
                  <Button size="sm" variant="ghost" class="trash-destroy" onclick={() => (destroyConfirmId = score.id)}>
                    Delete permanently…
                  </Button>
                {/if}
              </div>
            </div>
          {/each}
        </div>
      {/if}
    {:else if showDuplicates}
      <div class="view-row">
        <span class="result-count">{duplicates.length} duplicate group{duplicates.length === 1 ? "" : "s"}</span>
      </div>

      {#if duplicatesError}
        <p class="empty load-error duplicates-error" role="alert">
          {duplicatesError}
          <Button size="sm" onclick={loadDuplicates}>Try again</Button>
        </p>
      {:else if duplicatesLoading && !duplicates.length}
        <p class="empty">Loading…</p>
      {:else if !duplicates.length}
        <p class="empty">No duplicates found — every score in your library is unique.</p>
      {:else}
        <div class="dupe-list">
          {#each duplicates as group (group.hash)}
            <div class="dupe-group">
              <div class="dupe-head">{group.count} copies — {group.scores[0]?.title ?? "Untitled"}</div>
              <div class="dupe-paths">
                {#each group.scores as s (s.id)}
                  <a class="dupe-path" href={scoreHref(s.id)}>{s.path}</a>
                {/each}
              </div>
            </div>
          {/each}
        </div>
      {/if}
    {:else}
      {#if showContinue}
        <LibraryContinue session={resume.session} score={resume.score} />
      {/if}

      <div class="view-row">
        <span class="result-count">
          {shown.length}{totalCount != null && shown.length !== totalCount ? ` of ${totalCount}` : ""}
          score{(totalCount ?? shown.length) === 1 ? "" : "s"}
        </span>
        <div class="view-tools">
          <label class="sort">
            <span class="sort-label">Sort</span>
            <select class="sort-select" bind:value={sort}>
              {#each SORTS as option (option.value)}
                <option value={option.value}>{option.label}</option>
              {/each}
            </select>
          </label>
          <Button
            size="sm"
            icon="filter"
            class={["filters-toggle", { on: filtersOpen || filterCount > 0 }]}
            aria-expanded={filtersOpen}
            aria-controls="library-filters"
            onclick={() => (filtersOpen = !filtersOpen)}
          >
            <span class="filters-word">Filters</span>{#if filterCount}&nbsp;<span class="filter-count">{filterCount}</span>{/if}
          </Button>
          <Button
            size="sm"
            class={["organise-toggle", { on: organising }]}
            aria-pressed={organising}
            onclick={() => (organising ? leaveOrganising() : (organising = true))}
          >
            {organising ? "Done organising" : "Organise"}
          </Button>
          <Segmented
            size="sm"
            label="Show as"
            class="view-toggle"
            options={[
              { value: "grid", label: "Grid", icon: "grid" },
              { value: "list", label: "List", icon: "list" },
            ]}
            bind:value={view}
          />
        </div>
      </div>

      {#if filtersOpen}
        <div class="filter-panel" id="library-filters">
          <label class="filter">
            <span>Kind</span>
            <select class="kind-filter" bind:value={kind}>
              {#each KINDS as [value, label]}
                <option {value}>{label}</option>
              {/each}
            </select>
          </label>
          <label class="filter">
            <span>Transcription</span>
            <select class="transcribed-filter" bind:value={transcribed}>
              {#each TRANSCRIBED as [value, label]}
                <option {value}>{label}</option>
              {/each}
            </select>
          </label>
          <!-- Key and difficulty wrap together, never split. -->
          <div class="metadata-filters">
            <label class="filter">
              <span>Key</span>
              <select class="key-filter" bind:value={key} title="Filter by key">
                {#each KEY_FILTERS as [value, label]}
                  <option {value}>{label}</option>
                {/each}
              </select>
            </label>
            <label class="filter">
              <span>Difficulty</span>
              <select class="difficulty-filter" bind:value={difficulty} title="Filter by difficulty">
                {#each DIFFICULTY_FILTERS as [value, label]}
                  <option {value}>{label}</option>
                {/each}
              </select>
            </label>
          </div>
          {#if filterCount}
            <Button size="sm" variant="ghost" icon="x" class="filters-clear" onclick={clearFilters}>Clear filters</Button>
          {/if}
        </div>
      {/if}

      {#if activeCollection}
        <div class="collection-bar">
          <span class="collection-icon"><Icon name="folder" size={22} /></span>
          <div class="collection-words">
            <span class="collection-name">{activeCollection.collection}</span>
            <span class="collection-facts">
              {activeCollection.count} score{activeCollection.count === 1 ? "" : "s"}{#if activeCollection.missing}
                · <span class="missing-count">{activeCollection.missing} missing</span>{/if}
            </span>
          </div>
          <Button
            size="sm"
            icon="music"
            class="side-transcribe"
            title="Transcribe every un-transcribed score in {activeCollection.collection}"
            onclick={() => openTranscribeCollection(activeCollection.collection)}
          >
            Transcribe folder…
          </Button>
        </div>
      {/if}

      {#if organising}
        <!-- Only in Organise; its buttons act only with a selection. -->
        <div class="organise-bar">
          <span class="selected-count">
            {selected.length} selected
          </span>
          <Button size="sm" icon="folder" class="move-open" disabled={!selected.length} onclick={openMove}>
            Move to folder…
          </Button>
          <Button size="sm" icon="music" class="transcribe-open" disabled={!selected.length} onclick={openTranscribeSelected}>
            Transcribe…
          </Button>
          <Button size="sm" icon="setlists" class="setlist-open" disabled={!selected.length} onclick={() => (setlistOpen = true)}>
            Add to setlist…
          </Button>
          <Button
            size="sm"
            icon="trash"
            class="delete-open"
            disabled={!selected.length}
            onclick={() => {
              deleteError = "";
              deleteOpen = true;
            }}
          >
            Delete…
          </Button>
          <span class="organise-hint">Tap a score to choose it.</span>
        </div>
      {/if}

      {#if loadError}
        <p class="empty load-error" role="alert">
          {loadError}
          <Button size="sm" onclick={refresh}>Try again</Button>
        </p>
      {:else if loading && !scores.length}
        <p class="empty">Loading…</p>
      {:else if !shown.length}
        <p class="empty">
          {#if !totalCount && !narrowed()}
            Nothing here yet. Drop files into your library folder and press <em>Scan library</em>,
            or use <em>Upload</em>. The <a href="#/demo">notation and tab demo</a> shows what a
            score looks like here.
          {:else if search}
            Nothing matches “{search}”.
          {:else if toProof && !narrowed() && !favorite && !practiced}
            No bars to check: every tab is checked, or has nothing flagged.
          {:else}
            No scores here.
          {/if}
        </p>
      {:else}
        <div class="grid" class:as-list={view === "list"}>
          {#each groups as group (group.label)}
            {#if group.label}<h2 class="group-head">{group.label}</h2>{/if}
            {#each group.items as score (score.id)}
              <LibraryPiece
                {score}
                {view}
                {organising}
                chosen={selected.includes(score.id)}
                current={paneOn && !organising && paneScore?.id === score.id}
                onopen={openPiece}
                onfavourite={toggleFavorite}
              />
            {/each}
          {/each}
        </div>
      {/if}
    {/if}

    <footer class="lib-foot">
      <!-- The bundled score, to try the notation and tab views before the library has any. -->
      <a class="demo-link" href="#/demo">Notation and tab demo</a>
      {#if identity}
        <!-- Display only: nothing acts on what the proxy said. -->
        <span class="identity-tag" title="Who your reverse proxy says you are">{identity}</span>
      {/if}
      {#if buildLabel}
        <!-- Always on screen, so the build is readable without hover. -->
        <span class="build-tag" title="Fermata build">{buildLabel}</span>
      {/if}
    </footer>
  </main>

  {#if paneOn}
    <aside class="pane" aria-label="Selected score">
      <p class="pane-said" aria-live="polite">{paneAnnouncement}</p>
      {#if paneScore}
        {#key paneScore.id}
          <LibraryDetail
            score={paneScore}
            onfavourite={(s) => toggleFavorite(s)}
            oncollection={(name) => {
              collection = name;
              toLibrary();
            }}
            ontag={(name) => {
              tag = name;
              toLibrary();
            }}
            ontranscribe={openTranscribeOne}
          />
        {/key}
      {:else}
        <p class="pane-empty">Choose a score to see it here.</p>
      {/if}
    </aside>
  {/if}

  {#if moveOpen}
    <div class="dialog-scrim">
      <div class="dialog move" role="dialog" aria-label="Move scores">
        <div class="dialog-head">
          Move {selected.length} score{selected.length === 1 ? "" : "s"}
        </div>
        <div class="folder-list">
          {#each folders as folder (folder.path)}
            <button
              class="folder-option"
              class:chosen={targetFolder === folder.path}
              style={`padding-left:${12 + folder.depth * 16}px`}
              onclick={() => previewMove(folder.path)}
            >
              <span class="folder-name">{folder.name}</span>
              <span class="count">{folder.score_count}</span>
            </button>
          {/each}
        </div>

        <div class="new-folder">
          <input
            class="new-folder-input"
            type="text"
            placeholder={targetFolder ? `New folder inside ${targetFolder}` : "New folder"}
            bind:value={newFolderName}
          />
          <Button class="new-folder-create" disabled={!newFolderName.trim()} onclick={createFolder}>
            Create folder
          </Button>
        </div>

        {#if targetFolder}
          <div class="folder-rename">
            {#if renamingFolder}
              <input class="folder-rename-input" type="text" bind:value={renameTo} />
              <Button
                class="folder-rename-preview"
                disabled={!renameTo.trim() || renameTo.trim() === targetFolder}
                onclick={previewFolderRename}
              >
                Show what that would move
              </Button>
              {#if renamePlan}
                <div class="rename-preview">
                  <p class="plan-head">
                    {renamePlan.length} score{renamePlan.length === 1 ? "" : "s"} would move
                    with it.
                  </p>
                  <Button variant="primary" class="folder-rename-apply" disabled={busy} onclick={applyFolderRename}>
                    Rename the folder
                  </Button>
                </div>
              {/if}
            {:else}
              <Button
                variant="ghost"
                class="folder-rename-open"
                onclick={() => {
                  renamingFolder = true;
                  renameTo = targetFolder;
                  renamePlan = null;
                }}
              >
                Rename “{targetFolder}” instead…
              </Button>
            {/if}
          </div>
        {/if}

        {#if movePlan}
          <!-- The server's dry run, line for line. -->
          <div class="move-preview">
            <p class="plan-head">This is what will happen:</p>
            <ul>
              {#each movePlan as line (line.score_id)}
                <li class="plan-line" class:blocked={line.status === "blocked"}>
                  {#if line.status === "move"}
                    <span class="plan-from">{line.from_path}</span> →
                    <span class="plan-to">{line.to_path}</span>
                  {:else if line.status === "unchanged"}
                    <span class="plan-from">{line.from_path}</span> is already there
                  {:else}
                    <span class="plan-from">{line.from_path}</span> — {line.reason}
                  {/if}
                </li>
              {/each}
            </ul>
          </div>
        {/if}

        {#if moveError}
          <p class="alert-error">{moveError}</p>
        {/if}

        <div class="dialog-actions">
          <Button
            variant="primary"
            class="move-apply"
            disabled={busy || targetFolder === null || !movePlan || blockedLines.length > 0}
            onclick={applyMove}
          >
            {blockedLines.length
              ? "Fix the problems above first"
              : `Move ${selected.length} score${selected.length === 1 ? "" : "s"} here`}
          </Button>
          <Button variant="ghost" class="dialog-cancel" onclick={() => (moveOpen = false)}>Cancel</Button>
        </div>
      </div>
    </div>
  {/if}

  {#if setlistOpen}
    <div class="dialog-scrim">
      <div class="dialog add-to-setlist-dialog" role="dialog" aria-label="Add to a setlist">
        <AddToSetlist scoreIds={selected} onDone={() => (setlistOpen = false)} />
      </div>
    </div>
  {/if}

  {#if deleteOpen}
    <div class="dialog-scrim">
      <div class="dialog delete" role="dialog" aria-label="Delete scores">
        <div class="dialog-head">
          Delete {selected.length} score{selected.length === 1 ? "" : "s"}?
        </div>
        <ul class="delete-list">
          {#each selectedScores as score (score.id)}
            <li>{score.title} <span class="plan-from">{score.path}</span></li>
          {/each}
        </ul>
        <!-- Said before the press: what makes delete safe to offer at a tap. -->
        <p class="delete-note">
          The file moves to a trash folder inside your library. Your practice history, tags,
          goals and any transcription stay attached, and Trash puts it all back.
        </p>
        {#if deleteError}
          <p class="alert-error">{deleteError}</p>
        {/if}
        <div class="dialog-actions">
          <Button variant="primary" class="delete-apply" disabled={busy || !selected.length} onclick={applyDelete}>
            Move to trash
          </Button>
          <Button variant="ghost" class="dialog-cancel" onclick={() => (deleteOpen = false)}>Cancel</Button>
        </div>
      </div>
    </div>
  {/if}

  {#if transcribeOpen}
    <div class="dialog-scrim">
      <div class="dialog transcribe" role="dialog" aria-label="Transcribe scores">
        <div class="dialog-head">
          {#if transcribeTarget?.kind === "collection"}
            Transcribe {transcribeTarget.collection}
          {:else}
            Transcribe {transcribeTarget?.ids?.length ?? 0} score{(transcribeTarget?.ids?.length ?? 0) === 1 ? "" : "s"}
          {/if}
        </div>

        {#if !transcribeStatus}
          <p class="transcribe-note">
            Runs in the background - progress shows here, and every score gets its own
            outcome. A hand-edited transcription is never replaced.
          </p>
          <label class="reconvert-option">
            <input type="checkbox" bind:checked={transcribeReconvert} />
            Also redo scores that already have an extracted transcription
          </label>
          {#if transcribeError}
            <p class="alert-error">{transcribeError}</p>
          {/if}
          <div class="dialog-actions">
            <Button variant="primary" class="transcribe-apply" disabled={busy} onclick={startTranscribeBatch}>
              Start
            </Button>
            <!-- Not while Start is in flight: the pass may have begun, and its poll would run behind a closed dialog. -->
            <Button variant="ghost" class="dialog-cancel" disabled={busy} onclick={() => (transcribeOpen = false)}>
              Cancel
            </Button>
          </div>
        {:else}
          <p class="transcribe-progress">
            {transcribeStatus.running
              ? `Transcribing… ${transcribeStatus.processed}/${transcribeStatus.total}`
              : batchCounts(transcribeStatus)}
          </p>
          {#if !transcribeStatus.running && transcribeStatus.with_defective_bars}
            <p class="transcribe-progress">
              {transcribeStatus.with_defective_bars} of those transcribed with bars that do not
              add up - open the score to see which.
            </p>
          {/if}
          {#if transcribePollError}
            <p class="alert-error transcribe-poll-error" role="alert">{transcribePollError}</p>
          {/if}
          <ul class="transcribe-results">
            {#each transcribeStatus.results as line (line.score_id)}
              <li class="transcribe-line outcome-{line.outcome}">
                <span class="transcribe-title">{line.title ?? `Score #${line.score_id}`}</span>
                <span class="transcribe-outcome">
                  {OUTCOME_LABEL[line.outcome] ?? line.outcome}{#if transcribeLineDetail(line)}
                    &nbsp;— {transcribeLineDetail(line)}{/if}
                </span>
              </li>
            {/each}
          </ul>
          <div class="dialog-actions">
            {#if transcribeStatus.running}
              <Button class="transcribe-hide" onclick={closeTranscribe}>Close - it keeps running</Button>
            {:else}
              <Button class="dialog-cancel" onclick={closeTranscribe}>Close</Button>
            {/if}
          </div>
        {/if}
      </div>
    </div>
  {/if}
</div>

<style>
  /* Fills the height the shell leaves and scrolls inside, so the nav never covers
     its foot; beside the detail pane, each scrolls on its own. */
  .layout {
    display: grid;
    grid-template-columns: minmax(0, 1fr);
    height: var(--screen-height, 100vh);
  }

  .layout.with-pane {
    grid-template-columns: minmax(0, 1fr) clamp(400px, 40vw, 560px);
  }

  .library-main {
    /* The sticky search's band, which anything scrolled into view must clear. */
    --search-height: 60px;
    --sticky-search: calc(var(--search-height) + 2 * var(--space-2));
    min-width: 0;
    overflow-y: auto;
    scroll-padding-top: calc(var(--sticky-search) + var(--space-2));
    background: var(--bg);
    padding: var(--space-6) var(--space-7) var(--space-8);
    display: flex;
    flex-direction: column;
    gap: var(--space-4);
  }

  /* A scrolling row would otherwise give up its height to the column. */
  .library-main > :global(*) {
    flex-shrink: 0;
  }

  .pane {
    min-width: 0;
    overflow-y: auto;
    padding: var(--space-6) var(--space-6) var(--space-8);
    border-left: 1px solid var(--line-soft);
    background: var(--bg);
  }

  /* For screen readers only. */
  .pane-said {
    position: absolute;
    width: 1px;
    height: 1px;
    margin: 0;
    overflow: hidden;
    clip-path: inset(50%);
    white-space: nowrap;
  }

  .pane-empty {
    margin: var(--space-10) 0 0;
    text-align: center;
    color: var(--ink-dim);
  }

  /* ---- Head */

  .lib-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-3) var(--space-4);
    flex-wrap: wrap;
  }

  .lib-head h1 {
    font: var(--weight-semibold) var(--text-4xl) / 1.05 var(--font-display);
    color: var(--ink);
  }

  .head-actions {
    display: flex;
    gap: var(--space-2);
    flex-wrap: wrap;
  }

  /* ---- Search */

  .filter-row {
    position: sticky;
    top: calc(-1 * var(--space-6));
    z-index: 3;
    margin: 0 calc(-1 * var(--space-2));
    padding: var(--space-2);
    background: var(--bg);
  }

  .search-field {
    position: relative;
  }

  .search-icon {
    position: absolute;
    left: 18px;
    top: 50%;
    transform: translateY(-50%);
    color: var(--ink-dim);
    pointer-events: none;
  }

  .search {
    display: block;
    width: 100%;
    height: var(--search-height);
    padding: 0 150px 0 54px;
    border-radius: var(--radius-lg);
    background: var(--surface);
    border: 1px solid var(--control-line);
    color: var(--ink);
    font: var(--weight-regular) var(--text-lg) / 1 var(--font-ui);
  }

  .search::placeholder {
    color: var(--ink-muted);
    font-family: var(--font-display);
    font-style: italic;
  }

  .search:focus-visible {
    outline: 2px solid var(--focus-ring);
    outline-offset: 2px;
  }

  /* The browser's clear mark picks its own colour; the page's clear button stands in. */
  .search::-webkit-search-cancel-button {
    appearance: none;
    display: none;
  }

  .search-end {
    position: absolute;
    right: 8px;
    top: 50%;
    transform: translateY(-50%);
  }

  .search-aside {
    position: absolute;
    right: 16px;
    top: 50%;
    transform: translateY(-50%);
    display: flex;
    align-items: center;
    gap: var(--space-3);
    pointer-events: none;
  }

  .search-count {
    font: var(--weight-medium) var(--text-sm) / 1 var(--font-ui);
    color: var(--ink-dim);
    font-variant-numeric: var(--figures-readout);
  }

  /* ---- Sections: one row of chips that scrolls sideways. */

  .sections {
    /* The main column's side padding; the row runs edge to edge and takes it back inside. */
    --row-pad: var(--space-7);
    display: flex;
    align-items: center;
    gap: var(--space-2);
    overflow-x: auto;
    overscroll-behavior-x: contain;
    scrollbar-width: none;
    /* Room for a chip's focus ring, which a scrolling row would clip; the margin gives it back. */
    margin: -4px calc(-1 * var(--row-pad));
    padding: 6px var(--row-pad);
    /* A chip scrolled into view stops clear of the fade, ring and all. */
    scroll-padding-inline: calc(var(--row-pad) + 6px);
    /* The far end fades, so a row that runs on says it does. */
    mask-image: linear-gradient(to right, var(--ink) calc(100% - var(--row-pad)), transparent);
  }

  .sections::-webkit-scrollbar {
    display: none;
  }

  .divider {
    flex: none;
    width: 1px;
    height: 24px;
    margin: 0 var(--space-1);
    background: var(--line);
  }

  .tag-cloud {
    display: flex;
    gap: var(--space-2);
  }

  .chip-mark {
    display: inline-flex;
    margin-right: 7px;
    vertical-align: -1px;
  }

  .collection-count {
    margin-left: 7px;
    color: var(--ink-muted);
    font-weight: var(--weight-medium);
    font-variant-numeric: var(--figures-readout);
  }

  .missing-count {
    margin-left: 6px;
    color: var(--caution);
    font-weight: var(--weight-medium);
  }

  /* On a lit chip, figures and marks take its ink: amber or terracotta wouldn't read on it. */
  :global(.ui-chip.on) .collection-count,
  :global(.ui-chip.on) .missing-count,
  :global(.ui-chip.on) .chip-mark {
    color: inherit;
  }

  :global(.ui-chip.on) .chip-mark :global(.ui-status-mark) {
    color: currentColor;
  }

  /* ---- The row over the pieces. Wraps rather than shrinks, so nothing is clipped. */

  .view-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    flex-wrap: wrap;
    gap: var(--space-3);
  }

  .result-count {
    font: var(--weight-semibold) var(--text-sm) / 1 var(--font-ui);
    color: var(--ink-dim);
    letter-spacing: 0.02em;
    font-variant-numeric: var(--figures-readout);
  }

  .view-tools {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: var(--space-2);
  }

  .sort {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
    font: var(--weight-medium) var(--text-sm) / 1 var(--font-ui);
    color: var(--ink-dim);
  }

  .sort-select,
  .filter select {
    height: var(--target-sm);
    border-radius: var(--radius-sm);
    border: 1px solid var(--control-line);
    background: var(--surface);
    color: var(--ink);
    font: var(--weight-semibold) var(--text-sm) / 1 var(--font-ui);
    padding: 0 10px;
  }

  .view-tools :global(.on) {
    background: var(--chip-on-bg);
    border-color: var(--chip-on-line);
    color: var(--chip-on-ink);
  }

  .filter-count {
    display: inline-grid;
    place-items: center;
    min-width: 20px;
    height: 20px;
    padding: 0 6px;
    border-radius: var(--radius-pill);
    background: var(--accent);
    color: var(--ink-on-accent);
    font-size: var(--text-xs);
    font-variant-numeric: var(--figures-readout);
  }

  .filter-panel {
    display: flex;
    flex-wrap: wrap;
    align-items: flex-end;
    gap: var(--space-3);
    padding: var(--space-4);
    border-radius: var(--radius-lg);
    background: var(--bg-raised);
    border: 1px solid var(--line-soft);
  }

  .filter {
    display: flex;
    flex-direction: column;
    gap: 6px;
    font: var(--weight-semibold) var(--text-xs) / 1 var(--font-ui);
    letter-spacing: 0.06em;
    text-transform: uppercase;
    color: var(--ink-dim);
  }

  .filter select {
    text-transform: none;
    letter-spacing: 0;
  }

  .metadata-filters {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-3);
  }

  /* ---- A folder in view. */

  .collection-bar {
    display: flex;
    align-items: center;
    gap: var(--space-3);
    flex-wrap: wrap;
    padding: var(--space-3) var(--space-4);
    border-radius: var(--radius-lg);
    background: var(--surface);
    border: 1px solid var(--line-soft);
  }

  .collection-icon {
    color: var(--ink-dim);
  }

  .collection-words {
    display: flex;
    flex-direction: column;
    gap: 2px;
    margin-right: auto;
  }

  .collection-name {
    font: var(--weight-semibold) var(--text-lg) / 1.2 var(--font-display);
  }

  .collection-facts {
    font: var(--weight-medium) var(--text-sm) / 1.2 var(--font-ui);
    color: var(--ink-dim);
  }

  .collection-facts .missing-count {
    margin: 0;
  }

  /* ---- The pieces. */

  .grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(168px, 1fr));
    gap: var(--space-7) var(--space-5);
    align-items: start;
  }

  .grid.as-list {
    grid-template-columns: minmax(0, 1fr);
    gap: 2px;
  }

  .group-head {
    grid-column: 1 / -1;
    margin: var(--space-2) 0 calc(-1 * var(--space-3));
    font: var(--weight-bold) var(--text-xs) / 1.2 var(--font-ui);
    letter-spacing: var(--tracking-overline);
    text-transform: uppercase;
    color: var(--ink-dim);
  }

  .grid.as-list .group-head {
    margin: var(--space-4) 0 var(--space-2);
  }

  .grid.as-list .group-head:first-child {
    margin-top: 0;
  }

  .empty {
    color: var(--ink-dim);
    margin: var(--space-10) auto;
    max-width: 44ch;
    text-align: center;
    line-height: var(--leading-body);
  }

  .load-error {
    color: var(--danger);
  }

  .load-error :global(.ui-btn) {
    display: flex;
    margin: var(--space-3) auto 0;
  }

  .lib-foot {
    margin-top: auto;
    padding-top: var(--space-8);
    display: flex;
    justify-content: center;
    gap: var(--space-4);
    flex-wrap: wrap;
  }

  .demo-link {
    font: var(--weight-semibold) var(--text-xs) / 1.4 var(--font-ui);
    color: var(--ink-dim);
  }

  .demo-link:hover {
    color: var(--accent-strong);
  }

  .build-tag,
  .identity-tag {
    font-size: var(--text-xs);
    /* Quiet by its ink rather than by fading, which took it under 4.5:1. */
    color: var(--ink-muted);
    letter-spacing: 0.02em;
  }

  /* ---- Notes about the library: scans, receipts, a refused scan. */

  .alert {
    border: 1px solid var(--caution-line-strong);
    background: var(--caution-wash);
    border-radius: var(--radius-md);
    padding: var(--space-4);
  }

  .alert-head {
    color: var(--caution);
    font-weight: var(--weight-semibold);
    margin-bottom: 6px;
  }

  .alert-body {
    /* The reason is prose with paragraph breaks, as the log has it. */
    white-space: pre-line;
    margin: 0 0 10px;
    color: var(--ink);
  }

  .alert-paths {
    margin-bottom: 10px;
    color: var(--ink-dim);
    font-size: var(--text-sm);
  }

  .alert-paths ul {
    margin: 6px 0 0;
    padding-left: 20px;
    max-height: 220px;
    overflow-y: auto;
  }

  .alert-actions {
    display: flex;
    gap: var(--space-2);
    flex-wrap: wrap;
  }

  .alert-note {
    color: var(--ink-dim);
    font-size: var(--text-sm);
    margin: var(--space-2) 0 0;
  }

  .scan-note {
    color: var(--ink-dim);
    font-size: var(--text-sm);
    margin: 0;
  }

  .scan-error {
    color: var(--danger);
  }

  .alert-error {
    color: var(--caution);
    font-size: var(--text-sm);
    margin: var(--space-2) 0 0;
  }

  .notice {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: var(--space-2) var(--space-3);
    border: 1px solid var(--caution-line-soft);
    background: var(--caution-wash-soft);
    border-radius: var(--radius-md);
    padding: var(--space-2) var(--space-2) var(--space-2) var(--space-4);
    margin: 0;
    color: var(--ink);
    line-height: var(--leading-body);
  }

  .notice-text {
    flex: 1 1 24ch;
  }

  /* ---- Organise. Every target is a stand's size, for a tablet at arm's length. */

  .organise-bar {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: var(--space-2);
    padding: var(--space-3) var(--space-4);
    border: 1px solid var(--caution-line-faint);
    background: var(--caution-wash-faint);
    border-radius: var(--radius-md);
  }

  .selected-count {
    font: var(--weight-semibold) var(--text-lg) / 1 var(--font-display);
    margin-right: var(--space-2);
  }

  .organise-hint {
    color: var(--ink-dim);
    font-size: var(--text-sm);
    margin-left: auto;
  }

  /* ---- Trash and duplicates. */

  .trash-intro {
    color: var(--ink-dim);
    font-size: var(--text-sm);
    line-height: var(--leading-body);
    margin: 0;
    max-width: 70ch;
  }

  .trash-list,
  .dupe-list {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
  }

  .trash-row,
  .dupe-group {
    background: var(--surface);
    border: 1px solid var(--line-soft);
    border-radius: var(--radius-md);
    padding: var(--space-3) var(--space-4);
  }

  .trash-row {
    display: flex;
    justify-content: space-between;
    gap: var(--space-3);
    flex-wrap: wrap;
  }

  .trash-title {
    font: var(--weight-semibold) var(--text-lg) / 1.25 var(--font-display);
  }

  .trash-path,
  .trash-kept {
    font-size: var(--text-xs);
    color: var(--ink-dim);
    margin-top: 2px;
  }

  .trash-actions {
    display: flex;
    gap: var(--space-2);
    align-items: center;
    flex-wrap: wrap;
  }

  /* Amber, not red, and only on the one control that really destroys. */
  .trash-actions :global(.trash-destroy-confirm) {
    border-color: var(--caution);
    color: var(--caution);
  }

  .dupe-head {
    font-size: var(--text-md);
    margin-bottom: var(--space-2);
  }

  .dupe-paths {
    display: flex;
    flex-direction: column;
    gap: 3px;
  }

  .dupe-path {
    display: block;
    font-family: "SFMono-Regular", Consolas, Menlo, monospace;
    font-size: var(--text-xs);
    color: var(--ink-dim);
  }

  .dupe-path:hover {
    color: var(--accent-strong);
  }

  /* ---- Dialogs. */

  .dialog-scrim {
    position: fixed;
    inset: 0;
    background: var(--scrim);
    display: grid;
    place-items: center;
    z-index: 20;
    padding: var(--space-5);
  }

  .dialog {
    background: var(--bg-raised);
    border: 1px solid var(--line);
    border-radius: var(--radius-lg);
    padding: var(--space-5);
    width: min(620px, 100%);
    max-height: 88vh;
    overflow-y: auto;
    display: flex;
    flex-direction: column;
    gap: var(--space-4);
    box-shadow: var(--shadow-popover);
  }

  .dialog-head {
    font: var(--weight-semibold) var(--text-xl) / 1.2 var(--font-display);
    color: var(--ink);
  }

  .folder-list {
    display: flex;
    flex-direction: column;
    gap: 4px;
    max-height: 280px;
    overflow-y: auto;
  }

  .folder-option {
    display: flex;
    justify-content: space-between;
    gap: 10px;
    text-align: left;
    min-height: var(--target-sm);
    align-items: center;
    background: none;
    border: 1px solid transparent;
    border-radius: var(--radius-sm);
    color: var(--ink);
  }

  .folder-option:hover {
    background: var(--surface);
  }

  .folder-option.chosen {
    background: var(--chip-on-bg);
    border-color: var(--chip-on-line);
    color: var(--chip-on-ink);
  }

  .count {
    color: var(--ink-muted);
    font-size: var(--text-xs);
  }

  .folder-option.chosen .count {
    color: inherit;
  }

  .new-folder,
  .folder-rename,
  .dialog-actions {
    display: flex;
    gap: var(--space-2);
    flex-wrap: wrap;
    align-items: center;
  }

  .new-folder input,
  .folder-rename input {
    flex: 1;
    min-width: 180px;
    min-height: var(--target-md);
    border-radius: var(--radius-md);
  }

  .move-preview,
  .rename-preview,
  .delete-list {
    border-top: 1px solid var(--line);
    padding-top: var(--space-3);
    font-size: var(--text-sm);
    color: var(--ink-dim);
  }

  .plan-head {
    margin: 0 0 6px;
    color: var(--ink);
  }

  .move-preview ul,
  .delete-list {
    margin: 0;
    padding-left: 18px;
    max-height: 200px;
    overflow-y: auto;
  }

  .plan-line {
    font-family: "SFMono-Regular", Consolas, Menlo, monospace;
    font-size: var(--text-xs);
    line-height: 1.6;
    word-break: break-all;
  }

  .plan-line.blocked {
    color: var(--caution);
  }

  .plan-to {
    color: var(--accent-strong);
  }

  .delete-note,
  .transcribe-note {
    margin: 0;
    color: var(--ink-dim);
    font-size: var(--text-sm);
    line-height: var(--leading-body);
  }

  .reconvert-option {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    font-size: var(--text-md);
  }

  .transcribe-progress {
    margin: 0;
    color: var(--ink);
    font-size: var(--text-md);
    line-height: var(--leading-body);
  }

  .transcribe-results {
    list-style: none;
    margin: 0;
    padding: 0;
    max-height: 320px;
    overflow-y: auto;
    border-top: 1px solid var(--line);
    display: flex;
    flex-direction: column;
  }

  .transcribe-line {
    display: flex;
    justify-content: space-between;
    gap: var(--space-3);
    padding: var(--space-2) 2px;
    border-bottom: 1px solid var(--line);
    font-size: var(--text-sm);
  }

  .transcribe-title {
    color: var(--ink);
  }

  .transcribe-outcome {
    color: var(--ink-dim);
    text-align: right;
  }

  .transcribe-line.outcome-transcribed .transcribe-outcome {
    color: var(--accent-strong);
  }

  .transcribe-line.outcome-errored .transcribe-outcome,
  .transcribe-line.outcome-non_extractable .transcribe-outcome {
    color: var(--caution);
  }

  /* ---- A tablet held upright, and a phone. */

  @media (max-width: 999px) {
    .library-main {
      padding: var(--space-5) var(--space-6) var(--space-7);
    }

    .sections {
      --row-pad: var(--space-6);
    }

    .filter-row {
      top: calc(-1 * var(--space-5));
    }
  }

  @media (max-width: 599px) {
    .library-main {
      --search-height: 56px;
      /* The search doesn't stick here, so nothing need clear it. */
      scroll-padding-top: 0;
      padding: var(--space-4) var(--space-4) var(--space-6);
      gap: var(--space-3);
    }

    .lib-head h1 {
      font-size: var(--text-3xl);
    }

    /* On a phone the search doesn't stick: it would take a sixth of the height. */
    .filter-row {
      position: static;
      margin: 0;
      padding: 0;
    }

    .search {
      padding-right: 52px;
      font-size: var(--text-md);
    }

    .search-aside {
      display: none;
    }

    /* Upload and Scan as icons beside the title, names kept for screen readers; a
       running scan keeps its progress in words. */
    .head-actions :global(.ui-btn:not(.scanning)) {
      width: var(--target-sm);
      padding: 0;
    }

    .head-actions :global(.ui-btn:not(.scanning) .ui-btn-label),
    .sort-label,
    .view-tools :global(.filters-toggle .ui-btn-label > .filters-word),
    .view-tools :global(.view-toggle .ui-segment span) {
      position: absolute;
      width: 1px;
      height: 1px;
      overflow: hidden;
      clip-path: inset(50%);
      white-space: nowrap;
    }

    .lib-head {
      flex-wrap: nowrap;
    }

    .result-count {
      flex-basis: 100%;
    }

    .sections {
      --row-pad: var(--space-4);
    }

    .grid {
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: var(--space-6) var(--space-4);
    }

    .grid.as-list {
      margin: 0 calc(-1 * var(--space-3));
    }


    .view-tools {
      gap: 6px;
    }

    .sort-select {
      max-width: 104px;
    }

    .view-tools :global(.filters-toggle) {
      padding: 0 10px;
    }

    .organise-hint {
      margin-left: 0;
      flex-basis: 100%;
    }
  }
</style>
