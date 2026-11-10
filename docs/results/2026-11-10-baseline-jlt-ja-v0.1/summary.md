# Parlance eval — 2026-11-10T06:47:30+00:00

- Dataset: `data/public/ja-v0.1/test_set.jsonl` (668 items, origin: public, sha256 `dff64fcd29a0`, version `jlt-insurance-acts@0.1`)
- LLM: `ollama_chat/qwen3:8b` at `http://localhost:11434` (requested temperature 0.0)
- Prompt template: `translate.v1@8efe4b52`
- Concurrency: 1 model calls at a time; 0 rate-limit retries
- Git: `e4e03c8-dirty`

> **Review: unreviewed.** Unreviewed: references are the Ministry of Justice's published (unofficial) English translations of Japanese insurance law, not checked by a native speaker or an LLM; expected terms were labelled automatically from a draft glossary (data/public/ja-v0.1/README.md). Treat the numbers as preliminary.

| Pair | Mode | N | chrF | Term acc. | TM hit rate | Forbidden | Errors | Numbering failures | Extra text | Avg latency (ms) | Cached input | Cost (USD) | Cost / 1k items (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| en->ja | full | 334 | 39.5 | 89% | 71% | 1 | 1 | 0 (0%) | 0 (0%) | 1119 | 0% | not priced | not priced |
| en->ja | glossary | 334 | 32.8 | 90% | – | 0 | 0 | 0 (0%) | 1 (0%) | 1363 | 0% | not priced | not priced |
| en->ja | plain | 334 | 26.6 | 45% | – | 111 | 0 | 0 (0%) | 1 (0%) | 1122 | 0% | not priced | not priced |
| ja->en | full | 334 | 59.2 | 96% | 5% | 0 | 0 | 0 (0%) | 4 (1%) | 718 | 0% | not priced | not priced |
| ja->en | glossary | 334 | 58.8 | 98% | – | 0 | 0 | 0 (0%) | 4 (1%) | 698 | 0% | not priced | not priced |
| ja->en | plain | 334 | 50.9 | 58% | – | 0 | 0 | 0 (0%) | 3 (1%) | 668 | 0% | not priced | not priced |

Term acc. = labelled expected terms rendered with the approved translation (micro-average). TM hit rate = items whose prompt had at least one translation memory example. Forbidden = outputs using a banned variant. Numbering failures = LLM outputs that lost the `[n]` segment numbering (the text is kept but not aligned to segments; weak models do this more). Extra text = outputs much longer than the source needs or with markdown the source does not have (often an added explanation, a repeated sentence or invented content; review them). Cached input = share of input tokens read from the provider's prompt cache (billed at about a tenth). Cost / 1k items = mean cost of a successful item x 1,000; "not priced" = LiteLLM has no price for the model (usual for local models; set PARLANCE_LLM_USD_PER_1K_INPUT_TOKENS/_OUTPUT_TOKENS), and "(configured)" marks a cost from those rates. Quality columns exclude errored items.

## Difference vs `glossary`

| Pair | Mode | Δ chrF | Δ Term acc. (pp) | TM hit rate | p chrF | p Term | Paired N |
|---|---|---|---|---|---|---|---|
| en->ja | full | +6.6 [+5.4, +7.9] * | -1 [-3, +2] | 71% | <0.001 | 0.722 | 333 |
| en->ja | plain | -6.2 [-8.7, -4.4] * | -45 [-49, -42] * | – | <0.001 | <0.001 | 334 |
| ja->en | full | +0.4 [-0.3, +1.1] | -2 [-4, -1] * | 5% | 0.311 | <0.001 | 334 |
| ja->en | plain | -8.0 [-9.1, -7.0] * | -40 [-43, -37] * | – | <0.001 | <0.001 | 334 |

## Feature contribution (`full` minus `full-minus-<feature>`)

> Add `full-minus-context`, `full-minus-domain`, `full-minus-glossary`, `full-minus-memory`, `full-minus-register` to `--modes` (or run `--ablation`) to measure every feature's contribution.

Δ chrF and Δ Term acc. cells read `difference [95% interval]`, computed on the items both modes translated (Paired N; term accuracy uses only the items with labelled terms). `*` marks a difference with p < 0.05 after Holm correction within each table, language pair and metric. p chrF and p Term are those corrected p-values (paired approximate randomization); raw p-values are in `comparisons.json`.

## Needs-review flagging

| Mode | Pair | Signals used | Threshold | Flagged | Bad caught | chrF-bad caught | Term-bad caught | Bad among unflagged |
|---|---|---|---|---|---|---|---|---|
| plain | en->ja | signals | 0.50 | 262/334 (78%) | 262/328 (80%) | 262/328 (80%) | 257/257 (100%) | 92% |
| plain | en->ja | signals | 0.70 | 334/334 (100%) | 328/328 (100%) | 328/328 (100%) | 257/257 (100%) | – |
| plain | en->ja | signals | 0.80 | 334/334 (100%) | 328/328 (100%) | 328/328 (100%) | 257/257 (100%) | – |
| plain | en->ja | signals | 0.85 | 334/334 (100%) | 328/328 (100%) | 328/328 (100%) | 257/257 (100%) | – |
| plain | en->ja | signals | 0.90 | 334/334 (100%) | 328/328 (100%) | 328/328 (100%) | 257/257 (100%) | – |
| plain | en->ja | signals | 0.95 | 334/334 (100%) | 328/328 (100%) | 328/328 (100%) | 257/257 (100%) | – |
| plain | ja->en | signals | 0.50 | 233/334 (70%) | 232/309 (75%) | 209/286 (73%) | 220/220 (100%) | 76% |
| plain | ja->en | signals | 0.70 | 334/334 (100%) | 309/309 (100%) | 286/286 (100%) | 220/220 (100%) | – |
| plain | ja->en | signals | 0.80 | 334/334 (100%) | 309/309 (100%) | 286/286 (100%) | 220/220 (100%) | – |
| plain | ja->en | signals | 0.85 | 334/334 (100%) | 309/309 (100%) | 286/286 (100%) | 220/220 (100%) | – |
| plain | ja->en | signals | 0.90 | 334/334 (100%) | 309/309 (100%) | 286/286 (100%) | 220/220 (100%) | – |
| plain | ja->en | signals | 0.95 | 334/334 (100%) | 309/309 (100%) | 286/286 (100%) | 220/220 (100%) | – |
| plain | all | signals | 0.50 | 495/668 (74%) | 494/637 (78%) | 471/614 (77%) | 477/477 (100%) | 83% |
| plain | all | signals | 0.70 | 668/668 (100%) | 637/637 (100%) | 614/614 (100%) | 477/477 (100%) | – |
| plain | all | signals | 0.80 | 668/668 (100%) | 637/637 (100%) | 614/614 (100%) | 477/477 (100%) | – |
| plain | all | signals | 0.85 | 668/668 (100%) | 637/637 (100%) | 614/614 (100%) | 477/477 (100%) | – |
| plain | all | signals | 0.90 | 668/668 (100%) | 637/637 (100%) | 614/614 (100%) | 477/477 (100%) | – |
| plain | all | signals | 0.95 | 668/668 (100%) | 637/637 (100%) | 614/614 (100%) | 477/477 (100%) | – |
| glossary | en->ja | signals | 0.50 | 77/334 (23%) | 77/312 (25%) | 77/312 (25%) | 67/67 (100%) | 91% |
| glossary | en->ja | signals | 0.70 | 334/334 (100%) | 312/312 (100%) | 312/312 (100%) | 67/67 (100%) | – |
| glossary | en->ja | signals | 0.80 | 334/334 (100%) | 312/312 (100%) | 312/312 (100%) | 67/67 (100%) | – |
| glossary | en->ja | signals | 0.85 | 334/334 (100%) | 312/312 (100%) | 312/312 (100%) | 67/67 (100%) | – |
| glossary | en->ja | signals | 0.90 | 334/334 (100%) | 312/312 (100%) | 312/312 (100%) | 67/67 (100%) | – |
| glossary | en->ja | signals | 0.95 | 334/334 (100%) | 312/312 (100%) | 312/312 (100%) | 67/67 (100%) | – |
| glossary | ja->en | signals | 0.50 | 69/334 (21%) | 36/188 (19%) | 33/185 (18%) | 13/13 (100%) | 57% |
| glossary | ja->en | signals | 0.70 | 334/334 (100%) | 188/188 (100%) | 185/185 (100%) | 13/13 (100%) | – |
| glossary | ja->en | signals | 0.80 | 334/334 (100%) | 188/188 (100%) | 185/185 (100%) | 13/13 (100%) | – |
| glossary | ja->en | signals | 0.85 | 334/334 (100%) | 188/188 (100%) | 185/185 (100%) | 13/13 (100%) | – |
| glossary | ja->en | signals | 0.90 | 334/334 (100%) | 188/188 (100%) | 185/185 (100%) | 13/13 (100%) | – |
| glossary | ja->en | signals | 0.95 | 334/334 (100%) | 188/188 (100%) | 185/185 (100%) | 13/13 (100%) | – |
| glossary | all | signals | 0.50 | 146/668 (22%) | 113/500 (23%) | 110/497 (22%) | 80/80 (100%) | 74% |
| glossary | all | signals | 0.70 | 668/668 (100%) | 500/500 (100%) | 497/497 (100%) | 80/80 (100%) | – |
| glossary | all | signals | 0.80 | 668/668 (100%) | 500/500 (100%) | 497/497 (100%) | 80/80 (100%) | – |
| glossary | all | signals | 0.85 | 668/668 (100%) | 500/500 (100%) | 497/497 (100%) | 80/80 (100%) | – |
| glossary | all | signals | 0.90 | 668/668 (100%) | 500/500 (100%) | 497/497 (100%) | 80/80 (100%) | – |
| glossary | all | signals | 0.95 | 668/668 (100%) | 500/500 (100%) | 497/497 (100%) | 80/80 (100%) | – |
| full | en->ja | signals | 0.50 | 70/333 (21%) | 70/284 (25%) | 68/282 (24%) | 61/61 (100%) | 81% |
| full | en->ja | signals | 0.70 | 330/333 (99%) | 282/284 (99%) | 280/282 (99%) | 61/61 (100%) | 67% |
| full | en->ja | signals | 0.80 | 333/333 (100%) | 284/284 (100%) | 282/282 (100%) | 61/61 (100%) | – |
| full | en->ja | signals | 0.85 | 333/333 (100%) | 284/284 (100%) | 282/282 (100%) | 61/61 (100%) | – |
| full | en->ja | signals | 0.90 | 333/333 (100%) | 284/284 (100%) | 282/282 (100%) | 61/61 (100%) | – |
| full | en->ja | signals | 0.95 | 333/333 (100%) | 284/284 (100%) | 282/282 (100%) | 61/61 (100%) | – |
| full | ja->en | signals | 0.50 | 88/334 (26%) | 51/182 (28%) | 43/174 (25%) | 32/32 (100%) | 53% |
| full | ja->en | signals | 0.70 | 334/334 (100%) | 182/182 (100%) | 174/174 (100%) | 32/32 (100%) | – |
| full | ja->en | signals | 0.80 | 334/334 (100%) | 182/182 (100%) | 174/174 (100%) | 32/32 (100%) | – |
| full | ja->en | signals | 0.85 | 334/334 (100%) | 182/182 (100%) | 174/174 (100%) | 32/32 (100%) | – |
| full | ja->en | signals | 0.90 | 334/334 (100%) | 182/182 (100%) | 174/174 (100%) | 32/32 (100%) | – |
| full | ja->en | signals | 0.95 | 334/334 (100%) | 182/182 (100%) | 174/174 (100%) | 32/32 (100%) | – |
| full | all | signals | 0.50 | 158/667 (24%) | 121/466 (26%) | 111/456 (24%) | 93/93 (100%) | 68% |
| full | all | signals | 0.70 | 664/667 (100%) | 464/466 (100%) | 454/456 (100%) | 93/93 (100%) | 67% |
| full | all | signals | 0.80 | 667/667 (100%) | 466/466 (100%) | 456/456 (100%) | 93/93 (100%) | – |
| full | all | signals | 0.85 | 667/667 (100%) | 466/466 (100%) | 456/456 (100%) | 93/93 (100%) | – |
| full | all | signals | 0.90 | 667/667 (100%) | 466/466 (100%) | 456/456 (100%) | 93/93 (100%) | – |
| full | all | signals | 0.95 | 667/667 (100%) | 466/466 (100%) | 456/456 (100%) | 93/93 (100%) | – |

Unit: eval item (flagged if any of its segments needs review). Bad = sentence chrF below 60 against the reference (chrF-bad) or a labelled expected term missing or replaced by a forbidden variant (term-bad). A missed glossary term always flags, so term-bad recall is high by construction; chrF-bad is the independent test. Bad among unflagged = share of the items a reviewer would skip that are bad.

Translation memory: data/public/ja-v0.1/translation_memory.csv, 782 rows, embedder `hashing-trigram`, limit 3, min score 0.5. Leakage guard: Translation memory entries whose normalized source text occurs in the item's source, or whose normalized target text occurs in the item's reference, are never retrieved.
