<script>
  import { getContext, untrack } from "svelte";
  import GigWalk from "./GigWalk.svelte";
  import Icon from "./ui/Icon.svelte";
  import { api, sendKeepalive } from "./api.js";
  import { readFlag, readPref, writeFlag, writePref } from "./storage.js";
  import { STAND } from "./folio.js";
  import { fileLoadMessage } from "./score-file.js";
  import { hasCommandModifier, isTypingTarget } from "./keys.js";
  import { openPdf } from "./pdf-shared.js";
  import { standLook } from "./stand-look.svelte.js";
  import { TAP_MAX_MOVE, swipe } from "./gestures/index.js";

  let {
    score,
    gigMode = false,
    onToggleGig = () => {},
    practiceLabel = null,
    onStopPractice = () => {},
    // A setlist walk's controls for the gig HUD - see GigWalk.svelte.
    setlistWalk = null,
    // Whether Space, PageUp/PageDown and the arrows turn pages here: ScoreCompare
    // keeps this pane mounted beside a TabViewer whose shortcuts share keys.
    active = true,
  } = $props();

  // Keyed on the id, not `score`: every header edit hands down a fresh score
  // object, and none should reload the PDF.
  let scoreId = $derived(score.id);

  let container;

  // Where the pane is drawn decides its chrome: "stand" and "gig" toggle it on a
  // middle tap; "pane" (beside the staff in Proof) always shows a small bar.
  const stand = getContext(STAND) ?? null;
  let mode = $derived(gigMode ? "gig" : stand?.active ? "stand" : "pane");
  let chromeShown = $derived(mode === "pane" || !stand || stand.chrome);

  // Inverted on a dark stand; see stand-look.svelte.js.
  let darkMode = $derived(standLook.dark);

  // Dimmer for a dark room, inverted or not; remembered like the inversion.
  const DIM_KEY = "fermata.pdfDim";
  let dim = $state(readFlag(DIM_KEY));
  function toggleDim() {
    dim = !dim;
    writeFlag(DIM_KEY, dim);
  }
  let pageCount = $state(0);
  // Why the PDF couldn't be shown, or "".
  let loadError = $state("");
  let currentPage = $state(1);
  let halfPage = $state(false);
  let saveTimer;
  // The last_page write the timer is holding: { id, page }, or null.
  let pendingSave = null;

  // Two-page spread for a pane wide enough (an unfolded phone, a tablet). "auto"
  // decides on every resize; "on"/"off" are the reader's remembered override.
  const SPREAD_KEY = "fermata.pdfSpreadMode";
  const SPREAD_MIN_W = 760;
  const SPREAD_MIN_H = 480;
  const SPREAD_MIN_RATIO = 0.95;
  // .pages padding and the gap between the two pages in a spread
  const SPREAD_PAD_X = 32;
  const SPREAD_PAD_Y = 88;
  const SPREAD_GAP = 18;
  let spreadMode = $state(readPref(SPREAD_KEY, "auto", ["on", "off"]));
  let spreadActive = $state(false);
  // The page on the left of the pair while a spread is showing.
  let left = $state(1);

  // Every page gets a canvas of its final size, but only pages near the viewport
  // are drawn: a 100-page score in full is past iPad Safari's canvas limit.
  // Pages on screen are drawn whatever the total.
  const MAX_RATIO = 2;
  const MAX_PAGE_PIXELS = 8 * 1024 * 1024;
  const MAX_TOTAL_PIXELS = 32 * 1024 * 1024;
  // Single column, in viewport heights: draw one above and two below (reading runs
  // forward), keep bitmaps within three either way. A spread draws the pair either side.
  const DRAW_ABOVE = 1;
  const DRAW_BELOW = 2;
  const KEEP_WITHIN = 3;
  // The open document's canvases, indexed by page number (0 is unused).
  let slots = [];

  // Hooks into the open document's pass for code outside it.
  let relayoutHook = null;
  let stampHook = null;
  let renderHook = null;
  // A turn asked for before the pages exist (the count is known a moment
  // earlier, so the keys are live): kept and honoured once they do.
  let pendingPage = null;
  // Whether such a turn was honoured, so the saved-page restore doesn't then override it.
  let turnedBeforeRestore = false;
  // The page this component last decided to show, while that scroll settles;
  // tracking is muted during a re-layout, so it can't be left to tracking.
  let intendedPage = null;
  let settleTimer;
  // Where this component last asked the pane to scroll, as { page, fraction }:
  // what a re-layout restores to while a turn is still on its way.
  let requestedScroll = null;
  // Whether a smooth turn is still travelling to `requestedScroll`. Left set, a
  // re-layout would discard the reader's own scrolling, so each way a travel ends
  // clears it: arrival, takeover, a re-layout's restore, or 200ms quiet.
  let scrollTravelling = false;
  // Closest approach to `requestedScroll` this travel, px; null before its first
  // scroll event. Only a retreat from it is a takeover.
  let travelClosest = null;
  let travelTimer;
  // px slack on "arrived" and "retreated": offsets land on device pixels, targets
  // are CSS pixels. A smaller takeover falls through to the quiet backstop.
  const SCROLL_SLACK = 1;

  // For the browser specs: data-render-settle-seq counts re-layouts that restored
  // the place and then rested; data-settle-seq marks the pane at rest with nothing
  // queued, removed when this component moves it.
  let settleSeq = 0;
  let stampTimer;
  // A quiet stamp that came due while pages were drawing, written when they finish.
  let stampDeferred = false;
  function markUnsettled() {
    // Any stamp is stale once this component asks the pane to move.
    clearTimeout(stampTimer);
    stampDeferred = false;
    container?.removeAttribute("data-settle-seq");
  }
  function markSettled() {
    if (container) container.dataset.settleSeq = String(++settleSeq);
  }
  let renderSettleSeq = 0;
  function markRenderSettled() {
    if (container) container.dataset.renderSettleSeq = String(++renderSettleSeq);
  }

  // Half-page turns are off on the stand until chosen. Entering gig mode turns
  // them on (the performer can still turn them off mid-set); leaving restores the stand's.
  let wasGig = false;
  let halfBeforeGig = false;
  $effect(() => {
    const gig = gigMode;
    untrack(() => {
      if (gig && !wasGig) {
        halfBeforeGig = halfPage;
        halfPage = true;
      } else if (!gig && wasGig) {
        halfPage = halfBeforeGig;
      }
    });
    wasGig = gig;
  });

  // Bumped by the error card's Try again.
  let attempt = $state(0);

  $effect(() => {
    const id = scoreId;
    void attempt;
    // A different score starts from its own first page, not the last one's.
    pageCount = 0;
    loadError = "";
    currentPage = 1;
    left = 1;
    spreadActive = false;
    let cancelled = false;
    let loadingTask = null;
    let pdfDoc = null;
    let resizeObserver;
    let pointerQuery;
    function onPointerChange() {
      evalSpread();
      relayoutHook?.();
    }
    let resizeTimer;
    // The CSS width every page is laid out at.
    let layoutWidth = 0;
    let pendingWidth = null;
    // Muted from a re-layout until its geometry has painted (two frames), when it reads the page itself.
    let suppressTracking = false;
    let trackQueued = false;
    // A resize was seen and its re-layout hasn't handed the pane back, debounce included:
    // the pane is waiting, not idle.
    let resizePending = false;
    let resizeSeq = 0;
    let layoutSeq = 0;
    let relayoutRestored = false;

    // Per page: its size at scale 1, its PDF.js page, and the width and ratio its canvas was drawn at.
    const sizes = [];
    const pdfPages = [];
    const held = [];
    // Page 1's aspect, standing in for pages not measured yet.
    let pageAspect = 1.4;
    // Pages to draw, most wanted first.
    let drawList = [];
    // The page being drawn and its PDF.js render task, or null.
    let drawing = null;
    let pumping = false;
    let sizing = false;
    let sizesSwept = false;
    let renderQueued = false;
    // A page already showing a bitmap is redrawn here, so it shows the old one (stretched) meanwhile.
    let scratch = null;

    function stampWhenQuiet() {
      clearTimeout(stampTimer);
      stampDeferred = false;
      stampTimer = setTimeout(stampIfIdle, 200);
    }
    function stampIfIdle() {
      // A pending re-layout stamps for itself; a page still drawing can still move the pane.
      if (cancelled || resizePending) return;
      if (pumping || sizing) {
        stampDeferred = true;
        return;
      }
      if (relayoutRestored) {
        relayoutRestored = false;
        markRenderSettled();
      }
      markSettled();
    }
    function stampIfDeferred() {
      if (stampDeferred && !pumping && !sizing) {
        stampDeferred = false;
        stampIfIdle();
      }
    }

    function computeWidth() {
      if (spreadActive) {
        const byWidth = (container.clientWidth - SPREAD_PAD_X - SPREAD_GAP) / 2;
        const byHeight = (container.clientHeight - SPREAD_PAD_Y) / pageAspect;
        return Math.max(100, Math.min(byWidth, byHeight, 1100));
      }
      // never below a sliver, for a pane with no size yet
      return Math.max(100, Math.min(container.clientWidth - 32, 1100));
    }

    function aspectOf(n) {
      return sizes[n] ? sizes[n].h / sizes[n].w : pageAspect;
    }

    // CSS size set outright, so a page with no bitmap still takes its place.
    function sizeSlot(n) {
      const canvas = slots[n];
      canvas.style.width = `${layoutWidth}px`;
      canvas.style.height = `${layoutWidth * aspectOf(n)}px`;
    }

    function ratioFor(n) {
      const area = layoutWidth * layoutWidth * aspectOf(n);
      return Math.min(window.devicePixelRatio || 1, MAX_RATIO, Math.sqrt(MAX_PAGE_PIXELS / area));
    }
    function pixelsFor(n) {
      const ratio = ratioFor(n);
      return Math.floor(layoutWidth * ratio) * Math.floor(layoutWidth * aspectOf(n) * ratio);
    }
    // Drawn at the current layout (or failed there, and not retried).
    function isDrawn(n) {
      const h = held[n];
      return !!h && h.width === layoutWidth && h.ratio === ratioFor(n);
    }

    function buildSlots() {
      const canvases = [];
      for (let n = 1; n <= pageCount; n++) {
        const canvas = document.createElement("canvas");
        canvas.className = "pdf-page";
        canvas.dataset.page = n;
        // no bitmap until the page is drawn
        canvas.width = 0;
        canvas.height = 0;
        slots[n] = canvas;
        sizeSlot(n);
        canvases.push(canvas);
      }
      container.append(...canvases);
      applyVisibility();
    }

    // Resize pages keeping the reader's place (same fraction down the same page);
    // a turn still on its way is re-aimed, since its destination may have moved.
    function resizeKeepingPlace(pages) {
      if (spreadActive) {
        pages.forEach(sizeSlot);
        return;
      }
      const place = positionAt(container.scrollTop);
      const aim = scrollTravelling ? offsetOf(requestedScroll) : null;
      pages.forEach(sizeSlot);
      let moved = false;
      const at = offsetOf(place);
      if (at !== null && Math.abs(at - container.scrollTop) >= 0.5) {
        container.scrollTop = at;
        moved = true;
      }
      if (aim !== null) {
        const to = offsetOf(requestedScroll);
        if (to !== null && (moved || Math.abs(to - aim) >= 0.5)) {
          travelClosest = null;
          container.scrollTo({ top: to, behavior: "smooth" });
        }
      }
    }

    function learnSize(n, page) {
      if (sizes[n]) return false;
      const { width, height } = page.getViewport({ scale: 1 });
      sizes[n] = { w: width, h: height };
      return Math.abs(height / width - pageAspect) * layoutWidth >= 0.5;
    }

    function scheduleRender() {
      if (renderQueued || cancelled || !slots.length) return;
      renderQueued = true;
      requestAnimationFrame(() => {
        renderQueued = false;
        if (!cancelled) updateRenders();
      });
    }

    // Which pages to draw (best first), which to keep, and which are on screen.
    function lookAtPane() {
      const order = [];
      const keep = new Set();
      const visible = new Set();
      const inRange = (p) => p >= 1 && p <= pageCount;
      if (spreadActive) {
        for (const p of [left, left + 1]) if (inRange(p)) visible.add(p);
        for (const p of [left, left + 1, left + 2, left + 3, left - 1, left - 2]) if (inRange(p)) order.push(p);
        for (let p = left - 4; p <= left + 5; p++) if (inRange(p)) keep.add(p);
        return { order, keep, visible };
      }
      const view = container.getBoundingClientRect();
      const h = view.height || 1;
      const ranked = [];
      for (let p = 1; p <= pageCount; p++) {
        const r = slots[p].getBoundingClientRect();
        if (r.bottom > view.top - KEEP_WITHIN * h && r.top < view.bottom + KEEP_WITHIN * h) keep.add(p);
        if (r.bottom <= view.top - DRAW_ABOVE * h || r.top >= view.bottom + DRAW_BELOW * h) continue;
        const overlap = Math.min(r.bottom, view.bottom) - Math.max(r.top, view.top);
        // on screen first, most visible first; then ahead of the reader before behind
        let rank;
        if (overlap > 0) {
          rank = -overlap / (r.height || 1);
          visible.add(p);
        } else if (r.top >= view.bottom) {
          rank = r.top - view.bottom;
        } else {
          rank = 2 * (view.top - r.bottom);
        }
        ranked.push({ p, rank });
      }
      ranked.sort((a, b) => a.rank - b.rank);
      for (const { p } of ranked) order.push(p);
      return { order, keep, visible };
    }

    function release(n) {
      slots[n].width = 0;
      slots[n].height = 0;
      held[n] = undefined;
      // and what PDF.js holds for drawing it, a decoded scan above all
      pdfPages[n]?.cleanup();
    }

    function updateRenders() {
      if (!pdfDoc || !slots.length) return;
      const { order, keep, visible } = lookAtPane();
      let budget = MAX_TOTAL_PIXELS;
      const draw = [];
      for (const p of order) {
        const cost = pixelsFor(p);
        if (cost > budget && !visible.has(p)) break;
        budget -= cost;
        draw.push(p);
      }
      drawList = draw;
      const wanted = new Set(draw);
      if (drawing && !wanted.has(drawing.n)) drawing.task.cancel();
      // Free what's out of reach, then, while over budget, the spare bitmaps farthest from the page read.
      let total = 0;
      for (const p of draw) total += pixelsFor(p);
      const spare = [];
      for (let p = 1; p <= pageCount; p++) {
        const canvas = slots[p];
        if (!canvas.width || wanted.has(p) || drawing?.n === p) continue;
        if (!keep.has(p)) {
          release(p);
        } else {
          spare.push(p);
          total += canvas.width * canvas.height;
        }
      }
      const centre = spreadActive ? left : currentPage;
      spare.sort((a, b) => Math.abs(b - centre) - Math.abs(a - centre));
      for (const p of spare) {
        if (total <= MAX_TOTAL_PIXELS) break;
        total -= slots[p].width * slots[p].height;
        release(p);
      }
      pump();
    }

    // Draw the list one page at a time, re-reading it after each since the reader may have moved.
    async function pump() {
      if (pumping) return;
      pumping = true;
      try {
        for (;;) {
          if (cancelled) return;
          const n = drawList.find((p) => !isDrawn(p));
          if (n === undefined) break;
          await drawPage(n);
        }
      } catch (e) {
        if (!cancelled) console.error(e);
      } finally {
        pumping = false;
      }
      if (cancelled) return;
      if (!sizesSwept) sweepSizes();
      stampIfDeferred();
    }

    async function drawPage(n) {
      let page = pdfPages[n];
      if (!page) {
        try {
          page = pdfPages[n] = await pdfDoc.getPage(n);
        } catch (e) {
          if (cancelled) return;
          // An unreadable page stays blank, marked like a failed draw so later pages still get drawn.
          console.error(e);
          held[n] = { width: layoutWidth, ratio: ratioFor(n) };
          return;
        }
      }
      if (cancelled) return;
      if (learnSize(n, page)) {
        resizeKeepingPlace([n]);
        scheduleRender();
      }
      // the pane may have moved on while the page was fetched
      if (!drawList.includes(n) || isDrawn(n)) return;
      const width = layoutWidth;
      const ratio = ratioFor(n);
      const canvas = slots[n];
      const viewport = page.getViewport({ scale: (width / sizes[n].w) * ratio });
      // A page already showing at another size keeps showing until the new bitmap is ready, so a
      // resize doesn't flash white.
      const direct = !held[n];
      const target = direct ? canvas : (scratch ??= document.createElement("canvas"));
      target.width = Math.floor(viewport.width);
      target.height = Math.floor(viewport.height);
      // canvasContext rather than canvas, which keeps PDF.js from moving the
      // drawing to a worker and taking the canvas over for good
      const task = page.render({ canvasContext: target.getContext("2d"), viewport });
      drawing = { n, task };
      try {
        await task.promise;
      } catch (e) {
        if (cancelled) return;
        if (direct) release(n);
        else target.width = target.height = 0;
        if (e?.name === "RenderingCancelledException") return;
        console.error(e);
        // not retried at this size; the page stays a blank sheet
        held[n] = { width, ratio };
        return;
      } finally {
        drawing = null;
      }
      if (cancelled) return;
      if (!direct) {
        canvas.width = target.width;
        canvas.height = target.height;
        canvas.getContext("2d").drawImage(target, 0, 0);
        target.width = target.height = 0;
      }
      held[n] = { width, ratio };
    }

    // Read every page's size in the background once the visible ones are drawn, so far
    // pages' offsets stop being estimates from page 1.
    async function sweepSizes() {
      sizesSwept = true;
      sizing = true;
      try {
        for (let from = 1; from <= pageCount; from += 16) {
          const batch = [];
          for (let p = from; p < from + 16 && p <= pageCount; p++) if (!sizes[p]) batch.push(p);
          if (!batch.length) continue;
          // a page that can't be read keeps page 1's shape
          const pages = await Promise.all(batch.map((p) => pdfDoc.getPage(p).catch(() => null)));
          if (cancelled) return;
          const changed = [];
          pages.forEach((page, i) => {
            if (!page) return;
            const p = batch[i];
            pdfPages[p] ??= page;
            if (learnSize(p, page)) changed.push(p);
          });
          if (changed.length) {
            resizeKeepingPlace(changed);
            scheduleRender();
          }
        }
      } catch (e) {
        if (!cancelled) console.error(e);
      } finally {
        sizing = false;
      }
      if (!cancelled) stampIfDeferred();
    }

    // Lay every page out at a new width and restore the place as page plus fraction.
    // Mid-turn, restore to the destination: assigning scrollTop ends the animation.
    function relayoutAt(width) {
      // nothing scrolls while a spread is showing
      const place = spreadActive
        ? null
        : scrollTravelling && requestedScroll
          ? requestedScroll
          : positionAt(container.scrollTop);
      layoutWidth = width;
      for (let n = 1; n <= pageCount; n++) sizeSlot(n);
      const to = offsetOf(place);
      if (to === null) return;
      container.scrollTop = to;
      relayoutRestored = true;
      endTravel();
    }

    function flushResize() {
      const width = pendingWidth;
      pendingWidth = null;
      const relaid = width !== null && Math.abs(width - layoutWidth) >= 2;
      if (relaid) relayoutAt(width);
      scheduleRender();
      suppressTracking = true;
      const mine = ++layoutSeq;
      const resizes = resizeSeq;
      requestAnimationFrame(() =>
        requestAnimationFrame(() => {
          // A later re-layout owns these frames now.
          if (cancelled || mine !== layoutSeq) return;
          suppressTracking = false;
          // Tracking was muted for this re-layout's scroll events and a still pane sends
          // no more, so the page is read off the geometry once.
          const seen = spreadActive || (!relaid && scrollTravelling) ? null : visiblePage();
          if (seen !== null) {
            intendedPage = null;
            // Only when it moved, or a still reader writes last_page on every resize.
            if (seen !== currentPage) setPage(seen);
          }
          // Unless a newer resize is waiting on its own re-layout.
          if (resizes === resizeSeq) {
            resizePending = false;
            stampWhenQuiet();
          }
        }),
      );
    }

    // Track the page most on screen once a frame while scrolling. Read from geometry,
    // not threshold crossings, which miss two well-visible pages trading places.
    function scheduleTrack() {
      if (trackQueued || cancelled) return;
      trackQueued = true;
      requestAnimationFrame(() => {
        trackQueued = false;
        // muted while a re-layout settles, which reads the page itself
        if (cancelled || suppressTracking) return;
        const seen = visiblePage();
        if (seen !== null) trackVisible(seen);
      });
    }

    (async () => {
      loadingTask = openPdf(api.fileUrl(id, untrack(() => score.hash)));
      pdfDoc = await loadingTask.promise;
      if (cancelled) return;
      pageCount = pdfDoc.numPages;
      const first = await pdfDoc.getPage(1);
      if (cancelled) return;
      pdfPages[1] = first;
      learnSize(1, first);
      pageAspect = sizes[1].h / sizes[1].w;
      relayoutHook = relayout;
      stampHook = stampWhenQuiet;
      renderHook = scheduleRender;
      // Spread decided before layout, so a saved page opens as the left page; clamped
      // for a file replaced by a shorter one.
      const restorePage = Math.max(1, Math.min(score.last_page || 1, pageCount));
      if (restorePage > 1 && !turnedBeforeRestore && pendingPage === null) {
        currentPage = restorePage;
      }
      evalSpread();
      layoutWidth = computeWidth();
      buildSlots();

      if (pendingPage !== null) {
        // Clamped here, not in goto(), which may have run before the count was known.
        const n = Math.min(pendingPage, pageCount);
        pendingPage = null;
        turnedBeforeRestore = true;
        if (spreadActive) {
          showLeft(n);
        } else {
          intendedPage = n;
          setPage(n);
          slots[n].scrollIntoView({ block: "start" });
        }
      } else if (restorePage > 1 && !turnedBeforeRestore && !spreadActive) {
        slots[restorePage].scrollIntoView({ block: "start" });
      }

      scheduleTrack();

      // Any viewport change (gig-mode fullscreen included) resizes the scroller and
      // the pages need laying out at the new width.
      resizeObserver = new ResizeObserver(() => {
        // fold/unfold is a resize, and is what flips auto mode
        evalSpread();
        relayout();
      });
      function relayout() {
        // Set now, not when the debounce fires: a turn going quiet within those 200ms
        // mustn't read as the pane being done.
        resizePending = true;
        resizeSeq += 1;
        clearTimeout(resizeTimer);
        resizeTimer = setTimeout(() => {
          if (cancelled) return;
          pendingWidth = computeWidth();
          flushResize();
        }, 200);
      }
      resizeObserver.observe(container);
      // a mouse plugged in, or a fold-state change, flips the pointer type
      pointerQuery = window.matchMedia?.("(pointer: coarse)");
      pointerQuery?.addEventListener("change", onPointerChange);

      container.addEventListener("scroll", onScroll, { passive: true });
      // A hand on the pane is read from wheel and touch (passive, evidence only). Not
      // pointerdown: it doesn't abort a smooth scroll, so a tap would end a travel still moving.
      container.addEventListener("wheel", onWheel, { passive: true });
      container.addEventListener("touchstart", onTouchStart, { passive: true });
      container.addEventListener("touchmove", onTouchMove, { passive: true });
      scheduleRender();
    })().catch((e) => {
      // Destroying the document mid-load rejects its waiters; that's teardown, not a failure.
      if (cancelled) return;
      loadError = pdfLoadMessage(e);
      // The way back out is in the chrome, so it shows.
      stand?.showChrome?.();
    });

    function onScroll() {
      // Checked here, not left to the quiet backstop: a wheel keeps re-arming that
      // timer, and a re-layout meanwhile would put the reader back on the turn.
      if (scrollTravelling) {
        const distance = travelDistance(requestedScroll);
        if (distance === null || distance <= SCROLL_SLACK) {
          // Arrived, or its target page is gone.
          endTravel();
        } else if (travelClosest !== null && distance > travelClosest + SCROLL_SLACK) {
          // Retreating from its closest approach: a hand on the pane.
          readerTookOver();
        } else {
          travelClosest = travelClosest === null ? distance : Math.min(travelClosest, distance);
          armTravelBackstop();
        }
      }
      clearTimeout(settleTimer);
      settleTimer = setTimeout(() => {
        const asked = intendedPage;
        intendedPage = null;
        if (asked === null || spreadActive) return;
        // Quiet short of the turn (a resting finger, a held scrollbar): follow the pane.
        // A short last page counts as arrived.
        const short = travelDistance({ page: asked, fraction: 0 });
        if (short === null || short > SCROLL_SLACK) scheduleTrack();
      }, 200);
      stampWhenQuiet();
      scheduleTrack();
      scheduleRender();
    }

    // Wheel or a dragging finger: any turn is over and the indicator follows the
    // reader, covering a hand holding the pane still, which onScroll can't see.
    function readerTookOver() {
      endTravel();
      intendedPage = null;
      scheduleTrack();
    }

    // A touchpad pinch arrives as a wheel with Ctrl held, and scrolls nothing.
    function onWheel(e) {
      if (e.ctrlKey) return;
      readerTookOver();
    }

    // A finger stops a smooth scroll, so it ends a travel at once, but is a takeover
    // only past a tap's distance: a gig-mode tap turns on release.
    let touchFrom = null;
    function onTouchStart(e) {
      if (scrollTravelling) endTravel();
      const t = e.touches[0];
      touchFrom = t ? { x: t.clientX, y: t.clientY } : null;
    }
    function onTouchMove(e) {
      const t = e.touches[0];
      if (!touchFrom || !t) return;
      if (Math.hypot(t.clientX - touchFrom.x, t.clientY - touchFrom.y) > TAP_MAX_MOVE) {
        touchFrom = null;
        readerTookOver();
      }
    }

    return () => {
      cancelled = true;
      relayoutHook = null;
      stampHook = null;
      renderHook = null;
      pointerQuery?.removeEventListener("change", onPointerChange);
      container?.removeEventListener("scroll", onScroll);
      container?.removeEventListener("wheel", onWheel);
      container?.removeEventListener("touchstart", onTouchStart);
      container?.removeEventListener("touchmove", onTouchMove);
      clearTimeout(settleTimer);
      clearTimeout(stampTimer);
      stampDeferred = false;
      intendedPage = null;
      // a new score inherits neither a turn pressed against the old one nor its
      // permission to skip the last_page restore
      pendingPage = null;
      turnedBeforeRestore = false;
      requestedScroll = null;
      endTravel();
      drawing?.task.cancel();
      resizeObserver?.disconnect();
      flushSave();
      clearTimeout(resizeTimer);
      // Free each bitmap first: Safari counts a detached canvas against its limit until collected.
      for (const canvas of slots) if (canvas) canvas.width = canvas.height = 0;
      if (scratch) scratch.width = scratch.height = 0;
      slots = [];
      // Empty for the next pass, with no old document left in the worker.
      container?.replaceChildren();
      // An instant scroll ends a smooth one from this document, which would otherwise
      // carry into the next score's pages and land (and save) the reader there.
      container?.scrollTo({ top: 0, behavior: "instant" });
      loadingTask?.destroy();
    };
  });

  // PDF.js reports a server answer as a ResponseException with the status and a bad
  // file as an InvalidPDFException; no answer at all comes back in browser-specific wording.
  const NO_ANSWER = /failed to fetch|networkerror|load failed/i;
  function pdfLoadMessage(e) {
    if (e?.name === "ResponseException") return fileLoadMessage(e.status);
    if (e?.name === "InvalidPDFException") return "This score's file couldn't be read as a PDF.";
    if (NO_ANSWER.test(e?.message ?? "")) return fileLoadMessage(0);
    return "Couldn't show this score's PDF.";
  }

  // The one place the page indicator moves, for turns and scrolls alike, including the debounced
  // last_page write.
  function setPage(n) {
    currentPage = n;
    stand?.notePage?.(n);
    clearTimeout(saveTimer);
    // A score in the trash refuses every write.
    if (untrack(() => score.deleted_at)) return;
    // The id now: `score` may be another one by the time the timer fires.
    pendingSave = { id: scoreId, page: n };
    saveTimer = setTimeout(flushSave, 1200);
  }

  // Send the debounced last_page write now: when the timer fires and whenever the
  // reader leaves, so a last-moment turn isn't lost. keepalive survives unload.
  function flushSave() {
    clearTimeout(saveTimer);
    const save = pendingSave;
    pendingSave = null;
    if (!save) return;
    sendKeepalive("PATCH", api.scoreUrl(save.id), { last_page: save.page }).catch(() => {});
  }

  $effect(() => {
    window.addEventListener("pagehide", flushSave);
    return () => window.removeEventListener("pagehide", flushSave);
  });

  // The page showing the largest fraction of itself, or null; a tie goes to the
  // lower page, since a pane split exactly at the gap is arriving there.
  function visiblePage() {
    const view = container.getBoundingClientRect();
    let best = null;
    for (let n = 1; n < slots.length; n++) {
      const rect = slots[n].getBoundingClientRect();
      if (!rect.height) continue;
      const overlap = Math.min(rect.bottom, view.bottom) - Math.max(rect.top, view.top);
      if (overlap <= 0) continue;
      const ratio = overlap / rect.height;
      if (!best || ratio > best.ratio) best = { page: n, ratio };
    }
    return best ? best.page : null;
  }

  // What tracking does with the page it sees (the re-layout reads it differently, on purpose).
  function trackVisible(seen) {
    // No scroll to observe in a spread; the left page is the position.
    if (spreadActive) return;
    // A turn this component made is already recorded (intendedPage). Until it settles,
    // its frames aren't the reader moving and would drag the indicator back. Arrival hands back.
    if (intendedPage !== null) {
      if (seen === intendedPage) intendedPage = null;
      return;
    }
    if (seen !== currentPage) setPage(seen);
  }

  // A page's top in the scroller's coordinates: from rects, since offsetTop is
  // relative to the positioned .wrap, not the scroller.
  function pageTop(canvas) {
    return canvas.getBoundingClientRect().top - container.getBoundingClientRect().top + container.scrollTop;
  }

  // A scroll offset as page plus fraction. The gap below a page is its own (fraction
  // over 1), except the pixel above the next top: a scroll can land one short.
  function positionAt(scrollTop) {
    for (let n = slots.length - 1; n >= 1; n--) {
      const canvas = slots[n];
      const top = pageTop(canvas);
      if (scrollTop >= top - 1 || n === 1) {
        const height = canvas.getBoundingClientRect().height;
        return { page: n, fraction: height ? (scrollTop - top) / height : 0 };
      }
    }
    return null;
  }

  // The inverse of positionAt, at the current layout.
  function offsetOf(position) {
    const canvas = position && slots[position.page];
    if (!canvas) return null;
    return pageTop(canvas) + position.fraction * canvas.getBoundingClientRect().height;
  }

  // Distance left to a recorded position, or null if it's no longer on the pane.
  // Clamped to what the scroller can reach, since requests often aim past an end.
  function travelDistance(position) {
    const want = offsetOf(position);
    if (want === null) return null;
    const max = Math.max(0, container.scrollHeight - container.clientHeight);
    return Math.abs(container.scrollTop - Math.min(Math.max(want, 0), max));
  }

  // Every ending of a travel goes through here.
  function endTravel() {
    scrollTravelling = false;
    travelClosest = null;
    clearTimeout(travelTimer);
  }

  // The backstop, and the only ending that doesn't need the pane to move.
  function armTravelBackstop() {
    clearTimeout(travelTimer);
    travelTimer = setTimeout(endTravel, 200);
  }

  // Record a scroll about to be made, so a re-layout puts the reader where they asked to be.
  function requestScroll(position) {
    if (!position) return;
    requestedScroll = position;
    // Travelling only if there's somewhere to go: a turn onto the page shown (ArrowLeft
    // on page one) fires no scroll event to clear the flag.
    const distance = travelDistance(position);
    if (distance !== null && distance > SCROLL_SLACK) {
      scrollTravelling = true;
      travelClosest = null;
      armTravelBackstop();
    } else {
      endTravel();
    }
    markUnsettled();
    // A request that moves nothing fires no scroll event, so stamp at rest here.
    if (!scrollTravelling) stampHook?.();
  }

  // The pair is [left, left + 1], so left tops out one short of the end.
  function showLeft(n) {
    if (pageCount < 2) return;
    const next = Math.max(1, Math.min(pageCount - 1, n));
    // a turn clamped at either end saves nothing
    if (next === left && next === currentPage) return;
    left = next;
    setPage(left);
  }

  // Shows the pair's two canvases and hides the rest with CSS.
  function applyVisibility() {
    if (!container) return;
    container.classList.toggle("spread", spreadActive);
    for (let n = 1; n < slots.length; n++) {
      slots[n].style.display = spreadActive && n !== left && n !== left + 1 ? "none" : "";
    }
  }
  $effect(() => {
    spreadActive;
    left;
    pageCount;
    applyVisibility();
    renderHook?.();
  });

  function wantSpread() {
    if (pageCount < 2 || !container) return false;
    if (spreadMode === "on") return true;
    if (spreadMode === "off") return false;
    const w = container.clientWidth;
    const h = container.clientHeight;
    // Auto is for touch devices only: a desktop window is often wide enough, and can still opt in.
    if (!window.matchMedia?.("(pointer: coarse)").matches) return false;
    return w >= SPREAD_MIN_W && h >= SPREAD_MIN_H && w >= SPREAD_MIN_RATIO * h;
  }

  // `explicit` only for the reader's toggle: clamping for display (a saved page 4
  // of 4 shows as 3-4) isn't the reader's doing, so isn't written back.
  function evalSpread(explicit = false) {
    const want = wantSpread();
    if (want === spreadActive) return;
    if (want) {
      spreadActive = true;
      if (pendingPage !== null) {
        // A turn pressed before the count was known is the newest ask: it outranks and
        // is saved over the saved page, as in the single column.
        const target = Math.max(1, Math.min(pageCount - 1, pendingPage));
        pendingPage = null;
        turnedBeforeRestore = true;
        left = target;
        currentPage = target;
        setPage(target);
      } else {
        const target = Math.max(1, Math.min(pageCount - 1, currentPage));
        left = target;
        const changed = target !== currentPage;
        currentPage = target;
        if (explicit && changed) setPage(target);
      }
      applyVisibility();
    } else {
      spreadActive = false;
      applyVisibility();
      // keep the page being read on screen in the single column
      goto(currentPage);
    }
  }

  function cycleSpread() {
    spreadMode = spreadMode === "auto" ? "on" : spreadMode === "on" ? "off" : "auto";
    writePref(SPREAD_KEY, spreadMode);
    evalSpread(true);
    relayoutHook?.();
  }

  function goto(page) {
    // pageCount is 0 until metadata parses; clamping to it would fold every early
    // turn onto page 1, so the load clamps those (see pendingPage).
    const target = pageCount ? Math.max(1, Math.min(pageCount, page)) : Math.max(1, page);
    if (spreadActive) {
      showLeft(target);
      return;
    }
    const canvas = slots[target];
    if (canvas) {
      pendingPage = null;
      // Recorded before the scroll is asked for, so everything downstream reads the
      // page asked for, not the last one seen.
      intendedPage = target;
      setPage(target);
      // The top of that page, which is what scrollIntoView below asks for.
      requestScroll({ page: target, fraction: 0 });
      canvas.scrollIntoView({ block: "start", behavior: "smooth" });
    } else {
      pendingPage = target;
    }
  }

  function turn(dir) {
    if (spreadActive) {
      showLeft(left + dir);
      return;
    }
    // Before the pages exist there's no height to step by, so this falls through to
    // goto(), which remembers the turn.
    const current = slots[currentPage];
    // Beside the staff a turn is always a page.
    if (halfPage && current && mode !== "pane") {
      // Step by the page's height (plus its share of the gap), not the viewport, so
      // repeated half-turns track bar lines instead of drifting against padding.
      const step = dir * (current.getBoundingClientRect().height + 18) * 0.5;
      // Recorded before scrolling, so a re-layout doesn't put the reader back where it started.
      requestScroll(positionAt(container.scrollTop + step));
      container.scrollBy({ top: step, behavior: "smooth" });
    } else {
      goto(currentPage + dir);
    }
  }

  // Every arrow key turns, because page-turn pedals send different ones.
  const FORWARD_KEYS = ["ArrowRight", "ArrowDown", "PageDown", " "];
  const BACK_KEYS = ["ArrowLeft", "ArrowUp", "PageUp"];

  function onKey(e) {
    if (!active || loadError) return;
    if (isTypingTarget(e.target)) return;
    // Ctrl, Alt and Meta make browser or system shortcuts (Alt+Left is Back).
    if (hasCommandModifier(e)) return;
    if (e.shiftKey) {
      // Shift+Space is the browser's "back a screen"; no other shifted key means anything here.
      if (e.key === " ") {
        e.preventDefault();
        turn(-1);
      }
      return;
    }
    if (FORWARD_KEYS.includes(e.key)) {
      e.preventDefault();
      turn(1);
    } else if (BACK_KEYS.includes(e.key)) {
      e.preventDefault();
      turn(-1);
    } else if (e.key === "Home") {
      e.preventDefault();
      goto(1);
    } else if (e.key === "End") {
      e.preventDefault();
      // before the count is known this waits as a pending turn to the end
      goto(pageCount || Infinity);
    }
  }

  // Taps and swipes are read off the scroller after the fact, so scrolling is never
  // blocked. On the stand a side tap turns only from a finger or pen, not a mouse.
  function onPaneSwipe(direction) {
    if (loadError) return;
    turn(direction === "left" ? 1 : -1);
  }

  function onPaneTap(e) {
    if (mode === "pane") return;
    const rect = container.getBoundingClientRect();
    const frac = (e.clientX - rect.left) / rect.width;
    if (frac >= 1 / 3 && frac <= 2 / 3) {
      stand?.toggleChrome();
      return;
    }
    if (loadError) return;
    if (mode === "gig" || e.pointerType !== "mouse") turn(frac < 1 / 3 ? -1 : 1);
  }

  // ------------------------------------------------------------ the chrome

  let readout = $derived(
    loadError ? "–" : `${spreadActive ? `${left}-${left + 1}` : currentPage} / ${pageCount || "…"}`,
  );
  let pageNumbers = $derived(Array.from({ length: pageCount }, (_, i) => i + 1));
  let onLastPage = $derived(
    pageCount > 0 && (spreadActive ? left + 1 >= pageCount : currentPage >= pageCount),
  );
  // The next piece of a setlist walk, offered on the last page.
  let nextUp = $derived(
    mode === "stand" && chromeShown && onLastPage && setlistWalk?.next ? setlistWalk : null,
  );

  // The page strip keeps the page being read in the middle of it.
  let strip = $state(null);
  $effect(() => {
    const at = spreadActive ? left : currentPage;
    void pageCount;
    if (!strip || mode !== "stand") return;
    const tile = strip.querySelector(`[data-tile="${at}"]`);
    if (!tile) return;
    const target = tile.offsetLeft - strip.clientWidth / 2 + tile.offsetWidth / 2;
    strip.scrollTo({ left: Math.max(0, target), behavior: "instant" });
  });

  // The stand's bottom chrome, measured (hidden too) so the last page scrolls clear
  // of it and showing it moves nothing.
  let hudHeight = $state(0);
</script>

<svelte:window onkeydown={onKey} />

<div
  class="wrap"
  class:stand={mode === "stand"}
  class:gig={mode === "gig"}
  style:--stand-bottom={mode === "stand" ? `${hudHeight}px` : null}
>
  <!-- touch-action turns double-tap zoom off on purpose (quick taps turn pages);
       focusable so the pages scroll from the keyboard. -->
  <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
  <div
    class="pages"
    class:dark={darkMode}
    class:dim={dim && mode !== "pane"}
    role="region"
    aria-label="Pages"
    tabindex="0"
    bind:this={container}
    {@attach swipe({ onSwipe: onPaneSwipe, onTap: onPaneTap })}
  ></div>
  {#if loadError}
    <div class="load-error" role="alert">
      <p>{loadError}</p>
      <button onclick={() => attempt++}>Try again</button>
    </div>
  {/if}

  {#if mode !== "pane"}
    <!-- At the edges where a hand reaches them; forward is the next action, so it carries the accent. -->
    <button
      class="edge prev"
      class:concealed={!chromeShown}
      onclick={() => turn(-1)}
      disabled={!!loadError}
      title="Previous page"
      aria-label="Previous page"
    >
      <Icon name="chevron-left" size={30} stroke={2.2} />
    </button>
    <button
      class="edge next"
      class:concealed={!chromeShown}
      onclick={() => turn(1)}
      disabled={!!loadError}
      title="Next page"
      aria-label="Next page"
    >
      <Icon name="chevron-right" size={30} stroke={2.2} />
    </button>
  {/if}

  {#if nextUp}
    <!-- The last page of a piece in a setlist: the next one, a tap away. -->
    <section class="next-up" aria-label="Next up">
      <div class="next-up-text">
        <p class="next-up-over">Next up · {nextUp.name}</p>
        <p class="next-up-title">{nextUp.next.title}</p>
        <p class="next-up-sub">
          {[nextUp.next.composer, nextUp.next.pages ? `${nextUp.next.pages} pages` : null]
            .filter(Boolean)
            .join(" · ")}
        </p>
      </div>
      <button class="next-up-open" onclick={nextUp.onNext} title={`Open ${nextUp.next.title}`}>
        Open
        <Icon name="arrow-right" size={20} />
      </button>
    </section>
  {/if}

  <!-- Its one <span> is the page readout ("3 / 12"), which the app and its tests
       read; everything else in it is a button. -->
  <div
    class="hud"
    class:panel={mode === "stand"}
    class:concealed={!chromeShown}
    bind:clientHeight={hudHeight}
  >
    {#if mode === "stand"}
      <div class="stand-row">
        <div class="readout">
          <span>{readout}</span>
          <small>{spreadActive ? "pages" : "page"}</small>
        </div>
        {#if pageCount > 1}
          <div class="strip" bind:this={strip} role="group" aria-label="Pages">
            {#each pageNumbers as n (n)}
              <button
                class="tile"
                class:current={spreadActive ? n === left || n === left + 1 : n === currentPage}
                data-tile={n}
                aria-label={`Page ${n}`}
                aria-current={(spreadActive ? n === left || n === left + 1 : n === currentPage) ? "page" : undefined}
                onclick={() => goto(n)}
              >
                {n}
              </button>
            {/each}
          </div>
        {/if}
      </div>
      <div class="tools">
        <button
          class="tool look-toggle"
          class:on={darkMode}
          onclick={() => standLook.toggle()}
          aria-pressed={darkMode}
          title="Dark stand: invert for practice in the dark"
        >
          <Icon name="moon" size={22} />
          Dark stand
        </button>
        <button
          class="tool"
          class:on={halfPage}
          disabled={spreadActive}
          onclick={() => (halfPage = !halfPage)}
          aria-pressed={halfPage}
          title="Half-page turns"
        >
          <Icon name="half-page" size={22} />
          Half page
        </button>
        <button
          class="tool"
          class:on={spreadActive}
          data-spread-mode={spreadMode}
          onclick={cycleSpread}
          title="Two-page spread"
        >
          <Icon name="book-open" size={22} />
          Spread <small>{spreadMode}</small>
        </button>
        <button class="tool" class:on={dim} onclick={toggleDim} aria-pressed={dim} title="Dim the page">
          <Icon name="sun" size={22} />
          Dim
        </button>
        <button
          class="tool"
          onclick={onToggleGig}
          title="Perform: full screen, and the screen kept on (F)"
          aria-keyshortcuts="f"
        >
          <Icon name="maximize" size={22} />
          Perform
        </button>
      </div>
    {:else}
      {#if mode === "pane"}
        <button onclick={() => turn(-1)} disabled={!!loadError} title="Previous page" aria-label="Previous page">
          <Icon name="chevron-left" size={20} />
        </button>
      {/if}
      <span>{readout}</span>
      {#if mode === "pane"}
        <button onclick={() => turn(1)} disabled={!!loadError} title="Next page" aria-label="Next page">
          <Icon name="chevron-right" size={20} />
        </button>
      {/if}
      {#if gigMode}
        <GigWalk walk={setlistWalk} />
        {#if practiceLabel}
          <button class="practice-indicator" onclick={onStopPractice} title="Stop practice timer">
            ● {practiceLabel}
          </button>
        {/if}
        {#if !spreadActive}
          <button
            class:on={halfPage}
            onclick={() => (halfPage = !halfPage)}
            aria-pressed={halfPage}
            title="Half-page turns"
            aria-label="Half-page turns"
          >
            <Icon name="half-page" size={20} />
          </button>
        {/if}
      {/if}
      <button
        class:on={darkMode}
        onclick={() => standLook.toggle()}
        aria-pressed={darkMode}
        title="Dark stand: invert for practice in the dark"
        aria-label="Dark stand"
      >
        <Icon name="moon" size={20} />
      </button>
      {#if gigMode}
        <button class:on={dim} onclick={toggleDim} aria-pressed={dim} title="Dim the page" aria-label="Dim">
          <Icon name="sun" size={20} />
        </button>
      {/if}
      <button
        class:on={spreadActive}
        data-spread-mode={spreadMode}
        onclick={cycleSpread}
        title="Two-page spread"
        aria-label={`Two-page spread: ${spreadMode}`}
      >
        <Icon name="book-open" size={20} />
        <small>{spreadMode}</small>
      </button>
      {#if gigMode}
        <button onclick={onToggleGig} title="Leave Perform (Esc)" aria-label="Leave Perform" aria-keyshortcuts="Escape">
          <Icon name="maximize" size={20} />
        </button>
      {/if}
    {/if}
  </div>
</div>

<style>
  .wrap {
    position: relative;
    flex: 1;
    min-height: 0;
    display: flex;
  }

  .pages {
    flex: 1;
    overflow-y: auto;
    /* Only this component resizes pages and it keeps the place itself; browser
       anchoring would adjust a second time, and not every browser has it. */
    overflow-anchor: none;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 18px;
    padding: 24px 16px 80px;
  }

  /* The chrome floats over the page, so pages clear the header and the bar
     whether it shows or not, and hiding it moves nothing. */
  .stand .pages {
    padding-top: calc(var(--stand-top, 0px) + 20px);
    padding-bottom: calc(var(--stand-bottom, 80px) + 24px);
  }

  .pages:global(.spread) {
    flex-direction: row;
    justify-content: center;
    align-items: center;
    overflow: hidden;
    gap: 18px;
    padding: 16px 16px 72px;
  }

  .pages :global(.pdf-page) {
    /* sized per canvas; an undrawn page has no bitmap to hold it open */
    flex: none;
    box-shadow: var(--shadow-paper);
    border-radius: 3px;
    background: var(--pdf-page);
  }

  .pages.dark :global(.pdf-page) {
    filter: invert(0.92) hue-rotate(180deg);
    box-shadow: var(--shadow-paper-dark);
  }

  .pages.dim :global(.pdf-page) {
    filter: brightness(0.72);
  }

  .pages.dark.dim :global(.pdf-page) {
    filter: invert(0.92) hue-rotate(180deg) brightness(0.72);
  }

  .load-error {
    position: absolute;
    top: calc(var(--stand-top, 0px) + 60px);
    left: 16px;
    right: 16px;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: var(--space-3);
    text-align: center;
  }

  .load-error p {
    margin: 0;
  }

  /* What a tap hides fades out of the way and takes no taps while gone. */
  .edge,
  .hud,
  .next-up {
    transition:
      opacity 0.18s ease-out,
      transform 0.18s ease-out,
      visibility 0s linear 0s;
  }

  .concealed {
    opacity: 0;
    visibility: hidden;
    transition:
      opacity 0.18s ease-in,
      transform 0.18s ease-in,
      visibility 0s linear 0.18s;
  }

  @media (prefers-reduced-motion: reduce) {
    .edge,
    .hud,
    .next-up,
    .concealed {
      transition: none;
    }
  }


  .edge {
    position: absolute;
    z-index: 3;
    top: 50%;
    display: grid;
    place-items: center;
    width: 52px;
    height: 120px;
    margin-top: -60px;
    padding: 0;
    border: 1px solid var(--line);
    background: var(--hud-bg);
    color: var(--ink);
    box-shadow: var(--shadow-popover-strong);
    backdrop-filter: blur(6px);
  }

  .edge.prev {
    left: 0;
    border-left: 0;
    border-radius: 0 var(--radius-xl) var(--radius-xl) 0;
  }

  .edge.next {
    right: 0;
    border-right: 0;
    border-radius: var(--radius-xl) 0 0 var(--radius-xl);
    background: var(--accent);
    border-color: var(--accent);
    color: var(--ink-on-accent);
  }

  .edge:hover:not(:disabled) {
    border-color: var(--accent-line);
  }

  .edge.next:hover:not(:disabled) {
    background: var(--accent-strong);
  }

  .edge:disabled {
    opacity: 0.4;
    cursor: default;
  }

  .edge.prev.concealed {
    transform: translateX(-100%);
  }

  .edge.next.concealed {
    transform: translateX(100%);
  }

  /* Gig mode's arrows step back: the taps by thirds are the main way to turn. */
  .gig .edge {
    width: 44px;
    height: 96px;
    margin-top: -48px;
    opacity: 0.75;
  }

  .gig .edge.concealed {
    opacity: 0;
  }


  .next-up {
    position: absolute;
    z-index: 3;
    left: var(--space-4);
    right: var(--space-4);
    bottom: calc(var(--stand-bottom, 0px) + var(--space-3));
    max-width: 44rem;
    margin: 0 auto;
    display: flex;
    align-items: center;
    gap: var(--space-4);
    padding: var(--space-3) var(--space-3) var(--space-3) var(--space-5);
    border: 1px solid var(--accent-line);
    border-radius: var(--radius-xl);
    background: var(--surface);
    box-shadow: var(--shadow-popover-strong);
  }

  .next-up-text {
    flex: 1;
    min-width: 0;
  }

  .next-up-text p {
    margin: 0;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .next-up-over {
    color: var(--accent-strong);
    font: var(--weight-bold) var(--text-xs) / 1.3 var(--font-ui);
    letter-spacing: var(--tracking-overline);
    text-transform: uppercase;
  }

  .next-up-text .next-up-title {
    margin-top: 4px;
    font-family: var(--font-display);
    font-size: var(--text-2xl);
    font-weight: var(--weight-semibold);
    line-height: var(--leading-tight);
  }

  .next-up-sub {
    color: var(--ink-dim);
    font-size: var(--text-sm);
  }

  .next-up-open {
    flex: none;
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
    height: var(--target-lg);
    padding: 0 var(--space-5);
    border-radius: var(--radius-lg);
    border: 1px solid var(--accent);
    background: var(--accent);
    color: var(--ink-on-accent);
    font: var(--weight-bold) var(--text-lg) / 1 var(--font-ui);
  }

  .next-up-open:hover {
    background: var(--accent-strong);
  }

  /* ---- the bar beside a staff, and in gig mode: a pill at the pane's foot */

  .hud {
    position: absolute;
    z-index: 2;
    bottom: calc(18px + env(safe-area-inset-bottom));
    left: 50%;
    transform: translateX(-50%);
    display: flex;
    align-items: center;
    gap: var(--space-1);
    max-width: calc(100% - 24px);
    background: var(--hud-bg);
    border: 1px solid var(--line);
    border-radius: var(--radius-pill);
    padding: var(--space-1) var(--space-2);
    box-shadow: var(--shadow-popover);
    backdrop-filter: blur(6px);
  }

  .hud:not(.panel).concealed {
    transform: translate(-50%, 24px);
  }

  .hud > span {
    min-width: 64px;
    padding: 0 var(--space-1);
    text-align: center;
    color: var(--ink);
    font: var(--weight-bold) var(--text-md) / 1 var(--font-ui);
    font-variant-numeric: var(--figures-readout);
    white-space: nowrap;
  }

  .hud:not(.panel) > button {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 4px;
    min-width: var(--target-sm);
    height: var(--target-sm);
    padding: 0 var(--space-2);
    border: 1px solid transparent;
    border-radius: var(--radius-pill);
    background: none;
    color: var(--ink-dim);
  }

  .hud:not(.panel) > button:hover:not(:disabled) {
    color: var(--ink);
    border-color: var(--control-line);
  }

  .hud:not(.panel) > button.on {
    background: var(--chip-on-bg);
    border-color: var(--chip-on-line);
    color: var(--chip-on-ink);
  }

  .hud small {
    font-size: 11px;
    font-weight: var(--weight-semibold);
    letter-spacing: 0.02em;
  }

  .practice-indicator {
    font-size: var(--text-sm);
    font-weight: var(--weight-bold);
    font-variant-numeric: var(--figures-readout);
    white-space: nowrap;
  }

  .hud:not(.panel) > .practice-indicator {
    color: var(--accent-strong);
  }

  /* ---- the bar on the stand: a panel across the foot, readout and strip then options */

  .hud.panel {
    left: 0;
    right: 0;
    bottom: 0;
    transform: none;
    max-width: none;
    flex-direction: column;
    align-items: stretch;
    gap: var(--space-3);
    padding: var(--space-3) var(--space-4) calc(var(--space-3) + env(safe-area-inset-bottom));
    border: 0;
    border-top: 1px solid var(--line);
    border-radius: 0;
    background: var(--bar-bg);
    box-shadow: none;
    backdrop-filter: blur(14px);
  }

  .hud.panel.concealed {
    transform: translateY(100%);
  }

  .stand-row {
    display: flex;
    align-items: center;
    gap: var(--space-4);
    min-width: 0;
  }

  .readout {
    flex: none;
    display: flex;
    flex-direction: column;
    align-items: center;
    min-width: 96px;
  }

  .readout span {
    font: var(--weight-bold) var(--readout-md) / 1 var(--font-ui);
    font-variant-numeric: var(--figures-readout);
    color: var(--ink);
    white-space: nowrap;
  }

  .readout small {
    margin-top: 4px;
    color: var(--ink-muted);
    letter-spacing: var(--tracking-overline);
    text-transform: uppercase;
  }

  .strip {
    position: relative;
    flex: 1;
    min-width: 0;
    display: flex;
    gap: 6px;
    padding: 6px 4px;
    overflow-x: auto;
    scrollbar-width: none;
  }

  .strip::-webkit-scrollbar {
    display: none;
  }

  /* Each page a little sheet with its number; the one being read is outlined. */
  .tile {
    flex: none;
    display: grid;
    place-items: end center;
    width: 32px;
    height: 44px;
    padding: 0 0 4px;
    border: 1px solid var(--line);
    border-radius: var(--radius-xs);
    background: var(--surface-strong);
    color: var(--ink-dim);
    font: var(--weight-semibold) var(--text-xs) / 1 var(--font-ui);
    font-variant-numeric: var(--figures-readout);
  }

  .tile:hover {
    color: var(--ink);
    border-color: var(--control-line);
  }

  .tile.current {
    background: var(--paper);
    border-color: var(--paper);
    color: var(--paper-ink-soft);
    outline: 2px solid var(--accent);
    outline-offset: 2px;
  }

  .tools {
    display: grid;
    grid-template-columns: repeat(5, minmax(0, 1fr));
    gap: var(--space-2);
  }

  .tool {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: var(--space-2);
    min-width: 0;
    height: 52px;
    padding: 0 var(--space-2);
    border: 1px solid var(--control-line);
    border-radius: var(--radius-md);
    background: transparent;
    color: var(--ink-dim);
    font: var(--weight-semibold) var(--text-sm) / 1.1 var(--font-ui);
    white-space: nowrap;
  }

  .tool small {
    color: var(--ink-muted);
  }

  .tool:hover:not(:disabled) {
    color: var(--ink);
    border-color: var(--accent-line);
  }

  .tool:disabled {
    opacity: 0.45;
    cursor: default;
  }

  .tool.on {
    background: var(--chip-on-bg);
    border-color: var(--chip-on-line);
    color: var(--chip-on-ink);
  }

  .tool.on small {
    color: inherit;
  }

  .edge:focus-visible,
  .hud button:focus-visible,
  .next-up-open:focus-visible {
    outline: 2px solid var(--focus-ring);
    outline-offset: 2px;
  }

  @media (min-width: 1100px) {
    .hud.panel {
      flex-direction: row;
      align-items: center;
      gap: var(--space-5);
    }

    .stand-row {
      flex: 1;
    }

    .tools {
      flex: none;
      grid-template-columns: repeat(5, auto);
    }

    .tool {
      padding: 0 var(--space-4);
    }
  }

  /* A phone: the options stack their icon over their name, five across. */
  @media (max-width: 599px) {
    .tool {
      flex-direction: column;
      gap: 3px;
      height: 56px;
      font-size: 11.5px;
    }

    .tool small {
      display: none;
    }

    .readout {
      min-width: 72px;
    }

    .readout span {
      font-size: var(--readout-sm);
    }

    .edge {
      width: 40px;
      height: 96px;
      margin-top: -48px;
    }

    .next-up {
      padding-left: var(--space-4);
    }

    .next-up-title {
      font-size: var(--text-xl);
    }

    .next-up-open {
      height: var(--target-md);
      padding: 0 var(--space-4);
    }
  }
</style>
