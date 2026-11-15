# ADR 0011 — The document page runs translations as in-memory background jobs

**Status:** accepted · 2026-11-15

## Context
The document page (PAR-150) uploads a DOCX, PDF or page image and offers the
translated DOCX and its report as downloads. ADR 0009's pages hold no server state:
the review page carries its batch in the form, and the terminology QA report is
rebuilt from JSON fields the batch view's download form posts back. That does not work
for a document:

- htmx swaps HTML into the page; it cannot hand the browser a file from an htmx
  response.
- A translated DOCX can be up to `PARLANCE_DOCUMENT_MAX_MB` (default 20 MB), and
  Starlette refuses a form part over 1 MB, so the file cannot travel back in a form
  field. A `data:` link would put megabytes of base64 into the page.
- Translating again to download would pay for every model call twice.

A document is also slow (PAR-151): one model call per block, so a long policy
wording takes minutes, longer than the UI's htmx request timeout
(`UI_REQUEST_TIMEOUT_SECONDS`), and one request showing a spinner gives no sign of
progress. Two ways to run it were compared:

| | Background job, page polls with htmx | One streamed response (server-sent events) |
|---|---|---|
| Request timeout | Every request is short | The stream stays open for the whole run |
| Refresh or lost connection | The job goes on; reload finds it by id | The stream ends; the run is lost unless it is stored anyway |
| Downloads | Same store as the result | Still need a store |
| Client code | `hx-trigger="load delay:1s"` on a fragment; no extension | The htmx SSE extension, vendored and kept up to date |
| Tests | Plain `TestClient` requests | Streaming responses in tests |

## Decision
- **Background jobs.** `POST /ui/translate/document` starts a `DocumentJob`
  (`ui/document_store.py`) on a daemon thread and answers at once with a progress
  panel. The panel replaces itself with `GET /ui/translate/document/jobs/{id}` every
  second (`load delay:1s` on each copy) until the job ends; then the result, the
  cancelled panel or an error panel comes back without a trigger, so polling stops.
  The upload pushes `?job=<id>` into the address bar, so a reload loads the job again.
- **Progress and cancel.** The job is the `DocumentProgress` that `translate_file`
  calls: `started(blocks)` once the file is read, `block_done` per block (counts of
  translated, skipped and failed), and `should_stop`, checked before each block's
  model call. Cancel sets it; calls already in flight finish, nothing after them
  starts, and nothing is kept (`DocumentCancelledError`, which
  `document_or_http_error` passes through instead of turning it into a 500). The JSON
  API is unchanged: `POST /translate/document` passes no progress and stays
  synchronous.
- **Keeping results.** A finished job holds its `DocumentTranslation` (the DOCX bytes
  and the report); the result links to `GET .../jobs/{id}/docx` and `.../report`.
  An ended job (finished, cancelled or failed) lives for `RETENTION_SECONDS` (one
  hour) after it ends, at most `MAX_KEPT` (20) are held, the oldest going first, and
  at most `MAX_RUNNING` (4) run at once (a fifth upload gets a 429 panel). The page
  states the retention. A job that is gone is a 404 that says so.
- **In memory only.** Nothing is written to disk and nothing survives a restart. At
  shutdown the app's lifespan cancels running jobs, so no paid call starts after it;
  the threads are daemons, so closing `parlance ui` never waits on one.
- The job id comes from `secrets.token_urlsafe(16)` and is the only way to a job.
  Parlance's own logs never hold it, nor the uploaded file's name, which is shown on the
  page only (escaped). Downloads are named from the target profile's code
  (`translated.th.docx`). The id is in request paths (`/jobs/<id>`, `?job=<id>`), so
  uvicorn's access log records it where that log is on (`parlance serve`, the Docker
  image; `parlance ui` logs warnings only). For its hour, an id opens that document:
  treat access logs as sensitive, or run uvicorn with `--no-access-log`.

## Why
- Polling keeps every request short and needs nothing new in the browser; a stream
  would still need the same store for downloads and refreshes, so it adds an
  extension without removing the store.
- One hour is long enough to download after a break or a refresh, and short enough
  that customer documents do not sit in memory for a day. A finished translation is
  paid for, so losing it to a refresh would cost money.
- `MAX_KEPT` and `MAX_RUNNING` bound memory and spend: 20 results at the 20 MB limit
  is 400 MB in the worst case, usually a few MB.
- An in-process store needs no queue, no database table and no file clean-up, and
  keeps the desktop app (`parlance ui`) self-contained. A persistent job history was
  out of scope (PAR-151).

## Consequences
- **One process.** Jobs live in one process, so polls and downloads must reach the
  process that runs the job. The image runs one uvicorn worker (`docs/deploy.md`, "One
  worker"); several replicas behind a proxy need sticky sessions for the UI, or a
  shared job store. The JSON API has no such limit.
- A restart loses running and finished jobs; the page says so ("do not survive a
  server restart").
- A lost connection during a poll shows "Lost the connection to the server … may still
  be running" with a Reload button (`app.js`), not an endless spinner. The form stays
  locked (`app.js` disables its fieldset while a running job's panel is on the page).
- UI pages may now hold server state, but only this: document jobs, by unguessable id,
  for a limited time. Any other page state still travels in the form (ADR 0009).

## Addendum: recordings (PAR-152, 2026-11-15)
The audio and video page (`/ui/translate/media`) uses the same mechanism. Its subtitles
and transcript are files too, and a recording takes minutes to transcribe, so the page
starts a `MediaJob` and polls it exactly as above. `ui/jobs.py` now holds the job and
store mechanics (`Job`, `JobStore`: ids, retention, `MAX_KEPT`, `MAX_RUNNING`, cancel,
failure panels); `ui/document_store.py` and `ui/media_store.py` only add what each kind
of job reports. Each page has its own store, so 4 documents and 4 recordings can run at
once.

- The uploaded recording is copied into a private temporary folder under a generic name
  (`recording<suffix>`), so error messages and paths never hold the uploaded name, and
  the folder is deleted as soon as transcription ends (or the job ends, or the server
  shuts down: job threads are daemons, so the lifespan's `cancel_all` deletes every
  recording itself; only a hard kill can leave a `parlance-media-*` folder). The recording is
  therefore kept a little past the upload request: for as long as it takes to transcribe.
  Only the subtitles and transcript are kept for the hour.
- Downloads are served from `.../jobs/{id}/subtitles.<code>.srt` (or `.vtt`,
  `.transcript.txt`) with `Content-Disposition: attachment` and **no** file name; the
  page's link carries `download="<name>.<code>.srt"`, so the browser saves it under the
  recording's own name, as `parlance translate-media` names it, while the name never
  goes into a header or a log. A browser that ignores `download` falls back to the
  route's own generic name.
- "UI pages may hold server state" now covers recording jobs too, on the same terms.

**Progress, cancel and one transcription at a time (PAR-153).** A `MediaJob` is the
`MediaProgress` that `translate_media` reports to: the recording's length once measured,
its turn at the transcriber, the cue count once transcribed, and each window of
translated cues (from `translate_captions`'s `on_window`). The page shows two steps:
transcribing, with the length but no percentage (faster-whisper reports nothing until it
ends, and the `Transcriber` protocol stays as it is), then "Cue n of total" with the
cues translated, not translated and model calls so far.

- **One transcription per process.** The speech model is large and not safe to share,
  so `media_store.TRANSCRIPTION_LOCK` lets one recording transcribe at a time. A second
  upload **waits** (status `waiting`, "Waiting for another recording") rather than being
  refused, because refusing would make the user retry by hand; it checks for cancel every
  0.2 s while it waits, so cancelling a waiting recording ends it at once. Translation is
  not serialised. Each page's `MAX_RUNNING` (4, waiting jobs included) still bounds memory.
- **Cancel.** `should_stop` is asked after transcription and before every model call
  (`translate_captions(stop=...)`, `CaptionsCancelledError`, passed through
  `media_or_http_error`). Transcription itself cannot be interrupted, so a cancel during
  it takes effect when it ends, before any model call, and the page says so.
- The Cancel button carries `hx-preserve` and an id, so the once-a-second poll keeps the
  same element: a click or keyboard focus on it is not lost to the swap. The document
  page's button got the same fix.
