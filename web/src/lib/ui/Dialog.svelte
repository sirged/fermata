<script>
  // A modal on the native <dialog>, which keeps focus inside, closes on Esc and
  // hands focus back. `autofocus` on a control gives it the first focus.
  import { onDestroy } from "svelte";

  import IconButton from "./IconButton.svelte";

  let {
    open = $bindable(false),
    title,
    onclose = null,
    dismissable = true, // a backdrop tap closes it; Esc always does
    kind = "dialog", // or "sheet", rising from the bottom edge
    class: className = "",
    children,
    actions,
    ...rest
  } = $props();

  const titleId = $props.id();

  let dialog = $state();
  // What had focus when it opened, while it is open: only for the case the
  // browser does not cover, the dialog removed without being closed.
  let opener = null;
  let destroyed = false;
  // Whether the press that ends in a click began on the backdrop: a drag that
  // starts inside (selecting text) and lifts outside must not close it.
  let pressedBackdrop = false;

  $effect(() => {
    if (!dialog) return;
    if (open && !dialog.open) {
      opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
      dialog.showModal();
    } else if (!open && dialog.open) {
      dialog.close();
    }
  });

  function handleClose() {
    opener = null;
    if (destroyed) return;
    open = false;
    onclose?.();
  }

  function onpointerdown(event) {
    pressedBackdrop = event.target === dialog;
  }

  function onclick(event) {
    if (dismissable && pressedBackdrop && event.target === dialog) dialog.close();
    pressedBackdrop = false;
  }

  // Dropped while still open (a parent's {#if}): the browser fires no close
  // event and leaves focus on nothing, so focus is handed back here.
  onDestroy(() => {
    destroyed = true;
    const back = opener;
    opener = null;
    if (back?.isConnected) back.focus({ preventScroll: true });
  });
</script>

<!-- The backdrop click is a convenience beside Esc and the close button,
     which the keyboard already has. -->
<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_noninteractive_element_interactions -->
<dialog
  bind:this={dialog}
  class={["ui-dialog", `kind-${kind}`, className]}
  aria-labelledby={titleId}
  onclose={handleClose}
  {onpointerdown}
  {onclick}
  {...rest}
>
  <div class="ui-dialog-frame">
    <header class="ui-dialog-head">
      <h2 id={titleId} class="ui-dialog-title">{title}</h2>
      <IconButton icon="x" label="Close" size="sm" class="ui-dialog-close" onclick={() => dialog.close()} />
    </header>
    <div class="ui-dialog-body">
      {@render children?.()}
    </div>
    {#if actions}
      <footer class="ui-dialog-actions">
        {@render actions()}
      </footer>
    {/if}
  </div>
</dialog>

<style>
  .ui-dialog {
    padding: 0;
    border: 1px solid var(--line);
    border-radius: var(--radius-xl);
    background: var(--bg-raised);
    color: var(--ink);
    box-shadow: var(--shadow-popover-strong);
    width: min(520px, calc(100vw - 2 * var(--space-4)));
    max-height: calc(100dvh - 2 * var(--space-6));
    overflow: auto;
  }

  .ui-dialog::backdrop {
    background: var(--scrim);
  }

  .ui-dialog-frame {
    display: flex;
    flex-direction: column;
    gap: var(--space-4);
    padding: var(--space-5) var(--space-5) var(--space-5) var(--space-6);
  }

  .ui-dialog-head {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: var(--space-3);
  }

  .ui-dialog-title {
    font-family: var(--font-display);
    font-size: var(--text-xl);
    line-height: var(--leading-tight);
    padding-top: var(--space-2);
  }

  .ui-dialog-head :global(.ui-dialog-close) {
    margin: calc(-1 * var(--space-1)) calc(-1 * var(--space-2)) 0 0;
  }

  .ui-dialog-body {
    color: var(--ink-dim);
    line-height: var(--leading-body);
  }

  .ui-dialog-actions {
    display: flex;
    flex-wrap: wrap;
    justify-content: flex-end;
    gap: var(--space-2);
  }

  /* A sheet sits on the bottom edge, full width on a phone and a measure
     wide above that, and clears the home indicator. */
  .kind-sheet {
    margin: auto auto 0;
    width: min(560px, 100vw);
    max-width: 100vw;
    max-height: 85dvh;
    border-radius: var(--radius-xl) var(--radius-xl) 0 0;
    border-bottom: 0;
  }

  .kind-sheet .ui-dialog-frame {
    padding-bottom: calc(var(--space-5) + env(safe-area-inset-bottom));
  }

  .kind-sheet .ui-dialog-frame::before {
    content: "";
    align-self: center;
    width: 40px;
    height: 4px;
    margin: calc(-1 * var(--space-2)) 0 calc(-1 * var(--space-2));
    border-radius: var(--radius-pill);
    background: var(--line);
  }

  @media (prefers-reduced-motion: no-preference) {
    .kind-sheet[open] {
      animation: ui-sheet-rise 0.2s ease-out;
    }
    .kind-dialog[open] {
      animation: ui-dialog-appear 0.15s ease-out;
    }
  }

  @keyframes ui-sheet-rise {
    from {
      transform: translateY(24px);
      opacity: 0;
    }
  }

  @keyframes ui-dialog-appear {
    from {
      transform: scale(0.98);
      opacity: 0;
    }
  }
</style>
