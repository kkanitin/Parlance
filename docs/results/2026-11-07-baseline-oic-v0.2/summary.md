# Parlance eval — 2026-11-07T14:00:11+00:00

- Dataset: `data/public/v0.2/test_set.jsonl` (622 items, origin: public, sha256 `0eb34ffc7264`, version `oic-insurance-acts@0.2`)
- LLM: `anthropic/claude-sonnet-5-5` (requested temperature 0.0)
- Prompt template: `translate.v1@8efe4b52`
- Git: `58f8786`

| Pair | Mode | N | chrF | Term acc. | TM hit rate | Forbidden | Errors | Avg latency (ms) | Cost (USD) |
|---|---|---|---|---|---|---|---|---|---|
| en->th | full | 311 | 78.4 | 100% | 59% | 0 | 0 | 2229 | 1.2493 |
| en->th | glossary | 311 | 73.2 | 100% | – | 0 | 0 | 2249 | 0.8532 |
| en->th | google | 311 | 62.7 | 80% | – | 0 | 0 | 173 | 1.8657 |
| en->th | plain | 311 | 74.8 | 92% | – | 0 | 0 | 2207 | 0.7661 |
| th->en | full | 311 | 67.9 | 100% | 25% | 0 | 0 | 1758 | 0.7805 |
| th->en | glossary | 311 | 67.8 | 100% | – | 0 | 0 | 1725 | 0.5522 |
| th->en | google | 311 | 61.9 | 87% | – | 0 | 0 | 184 | 1.4114 |
| th->en | plain | 311 | 67.2 | 83% | – | 0 | 0 | 1694 | 0.5147 |

Term acc. = labelled expected terms rendered with the approved translation (micro-average). TM hit rate = items whose prompt had at least one translation memory example. Forbidden = outputs using a banned variant. Quality columns exclude errored items.

## Difference vs `glossary`

| Pair | Mode | Δ chrF | Δ Term acc. (pp) | TM hit rate | p chrF | p Term | Paired N |
|---|---|---|---|---|---|---|---|
| en->th | full | +5.2 [+4.3, +6.0] * | +0 [+0, +0] | 59% | <0.001 | 1.000 | 311 |
| en->th | google | -10.6 [-11.8, -9.4] * | -20 [-24, -16] * | – | <0.001 | <0.001 | 311 |
| en->th | plain | +1.5 [+0.7, +2.4] * | -8 [-11, -6] * | – | <0.001 | <0.001 | 311 |
| th->en | full | +0.1 [-0.4, +0.7] | -0 [-1, +0] | 25% | 0.702 | 1.000 | 311 |
| th->en | google | -5.9 [-6.6, -5.1] * | -13 [-16, -10] * | – | <0.001 | <0.001 | 311 |
| th->en | plain | -0.6 [-1.0, -0.2] * | -17 [-21, -13] * | – | 0.011 | <0.001 | 311 |

## Feature contribution (`full` minus `full-minus-<feature>`)

> Add `full-minus-context`, `full-minus-domain`, `full-minus-glossary`, `full-minus-memory`, `full-minus-register` to `--modes` (or run `--ablation`) to measure every feature's contribution.

Δ chrF and Δ Term acc. cells read `difference [95% interval]`, computed on the items both modes translated (Paired N; term accuracy uses only the items with labelled terms). `*` marks a difference with p < 0.05 after Holm correction within each table, language pair and metric. p chrF and p Term are those corrected p-values (paired approximate randomization); raw p-values are in `comparisons.json`.

Translation memory: data/public/v0.2/translation_memory.csv, 118 rows, embedder `hashing-trigram`, limit 3, min score 0.5. Leakage guard: Translation memory entries whose normalized source text occurs in the item's source, or whose normalized target text occurs in the item's reference, are never retrieved.
