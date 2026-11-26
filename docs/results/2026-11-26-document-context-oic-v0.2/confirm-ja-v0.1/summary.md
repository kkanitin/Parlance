# Parlance eval — 2026-11-26T16:10:26+00:00

- Dataset: `data/public/ja-v0.1/test_set.jsonl` (668 items, origin: public, sha256 `dff64fcd29a0`, version `jlt-insurance-acts@0.1`)
- LLM: `anthropic/claude-sonnet-5-5` (requested temperature 0.0)
- Prompt template: `translate.v1@8efe4b52`
- Concurrency: 8 model calls at a time; 0 rate-limit retries
- Git: `8f8abcb-dirty`

> **Review: unreviewed.** Unreviewed: references are the Ministry of Justice's published (unofficial) English translations of Japanese insurance law, not checked by a native speaker or an LLM; expected terms were labelled automatically from a draft glossary (data/public/ja-v0.1/README.md). Treat the numbers as preliminary.

| Pair | Mode | N | chrF | Term acc. | TM hit rate | Forbidden | Errors | Numbering failures | Extra text | Avg latency (ms) | Cached input | Cost (USD) | Cost / 1k items (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| en->ja | document | 334 | 84.1 | 100% | 71% | 0 | 0 | 0 (0%) | 0 (0%) | 1409 | 0% | 1.2043 | 3.61 |
| en->ja | full | 334 | 78.7 | 100% | 71% | 0 | 0 | 0 (0%) | 0 (0%) | 1571 | 0% | 0.8854 | 2.65 |
| en->ja | llm[domain+glossary+register+context+memory+stable_prefix] | 334 | 78.1 | 100% | 71% | 0 | 0 | 0 (0%) | 0 (0%) | 1603 | 0% | 0.8677 | 2.60 |
| ja->en | document | 334 | 70.8 | 100% | 5% | 0 | 0 | 0 (0%) | 6 (2%) | 1356 | 0% | 0.9317 | 2.79 |
| ja->en | full | 334 | 69.4 | 100% | 5% | 0 | 0 | 0 (0%) | 5 (1%) | 1375 | 0% | 0.5366 | 1.61 |
| ja->en | llm[domain+glossary+register+context+memory+stable_prefix] | 334 | 69.5 | 100% | 5% | 0 | 0 | 0 (0%) | 7 (2%) | 1408 | 0% | 0.5430 | 1.63 |

Term acc. = labelled expected terms rendered with the approved translation (micro-average). TM hit rate = items whose prompt had at least one translation memory example. Forbidden = outputs using a banned variant. Numbering failures = LLM outputs that lost the `[n]` segment numbering (the text is kept but not aligned to segments; weak models do this more). Extra text = outputs much longer than the source needs or with markdown the source does not have (often an added explanation, a repeated sentence or invented content; review them). Cached input = share of input tokens read from the provider's prompt cache (billed at about a tenth). Cost / 1k items = mean cost of a successful item x 1,000; "not priced" = LiteLLM has no price for the model (usual for local models; set PARLANCE_LLM_USD_PER_1K_INPUT_TOKENS/_OUTPUT_TOKENS), and "(configured)" marks a cost from those rates. Quality columns exclude errored items.

## Scores with 95% intervals

| Pair | Mode | chrF | Term acc. | N (chrF / terms) |
|---|---|---|---|---|
| en->ja | document | 84.1 [82.5, 85.8] | 100% [99%, 100%] | 334 / 312 |
| en->ja | full | 78.7 [77.0, 80.4] | 100% [100%, 100%] | 334 / 312 |
| en->ja | llm[domain+glossary+register+context+memory+stable_prefix] | 78.1 [76.4, 79.8] | 100% [100%, 100%] | 334 / 312 |
| ja->en | document | 70.8 [69.9, 71.7] | 100% [99%, 100%] | 334 / 312 |
| ja->en | full | 69.4 [68.5, 70.3] | 100% [99%, 100%] | 334 / 312 |
| ja->en | llm[domain+glossary+register+context+memory+stable_prefix] | 69.5 [68.7, 70.3] | 100% [100%, 100%] | 334 / 312 |

Each cell reads `score [95% interval]`: a bootstrap over that mode's own successful items, so it shows how precisely one score is measured on this set. To compare modes use the paired differences below, which are tighter.

## Feature contribution (`full` minus `full-minus-<feature>`)

> Add `full-minus-context`, `full-minus-domain`, `full-minus-glossary`, `full-minus-memory`, `full-minus-register` to `--modes` (or run `--ablation`) to measure every feature's contribution.

## Comparisons (variant minus `vs`)

| Pair | Variant | vs | Δ chrF | Δ Term acc. (pp) | Δ Forbidden | Δ Cost / segment (USD) | Δ Avg latency / segment (ms) | Errors (variant / vs) | p chrF | p Term | Paired N |
|---|---|---|---|---|---|---|---|---|---|---|---|
| en->ja | document | llm[domain+glossary+register+context+memory+stable_prefix] | +6.1 [+4.6, +7.5] * | -0 [-1, +0] | +0 | +0.00098 | -188 | 0 / 0 | <0.001 | 0.516 | 334 |
| en->ja | document | full | +5.4 [+4.1, +6.6] * | -0 [-1, +0] | +0 | +0.00093 | -157 | 0 / 0 | <0.001 | 0.635 | 334 |
| ja->en | document | llm[domain+glossary+register+context+memory+stable_prefix] | +1.3 [+0.8, +1.9] * | -0 [-0, +0] | +0 | +0.00107 | -48 | 0 / 0 | <0.001 | 1.000 | 334 |
| ja->en | document | full | +1.4 [+0.9, +1.9] * | +0 [+0, +0] | +0 | +0.00109 | -18 | 0 / 0 | <0.001 | 1.000 | 334 |

Pairs from `--compare A:B`, plus each `refine` variant against the same features without `refine`. Δ Cost and Δ Avg latency are per segment, over each variant's own successful items as in the main table (latency is model time: draft, critic and refine calls, not the quality estimate; cost covers every call, the quality estimate included); a positive value is what the variant adds. Errored items are excluded.

## Term consistency (same term, same rendering across the document)

| Variant | Pair | Document | Terms in 2+ items | Rendered one way | Share | Distinct renderings (mean) |
|---|---|---|---|---|---|---|
| `document` | en->ja | insurance-act | 23 | 18 | 78% | 1.22 |
| `full` | en->ja | insurance-act | 23 | 18 | 78% | 1.22 |
| `llm[domain+glossary+register+context+memory+stable_prefix]` | en->ja | insurance-act | 23 | 19 | 83% | 1.17 |
| `document` | ja->en | insurance-act | 23 | 15 | 65% | 1.35 |
| `full` | ja->en | insurance-act | 23 | 16 | 70% | 1.30 |
| `llm[domain+glossary+register+context+memory+stable_prefix]` | ja->en | insurance-act | 23 | 16 | 70% | 1.30 |

Terms = glossary and defined terms found in the source of at least two items of the document. A term is rendered one way when every occurrence uses the same rendering among its approved or pinned target, its forbidden variants and the renderings this run proposed; an output with none of them counts against it. Each public test set is one document per direction, so this covers one document.

Δ chrF and Δ Term acc. cells read `difference [95% interval]`, computed on the items both modes translated (Paired N; term accuracy uses only the items with labelled terms). `*` marks a difference with p < 0.05 after Holm correction within each table, language pair and metric. p chrF and p Term are those corrected p-values (paired approximate randomization); raw p-values are in `comparisons.json`.

## Needs-review flagging

| Mode | Pair | Signals used | Threshold | Flagged | Bad caught | chrF-bad caught | Term-bad caught | Bad among unflagged |
|---|---|---|---|---|---|---|---|---|
| full | en->ja | signals | 0.50 | 42/334 (13%) | 20/59 (34%) | 20/59 (34%) | 1/1 (100%) | 13% |
| full | en->ja | signals | 0.70 | 331/334 (99%) | 58/59 (98%) | 58/59 (98%) | 1/1 (100%) | 33% |
| full | en->ja | signals | 0.80 | 334/334 (100%) | 59/59 (100%) | 59/59 (100%) | 1/1 (100%) | – |
| full | en->ja | signals | 0.85 | 334/334 (100%) | 59/59 (100%) | 59/59 (100%) | 1/1 (100%) | – |
| full | en->ja | signals | 0.90 | 334/334 (100%) | 59/59 (100%) | 59/59 (100%) | 1/1 (100%) | – |
| full | en->ja | signals | 0.95 | 334/334 (100%) | 59/59 (100%) | 59/59 (100%) | 1/1 (100%) | – |
| full | ja->en | signals | 0.50 | 50/334 (15%) | 11/62 (18%) | 9/60 (15%) | 2/2 (100%) | 18% |
| full | ja->en | signals | 0.70 | 334/334 (100%) | 62/62 (100%) | 60/60 (100%) | 2/2 (100%) | – |
| full | ja->en | signals | 0.80 | 334/334 (100%) | 62/62 (100%) | 60/60 (100%) | 2/2 (100%) | – |
| full | ja->en | signals | 0.85 | 334/334 (100%) | 62/62 (100%) | 60/60 (100%) | 2/2 (100%) | – |
| full | ja->en | signals | 0.90 | 334/334 (100%) | 62/62 (100%) | 60/60 (100%) | 2/2 (100%) | – |
| full | ja->en | signals | 0.95 | 334/334 (100%) | 62/62 (100%) | 60/60 (100%) | 2/2 (100%) | – |
| full | all | signals | 0.50 | 92/668 (14%) | 31/121 (26%) | 29/119 (24%) | 3/3 (100%) | 16% |
| full | all | signals | 0.70 | 665/668 (100%) | 120/121 (99%) | 118/119 (99%) | 3/3 (100%) | 33% |
| full | all | signals | 0.80 | 668/668 (100%) | 121/121 (100%) | 119/119 (100%) | 3/3 (100%) | – |
| full | all | signals | 0.85 | 668/668 (100%) | 121/121 (100%) | 119/119 (100%) | 3/3 (100%) | – |
| full | all | signals | 0.90 | 668/668 (100%) | 121/121 (100%) | 119/119 (100%) | 3/3 (100%) | – |
| full | all | signals | 0.95 | 668/668 (100%) | 121/121 (100%) | 119/119 (100%) | 3/3 (100%) | – |
| document | en->ja | signals | 0.50 | 23/334 (7%) | 3/24 (12%) | 3/24 (12%) | 3/3 (100%) | 7% |
| document | en->ja | signals | 0.70 | 331/334 (99%) | 24/24 (100%) | 24/24 (100%) | 3/3 (100%) | 0% |
| document | en->ja | signals | 0.80 | 334/334 (100%) | 24/24 (100%) | 24/24 (100%) | 3/3 (100%) | – |
| document | en->ja | signals | 0.85 | 334/334 (100%) | 24/24 (100%) | 24/24 (100%) | 3/3 (100%) | – |
| document | en->ja | signals | 0.90 | 334/334 (100%) | 24/24 (100%) | 24/24 (100%) | 3/3 (100%) | – |
| document | en->ja | signals | 0.95 | 334/334 (100%) | 24/24 (100%) | 24/24 (100%) | 3/3 (100%) | – |
| document | ja->en | signals | 0.50 | 50/334 (15%) | 5/52 (10%) | 3/50 (6%) | 2/2 (100%) | 17% |
| document | ja->en | signals | 0.70 | 334/334 (100%) | 52/52 (100%) | 50/50 (100%) | 2/2 (100%) | – |
| document | ja->en | signals | 0.80 | 334/334 (100%) | 52/52 (100%) | 50/50 (100%) | 2/2 (100%) | – |
| document | ja->en | signals | 0.85 | 334/334 (100%) | 52/52 (100%) | 50/50 (100%) | 2/2 (100%) | – |
| document | ja->en | signals | 0.90 | 334/334 (100%) | 52/52 (100%) | 50/50 (100%) | 2/2 (100%) | – |
| document | ja->en | signals | 0.95 | 334/334 (100%) | 52/52 (100%) | 50/50 (100%) | 2/2 (100%) | – |
| document | all | signals | 0.50 | 73/668 (11%) | 8/76 (11%) | 6/74 (8%) | 5/5 (100%) | 11% |
| document | all | signals | 0.70 | 665/668 (100%) | 76/76 (100%) | 74/74 (100%) | 5/5 (100%) | 0% |
| document | all | signals | 0.80 | 668/668 (100%) | 76/76 (100%) | 74/74 (100%) | 5/5 (100%) | – |
| document | all | signals | 0.85 | 668/668 (100%) | 76/76 (100%) | 74/74 (100%) | 5/5 (100%) | – |
| document | all | signals | 0.90 | 668/668 (100%) | 76/76 (100%) | 74/74 (100%) | 5/5 (100%) | – |
| document | all | signals | 0.95 | 668/668 (100%) | 76/76 (100%) | 74/74 (100%) | 5/5 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->ja | signals | 0.50 | 35/334 (10%) | 14/56 (25%) | 14/56 (25%) | 0/0 (–) | 14% |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->ja | signals | 0.70 | 331/334 (99%) | 55/56 (98%) | 55/56 (98%) | 0/0 (–) | 33% |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->ja | signals | 0.80 | 334/334 (100%) | 56/56 (100%) | 56/56 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->ja | signals | 0.85 | 334/334 (100%) | 56/56 (100%) | 56/56 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->ja | signals | 0.90 | 334/334 (100%) | 56/56 (100%) | 56/56 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->ja | signals | 0.95 | 334/334 (100%) | 56/56 (100%) | 56/56 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | ja->en | signals | 0.50 | 40/334 (12%) | 6/62 (10%) | 5/61 (8%) | 1/1 (100%) | 19% |
| llm[domain+glossary+register+context+memory+stable_prefix] | ja->en | signals | 0.70 | 334/334 (100%) | 62/62 (100%) | 61/61 (100%) | 1/1 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | ja->en | signals | 0.80 | 334/334 (100%) | 62/62 (100%) | 61/61 (100%) | 1/1 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | ja->en | signals | 0.85 | 334/334 (100%) | 62/62 (100%) | 61/61 (100%) | 1/1 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | ja->en | signals | 0.90 | 334/334 (100%) | 62/62 (100%) | 61/61 (100%) | 1/1 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | ja->en | signals | 0.95 | 334/334 (100%) | 62/62 (100%) | 61/61 (100%) | 1/1 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.50 | 75/668 (11%) | 20/118 (17%) | 19/117 (16%) | 1/1 (100%) | 17% |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.70 | 665/668 (100%) | 117/118 (99%) | 116/117 (99%) | 1/1 (100%) | 33% |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.80 | 668/668 (100%) | 118/118 (100%) | 117/117 (100%) | 1/1 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.85 | 668/668 (100%) | 118/118 (100%) | 117/117 (100%) | 1/1 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.90 | 668/668 (100%) | 118/118 (100%) | 117/117 (100%) | 1/1 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.95 | 668/668 (100%) | 118/118 (100%) | 117/117 (100%) | 1/1 (100%) | – |

Unit: eval item (flagged if any of its segments needs review). Bad = sentence chrF below 60 against the reference (chrF-bad) or a labelled expected term missing or replaced by a forbidden variant (term-bad). A missed glossary term always flags, so term-bad recall is high by construction; chrF-bad is the independent test. Bad among unflagged = share of the items a reviewer would skip that are bad.

Translation memory: data/public/ja-v0.1/translation_memory.csv, 782 rows, embedder `hashing-trigram`, limit 3, min score 0.5. Leakage guard: Translation memory entries whose normalized source text occurs in the item's source, or whose normalized target text occurs in the item's reference, are never retrieved.
