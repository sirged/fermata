<script>
  // The trainers, gathered where the nav's Trainers leads: short drills away
  // from any one score. Each opens at its own address, as it always has.
  import Card from "./ui/Card.svelte";
  import Icon from "./ui/Icon.svelte";

  const TRAINERS = [
    {
      id: "metronome",
      href: "#/metronome",
      icon: "metronome",
      title: "Metronome",
      note: "A steady click, with accents and subdivisions.",
    },
    {
      id: "ear-training",
      href: "#/ear-training",
      icon: "ear",
      title: "Hear a note, name it",
      note: "A note sounds; name it from four.",
    },
    {
      id: "fretboard",
      href: "#/fretboard",
      icon: "fretboard",
      title: "Fret to note",
      note: "Name the note at a position, or find a note on the neck.",
    },
    {
      id: "chords",
      href: "#/chords",
      icon: "chord",
      title: "Chord flash cards",
      note: "Name the chord from its shape, or place a chord on the neck.",
    },
  ];
</script>

<main class="trainers">
  <header>
    <h1>Trainers</h1>
    <p class="lede">Short drills to sharpen your ear and your hands.</p>
  </header>

  <ul class="trainer-list">
    {#each TRAINERS as trainer (trainer.id)}
      <li>
        <Card href={trainer.href} class="trainer-card" data-trainer={trainer.id}>
          <span class="trainer-icon"><Icon name={trainer.icon} size={26} /></span>
          <span class="trainer-text">
            <span class="trainer-title">{trainer.title}</span>
            <span class="trainer-note">{trainer.note}</span>
          </span>
          <span class="trainer-go"><Icon name="chevron-right" /></span>
        </Card>
      </li>
    {/each}
  </ul>
</main>

<style>
  .trainers {
    max-width: 760px;
    margin: 0 auto;
    padding: var(--space-7) var(--space-5) var(--space-9);
  }

  header {
    margin-bottom: var(--space-6);
  }

  h1 {
    font-size: var(--text-3xl);
    line-height: var(--leading-tight);
  }

  .lede {
    margin: var(--space-2) 0 0;
    color: var(--ink-dim);
  }

  .trainer-list {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(min(100%, 320px), 1fr));
    gap: var(--space-3);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .trainer-list :global(.trainer-card) {
    display: flex;
    align-items: center;
    gap: var(--space-4);
    min-height: 88px;
    height: 100%;
  }

  .trainer-icon {
    flex: none;
    display: grid;
    place-items: center;
    width: var(--target-md);
    height: var(--target-md);
    border-radius: var(--radius-md);
    background: var(--surface-strong);
    color: var(--ink);
  }

  .trainer-text {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 3px;
  }

  .trainer-title {
    font: var(--weight-semibold) var(--text-lg) / var(--leading-tight) var(--font-ui);
    color: var(--ink);
  }

  .trainer-note {
    font-size: var(--text-sm);
    color: var(--ink-dim);
  }

  .trainer-go {
    color: var(--ink-muted);
  }
</style>
