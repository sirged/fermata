// Single-key shortcuts for the staff/practice view: "/#/demo" for the score
// shortcuts, a stubbed "/#/score/1" for the focus guard (demo has no text field).
import { expect, test } from "@playwright/test";
import { stubMetronomeScore, stubMetronomeScoreRepeat } from "./fixtures/metronome-score.js";
import { CLEAN_CONFIDENCE, MIN_PDF, SCORE, stubScoreApi, transcriptionResponse } from "./fixtures/transcription-warnings.js";
// MIN_PDF has one page, which can't show a page turning.
import { buildMultiPagePdf } from "./support/files.js";
import { settleStamp as pdfSettleStamp } from "./support/pdf.js";
import { playButton, scoreHost as host } from "./support/score.js";
import { folioTab, openDetails, openTab } from "./support/folio.js";

// One 4/4 bar: voice 1 two halves, voice 2 four quarters, so two of voice 2's
// onsets fall inside voice 1's notes.
const MULTI_VOICE_MUSICXML = `<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="4.0">
  <part-list>
    <score-part id="P1"><part-name>Piano</part-name></score-part>
  </part-list>
  <part id="P1">
    <measure number="1">
      <attributes>
        <divisions>480</divisions>
        <time><beats>4</beats><beat-type>4</beat-type></time>
        <clef><sign>G</sign><line>2</line></clef>
      </attributes>
      <note><pitch><step>C</step><octave>4</octave></pitch><duration>960</duration><voice>1</voice><type>half</type></note>
      <note><pitch><step>C</step><octave>4</octave></pitch><duration>960</duration><voice>1</voice><type>half</type></note>
      <backup><duration>1920</duration></backup>
      <note><pitch><step>E</step><octave>4</octave></pitch><duration>480</duration><voice>2</voice><type>quarter</type></note>
      <note><pitch><step>F</step><octave>4</octave></pitch><duration>480</duration><voice>2</voice><type>quarter</type></note>
      <note><pitch><step>G</step><octave>4</octave></pitch><duration>480</duration><voice>2</voice><type>quarter</type></note>
      <note><pitch><step>A</step><octave>4</octave></pitch><duration>480</duration><voice>2</voice><type>quarter</type></note>
    </measure>
  </part>
</score-partwise>
`;

function multiVoiceScoreMeta() {
  // A non-PDF file_type opens straight on the staff view.
  return {
    id: 1,
    title: "multi-voice fixture",
    composer: "",
    source: "",
    file_type: "musicxml",
    has_transcription: false,
    favorite: false,
    content_kind: "notation",
    tags: [],
  };
}

const stopButton = (page) => page.locator(".player button[aria-keyshortcuts='Backspace']");
// The transport's own Loop: the loop card it brings up has a "Loop this bar".
const loopButton = (page) => page.locator('.player button:has-text("Loop")');
// The score's click toggle, "Click" in the transport.
const metronomeButton = (page) => page.locator('button:has-text("Click")');
const countInButton = (page) => page.locator('button:has-text("Count-in")');
const speedSelect = (page) => page.locator('select[aria-label="Playback speed"]');
const themeSelect = (page) => page.locator(".theme-picker");
const profileButtons = (page) => page.locator(".seg button");

/** The PDF pane's live scroll position and rendered page geometry. */
const pdfGeometry = (page) =>
  page.evaluate(() => {
    const scroller = document.querySelector(".pages");
    const first = document.querySelector('.pdf-page[data-page="1"]');
    const rect = scroller.getBoundingClientRect();
    const topOf = (el) => el.getBoundingClientRect().top - rect.top + scroller.scrollTop;
    return {
      scrollTop: scroller.scrollTop,
      pageHeight: first.getBoundingClientRect().height,
      pageOneTop: topOf(first),
      pageTwoTop: topOf(document.querySelector('.pdf-page[data-page="2"]')),
    };
  });

/** The page most on screen (by rects) and the indicator's text, read in one
 * evaluate so they can't be sampled either side of a change. */
const pdfIndicatorState = (page) =>
  page.evaluate(() => {
    const scroller = document.querySelector(".pages");
    const view = scroller.getBoundingClientRect();
    const ratios = [...document.querySelectorAll(".pdf-page")].map((canvas) => {
      const rect = canvas.getBoundingClientRect();
      const overlap = Math.min(rect.bottom, view.bottom) - Math.max(rect.top, view.top);
      return { page: Number(canvas.dataset.page), ratio: rect.height ? Math.max(0, overlap) / rect.height : 0 };
    });
    const best = ratios.reduce((a, b) => (b.ratio > a.ratio ? b : a));
    return {
      hud: document.querySelector(".hud span").textContent.trim(),
      shown: best.page,
      ratios: ratios.map((r) => `${r.page}:${r.ratio.toFixed(2)}`).join(" "),
    };
  });

/** Polls for the indicator to agree with the page shown: the correction lands
 * a couple of frames after a re-layout's scroll restore. */
async function pdfIndicatorAgrees(page, pageCount) {
  await expect
    .poll(async () => {
      const at = await pdfIndicatorState(page);
      return at.hud === `${at.shown} / ${pageCount}`
        ? "agrees"
        : `HUD reads "${at.hud}" over a pane showing page ${at.shown} (ratios ${at.ratios})`;
    })
    .toBe("agrees");
}

/** Waits for every page to be laid out at the pane's width (re-laid 200ms after
 * a resize stops; a half turn uses the page height). Mirrors computeWidth. */
async function pdfPagesRenderedAtSettledWidth(page, timeout) {
  await expect
    .poll(() =>
      page.evaluate(() => {
        const scroller = document.querySelector(".pages");
        const pages = [...document.querySelectorAll(".pdf-page")];
        if (!scroller || !pages.length) return "no pages yet";
        const want = Math.min(scroller.clientWidth - 32, 1100);
        const widths = [...new Set(pages.map((p) => Math.round(p.getBoundingClientRect().width)))];
        return widths.length === 1 && widths[0] === want ? "settled" : `rendered ${widths} of ${want}`;
      }, timeout ? { timeout } : undefined),
    )
    .toBe("settled");
}

/** Waits for the pane's scroll to rest at `target`, within a pixel (a smooth
 * scroll lands on device pixels, the targets are CSS pixels). */
async function pdfScrollSettlesAt(page, target, what) {
  await expect
    .poll(async () => {
      const at = (await pdfGeometry(page)).scrollTop;
      return Math.abs(at - target) <= 1 ? what : `at ${Math.round(at)}, not ${what} (${Math.round(target)})`;
    })
    .toBe(what);
}

/** The pane's count of settled re-layout restores, or null if none. */
async function pdfRenderSettleStamp(page) {
  return page.evaluate(() => document.querySelector(".pages")?.dataset.renderSettleSeq ?? null);
}

/** Waits for a re-layout's restore past `stamp` and the pane at rest. A test
 * entering gig mode must wait out that restore before taking the stamp. */
async function pdfRestoreSettlesPast(page, stamp, timeout) {
  const was = stamp === null ? "none yet" : stamp;
  await expect
    .poll(
      async () => {
        const now = await pdfRenderSettleStamp(page);
        if (now === null) return `data-render-settle-seq absent, no re-layout has restored (was ${was})`;
        return Number(now) > Number(stamp ?? 0)
          ? "restored"
          : `data-render-settle-seq still ${now} (was ${was})`;
      },
      timeout ? { timeout } : undefined,
    )
    .toBe("restored");
}

/** Waits for the pane at rest with no re-layout pending, past `stamp`: for a
 * press that may land either side of a restore. */
async function pdfSettlesPast(page, stamp, timeout) {
  const was = stamp === null ? "absent" : stamp;
  await expect
    .poll(
      async () => {
        const now = await pdfSettleStamp(page);
        if (now === null) return `data-settle-seq absent, the pane is still moving (was ${was})`;
        return Number(now) > Number(stamp ?? -1) ? "settled" : `data-settle-seq still ${now} (was ${was})`;
      },
      timeout ? { timeout } : undefined,
    )
    .toBe("settled");
}

/** Holds a scroll through a re-layout: a `waypoints` entry per frame, then a
 * pixel of jitter until page one resizes. Assigned, as a wheel event is a takeover. */
async function startHeldScroll(page, waypoints) {
  await page.evaluate((path) => {
    const scroller = document.querySelector(".pages");
    const firstPage = () => document.querySelector('.pdf-page[data-page="1"]');
    const startWidth = firstPage().getBoundingClientRect().width;
    const state = { holding: false, released: false, lastWrote: null, firstWriteAt: null };
    window.__heldScroll = state;
    const hold = path[path.length - 1];
    let i = 0;
    let flip = false;
    const tick = () => {
      if (firstPage().getBoundingClientRect().width !== startWidth) {
        state.released = true;
        return;
      }
      let want;
      if (i < path.length) {
        want = path[i++];
        if (i === path.length) state.holding = true;
      } else {
        flip = !flip;
        want = flip ? hold + 1 : hold;
      }
      scroller.scrollTop = want;
      state.lastWrote = want;
      if (state.firstWriteAt === null) state.firstWriteAt = performance.now();
      requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  }, waypoints);
}

/** Stamps the page clock on the next keydown (capture phase, installed before the press). */
async function markNextKeyPress(page) {
  await page.evaluate(() => {
    window.__keyAt = null;
    window.addEventListener("keydown", () => (window.__keyAt = performance.now()), {
      once: true,
      capture: true,
    });
  });
}

/** Ms from the keypress to the held scroll's first write; asserted, since a
 * hold after the viewer's 200ms backstop never reaches the rule under test. */
async function heldScrollDelay(page) {
  return page.evaluate(() => window.__heldScroll.firstWriteAt - window.__keyAt);
}

/** Waits for a held scroll to have reached its last waypoint. */
async function heldScrollSteady(page) {
  await expect.poll(() => page.evaluate(() => window.__heldScroll?.holding ?? false)).toBe(true);
}

/** Waits for a held scroll to have let go (the re-layout releases it). */
async function heldScrollReleased(page) {
  await expect.poll(() => page.evaluate(() => window.__heldScroll?.released ?? false)).toBe(true);
}

/** FERMATA_GIG_TRACE attaches a timeline of the PDF pane to the run, for
 * timing failures seen only on CI. */
const GIG_TRACE = !!process.env.FERMATA_GIG_TRACE;

/** Installs the recorder: rAF frame gaps, scroll events and settle-attribute writes. */
async function installGigTrace(page) {
  await page.evaluate(() => {
    const scroller = document.querySelector(".pages");
    const log = [];
    const snap = (kind, label) => {
      const first = document.querySelector('.pdf-page[data-page="1"]');
      const rect = scroller.getBoundingClientRect();
      const topOf = (el) => el.getBoundingClientRect().top - rect.top + scroller.scrollTop;
      const entry = {
        kind,
        t: Math.round(performance.now() * 10) / 10,
        scrollTop: Math.round(scroller.scrollTop * 100) / 100,
        pageOneTop: Math.round(topOf(first) * 100) / 100,
        pageHeight: Math.round(first.getBoundingClientRect().height * 100) / 100,
        widths: [...document.querySelectorAll(".pdf-page")]
          .map((c) => Math.round(c.getBoundingClientRect().width))
          .join("/"),
        heights: [...document.querySelectorAll(".pdf-page")]
          .map((c) => Math.round(c.getBoundingClientRect().height))
          .join("/"),
        settle: scroller.dataset.settleSeq ?? null,
        render: scroller.dataset.renderSettleSeq ?? null,
        vis: document.visibilityState,
      };
      if (label) entry.label = label;
      log.push(entry);
      return entry;
    };
    let running = true;
    const onScroll = () => snap("scroll");
    const observer = new MutationObserver(() => snap("attr"));
    const tick = () => {
      if (!running) return;
      snap("frame");
      requestAnimationFrame(tick);
    };
    scroller.addEventListener("scroll", onScroll, { passive: true });
    observer.observe(scroller, { attributes: true, attributeFilter: ["data-settle-seq", "data-render-settle-seq"] });
    requestAnimationFrame(tick);
    window.__gigTrace = {
      log,
      mark: (label) => snap("mark", label),
      stop: () => {
        running = false;
        scroller.removeEventListener("scroll", onScroll);
        observer.disconnect();
        return log;
      },
    };
    snap("mark", "install");
  });
}

/** Timestamps a moment on the page's clock, comparable with the samples. */
async function gigMark(page, label) {
  if (!GIG_TRACE) return null;
  return page.evaluate((l) => window.__gigTrace?.mark(l) ?? null, label);
}

/** Stops the recorder and attaches the trace and a digest to the report. */
async function attachGigTrace(page, testInfo, extra) {
  const log = await page.evaluate(() => window.__gigTrace?.stop() ?? []);
  const marks = log.filter((e) => e.kind === "mark");
  const attrs = log.filter((e) => e.kind === "attr");
  const scrolls = log.filter((e) => e.kind === "scroll");
  const frames = log.filter((e) => e.kind === "frame");
  const gap = (rows) => {
    let worst = 0;
    let at = null;
    for (let i = 1; i < rows.length; i++) {
      if (rows[i].t - rows[i - 1].t > worst) {
        worst = rows[i].t - rows[i - 1].t;
        at = rows[i - 1].t;
      }
    }
    return { worst: Math.round(worst * 10) / 10, after: at };
  };
  const digest = {
    ...extra,
    samples: log.length,
    marks: marks.map((m) => `${m.t} ${m.label} scrollTop=${m.scrollTop} h=${m.pageHeight} settle=${m.settle} render=${m.render} vis=${m.vis}`),
    attributeWrites: attrs.map((a) => `${a.t} settle=${a.settle} render=${a.render} scrollTop=${a.scrollTop}`),
    scrollEvents: scrolls.length,
    worstScrollGapMs: gap(scrolls),
    frames: frames.length,
    worstFrameGapMs: gap(frames),
  };
  await testInfo.attach("gig-trace-digest.json", {
    body: JSON.stringify(digest, null, 2),
    contentType: "application/json",
  });
  await testInfo.attach("gig-trace.json", {
    body: JSON.stringify(log),
    contentType: "application/json",
  });
}

async function openDemo(page) {
  await page.goto("/#/demo");
  // Three profile buttons means the sample has rendered, not just navigated.
  await expect(profileButtons(page)).toHaveCount(3, { timeout: 15_000 });
  await expect(playButton(page)).toBeEnabled({ timeout: 15_000 });
}

async function cursorTick(page) {
  return Number(await host(page).getAttribute("data-cursor-tick"));
}

async function cursorBar(page) {
  return Number(await host(page).getAttribute("data-cursor-bar"));
}

async function loopStartTick(page) {
  const v = await host(page).getAttribute("data-loop-start-tick");
  return v == null ? null : Number(v);
}

async function loopEndTick(page) {
  const v = await host(page).getAttribute("data-loop-end-tick");
  return v == null ? null : Number(v);
}

test("Space toggles play/pause when the staff view has focus", async ({ page }) => {
  await openDemo(page);
  await expect(playButton(page)).toHaveText(/Play/);
  await page.keyboard.press(" ");
  await expect(playButton(page)).toHaveText(/Pause/);
  await page.keyboard.press(" ");
  await expect(playButton(page)).toHaveText(/Play/);
});

test("Backspace stops playback and returns the cursor to the start", async ({ page }) => {
  await openDemo(page);
  // Move the cursor off 0 first, or Backspace has nothing to prove.
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("ArrowDown");
  await expect.poll(() => cursorBar(page)).toBeGreaterThan(0);
  await page.keyboard.press(" ");
  await expect(playButton(page)).toHaveText(/Pause/);
  await page.keyboard.press("Backspace");
  await expect(playButton(page)).toHaveText(/Play/);
  await expect(host(page)).toHaveAttribute("data-cursor-tick", "0");
});

test("L toggles the loop, S cycles speed, N toggles the metronome, C toggles count-in", async ({
  page,
}) => {
  await openDemo(page);

  await expect(loopButton(page)).not.toHaveClass(/on/);
  await page.keyboard.press("l");
  await expect(loopButton(page)).toHaveClass(/on/);
  await page.keyboard.press("l");
  await expect(loopButton(page)).not.toHaveClass(/on/);

  // Speeds are [0.5, 0.75, 1, 1.25], starting at 1, and wrap.
  await expect(speedSelect(page)).toHaveValue("1");
  await page.keyboard.press("s");
  await expect(speedSelect(page)).toHaveValue("1.25");
  await page.keyboard.press("s");
  await expect(speedSelect(page)).toHaveValue("0.5");

  await expect(metronomeButton(page)).not.toHaveClass(/on/);
  await page.keyboard.press("n");
  await expect(metronomeButton(page)).toHaveClass(/on/);
  await page.keyboard.press("n");
  await expect(metronomeButton(page)).not.toHaveClass(/on/);

  await expect(countInButton(page)).not.toHaveClass(/on/);
  await page.keyboard.press("c");
  await expect(countInButton(page)).toHaveClass(/on/);
  await page.keyboard.press("c");
  await expect(countInButton(page)).not.toHaveClass(/on/);
});

test("T cycles the staff theme", async ({ page }) => {
  await openDemo(page);
  // staff_theme is a server setting an earlier test may have changed, so
  // start from whatever it is; three presses come back round to it.
  const themes = ["parchment", "noir", "print"];
  const start = await host(page).getAttribute("data-score-theme");
  let at = themes.indexOf(start);
  expect(at).toBeGreaterThanOrEqual(0);
  for (let i = 0; i < 3; i++) {
    await page.keyboard.press("t");
    at = (at + 1) % themes.length;
    await expect(host(page)).toHaveAttribute("data-score-theme", themes[at]);
    await expect(themeSelect(page)).toHaveValue(themes[at]);
  }
  expect(themes[at]).toBe(start);
});

test("1/2/3 switch the notation/tab/both profile", async ({ page }) => {
  await openDemo(page);
  // scoretab ("Both") is the initial profile.
  await expect(host(page)).toHaveAttribute("data-score-profile", "scoretab");
  await page.keyboard.press("1");
  await expect(host(page)).toHaveAttribute("data-score-profile", "score");
  await expect(profileButtons(page).nth(0)).toHaveClass(/on/);
  await page.keyboard.press("2");
  await expect(host(page)).toHaveAttribute("data-score-profile", "tab");
  await expect(profileButtons(page).nth(1)).toHaveClass(/on/);
  await page.keyboard.press("3");
  await expect(host(page)).toHaveAttribute("data-score-profile", "scoretab");
  await expect(profileButtons(page).nth(2)).toHaveClass(/on/);
});

test("the arrow keys move the cursor a beat and a bar, without starting playback", async ({
  page,
}) => {
  await openDemo(page);
  await expect(host(page)).toHaveAttribute("data-cursor-bar", "0");
  // The starting tick sometimes reads 1, a rounding artifact of the player
  // becoming ready, so it is checked loosely.
  expect(await cursorTick(page)).toBeLessThanOrEqual(1);

  await page.keyboard.press("ArrowRight");
  await expect.poll(() => cursorTick(page)).toBeGreaterThan(0);
  const afterOneBeat = await cursorTick(page);
  await page.keyboard.press("ArrowRight");
  await expect.poll(() => cursorTick(page)).toBeGreaterThan(afterOneBeat);
  await page.keyboard.press("ArrowLeft");
  await expect(host(page)).toHaveAttribute("data-cursor-tick", String(afterOneBeat));

  await expect(playButton(page)).toHaveText(/Play/);

  await page.keyboard.press("ArrowDown");
  await expect(host(page)).toHaveAttribute("data-cursor-bar", "1");
  await page.keyboard.press("ArrowDown");
  await expect(host(page)).toHaveAttribute("data-cursor-bar", "2");
  await page.keyboard.press("ArrowUp");
  await expect(host(page)).toHaveAttribute("data-cursor-bar", "1");
  await expect(playButton(page)).toHaveText(/Play/);
});

test("many rapid ArrowRights never stall or step backwards (F5)", async ({ page }) => {
  // 48 beats, so 40 presses can't run out like the demo's ~34 would. The
  // reads are bare on purpose: a poll would wait out the race this checks for.
  await stubMetronomeScore(page);
  await page.goto("/#/score/1");
  await expect(playButton(page)).toBeEnabled({ timeout: 15_000 });
  let previous = await cursorTick(page);
  for (let i = 0; i < 40; i++) {
    await page.keyboard.press("ArrowRight");
    const tick = await cursorTick(page);
    expect(tick, `press ${i + 1}: stalled at the same tick as the previous press`).toBeGreaterThan(previous);
    previous = tick;
  }
});

test("Shift+arrows nudge the loop boundary", async ({ page }) => {
  await openDemo(page);
  await expect(host(page)).not.toHaveAttribute("data-loop-start-tick");
  await expect(host(page)).not.toHaveAttribute("data-loop-end-tick");

  await page.keyboard.press("Shift+ArrowRight");
  await expect.poll(() => loopEndTick(page)).not.toBeNull();
  const start = await loopStartTick(page);
  const firstEnd = await loopEndTick(page);
  expect(Number.isFinite(start)).toBe(true);
  expect(firstEnd).toBeGreaterThan(start);

  await page.keyboard.press("Shift+ArrowRight");
  await expect.poll(() => loopEndTick(page)).toBeGreaterThan(firstEnd);
  await expect(host(page)).toHaveAttribute("data-loop-start-tick", String(start));

  await page.keyboard.press("Shift+ArrowLeft");
  await expect(host(page)).toHaveAttribute("data-loop-end-tick", String(firstEnd));
});

test("nudging the loop boundary many times does not drift the cursor (N1)", async ({ page }) => {
  // api.tickPosition reads back a tick off what was written, so a restored
  // read-back drifts per nudge. Paced, as faster presses hit an alphaTab timing.
  await openDemo(page);
  await page.keyboard.press("ArrowRight");
  await page.keyboard.press("ArrowRight");
  await expect.poll(() => cursorTick(page)).toBeGreaterThan(0);
  const anchor = await cursorTick(page);
  for (let i = 0; i < 10; i++) {
    await page.keyboard.press("Shift+ArrowRight");
    await page.waitForTimeout(50);
    await expect(host(page), `nudge ${i + 1} drifted the cursor`).toHaveAttribute(
      "data-cursor-tick",
      String(anchor),
    );
  }
});

test("a repeated section: forward arrow-key stepping stays monotonic across it (F1)", async ({ page }) => {
  // Notated beat starts and repeat-expanded playback ticks are different
  // spaces (render/transport.js).
  await stubMetronomeScoreRepeat(page);
  await page.goto("/#/score/4");
  await expect(playButton(page)).toBeEnabled({ timeout: 15_000 });
  // 22 beats with the repeat; 24 presses checks the clamp. A short poll per
  // press, since a read can land before the keydown handler runs.
  let previous = -1;
  for (let i = 0; i < 24; i++) {
    await page.keyboard.press("ArrowRight");
    const floor = previous;
    await expect
      .poll(() => cursorTick(page), { timeout: 500, message: `press ${i + 1}: stepped backwards or stalled` })
      .toBeGreaterThanOrEqual(floor);
    previous = await cursorTick(page);
  }
});

test("a repeated section: double-clicking a beat AFTER the repeat lands on its real playback tick (F1)", async ({
  page,
}) => {
  // On notated ticks the 6/8 bar would seek to 10080, inside the repeat's
  // second pass; it plays at 15360.
  await stubMetronomeScoreRepeat(page);
  await page.goto("/#/score/4");
  await expect(playButton(page)).toBeEnabled({ timeout: 15_000 });
  // "b8": alphaTab's per-beat class (undocumented); the third bar's first beat.
  const target = await page.locator(".at-host .b8").first().boundingBox();
  expect(target).not.toBeNull();
  await page.mouse.dblclick(target.x + target.width / 2, target.y + target.height / 2);
  await expect(playButton(page)).toHaveText(/Pause/, { timeout: 10_000 });
  await expect(host(page)).toHaveAttribute("data-cursor-tick", "15360");
});

test("cursor stepping visits a second voice's interior onsets, not just the first voice's (F6)", async ({ page }) => {
  await page.route("**/api/scores/1", (route) =>
    route.fulfill({ json: multiVoiceScoreMeta() }),
  );
  await page.route("**/api/scores/1/file", (route) =>
    route.fulfill({ body: MULTI_VOICE_MUSICXML, contentType: "application/vnd.recordare.musicxml+xml" }),
  );
  await page.route("**/api/scores/1/practice", (route) =>
    route.fulfill({ json: { total_seconds: 0, sessions: [] } }),
  );
  await page.goto("/#/score/1");
  await expect(playButton(page)).toBeEnabled({ timeout: 15_000 });
  // The starting tick may read 1 (see above); the steps are exact. 960 and
  // 2880 exist only in voice 2.
  const start = await cursorTick(page);
  expect(start).toBeLessThanOrEqual(1);
  // A short poll per press, as in the F1 test above.
  const expected = [960, 1920, 2880];
  const ticks = [];
  for (let i = 0; i < 3; i++) {
    await page.keyboard.press("ArrowRight");
    await expect
      .poll(() => cursorTick(page), { timeout: 500, message: `press ${i + 1}` })
      .toBe(expected[i]);
    ticks.push(await cursorTick(page));
  }
  expect(ticks).toEqual(expected);
});

test("double-clicking a beat seeks to it and plays from there", async ({ page }) => {
  await openDemo(page);
  // alphaTab's per-beat "bN" class: the animated cursor glides and doesn't
  // hit-test as any one beat.
  const beatTarget = page.locator(".at-host .b10").first();
  await expect(beatTarget).toBeVisible();
  const target = await beatTarget.boundingBox();
  expect(target).not.toBeNull();

  // The starting tick may read 1 (see above).
  const start = await cursorTick(page);
  expect(start).toBeLessThanOrEqual(1);
  await expect(playButton(page)).toHaveText(/Play/);

  const x = target.x + target.width / 2;
  const y = target.y + target.height / 2;
  await page.mouse.dblclick(x, y);

  await expect(playButton(page)).toHaveText(/Pause/, { timeout: 10_000 });
  await expect.poll(() => cursorTick(page)).toBeGreaterThan(start);
});

test("each wired control names its key in its title and aria-keyshortcuts, not its text", async ({
  page,
}) => {
  await openDemo(page);
  const controls = [
    [playButton(page), "Space"],
    [stopButton(page), "Backspace"],
    [loopButton(page), "L"],
    [metronomeButton(page), "N"],
    [countInButton(page), "C"],
    [speedSelect(page), "S"],
    [themeSelect(page), "T"],
    [profileButtons(page).nth(0), "1"],
    [profileButtons(page).nth(1), "2"],
    [profileButtons(page).nth(2), "3"],
  ];
  for (const [locator, key] of controls) {
    const el = locator.first();
    await expect(el).toHaveAttribute("aria-keyshortcuts", key);
    // One pair of brackets, the way the rest of the app writes "(F)".
    await expect(el).toHaveAttribute("title", new RegExp(`(^|[^(])\\(${key}\\)`));
    expect(await el.getAttribute("title")).not.toContain("((");
    expect((await el.getAttribute("aria-label")) ?? "").not.toContain("(");
  }
  await expect(playButton(page).first()).toHaveText("Play");
  await expect(loopButton(page).first()).toHaveText("Loop");
  await expect(countInButton(page).first()).toHaveText("Count-in");
  await expect(metronomeButton(page).first()).toHaveText("Click");
});

// ------------------------------------------------------- the focus guard

test.describe("the focus guard", () => {
  test.beforeEach(async ({ page }) => {
    await stubMetronomeScore(page);
    await page.goto("/#/score/1");
    await expect(playButton(page)).toBeEnabled({ timeout: 15_000 });
  });

  async function openTagEditor(page) {
    await openDetails(page);
    await page.getByRole("button", { name: "+ tags" }).click();
    await expect(page.locator(".tags-input")).toBeVisible();
  }

  test("typing L into a focused text field does not toggle the loop", async ({ page }) => {
    await openTagEditor(page);
    await expect(loopButton(page)).not.toHaveClass(/on/);
    const input = page.locator(".tags-input");
    await input.click();
    await page.keyboard.type("lop");
    // The keystrokes must reach the field, not just miss the loop.
    await expect(input).toHaveValue("lop");
    await expect(loopButton(page)).not.toHaveClass(/on/);
  });

  test("Esc closes the open tag editor, even typed from inside it, and discards the draft", async ({ page }) => {
    await openTagEditor(page);
    const input = page.locator(".tags-input");
    await input.click();
    await page.keyboard.type("draft");
    await page.keyboard.press("Escape");
    await expect(page.locator(".tags-input")).toHaveCount(0);
    // Reopening starts from the score's (empty) tags, not the draft.
    await openTagEditor(page);
    await expect(page.locator(".tags-input")).toHaveValue("");
  });

  test("Space and L still work once focus has left the text field", async ({ page }) => {
    await openTagEditor(page);
    await page.keyboard.press("Escape");
    await expect(page.locator(".tags-input")).toHaveCount(0);
    await expect(playButton(page)).toHaveText(/Play/);
    await page.keyboard.press(" ");
    await expect(playButton(page)).toHaveText(/Pause/);
    await page.keyboard.press(" ");
    await page.keyboard.press("l");
    await expect(loopButton(page)).toHaveClass(/on/);
    // Left as found for the next test.
    await page.keyboard.press("l");
  });

  test("Space on a focused button activates the button, not play/pause (F3)", async ({ page }) => {
    // Clicking Loop leaves it focused, so Space should toggle it back off.
    await loopButton(page).click();
    await expect(loopButton(page)).toHaveClass(/on/);
    await page.keyboard.press(" ");
    await expect(loopButton(page)).not.toHaveClass(/on/);
    await expect(playButton(page)).toHaveText(/Play/);
  });
});

// ------------------------------ single-pane desktop layouts: ScoreCompare

// ScoreCompare keeps both panes mounted and hides one with CSS, so each
// pane's keys must follow its `active` prop.
test.describe("keyboard shortcuts stay scoped to the visible pane in ScoreCompare", () => {
  test.beforeEach(async ({ page }) => {
    await stubScoreApi(page, transcriptionResponse({ warnings: [], confidence: CLEAN_CONFIDENCE }));
    await page.goto("/#/score/1");
    await expect(playButton(page)).toBeEnabled({ timeout: 15_000 });
  });

  test("Space does nothing to the staff pane while only the PDF pane is shown", async ({ page }) => {
    await openTab(page, "read");
    await page.keyboard.press(" ");
    // A moment for a wrongly active handler to act; the hidden Play button
    // must still read Play.
    await page.waitForTimeout(300);
    await expect(playButton(page)).toHaveText(/Play/);
  });

  test("Space toggles playback once the staff pane is the one shown", async ({ page }) => {
    await openTab(page, "play");
    // A focused tab would take Space itself (F3).
    await page.evaluate(() => document.activeElement?.blur());
    await page.keyboard.press(" ");
    await expect(playButton(page)).toHaveText(/Pause/);
    await page.keyboard.press(" "); // left as found
  });
});

// ------------------------------------------------------ side-by-side layout

// "side" is the default layout once a score has a transcription; nothing
// else covers its keys.
test.describe("side-by-side layout: PDF page-turning keeps its keys", () => {
  test.beforeEach(async ({ page }) => {
    await stubScoreApi(page, transcriptionResponse({ warnings: [], confidence: CLEAN_CONFIDENCE }));
    // The latest matching route wins, so this replaces stubScoreApi's one-page PDF.
    await page.route("**/api/scores/1/file", (route) =>
      route.fulfill({ body: buildMultiPagePdf(2), contentType: "application/pdf" }),
    );
    await page.goto("/#/score/1");
    await expect(playButton(page)).toBeEnabled({ timeout: 15_000 });
    // Asserted so a change of default layout fails here, not silently.
    await expect(folioTab(page, "proof")).toHaveClass(/\bon\b/);
  });

  test("ArrowRight turns the PDF page", async ({ page }) => {
    // Wait for the canvases, not the HUD: the HUD reads "1 / 2" before any
    // page exists to scroll to. The early-press case is the describe below.
    await expect(page.locator(".pdf-page")).toHaveCount(2);
    await expect(page.locator(".hud span")).toHaveText("1 / 2");
    await page.keyboard.press("ArrowRight");
    await expect(page.locator(".hud span")).toHaveText("2 / 2");
  });

  test("Space does not also toggle the staff pane's playback", async ({ page }) => {
    await page.keyboard.press(" ");
    await page.waitForTimeout(300);
    await expect(playButton(page)).toHaveText(/Play/);
  });
});

// A pedal tap on a score still loading must land. The PDF body is held until
// after the press, so the press is certain to land before any page exists.
test.describe("a page turn pressed before the PDF has rendered", () => {
  test("is honoured once the pages arrive, not dropped", async ({ page }) => {
    await stubScoreApi(page, transcriptionResponse({ warnings: [], confidence: CLEAN_CONFIDENCE }));
    let release;
    const held = new Promise((resolve) => (release = resolve));
    await page.route("**/api/scores/1/file", async (route) => {
      await held;
      await route.fulfill({ body: buildMultiPagePdf(2), contentType: "application/pdf" });
    });
    await page.goto("/#/score/1");
    await expect(playButton(page)).toBeEnabled({ timeout: 15_000 });
    await expect(folioTab(page, "proof")).toHaveClass(/\bon\b/);
    await expect(page.locator(".hud span")).toHaveText("1 / …");
    await expect(page.locator(".pdf-page")).toHaveCount(0);

    await page.keyboard.press("ArrowRight");
    release();

    await expect(page.locator(".pdf-page")).toHaveCount(2);
    await expect(page.locator(".hud span")).toHaveText("2 / 2");
  });

  // The early turn resolves to page one, already named by the indicator, so
  // only the save records that the reader moved.
  test("a turn honoured before the pages existed is saved, even when it names the page already shown", async ({
    page,
  }) => {
    await stubScoreApi(page, transcriptionResponse({ warnings: [], confidence: CLEAN_CONFIDENCE }));
    // Replaces stubScoreApi's score route: a stored page of 8, and records writes.
    const written = [];
    await page.route("**/api/scores/1", (route) => {
      if (route.request().method() === "PATCH") written.push(route.request().postDataJSON());
      return route.fulfill({ json: { ...SCORE, last_page: 8 } });
    });
    let release;
    const held = new Promise((resolve) => (release = resolve));
    await page.route("**/api/scores/1/file", async (route) => {
      await held;
      await route.fulfill({ body: buildMultiPagePdf(20), contentType: "application/pdf" });
    });
    await page.goto("/#/score/1");
    await expect(playButton(page)).toBeEnabled({ timeout: 15_000 });
    await expect(page.locator(".pdf-page")).toHaveCount(0);

    // Back from page one clamps to page one.
    await page.keyboard.press("ArrowLeft");
    release();

    await expect(page.locator(".pdf-page")).toHaveCount(20, { timeout: 15_000 });
    await expect(page.locator(".hud span")).toHaveText("1 / 20");
    const at = await pdfGeometry(page);
    expect(Math.abs(at.scrollTop - at.pageOneTop)).toBeLessThanOrEqual(2);
    // Polled: the save is debounced.
    await expect
      .poll(() => written.map((body) => body.last_page).join(","))
      .toBe("1");
  });

  // Gig mode turns half pages, a different path that falls back to the
  // remembered turn only while no canvas exists.
  test("is honoured in gig mode too, where a pedal tap comes from", async ({ page }) => {
    await stubScoreApi(page, transcriptionResponse({ warnings: [], confidence: CLEAN_CONFIDENCE }));
    let release;
    const held = new Promise((resolve) => (release = resolve));
    await page.route("**/api/scores/1/file", async (route) => {
      await held;
      await route.fulfill({ body: buildMultiPagePdf(2), contentType: "application/pdf" });
    });
    await page.goto("/#/score/1");
    await expect(playButton(page)).toBeEnabled({ timeout: 15_000 });

    await page.keyboard.press("f");
    // The folio tabs render only outside gig mode.
    await expect(folioTab(page, "proof")).toHaveCount(0);
    await expect(page.locator(".hud span")).toHaveText("1 / …");
    await expect(page.locator(".pdf-page")).toHaveCount(0);

    await page.keyboard.press("ArrowRight");
    release();

    await expect(page.locator(".pdf-page")).toHaveCount(2);
    await expect(page.locator(".hud span")).toHaveText("2 / 2");
  });

  // Tracking is muted for two frames after a re-layout. The resize goes 230ms
  // before the key, past the 200ms debounce, so the press lands just after the re-layout.
  test("survives the pages being re-rendered underneath it", async ({ page }) => {
    await stubScoreApi(page, transcriptionResponse({ warnings: [], confidence: CLEAN_CONFIDENCE }));
    await page.route("**/api/scores/1/file", (route) =>
      route.fulfill({ body: buildMultiPagePdf(20), contentType: "application/pdf" }),
    );
    await page.goto("/#/score/1");
    await expect(playButton(page)).toBeEnabled({ timeout: 15_000 });
    await expect(page.locator(".pdf-page")).toHaveCount(20, { timeout: 15_000 });
    await expect(page.locator(".hud span")).toHaveText("1 / 20");
    // Let the load's own resize settle, so the one below is the only one in flight.
    await page.waitForTimeout(600);

    await page.setViewportSize({ width: 900, height: 720 });
    await page.waitForTimeout(230);
    await page.keyboard.press("ArrowRight");

    await expect(page.locator(".hud span")).toHaveText("2 / 20");
  });

  // The same press from part way down page one: the restore must not carry
  // that fraction onto page two. A whole-page turn lands on the page's top.
  test("a turn pressed mid-re-render lands on the top of the page it asked for", async ({ page }) => {
    await stubScoreApi(page, transcriptionResponse({ warnings: [], confidence: CLEAN_CONFIDENCE }));
    await page.route("**/api/scores/1/file", (route) =>
      route.fulfill({ body: buildMultiPagePdf(20), contentType: "application/pdf" }),
    );
    await page.goto("/#/score/1");
    await expect(playButton(page)).toBeEnabled({ timeout: 15_000 });
    await expect(page.locator(".pdf-page")).toHaveCount(20, { timeout: 15_000 });
    await expect(page.locator(".hud span")).toHaveText("1 / 20");
    await page.waitForTimeout(600);

    // Any non-zero fraction would do.
    const start = await pdfGeometry(page);
    await page.evaluate((to) => (document.querySelector(".pages").scrollTop = to), start.pageOneTop + start.pageHeight / 3);
    await expect(page.locator(".hud span")).toHaveText("1 / 20");

    await page.setViewportSize({ width: 900, height: 720 });
    await page.waitForTimeout(230);
    await page.keyboard.press("ArrowRight");

    await pdfPagesRenderedAtSettledWidth(page);
    await expect(page.locator(".hud span")).toHaveText("2 / 20");
    const after = await pdfGeometry(page);
    expect(after.pageHeight).toBeLessThan(start.pageHeight);
    await pdfScrollSettlesAt(page, after.pageTwoTop, "the top of page two");
  });

  // Entering gig mode starts a re-layout, so a set's first tap lands around
  // one; the restore must keep the tap's target. Same 230ms timing as above.
  test("a half-page gig turn pressed mid-re-render is honoured, not rolled back", async ({ page }) => {
    await stubScoreApi(page, transcriptionResponse({ warnings: [], confidence: CLEAN_CONFIDENCE }));
    await page.route("**/api/scores/1/file", (route) =>
      route.fulfill({ body: buildMultiPagePdf(20), contentType: "application/pdf" }),
    );
    await page.goto("/#/score/1");
    await expect(playButton(page)).toBeEnabled({ timeout: 15_000 });
    await expect(page.locator(".pdf-page")).toHaveCount(20, { timeout: 15_000 });
    await expect(page.locator(".hud span")).toHaveText("1 / 20");
    await page.waitForTimeout(600);

    // Windowed gig mode (fullscreen denied): a fullscreen window refuses
    // setViewportSize.
    await page.evaluate(() => {
      Element.prototype.requestFullscreen = () => Promise.reject(new Error("denied"));
    });
    await page.keyboard.press("f");
    await expect(folioTab(page, "proof")).toHaveCount(0);
    // Gig mode's own re-layout must have restored, not just laid out, or its
    // stamp would satisfy the barrier meant for the resize below.
    await pdfPagesRenderedAtSettledWidth(page, 15_000);
    await pdfRestoreSettlesPast(page, null, 15_000);
    const before = await pdfGeometry(page);
    // Still at the top, so the final offset is the tap's doing.
    expect((before.scrollTop - before.pageOneTop) / before.pageHeight).toBeLessThan(0.05);

    await page.setViewportSize({ width: 900, height: 720 });
    await page.waitForTimeout(230);
    // Taken before the press, so an earlier restore can't satisfy the barrier.
    const restores = await pdfRenderSettleStamp(page);
    await page.keyboard.press("ArrowRight");

    await pdfPagesRenderedAtSettledWidth(page, 15_000);
    // Widths are final before the turn stops moving the reader.
    await pdfRestoreSettlesPast(page, restores, 15_000);
    const after = await pdfGeometry(page);
    expect(after.pageHeight).toBeLessThan(before.pageHeight);
    // Below 0.35 the tap was rolled back; above 0.65 it counted twice.
    const fraction = (after.scrollTop - after.pageOneTop) / after.pageHeight;
    expect(fraction).toBeGreaterThan(0.35);
    expect(fraction).toBeLessThan(0.65);
  });
});

// ------------------------------------------------------------- gig mode

// Gig mode is driven by a pedal: arrow keys only, no mouse.
test.describe("gig mode itself", () => {
  test.beforeEach(async ({ page }) => {
    await stubScoreApi(page, transcriptionResponse({ warnings: [], confidence: CLEAN_CONFIDENCE }));
    await page.route("**/api/scores/1/file", (route) =>
      route.fulfill({ body: buildMultiPagePdf(2), contentType: "application/pdf" }),
    );
    await page.goto("/#/score/1");
    await expect(playButton(page)).toBeEnabled({ timeout: 15_000 });
  });

  test("from the default (side-by-side) layout, gig mode forces the PDF pane and its arrow keys turn pages", async ({
    page,
  }) => {
    await expect(folioTab(page, "proof")).toHaveClass(/\bon\b/);
    await page.keyboard.press("f");
    // The folio tabs render only outside gig mode.
    await expect(folioTab(page, "proof")).toHaveCount(0);
    // Canvases, not just the HUD, as in the side-by-side test.
    await expect(page.locator(".pdf-page")).toHaveCount(2);
    await expect(page.locator(".hud span")).toHaveText("1 / 2");
    // Gig mode widens the pane and re-lays the pages out; both presses must
    // land on the same geometry.
    await pdfPagesRenderedAtSettledWidth(page);

    // Two half-page presses turn exactly one page; one leaves page one most on
    // screen at this viewport.
    const before = await pdfGeometry(page);
    const step = (before.pageTwoTop - before.pageOneTop) / 2;

    await page.keyboard.press("ArrowRight");
    await pdfScrollSettlesAt(page, before.scrollTop + step, "half a page on");
    // Depends on the viewport and the 18px page gap.
    await expect(page.locator(".hud span")).toHaveText("1 / 2");

    await page.keyboard.press("ArrowRight");
    await pdfScrollSettlesAt(page, before.scrollTop + 2 * step, "a whole page on");
    await expect(page.locator(".hud span")).toHaveText("2 / 2");
  });

  // The resize comes after the turn has settled, so this is deterministic.
  test("a half-page turn survives the pane being re-rendered at a new width", async ({ page }) => {
    // Windowed gig mode: a fullscreen window refuses setViewportSize.
    await page.evaluate(() => {
      Element.prototype.requestFullscreen = () => Promise.reject(new Error("denied"));
    });
    await page.keyboard.press("f");
    await expect(folioTab(page, "proof")).toHaveCount(0);
    await expect(page.locator(".pdf-page")).toHaveCount(2);
    // Gig mode's own re-layout must have restored before the baseline below.
    await pdfPagesRenderedAtSettledWidth(page);
    await pdfRestoreSettlesPast(page, null);

    const before = await pdfGeometry(page);
    const step = (before.pageTwoTop - before.pageOneTop) / 2;
    await page.keyboard.press("ArrowRight");
    await pdfScrollSettlesAt(page, before.scrollTop + step, "half a page on");
    // A fraction, since the pages are about to change height.
    const mid = await pdfGeometry(page);
    const fraction = (mid.scrollTop - mid.pageOneTop) / mid.pageHeight;
    expect(fraction).toBeGreaterThan(0.3);

    const restores = await pdfRenderSettleStamp(page);
    await page.setViewportSize({ width: 900, height: 720 });
    await pdfPagesRenderedAtSettledWidth(page);
    await pdfRestoreSettlesPast(page, restores);
    const after = await pdfGeometry(page);
    expect(after.pageHeight).toBeLessThan(before.pageHeight);

    const want = after.pageOneTop + fraction * after.pageHeight;
    expect(Math.abs(after.scrollTop - want)).toBeLessThanOrEqual(2);
    expect(after.scrollTop).toBeGreaterThan(after.pageOneTop + 1);
  });

  // The re-layout doubles page heights while tracking is muted. No barrier on
  // purpose: every ordering leaves the reader half way down page one.
  test("the page indicator matches the pane after a turn taken inside gig mode's re-render", async ({ page }, testInfo) => {
    // Windowed gig mode, as above.
    await page.evaluate(() => {
      Element.prototype.requestFullscreen = () => Promise.reject(new Error("denied"));
    });
    await expect(page.locator(".pdf-page")).toHaveCount(2);
    await pdfPagesRenderedAtSettledWidth(page);

    await page.keyboard.press("f");
    // Installed before gig mode's re-layout can start.
    if (GIG_TRACE) await installGigTrace(page);
    await expect(folioTab(page, "proof")).toHaveCount(0);
    // No barrier before the press; the stamp is only read.
    const settled = await pdfSettleStamp(page);
    const renderBefore = GIG_TRACE ? await pdfRenderSettleStamp(page) : null;
    await gigMark(page, "pre-press");
    await page.keyboard.press("ArrowRight");
    await gigMark(page, "press-sent");

    await pdfPagesRenderedAtSettledWidth(page);
    await gigMark(page, "width-barrier-returned");
    // Rest, not the restore barrier: the press may land after the restore.
    await pdfSettlesPast(page, settled);
    await gigMark(page, "rest-barrier-returned");
    await pdfIndicatorAgrees(page, 2);
    await gigMark(page, "indicator-agreed");

    // At rest the fraction sits just under a half in every ordering; don't
    // widen the band, it would hide an early read.
    await gigMark(page, "read-before");
    const at = await pdfGeometry(page);
    await gigMark(page, "read-after");
    const fraction = (at.scrollTop - at.pageOneTop) / at.pageHeight;
    // Attached before the band is asserted, so a failing run carries it.
    if (GIG_TRACE) {
      await page.waitForTimeout(1000);
      await attachGigTrace(page, testInfo, { fraction, at, settled, renderBefore });
    }
    expect(fraction).toBeGreaterThan(0.35);
    expect(fraction).toBeLessThan(0.65);
    const state = await pdfIndicatorState(page);
    expect(state.shown).toBe(1);
    await expect(page.locator(".hud span")).toHaveText("1 / 2");
  });

  // The same defect without a race: the turn settles first, then the resize
  // alone changes which page is on screen.
  test("a resize that changes which page is on screen moves the indicator with it", async ({ page }) => {
    await page.evaluate(() => {
      Element.prototype.requestFullscreen = () => Promise.reject(new Error("denied"));
    });
    await page.keyboard.press("f");
    await expect(folioTab(page, "proof")).toHaveCount(0);
    await expect(page.locator(".pdf-page")).toHaveCount(2);
    await pdfPagesRenderedAtSettledWidth(page);

    // Narrow enough that half a page puts page two most on screen.
    await page.setViewportSize({ width: 700, height: 720 });
    await pdfPagesRenderedAtSettledWidth(page);
    const before = await pdfGeometry(page);
    await page.keyboard.press("ArrowRight");
    await pdfScrollSettlesAt(page, before.scrollTop + (before.pageTwoTop - before.pageOneTop) / 2, "half a page on");
    // Asserted, so a re-derived indicator can be told from one that never moved.
    await pdfIndicatorAgrees(page, 2);
    await expect(page.locator(".hud span")).toHaveText("2 / 2");

    // Widening grows the pages, so page two drops off the bottom.
    await page.setViewportSize({ width: 1280, height: 720 });
    await pdfPagesRenderedAtSettledWidth(page);
    await pdfIndicatorAgrees(page, 2);
    const after = await pdfGeometry(page);
    expect(after.pageHeight).toBeGreaterThan(before.pageHeight);
    const state = await pdfIndicatorState(page);
    expect(state.shown).toBe(1);
    await expect(page.locator(".hud span")).toHaveText("1 / 2");
  });

  test("from the staff layout, gig mode keeps the staff pane and Space still plays/pauses it", async ({ page }) => {
    await openTab(page, "play");
    // A focused tab would take Space itself (F3).
    await page.evaluate(() => document.activeElement?.blur());
    await page.keyboard.press("f");
    await expect(folioTab(page, "play")).toHaveCount(0);
    await page.keyboard.press(" ");
    await expect(page.locator("button.primary")).toHaveText(/Pause/);
    await page.keyboard.press(" "); // left as found
  });
});

// PdfViewer's "still travelling" flag clears on arrival, on the restore or
// after 200ms of quiet; each test holds a scroll so the quiet timer can't help.
test.describe("a scroll the pane never travelled must not outlive itself", () => {
  test.beforeEach(async ({ page }) => {
    await stubScoreApi(page, transcriptionResponse({ warnings: [], confidence: CLEAN_CONFIDENCE }));
    // A two-page PDF in place of stubScoreApi's single page.
    await page.route("**/api/scores/1/file", (route) =>
      route.fulfill({ body: buildMultiPagePdf(2), contentType: "application/pdf" }),
    );
    await page.goto("/#/score/1");
    await expect(playButton(page)).toBeEnabled({ timeout: 15_000 });
    await expect(page.locator(".pdf-page")).toHaveCount(2);
    await pdfPagesRenderedAtSettledWidth(page);
  });

  // No scroll event follows a turn onto the current page, and the held scroll
  // keeps the 200ms backstop from elapsing: only not setting the flag helps.
  test("a turn onto the page already shown does not capture the reader's next scroll", async ({ page }) => {
    const before = await pdfGeometry(page);

    // The first press moves (page one's top is 24px of padding down) and
    // arrives; the second is the redundant one under test.
    const settled = await pdfSettleStamp(page);
    await page.keyboard.press("ArrowLeft");
    await pdfScrollSettlesAt(page, before.pageOneTop, "page one's top");
    // scrollTop arrives before its scroll event is dispatched; that event
    // landing after press two would clear the flag press two leaves. Wait for rest.
    await pdfSettlesPast(page, settled);

    // Read at once: a pane that hasn't moved has dispatched no scroll event.
    await markNextKeyPress(page);
    await page.keyboard.press("ArrowLeft");
    expect(Math.abs((await pdfGeometry(page)).scrollTop - before.pageOneTop)).toBeLessThanOrEqual(1);

    // Neither page one's top nor page two, so the restore shows which the
    // viewer believed.
    const hold = before.pageOneTop + Math.round(0.45 * before.pageHeight);
    await startHeldScroll(page, [hold]);
    await heldScrollSteady(page);
    expect(await heldScrollDelay(page)).toBeLessThan(150);

    const restores = await pdfRenderSettleStamp(page);
    await page.setViewportSize({ width: 900, height: 720 });
    await pdfPagesRenderedAtSettledWidth(page);
    await heldScrollReleased(page);
    await pdfRestoreSettlesPast(page, restores);

    const after = await pdfGeometry(page);
    expect(after.pageHeight).toBeLessThan(before.pageHeight);
    // Off `hold`, not the last write (the hold alternates with hold + 1),
    // hence 2px of slack.
    const fraction = (hold - before.pageOneTop) / before.pageHeight;
    const want = after.pageOneTop + fraction * after.pageHeight;
    expect(Math.abs(after.scrollTop - want)).toBeLessThanOrEqual(2);
    expect(after.scrollTop).toBeGreaterThan(after.pageOneTop + 1);
  });

  // scrollBy is a no-op because a smooth scroll here can finish in the frame
  // it's issued, leaving no turn in flight to take over.
  test("a gig turn the reader scrolls away from restores their place, not the turn's target", async ({ page }) => {
    await page.evaluate(() => {
      Element.prototype.requestFullscreen = () => Promise.reject(new Error("denied"));
    });
    const settled = await pdfSettleStamp(page);
    await page.keyboard.press("f");
    await expect(folioTab(page, "proof")).toHaveCount(0);
    await pdfPagesRenderedAtSettledWidth(page);
    // Gig mode's re-layout must have restored before any baseline.
    await pdfRestoreSettlesPast(page, null);
    // And at rest: its restore's scroll event could otherwise arrive after
    // the turn below and arm the quiet timer against it.
    await pdfSettlesPast(page, settled);

    const before = await pdfGeometry(page);
    const step = (before.pageTwoTop - before.pageOneTop) / 2;
    const turnTarget = before.scrollTop + step;

    await page.evaluate(() => {
      Element.prototype.scrollBy = function () {};
    });
    await markNextKeyPress(page);
    await page.keyboard.press("ArrowRight");
    // Recorded and undelivered. Read at once, as above.
    expect(Math.abs((await pdfGeometry(page)).scrollTop - before.scrollTop)).toBeLessThanOrEqual(1);

    // A flick toward the target, then a drag back past the start: a takeover
    // is recognised by the pane retreating from its closest approach.
    const hold = before.pageOneTop + 16;
    const flick = before.pageOneTop + 66;
    const drag = [];
    for (let at = flick; at > hold; at -= 8) drag.push(at);
    await startHeldScroll(page, [...drag, hold]);
    await heldScrollSteady(page);
    expect(await heldScrollDelay(page)).toBeLessThan(150);

    const restores = await pdfRenderSettleStamp(page);
    await page.setViewportSize({ width: 900, height: 720 });
    await pdfPagesRenderedAtSettledWidth(page);
    await heldScrollReleased(page);
    await pdfRestoreSettlesPast(page, restores);

    const after = await pdfGeometry(page);
    expect(after.pageHeight).toBeLessThan(before.pageHeight);
    const fraction = (hold - before.pageOneTop) / before.pageHeight;
    const want = after.pageOneTop + fraction * after.pageHeight;
    expect(Math.abs(after.scrollTop - want)).toBeLessThanOrEqual(2);
    const abandoned = after.pageOneTop + ((turnTarget - before.pageOneTop) / before.pageHeight) * after.pageHeight;
    expect(Math.abs(after.scrollTop - abandoned)).toBeGreaterThan(100);
  });
});
