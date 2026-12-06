# Parlance eval — 2026-12-06T03:43:35+00:00

- Dataset: `data/public/v0.3/test_set.tuning.jsonl` (100 items, origin: public, sha256 `dd5caa261058`, version `oic-insurance-acts@0.3`)
- **Tuning set**: 100 of the 622 items in `test_set.jsonl` (seed 20261127). Use the full set for published numbers.
- LLM: `anthropic/claude-sonnet-5-5` (requested temperature 0.0)
- Prompt template: `translate.v1@8efe4b52`
- Concurrency: 8 model calls at a time; 0 rate-limit retries
- Git: `72643b9`

| Pair | Mode | N | chrF | Term acc. | TM hit rate | Forbidden | Errors | Numbering failures | Extra text | Avg latency (ms) | Cached input | Cost (USD) | Cost / 1k items (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| en->th | full | 50 | 77.5 | 97% | 58% | 0 | 0 | 0 (0%) | 0 (0%) | 2358 | 0% | 0.2212 | 4.42 |
| en->th | llm[domain+glossary+register+context+memory+stable_prefix] | 50 | 77.7 | 98% | 58% | 0 | 0 | 0 (0%) | 0 (0%) | 2392 | 0% | 0.2504 | 5.01 |
| en->th | llm[domain+glossary+register+context+memory+summary] | 50 | 78.8 | 98% | 58% | 0 | 0 | 0 (0%) | 0 (0%) | 2596 | 32% | 0.2166 | 4.33 |
| th->en | full | 50 | 70.1 | 98% | 0% | 0 | 0 | 0 (0%) | 0 (0%) | 1856 | 0% | 0.1377 | 2.75 |
| th->en | llm[domain+glossary+register+context+memory+stable_prefix] | 50 | 70.4 | 98% | 0% | 0 | 0 | 0 (0%) | 1 (2%) | 2103 | 0% | 0.1692 | 3.38 |
| th->en | llm[domain+glossary+register+context+memory+summary] | 50 | 68.8 | 97% | 0% | 0 | 0 | 1 (2%) | 0 (0%) | 2252 | 0% | 0.1958 | 3.92 |

Term acc. = labelled expected terms rendered with the approved translation (micro-average). TM hit rate = items whose prompt had at least one translation memory example. Forbidden = outputs using a banned variant. Numbering failures = LLM outputs that lost the `[n]` segment numbering (the text is kept but not aligned to segments; weak models do this more). Extra text = outputs much longer than the source needs or with markdown the source does not have (often an added explanation, a repeated sentence or invented content; review them). Cached input = share of input tokens read from the provider's prompt cache (billed at about a tenth). Cost / 1k items = mean cost of a successful item x 1,000; "not priced" = LiteLLM has no price for the model (usual for local models; set PARLANCE_LLM_USD_PER_1K_INPUT_TOKENS/_OUTPUT_TOKENS), and "(configured)" marks a cost from those rates. Quality columns exclude errored items.

## Scores with 95% intervals

| Pair | Mode | chrF | Term acc. | N (chrF / terms) |
|---|---|---|---|---|
| en->th | full | 77.5 [74.9, 80.1] | 97% [94%, 99%] | 50 / 44 |
| en->th | llm[domain+glossary+register+context+memory+stable_prefix] | 77.7 [75.1, 80.4] | 98% [95%, 100%] | 50 / 44 |
| en->th | llm[domain+glossary+register+context+memory+summary] | 78.8 [76.1, 81.5] | 98% [95%, 100%] | 50 / 44 |
| th->en | full | 70.1 [67.7, 72.0] | 98% [96%, 100%] | 50 / 44 |
| th->en | llm[domain+glossary+register+context+memory+stable_prefix] | 70.4 [68.4, 72.1] | 98% [96%, 100%] | 50 / 44 |
| th->en | llm[domain+glossary+register+context+memory+summary] | 68.8 [65.8, 70.9] | 97% [94%, 100%] | 50 / 44 |

Each cell reads `score [95% interval]`: a bootstrap over that mode's own successful items, so it shows how precisely one score is measured on this set. To compare modes use the paired differences below, which are tighter.

## Feature contribution (`full` minus `full-minus-<feature>`)

> Add `full-minus-context`, `full-minus-domain`, `full-minus-glossary`, `full-minus-memory`, `full-minus-register` to `--modes` (or run `--ablation`) to measure every feature's contribution.

## Term consistency (same term, same rendering across the document)

| Variant | Pair | Document | Terms in 2+ items | Rendered one way | Share | Distinct renderings (mean) |
|---|---|---|---|---|---|---|
| `full` | en->th | life-act | 25 | 24 | 96% | 1.04 |
| `llm[domain+glossary+register+context+memory+stable_prefix]` | en->th | life-act | 25 | 24 | 96% | 1.04 |
| `llm[domain+glossary+register+context+memory+summary]` | en->th | life-act | 25 | 24 | 96% | 1.04 |
| `full` | th->en | life-act | 35 | 34 | 97% | 1.03 |
| `llm[domain+glossary+register+context+memory+stable_prefix]` | th->en | life-act | 35 | 33 | 94% | 1.06 |
| `llm[domain+glossary+register+context+memory+summary]` | th->en | life-act | 35 | 31 | 89% | 1.11 |

Terms = glossary and defined terms found in the source of at least two items of the document. A term is rendered one way when every occurrence uses the same rendering among its approved or pinned target, its forbidden variants and the renderings this run proposed; an output with none of them counts against it. Each public test set is one document per direction, so this covers one document.

## Needs-review flagging

| Mode | Pair | Signals used | Threshold | Flagged | Bad caught | chrF-bad caught | Term-bad caught | Bad among unflagged |
|---|---|---|---|---|---|---|---|---|
| full | en->th | signals | 0.50 | 9/50 (18%) | 5/10 (50%) | 1/6 (17%) | 4/4 (100%) | 12% |
| full | en->th | signals | 0.70 | 50/50 (100%) | 10/10 (100%) | 6/6 (100%) | 4/4 (100%) | – |
| full | en->th | signals | 0.80 | 50/50 (100%) | 10/10 (100%) | 6/6 (100%) | 4/4 (100%) | – |
| full | en->th | signals | 0.85 | 50/50 (100%) | 10/10 (100%) | 6/6 (100%) | 4/4 (100%) | – |
| full | en->th | signals | 0.90 | 50/50 (100%) | 10/10 (100%) | 6/6 (100%) | 4/4 (100%) | – |
| full | en->th | signals | 0.95 | 50/50 (100%) | 10/10 (100%) | 6/6 (100%) | 4/4 (100%) | – |
| full | th->en | signals | 0.50 | 6/50 (12%) | 5/11 (45%) | 2/8 (25%) | 4/4 (100%) | 14% |
| full | th->en | signals | 0.70 | 50/50 (100%) | 11/11 (100%) | 8/8 (100%) | 4/4 (100%) | – |
| full | th->en | signals | 0.80 | 50/50 (100%) | 11/11 (100%) | 8/8 (100%) | 4/4 (100%) | – |
| full | th->en | signals | 0.85 | 50/50 (100%) | 11/11 (100%) | 8/8 (100%) | 4/4 (100%) | – |
| full | th->en | signals | 0.90 | 50/50 (100%) | 11/11 (100%) | 8/8 (100%) | 4/4 (100%) | – |
| full | th->en | signals | 0.95 | 50/50 (100%) | 11/11 (100%) | 8/8 (100%) | 4/4 (100%) | – |
| full | all | signals | 0.50 | 15/100 (15%) | 10/21 (48%) | 3/14 (21%) | 8/8 (100%) | 13% |
| full | all | signals | 0.70 | 100/100 (100%) | 21/21 (100%) | 14/14 (100%) | 8/8 (100%) | – |
| full | all | signals | 0.80 | 100/100 (100%) | 21/21 (100%) | 14/14 (100%) | 8/8 (100%) | – |
| full | all | signals | 0.85 | 100/100 (100%) | 21/21 (100%) | 14/14 (100%) | 8/8 (100%) | – |
| full | all | signals | 0.90 | 100/100 (100%) | 21/21 (100%) | 14/14 (100%) | 8/8 (100%) | – |
| full | all | signals | 0.95 | 100/100 (100%) | 21/21 (100%) | 14/14 (100%) | 8/8 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->th | signals | 0.50 | 9/50 (18%) | 4/7 (57%) | 1/4 (25%) | 3/3 (100%) | 7% |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->th | signals | 0.70 | 50/50 (100%) | 7/7 (100%) | 4/4 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->th | signals | 0.80 | 50/50 (100%) | 7/7 (100%) | 4/4 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->th | signals | 0.85 | 50/50 (100%) | 7/7 (100%) | 4/4 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->th | signals | 0.90 | 50/50 (100%) | 7/7 (100%) | 4/4 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->th | signals | 0.95 | 50/50 (100%) | 7/7 (100%) | 4/4 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | th->en | signals | 0.50 | 9/50 (18%) | 5/12 (42%) | 2/9 (22%) | 4/4 (100%) | 17% |
| llm[domain+glossary+register+context+memory+stable_prefix] | th->en | signals | 0.70 | 50/50 (100%) | 12/12 (100%) | 9/9 (100%) | 4/4 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | th->en | signals | 0.80 | 50/50 (100%) | 12/12 (100%) | 9/9 (100%) | 4/4 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | th->en | signals | 0.85 | 50/50 (100%) | 12/12 (100%) | 9/9 (100%) | 4/4 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | th->en | signals | 0.90 | 50/50 (100%) | 12/12 (100%) | 9/9 (100%) | 4/4 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | th->en | signals | 0.95 | 50/50 (100%) | 12/12 (100%) | 9/9 (100%) | 4/4 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.50 | 18/100 (18%) | 9/19 (47%) | 3/13 (23%) | 7/7 (100%) | 12% |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.70 | 100/100 (100%) | 19/19 (100%) | 13/13 (100%) | 7/7 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.80 | 100/100 (100%) | 19/19 (100%) | 13/13 (100%) | 7/7 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.85 | 100/100 (100%) | 19/19 (100%) | 13/13 (100%) | 7/7 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.90 | 100/100 (100%) | 19/19 (100%) | 13/13 (100%) | 7/7 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.95 | 100/100 (100%) | 19/19 (100%) | 13/13 (100%) | 7/7 (100%) | – |
| llm[domain+glossary+register+context+memory+summary] | en->th | signals | 0.50 | 9/50 (18%) | 3/7 (43%) | 0/4 (0%) | 3/3 (100%) | 10% |
| llm[domain+glossary+register+context+memory+summary] | en->th | signals | 0.70 | 50/50 (100%) | 7/7 (100%) | 4/4 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+summary] | en->th | signals | 0.80 | 50/50 (100%) | 7/7 (100%) | 4/4 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+summary] | en->th | signals | 0.85 | 50/50 (100%) | 7/7 (100%) | 4/4 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+summary] | en->th | signals | 0.90 | 50/50 (100%) | 7/7 (100%) | 4/4 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+summary] | en->th | signals | 0.95 | 50/50 (100%) | 7/7 (100%) | 4/4 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+summary] | th->en | signals | 0.50 | 6/50 (12%) | 5/11 (45%) | 2/8 (25%) | 4/4 (100%) | 14% |
| llm[domain+glossary+register+context+memory+summary] | th->en | signals | 0.70 | 50/50 (100%) | 11/11 (100%) | 8/8 (100%) | 4/4 (100%) | – |
| llm[domain+glossary+register+context+memory+summary] | th->en | signals | 0.80 | 50/50 (100%) | 11/11 (100%) | 8/8 (100%) | 4/4 (100%) | – |
| llm[domain+glossary+register+context+memory+summary] | th->en | signals | 0.85 | 50/50 (100%) | 11/11 (100%) | 8/8 (100%) | 4/4 (100%) | – |
| llm[domain+glossary+register+context+memory+summary] | th->en | signals | 0.90 | 50/50 (100%) | 11/11 (100%) | 8/8 (100%) | 4/4 (100%) | – |
| llm[domain+glossary+register+context+memory+summary] | th->en | signals | 0.95 | 50/50 (100%) | 11/11 (100%) | 8/8 (100%) | 4/4 (100%) | – |
| llm[domain+glossary+register+context+memory+summary] | all | signals | 0.50 | 15/100 (15%) | 8/18 (44%) | 2/12 (17%) | 7/7 (100%) | 12% |
| llm[domain+glossary+register+context+memory+summary] | all | signals | 0.70 | 100/100 (100%) | 18/18 (100%) | 12/12 (100%) | 7/7 (100%) | – |
| llm[domain+glossary+register+context+memory+summary] | all | signals | 0.80 | 100/100 (100%) | 18/18 (100%) | 12/12 (100%) | 7/7 (100%) | – |
| llm[domain+glossary+register+context+memory+summary] | all | signals | 0.85 | 100/100 (100%) | 18/18 (100%) | 12/12 (100%) | 7/7 (100%) | – |
| llm[domain+glossary+register+context+memory+summary] | all | signals | 0.90 | 100/100 (100%) | 18/18 (100%) | 12/12 (100%) | 7/7 (100%) | – |
| llm[domain+glossary+register+context+memory+summary] | all | signals | 0.95 | 100/100 (100%) | 18/18 (100%) | 12/12 (100%) | 7/7 (100%) | – |

Unit: eval item (flagged if any of its segments needs review). Bad = sentence chrF below 60 against the reference (chrF-bad) or a labelled expected term missing or replaced by a forbidden variant (term-bad). A missed glossary term always flags, so term-bad recall is high by construction; chrF-bad is the independent test. Bad among unflagged = share of the items a reviewer would skip that are bad.

Translation memory: data/public/v0.3/translation_memory.csv, 118 rows, embedder `hashing-trigram`, limit 3, min score 0.5. Leakage guard: Translation memory entries whose normalized source text occurs in the item's source, or whose normalized target text occurs in the item's reference, are never retrieved.
