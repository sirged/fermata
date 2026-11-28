<script>
  // The frame around every screen and its nav. Screens make room for the nav
  // through --screen-height and --nav-clearance-bottom / --nav-clearance-left.
  import Icon from "./ui/Icon.svelte";
  import { NAV_ITEMS } from "./nav.js";
  import { getProofQueue, refreshProofQueue } from "./proof-queue.svelte.js";

  let { current = null, hidden = false, children } = $props();

  // ---- Proof's count: the pieces with bars still to check, read again each
  // time a page with the nav is opened (see proof-queue.svelte.js).
  const proofQueue = getProofQueue();
  $effect(() => {
    void current;
    if (!hidden) refreshProofQueue();
  });
  let counts = $derived({ proof: proofQueue.data?.pieces_to_check ?? 0 });
  const COUNT_WORDS = { proof: (n) => `${n} ${n === 1 ? "score" : "scores"} to check` };
  // ---- end of Proof's count
</script>

<div class="app-shell" class:with-nav={!hidden}>
  {#if !hidden}
    <nav class="main-nav" aria-label="Main">
      <svg class="nav-mark" viewBox="0 0 32 32" aria-hidden="true" focusable="false">
        <path d="M5.5 21.5a10.5 10.5 0 0 1 21 0" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" />
        <circle cx="16" cy="19.6" r="2.7" fill="currentColor" />
      </svg>
      <ul>
        {#each NAV_ITEMS as item (item.id)}
          {@const count = counts[item.id] ?? 0}
          <li class:end={item.id === "settings"}>
            <a
              class="nav-item"
              href={item.href}
              data-nav={item.id}
              aria-current={item.id === current ? "page" : undefined}
              aria-label={count ? `${item.label}, ${COUNT_WORDS[item.id](count)}` : undefined}
            >
              <span class="nav-icon">
                <Icon name={item.icon} size={22} />
                {#if count}<b class="nav-count" aria-hidden="true">{count}</b>{/if}
              </span>
              <span class="nav-label">{item.label}</span>
            </a>
          </li>
        {/each}
      </ul>
    </nav>
  {/if}
  <div class="app-screen">
    {@render children?.()}
  </div>
</div>

<style>
  .app-shell {
    height: 100%;
  }

  .app-screen {
    min-height: 100%;
  }

  /* Phone: the nav is a bar along the bottom. */
  .with-nav {
    --nav-clearance-bottom: calc(var(--nav-bar-height) + env(safe-area-inset-bottom));
    --nav-clearance-left: 0px;
    --screen-height: calc(100vh - var(--nav-clearance-bottom));
  }

  /* The height that is actually showing: with a phone's toolbar up, 100vh
     reaches under it and a list's foot would sit beneath the bar. */
  @supports (height: 100dvh) {
    .with-nav {
      --screen-height: calc(100dvh - var(--nav-clearance-bottom));
    }
  }

  .with-nav .app-screen {
    padding-bottom: var(--nav-clearance-bottom);
    padding-left: var(--nav-clearance-left);
    padding-right: env(safe-area-inset-right);
  }

  .main-nav {
    position: fixed;
    z-index: 15;
    left: 0;
    right: 0;
    bottom: 0;
    height: var(--nav-clearance-bottom);
    padding: 0 env(safe-area-inset-right) env(safe-area-inset-bottom) env(safe-area-inset-left);
    background: var(--bar-bg);
    border-top: 1px solid var(--line-soft);
    backdrop-filter: blur(14px);
  }

  .nav-mark {
    display: none;
  }

  /* The bar's height less its top rule and the home indicator's inset. */
  ul {
    display: flex;
    height: 100%;
    margin: 0;
    padding: 0 var(--space-1);
    list-style: none;
  }

  li {
    flex: 1;
    min-width: 0;
  }

  .nav-item {
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 3px;
    height: 100%;
    color: var(--ink-muted);
    font: var(--weight-semibold) var(--text-xs) / 1.1 var(--font-ui);
    text-decoration: none;
    -webkit-tap-highlight-color: transparent;
  }

  .nav-icon {
    position: relative;
    display: grid;
    place-items: center;
    width: 56px;
    height: 30px;
    border-radius: var(--radius-pill);
    color: var(--ink-dim);
    transition: background 0.15s;
  }

  /* A neutral figure at the icon's corner: how many, not a warning. */
  .nav-count {
    position: absolute;
    top: -2px;
    right: 6px;
    min-width: 20px;
    height: 20px;
    padding: 0 5px;
    border-radius: var(--radius-pill);
    background: var(--surface-strong);
    border: 1px solid var(--line);
    color: var(--ink);
    font: var(--weight-bold) 11px / 18px var(--font-ui);
    font-variant-numeric: var(--figures-readout);
    text-align: center;
  }

  .nav-label {
    max-width: 100%;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .nav-item:hover {
    color: var(--ink);
  }

  .nav-item:hover .nav-icon {
    color: var(--ink);
  }

  .nav-item:focus-visible {
    outline: none;
  }

  .nav-item:focus-visible .nav-icon {
    outline: 2px solid var(--focus-ring);
    outline-offset: 2px;
  }

  .nav-item[aria-current="page"] {
    color: var(--ink);
  }

  .nav-item[aria-current="page"] .nav-icon {
    background: var(--nav-on-wash);
    color: var(--nav-on-icon);
  }

  /* Wider: a labelled rail down the left, Settings at its foot. */
  @media (min-width: 600px) {
    .with-nav {
      /* No bar at the bottom, but the home indicator still is. */
      --nav-clearance-bottom: env(safe-area-inset-bottom);
      --nav-clearance-left: calc(var(--nav-rail-width) + env(safe-area-inset-left));
    }

    .main-nav {
      top: 0;
      right: auto;
      width: var(--nav-clearance-left);
      height: auto;
      display: flex;
      flex-direction: column;
      align-items: center;
      padding: calc(var(--space-5) + env(safe-area-inset-top)) 0 calc(var(--space-4) + env(safe-area-inset-bottom))
        env(safe-area-inset-left);
      background: var(--bg);
      border-top: 0;
      border-right: 1px solid var(--line-soft);
      backdrop-filter: none;
      overflow-y: auto;
    }

    .nav-mark {
      display: block;
      flex: none;
      width: 34px;
      height: 34px;
      margin-bottom: var(--space-5);
      color: var(--accent);
    }

    ul {
      flex: 1;
      flex-direction: column;
      gap: var(--space-1);
      width: 100%;
      height: auto;
      padding: 0;
    }

    li {
      flex: none;
    }

    li.end {
      margin-top: auto;
    }

    .nav-item {
      height: auto;
      padding: 6px 0 9px;
      gap: 5px;
      font-size: 12.5px;
    }

    .nav-icon {
      height: 34px;
    }
  }
</style>
