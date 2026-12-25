# Using Parlance

How to run Parlance day to day: the full setup with Postgres, the HTTP API, domains,
the desktop UI, the review loop, needs-review flags, terminology QA, the fact check, document translation, the
README's translations and subtitles.
The short version is the [quickstart](../README.md#quickstart) in the README.

- [Full setup](#full-setup)
- [Genre](#genre)
- [Domains](#domains)
- [Desktop UI](#desktop-ui)
- [Review loop](#review-loop)
- [Confidence and needs-review flags](#confidence-and-needs-review-flags)
- [Critique and refine (optional second pass)](#critique-and-refine-optional-second-pass)
- [Check existing translations](#check-existing-translations)
- [Check numbers, amounts, IDs and dates](#check-numbers-amounts-ids-and-dates)
- [Propose glossary terms from existing translations](#propose-glossary-terms-from-existing-translations)
- [Translate a document](#translate-a-document)
- [Translations of the README](#translations-of-the-readme)
- [Audio and video (subtitles)](#audio-and-video-subtitles)
- [Development](#development)

Measuring quality is in [Evaluating translations](evaluation.md), tracing in
[Tracing with Langfuse](tracing.md) and [Observability](observability.md)
(OpenTelemetry and Jaeger), and file formats in
[Data rules and file formats](data-formats.md).

## Full setup

Requires [uv](https://docs.astral.sh/uv/) and Docker.

```bash
uv sync                                  # Python 3.12 + core deps (no torch)
cp .env.example .env                     # add ANTHROPIC_API_KEY or another LiteLLM provider key

docker compose up -d --build postgres migrate   # Postgres 16 + pgvector; migrate applies Alembic
uv run parlance glossary import data/glossary.csv   # both directions; --one-way to opt out
uv run parlance memory import data/translation_memory.csv   # approved pairs; both directions

# Translate (add --dry-run to see the prompt without calling a model)
uv run parlance translate --mode glossary --from en --to th \
  "The insured must pay the premium before the grace period ends."

# Compare modes on the smoke set → runs/<timestamp>/{results.jsonl,summary.md,comparisons.json,manifest.json}
uv run parlance eval --set tests/fixtures/smoke.jsonl --modes plain,glossary,full
# Measure each context feature separately (see docs/evaluation.md, "Ablation study")
uv run parlance eval --set tests/fixtures/smoke.jsonl --ablation

# HTTP API (same pipeline as the CLI)
uv run uvicorn parlance.api.app:app --reload
curl -X POST localhost:8000/translate -H 'content-type: application/json' \
  -d '{"text": "Your claim has been received.", "source_lang": "en", "target_lang": "th",
       "mode": "full", "register": "polite_spoken_female"}'
```

Without Postgres: pass `--glossary-csv data/glossary.csv` to `translate` or
`eval`, plus `--memory-file data/translation_memory.csv` for translation memory
(with `--glossary-csv` alone, `full` mode runs without memory examples).
`translate --dry-run` prints how many memory examples were retrieved, and the
prompt shows them.

## Genre

`--genre` on `translate` and `eval` (`"genre"` in the API) says what kind of text the
document is, by a key such as `legislation` or `general_prose` (PAR-234). It works with the
`language_pack` feature: the naturalize rewrite is shown a native excerpt of that genre
instead of one chosen by domain, and the rewrite and its meaning check are told the genre
instead of the domain (a document summary, when there is one, still comes first). Thai is
the only language with entries so far. The project owner, a native Thai speaker, checked them:
a **self-review**, not an independent one ([PAR-238](results/2026-12-23-thai-pack-review/README.md)).

```bash
uv run parlance translate --genre legislation --from en --to th \
  --features domain,glossary,register,naturalize,language_pack \
  "The Commission may extend the period under section 12."
```

A genre with no entry gets the language's general patterns and no excerpt, with a warning.
**A named LLM mode (`glossary`, `full`, …) with a genre also gets [locale
formatting](#locale-formatting)** ([ADR 0016](adr/0016-genre-defaults.md)). The rewrite stays off
unless you ask for it. An explicit `--features` set is used exactly: without `language_pack`,
`locale_formatting` or one of the two flags below, a genre changes nothing there, also with a
warning. The API returns both in the result's `warnings`. A value that is
not a key (`Legislation`, `Statute law`) is refused. `eval` refuses `--genre` unless a feature
set has one of these features, and records it in the manifest. The entry format is in [data formats](data-formats.md).
To add a genre or a language, follow the [playbook](playbook-new-genre.md).

### Genre conventions in the prompts

Two flags (PAR-235) show the model everything the genre's entry says about wording: its set
phrases and all of its native excerpts. Both are off by default and in no mode.

| Flag | Where the conventions go |
|---|---|
| `genre_conventions` | The translate prompt, after the register |
| `genre_rewrite` | The naturalize prompt, so it needs `naturalize`. The set phrases replace the general list of signs of translation |

```bash
uv run parlance translate --genre legislation --from en --to th \
  --features domain,glossary,register,genre_conventions,locale_formatting \
  "In the case where a company violates section 27, the Registrar may order it to rectify."
```

- A genre with no set phrases (`general_prose`) gets the excerpts only, and `genre_rewrite`
  keeps the general list.
- The genre's digits and list endings are not in the prompts; add `locale_formatting`.
- With no genre, or no entry for it, the prompts are as without the flags and `warnings` says
  so. `eval` refuses the flags without `--genre`.
- The result's `genre_conventions` says which entry was shown, its review status and where.
- **Neither is on by default.** In the owner's blind ranking
  ([PAR-239](results/2026-12-24-naturalness-ablation-by-genre/README.md)) the rewrite was not
  shown to read better than the draft, nor genre data to beat a plain `naturalize`.
- **Use `genre_rewrite` if you use one.** In a small blind trial on en→th
  ([PAR-235](results/2026-12-24-genre-conventions-trial-th/README.md)) it was the only one to
  gain, narrowly, and it costs 1.7 to 3.6 times as much per segment. `genre_conventions` did
  not gain and is not recommended.

### Locale formatting

The `locale_formatting` feature (PAR-236) puts the output in the genre's own digits and list
punctuation, by rule: no model call, no prompt change, and no other feature needed. **It is on by
default in a named LLM mode when the request names a genre;** in a `--features` set, list it. To
turn it off, use a `--features` set without it, or `"genre_defaults": false` in the API. For Thai
`legislation`, `(3) …ตามมาตรา 85/3;` becomes `(๓) …ตามมาตรา ๘๕/๓`; for `general_prose`, Thai
numerals become Arabic ones.

```bash
uv run parlance translate --genre legislation --from en --to th \
  "(3) money received under section 85/3;"
```

- It runs on each model answer before the checks, so facts, terms and flags describe the text
  you get. The result's `locale_formatting` says which entry was used and how much changed.
- **Left as written:** codes and amounts that touch a Latin letter (`POL-2024-000123`,
  `ISO9001`, `USD1,234.50`), URLs, code, placeholders and markup. A number that a space
  separates from a Latin word (`ISO 9001`) is converted.
- A `;` is replaced where it ends a list item: at the end of a segment, line, table cell or
  list tag, and before the next item's marker (`; (2)`, `; และ (3)`). One between clauses
  stays. Nothing is added to an item that has none.
- With no genre the text is unchanged. With a genre that has no formatting it is unchanged too,
  and `warnings` says so.
- `eval` never turns it on by itself, so a run measures exactly the features it lists, and it
  refuses the feature without `--genre`.
- Document translation cannot name a genre yet, so it is not formatted.
- Glossary and defined terms match digits in any script, so a term with a year (`พ.ศ. 2535`)
  still counts as used when the text has `พ.ศ. ๒๕๓๕`.

## Domains

A domain selects the glossary terms, translation memory examples and register
wording a translation uses (ADR 0010).

- **Default.** A request that names no domain uses `insurance`, the
  best-supported domain.
- **No domain.** For text from other areas, pass an empty domain: `--domain ""`
  on the CLI, `"domain": null` or `""` in the API, an empty `domain` form field
  (`-F domain=`) on `POST /translate/document`, or "No domain" in the UI.
  The translation then uses no glossary or memory and neutral register wording.
  Any other name works too; it uses whatever data that domain has.
- **Adding a domain** needs no code (the full onboarding, from intake to go/no-go,
  is in the [new-domain playbook](playbook-new-domain.md)):
  1. Import a glossary and translation memory whose `domain` column has the new
     name (`parlance glossary import`, `parlance memory import`). The UI's
     domain picker lists it from the data.
  2. Optionally, add `domain_instructions={"<name>": "<instruction>"}` to the
     register options in `src/parlance/profiles/` for domain-specific wording,
     as insurance does with "as in insurance policy wording".

## Desktop UI

Translators and reviewers can use Parlance without a terminal. The UI is a set
of pages served by the same FastAPI app as the API, built on the same calls
(ADR 0009). It runs locally and is not deployed anywhere.

```bash
uv sync --extra ui                       # adds pywebview (Edge WebView2 on Windows)
uv run parlance ui                       # opens a desktop window; close it to stop the server
uv run parlance serve                    # or: the same pages in any browser at http://127.0.0.1:8000/ui
```

`parlance ui` starts the app on a free localhost port and opens `/ui` in a
native window. `parlance serve` needs no extra. Both use your `.env` like the
CLI: translation needs a model key, and saving reviews needs Postgres
(`docker compose up -d`), as does terminology QA (it reads the glossary from
there). Eval results need neither.

To show the UI to someone in 5 minutes, with or without an API key, follow
[the demo](demo.md).

The Document and Audio or video tabs are turned off by default, so the Translate page
offers text only. Set `PARLANCE_DOCUMENT_TRANSLATION_ENABLED=true` or
`PARLANCE_MEDIA_TRANSLATION_ENABLED=true` in `.env` and restart to turn one on.

| Page | What it does |
|---|---|
| **Translate** | Paste Thai or English text, pick the direction, domain and mode, and see the translation with the context it used: glossary terms found (and whether the output used them), translation memory examples and warnings. |
| **Translate · Document** | The Document tab under Translate. Upload a DOCX, PDF, PNG or JPEG, pick the direction, domain, register, mode and model, and get the report: blocks translated, skipped and failed, term accuracy, translation memory hit rate and cost, with failed blocks listed and notes when PDF pages were not read or blocks were read by OCR. **Download DOCX** gives `translated.<code>.docx`; **Download report (JSON)** gives the whole report. Same checks and limits as `parlance translate-document` and `POST /translate/document` (see [Translate a document](#translate-a-document)). The document translates in the background, so a long one never times out: the page shows block *n* of *total* with the translated, skipped and failed counts, locks the form, and has a **Cancel** button that stops further model calls (nothing is kept). Reloading the page (its address carries `?job=`) finds the translation again. The result is kept in the server's memory for an hour after it finishes (ADR 0011), not across a restart; up to 4 documents translate at once. |
| **Translate · Audio or video** | The Audio or video tab under Translate. Upload a recording (audio, or video with ffmpeg on the server), pick the spoken language, subtitle language and format (SRT, WebVTT or both), domain, register, mode and model. The result shows the cues with their times, what was heard next to the subtitle, and the cues to check (not translated, repeated text, more than two lines), 50 to a page, with **Download SRT** / **VTT** / **transcript (TXT)**. The page saves them as `<name>.<code>.srt` etc., as `parlance translate-media` names them. Speech-to-text runs on the server (the `audio` extra); only the transcript text goes to the translation model. Same checks and limits as `parlance translate-media` (see [Audio and video](#audio-and-video-subtitles)): up to `PARLANCE_MEDIA_MAX_MB` (1024) and `PARLANCE_MEDIA_MAX_MINUTES` (120), checked before anything is transcribed. The recording runs in the background, so a long one never times out: the page shows step 1, transcribing (with the recording's length; there is no percentage, the speech model reports nothing until it ends), then step 2, cue *n* of *total* with the cues translated, not translated and model calls so far. It locks the form and has a **Cancel** button: it stops before the next model call, or, during transcription, when transcription ends (nothing is kept). One recording is transcribed at a time; another upload waits its turn and says so. Reloading the page (`?job=`) finds the recording again. The recording is deleted once it is transcribed; the subtitles are kept in memory for an hour (ADR 0011). |
| **Review** | Load a sheet in the `parlance review import` format (CSV or JSONL) and go through it one segment at a time: approve, correct or skip. Approved and corrected segments are written to translation memory with your name as reviewer. When the machine translation's numbers, amounts, IDs or dates differ from the source, they are listed above the buttons (the [fact check](#check-numbers-amounts-ids-and-dates)). |
| **Terminology QA** | Check an existing translation against the glossary, without translating again. Paste a source and target, or upload a pairs file in the `parlance qa --file` format (CSV or JSONL, up to 500 pairs). Each glossary term is marked in both texts: found, missing or wrong term used, with missing terms listed next to the target. A term matched fuzzily or inside a longer word ("license" in "licensed") is marked where it was matched and flagged as a loose match, so you can spot a false match. A batch shows the summary and only the pairs with a problem, and **Download report (CSV)** gives one row per term found (`pair_id`, `direction`, `source_term`, `approved_term`, `status`, `wrong_variant`). Same check as `parlance qa` and `POST /qa` (see [Check existing translations](#check-existing-translations)). |
| **Eval results** | Browse finished eval runs, both the committed write-ups in `docs/results/` and your local `runs/`. Each run shows the scores per mode and the difference vs `glossary`, plus the feature contribution table with 95% intervals and significance, cost and tokens. The tables use the same cells as the run's `summary.md`. You can open any test item to compare its source, reference and each mode's output. The test set's review status is shown on every page: v0.2 is LLM-reviewed, not native-reviewed. Read-only: the page never starts a run. |

![Translate: the source form on the left; the translation, its metadata and the glossary terms it used on the right](images/ui/translate.jpg)

![Eval results: an ablation run with the LLM-reviewed note](images/ui/eval-run.jpg)

![Feature contribution with intervals and significance](images/ui/eval-contribution.jpg)

![One test item: Thai source and English reference side by side, wrapping inside their boxes](images/ui/eval-item-thai.jpg)

Thai renders in IBM Plex Sans Thai, shipped with the app so the window looks
the same offline and on every machine (ADR 0009). If the font cannot load, the
system Thai font takes over: Leelawadee UI on Windows, then Noto Sans Thai,
Sarabun or Tahoma. The UI follows the system's light or dark setting. Lines break at word boundaries using the browser's Thai
dictionary, so words are almost never split; the dictionary occasionally misreads a
compound (it splits ตามพระราชบัญญัติ after ตามพ). The UI never logs source or target text,
the same rule as tracing: errors are logged by type only.

## Review loop

Approved and corrected translations go straight back into translation memory,
so later translations of the same or similar segments use them as examples.
Nothing is written automatically: only an explicit **approve** (the machine
output is right) or **correct** (here is the right translation) decision is.

```bash
# One segment (both commands take --from/--to, --from-locale/--to-locale, --domain, --request-id)
uv run parlance review approve "Your claim has been received." \
  --target "เราได้รับการเรียกร้องค่าสินไหมทดแทนของท่านแล้ว" --reviewer reviewer-1
uv run parlance review correct "The policy lapses." --target "กรมธรรม์สิ้นผลบังคับ" \
  --machine-output "กรมธรรม์หมดอายุ" --reviewer reviewer-1

# A reviewed sheet (.csv or .jsonl); options fill blank columns
uv run parlance review import reviewed.csv --reviewer reviewer-1 --from en --to th
```

A sheet has the columns `source_text`, `machine_output`, `target_text` (the
approved or corrected translation), `action` (`approve`, `correct`, `skip` or
blank) and optionally `reviewer`, `source_lang`, `target_lang`,
`source_locale`, `target_locale`, `domain` and `request_id`.

- A row nobody decided on (blank `action` and blank `target_text`, or
  `action=skip`) is **skipped, never approved**.
- With a blank `action`, a target equal to the machine output counts as
  approved and a different one as corrected.
- The command prints approved, corrected (new or updated), skipped and
  rejected counts, and lists the skipped and rejected rows by line number.
- Valid rows are written even when others are rejected; the exit code is
  then 1.

Over HTTP, `POST /review` takes the same fields for 1–500 segments and returns
one result per segment (`written`, `updated`, or `rejected` with a reason):

```bash
curl -X POST localhost:8000/review -H 'content-type: application/json' -d '{"segments": [
  {"action": "correct", "source_text": "The policy lapses.", "target_text": "กรมธรรม์สิ้นผลบังคับ",
   "machine_output": "กรมธรรม์หมดอายุ", "source_lang": "en", "target_lang": "th",
   "reviewer": "reviewer-1", "request_id": "req-42"}]}'
```

How reviewed translations are stored:

- **Provenance:** each entry is stored with origin `reviewed` and records the
  reviewer, the time, approved or corrected, the machine output and the
  request id.
- **No duplicates:** reviewing the same source segment again (same direction,
  locales and domain) replaces the earlier review.
- **Corrections win:** a reviewed entry outranks an imported entry with the
  same source text, so a correction takes effect at once.
- **One direction only:** only the reviewed direction is stored. `memory
  import` adds the reverse, but a reverse entry could not be replaced after a
  later correction.
- **Postgres only:** reviews are written to Postgres. A `--memory-file`
  memory exists only for one command, so a review written there would be
  lost.

`parlance eval-write-back` measures the effect (see
[Review write-back](results.md#review-write-back)).

## Confidence and needs-review flags

Every translation marks each segment as safe or "needs review", so a reviewer can
check only the flagged ones (PAR-45). `translate --json`, `POST /translate` and eval
`results.jsonl` carry, per segment (`segment_signals`):

- **Signals** (no extra model call): the segment's own translation, its glossary terms
  missed or replaced by a forbidden variant, its best translation memory match score
  and count (memory feature only), and warnings (numbering lost, transcription).
- **Quality estimate** (optional, `--quality-estimate` or
  `PARLANCE_QUALITY_ESTIMATE=true`): an LLM judge rates each segment 0–1 with a short
  reason, in one extra call per translation. Use a judge other than the translator
  (`PARLANCE_JUDGE_MODEL`, e.g. Haiku 5.5, about $0.24 per 1,000 items). Its cost is in
  `usage` and, separately, `quality_usage`. Why an LLM judge rather than COMET-QE:
  [the spike](results/2026-11-10-qe-spike-oic-v0.2/README.md).
- **Decision:** `confidence` (0–1), `needs_review` and `reasons`, plus a document-level
  `review` count (`flagged` of `total`).

How the decision is made (`parlance.quality.confidence`):

- A missed glossary term, a forbidden variant, a number, amount, ID or date that
  differs from the source (the [fact check](#check-numbers-amounts-ids-and-dates); a value the output moved to a neighbouring
  segment does not count), lost numbering, a distrusted transcription or an output much
  longer than the source (or with added markdown) **always** flags the segment
  (confidence 0).
- Otherwise confidence is the quality estimate, or 0.5 without one; a translation
  memory match can only raise it. Below the threshold (`--review-threshold`, the
  request's `review_threshold`, default `PARLANCE_REVIEW_THRESHOLD=0.7`) the segment
  needs review.
- So **without the quality estimate or a memory match, every segment needs review**:
  with no signal there is no reason to skip one.

```bash
uv run parlance translate --mode full --quality-estimate --memory-file data/translation_memory.csv \
  --glossary-csv data/glossary.csv "The insured must pay the premium. Read your policy."
# ผู้เอาประกันภัยต้องชำระเบี้ยประกันภัย โปรดอ่านกรมธรรม์ของท่าน
# [full | claude-sonnet-5-5 | 1641 ms | 876+318 tokens | $0.00173]   (tokens and cost include the judge)
# [terms hit: ['ins-001', 'ins-005', 'ins-004'] missed: - forbidden: -]
# review: 0 of 2 segments need a human (confidence below 0.70)
```

A flagged segment is listed under the count with its confidence and reasons, e.g.
`segment 2 (0.00): missed term ins-001`.

## Critique and refine (optional second pass)

The `refine` feature adds a second pass to any LLM mode (PAR-154):

1. An MQM critic annotates the draft's errors (accuracy, terminology, fluency, style;
   minor, major or critical).
2. The translator fixes only the flagged spans.
3. Every check and the needs-review decision run again on the final text.

Segments with no flag keep their draft unchanged. The feature is not part of `full`, so
ask for it with a feature set:

```bash
uv run parlance translate --features domain,glossary,register,context,memory,refine \
  --glossary-csv data/glossary.csv "The insured must pay the premium. Read your policy."
```

| Setting | Default | What it does |
|---|---|---|
| `PARLANCE_CRITIC_MODEL` | `anthropic/claude-opus-5-5` | The critic. Use a model other than the translator; the same one still works but adds a warning that it reviews its own draft. |
| `PARLANCE_REFINE_SCOPE` (`--refine-scope`, request `refine_scope`) | `all` | `all` sends every segment to the critic. `needs_review` decides the draft first and sends only the flagged segments. Use it with `--quality-estimate` and a threshold around 0.85, or almost every segment is flagged. |
| `PARLANCE_REFINE_MIN_SEVERITY` | `minor` | The lowest severity the refiner fixes (`major` skips minor ones). |

The result's `refine` block (`translate --json`, `POST /translate`) has the scope, critic,
draft text, segments critiqued and refined, and each call's cost. Each segment's
`critique` lists its annotations (`[]` = nothing found), and `draft` holds the text it
replaced. If the critic or refiner fails, the draft is kept with a warning. A rate limit
fails the request, as on the draft call. With Langfuse on, the two calls are their own
`critique` and `refine` generations.

**What to expect** (measured on the public insurance set v0.2, whose references were
reviewed by an LLM, not a native speaker; Sonnet 5.5 translating and Opus 5.5
critiquing: [results](results.md#critique-and-refine-is-a-second-pass-worth-its-cost),
[ADR 0012](adr/0012-critique-and-refine-stays-opt-in.md)):

- **Scope `all`:** 3–4× the cost per segment and about +1.5 s per segment. It changed
  6–7% of segments, and chrF did not improve measurably (+0.6 and +0.2, not significant).
- **Scope `needs_review`** with the judge at 0.85: 1.5–2× the cost of `full` with the
  judge, with no measurable change either.
- The fixes it makes are mostly sensible: content the source lacks is removed, and
  statute wording is corrected. The critic sees one segment at a time, so watch for
  "fixes" at segment boundaries. Compare with `eval`: each refine variant gets a
  Comparisons row against the same features without `refine`, plus a Refine pass
  table.

## Machine translation baselines

Two external machine translation services run as modes, so Parlance can be compared with
them on the same items. Neither uses an LLM or any context; terms are still checked.

| Mode | Service | Setting | Notes |
|---|---|---|---|
| `google` | Google Cloud Translation v2 (Basic) | `PARLANCE_GOOGLE_TRANSLATE_API_KEY` | USD 20 per million characters (list price) |
| `deepl` | DeepL API `/v2/translate` (PAR-203) | `PARLANCE_DEEPL_API_KEY` | a key ending in `:fx` uses the free endpoint; `PARLANCE_DEEPL_MODEL_TYPE` (default `quality_optimized`); cost = characters × `PARLANCE_DEEPL_USD_PER_MILLION_CHARACTERS` (default 25.0, the Pro usage price without the base fee) |

```bash
uv run parlance translate --mode deepl --from th --to en "ผู้เอาประกันภัยต้องชำระเบี้ยประกันภัย"
uv run parlance eval --set data/public/v0.2/test_set.tuning.jsonl --modes google,deepl,full   --glossary-csv data/public/v0.2/glossary.csv --memory-file data/public/v0.2/translation_memory.csv
```

Keys are sent in a header, never in a URL; a run's manifest records each service's model
and endpoint host only. A rate limit (429) is retried like an LLM's; DeepL's 456 (character
quota used up) is not. DeepL writes English in the item's target locale: `EN-US` for
en-US (`eval --target-locale en-US`), `EN-GB` otherwise; Google has no variant to choose. If a service does not offer a
direction, its items are reported as **unsupported** in the summary's Errors column
(`0 (+25 unsupported)`), not as errors, and the run carries on; the API answers 422. A
mode whose key is not set is refused at start (CLI) or with a 503 (API).

## Check existing translations

Terminology QA checks translations you already have, human or machine, against
the approved glossary. It makes no model call. For each glossary term found in
the source, the report says whether the target uses the approved term (**hit**
or **missed**) and which **forbidden variant** it uses, if any. Lookup and
check are the pipeline's own, so the result equals the post-check `translate`
reports for the same target text.

```bash
# One pair (--json prints the full report)
uv run parlance qa --from en --to th --glossary-csv data/glossary.csv   "The insured must read the policy." "ผู้เอาประกันภัยต้องอ่านนโยบาย"
# en-GB->th-TH | 1 segments | 2 terms | term accuracy 50%
#   hit     ins-001  insured → ผู้เอาประกันภัย
#   missed  ins-004  policy → กรมธรรม์  forbidden: นโยบาย

# A batch (.csv or .jsonl) → runs/<timestamp>-qa/{results.jsonl,summary.md,summary.json}
uv run parlance qa --file pairs.jsonl --glossary-csv data/glossary.csv
```

A pairs file has the columns `id`, `source` (or `source_text`), `target` (or
`target_text`, or `reference`, so an eval test set can be checked as is) and
optionally `direction` (`en->th`, `en-th` or `en-GB->th-TH`) or `source_lang`
and `target_lang`, plus `source_locale`, `target_locale` and `domain`. The
`--from`/`--to`/`--domain` options fill blank values. A bad file is rejected
before any pair is checked, with the file and line. `summary.md` gives the
term accuracy (micro-averaged, as in eval), per direction, the forbidden
variants found and the terms missed most often. Without `--glossary-csv` the
glossary is read from Postgres.

Over HTTP, `POST /qa` takes one pair and returns its report. With
`{"pairs": [...]}` (1–500 pairs) it returns a report per pair plus the summary:

```bash
curl -X POST localhost:8000/qa -H 'content-type: application/json'   -d '{"source_text": "The insured must read the policy.", "target_text": "ผู้เอาประกันภัยต้องอ่านนโยบาย",
       "source_lang": "en", "target_lang": "th", "domain": "insurance"}'
```

An unknown language returns 422. If the glossary database is down, the
response is 503. Error details never contain pair text.

The **Terminology QA** page in `parlance ui` runs the same check from a form or
an uploaded pairs file, with each term marked in the text and a CSV report to
download (see [Desktop UI](#desktop-ui)).

A term counts as missed only against the approved glossary, so a legitimate
synonym in the target shows up as a miss. See
[Terminology QA on the human references](results.md#terminology-qa-on-the-human-references)
for a run on the public test set.

## Score a translation

`POST /score` scores a translation you already have, from any source, and returns a
scorecard per segment and for the whole document. It measures only: nothing is
translated, tuned or changed ([ADR 0014](adr/0014-translation-scoring-method.md)).

```bash
curl -X POST localhost:8000/score -H 'content-type: application/json' \
  -d '{"source_text": "กรมธรรม์นี้ไม่คุ้มครองความเสียหายที่เกิดจากสงคราม",
       "translation_text": "This policy covers damage caused by war.",
       "source_lang": "th", "target_lang": "en", "domain": "insurance"}'
# scorecard.gates: negation failed (critical) -> scorecard.overall.score == 0
```

Send `source_text`, `translation_text` and the languages; optionally a
`reference_text`, a `domain` (its glossary is read from Postgres) or an inline
`glossary` (`[{"source_term", "target_term", "forbidden_variants"}]`, which replaces
the stored one). With the stored glossary you can also send `expected_terms`, the term
ids the source is labelled with: L2 then counts only those terms instead of matching the
glossary against the source, and an empty list means there is no term to check. The translation's sentences are aligned to the source's first, so
each segment's scores refer to the source sentences in its `source_indices`.

| Layer | Field | Score |
|---|---|---|
| L1 hard gates | `gates` | facts (numbers, amounts, %, currency, IDs, dates incl. Buddhist Era ↔ CE), negation, identifiers (clause references; Latin-script names in a Thai or Japanese source), omission, format (placeholders, tags, links, tables, code). Any failure is critical and caps `overall` at 0 (`PARLANCE_SCORING_CRITICAL_CAP`). |
| L2 terminology | `terminology`, `terminology_adherence`, `terminology_consistency` | correct ÷ expected glossary terms (the `expected_terms` labels, if sent); share of repeated terms rendered one way. A target term inside a longer glossary term counts for the shorter one when the source has only the shorter one |
| L3 metric | `metric` (`metric_name`), `chrf`, `comet` | COMET with a reference, COMET-QE without, with the `comet` extra; otherwise chrF (reference only) |
| L4 MQM | `mqm`, `translationese_count`, `errors` | an LLM critic (`PARLANCE_CRITIC_MODEL`, `critique.v2`): 100 − penalty per 100 target words |

`overall` = 0.5 MQM + 0.3 terminology + 0.2 metric over the layers that ran (a missing
layer's weight is spread over the others); the document is the word-weighted mean of
its segments. A layer that did not run is `{"score": null, "reason": "..."}`, never 0.
Reference-based metrics favour literal output, so a natural translation can score lower
on L3: read `translationese_count` and `mqm` for fluency.

One critic call per request (its cost is in `usage`); each text may have up to 20,000
characters. The response has the spans and explanations; the database keeps only the
scores and error metadata (segment, layer, category, severity), under the returned
`id`. An unknown language or a text over the limit is 422; a database or critic outage
(including a rate limit) is 503. Error details and logs never contain request text.

## Check numbers, amounts, IDs and dates

The fact check finds the errors that matter most in insurance and that metrics and LLM
judges miss: a wrong number, amount, percentage, policy or claim ID, or date. It is
pure code with no model call, glossary or database, so it can check any existing
translation, human or machine.

```bash
# One pair (--json prints the full report)
uv run parlance facts --from en --to th "Cover starts on 1 January 2024. The premium is 12,500 baht." "ความคุ้มครองเริ่มวันที่ 1 มกราคม 2024 เบี้ยประกันภัย 12,600 บาท"
# en-GB->th-TH | 2 facts in source | 3 issues
#   missing  12,500 baht is in the source but not in the translation
#   calendar 1 มกราคม 2024: year 2024 is in the Common Era; dates in this language use the Buddhist Era (2567)
#   extra    12,600 บาท is in the translation but not in the source

# A batch, in the `parlance qa --file` pairs format → runs/<timestamp>-facts/{results.jsonl,summary.md}
uv run parlance facts --file data/public/v0.2/test_set.jsonl
```

The pairs file is the same as for [terminology QA](#check-existing-translations): `id`,
`source`, `target` (or `reference`, so a test set is checked as is), and `direction` or
`source_lang`/`target_lang` for rows that differ from `--from`/`--to`. `summary.md`
counts the pairs and issues per direction and lists the first 50 pairs to check, with
every issue; `results.jsonl` has the full report of every pair. The command exits 0
even when it finds issues: it reports, it does not gate.

What it compares:

- **Values, both ways.** Every distinct number, amount, percentage, ID and date of the
  source must be in the translation, and every one in the translation must be in the
  source. A changed digit therefore shows twice: **missing** (the source value) and
  **extra** (the new one).
- **Language-neutral values.** Each side is read by its own language profile, so
  `๑๒,๕๐๐` and `12,500`, `ห้าแสนบาท` and `500,000 baht`, `二百万円` and `2,000,000 yen`,
  `40.000 đồng` and `40,000 dong` are the same value. A spelled-out number that may just
  be a word ("one of the parties", 一定) can excuse a value on the other side but is
  never reported itself.
- **Currency.** An amount in baht that becomes dollars is a **currency** issue.
- **Calendar.** Buddhist Era = Common Era + 543: `พ.ศ. ๒๕๓๕` matches `1992`. A Thai date
  left in the Common Era (`1 มกราคม 2024`) is a **calendar** issue even though its value
  matches. Japanese era years (`令和6年` = 2024) are converted the same way.
- **Dates match only dates:** a bare year does not excuse a dropped day.

Each language profile holds its own rules (`FactRules`: currency and percent words,
digit grouping and decimal mark, month names, eras, spelled-out numbers): Thai digits,
month names and abbreviations, Buddhist Era years and spelled-out amounts (`หนึ่งหมื่น`);
Japanese kanji and full-width numerals, `万`/`億` scales and era dates; Vietnamese
`40.000` grouping with a decimal comma and month words. A new language gets the check
by giving its profile a `FactRules` (`src/parlance/profiles/facts.py`).

Known limits, from the run on the public test sets
([Fact check on the human references](results.md#fact-check-on-the-human-references)):

- **False positives are rare but not zero:** at most 1.4% of a test set direction was
  flagged on a reference labelled correct, none on v0.2. No reference is
  native-reviewed (v0.2 is LLM-reviewed, the other sets are unreviewed), and every flag
  was labelled by an LLM, not a native speaker.
- **Common Era years in general-domain Thai are flagged.** News and other informal Thai
  keeps Common Era years, so the calendar rule fires on correct text outside legal and
  official documents.
- **Values are compared, not counts.** A value the source states twice and the
  translation once is not caught: every missed seeded error was of this kind (0.9% of
  wrong digits, 3.3% of dropped amounts).

The same check runs during translation: a segment whose facts differ from its source
always needs review (see
[Confidence and needs-review flags](#confidence-and-needs-review-flags)), and the
**Review** page in the [desktop UI](#desktop-ui) lists the mismatches between a
segment's source and machine translation above the approve button.

## Propose glossary terms from existing translations

`parlance glossary extract` proposes term pairs from translations a customer has
already approved, so the glossary does not start from a blank page. It reads a file in
the translation memory format (`.csv` or `.jsonl`; see
[data formats](data-formats.md#file-formats)) and makes no model call and no database
connection. The method is statistical (PAR-68): word sequences that occur together in
the same pairs, paired by how consistently they co-occur.

```bash
uv run parlance glossary extract approved_pairs.csv --from en --to th --domain insurance   --glossary-csv glossary.csv --id-prefix ins --out candidates.csv
# Prints counts only: pairs read, flipped and left out; candidates written, skipped, conflicts
```

- Rows in the opposite direction are flipped and used. Rows of another language pair or
  domain are left out and counted.
- `--glossary-csv`: terms the glossary already has are skipped. A source term it
  translates differently is a conflict: the row keeps that entry's `term_id` and shows
  its current target in `existing_target`, so accepting the row replaces it.
- `--min-count` (default 3): the fewest pairs a term pair must share. `--limit`
  (default 200): the most rows written. New `term_id`s are `<prefix>-NNN`, after the
  highest number with that prefix in `--glossary-csv`. Without `--glossary-csv` they
  start at `<prefix>-001`, and the import (an upsert by `term_id`) would overwrite any
  stored entry with the same id. Pass the current glossary, or use a prefix it does not
  have.
- Only counts are printed. The terms and example pairs go to the output file and
  nowhere else. An existing `--out` file is not overwritten without `--force`.

**The output must be reviewed by a person before import.** The file is a glossary CSV
with an empty `decision` column, and the evidence for each row: `score`,
`source_count`, `pair_count`, other translations seen (`alternatives`) and an example
pair. Open it in Excel (it is UTF-8 with a BOM). Set `decision` to `accept` or `reject`,
correct the terms (they are lowercase, and a Thai target sometimes carries a word too
many, such as ระวางโทษจำคุก for "imprisonment"), and move a wrong alternative into
`forbidden_variants`. Then:

```bash
uv run parlance glossary import candidates.csv
```

Only `accept` rows are stored. A file with an empty or unknown decision is refused,
naming the line, by `glossary import` and by every `--glossary-csv` option. A glossary
CSV without a `decision` column loads as before.

**How good it is.** On the public insurance data (v0.2), 18 of 28 glossary terms (64%)
are in the top 100 candidates in each direction, short of the 70% target. 9 of the top 10
and 27 of the top 50 en→th candidates are usable terms. These are favourable numbers:
the glossary was drafted from the same documents and is not native-reviewed, and the
candidates were labelled by an LLM, not a native speaker. Japanese is weaker (35% in the
top 100) because its kanji compounds are not split into words. See
[Glossary candidate extraction](results.md#glossary-candidate-extraction).

## Translate a document

**Off by default.** Set `PARLANCE_DOCUMENT_TRANSLATION_ENABLED=true` (in `.env`) first.
Until then the UI has no Document tab, `POST /translate/document` answers 404, and
`parlance translate-document` stops with an error. A running server needs a restart.

Hand over a DOCX, a PDF or a page image (PNG/JPG) and get back a translated DOCX
that keeps the layout, plus a report. Each paragraph and table cell is translated with the same
glossary, translation memory and register as a single request. The default mode is
`document`: `full` plus document-level context (see below). `--mode full` uses only the
heading path and the previous paragraph as context.

```bash
uv run parlance translate-document policy.docx --from en --to th \
  --glossary-csv data/glossary.csv          # -> policy.th.docx + policy.th.docx.report.json
uv run parlance translate-document wording.pdf --from th --to en --out wording.en.docx
uv sync --extra ocr && uv run parlance translate-document claim-letter.jpg --from th --to en
curl -F file=@policy.docx -F source_lang=en -F target_lang=th \
  -o policy.th.docx -D - http://127.0.0.1:8000/translate/document
```

`POST /translate/document` takes a multipart upload (`file`, `source_lang`,
`target_lang`, optional `mode`, `domain`, `register`, `model`, and `features`, a
comma-separated feature set that replaces `mode`). It returns the
DOCX with the report as JSON in the `X-Parlance-Report` header. Leave `domain` out
for `insurance`; send it empty (`-F domain=`) for no domain.

In the UI, the same translation is the **Document** tab of the Translate page
(`/ui/translate/document`, also linked from the home page): upload the file, read the
report, download the DOCX and the report JSON ([Desktop UI](#desktop-ui)). Its
**Document context** checkboxes add `summary`, `defined_terms` or `window` to the chosen
mode.

### Document-level context

The `document` mode (ADR 0013) adds two features to `full`. Each can also be asked for
on its own with `--features`, as can a third, `defined_terms`:

| Feature | What the model gets | In `document` |
| --- | --- | --- |
| `summary` | A brief of the document (purpose, parties, register), written once by the translator model from the first 12,000 characters. It is capped at 800 characters. | yes |
| `window` | The source of the `PARLANCE_WINDOW_SIZE` (2) blocks before and after, and the model's own translations of the blocks before. | yes |
| `defined_terms` | The terms the document defines (`"X" means`, `“X” หมายความว่า`, `「X」とは`, `"X" là`), each with one rendering: the glossary's if it has the term, otherwise one the model proposes in one call. The output is checked for them (`defined_terms` in the result), apart from the glossary term check. | no (opt-in) |
| `stable_prefix` | Nothing new: `translate.v2`'s order only, for measuring | no |

All of them use the prompt template `translate.v2`, which puts the part that stays the
same for a whole document first, in the system message.
(`PARLANCE_DOCUMENT_TEMPLATE_VERSION=v3` uses `translate.v3` instead. That is v2 plus the
rules tried in tuning round 3, PAR-208.) With
`PARLANCE_PROMPT_CACHE=true` (the default), Anthropic models read that part from the
prompt cache after the first block, but only once it is 512 tokens or more. On the
public test sets that took `defined_terms` as well (19–34% cheaper). The `document`
mode's prefix alone was too short to cache.

What it costs:

- **Calls.** The summary is one extra call per document, and so is the defined-term
  proposal. Each costs about $0.01–0.02 on Sonnet 5.5, and both are in the report's
  usage. A failed call only adds a warning (`document_warnings`); the blocks are still
  translated.
- **Speed.** With `window`, each block needs the translations of the blocks before
  it, so **blocks are translated one at a time** and `--concurrency` has no effect. A
  long document takes about one model call's latency per block. Use `--mode full` when
  speed matters more.
- **Quality and cost.** Measured on the public insurance test sets (PAR-177,
  `docs/results.md`):
  - `document` against `full`: +0.7 chrF (en→th), +1.2 (th→en), +5.4 (en→ja) and
    +1.4 (ja→en), all significant.
  - It costs 1.38–1.71× as much per segment. Into English it is over the 1.5× limit
    set before the run, and kept anyway (ADR 0013).

With `only` (the README publisher's incremental mode), a block that is not
re-translated passes its existing translation to the next block's window.

| Input | What comes back |
| --- | --- |
| DOCX | The same file with each paragraph's text replaced. Styles, numbering and list levels, tables (merged and nested cells), headers and footers, images, page breaks and section layout are kept. |
| PDF with a text layer | A new DOCX rebuilt from the structure: title, headings, paragraphs, numbered clauses, bullet lists and tables (with merged cells), in reading order. Install Docling (`uv sync --extra docs`) for headings and tables; without it you get paragraphs and clauses only. Page layout, fonts and columns are not kept. |
| Scanned PDF, or scanned pages in a text PDF | Read by OCR (needs `uv sync --extra ocr`) and rebuilt like a text PDF: headings, paragraphs, clauses and tables, in page order. Without OCR, a PDF with no text at all is refused ("no text layer"), and scanned pages inside a text PDF are left out and listed in the report (`unread_pages`). |
| PNG or JPG (a photographed or scanned page) | Read by OCR, as one page. Without OCR, refused ("an image needs OCR"). |
| Anything else | Refused (HTTP 415). |

**OCR** is RapidOCR on onnxruntime (no torch), with a Thai and a Latin
recognition model chosen by the source language. `uv sync --extra ocr` installs
it. The Docling extra installs RapidOCR too, so `--extra docs` also turns OCR
on. RapidOCR downloads its models on first use, from modelscope.cn, which can
take minutes. To work offline, set `PARLANCE_OCR_MODELS_DIR`, run
`uv run parlance download-ocr-models` once while online, and the models stay
in that directory. `PARLANCE_OCR=off` turns OCR off. Scanned pages render at
`PARLANCE_OCR_DPI` (300), lowered for a page that would exceed the image pixel
limit. A page whose text is only a stamp (a page or Bates number) over a
full-page image counts as scanned. OCR only sees text
boxes, so layout comes from geometry:

- Lines side by side are table cells.
- A line that ran to the margin, followed closely by another, is one wrapped
  paragraph.
- A clearly taller line is a heading.
- Otherwise, each line is its own paragraph. When unsure it splits, because a
  wrong merge would mix two clauses.

On the clean synthetic fixtures, Thai comes back with about 2% character errors
(an occasional dropped tone mark) and no spaces inserted inside words; English
comes back exact. A real scan will do worse, so the report counts OCR-read
blocks (`ocr_blocks`). A Latin `0` read in a Thai number (`๑,000`) is turned
back into `๐`. Rotated pages and handwriting are not handled. Thai lines that
mix in Latin words or digits have not been measured yet. If the OCR engine is
installed but fails (no models, a download error), the API returns 503.

What is not kept:

- **Formatting inside a sentence.** A translation cannot be matched word for
  word to the source's runs, so each paragraph takes the formatting of its
  longest run. A bold term inside a sentence loses its bold. Tabs and line
  breaks inside a paragraph become spaces.
- **Not translated:** footnotes and endnotes, comments, text boxes, content
  controls, and field results such as page numbers (Word recomputes them).
  They stay in the source language.

For a Thai target, translated text gets a Thai-capable font (Tahoma, on Windows
and macOS). Paragraphs with no letters, such as amounts, dates in digits and
codes, are kept as they are and cost no model call.

**Report** (`report.json`, or the header): blocks translated, skipped and failed
(with the index and error type of each failed block), segments, glossary term
hits, misses and forbidden variants, term accuracy, translation memory hit rate,
tokens and cost, warnings, probable Thai over-splits, blocks read by OCR and
scanned pages left unread. It contains no
document text, so it is safe to log. A block whose model call fails stays in
the source language and is listed. The rest of the document is still
translated, and the CLI warns.

**Limits** (`.env`): `PARLANCE_DOCUMENT_MAX_MB` (20), `PARLANCE_DOCUMENT_MAX_PAGES`
(200 PDF pages), `PARLANCE_DOCUMENT_MAX_BLOCKS` (5000 paragraphs and cells) and
`PARLANCE_DOCUMENT_CONCURRENCY` (4 blocks at a time; with `window`, one), plus
`PARLANCE_DOCUMENT_MAX_IMAGE_MEGAPIXELS` (50), checked from the image header
before decoding. Over a limit, the API returns 413 and the CLI exits with an
error. Unreadable files, scans and images without OCR, and a bad language,
register or model return 422.

## Translations of the README

`README.th.md`, `README.ja.md` and `README.vi.md` are translated by Parlance from the
English `README.md`, which is the only original (PAR-121). They are generated, never
edited by hand: a content change goes into `README.md`, a wording fix goes in through
the review loop, and then the files are regenerated. The domain is `software-docs`
([domain card](../data/domains/software-docs/README.md)).

`parlance markdown translate` reads the Markdown, sends only its prose to the model
(code, URLs, HTML and table layout stay as they are) and writes each page with its
banner and the language switcher, from a record per language in
`data/domains/software-docs/translations/`. Commit `README.md` first: the banner names
the commit the translation was made from.

```bash
uv run parlance markdown translate README.md --to th,ja,vi   # after README.md changes
uv run parlance markdown status README.md                    # offline: stale? reviewed?
uv run parlance markdown review-sheet README.md --to th --out review.csv
uv run parlance markdown review-import README.md review.csv --to th --reviewer "Kanitin Krikriengsri"
uv run parlance markdown render README.md                    # rewrite pages from the records, no model call
```

**Re-translation is cheap.** A paragraph whose English text is unchanged is reused from
the record with no model call, and keeps its review status. Only new or changed
paragraphs are translated (with the reviewed Thai pairs as translation memory), are
marked unreviewed, and are what the next review sheet lists, so a reviewed Thai page
turns "partly reviewed" until they are reviewed. `--retranslate` translates every
unreviewed segment again; reviewed ones are always kept. The whole first run (three
languages, 70 segments each) cost $0.40 on Sonnet 5.5; each run's tokens and cost are
appended to the record.

**Review.** The sheet has one row per unreviewed segment, with the `{{n}}` tokens the
model saw (they stand for code, link targets and HTML; keep each one exactly once). Set
`action` to `approve`, or to `correct` with the corrected `target_text`. Import applies
the same checks as `parlance review import`, rejects a row whose `machine_output` no
longer matches (the segment was translated again since), writes every approved or
corrected pair to `data/domains/software-docs/translation_memory.csv` and re-renders all
pages. A language counts as reviewed only when every segment is approved or corrected.

**Checks.** `tests/unit/test_readme_translations.py` fails when `README.md` changed since
a translation was made (regenerate it), when a page differs from what its record
renders (it was edited by hand), when a banner or the switcher claims a review the
record does not show, or when a number or interval of the English README is missing
from a translation. `tests/unit/test_markdown_links.py` checks the translations' links.

## Audio and video (subtitles)

**Off by default.** Set `PARLANCE_MEDIA_TRANSLATION_ENABLED=true` (in `.env`) first.
Until then the UI has no Audio or video tab and `parlance translate-media` stops with an
error. A running server needs a restart.

Parlance can transcribe a recording and translate it into subtitles that keep
the original timings. Speech-to-text runs locally with
[faster-whisper](https://github.com/SYSTRAN/faster-whisper) (CTranslate2, no
torch), so the audio never leaves the machine. Only the transcript text goes
to the translation model, and that model can be local too.

```bash
uv sync --extra audio                          # faster-whisper + PyAV
uv run --extra audio parlance download-speech-models   # optional: fetch th,en models now
uv run --extra audio parlance translate-media call.mp4 --from th --to en --format both
# → call.en.srt, call.en.vtt, call.en.transcript.txt (source, translation, warnings per cue)
```

Or use the **Audio or video** tab under Translate in the UI (`/ui/translate/media`,
also linked from the home page): upload the recording, check the cues, and download the
same files. It goes through the same code as the command.

- **Formats.** Audio: `.wav .mp3 .m4a .flac .ogg .opus .aac .wma`. Video:
  `.mp4 .mov .mkv .webm .avi .m4v`, which needs `ffmpeg` on `PATH` to extract
  the audio. Output: SRT, WebVTT or both, plus a plain-text transcript.
- **Models.** Thai: Thonburian Whisper medium
  (`Vinxscribe/biodatlab-whisper-th-medium-faster`). English: Whisper
  `large-v3-turbo`. They download from Hugging Face on first use. Override
  them with `PARLANCE_SPEECH_TO_TEXT_MODELS='{"th": "large-v3"}'`. To keep
  models offline, set `PARLANCE_SPEECH_TO_TEXT_MODELS_DIR` and run
  `download-speech-models` once. `PARLANCE_SPEECH_TO_TEXT_DEVICE` is `auto`,
  `cpu` or `cuda`.
- **Translation.** Cues are translated a few at a time (`--window`), so each
  cue's neighbours are context; `--mode full` also passes the previous cues.
  `--mode`, `--model`, `--glossary-csv` and `--memory-file` work as in
  `translate`.
- **Limits.** Up to `PARLANCE_MEDIA_MAX_MB` (default 1024) and
  `PARLANCE_MEDIA_MAX_MINUTES` (default 120), in the CLI and the UI. The length is read
  from the file's header before anything is extracted or transcribed (a PCM WAV with the
  standard library, anything else with PyAV).
- **Timings are never changed.** A cue's translation stays on that cue's
  times; cues are never split or merged. Lines wrap at 42 visible characters
  for English and 35 for Thai (Thai vowel and tone marks don't count).

**Limits**

- The Thai default model is a third-party CTranslate2 conversion of
  Thonburian Whisper and is not pinned to a revision. PAR-89 recommended
  converting it ourselves; until then, pin it with
  `PARLANCE_SPEECH_TO_TEXT_MODELS_DIR`.
- Whisper can return long segments (one test clip gave a 16 s cue that needed
  four lines). A cue over two lines is flagged in the transcript, not split.
- Repeated text (a Whisper failure mode) is flagged per cue in the
  transcript, not removed. A cue whose translation call fails keeps its
  source text and is marked "not translated".
- No speaker labels, and no burned-in subtitles.
- Quality is measured on read speech only; see
  [Speech: transcription vs translation](results.md#speech-transcription-vs-translation).

## Development

```bash
uv run pytest                    # unit tests; any non-loopback network access fails the test
uv run pytest -n auto --dist worksteal   # the same unit tests in parallel (pytest-xdist)
uv run pytest -m integration     # needs docker compose up
uv run pytest -m local_llm       # needs a local LLM server (see docs/local-llm.md)
uv run pytest -m docling         # needs --extra docs (Docling models)
uv run pytest -m ocr             # needs --extra ocr (RapidOCR models)
uv run ruff check . && uv run ruff format --check . && uv run mypy
uv run pre-commit install
```

Optional extras pull in torch: `uv sync --extra docs` (Docling),
`--extra embed` (BGE-M3), `--extra comet` (COMET metric).
