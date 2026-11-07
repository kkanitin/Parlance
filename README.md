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
mode. The first case study is Thai↔English insurance documents (policy
wording, claims letters, customer emails). The design is language-agnostic and
media-agnostic.

## Architecture

```mermaid
flowchart LR
    subgraph Input
        T[Plain text] --> S
        D[PDF / DOCX<br/>Docling · PyMuPDF] --> S
        AV[Audio / video<br/><i>extension point</i>] -.-> S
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

Claims letters and customer emails hold personal and health data, so "the
data never leaves our servers" is often a requirement. Parlance talks to every
model through LiteLLM, so a model on your own server needs only two settings.

> **Not yet measured.** The settings below follow the LiteLLM docs and are
> covered by offline tests, but no run against a real local server has been
> published yet. Which local models handle Thai well is still open.

**Ollama**

```bash
ollama pull qwen3:8b
export PARLANCE_LLM_MODEL=ollama_chat/qwen3:8b      # ollama_chat/ uses Ollama's /api/chat
export PARLANCE_LLM_API_BASE=http://localhost:11434
uv run parlance translate --mode glossary --glossary-csv data/glossary.csv \
  "The insured must pay the premium before the grace period ends."
```

**vLLM, LM Studio or any OpenAI-compatible server**

```bash
export PARLANCE_LLM_MODEL=hosted_vllm/Qwen/Qwen3-8B   # the name the server serves
export PARLANCE_LLM_API_BASE=http://localhost:8000/v1 # LM Studio: http://localhost:1234/v1
```

**Recommended settings.** The defaults suit a cloud API. A local model on one
GPU is slower, and a retry repeats the whole generation, so set:

| Setting | Cloud default | Local suggestion |
|---|---|---|
| `PARLANCE_LLM_TIMEOUT_SECONDS` | 60 | 300 |
| `PARLANCE_LLM_NUM_RETRIES` | 2 | 0 |

**Cost.** LiteLLM has no price for a model on your own server (for some
Ollama models it lists 0.0, which Parlance also treats as no price), so the
summary shows **not priced** rather than a misleading 0. To compare cost with
the cloud, set your own rates, for example the GPU's hourly cost divided by
the tokens it produces per hour:

```bash
export PARLANCE_LLM_USD_PER_1K_INPUT_TOKENS=0.0002
export PARLANCE_LLM_USD_PER_1K_OUTPUT_TOKENS=0.0008
```

They apply only to models LiteLLM has no price for: local models, and also a
cloud model newer than the pinned LiteLLM price table. Such costs are marked
**(configured)** in the summary, and the summary's
**Cost / 1k items** column puts local and cloud on the same scale. The
manifest records the rates under `pricing`, and each summary row records its
`pricing` source (`provider`, `configured` or `not priced`).

**What the run records.** An eval manifest records `llm_endpoint` as scheme,
host and port only (no credentials or path; Ollama's default
`http://localhost:11434` for an Ollama model without one; `null` for a cloud
model on its provider's default). For Ollama models it also records
`llm_model_details`: the digest, quantization and parameter size the server
reports, so a run can be traced to the exact weights.

**Compare a local model with the cloud model in one run.** Append
`@<model>` to a mode to run it on another model; `--models` does that for
every LLM mode in the run:

```bash
# PARLANCE_LLM_MODEL stays the cloud model; the local one is named per variant.
uv run parlance eval --set data/public/v0.2/test_set.jsonl \
  --modes plain,glossary,full --models ollama_chat/qwen3:8b \
  --glossary-csv data/public/v0.2/glossary.csv \
  --memory-file data/public/v0.2/translation_memory.csv
# same as --modes plain,glossary,full,plain@ollama_chat/qwen3:8b,glossary@…,full@…
```

The summary then has a **Model comparison** table: each `<mode>@<model>` minus
the same mode on the default model, with intervals and p-values, paired by
item exactly like the mode comparisons. In **Difference vs `glossary`**,
`full@<model>` is compared with `glossary@<model>`, so you can see whether
glossary and memory narrow the gap. The manifest records each variant's model
(`variant_models`) and each model's endpoint and weights (`llm_models`).

All segments of an item go to the model in one call as `[n]` lines. Small
models sometimes drop the numbering; Parlance then keeps the text but cannot
align it to segments, and warns. The summary's **Numbering failures** column
counts those outputs per variant (count and share of successful LLM
translations), so a weak model cannot quietly lose segments. There is no
one-segment-per-call fallback yet; it will be added only if real runs show
frequent failures.

`PARLANCE_LLM_API_BASE` applies to `PARLANCE_LLM_MODEL` only, so a mixed run
never sends the cloud model to your server. Give another model its endpoint
with `PARLANCE_LLM_API_BASES='{"hosted_vllm/Qwen/Qwen3-8B": "http://localhost:8000/v1"}'`
(Ollama models default to `http://localhost:11434`). The CLI runs any model you
name; the HTTP API accepts a request's `"model"` only if it is
`PARLANCE_LLM_MODEL`, listed in `PARLANCE_LLM_MODELS` (JSON list) or a key of
`PARLANCE_LLM_API_BASES`, and answers 422 otherwise.

Timeout and retries are shared by every model in a run. With the local
suggestion of `PARLANCE_LLM_NUM_RETRIES=0`, one rate-limit error from the
cloud model becomes an errored item; for a long mixed run keep 1–2 retries
and a timeout long enough for the local model.

**Smoke test.** With a server running:

```bash
PARLANCE_SMOKE_LOCAL_MODEL=ollama_chat/qwen3:8b \
PARLANCE_SMOKE_LOCAL_API_BASE=http://localhost:11434 \
uv run pytest -m local_llm        # plain, glossary and full each return Thai text
uv run parlance eval --set data/public/v0.2/test_set.jsonl --limit 20 \
  --modes plain,glossary,full --glossary-csv data/public/v0.2/glossary.csv \
  --memory-file data/public/v0.2/translation_memory.csv
```

### Development

```bash
uv run pytest                    # unit tests; any non-loopback network access fails the test
uv run pytest -m integration     # needs docker compose up
uv run pytest -m local_llm       # needs a local LLM server (see "Run with a local model")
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
  matches the translation memory hit rate (59% vs 25% of items), but this
  run does not separate memory from context, register and domain; run
  `--ablation` for that.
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
calls); expect roughly another 1.5–2 hours and USD 9–10 at the same rates.

## Known limitations (weekend 1)

- Some models accept only `temperature=1`. LiteLLM drops the unsupported
  parameter, so those runs are not deterministic. The requested temperature
  is recorded in each run manifest.
- Thai sentence splitting (PyThaiNLP `crfcut`) can over-split long legal
  clauses. All segments go to the model in one call to limit the damage.
- The Docling path is written but not yet exercised in tests (needs the
  `docs` extra). The PyMuPDF fallback has an offline unit test.
- Langfuse tracing has only a hook (`Tracer` protocol, no-op by default).
- Translation memory is not written back automatically after review; load
  approved pairs with `parlance memory import`. Changing `PARLANCE_EMBEDDER`
  needs a re-import (vectors are stored per embedder).

## Decisions

See [`docs/adr/`](docs/adr/).
