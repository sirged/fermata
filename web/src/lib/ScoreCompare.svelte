<script>
  import { tick, untrack } from "svelte";
  import { api } from "./api.js";
  import { loadPart } from "./viewer-parts.js";
  import PartError from "./PartError.svelte";
  import { compactWindow } from "./media.svelte.js";
  import { capitalise } from "./format.js";
  import { readFlag, readPref, writeFlag, writePref } from "./storage.js";
  import Segmented from "./ui/Segmented.svelte";
  import { sourceKind, transcriptionProvenance, tuningStatement } from "./provenance.js";
  import { getInstruments, loadInstruments, refreshInstruments } from "./instruments.svelte.js";
  import { STANDING_LIMITS, BAR_RE } from "./warning-patterns.js";
  import Disclosures from "./Disclosures.svelte";
  import { disclosureRows } from "./disclosures.js";
  import { proofProgress } from "./proof-questions.js";
  import { closeCropDocument, cropBar, cropBars } from "./pdf-crop.js";
  import { standLook } from "./stand-look.svelte.js";
  import { getSettings } from "./settings.svelte.js";

  let {
    score,
    gigMode = false,
    onToggleGig = () => {},
    practiceLabel = null,
    onStopPractice = () => {},
    // A setlist walk's controls for the gig HUDs - see GigWalk.svelte.
    setlistWalk = null,
    // In the trash the server refuses every write, so nothing that transcribes, edits or reverts is offered.
    trashed = false,
    // Viewer.svelte's header save, so an instrument change lands in the header's
    // `score` and fails the same way. Resolves true once saved.
    onPatchScore = async () => false,
    // The view the folio tab asks for ("pdf", "staff" or "side"), or null for the
    // last chosen; see lib/folio.js.
    view = null,
    // onLayout(layout, settled): the view shown, so the folio can light its tab.
    onLayout = () => {},
    // The count of bars to check, on every re-read, so the Proof tab's count keeps up.
    onProofCount = () => {},
  } = $props();

  // Only the id: Viewer.svelte hands down a fresh `score` on every metadata
  // PATCH, which mustn't reload the transcription and lose a draft.
  let scoreId = $derived(score.id);

  const LAYOUT_KEY = "fermata.layout";

  function persistLayout(l) {
    // A display-only PDF is always shown as its page.
    if (untrack(() => score.display_only)) return;
    writePref(LAYOUT_KEY, l);
  }

  // With no stored preference, default to side by side once there's something to
  // compare. A folio tab named in the URL is the choice from the first frame.
  const askedFor = untrack(() => view);
  if (askedFor) persistLayout(askedFor);
  const firstLayout = askedFor ?? readPref(LAYOUT_KEY) ?? (untrack(() => score.has_transcription) ? "side" : "pdf");
  let layout = $state(firstLayout);

  // Tracked here too: where localStorage is unavailable (private browsing), the
  // pref reads null every time and maybeDefaultToSide() would snap back to "side".
  let userChoseLayout = askedFor != null || readPref(LAYOUT_KEY) != null;

  // Before the panes draw, so the page is on the stand from its first frame.
  untrack(() => onLayout)(firstLayout, userChoseLayout);

  function setLayout(l) {
    layout = l;
    userChoseLayout = true;
    persistLayout(l);
  }

  function maybeDefaultToSide() {
    if (userChoseLayout) return; // user already made an explicit choice
    // A view the URL names counts too: the tab on screen must keep saying what's shown.
    if (untrack(() => view)) return;
    layout = "side";
  }

  // A folio tab is the choice of view, and is remembered as one.
  $effect(() => {
    const wanted = view;
    if (wanted && wanted !== untrack(() => layout)) setLayout(wanted);
  });

  // Settled once only the reader will change it: a choice was made, or the
  // transcription a side-by-side default waits on has been looked for.
  $effect(() => {
    onLayout(layout, userChoseLayout || !score.has_transcription || transcriptionState !== "loading");
  });

  // Proof marks on the staff: on unless turned off, remembered like the layout.
  const PROOF_MARKS_KEY = "fermata.proofMarks";
  let showProofMarks = $state(readFlag(PROOF_MARKS_KEY, true));
  function toggleProofMarks() {
    showProofMarks = !showProofMarks;
    proofNotice = "";
    writeFlag(PROOF_MARKS_KEY, showProofMarks);
  }

  // Gig mode shows exactly one HUD; side by side would mount two transport bars.
  let activeLayout = $derived(gigMode && layout === "side" ? "pdf" : layout);
  // Each pane mounts on first show and then stays, so Read loads no renderer and Play no PDF until asked.
  let mounted = $state({ pdf: false, staff: false });
  $effect.pre(() => {
    if (activeLayout !== "staff") mounted.pdf = true;
    if (activeLayout !== "pdf") mounted.staff = true;
  });
  // Bumped by a part's Try again, so its chunk is asked for afresh.
  let partRetries = $state(0);
  // A compact window's Play: the staff alone, tools and notes in TabViewer's details sheet.
  let compactPlay = $derived(compactWindow.current && activeLayout === "staff" && !gigMode);

  // While the note editor is on, the keys are the editor's, not the PDF's page
  // turns; the proof desk keeps them while it is up.
  let staffEditing = $state(false);
  let staffOwnsKeys = $derived(activeLayout === "staff" || (activeLayout === "side" && staffEditing && !deskShown));
  // Unsaved note edits: saving the source, loading what's stored and reverting all
  // replace their document, so each asks first in the editor's own leave wording.
  let noteEditsUnsaved = $state(false);
  const SAVE_SOURCE_QUESTION = "Your note edits aren't saved. Save the source and lose them?";
  const LOAD_STORED_QUESTION = "Your note edits aren't saved. Load what is stored and lose them?";
  const REVERT_QUESTION =
    "Throw away the edited transcription and go back to the extracted one? The edit can't be brought back.";
  const REVERT_UNSAVED_QUESTION =
    "Your note edits aren't saved. Revert to the extracted transcription and lose them along with the " +
    "stored edit? Neither can be brought back.";

  // "loading" | "none" | "transcribing" | "ready" | "error"
  let transcriptionState = $state("loading");
  let transcription = $state(null);
  let fetchError = $state("");
  // Whether this PDF can be extracted, once /analysis answers; null when unchecked or unavailable.
  let analysis = $state(null);

  let tsNum = $state("");
  let tsDen = $state("");

  // The player's instrument for this score; its tuning is what a transcription
  // sounds the frets against (routes/transcription.py).
  const instruments = getInstruments();
  loadInstruments();
  let instrumentId = $derived(score.instrument_id ?? null);
  let chosenInstrument = $derived(instruments.list.find((i) => i.id === instrumentId) ?? null);
  let savingInstrument = $state(false);
  // A hand-edited row records no tuning; said once when the instrument changes under one.
  let editedNotice = $state(false);
  let retranscribeError = $state("");

  // Whether the transcription fits the instrument's tuning now: "stale" offers a
  // new one, "unfit" means the string count differs; null with nothing to compare.
  let tuningFit = $derived.by(() => {
    const t = transcription;
    if (transcriptionState !== "ready" || !t || t.source === "edited") return null;
    if (!instruments.loaded || instruments.error) return null;
    if (!t.tuning_source || !Array.isArray(t.tuning)) return null;
    if (instrumentId == null) return t.tuning_source === "instrument" ? "stale" : null;
    if (!chosenInstrument) return null;
    const wanted = chosenInstrument.string_pitches;
    if (wanted.length !== t.tuning.length) return "unfit";
    if (t.tuning_source !== "instrument") return "stale";
    return wanted.every((pitch, i) => pitch === t.tuning[i]) ? null : "stale";
  });
  let stateNotice = $derived(
    (editedNotice && transcription?.source === "edited") || !!tuningFit || !!retranscribeError,
  );
  let samePitches = $derived(
    !!chosenInstrument &&
      Array.isArray(transcription?.tuning) &&
      chosenInstrument.string_pitches.join(" ") === transcription.tuning.join(" "),
  );

  // An instrument missing from this list was saved or deleted in another tab; the list is re-read once to tell which.
  let checkedInstrumentId = null;
  let goneInstrumentId = $state(null);
  $effect(() => {
    const id = instrumentId;
    if (id == null || !instruments.loaded || instruments.error) return;
    if (instruments.list.some((i) => i.id === id) || checkedInstrumentId === id) return;
    checkedInstrumentId = id;
    untrack(() => refreshInstruments()).then(
      () => {
        if (!instruments.list.some((i) => i.id === id)) goneInstrumentId = id;
      },
      () => {},
    );
  });

  let editorOpen = $state(false);
  let draft = $state("");
  let saving = $state(false);
  let saveError = $state("");
  // A save refused because the draft's base row is no longer stored (#267).
  // `source` is what's stored now, null when the edit was reverted elsewhere.
  let saveConflict = $state(null);
  let resolvingConflict = $state("");
  let reverting = $state(false);

  // POST /transcribe returns warnings at the top level, GET nests them under
  // confidence.warnings (and confidence may be an unparsed JSON string): read either.
  let confidenceBlob = $derived.by(() => {
    if (!transcription) return null;
    let c = transcription.confidence;
    if (typeof c === "string") {
      try {
        c = JSON.parse(c);
      } catch {
        c = null;
      }
    }
    return c && typeof c === "object" ? c : null;
  });

  let warningsList = $derived.by(() => {
    if (!transcription) return [];
    if (Array.isArray(transcription.warnings)) return transcription.warnings;
    return Array.isArray(confidenceBlob?.warnings) ? confidenceBlob.warnings : [];
  });

  // An inferred rhythm mistaken for a verified one is what the warnings exist to
  // prevent. /transcribe nests it as confidence.confidence.rhythm; the flat shape is read too.
  let rhythmConfidence = $derived(
    confidenceBlob?.confidence?.rhythm ?? confidenceBlob?.rhythm ?? null,
  );
  let rhythmCapped = $derived(!!rhythmConfidence && !/^high\b/i.test(rhythmConfidence));
  let rhythmLabel = $derived(rhythmConfidence ? rhythmConfidence.split(" - ")[0].trim() : "");

  let standingNotes = $derived.by(() => {
    const found = [];
    for (const w of warningsList) {
      for (const lim of STANDING_LIMITS) {
        if (lim.test.test(w) && !found.includes(lim.label)) found.push(lim.label);
      }
    }
    return found;
  });
  let scopedWarnings = $derived(
    warningsList.filter((w) => !STANDING_LIMITS.some((lim) => lim.test.test(w))),
  );

  // Only from bars_defective / bars_measured: the warning sentences miscount a
  // two-voice bar, so without those figures nothing is said about bars.
  let barSummary = $derived.by(() => {
    if (transcription && typeof transcription.bars_measured === "number") {
      return transcription.bars_measured
        ? { defective: transcription.bars_defective ?? 0, total: transcription.bars_measured }
        : null;
    }
    return null;
  });

  // Bar-conformance lines are in the headline via barSummary, so aren't counted again under "N more".
  let barLineCount = $derived(scopedWarnings.filter((w) => BAR_RE.test(w)).length);

  let warningsSummary = $derived.by(() => {
    const parts = [];
    if (barSummary?.defective) {
      parts.push(
        `${barSummary.defective} of ${barSummary.total} bar${barSummary.total === 1 ? "" : "s"} don't add up`,
      );
    }
    if (rhythmCapped) parts.push(`rhythm confidence ${rhythmLabel}`);
    const remaining = scopedWarnings.length - (barSummary ? barLineCount : 0);
    if (!parts.length) {
      const n = remaining || standingNotes.length;
      parts.push(n === 1 ? "1 caveat" : `${n} caveats`);
    } else if (remaining) {
      parts.push(`${remaining} more`);
    }
    return parts.join(" · ");
  });

  // Meter and key, each with how it was obtained, as visible text: at a stand
  // there's no pointer for a title attribute.
  let provenance = $derived(transcriptionProvenance(transcription));
  let hasProvenance = $derived(
    provenance.read.length + provenance.assumed.length + provenance.supplied.length > 0,
  );
  // Its own sentence and usually absent (see tuningStatement): a recognised name
  // isn't a reading, and an assumed standard tuning is true of most of the library.
  let tuning = $derived(tuningStatement(transcription));

  // The notes sheet's button is drawn only with something behind it, and marked when warnings are in it.
  let hasWarnings = $derived(!gigMode && !!warningsList.length && (scopedWarnings.length > 0 || rhythmCapped));
  let hasNotes = $derived(
    !gigMode &&
      (hasWarnings ||
        standingNotes.length > 0 ||
        hasProvenance ||
        !!tuning ||
        (instruments.loaded && !instruments.error) ||
        disclosureRows(transcription).length > 0),
  );

  // Gig mode drops the warnings, but an unverified rhythm drilled at tempo is
  // what this file exists to prevent, so those facts keep one small textless mark.
  let gigMarkTitle = $derived.by(() => {
    const parts = [];
    if (barSummary?.defective) {
      parts.push(
        `${barSummary.defective} of ${barSummary.total} bar${barSummary.total === 1 ? "" : "s"} don't add up`,
      );
    }
    if (rhythmCapped) parts.push(`rhythm confidence: ${rhythmLabel}`);
    // An unread meter, and a tuning whose printed instructions couldn't be read,
    // are the same class. An assumed standard tuning isn't: most scores carry it.
    if (provenance.assumed.length) parts.push(`assumed: ${provenance.assumed.join(", ")}`);
    if (tuning?.kind === "incomplete") parts.push("tuning instruction not read");
    return parts.join(" · ");
  });

  // Split at " - " or a full stop: the lead clause has the count and cause; the
  // rest is shown dimmer, not in a tooltip (no hover on a tablet).
  function splitWarning(w) {
    const dot = w.indexOf(". ");
    const dash = w.indexOf(" - ");
    let cut = -1;
    if (dot !== -1 && (dash === -1 || dot < dash)) cut = dot + 1;
    else if (dash !== -1) cut = dash;
    if (cut === -1) return [w, ""];
    return [w.slice(0, cut), w.slice(cut).replace(/^\s*-\s*/, " — ")];
  }

  // Stops a slow response for an earlier score overwriting a newer navigation.
  let loadGen = 0;

  // The proof queue (GET /api/scores/{id}/proof), re-read whenever the
  // transcription changes.
  let proof = $state(null);
  // Whether a read of it is under way for the transcription on screen.
  let proofLoading = $state(false);
  // The last answer's outcome, or why it was not recorded.
  let proofNotice = $state("");
  let proofGen = 0;
  let proofMarksOn = $derived(showProofMarks && transcriptionState === "ready" && !gigMode);
  // For the marks, and for the desk on the Proof tab, marks or not.
  let proofWanted = $derived(transcriptionState === "ready" && !gigMode && (showProofMarks || layout === "side"));
  let progress = $derived(proofMarksOn && proof ? proofProgress(proof.counts) : null);

  // The proof desk, one bar at a time, or "Whole page". The desk needs recorded
  // issues to walk; without them the whole page shows.
  const PROOF_VIEW_KEY = "fermata.proofView";
  const loadProofView = () => readPref(PROOF_VIEW_KEY, "desk", ["desk", "page"]);
  let proofView = $state(loadProofView());
  function chooseProofView(next) {
    proofView = next;
    writePref(PROOF_VIEW_KEY, next);
  }
  let deskAvailable = $derived(!!proof && proof.issues_recorded && proof.bars_total > 0 && proof.bars.length > 0);
  let deskWanted = $derived(layout === "side" && proofView === "desk" && !gigMode);
  let deskShown = $derived(deskWanted && transcriptionState === "ready" && deskAvailable);
  // Not known yet: the panes wait behind a line rather than flashing up and going.
  let deskPending = $derived(
    deskWanted &&
      !deskShown &&
      ((transcriptionState === "loading" && !!score.has_transcription) ||
        (transcriptionState === "ready" && proofLoading)),
  );
  // Kept while the whole page is looked at. A new score starts on its first bar
  // to check, in the tab's chosen view, whatever a Fix switched to.
  let deskBar = $state(null);
  $effect(() => {
    void scoreId;
    untrack(() => {
      deskBar = null;
      proofView = loadProofView();
    });
  });
  const settings = getSettings();

  /** The desk's Fix where the desk can't make it, this visit only: the whole
   * page, or the source editor when there are no unsaved note edits. */
  function fixOnPage() {
    proofView = "page";
    if (!noteEditsUnsaved) openSourceForFix();
  }

  /** Save a desk fix and record the bar as fixed. Resolves to the proof state,
   * or null when the answer wasn't kept (proofNotice says why). */
  async function saveDeskFix(content, bar, opts) {
    const id = scoreId;
    await saveNoteEdit(content, opts);
    // Another score may have opened while the save was out.
    if (scoreId !== id) return null;
    // The new transcription's own read of the marks starts this tick; the one below supersedes it.
    await tick();
    const state = (await loadProof()) ?? proof;
    if (scoreId !== id) return null;
    if (!state || state.bars.find((b) => b.bar === bar)?.status === "fixed") return state;
    return answerProof({ status: "fixed", bars: [bar] });
  }

  async function cropDeskBars(region, { width, focus }) {
    return cropBars(api.fileUrl(score.id, score.hash), region, { width, focus });
  }

  $effect(() => {
    const toCheck = proof?.counts?.to_check;
    if (Number.isInteger(toCheck)) onProofCount(toCheck);
  });

  function isProofState(p) {
    return !!p && Array.isArray(p.bars) && Number.isInteger(p.bars_total) && !!p.counts;
  }

  /** Resolves to the state read, or null when there's none or a newer read took over. */
  async function loadProof() {
    const id = scoreId;
    const gen = ++proofGen;
    proofLoading = true;
    try {
      const p = await api.proof(id);
      if (gen !== proofGen) return null;
      proof = isProofState(p) ? p : null;
      return proof;
    } catch {
      // No transcription, or a server without the endpoint: nothing to mark.
      if (gen === proofGen) proof = null;
      return null;
    } finally {
      if (gen === proofGen) proofLoading = false;
    }
  }

  $effect(() => {
    const on = proofWanted;
    const t = transcription;
    void t?.updated_at;
    void t?.source;
    void t?.content;
    if (!on || !t) {
      proofGen++;
      untrack(() => {
        proof = null;
        proofLoading = false;
      });
      return;
    }
    untrack(loadProof);
  });

  $effect(() => {
    void scoreId;
    untrack(() => (proofNotice = ""));
    // The crops' document belongs to this score.
    return () => closeCropDocument();
  });

  const PROOF_VIEWS = [
    { value: "desk", label: "Bar by bar" },
    { value: "page", label: "Whole page" },
  ];

  const PROOF_STALE =
    "This transcription changed since its bars were loaded, so that answer wasn't saved. The marks show it as it is now.";
  const PROOF_STALE_KEPT =
    "This transcription changed somewhere else, so that answer wasn't saved. Your unsaved edits are still here; the marks show what is stored.";
  const PROOF_TRASHED = "This score was moved to the trash, so that answer wasn't saved.";

  function plural(n, one, many) {
    return n === 1 ? one : many;
  }

  /** One answer from the marks: `{ status, bars }` or `{ status, pattern_key }`.
   * Resolves to the new proof state, or null when nothing was recorded; proofNotice says why. */
  async function answerProof(selection) {
    if (!proof) return null;
    proofNotice = "";
    try {
      const state = await api.answerProof(scoreId, {
        ...selection,
        expected_transcription_updated_at: proof.transcription_updated_at,
      });
      proofGen++; // an older read still in flight must not undo this one
      proof = isProofState(state) ? state : proof;
      if (selection.pattern_key != null) {
        const answered = state.answered_bars?.length ?? 0;
        const skipped = state.skipped_bars?.length ?? 0;
        proofNotice =
          `Marked ${answered} ${plural(answered, "bar", "bars")} as right.` +
          (skipped ? ` Skipped ${skipped} that ${plural(skipped, "has", "have")} something else to check.` : "");
      }
      return proof;
    } catch (e) {
      if (e?.status === 409 && e.detail?.error === "stale_proof") {
        // Changed elsewhere since these bars were read: show what's there now (the
        // staff too, unless an editor holds work a reload would lose) and let the reader look again.
        const keep = noteEditsUnsaved || (editorOpen && draft !== (transcription?.content ?? ""));
        proofNotice = keep ? PROOF_STALE_KEPT : PROOF_STALE;
        if (!keep) {
          try {
            await reloadTranscription();
          } catch {
            // the bars below are still worth showing
          }
        }
        // Awaited, so a second answer is never made on the stale state.
        await loadProof();
      } else if (e?.status === 409) {
        // The other refusal: the score went to the trash elsewhere.
        proofNotice = PROOF_TRASHED;
      } else {
        proofNotice = `Couldn't save that answer: ${e?.message ?? e}`;
      }
      return null;
    }
  }

  /** The bar as printed, inverted when the reader inverts its pages. */
  async function cropProofBar(region) {
    const src = await cropBar(api.fileUrl(score.id, score.hash), region);
    return src ? { src, inverted: standLook.dark } : null;
  }

  // The marks' Fix where the note editor can't take the document: the source
  // editor, left as is if already open with a draft.
  function openSourceForFix() {
    if (!editorOpen) openEditor();
  }

  async function loadAnalysis() {
    try {
      analysis = await api.transcriptionAnalysis(score.id);
    } catch {
      // endpoint missing or failed: just offer the transcribe button and let that fail loudly
      analysis = null;
    }
  }

  // The empty state for a score with nothing to extract (#294). Staff counts are
  // shown only when measured: not with page_count 0 or a raster scan.
  function analysisSentence(a) {
    return capitalise(analysisText(a));
  }

  function analysisText(a) {
    if (a.page_count === 0) return a.reason || "No tab staff found";
    if (!a.vector) return a.reason || "No tab staff found: raster scan, staves were never counted";
    const staffNoun = a.standard_staff_count === 1 ? "staff" : "staves";
    const counts = `${a.standard_staff_count} standard ${staffNoun}, vector PDF`;
    return a.reason ? `${a.reason} (${counts})` : `No tab staff found: ${counts}`;
  }

  async function loadTranscription() {
    // scoreId, not score.id: this runs synchronously inside the $effect below,
    // and reading score.id would make every metadata PATCH reload it.
    const id = scoreId;
    const gen = ++loadGen;
    transcriptionState = "loading";
    fetchError = "";
    analysis = null;
    editedNotice = false;
    retranscribeError = "";
    // No row to ask for: say so without a request the server would 404.
    if (!untrack(() => score.has_transcription)) {
      transcriptionState = "none";
      loadAnalysis();
      return;
    }
    try {
      const t = await api.transcription(id);
      if (gen !== loadGen) return; // superseded by a newer load
      transcription = t;
      draft = t.content;
      transcriptionState = "ready";
      maybeDefaultToSide();
    } catch (e) {
      if (gen !== loadGen) return;
      if (e.status === 404) {
        transcriptionState = "none";
        loadAnalysis();
      } else {
        // endpoint missing or network down: don't pretend a transcription exists
        transcriptionState = "error";
        fetchError = e.message;
      }
    }
  }

  $effect(() => {
    void scoreId;
    if (!mounted.staff) return;
    loadTranscription();
    return () => {
      loadGen++; // invalidate any request still in flight from this run
    };
  });

  async function runTranscribe() {
    const gen = ++loadGen;
    transcriptionState = "transcribing";
    fetchError = "";
    const n = Number(tsNum);
    const d = Number(tsDen);
    const body = {};
    if (tsNum !== "" && tsDen !== "" && Number.isFinite(n) && Number.isFinite(d) && n > 0 && d > 0) {
      body.time_signature = [n, d];
    }
    try {
      const t = await api.transcribe(score.id, body);
      if (gen !== loadGen) return;
      transcription = t;
      draft = t.content;
      transcriptionState = "ready";
      maybeDefaultToSide();
    } catch (e) {
      if (gen !== loadGen) return;
      transcriptionState = "none";
      fetchError = e.message;
    }
  }

  async function setInstrument(ev) {
    const select = ev.currentTarget;
    const next = select.value === "" ? null : Number(select.value);
    if (next === instrumentId) return;
    const editedShown = transcriptionState === "ready" && transcription?.source === "edited";
    savingInstrument = true;
    retranscribeError = "";
    try {
      const saved = await onPatchScore({ instrument_id: next }, () => {
        select.value = instrumentId == null ? "" : String(instrumentId);
      });
      if (saved && editedShown) editedNotice = true;
    } finally {
      savingInstrument = false;
    }
  }

  // Extract again under the instrument now chosen, resending any time signature
  // the person supplied. If refused, the stored transcription stays shown.
  async function retranscribe() {
    // Work a new transcription would replace: unsaved note edits, and an open source editor's changed text.
    const sourceUnsaved = editorOpen && draft !== (transcription?.content ?? "");
    if (noteEditsUnsaved || sourceUnsaved) {
      const what = noteEditsUnsaved && sourceUnsaved ? "note and source" : noteEditsUnsaved ? "note" : "source";
      if (!window.confirm(`Your ${what} edits aren't saved. Transcribe again and lose them?`)) return;
    }
    const previous = transcription;
    const body = {};
    if (sourceKind(previous?.time_signature_source) === "supplied" && previous?.time_signature) {
      body.time_signature = previous.time_signature;
    }
    const gen = ++loadGen;
    retranscribeError = "";
    transcriptionState = "transcribing";
    try {
      const t = await api.transcribe(score.id, body);
      if (gen !== loadGen) return;
      transcription = t;
      draft = t.content;
      editorOpen = false;
    } catch (e) {
      if (gen !== loadGen) return;
      transcription = previous;
      retranscribeError = e.message;
    }
    transcriptionState = "ready";
  }

  function instrumentLabel(instrument) {
    return `${instrument.name} (${instrument.string_pitches.join(" ")})`;
  }

  function openEditor() {
    draft = transcription?.content ?? "";
    saveError = "";
    saveConflict = null;
    editorOpen = true;
  }

  async function saveEdit({ overwrite = false } = {}) {
    if (!draft.trim()) {
      // the backend's min_length=1 would bounce this as an opaque 422
      saveError = "Can't save empty content.";
      return;
    }
    if (noteEditsUnsaved && !window.confirm(SAVE_SOURCE_QUESTION)) return;
    saving = true;
    saveError = "";
    saveConflict = null;
    try {
      // The precondition (#267): the stamp of the edited row this draft was opened
      // from, or, when replacing after a conflict, the stamp stored now.
      const expected = overwrite ? await currentEditStamp() : editedStamp();
      const res = await api.saveTranscription(score.id, draft, expected);
      // The edit wins on content and source; `res` on everything else, including
      // its empty warnings and null bar figures, which clear stale values.
      transcription = { ...transcription, ...res, content: draft, source: "edited" };
      editorOpen = false;
    } catch (e) {
      // 409: saved or reverted elsewhere since this editor opened, nothing written.
      // The editor stays open with the draft, since the two actions beside the message need it.
      if (e?.status === 409) {
        saveConflict = { source: e?.detail?.source ?? null };
      } else {
        saveError = String(e?.message ?? e);
      }
    } finally {
      saving = false;
    }
  }

  /** "Load what is stored", from the source editor: the stored text replaces the draft. */
  async function loadStoredIntoDraft() {
    if (noteEditsUnsaved && !window.confirm(LOAD_STORED_QUESTION)) return;
    resolvingConflict = "load";
    try {
      await reloadTranscription();
      saveConflict = null;
    } catch (e) {
      saveError = String(e?.message ?? e);
    } finally {
      resolvingConflict = "";
    }
  }

  async function saveDraftOverStored() {
    resolvingConflict = "overwrite";
    try {
      await saveEdit({ overwrite: true });
    } finally {
      resolvingConflict = "";
    }
  }

  // The note editor's save (#10): the source editor's PUT and #267 precondition,
  // so the two editors can't disagree about which row they write over.
  async function saveNoteEdit(content, { overwrite = false } = {}) {
    const expected = overwrite ? await currentEditStamp() : editedStamp();
    const res = await api.saveTranscription(score.id, content, expected);
    transcription = { ...transcription, ...res, content, source: "edited" };
    draft = content;
  }

  /** The edited row's `updated_at` this page edits on top of; null for an
   * extracted row, so a first hand edit saves unconditionally. */
  function editedStamp() {
    return transcription?.source === "edited" ? (transcription.updated_at ?? null) : null;
  }

  /** The stamp stored now, for the conflict panel's deliberate "save mine over it". */
  async function currentEditStamp() {
    try {
      const t = await api.transcription(score.id);
      return t?.source === "edited" ? (t.updated_at ?? null) : null;
    } catch (e) {
      if (e?.status === 404) return null; // reverted underneath - a fresh save
      throw e;
    }
  }

  /** "Load what is stored" beside a refused save. Not loadTranscription(), whose
   * "loading" state unmounts the staff pane and the open note editor. */
  async function reloadTranscription() {
    const gen = ++loadGen; // invalidates anything else in flight, and vice versa
    try {
      const t = await api.transcription(scoreId);
      if (gen !== loadGen) return;
      transcription = t;
      draft = t.content;
    } catch (e) {
      if (e?.status === 404) {
        await loadTranscription();
        return;
      }
      throw e;
    }
  }

  async function revertToExtracted() {
    if (!window.confirm(noteEditsUnsaved ? REVERT_UNSAVED_QUESTION : REVERT_QUESTION)) return;
    reverting = true;
    fetchError = "";
    try {
      // Deletes only the edited row and returns what's left: a real revert to the
      // extracted row, not a re-extraction that could bar things differently.
      const t = await api.deleteTranscription(score.id);
      transcription = t;
      draft = t.content;
      editorOpen = false;
    } catch (e) {
      if (e.status === 404) {
        // no extracted row was left: not a failure, but the old edit isn't showing either
        transcription = null;
        transcriptionState = "none";
        fetchError = "Reverted — no extracted transcription was left to fall back to.";
        loadAnalysis();
      } else if (e.status === 405) {
        // DELETE /transcription isn't on this server yet: say so rather than leave the stale edit
        fetchError = "Revert isn't available yet - the server needs the latest backend deployed.";
      } else {
        fetchError = e.message;
      }
    } finally {
      reverting = false;
    }
  }
</script>

{#snippet instrumentPicker()}
  {#if instruments.loaded && !instruments.error}
    {#if instruments.list.length || instrumentId != null}
      <label class="instrument-pick">
        Instrument
        <select
          class="instrument-select"
          value={instrumentId == null ? "" : String(instrumentId)}
          onchange={setInstrument}
          disabled={trashed || savingInstrument}
          title="The tuning a transcription of this score is read against"
        >
          <option value="">None - tuning from the page</option>
          {#each instruments.list as instrument (instrument.id)}
            <option value={String(instrument.id)}>{instrumentLabel(instrument)}</option>
          {/each}
          {#if instrumentId != null && !chosenInstrument}
            <!-- Named rather than shown as None, which it is not. -->
            <option value={String(instrumentId)}>
              {goneInstrumentId === instrumentId
                ? "An instrument that is no longer available"
                : "Looking up this score's instrument…"}
            </option>
          {/if}
        </select>
      </label>
    {:else}
      <p class="instrument-pick instrument-none">
        Tuned differently? <a href="#/settings">Add the instrument</a>, then choose it here.
      </p>
    {/if}
  {/if}
{/snippet}

{#snippet retranscribeNotice()}
  {#if editedNotice && transcription.source === "edited"}
    <div class="retranscribe-offer" role="status">
      <span>
        This transcription was edited by hand, so it stays as it is. Revert to the extracted
        one to transcribe it again.
      </span>
      <button class="ghost" onclick={() => (editedNotice = false)}>OK</button>
    </div>
  {:else if tuningFit === "stale"}
    <div class="retranscribe-offer" role="status" data-tuning-fit="stale">
      <span>
        {#if !chosenInstrument}
          This transcription was read against an instrument this score no longer names.
        {:else if samePitches}
          This transcription took its tuning from the page, not from
          {instrumentLabel(chosenInstrument)}.
        {:else}
          This transcription was made for a different tuning than
          {instrumentLabel(chosenInstrument)}.
        {/if}
      </span>
      <button class="retranscribe" onclick={retranscribe} disabled={trashed}>Transcribe again</button>
    </div>
  {:else if tuningFit === "unfit"}
    <p class="retranscribe-offer" role="status" data-tuning-fit="unfit">
      This tab has {transcription.tuning.length} lines, so the
      {chosenInstrument.string_pitches.length} strings of {chosenInstrument.name} can't be read
      against it.
    </p>
  {/if}
  {#if retranscribeError}
    <p class="retranscribe-offer warn" role="status">
      Couldn't transcribe again, so the transcription below is unchanged. {retranscribeError}
    </p>
  {/if}
{/snippet}

{#snippet transcriptionNotes()}
      {#if !gigMode && warningsList.length}
        {#if scopedWarnings.length || rhythmCapped}
          <div class="warnings">
            <p class="warnings-summary">
              <span class="warn-icon" aria-hidden="true">⚠</span>
              <span class="warn-text">{warningsSummary}</span>
            </p>
            <div class="warnings-detail">
              <ul>
                {#each scopedWarnings as w}
                  {@const [lead, tail] = splitWarning(w)}
                  <li>{lead}{#if tail}<span class="detail-tail">{tail}</span>{/if}</li>
                {/each}
              </ul>
              {#if standingNotes.length}
                <p class="standing-note">Also: {standingNotes.join("; ")}.</p>
              {/if}
            </div>
          </div>
        {:else if standingNotes.length}
          <p class="standing-footnote">Standing limits: {standingNotes.join("; ")}.</p>
        {/if}
      {/if}
      {#if !gigMode && (hasProvenance || tuning)}
        <!-- Outside the warnings on purpose: a read or assumed meter is a standing fact,
             not a warning, whether or not there are any. -->
        <div class="provenance">
          {#if hasProvenance}
            <p class="prov-line">
              {#if provenance.assumed.length}
                <!-- First, with the app's usual mark for something unverified. -->
                <span class="prov-assumed">
                  <span class="mark" aria-label="Unverified">●</span>
                  Assumed, not read from the page: {provenance.assumed.join(", ")}.
                </span>
              {/if}
              {#if provenance.supplied.length}
                <span class="prov-supplied">As you supplied it: {provenance.supplied.join(", ")}.</span>
              {/if}
              {#if provenance.read.length}
                <span class="prov-read">Read from the page: {provenance.read.join(", ")}.</span>
              {/if}
            </p>
          {/if}
          {#if tuning}
            <!-- A sentence of its own: what was recognised, and what that doesn't amount to. -->
            <p class="prov-tuning" class:incomplete={tuning.kind === "incomplete"}>
              {#if tuning.kind === "incomplete"}
                <span class="mark" aria-label="Unverified">●</span>
              {/if}
              {tuning.text}
            </p>
          {/if}
        </div>
      {/if}
      {#if !gigMode}
        <div class="instrument-row">
          {@render instrumentPicker()}
          {#if compactPlay}{@render retranscribeNotice()}{/if}
        </div>
      {/if}
      {#if !gigMode}
        <!-- Stored decoder counts, not prose to summarise (#155). Disclosures hides
             zero counters, and everything for a row that measured none. -->
        <Disclosures {transcription} />
      {/if}
{/snippet}

{#snippet transcriptionTools()}
  {#if !gigMode && transcriptionState === "ready" && layout !== "pdf" && !deskShown && !deskPending}
    <div class="toolbar">
      <div class="editor-controls">
        {#if layout === "side" && deskAvailable}
          <Segmented
            class="proof-view-switch"
            label="How to check"
            size="sm"
            options={PROOF_VIEWS}
            value={proofView}
            onchange={chooseProofView}
          />
        {/if}
        <span class="source-badge" class:edited={transcription.source === "edited"}>
          {transcription.source === "edited" ? "Edited" : "From the PDF"}
        </span>
        <!-- The title names the stored format: MusicXML, or alphaTex on an older row. -->
        <button
          class="ghost"
          title={`Edit the ${transcription.format === "alphatex" ? "alphaTex" : "MusicXML"} this staff is drawn from`}
          disabled={trashed && !editorOpen}
          onclick={() => (editorOpen ? (editorOpen = false) : openEditor())}
        >
          {editorOpen ? "Close editor" : "Edit source"}
        </button>
        {#if transcription.source === "edited"}
          <button class="ghost" disabled={reverting || trashed} onclick={revertToExtracted}>
            {reverting ? "Reverting…" : "Revert to extracted"}
          </button>
        {/if}
        <button
          class="ghost proof-toggle"
          class:on={showProofMarks}
          aria-pressed={showProofMarks}
          onclick={toggleProofMarks}
          title="Mark the bars the transcription is unsure of, to check against the page"
        >
          Show bars to check
        </button>
        {#if progress}
          <span class="proof-progress" data-proof-checked={progress.checked} data-proof-total={progress.total}>
            {progress.text}
          </span>
        {/if}
        <span class="proof-notice" role="status">{proofMarksOn ? proofNotice : ""}</span>
      </div>
    </div>
  {/if}
{/snippet}

<!-- The notes are always in the staff's details sheet; a compact Play puts
     the tools there too. -->
{#snippet playDetails()}
  {#if transcriptionState === "ready" && !deskShown && !deskPending}
    {#if compactPlay}{@render transcriptionTools()}{/if}
    {@render transcriptionNotes()}
  {/if}
{/snippet}

{#snippet pdfPane(hidden)}
  <div class="pane" class:hidden>
    <!-- Active in "side" too: arrows and Space turn pages there (pedals, #106),
         except while the note editor is on. -->
    {#key partRetries}
      {#await loadPart("pdf") then PdfViewer}
        <PdfViewer
          {score}
          {gigMode}
          {onToggleGig}
          {practiceLabel}
          {onStopPractice}
          {setlistWalk}
          active={(activeLayout === "pdf" || activeLayout === "side") && !staffOwnsKeys && !deskShown}
        />
      {:catch}
        <PartError onRetry={() => partRetries++} />
      {/await}
    {/key}
  </div>
{/snippet}

{#snippet staffPane(hidden)}
  <div class="pane staff-pane" class:hidden>
    <!-- The pane's heading, for the outline under the folio's h1. -->
    <h2 class="pane-heading">Tab</h2>
    {#if transcriptionState === "loading"}
      <p class="hint">Checking for a transcription…</p>
    {:else if transcriptionState === "error"}
      <div class="empty-state">
        <p class="hint warn">Couldn't reach the transcription service{fetchError ? `: ${fetchError}` : ""}.</p>
        <button onclick={loadTranscription}>Retry</button>
      </div>
    {:else if transcriptionState === "transcribing"}
      <p class="hint">Transcribing…</p>
    {:else if transcriptionState === "none"}
      <div class="empty-state">
        <div class="empty-icon">𝄢</div>
        {#if analysis && (!analysis.extractable || analysis.tab_staff_count === 0)}
          <!-- Both checked: analyze() sets extractable to tab_staff_count > 0 today, but
               either field changing alone should still land here. -->
          <h3>No tab to extract</h3>
          <p>{analysisSentence(analysis)}</p>
        {:else}
          <h3>No staff transcription yet</h3>
          <p>
            Fermata can pull the guitar tab out of this PDF and render it as a playable,
            editable staff, saved as MusicXML so it opens in other notation software too.
            Fret and string extraction is accurate; how much of the rhythm
            can be recovered depends on how the PDF was engraved, and anything left
            uncertain is listed alongside the finished staff. Check it against the PDF
            before trusting it.
          </p>
          <div class="ts-input">
            <label>
              Time signature <span class="opt">(optional — used only if it can't be read from the score)</span>
              <span class="ts-fields">
                <input type="number" min="1" max="32" placeholder="4" bind:value={tsNum} />
                <span class="slash">/</span>
                <input type="number" min="1" max="32" placeholder="4" bind:value={tsDen} />
              </span>
            </label>
          </div>
          {@render instrumentPicker()}
          {#if fetchError}<p class="hint warn">{fetchError}</p>{/if}
          <button class="primary" onclick={runTranscribe} disabled={trashed || savingInstrument}>
            Transcribe this PDF
          </button>
        {/if}
      </div>
    {:else if transcriptionState === "ready"}
      <!-- States, not notes: they explain what is heard, so they stay above the staff. -->
      {#if !compactPlay && !gigMode && stateNotice}
        <div class="instrument-row">{@render retranscribeNotice()}</div>
      {/if}
      {#if editorOpen}
        <div class="editor">
          <textarea class="editor-input" bind:value={draft} spellcheck="false"></textarea>
          <div class="editor-actions">
            {#if saveError}<span class="hint warn">{saveError}</span>{/if}
            <button class="ghost" onclick={() => (editorOpen = false)}>Cancel</button>
            <button class="primary" disabled={saving || !draft.trim()} onclick={() => saveEdit()}>
              {saving ? "Saving…" : "Save & render"}
            </button>
          </div>
          {#if saveConflict}
            <!-- A refused save (#267): the editor stays open with the draft, and these are
                 the two things to do with it. -->
            <div class="editor-conflict" role="status" data-transcription-conflict={saveConflict.source ?? "gone"}>
              <span class="hint warn">
                {#if saveConflict.source}
                  This score's transcription changed somewhere else after you
                  opened it here, so nothing was saved.
                {:else}
                  The edit you opened here was thrown away somewhere else, so
                  nothing was saved.
                {/if}
              </span>
              <button
                class="ghost"
                disabled={!!resolvingConflict || saving}
                onclick={loadStoredIntoDraft}
                title="Replace what is in this box with what is stored now."
              >
                {resolvingConflict === "load" ? "Loading…" : "Load what is stored"}
              </button>
              <button
                class="ghost"
                disabled={!!resolvingConflict || saving}
                onclick={saveDraftOverStored}
                title="Save what is in this box on top of the stored version, replacing it."
              >
                {resolvingConflict === "overwrite" ? "Saving…" : "Save mine over it"}
              </button>
            </div>
          {/if}
        </div>
      {/if}
      <div class="staff-render">
        {#if gigMode && gigMarkTitle}
          <span class="gig-mark" title={gigMarkTitle} aria-label={`Unverified: ${gigMarkTitle}`}>●</span>
        {/if}
        <!-- Always "extracted", edited rows too: a PDF's transcription's tempo
             isn't a printed marking. -->
        {#key partRetries}
        {#await loadPart("staff") then TabViewer}
        <TabViewer
          tex={transcription.content}
          format={transcription.format}
          staffSource="extracted"
          {gigMode}
          {onToggleGig}
          {practiceLabel}
          {onStopPractice}
          {setlistWalk}
          active={staffOwnsKeys}
          editable={!gigMode && !trashed}
          onSaveEdit={saveNoteEdit}
          onReloadEdit={reloadTranscription}
          onEditModeChange={(on) => (staffEditing = on)}
          onUnsavedChange={(unsaved) => (noteEditsUnsaved = unsaved)}
          proof={proofMarksOn || deskShown ? proof : null}
          proofReadOnly={trashed}
          onProofAnswer={answerProof}
          proofCrop={score.file_type === "pdf" ? cropProofBar : null}
          onOpenSource={trashed ? null : openSourceForFix}
          staffAlone={activeLayout === "staff"}
          details={compactPlay || hasNotes ? playDetails : null}
          detailsWarn={hasWarnings}
        />
        {:catch}
          <PartError onRetry={() => partRetries++} />
        {/await}
        {/key}
      </div>
    {/if}
  </div>
{/snippet}

<div class="compare">
  <!-- The view is the folio's tab (Viewer.svelte), so this row holds only what acts
       on the transcription, and isn't drawn without one. -->
  {#if !compactPlay}{@render transcriptionTools()}{/if}

  {#if deskShown}
    {#key partRetries}
    {#await loadPart("desk")}
      <p class="desk-loading" role="status">Loading the bars to check…</p>
    {:then ProofDesk}
    <ProofDesk
      {proof}
      {transcription}
      bind:bar={deskBar}
      notice={proofNotice}
      readOnly={trashed}
      crop={score.file_type === "pdf" ? cropDeskBars : null}
      staffTheme={settings.staff_theme}
      onAnswer={answerProof}
      onFix={trashed ? null : fixOnPage}
      pageEdits={noteEditsUnsaved}
      onSaveFix={trashed ? null : saveDeskFix}
      onReloadFix={reloadTranscription}
      onView={chooseProofView}
    />
    {:catch}
      <PartError onRetry={() => partRetries++} />
    {/await}
    {/key}
  {:else if deskPending}
    <p class="desk-loading" role="status">Loading the bars to check…</p>
  {/if}

  <div class="panes" class:side={activeLayout === "side"} class:behind={deskShown || deskPending}>
    <!-- Each pane stays mounted once shown and is hidden with CSS, so a layout
         switch neither re-renders the PDF nor stops playback. -->
    {#if mounted.pdf}{@render pdfPane(activeLayout === "staff")}{/if}
    {#if mounted.staff}{@render staffPane(activeLayout === "pdf")}{/if}
  </div>
</div>

<style>
  .compare {
    position: relative;
    flex: 1;
    min-height: 0;
    display: flex;
    flex-direction: column;
  }

  /* Behind the proof desk: still mounted at full size, so "Whole page" is
     instant and nothing in it (an edit, the place) is lost. */
  .panes.behind {
    position: absolute;
    inset: 0;
    visibility: hidden;
    pointer-events: none;
  }

  .desk-loading {
    margin: 4rem auto;
    color: var(--ink-dim);
    text-align: center;
  }

  /* Wraps on a narrow screen rather than squeezing buttons out of sight. */
  .toolbar {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    padding: 10px 16px;
    border-bottom: 1px solid var(--line);
    background: var(--bg-raised);
  }

  .editor-controls {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
  }

  .ghost {
    background: none;
    border-color: transparent;
    color: var(--ink-dim);
  }

  .ghost:hover {
    border-color: var(--line);
    color: var(--ink);
  }

  .source-badge {
    font-size: 11px;
    letter-spacing: 0.02em;
    color: var(--ink-dim);
    border: 1px solid var(--line);
    border-radius: 99px;
    padding: 2px 9px;
  }

  .source-badge.edited {
    color: var(--brass-bright);
    border-color: var(--brass);
  }

  .proof-toggle.on {
    border-color: var(--line);
    color: var(--ink);
  }

  .proof-progress,
  .proof-notice {
    font-size: 12.5px;
    color: var(--ink-dim);
  }

  .proof-toggle,
  .proof-progress {
    white-space: nowrap;
  }

  .proof-notice:empty {
    display: none;
  }

  .panes {
    position: relative;
    flex: 1;
    min-height: 0;
    display: flex;
  }

  .panes.side {
    flex-direction: row;
  }

  .pane {
    flex: 1;
    min-width: 0;
    min-height: 0;
    display: flex;
    flex-direction: column;
    overflow: hidden;
  }

  /* The inactive pane is pulled out of flow, not unmounted. Absolute + inset
     rather than display:none, so a PdfViewer mounted hidden still measures a width. */
  .pane.hidden {
    position: absolute;
    inset: 0;
    visibility: hidden;
    pointer-events: none;
  }

  .panes.side .pane + .pane {
    border-left: 1px solid var(--line);
  }

  @media (max-width: 860px) {
    .panes.side {
      flex-direction: column;
    }

    .panes.side .pane + .pane {
      border-left: none;
      border-top: 1px solid var(--line);
    }
  }

  .staff-pane {
    overflow-y: auto;
  }

  .staff-render {
    position: relative;
    flex: 1;
    min-height: 0;
    display: flex;
    flex-direction: column;
  }

  /* The one thing that survives into gig mode: a dot clear of TabViewer's gig
     HUD, only when something is unverified (see gigMarkTitle). */
  .gig-mark {
    position: absolute;
    top: 10px;
    right: 14px;
    z-index: 3;
    font-size: 10px;
    line-height: 1;
    color: var(--danger);
    cursor: default;
  }

  .hint {
    color: var(--ink-dim);
    text-align: center;
    margin: 40px 20px;
  }

  .hint.warn {
    color: var(--danger);
  }

  .empty-state {
    max-width: 420px;
    margin: 40px auto;
    padding: 0 20px;
    text-align: center;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 14px;
  }

  .empty-icon {
    font-size: 40px;
    color: var(--brass);
  }

  .pane-heading {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip-path: inset(50%);
    white-space: nowrap;
  }

  .empty-state h3 {
    font-size: 17px;
  }

  .empty-state p {
    color: var(--ink-dim);
    font-size: 13.5px;
    line-height: 1.55;
    margin: 0;
  }

  .ts-input {
    width: 100%;
  }

  .ts-input label {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 6px;
    font-size: 12.5px;
    color: var(--ink-dim);
  }

  .opt {
    font-size: 11px;
    opacity: 0.8;
  }

  .ts-fields {
    display: flex;
    align-items: center;
    gap: 6px;
  }

  .ts-fields input {
    width: 52px;
    text-align: center;
  }

  .slash {
    color: var(--ink-dim);
  }

  .warnings {
    margin: 12px 16px 0;
    border: 1px solid var(--danger);
    border-radius: 8px;
    background: var(--danger-wash);
    overflow: hidden;
  }

  .warnings-summary {
    display: flex;
    align-items: center;
    gap: 8px;
    margin: 0;
    padding: 9px 14px;
    font-size: 13px;
    color: var(--danger);
    text-align: left;
  }

  .warn-icon {
    flex: none;
  }

  .warn-text {
    flex: 1;
    font-weight: 600;
  }

  .warnings-detail {
    padding: 0 14px 10px;
  }

  .warnings-detail ul {
    margin: 0;
    padding-left: 20px;
    font-size: 12.5px;
    color: var(--ink);
  }

  .warnings-detail li {
    margin: 3px 0;
  }

  /* the justification clause, dimmer but always shown (no hover on touch) */
  .detail-tail {
    color: var(--ink-dim);
  }

  .standing-note {
    margin: 8px 0 0;
    font-size: 11.5px;
    color: var(--ink-dim);
  }

  .standing-footnote {
    margin: 10px 16px 0;
    font-size: 11.5px;
    color: var(--ink-dim);
  }

  /* No colour, weight or "warning": an assumed meter is a fact, not a fault. */
  .provenance {
    margin: 10px 16px 0;
    font-size: 11.5px;
    color: var(--ink-dim);
  }

  .provenance p {
    margin: 0;
  }

  .prov-line {
    display: flex;
    flex-wrap: wrap;
    gap: 4px 10px;
  }

  .provenance .mark {
    font-size: 9px;
    vertical-align: 1px;
    margin-right: 3px;
  }

  .editor {
    margin: 12px 16px 0;
    display: flex;
    flex-direction: column;
    gap: 8px;
  }

  .editor-input {
    width: 100%;
    min-height: 160px;
    resize: vertical;
    font-family: "SFMono-Regular", Consolas, Menlo, monospace;
    font-size: 12.5px;
    line-height: 1.5;
  }

  .editor-actions {
    display: flex;
    align-items: center;
    justify-content: flex-end;
    gap: 8px;
  }

  /* The sentence first, then the two choices, wrapping where the panel is narrow. */
  .editor-conflict {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: flex-end;
    gap: 8px;
    margin-top: 8px;
  }

  .editor-conflict .hint {
    margin-right: auto;
  }

  .instrument-pick {
    display: flex;
    align-items: center;
    gap: 6px;
    font-size: 12.5px;
    color: var(--ink-dim);
  }

  /* Plain text with a link, not a flex row: a row's gap split the sentence around the link. */
  .instrument-none {
    display: block;
    margin: 0;
  }

  /* In running text a link is marked by more than its colour. */
  .instrument-none a {
    text-decoration: underline;
  }

  .instrument-row {
    margin: 10px 16px 0;
    display: flex;
    flex-direction: column;
    gap: 8px;
  }

  .retranscribe-offer {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
    margin: 0;
    font-size: 12.5px;
  }

  .retranscribe-offer.warn {
    color: var(--danger);
  }

  /* Play tab: anything above the staff that doesn't fit scrolls the pane, never
     squeezes the staff. Side by side is left as it is. */
  .panes:not(.side) .staff-render {
    min-height: 60%;
  }
</style>
