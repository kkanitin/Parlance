# Parlance eval — 2026-11-08T12:57:36+00:00

- Dataset: `data/public/v0.2/test_set.jsonl` (622 items, origin: public, sha256 `0eb34ffc7264`, version `oic-insurance-acts@0.2`)
- LLM: `anthropic/claude-sonnet-5-5` (requested temperature 0.0)
- Prompt template: `translate.v1@8efe4b52`
- Concurrency: 8 model calls at a time; 0 rate-limit retries
- Git: `f7a1315`

| Pair | Mode | N | chrF | Term acc. | TM hit rate | Forbidden | Errors | Numbering failures | Extra text | Avg latency (ms) | Cached input | Cost (USD) | Cost / 1k items (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| en->th | full | 311 | 78.3 | 100% | 59% | 0 | 0 | 0 (0%) | 1 (0%) | 5324 | 0% | 1.2524 | 4.03 |
| en->th | full-minus-context | 311 | 78.3 | 100% | 59% | 0 | 0 | 0 (0%) | 0 (0%) | 2194 | 0% | 1.1908 | 3.83 |
| en->th | full-minus-domain | 311 | 78.3 | 100% | 59% | 0 | 0 | 0 (0%) | 0 (0%) | 2213 | 0% | 1.2494 | 4.02 |
| en->th | full-minus-glossary | 311 | 77.9 | 93% | 59% | 0 | 0 | 0 (0%) | 1 (0%) | 2223 | 0% | 1.2328 | 3.96 |
| en->th | full-minus-memory | 311 | 74.7 | 100% | – | 0 | 0 | 0 (0%) | 0 (0%) | 2178 | 0% | 0.9265 | 2.98 |
| en->th | full-minus-register | 311 | 78.1 | 100% | 59% | 0 | 0 | 0 (0%) | 0 (0%) | 2168 | 0% | 1.2057 | 3.88 |
| en->th | glossary | 311 | 73.8 | 100% | – | 0 | 0 | 0 (0%) | 0 (0%) | 2235 | 0% | 0.8381 | 2.69 |
| th->en | full | 311 | 68.0 | 100% | 25% | 0 | 0 | 0 (0%) | 0 (0%) | 1696 | 0% | 0.7835 | 2.52 |
| th->en | full-minus-context | 311 | 68.0 | 100% | 25% | 0 | 0 | 0 (0%) | 0 (0%) | 1738 | 0% | 0.6745 | 2.17 |
| th->en | full-minus-domain | 311 | 67.8 | 100% | 25% | 0 | 0 | 0 (0%) | 0 (0%) | 1687 | 0% | 0.7632 | 2.45 |
| th->en | full-minus-glossary | 311 | 67.6 | 87% | 25% | 0 | 0 | 0 (0%) | 0 (0%) | 1714 | 0% | 0.7536 | 2.42 |
| th->en | full-minus-memory | 311 | 67.8 | 100% | – | 0 | 0 | 0 (0%) | 0 (0%) | 1718 | 0% | 0.7037 | 2.26 |
| th->en | full-minus-register | 311 | 67.7 | 100% | 25% | 0 | 0 | 0 (0%) | 0 (0%) | 1707 | 0% | 0.7605 | 2.45 |
| th->en | glossary | 311 | 67.5 | 100% | – | 0 | 0 | 0 (0%) | 0 (0%) | 1749 | 0% | 0.5491 | 1.77 |

Term acc. = labelled expected terms rendered with the approved translation (micro-average). TM hit rate = items whose prompt had at least one translation memory example. Forbidden = outputs using a banned variant. Numbering failures = LLM outputs that lost the `[n]` segment numbering (the text is kept but not aligned to segments; weak models do this more). Extra text = outputs much longer than the source needs or with markdown the source does not have (often an added explanation, a repeated sentence or invented content; review them). Cached input = share of input tokens read from the provider's prompt cache (billed at about a tenth). Cost / 1k items = mean cost of a successful item x 1,000; "not priced" = LiteLLM has no price for the model (usual for local models; set PARLANCE_LLM_USD_PER_1K_INPUT_TOKENS/_OUTPUT_TOKENS), and "(configured)" marks a cost from those rates. Quality columns exclude errored items.

## Difference vs `glossary`

| Pair | Mode | Δ chrF | Δ Term acc. (pp) | TM hit rate | p chrF | p Term | Paired N |
|---|---|---|---|---|---|---|---|
| en->th | full | +4.5 [+3.6, +5.3] * | +0 [+0, +0] | 59% | <0.001 | 1.000 | 311 |
| en->th | full-minus-context | +4.4 [+3.6, +5.3] * | +0 [+0, +0] | 59% | <0.001 | 1.000 | 311 |
| en->th | full-minus-domain | +4.5 [+3.6, +5.5] * | +0 [+0, +0] | 59% | <0.001 | 1.000 | 311 |
| en->th | full-minus-glossary | +4.1 [+3.1, +5.2] * | -7 [-10, -5] * | 59% | <0.001 | <0.001 | 311 |
| en->th | full-minus-memory | +0.8 [+0.2, +1.7] * | +0 [+0, +0] | – | 0.024 | 1.000 | 311 |
| en->th | full-minus-register | +4.3 [+3.4, +5.2] * | +0 [+0, +0] | 59% | <0.001 | 1.000 | 311 |
| th->en | full | +0.5 [+0.0, +1.0] | +0 [+0, +0] | 25% | 0.299 | 1.000 | 311 |
| th->en | full-minus-context | +0.5 [-0.0, +1.0] | +0 [+0, +0] | 25% | 0.367 | 1.000 | 311 |
| th->en | full-minus-domain | +0.3 [-0.3, +0.8] | +0 [+0, +1] | 25% | 0.889 | 1.000 | 311 |
| th->en | full-minus-glossary | +0.0 [-0.6, +0.7] | -13 [-17, -10] * | 25% | 0.894 | <0.001 | 311 |
| th->en | full-minus-memory | +0.3 [-0.1, +0.7] | +0 [+0, +1] | – | 0.702 | 1.000 | 311 |
| th->en | full-minus-register | +0.2 [-0.3, +0.7] | +0 [+0, +0] | 25% | 0.889 | 1.000 | 311 |

## Feature contribution (`full` minus `full-minus-<feature>`)

| Pair | Feature | Δ chrF | Δ Term acc. (pp) | Δ Forbidden | Δ Cost (USD) | Δ Avg latency (ms) | Errors (full / without) | p chrF | p Term | Paired N |
|---|---|---|---|---|---|---|---|---|---|---|
| en->th | domain | -0.0 [-0.4, +0.4] | +0 [+0, +0] | +0 | +0.0030 | +3111 | 0 / 0 | 1.000 | 1.000 | 311 |
| en->th | glossary | +0.4 [-0.2, +0.9] | +7 [+5, +10] * | +0 | +0.0195 | +3100 | 0 / 0 | 0.838 | <0.001 | 311 |
| en->th | register | +0.2 [-0.2, +0.6] | +0 [+0, +0] | +0 | +0.0467 | +3155 | 0 / 0 | 1.000 | 1.000 | 311 |
| en->th | context | +0.0 [-0.4, +0.4] | +0 [+0, +0] | +0 | +0.0616 | +3130 | 0 / 0 | 1.000 | 1.000 | 311 |
| en->th | memory | +3.6 [+3.0, +4.4] * | +0 [+0, +0] | +0 | +0.3259 | +3146 | 0 / 0 | <0.001 | 1.000 | 311 |
| th->en | domain | +0.2 [-0.1, +0.7] | -0 [-1, +0] | +0 | +0.0203 | +9 | 0 / 0 | 0.803 | 1.000 | 311 |
| th->en | glossary | +0.5 [+0.1, +1.0] | +13 [+10, +17] * | +0 | +0.0298 | -18 | 0 / 0 | 0.129 | <0.001 | 311 |
| th->en | register | +0.3 [-0.0, +0.7] | +0 [+0, +0] | +0 | +0.0230 | -11 | 0 / 0 | 0.386 | 1.000 | 311 |
| th->en | context | +0.1 [-0.3, +0.4] | +0 [+0, +0] | +0 | +0.1090 | -42 | 0 / 0 | 0.803 | 1.000 | 311 |
| th->en | memory | +0.2 [-0.2, +0.7] | -0 [-1, +0] | +0 | +0.0798 | -22 | 0 / 0 | 0.803 | 1.000 | 311 |

Each row is `full` minus `full` without that feature, so a positive Δ chrF or Δ Term acc. means the feature helps, and a negative Δ Forbidden means it prevents banned variants. Δ Cost and Δ Avg latency are what the feature adds. Errored items are excluded from both sides, as in the table above. Δ chrF and Δ Term acc. use only items both modes translated; the other columns come from the main table, so they can cover different items when the error counts differ.

Δ chrF and Δ Term acc. cells read `difference [95% interval]`, computed on the items both modes translated (Paired N; term accuracy uses only the items with labelled terms). `*` marks a difference with p < 0.05 after Holm correction within each table, language pair and metric. p chrF and p Term are those corrected p-values (paired approximate randomization); raw p-values are in `comparisons.json`.

Translation memory: data/public/v0.2/translation_memory.csv, 118 rows, embedder `hashing-trigram`, limit 3, min score 0.5. Leakage guard: Translation memory entries whose normalized source text occurs in the item's source, or whose normalized target text occurs in the item's reference, are never retrieved.
