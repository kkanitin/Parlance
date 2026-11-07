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

### Development

```bash
uv run pytest                    # unit tests; any non-loopback network access fails the test
uv run pytest -m integration     # needs docker compose up
uv run ruff check . && uv run ruff format --check . && uv run mypy
uv run pre-commit install
```

## Public test set

[`data/public/v0.1/`](data/public/v0.1/README.md) (`oic-insurance-acts`) has
640 items (320 en→th, 320 th→en) from the Life Insurance Act B.E. 2535: the
Thai text and the Office of Insurance Commission's English translation,
aligned section by section. It comes with a 28-term glossary and 59
translation memory pairs from other documents (the No. 4 amending Acts).
The sources are public law (Thai Copyright Act s.7) and every file's URL,
checksum and licence basis is in `sources.json`. **Native review is still
pending** for all items; see the dataset README for its limits (statute text
only, sister-document memory).

```bash
uv run parlance dataset download data/public/v0.1/sources.json   # sources → data/raw/ (git-ignored)
uv run parlance dataset build data/public/v0.1/sources.json      # align, write test set + memory
uv run parlance eval --set data/public/v0.1/test_set.jsonl --modes plain,glossary,full \
  --glossary-csv data/public/v0.1/glossary.csv --memory-file data/public/v0.1/translation_memory.csv
```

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

Baseline on the public test set `oic-insurance-acts@0.1` (640 items, 320 per
direction), run on 2026-11-07. The run's manifest, summary and comparisons
are in [`docs/results/2026-11-07-baseline-oic-v0.1/`](docs/results/2026-11-07-baseline-oic-v0.1/).

| Run setting | Value |
|---|---|
| Dataset | `oic-insurance-acts@0.1`, sha256 `667fe01e6be6…` |
| Model | `anthropic/claude-sonnet-5-5`, requested temperature 0 |
| Prompt template | `translate.v1@8efe4b52` |
| Code | git `5bd13e4` |
| Translation memory | `data/public/v0.1/translation_memory.csv` (118 rows), hashing embedder, limit 3, min score 0.5, leakage guard on |
| Significance | paired bootstrap (1,000 resamples) and approximate randomization (10,000 trials), Holm-corrected, seed 20261107 |

> **Preliminary: native review is pending for all 640 items** (references
> and expected terms are not yet confirmed by a native speaker). Statute
> text only; see the [dataset card](data/public/v0.1/README.md) for limits.

| Pair | Mode | chrF | Term acc. | Forbidden | Cost / 1k segments (USD) |
|---|---|---|---|---|---|
| en→th | google | 62.6 | 80% | 0 | 6.14 |
| en→th | plain | 74.6 | 93% | 0 | 2.53 |
| en→th | glossary | 73.8 | 100% | 0 | 2.72 |
| en→th | full | **78.4** | 100% | 0 | 4.08 |
| th→en | google | 61.7 | 87% | 0 | 4.63 |
| th→en | plain | 66.7 | 82% | 0 | 1.68 |
| th→en | glossary | 67.3 | 100% | 0 | 1.79 |
| th→en | full | **67.6** | 100% | 0 | 2.54 |

Difference from `glossary`, with 95% intervals (`*` = p < 0.05 after Holm
correction):

| Pair | Mode | Δ chrF | Δ Term acc. (pp) |
|---|---|---|---|
| en→th | full | +4.6 [+3.8, +5.5] * | +0 |
| en→th | plain | +0.8 [+0.1, +1.5] * | −7 [−10, −5] * |
| en→th | google | −11.2 [−12.3, −10.0] * | −20 [−24, −16] * |
| th→en | full | +0.3 [−0.2, +0.8] | −0 [−1, +0] |
| th→en | plain | −0.6 [−1.0, −0.2] * | −18 [−22, −14] * |
| th→en | google | −5.6 [−6.3, −5.0] * | −13 [−16, −10] * |

How to read it:

- **The glossary fixes terminology, not overall chrF.** Without it the model
  uses the approved term 93% (en→th) and 82% (th→en) of the time; with it,
  100%. chrF barely moves, and in en→th it is slightly lower than `plain`.
- **`full` gains +4.6 chrF in en→th and nothing measurable in th→en.** That
  matches the translation memory hit rate (60% vs 25% of items), but this
  run does not separate memory from context, register and domain; run
  `--ablation` for that.
- **Term accuracy is partly by construction.** Expected terms are labelled
  only where the reference uses the glossary's target term, so modes that
  are given the glossary are scored against the same glossary.
- **Latency:** about 2.2 s (en→th) and 1.7 s (th→en) per item for the LLM
  modes, 0.18 s for Google.

**Run time and cost.** This run (640 items × 4 modes = 2,560 translations,
one at a time) took **about 64 minutes** from start to finish (manifest
`started_at` 09:42:53 to `finished_at` 10:46:34 UTC). Almost all of it is the
three LLM modes; Google took about 2 minutes. Cost:

| Part | Calls | Cost (USD) |
|---|---|---|
| LLM, `claude-sonnet-5-5` (plain, glossary, full) | 1,920 | about 4.91 |
| Google Translate v2 | 640 | about 3.45 |
| Total | 2,560 | about 8.36 |

An `--ablation` run adds five `full-minus-*` LLM modes on top (3,200 more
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
