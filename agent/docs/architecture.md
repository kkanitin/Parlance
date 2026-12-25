# Architecture

> **Summary:** How the translation pipeline is built and what each module under
> `src/parlance/` is responsible for, including the invariants not to break.
>
> **Contents:** pipeline flow, domains (no domain, the default, adding one), package layers
> (what may import what, `lint-imports`, no layer debt, accepted cycles), runner and
> factory, modes and variants, prompt template, language profiles (and translationese packs), glossary, translation
> memory, terminology QA, fact check, translation scoring, refine (MQM critique), naturalize (native
> rewrite behind the gates and a source-aware meaning check), document context (summary,
> defined terms, window, `translate.v2`, the `document` mode), translators, sources (including
> OCR and audio), documents (whole-document translation and DOCX output), Markdown translations
> (the README's), subtitles, eval (speed and cost per run, naturalness judge), corpus, config,
> CLI modules, tracing (Langfuse and OpenTelemetry), stage timings, API (which errors are a
> 422), UI.

## Pipeline

Linear pipeline, plain Python, no orchestration framework (ADR 0003):

```
Source → segment → glossary lookup → translation memory → build prompt → model call → term post-check → TranslationResult
```

## Domains

Parlance translates text from any domain; insurance is the best-supported one
(the only domain with a glossary, translation memory and an LLM-reviewed test set),
not the only one (ADR 0010).

- A domain is a plain name (`domains.py`). It selects glossary terms and memory
  entries by exact match, the register wording (`RegisterOption.domain_instructions`)
  and, in `full`, a domain section in the prompt. A name with no data works: it
  just finds no terms or memory.
- **No domain** is `None`: an explicit `null` or `""` (`normalize_domain`; CLI
  `--domain ""`, UI "No domain"). No domain section, no glossary or memory lookup
  (`stages.retrieve_memory_detailed` and `terms_for` return nothing), neutral
  register wording. `general` is **not** reserved; it is an ordinary name
  (`data/public/vi-v0.1`, `th-fleurs-v0.1`).
- **The default stays `insurance`** (`DEFAULT_DOMAIN`): a request that leaves the
  domain out behaves as before PAR-107. Saving a review needs a domain.
- Register wording follows the request's domain even when the domain feature is
  off, so `full-minus-domain` prompts did not change; insurance prompts are pinned
  by `tests/unit/test_prompt_snapshots.py`.
- `eval --no-domain MODES` adds `<mode>-no-domain` variants (`Variant.no_domain`);
  requests carry no domain but terms are still scored against the item's domain,
  and the report's Domain table compares each with its mode.

**Adding a domain:** import a glossary and translation memory whose `domain`
column has the new name (`parlance glossary import`, `parlance memory import`);
the UI picker lists it from the data (`TranslationPipeline.domains()`). Optionally
add wording to the register options in each target profile
(`domain_instructions={"<name>": "<complete instruction>"}`); without it the
neutral wording is used.

## Package layers

Top-level packages under `src/parlance/` sit in seven layers (ADR 0015). A package may
import from its own layer and the layers below it, never from a layer above, and no
import may close a cycle between top-level packages. `uv run lint-imports` checks both
(contracts in `pyproject.toml`, `[tool.importlinter]`; it runs in pre-commit and in the
local CI block in `agent/docs/commands.md`).

1. **Entry points:** `cli`, `api`, `ui`, `commands` (the command groups that build the
   pipeline: `qa`, `memory`, `review`).
2. **Tools on the library:** `eval`, `corpus`.
3. **Applications:** `documents`, `subtitles`, `markdown_translation`.
4. **CLI helpers:** `cli_common` (shared by the CLIs in `cli`, `eval`, `documents`,
   `subtitles`).
5. **Orchestration:** `pipeline`.
6. **Pipeline stages:** `glossary`, `translation_memory`, `document_context`, `refine`,
   `naturalize`, `quality`, `scoring`, `fact_check`, `terminology_qa`, `translators`,
   `sources`, `tracing`, `langfuse_tracer`, `otel_tracer`, `otel_scrub`.
7. **Foundation:** `models`, `profiles`, `domains`, `config`, `errors`, `db`,
   `prompt_template`, `output_check`, `stage_timing`, `translation_metrics` (and the
   `prompts/` templates, which are data, not a package).

- **A new top-level package must be placed:** the layers contract is exhaustive, so
  `lint-imports` fails until the package is added to a layer in `pyproject.toml` and
  here.
- **No layer debt:** the layers contract has no `ignored_imports` (PAR-240 moved the
  misplaced helpers down; ADR 0015's amendment lists them). Never add one to make new
  code pass: move the helper down, or put the code in a lower layer. A helper a stage
  needs that imports only the foundation goes in the foundation, not in `pipeline`.
- **Accepted cycles** inside one layer are listed separately, in the cycle contract only:
  `api.app → ui` (composition root), `tracing →` its backends (lazy factory) and
  `eval → corpus`. Adding one is an ADR 0015 amendment, not a quick fix. A line that no
  longer matches an import fails the check.
- `TYPE_CHECKING` imports are not counted (`exclude_type_checking_imports`); lazy
  (function-level) imports are. Heavy optional libraries are a separate rule, tested by
  `tests/unit/test_import_weight.py` (`agent/docs/conventions.md`).

## Modules

- `pipeline/runner.py` — `TranslationPipeline`. `prepare()` runs everything
  up to the model call (this is what `--dry-run` shows); `translate()` adds the
  call and the post-check. Back-ends are injected through the constructor.
- `stage_timing.py` (PAR-229) — `TranslationResult.timings`: the call's wall-clock
  `total_ms`, `stages_ms` per `StageName` and `model_calls`. Every stage span goes through
  `TranslationPipeline._span`, which opens the tracer span and times it into the call's
  `StageClock` (`STAGE_OF_SPAN` maps span names to stages; a `generation` span is one model
  call). `translate()` starts the clock with `clocked()`; it lives in a `ContextVar`, so eval
  worker threads never share one, and timing never depends on the tracer. **A new stage
  span must be added to `STAGE_OF_SPAN`** (a `KeyError` otherwise). Tests that compare two
  results exclude `latency_ms` and `timings` (wall-clock differs).
- `pipeline/factory.py` — `build_pipeline()` wires real back-ends from
  `Settings`; shared by CLI, API and eval harness, so all three behave the same. It builds one
  chat model per distinct model (default, `llm_models`, `llm_api_bases` keys
  and the eval run's `@model` variants). `Settings.api_base_for()` gives each
  model its own endpoint; `llm_api_base` belongs to the default model only.
  The pipeline refuses (`UnknownModelError`, HTTP 422) a model it was not
  built with, so an API caller cannot pick an arbitrary model.
- `pipeline/modes.py` — a mode is a set of feature flags (`plain` → `glossary`
  → `full`, plus `google` and `deepl` as external MT baselines). The runner branches on
  features, never on mode names. A `machine` engine names its translator in
  `ModeFeatures.machine`; the pipeline holds one `SegmentTranslator` per name
  (`machine_translators`), and callers build only what their variants need
  (`machines_for`, `build_pipeline(machines=...)`; the API: every one whose key is set). Term **checking** runs in every mode so modes
  stay comparable. `full-minus-<feature>` modes are generated from `full`
  (adding a flag to `full` needs a matching `Mode` member). `refine` (PAR-166) is a
  flag but adds no prompt section and is **not** in `full` (it would change every `full`
  baseline and multiply its cost), so it has no `full-minus-refine`; ask for it with
  `--features glossary,refine` (or `@model`). `naturalize` (PAR-220) is the same kind of
  flag: a pass after the draft, no prompt section, not in `full`, no `full-minus-naturalize`.
  `language_pack` (PAR-219) adds the target language's translationese pack to the
  naturalize prompt only; `parse_features` refuses it without `naturalize` (it would change
  nothing but the label). `locale_formatting` (PAR-236) is a rule on the output, with no
  prompt section and no model call; it needs a request `genre` but no other feature, and is
  not in `full`. `genre_conventions` and `genre_rewrite` (PAR-235) show the request genre's
  set phrases and native excerpts in the translate or the naturalize prompt; the second is
  refused without `naturalize`, and neither is in `full`. Defaults (PAR-239, ADR 0016): `resolve()`
  adds `GENRE_DEFAULTS` (`locale_formatting`) to a named LLM mode when the request names a genre,
  and the label stays the mode's name. It never touches `FEATURES`, an explicit feature set or a
  machine mode, and `eval_request` sends `genre_defaults=False`, so an eval variant runs exactly
  its listed features. The rewrite stays opt-in: the owner's ranking did not show a gain. The document-context flags (PAR-173)
  `stable_prefix`, `summary`, `defined_terms` and `window` are not in `full` either;
  `document` (ADR 0013) is a named mode = `full` + `summary` + `window`, built from
  `_FULL` and with no `document-minus-*` modes. `ModeFeatures.document_template` is true
  when any of the four is on and selects `translate.v2`. A `Variant` is a
  named mode or a custom `--features` set; its label (`llm[glossary+memory]`)
  identifies it in results, summary and manifest, and `resolve()` is the only
  way a request becomes features. A variant can also name a model
  (`TranslationRequest.model`): its label is `<mode or set>@<model>`
  (`split_label`/`join_label` split on the first `@`; model names contain `/`
  and `:`). No model means `PARLANCE_LLM_MODEL`, and existing labels are
  unchanged. The report compares `X@m` with `glossary@m` (difference),
  `full@m` with `full-minus-*@m` (contribution) and with `X` on the default
  model (model table).
- `src/parlance/prompts/translate.v1.md` — one template for all LLM modes; optional sections
  are rendered per feature flags (ADR 0005) by `prompt_template.py` (`PromptTemplate`,
  `PromptBuilder`). PAR-240 moved it from `pipeline/prompt_builder.py`; some templates'
  header comments still name that path, because editing them would change their ids.
  Segments go in one call as `[n] text` lines and `parse_numbered_output` refuses to
  guess if numbering breaks (it returns a warning instead). Changing the template wording means
  bumping the version; the template id includes a content hash recorded in run
  manifests (`tests/unit/test_packaging.py` pins the v1 ids). The templates are
  package data, read with `importlib.resources` (`config.PACKAGED_PROMPTS`), so a
  built wheel has them; `PARLANCE_PROMPTS_DIR` overrides the location
  (`Settings.prompt_templates`, PAR-145).
- `src/parlance/prompts/translate.v2.md` (PAR-173) — used only with a document-context
  feature, so a request without one renders v1 byte for byte (same id and result,
  `tests/unit/test_document_context_prompt.py`). The part that is the same for a
  whole document goes in the system message, first, so a prompt cache can reuse it:
  instructions, domain, register, `summary`, `defined_terms`. The per-item part goes in
  the user message: glossary matches, memory, then `window` (preceding and following
  source and preceding targets, each side capped at `MAX_WINDOW_CHARS`) or else
  `context`, then the segments. `PromptBuilder` loads v2 lazily
  (`document_template`) and builds it with `build(..., document_template=True)`.
  `translate.v3` (PAR-208) is v2 with four tuning-round-3 rules: no notes, no full stop
  on a partial segment, natural target word order, and term capitalisation. It has the
  same sections and placeholders. `PARLANCE_DOCUMENT_TEMPLATE_VERSION=v3`
  (`Settings.document_template_version`, passed as `PromptBuilder(document_version=)`)
  uses it in place of v2. The default stays v2. The
  caller supplies the document's context in the `TranslationRequest` fields
  `document_summary`, `defined_terms`, `preceding_source`, `following_source` and
  `preceding_target`; the pipeline keeps no document state. With `defined_terms`, the
  terms found in this source are checked in the output as
  `TranslationResult.defined_terms`, apart from `terms`, so term accuracy and the
  needs-review flag do not move. `LiteLLMChatModel` marks the system message as a cache
  breakpoint for Anthropic models when `PARLANCE_PROMPT_CACHE` is on (the default since
  PAR-177; ADR 0008's amendment).
- `document_context/` (PAR-155) — pure modules; the caller decides when to run them.
  - `summary.py`, `DocumentSummarizer`: one call with `summarize_document.v1.md`. It
    reads the first `SUMMARY_SOURCE_CHARS` and its answer is capped at
    `SUMMARY_MAX_CHARS`.
  - `defined_terms.py`, `DefinedTermsResolver`: `LanguageProfile.find_definitions`
    (per-profile regexes; a repealed entry defines nothing), then the glossary's
    rendering, which always wins, else one `propose_terms.v1.md` call. A forbidden
    variant is dropped.
  - Both cache per document (`cache.OnceCache`, per-key lock): text hash, direction,
    chat model, template and, for terms, glossary.
  - A cache hit has empty `usage` but keeps `call_usage`, the price of the call that
    made it.
  - A failed call only warns, and failures are not cached. A rate limit is raised.
  - `TranslationPipeline.document_context(request, text)` runs what the request's
    features need, with its own model and the pipeline's shared resolvers, and returns
    a `DocumentContext` whose `request_fields()` fill the request.
- `glossary/term_checker.py` — the post-check (`check_terms`/`check_terms_detailed`)
  used by the pipeline, segment signals, eval and terminology QA. A target span
  counts only for the longest glossary term it matches, mirroring the source
  matcher (PAR-72): before a term's approved target or a banned variant is
  searched, longer glossary target terms containing it are blanked, so 被保険者
  (insured) is not a hit for 保険者 (insurer). `glossary=` (the direction's whole
  glossary) is a required keyword so no caller can drop it;
  `tests/unit/test_nested_glossary_terms.py` checks every caller.
  `TermCheckDetail.containing` lists the terms blanked; terminology QA keeps them
  in `PairReport.containing_targets` (excluded from JSON) so the QA page marks agree.
- `output_check.py` — flags output that is probably not just a
  translation: much longer than the source needs (`MAX_LENGTH_RATIO` x the
  length expected from the profiles' `relative_length`, plus `LENGTH_SLACK`),
  or markdown the source lacks (looked for in the raw model answer, since
  reassembly flattens line breaks). It runs on every result and only adds
  warnings; the eval summary counts `EXTRA_TEXT_WARNINGS` as **Extra text**.
  Thresholds were tuned on the v0.2 local-vs-cloud run; re-check that run
  before changing them.
- `pipeline/segment_signals.py` (PAR-64) — `TranslationResult.segment_signals`:
  per segment, its own translation, a `TermReport` for the terms in *its* source
  (`stages.lookup_terms_by_segment`, checked on its translation), its best
  translation memory score and match count (`stages.retrieve_memory_detailed`;
  None when the memory feature is off, 0.0 when nothing passed `min_score`) and
  warnings (`NUMBERING_WARNING` on every segment when numbering broke, then no
  translation or term check; an audio block's transcription warning). No extra
  model call. The prompt, its memory examples and the document-level `terms`
  are unchanged (`tests/unit/test_segment_signals.py`); `check_output` stays
  document-level because its thresholds were tuned that way.
- `quality/` (PAR-45) — `estimator.py`: the `QualityEstimator` protocol
  (reference-free score 0..1 + reason per (source, translation) pair).
  `llm_judge.py`: `LLMJudgeEstimator`, one `ChatModel` call per translation with
  `src/parlance/prompts/judge.v1.md` (numbered pairs, "[n] score | reason"; a missing or
  out-of-range line gives None, never a guess). The pipeline runs it only when
  built with one (`Settings.quality_estimate` or `--quality-estimate`; the
  factory uses `judge_model`, default `llm_model`); off means no call and an
  identical result. Its usage is added to `result.usage` and kept in
  `quality_usage`; a failing judge only adds `QUALITY_ESTIMATE_FAILED_WARNING`.
  Segments without their own translation (numbering lost) are not sent. The
  PAR-65 spike (`docs/results/2026-11-10-qe-spike-oic-v0.2/`) chose the judge
  over COMET-QE (CometKiwi is non-commercial; torch-free core).
  `confidence.py` (PAR-66): `assess(signal, document_warnings, threshold)` is
  the only place a segment's `confidence`/`needs_review`/`reasons` are decided
  (the runner calls it for every segment and sets `result.review`). Hard rules
  (missed term, forbidden variant, a fact issue from `signal.facts`, segment
  warnings, `EXTRA_TEXT_WARNINGS`) give confidence 0. As for terms, a segment's
  missing or extra fact counts only if `result.facts` (the whole source against the
  whole output) has the same issue (PAR-160); otherwise the quality estimate or `NO_SIGNAL_CONFIDENCE`,
  raised (never lowered) by the best memory match. It is pure, so the eval can
  re-decide stored signals at other thresholds.
- `refine/` (PAR-154) — optional second pass: draft → MQM critique → refine.
  `critic.py` (PAR-164): `MqmCritic`, one `ChatModel` call per translation with
  `src/parlance/prompts/critique.v1.md` (pairs numbered by `llm_judge.format_pairs`; JSON
  `{"segments": [{"n", "errors": [{span, category, severity, explanation}]}]}`, categories
  accuracy/terminology/fluency/style, severities minor/major/critical; `critique.v2`, used
  by translation scoring only, adds `locale` and a `translationese` subtype, and
  `TEMPLATE_CATEGORIES` makes each version read only its own, so v1 parses as before
  PAR-194 and `MqmError.subtype` is left out of dumps when None). `parse_critique`
  never guesses: invalid JSON, the wrong shape or numbering other than 1..n once each keeps
  no annotations (`parsed=False`, `CRITIQUE_FAILED_WARNING`); an annotation whose span is
  not verbatim in **its own** segment's flattened draft, or with an unknown category or
  severity, is dropped and counted (`DROPPED_ANNOTATIONS_WARNING`). Glossary terms and
  `FactIssue`s go in the prompt as context only. The call's `Usage` is in
  `Critique.usage` for the caller to add up. `factory.build_critic` builds the critic's
  own chat model on `Settings.critic_model` (default Opus 5.5, unlike the default
  `llm_model`, so by default the translator does not critique its own draft; a configured
  `llm_model` or `@model` variant on the same model still can); it is not one of the pipeline's models, so
  `UnknownModelError` never applies to it.
  `refiner.py` (PAR-165): `Refiner.refine(chat, pairs, errors, ...)` sends only segments with
  an annotation at or above `min_severity` (`flagged`; "major" skips minor ones), numbered
  1..k, in one call to the chat model passed in (the request's translator) with
  `src/parlance/prompts/refine.v1.md`: source, the flattened draft the critic's spans were
  checked against, the errors, and the glossary and register sections worded as in
  `translate.v1.md` (`prompt_template.glossary_entries` is shared). Every other segment keeps
  its draft string byte for byte. `parse_numbered_output` maps answers back; broken
  numbering (`REFINE_NUMBERING_WARNING`) or a failed call (`REFINE_FAILED_WARNING`, error
  type only) keeps every draft, an empty answer keeps that segment's draft. The call's
  `Usage` is in `Refinement.usage`.
  Pipeline (PAR-166, `runner._second_pass`): with the `refine` feature the runner checks
  the draft, then critiques and refines it with the request's own chat model, then runs
  the term check, fact check, `check_output` (on a `[n] part` answer rebuilt from the final
  parts), segment signals and `assess` **again on the final text**, so flags describe the
  output. Scope (`TranslationRequest.refine_scope`, default `Settings.refine_scope`):
  `all` sends every segment and the quality estimate scores only the final text;
  `needs_review` scores and decides the draft first, sends only flagged segments (none →
  no extra call), keeps the draft's score for unrefined segments and re-scores refined
  ones. Without a quality estimate a segment has `NO_SIGNAL_CONFIDENCE` (0.5), below the
  default threshold, so `needs_review` refines nearly everything. The critic gets glossary
  terms only with the `glossary` feature, the refiner glossary and register only where the
  draft prompt had them, and each sent segment's fact issues. A rate limit from either
  call is raised as `ModelCallError` (the eval retries the item; a CLI/API request fails as
  on a draft 429); any other failure, an unusable critique or broken draft numbering keeps
  the draft with a **document** warning (`CRITIQUE_CALL_FAILED_WARNING`,
  `REFINE_SKIPPED_WARNING`...), which never flags a segment. A critic on the translator's
  own model is `REFINE_SAME_MODEL_WARNING`, not refused. Result: `SegmentSignals.critique`
  (None = not critiqued or unusable, `[]` = nothing found) and `.draft` (the replaced
  draft), and `TranslationResult.refine` (`RefineReport`: scope, severity floor, critic and
  template ids, draft text, counts, `critique_usage`/`refine_usage`, both in `usage`), set
  whenever the feature was on. `latency_ms` adds the critic and refine call times to the
  draft's (model time only, like the draft; the judge is not counted). The factory always
  builds the critic and refiner (no call until a request asks); the eval manifest's
  `refine` block records `pipeline.refine_info` plus the critic's endpoint and completion
  params, None when no variant used `refine`. `RefineReport.draft_flagged` is the draft's
  needs-review count, known only with scope `needs_review`. Measured in PAR-169
  (`docs/results/2026-11-26-refine-oic-v0.2/`): no significant gain at 1.5–4.2× cost, so
  **ADR 0012 keeps `refine` out of every mode and off by default**. Don't add it to `full`
  or change the default scope without re-measuring.
- `pipeline/shared_answers.py` (PAR-239) — `SharedAnswers`, a `ChatModel` wrapper that sends
  each distinct prompt once. `build_pipeline(share_answers=True)` puts it around every chat
  model it builds (translator, critic, meaning check, quality judge); only `eval
  --share-answers` asks for it, so that variants differing after the draft start from the same
  draft (`window` variants with such a pass cannot; the eval warns). Shared answers take no
  time, so `speed.untimed` and `tables.without_shared_times` leave the run's times out, also
  when reading a run written before they did.
- `naturalize/` (PAR-220, epic PAR-217) — optional pass after the draft (and after refine,
  when both are on): rewrite the target so it reads as if written natively for its genre,
  then keep each segment's rewrite only if accuracy still holds. Accuracy is protected by
  the gates, not by asking the model to be careful.
  `rewriter.py`: `Rewriter.rewrite`, one call with the request's own chat model and
  `src/parlance/prompts/naturalize.v2.md` (v1 has no examples section; it is kept for
  older runs). **The source is not in the prompt** (that is
  what pulls output toward the source's structure); only the numbered target drafts, the
  genre (`document_summary`, else with `language_pack` or `genre_rewrite` the request's genre key, else the
  domain: `runner._described_genre`, also for the meaning check), the register (with the `register` feature),
  the preceding target segments (with `window`) and, with `language_pack` (PAR-219), the
  target language's translationese pack (`profiles/translationese`: its patterns rendered,
  plus one native excerpt for the request's **genre key** (`TranslationRequest.genre`,
  PAR-234) or, with none given, its **domain**; never chosen by the free-text genre line,
  and none without either). A language with no pack gets the general categories
  only. The prompt names no language (a unit test checks it) and lists the general
  kinds of translationese. Everything stable per document is in the system message, first,
  for prompt caching. The answer is parsed strictly (a line outside the numbering is
  broken numbering); broken numbering, an empty answer or one saying a segment was
  merged keeps every draft with a warning; "(unchanged)"-style answers keep that draft.
  A rate limit is raised to the pipeline, which keeps the draft with
  `NATURALIZE_FAILED_WARNING` unless built with `naturalize_raises_rate_limits` (the
  eval, which retries the item); any other failure keeps the draft with a warning.
  `guard.py`: `check_rewrite` per rewritten segment, no model call. It runs the L1 gates
  (`scoring.gates.run_gates`) on source+draft and source+rewrite and rejects a gate that
  fails on the rewrite with evidence the draft did not have (evidence counted, so a
  second lost placeholder is new). Draft against rewrite directly, it rejects a negation
  added or dropped (`negation`), a length under half or well over the draft's
  (`length`), an expected term the draft hit that the rewrite loses by scoring's or the
  post-check's count (`terms`), and a new forbidden variant of any of the document's
  terms (`forbidden`). A rejected segment keeps its draft. A check that raises (no
  alignment for a looping rewrite) rejects with `guard_error`. The kept rewrites are
  then checked together on the whole text (`worse_gates` and `check_terms`); if that is
  worse than the drafts (a number the draft moved to a neighbouring segment, then lost)
  all are dropped (`document:<gate>` / `document:terms`).
  `meaning.py` (PAR-237): `MeaningChecker.check`, one call over the segments the per-segment
  guard accepted, with `src/parlance/prompts/meaning_check.v1.md` (names no language; a
  unit test checks it). It shows each segment's **source**, draft and rewrite, numbered,
  in segment order ("(text not shown)" between segments that are not neighbours), and asks
  only for a difference the rewrite has and the draft does not: `meaning:added`,
  `meaning:dropped`, `meaning:changed`. The last line per number counts (models correct
  themselves). A rejection spreads over its run of neighbouring accepted segments
  (`with_neighbours`, `meaning:neighbour`): a rewrite can move wording between fragments
  of one sentence. Fails closed: an unreadable answer or a failed call keeps every draft
  (`meaning_check_error`, `MEANING_CHECK_*_WARNING`), and so does a "same" with anything
  but punctuation after it on its own segment; a rate limit is raised as the rewriter's is.
  Its model is `Settings.naturalize_meaning_model` (Opus by default; empty = the request's
  own model; the local-model compose override blanks it). The factory builds the rewriter
  only when both templates exist, so a prompts folder without `meaning_check` refuses
  naturalize rather than keep rewrites unchecked; a pipeline built by hand without a
  checker skips it (`NaturalizeReport.meaning_check` stays None). Measured in
  `docs/results/2026-12-20-naturalize-meaning-check-oic-v0.3/`.
  Pipeline (`runner._naturalize_pass`): after refine, `naturalize` (generation span) then
  `naturalize_guard` (span: `_guard_segments`), then `naturalize_meaning` (generation span,
  stage `naturalize`), then a second `naturalize_guard` span (the whole-text check and the
  decisions, without text), then the post-checks, segment
  signals and `assess` run again on the final text; only accepted segments are re-scored
  by the quality estimate, and refine's critique and draft carry over. A draft that lost
  its numbering is not rewritten (`NATURALIZE_SKIPPED_WARNING`). `TranslationResult.naturalize`
  (`NaturalizeReport`): template, draft text, sent, rewritten, accepted, rejected,
  `rejection_reasons`, per-segment decisions (ids only), the call's usage (in `usage`), the
  meaning check's template, segments checked and usage (`meaning_*`, added to the result's
  `usage`) and,
  with `language_pack`, the pack's id (`th.v1@<hash>`), its review status, the genre entry used and
  whether a native excerpt was shown.
  Timing stage `naturalize`. Off (the default) means no call and a result identical to
  before (`tests/unit/test_naturalize_pipeline.py`). The factory builds the rewriter when the prompts folder has its template (a folder made
  before PAR-220 still builds; only `naturalize` requests are refused);
  the eval manifest's `naturalize` block is `pipeline.naturalize_info` (with the meaning
  check's template and model, "translator" for the request's own), plus `packs`
  (`profiles.translationese.packs_info`: id, version, review status, hash per language)
  when a variant used `language_pack`.
- `profiles/` — each language implements the `LanguageProfile` protocol
  (`profiles/base.py`): sentence splitting, tokenizing, normalizing, term
  patterns, registers, date formatting, DOCX fonts (`docx_fonts`), the OCR
  script (`ocr_script`), OCR repairs (`fix_ocr_text`: Thai turns a Latin `0`
  in a Thai number back into `๐`) and the closed-class words a term never starts or
  ends with (`function_words`, for glossary extraction; Thai leaves out ผู้/การ/ความ,
  which open terms). `profiles/registry.py` is the **only**
  place a language code is resolved. Never write `if lang == "th"` in core
  code; add behaviour to the profile instead (ADR 0004). Adding a protocol
  method means implementing it in every profile. Profiles: `th`, `en`, `ja`
  (PAR-72), `vi` (PAR-111).
  `profiles/translationese/` (PAR-219) holds the optional translationese packs, as data:
  `<code>.json` per language (only `th.json` so far), validated by `TranslationesePack`
  (pydantic, `extra="forbid"`) and read as UTF-8 by `load_pack(code)`, which returns None for
  a language with no file (the fallback; no protocol method, no code per language).
  `Category` holds the seven general kinds every language shares. A pattern maps to one
  kind and has avoid/prefer text, before/after pairs and an optional `regex`, matched on
  `normalize`d text (`pattern_counts`, `pattern_hits`); native excerpts carry domain,
  source URL, retrieval date and licence. `genres` (PAR-234) keys `GenreEntry` by genre: set
  phrases, digits, list-item ending and excerpts. `native_example_for(domain, genre)` picks
  the excerpt: a known genre's own, none for an unknown genre, by domain with no genre; it
  passes over one that `repeats` a text in `memory_exclude`. `native_examples_for` gives all
  of a genre's (same guard) and `GenreEntry.render` its set phrases: both reach a prompt only
  through `pipeline/genre_conventions.py` (PAR-235). There `conventions_for` chooses one
  `GenreText` per request in `prepare`, so `genre_conventions` and `genre_rewrite` always show
  the same data. The translate section is its own file, `genre_conventions.v1.md`, appended by
  `PromptBuilder` after the register (editing `translate.v*` would change their ids); the
  template id is then `translate.v3@…+genre_conventions.v1@…`, in reports and manifests too
  only when a request was shown the section (`prompt_template_id_for`); eval resolves every
  template id before its first call, so a missing file costs nothing. `genre_rewrite` uses
  `naturalize.v3.md`, where the general list is a section that set phrases replace; every
  other naturalize request stays on v2. The digits and list-item ending are applied
  by `pipeline/locale_formatting.py` (PAR-236): `prepare` builds a `LocaleFormatter` when the
  feature is on and the entry has formatting, and the runner applies it to every answer as it
  arrives (`_formatted` for the draft, `_formatted_changes` for refined segments and
  rewrites), so all checks and the naturalize guard read formatted text and a rewrite that
  only undoes the formatting is no rewrite. It skips `format_gate.protected_spans`, its own
  wider URL, placeholder and code patterns, and digits that touch a Latin letter, because the
  facts and identifiers gates fold digits and cannot see a damaged code. Protected spans are
  worked out on all segments together (`format_parts`), since code can span several.
  `term_checker.matchable` folds digits, so terms with a year still match. A pack
  with no `genres` hashes as before they existed (`sha256`), so older pack ids stay valid. A pack is `unreviewed` until a native speaker's
  name and date are set, then `self-reviewed` (someone who works on the project; `th.v3`) or
  `reviewed` (independent); reports carry the status. `ja.py` matches terms as substrings of NFKC text (PAR-71 measured
  tokenizers and chose none), with optional ・ and a layout space between
  characters and a small table of kanji/kana spellings (填補/てん補); NFKC can
  change a text's length (㈱), and the QA page then shows it unmarked.
  `tokenize`/`line_breaks` use runs of one script, no dictionary. Dates:
  `ja-JP` → 2026年11月10日, `ja-JP-u-ca-japanese` → 令和8年11月10日.
  `vi.py` matches whole syllable sequences (no word segmenter, PAR-71) and
  `normalize` puts oa/oe/uy tone marks on the first vowel (hoà → hòa, khoẻ →
  khỏe; not after q, not before a final consonant), keeping the length. Dates:
  ngày 05 tháng 02 năm 2026 (zero before days 1-9 and months 1-2, Decree
  30/2020/NĐ-CP).
  `find_facts` (PAR-158) describes how the language writes numbers, amounts,
  percentages, IDs, dates and times as data (`profiles/facts.py: FactRules`: currency,
  percent and scale words, month names, date templates, eras, `DateCalendar` (Thai dates
  are BE; a CE year gets a calendar note), `OtherCalendarYears` (a 2400-2700 year may be
  BE, in Thai and in English dates), spelled-out numbers (`NumeralWords`: Thai สองแสน,
  kanji 千九百九十二, English, Vietnamese), word boundaries, 12/24-hour clock) and calls the
  shared `find_facts`. Keys are language-neutral (`("n", "200000")`, `("d", "1992-04-14")`).
  `prepare` folds Thai and full-width digits one for one, never NFKC (it decomposes ำ).
  For translation scoring only (PAR-191), `FactRules.clause_patterns`/`clause_list` and
  `kept_words` feed a separate `find_references` (`LanguageProfile.find_references`), and
  `LanguageProfile.negations()` gives negation patterns; neither changes `find_facts`, so
  the fact check, the needs-review flag and the committed fact-check run are untouched.
- `glossary/` — CSV importer, matcher (normalized match + rapidfuzz) and
  repositories (`PostgresGlossaryRepository`, `InMemoryGlossaryRepository`).
  Thai terms are matched on normalized text, not tokens. `extraction.py` (PAR-68):
  `extract_candidates` proposes term pairs from aligned pairs of one direction, offline
  and deterministic. N-grams of profile tokens on normalized text (surface = the
  normalized slice, so no joiner per language), edges cut at `function_words`,
  inflections folded with `term_pattern`, fragments dropped when every occurrence is
  inside one longer candidate, pairing by Dice with competitive linking (each source
  and target term used once, ties to the longer term), ranked by dice² · log2(1 +
  pair_count). `source_count`/`pair_count` and examples come from `term_pattern` on
  normalized text, so they equal what the matcher and `check_terms` report.
  `candidates.py` + `cli.py` (PAR-69): `parlance glossary extract` reads a translation
  memory file (opposite-direction rows flipped, other pairs/domains counted and left
  out), skips terms already in `--glossary-csv`, gives a conflict the existing
  `term_id` and writes the candidates CSV (glossary columns + `decision` + evidence).
  `importer.read_glossary_csv` is the review guard: with a `decision` column only
  `accept` rows load and an undecided row fails the file; every `--glossary-csv` and
  `glossary import` goes through it, so the output must be reviewed by a person before
  import. Files only, no database or model; the command prints counts, never customer
  text.
  `extraction_eval.py` (PAR-70): `parlance glossary measure-extraction` measures recall
  at k on the public glossaries and precision from committed labels; results in
  `docs/results/2026-11-25-glossary-extraction-public/` (no `manifest.json`), re-checked
  by `tests/unit/test_glossary_extraction_results.py`. A change to the extractor or a
  profile's `tokenize`/`function_words` changes those numbers: rerun it, relabel any new
  top-50 candidates, and say so in the results.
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
  `SegmentTranslator` (Google Translate v2, DeepL `deepl.py`, PAR-203) protocols. A
  translator that does not offer a language pair raises `UnsupportedDirectionError` (a
  `RequestError`) before any call; the pipeline passes it through unwrapped and eval marks
  the item `unsupported`, counted apart from errors. `local.py` holds facts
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
  own stages on the source (`PlainTextSource` → `segmentation.segment` →
  `GlossaryMatcher` per segment, first occurrence wins, as
  `stages.lookup_terms`) and `glossary/term_checker.check_terms_detailed` on
  the target, so a `PairReport.report` equals `TranslationResult.terms` for
  the same target text (`tests/unit/test_terminology_qa.py` checks this). Keep
  the two paths shared: `check_terms` is `check_terms_detailed(...).report`.
  A checker caches glossary terms and the matcher per (direction, domain), so
  use one per request or batch. Finding offsets are into the normalized
  segment text. `batch_file.py` reads CSV/JSONL pairs (all rows validated
  before any check), `summary.py` aggregates with `translation_metrics`
  (micro-averaged), `commands/terminology_qa.py` is `parlance qa`. `POST /qa` (one pair, or
  `{"pairs": [...]}` up to `MAX_QA_PAIRS`) goes through
  `api/dependencies.py: get_glossary` + `qa_or_http_error` (422 unknown
  language, 503 database, error type logged only); a UI page must use the same.
  The committed demo (`docs/results/2026-11-09-terminology-qa-v0.2-references/`,
  PAR-41) has no `manifest.json`, so `RunStore` does not list it as an eval
  run; `tests/unit/test_terminology_qa_demo.py` checks it matches a fresh run,
  so regenerate it (command in `docs/results.md`, "Terminology QA on the human references") after changing the matcher,
  post-check or public glossary.
- `fact_check/` (PAR-156) — compares the facts of a source and its translation with no
  model call. The report's models (`FactReport`, `FactIssue`, `FactMention`) are in
  `models.py`, since `TranslationResult` carries them. `check.py: check_facts` runs each side's `find_facts` and compares distinct
  values (a changed digit is one missing and one extra), plus currency and calendar
  issues. A soft fact (a spelled-out number that may be a word: "one of", 一定) only
  excuses; a date matches only a date (a bare year cannot excuse a dropped day), but a
  number may match a date's year. `batch.py` (PAR-161) checks existing pairs for
  `parlance facts`: it reads the terminology QA pairs format (`batch_file.read_pairs_file`,
  domain ignored) and keys results by the same `lang_pair` as `qa`. `measurement.py`
  (PAR-159, `parlance eval-facts`) counts false positives on the public references and
  seeded errors caught; its committed run is `docs/results/2026-11-25-fact-check-public/`.
  Callers: the needs-review flag (`quality/confidence.py`, via `SegmentSignals.facts` and
  `TranslationResult.facts`) and the `/ui/review` page. `markdown_translation.missing_facts`
  is a separate, older check that stays separate on purpose: it decides which README
  prose is kept out or flagged, and the committed README records depend on its exact
  behaviour, so switching it to `check_facts` would change those records.
- `scoring/` (PAR-188, ADR 0014) — scores a translation someone else made; measures
  only, never changes a prompt, model, weight or translation. `Scorer.score(ScoringRequest)
  -> DocumentScorecard` (`scorer.py`), back-ends injected (glossary, critic, metrics,
  tracer); `factory.build_scorer` wires them from `Settings`.
  - `alignment.py`: both texts through `PlainTextSource` -> `segmentation.segment`, then a
    Gale–Church DP (1:1, 1:0, 0:1, 2:2, n:1/1:n up to 6; length scaled by
    `relative_length`; `find_facts` keys as anchors; paragraphs as anchors when both sides
    have as many). 0:1 beads join a neighbour. `scoring_units` merges the translation's
    and a reference's groups where they differ. Calibrated on the public references; a
    bead cost change needs that check again (ADR 0014).
  - `gates.py` (L1, critical): facts (`check_facts` per unit, a unit's missing/extra value
    counting only if the document has it too, plus a date year copied from the other
    calendar), negation (`LanguageProfile.negations`: group `neg` a negation, `weak` a
    word that renders one, counted on the translation's side only; neighbours' real
    negations count), identifiers (`LanguageProfile.find_references`: clause references
    and, in th/ja sources, Latin-script names), omission (a 1:0 group fails only when a
    short paragraph/document or a lost fact confirms it), format (`format_gate.py`:
    placeholders, tags, emphasis, code, link URLs, Markdown tables).
  - `terminology.py` (L2): the expected terms are the request's `expected_terms` labels
    when it has them (eval items), else the glossary terms `TerminologyChecker` finds in
    the source (PAR-225). Adherence per unit and document with `check_terms_detailed`,
    except that a longer glossary term the source lacks, whose source term contains the
    expected one, is not blanked (`renders_shorter`), so it can exceed QA's `PairReport`;
    consistency over the expected terms and the whole text with `glossary/consistency.py`
    (shared with `eval/consistency.py`, PAR-176).
  - `metrics.py` (L3): `QualityMetric` protocol; chrF, and COMET / COMET-QE
    (`wmt22-comet-da` / `wmt20-comet-qe-da`, not CometKiwi) with the `comet` extra, loaded
    lazily once per process (`translation_metrics.comet_predict`), x100 and clamped.
  - `mqm.py` (L4): `critique.v2` annotations -> MQM = max(0, 100 − penalty x 100 / target
    words), `translationese_count`. `parsed=False` is None, never 100.
  - `aggregate.py`: fixed weights, a missing layer's weight spread in proportion, document
    = source-word-weighted mean of segments, a failed gate caps at `scoring_critical_cap`.
  - `storage.py`: `scorecard_row`/`error_rows` are the only path to the `scorecard` and
    `scorecard_error` tables (migration 0005): scores and metadata, **no customer text**
    (`tests/unit/test_scorecard_tables.py` fails on a `Text` column).
  - Fixtures: `tests/fixtures/scoring/pairs.jsonl` with each pair's expected outcome.
  - Eval runs are scored afterwards, never inside `eval` (PAR-201): `eval/scorecard.py`
    sends each (item, variant) output through the `Scorer` unchanged
    (`build_scorer(settings, glossary=<the run's glossary>)`) and writes text-free
    `ItemScores` rows (`scorecards.jsonl`) and per-(variant, direction) `ScoreSummary`
    (`scorecard.json`). Run-level numbers are plain means over scored items, so runs pair
    item by item; MQM error rates are per 500 English-side words (source of en→x,
    reference of x→en). `eval/experiments.py` maps a scored run to `experiment` /
    `experiment_score` / `experiment_speed` rows (migrations 0006-0008, 0010, the
    naturalize stage time, PAR-220, and 0011, longer labels; no `Text` column or string
    over 128, but 256 for variant labels, `tests/unit/test_experiments.py`); `experiments show` diffs
    `CONFIG_FIELDS` (`concurrency` and `measured_on` included). `experiment_score`'s cost
    is `judge_cost_usd` (the critic's); the translation's is `experiment_speed`'s.
    Judge repeats (PAR-202): `score_run(repeats=N)` calls `Scorer.score` N times with
    `cached_metrics` (the metric runs once) and `averaged` takes the mean MQM / overall /
    error counts with their `Spread`. `eval/run_compare.py` pairs two scored runs by item
    id (refusing another dataset sha256 or item set) and reuses
    `significance.bootstrap_interval` / `randomization_p_value` on per-item statistics
    (`Stats` may be float); 0-100 metrics below the noise threshold are marked noise.
    `eval/gate.py` (PAR-211) keeps one `AcceptedRun` per dataset sha256 in the committed
    `docs/results/accepted-runs.json` (per-item `ItemScores`, no text) and fails a run on a
    new gate failure per item or an overall drop beyond noise per direction
    (`run_compare`); other items, or a run scored differently (`gate.SCORING_FIELDS`, also
    an `eval-compare` warning), are refused. `score_run` keeps a failing repeat or item
    out of the mean (`failed_repeats`, unscored with a text-free reason) instead of
    raising, and `averaged` takes overall over the judged repeats. `eval-score` checks the
    glossary hash (`scorecard.run_glossary`, shared with eval). Experiments are keyed by
    `experiments.recorded_run_id` (the manifest's `run_id`), never the folder name.
    `eval/judge_calibration.py` (PAR-205) calibrates L4 against a reviewer, offline: a
    seeded sample of a scored run (focus variant plus others, no item twice), a blind CSV
    sheet, and grades in critique.v2's categories and severities. Committed:
    `sample.json` and `annotations.jsonl`, ids and numbers only. The report is
    per segment: Spearman of MQM (reviewer MQM by `scoring.mqm`'s formula and word count),
    precision and recall of major/critical, and κ on the worst severity. The judge's
    severity comes from mean counts over repeats ≥ 0.5 (`judge_worst_severity`). It also
    gives the no-edits rate with a Wilson interval. CLI: `eval/judge_calibration_cli.py`.
    `eval/weight_review.py` (PAR-210, `judge-calibration weights`) recomputes the sampled
    segments' overall score under fixed alternative weightings, through
    `aggregate.segment_overall` on item-level layers, and compares each with the
    reviewer's MQM: ρ, the paired gain over the default, and AUC of accept.
    `eval/naturalness.py` (PAR-218, `eval-naturalness` in `naturalness_cli.py`) is the
    pairwise "reads more native" judge: every `prompts/naturalness.v*.md` must name no
    language and hold only Latin letters (`tests/unit/test_naturalness.py`). v1 is the
    default; neither v1 nor v2 is trusted for en→th (PAR-232). Order per (seed, item,
    repeat), item score = B's share (tie 0.5), win rate with `score_interval` and a
    randomization p against "no preference"; identical texts tie with no call; `--flatten-lines`
    (`layout`) judges one-line texts so layout cannot decide; `--pair` (PAR-231) judges one
    direction, named in the report (`pair`) and its file stem. Reports go
    to `<run>/naturalness/` (ids and numbers, no text or reasons) and into
    `experiment_naturalness` (migration 0009) via `experiments record`; `eval-compare`
    prints those judging B against A (`find_reports`, every direction or one). Both read
    a direction from the newest report that has it (`newest_per_direction`), so a later
    `--pair` report replaces that direction of an earlier full one, never adds a row.
    `eval/pattern_rate.py` (PAR-219, deferred from PAR-218): offline, after the judge,
    `eval-naturalness` also counts the target pack's regex patterns on A and B per 1,000
    English-side words (`scorecard.english_words`), only for directions whose target has
    a pack and only on items with both texts. Written to `<run>/naturalness/patterns/`
    (ids and counts), which `load_reports` (`naturalness/*.json`) does not read, so it
    is not in the experiment record (no migration).
- `sources/` — adapters that turn input (plain text, PDF via Docling or
  PyMuPDF fallback, DOCX via python-docx) into `Document` blocks.
  `segmentation.py: segment` splits a `Document` into sentence `Segment`s with the
  source profile: the pipeline's first stage, also used by terminology QA, translation
  scoring and the QA page, so they all see the same segments. `text.py`: `clean_text` and
  `join_lines` (wrapped lines into running text, no space inside Thai words), shared by
  `ocr.py` and the corpus builder.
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
  `markdown.py` (PAR-121): `MarkdownSource` / `parse_markdown` split Markdown into
  prose slots (heading text, paragraphs, list item and blockquote text, table cells)
  and a skeleton kept byte for byte (fences incl. mermaid, HTML blocks and comments,
  link definitions, markers, pipes, the separator row). Inline structure (code spans,
  `[`/`](url)` of links and images, autolinks, bare URLs, inline HTML) becomes
  `{{n}}` tokens, so only prose reaches the model; emphasis stays in the text, so
  `check_output` sees the same markdown on both sides. `restore` refuses a translation
  that loses, repeats or invents a token (`MarkdownTokenError`); the caller keeps the
  source. A slot rendered with its own text gives its raw source back, so rendering an
  untranslated document returns the file unchanged
  (`tests/unit/test_markdown_source.py` checks README and `docs/*.md`). Tokens never use
  `[` (the prompt's `[n]` numbering). Line based GFM subset, not full CommonMark.
  `audio.py` (PAR-90): `AudioSource` turns audio, or video via ffmpeg
  (`ffmpeg_extract_audio`, injectable), into one `caption` block per
  `TranscriptSegment`, times in `metadata["start"]`/`["end"]` (seconds, 3
  decimals as text; read them with `block_times`). A segment the transcriber
  distrusts carries `metadata["transcription_warning"]`. `Transcriber` is the
  protocol; `FasterWhisperTranscriber` (`audio` extra, imported lazily) runs
  with VAD and `condition_on_previous_text=False`, flags compression ratio over
  2.6 as repeated text (2.4 flags correct Thai), and serialises decoding with a lock. Its model per
  language is the profile's `speech_to_text_model` unless
  `Settings.speech_to_text_models` overrides it (PAR-89 chose the defaults);
  with `speech_to_text_models_dir` set it loads only local copies
  (`parlance download-speech-models`), and a missing one is `SpeechModelMissingError`.
  `media_duration` reads the length from the header (stdlib `wave` for PCM WAV, PyAV
  otherwise, lazily); `AudioSource(max_seconds=...)` raises `RecordingTooLongError`
  before extracting or transcribing (PAR-152). Tests use `FakeTranscriber`
  (`tests/fakes.py`) and `tests/fixtures/audio/` (synthetic tones, built by its
  `build_fixtures.py`); real ffmpeg/Whisper checks are
  `tests/integration/test_audio_smoke.py` (`-m audio`).
- `documents/` — whole-document translation (PAR-75). `translate.py:
  translate_document` runs one `TranslationPipeline.translate` per block (with
  `only`, just those block indices; the others come back `skipped` but still give
  context)
  (a one-block `Source`, so segments keep kind and heading path), with the
  heading path and the previous block's source text as `context_before`
  (used only with the `context` feature). Documents default to the `document` mode
  (ADR 0013).
  - With `summary` or `defined_terms`, `pipeline.document_context` runs once on
    `document_text(document)`, after asking `stop`, and every block's request gets the
    result. Its cost is in the report (`build_report(document_usage=...)`), and a failure
    only adds `DocumentReport.document_warnings`.
  - With `window`, the blocks run **sequentially** whatever `concurrency` says. The
    preceding targets are this run's translated outputs, or `existing[i]` for a block
    skipped by `only` (the README publisher passes its kept segments). A failed block
    gives none.
  Request errors (mode, language, register, model) are checked once up front
  and fail the document; only `ModelCallError` fails a block, which keeps its
  source text. `stop` (PAR-151) is asked before each block's call; once True no further
  block starts and `DocumentCancelledError` is raised (`translate_file(progress=...)`
  passes a `DocumentProgress`'s `started`/`block_done`/`should_stop`;
  `document_or_http_error` re-raises the cancel, never a 500; the JSON API passes none). Blocks with no letters (amounts, Thai digits, codes) are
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
- `markdown_translation/` (PAR-121) — generated, reviewable translations of a
  Markdown file (`parlance markdown ...`; the README's th/ja/vi). `record.py`: one
  `TranslationRecord` JSON per language (source content hash with the switcher region
  excluded, source commit, model, date, every segment's source / machine output /
  translation / review status, each run's tokens and cost). `publish.py:
  translate_markdown` sends the slots plus the banner's sentences (one per review state,
  fields as tokens) through `translate_document(..., only=...)`: a segment already in
  the record with the same source is reused with no call and keeps its status, so only
  changed prose is paid for and needs review; a token mismatch or changed numbers
  (`missing_facts`) is kept out or flagged. `render_all` writes every page **from the
  records** (header, banner, switcher, body) and the switcher into the source between
  its markers; the banner's state comes from `TranslationRecord.review_state`
  (reviewed only when every segment is approved or corrected), never from hand-written
  text. `git_commit` refuses a source whose content differs from HEAD's. `review.py`:
  sheet in the `review import` format, read by `review_file.read_review_file` and
  validated by `review.review_entry`; a row whose machine output no longer matches the
  record is rejected; `memory_rows` writes reviewed body segments as origin `public`
  memory. `tests/unit/test_readme_translations.py` checks the committed pages.
- `subtitles/` (PAR-91) — `translate.py: translate_captions` sends caption
  blocks in windows of `WINDOW_CUES` per `TranslationPipeline.translate` call
  (neighbouring cues are context in every mode; `full` also gets the previous
  `CONTEXT_CUES` as `context_before`; `on_window(so_far, total)` and `stop` serve the
  UI's progress and cancel) and splits the window's text back per cue
  on `stages.PARAGRAPH_SEPARATOR`. That relies on `stages.assemble` giving one
  chunk per block (`test_assemble_keeps_one_chunk_per_block`); keep it so. The
  split is used only without `NUMBERING_WARNING` and with one chunk per cue;
  otherwise the window is retried cue by cue, and a cue whose call fails keeps
  its source text with a "not translated" warning. Text never moves to another
  cue's times; cues are never split or merged. `formats.py`: times are integer
  milliseconds (`parse_seconds` uses `Decimal`), `to_srt`/`to_vtt`/
  `to_transcript`, `parse_subtitles` (for tests and checks). Lines wrap at the
  target profile's `line_breaks` within `subtitle_line_length` visible
  characters (`visible_width` skips Thai vowel and tone marks); a cue needing
  more than two lines is flagged in the transcript, not split. `service.py:
  translate_media` (PAR-152) is the **only** entry point for a recording: `parlance
  translate-media` and the UI's audio and video page both call it (the UI through
  `api/dependencies.py: media_or_http_error`). It checks the type and size
  (`MediaLimits` from `PARLANCE_MEDIA_*`), validates the request, measures the length,
  transcribes and translates, and returns a `MediaTranslation` whose `checks` (per cue,
  `cue_warnings`, line count included) define "cues to check" for both. `output_name`
  names the files (`<stem>.<code>.srt`). Errors are `MediaSourceError` subclasses with no
  customer text: 415 type, 413 size or length, 503 no `audio` extra / speech model /
  ffmpeg, 422 no speech or unreadable audio; `media_or_http_error` catches each subclass
  before the base class. CLI: `parlance translate-media` and `download-speech-models`
  (`subtitles/cli.py`).
- `eval/` — dataset loading, runner and report writing to `runs/<timestamp>/`. The
  metrics (chrF, terminology accuracy, optional COMET) are `translation_metrics.py`,
  shared with translation scoring and terminology QA. `significance.py`
  pairs items both modes translated and computes bootstrap intervals and
  approximate-randomization p-values (Holm-corrected) from per-item
  sufficient statistics, so corpus chrF is recomputed per resample (ADR 0006).
  `tables.py` builds the summary rows (`summarize`) and every results table as
  `Table` cells; `report.py` renders them as summary.md and writes the run's files
  (`write_run`, `comparisons.json`, `speed.json`) and re-exports the table names.
  `speed.py` (PAR-229) turns `ItemResult`s into text-free `SpeedRow`s per (variant,
  direction): `ItemResult.elapsed_ms` (the counting attempt, document context included),
  `retry_ms` (rate-limited attempts and backoff), `document_context_ms` (the context calls
  the item made itself, on any attempt; a cache hit or a wait for another item's call is
  0 and not in `elapsed_ms`, so it does not grow with `--concurrency`) and
  `document_context_calls` (on the charged item, the calls that made its document's
  context; on any item, the failed requests it sent: they are not cached). Each
  `DocumentSummary`/`DefinedTerms` carries `calls` (kept on a cache hit) and `elapsed_ms`
  (0 on a hit) and `result.timings`. It imports `ItemResult` and `Table` lazily, so
  `experiments` reads speed.json without loading the pipeline. `run_speed` reads
  speed.json or rebuilds it from results.jsonl (`eval-speed`); `machine_info()` goes in the
  manifest. `speed_compare.py` is `eval-compare`'s run-level speed table with the 25%
  guardrail (no significance test). Speed never enters `ItemScores` or `ScoreSummary`.
  PAR-168: `eval
  --compare A:B` (labels, modes or feature sets; every `:` split point is tried because
  model names contain `:`) plus each `refine` variant against the same features without
  `refine` (PAR-221: each `naturalize` variant without `naturalize`, each `language_pack`
  variant without `language_pack`; never pack against no naturalize; PAR-235, PAR-236: each
  `genre_conventions`, `genre_rewrite` or `locale_formatting` variant without it) go in
  `manifest["compare"]`; `comparison_table` (table `comparison`, its own Holm
  family) shows Δ chrF and Δ term accuracy paired, and Δ cost and latency **per segment**
  from the rows (`SummaryRow.segments`, None in older manifests). `refine_counts` (critiqued,
  MQM annotations by category and severity, segments changed, fallbacks from
  `REFINE_FALLBACK_WARNINGS`, `RefineReport.draft_flagged` → final flagged) is stored as
  `manifest["refine_counts"]`; `naturalize_counts` (PAR-220: sent, rewritten, accepted,
  rejected, rejection reasons summed per reason, the rewrite calls' cost with
  `unpriced_calls` for "unknown"; PAR-237: `meaning_checked` and the meaning check's cost,
  `meaning_cost_usd` / `meaning_unpriced_calls`) as `manifest["naturalize_counts"]`. The tables render
  from manifest + comparisons.json only, so
  summary.md and `/ui/results` agree; none appears when empty. Resampling is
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
  (as `GoogleTranslateError` and `DeepLError` do; DeepL's 456, quota used up, is not
  retried).
  **Document context (PAR-176, `document_state.py`).**
  - `EvalDocuments` orders each (`doc_id`, direction) by the **full** test set's line
    order, so `--limit` keeps the neighbours.
  - `window` variants run as one chain per (variant, document, direction), in order,
    and the chains run in parallel; results still never depend on `concurrency`.
    Preceding targets are earlier outputs of the chain, never references.
  - The summary and defined terms come from `pipeline.document_context`. Their
    `call_usage` is charged to the first item of each (variant, document, direction)
    in item order (`charged_items`), so every variant pays for its own.
  - `check_window_allowed` refuses `window` on a `.s`/`.m` subset or a tuning/held-out set (`subset_info`) and on
    test sets whose `sources.json` format has no document order
    (`has_document_context`, e.g. FLEURS).
  - The manifest records `document_context`: template, window size, the cost rule,
    each document's summary and defined terms.
  - `consistency.py` scores every run: per glossary or defined term found in two or
    more items of a document, the rendering each output uses; stored as
    `manifest["consistency"]` and rendered by `render_consistency`. The candidate and
    rendering helpers live in `glossary/consistency.py`, shared with translation scoring.
  `flagging.py` (PAR-67): how well the needs-review flag finds bad items. Unit is
  the eval item (flagged if any segment needs review); bad = sentence chrF below
  `BAD_CHRF_BELOW` or a labelled term missed/forbidden, reported apart (the term
  cause overlaps a hard rule). Decisions are re-made from stored
  `segment_signals` with `quality.confidence.assess`, per threshold, pair and
  configuration (signals only / + quality estimate), so `write_run` adds the
  table to summary.md and `manifest["flagging"]`, and `parlance eval-flagging`
  recomputes it offline (with `--tune-set` to choose a threshold on some items
  and report it on the rest). `quality_coverage` counts segments the judge
  actually scored; an unscored one is "no signal" and gets flagged.
  `speech.py` (PAR-92, `parlance speech-eval run`) measures transcription and
  translation apart: CER/WER of the model transcript against the human one
  (`transcription_errors`: source profile `normalize`, punctuation removed, CER
  without spaces, WER on the profile tokenizer, micro-averaged), then chrF of
  the human transcript's and the model transcript's translations against the
  same reference. Both go through `translate_captions` with one request, so the
  chrF gap is what transcription costs. It writes `results.jsonl`, `run.json`
  and `summary.md` but no `manifest.json`, so `RunStore` and the UI never list
  it as a text eval. `speech_sample.py` (`speech-eval prepare`) draws the
  FLEURS sample (pinned dataset commit, test split, seeded) and downloads and
  checksums its audio into `data/raw/fleurs/`.
- `corpus/` — builds public test sets (ADR 0007): `manifest.py`
  (`sources.json`: URL, sha256, licence, split, extraction filters,
  `exclude_units`, optional dataset `review`), `download.py`, `extraction.py` (PDF spans filtered by
  size/colour; `extraction_problems` flags garbled Thai), `alignment.py`
  (number-based clause/section alignment; `FORMATS` are document-genre
  markers, not language behaviour), `interleaved.py` (PAR-73: format `jlt`, a
  publisher-paired file with the two languages on alternating lines; one file
  per document with `alternates_with`, units from the English article numbering,
  headings dropped, an odd line count is an error, length check scaled by the
  profiles' `relative_length`; `articles` keeps a range), `sentence_pairs.py`
  (PAR-112: format `fleurs`, one file per language joined on the sentence id;
  items get no `context_before`, the sentences are unrelated), `build.py` (test items in both
  directions, memory from `memory` documents only, leakage filter; expected
  terms labelled with the eval's own post-check, so nested terms count as in
  eval) and
  `review.py` (review sheet round trip, Cohen's kappa) and `subset.py` (S/M
  test sets: seeded, stratified by direction, document, expected terms and
  translation memory match, each inside the next; `subset_info()` lets the
  eval manifest and summary name the subset) and `split.py` (PAR-199: tuning set
  from M and held-out set from the full set minus M, 50/25 per direction, stratified
  within each direction; the held-out pool drops M items' mirrored twins by base id and
  any item sharing M's text; `split.json` records ids, seed and hashes, and
  `subset_info()` falls back to it). Memory matches come from
  `TranslationPipeline.prepare` with the eval's own request
  (`eval/runner.py: eval_request`), so they are what a run retrieves. CLI:
  `parlance dataset ...` in `corpus/cli.py`.
- `config.py` — `Settings` from env/`.env`, prefix `PARLANCE_` (see
  `.env.example`). Default model is a LiteLLM model string. Secrets (`database_url`,
  which carries the password, `database_password`, `google_translate_api_key`,
  `deepl_api_key`, `langfuse_secret_key`) are `SecretStr`, so `repr`/`model_dump` show `**********`;
  call `.get_secret_value()` only at the point of use (PAR-141). A blank key is None.
  The Google key goes in the `X-goog-api-key` header and the DeepL key in
  `Authorization: DeepL-Auth-Key`, never a URL (URLs get logged). An eval manifest records
  each machine translator's model and endpoint host only (`machine_translators`).
  `database_connect_timeout_seconds` (default 3, libpq `connect_timeout` in
  `db.get_engine`) makes a down database fail in seconds (PAR-149).
  `runs_dir` (`runs`) and `results_dir` (`docs/results`) are working directories,
  relative to the current directory unless absolute: a checkout's root in development,
  `/app` in the Docker image, wherever the command runs for an installed wheel (PAR-145).
  `PROJECT_ROOT` is the repository root in a checkout and is used only by checkout
  tooling (tests, `dataset`, `markdown`, `speech-eval` paths under `data/`).
- `cli.py` — the `parlance` Typer app: defines `translate`, `ui` and `serve` and registers
  every other command, in the order `parlance --help` lists them (commands, then groups).
  Each command group lives next to its feature: `glossary/cli.py`, `documents/cli.py`
  (`translate-document`, `download-ocr-models`), `eval/cli.py` (`eval`, `eval-write-back`,
  `eval-flagging`), `eval/scoring_cli.py` (`eval-score`, `eval-compare`, `eval-accept`,
  `eval-gate`), `eval/experiments_cli.py` (`experiments`),
  `eval/judge_calibration_cli.py` (`judge-calibration`),
  `eval/speech_cli.py`, `subtitles/cli.py`, `corpus/cli.py`,
  `fact_check/cli.py` (`facts`, `eval-facts`), `markdown_translation/cli.py`. A stage
  package's command group may not build the pipeline (`pipeline.factory` is a layer above
  it), so the ones that do live in `commands/` (PAR-240): `commands/terminology_qa.py`
  (`qa`), `commands/translation_memory.py` (`memory import`, `review`) and
  `commands/demo.py` (`demo seed`, PAR-117: glossary and memory for `docs/demo.md`). `cli_common.py` holds the shared options and helpers
  (`build_or_exit`, `new_run_dir`, `flushing_traces`...) and imports no command module.
  Tests patch a name where the command looks it up (e.g. `parlance.eval.cli.get_settings`).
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
  tokens split out of `input`) and our cost. With the `refine` feature (PAR-167) the
  critic's call is a `critique` generation and the refiner's a `refine` generation, each
  with its own model, tokens and cost, then a second `post_check`; `refine` is opened only
  when a segment is at or above the severity floor (no call, no span). Their attributes are
  counts (segments sent, `annotations_by_category`/`_by_severity`, `segments_flagged`,
  `segments_changed`), `parsed`, warning constants and an error type; the drafts, MQM spans,
  explanations and refined text go only through `record_content`. `run_eval(tracer=, run_id=)`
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
- `otel_tracer.py` — `OtelTracer` (PAR-216, `otel` extra): the same `Tracer` protocol on an
  OpenTelemetry `TracerProvider`, chosen by `build_tracer` when
  `Settings.otel_traces_endpoint` is set (`OTEL_EXPORTER_OTLP_ENDPOINT`/`_TRACES_ENDPOINT`,
  off with `OTEL_SDK_DISABLED`). The Langfuse keys and an endpoint together raise
  `TracingConfigError`. Span kwargs become `parlance.*` attributes, and each stage gets
  `parlance.stage` from `stage_timing.STAGE_OF_SPAN` (a span's own `stage=` wins: the
  scorer's critique is `judge`). A model call adds `gen_ai.*` usage attributes and
  `parlance.cost_usd`.
  - **No text, whatever `PARLANCE_TRACE_CONTENT` says.** `record_content` is a no-op, and a
    failing span records only its exception type: `record_exception=False`, so no event
    carries the message or stack.
  - **Scrubbed on export (`otel_scrub.py`, imports the SDK).** The instrumented libraries
    keep their defaults: psycopg (dbapi) and the ASGI server spans record an `exception`
    event and a status description with the message (a Postgres error echoes the row),
    and server spans record the caller's address, User-Agent and Host.
    `ScrubbingSpanExporter` wraps the OTLP exporter: it drops `exception` events, keeps the
    type only in an ERROR status, drops `DROPPED_ATTRIBUTES` and strips URL queries and
    user names. New instrumentation needs no hook of its own, but check its attributes.
  - **Process-wide state.** `otlp_provider` (cached) builds the provider (batched
    OTLP/HTTP through the scrubbing exporter, export timeout 2 s), sets it global and
    instruments httpx (`strip_query` drops the URL query: API keys) and psycopg (no
    parameters). psycopg is traced from the next connection on, so `instrument_clients`
    disposes the engine's pool (`drop_pooled_connections`): eval and eval-score read the
    glossary before they build the tracer.
  - **Imports.** `otel_tracer` imports only the OpenTelemetry API at module level (a core
    dependency); the SDK and instrumentations are imported inside functions.
  - **API.** `instrument_api(app)` runs when `api/app.py` is imported, because middleware
    cannot be added once the app has started. It never fails the import.
  - **Tests** never call `create_otel_tracer`/`otlp_provider` (global side effects): build
    `OtelTracer(TracerProvider())` with an `InMemorySpanExporter` wrapped in
    `ScrubbingSpanExporter`, as production exports.
    `tests/conftest.py` blanks the OTLP endpoints at import, before any test imports the
    app.
  - **Grouping spans.** `Tracer.start_span`/`within` open spans that outlive a `with` block.
    `run_eval` uses them for a `document` span per (variant, document, direction) and an
    `item` span per item (`eval/runner._DocumentSpans`, ended by the last item on any
    thread). `DetachedSpansOff` makes them no-ops for `NoopTracer` and `LangfuseTracer`,
    so Langfuse traces stay one per translation.
  - **eval-score.** `score_run(tracer=, run_id=)` tags each item's `score` spans the same
    way `run_eval` does. A `TracingConfigError` there is a warning and scoring runs
    untraced: the `comet` extra cannot sit beside `langfuse` or `otel`, while `.env` may
    still turn tracing on for `eval`.
  - **Docker.** The compose `app` service replaces `.env`'s OTLP endpoints (they are the
    host's): `PARLANCE_DOCKER_OTLP_ENDPOINT`, else the stack's Jaeger when the image is
    built with `PARLANCE_OTEL=true`, else none (`tests/unit/test_deploy_files.py`).

  `tests/unit/test_tracing_otel.py` guards all of this; docs/observability.md is the user
  guide.
- `api/` — FastAPI app (`app.py`) and the back-ends and error mapping it shares with
  the UI (`dependencies.py`). **Only `errors.RequestError` is a 422 with its message**
  (PAR-138): `UnknownLanguageError`, `UnknownRegisterError` (`profiles/registry.py`),
  `UnknownModeError` (`pipeline/modes.py`: mode, feature set, `@model` label),
  `UnknownModelError` and `EmptyInputError` (`pipeline/runner.py`), `ScoreInputTooLongError`
  (`api/dependencies.py`, over `MAX_SCORE_CHARS`). Its message is shown
  to the caller, so it may name a bad short field (language, register, model) but never
  request text. Any other exception in `translate_or_http_error`,
  `document_or_http_error`, `qa_or_http_error` or `score_or_http_error` is a 500 with the
  fixed
  `INTERNAL_ERROR_DETAIL`, and only its type is logged (`internal_error`): an internal
  `ValueError` or pydantic `ValidationError` can carry request text. A new request
  error subclasses `RequestError`; never catch bare `ValueError` for a 422.
  `app.py`'s lifespan builds the pipeline at start-up (a config error stops the server)
  and flushes traces and disposes the engine at shutdown (PAR-142).
  `POST /score` (PAR-196) goes through `get_scorer` (`factory.build_scorer`, on the
  pipeline's tracer), `get_scorecard_repository` (Postgres) and `score_or_http_error`:
  422 request error, 503 database (`OperationalError`) or critic (`ModelCallError`, a
  rate limit included), 500 anything else; it saves the stored fields and returns the
  scorecard with spans and explanations.
  `upload_limit.py: UploadLimitMiddleware` refuses an upload route's request by its
  `Content-Length` (413 over the path's limit + `ENVELOPE_BYTES`, 411 with none) before
  the body is read (PAR-143); a new route taking an `UploadFile` goes in
  `app.UPLOAD_PATHS` (`tests/unit/test_upload_limit.py` checks it). The limit is
  `PARLANCE_DOCUMENT_MAX_MB`, except `MEDIA_UPLOAD_PATHS` (`PARLANCE_MEDIA_MAX_MB`).
  `toggles.py: ToggleMiddleware` (PAR-246) answers 404 for every route of a translation
  method that is turned off, before the upload limit and before the body is read. A
  `Toggle` names the method, its setting and its path prefixes, so a new route under a
  prefix is covered; a new prefix goes in `TOGGLES`. Both settings
  (`document_translation_enabled`, `media_translation_enabled`) are off by default. The
  templates hide the tabs and home cards with `documents_on()` / `media_on()`
  (`ui/common.py`), and `translate-document` / `translate-media` call
  `cli_common.exit_if_off` first. A test of either method uses the `translation_methods_on`
  fixture (`tests/unit/conftest.py`); without it a test sees the shipped default, off.
- `ui/` — server-rendered UI (ADR 0009): Jinja2 `templates/`, `static/`
  (`app.css`, `app.js`, vendored `vendor/htmx.min.js`; no CDN, no JS build).
  `routes.py` mounts one module per page (`translate.py`, `document.py`, `media.py`,
  `review.py`, `qa.py`, `results.py`) and
  `common.py` holds the templates, form choices and the `error()` panel.
  `GET /` redirects to `/ui`, static files are under `/ui/static`, and UI routes
  stay out of the OpenAPI schema. A UI route parses form input, calls the
  **same** dependency and function as its JSON endpoint (`api/dependencies.py`:
  `get_pipeline` + `translate_or_http_error`, `get_review_memory` +
  `review_or_http_error`, `get_run_store` + `run_or_http_error`; they map errors to HTTP codes and log only error
  types) and renders a template. It holds no logic of its own, so a page never
  does what the JSON API cannot. Never log customer text from a UI route.
  Errors are an `_error.html` fragment with the real status code; `base.html`
  sets htmx `responseHandling` so 4xx/5xx fragments are swapped in. When no
  server panel can arrive (htmx `timeout` from `UI_REQUEST_TIMEOUT_SECONDS`, an
  unreachable server, a non-HTML error response) `app.js` fills the target from
  `<template id="client-error">` (PAR-149); `data-quiet-errors` opts out. A page
  never waits on the database before rendering: load such parts after it
  (`hx-trigger="load"`, as the translate page's domain picker does).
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
    examples and warnings. The domain picker renders with `FALLBACK_DOMAINS` and
    loads `GET /ui/translate/domains` after the page, warning when the database
    is unreachable (PAR-149).
  - `/ui/translate/document` (PAR-150, `ui/document.py`): the Document tab of Translate
    (`_translate_switch.html`: Text | Document | Audio or video). Same
    `get_pipeline`, `get_document_options`, `document_domain` and `document_or_http_error`
    as `POST /translate/document`; `error_text` only picks a title from the error's
    `__cause__` (no text layer, OCR missing, unreadable) and status. PAR-151 (ADR 0011):
    the upload starts a `ui/document_store.py: DocumentJob` on a daemon thread through
    `DocumentJobStore` (a `ui/jobs.py: JobStore`; in memory, one process, `secrets.token_urlsafe` id,
    `RETENTION_SECONDS` after a job ends, `MAX_KEPT`, `MAX_RUNNING` → 429) and returns
    `_document_job.html` at once, with `HX-Push-Url: ?job=<id>` so a reload finds it.
    That panel re-fetches `GET .../jobs/{id}` (`load delay:1s` on each copy) until the
    job ends; the result, `_document_cancelled.html` or the job's error panel (with its
    status) carry no trigger, so polling stops; a gone job is a 404. The job is the
    `DocumentProgress` `translate_file` reports to; `POST .../jobs/{id}/cancel` sets its
    `should_stop`. `app.js` disables `#document-fields` while `[data-job-running]` is on
    the page, and a failed poll (`[data-job-poll]`) shows "Lost the connection" with
    Reload. The lifespan cancels running jobs at shutdown. Downloads
    (`.../jobs/{id}/docx`, `/report`) are named from the target profile's code; the
    uploaded name is shown escaped and never logged or put in a header.
  - `/ui/translate/media` (PAR-152, `ui/media.py`): the Audio or video tab. Same
    `get_pipeline`, `get_media_options` and `media_or_http_error` as `translate-media`;
    `error_text` picks the title from the cause (`WORDING`, subclasses first). The type
    and size are checked before a job starts; the upload is copied into the job's private
    folder as `recording<suffix>` and deleted once transcription ends. A `MediaJob`
    (`ui/media_store.py`) runs it on the same mechanism as documents (`ui/jobs.py`: `Job`,
    `JobStore`; ADR 0011 addendum). The result's cue table is a fragment
    (`.../jobs/{id}/cues?show=check|all&page=n`, 50 a page). Downloads are
    `.../jobs/{id}/subtitles.<code>.srt|.vtt|.transcript.txt` with
    `Content-Disposition: attachment` and no name; the link's `download` attribute names
    the file `<stem>.<code>.srt`, so the uploaded name never goes in a header. When no
    cue was translated only the transcript is offered. PAR-153: the job is the
    service's `MediaProgress` (`transcribing`, `transcriber_turn`, `transcribed`,
    `window_done`, `should_stop`); statuses waiting → transcribing → translating.
    `media_store.TRANSCRIPTION_LOCK` lets one recording transcribe per process (others
    wait, cancellable); `translate_captions(stop=...)` raises `CaptionsCancelledError`
    before the next model call, which `media_or_http_error` re-raises unchanged. Cancel
    buttons on job panels carry `id="job-cancel" hx-preserve` so polling never replaces
    them. `app.js` locks any
    `[data-job-fields]` fieldset while a `[data-job-running]` panel is on the page.
  - `/ui/review` (PAR-100): loads a sheet in the `review import` format
    (`review_file.read_sheet_rows`), then one segment at a time. No server-side
    state: the batch travels in the form as JSON. Each approve/correct goes
    through `write_reviews` with the reviewer named on the page; `write_reviews`
    decides what is valid. Only the decide route opens the memory. Each segment view
    runs `check_facts` on the source and machine output (PAR-162) and lists the issues
    above the decision buttons; it is recomputed per view, not stored in the batch JSON,
    and skipped without a machine output or for a language with no profile.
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
    Tables are `tables.py`'s cells (`summary_table`, `difference_table`,
    `contribution_table`, `model_table`, the same strings summary.md joins), so
    the page cannot disagree with summary.md. Per-item views need
    `results.jsonl`; a committed write-up borrows it from the local run with the
    same `started_at` and dataset sha256. Item scores are sentence-level chrF,
    labelled as such. Every page shows `review_note()`: who reviewed the test set
    comes from `eval/dataset_reviews.py: DATASET_REVIEWS` by dataset version (v0.2 is
    LLM-reviewed, ja-v0.1 unreviewed; an entry wins over pending item counts here and
    in summary.md), never
    from the review counts alone. No route here builds a pipeline.
