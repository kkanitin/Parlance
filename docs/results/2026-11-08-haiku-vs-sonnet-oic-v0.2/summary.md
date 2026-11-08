# Parlance eval — 2026-11-08T10:02:16+00:00

- Dataset: `data/public/v0.2/test_set.jsonl` (622 items, origin: public, sha256 `0eb34ffc7264`, version `oic-insurance-acts@0.2`)
- LLM: `anthropic/claude-sonnet-5-5` (requested temperature 0.0)
- Also: `anthropic/claude-haiku-5-5` (`<mode>@` rows)
- Prompt template: `translate.v1@8efe4b52`
- Git: `f87a1d1-dirty`

| Pair | Mode | N | chrF | Term acc. | TM hit rate | Forbidden | Errors | Numbering failures | Extra text | Avg latency (ms) | Cached input | Cost (USD) | Cost / 1k items (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| en->th | full | 311 | 78.5 | 100% | 59% | 0 | 0 | 0 (0%) | 0 (0%) | 2175 | 0% | 1.2533 | 4.03 |
| en->th | full@anthropic/claude-haiku-5-5 | 311 | 75.2 | 100% | 59% | 0 | 0 | 0 (0%) | 0 (0%) | 1818 | 0% | 0.0812 | 0.26 |
| en->th | glossary | 311 | 74.1 | 100% | – | 0 | 0 | 0 (0%) | 0 (0%) | 2214 | 0% | 0.8344 | 2.68 |
| en->th | glossary@anthropic/claude-haiku-5-5 | 311 | 69.8 | 100% | – | 0 | 0 | 0 (0%) | 1 (0%) | 1680 | 0% | 0.0532 | 0.17 |
| th->en | full | 311 | 68.0 | 100% | 25% | 0 | 0 | 0 (0%) | 0 (0%) | 1694 | 0% | 0.7820 | 2.51 |
| th->en | full@anthropic/claude-haiku-5-5 | 311 | 67.1 | 98% | 25% | 0 | 0 | 2 (1%) | 0 (0%) | 1195 | 0% | 0.0408 | 0.13 |
| th->en | glossary | 311 | 67.4 | 100% | – | 0 | 0 | 0 (0%) | 0 (0%) | 1683 | 0% | 0.5493 | 1.77 |
| th->en | glossary@anthropic/claude-haiku-5-5 | 311 | 66.4 | 95% | – | 0 | 0 | 0 (0%) | 0 (0%) | 1159 | 0% | 0.0281 | 0.09 |

Term acc. = labelled expected terms rendered with the approved translation (micro-average). TM hit rate = items whose prompt had at least one translation memory example. Forbidden = outputs using a banned variant. Numbering failures = LLM outputs that lost the `[n]` segment numbering (the text is kept but not aligned to segments; weak models do this more). Extra text = outputs much longer than the source needs or with markdown the source does not have (often an added explanation, a repeated sentence or invented content; review them). Cached input = share of input tokens read from the provider's prompt cache (billed at about a tenth). Cost / 1k items = mean cost of a successful item x 1,000; "not priced" = LiteLLM has no price for the model (usual for local models; set PARLANCE_LLM_USD_PER_1K_INPUT_TOKENS/_OUTPUT_TOKENS), and "(configured)" marks a cost from those rates. Quality columns exclude errored items.

## Difference vs `glossary`

| Pair | Mode | vs | Δ chrF | Δ Term acc. (pp) | TM hit rate | p chrF | p Term | Paired N |
|---|---|---|---|---|---|---|---|---|
| en->th | full | glossary | +4.4 [+3.6, +5.2] * | +0 [+0, +0] | 59% | <0.001 | 1.000 | 311 |
| en->th | full@anthropic/claude-haiku-5-5 | glossary@anthropic/claude-haiku-5-5 | +5.4 [+4.5, +6.3] * | +0 [+0, +0] | 59% | <0.001 | 1.000 | 311 |
| th->en | full | glossary | +0.5 [+0.0, +1.0] * | +0 [+0, +1] | 25% | 0.048 | 1.000 | 311 |
| th->en | full@anthropic/claude-haiku-5-5 | glossary@anthropic/claude-haiku-5-5 | +0.8 [+0.1, +1.4] * | +3 [+1, +5] * | 25% | 0.048 | 0.039 | 311 |

## Feature contribution (`full` minus `full-minus-<feature>`)

> Add `full-minus-context`, `full-minus-context@anthropic/claude-haiku-5-5`, `full-minus-domain`, `full-minus-domain@anthropic/claude-haiku-5-5`, `full-minus-glossary`, `full-minus-glossary@anthropic/claude-haiku-5-5`, `full-minus-memory`, `full-minus-memory@anthropic/claude-haiku-5-5`, `full-minus-register`, `full-minus-register@anthropic/claude-haiku-5-5` to `--modes` (or run `--ablation`) to measure every feature's contribution.

## Model comparison (`<mode>@<model>` minus `<mode>` on the default model)

| Pair | Mode | vs | Δ chrF | Δ Term acc. (pp) | Δ Forbidden | Δ Avg latency (ms) | Errors (model / default) | p chrF | p Term | Paired N |
|---|---|---|---|---|---|---|---|---|---|---|
| en->th | full@anthropic/claude-haiku-5-5 | full | -3.3 [-4.0, -2.6] * | +0 [+0, +0] | +0 | -357 | 0 / 0 | <0.001 | 1.000 | 311 |
| en->th | glossary@anthropic/claude-haiku-5-5 | glossary | -4.3 [-5.1, -3.5] * | +0 [+0, +0] | +0 | -535 | 0 / 0 | <0.001 | 1.000 | 311 |
| th->en | full@anthropic/claude-haiku-5-5 | full | -0.8 [-1.5, -0.1] * | -2 [-4, -1] * | +0 | -500 | 0 / 0 | 0.029 | 0.015 | 311 |
| th->en | glossary@anthropic/claude-haiku-5-5 | glossary | -1.1 [-1.7, -0.5] * | -4 [-7, -3] * | +0 | -525 | 0 / 0 | <0.001 | <0.001 | 311 |

Each row is the named model minus the default model in the same mode, so a negative Δ chrF is what switching models costs, and comparing rows across modes shows whether glossary and memory narrow the gap. Errored items are excluded.

Δ chrF and Δ Term acc. cells read `difference [95% interval]`, computed on the items both modes translated (Paired N; term accuracy uses only the items with labelled terms). `*` marks a difference with p < 0.05 after Holm correction within each table, language pair and metric. p chrF and p Term are those corrected p-values (paired approximate randomization); raw p-values are in `comparisons.json`.

Translation memory: data/public/v0.2/translation_memory.csv, 118 rows, embedder `hashing-trigram`, limit 3, min score 0.5. Leakage guard: Translation memory entries whose normalized source text occurs in the item's source, or whose normalized target text occurs in the item's reference, are never retrieved.
