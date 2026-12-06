# Parlance eval — 2026-11-28T03:06:31+00:00

- Dataset: `data/public/v0.3/test_set.tuning.jsonl` (100 items, origin: public, sha256 `dd5caa261058`, version `oic-insurance-acts@0.3`)
- **Tuning set**: 100 of the 622 items in `test_set.jsonl` (seed 20261127). Use the full set for published numbers.
- LLM: `anthropic/claude-sonnet-5-5` (requested temperature 0.0)
- Prompt template: `translate.v1@8efe4b52`
- Concurrency: 8 model calls at a time; 50 rate-limit retries
- Git: `6669c39`

| Pair | Mode | N | chrF | Term acc. | TM hit rate | Forbidden | Errors | Numbering failures | Extra text | Avg latency (ms) | Cached input | Cost (USD) | Cost / 1k items (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| en->th | deepl | 50 | 60.7 | 77% | – | 0 | 0 | – | 0 (0%) | 598 | – | 0.3890 (configured) | 7.78 (configured) |
| en->th | full | 50 | 77.8 | 98% | 58% | 0 | 0 | 0 (0%) | 0 (0%) | 2157 | 0% | 0.2216 | 4.43 |
| en->th | google | 50 | 63.0 | 82% | – | 0 | 0 | – | 0 (0%) | 277 | – | 0.3112 | 6.22 |
| en->th | plain | 50 | 74.7 | 93% | – | 0 | 0 | 0 (0%) | 0 (0%) | 2027 | 0% | 0.1290 | 2.58 |
| th->en | deepl | 50 | 62.6 | 73% | – | 0 | 0 | – | 0 (0%) | 502 | – | 0.3271 (configured) | 6.54 (configured) |
| th->en | full | 50 | 70.3 | 99% | 26% | 0 | 0 | 0 (0%) | 0 (0%) | 1556 | 0% | 0.1434 | 2.87 |
| th->en | google | 50 | 62.6 | 78% | – | 0 | 0 | – | 0 (0%) | 312 | – | 0.2617 | 5.23 |
| th->en | plain | 50 | 67.2 | 76% | – | 0 | 0 | 0 (0%) | 0 (0%) | 1541 | 0% | 0.0936 | 1.87 |

Term acc. = labelled expected terms rendered with the approved translation (micro-average). TM hit rate = items whose prompt had at least one translation memory example. Forbidden = outputs using a banned variant. Numbering failures = LLM outputs that lost the `[n]` segment numbering (the text is kept but not aligned to segments; weak models do this more). Extra text = outputs much longer than the source needs or with markdown the source does not have (often an added explanation, a repeated sentence or invented content; review them). Cached input = share of input tokens read from the provider's prompt cache (billed at about a tenth). Cost / 1k items = mean cost of a successful item x 1,000; "not priced" = LiteLLM has no price for the model (usual for local models; set PARLANCE_LLM_USD_PER_1K_INPUT_TOKENS/_OUTPUT_TOKENS), and "(configured)" marks a cost from those rates. Quality columns exclude errored items.

## Scores with 95% intervals

| Pair | Mode | chrF | Term acc. | N (chrF / terms) |
|---|---|---|---|---|
| en->th | deepl | 60.7 [58.4, 63.1] | 77% [72%, 83%] | 50 / 44 |
| en->th | full | 77.8 [75.2, 80.3] | 98% [95%, 100%] | 50 / 44 |
| en->th | google | 63.0 [61.0, 65.6] | 82% [76%, 88%] | 50 / 44 |
| en->th | plain | 74.7 [72.3, 77.2] | 93% [90%, 96%] | 50 / 44 |
| th->en | deepl | 62.6 [60.7, 64.2] | 73% [67%, 79%] | 50 / 44 |
| th->en | full | 70.3 [68.1, 72.3] | 99% [98%, 100%] | 50 / 44 |
| th->en | google | 62.6 [60.3, 64.5] | 78% [73%, 85%] | 50 / 44 |
| th->en | plain | 67.2 [65.5, 68.6] | 76% [69%, 83%] | 50 / 44 |

Each cell reads `score [95% interval]`: a bootstrap over that mode's own successful items, so it shows how precisely one score is measured on this set. To compare modes use the paired differences below, which are tighter.

## Feature contribution (`full` minus `full-minus-<feature>`)

> Add `full-minus-context`, `full-minus-domain`, `full-minus-glossary`, `full-minus-memory`, `full-minus-register` to `--modes` (or run `--ablation`) to measure every feature's contribution.

## Term consistency (same term, same rendering across the document)

| Variant | Pair | Document | Terms in 2+ items | Rendered one way | Share | Distinct renderings (mean) |
|---|---|---|---|---|---|---|
| `deepl` | en->th | life-act | 25 | 12 | 48% | 1.36 |
| `full` | en->th | life-act | 25 | 24 | 96% | 1.04 |
| `google` | en->th | life-act | 25 | 12 | 48% | 1.36 |
| `plain` | en->th | life-act | 25 | 20 | 80% | 1.20 |
| `deepl` | th->en | life-act | 35 | 17 | 49% | 1.31 |
| `full` | th->en | life-act | 35 | 35 | 100% | 1.00 |
| `google` | th->en | life-act | 35 | 21 | 60% | 1.29 |
| `plain` | th->en | life-act | 35 | 21 | 60% | 1.23 |

Terms = glossary and defined terms found in the source of at least two items of the document. A term is rendered one way when every occurrence uses the same rendering among its approved or pinned target, its forbidden variants and the renderings this run proposed; an output with none of them counts against it. Each public test set is one document per direction, so this covers one document.

## Needs-review flagging

| Mode | Pair | Signals used | Threshold | Flagged | Bad caught | chrF-bad caught | Term-bad caught | Bad among unflagged |
|---|---|---|---|---|---|---|---|---|
| google | en->th | signals | 0.50 | 23/50 (46%) | 17/28 (61%) | 4/15 (27%) | 16/16 (100%) | 41% |
| google | en->th | signals | 0.70 | 50/50 (100%) | 28/28 (100%) | 15/15 (100%) | 16/16 (100%) | – |
| google | en->th | signals | 0.80 | 50/50 (100%) | 28/28 (100%) | 15/15 (100%) | 16/16 (100%) | – |
| google | en->th | signals | 0.85 | 50/50 (100%) | 28/28 (100%) | 15/15 (100%) | 16/16 (100%) | – |
| google | en->th | signals | 0.90 | 50/50 (100%) | 28/28 (100%) | 15/15 (100%) | 16/16 (100%) | – |
| google | en->th | signals | 0.95 | 50/50 (100%) | 28/28 (100%) | 15/15 (100%) | 16/16 (100%) | – |
| google | th->en | signals | 0.50 | 21/50 (42%) | 21/35 (60%) | 10/24 (42%) | 19/19 (100%) | 48% |
| google | th->en | signals | 0.70 | 50/50 (100%) | 35/35 (100%) | 24/24 (100%) | 19/19 (100%) | – |
| google | th->en | signals | 0.80 | 50/50 (100%) | 35/35 (100%) | 24/24 (100%) | 19/19 (100%) | – |
| google | th->en | signals | 0.85 | 50/50 (100%) | 35/35 (100%) | 24/24 (100%) | 19/19 (100%) | – |
| google | th->en | signals | 0.90 | 50/50 (100%) | 35/35 (100%) | 24/24 (100%) | 19/19 (100%) | – |
| google | th->en | signals | 0.95 | 50/50 (100%) | 35/35 (100%) | 24/24 (100%) | 19/19 (100%) | – |
| google | all | signals | 0.50 | 44/100 (44%) | 38/63 (60%) | 14/39 (36%) | 35/35 (100%) | 45% |
| google | all | signals | 0.70 | 100/100 (100%) | 63/63 (100%) | 39/39 (100%) | 35/35 (100%) | – |
| google | all | signals | 0.80 | 100/100 (100%) | 63/63 (100%) | 39/39 (100%) | 35/35 (100%) | – |
| google | all | signals | 0.85 | 100/100 (100%) | 63/63 (100%) | 39/39 (100%) | 35/35 (100%) | – |
| google | all | signals | 0.90 | 100/100 (100%) | 63/63 (100%) | 39/39 (100%) | 35/35 (100%) | – |
| google | all | signals | 0.95 | 100/100 (100%) | 63/63 (100%) | 39/39 (100%) | 35/35 (100%) | – |
| deepl | en->th | signals | 0.50 | 27/50 (54%) | 25/37 (68%) | 13/25 (52%) | 23/23 (100%) | 52% |
| deepl | en->th | signals | 0.70 | 50/50 (100%) | 37/37 (100%) | 25/25 (100%) | 23/23 (100%) | – |
| deepl | en->th | signals | 0.80 | 50/50 (100%) | 37/37 (100%) | 25/25 (100%) | 23/23 (100%) | – |
| deepl | en->th | signals | 0.85 | 50/50 (100%) | 37/37 (100%) | 25/25 (100%) | 23/23 (100%) | – |
| deepl | en->th | signals | 0.90 | 50/50 (100%) | 37/37 (100%) | 25/25 (100%) | 23/23 (100%) | – |
| deepl | en->th | signals | 0.95 | 50/50 (100%) | 37/37 (100%) | 25/25 (100%) | 23/23 (100%) | – |
| deepl | th->en | signals | 0.50 | 26/50 (52%) | 25/33 (76%) | 11/19 (58%) | 24/24 (100%) | 33% |
| deepl | th->en | signals | 0.70 | 50/50 (100%) | 33/33 (100%) | 19/19 (100%) | 24/24 (100%) | – |
| deepl | th->en | signals | 0.80 | 50/50 (100%) | 33/33 (100%) | 19/19 (100%) | 24/24 (100%) | – |
| deepl | th->en | signals | 0.85 | 50/50 (100%) | 33/33 (100%) | 19/19 (100%) | 24/24 (100%) | – |
| deepl | th->en | signals | 0.90 | 50/50 (100%) | 33/33 (100%) | 19/19 (100%) | 24/24 (100%) | – |
| deepl | th->en | signals | 0.95 | 50/50 (100%) | 33/33 (100%) | 19/19 (100%) | 24/24 (100%) | – |
| deepl | all | signals | 0.50 | 53/100 (53%) | 50/70 (71%) | 24/44 (55%) | 47/47 (100%) | 43% |
| deepl | all | signals | 0.70 | 100/100 (100%) | 70/70 (100%) | 44/44 (100%) | 47/47 (100%) | – |
| deepl | all | signals | 0.80 | 100/100 (100%) | 70/70 (100%) | 44/44 (100%) | 47/47 (100%) | – |
| deepl | all | signals | 0.85 | 100/100 (100%) | 70/70 (100%) | 44/44 (100%) | 47/47 (100%) | – |
| deepl | all | signals | 0.90 | 100/100 (100%) | 70/70 (100%) | 44/44 (100%) | 47/47 (100%) | – |
| deepl | all | signals | 0.95 | 100/100 (100%) | 70/70 (100%) | 44/44 (100%) | 47/47 (100%) | – |
| plain | en->th | signals | 0.50 | 16/50 (32%) | 12/18 (67%) | 1/7 (14%) | 11/11 (100%) | 18% |
| plain | en->th | signals | 0.70 | 50/50 (100%) | 18/18 (100%) | 7/7 (100%) | 11/11 (100%) | – |
| plain | en->th | signals | 0.80 | 50/50 (100%) | 18/18 (100%) | 7/7 (100%) | 11/11 (100%) | – |
| plain | en->th | signals | 0.85 | 50/50 (100%) | 18/18 (100%) | 7/7 (100%) | 11/11 (100%) | – |
| plain | en->th | signals | 0.90 | 50/50 (100%) | 18/18 (100%) | 7/7 (100%) | 11/11 (100%) | – |
| plain | en->th | signals | 0.95 | 50/50 (100%) | 18/18 (100%) | 7/7 (100%) | 11/11 (100%) | – |
| plain | th->en | signals | 0.50 | 24/50 (48%) | 22/28 (79%) | 3/9 (33%) | 21/21 (100%) | 23% |
| plain | th->en | signals | 0.70 | 50/50 (100%) | 28/28 (100%) | 9/9 (100%) | 21/21 (100%) | – |
| plain | th->en | signals | 0.80 | 50/50 (100%) | 28/28 (100%) | 9/9 (100%) | 21/21 (100%) | – |
| plain | th->en | signals | 0.85 | 50/50 (100%) | 28/28 (100%) | 9/9 (100%) | 21/21 (100%) | – |
| plain | th->en | signals | 0.90 | 50/50 (100%) | 28/28 (100%) | 9/9 (100%) | 21/21 (100%) | – |
| plain | th->en | signals | 0.95 | 50/50 (100%) | 28/28 (100%) | 9/9 (100%) | 21/21 (100%) | – |
| plain | all | signals | 0.50 | 40/100 (40%) | 34/46 (74%) | 4/16 (25%) | 32/32 (100%) | 20% |
| plain | all | signals | 0.70 | 100/100 (100%) | 46/46 (100%) | 16/16 (100%) | 32/32 (100%) | – |
| plain | all | signals | 0.80 | 100/100 (100%) | 46/46 (100%) | 16/16 (100%) | 32/32 (100%) | – |
| plain | all | signals | 0.85 | 100/100 (100%) | 46/46 (100%) | 16/16 (100%) | 32/32 (100%) | – |
| plain | all | signals | 0.90 | 100/100 (100%) | 46/46 (100%) | 16/16 (100%) | 32/32 (100%) | – |
| plain | all | signals | 0.95 | 100/100 (100%) | 46/46 (100%) | 16/16 (100%) | 32/32 (100%) | – |
| full | en->th | signals | 0.50 | 9/50 (18%) | 4/8 (50%) | 1/5 (20%) | 3/3 (100%) | 10% |
| full | en->th | signals | 0.70 | 50/50 (100%) | 8/8 (100%) | 5/5 (100%) | 3/3 (100%) | – |
| full | en->th | signals | 0.80 | 50/50 (100%) | 8/8 (100%) | 5/5 (100%) | 3/3 (100%) | – |
| full | en->th | signals | 0.85 | 50/50 (100%) | 8/8 (100%) | 5/5 (100%) | 3/3 (100%) | – |
| full | en->th | signals | 0.90 | 50/50 (100%) | 8/8 (100%) | 5/5 (100%) | 3/3 (100%) | – |
| full | en->th | signals | 0.95 | 50/50 (100%) | 8/8 (100%) | 5/5 (100%) | 3/3 (100%) | – |
| full | th->en | signals | 0.50 | 5/50 (10%) | 4/10 (40%) | 2/8 (25%) | 2/2 (100%) | 13% |
| full | th->en | signals | 0.70 | 49/50 (98%) | 10/10 (100%) | 8/8 (100%) | 2/2 (100%) | 0% |
| full | th->en | signals | 0.80 | 49/50 (98%) | 10/10 (100%) | 8/8 (100%) | 2/2 (100%) | 0% |
| full | th->en | signals | 0.85 | 49/50 (98%) | 10/10 (100%) | 8/8 (100%) | 2/2 (100%) | 0% |
| full | th->en | signals | 0.90 | 49/50 (98%) | 10/10 (100%) | 8/8 (100%) | 2/2 (100%) | 0% |
| full | th->en | signals | 0.95 | 50/50 (100%) | 10/10 (100%) | 8/8 (100%) | 2/2 (100%) | – |
| full | all | signals | 0.50 | 14/100 (14%) | 8/18 (44%) | 3/13 (23%) | 5/5 (100%) | 12% |
| full | all | signals | 0.70 | 99/100 (99%) | 18/18 (100%) | 13/13 (100%) | 5/5 (100%) | 0% |
| full | all | signals | 0.80 | 99/100 (99%) | 18/18 (100%) | 13/13 (100%) | 5/5 (100%) | 0% |
| full | all | signals | 0.85 | 99/100 (99%) | 18/18 (100%) | 13/13 (100%) | 5/5 (100%) | 0% |
| full | all | signals | 0.90 | 99/100 (99%) | 18/18 (100%) | 13/13 (100%) | 5/5 (100%) | 0% |
| full | all | signals | 0.95 | 100/100 (100%) | 18/18 (100%) | 13/13 (100%) | 5/5 (100%) | – |

Unit: eval item (flagged if any of its segments needs review). Bad = sentence chrF below 60 against the reference (chrF-bad) or a labelled expected term missing or replaced by a forbidden variant (term-bad). A missed glossary term always flags, so term-bad recall is high by construction; chrF-bad is the independent test. Bad among unflagged = share of the items a reviewer would skip that are bad.

Translation memory: data/public/v0.3/translation_memory.csv, 118 rows, embedder `hashing-trigram`, limit 3, min score 0.5. Leakage guard: Translation memory entries whose normalized source text occurs in the item's source, or whose normalized target text occurs in the item's reference, are never retrieved.
