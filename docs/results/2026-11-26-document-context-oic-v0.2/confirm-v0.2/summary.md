# Parlance eval — 2026-11-26T16:10:26+00:00

- Dataset: `data/public/v0.2/test_set.jsonl` (622 items, origin: public, sha256 `0eb34ffc7264`, version `oic-insurance-acts@0.2`)
- LLM: `anthropic/claude-sonnet-5-5` (requested temperature 0.0)
- Prompt template: `translate.v1@8efe4b52`
- Concurrency: 8 model calls at a time; 0 rate-limit retries
- Git: `8f8abcb-dirty`

| Pair | Mode | N | chrF | Term acc. | TM hit rate | Forbidden | Errors | Numbering failures | Extra text | Avg latency (ms) | Cached input | Cost (USD) | Cost / 1k items (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| en->th | document | 311 | 79.3 | 100% | 59% | 0 | 0 | 0 (0%) | 0 (0%) | 1941 | 0% | 1.7297 | 5.56 |
| en->th | full | 311 | 78.6 | 100% | 59% | 0 | 0 | 0 (0%) | 1 (0%) | 2045 | 0% | 1.2499 | 4.02 |
| en->th | llm[domain+glossary+register+context+memory+stable_prefix] | 311 | 78.6 | 100% | 59% | 0 | 0 | 0 (0%) | 0 (0%) | 2023 | 0% | 1.2520 | 4.03 |
| th->en | document | 311 | 69.4 | 100% | 25% | 0 | 0 | 0 (0%) | 0 (0%) | 1427 | 0% | 1.3335 | 4.29 |
| th->en | full | 311 | 68.2 | 100% | 25% | 0 | 0 | 0 (0%) | 0 (0%) | 1489 | 0% | 0.7778 | 2.50 |
| th->en | llm[domain+glossary+register+context+memory+stable_prefix] | 311 | 68.0 | 100% | 25% | 0 | 0 | 0 (0%) | 0 (0%) | 1472 | 0% | 0.7830 | 2.52 |

Term acc. = labelled expected terms rendered with the approved translation (micro-average). TM hit rate = items whose prompt had at least one translation memory example. Forbidden = outputs using a banned variant. Numbering failures = LLM outputs that lost the `[n]` segment numbering (the text is kept but not aligned to segments; weak models do this more). Extra text = outputs much longer than the source needs or with markdown the source does not have (often an added explanation, a repeated sentence or invented content; review them). Cached input = share of input tokens read from the provider's prompt cache (billed at about a tenth). Cost / 1k items = mean cost of a successful item x 1,000; "not priced" = LiteLLM has no price for the model (usual for local models; set PARLANCE_LLM_USD_PER_1K_INPUT_TOKENS/_OUTPUT_TOKENS), and "(configured)" marks a cost from those rates. Quality columns exclude errored items.

## Scores with 95% intervals

| Pair | Mode | chrF | Term acc. | N (chrF / terms) |
|---|---|---|---|---|
| en->th | document | 79.3 [78.2, 80.3] | 100% [100%, 100%] | 311 / 187 |
| en->th | full | 78.6 [77.4, 79.6] | 100% [100%, 100%] | 311 / 187 |
| en->th | llm[domain+glossary+register+context+memory+stable_prefix] | 78.6 [77.4, 79.7] | 100% [100%, 100%] | 311 / 187 |
| th->en | document | 69.4 [68.4, 70.2] | 100% [99%, 100%] | 311 / 187 |
| th->en | full | 68.2 [67.1, 69.0] | 100% [99%, 100%] | 311 / 187 |
| th->en | llm[domain+glossary+register+context+memory+stable_prefix] | 68.0 [67.0, 68.9] | 100% [100%, 100%] | 311 / 187 |

Each cell reads `score [95% interval]`: a bootstrap over that mode's own successful items, so it shows how precisely one score is measured on this set. To compare modes use the paired differences below, which are tighter.

## Feature contribution (`full` minus `full-minus-<feature>`)

> Add `full-minus-context`, `full-minus-domain`, `full-minus-glossary`, `full-minus-memory`, `full-minus-register` to `--modes` (or run `--ablation`) to measure every feature's contribution.

## Comparisons (variant minus `vs`)

| Pair | Variant | vs | Δ chrF | Δ Term acc. (pp) | Δ Forbidden | Δ Cost / segment (USD) | Δ Avg latency / segment (ms) | Errors (variant / vs) | p chrF | p Term | Paired N |
|---|---|---|---|---|---|---|---|---|---|---|---|
| en->th | document | llm[domain+glossary+register+context+memory+stable_prefix] | +0.7 [+0.0, +1.3] * | +0 [+0, +0] | +0 | +0.00091 | -48 | 0 / 0 | 0.038 | 1.000 | 311 |
| en->th | document | full | +0.7 [+0.1, +1.3] * | +0 [+0, +0] | +0 | +0.00092 | -62 | 0 / 0 | 0.036 | 1.000 | 311 |
| th->en | document | llm[domain+glossary+register+context+memory+stable_prefix] | +1.4 [+0.9, +1.9] * | -0 [-1, +0] | +0 | +0.00084 | -21 | 0 / 0 | <0.001 | 1.000 | 311 |
| th->en | document | full | +1.2 [+0.7, +1.7] * | +0 [+0, +0] | +0 | +0.00085 | -30 | 0 / 0 | <0.001 | 1.000 | 311 |

Pairs from `--compare A:B`, plus each `refine` variant against the same features without `refine`. Δ Cost and Δ Avg latency are per segment, over each variant's own successful items as in the main table (latency is model time: draft, critic and refine calls, not the quality estimate; cost covers every call, the quality estimate included); a positive value is what the variant adds. Errored items are excluded.

## Term consistency (same term, same rendering across the document)

| Variant | Pair | Document | Terms in 2+ items | Rendered one way | Share | Distinct renderings (mean) |
|---|---|---|---|---|---|---|
| `document` | en->th | life-act | 28 | 26 | 93% | 1.07 |
| `full` | en->th | life-act | 28 | 26 | 93% | 1.07 |
| `llm[domain+glossary+register+context+memory+stable_prefix]` | en->th | life-act | 28 | 26 | 93% | 1.07 |
| `document` | th->en | life-act | 28 | 26 | 93% | 1.07 |
| `full` | th->en | life-act | 28 | 26 | 93% | 1.07 |
| `llm[domain+glossary+register+context+memory+stable_prefix]` | th->en | life-act | 28 | 27 | 96% | 1.04 |

Terms = glossary and defined terms found in the source of at least two items of the document. A term is rendered one way when every occurrence uses the same rendering among its approved or pinned target, its forbidden variants and the renderings this run proposed; an output with none of them counts against it. Each public test set is one document per direction, so this covers one document.

Δ chrF and Δ Term acc. cells read `difference [95% interval]`, computed on the items both modes translated (Paired N; term accuracy uses only the items with labelled terms). `*` marks a difference with p < 0.05 after Holm correction within each table, language pair and metric. p chrF and p Term are those corrected p-values (paired approximate randomization); raw p-values are in `comparisons.json`.

## Needs-review flagging

| Mode | Pair | Signals used | Threshold | Flagged | Bad caught | chrF-bad caught | Term-bad caught | Bad among unflagged |
|---|---|---|---|---|---|---|---|---|
| full | en->th | signals | 0.50 | 12/311 (4%) | 1/37 (3%) | 1/37 (3%) | 0/0 (–) | 12% |
| full | en->th | signals | 0.70 | 311/311 (100%) | 37/37 (100%) | 37/37 (100%) | 0/0 (–) | – |
| full | en->th | signals | 0.80 | 311/311 (100%) | 37/37 (100%) | 37/37 (100%) | 0/0 (–) | – |
| full | en->th | signals | 0.85 | 311/311 (100%) | 37/37 (100%) | 37/37 (100%) | 0/0 (–) | – |
| full | en->th | signals | 0.90 | 311/311 (100%) | 37/37 (100%) | 37/37 (100%) | 0/0 (–) | – |
| full | en->th | signals | 0.95 | 311/311 (100%) | 37/37 (100%) | 37/37 (100%) | 0/0 (–) | – |
| full | th->en | signals | 0.50 | 17/311 (5%) | 4/81 (5%) | 3/80 (4%) | 1/1 (100%) | 26% |
| full | th->en | signals | 0.70 | 307/311 (99%) | 79/81 (98%) | 78/80 (98%) | 1/1 (100%) | 50% |
| full | th->en | signals | 0.80 | 309/311 (99%) | 80/81 (99%) | 79/80 (99%) | 1/1 (100%) | 50% |
| full | th->en | signals | 0.85 | 310/311 (100%) | 81/81 (100%) | 80/80 (100%) | 1/1 (100%) | 0% |
| full | th->en | signals | 0.90 | 310/311 (100%) | 81/81 (100%) | 80/80 (100%) | 1/1 (100%) | 0% |
| full | th->en | signals | 0.95 | 311/311 (100%) | 81/81 (100%) | 80/80 (100%) | 1/1 (100%) | – |
| full | all | signals | 0.50 | 29/622 (5%) | 5/118 (4%) | 4/117 (3%) | 1/1 (100%) | 19% |
| full | all | signals | 0.70 | 618/622 (99%) | 116/118 (98%) | 115/117 (98%) | 1/1 (100%) | 50% |
| full | all | signals | 0.80 | 620/622 (100%) | 117/118 (99%) | 116/117 (99%) | 1/1 (100%) | 50% |
| full | all | signals | 0.85 | 621/622 (100%) | 118/118 (100%) | 117/117 (100%) | 1/1 (100%) | 0% |
| full | all | signals | 0.90 | 621/622 (100%) | 118/118 (100%) | 117/117 (100%) | 1/1 (100%) | 0% |
| full | all | signals | 0.95 | 622/622 (100%) | 118/118 (100%) | 117/117 (100%) | 1/1 (100%) | – |
| document | en->th | signals | 0.50 | 8/311 (3%) | 0/16 (0%) | 0/16 (0%) | 0/0 (–) | 5% |
| document | en->th | signals | 0.70 | 311/311 (100%) | 16/16 (100%) | 16/16 (100%) | 0/0 (–) | – |
| document | en->th | signals | 0.80 | 311/311 (100%) | 16/16 (100%) | 16/16 (100%) | 0/0 (–) | – |
| document | en->th | signals | 0.85 | 311/311 (100%) | 16/16 (100%) | 16/16 (100%) | 0/0 (–) | – |
| document | en->th | signals | 0.90 | 311/311 (100%) | 16/16 (100%) | 16/16 (100%) | 0/0 (–) | – |
| document | en->th | signals | 0.95 | 311/311 (100%) | 16/16 (100%) | 16/16 (100%) | 0/0 (–) | – |
| document | th->en | signals | 0.50 | 16/311 (5%) | 2/59 (3%) | 1/58 (2%) | 1/1 (100%) | 19% |
| document | th->en | signals | 0.70 | 307/311 (99%) | 58/59 (98%) | 57/58 (98%) | 1/1 (100%) | 25% |
| document | th->en | signals | 0.80 | 309/311 (99%) | 58/59 (98%) | 57/58 (98%) | 1/1 (100%) | 50% |
| document | th->en | signals | 0.85 | 310/311 (100%) | 59/59 (100%) | 58/58 (100%) | 1/1 (100%) | 0% |
| document | th->en | signals | 0.90 | 310/311 (100%) | 59/59 (100%) | 58/58 (100%) | 1/1 (100%) | 0% |
| document | th->en | signals | 0.95 | 311/311 (100%) | 59/59 (100%) | 58/58 (100%) | 1/1 (100%) | – |
| document | all | signals | 0.50 | 24/622 (4%) | 2/75 (3%) | 1/74 (1%) | 1/1 (100%) | 12% |
| document | all | signals | 0.70 | 618/622 (99%) | 74/75 (99%) | 73/74 (99%) | 1/1 (100%) | 25% |
| document | all | signals | 0.80 | 620/622 (100%) | 74/75 (99%) | 73/74 (99%) | 1/1 (100%) | 50% |
| document | all | signals | 0.85 | 621/622 (100%) | 75/75 (100%) | 74/74 (100%) | 1/1 (100%) | 0% |
| document | all | signals | 0.90 | 621/622 (100%) | 75/75 (100%) | 74/74 (100%) | 1/1 (100%) | 0% |
| document | all | signals | 0.95 | 622/622 (100%) | 75/75 (100%) | 74/74 (100%) | 1/1 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->th | signals | 0.50 | 7/311 (2%) | 0/34 (0%) | 0/34 (0%) | 0/0 (–) | 11% |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->th | signals | 0.70 | 311/311 (100%) | 34/34 (100%) | 34/34 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->th | signals | 0.80 | 311/311 (100%) | 34/34 (100%) | 34/34 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->th | signals | 0.85 | 311/311 (100%) | 34/34 (100%) | 34/34 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->th | signals | 0.90 | 311/311 (100%) | 34/34 (100%) | 34/34 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->th | signals | 0.95 | 311/311 (100%) | 34/34 (100%) | 34/34 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | th->en | signals | 0.50 | 16/311 (5%) | 2/81 (2%) | 2/81 (2%) | 0/0 (–) | 27% |
| llm[domain+glossary+register+context+memory+stable_prefix] | th->en | signals | 0.70 | 307/311 (99%) | 80/81 (99%) | 80/81 (99%) | 0/0 (–) | 25% |
| llm[domain+glossary+register+context+memory+stable_prefix] | th->en | signals | 0.80 | 309/311 (99%) | 80/81 (99%) | 80/81 (99%) | 0/0 (–) | 50% |
| llm[domain+glossary+register+context+memory+stable_prefix] | th->en | signals | 0.85 | 310/311 (100%) | 81/81 (100%) | 81/81 (100%) | 0/0 (–) | 0% |
| llm[domain+glossary+register+context+memory+stable_prefix] | th->en | signals | 0.90 | 310/311 (100%) | 81/81 (100%) | 81/81 (100%) | 0/0 (–) | 0% |
| llm[domain+glossary+register+context+memory+stable_prefix] | th->en | signals | 0.95 | 311/311 (100%) | 81/81 (100%) | 81/81 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.50 | 23/622 (4%) | 2/115 (2%) | 2/115 (2%) | 0/0 (–) | 19% |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.70 | 618/622 (99%) | 114/115 (99%) | 114/115 (99%) | 0/0 (–) | 25% |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.80 | 620/622 (100%) | 114/115 (99%) | 114/115 (99%) | 0/0 (–) | 50% |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.85 | 621/622 (100%) | 115/115 (100%) | 115/115 (100%) | 0/0 (–) | 0% |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.90 | 621/622 (100%) | 115/115 (100%) | 115/115 (100%) | 0/0 (–) | 0% |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.95 | 622/622 (100%) | 115/115 (100%) | 115/115 (100%) | 0/0 (–) | – |

Unit: eval item (flagged if any of its segments needs review). Bad = sentence chrF below 60 against the reference (chrF-bad) or a labelled expected term missing or replaced by a forbidden variant (term-bad). A missed glossary term always flags, so term-bad recall is high by construction; chrF-bad is the independent test. Bad among unflagged = share of the items a reviewer would skip that are bad.

Translation memory: data/public/v0.2/translation_memory.csv, 118 rows, embedder `hashing-trigram`, limit 3, min score 0.5. Leakage guard: Translation memory entries whose normalized source text occurs in the item's source, or whose normalized target text occurs in the item's reference, are never retrieved.
