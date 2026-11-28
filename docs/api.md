# The REST API

Fermata's own web frontend is one client of a REST API under `/api`, and that
API is not private to it. Anything that can make an HTTP request can browse
the library, log or query practice, manage instruments, read or write
transcriptions, trigger a scan, and export or import everything Fermata knows
as one portable archive - which is what makes a companion app, a script, or a
scoreboard on a second screen possible without touching this codebase at all.

## Where the contract actually lives

The API is documented by generating its OpenAPI schema rather than by hand:
every route in `server/fermata/routes/` declares a `response_model` (a Pydantic
model in `server/fermata/api_models.py`), a docstring, and a tag, and FastAPI
turns that into the same schema Swagger UI and any codegen read.

- **`GET /docs`** - interactive Swagger UI: every route, its parameters, its
  request and response shapes, and a "Try it out" button that calls a real,
  running instance.
- **`GET /openapi.json`** - the schema itself, for generating a client or
  feeding a tool that reads OpenAPI directly.

Both are served by the same process as the API itself - there is nothing
separate to stand up or keep in sync. `server/tests/test_api_docs.py` pins
that the generated document validates against the OpenAPI spec, that every
route carries a summary, a description, a tag and a response schema, and
that FastAPI's response-model validation is genuinely switched on for this
app rather than merely declared in a decorator - so an endpoint added without
documenting it fails that test, with a message naming what is missing,
rather than shipping undocumented.

### Routes the sections below don't cover

The sections below explain the groups with rules worth reading first. These
are the rest, in brief; `/docs` has their fields.

| Route | What it does |
| --- | --- |
| `GET /api/collections` | Every collection, with how many of its scores are on disk and how many are missing. |
| `GET /api/tags` | Every tag in use, with how many scores carry it. |
| `GET /api/duplicates` | Copies of the same content where both files are on disk. |
| `POST /api/scan/acknowledge` | Say once that a scan's refused reconciliation was meant, so the next scan goes ahead. What the app's "Yes, I meant to do that" sends. |
| `GET /api/scores/{score_id}/transcription/analysis` | A quick look at whether a score is worth transcribing: whether its PDF is vector, and how many tab and standard staves it has. |
| `GET /api/practice/goals/current` | Today and the current week's bounds, with the goal covering today, or `null` when there is none. |
| `DELETE /api/practice/goals/{goal_id}` | Forget a goal. The practice in its period is untouched. |
| `GET /api/practice/review` | Recent weeks, each with what happened in it, goal or no goal. |
| `GET /api/instruments` | Every instrument defined, by name. |
| `POST /api/instruments` | Save a new instrument. Its name follows the name rule below, at most 80 characters. |
| `GET /api/instruments/presets` | Built-in tunings to start an instrument from. |
| `GET /api/instruments/limits` | The bounds an instrument is checked against when saved. |
| `GET /api/instruments/{instrument_id}` | One instrument. |
| `PUT /api/instruments/{instrument_id}` | Replace an instrument in place. Scores pointing at it aren't rechecked. |
| `DELETE /api/instruments/{instrument_id}` | Forget an instrument. Scores that named it then name none. |
| `GET /api/settings` | Every preference, with its default for any never written. |
| `PUT /api/settings` | Write one or more preferences. An unknown key or value fails the whole call with `422`. |

**One rule for a name.** A setlist's, a drill scope's and an instrument's
name all go through `names.clean_name`. Control characters and invisible
formatting characters (a zero-width space, a direction override) are dropped;
every run of whitespace - a no-break space included - becomes one plain
space; the ends are trimmed. A name with nothing left, or one still over its
limit once cleaned (80 characters for an instrument, 200 for a setlist or a
drill scope, counted in code points), is refused with `422` and a sentence
saying which. A name is never cut to fit. Names already stored are left as
they are.

## What to expect between releases

Fermata does not yet version this API independently of the application - the
number `GET /api/version` reports is the application's own release, and there
is no `/api/v2` alongside `/api/v1`. Until that changes, the practical
expectations are:

- **A new field reaches clients once its response model carries it, not the
  moment a handler starts computing it.** Every response is filtered through
  a Pydantic model (`server/fermata/api_models.py`) before it leaves the
  server, so a field a handler adds to its own return value is invisible on
  the wire until the matching model grows to match. The transcription
  endpoints' Rule 8 conformance figures and provenance fields
  (`bars_defective`, `time_signature_source`, and the rest - see
  `TranscriptionOut`), for example, reach a reader because that model
  carries them, not because the handler computes them. Growing a field
  in the ordinary case is not a breaking change; forgetting to grow it is a
  bug, and it is the one `server/tests/test_api_docs.py` actually guards
  against: every request its tests make is checked against the RAW value the
  handler returned, captured (via `fastapi.routing.run_endpoint_function`)
  before response_model ever touched it, against what actually reached the
  wire - and fails naming the exact route and field the moment a model falls
  behind its handler, across every endpoint group in one mechanism rather
  than one hand-written pin per model.
- **A field already documented is not silently repurposed or removed.**
  Renaming or dropping a field, or changing what a value means, is called out
  in the release it ships in.
- **`null` is a meaningful answer, not "not implemented yet".** Several
  fields across this API are `null` on purpose - a Rule 8 figure nothing has
  measured, a goal's `sessions_inferred` when the goal is not countable, a
  transcription's provenance on a hand edit - and each is documented as such
  in `api_models.py` rather than treated as a gap to fill in later. A client
  should not infer "this will become non-null once the feature is finished".
- **This is a single-owner, self-hosted server**, not a multi-tenant service.
  Several tables carry an `owner` column, and every row in them holds
  `'local'`; nothing reads an identity into it. No endpoint has a login, a
  token or a credential of its own. The one identity this API knows about
  comes from outside it: with reverse-proxy authentication configured, a
  request that did not arrive from a trusted proxy carrying the configured
  header is refused with `401` (`GET /api/health` alone stays open, so a load
  balancer can probe it), and `GET /api/me` reads back the username the proxy
  vouched for. That is off by default — unset, no request is checked against
  a proxy at all, `GET /api/me` answers `{"enabled": false,
  "username": null}`, and nothing else in the API acts on an identity either
  way. See [SECURITY.md](../SECURITY.md) and
  [docs/deployment.md](deployment.md#reverse-proxy-authentication).
- **A change sent by a web page on another site is refused with `403`**. A
  client that is not a web page sends neither an Origin nor a Sec-Fetch-Site
  header and is unaffected; a web page served from another origin needs the
  operator to trust that origin. Any request, a read included and from any
  client, addressed to a host name the operator has not allowed is a `403`
  too. An IP address or localhost is always allowed; unless the operator
  lists names, so are the machine's own name, single-word names and
  LAN-only names. See
  [docs/deployment.md](deployment.md#requests-from-other-websites).
- **An unknown path under `/api` is a JSON `404`**, never the web app's HTML
  page, so a client talking to an older server gets an error it can read.

The data model behind the practice endpoints specifically - what a session
and a goal mean, what is derived versus stored, and what deliberately has no
column - is documented in more depth in
[docs/practice-data.md](practice-data.md); the MusicXML this API's
transcription endpoints read and write is documented in
[docs/musicxml-tab-profile.md](musicxml-tab-profile.md).

## The endpoints that write to your files

Everything else in this API reads the library and writes only to Fermata's own
database. The library-management endpoints move, rename and delete
a person's own sheet music, so they are documented here as a group as well as
individually in `/docs`:

| Endpoint | What it does |
| --- | --- |
| `POST /api/scores/{score_id}/move` | Moves one score's file to another folder, renames it, or both. |
| `POST /api/library/move` | Moves several scores into one folder. **Dry run by default.** |
| `GET /api/library/folders` | The library's folder tree, for offering destinations. |
| `POST /api/library/folders` | Creates a folder. |
| `POST /api/library/folders/rename` | Renames a folder, taking its scores with it. **Dry run by default.** |
| `DELETE /api/scores/{score_id}` | Deletes a score: the file goes to the trash, the row and its history stay. |
| `POST /api/library/trash` | Deletes several scores the same way, one at a time, with a result for each. **No dry run** - see below. |
| `GET /api/trash` | Scores that have been deleted and not destroyed. |
| `POST /api/trash/{score_id}/restore` | Puts a deleted score back where it came from. |
| `DELETE /api/trash/{score_id}` | Destroys a deleted score for good. The only endpoint here that really deletes. |

Five rules hold across all of them, and a client can rely on each:

- **Nothing is written outside the library folder.** The check is on the
  resolved path, so a symlink out of the library is refused as well as a `..`.
- **Deleting is a move.** The file goes to a `.fermata-trash` folder inside the
  library and the score row is marked with `deleted_at`; its practice sessions,
  goals, tags and transcription stay attached, and the response counts each of
  them. Destroying takes a second, deliberate request.
- **Nothing is destroyed as a side effect of an organisational change.** A move
  onto an existing file is refused rather than overwriting it, and a batch move
  containing one blocked line applies none of it.
- **A bulk move or folder rename is a dry run unless `dry_run: false` is
  sent.** The response shape is the same either way, so the preview is a
  preview of the thing itself. `POST /api/library/trash` is the exception: it
  has no dry run and is not all or nothing. It trashes each score on its own,
  exactly as `DELETE /api/scores/{score_id}` would, and answers with a line per id
  giving its `status` (trashed, already in the trash, not found, or failed
  with a `reason`), so a failure part way leaves the rest done and says
  which. The exception is the database staying locked by another writer past
  its timeout: that score and every one after it fail as not tried, rather
  than each waiting out the same lock. Sending the same ids again retries
  only what is left. Like every
  delete here it destroys nothing: each score it takes goes to the trash.
- **The score row follows the file by content hash** - the same identity test
  the scanner's relink uses - so a move cannot attach one score's practice
  history to another score's music.

Moving a file re-derives only `collection` and `series`, which are read off the
folders. `title`, `composer` and `source` are statements about the music, can
have been corrected by hand, and are edited with `PATCH /api/scores/{score_id}`
instead - which is why renaming a file and renaming a piece are two different
requests here.

**A rescan can change `title` and `composer`.** Replacing the file at an
already-known path does not leave the row's `title` and `composer` at the
previous file's: a scan re-reads both fields from the file at that path,
including when the file reappears elsewhere and is relinked by content hash,
exactly as if it had just been added - **unless** a person has set either
field by hand through `PATCH /api/scores/{score_id}`, in which case both are frozen
against every future scan of that file (whichever bytes it holds, at
whichever path), the same guarantee the paragraph above already gives a
moved file's title. `source` and
`content_kind` have a rule of their own. A rescan of the same path never
changes either. When a file is moved or renamed outside Fermata and relinked
by content hash, each is re-derived from the new path only while it still
holds what a scan would have filed for the old one; a value that differs -
set by hand, or kept through a rename made in Fermata - stays as it is.

**Key, tempo and difficulty.** Three more fields `PATCH
/api/scores/{score_id}` accepts, each within a closed range and each clearable with
an explicit `null` the same way `instrument_id` already is: `key` is a
MusicXML `fifths` count (-7..7) - the same number a transcription's
`key_fifths` carries, not a key name such as "D", because a key signature
alone never says major or minor and this API states only what it actually
knows; `tempo` is a manual bpm (20-400), never copied from a transcription's
own tempo reading, which carries no confidence figure to trust; `difficulty`
is a manual 1-5 rating nothing here infers. `GET /api/scores` filters on all
three - `key`, `difficulty` (exact match) and `tempo_min`/`tempo_max` (either
or both) - composing with every filter already documented above. Transcribing
a score (single or in bulk) opportunistically copies its glyph-decoded key
onto a score whose `key` is still null; a hand-set key, or one filled in this
way already, is never overwritten by a later (re-)transcription.

**Display only.** `display_only` marks a PDF that is shown as its pages and
never transcribed, such as a method book. It is set by hand with
`PATCH /api/scores/{score_id}`, is off by default, and is refused with `422`
on a file that is not a PDF. Setting it removes the score's transcriptions and
bar statuses, so the score leaves the proof queue. When one of them is a hand
edit the patch is refused with `409`, and nothing changes, unless it also
sends `discard_edits` as true. Clearing it transcribes nothing by itself.

**Searching.** `search` on `GET /api/scores` matches the title, composer,
source and series, and also a tag by name and a key signature: written the way
the library shows one ("2 sharps", "no key signature"), or as a key name,
which finds the signature that key is written with. A key name counts in words
with its mode, in any case ("d major", "B flat minor"), or written short with a
capital letter and an accidental, a minor "m" or both ("Bb", "F#", "Em",
"F#m"). A bare letter never counts, and nor does a short form in lower case
("e", "am", "eb"), so a search that starts a word does not fill with every
score in one signature.

A move or a delete is refused with `409` while a library scan is running, and a
scan declines to start while one is being applied. One thing that **moves or
removes an existing file** runs at a time: a scan decides what to write from a
directory listing taken when it started, so a file moving underneath it would
read as a file that went missing. `POST /api/upload` and `POST
/api/library/folders` are deliberately outside that rule — the first only ever
writes at a path the client itself named, never one it discovered by walking
the library, so it cannot invalidate a scan's listing the way a move or a
delete could; the second creates a directory — and `scanner.hold_library_still`
documents why each is safe.

An upload's `folder` and file name follow the same rules as a move's
destination, so `POST /api/upload` is refused with `422` for anything a move
would refuse — `..`, an absolute path, the `.fermata-trash` folder, control
characters, the characters Windows reserves, a device name Windows reserves
(CON, AUX, NUL.pdf and the like) as the name of a folder or file that
would be created, or a symlink that leads out of the library — rather than
saving somewhere else. A folder or file of that name that is already in the
library can still be uploaded into or replaced.

Uploading onto a path that already holds a file is refused with `409`, naming
the path, unless the request sends `replace=true` — the stored bytes are
untouched until then. A replace writes the new bytes to a
temporary file beside the old one and renames it into place only once it is
complete, so a replace that fails partway leaves the original as it was. A
replace is not held against a running scan either, the same as a fresh
upload: whichever content that scan reads back from the path, it reads as an
ordinary file that changed on disk, which is what a person editing the file
by hand while a scan runs already produces.
Every upload's receipt names the path a file was saved under (`saved`) and
whether that call `replaced` an existing one, so a client can show where a
file went and whether it overwrote something without inferring either from
the request it sent.

### What a deleted score may still be asked for

A deleted score's row is still there, which is what makes deleting recoverable,
so every endpoint that takes a score id can still reach one:

- **Reads answer normally** — `GET /api/scores/{score_id}`, its `/file`, `/thumb`,
  `/transcription`, `/practice` and `/practice/progress`. The trash view is
  built out of exactly those responses, and being able to look at a score
  before destroying it for ever is the point of a trash you can change your
  mind from.
- **Writes are refused with `409`** — `PATCH /api/scores/{score_id}`, logging practice
  against it by either route, setting a goal about it, and extracting, saving or
  deleting its transcription. Each means "work on this piece"; nothing in the
  interface offers them for a score in the trash.
- **Practice already logged is untouched and still counted.** A deleted score
  still appears in `practice/summary`'s `top_scores` and in `practice/history`'s
  `by_score`, with its hours — dropping it would leave those breakdowns not
  adding up to the totals beside them. Both carry `deleted: true`, and
  `practice/sessions` carries `score_deleted: true` on each session naming that
  piece, so a client can stop offering a route into a score the library no
  longer holds. `score_deleted` is **not** `score_missing`: the first means the
  score is in the trash and can be put back, the second means its row is gone
  and there is no piece left to name.
  `GET /api/scores/{score_id}/practice/progress` answers in full for a deleted score
  too, with `deleted: true` — refusing would be this API deciding a deletion
  erases practice, and the hours were still spent.

Deleting a score whose file has **already** gone is allowed and answers
`file_moved: false` with `trashed_to: null` — nothing was moved, because there
was nothing to move. Restoring it (or any score whose trashed file has since
been removed by hand) answers `file_restored: false` and puts the score back in
the library flagged `missing_since`, which is the state it was in before.

## Two people editing the same score

`PUT /api/scores/{score_id}/transcription` stores a hand edit as the score's
`source='edited'` row. Two clients - a tablet propped on the music stand and
the desktop it was set up from - can both have that row open, and without a
check the second save would simply replace the first, with nothing anywhere
able to notice it had happened.

The request body may carry **`expected_updated_at`**: the `updated_at` of
the edited row the edit was made on top of, echoed back as an `If-Match`-style
precondition.

- **Send it, and it matches** - the save is written, and the response carries
  the new `updated_at`. That new value is what the client sends on its *next*
  save; the value it originally loaded is stale the moment its own save lands.
- **Send it, and the stored row has a different `updated_at`** - `409`, and
  **nothing is written**: not the content, and not `updated_at` either, so the
  client whose edit is stored can still save on top of its own row. The
  `detail` object names what is stored now, so a client can offer to load it
  rather than merely apologise:

  ```json
  {
    "detail": {
      "error": "stale_transcription",
      "message": "This score's transcription changed somewhere else after you loaded it, so this save was not written.",
      "updated_at": "2026-09-06 20:57:17.418",
      "source": "edited"
    }
  }
  ```

- **Send it when there is no edited row at all** - `409` as well, with
  `updated_at` and `source` both `null`. The edit this one was made on top of
  was reverted (`DELETE /api/scores/{score_id}/transcription`) underneath; letting
  the save through would resurrect it silently, which is the same surprise as
  an overwrite seen from the other side. `null` is how a client tells that case
  from the one above and offers the right thing.
- **Omit it (or send `null`)** - the save is written unconditionally.

**Compatibility.** The field is optional and a save that omits it is
written unconditionally, so a client that does not send it needs no change,
and a first save (nothing stored yet) sends nothing. Fermata's own web app
sends the value it loaded, from the score viewer and from the Play and Proof
tabs alike.

**A note on `updated_at` for a transcription.** Other `updated_at` values in
this API are written with SQLite's `datetime('now')`, which resolves to one
second; two saves inside the same second would share a value, and a
precondition compared against one would be blind for that whole second.
Transcription rows, edited and extracted alike, are stamped to the millisecond
instead (`YYYY-MM-DD HH:MM:SS.mmm`), and every write is guaranteed to move the
value forward even when the clock does not. No client writes an extracted row,
but an answer in the proof queue below is checked against it. A value written
by an older release simply has no fractional part, and it is the same column
and the same text ordering, so a client that treats `updated_at` as an opaque
token to echo back needs no change.

## Transcribing many scores at once

`POST /api/transcribe/batch` starts a background pass over many scores and
`GET /api/transcribe/batch/status` polls it - the same start/poll shape
`POST /api/scan` and `GET /api/scan/status` use, rather than a client looping
single `POST /api/scores/{score_id}/transcribe` calls itself. The MCP layer (see
below) does not cover batch transcription in this release: its tools are
read-only, and batch status is deliberately not among them.

**Selection.** Give `score_ids` (an explicit list, honoured exactly - even an
id that turns out not to be a pdf or to be in the trash gets its own outcome
rather than vanishing), or `collection` (every live pdf score under one
folder), or neither (every live pdf score in the whole library). Giving both
is a `422`.

**Every score gets an outcome - never a silent skip.** `results` on the
status response carries one line per score: `transcribed`,
`already_transcribed` (with why - already extracted, or hand-edited and
therefore protected), `non_extractable` (with the extractor's own reason),
`display_only` (marked display only, so left alone), or
`errored` (with its own reason, e.g. a missing file). `reconvert: true` asks
an already-EXTRACTED score to be re-run; an EDITED transcription is never
replaced, `reconvert` or not - the same protection a single transcription
gives it, applied in bulk.

**The same inputs as a single run.** Each score is read against the tuning of
the instrument it is assigned, as a single run reads it. A re-run also sends
the time signature a person supplied for that score's earlier extraction, if
the extraction used it, rather than falling back to an assumed 4/4.

**One score at a time, the same two failures.**
`POST /api/scores/{score_id}/transcribe` does the same work for one score and
answers at once. A score it cannot transcribe from - not a pdf, or a pdf with
nothing to read - is a `422` with the extractor's reason, and so is a
`time_signature` it cannot use. A score marked display only is a `409`, and
so is saving a hand edit for one. The extractor itself failing on the file is a
`500`, whose `detail` says the transcription stopped on an unexpected error
and nothing was saved; the traceback is in the server log. Neither writes
anything, so a transcription already stored stays as it was. In a bulk pass
the same two cases are `non_extractable` and `errored`, and the pass carries
on with the next score.

**Not a dry run, and not held against a running scan, in either direction.**
Unlike the library-management endpoints above, this never moves, renames or
deletes a file - it only reads a score's PDF and writes to the
`transcriptions` table - so there is nothing here for a scan's directory
listing to be invalidated by, and no destructive action needing a preview
first. A scan may start while a batch is running and a batch may start while
a scan is running; each score's row is read fresh at its own turn rather than
from a snapshot taken when the batch started.

**No job state persists across a restart.** A killed pass leaves only
complete, already-committed rows behind - nothing half-written - so
"resuming" is simply starting a fresh pass over the same selection: the
scores already done come back `already_transcribed` and the rest are
attempted for the first time.

**A freshly scanned library transcribes itself.** The last scan
of a chain - including the one `POST /api/upload` triggers - starts this
same background pass on its own, over exactly the scores that chain added.
A bulk pass already running by hand is never interrupted for this: the
scan's own attempt is simply skipped, recorded in `GET /api/scan/status`'s
`transcribe_batch_started` and `transcribe_batch_note`, never queued or
retried. `GET /api/scores` accepts `transcribed=yes` or `transcribed=no` to
narrow the library to scores with a transcription (extracted or hand-edited
- undistinguished here) or its exact complement.

## Checking a transcription bar by bar

A transcription read out of a PDF is a draft. These endpoints let a client
walk it bar by bar against the page: which bars need a look and why, and a
person's verdict on each.

| Endpoint | What it does |
| --- | --- |
| `GET /api/scores/{score_id}/proof` | Every bar of the transcription shown, with its status, the extractor's issue records for it and where on the page it was read from, plus `counts` and `groups`. `404` when there is no transcription. |
| `PATCH /api/scores/{score_id}/proof` | Set `status` for the bars `bars` names, or answer one group with `pattern_key`. Answers with the whole proof state and which bars the answer reached. |
| `GET /api/proof` | The queue across the library: every piece with bars still to check, most first, with its `bars_to_check` and `bars_checked`; the PDFs with no transcription yet; and totals. A score in the trash, one whose file is missing, or one marked display only is not on it. |

**Issue records.** Extraction stores `bar_issues` with the transcription, and
`GET /api/scores/{score_id}/transcription` returns them: one record per thing
the extractor measured about a bar that is worth checking. Each names its
`bar` (and `measure_index`, from 0), a `kind`, the `voice` where one is
meant, and the numbers a plain question needs - for the arithmetic kinds the
`time_signature`, `expected_beats` and `found_beats` ("bar 23 reads as 2.5 of
3 beats"). A field a kind does not use is left out rather than sent as
`null`. The kinds are only what the extractor already counts:
`bar_overfull`, `bar_short`, `voice_padded` (short, and filled out with
silence deduced from the meter), `pickup_assumed`, `bar_unread`,
`rhythm_from_spacing`, `rhythm_degraded`, `stem_missing`, `dot_unattached`,
`rest_shortened`, `notes_missing`, `fret_unmatched`, `fret_beyond_neck`,
`digit_unassigned`, `tie_unmatched`, `harmonic_unplaced`,
`harmonic_marker_unread`, `repeat_unread`, `volta_unread`, `volta_truncated`
and `navigation_unresolved`. `harmonic_unplaced` is a bracket pair round no
fret number (`cause: "bracket_empty"`, with `string`), and
`harmonic_marker_unread` is harmonic text or a diamond that no note took up
(`marker`, with its `marker_box` on the page), so it made no note a
harmonic. A
`digit_unassigned` record is a digit left on no string just beside a staff; the page's bar numbers and a
triplet's "3" are not reported this way, so there are fewer of these than
`digits_unassigned` counts. `bar_regions` gives each bar's page and box in
PDF points, for cropping the bar out of the page: the whole system between
the bar's two barlines, two staff spaces above the top staff for ledger notes
and one below the tablature for its lowest string. Both are `null` on a hand
edit and on an extraction stored before they existed, and
`issues_recorded: false` on the proof state says so - transcribing the score
again fills them in.

**Groups.** Records one answer is likely to settle share a `pattern_key`:
the kind, plus the meter and the length read for the arithmetic kinds
(`bar_short:3/4:2.5`), the cause of an unattached dot or an unplaced
harmonic, the end of an unmatched tie, or the digit left on no string. `groups` lists every bar in
each, the ones still `to_check` in `open_bars`, the ones a group answer would
reach in `answerable_bars`, and an `example` record to phrase the question
from.

**Statuses.** A bar is `unchecked`, `to_check`, `fixed` or `confirmed`.
Extraction marks every bar with an issue `to_check`; everything else starts
`unchecked`. Each bar given a status carries `origin` (`person`, `extraction`,
or `edit` for one the rules below moved), `reviewed_by` (the username a
trusted reverse proxy vouched for, or `null`), `updated_at` and an optional
`note`. `counts` totals them, with `checked` for fixed plus confirmed, beside
`bars_total` and `bars_with_issues`.

**When the transcription changes.** Old and new bars are lined up - in place
where both ends of the score agree, by content in between - so a status
follows its bar when bars are inserted or deleted around it, and a run of
identical bars does not shift statuses onto a neighbour. A bar's content
includes the attributes in force where it starts, so a meter changed in one
bar changes every bar it governs.

- **A hand edit is saved, or thrown away.** A bar whose content is unchanged
  keeps its status. A changed bar whose issues are all arithmetic
  (`bar_overfull`, `bar_short`, `voice_padded`) and which now adds up in every
  voice becomes `fixed`. Any other changed bar that was `confirmed` or `fixed`
  is `to_check` again - the verdict was given for content that is no longer
  there - and so is a changed bar that no longer adds up. Throwing an edit away
  is a change like any other, so a fix given on the edit's content does not
  survive it.
- **The score is transcribed again.** Behind a hand edit nothing a reader sees
  has changed, so every status a person or an edit gave stands, and only the
  bars the extraction itself marked follow its new issue records. Otherwise a
  status survives only for a bar matched safely to one with the same content
  in the new extraction: in the same region of the same page; else in the
  region on that page that overlaps it most, since an extractor may measure a
  region a little differently; else at the same bar number. Every other bar
  starts again from what the new extraction found.

Every status also records which version of the transcription it was last
brought up to date with. Statuses another writer left behind (an older
release saving an edit) are reconciled at startup and before the proof state
is read: a `fixed` or `confirmed` bar whose content is not what its verdict
was given for is `to_check`, and no status outlives its bar.

**Answering.** Give exactly one of `bars` and `pattern_key`. A group answer
reaches each open bar (`to_check` or `unchecked`) whose issues all share that
`pattern_key`; an open bar in the group with another issue as well is left as
it was and listed in `skipped_bars`, with `skipped` counting them, and bars
already fixed or confirmed are not touched. `answered_bars` names the bars
that were set. `note`, when given, replaces each bar's note (an empty one
clears it). Send `expected_transcription_updated_at` - the
`transcription_updated_at` the client loaded - and a transcription that has
been edited, reverted or re-extracted since answers `409` with nothing
written. A bar the transcription does not have, a `pattern_key` no bar
carries, both selections or neither, a bar named twice, or a field the body
does not define is a `422`. A score in the trash can be read here but not
answered for (`409`). Fermata's own web app answers `confirmed` for a bar that
reads right, and, after a fix saved on its bar-by-bar desk, `fixed` for that
bar when the save did not already make it `fixed` by the rule below.

**On the library card.** `GET /api/scores` carries `bars_to_check` and
`bars_checked` on every score, counted from the stored statuses in one
query rather than from the transcriptions themselves - the same statuses the
proof state shows, leaving out any not yet reconciled.

**Elsewhere.** The statuses travel in the export archive with their score.
`GET /api/scores/{score_id}/proof` is one of the read tools of the MCP server (see
below): it has no side effect but bringing left-behind statuses up to date,
and it is the bar-by-bar half of the transcription status that server
already reports. Answering is a write, and is not one.

## Getting everything in and out

Two endpoints, one archive format, and one rule that holds for both directions:
nothing here is a database file you cannot read. `GET /api/export` and
`POST /api/import` are documented individually in `/docs`; this is the shape
that ties them together.

| Endpoint | What it does |
| --- | --- |
| `GET /api/export` | Every score row, transcription (with the status of each of its bars), practice session, goal, tag (and which tags are on which score), instrument, setting, setlist (with its ordered membership), both fretboard-drill attempt tables (fret positions and chords), named drill scope and the keys of sessions deleted by hand, plus the score files themselves, as one zip. |
| `POST /api/import` | Restores an archive `GET /api/export` produced. **Dry run by default.** |

**The archive.** A zip with `manifest.json` at its root - a JSON object naming
the `schema_version` (`fermata/db.py`'s `SCHEMA_VERSION`, not the
application's own release number) the rest of it was written against, and
carrying every table's rows verbatim under `tables`, drill history and
named drill scopes among them. Score files themselves
live under `files/<content-hash><extension>`, named by the same identity the
scanner already uses (`scanner.hash_file`) rather than by a person's folder
names, which is what lets two scores that happen to share content share one
entry instead of two. `include_trash` (default true) decides whether a score
currently in the trash - deleted but not yet destroyed, see the
library-management section above - travels too; leaving it true is what makes
an export a real backup, since a restorable score left out of one is data
loss the moment the original library is gone. `include_files` (default true)
decides whether the score files' own bytes are bundled at all - score files
are already ordinary files in a folder, so `include_files=false` is for
someone moving the library folder across by other means and wanting the
archive to carry only the part that is not already portable that way.

**What import does, exactly: it ADDS.** Every row from a validated archive is
inserted as a new row with a fresh id - the only exceptions are a tag whose
NAME already matches one already in the target library, which is reused
rather than duplicated, and a named drill scope (a "preset") whose NAME
collides with one already in the target library (or with another preset
earlier in the same archive), which is **renamed**, not reused and not
refused: it is inserted under `<name> (imported)` (then `(imported 2)`,
`(imported 3)`, ... - the first free name, compared the same
case-insensitive way the preset's own uniqueness rule is, and folded
ASCII-only the way SQLite's own `COLLATE NOCASE` is - not Python's broader
`casefold()`, which would flag a collision (e.g. `Straße` against
`STRASSE`) that the unique index itself would never raise on), with its
string set intact and its id remapped so the archive's own sessions still
point at the imported copy. A base name at or near
`trainer_scope_presets.name`'s own length cap is trimmed to make room for the
suffix, so the derived name always satisfies the same cap
`POST /api/trainer/presets` enforces on every name it accepts - never a row
longer than any name the API would otherwise let anyone create.
`ImportOut.trainer_scope_presets_renamed` lists every `{from, to}` pair this
produced - empty when nothing collided - identically on a dry run and an
applied import, so a preview never promises a name the real restore would
not actually use. Import never replaces, and never merges
by guessing which of two similarly-shaped rows is "the same one" - a wrong
guess risks silently discarding practice history, which this feature's one
absolute rule is that it never does; renaming a preset is not that guess,
since both the existing preset and the archive's own copy survive under
their own names.

**An archive this library already holds is refused, not added twice.** If
the target library already holds any of the archive's practice sessions
(recognised by when each was started, its length, its day and its kind of
work) or any of its scores (by file hash and the moment the score entered a
library), the import is refused with `409`: the same archive imported again,
or another export of the same library, would otherwise add a second copy of
each and count that practice twice in every total and goal. Refused rather
than skipped, because skipping means deciding two rows are the same one, and
an overlapping archive can carry rows this library has since changed or
deleted on purpose. A library scanned from the same folder holds the same
hashes, but each score entered it at its own moment, so it is not mistaken
for one the archive was restored into. **An archived goal that shares a day with a goal already
here** is refused with `409` too, naming both periods - the rule
`POST /api/practice/goals` holds, and an archive whose own goals overlap is
refused with `422`. A dry run reports either refusal in `refused_because`
(`null` when the import would apply), so the preview says what the import
would refuse before it is attempted. The library to import into is an empty
one - a fresh install, or one just scanned onto an empty database.

**An archive from an older Fermata still imports.** `schema_version`
does not have to match the running one. An archive written at schema version
3 or later imports into any Fermata from that version onwards: rows are
inserted with the columns the archive actually carries, so a column added
after it was written fills from the schema instead of being demanded of it
(a version 4 archive restores its practice sessions with `preset_id` empty,
which is what "practised under no named scope" already means). Two things
are still refused, both with a message that says which and change nothing:

- An archive from a **newer** Fermata than the one reading it. Its rows may
  carry columns and meanings this version knows nothing about, so the answer
  is to upgrade first and import again.
- An archive carrying a **table or column this version of Fermata doesn't
  know** - renamed or dropped since it was written, or added by a newer
  version without a schema change. The message names the table, or the table
  and the columns, and says the archive may be from a newer version.

Version 3 is the floor because everything below it is on the far side of a
schema change that had to repair practice rows as it went, and import cannot
make that repair on an archive. Restore such an archive with a Fermata that
reads it, let that one bring the database up to date, and export again.

The import response says both numbers: `schema_version_read` is the version
the archive was written at, and `schema_version` is the one its rows now live
under (always the running Fermata's). They are equal for an archive written
by the version reading it.

**Validated completely before anything is written.** The archive is a real
zip, its manifest parses, its `schema_version` is one this Fermata can read
(see above), every foreign key inside the archive
resolves to a row also in the archive, and every archived file's bytes hash
to what the archive itself records for them. A malformed or
incompatible archive is rejected with a clear message and changes nothing -
no database transaction is even opened. So is one too large to unpack: a
`manifest.json` over 128 MB, one score file over 512 MB, or files over
2048 MB in all is a `422`. An archive whose members are encrypted, or packed
with a compression method the server cannot read, is answered with a bare
`500` instead, and also changes nothing. The rarer failure - a valid archive
that still collides with something already in the target library once
writing starts (a uniqueness rule the checks above could not foresee) - is
refused with `409` and a plain sentence: the database is rolled back the way
every other write in this API does, and any files already written to the
library before the failure are removed, so a rejected import always leaves
the library exactly as it was.

**A named drill scope is checked, not just carried.** Every archived
`trainer_scope_presets` row - and the string set
`trainer_scope_preset_strings` carries for it - is run through
`trainer.normalise_preset`, the same call `POST /api/trainer/presets`
itself makes, before anything above is written and before the rename check
described above ever runs. A row the normaliser refuses (a fret or string
number outside this schema's bounds, an empty string set, a key given
without its pair, a name that cleans to nothing or is still over
`trainer_scope_presets.name`'s length cap once cleaned) refuses the WHOLE
import - nothing applied, in either dry run or applied mode - naming the
row by its position in the archive (`trainer_scope_presets row 3`, say)
and the normaliser's own reason, never repairing it. A row the normaliser
only CLEANS (whitespace collapsed, ends trimmed) is not refused: it is
imported under the cleaned name, and the collision check runs against
THAT name, not the raw one the archive carried - a whitespace-padded name
that happens to collide once cleaned is renamed exactly as any other
collision would be.

`ImportOut.trainer_scope_presets_renamed` reports both: an entry with no
`reason` key is a plain collision (the archived name was already a
valid, cleanable one - nothing about it needed cleaning); `reason:
"cleaned"` means the archived name only changed because normalising it
changed it, and the cleaned name did not collide with anything; `reason:
"collision"` means both happened - the archived name was cleaned AND the
cleaned name was ALSO already taken, so `to` is that cleaned name's own
collision rename. `from` is always the name exactly as the archive
carried it, whichever reason applies.

**Every table that has a rule is checked, not only drill scopes.** The
archive is a JSON file anybody can open, and the documented way to move a
library onto this stack, so it must not be a route into the database that
skips the rules every `POST` applies. A manifest whose `practice_sessions`
row says `seconds: -30`, or whose `trainer_attempts` row says
`target_fret: 99`, is refused exactly as posting those same values to
`/api/practice/sessions` and `/api/trainer/attempts` is. Every row of every
table below goes through the SAME function that table's own route calls, in
the validate-before-anything-is-written pass the drill-scope check runs in:

| Table | The rule it is run through |
| --- | --- |
| `instruments` | `instruments.normalise` |
| `setlists` | `names.clean_name` (its name is a setlist's only rule) |
| `practice_sessions` | `practice.normalise_session` |
| `practice_goals` | `practice.normalise_goal` |
| `trainer_attempts` | `trainer.normalise_attempt` |
| `trainer_chord_attempts` | `trainer.normalise_chord_attempt` |
| `trainer_scope_presets` | `trainer.normalise_preset` |

A row the rule REFUSES refuses the whole import - nothing applied, in either
mode - naming the table, the row's position in the archive, 0-based
(`the archive's practice_sessions row 3 is invalid: ...` names the FOURTH row
of that table) and the rule's own reason. Nothing is repaired: a negative
duration, a fret outside the drill's bounds, a goal with no target, an
instrument whose tuning names fewer strings than it claims are all refusals,
never guesses at what was meant.

A row the rule only CLEANS is imported as the value the route would have
stored, and counted in the response's `cleaned` map (table name to row count,
tables with a non-zero count only, so `{}` means nothing needed touching).
That covers a note that was only padding stored as empty, a string pitch
typed `e2` stored as `E2`, a goal's `period_end` recomputed from its own
start when it lies outside the period (an earlier end within the period is
kept, since a goal for a week clipped to the goals around it ends early - see
`POST /api/practice/goals`), an attempt's `correct` recomputed from the notes the row itself
records (`correct` is never accepted from a caller either, at any route), and
a preset name whose whitespace was collapsed - which
`trainer_scope_presets_renamed` also reports, in more detail. The
transcriptions and bar statuses of a score the archive marks display only
are left out, and counted under `transcriptions` and `bar_reviews`. `cleaned` reads
identically on a dry run and an applied import, the same guarantee the rename
list makes.

**Two rules are deliberately NOT applied in full to an archived row**, both
because an archived row is an already-stored row rather than a claim being
made now:

- Only the FLOOR on how far back a practice day may sit from today - not the
  ceiling. `local_date is in the future` is still refused on import exactly as
  it is on `POST /api/practice/sessions`, because restoring an archive still
  claims each session happened on the date it names. What is lifted is the
  lower bound alone: applying it would make every backup older than that
  window unrestorable, which is the opposite of what an archive is for. (This
  is narrower than the exemption `PATCH /api/practice/sessions/{session_id}` uses,
  which turns the whole window - both bounds - off when `local_date` is not
  the field being changed; import always writes a `local_date`, so it cannot
  use that broader exemption without also silently accepting a future one.)
- The requirement that a session on a piece, or a goal about one, names a
  score. Export itself writes such a row with an empty `score_id` whenever
  the score was left out of the archive or destroyed while its history
  stayed; refusing it on the way back in would discard practice history. This
  one IS passed exactly the way `PATCH /api/practice/sessions/{session_id}` and
  `PATCH /api/practice/goals/{goal_id}` already pass it for a stored row.

**Tables with no rule to run keep the checks they have always had** - a
manifest that carries them in the right shape, with every foreign key
resolving inside the archive. They are `scores` (created by the scanner from
files on disk, never by a `POST` with a rule of its own),
`tags`, `score_tags`, `transcriptions`, `settings`,
`setlist_scores` and `trainer_scope_preset_strings` (whose rows are the INPUT
to a preset's own rule, deduplicated and bounds-checked there rather than one
row at a time - see the drill-scope check above).

**`dry_run` defaults to true**, the same default every bulk move and rename in
this API uses (see the five rules above). It validates the archive completely and
reports what it found without opening a transaction or writing a file.

## The fretboard drills

Two drills run on the neck — fret to note, and chord flash cards — and both
write the same two kinds of thing. Every answered question is its own
structured row (`POST /api/trainer/attempts` and
`POST /api/trainer/chord-attempts`, listed back by the matching `GET`s), so
"which positions get missed" is a `WHERE` clause rather than something a
reader parses out of prose. The drill's *time* is an ordinary practice session
(`POST /api/practice/sessions`, activity `fretboard` or `chords`) — there is
no separate drill-session row.

**A scope, saved under a name.** What a drill asks about is narrowed by a
scope: which strings, which fret range, and optionally which key. A scope
kept only in the browser would reset on every page load and leave nothing
behind but an English sentence in the session's `note`, so it is a row.

| Endpoint | What it does |
| --- | --- |
| `GET /api/trainer/presets` | Every named scope, newest first, each with the strings it allows. |
| `POST /api/trainer/presets` | Save a scope under a name, held to the name rule: at most 200 characters. |
| `DELETE /api/trainer/presets/{preset_id}` | Delete a named scope. The practice logged under it is **not** touched — `sessions_kept` counts it. |

The string set is **one row per string**, in a child table, never a list in a
column and never JSON: "which strings does this scope allow" has to be
answerable by the database (see [docs/practice-data.md](practice-data.md)).
That is also why `strings` is required and may not be empty on the way in —
"every string" is stored by naming every string, so a saved scope can never be
confused with one whose strings failed to write. `key_root` and `key_quality`
travel together or not at all; both absent means every note, which is the
ordinary case.

**Presets are shared, not per-drill.** There is no `drill` column: a scope is a
thing a person is working on, so one saved while naming notes is the same one
the chord drill offers. A name must be unique per owner — a duplicate is
refused with `409`, unlike a setlist, because a preset is picked in order to
change what the next question will be and two identically named entries make
"which scope am I about to practise" unanswerable from the screen.

**A practice session carries `preset_id`.** A drill run on a named scope logs
it on the session, and every session read-back returns it — so "how much time
went into the first five frets in the key of G" is a join rather than a text
search. It is null on almost every row, and that is not a missing value: a
session logged from anywhere but a drill, or from a drill on a scope nobody
named, genuinely has none. Deleting a preset clears the reference and leaves
the session whole: the minutes were still practised. A drill run on an
*unnamed* scope still writes the scope sentence into `note`, because for that
session it is the only trace there is; existing notes are left exactly as they
were.

Named scopes **travel in the portable archive** (see "Getting everything in
and out" above): a backup carries each preset, its string set, and each
session's reference to it, and a restore repoints all three at the new rows. An archive written before
these tables existed still imports, with no named scopes and nothing dangling.

## Logging a session once

A tablet on a music stand loses its connection, and a request whose answer
never arrived may still have been stored. Sending it again must not log the
same practice twice, so both ways of logging a session -
`POST /api/practice/sessions` and `POST /api/scores/{score_id}/practice` -
take an optional `client_key`: an idempotency key the client chooses, up to 100
letters, digits, dots, underscores, colons and hyphens. A random UUID is the
intended shape. It is stored on the session with a fingerprint of the
request it came with - a SHA-256 of the route, the score in its path and every
field of the body - and both come back, as `client_key` and
`client_fingerprint`, on every session response. The key is unique per owner.

- **A key not seen before** logs the session as usual.
- **The same request again under a key already stored** is answered with that
  session as it is stored now, `200`, and nothing is written. The answer
  carries the header `Idempotent-Replayed` set to true. The per-score route
  answers in its usual shape, with the totals of the score in its path. The
  key is looked up before anything else about the request is checked, so a
  retry still finds its session after the score has gone to the trash, after
  the session was edited, or after the practice day has moved out of the
  window a new session may name.
- **The same key with a different request** - another body, or the same body
  sent to the other route or for another score - is refused with `422`, and
  nothing is written. The fingerprint is of the request, not of the stored
  row, so an edit made since never turns a real retry into a refusal; a
  client reusing a key for different practice is told so rather than handed
  a session that is not what it sent. A session restored from an archive
  written before fingerprints were kept has none, and is matched on its key
  alone.
- **The same key from another owner** is a different key: it logs a new
  session for that owner.
- **A key whose session was deleted is refused.**
  `DELETE /api/practice/sessions/{session_id}` keeps the deleted session's key,
  and a create sent under it afterwards - from any request, the same one or
  not - is answered `410` and writes nothing, so a device that held the request
  back while it was offline cannot bring the deleted practice back. A client
  should drop such a request rather than send it again. Practice that happens
  after the deletion is new practice, under a new key. The key is kept for
  402 days - the furthest back a new session's practice day may be, the day
  ahead it may be, and one more - after which a create naming such a day is
  refused for its day instead.

`PATCH /api/practice/sessions/{session_id}` takes an optional precondition,
`expected`: for each field it names, the values the client may have left there
- the value it last read or sent, and any an earlier patch of its own whose
answer was lost may have written. A field that holds none of them, and not
already the value this patch writes as the server keeps it (a note with its
spaces trimmed, say), was changed somewhere else since, and the patch is
answered `409` and changes nothing. A patch arriving twice therefore
succeeds twice, while one that would write over somebody's later edit does
not. Each field lists between 1 and 20 values, every name must be a field a
patch can change, and the precondition itself is never stored.

The web app sends a fresh key with every session it logs. When an answer does
not arrive, or the server answers `502`, `503` or `504`, it sends the same
request again with the same key, twice at most, before saying the session
could not be saved, and its own Try again buttons resend that same request
too. The beacon a closing page sends carries a key. A fretboard or chord
drill keeps one key for the whole run: every create it sends - at the first
answer, at the stop, as the page leaves - is the first one, unchanged, and
what changed since is patched on once the row is known; a run whose session
was deleted while it went on - its key answered `410`, or its row `404` -
carries on under a new key, counting only the time since that session.
The practice page's own timer does the same for one session, and patches with
`expected`. A session it sends as the page is left or closed is kept on the
device until the server confirms it, and sent again - the same create, the
same key - the next time the practice page opens; one the server answers
`410` or `409` is dropped, and so is one whose practice day has fallen more
than 400 days back, out of the window a new session may name, which the page
then says.

Keys and fingerprints travel in the portable archive with their sessions, and
the keys of deleted sessions travel too, so a restored library refuses them
as well. An
archive holding a key this library already has is refused as a repeat import,
and an archive in which two sessions share a key, or with a fingerprint that
is not a SHA-256 hex digest beside a key, is refused as invalid.

## Setlists

A setlist is an ordered collection of scores a player works through — a gig
set, a lesson plan, a practice rotation. The order is the server's: it is a
stored `position`, not the order rows happen to come back in, so a reorder is a
real write and not something a client arranges and a reload forgets.

| Endpoint | What it does |
| --- | --- |
| `GET /api/setlists` | Every setlist, newest first, each with its `score_count`. |
| `POST /api/setlists` | Create a new, empty setlist with a name, held to the name rule: at most 200 characters. |
| `GET /api/setlists/{setlist_id}` | One setlist and its scores, in order. |
| `PATCH /api/setlists/{setlist_id}` | Rename it, by the same name rule. |
| `DELETE /api/setlists/{setlist_id}` | Delete the setlist. Its scores are **not** touched — `scores_untouched` counts them. |
| `POST /api/setlists/{setlist_id}/scores` | Add a score, appended at the end. |
| `DELETE /api/setlists/{setlist_id}/scores/{score_id}` | Remove a score from the setlist. The score is **not** deleted. |
| `PUT /api/setlists/{setlist_id}/order` | Set the whole order — `score_ids` must be exactly the current members, each once. |
| `GET /api/scores/{score_id}/setlists` | The setlists one score is in, by name, each with its `score_count`. |

**What removing and deleting do not do.** Removing a score from a setlist
removes one membership row and nothing else — the score, its file, its practice
history, its tags and its transcription stay, and it stays in every other
setlist it is in. Deleting a setlist reaches only its membership rows; the
scores are untouched. A score can be in any number of setlists at once.

**A deleted score in a setlist.** A member whose score is in the
trash is still listed, carrying its `score.deleted_at` — a client marks it as
deleted rather than showing a broken link, and it keeps its place in the order.
It cannot be newly added while trashed, the same way every other write against a
trashed score is refused. A score **purged** from the trash leaves its setlists
on its own, because the membership row is removed with the score row.

**Practising a setlist reuses the ordinary viewer** — there is no separate
"gig session" row. Each member carries the same practice totals the library and
progress views show, counted by the same code, so a client shows
per-piece progress within a setlist without counting anything itself.

Setlists **travel in the portable archive** (see "Getting everything in and
out" above): a backup carries each setlist and its ordered membership, and a
restore repoints both foreign keys at the new setlist and score rows so the
arrangement survives intact. A membership row for a score the export leaves out (a trashed one, when
`include_trash=false`) is dropped from the archive rather than carried as a
dangling reference — the setlist itself still travels, just without that member.

## Who else reads this contract

A companion server speaks the Model Context Protocol, an open standard, and
wraps this REST API rather than reimplementing its logic - which is the
reason "generated but wrong or incomplete" is not good enough here: that
layer's own correctness depends on this one meaning what it says.

That server (`server/fermata/mcp_server.py`) is off unless
`FERMATA_MCP` is set, and when it runs it is a CLIENT of this API like any
other: each of its fifteen read-only tools is one `GET`, called over HTTP,
answering with that route's own JSON unchanged. They are `GET /api/scores`,
`GET /api/scores/{score_id}` and its `transcription`, `transcription/analysis`,
`proof`, `practice` and `practice/progress`; `GET /api/practice/sessions`,
`GET /api/practice/summary`, `GET /api/practice/history`,
`GET /api/practice/goals` and `GET /api/practice/goals/current`; and
`GET /api/trainer/attempts`, `GET /api/trainer/chord-attempts` and
`GET /api/trainer/presets`. It never adds an operation to this document - it reads it. The
tool list and every tool's input schema are generated from `app.openapi()`
at startup, so a tool cannot describe a route that no longer looks like
that, and `server/tests/test_mcp_server.py` requires every readable route
here to be either exposed as a tool or recorded with a reason why not -
which means adding or renaming a route in `server/fermata/routes/` fails that test by name
rather than quietly leaving the tool layer behind. Operators turn it on and
publish it as described in
[docs/deployment.md](deployment.md#the-model-context-protocol-server).
