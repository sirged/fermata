<script>
  // A Dialog that rises from the bottom edge; it takes Dialog's props.
  import Dialog from "./Dialog.svelte";

  let { open = $bindable(false), ...rest } = $props();
</script>

<Dialog kind="sheet" bind:open {...rest} />
