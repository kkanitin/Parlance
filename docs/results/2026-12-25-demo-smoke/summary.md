# Parlance eval — 2026-12-25T04:35:29+00:00

- Dataset: `tests/fixtures/smoke.jsonl` (10 items, origin: synthetic, sha256 `af739d26bef5`)
- LLM: `anthropic/claude-sonnet-5-5` (requested temperature 0.0)
- Prompt template: `translate.v1@8efe4b52`
- Concurrency: 8 model calls at a time; 0 rate-limit retries
- Git: `193e2e7`

> **Synthetic smoke set.** These numbers show the pipeline runs end to end. They are not evidence of translation quality: references were written for testing and have not been reviewed by a native speaker.

| Pair | Mode | N | chrF | Term acc. | TM hit rate | Forbidden | Errors | Numbering failures | Extra text | Avg latency (ms) | Cached input | Cost (USD) | Cost / 1k items (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| en->th | full | 7 | 95.8 | 100% | 100% | 0 | 0 | 0 (0%) | 0 (0%) | 1054 | 0% | 0.0114 | 1.63 |
| en->th | glossary | 7 | 90.1 | 100% | – | 0 | 0 | 0 (0%) | 0 (0%) | 1347 | 0% | 0.0082 | 1.17 |
| en->th | plain | 7 | 82.6 | 64% | – | 0 | 0 | 0 (0%) | 0 (0%) | 2371 | 0% | 0.0066 | 0.94 |
| th->en | full | 3 | 100.0 | 100% | 100% | 0 | 0 | 0 (0%) | 0 (0%) | 797 | 0% | 0.0031 | 1.03 |
| th->en | glossary | 3 | 96.7 | 100% | – | 0 | 0 | 0 (0%) | 0 (0%) | 962 | 0% | 0.0020 | 0.68 |
| th->en | plain | 3 | 82.2 | 60% | – | 0 | 0 | 0 (0%) | 0 (0%) | 1589 | 0% | 0.0032 | 1.07 |

Term acc. = labelled expected terms rendered with the approved translation (micro-average). TM hit rate = items whose prompt had at least one translation memory example. Forbidden = outputs using a banned variant. Numbering failures = LLM outputs that lost the `[n]` segment numbering (the text is kept but not aligned to segments; weak models do this more). Extra text = outputs much longer than the source needs or with markdown the source does not have (often an added explanation, a repeated sentence or invented content; review them). Cached input = share of input tokens read from the provider's prompt cache (billed at about a tenth). Cost / 1k items = mean cost of a successful item x 1,000; "not priced" = LiteLLM has no price for the model (usual for local models; set PARLANCE_LLM_USD_PER_1K_INPUT_TOKENS/_OUTPUT_TOKENS), and "(configured)" marks a cost from those rates. Quality columns exclude errored items.

## Scores with 95% intervals

| Pair | Mode | chrF | Term acc. | N (chrF / terms) |
|---|---|---|---|---|
| en->th | full | 95.8 [91.1, 99.4] | 100% [100%, 100%] | 7 / 7 |
| en->th | glossary | 90.1 [85.7, 94.3] | 100% [100%, 100%] | 7 / 7 |
| en->th | plain | 82.6 [75.6, 91.3] | 64% [42%, 83%] | 7 / 7 |
| th->en | full | 100.0 [100.0, 100.0] | 100% [100%, 100%] | 3 / 3 |
| th->en | glossary | 96.7 [85.4, 100.0] | 100% [100%, 100%] | 3 / 3 |
| th->en | plain | 82.2 [73.7, 93.2] | 60% [0%, 100%] | 3 / 3 |

Each cell reads `score [95% interval]`: a bootstrap over that mode's own successful items, so it shows how precisely one score is measured on this set. To compare modes use the paired differences below, which are tighter.

## Difference vs `glossary`

| Pair | Mode | Δ chrF | Δ Term acc. (pp) | TM hit rate | p chrF | p Term | Paired N |
|---|---|---|---|---|---|---|---|
| en->th | full | +5.7 [+2.9, +8.7] | +0 [+0, +0] | 100% | 0.062 | 1.000 | 7 |
| en->th | plain | -7.5 [-14.5, -1.3] | -36 [-58, -17] | – | 0.096 | 0.122 | 7 |
| th->en | full | +3.3 [+0.0, +14.6] | +0 [+0, +0] | 100% | 1.000 | 1.000 | 3 |
| th->en | plain | -14.5 [-26.3, -3.1] | -40 [-100, +0] | – | 0.992 | 1.000 | 3 |

## Feature contribution (`full` minus `full-minus-<feature>`)

> Add `full-minus-context`, `full-minus-domain`, `full-minus-glossary`, `full-minus-memory`, `full-minus-register` to `--modes` (or run `--ablation`) to measure every feature's contribution.

## Speed

| Pair | Mode | Item ms p50 / p95 | Segment ms p50 / p95 | Model ms / segment p50 | Document ms mean | Calls / segment | Tokens in / out per segment | Cost / 1k segments (USD) | Retries (ms) |
|---|---|---|---|---|---|---|---|---|---|
| en->th | plain | 2,372 / 2,513 | 2,372 / 2,513 | 2,371 | 4,153 | 1.00 | 128 / 68 | 0.936 | 0 (0.0) |
| th->en | plain | 1,988 / 2,104 | 1,988 / 2,104 | 1,418 | 2,670 | 1.00 | 162 / 74 | 1.067 | 0 (0.0) |
| en->th | glossary | 1,133 / 2,019 | 1,133 / 2,019 | 1,131 | 2,359 | 1.00 | 232 / 71 | 1.174 | 0 (0.0) |
| th->en | glossary | 889 / 1,289 | 889 / 1,289 | 888 | 1,445 | 1.00 | 220 / 24 | 0.683 | 0 (0.0) |
| en->th | full | 973 / 1,672 | 973 / 1,672 | 970 | 1,848 | 1.00 | 464 / 70 | 1.627 | 0 (0.0) |
| th->en | full | 820 / 1,006 | 820 / 1,006 | 817 | 1,200 | 1.00 | 401 / 23 | 1.035 | 0 (0.0) |

Item ms = an item's wall-clock time end to end (its document's context step when it ran it, the translation and every check), without rate-limited attempts and backoff waits (Retries). Segment ms = item time over its segments. Model ms = the draft, critique, refine and naturalize calls only. Document ms = the summed item times of a document (compute time: with concurrency the items overlap). p50 and p95 are over items. Measured at concurrency 8 on Windows-11-10.0.26300-SP0, 20 CPUs; numbers from other machines or concurrency do not compare. Full numbers: `speed.json`.

Milliseconds per segment by stage (retrieve = segment, glossary, memory and prompt build; naturalize = the rewrite call; check = terms, facts and output checks and the naturalize guard):

| Pair | Mode | retrieve | translate | check |
|---|---|---|---|---|
| en->th | plain | 0.3 | 2,371 | 1.4 |
| th->en | plain | 187 | 1,589 | 4.3 |
| en->th | glossary | 0.4 | 1,347 | 0.8 |
| th->en | glossary | 0.8 | 961 | 1.0 |
| en->th | full | 1.0 | 1,054 | 1.2 |
| th->en | full | 2.1 | 797 | 0.8 |

Δ chrF and Δ Term acc. cells read `difference [95% interval]`, computed on the items both modes translated (Paired N; term accuracy uses only the items with labelled terms). `*` marks a difference with p < 0.05 after Holm correction within each table, language pair and metric. p chrF and p Term are those corrected p-values (paired approximate randomization); raw p-values are in `comparisons.json`.

> **Small sample.** Some comparisons have fewer than 50 paired items (smallest: 3). Intervals are wide and a difference that is not marked `*` may still be real; treat these as rough.

## Needs-review flagging

| Mode | Pair | Signals used | Threshold | Flagged | Bad caught | chrF-bad caught | Term-bad caught | Bad among unflagged |
|---|---|---|---|---|---|---|---|---|
| plain | en->th | signals | 0.50 | 5/7 (71%) | 5/5 (100%) | 0/0 (–) | 5/5 (100%) | 0% |
| plain | en->th | signals | 0.70 | 7/7 (100%) | 5/5 (100%) | 0/0 (–) | 5/5 (100%) | – |
| plain | en->th | signals | 0.80 | 7/7 (100%) | 5/5 (100%) | 0/0 (–) | 5/5 (100%) | – |
| plain | en->th | signals | 0.85 | 7/7 (100%) | 5/5 (100%) | 0/0 (–) | 5/5 (100%) | – |
| plain | en->th | signals | 0.90 | 7/7 (100%) | 5/5 (100%) | 0/0 (–) | 5/5 (100%) | – |
| plain | en->th | signals | 0.95 | 7/7 (100%) | 5/5 (100%) | 0/0 (–) | 5/5 (100%) | – |
| plain | th->en | signals | 0.50 | 1/3 (33%) | 1/1 (100%) | 0/0 (–) | 1/1 (100%) | 0% |
| plain | th->en | signals | 0.70 | 3/3 (100%) | 1/1 (100%) | 0/0 (–) | 1/1 (100%) | – |
| plain | th->en | signals | 0.80 | 3/3 (100%) | 1/1 (100%) | 0/0 (–) | 1/1 (100%) | – |
| plain | th->en | signals | 0.85 | 3/3 (100%) | 1/1 (100%) | 0/0 (–) | 1/1 (100%) | – |
| plain | th->en | signals | 0.90 | 3/3 (100%) | 1/1 (100%) | 0/0 (–) | 1/1 (100%) | – |
| plain | th->en | signals | 0.95 | 3/3 (100%) | 1/1 (100%) | 0/0 (–) | 1/1 (100%) | – |
| plain | all | signals | 0.50 | 6/10 (60%) | 6/6 (100%) | 0/0 (–) | 6/6 (100%) | 0% |
| plain | all | signals | 0.70 | 10/10 (100%) | 6/6 (100%) | 0/0 (–) | 6/6 (100%) | – |
| plain | all | signals | 0.80 | 10/10 (100%) | 6/6 (100%) | 0/0 (–) | 6/6 (100%) | – |
| plain | all | signals | 0.85 | 10/10 (100%) | 6/6 (100%) | 0/0 (–) | 6/6 (100%) | – |
| plain | all | signals | 0.90 | 10/10 (100%) | 6/6 (100%) | 0/0 (–) | 6/6 (100%) | – |
| plain | all | signals | 0.95 | 10/10 (100%) | 6/6 (100%) | 0/0 (–) | 6/6 (100%) | – |
| glossary | en->th | signals | 0.50 | 0/7 (0%) | 0/0 (–) | 0/0 (–) | 0/0 (–) | 0% |
| glossary | en->th | signals | 0.70 | 7/7 (100%) | 0/0 (–) | 0/0 (–) | 0/0 (–) | – |
| glossary | en->th | signals | 0.80 | 7/7 (100%) | 0/0 (–) | 0/0 (–) | 0/0 (–) | – |
| glossary | en->th | signals | 0.85 | 7/7 (100%) | 0/0 (–) | 0/0 (–) | 0/0 (–) | – |
| glossary | en->th | signals | 0.90 | 7/7 (100%) | 0/0 (–) | 0/0 (–) | 0/0 (–) | – |
| glossary | en->th | signals | 0.95 | 7/7 (100%) | 0/0 (–) | 0/0 (–) | 0/0 (–) | – |
| glossary | th->en | signals | 0.50 | 0/3 (0%) | 0/0 (–) | 0/0 (–) | 0/0 (–) | 0% |
| glossary | th->en | signals | 0.70 | 3/3 (100%) | 0/0 (–) | 0/0 (–) | 0/0 (–) | – |
| glossary | th->en | signals | 0.80 | 3/3 (100%) | 0/0 (–) | 0/0 (–) | 0/0 (–) | – |
| glossary | th->en | signals | 0.85 | 3/3 (100%) | 0/0 (–) | 0/0 (–) | 0/0 (–) | – |
| glossary | th->en | signals | 0.90 | 3/3 (100%) | 0/0 (–) | 0/0 (–) | 0/0 (–) | – |
| glossary | th->en | signals | 0.95 | 3/3 (100%) | 0/0 (–) | 0/0 (–) | 0/0 (–) | – |
| glossary | all | signals | 0.50 | 0/10 (0%) | 0/0 (–) | 0/0 (–) | 0/0 (–) | 0% |
| glossary | all | signals | 0.70 | 10/10 (100%) | 0/0 (–) | 0/0 (–) | 0/0 (–) | – |
| glossary | all | signals | 0.80 | 10/10 (100%) | 0/0 (–) | 0/0 (–) | 0/0 (–) | – |
| glossary | all | signals | 0.85 | 10/10 (100%) | 0/0 (–) | 0/0 (–) | 0/0 (–) | – |
| glossary | all | signals | 0.90 | 10/10 (100%) | 0/0 (–) | 0/0 (–) | 0/0 (–) | – |
| glossary | all | signals | 0.95 | 10/10 (100%) | 0/0 (–) | 0/0 (–) | 0/0 (–) | – |
| full | en->th | signals | 0.50 | 0/7 (0%) | 0/0 (–) | 0/0 (–) | 0/0 (–) | 0% |
| full | en->th | signals | 0.70 | 2/7 (29%) | 0/0 (–) | 0/0 (–) | 0/0 (–) | 0% |
| full | en->th | signals | 0.80 | 3/7 (43%) | 0/0 (–) | 0/0 (–) | 0/0 (–) | 0% |
| full | en->th | signals | 0.85 | 3/7 (43%) | 0/0 (–) | 0/0 (–) | 0/0 (–) | 0% |
| full | en->th | signals | 0.90 | 5/7 (71%) | 0/0 (–) | 0/0 (–) | 0/0 (–) | 0% |
| full | en->th | signals | 0.95 | 7/7 (100%) | 0/0 (–) | 0/0 (–) | 0/0 (–) | – |
| full | th->en | signals | 0.50 | 0/3 (0%) | 0/0 (–) | 0/0 (–) | 0/0 (–) | 0% |
| full | th->en | signals | 0.70 | 0/3 (0%) | 0/0 (–) | 0/0 (–) | 0/0 (–) | 0% |
| full | th->en | signals | 0.80 | 0/3 (0%) | 0/0 (–) | 0/0 (–) | 0/0 (–) | 0% |
| full | th->en | signals | 0.85 | 1/3 (33%) | 0/0 (–) | 0/0 (–) | 0/0 (–) | 0% |
| full | th->en | signals | 0.90 | 2/3 (67%) | 0/0 (–) | 0/0 (–) | 0/0 (–) | 0% |
| full | th->en | signals | 0.95 | 3/3 (100%) | 0/0 (–) | 0/0 (–) | 0/0 (–) | – |
| full | all | signals | 0.50 | 0/10 (0%) | 0/0 (–) | 0/0 (–) | 0/0 (–) | 0% |
| full | all | signals | 0.70 | 2/10 (20%) | 0/0 (–) | 0/0 (–) | 0/0 (–) | 0% |
| full | all | signals | 0.80 | 3/10 (30%) | 0/0 (–) | 0/0 (–) | 0/0 (–) | 0% |
| full | all | signals | 0.85 | 4/10 (40%) | 0/0 (–) | 0/0 (–) | 0/0 (–) | 0% |
| full | all | signals | 0.90 | 7/10 (70%) | 0/0 (–) | 0/0 (–) | 0/0 (–) | 0% |
| full | all | signals | 0.95 | 10/10 (100%) | 0/0 (–) | 0/0 (–) | 0/0 (–) | – |

Unit: eval item (flagged if any of its segments needs review). Bad = sentence chrF below 60 against the reference (chrF-bad) or a labelled expected term missing or replaced by a forbidden variant (term-bad). A missed glossary term always flags, so term-bad recall is high by construction; chrF-bad is the independent test. Bad among unflagged = share of the items a reviewer would skip that are bad.

Translation memory: data/translation_memory.csv, 24 rows, embedder `hashing-trigram`, limit 3, min score 0.5. Leakage guard: Translation memory entries whose normalized source text occurs in the item's source, or whose normalized target text occurs in the item's reference, are never retrieved.
