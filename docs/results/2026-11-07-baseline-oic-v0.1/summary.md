# Parlance eval — 2026-11-07T09:42:53+00:00

- Dataset: `data/public/v0.1/test_set.jsonl` (640 items, origin: public, sha256 `667fe01e6be6`, version `oic-insurance-acts@0.1`)
- LLM: `anthropic/claude-sonnet-5-5` (requested temperature 0.0)
- Prompt template: `translate.v1@8efe4b52`
- Git: `5bd13e4`

> **Native review pending for 640 of 640 items.** References and expected terms of those items are not yet confirmed by a native speaker; treat the numbers as preliminary.

| Pair | Mode | N | chrF | Term acc. | TM hit rate | Forbidden | Errors | Avg latency (ms) | Cost (USD) |
|---|---|---|---|---|---|---|---|---|---|
| en->th | full | 320 | 78.4 | 100% | 60% | 0 | 0 | 2164 | 1.3051 |
| en->th | glossary | 320 | 73.8 | 100% | – | 0 | 0 | 2198 | 0.8716 |
| en->th | google | 320 | 62.6 | 80% | – | 0 | 0 | 178 | 1.9655 |
| en->th | plain | 320 | 74.6 | 93% | – | 0 | 0 | 2135 | 0.8092 |
| th->en | full | 320 | 67.6 | 100% | 25% | 0 | 0 | 1676 | 0.8127 |
| th->en | glossary | 320 | 67.3 | 100% | – | 0 | 0 | 1672 | 0.5723 |
| th->en | google | 320 | 61.7 | 87% | – | 0 | 0 | 175 | 1.4809 |
| th->en | plain | 320 | 66.7 | 82% | – | 0 | 0 | 1679 | 0.5381 |

Term acc. = labelled expected terms rendered with the approved translation (micro-average). TM hit rate = items whose prompt had at least one translation memory example. Forbidden = outputs using a banned variant. Quality columns exclude errored items.

## Difference vs `glossary`

| Pair | Mode | Δ chrF | Δ Term acc. (pp) | TM hit rate | p chrF | p Term | Paired N |
|---|---|---|---|---|---|---|---|
| en->th | full | +4.6 [+3.8, +5.5] * | +0 [+0, +0] | 60% | <0.001 | 1.000 | 320 |
| en->th | google | -11.2 [-12.3, -10.0] * | -20 [-24, -16] * | – | <0.001 | <0.001 | 320 |
| en->th | plain | +0.8 [+0.1, +1.5] * | -7 [-10, -5] * | – | 0.029 | <0.001 | 320 |
| th->en | full | +0.3 [-0.2, +0.8] | -0 [-1, +0] | 25% | 0.230 | 1.000 | 320 |
| th->en | google | -5.6 [-6.3, -5.0] * | -13 [-16, -10] * | – | <0.001 | <0.001 | 320 |
| th->en | plain | -0.6 [-1.0, -0.2] * | -18 [-22, -14] * | – | 0.008 | <0.001 | 320 |

## Feature contribution (`full` minus `full-minus-<feature>`)

> Add `full-minus-context`, `full-minus-domain`, `full-minus-glossary`, `full-minus-memory`, `full-minus-register` to `--modes` (or run `--ablation`) to measure every feature's contribution.

Δ chrF and Δ Term acc. cells read `difference [95% interval]`, computed on the items both modes translated (Paired N; term accuracy uses only the items with labelled terms). `*` marks a difference with p < 0.05 after Holm correction within each table, language pair and metric. p chrF and p Term are those corrected p-values (paired approximate randomization); raw p-values are in `comparisons.json`.

Translation memory: data/public/v0.1/translation_memory.csv, 118 rows, embedder `hashing-trigram`, limit 3, min score 0.5. Leakage guard: Translation memory entries whose normalized source text occurs in the item's source, or whose normalized target text occurs in the item's reference, are never retrieved.
