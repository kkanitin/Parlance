# Architecture

> **Summary:** How the translation pipeline is built and what each module under
> `src/parlance/` is responsible for, including the invariants not to break.
>
> **Contents:** pipeline flow, runner and factory, modes and variants, prompt template,
> language profiles, glossary, translation memory, terminology QA, translators, sources,
> documents (whole-document translation and DOCX output), eval,
> corpus, config, tracing, UI.

## Pipeline

Linear pipeline, plain Python, no orchestration framework (ADR 0003):

```
Source → segment → glossary lookup → translation memory → build prompt → model call → term post-check → TranslationResult
```

## Modules

- `pipeline/runner.py` — `TranslationPipeline`. `prepare()` runs everything
  up to the model call (this is what `--dry-run` shows); `translate()` adds the
  call and the post-check. Back-ends are injected through the constructor.
- `pipeline/factory.py` — `build_pipeline()` wires real back-ends from
  `Settings`; shared by CLI, API and eval harness, so all three behave the same. It builds one
  chat model per distinct model (default, `llm_models`, `llm_api_bases` keys
  and the eval run's `@model` variants). `Settings.api_base_for()` gives each
  model its own endpoint; `llm_api_base` belongs to the default model only.
  The pipeline refuses (`UnknownModelError`, HTTP 422) a model it was not
  built with, so an API caller cannot pick an arbitrary model.
- `pipeline/modes.py` — a mode is a set of feature flags (`plain` → `glossary`
  → `full`, plus `google` as an external MT baseline). The runner branches on
  features, never on mode names. Term **checking** runs in every mode so modes
  stay comparable. `full-minus-<feature>` modes are generated from `full`
  (adding a flag to `full` needs a matching `Mode` member). A `Variant` is a
  named mode or a custom `--features` set; its label (`llm[glossary+memory]`)
  identifies it in results, summary and manifest, and `resolve()` is the only
  way a request becomes features. A variant can also name a model
  (`TranslationRequest.model`): its label is `<mode or set>@<model>`
  (`split_label`/`join_label` split on the first `@`; model names contain `/`
  and `:`). No model means `PARLANCE_LLM_MODEL`, and existing labels are
  unchanged. The report compares `X@m` with `glossary@m` (difference),
  `full@m` with `full-minus-*@m` (contribution) and with `X` on the default
  model (model table).
- `prompts/translate.v1.md` — one template for all LLM modes; optional sections
  are rendered per feature flags (ADR 0005). Segments go in one call as
  `[n] text` lines and `parse_numbered_output` refuses to guess if numbering
  breaks (it returns a warning instead). Changing the template wording means
  bumping the version; the template id includes a content hash recorded in run
  manifests.
- `pipeline/output_check.py` — flags output that is probably not just a
  translation: much longer than the source needs (`MAX_LENGTH_RATIO` x the
  length expected from the profiles' `relative_length`, plus `LENGTH_SLACK`),
  or markdown the source lacks (looked for in the raw model answer, since
  reassembly flattens line breaks). It runs on every result and only adds
  warnings; the eval summary counts `EXTRA_TEXT_WARNINGS` as **Extra text**.
  Thresholds were tuned on the v0.2 local-vs-cloud run; re-check that run
  before changing them.
- `profiles/` — each language implements the `LanguageProfile` protocol
  (`profiles/base.py`): sentence splitting, tokenizing, normalizing, term
  patterns, registers, date formatting, DOCX fonts (`docx_fonts`), the OCR
  script (`ocr_script`) and OCR repairs (`fix_ocr_text`: Thai turns a Latin `0`
  in a Thai number back into `๐`). `profiles/registry.py` is the **only**
  place a language code is resolved. Never write `if lang == "th"` in core
  code; add behaviour to the profile instead (ADR 0004). Adding a protocol
  method means implementing it in every profile.
- `glossary/` — CSV importer, matcher (normalized match + rapidfuzz) and
  repositories (`PostgresGlossaryRepository`, `InMemoryGlossaryRepository`).
  Thai terms are matched on normalized text, not tokens.
- `translation_memory/` — `PostgresTranslationMemoryRepository` (pgvector
  candidates) and `InMemoryTranslationMemoryRepository` (DB-less, from
  `--memory-file`) share re-ranking in `ranking.py` (cosine + rapidfuzz on
  profile-normalized text, `min_score` cut-off). `importer.py` reads CSV/JSONL;
  `embedder.py` has `HashingEmbedder` (default, torch-free) and `BGEM3Embedder`
  (`embed` extra). Vectors are stored with the embedder name; rows carry a
  unique content hash so imports are idempotent. `search(..., exclude=...)` is
  the eval leakage guard (`eval/runner.py: LEAKAGE_RULE`); do not remove it.
  Review write-back (PAR-44): `review.py: write_reviews` is the only path from
  an approve/correct decision to memory (CLI and API both call it). It writes
  `origin="reviewed"` entries, which must carry `ReviewProvenance` (and no other
  origin may), through `save_reviewed` on `WritableTranslationMemoryRepository`:
  an upsert on `review_key` (direction, domain, source text, embedder), so a
  newer review replaces the older one. Only the reviewed direction is stored. A
  reviewed row's `content_hash` also hashes its origin, so it never collides
  with an imported row, and `rerank` drops other entries with the same
  normalized source as a reviewed one (a correction wins).
  `eval/writeback.py` (`parlance eval-write-back`) measures the effect: it
  splits a test set by unit, writes the first part's references back through
  `write_reviews` into an in-process copy of `--memory-file`, and compares
  `full` with and without them on the rest. It never writes to Postgres.
- `translators/` — `ChatModel` (LiteLLM, the only LLM client) and
  `SegmentTranslator` (Google Translate v2) protocols. `local.py` holds facts
  about self-hosted models for manifests: `endpoint_host()` (scheme, host and
  port only; never write credentials or paths to a manifest),
  `model_endpoint()` (Ollama's default for an Ollama model without one),
  `describe_local_model()` (best-effort Ollama digest/quantization) and
  `LOCAL_PROVIDERS`. `Usage.pricing` records where a cost came from
  (`provider`, `configured`, `not priced`); `LiteLLMChatModel` treats LiteLLM's
  0.0 price for a local provider as no price, and applies the
  `llm_usd_per_1k_*` rates only to models without a price. A model that drops
  the `[n]` numbering gets `NUMBERING_WARNING` (`pipeline/runner.py`); the eval
  summary counts that constant, so never reword the warning elsewhere.
- `terminology_qa/` — checks existing translations against the glossary with
  no model call (PAR-23). `check.py: TerminologyChecker` runs the pipeline's
  own stages on the source (`PlainTextSource` → `stages.segment` →
  `GlossaryMatcher` per segment, first occurrence wins, as
  `stages.lookup_terms`) and `pipeline/term_checker.check_terms_detailed` on
  the target, so a `PairReport.report` equals `TranslationResult.terms` for
  the same target text (`tests/unit/test_terminology_qa.py` checks this). Keep
  the two paths shared: `check_terms` is `check_terms_detailed(...).report`.
  A checker caches glossary terms and the matcher per (direction, domain), so
  use one per request or batch. Finding offsets are into the normalized
  segment text. `batch_file.py` reads CSV/JSONL pairs (all rows validated
  before any check), `summary.py` aggregates with `eval.metrics`
  (micro-averaged), `cli.py` is `parlance qa`. `POST /qa` (one pair, or
  `{"pairs": [...]}` up to `MAX_QA_PAIRS`) goes through
  `api/dependencies.py: get_glossary` + `qa_or_http_error` (422 unknown
  language, 503 database, error type logged only); a UI page must use the same.
  The committed demo (`docs/results/2026-11-09-terminology-qa-v0.2-references/`,
  PAR-41) has no `manifest.json`, so `RunStore` does not list it as an eval
  run; `tests/unit/test_terminology_qa_demo.py` checks it matches a fresh run,
  so regenerate it (command in the README) after changing the matcher,
  post-check or public glossary.
- `sources/` — adapters that turn input (plain text, PDF via Docling or
  PyMuPDF fallback, DOCX via python-docx) into `Document` blocks.
  `docx_source.py` (PAR-79): each block carries `metadata["locator"]` (story,
  then block-item index, `r<row>/c<cell>` inside tables; see the module
  docstring), and `iter_paragraphs` is the **one** walk the reader and any
  writer use, so locators cannot drift. Body first, then headers/footers not
  linked to the previous section; footnotes, text boxes, content controls,
  tracked insertions and field results (page numbers) are skipped and left
  untouched. Kinds come from styles (Title, Heading N with nested heading
  paths, numbering → `list_item`) and `base.CLAUSE_NUMBER` for typed numbers.
  For a PDF, Docling (`docs` extra,
  OCR off) decides the structure, and each item's or table cell's text is read
  by PyMuPDF from the PDF's text layer inside the box Docling found
  (`_pdf_text_at`): Docling's own parser splits Thai tone marks and upper vowels
  off their words. Merged table cells appear once, with `table` (number in
  reading order) and `row_span`/`col_span`. A corrupt PDF raises
  `DocumentSourceError`. Pages without text are scans (PAR-104): with an
  `OcrEngine` and the source `language` they are OCR'd (a fully scanned PDF
  skips Docling; a scanned page of a text PDF is inserted in page order, its
  tables numbered after the document's); without one, a PDF with no text at
  all raises `NoTextLayerError` and other text-less pages go to
  `Document.unread_pages` (the report lists them, never drop them silently).
  A page is a scan when it has no text or only a stamp (`STAMP_CHARS`) over
  images covering `SCANNED_IMAGE_SHARE` of it; its text-layer blocks are
  replaced by the OCR'd page. Pages render at `ocr_dpi`, lowered by
  `_render_dpi` to stay under the image pixel limit (refused below
  `MIN_OCR_DPI`).
  `ocr.py`: `OcrEngine.read(image, script) -> list[OcrLine]` (boxes);
  `layout_blocks` turns boxes into blocks by geometry only (rows, word
  joining, tables, wrapped cells, wrapped paragraphs, tall-line headings),
  thresholds in median line heights calibrated on real RapidOCR output of the
  fixtures (module docstring); it prefers splitting to merging. Every OCR block
  has `metadata["ocr"]`. `read_image` checks pixels from the header before
  decoding. `RapidOcrEngine` (`ocr` extra: rapidocr + onnxruntime, no torch,
  imported lazily) maps the profile's `ocr_script` to RapidOCR's (language,
  version, size); never pick a model by language code. `PARLANCE_OCR_MODELS_DIR`
  is RapidOCR's `Global.model_root_dir` (`parlance download-ocr-models` fills
  it). Engine failures (download, missing model, onnxruntime) become
  `OcrEngineError`, logged by type only, HTTP 503. `build_ocr_engine(settings)`
  returns None when rapidocr is not installed or `PARLANCE_OCR=off`; the `docs`
  extra pulls rapidocr too, so it turns OCR on. Tests replay measured boxes
  (`tests/ocr_samples.py`, `FakeOcrEngine`); `tests/integration/test_ocr_rapidocr.py`
  (`-m ocr`) asserts Thai words stay whole (no inserted spaces) on real OCR. Tests:
  `tests/unit/test_sources.py` (offline, PyMuPDF and fake Docling items) and
  `tests/integration/test_docling_documents.py` (`-m docling`), both on the
  synthetic fixtures from `tests/fixtures/documents/build_fixtures.py`.
- `documents/` — whole-document translation (PAR-75). `translate.py:
  translate_document` runs one `TranslationPipeline.translate` per block
  (a one-block `Source`, so segments keep kind and heading path), with the
  heading path and the previous block's source text as `context_before`
  (used only with the `context` feature, so documents default to `full`).
  Request errors (mode, language, register, model) are checked once up front
  and fail the document; only `ModelCallError` fails a block, which keeps its
  source text. Blocks with no letters (amounts, Thai digits, codes) are
  skipped without a call. `concurrency` uses a thread pool; outcomes stay in
  block order. `report.py: DocumentReport` carries **no customer text**
  (counts, block indices, kinds, error *types*, warning constants), so it can
  go in a header or a log; keep it that way. `short_segments` counts probable
  Thai over-splits (segments under `SHORT_SEGMENT_CHARS` in a split block).
  `docx_writer.py` (PAR-81) writes translated blocks into a copy of the
  original DOCX through their locators, refusing (`DocxWriteError`) a block
  without a locator or a paragraph whose text differs from the block (wrong
  file). Only paragraph text changes: `pPr`, tables, sections and unread parts
  stay byte-identical (`tests/unit/test_docx_writer.py` compares them). The
  paragraph takes its **dominant run**'s formatting (most source characters,
  outside hyperlinks first); other text runs are emptied, keeping images and
  footnote references; field runs are never touched. The target profile's
  `docx_fonts` go on that run (Thai: complex-script Tahoma, with `bCs`/`iCs`/
  `szCs` mirrored in schema order); never pick a font by language code.
  `docx_builder.py` (PAR-82) turns a PDF's `Document` into a **source-language**
  DOCX (kind → Word style; cells with the same `table` number → one Table Grid
  table, merged by `row_span`/`col_span`), which then goes through the DOCX
  path above, so PDF and DOCX share one translate-and-write path. Exact PDF
  layout is out of scope.
  `service.py: translate_file` (PAR-83) is the **only** entry point for a file:
  `parlance translate-document` and `POST /translate/document` both call it
  (the API through `api/dependencies.py: document_or_http_error`, which a UI
  page must reuse). It checks the upload first (suffix, `DocumentLimits` from
  `PARLANCE_DOCUMENT_*`, magic bytes, then PDF pages, image pixels and block
  count), validates the request, then PDF or PNG/JPEG (`OcrOptions`) →
  `build_docx` → `DocxSource` → `translate_document` → `write_docx`, and adds
  `ocr_blocks` and `unread_pages` (from the source `Document`) to the report. HTTP: 415 type, 413 limit, 422 unreadable/scanned/bad request,
  503 back-end or database. The report goes in `X-Parlance-Report` (failed
  blocks capped at `MAX_HEADER_FAILED_BLOCKS`); the download name is generic,
  so the uploaded file name is never echoed or logged.
- `eval/` — dataset loading, metrics (chrF, terminology accuracy, optional
  COMET), runner and report writing to `runs/<timestamp>/`. `significance.py`
  pairs items both modes translated and computes bootstrap intervals and
  approximate-randomization p-values (Holm-corrected) from per-item
  sufficient statistics, so corpus chrF is recomputed per resample (ADR 0006).
  `report.py` renders them and writes `comparisons.json`. Resampling is
  seeded, so keep any new randomness on the configured seed. `run_eval`'s
  `concurrency` runs `translate` on a thread pool but returns results in
  variant-then-item order and calls `on_progress` on the calling thread, so
  output never depends on it. Everything a request touches must therefore be
  thread-safe: repositories open one pooled connection per call (SQLAlchemy's
  default pool is 5 + 10 overflow, so more than 15 workers wait for
  connections) and `BGEM3Embedder` serializes `embed` with a lock (its
  tokenizer is not thread-safe). Keep new back-ends safe to call from threads.
  A call whose error (or the error it wraps) has `status_code == 429` is
  retried per `RateLimitBackoff` and counted in `ItemResult.rate_limit_retries`;
  a back-end that can be rate limited should set `status_code` on its error
  (as `GoogleTranslateError` does).
- `corpus/` — builds public test sets (ADR 0007): `manifest.py`
  (`sources.json`: URL, sha256, licence, split, extraction filters,
  `exclude_units`), `download.py`, `extraction.py` (PDF spans filtered by
  size/colour; `extraction_problems` flags garbled Thai), `alignment.py`
  (number-based clause/section alignment; `FORMATS` are document-genre
  markers, not language behaviour), `build.py` (test items in both
  directions, memory from `memory` documents only, leakage filter) and
  `review.py` (review sheet round trip, Cohen's kappa) and `subset.py` (S/M
  test sets: seeded, stratified by direction, document, expected terms and
  translation memory match, each inside the next; `subset_info()` lets the
  eval manifest and summary name the subset). Memory matches come from
  `TranslationPipeline.prepare` with the eval's own request
  (`eval/runner.py: eval_request`), so they are what a run retrieves. CLI:
  `parlance dataset ...` in `corpus/cli.py`.
- `config.py` — `Settings` from env/`.env`, prefix `PARLANCE_` (see
  `.env.example`). Default model is a LiteLLM model string.
- `tracing.py` — `Tracer` protocol: `span(name, **attrs)` yields a `Span`
  whose `update(**attrs)` adds attributes once a stage knows them, and
  `flush()` sends buffered spans (the CLI calls `pipeline.flush_traces()` in a
  `finally`). `build_tracer(settings)` returns `NoopTracer` unless both
  `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY` are set, then
  `langfuse_tracer.LangfuseTracer` (`langfuse` extra, imported lazily; one key
  alone or a missing extra raises `TracingConfigError`). Tests use
  `FakeLangfuseClient` (`tests/fakes.py`); `tests/unit/conftest.py` blanks the
  keys so a developer's `.env` never turns tracing on.
  `TranslationPipeline.translate` opens a `translate` span, so each
  translation is one trace with the stages as children; `model_call` is a
  `kind="generation"` span whose `record_usage` sends model, tokens (cached
  tokens split out of `input`) and our cost. `run_eval(tracer=, run_id=)`
  wraps each item's call in `trace_attributes` **inside the worker thread**
  (OpenTelemetry context does not cross threads): session = run id (the
  `runs/<run id>/` directory name), tag `eval`, item id and variant.
  **Customer text never goes in span attributes** (`span(..., **attrs)` /
  `update`): only names, counts, tokens and cost. Text goes through
  `Span.record_content`, which `LangfuseTracer` drops unless
  `PARLANCE_TRACE_CONTENT=true`. It also catches a stage's exception before
  Langfuse records it, sending only the type (provider errors echo requests),
  and exports only its own spans (`should_export_span=is_langfuse_span`).
  `tests/unit/test_tracing_content.py` guards this.
- `ui/` — server-rendered UI (ADR 0009): Jinja2 `templates/`, `static/`
  (`app.css`, `app.js`, vendored `vendor/htmx.min.js`; no CDN, no JS build).
  `routes.py` mounts one module per page (`translate.py`, `review.py`, `qa.py`, `results.py`) and
  `common.py` holds the templates, form choices and the `error()` panel.
  `GET /` redirects to `/ui`, static files are under `/ui/static`, and UI routes
  stay out of the OpenAPI schema. A UI route parses form input, calls the
  **same** dependency and function as its JSON endpoint (`api/dependencies.py`:
  `get_pipeline` + `translate_or_http_error`, `get_review_memory` +
  `review_or_http_error`, `get_run_store` + `run_or_http_error`; they map errors to HTTP codes and log only error
  types) and renders a template. It holds no logic of its own, so a page never
  does what the JSON API cannot. Never log customer text from a UI route.
  Errors are an `_error.html` fragment with the real status code; `base.html`
  sets htmx `responseHandling` so 4xx/5xx fragments are swapped in.
  `pywebview` (the native window) is an optional `ui` extra, imported lazily
  by name (`importlib`) in `ui/desktop.py`, so mypy and CI never need it.
  `parlance ui` runs uvicorn in a background thread on a free loopback port,
  opens `/ui` with `text_select` and `ALLOW_DOWNLOADS` on, and stops the server
  when the window closes; `parlance serve` runs the same app in the foreground.
  Cross-page checks (Thai font stack, `lang` on customer text, no `break-all`,
  no customer text in logs on success or failure) are in
  `tests/unit/test_ui_thai_and_logs.py`; keep them passing when adding a page.
  - `/ui/translate` (PAR-99): the result, the glossary terms found
    (`TranslationResult.matched_terms` with their post-check status), memory
    examples and warnings.
  - `/ui/review` (PAR-100): loads a sheet in the `review import` format
    (`review_file.read_sheet_rows`), then one segment at a time. No server-side
    state: the batch travels in the form as JSON. Each approve/correct goes
    through `write_reviews` with the reviewer named on the page; `write_reviews`
    decides what is valid. Only the decide route opens the memory.
  - `/ui/qa` (PAR-101): terminology QA for one pair (form) or a pairs file
    (`batch_file.read_pairs_text`, the `parlance qa --file` reader), both
    through `qa_or_http_error` with `GlossaryDep`, up to `MAX_QA_PAIRS`.
    `ui/highlight.py` places the marks: each text is shown in its
    `display_text` form and marked on its normalized copy (same length, so
    offsets line up; if not, the text is shown unmarked and the table has the
    result). A term's first source occurrence uses the `TermFinding`'s own
    segment and offsets (segments rebuilt as the checker builds them), so fuzzy
    and partial-word matches are marked where the matcher saw them, and flagged
    loose unless the term's own `term_pattern` matches the segment at exactly that
    span (checked over the whole segment, not the slice); target marks
    follow `check_terms_detailed` (a banned variant inside an approved term is
    not "wrong"). Each finding is exactly one of found / missing / wrong
    (`finding_mark`) on the page, in the batch counts and in the CSV; term
    accuracy stays `summarize()`'s figure. The batch view lists only pairs with
    a missing or wrong term.
    The CSV report needs no server state: the download form (multipart, not
    htmx) carries each pair's `ReportRow`s as JSON in its own hidden field, so
    no field nears Starlette's 1 MB part limit, and `POST /ui/qa/report` writes
    the file (UTF-8 with BOM for Excel). `tests/unit/test_ui_qa.py` checks the
    marks against the report for every PAR-41 demo pair.
  - `/ui/results` (PAR-102): read-only views of finished eval runs, over
    `GET /runs`, `GET /runs/{id}` and `GET /runs/{id}/items[/{item_id}]`.
    `eval/runs.py: RunStore` finds every `manifest.json` under
    `Settings.results_dir` (`docs/results`, ids `results/...`) and `runs_dir`
    (ids `runs/...`); ids resolve only through that listing, never as paths.
    Tables are `report.py`'s own cells (`summary_table`, `difference_table`,
    `contribution_table`, `model_table`, the same strings summary.md joins), so
    the page cannot disagree with summary.md. Per-item views need
    `results.jsonl`; a committed write-up borrows it from the local run with the
    same `started_at` and dataset sha256. Item scores are sentence-level chrF,
    labelled as such. Every page shows `review_note()`: who reviewed the test set
    comes from `DATASET_REVIEWS` by dataset version (v0.2 is LLM-reviewed), never
    from the review counts alone. No route here builds a pipeline.
