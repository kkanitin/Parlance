# Parlance eval — 2026-11-26T11:12:43+00:00

- Dataset: `data/public/v0.2/test_set.jsonl` (622 items, origin: public, sha256 `0eb34ffc7264`, version `oic-insurance-acts@0.2`)
- LLM: `anthropic/claude-sonnet-5-5` (requested temperature 0.0)
- Prompt template: `translate.v1@8efe4b52`
- Concurrency: 8 model calls at a time; 0 rate-limit retries
- Git: `4190723`

| Pair | Mode | N | chrF | Term acc. | TM hit rate | Forbidden | Errors | Numbering failures | Extra text | Avg latency (ms) | Cached input | Cost (USD) | Cost / 1k items (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| en->th | full | 311 | 77.7 | 100% | 59% | 0 | 0 | 1 (0%) | 1 (0%) | 2074 | 0% | 1.2373 | 3.98 |
| en->th | llm[domain+glossary+register+context+memory+refine] | 311 | 78.3 | 100% | 59% | 0 | 0 | 0 (0%) | 1 (0%) | 4977 | 0% | 3.7467 | 12.05 |
| th->en | full | 311 | 67.9 | 100% | 25% | 0 | 0 | 0 (0%) | 0 (0%) | 1531 | 0% | 0.7825 | 2.52 |
| th->en | llm[domain+glossary+register+context+memory+refine] | 311 | 68.1 | 100% | 25% | 0 | 0 | 0 (0%) | 0 (0%) | 4436 | 0% | 3.2581 | 10.48 |

Term acc. = labelled expected terms rendered with the approved translation (micro-average). TM hit rate = items whose prompt had at least one translation memory example. Forbidden = outputs using a banned variant. Numbering failures = LLM outputs that lost the `[n]` segment numbering (the text is kept but not aligned to segments; weak models do this more). Extra text = outputs much longer than the source needs or with markdown the source does not have (often an added explanation, a repeated sentence or invented content; review them). Cached input = share of input tokens read from the provider's prompt cache (billed at about a tenth). Cost / 1k items = mean cost of a successful item x 1,000; "not priced" = LiteLLM has no price for the model (usual for local models; set PARLANCE_LLM_USD_PER_1K_INPUT_TOKENS/_OUTPUT_TOKENS), and "(configured)" marks a cost from those rates. Quality columns exclude errored items.

## Scores with 95% intervals

| Pair | Mode | chrF | Term acc. | N (chrF / terms) |
|---|---|---|---|---|
| en->th | full | 77.7 [75.5, 79.4] | 100% [98%, 100%] | 311 / 187 |
| en->th | llm[domain+glossary+register+context+memory+refine] | 78.3 [77.1, 79.3] | 100% [100%, 100%] | 311 / 187 |
| th->en | full | 67.9 [66.9, 68.8] | 100% [100%, 100%] | 311 / 187 |
| th->en | llm[domain+glossary+register+context+memory+refine] | 68.1 [67.2, 69.0] | 100% [99%, 100%] | 311 / 187 |

Each cell reads `score [95% interval]`: a bootstrap over that mode's own successful items, so it shows how precisely one score is measured on this set. To compare modes use the paired differences below, which are tighter.

## Feature contribution (`full` minus `full-minus-<feature>`)

> Add `full-minus-context`, `full-minus-domain`, `full-minus-glossary`, `full-minus-memory`, `full-minus-register` to `--modes` (or run `--ablation`) to measure every feature's contribution.

## Comparisons (variant minus `vs`)

| Pair | Variant | vs | Δ chrF | Δ Term acc. (pp) | Δ Forbidden | Δ Cost / segment (USD) | Δ Avg latency / segment (ms) | Errors (variant / vs) | p chrF | p Term | Paired N |
|---|---|---|---|---|---|---|---|---|---|---|---|
| en->th | llm[domain+glossary+register+context+memory+refine] | full | +0.6 [-0.6, +2.5] | +0 [+0, +2] | +0 | +0.00479 | +1723 | 0 / 0 | 0.932 | 1.000 | 311 |
| th->en | llm[domain+glossary+register+context+memory+refine] | full | +0.2 [-0.2, +0.5] | -0 [-1, +0] | +0 | +0.00378 | +1379 | 0 / 0 | 0.379 | 1.000 | 311 |

Pairs from `--compare A:B`, plus each `refine` variant against the same features without `refine`. Δ Cost and Δ Avg latency are per segment, over each variant's own successful items as in the main table (latency is model time: draft, critic and refine calls, not the quality estimate; cost covers every call, the quality estimate included); a positive value is what the variant adds. Errored items are excluded.

## Refine pass (MQM critique, then fix the flagged spans)

| Pair | Variant | Items | Segments | Sent to critic | Errors (accuracy / terminology / fluency / style) | Severity (minor / major / critical) | Segments changed | Fallbacks | Needs review (draft → final) |
|---|---|---|---|---|---|---|---|---|---|
| en->th | llm[domain+glossary+register+context+memory+refine] | 311 | 524 | 524 | 18 / 1 / 11 / 2 | 23 / 8 / 1 | 32 (6%) | 0 | – → 523 (100%) |
| th->en | llm[domain+glossary+register+context+memory+refine] | 311 | 655 | 655 | 19 / 2 / 17 / 16 | 44 / 9 / 1 | 48 (7%) | 0 | – → 646 (99%) |

Sent to critic = segments critiqued. Errors and Severity count the critic's kept annotations. Segments changed = drafts the refiner replaced. Fallbacks = items where the pass kept the draft (critique failed or unusable, refine failed or lost the numbering, or the draft lost its own). Needs review: the draft's count is known only with scope `needs_review`, which decides the draft first; without a quality estimate every segment without a hard rule has the no-signal confidence (0.5), below the default threshold, so both counts are near 100% and say little.

Δ chrF and Δ Term acc. cells read `difference [95% interval]`, computed on the items both modes translated (Paired N; term accuracy uses only the items with labelled terms). `*` marks a difference with p < 0.05 after Holm correction within each table, language pair and metric. p chrF and p Term are those corrected p-values (paired approximate randomization); raw p-values are in `comparisons.json`.

## Needs-review flagging

| Mode | Pair | Signals used | Threshold | Flagged | Bad caught | chrF-bad caught | Term-bad caught | Bad among unflagged |
|---|---|---|---|---|---|---|---|---|
| full | en->th | signals | 0.50 | 13/311 (4%) | 2/38 (5%) | 2/38 (5%) | 1/1 (100%) | 12% |
| full | en->th | signals | 0.70 | 311/311 (100%) | 38/38 (100%) | 38/38 (100%) | 1/1 (100%) | – |
| full | en->th | signals | 0.80 | 311/311 (100%) | 38/38 (100%) | 38/38 (100%) | 1/1 (100%) | – |
| full | en->th | signals | 0.85 | 311/311 (100%) | 38/38 (100%) | 38/38 (100%) | 1/1 (100%) | – |
| full | en->th | signals | 0.90 | 311/311 (100%) | 38/38 (100%) | 38/38 (100%) | 1/1 (100%) | – |
| full | en->th | signals | 0.95 | 311/311 (100%) | 38/38 (100%) | 38/38 (100%) | 1/1 (100%) | – |
| full | th->en | signals | 0.50 | 15/311 (5%) | 2/79 (3%) | 2/79 (3%) | 0/0 (–) | 26% |
| full | th->en | signals | 0.70 | 307/311 (99%) | 78/79 (99%) | 78/79 (99%) | 0/0 (–) | 25% |
| full | th->en | signals | 0.80 | 309/311 (99%) | 78/79 (99%) | 78/79 (99%) | 0/0 (–) | 50% |
| full | th->en | signals | 0.85 | 310/311 (100%) | 79/79 (100%) | 79/79 (100%) | 0/0 (–) | 0% |
| full | th->en | signals | 0.90 | 310/311 (100%) | 79/79 (100%) | 79/79 (100%) | 0/0 (–) | 0% |
| full | th->en | signals | 0.95 | 311/311 (100%) | 79/79 (100%) | 79/79 (100%) | 0/0 (–) | – |
| full | all | signals | 0.50 | 28/622 (5%) | 4/117 (3%) | 4/117 (3%) | 1/1 (100%) | 19% |
| full | all | signals | 0.70 | 618/622 (99%) | 116/117 (99%) | 116/117 (99%) | 1/1 (100%) | 25% |
| full | all | signals | 0.80 | 620/622 (100%) | 116/117 (99%) | 116/117 (99%) | 1/1 (100%) | 50% |
| full | all | signals | 0.85 | 621/622 (100%) | 117/117 (100%) | 117/117 (100%) | 1/1 (100%) | 0% |
| full | all | signals | 0.90 | 621/622 (100%) | 117/117 (100%) | 117/117 (100%) | 1/1 (100%) | 0% |
| full | all | signals | 0.95 | 622/622 (100%) | 117/117 (100%) | 117/117 (100%) | 1/1 (100%) | – |
| llm[domain+glossary+register+context+memory+refine] | en->th | signals | 0.50 | 8/311 (3%) | 1/34 (3%) | 1/34 (3%) | 0/0 (–) | 11% |
| llm[domain+glossary+register+context+memory+refine] | en->th | signals | 0.70 | 311/311 (100%) | 34/34 (100%) | 34/34 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+refine] | en->th | signals | 0.80 | 311/311 (100%) | 34/34 (100%) | 34/34 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+refine] | en->th | signals | 0.85 | 311/311 (100%) | 34/34 (100%) | 34/34 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+refine] | en->th | signals | 0.90 | 311/311 (100%) | 34/34 (100%) | 34/34 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+refine] | en->th | signals | 0.95 | 311/311 (100%) | 34/34 (100%) | 34/34 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+refine] | th->en | signals | 0.50 | 17/311 (5%) | 3/71 (4%) | 2/70 (3%) | 1/1 (100%) | 23% |
| llm[domain+glossary+register+context+memory+refine] | th->en | signals | 0.70 | 307/311 (99%) | 70/71 (99%) | 69/70 (99%) | 1/1 (100%) | 25% |
| llm[domain+glossary+register+context+memory+refine] | th->en | signals | 0.80 | 309/311 (99%) | 71/71 (100%) | 70/70 (100%) | 1/1 (100%) | 0% |
| llm[domain+glossary+register+context+memory+refine] | th->en | signals | 0.85 | 310/311 (100%) | 71/71 (100%) | 70/70 (100%) | 1/1 (100%) | 0% |
| llm[domain+glossary+register+context+memory+refine] | th->en | signals | 0.90 | 310/311 (100%) | 71/71 (100%) | 70/70 (100%) | 1/1 (100%) | 0% |
| llm[domain+glossary+register+context+memory+refine] | th->en | signals | 0.95 | 311/311 (100%) | 71/71 (100%) | 70/70 (100%) | 1/1 (100%) | – |
| llm[domain+glossary+register+context+memory+refine] | all | signals | 0.50 | 25/622 (4%) | 4/105 (4%) | 3/104 (3%) | 1/1 (100%) | 17% |
| llm[domain+glossary+register+context+memory+refine] | all | signals | 0.70 | 618/622 (99%) | 104/105 (99%) | 103/104 (99%) | 1/1 (100%) | 25% |
| llm[domain+glossary+register+context+memory+refine] | all | signals | 0.80 | 620/622 (100%) | 105/105 (100%) | 104/104 (100%) | 1/1 (100%) | 0% |
| llm[domain+glossary+register+context+memory+refine] | all | signals | 0.85 | 621/622 (100%) | 105/105 (100%) | 104/104 (100%) | 1/1 (100%) | 0% |
| llm[domain+glossary+register+context+memory+refine] | all | signals | 0.90 | 621/622 (100%) | 105/105 (100%) | 104/104 (100%) | 1/1 (100%) | 0% |
| llm[domain+glossary+register+context+memory+refine] | all | signals | 0.95 | 622/622 (100%) | 105/105 (100%) | 104/104 (100%) | 1/1 (100%) | – |

Unit: eval item (flagged if any of its segments needs review). Bad = sentence chrF below 60 against the reference (chrF-bad) or a labelled expected term missing or replaced by a forbidden variant (term-bad). A missed glossary term always flags, so term-bad recall is high by construction; chrF-bad is the independent test. Bad among unflagged = share of the items a reviewer would skip that are bad.

Translation memory: data/public/v0.2/translation_memory.csv, 118 rows, embedder `hashing-trigram`, limit 3, min score 0.5. Leakage guard: Translation memory entries whose normalized source text occurs in the item's source, or whose normalized target text occurs in the item's reference, are never retrieved.
