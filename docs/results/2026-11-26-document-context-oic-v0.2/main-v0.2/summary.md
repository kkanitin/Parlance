# Parlance eval — 2026-11-26T15:22:49+00:00

- Dataset: `data/public/v0.2/test_set.jsonl` (622 items, origin: public, sha256 `0eb34ffc7264`, version `oic-insurance-acts@0.2`)
- LLM: `anthropic/claude-sonnet-5-5` (requested temperature 0.0)
- Prompt template: `translate.v1@8efe4b52`
- Concurrency: 8 model calls at a time; 0 rate-limit retries
- Git: `70a95f9`

| Pair | Mode | N | chrF | Term acc. | TM hit rate | Forbidden | Errors | Numbering failures | Extra text | Avg latency (ms) | Cached input | Cost (USD) | Cost / 1k items (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| en->th | full | 311 | 77.1 | 100% | 59% | 0 | 0 | 1 (0%) | 1 (0%) | 2029 | 0% | 1.2471 | 4.01 |
| en->th | llm[domain+glossary+register+context+memory+defined_terms] | 311 | 78.2 | 100% | 59% | 0 | 0 | 0 (0%) | 0 (0%) | 2198 | 0% | 1.4776 | 4.75 |
| en->th | llm[domain+glossary+register+context+memory+stable_prefix] | 311 | 78.6 | 100% | 59% | 0 | 0 | 0 (0%) | 0 (0%) | 2030 | 0% | 1.2579 | 4.04 |
| en->th | llm[domain+glossary+register+context+memory+summary+defined_terms+window] | 311 | 78.0 | 100% | 59% | 0 | 0 | 0 (0%) | 0 (0%) | 2427 | 0% | 1.9166 | 6.16 |
| en->th | llm[domain+glossary+register+context+memory+summary] | 311 | 79.2 | 100% | 59% | 0 | 0 | 0 (0%) | 0 (0%) | 1986 | 0% | 1.3997 | 4.50 |
| en->th | llm[domain+glossary+register+context+memory+window] | 311 | 79.2 | 100% | 59% | 0 | 0 | 0 (0%) | 0 (0%) | 2071 | 0% | 1.5844 | 5.09 |
| th->en | full | 311 | 68.2 | 100% | 25% | 0 | 0 | 0 (0%) | 0 (0%) | 1438 | 0% | 0.7776 | 2.50 |
| th->en | llm[domain+glossary+register+context+memory+defined_terms] | 311 | 68.7 | 100% | 25% | 0 | 0 | 0 (0%) | 0 (0%) | 1487 | 0% | 0.9111 | 2.93 |
| th->en | llm[domain+glossary+register+context+memory+stable_prefix] | 311 | 68.1 | 100% | 25% | 0 | 0 | 0 (0%) | 0 (0%) | 1452 | 0% | 0.7829 | 2.52 |
| th->en | llm[domain+glossary+register+context+memory+summary+defined_terms+window] | 311 | 69.3 | 100% | 25% | 0 | 0 | 0 (0%) | 0 (0%) | 1828 | 0% | 1.4812 | 4.76 |
| th->en | llm[domain+glossary+register+context+memory+summary] | 311 | 68.8 | 100% | 25% | 0 | 0 | 0 (0%) | 0 (0%) | 1518 | 0% | 0.9659 | 3.11 |
| th->en | llm[domain+glossary+register+context+memory+window] | 311 | 68.3 | 100% | 25% | 0 | 0 | 0 (0%) | 0 (0%) | 1446 | 0% | 1.1622 | 3.74 |

Term acc. = labelled expected terms rendered with the approved translation (micro-average). TM hit rate = items whose prompt had at least one translation memory example. Forbidden = outputs using a banned variant. Numbering failures = LLM outputs that lost the `[n]` segment numbering (the text is kept but not aligned to segments; weak models do this more). Extra text = outputs much longer than the source needs or with markdown the source does not have (often an added explanation, a repeated sentence or invented content; review them). Cached input = share of input tokens read from the provider's prompt cache (billed at about a tenth). Cost / 1k items = mean cost of a successful item x 1,000; "not priced" = LiteLLM has no price for the model (usual for local models; set PARLANCE_LLM_USD_PER_1K_INPUT_TOKENS/_OUTPUT_TOKENS), and "(configured)" marks a cost from those rates. Quality columns exclude errored items.

## Scores with 95% intervals

| Pair | Mode | chrF | Term acc. | N (chrF / terms) |
|---|---|---|---|---|
| en->th | full | 77.1 [74.4, 79.1] | 100% [98%, 100%] | 311 / 187 |
| en->th | llm[domain+glossary+register+context+memory+defined_terms] | 78.2 [77.0, 79.3] | 100% [100%, 100%] | 311 / 187 |
| en->th | llm[domain+glossary+register+context+memory+stable_prefix] | 78.6 [77.3, 79.7] | 100% [100%, 100%] | 311 / 187 |
| en->th | llm[domain+glossary+register+context+memory+summary+defined_terms+window] | 78.0 [77.0, 79.0] | 100% [100%, 100%] | 311 / 187 |
| en->th | llm[domain+glossary+register+context+memory+summary] | 79.2 [78.2, 80.2] | 100% [100%, 100%] | 311 / 187 |
| en->th | llm[domain+glossary+register+context+memory+window] | 79.2 [78.1, 80.2] | 100% [100%, 100%] | 311 / 187 |
| th->en | full | 68.2 [67.1, 69.1] | 100% [99%, 100%] | 311 / 187 |
| th->en | llm[domain+glossary+register+context+memory+defined_terms] | 68.7 [67.8, 69.5] | 100% [100%, 100%] | 311 / 187 |
| th->en | llm[domain+glossary+register+context+memory+stable_prefix] | 68.1 [67.1, 69.0] | 100% [100%, 100%] | 311 / 187 |
| th->en | llm[domain+glossary+register+context+memory+summary+defined_terms+window] | 69.3 [68.4, 70.2] | 100% [99%, 100%] | 311 / 187 |
| th->en | llm[domain+glossary+register+context+memory+summary] | 68.8 [67.9, 69.7] | 100% [99%, 100%] | 311 / 187 |
| th->en | llm[domain+glossary+register+context+memory+window] | 68.3 [67.3, 69.2] | 100% [99%, 100%] | 311 / 187 |

Each cell reads `score [95% interval]`: a bootstrap over that mode's own successful items, so it shows how precisely one score is measured on this set. To compare modes use the paired differences below, which are tighter.

## Feature contribution (`full` minus `full-minus-<feature>`)

> Add `full-minus-context`, `full-minus-domain`, `full-minus-glossary`, `full-minus-memory`, `full-minus-register` to `--modes` (or run `--ablation`) to measure every feature's contribution.

## Comparisons (variant minus `vs`)

| Pair | Variant | vs | Δ chrF | Δ Term acc. (pp) | Δ Forbidden | Δ Cost / segment (USD) | Δ Avg latency / segment (ms) | Errors (variant / vs) | p chrF | p Term | Paired N |
|---|---|---|---|---|---|---|---|---|---|---|---|
| en->th | llm[domain+glossary+register+context+memory+stable_prefix] | full | +1.5 [-0.1, +4.2] | +0 [+0, +2] | +0 | +0.00002 | +0 | 0 / 0 | 0.260 | 1.000 | 311 |
| en->th | llm[domain+glossary+register+context+memory+summary] | llm[domain+glossary+register+context+memory+stable_prefix] | +0.6 [+0.2, +1.1] * | +0 [+0, +0] | +0 | +0.00027 | -26 | 0 / 0 | 0.023 | 1.000 | 311 |
| en->th | llm[domain+glossary+register+context+memory+defined_terms] | llm[domain+glossary+register+context+memory+stable_prefix] | -0.4 [-0.8, +0.1] | +0 [+0, +0] | +0 | +0.00042 | +100 | 0 / 0 | 0.260 | 1.000 | 311 |
| en->th | llm[domain+glossary+register+context+memory+window] | llm[domain+glossary+register+context+memory+stable_prefix] | +0.6 [+0.1, +1.1] * | +0 [+0, +0] | +0 | +0.00062 | +24 | 0 / 0 | 0.048 | 1.000 | 311 |
| en->th | llm[domain+glossary+register+context+memory+summary+defined_terms+window] | llm[domain+glossary+register+context+memory+stable_prefix] | -0.6 [-1.2, +0.1] | +0 [+0, +0] | +0 | +0.00126 | +236 | 0 / 0 | 0.260 | 1.000 | 311 |
| th->en | llm[domain+glossary+register+context+memory+stable_prefix] | full | -0.1 [-0.5, +0.2] | +0 [+0, +1] | +0 | +0.00001 | +7 | 0 / 0 | 0.570 | 1.000 | 311 |
| th->en | llm[domain+glossary+register+context+memory+summary] | llm[domain+glossary+register+context+memory+stable_prefix] | +0.8 [+0.3, +1.2] * | -0 [-1, +0] | +0 | +0.00028 | +31 | 0 / 0 | 0.004 | 1.000 | 311 |
| th->en | llm[domain+glossary+register+context+memory+defined_terms] | llm[domain+glossary+register+context+memory+stable_prefix] | +0.6 [+0.1, +1.1] * | +0 [+0, +0] | +0 | +0.00020 | +17 | 0 / 0 | 0.045 | 1.000 | 311 |
| th->en | llm[domain+glossary+register+context+memory+window] | llm[domain+glossary+register+context+memory+stable_prefix] | +0.2 [-0.2, +0.7] | -0 [-1, +0] | +0 | +0.00058 | -3 | 0 / 0 | 0.570 | 1.000 | 311 |
| th->en | llm[domain+glossary+register+context+memory+summary+defined_terms+window] | llm[domain+glossary+register+context+memory+stable_prefix] | +1.2 [+0.7, +1.8] * | -0 [-1, +0] | +0 | +0.00107 | +179 | 0 / 0 | <0.001 | 1.000 | 311 |

Pairs from `--compare A:B`, plus each `refine` variant against the same features without `refine`. Δ Cost and Δ Avg latency are per segment, over each variant's own successful items as in the main table (latency is model time: draft, critic and refine calls, not the quality estimate; cost covers every call, the quality estimate included); a positive value is what the variant adds. Errored items are excluded.

## Term consistency (same term, same rendering across the document)

| Variant | Pair | Document | Terms in 2+ items | Rendered one way | Share | Distinct renderings (mean) |
|---|---|---|---|---|---|---|
| `full` | en->th | life-act | 28 | 24 | 86% | 1.14 |
| `llm[domain+glossary+register+context+memory+defined_terms]` | en->th | life-act | 28 | 26 | 93% | 1.07 |
| `llm[domain+glossary+register+context+memory+stable_prefix]` | en->th | life-act | 28 | 26 | 93% | 1.07 |
| `llm[domain+glossary+register+context+memory+summary+defined_terms+window]` | en->th | life-act | 28 | 26 | 93% | 1.07 |
| `llm[domain+glossary+register+context+memory+summary]` | en->th | life-act | 28 | 26 | 93% | 1.07 |
| `llm[domain+glossary+register+context+memory+window]` | en->th | life-act | 28 | 26 | 93% | 1.07 |
| `full` | th->en | life-act | 28 | 26 | 93% | 1.07 |
| `llm[domain+glossary+register+context+memory+defined_terms]` | th->en | life-act | 28 | 27 | 96% | 1.04 |
| `llm[domain+glossary+register+context+memory+stable_prefix]` | th->en | life-act | 28 | 27 | 96% | 1.04 |
| `llm[domain+glossary+register+context+memory+summary+defined_terms+window]` | th->en | life-act | 28 | 25 | 89% | 1.11 |
| `llm[domain+glossary+register+context+memory+summary]` | th->en | life-act | 28 | 25 | 89% | 1.11 |
| `llm[domain+glossary+register+context+memory+window]` | th->en | life-act | 28 | 26 | 93% | 1.07 |

Terms = glossary and defined terms found in the source of at least two items of the document. A term is rendered one way when every occurrence uses the same rendering among its approved or pinned target, its forbidden variants and the renderings this run proposed; an output with none of them counts against it. Each public test set is one document per direction, so this covers one document.

Δ chrF and Δ Term acc. cells read `difference [95% interval]`, computed on the items both modes translated (Paired N; term accuracy uses only the items with labelled terms). `*` marks a difference with p < 0.05 after Holm correction within each table, language pair and metric. p chrF and p Term are those corrected p-values (paired approximate randomization); raw p-values are in `comparisons.json`.

## Needs-review flagging

| Mode | Pair | Signals used | Threshold | Flagged | Bad caught | chrF-bad caught | Term-bad caught | Bad among unflagged |
|---|---|---|---|---|---|---|---|---|
| full | en->th | signals | 0.50 | 11/311 (4%) | 2/37 (5%) | 2/37 (5%) | 1/1 (100%) | 12% |
| full | en->th | signals | 0.70 | 311/311 (100%) | 37/37 (100%) | 37/37 (100%) | 1/1 (100%) | – |
| full | en->th | signals | 0.80 | 311/311 (100%) | 37/37 (100%) | 37/37 (100%) | 1/1 (100%) | – |
| full | en->th | signals | 0.85 | 311/311 (100%) | 37/37 (100%) | 37/37 (100%) | 1/1 (100%) | – |
| full | en->th | signals | 0.90 | 311/311 (100%) | 37/37 (100%) | 37/37 (100%) | 1/1 (100%) | – |
| full | en->th | signals | 0.95 | 311/311 (100%) | 37/37 (100%) | 37/37 (100%) | 1/1 (100%) | – |
| full | th->en | signals | 0.50 | 16/311 (5%) | 3/77 (4%) | 2/76 (3%) | 1/1 (100%) | 25% |
| full | th->en | signals | 0.70 | 307/311 (99%) | 76/77 (99%) | 75/76 (99%) | 1/1 (100%) | 25% |
| full | th->en | signals | 0.80 | 309/311 (99%) | 76/77 (99%) | 75/76 (99%) | 1/1 (100%) | 50% |
| full | th->en | signals | 0.85 | 310/311 (100%) | 77/77 (100%) | 76/76 (100%) | 1/1 (100%) | 0% |
| full | th->en | signals | 0.90 | 310/311 (100%) | 77/77 (100%) | 76/76 (100%) | 1/1 (100%) | 0% |
| full | th->en | signals | 0.95 | 311/311 (100%) | 77/77 (100%) | 76/76 (100%) | 1/1 (100%) | – |
| full | all | signals | 0.50 | 27/622 (4%) | 5/114 (4%) | 4/113 (4%) | 2/2 (100%) | 18% |
| full | all | signals | 0.70 | 618/622 (99%) | 113/114 (99%) | 112/113 (99%) | 2/2 (100%) | 25% |
| full | all | signals | 0.80 | 620/622 (100%) | 113/114 (99%) | 112/113 (99%) | 2/2 (100%) | 50% |
| full | all | signals | 0.85 | 621/622 (100%) | 114/114 (100%) | 113/113 (100%) | 2/2 (100%) | 0% |
| full | all | signals | 0.90 | 621/622 (100%) | 114/114 (100%) | 113/113 (100%) | 2/2 (100%) | 0% |
| full | all | signals | 0.95 | 622/622 (100%) | 114/114 (100%) | 113/113 (100%) | 2/2 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->th | signals | 0.50 | 8/311 (3%) | 0/32 (0%) | 0/32 (0%) | 0/0 (–) | 11% |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->th | signals | 0.70 | 311/311 (100%) | 32/32 (100%) | 32/32 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->th | signals | 0.80 | 311/311 (100%) | 32/32 (100%) | 32/32 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->th | signals | 0.85 | 311/311 (100%) | 32/32 (100%) | 32/32 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->th | signals | 0.90 | 311/311 (100%) | 32/32 (100%) | 32/32 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->th | signals | 0.95 | 311/311 (100%) | 32/32 (100%) | 32/32 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | th->en | signals | 0.50 | 16/311 (5%) | 2/85 (2%) | 2/85 (2%) | 0/0 (–) | 28% |
| llm[domain+glossary+register+context+memory+stable_prefix] | th->en | signals | 0.70 | 307/311 (99%) | 84/85 (99%) | 84/85 (99%) | 0/0 (–) | 25% |
| llm[domain+glossary+register+context+memory+stable_prefix] | th->en | signals | 0.80 | 309/311 (99%) | 84/85 (99%) | 84/85 (99%) | 0/0 (–) | 50% |
| llm[domain+glossary+register+context+memory+stable_prefix] | th->en | signals | 0.85 | 310/311 (100%) | 85/85 (100%) | 85/85 (100%) | 0/0 (–) | 0% |
| llm[domain+glossary+register+context+memory+stable_prefix] | th->en | signals | 0.90 | 310/311 (100%) | 85/85 (100%) | 85/85 (100%) | 0/0 (–) | 0% |
| llm[domain+glossary+register+context+memory+stable_prefix] | th->en | signals | 0.95 | 311/311 (100%) | 85/85 (100%) | 85/85 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.50 | 24/622 (4%) | 2/117 (2%) | 2/117 (2%) | 0/0 (–) | 19% |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.70 | 618/622 (99%) | 116/117 (99%) | 116/117 (99%) | 0/0 (–) | 25% |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.80 | 620/622 (100%) | 116/117 (99%) | 116/117 (99%) | 0/0 (–) | 50% |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.85 | 621/622 (100%) | 117/117 (100%) | 117/117 (100%) | 0/0 (–) | 0% |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.90 | 621/622 (100%) | 117/117 (100%) | 117/117 (100%) | 0/0 (–) | 0% |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.95 | 622/622 (100%) | 117/117 (100%) | 117/117 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+summary] | en->th | signals | 0.50 | 8/311 (3%) | 0/22 (0%) | 0/22 (0%) | 0/0 (–) | 7% |
| llm[domain+glossary+register+context+memory+summary] | en->th | signals | 0.70 | 311/311 (100%) | 22/22 (100%) | 22/22 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+summary] | en->th | signals | 0.80 | 311/311 (100%) | 22/22 (100%) | 22/22 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+summary] | en->th | signals | 0.85 | 311/311 (100%) | 22/22 (100%) | 22/22 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+summary] | en->th | signals | 0.90 | 311/311 (100%) | 22/22 (100%) | 22/22 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+summary] | en->th | signals | 0.95 | 311/311 (100%) | 22/22 (100%) | 22/22 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+summary] | th->en | signals | 0.50 | 17/311 (5%) | 4/68 (6%) | 2/66 (3%) | 2/2 (100%) | 22% |
| llm[domain+glossary+register+context+memory+summary] | th->en | signals | 0.70 | 307/311 (99%) | 66/68 (97%) | 64/66 (97%) | 2/2 (100%) | 50% |
| llm[domain+glossary+register+context+memory+summary] | th->en | signals | 0.80 | 309/311 (99%) | 67/68 (99%) | 65/66 (98%) | 2/2 (100%) | 50% |
| llm[domain+glossary+register+context+memory+summary] | th->en | signals | 0.85 | 310/311 (100%) | 68/68 (100%) | 66/66 (100%) | 2/2 (100%) | 0% |
| llm[domain+glossary+register+context+memory+summary] | th->en | signals | 0.90 | 310/311 (100%) | 68/68 (100%) | 66/66 (100%) | 2/2 (100%) | 0% |
| llm[domain+glossary+register+context+memory+summary] | th->en | signals | 0.95 | 311/311 (100%) | 68/68 (100%) | 66/66 (100%) | 2/2 (100%) | – |
| llm[domain+glossary+register+context+memory+summary] | all | signals | 0.50 | 25/622 (4%) | 4/90 (4%) | 2/88 (2%) | 2/2 (100%) | 14% |
| llm[domain+glossary+register+context+memory+summary] | all | signals | 0.70 | 618/622 (99%) | 88/90 (98%) | 86/88 (98%) | 2/2 (100%) | 50% |
| llm[domain+glossary+register+context+memory+summary] | all | signals | 0.80 | 620/622 (100%) | 89/90 (99%) | 87/88 (99%) | 2/2 (100%) | 50% |
| llm[domain+glossary+register+context+memory+summary] | all | signals | 0.85 | 621/622 (100%) | 90/90 (100%) | 88/88 (100%) | 2/2 (100%) | 0% |
| llm[domain+glossary+register+context+memory+summary] | all | signals | 0.90 | 621/622 (100%) | 90/90 (100%) | 88/88 (100%) | 2/2 (100%) | 0% |
| llm[domain+glossary+register+context+memory+summary] | all | signals | 0.95 | 622/622 (100%) | 90/90 (100%) | 88/88 (100%) | 2/2 (100%) | – |
| llm[domain+glossary+register+context+memory+defined_terms] | en->th | signals | 0.50 | 11/311 (4%) | 0/29 (0%) | 0/29 (0%) | 0/0 (–) | 10% |
| llm[domain+glossary+register+context+memory+defined_terms] | en->th | signals | 0.70 | 311/311 (100%) | 29/29 (100%) | 29/29 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+defined_terms] | en->th | signals | 0.80 | 311/311 (100%) | 29/29 (100%) | 29/29 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+defined_terms] | en->th | signals | 0.85 | 311/311 (100%) | 29/29 (100%) | 29/29 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+defined_terms] | en->th | signals | 0.90 | 311/311 (100%) | 29/29 (100%) | 29/29 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+defined_terms] | en->th | signals | 0.95 | 311/311 (100%) | 29/29 (100%) | 29/29 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+defined_terms] | th->en | signals | 0.50 | 15/311 (5%) | 2/72 (3%) | 2/72 (3%) | 0/0 (–) | 24% |
| llm[domain+glossary+register+context+memory+defined_terms] | th->en | signals | 0.70 | 307/311 (99%) | 71/72 (99%) | 71/72 (99%) | 0/0 (–) | 25% |
| llm[domain+glossary+register+context+memory+defined_terms] | th->en | signals | 0.80 | 309/311 (99%) | 72/72 (100%) | 72/72 (100%) | 0/0 (–) | 0% |
| llm[domain+glossary+register+context+memory+defined_terms] | th->en | signals | 0.85 | 310/311 (100%) | 72/72 (100%) | 72/72 (100%) | 0/0 (–) | 0% |
| llm[domain+glossary+register+context+memory+defined_terms] | th->en | signals | 0.90 | 310/311 (100%) | 72/72 (100%) | 72/72 (100%) | 0/0 (–) | 0% |
| llm[domain+glossary+register+context+memory+defined_terms] | th->en | signals | 0.95 | 311/311 (100%) | 72/72 (100%) | 72/72 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+defined_terms] | all | signals | 0.50 | 26/622 (4%) | 2/101 (2%) | 2/101 (2%) | 0/0 (–) | 17% |
| llm[domain+glossary+register+context+memory+defined_terms] | all | signals | 0.70 | 618/622 (99%) | 100/101 (99%) | 100/101 (99%) | 0/0 (–) | 25% |
| llm[domain+glossary+register+context+memory+defined_terms] | all | signals | 0.80 | 620/622 (100%) | 101/101 (100%) | 101/101 (100%) | 0/0 (–) | 0% |
| llm[domain+glossary+register+context+memory+defined_terms] | all | signals | 0.85 | 621/622 (100%) | 101/101 (100%) | 101/101 (100%) | 0/0 (–) | 0% |
| llm[domain+glossary+register+context+memory+defined_terms] | all | signals | 0.90 | 621/622 (100%) | 101/101 (100%) | 101/101 (100%) | 0/0 (–) | 0% |
| llm[domain+glossary+register+context+memory+defined_terms] | all | signals | 0.95 | 622/622 (100%) | 101/101 (100%) | 101/101 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+window] | en->th | signals | 0.50 | 10/311 (3%) | 0/18 (0%) | 0/18 (0%) | 0/0 (–) | 6% |
| llm[domain+glossary+register+context+memory+window] | en->th | signals | 0.70 | 311/311 (100%) | 18/18 (100%) | 18/18 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+window] | en->th | signals | 0.80 | 311/311 (100%) | 18/18 (100%) | 18/18 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+window] | en->th | signals | 0.85 | 311/311 (100%) | 18/18 (100%) | 18/18 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+window] | en->th | signals | 0.90 | 311/311 (100%) | 18/18 (100%) | 18/18 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+window] | en->th | signals | 0.95 | 311/311 (100%) | 18/18 (100%) | 18/18 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+window] | th->en | signals | 0.50 | 16/311 (5%) | 3/75 (4%) | 2/74 (3%) | 1/1 (100%) | 24% |
| llm[domain+glossary+register+context+memory+window] | th->en | signals | 0.70 | 307/311 (99%) | 73/75 (97%) | 72/74 (97%) | 1/1 (100%) | 50% |
| llm[domain+glossary+register+context+memory+window] | th->en | signals | 0.80 | 309/311 (99%) | 74/75 (99%) | 73/74 (99%) | 1/1 (100%) | 50% |
| llm[domain+glossary+register+context+memory+window] | th->en | signals | 0.85 | 310/311 (100%) | 75/75 (100%) | 74/74 (100%) | 1/1 (100%) | 0% |
| llm[domain+glossary+register+context+memory+window] | th->en | signals | 0.90 | 310/311 (100%) | 75/75 (100%) | 74/74 (100%) | 1/1 (100%) | 0% |
| llm[domain+glossary+register+context+memory+window] | th->en | signals | 0.95 | 311/311 (100%) | 75/75 (100%) | 74/74 (100%) | 1/1 (100%) | – |
| llm[domain+glossary+register+context+memory+window] | all | signals | 0.50 | 26/622 (4%) | 3/93 (3%) | 2/92 (2%) | 1/1 (100%) | 15% |
| llm[domain+glossary+register+context+memory+window] | all | signals | 0.70 | 618/622 (99%) | 91/93 (98%) | 90/92 (98%) | 1/1 (100%) | 50% |
| llm[domain+glossary+register+context+memory+window] | all | signals | 0.80 | 620/622 (100%) | 92/93 (99%) | 91/92 (99%) | 1/1 (100%) | 50% |
| llm[domain+glossary+register+context+memory+window] | all | signals | 0.85 | 621/622 (100%) | 93/93 (100%) | 92/92 (100%) | 1/1 (100%) | 0% |
| llm[domain+glossary+register+context+memory+window] | all | signals | 0.90 | 621/622 (100%) | 93/93 (100%) | 92/92 (100%) | 1/1 (100%) | 0% |
| llm[domain+glossary+register+context+memory+window] | all | signals | 0.95 | 622/622 (100%) | 93/93 (100%) | 92/92 (100%) | 1/1 (100%) | – |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | en->th | signals | 0.50 | 11/311 (4%) | 0/15 (0%) | 0/15 (0%) | 0/0 (–) | 5% |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | en->th | signals | 0.70 | 311/311 (100%) | 15/15 (100%) | 15/15 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | en->th | signals | 0.80 | 311/311 (100%) | 15/15 (100%) | 15/15 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | en->th | signals | 0.85 | 311/311 (100%) | 15/15 (100%) | 15/15 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | en->th | signals | 0.90 | 311/311 (100%) | 15/15 (100%) | 15/15 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | en->th | signals | 0.95 | 311/311 (100%) | 15/15 (100%) | 15/15 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | th->en | signals | 0.50 | 17/311 (5%) | 4/61 (7%) | 2/59 (3%) | 2/2 (100%) | 19% |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | th->en | signals | 0.70 | 307/311 (99%) | 60/61 (98%) | 58/59 (98%) | 2/2 (100%) | 25% |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | th->en | signals | 0.80 | 309/311 (99%) | 60/61 (98%) | 58/59 (98%) | 2/2 (100%) | 50% |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | th->en | signals | 0.85 | 310/311 (100%) | 61/61 (100%) | 59/59 (100%) | 2/2 (100%) | 0% |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | th->en | signals | 0.90 | 310/311 (100%) | 61/61 (100%) | 59/59 (100%) | 2/2 (100%) | 0% |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | th->en | signals | 0.95 | 311/311 (100%) | 61/61 (100%) | 59/59 (100%) | 2/2 (100%) | – |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | all | signals | 0.50 | 28/622 (5%) | 4/76 (5%) | 2/74 (3%) | 2/2 (100%) | 12% |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | all | signals | 0.70 | 618/622 (99%) | 75/76 (99%) | 73/74 (99%) | 2/2 (100%) | 25% |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | all | signals | 0.80 | 620/622 (100%) | 75/76 (99%) | 73/74 (99%) | 2/2 (100%) | 50% |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | all | signals | 0.85 | 621/622 (100%) | 76/76 (100%) | 74/74 (100%) | 2/2 (100%) | 0% |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | all | signals | 0.90 | 621/622 (100%) | 76/76 (100%) | 74/74 (100%) | 2/2 (100%) | 0% |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | all | signals | 0.95 | 622/622 (100%) | 76/76 (100%) | 74/74 (100%) | 2/2 (100%) | – |

Unit: eval item (flagged if any of its segments needs review). Bad = sentence chrF below 60 against the reference (chrF-bad) or a labelled expected term missing or replaced by a forbidden variant (term-bad). A missed glossary term always flags, so term-bad recall is high by construction; chrF-bad is the independent test. Bad among unflagged = share of the items a reviewer would skip that are bad.

Translation memory: data/public/v0.2/translation_memory.csv, 118 rows, embedder `hashing-trigram`, limit 3, min score 0.5. Leakage guard: Translation memory entries whose normalized source text occurs in the item's source, or whose normalized target text occurs in the item's reference, are never retrieved.
