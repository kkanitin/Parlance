# Parlance eval — 2026-11-08T02:50:44+00:00

- Dataset: `data/public/v0.2/test_set.jsonl` (622 items, origin: public, sha256 `0eb34ffc7264`, version `oic-insurance-acts@0.2`)
- LLM: `anthropic/claude-sonnet-5-5` (requested temperature 0.0)
- Also: `ollama_chat/qwen3:8b` at `http://localhost:11434` (`<mode>@` rows)
- Prompt template: `translate.v1@8efe4b52`
- Git: `09ec276`

| Pair | Mode | N | chrF | Term acc. | TM hit rate | Forbidden | Errors | Numbering failures | Avg latency (ms) | Cost (USD) | Cost / 1k items (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| en->th | full | 311 | 78.4 | 100% | 59% | 0 | 0 | 0 (0%) | 2158 | 1.2570 | 4.04 |
| en->th | full@ollama_chat/qwen3:8b | 311 | 61.4 | 98% | 59% | 0 | 0 | 2 (1%) | 2524 | not priced | not priced |
| en->th | glossary | 311 | 73.5 | 100% | – | 0 | 0 | 0 (0%) | 2162 | 0.8315 | 2.67 |
| en->th | glossary@ollama_chat/qwen3:8b | 311 | 54.7 | 97% | – | 0 | 0 | 2 (1%) | 2166 | not priced | not priced |
| en->th | plain | 311 | 74.4 | 92% | – | 0 | 0 | 0 (0%) | 2113 | 0.7681 | 2.47 |
| en->th | plain@ollama_chat/qwen3:8b | 311 | 52.0 | 47% | – | 1 | 0 | 2 (1%) | 2234 | not priced | not priced |
| th->en | full | 311 | 68.0 | 100% | 25% | 0 | 0 | 0 (0%) | 1682 | 0.7868 | 2.53 |
| th->en | full@ollama_chat/qwen3:8b | 311 | 61.5 | 99% | 25% | 0 | 0 | 0 (0%) | 1348 | not priced | not priced |
| th->en | glossary | 311 | 67.7 | 100% | – | 0 | 0 | 0 (0%) | 1675 | 0.5495 | 1.77 |
| th->en | glossary@ollama_chat/qwen3:8b | 311 | 60.4 | 99% | – | 0 | 0 | 0 (0%) | 1178 | not priced | not priced |
| th->en | plain | 311 | 67.1 | 83% | – | 0 | 0 | 0 (0%) | 1656 | 0.5146 | 1.65 |
| th->en | plain@ollama_chat/qwen3:8b | 311 | 58.9 | 77% | – | 0 | 0 | 0 (0%) | 1160 | not priced | not priced |

Term acc. = labelled expected terms rendered with the approved translation (micro-average). TM hit rate = items whose prompt had at least one translation memory example. Forbidden = outputs using a banned variant. Numbering failures = LLM outputs that lost the `[n]` segment numbering (the text is kept but not aligned to segments; weak models do this more). Cost / 1k items = mean cost of a successful item x 1,000; "not priced" = LiteLLM has no price for the model (usual for local models; set PARLANCE_LLM_USD_PER_1K_INPUT_TOKENS/_OUTPUT_TOKENS), and "(configured)" marks a cost from those rates. Quality columns exclude errored items.

## Difference vs `glossary`

| Pair | Mode | vs | Δ chrF | Δ Term acc. (pp) | TM hit rate | p chrF | p Term | Paired N |
|---|---|---|---|---|---|---|---|---|
| en->th | full | glossary | +4.9 [+4.0, +5.8] * | +0 [+0, +0] | 59% | <0.001 | 1.000 | 311 |
| en->th | full@ollama_chat/qwen3:8b | glossary@ollama_chat/qwen3:8b | +6.7 [+5.7, +7.8] * | +1 [-0, +2] | 59% | <0.001 | 0.573 | 311 |
| en->th | plain | glossary | +0.9 [+0.1, +1.7] * | -8 [-11, -6] * | – | 0.028 | <0.001 | 311 |
| en->th | plain@ollama_chat/qwen3:8b | glossary@ollama_chat/qwen3:8b | -2.7 [-3.5, -2.0] * | -50 [-55, -45] * | – | <0.001 | <0.001 | 311 |
| th->en | full | glossary | +0.3 [-0.3, +0.8] | +0 [+0, +0] | 25% | 0.316 | 1.000 | 311 |
| th->en | full@ollama_chat/qwen3:8b | glossary@ollama_chat/qwen3:8b | +1.0 [+0.4, +1.7] * | +0 [-1, +1] | 25% | 0.009 | 1.000 | 311 |
| th->en | plain | glossary | -0.6 [-1.0, -0.2] * | -17 [-21, -13] * | – | 0.009 | <0.001 | 311 |
| th->en | plain@ollama_chat/qwen3:8b | glossary@ollama_chat/qwen3:8b | -1.6 [-2.1, -1.1] * | -22 [-26, -17] * | – | <0.001 | <0.001 | 311 |

## Feature contribution (`full` minus `full-minus-<feature>`)

> Add `full-minus-context`, `full-minus-context@ollama_chat/qwen3:8b`, `full-minus-domain`, `full-minus-domain@ollama_chat/qwen3:8b`, `full-minus-glossary`, `full-minus-glossary@ollama_chat/qwen3:8b`, `full-minus-memory`, `full-minus-memory@ollama_chat/qwen3:8b`, `full-minus-register`, `full-minus-register@ollama_chat/qwen3:8b` to `--modes` (or run `--ablation`) to measure every feature's contribution.

## Model comparison (`<mode>@<model>` minus `<mode>` on the default model)

| Pair | Mode | vs | Δ chrF | Δ Term acc. (pp) | Δ Forbidden | Δ Avg latency (ms) | Errors (model / default) | p chrF | p Term | Paired N |
|---|---|---|---|---|---|---|---|---|---|---|
| en->th | full@ollama_chat/qwen3:8b | full | -17.0 [-18.3, -15.8] * | -2 [-3, -1] * | +0 | +366 | 0 / 0 | <0.001 | 0.032 | 311 |
| en->th | glossary@ollama_chat/qwen3:8b | glossary | -18.9 [-20.1, -17.6] * | -3 [-5, -1] * | +0 | +4 | 0 / 0 | <0.001 | 0.004 | 311 |
| en->th | plain@ollama_chat/qwen3:8b | plain | -22.5 [-23.8, -21.2] * | -45 [-50, -40] * | +1 | +121 | 0 / 0 | <0.001 | <0.001 | 311 |
| th->en | full@ollama_chat/qwen3:8b | full | -6.5 [-7.4, -5.7] * | -1 [-3, -0] | +0 | -334 | 0 / 0 | <0.001 | 0.061 | 311 |
| th->en | glossary@ollama_chat/qwen3:8b | glossary | -7.2 [-8.0, -6.4] * | -1 [-3, -0] | +0 | -496 | 0 / 0 | <0.001 | 0.064 | 311 |
| th->en | plain@ollama_chat/qwen3:8b | plain | -8.2 [-9.0, -7.4] * | -6 [-10, -2] * | +0 | -496 | 0 / 0 | <0.001 | 0.016 | 311 |

Each row is the named model minus the default model in the same mode, so a negative Δ chrF is what switching models costs, and comparing rows across modes shows whether glossary and memory narrow the gap. Errored items are excluded.

Δ chrF and Δ Term acc. cells read `difference [95% interval]`, computed on the items both modes translated (Paired N; term accuracy uses only the items with labelled terms). `*` marks a difference with p < 0.05 after Holm correction within each table, language pair and metric. p chrF and p Term are those corrected p-values (paired approximate randomization); raw p-values are in `comparisons.json`.

Translation memory: data/public/v0.2/translation_memory.csv, 118 rows, embedder `hashing-trigram`, limit 3, min score 0.5. Leakage guard: Translation memory entries whose normalized source text occurs in the item's source, or whose normalized target text occurs in the item's reference, are never retrieved.
