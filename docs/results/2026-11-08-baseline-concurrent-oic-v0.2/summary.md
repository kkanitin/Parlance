# Parlance eval — 2026-11-08T11:40:59+00:00

- Dataset: `data/public/v0.2/test_set.jsonl` (622 items, origin: public, sha256 `0eb34ffc7264`, version `oic-insurance-acts@0.2`)
- LLM: `anthropic/claude-sonnet-5-5` (requested temperature 0.0)
- Prompt template: `translate.v1@8efe4b52`
- Concurrency: 8 model calls at a time; 0 rate-limit retries
- Git: `c9f9e1c`

| Pair | Mode | N | chrF | Term acc. | TM hit rate | Forbidden | Errors | Numbering failures | Extra text | Avg latency (ms) | Cached input | Cost (USD) | Cost / 1k items (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| en->th | full | 311 | 78.4 | 100% | 59% | 0 | 0 | 0 (0%) | 0 (0%) | 2164 | 0% | 1.2521 | 4.03 |
| en->th | glossary | 311 | 73.9 | 100% | – | 0 | 0 | 0 (0%) | 0 (0%) | 2186 | 0% | 0.8356 | 2.69 |
| en->th | google | 311 | 62.7 | 80% | – | 0 | 0 | – | 0 (0%) | 201 | – | 1.8657 | 6.00 |
| en->th | plain | 311 | 74.6 | 91% | – | 0 | 0 | 0 (0%) | 1 (0%) | 2153 | 0% | 0.7714 | 2.48 |
| th->en | full | 311 | 68.1 | 100% | 25% | 0 | 0 | 0 (0%) | 0 (0%) | 1702 | 0% | 0.7810 | 2.51 |
| th->en | glossary | 311 | 67.4 | 100% | – | 0 | 0 | 0 (0%) | 0 (0%) | 1686 | 0% | 0.5513 | 1.77 |
| th->en | google | 311 | 61.9 | 87% | – | 0 | 0 | – | 0 (0%) | 183 | – | 1.4114 | 4.54 |
| th->en | plain | 311 | 67.0 | 83% | – | 0 | 0 | 0 (0%) | 0 (0%) | 1669 | 0% | 0.5151 | 1.66 |

Term acc. = labelled expected terms rendered with the approved translation (micro-average). TM hit rate = items whose prompt had at least one translation memory example. Forbidden = outputs using a banned variant. Numbering failures = LLM outputs that lost the `[n]` segment numbering (the text is kept but not aligned to segments; weak models do this more). Extra text = outputs much longer than the source needs or with markdown the source does not have (often an added explanation, a repeated sentence or invented content; review them). Cached input = share of input tokens read from the provider's prompt cache (billed at about a tenth). Cost / 1k items = mean cost of a successful item x 1,000; "not priced" = LiteLLM has no price for the model (usual for local models; set PARLANCE_LLM_USD_PER_1K_INPUT_TOKENS/_OUTPUT_TOKENS), and "(configured)" marks a cost from those rates. Quality columns exclude errored items.

## Difference vs `glossary`

| Pair | Mode | Δ chrF | Δ Term acc. (pp) | TM hit rate | p chrF | p Term | Paired N |
|---|---|---|---|---|---|---|---|
| en->th | full | +4.6 [+3.7, +5.6] * | +0 [+0, +0] | 59% | <0.001 | 1.000 | 311 |
| en->th | google | -11.2 [-12.4, -10.0] * | -20 [-24, -16] * | – | <0.001 | <0.001 | 311 |
| en->th | plain | +0.7 [-0.0, +1.6] | -9 [-12, -7] * | – | 0.071 | <0.001 | 311 |
| th->en | full | +0.7 [+0.2, +1.2] * | +0 [+0, +0] | 25% | 0.014 | 1.000 | 311 |
| th->en | google | -5.5 [-6.1, -4.8] * | -13 [-16, -10] * | – | <0.001 | <0.001 | 311 |
| th->en | plain | -0.4 [-0.8, +0.1] | -17 [-21, -13] * | – | 0.104 | <0.001 | 311 |

## Feature contribution (`full` minus `full-minus-<feature>`)

> Add `full-minus-context`, `full-minus-domain`, `full-minus-glossary`, `full-minus-memory`, `full-minus-register` to `--modes` (or run `--ablation`) to measure every feature's contribution.

Δ chrF and Δ Term acc. cells read `difference [95% interval]`, computed on the items both modes translated (Paired N; term accuracy uses only the items with labelled terms). `*` marks a difference with p < 0.05 after Holm correction within each table, language pair and metric. p chrF and p Term are those corrected p-values (paired approximate randomization); raw p-values are in `comparisons.json`.

Translation memory: data/public/v0.2/translation_memory.csv, 118 rows, embedder `hashing-trigram`, limit 3, min score 0.5. Leakage guard: Translation memory entries whose normalized source text occurs in the item's source, or whose normalized target text occurs in the item's reference, are never retrieved.
