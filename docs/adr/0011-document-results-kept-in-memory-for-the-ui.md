# ADR 0011 — The document page keeps finished translations in memory, for an hour

**Status:** accepted · 2026-11-15

## Context
The document page (PAR-150) uploads a DOCX, PDF or page image and offers the
translated DOCX and its report as downloads. ADR 0009's pages hold no server state:
the review page carries its batch in the form, and the terminology QA report is
rebuilt from JSON fields the batch view's download form posts back. That does not work
for a document:

- htmx swaps HTML into the page; it cannot hand the browser a file from an htmx
  response.
- A translated DOCX is up to `PARLANCE_DOCUMENT_MAX_MB` (default 20 MB), and Starlette
  refuses a form part over 1 MB, so the file cannot travel back in a form field. A
  `data:` link would put megabytes of base64 into the page.
- Translating again to download would pay for every model call twice.

## Decision
- The UI keeps each finished translation (`DocumentTranslation`: the DOCX bytes and
  the report) in `ui/document_store.py: DocumentStore`, in the process's memory, under
  an id from `secrets.token_urlsafe(16)`. The result panel links to
  `GET /ui/translate/document/{id}/docx` and `.../report`.
- **Retention:** an entry lives for `RETENTION_SECONDS` (one hour) after it is kept,
  and at most `MAX_KEPT` (20) are held; the oldest goes first. The page states the
  retention next to the download buttons. A link followed after that is a 404 page
  that says the result is gone and asks for the upload again.
- Nothing is written to disk and nothing survives a restart. The JSON API is
  unchanged: `POST /translate/document` still returns the file in its response.
- The id is the only way to an entry. It is never logged; neither is the uploaded
  file's name, which is shown on the page only (escaped). Downloads are named from the
  target profile's code (`translated.th.docx`), never from the upload.

## Why
- One hour is long enough to download after a coffee break or a page refresh, and
  short enough that customer documents do not sit in memory for a day. A finished
  translation is paid for, so losing it to a refresh would cost money.
- `MAX_KEPT` bounds memory: 20 results at the 20 MB limit is 400 MB in the worst
  case, usually a few MB.
- An in-process store needs no new service, no file clean-up and no database table,
  and keeps the desktop app (`parlance ui`) self-contained.

## Consequences
- **One process.** The store is per process, so a download must reach the process
  that translated. The image runs one uvicorn worker (`docs/deploy.md`, "One worker");
  running several replicas behind a proxy needs sticky sessions for the UI, or a
  shared store. The JSON API has no such limit.
- A restart loses kept results; the page says so ("do not survive a server restart").
- UI pages may now hold server state, but only this: finished document results, by
  unguessable id, for a limited time. Any other page state still travels in the form
  (ADR 0009).
