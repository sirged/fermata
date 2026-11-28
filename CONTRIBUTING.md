# Contributing

Thanks for looking. Fermata is developed in the open, and issues are genuinely
useful even when they don't come with a patch.

## Issues are welcome

Bug reports, feature ideas, and "this didn't work with my library" reports are
all wanted. For a bug, the most useful thing you can include is what kind of
PDF or score file was involved — how it was produced matters more than almost
anything else, because import behaviour depends heavily on how a file was
engraved.

Please don't attach copyrighted sheet music to an issue. Describe the file
instead: what program exported it, whether it's a scan or vector output,
whether it has a tab staff.

## Pull requests

Changes land through pull requests, which are reviewed before merging. `main` is
protected, so this applies to everyone including the maintainer.

Before opening one:

- Open or find an issue first for anything beyond a small fix, so the approach
  can be agreed before you spend time on it.
- Keep the change focused. A pull request that does one thing gets reviewed;
  one that does five things stalls.
- Run the checks locally (below). CI runs the same ones.
- Write commit subjects in the imperative, 72 characters or fewer, saying
  what the change does ("Keep a transcription's notes behind one button").
- Explain how you verified the change, not just what you changed. For anything
  touching score import, "the tests pass" is weaker evidence than "here is what
  it produced for this kind of file, and here is why that's correct."

## Running the checks

Backend:

```bash
(cd web && npm ci --omit=dev)
cd server
pip install -e ".[dev,mcp]"
ruff check
python -m pytest -q
```

The `npm ci` gives the tests the real alphaTab importer, which they check each
stored transcription with; without `web/node_modules` those tests skip.
Without the `mcp` extra, every Model Context Protocol server test that starts
a real server with the feature turned on skips, since that server refuses to
start without it. The rest of those tests still run.

Some tests need a folder of sheet music and skip without one. To include them,
point `FERMATA_TEST_LIBRARY` at a library root. Most of those look for
particular files from the maintainer's own library, found by content hash
wherever they sit, and skip when a file is not there. Five whole-library
checks run only when `FERMATA_TEST_CENSUS=1` is set as well, as it is for the
release census. One of them,
`test_library_wide_repeat_structure_leaves_conformance_untouched`, pins totals
measured over that whole library, so against any other library it fails
rather than skips. Those figures are refreshed at release, not on every change.

`FERMATA_DEV_SET` names a folder holding a small set of real scores
(`library/`), the figures each one is expected to transcribe to
(`baseline.json`) and their labels and hashes (`labels.tsv`). With it set,
`tests/test_dev_set.py` imports the set fresh and fails on any score whose
figures moved; without it, that test skips. The set is the maintainer's and
isn't published, and the maintainer's CI runner mounts it.

Frontend:

```bash
cd web
npm ci
npm run check
npm run build
```

Frontend tests — unit specs and the browser suite, which drives a real backend
serving the build, so `npm run build` has to have run first:

```bash
cd web
npx playwright install --with-deps chromium
npm run test:browser
```

The suite starts the backend itself with `python -m uvicorn`, so the `python`
on your `PATH` has to be the one Fermata is installed into. It refuses to run
when the web source is newer than the build, since it would be testing old
code; `PLAYWRIGHT_ALLOW_STALE_DIST=1` runs it anyway. It serves on port 8931
unless `FERMATA_TEST_PORT` says otherwise, and keeps its throwaway library and
config in a fresh temporary folder, removed afterwards, unless
`FERMATA_TEST_SCRATCH` names one to use (and keep).

Whole thing, as it actually ships:

```bash
BUILD_COMMIT=$(git rev-parse --short HEAD) BUILD_DATE=$(date -u +%Y-%m-%d)   docker compose up --build
```

### Colours and themes

Every colour the web app uses is a token in `web/src/styles/tokens.css`, in
three tiers:

- **Primitives** (`--palette-*`): the raw values, once each, named by family
  and lightness. Nothing outside the file uses them.
- **Semantic tokens** (`--bg`, `--ink`, `--line`, `--brass`, `--caution`,
  `--danger`, the `--status-*` bar statuses, the `--score-*` staff palette,
  ...): what a colour is for. Components use these. They are set per theme by
  `data-theme` on `<html>` (or on any element that wants a theme of its own);
  `practice`, the dark practice room, is the default, `paper` is the light
  look chosen under Settings → Look, and a new theme is a block that
  overrides what differs. New parts use the `--accent*` names for the
  accent; `--brass*` stays for the screens that already use it. A field
  (`input`, `select`, `textarea`) and the new shared parts are outlined in
  `--control-line`, not `--line`, so they can be found without their fill;
  existing screens' plain buttons keep `--line` until they are redone. `web/tests/browser/token-contrast.spec.js` measures
  the pairs that are drawn on each other, in each look: 4.5:1 for text and
  3:1 for graphics and control borders. The spacing (`--space-*`), radius
  (`--radius-*`), type (`--text-*`, `--readout-*`) and touch-target
  (`--target-*`) scales live in the same file.
- **Component tokens**: only where one component needs its own knob, such as
  `--staff-surface` and `--staff-accent`, which follow the staff theme on the
  score host. The staff themes (`data-score-theme`) are separate from the app
  theme: the score is drawn the same whichever look is on.

Shared parts - buttons, chips, the segmented control, cards, status marks,
the bar strip, progress bars, dialogs and sheets, keys and icons - are in
`web/src/lib/ui/`.
`#/ui` shows every one of them in both looks; it is not in the nav. Icons are
vendored Lucide paths (ISC, the notice is in `web/src/lib/ui/icons.js`) plus a
few drawn to match, so adding one means adding its elements there.

`npm run build` runs `web/scripts/check-colours.mjs`. It fails on a raw colour
(hex, `rgb()` and the other colour functions, or a named or system colour
where a colour is expected) anywhere in `web/src`, `index.html` or
`public/*.webmanifest` outside the tokens file, and on a `--palette-*`
primitive used anywhere but there. Ids, links, comments and the text of a
page are not colours to it. A colour that must stay raw is either listed in
that script with a reason, or carries a `colour-ok: <why>` comment on its line
or the line above. The listed ones are:

- the `theme-color` meta in `index.html`, and `background_color` and
  `theme_color` in `public/manifest.webmanifest`: the browser reads them
  before any CSS, so they are written out, and the check fails unless they
  equal the default theme's `--bg`. Change it and the build says to update
  them. Another look rewrites the `theme-color` meta at runtime
  (`web/src/lib/theme.js`), and `index.html` puts the look kept on the device
  on before the first paint;
- the staff palette's fallbacks in `score-themes.js`, which go straight to the
  notation renderer's colour parser. That parser reads only hex or
  comma-separated `rgb()`, so the `--score-*` tokens must resolve to one of
  those too (see [docs/rendering.md](docs/rendering.md#theming)).

## A note on accuracy

A lot of this project reads music out of files that were never meant to be
read programmatically, so it is frequently uncertain. The rule throughout is
that uncertainty gets reported rather than hidden: it is better for the app to
say a rhythm may be wrong than to present a confident guess. If you add
something that infers, please also add the honest caveat that goes with it.
