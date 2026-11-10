# Parlance

**Context-aware translation for regulated industries.**

Machine translation without context is vague in ways that matter in regulated
work. The same term is translated three different ways in one document.
"Policy" becomes นโยบาย (government policy) instead of กรมธรรม์ (insurance
policy). "Deductible" turns into a tax term. A claims letter comes out in the
register of a legal contract. Parlance gives the model the context a
professional translator would use (an approved glossary, the surrounding
document, the target register, and earlier approved translations), then
**measures** whether that context helps: chrF against human references,
terminology accuracy against labelled expected terms, and cost and latency per
mode. Parlance translates Thai↔English documents from any domain. Insurance
(policy wording, claims letters, customer emails) is the best-supported one: it
is the domain with a glossary, translation memory and an LLM-reviewed test set.
Other text translates with no domain, and the cost of that is
[measured](#general-domain-vs-insurance). The design is language-agnostic and
media-agnostic: Japanese and Vietnamese, each paired with English, were added as
plug-in profiles to test that
([results](#japanese-and-vietnamese-four-more-directions)).

## Contents

- [Architecture](#architecture)
- [Quickstart](#quickstart)
  - [Domains](#domains)
  - [Desktop UI](#desktop-ui)
  - [Measuring translation memory](#measuring-translation-memory)
  - [Review loop](#review-loop)
  - [Confidence and needs-review flags](#confidence-and-needs-review-flags)
  - [Check existing translations](#check-existing-translations)
  - [Ablation study](#ablation-study)
  - [Is a difference real?](#is-a-difference-real)
  - [Run with a local model](#run-with-a-local-model)
  - [Audio and video (subtitles)](#audio-and-video-subtitles)
  - [Tracing with Langfuse](#tracing-with-langfuse)
  - [Development](#development)
- [Public test set](#public-test-set)
  - [Test set sizes](#test-set-sizes)
  - [Faster runs](#faster-runs)
- [Data rules](#data-rules)
- [Results](#results)
  - [Japanese and Vietnamese: four more directions](#japanese-and-vietnamese-four-more-directions)
  - [General domain vs insurance](#general-domain-vs-insurance)
  - [Which context feature helps (ablation)](#which-context-feature-helps-ablation)
  - [Local model vs cloud model](#local-model-vs-cloud-model)
  - [Cheaper model: Haiku 5.5 vs Sonnet 5.5](#cheaper-model-haiku-55-vs-sonnet-55)
  - [Review write-back](#review-write-back)
  - [Terminology QA on the human references](#terminology-qa-on-the-human-references)
  - [Speech: transcription vs translation](#speech-transcription-vs-translation)
  - [Needs-review flagging: can a reviewer skip most segments?](#needs-review-flagging-can-a-reviewer-skip-most-segments)
- [Known limitations (weekend 1)](#known-limitations-weekend-1)
- [Decisions](#decisions)

## Architecture

```mermaid
flowchart LR
    subgraph Input
        T[Plain text] --> S
        D[PDF / DOCX<br/>Docling · PyMuPDF] --> S
        AV[Audio / video<br/>faster-whisper] --> S
    end
    S[Source adapter<br/>→ Document blocks] --> SEG

    subgraph Pipeline
        SEG[Segment<br/>LanguageProfile] --> GL[Glossary lookup<br/>normalized match + rapidfuzz]
        GL --> TM[Translation memory<br/>pgvector + rapidfuzz]
        TM --> PB[Build prompt<br/>prompts/translate.v1.md]
        PB --> LLM[LLM call<br/>LiteLLM]
        GL -. google mode .-> GT[Google Translate v2]
        LLM --> PC[Post-check<br/>terms hit / missed / forbidden]
        GT --> PC
    end

    PC --> R[TranslationResult<br/>model · latency · tokens · cost · terms]

    PG[(Postgres 16 + pgvector<br/>glossary · translation memory)] --- GL
    PG --- TM
    PR[[Language profiles<br/>th · en]] --- SEG
    PR --- GL
    PR --- PC

    R --> CLI[Typer CLI]
    R --> API[FastAPI POST /translate]
    R --> EV[Eval harness<br/>chrF · term accuracy · COMET]
```

- **Language profiles** (`src/parlance/profiles/`) are plug-ins. Each one
  handles sentence splitting, tokenizing, normalizing, term-matching rules,
  registers (e.g. Thai ครับ/ค่ะ) and locale dates (Thai Buddhist-era years).
  The core never branches on a language code ([ADR 0004](docs/adr/0004-language-profiles.md)).
- **Modes** turn context features on one at a time: `plain` → `glossary` → `full`,
  with `google` as an external baseline. Terms are checked in **every** mode,
  so the modes can be compared directly. For ablation there are leave-one-out
  modes (`full-minus-domain`, `-glossary`, `-register`, `-context`, `-memory`)
  and custom feature sets (`--features glossary,memory`, labelled
  `llm[glossary+memory]`); see [Ablation study](#ablation-study).
- **Translation memory** (`full` mode) retrieves approved translations of
  similar segments: pgvector cosine search finds candidates, then a rapidfuzz
  ratio on profile-normalized text re-ranks them. Final score = 0.5 × cosine +
  0.5 × fuzzy; matches below `PARLANCE_MEMORY_MIN_SCORE` (0.5) are dropped and
  at most `PARLANCE_MEMORY_LIMIT` (3) go into the prompt. The embedder is
  `PARLANCE_EMBEDDER`: `hashing` (default, torch-free character trigrams,
  effectively a fuzzy matcher) or `bge-m3` (semantic, `--extra embed`).
- **One prompt template** is shared by all LLM modes, so the only difference
  between two modes is the feature being tested ([ADR 0005](docs/adr/0005-one-prompt-template-for-all-modes.md)).

## Quickstart

Requires [uv](https://docs.astral.sh/uv/) and Docker.

```bash
uv sync                                  # Python 3.12 + core deps (no torch)
cp .env.example .env                     # add ANTHROPIC_API_KEY or another LiteLLM provider key

docker compose up -d                     # Postgres 16 + pgvector; the migrate service applies Alembic
uv run parlance glossary import data/glossary.csv   # both directions; --one-way to opt out
uv run parlance memory import data/translation_memory.csv   # approved pairs; both directions

# Translate (add --dry-run to see the prompt without calling a model)
uv run parlance translate --mode glossary --from en --to th \
  "The insured must pay the premium before the grace period ends."

# Compare modes on the smoke set → runs/<timestamp>/{results.jsonl,summary.md,comparisons.json,manifest.json}
uv run parlance eval --set tests/fixtures/smoke.jsonl --modes plain,glossary,full
# Measure each context feature separately (see "Ablation study")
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

### Domains

A domain selects the glossary terms, translation memory examples and register
wording a translation uses (ADR 0010).

- **Default.** A request that names no domain uses `insurance`, the
  best-supported domain.
- **No domain.** For text from other areas, pass an empty domain: `--domain ""`
  on the CLI, `"domain": null` or `""` in the API, or "No domain" in the UI.
  The translation then uses no glossary or memory and neutral register wording.
  Any other name works too; it uses whatever data that domain has.
- **Adding a domain** needs no code:
  1. Import a glossary and translation memory whose `domain` column has the new
     name (`parlance glossary import`, `parlance memory import`). The UI's
     domain picker lists it from the data.
  2. Optionally, add `domain_instructions={"<name>": "<instruction>"}` to the
     register options in `src/parlance/profiles/` for domain-specific wording,
     as insurance does with "as in insurance policy wording".

### Desktop UI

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

| Page | What it does |
|---|---|
| **Translate** | Paste Thai or English text, pick the direction, domain and mode, and see the translation with the context it used: glossary terms found (and whether the output used them), translation memory examples and warnings. |
| **Review** | Load a sheet in the `parlance review import` format (CSV or JSONL) and go through it one segment at a time: approve, correct or skip. Approved and corrected segments are written to translation memory with your name as reviewer. |
| **Terminology QA** | Check an existing translation against the glossary, without translating again. Paste a source and target, or upload a pairs file in the `parlance qa --file` format (CSV or JSONL, up to 500 pairs). Each glossary term is marked in both texts: found, missing or wrong term used, with missing terms listed next to the target. A term matched fuzzily or inside a longer word ("license" in "licensed") is marked where it was matched and flagged as a loose match, so you can spot a false match. A batch shows the summary and only the pairs with a problem, and **Download report (CSV)** gives one row per term found (`pair_id`, `direction`, `source_term`, `approved_term`, `status`, `wrong_variant`). Same check as `parlance qa` and `POST /qa` (see [Check existing translations](#check-existing-translations)). |
| **Eval results** | Browse finished eval runs, both the committed write-ups in `docs/results/` and your local `runs/`. Each run shows the scores per mode and the difference vs `glossary`, plus the feature contribution table with 95% intervals and significance, cost and tokens. The tables use the same cells as the run's `summary.md`. You can open any test item to compare its source, reference and each mode's output. The test set's review status is shown on every page: v0.2 is LLM-reviewed, not native-reviewed. Read-only: the page never starts a run. |

![Eval results: an ablation run with the LLM-reviewed note](docs/images/ui/eval-run.jpg)

![Feature contribution with intervals and significance](docs/images/ui/eval-contribution.jpg)

![One test item: Thai source and English reference wrap cleanly](docs/images/ui/eval-item-thai.jpg)

Thai renders with the Windows Thai font (Leelawadee UI, then Noto Sans Thai,
Sarabun or Tahoma). Lines break at word boundaries using the browser's Thai
dictionary, so words are not split. The UI never logs source or target text,
the same rule as tracing: errors are logged by type only.

### Measuring translation memory

`uv run parlance eval --set … --modes glossary,full` reports, per pair and mode,
the **TM hit rate** (items whose prompt had at least one memory example) next
to chrF and terminology accuracy, plus a **Difference vs `glossary`** table.
`results.jsonl` records the examples, their count and scores per item. The
manifest records the memory source, embedder, limit, minimum score, a snapshot
(row count + sha256 of row content hashes) and the leakage rule.

Leakage guard: a test item can never retrieve itself. Memory entries whose
normalized source text occurs in the item's source, or whose normalized target
text occurs in the item's reference, are skipped before the limit applies.
This holds for every entry, whatever its origin (imported or reviewed).

### Review loop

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
[Review write-back](#review-write-back)).

### Confidence and needs-review flags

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
  [the spike](docs/results/2026-11-10-qe-spike-oic-v0.2/README.md).
- **Decision:** `confidence` (0–1), `needs_review` and `reasons`, plus a document-level
  `review` count (`flagged` of `total`).

How the decision is made (`parlance.quality.confidence`):

- A missed glossary term, a forbidden variant, lost numbering, a distrusted
  transcription or an output much longer than the source (or with added markdown)
  **always** flags the segment (confidence 0).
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

### Check existing translations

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
[Terminology QA on the human references](#terminology-qa-on-the-human-references)
for a run on the public test set.

### Ablation study

`full` switches on five context features at once, so `full` vs `glossary` says
*that* context helps, not *which* feature. An ablation run answers that:

```bash
uv run parlance eval --set tests/fixtures/smoke.jsonl --ablation \
  --glossary-csv data/glossary.csv --memory-file data/translation_memory.csv
```

`--ablation` expands to `glossary`, `full` and one `full-minus-<feature>` mode
per feature in `full` (seven modes). Before starting, it prints the list and the
estimated number of model calls: one per item per mode, so items × 7 (retries
are not counted). It replaces `--modes`. Add `--features a,b` (repeatable) to
include custom feature sets as well.

`summary.md` then has a **Feature contribution** table per language pair. Each
row is `full` minus `full-minus-<feature>`, which is that feature's marginal
contribution *given all the others*:

- **Δ chrF / Δ Term acc. (pp)**: positive means the feature helps.
- **Δ Forbidden**: negative means the feature prevents banned variants.
- **Δ Cost / Δ Avg latency**: what the feature adds (longer prompts cost more).
- **Errors (full / without)**: errored items are excluded from both sides.
  Δ chrF and Δ Term acc. are computed on the items both modes translated (see
  [Is a difference real?](#is-a-difference-real)). The other deltas come from
  the main table, so if the counts differ, those deltas cover different items.

Leave-one-out deltas do not add up to `full` minus `plain`: features overlap
(e.g. memory examples already use approved terminology, so removing the glossary
may cost little while memory is on). On the synthetic smoke set the deltas only
show that the pipeline works; small differences on 10 items are noise. If a run
has only some of the modes, the table shows the features it can and a note
names the modes to add. The manifest's `feature_sets` records the exact flags of
every mode and feature set in the run.

### Is a difference real?

On a few dozen items, a +1 chrF gain can be noise. Every Δ chrF and Δ Term acc.
cell in the **Difference vs `glossary`** and **Feature contribution** tables
therefore reads like `+1.8 [+0.4, +3.1] *`:

- The **difference** and its **95% confidence interval** come from a paired
  bootstrap over items. Only items that both modes translated successfully are
  used (**Paired N**). Corpus chrF is recomputed for every resample; it is never
  an average of sentence scores.
- **p chrF / p Term** are two-sided p-values from a paired approximate
  randomization test (the test behind sacrebleu's `--paired-ar`).
- **`*`** marks p < 0.05 after Holm correction within each table, language pair
  and metric. Without correction, an ablation run's five comparisons per metric
  would give a false positive about a fifth of the time.
- A **Small sample** note appears when any comparison has fewer than 50 paired
  items.

`comparisons.json` in the run directory has every comparison: pair, mode,
baseline, metric, paired N, difference, interval, and raw and adjusted p-values.
Resampling is deterministic. `--seed` (fixed default), `--bootstrap-resamples`
(1000) and `--permutation-trials` (10,000) are recorded in the manifest under
`significance`. See [ADR 0006](docs/adr/0006-paired-significance-for-eval.md).

Optional extras pull in torch: `uv sync --extra docs` (Docling),
`--extra embed` (BGE-M3), `--extra comet` (COMET metric).

### Run with a local model

Personal and health data often must not leave your servers. Parlance calls
every model through LiteLLM, so a model on your own machine (Ollama, vLLM,
LM Studio) needs only two settings:

```bash
PARLANCE_LLM_MODEL=ollama_chat/qwen3:8b
PARLANCE_LLM_API_BASE=http://localhost:11434
```

To measure what a local model loses against the cloud model, and how much
glossary and memory win back, run both in one eval. The summary then adds a
**Model comparison** table with intervals:

```bash
uv run parlance eval --set data/public/v0.2/test_set.jsonl \
  --modes plain,glossary,full --models ollama_chat/qwen3:8b \
  --glossary-csv data/public/v0.2/glossary.csv \
  --memory-file data/public/v0.2/translation_memory.csv
```

**[Integrating a local LLM](docs/local-llm.md)** is the full guide. It
covers server setup, timeouts, the smoke test, comparing with the cloud
model, cost for local models, numbering failures, the HTTP API, what the
manifest records, a settings reference and troubleshooting. Results for
`qwen3:8b` are under [Local model vs cloud model](#local-model-vs-cloud-model).

### Audio and video (subtitles)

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
  [Speech: transcription vs translation](#speech-transcription-vs-translation).

### Tracing with Langfuse

Parlance can send one trace per translation to [Langfuse](https://langfuse.com):
the pipeline stages (segment, glossary lookup, translation memory, prompt,
model call, post-check) with timings, and on the model call the model, tokens
and cost. It is off unless you set both keys, and the core install never
depends on it.

```bash
uv sync --extra langfuse   # not together with --extra comet: they need different protobuf versions
```

```bash
LANGFUSE_PUBLIC_KEY=pk-lf-...
LANGFUSE_SECRET_KEY=sk-lf-...
LANGFUSE_HOST=https://cloud.langfuse.com   # or your own server; this is the default
```

`translate` and `eval` then send their traces, and so does the HTTP API.
Every trace of an eval run has the run id as its session (the same name as
`runs/<run id>/`), the tag `eval`, and the item id and variant. In Langfuse,
open the session to see one run. Setting only one key, or setting the keys
without the extra installed, stops with an error instead of running untraced.

**What is sent.** By default, metadata only: stage names and timings, mode,
language pair, domain, model, segment and term counts, warning count, tokens
and cost. No source text, prompts, outputs or glossary terms. A failed stage
reports its exception type, not its message, because provider errors can
repeat the request. Claims letters carry personal and health data (PDPA), so
keep this default for real documents.

To debug a bad output, you can also send the source text, the full prompt,
the raw model answer and error messages:

```bash
PARLANCE_TRACE_CONTENT=true
```

Use this only with test data, or with a Langfuse server you are allowed to
store that data on.

**Self-hosting.** To keep traces on your own servers, run Langfuse yourself
([self-hosting guide](https://langfuse.com/self-hosting); a single machine
runs it with Docker Compose). Then set `LANGFUSE_HOST` to its URL. With
a local model and a self-hosted Langfuse, neither text nor traces leave
your network.

### Development

```bash
uv run pytest                    # unit tests; any non-loopback network access fails the test
uv run pytest -m integration     # needs docker compose up
uv run pytest -m local_llm       # needs a local LLM server (see docs/local-llm.md)
uv run ruff check . && uv run ruff format --check . && uv run mypy
uv run pre-commit install
```

## Public test set

[`data/public/v0.2/`](data/public/v0.2/README.md) (`oic-insurance-acts`) has
622 items (311 en→th, 311 th→en) from the Life Insurance Act B.E. 2535: the
Thai text and the Office of Insurance Commission's English translation,
aligned section by section. It comes with a 28-term glossary and 59
translation memory pairs from other documents (the No. 4 amending Acts).
The sources are public law (Thai Copyright Act s.7) and every file's URL,
checksum and licence basis is in `sources.json`. Every item is **reviewed,
by an LLM, not a native speaker**: two ChatGPT reviewers, Cohen's κ 0.76 on
a 120-item overlap; 18 items were rejected and 29 fixed. See the dataset
README for the review and the set's limits (statute text only,
sister-document memory). [`v0.1`](data/public/v0.1/README.md) is the same
build before review (640 items), kept frozen so its results stay
reproducible.

```bash
uv run parlance eval --set data/public/v0.2/test_set.jsonl --modes plain,glossary,full \
  --glossary-csv data/public/v0.2/glossary.csv --memory-file data/public/v0.2/translation_memory.csv
```

Three more sets test other languages and general text. All are **unreviewed**:
no native speaker and no LLM has checked them, and their glossaries are drafts.

| Folder | Dataset | Languages | Items | Source | Review |
|---|---|---|---|---|---|
| [`ja-v0.1`](data/public/ja-v0.1/README.md) | `jlt-insurance-acts@0.1` | en↔ja | 668 (334 per direction), 23-term glossary, 391 memory pairs | Insurance Act (Act No. 56 of 2008) with the Ministry of Justice's unofficial English, Japanese Law Translation database (PDL 1.0) | unreviewed |
| [`vi-v0.1`](data/public/vi-v0.1/README.md) | `fleurs-vi-en@0.1` | en↔vi | 694 (347 per direction), 26-term glossary, 149 memory pairs | FLEURS / FLoRes-101 sentences, **general domain** (news, travel; no redistributable English insurance text was found), CC BY-SA 4.0 | unreviewed |
| [`th-fleurs-v0.1`](data/public/th-fleurs-v0.1/README.md) | `fleurs-th-en@0.1` | en↔th | 698 (349 per direction), 22-term glossary, 148 memory pairs | FLEURS / FLoRes-101 sentences, **general domain** (news, travel, encyclopedia): the general-domain counterpart of the Thai insurance sets (PAR-109), CC BY-SA 4.0 | unreviewed |

### Test set sizes

A full run is the most precise but costs about an hour and USD 8 (Claude in
three modes plus Google). Two smaller fixed versions sit next to it:

| Size | File | Items (per direction) | Time | Cost | Reliably shows a difference of | Use for |
|---|---|---|---|---|---|---|
| S | `test_set.s.jsonl` | 50 (25) | ~5 min | ~USD 0.65 | ~3–4 chrF | checking a change broke nothing |
| M | `test_set.m.jsonl` | 150 (75) | ~15 min | ~USD 2 | ~2 chrF | everyday comparisons of settings or models |
| L | `test_set.jsonl` | 622 (311) | ~64 min | ~USD 8 | ~1 chrF | published results |

Time and cost are for the baseline's modes; without Google, about 40% less.
S and M mirror the full set by direction, by whether an item has glossary
terms and by whether translation memory finds a match for it, and S is
inside M. They are fixed (seed and hashes in `subsets.json`), so runs on the
same size compare over time; the summary names the subset. Swap the file in
`--set` to use one:

```bash
uv run parlance eval --set data/public/v0.2/test_set.m.jsonl --modes plain,glossary,full \
  --glossary-csv data/public/v0.2/glossary.csv --memory-file data/public/v0.2/translation_memory.csv
```

`--limit N` is not a substitute: it takes the first N items, which are all
en→th from the start of the Act. Regenerate the subsets with
`uv run parlance dataset subset data/public/v0.2/test_set.jsonl` (sizes and
seed are options); don't edit them by hand.

### Faster runs

`--concurrency N` keeps up to N model calls in flight at once instead of one
(the default). Results are written in item order and are the same as a
sequential run's, so metrics and significance tests don't change; only the
progress lines come out in the order calls finish. The manifest records the
value.

A call that hits a provider rate limit (HTTP 429) waits and is retried, up to
6 times, with exponential backoff and jitter (2 s, 4 s, 8 s, … up to 60 s);
other errors are recorded per item as before. The summary's **Concurrency**
line counts the retries. Many retries mean the run is faster than your
account's limit allows; lower `--concurrency`.

| Model | Start with | Why |
|---|---|---|
| Cloud (e.g. `anthropic/claude-sonnet-5-5`) | `--concurrency 8` | Each call mostly waits on the network. Raise it while the run gets faster and rate-limit retries stay few. |
| Local, one GPU (Ollama) | `--concurrency` = `OLLAMA_NUM_PARALLEL` (default 1) | The server runs that many requests at once and queues the rest. Raising `OLLAMA_NUM_PARALLEL` multiplies the context memory. See [docs/local-llm.md](docs/local-llm.md#parallel-requests). |

```bash
uv run parlance eval --set data/public/v0.2/test_set.m.jsonl --modes plain,glossary,full   --glossary-csv data/public/v0.2/glossary.csv --concurrency 8
```

How v0.1 is built from its sources (`dataset download`, `dataset build`) and
how v0.2 adds the review are in the dataset READMEs.

Review round trip (`dataset review-export`, `review-import`,
`review-agreement`) and the decisions reviewers make are described in
[`docs/dataset-review-guideline.md`](docs/dataset-review-guideline.md). How
sources are chosen and aligned: [ADR 0007](docs/adr/0007-public-test-set-from-oic-insurance-law.md).

## Data rules

- No client or confidential data, ever. Only public bilingual documents or
  synthetic text.
- `data/raw/` and `runs/` are git-ignored.
- `data/glossary.csv` (15 terms), `data/translation_memory.csv` (12 segment
  pairs) and `tests/fixtures/smoke.jsonl` (10 segments) are **synthetic
  smoke-test fixtures**, marked as such (`origin` = `synthetic`).
- `data/public/<version>/` holds public test sets built from documents listed
  with source and licence in its `sources.json` (`origin` = `public`).

Glossary CSV: `term_id, source_lang, target_lang, [source_locale, target_locale,]
domain, source_term, target_term, forbidden_variants (pipe-separated), notes`.
Empty locale means any locale. Each row is one direction; `glossary import`
also stores the reverse by default (`--one-way` to disable). Forbidden
variants are not reversed.

Translation memory (`.csv` or `.jsonl`): `source_lang, target_lang,
[source_locale, target_locale,] domain, source_text, target_text, origin
("public" | "synthetic")`. Empty locale means the language profile's default
locale (en-GB, th-TH); search matches locales exactly. Each row is one
direction; `memory import` also stores the reverse by default (`--one-way` to
disable), because an approved pair is a valid example both ways. Source texts
are embedded with `PARLANCE_EMBEDDER` and the embedder name is stored with each
vector. Re-importing the same rows adds nothing (unique content hash).

Test set JSONL: `id, source_lang, target_lang, [source_locale, target_locale,]
domain, doc_id, context_before, source, reference, register, expected_terms[]
(glossary term_ids), origin ("public" | "synthetic"), [review_status
("pending" | "approved" | "fixed")]`. Rejected items are removed, not kept
with a status.

## Results

Baseline on the public test set `oic-insurance-acts@0.2` (622 items, 311 per
direction, all reviewed), run on 2026-11-07. The run's manifest, summary and
comparisons are in [`docs/results/2026-11-07-baseline-oic-v0.2/`](docs/results/2026-11-07-baseline-oic-v0.2/).

| Run setting | Value |
|---|---|
| Dataset | `oic-insurance-acts@0.2`, sha256 `0eb34ffc7264591b0c5379620c888bda0c2edd2f18047819e423511b1bb0b849` |
| Model | `anthropic/claude-sonnet-5-5`, requested temperature 0 |
| Prompt template | `translate.v1@8efe4b52` |
| Code | git `58f8786` |
| Translation memory | `data/public/v0.2/translation_memory.csv` (118 rows), hashing embedder, limit 3, min score 0.5, leakage guard on |
| Significance | paired bootstrap (1,000 resamples) and approximate randomization (10,000 trials), Holm-corrected, seed 20261107 |

> **Reviewed by an LLM, not a native speaker.** References and expected
> terms were checked by two ChatGPT reviewers (Cohen's κ 0.76), not by a
> native insurance translator. Statute text only; see the
> [dataset card](data/public/v0.2/README.md) for the review and limits.

| Pair | Mode | chrF | Term acc. | Forbidden | Cost / 1k segments (USD) |
|---|---|---|---|---|---|
| en→th | google | 62.7 | 80% | 0 | 6.00 |
| en→th | plain | 74.8 | 92% | 0 | 2.46 |
| en→th | glossary | 73.2 | 100% | 0 | 2.74 |
| en→th | full | **78.4** | 100% | 0 | 4.02 |
| th→en | google | 61.9 | 87% | 0 | 4.54 |
| th→en | plain | 67.2 | 83% | 0 | 1.66 |
| th→en | glossary | 67.8 | 100% | 0 | 1.78 |
| th→en | full | **67.9** | 100% | 0 | 2.51 |

Difference from `glossary`, with 95% intervals (`*` = p < 0.05 after Holm
correction):

| Pair | Mode | Δ chrF | Δ Term acc. (pp) |
|---|---|---|---|
| en→th | full | +5.2 [+4.3, +6.0] * | +0 |
| en→th | plain | +1.5 [+0.7, +2.4] * | −8 [−11, −6] * |
| en→th | google | −10.6 [−11.8, −9.4] * | −20 [−24, −16] * |
| th→en | full | +0.1 [−0.4, +0.7] | −0 [−1, +0] |
| th→en | plain | −0.6 [−1.0, −0.2] * | −17 [−21, −13] * |
| th→en | google | −5.9 [−6.6, −5.1] * | −13 [−16, −10] * |

How to read it:

- **The glossary fixes terminology, not overall chrF.** Without it the model
  uses the approved term 92% (en→th) and 83% (th→en) of the time; with it,
  100%. chrF barely moves, and in en→th it is lower than `plain` (−1.5).
- **`full` gains +5.2 chrF in en→th and nothing measurable in th→en.** That
  matches the translation memory hit rate (59% vs 25% of items). The
  [ablation run](#which-context-feature-helps-ablation) separates the
  features: the en→th gain is translation memory.
- **Term accuracy is partly by construction.** Expected terms are labelled
  only where the reference uses the glossary's target term, so modes that
  are given the glossary are scored against the same glossary.
- **Latency:** about 2.2 s (en→th) and 1.7 s (th→en) per item for the LLM
  modes, 0.18 s for Google.

**Compared with v0.1.** The same settings on the unreviewed v0.1 (640 items;
[`docs/results/2026-11-07-baseline-oic-v0.1/`](docs/results/2026-11-07-baseline-oic-v0.1/))
gave the same picture: `full` vs `glossary` +4.6 [+3.8, +5.5] in en→th and
+0.3 [−0.2, +0.8] in th→en. The review removed 18 items and corrected 29,
and the en→th gain held (+5.2 on v0.2). The two runs score different item
sets, so compare their conclusions, not their decimals.

**Run time and cost.** This run (622 items × 4 modes = 2,488 translations,
one at a time) took **about 64 minutes** from start to finish (manifest
`started_at` 14:00:11 to `finished_at` 15:03:52 UTC). Almost all of it is the
three LLM modes. Cost:

| Part | Calls | Cost (USD) |
|---|---|---|
| LLM, `claude-sonnet-5-5` (plain, glossary, full) | 1,866 | about 4.72 |
| Google Translate v2 | 622 | about 3.28 |
| Total | 2,488 | about 7.99 |

An `--ablation` run adds five `full-minus-*` LLM modes on top (3,110 more
calls); run one at a time, expect roughly another 1.5–2 hours and USD 9–10
at the same rates. The [ablation run](#which-context-feature-helps-ablation)
below, at `--concurrency 8`, took 20 minutes, and its five `full-minus-*`
modes cost USD 9.46.

**Rerun with `--concurrency 8`.** The same run repeated with 8 calls in
flight
([`docs/results/2026-11-08-baseline-concurrent-oic-v0.2/`](docs/results/2026-11-08-baseline-concurrent-oic-v0.2/))
took **7.8 minutes instead of 64** (8.2x faster) for the same cost (about
USD 7.98), with no errors and no rate-limit retries. Every prompt was the
same as in the first run (same input tokens and translation memory matches
on all 2,488 calls) and results are in the same order, but the provider's
answers were not: 449–484 of 622 outputs differ per LLM mode even at
requested temperature 0 (and 24 of 622 Google outputs). Per-mode chrF moved
by at most 0.7 and term accuracy by at most 1 point; the conclusions above
hold, except that two small differences changed significance: `full` vs
`glossary` in th→en is now +0.7 [+0.2, +1.2] * (was +0.1, not significant),
and `plain` vs `glossary` in en→th is +0.7 [−0.0, +1.6] (was +1.5 *).
Differences under about 1 chrF are within what two runs of this model give
on this set; don't read much into them.

### Japanese and Vietnamese: four more directions

Does the pipeline work for languages it was not built around? Japanese and
Vietnamese were added as profiles (ADR 0004) and each test set was run in full in
`plain`, `glossary` and `full` on 2026-11-10 with the local model. Manifests,
summaries and comparisons are in
[`docs/results/2026-11-10-baseline-jlt-ja-v0.1/`](docs/results/2026-11-10-baseline-jlt-ja-v0.1/)
and
[`docs/results/2026-11-10-baseline-fleurs-vi-v0.1/`](docs/results/2026-11-10-baseline-fleurs-vi-v0.1/).

| Run setting | Value |
|---|---|
| Model | `ollama_chat/qwen3:8b` (8.2B, Q4_K_M, digest `500a1f067a9f`), thinking off, requested temperature 0, on the desktop GPU of the [local-model run](#local-model-vs-cloud-model) |
| Datasets | `jlt-insurance-acts@0.1` (sha256 `dff64fcd29a0…`), `fleurs-vi-en@0.1` (sha256 `28833eae3acc…`), each with its own glossary and memory (hashing embedder, limit 3, min score 0.5, leakage guard on) |
| Code | git `e4e03c8` (ja) and `210e6c1` (vi), prompt `translate.v1@8efe4b52` |
| Significance | as in the baseline above (seed 20261107), Holm-corrected |
| Errors | model timeouts after 60 s: 1 of 2,004 calls (ja), 5 of 2,082 (vi, all en→vi; that run shared the GPU with another run, so its latencies are not comparable). Comparisons use the items both modes translated. |

> **Unreviewed, not native-reviewed.** Neither set has been checked by a native
> speaker or an LLM; references are the publishers' translations and expected
> terms come from draft glossaries. Japanese is statute text (the English
> reference is the Ministry of Justice's unofficial translation); Vietnamese is
> general-domain FLoRes text, which models may have seen in training. One local
> model; the numbers are not comparable with the Claude results above.

| Pair | Mode | chrF | Term acc. | TM hit rate | Forbidden |
|---|---|---|---|---|---|
| en→ja | plain | 26.6 | 45% | – | 111 |
| en→ja | glossary | 32.8 | 90% | – | 0 |
| en→ja | full | **39.5** | 89% | 71% | 1 |
| ja→en | plain | 50.9 | 58% | – | 0 |
| ja→en | glossary | 58.8 | 98% | – | 0 |
| ja→en | full | **59.2** | 96% | 5% | 0 |
| en→vi | plain | 56.4 | 91% | – | 0 |
| en→vi | glossary | 56.4 | 99% | – | 0 |
| en→vi | full | 56.3 | 100% | 8% | 0 |
| vi→en | plain | **61.0** | 92% | – | 0 |
| vi→en | glossary | 60.9 | 98% | – | 0 |
| vi→en | full | 60.5 | 97% | 6% | 0 |

Difference from `glossary`, with 95% intervals (`*` = p < 0.05 after Holm
correction):

| Pair | Mode | Δ chrF | Δ Term acc. (pp) |
|---|---|---|---|
| en→ja | full | +6.6 [+5.4, +7.9] * | −1 [−3, +2] |
| en→ja | plain | −6.2 [−8.7, −4.4] * | −45 [−49, −42] * |
| ja→en | full | +0.4 [−0.3, +1.1] | −2 [−4, −1] * |
| ja→en | plain | −8.0 [−9.1, −7.0] * | −40 [−43, −37] * |
| en→vi | full | −0.1 [−0.7, +0.4] | +1 [+0, +3] |
| en→vi | plain | −0.0 [−0.3, +0.3] | −8 [−13, −3] * |
| vi→en | full | −0.4 [−0.8, +0.1] | −1 [−3, +0] |
| vi→en | plain | +0.1 [−0.3, +0.4] | −6 [−11, −2] * |

How to read it:

- **The pipeline ran in all four directions without changing the profile
  protocol.** Each language is one profile module; the other changes it needed
  are listed in [ADR 0004](docs/adr/0004-language-profiles.md#validation-japanese-and-vietnamese-par-47-2026-11-10).
  No Japanese output lost its `[n]` numbering; one en→vi output did.
- **On Japanese law the glossary matters a lot.** Without it the model uses the
  Ministry's term about half the time (45% en→ja, 58% ja→en), and 111 en→ja
  outputs use a banned variant (e.g. 保険会社 "insurance company" for the legal
  party 保険者). With it, chrF rises by 6 to 8 points in both directions.
- **Translation memory helps where it matches.** `full` adds +6.6 chrF in en→ja
  (71% of items get a memory example) and nothing measurable in ja→en (5%), the
  same pattern as en→th and th→en.
- **On general-domain Vietnamese the context changes little.** chrF is flat
  across modes. The glossary lifts term accuracy by 6 to 8 points, from a high
  start (91–92%) because the model already knows common words such as Hoa Kỳ or
  Trái Đất, and memory rarely matches (6–8%). The set shows that en↔vi works end
  to end; it says little about what context is worth for Vietnamese insurance text.

### General domain vs insurance

Parlance translates text from any domain, but insurance is the only domain with
a glossary, translation memory and an LLM-reviewed test set (ADR 0010). How much does
that cost a user who translates something else, and what is the insurance
context worth? Two runs on 2026-11-10, with the same model and settings as the
baseline, answer this (PAR-109). Manifests, summaries and comparisons are in
[`docs/results/2026-11-10-general-fleurs-th-v0.1/`](docs/results/2026-11-10-general-fleurs-th-v0.1/)
and [`docs/results/2026-11-10-domain-oic-v0.2/`](docs/results/2026-11-10-domain-oic-v0.2/).

| Run setting | Value |
|---|---|
| Datasets | General: `fleurs-th-en@0.1`, M subset (150 items, 75 per direction; sha256 `9f37eb5476e3…`). Insurance: `oic-insurance-acts@0.2`, all 622 items (sha256 `0eb34ffc7264…`) |
| Model | `anthropic/claude-sonnet-5-5`, requested temperature 0, `--concurrency 8`; 0 errors, 0 rate-limit retries |
| Prompt template | `translate.v1@8efe4b52`, as in the baseline |
| Code | git `98703ba`. The `-dirty` flag in the manifests comes from uncommitted documentation only (PAR-110) |
| No domain | `--no-domain` variants (PAR-107) send each request with no domain: no glossary, no memory, neutral register wording. Term accuracy is still scored against the item's own glossary |
| Translation memory | Each set's own file, hashing embedder, limit 3, min score 0.5, leakage guard on |
| Run time and cost | 2 and 7.5 minutes; USD 0.80 (600 calls) and USD 4.82 (1,866 calls) |

> **Not native-reviewed.** The general set is **unreviewed**: its references
> are FLoRes-101's professional translations, which we have not checked, and its
> glossary is a draft. The insurance set was **reviewed by an LLM, not a native
> speaker** (see the baseline above). FLoRes sentences are public and may have
> been seen in training. The two sets are different texts, so compare each
> set's rows with each other, not one set's absolute chrF with the other's.

Each mode's score, with a 95% bootstrap interval over that mode's items:

| Set | Pair | Mode | chrF | Term acc. |
|---|---|---|---|---|
| general (no domain) | en→th | plain-no-domain | 57.7 [55.1, 60.1] | 84% [68%, 100%] |
| general (no domain) | en→th | full-no-domain | 57.1 [54.6, 59.3] | 84% [67%, 100%] |
| general (no domain) | th→en | plain-no-domain | 66.2 [63.5, 69.0] | 95% [83%, 100%] |
| general (no domain) | th→en | full-no-domain | 64.5 [61.7, 67.5] | 100% [100%, 100%] |
| insurance | en→th | plain | 74.6 [73.5, 75.7] | 92% [89%, 94%] |
| insurance | en→th | full-no-domain | 75.3 [74.2, 76.5] | 93% [90%, 95%] |
| insurance | en→th | full (domain `insurance`) | **78.6** [77.5, 79.6] | 100% [100%, 100%] |
| insurance | th→en | plain | 67.2 [66.3, 68.1] | 83% [79%, 87%] |
| insurance | th→en | full-no-domain | 67.1 [66.2, 68.0] | 84% [80%, 87%] |
| insurance | th→en | full (domain `insurance`) | **68.1** [67.1, 69.0] | 100% [99%, 100%] |

General-set term accuracy rests on only 17 (en→th) and 18 (th→en) items with a
labelled term, so its intervals are wide.

What the insurance domain adds on insurance text: `full` minus `full-no-domain`,
paired over 311 items per direction (`*` = p < 0.05 after Holm correction):

| Pair | Δ chrF | Δ Term acc. (pp) |
|---|---|---|
| en→th | **+3.3 [+2.6, +4.0]** * | **+7 [+5, +10]** * |
| th→en | **+1.0 [+0.4, +1.5]** * | **+16 [+13, +19]** * |

How to read it:

- **Translating insurance text with no domain loses the context's whole gain.**
  `full-no-domain` scores like `plain`: within 0.7 chrF and 1 point of term
  accuracy in both directions. That is expected, because with no domain all that
  is left to add is neutral register wording and document context, and the
  ablation found neither has a measurable effect. The domain's
  glossary, memory and wording are worth +3.3 chrF and +7 pp of terminology in
  en→th, and +1.0 chrF and +16 pp in th→en. This matches the
  [ablation](#which-context-feature-helps-ablation): memory brings the en→th
  chrF, the glossary brings the terminology.
- **Outside insurance, Parlance works as a plain translator.** On general Thai
  text, no-domain translation scores 57.7 chrF in en→th and 66.2 in th→en, with
  no errors and no broken numbering. That is lower than on insurance statutes
  (74.6 and 67.2 for `plain`), but the texts differ: short news and travel
  sentences against long, formulaic legal text. So this is not a measure of a
  domain penalty. It is the level a user can expect today when no domain data
  exists.
- **The model is not fully deterministic.** `plain` and `plain-no-domain` send
  identical prompts, because `plain` uses no domain, glossary or register. Yet
  on the general set they differ by +1.1 and +0.4 chrF (paired, neither
  significant), and by 11 points of term accuracy on 17 en→th items.
  Treat general-set differences under about 1 chrF as noise.
- **What would close the gap** is the same as for insurance: a glossary and
  approved translations for the new domain (see "Adding a domain" in
  [`agent/docs/architecture.md`](agent/docs/architecture.md#domains)). The
  general set's draft glossary and memory are too small to show it: run with
  its `general` domain, `full` adds 1.0 chrF or less (p > 0.27).

### Which context feature helps (ablation)

`full` turns on five features at once: domain, glossary, register, document
context and translation memory. To find which of them make the difference, one
run on the same v0.2 set (622 items) translated every item with `glossary`,
`full`, and `full` with each feature removed in turn (`--ablation`, 7 modes,
4,354 translations), on 2026-11-08. Manifest, summary and comparisons are in
[`docs/results/2026-11-08-ablation-oic-v0.2/`](docs/results/2026-11-08-ablation-oic-v0.2/).

| Run setting | Value |
|---|---|
| Dataset and memory | as in the baseline above (`oic-insurance-acts@0.2`, 118 memory rows, hashing embedder, limit 3, min score 0.5, leakage guard on) |
| Model | `anthropic/claude-sonnet-5-5`, requested temperature 0 |
| Code | git `f7a1315`, prompt `translate.v1@8efe4b52` |
| Concurrency | 8; 0 errors, 0 rate-limit retries |
| Significance | as in the baseline above (seed 20261107), Holm-corrected over the five features per pair and metric |

> **Reviewed by an LLM, not a native speaker**, like the baseline above.
> One model, statute text only.

What each feature adds: `full` minus `full` without that feature, with 95%
intervals (`*` = p < 0.05 after Holm correction). p chrF and p Term are the
Holm-corrected p-values (paired approximate randomization). Paired N is 311
items per pair for chrF and 187 items with labelled terms for term accuracy.
Δ Cost is per 1,000 segments; `full` itself costs USD 4.03 (en→th) and 2.52
(th→en).

| Pair | Feature | Δ chrF | Δ Term acc. (pp) | p chrF | p Term | Δ Cost / 1k segments (USD) |
|---|---|---|---|---|---|---|
| en→th | memory | **+3.6 [+3.0, +4.4]** * | +0 [+0, +0] | <0.001 | 1.000 | +1.05 |
| en→th | glossary | +0.4 [−0.2, +0.9] | **+7 [+5, +10]** * | 0.838 | <0.001 | +0.07 |
| en→th | register | +0.2 [−0.2, +0.6] | +0 [+0, +0] | 1.000 | 1.000 | +0.15 |
| en→th | context | +0.0 [−0.4, +0.4] | +0 [+0, +0] | 1.000 | 1.000 | +0.20 |
| en→th | domain | −0.0 [−0.4, +0.4] | +0 [+0, +0] | 1.000 | 1.000 | +0.01 |
| th→en | memory | +0.2 [−0.2, +0.7] | −0 [−1, +0] | 0.803 | 1.000 | +0.26 |
| th→en | glossary | +0.5 [+0.1, +1.0] | **+13 [+10, +17]** * | 0.129 | <0.001 | +0.10 |
| th→en | register | +0.3 [−0.0, +0.7] | +0 [+0, +0] | 0.386 | 1.000 | +0.07 |
| th→en | context | +0.1 [−0.3, +0.4] | +0 [+0, +0] | 0.803 | 1.000 | +0.35 |
| th→en | domain | +0.2 [−0.1, +0.7] | −0 [−1, +0] | 0.803 | 1.000 | +0.07 |

How to read it:

- **Translation memory is the en→th gain.** `full` beats `glossary` by
  +4.5 chrF in this run; removing memory alone takes away +3.6 of it, and
  `full` without memory is only +0.8 [+0.2, +1.7] * above `glossary`.
  Removing any other single feature keeps en→th within 0.4 chrF of `full`.
- **The glossary is the terminology gain, in both directions.** It is the
  only feature that changes term accuracy: +7 pp in en→th and +13 pp in
  th→en, even with translation memory on. Its chrF effect is small and not
  significant.
- **In th→en no feature changes chrF significantly.** `full` vs `glossary`
  is +0.5 [+0.0, +1.0], not significant here (+0.1 in the first baseline,
  +0.7 * in the concurrent rerun): under 1 chrF, which is run-to-run noise
  on this set. Memory finds a match for only 25% of th→en items (59% in
  en→th).
- **Domain, register and document context show no measurable effect** in
  either direction, while context is the most expensive of them (+0.20 and
  +0.35 per 1k segments, 5–14% of `full`'s cost). This set is a weak test of
  them, though: every item has the same domain (`insurance`) and one register
  per direction, so these features add little the model can't infer from the
  text. A set with mixed document types could show more.
- **Leave-one-out deltas don't add up.** Each row is the feature's
  contribution *given all the others*; features overlap (memory examples
  already use the approved terms), so a feature can look unneeded only
  because another covers for it.
- **Ignore the en→th latency deltas in `summary.md`.** en→th `full` took
  5.3 s per item on average in this run, against 2.2 s for every other en→th
  mode and for `full` in the baseline runs. The median moved too (5.3 s
  against 1.8–1.9 s), so the whole mode was slow, not a few calls. Its
  prompts and answers were the same size as in the baseline (941 input and
  214 output tokens per item on average, against 941 and 213–216), so the
  provider was slower while that mode ran. The +3.1 s it adds to every en→th
  row is not a cost of the features.

**Run time and cost.** 20 minutes (manifest `started_at` 12:57:36 to
`finished_at` 13:17:34 UTC) and **about USD 12.88**: USD 9.46 for the five
`full-minus-*` modes (the estimate above was USD 9–10) and USD 3.42 for
`glossary` and `full`.

### Local model vs cloud model

How close is a model on your own machine to the cloud model, and do the
glossary and translation memory narrow the gap? One run on the same v0.2 set
(622 items) compared `claude-sonnet-5-5` with `qwen3:8b` on a single desktop
GPU, each in `plain`, `glossary` and `full`, paired by item. Manifest, summary
and comparisons are in
[`docs/results/2026-11-08-local-vs-cloud-oic-v0.2/`](docs/results/2026-11-08-local-vs-cloud-oic-v0.2/).

| Run setting | Value |
|---|---|
| Cloud model | `anthropic/claude-sonnet-5-5`, requested temperature 0 |
| Local model | `ollama_chat/qwen3:8b` (8.2B, Q4_K_M, digest `500a1f067a9f`), thinking off (`PARLANCE_LLM_COMPLETION_PARAMS={"ollama_chat/qwen3:8b": {"think": false}}`), requested temperature 0 |
| Hardware | Intel Core i5-14500, 32 GB RAM, NVIDIA RTX 3070 8 GB (driver 621.01), Windows 11 |
| Runtime | Ollama 0.40.15, LiteLLM 1.108.1 |
| Code | git `09ec276`, prompt `translate.v1@8efe4b52` |
| Dataset and memory | as in the baseline above |

> **Reviewed by an LLM, not a native speaker**, like the baseline above.
> One local model, one machine, statute text only.

| Pair | Mode | chrF cloud | chrF local | Term acc. cloud | Term acc. local | Numbering failures (local) | Avg latency cloud / local (s) | Cost / 1k segments (USD) cloud / local |
|---|---|---|---|---|---|---|---|---|
| en→th | plain | 74.4 | 52.0 | 92% | 47% | 2 (1%) | 2.1 / 2.2 | 2.47 / not priced |
| en→th | glossary | 73.5 | 54.7 | 100% | 97% | 2 (1%) | 2.2 / 2.2 | 2.67 / not priced |
| en→th | full | 78.4 | 61.4 | 100% | 98% | 2 (1%) | 2.2 / 2.5 | 4.04 / not priced |
| th→en | plain | 67.1 | 58.9 | 83% | 77% | 0 | 1.7 / 1.2 | 1.65 / not priced |
| th→en | glossary | 67.7 | 60.4 | 100% | 99% | 0 | 1.7 / 1.2 | 1.77 / not priced |
| th→en | full | 68.0 | 61.5 | 100% | 99% | 0 | 1.7 / 1.3 | 2.53 / not priced |

The gap: local minus cloud in the same mode, with 95% intervals (`*` = p < 0.05
after Holm correction):

| Pair | Mode | Δ chrF | Δ Term acc. (pp) |
|---|---|---|---|
| en→th | plain | −22.5 [−23.8, −21.2] * | −45 [−50, −40] * |
| en→th | glossary | −18.9 [−20.1, −17.6] * | −3 [−5, −1] * |
| en→th | full | −17.0 [−18.3, −15.8] * | −2 [−3, −1] * |
| th→en | plain | −8.2 [−9.0, −7.4] * | −6 [−10, −2] * |
| th→en | glossary | −7.2 [−8.0, −6.4] * | −1 [−3, −0] |
| th→en | full | −6.5 [−7.4, −5.7] * | −1 [−3, −0] |

How to read it:

- **The local model is clearly worse, most of all into Thai.** In en→th it
  loses 17–23 chrF; in th→en, 6.5–8. Even `full` on the local model (61.4)
  stays well below `plain` on the cloud model (74.4) in en→th.
- **Context narrows the gap, mostly in terminology.** Without the glossary,
  qwen3:8b uses the approved Thai term only 47% of the time (cloud: 92%). With
  it, 97–98%, so the term-accuracy gap shrinks from −45 to −2 points. The
  chrF gap shrinks less: from −22.5 to −17.0 in en→th, −8.2 to −6.5 in th→en.
- **Translation memory helps the local model more than the cloud model.**
  `full` vs `glossary` gains +6.7 chrF [+5.7, +7.8] locally against +4.9 in
  the cloud (en→th), and +1.0 vs +0.3 in th→en.
- **Latency is not the problem once thinking is off.** One request at a time,
  qwen3:8b on an RTX 3070 is about as fast as the cloud API (1.2–2.5 s per
  item). With thinking on, it took 15–27 s per item (PAR-32 smoke test).
- **Few format failures.** 6 of 1,866 local outputs lost the `[n]`
  numbering (all en→th); the cloud model lost none. One local `plain` output
  used a forbidden term variant.
- **Cost.** The cloud half cost about USD 4.71. The local half has no API
  fee; it is labelled "not priced" because the GPU's cost was not configured
  (see [Cost](docs/local-llm.md#cost)).

So for this data a local 8B model with glossary and memory gets terminology
almost right but not the rest of the translation. Treat its output as a draft
for a human translator, not a replacement for the cloud model. Larger or
Thai-tuned local models are untested.

**Run time.** About 1 hour 55 minutes (`started_at` 02:50:44 to
`finished_at` 04:45:35 UTC): about an hour for the cloud variants, then
about 55 minutes for the local ones.

### Cheaper model: Haiku 5.5 vs Sonnet 5.5

Does a cheaper model hold up once it is given context? One run on the full
v0.2 set (622 items) compared `claude-sonnet-5-5` with `claude-haiku-5-5`
in `glossary` and `full`, paired by item. Manifest, summary and comparisons
are in
[`docs/results/2026-11-08-haiku-vs-sonnet-oic-v0.2/`](docs/results/2026-11-08-haiku-vs-sonnet-oic-v0.2/).
Same dataset, memory and prompt template (`translate.v1@8efe4b52`) as the
baseline; both models at their default thinking and effort settings.

> **Reviewed by an LLM, not a native speaker**, like the baseline above.

| Pair | Mode | chrF Sonnet / Haiku | Term acc. Sonnet / Haiku | Cost / 1k segments (USD) Sonnet / Haiku | Cached input |
|---|---|---|---|---|---|
| en→th | glossary | 74.1 / 69.8 | 100% / 100% | 2.68 / 0.17 | 0% |
| en→th | full | 78.5 / 75.2 | 100% / 100% | 4.03 / 0.26 | 0% |
| th→en | glossary | 67.4 / 66.4 | 100% / 95% | 1.77 / 0.09 | 0% |
| th→en | full | 68.0 / 67.1 | 100% / 98% | 2.51 / 0.13 | 0% |

Haiku minus Sonnet in the same mode, with 95% intervals (`*` = p < 0.05
after Holm correction):

| Pair | Mode | Δ chrF | Δ Term acc. (pp) |
|---|---|---|---|
| en→th | glossary | −4.3 [−5.1, −3.5] * | +0 |
| en→th | full | −3.3 [−4.0, −2.6] * | +0 |
| th→en | glossary | −1.1 [−1.7, −0.5] * | −4 [−7, −3] * |
| th→en | full | −0.8 [−1.5, −0.1] * | −2 [−4, −1] * |

How to read it:

- **Haiku is significantly worse, but not by much, and context narrows the
  gap.** Into Thai it loses 4.3 chrF with the glossary and 3.3 with full
  context; into English, about 1. Translation memory helps Haiku more than
  Sonnet (+5.4 vs +4.4 chrF into Thai).
- **It costs 15–20× less** per segment (USD 0.26 vs 4.03 per 1,000 in
  en→th `full`; 0.13 vs 2.51 in th→en). Haiku with full context (75.2) scores above Sonnet with only
  the glossary (74.1) into Thai, at a tenth of the cost; that comparison
  crosses modes and models, so it has no interval in this run.
- **Terminology:** into Thai Haiku uses every approved term; into English it
  misses a few (95–98%), which the glossary check in the summary flags.
- **Prompt caching saves nothing here** (Cached input 0%): the stable part
  of the prompt is about 110 tokens, under the 512-token minimum, and making
  it longer costs more than it saves. See
  [ADR 0008](docs/adr/0008-no-prompt-caching-for-per-segment-prompts.md).
- **Run:** about 71 minutes and USD 3.62 (Sonnet 3.42, Haiku 0.20). The
  manifest says git `f87a1d1-dirty`: the uncommitted change was PAR-50's
  cached-token recording, which adds usage fields and does not change
  translations.

So where cost matters, Haiku with glossary and memory is a reasonable
default, especially into English. Where the last few chrF points matter
(Thai output for customers), Sonnet `full` is still best.

### Review write-back

Does memory get better as reviewers use it? `parlance eval-write-back`
simulates reviewers working through a document from the start:

- **Split:** the v0.2 test set is split by unit (both directions of a clause
  stay together). The first half of each document's units is the
  "reviewed" part.
- **Write-back:** the reviewed part's references are written back as
  reviewed translations through the same path as `parlance review`.
- **Comparison:** the second half is translated in `full` mode against the
  v0.2 memory, with and without those entries, and compared item by item.

v0.2 has a single document (the Life Insurance Act), so the split is by
section within it, not by document. Results are in
[`docs/results/2026-11-08-write-back-oic-v0.2/`](docs/results/2026-11-08-write-back-oic-v0.2/).

| Run setting | Value |
|---|---|
| Dataset and memory | `oic-insurance-acts@0.2`; 312 items written back, 310 evaluated (155 per pair); v0.2 memory (118 rows), hashing embedder, limit 3, min score 0.5, leakage guard on |
| Model | `anthropic/claude-sonnet-5-5`, requested temperature 0, mode `full` |
| Code | git `bffc563` (the manifest says `-dirty`: only this README was being edited during the run), prompt `translate.v1@8efe4b52` |
| Run | 620 translations, 8 at a time, 0 errors, USD 2.00 |

| Pair | chrF without | chrF with write-back | Δ chrF [95% CI] | p (Holm) | TM hit rate without → with |
|---|---|---|---|---|---|
| en→th | 79.6 | 81.2 | **+1.6 [+0.8, +2.4]** * | <0.001 | 55% → 73% |
| th→en | 67.4 | 68.8 | **+1.4 [+0.7, +2.2]** * | <0.001 | 27% → 45% |

> **Reviewed by an LLM, not a native speaker.** The written-back "reviews"
> are the v0.2 references, which were checked by an LLM, not by a native
> speaker. A real reviewer's corrections may help more or less.

- **Write-back helps both directions.** 18 percentage points more items find a memory
  example, and chrF rises by 1.4–1.6 points. Both gains are significant.
- **Terminology was already at the ceiling.** Term accuracy does not change
  (en→th 100% in both conditions; th→en +1 pp, not significant).
- **The leakage guard still applies.** An evaluated item can never retrieve
  its own source or reference, whatever the entry's origin. The gain comes
  from other, earlier sections that resemble it, not from the answer itself.
- **This is one document of similar statute text.** Neighbouring sections
  share wording, which is the best case for memory; the gain on mixed
  documents is likely smaller.

### Terminology QA on the human references

`parlance qa` run on the public test set's own human translations: each item's
source against its reference, with the public glossary. No model is called.
Run on 2026-11-09. The report is in
[`docs/results/2026-11-09-terminology-qa-v0.2-references/`](docs/results/2026-11-09-terminology-qa-v0.2-references/)
(`summary.md`, `summary.json`, and `results.jsonl` with one report per pair).

```bash
uv run parlance qa --file data/public/v0.2/test_set.jsonl   --glossary-csv data/public/v0.2/glossary.csv   --out docs/results/2026-11-09-terminology-qa-v0.2-references
```

| Direction | Pairs | Terms found | Term accuracy | Forbidden |
| --- | ---: | ---: | ---: | ---: |
| en→th | 311 | 418 | 97.1% | 0 |
| th→en | 311 | 438 | 93.4% | 0 |
| **All** | 622 | 856 | **95.2%** (815 hit, 41 missed) | 0 |

> **Reviewed by an LLM, not a native speaker.** The references are those of
> `oic-insurance-acts@0.2`, checked by two ChatGPT reviewers, not by a native
> insurance translator.

What the 41 misses are:

- **19 are false matches in the source, not translation errors.** Every
  fuzzy match in the run was wrong: each matched part of a different word or
  phrase. รับอนุญาต ("receive permission") was taken for ใบอนุญาต ("licence")
  9 times, and ทางการเงิน or แสดงการเงิน ("financial") for งบการเงิน
  ("financial statement") 4 times. In English, "insure(r)" was taken for
  "insured", "actuar(ial)" for "actuary", "registra(tion)" for "Registrar",
  "capital und(er)" for "capital fund" and "(th)e insurance contract" for
  "life insurance contract". Two exact matches went wrong the same way: "life
  insurance business" inside "non-life insurance business". The pipeline
  uses this matcher too, so these terms also reach its prompts. That is a
  matcher problem to fix separately; QA reports it faithfully.
- **Some are legitimate wording the glossary does not cover.** These
  include a shared head noun ("agents or brokers" for
  ตัวแทนประกันชีวิตหรือนายหน้าประกันชีวิต, 4), an inflection ("licensed" for
  ใบอนุญาต, 2), and a reference that rephrases or drops the term.
- **No forbidden variant appears** in any reference.

**Limitation:** a term counts as missed only against the approved glossary.
A legitimate synonym or inflection in the target shows up as a miss, so read
a miss as "check this pair", not as an error. `summary.md` lists the terms
missed most often, so a reviewer can start with those.

### Speech: transcription vs translation

When a subtitle is wrong, did speech-to-text mishear it, or did the
translation go wrong? `parlance speech-eval` separates the two. For each
recording it scores the model transcript against the human transcript
(CER/WER). It then translates **both** transcripts the same way and scores
each translation against the human reference with chrF. chrF from the human
transcript is translation quality on its own. The drop to chrF from the model
transcript is what transcription errors cost the translation.

Run on 2026-11-10 on 80 read-speech recordings from Google FLEURS (40 per
direction). Files are in
[`docs/results/2026-11-10-speech-fleurs-v0.1/`](docs/results/2026-11-10-speech-fleurs-v0.1/)
(`summary.md`, `run.json`, and `results.jsonl` with both transcripts and both
translations per item).

```bash
uv run parlance speech-eval prepare          # downloads the 80 recordings, checks sha256
uv run --extra audio parlance speech-eval run   # here with PARLANCE_LLM_MODEL=ollama_chat/qwen3:8b
```

| Run setting | Value |
|---|---|
| Sample | [`speech-v0.1`](data/public/speech-v0.1/README.md): 80 FLEURS test-split recordings, 40 th→en and 40 en→th, sha256 `f0dc11a1…3eee2a` |
| Speech-to-text | faster-whisper 1.2.1 (CTranslate2 4.8.5), device `auto`. Thai: `Vinxscribe/biodatlab-whisper-th-medium-faster`; English: `large-v3-turbo` |
| Translation | `plain` mode, `ollama_chat/qwen3:8b` (Q4_K_M), thinking off, Ollama 0.40.15, LiteLLM 1.108.1 |
| Hardware | NVIDIA RTX 3070 8 GB, Windows 11; 25 minutes for the run |
| Code | git `0bec43a` |

> **Not reviewed by us.** The transcripts and reference translations are
> published human data (FLEURS/FLoRes-200), used as published. Nobody on this
> project listened to the audio or checked the texts. **Small sample:** 40
> recordings per direction of read, general-domain sentences.

| Direction | Items | CER | WER | chrF (human transcript) | chrF (model transcript) | Lost to transcription [95% CI] |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| th→en (Thai speech) | 40 | 9.7% | 21.0% | 54.0 | 49.0 | **5.1** [2.3, 7.6] |
| en→th (English speech) | 40 | 2.3% | 5.1% | 50.4 | 49.8 | 0.5 [−0.9, 2.1] |

CER/WER are micro-averaged after removing punctuation; CER ignores spaces,
and WER uses each language's tokenizer. The interval is a paired bootstrap
over items (1,000 resamples, seed 92), computed from `results.jsonl` after
the run; the tool does not report it yet. No translation call failed, and
the run cost nothing because the model is local.

What it shows:

- **English speech is nearly solved here.** 20 of 40 English transcripts
  match the human transcript exactly, and the translation loses no clear
  chrF to transcription. The worst English item is "70 km" heard as "70
  kilometers": counted as an error, though nothing was misheard.
- **Thai speech costs about 5 chrF points**, and the interval excludes zero.
  Only 6 of 40 Thai transcripts are exact. The errors are mixed:
  - Real mishearings, mostly of foreign names: "Hurricane Katrina" became
    "harley gain katharina", and "Huhne" became หุ่นเน่.
  - One hallucination: Whisper repeated a whole sentence (CER 103%). It was
    flagged as repeated text, as designed.
  - Differences in writing, not hearing: numbers read out as Thai words
    ("29¾" → ยี่สิบเก้าเศษสามส่วนสี่), and English names written in Thai
    script where the human transcript keeps Latin script. These inflate CER
    and WER more than they hurt the translation.
- **Translation is the bigger loss in both directions.** Even from a perfect
  transcript, chrF is 50–54 with this 8B local model. On the insurance test
  set, in `plain` mode, the cloud model scored 8 (th→en) and 22 (en→th) chrF
  higher than `qwen3:8b` (see
  [Local model vs cloud model](#local-model-vs-cloud-model)). That was a
  different domain, so the gap here is untested, but the translator is the
  first thing to measure next.

**Limits:** FLEURS is read speech in a quiet room, on general topics. Real
calls are spontaneous and noisier, have several speakers and use insurance
terms, so expect higher error rates there. One local translation model and
one run; the cloud model was not run on this sample.

### Needs-review flagging: can a reviewer skip most segments?

Write-up: [`docs/results/2026-11-10-flagging-oic-v0.2/`](docs/results/2026-11-10-flagging-oic-v0.2/)
(PAR-67). The quality estimate spike behind it is in
[`docs/results/2026-11-10-qe-spike-oic-v0.2/`](docs/results/2026-11-10-qe-spike-oic-v0.2/README.md).

**Setup:** public test set v0.2, all 622 items, `full` mode on Sonnet 5.5, with the
LLM judge (Haiku 5.5) on. Unit: the eval item; an item is flagged when any of its
segments needs review. **Bad** = sentence chrF below 60 against the reference, or a
labelled term missing or replaced by a forbidden variant: 120 of 622 items (19%), 119
of them by chrF. One cut-off for both directions puts more th→en items in the bad set
(80 of 311) than en→th (39). The judge cost $0.17 for 622 items, on top of $2.03 for
translation. v0.2 references were reviewed by an LLM, not a native speaker, so "bad"
means "far from an LLM-reviewed reference".

| Signals used | Threshold | Items flagged | Bad caught | Bad among unflagged |
|---|---|---|---|---|
| signals only (no judge) | 0.50 (hard rules only) | 4% | 3% | 19% |
| signals only (no judge) | 0.70 (default) | 99% | 99% | 25% (1 of 4) |
| signals + judge | 0.70 | 10% | 8% | 20% |
| signals + judge | 0.85 | 24% | 32% | 17% |
| signals + judge | 0.90 | 45% | 51% | 17% |
| signals + judge | 0.95 | 88% | 86% | 22% |

**The ~20% review target is not reached at a useful recall.**

- **Default configuration (no judge):** almost everything is flagged. In `full` mode,
  358 of 1,179 segments had a memory match but only 10 scored 0.7 or more, and without the judge a segment
  with no signal sits at 0.5, below the 0.7 default. So the flag is safe but saves no
  review. In `glossary` mode, with no memory, 100% of segments are flagged by
  construction. Hard rules alone (threshold 0.5) flag 4% of items (25) and catch 3% of
  bad ones. Most of those flags are glossary terms the matcher found in the source
  but the translation does not use, and that the test set does not label as expected
  terms. They are glossary deviations, or matcher false positives, worth a look, but
  they rarely coincide with low chrF. Labelled terms almost never fail with Sonnet 5.5
  and the glossary (term accuracy 100%, 1 term-bad item).
- **With the judge:** reviewing the lowest-scored 24% of items (threshold 0.85)
  catches 32% of bad items. Flagging a random 24% would catch about 24%, so the judge
  adds only a little. Of the items a reviewer would skip, 17% are still bad, against
  19% across all items. Below 0.8 the judge does no better than chance (at 0.7 it
  flags 10% and catches 8%).
- **Default threshold:** it stays at 0.7 and was not re-tuned on these results.
  Without the judge it is the safe setting (flag almost everything). With the judge,
  raise it to at least 0.85 (`PARLANCE_REVIEW_THRESHOLD`).
- **Threshold tuned on held-out items:** a threshold chosen on the S subset (50
  items) to catch 80% of bad items picks 0.95. On the other 572 items, it flags 87%
  and catches 86%. With only ~10 bad items in S, the choice is noisy.

So per-segment flagging does not yet let a reviewer skip most of this test set.
What it adds now is reasons: a hard-rule flag names a concrete deviation (a glossary
term not used, lost numbering, extra text), and the judge's reasons point at
problems such as added content or a truncated clause.

The run's manifest records git `20a4002-dirty`: the uncommitted changes at run time
were documentation only (`agent/docs/`); the code was `20a4002`. The tables were
then recomputed from the stored segment signals after one fix (3 items: a term
missed in one segment but used in a neighbouring one no longer flags), with no new
model calls. Better signals are the next
thing to try: a stronger or ensemble judge, CometKiwi where the licence allows, or
translation memory with semantic embeddings (`bge-m3`) so more segments have a
close precedent. A chrF cut-off is also a poor stand-in for "a human would change
this"; native-reviewed error labels would measure the flag directly.

## Known limitations (weekend 1)

- Some models accept only `temperature=1`. LiteLLM drops the unsupported
  parameter, so those runs are not deterministic. The requested temperature
  is recorded in each run manifest.
- Thai sentence splitting (PyThaiNLP `crfcut`) can over-split long legal
  clauses. All segments go to the model in one call to limit the damage.
- The Docling path is written but not yet exercised in tests (needs the
  `docs` extra). The PyMuPDF fallback has an offline unit test.
- Changing `PARLANCE_EMBEDDER` needs a re-import of translation memory
  (vectors are stored per embedder), and reviewed entries must be written
  again too.
- There is no review UI yet: reviews come in through `parlance review` or
  `POST /review`.
- Japanese and Vietnamese work in the CLI, API and eval, but the desktop UI's
  language pairs, the CLI's `--to th` default and the speech sample are still
  Thai/English, and `[n]` output numbering is parsed in ASCII only (not
  full-width `［１］`). See ADR 0004 for the full list.

## Decisions

See [`docs/adr/`](docs/adr/).
