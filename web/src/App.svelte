<script>
  import AppShell from "./lib/AppShell.svelte";
  import SessionCheck from "./lib/SessionCheck.svelte";
  import { keepsViews, scoreRoute } from "./lib/folio.js";
  import { followHash } from "./lib/leave-guard.js";
  import { navItemFor, showsNav } from "./lib/nav.js";
  import { loadScreen } from "./lib/screens.js";
  import { getSettings } from "./lib/settings.svelte.js";
  import { setlistFromHash } from "./lib/setlist-walk.js";
  import { applyAppTheme } from "./lib/theme.js";

  function parse(hash) {
    // A score's bare URL and its tabs are one page, so moving between tabs keeps
    // the viewer and its timer.
    const score = scoreRoute(hash);
    if (score) return { page: "score", id: score.id, tab: score.tab, setlist: setlistFromHash(hash) };
    // The setlist detail route before the bare list route, same prefix reason.
    const setlist = hash.match(/^#\/setlists\/(\d+)/);
    if (setlist) return { page: "setlist", id: Number(setlist[1]) };
    if (hash.startsWith("#/setlists")) return { page: "setlists" };
    if (hash.startsWith("#/demo")) return { page: "demo" };
    if (hash.startsWith("#/settings")) return { page: "settings" };
    if (hash.startsWith("#/practice")) return { page: "practice" };
    if (hash.startsWith("#/metronome")) return { page: "metronome" };
    if (hash.startsWith("#/ear-training")) return { page: "ear-training" };
    if (hash.startsWith("#/fretboard")) return { page: "fretboard" };
    if (hash.startsWith("#/chords")) return { page: "chords" };
    if (hash.startsWith("#/trainers")) return { page: "trainers" };
    // The proof queue: every piece with bars still to check.
    if (hash.startsWith("#/proof")) return { page: "proof" };
    // Every shared part in both looks, for review. Not in the nav.
    if (hash.startsWith("#/ui")) return { page: "ui" };
    return { page: "library" };
  }

  // Which screen (lib/screens.js) draws each page.
  const SCREEN_FOR_PAGE = {
    setlist: "setlists",
    setlists: "setlists",
    score: "viewer",
    demo: "viewer",
    settings: "settings",
    practice: "practice",
    metronome: "metronome",
    "ear-training": "earTraining",
    fretboard: "fretToNote",
    chords: "chordFlashCards",
    trainers: "trainers",
    proof: "proofQueue",
    ui: "uiGallery",
    library: "library",
  };

  function propsFor(route) {
    if (route.page === "demo") return { demo: true };
    if (route.page === "score") return { id: route.id, tab: route.tab, setlist: route.setlist };
    if (route.id != null) return { id: route.id };
    return {};
  }

  let route = $state(parse(location.hash));

  // The look follows the setting wherever it changes - Settings, or another
  // device's choice arriving with the first load.
  const settings = getSettings();
  $effect(() => applyAppTheme(settings.app_theme));

  // A view with unsaved work gets the chance to stay first (leave-guard.js),
  // except on a move between tabs that keep it on screen (lib/folio.js).
  $effect(() => followHash(() => (route = parse(location.hash)), keepsViews));

  // Screen components that have arrived, by name. Kept once loaded, so going
  // back to a page already visited draws it at once.
  let loaded = $state.raw({});
  // The screen whose chunk could not be fetched, if any.
  let failed = $state(null);

  const screenName = $derived(SCREEN_FOR_PAGE[route.page]);
  const Screen = $derived(loaded[screenName]);

  $effect(() => {
    const name = screenName;
    if (loaded[name]) return;
    failed = null;
    loadScreen(name).then(
      (component) => (loaded = { ...loaded, [name]: component }),
      (e) => {
        console.warn(`could not load the ${name} screen`, e);
        failed = name;
      },
    );
  });
</script>

<AppShell current={navItemFor(route.page)} hidden={!showsNav(route.page)}>
  {#if Screen}
    <!-- Keyed on the page, not the screen: one score to the next keeps its
         instance, while two pages of one component are separate mounts. -->
    {#key route.page}
      <Screen {...propsFor(route)} />
    {/key}
  {:else if failed === screenName}
    <div class="screen-state" role="alert">
      <p>This page could not be loaded. If Fermata was just updated, reloading picks up the new version.</p>
      <button onclick={() => location.reload()}>Reload</button>
    </div>
  {:else}
    <div class="screen-state loading" role="status">Loading…</div>
  {/if}

  <!-- Outside the routes, so a question about a long session outlives the
       viewer that raised it. -->
  <SessionCheck />
</AppShell>

<style>
  .screen-state {
    max-width: 40rem;
    margin: 4rem auto;
    padding: 0 1rem;
    color: var(--ink-dim);
    text-align: center;
  }
  /* Held back briefly, so a chunk that arrives at once does not flash it. */
  .loading {
    animation: screen-state-appear 0.2s ease-out 0.25s both;
  }
  @keyframes screen-state-appear {
    from {
      opacity: 0;
    }
    to {
      opacity: 1;
    }
  }
  /* Reduced motion drops the fade, not the delay: without the delay the line
     would flash on every fast load, which is the opposite of calmer. */
  @media (prefers-reduced-motion: reduce) {
    .loading {
      animation-duration: 0s;
    }
  }
</style>
