# Parlance eval — 2026-11-26T15:22:49+00:00

- Dataset: `data/public/ja-v0.1/test_set.jsonl` (668 items, origin: public, sha256 `dff64fcd29a0`, version `jlt-insurance-acts@0.1`)
- LLM: `anthropic/claude-sonnet-5-5` (requested temperature 0.0)
- Prompt template: `translate.v1@8efe4b52`
- Concurrency: 8 model calls at a time; 0 rate-limit retries
- Git: `70a95f9`

> **Review: unreviewed.** Unreviewed: references are the Ministry of Justice's published (unofficial) English translations of Japanese insurance law, not checked by a native speaker or an LLM; expected terms were labelled automatically from a draft glossary (data/public/ja-v0.1/README.md). Treat the numbers as preliminary.

| Pair | Mode | N | chrF | Term acc. | TM hit rate | Forbidden | Errors | Numbering failures | Extra text | Avg latency (ms) | Cached input | Cost (USD) | Cost / 1k items (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| en->ja | full | 334 | 77.8 | 100% | 71% | 0 | 0 | 0 (0%) | 0 (0%) | 1506 | 0% | 0.8582 | 2.57 |
| en->ja | llm[domain+glossary+register+context+memory+defined_terms] | 334 | 80.9 | 100% | 71% | 0 | 0 | 0 (0%) | 2 (1%) | 1791 | 0% | 0.9927 | 2.97 |
| en->ja | llm[domain+glossary+register+context+memory+stable_prefix] | 334 | 78.6 | 100% | 71% | 0 | 0 | 0 (0%) | 0 (0%) | 1500 | 0% | 0.8305 | 2.49 |
| en->ja | llm[domain+glossary+register+context+memory+summary+defined_terms+window] | 334 | 83.5 | 100% | 71% | 0 | 0 | 0 (0%) | 0 (0%) | 1755 | 0% | 1.3409 | 4.01 |
| en->ja | llm[domain+glossary+register+context+memory+summary] | 334 | 81.2 | 100% | 71% | 0 | 0 | 0 (0%) | 0 (0%) | 1512 | 0% | 1.0191 | 3.05 |
| en->ja | llm[domain+glossary+register+context+memory+window] | 334 | 83.6 | 99% | 71% | 0 | 0 | 0 (0%) | 0 (0%) | 1441 | 0% | 1.0410 | 3.12 |
| ja->en | full | 334 | 69.6 | 100% | 5% | 0 | 0 | 0 (0%) | 6 (2%) | 1348 | 0% | 0.5304 | 1.59 |
| ja->en | llm[domain+glossary+register+context+memory+defined_terms] | 334 | 69.1 | 99% | 5% | 0 | 0 | 0 (0%) | 12 (4%) | 1568 | 0% | 0.6865 | 2.06 |
| ja->en | llm[domain+glossary+register+context+memory+stable_prefix] | 334 | 69.7 | 100% | 5% | 0 | 0 | 0 (0%) | 4 (1%) | 1407 | 0% | 0.5340 | 1.60 |
| ja->en | llm[domain+glossary+register+context+memory+summary+defined_terms+window] | 334 | 70.2 | 99% | 5% | 0 | 0 | 0 (0%) | 6 (2%) | 1647 | 0% | 1.0751 | 3.22 |
| ja->en | llm[domain+glossary+register+context+memory+summary] | 334 | 70.1 | 100% | 5% | 0 | 0 | 0 (0%) | 5 (1%) | 1384 | 0% | 0.7197 | 2.15 |
| ja->en | llm[domain+glossary+register+context+memory+window] | 334 | 71.0 | 100% | 5% | 0 | 0 | 0 (0%) | 10 (3%) | 1324 | 0% | 0.7358 | 2.20 |

Term acc. = labelled expected terms rendered with the approved translation (micro-average). TM hit rate = items whose prompt had at least one translation memory example. Forbidden = outputs using a banned variant. Numbering failures = LLM outputs that lost the `[n]` segment numbering (the text is kept but not aligned to segments; weak models do this more). Extra text = outputs much longer than the source needs or with markdown the source does not have (often an added explanation, a repeated sentence or invented content; review them). Cached input = share of input tokens read from the provider's prompt cache (billed at about a tenth). Cost / 1k items = mean cost of a successful item x 1,000; "not priced" = LiteLLM has no price for the model (usual for local models; set PARLANCE_LLM_USD_PER_1K_INPUT_TOKENS/_OUTPUT_TOKENS), and "(configured)" marks a cost from those rates. Quality columns exclude errored items.

## Scores with 95% intervals

| Pair | Mode | chrF | Term acc. | N (chrF / terms) |
|---|---|---|---|---|
| en->ja | full | 77.8 [76.2, 79.5] | 100% [100%, 100%] | 334 / 312 |
| en->ja | llm[domain+glossary+register+context+memory+defined_terms] | 80.9 [79.1, 82.5] | 100% [100%, 100%] | 334 / 312 |
| en->ja | llm[domain+glossary+register+context+memory+stable_prefix] | 78.6 [76.7, 80.4] | 100% [100%, 100%] | 334 / 312 |
| en->ja | llm[domain+glossary+register+context+memory+summary+defined_terms+window] | 83.5 [81.8, 85.1] | 100% [99%, 100%] | 334 / 312 |
| en->ja | llm[domain+glossary+register+context+memory+summary] | 81.2 [79.3, 82.9] | 100% [100%, 100%] | 334 / 312 |
| en->ja | llm[domain+glossary+register+context+memory+window] | 83.6 [81.8, 85.4] | 99% [99%, 100%] | 334 / 312 |
| ja->en | full | 69.6 [68.7, 70.5] | 100% [100%, 100%] | 334 / 312 |
| ja->en | llm[domain+glossary+register+context+memory+defined_terms] | 69.1 [68.2, 70.0] | 99% [98%, 100%] | 334 / 312 |
| ja->en | llm[domain+glossary+register+context+memory+stable_prefix] | 69.7 [68.9, 70.5] | 100% [99%, 100%] | 334 / 312 |
| ja->en | llm[domain+glossary+register+context+memory+summary+defined_terms+window] | 70.2 [69.3, 71.2] | 99% [98%, 99%] | 334 / 312 |
| ja->en | llm[domain+glossary+register+context+memory+summary] | 70.1 [69.2, 71.1] | 100% [99%, 100%] | 334 / 312 |
| ja->en | llm[domain+glossary+register+context+memory+window] | 71.0 [70.0, 72.0] | 100% [99%, 100%] | 334 / 312 |

Each cell reads `score [95% interval]`: a bootstrap over that mode's own successful items, so it shows how precisely one score is measured on this set. To compare modes use the paired differences below, which are tighter.

## Feature contribution (`full` minus `full-minus-<feature>`)

> Add `full-minus-context`, `full-minus-domain`, `full-minus-glossary`, `full-minus-memory`, `full-minus-register` to `--modes` (or run `--ablation`) to measure every feature's contribution.

## Comparisons (variant minus `vs`)

| Pair | Variant | vs | Δ chrF | Δ Term acc. (pp) | Δ Forbidden | Δ Cost / segment (USD) | Δ Avg latency / segment (ms) | Errors (variant / vs) | p chrF | p Term | Paired N |
|---|---|---|---|---|---|---|---|---|---|---|---|
| en->ja | llm[domain+glossary+register+context+memory+stable_prefix] | full | +0.8 [-0.4, +2.0] | +0 [+0, +0] | +0 | -0.00008 | -6 | 0 / 0 | 0.203 | 1.000 | 334 |
| en->ja | llm[domain+glossary+register+context+memory+summary] | llm[domain+glossary+register+context+memory+stable_prefix] | +2.6 [+1.5, +3.8] * | +0 [+0, +0] | +0 | +0.00055 | +12 | 0 / 0 | <0.001 | 1.000 | 334 |
| en->ja | llm[domain+glossary+register+context+memory+defined_terms] | llm[domain+glossary+register+context+memory+stable_prefix] | +2.3 [+0.9, +3.7] * | +0 [+0, +0] | +0 | +0.00047 | +282 | 0 / 0 | 0.002 | 1.000 | 334 |
| en->ja | llm[domain+glossary+register+context+memory+window] | llm[domain+glossary+register+context+memory+stable_prefix] | +5.0 [+3.7, +6.4] * | -1 [-1, -0] | +0 | +0.00061 | -57 | 0 / 0 | <0.001 | 0.312 | 334 |
| en->ja | llm[domain+glossary+register+context+memory+summary+defined_terms+window] | llm[domain+glossary+register+context+memory+stable_prefix] | +4.9 [+3.4, +6.3] * | -0 [-1, +0] | +0 | +0.00148 | +247 | 0 / 0 | <0.001 | 1.000 | 334 |
| ja->en | llm[domain+glossary+register+context+memory+stable_prefix] | full | +0.1 [-0.3, +0.5] | -0 [-1, +0] | +0 | +0.00001 | +54 | 0 / 0 | 0.551 | 1.000 | 334 |
| ja->en | llm[domain+glossary+register+context+memory+summary] | llm[domain+glossary+register+context+memory+stable_prefix] | +0.4 [-0.1, +0.9] | +0 [-0, +1] | +0 | +0.00051 | -21 | 0 / 0 | 0.373 | 1.000 | 334 |
| ja->en | llm[domain+glossary+register+context+memory+defined_terms] | llm[domain+glossary+register+context+memory+stable_prefix] | -0.7 [-1.2, -0.1] | -1 [-2, +0] | +0 | +0.00042 | +148 | 0 / 0 | 0.059 | 0.374 | 334 |
| ja->en | llm[domain+glossary+register+context+memory+window] | llm[domain+glossary+register+context+memory+stable_prefix] | +1.2 [+0.8, +1.8] * | +0 [-0, +1] | +0 | +0.00055 | -77 | 0 / 0 | <0.001 | 1.000 | 334 |
| ja->en | llm[domain+glossary+register+context+memory+summary+defined_terms+window] | llm[domain+glossary+register+context+memory+stable_prefix] | +0.5 [-0.0, +1.1] | -1 [-2, +0] | +0 | +0.00149 | +220 | 0 / 0 | 0.224 | 0.290 | 334 |

Pairs from `--compare A:B`, plus each `refine` variant against the same features without `refine`. Δ Cost and Δ Avg latency are per segment, over each variant's own successful items as in the main table (latency is model time: draft, critic and refine calls, not the quality estimate; cost covers every call, the quality estimate included); a positive value is what the variant adds. Errored items are excluded.

## Term consistency (same term, same rendering across the document)

| Variant | Pair | Document | Terms in 2+ items | Rendered one way | Share | Distinct renderings (mean) |
|---|---|---|---|---|---|---|
| `full` | en->ja | insurance-act | 23 | 19 | 83% | 1.17 |
| `llm[domain+glossary+register+context+memory+defined_terms]` | en->ja | insurance-act | 23 | 19 | 83% | 1.17 |
| `llm[domain+glossary+register+context+memory+stable_prefix]` | en->ja | insurance-act | 23 | 19 | 83% | 1.17 |
| `llm[domain+glossary+register+context+memory+summary+defined_terms+window]` | en->ja | insurance-act | 23 | 17 | 74% | 1.26 |
| `llm[domain+glossary+register+context+memory+summary]` | en->ja | insurance-act | 23 | 19 | 83% | 1.17 |
| `llm[domain+glossary+register+context+memory+window]` | en->ja | insurance-act | 23 | 18 | 78% | 1.22 |
| `full` | ja->en | insurance-act | 23 | 16 | 70% | 1.30 |
| `llm[domain+glossary+register+context+memory+defined_terms]` | ja->en | insurance-act | 23 | 16 | 70% | 1.30 |
| `llm[domain+glossary+register+context+memory+stable_prefix]` | ja->en | insurance-act | 23 | 16 | 70% | 1.30 |
| `llm[domain+glossary+register+context+memory+summary+defined_terms+window]` | ja->en | insurance-act | 23 | 16 | 70% | 1.30 |
| `llm[domain+glossary+register+context+memory+summary]` | ja->en | insurance-act | 23 | 15 | 65% | 1.35 |
| `llm[domain+glossary+register+context+memory+window]` | ja->en | insurance-act | 23 | 15 | 65% | 1.35 |

Terms = glossary and defined terms found in the source of at least two items of the document. A term is rendered one way when every occurrence uses the same rendering among its approved or pinned target, its forbidden variants and the renderings this run proposed; an output with none of them counts against it. Each public test set is one document per direction, so this covers one document.

Δ chrF and Δ Term acc. cells read `difference [95% interval]`, computed on the items both modes translated (Paired N; term accuracy uses only the items with labelled terms). `*` marks a difference with p < 0.05 after Holm correction within each table, language pair and metric. p chrF and p Term are those corrected p-values (paired approximate randomization); raw p-values are in `comparisons.json`.

## Needs-review flagging

| Mode | Pair | Signals used | Threshold | Flagged | Bad caught | chrF-bad caught | Term-bad caught | Bad among unflagged |
|---|---|---|---|---|---|---|---|---|
| full | en->ja | signals | 0.50 | 42/334 (13%) | 15/61 (25%) | 15/61 (25%) | 0/0 (–) | 16% |
| full | en->ja | signals | 0.70 | 331/334 (99%) | 60/61 (98%) | 60/61 (98%) | 0/0 (–) | 33% |
| full | en->ja | signals | 0.80 | 334/334 (100%) | 61/61 (100%) | 61/61 (100%) | 0/0 (–) | – |
| full | en->ja | signals | 0.85 | 334/334 (100%) | 61/61 (100%) | 61/61 (100%) | 0/0 (–) | – |
| full | en->ja | signals | 0.90 | 334/334 (100%) | 61/61 (100%) | 61/61 (100%) | 0/0 (–) | – |
| full | en->ja | signals | 0.95 | 334/334 (100%) | 61/61 (100%) | 61/61 (100%) | 0/0 (–) | – |
| full | ja->en | signals | 0.50 | 46/334 (14%) | 8/61 (13%) | 8/61 (13%) | 0/0 (–) | 18% |
| full | ja->en | signals | 0.70 | 334/334 (100%) | 61/61 (100%) | 61/61 (100%) | 0/0 (–) | – |
| full | ja->en | signals | 0.80 | 334/334 (100%) | 61/61 (100%) | 61/61 (100%) | 0/0 (–) | – |
| full | ja->en | signals | 0.85 | 334/334 (100%) | 61/61 (100%) | 61/61 (100%) | 0/0 (–) | – |
| full | ja->en | signals | 0.90 | 334/334 (100%) | 61/61 (100%) | 61/61 (100%) | 0/0 (–) | – |
| full | ja->en | signals | 0.95 | 334/334 (100%) | 61/61 (100%) | 61/61 (100%) | 0/0 (–) | – |
| full | all | signals | 0.50 | 88/668 (13%) | 23/122 (19%) | 23/122 (19%) | 0/0 (–) | 17% |
| full | all | signals | 0.70 | 665/668 (100%) | 121/122 (99%) | 121/122 (99%) | 0/0 (–) | 33% |
| full | all | signals | 0.80 | 668/668 (100%) | 122/122 (100%) | 122/122 (100%) | 0/0 (–) | – |
| full | all | signals | 0.85 | 668/668 (100%) | 122/122 (100%) | 122/122 (100%) | 0/0 (–) | – |
| full | all | signals | 0.90 | 668/668 (100%) | 122/122 (100%) | 122/122 (100%) | 0/0 (–) | – |
| full | all | signals | 0.95 | 668/668 (100%) | 122/122 (100%) | 122/122 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->ja | signals | 0.50 | 36/334 (11%) | 17/55 (31%) | 17/55 (31%) | 0/0 (–) | 13% |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->ja | signals | 0.70 | 331/334 (99%) | 54/55 (98%) | 54/55 (98%) | 0/0 (–) | 33% |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->ja | signals | 0.80 | 334/334 (100%) | 55/55 (100%) | 55/55 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->ja | signals | 0.85 | 334/334 (100%) | 55/55 (100%) | 55/55 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->ja | signals | 0.90 | 334/334 (100%) | 55/55 (100%) | 55/55 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->ja | signals | 0.95 | 334/334 (100%) | 55/55 (100%) | 55/55 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | ja->en | signals | 0.50 | 34/334 (10%) | 5/61 (8%) | 3/59 (5%) | 2/2 (100%) | 19% |
| llm[domain+glossary+register+context+memory+stable_prefix] | ja->en | signals | 0.70 | 334/334 (100%) | 61/61 (100%) | 59/59 (100%) | 2/2 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | ja->en | signals | 0.80 | 334/334 (100%) | 61/61 (100%) | 59/59 (100%) | 2/2 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | ja->en | signals | 0.85 | 334/334 (100%) | 61/61 (100%) | 59/59 (100%) | 2/2 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | ja->en | signals | 0.90 | 334/334 (100%) | 61/61 (100%) | 59/59 (100%) | 2/2 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | ja->en | signals | 0.95 | 334/334 (100%) | 61/61 (100%) | 59/59 (100%) | 2/2 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.50 | 70/668 (10%) | 22/116 (19%) | 20/114 (18%) | 2/2 (100%) | 16% |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.70 | 665/668 (100%) | 115/116 (99%) | 113/114 (99%) | 2/2 (100%) | 33% |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.80 | 668/668 (100%) | 116/116 (100%) | 114/114 (100%) | 2/2 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.85 | 668/668 (100%) | 116/116 (100%) | 114/114 (100%) | 2/2 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.90 | 668/668 (100%) | 116/116 (100%) | 114/114 (100%) | 2/2 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.95 | 668/668 (100%) | 116/116 (100%) | 114/114 (100%) | 2/2 (100%) | – |
| llm[domain+glossary+register+context+memory+summary] | en->ja | signals | 0.50 | 38/334 (11%) | 10/44 (23%) | 10/44 (23%) | 0/0 (–) | 11% |
| llm[domain+glossary+register+context+memory+summary] | en->ja | signals | 0.70 | 331/334 (99%) | 43/44 (98%) | 43/44 (98%) | 0/0 (–) | 33% |
| llm[domain+glossary+register+context+memory+summary] | en->ja | signals | 0.80 | 334/334 (100%) | 44/44 (100%) | 44/44 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+summary] | en->ja | signals | 0.85 | 334/334 (100%) | 44/44 (100%) | 44/44 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+summary] | en->ja | signals | 0.90 | 334/334 (100%) | 44/44 (100%) | 44/44 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+summary] | en->ja | signals | 0.95 | 334/334 (100%) | 44/44 (100%) | 44/44 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+summary] | ja->en | signals | 0.50 | 39/334 (12%) | 8/62 (13%) | 6/60 (10%) | 2/2 (100%) | 18% |
| llm[domain+glossary+register+context+memory+summary] | ja->en | signals | 0.70 | 334/334 (100%) | 62/62 (100%) | 60/60 (100%) | 2/2 (100%) | – |
| llm[domain+glossary+register+context+memory+summary] | ja->en | signals | 0.80 | 334/334 (100%) | 62/62 (100%) | 60/60 (100%) | 2/2 (100%) | – |
| llm[domain+glossary+register+context+memory+summary] | ja->en | signals | 0.85 | 334/334 (100%) | 62/62 (100%) | 60/60 (100%) | 2/2 (100%) | – |
| llm[domain+glossary+register+context+memory+summary] | ja->en | signals | 0.90 | 334/334 (100%) | 62/62 (100%) | 60/60 (100%) | 2/2 (100%) | – |
| llm[domain+glossary+register+context+memory+summary] | ja->en | signals | 0.95 | 334/334 (100%) | 62/62 (100%) | 60/60 (100%) | 2/2 (100%) | – |
| llm[domain+glossary+register+context+memory+summary] | all | signals | 0.50 | 77/668 (12%) | 18/106 (17%) | 16/104 (15%) | 2/2 (100%) | 15% |
| llm[domain+glossary+register+context+memory+summary] | all | signals | 0.70 | 665/668 (100%) | 105/106 (99%) | 103/104 (99%) | 2/2 (100%) | 33% |
| llm[domain+glossary+register+context+memory+summary] | all | signals | 0.80 | 668/668 (100%) | 106/106 (100%) | 104/104 (100%) | 2/2 (100%) | – |
| llm[domain+glossary+register+context+memory+summary] | all | signals | 0.85 | 668/668 (100%) | 106/106 (100%) | 104/104 (100%) | 2/2 (100%) | – |
| llm[domain+glossary+register+context+memory+summary] | all | signals | 0.90 | 668/668 (100%) | 106/106 (100%) | 104/104 (100%) | 2/2 (100%) | – |
| llm[domain+glossary+register+context+memory+summary] | all | signals | 0.95 | 668/668 (100%) | 106/106 (100%) | 104/104 (100%) | 2/2 (100%) | – |
| llm[domain+glossary+register+context+memory+defined_terms] | en->ja | signals | 0.50 | 45/334 (13%) | 12/46 (26%) | 12/46 (26%) | 0/0 (–) | 12% |
| llm[domain+glossary+register+context+memory+defined_terms] | en->ja | signals | 0.70 | 331/334 (99%) | 45/46 (98%) | 45/46 (98%) | 0/0 (–) | 33% |
| llm[domain+glossary+register+context+memory+defined_terms] | en->ja | signals | 0.80 | 334/334 (100%) | 46/46 (100%) | 46/46 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+defined_terms] | en->ja | signals | 0.85 | 334/334 (100%) | 46/46 (100%) | 46/46 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+defined_terms] | en->ja | signals | 0.90 | 334/334 (100%) | 46/46 (100%) | 46/46 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+defined_terms] | en->ja | signals | 0.95 | 334/334 (100%) | 46/46 (100%) | 46/46 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+defined_terms] | ja->en | signals | 0.50 | 60/334 (18%) | 18/73 (25%) | 11/66 (17%) | 9/9 (100%) | 20% |
| llm[domain+glossary+register+context+memory+defined_terms] | ja->en | signals | 0.70 | 334/334 (100%) | 73/73 (100%) | 66/66 (100%) | 9/9 (100%) | – |
| llm[domain+glossary+register+context+memory+defined_terms] | ja->en | signals | 0.80 | 334/334 (100%) | 73/73 (100%) | 66/66 (100%) | 9/9 (100%) | – |
| llm[domain+glossary+register+context+memory+defined_terms] | ja->en | signals | 0.85 | 334/334 (100%) | 73/73 (100%) | 66/66 (100%) | 9/9 (100%) | – |
| llm[domain+glossary+register+context+memory+defined_terms] | ja->en | signals | 0.90 | 334/334 (100%) | 73/73 (100%) | 66/66 (100%) | 9/9 (100%) | – |
| llm[domain+glossary+register+context+memory+defined_terms] | ja->en | signals | 0.95 | 334/334 (100%) | 73/73 (100%) | 66/66 (100%) | 9/9 (100%) | – |
| llm[domain+glossary+register+context+memory+defined_terms] | all | signals | 0.50 | 105/668 (16%) | 30/119 (25%) | 23/112 (21%) | 9/9 (100%) | 16% |
| llm[domain+glossary+register+context+memory+defined_terms] | all | signals | 0.70 | 665/668 (100%) | 118/119 (99%) | 111/112 (99%) | 9/9 (100%) | 33% |
| llm[domain+glossary+register+context+memory+defined_terms] | all | signals | 0.80 | 668/668 (100%) | 119/119 (100%) | 112/112 (100%) | 9/9 (100%) | – |
| llm[domain+glossary+register+context+memory+defined_terms] | all | signals | 0.85 | 668/668 (100%) | 119/119 (100%) | 112/112 (100%) | 9/9 (100%) | – |
| llm[domain+glossary+register+context+memory+defined_terms] | all | signals | 0.90 | 668/668 (100%) | 119/119 (100%) | 112/112 (100%) | 9/9 (100%) | – |
| llm[domain+glossary+register+context+memory+defined_terms] | all | signals | 0.95 | 668/668 (100%) | 119/119 (100%) | 112/112 (100%) | 9/9 (100%) | – |
| llm[domain+glossary+register+context+memory+window] | en->ja | signals | 0.50 | 25/334 (7%) | 5/27 (19%) | 0/22 (0%) | 5/5 (100%) | 7% |
| llm[domain+glossary+register+context+memory+window] | en->ja | signals | 0.70 | 331/334 (99%) | 27/27 (100%) | 22/22 (100%) | 5/5 (100%) | 0% |
| llm[domain+glossary+register+context+memory+window] | en->ja | signals | 0.80 | 334/334 (100%) | 27/27 (100%) | 22/22 (100%) | 5/5 (100%) | – |
| llm[domain+glossary+register+context+memory+window] | en->ja | signals | 0.85 | 334/334 (100%) | 27/27 (100%) | 22/22 (100%) | 5/5 (100%) | – |
| llm[domain+glossary+register+context+memory+window] | en->ja | signals | 0.90 | 334/334 (100%) | 27/27 (100%) | 22/22 (100%) | 5/5 (100%) | – |
| llm[domain+glossary+register+context+memory+window] | en->ja | signals | 0.95 | 334/334 (100%) | 27/27 (100%) | 22/22 (100%) | 5/5 (100%) | – |
| llm[domain+glossary+register+context+memory+window] | ja->en | signals | 0.50 | 47/334 (14%) | 5/55 (9%) | 3/53 (6%) | 2/2 (100%) | 17% |
| llm[domain+glossary+register+context+memory+window] | ja->en | signals | 0.70 | 334/334 (100%) | 55/55 (100%) | 53/53 (100%) | 2/2 (100%) | – |
| llm[domain+glossary+register+context+memory+window] | ja->en | signals | 0.80 | 334/334 (100%) | 55/55 (100%) | 53/53 (100%) | 2/2 (100%) | – |
| llm[domain+glossary+register+context+memory+window] | ja->en | signals | 0.85 | 334/334 (100%) | 55/55 (100%) | 53/53 (100%) | 2/2 (100%) | – |
| llm[domain+glossary+register+context+memory+window] | ja->en | signals | 0.90 | 334/334 (100%) | 55/55 (100%) | 53/53 (100%) | 2/2 (100%) | – |
| llm[domain+glossary+register+context+memory+window] | ja->en | signals | 0.95 | 334/334 (100%) | 55/55 (100%) | 53/53 (100%) | 2/2 (100%) | – |
| llm[domain+glossary+register+context+memory+window] | all | signals | 0.50 | 72/668 (11%) | 10/82 (12%) | 3/75 (4%) | 7/7 (100%) | 12% |
| llm[domain+glossary+register+context+memory+window] | all | signals | 0.70 | 665/668 (100%) | 82/82 (100%) | 75/75 (100%) | 7/7 (100%) | 0% |
| llm[domain+glossary+register+context+memory+window] | all | signals | 0.80 | 668/668 (100%) | 82/82 (100%) | 75/75 (100%) | 7/7 (100%) | – |
| llm[domain+glossary+register+context+memory+window] | all | signals | 0.85 | 668/668 (100%) | 82/82 (100%) | 75/75 (100%) | 7/7 (100%) | – |
| llm[domain+glossary+register+context+memory+window] | all | signals | 0.90 | 668/668 (100%) | 82/82 (100%) | 75/75 (100%) | 7/7 (100%) | – |
| llm[domain+glossary+register+context+memory+window] | all | signals | 0.95 | 668/668 (100%) | 82/82 (100%) | 75/75 (100%) | 7/7 (100%) | – |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | en->ja | signals | 0.50 | 22/334 (7%) | 3/29 (10%) | 1/27 (4%) | 2/2 (100%) | 8% |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | en->ja | signals | 0.70 | 331/334 (99%) | 29/29 (100%) | 27/27 (100%) | 2/2 (100%) | 0% |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | en->ja | signals | 0.80 | 334/334 (100%) | 29/29 (100%) | 27/27 (100%) | 2/2 (100%) | – |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | en->ja | signals | 0.85 | 334/334 (100%) | 29/29 (100%) | 27/27 (100%) | 2/2 (100%) | – |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | en->ja | signals | 0.90 | 334/334 (100%) | 29/29 (100%) | 27/27 (100%) | 2/2 (100%) | – |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | en->ja | signals | 0.95 | 334/334 (100%) | 29/29 (100%) | 27/27 (100%) | 2/2 (100%) | – |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | ja->en | signals | 0.50 | 47/334 (14%) | 14/67 (21%) | 5/58 (9%) | 10/10 (100%) | 18% |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | ja->en | signals | 0.70 | 334/334 (100%) | 67/67 (100%) | 58/58 (100%) | 10/10 (100%) | – |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | ja->en | signals | 0.80 | 334/334 (100%) | 67/67 (100%) | 58/58 (100%) | 10/10 (100%) | – |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | ja->en | signals | 0.85 | 334/334 (100%) | 67/67 (100%) | 58/58 (100%) | 10/10 (100%) | – |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | ja->en | signals | 0.90 | 334/334 (100%) | 67/67 (100%) | 58/58 (100%) | 10/10 (100%) | – |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | ja->en | signals | 0.95 | 334/334 (100%) | 67/67 (100%) | 58/58 (100%) | 10/10 (100%) | – |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | all | signals | 0.50 | 69/668 (10%) | 17/96 (18%) | 6/85 (7%) | 12/12 (100%) | 13% |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | all | signals | 0.70 | 665/668 (100%) | 96/96 (100%) | 85/85 (100%) | 12/12 (100%) | 0% |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | all | signals | 0.80 | 668/668 (100%) | 96/96 (100%) | 85/85 (100%) | 12/12 (100%) | – |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | all | signals | 0.85 | 668/668 (100%) | 96/96 (100%) | 85/85 (100%) | 12/12 (100%) | – |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | all | signals | 0.90 | 668/668 (100%) | 96/96 (100%) | 85/85 (100%) | 12/12 (100%) | – |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | all | signals | 0.95 | 668/668 (100%) | 96/96 (100%) | 85/85 (100%) | 12/12 (100%) | – |

Unit: eval item (flagged if any of its segments needs review). Bad = sentence chrF below 60 against the reference (chrF-bad) or a labelled expected term missing or replaced by a forbidden variant (term-bad). A missed glossary term always flags, so term-bad recall is high by construction; chrF-bad is the independent test. Bad among unflagged = share of the items a reviewer would skip that are bad.

Translation memory: data/public/ja-v0.1/translation_memory.csv, 782 rows, embedder `hashing-trigram`, limit 3, min score 0.5. Leakage guard: Translation memory entries whose normalized source text occurs in the item's source, or whose normalized target text occurs in the item's reference, are never retrieved.
