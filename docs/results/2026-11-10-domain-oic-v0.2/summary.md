# Parlance eval — 2026-11-10T10:54:47+00:00

- Dataset: `data/public/v0.2/test_set.jsonl` (622 items, origin: public, sha256 `0eb34ffc7264`, version `oic-insurance-acts@0.2`)
- LLM: `anthropic/claude-sonnet-5-5` (requested temperature 0.0)
- Prompt template: `translate.v1@8efe4b52`
- Concurrency: 8 model calls at a time; 0 rate-limit retries
- Git: `98703ba-dirty`

| Pair | Mode | N | chrF | Term acc. | TM hit rate | Forbidden | Errors | Numbering failures | Extra text | Avg latency (ms) | Cached input | Cost (USD) | Cost / 1k items (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| en->th | full | 311 | 78.6 | 100% | 59% | 0 | 0 | 0 (0%) | 0 (0%) | 2080 | 0% | 1.2413 | 3.99 |
| en->th | full-no-domain | 311 | 75.3 | 93% | 0% | 0 | 0 | 0 (0%) | 0 (0%) | 2152 | 0% | 0.8631 | 2.78 |
| en->th | plain | 311 | 74.6 | 92% | – | 0 | 0 | 0 (0%) | 1 (0%) | 2088 | 0% | 0.7668 | 2.47 |
| th->en | full | 311 | 68.1 | 100% | 25% | 0 | 0 | 0 (0%) | 0 (0%) | 1585 | 0% | 0.7788 | 2.50 |
| th->en | full-no-domain | 311 | 67.1 | 84% | 0% | 0 | 0 | 0 (0%) | 0 (0%) | 1954 | 0% | 0.6562 | 2.11 |
| th->en | plain | 311 | 67.2 | 83% | – | 0 | 0 | 0 (0%) | 0 (0%) | 1562 | 0% | 0.5167 | 1.66 |

Term acc. = labelled expected terms rendered with the approved translation (micro-average). TM hit rate = items whose prompt had at least one translation memory example. Forbidden = outputs using a banned variant. Numbering failures = LLM outputs that lost the `[n]` segment numbering (the text is kept but not aligned to segments; weak models do this more). Extra text = outputs much longer than the source needs or with markdown the source does not have (often an added explanation, a repeated sentence or invented content; review them). Cached input = share of input tokens read from the provider's prompt cache (billed at about a tenth). Cost / 1k items = mean cost of a successful item x 1,000; "not priced" = LiteLLM has no price for the model (usual for local models; set PARLANCE_LLM_USD_PER_1K_INPUT_TOKENS/_OUTPUT_TOKENS), and "(configured)" marks a cost from those rates. Quality columns exclude errored items.

## Scores with 95% intervals

| Pair | Mode | chrF | Term acc. | N (chrF / terms) |
|---|---|---|---|---|
| en->th | full | 78.6 [77.5, 79.6] | 100% [100%, 100%] | 311 / 187 |
| en->th | full-no-domain | 75.3 [74.2, 76.5] | 93% [90%, 95%] | 311 / 187 |
| en->th | plain | 74.6 [73.5, 75.7] | 92% [89%, 94%] | 311 / 187 |
| th->en | full | 68.1 [67.1, 69.0] | 100% [99%, 100%] | 311 / 187 |
| th->en | full-no-domain | 67.1 [66.2, 68.0] | 84% [80%, 87%] | 311 / 187 |
| th->en | plain | 67.2 [66.3, 68.1] | 83% [79%, 87%] | 311 / 187 |

Each cell reads `score [95% interval]`: a bootstrap over that mode's own successful items, so it shows how precisely one score is measured on this set. To compare modes use the paired differences below, which are tighter.

## Feature contribution (`full` minus `full-minus-<feature>`)

> Add `full-minus-context`, `full-minus-domain`, `full-minus-glossary`, `full-minus-memory`, `full-minus-register` to `--modes` (or run `--ablation`) to measure every feature's contribution.

## Domain (`<mode>` minus `<mode>-no-domain`)

| Pair | Mode | vs | Δ chrF | Δ Term acc. (pp) | Δ Forbidden | p chrF | p Term | Paired N |
|---|---|---|---|---|---|---|---|---|
| en->th | full | full-no-domain | +3.3 [+2.6, +4.0] * | +7 [+5, +10] * | +0 | <0.001 | <0.001 | 311 |
| th->en | full | full-no-domain | +1.0 [+0.4, +1.5] * | +16 [+13, +19] * | +0 | <0.001 | <0.001 | 311 |

`-no-domain` sends every request with no domain: no glossary terms or translation memory in the prompt and neutral register wording. Term accuracy is still scored against the item's own domain glossary. Errored items are excluded.

Δ chrF and Δ Term acc. cells read `difference [95% interval]`, computed on the items both modes translated (Paired N; term accuracy uses only the items with labelled terms). `*` marks a difference with p < 0.05 after Holm correction within each table, language pair and metric. p chrF and p Term are those corrected p-values (paired approximate randomization); raw p-values are in `comparisons.json`.

## Needs-review flagging

| Mode | Pair | Signals used | Threshold | Flagged | Bad caught | chrF-bad caught | Term-bad caught | Bad among unflagged |
|---|---|---|---|---|---|---|---|---|
| plain | en->th | signals | 0.50 | 40/311 (13%) | 33/74 (45%) | 4/45 (9%) | 32/32 (100%) | 15% |
| plain | en->th | signals | 0.70 | 311/311 (100%) | 74/74 (100%) | 45/45 (100%) | 32/32 (100%) | – |
| plain | en->th | signals | 0.80 | 311/311 (100%) | 74/74 (100%) | 45/45 (100%) | 32/32 (100%) | – |
| plain | en->th | signals | 0.85 | 311/311 (100%) | 74/74 (100%) | 45/45 (100%) | 32/32 (100%) | – |
| plain | en->th | signals | 0.90 | 311/311 (100%) | 74/74 (100%) | 45/45 (100%) | 32/32 (100%) | – |
| plain | en->th | signals | 0.95 | 311/311 (100%) | 74/74 (100%) | 45/45 (100%) | 32/32 (100%) | – |
| plain | th->en | signals | 0.50 | 76/311 (24%) | 63/129 (49%) | 13/79 (16%) | 59/59 (100%) | 28% |
| plain | th->en | signals | 0.70 | 311/311 (100%) | 129/129 (100%) | 79/79 (100%) | 59/59 (100%) | – |
| plain | th->en | signals | 0.80 | 311/311 (100%) | 129/129 (100%) | 79/79 (100%) | 59/59 (100%) | – |
| plain | th->en | signals | 0.85 | 311/311 (100%) | 129/129 (100%) | 79/79 (100%) | 59/59 (100%) | – |
| plain | th->en | signals | 0.90 | 311/311 (100%) | 129/129 (100%) | 79/79 (100%) | 59/59 (100%) | – |
| plain | th->en | signals | 0.95 | 311/311 (100%) | 129/129 (100%) | 79/79 (100%) | 59/59 (100%) | – |
| plain | all | signals | 0.50 | 116/622 (19%) | 96/203 (47%) | 17/124 (14%) | 91/91 (100%) | 21% |
| plain | all | signals | 0.70 | 622/622 (100%) | 203/203 (100%) | 124/124 (100%) | 91/91 (100%) | – |
| plain | all | signals | 0.80 | 622/622 (100%) | 203/203 (100%) | 124/124 (100%) | 91/91 (100%) | – |
| plain | all | signals | 0.85 | 622/622 (100%) | 203/203 (100%) | 124/124 (100%) | 91/91 (100%) | – |
| plain | all | signals | 0.90 | 622/622 (100%) | 203/203 (100%) | 124/124 (100%) | 91/91 (100%) | – |
| plain | all | signals | 0.95 | 622/622 (100%) | 203/203 (100%) | 124/124 (100%) | 91/91 (100%) | – |
| full | en->th | signals | 0.50 | 7/311 (2%) | 0/37 (0%) | 0/37 (0%) | 0/0 (–) | 12% |
| full | en->th | signals | 0.70 | 311/311 (100%) | 37/37 (100%) | 37/37 (100%) | 0/0 (–) | – |
| full | en->th | signals | 0.80 | 311/311 (100%) | 37/37 (100%) | 37/37 (100%) | 0/0 (–) | – |
| full | en->th | signals | 0.85 | 311/311 (100%) | 37/37 (100%) | 37/37 (100%) | 0/0 (–) | – |
| full | en->th | signals | 0.90 | 311/311 (100%) | 37/37 (100%) | 37/37 (100%) | 0/0 (–) | – |
| full | en->th | signals | 0.95 | 311/311 (100%) | 37/37 (100%) | 37/37 (100%) | 0/0 (–) | – |
| full | th->en | signals | 0.50 | 17/311 (5%) | 2/76 (3%) | 1/75 (1%) | 1/1 (100%) | 25% |
| full | th->en | signals | 0.70 | 307/311 (99%) | 75/76 (99%) | 74/75 (99%) | 1/1 (100%) | 25% |
| full | th->en | signals | 0.80 | 309/311 (99%) | 75/76 (99%) | 74/75 (99%) | 1/1 (100%) | 50% |
| full | th->en | signals | 0.85 | 310/311 (100%) | 76/76 (100%) | 75/75 (100%) | 1/1 (100%) | 0% |
| full | th->en | signals | 0.90 | 310/311 (100%) | 76/76 (100%) | 75/75 (100%) | 1/1 (100%) | 0% |
| full | th->en | signals | 0.95 | 311/311 (100%) | 76/76 (100%) | 75/75 (100%) | 1/1 (100%) | – |
| full | all | signals | 0.50 | 24/622 (4%) | 2/113 (2%) | 1/112 (1%) | 1/1 (100%) | 19% |
| full | all | signals | 0.70 | 618/622 (99%) | 112/113 (99%) | 111/112 (99%) | 1/1 (100%) | 25% |
| full | all | signals | 0.80 | 620/622 (100%) | 112/113 (99%) | 111/112 (99%) | 1/1 (100%) | 50% |
| full | all | signals | 0.85 | 621/622 (100%) | 113/113 (100%) | 112/112 (100%) | 1/1 (100%) | 0% |
| full | all | signals | 0.90 | 621/622 (100%) | 113/113 (100%) | 112/112 (100%) | 1/1 (100%) | 0% |
| full | all | signals | 0.95 | 622/622 (100%) | 113/113 (100%) | 112/112 (100%) | 1/1 (100%) | – |
| full-no-domain | en->th | signals | 0.50 | 0/311 (0%) | 0/60 (0%) | 0/33 (0%) | 0/28 (0%) | 19% |
| full-no-domain | en->th | signals | 0.70 | 311/311 (100%) | 60/60 (100%) | 33/33 (100%) | 28/28 (100%) | – |
| full-no-domain | en->th | signals | 0.80 | 311/311 (100%) | 60/60 (100%) | 33/33 (100%) | 28/28 (100%) | – |
| full-no-domain | en->th | signals | 0.85 | 311/311 (100%) | 60/60 (100%) | 33/33 (100%) | 28/28 (100%) | – |
| full-no-domain | en->th | signals | 0.90 | 311/311 (100%) | 60/60 (100%) | 33/33 (100%) | 28/28 (100%) | – |
| full-no-domain | en->th | signals | 0.95 | 311/311 (100%) | 60/60 (100%) | 33/33 (100%) | 28/28 (100%) | – |
| full-no-domain | th->en | signals | 0.50 | 0/311 (0%) | 0/128 (0%) | 0/78 (0%) | 0/57 (0%) | 41% |
| full-no-domain | th->en | signals | 0.70 | 311/311 (100%) | 128/128 (100%) | 78/78 (100%) | 57/57 (100%) | – |
| full-no-domain | th->en | signals | 0.80 | 311/311 (100%) | 128/128 (100%) | 78/78 (100%) | 57/57 (100%) | – |
| full-no-domain | th->en | signals | 0.85 | 311/311 (100%) | 128/128 (100%) | 78/78 (100%) | 57/57 (100%) | – |
| full-no-domain | th->en | signals | 0.90 | 311/311 (100%) | 128/128 (100%) | 78/78 (100%) | 57/57 (100%) | – |
| full-no-domain | th->en | signals | 0.95 | 311/311 (100%) | 128/128 (100%) | 78/78 (100%) | 57/57 (100%) | – |
| full-no-domain | all | signals | 0.50 | 0/622 (0%) | 0/188 (0%) | 0/111 (0%) | 0/85 (0%) | 30% |
| full-no-domain | all | signals | 0.70 | 622/622 (100%) | 188/188 (100%) | 111/111 (100%) | 85/85 (100%) | – |
| full-no-domain | all | signals | 0.80 | 622/622 (100%) | 188/188 (100%) | 111/111 (100%) | 85/85 (100%) | – |
| full-no-domain | all | signals | 0.85 | 622/622 (100%) | 188/188 (100%) | 111/111 (100%) | 85/85 (100%) | – |
| full-no-domain | all | signals | 0.90 | 622/622 (100%) | 188/188 (100%) | 111/111 (100%) | 85/85 (100%) | – |
| full-no-domain | all | signals | 0.95 | 622/622 (100%) | 188/188 (100%) | 111/111 (100%) | 85/85 (100%) | – |

Unit: eval item (flagged if any of its segments needs review). Bad = sentence chrF below 60 against the reference (chrF-bad) or a labelled expected term missing or replaced by a forbidden variant (term-bad). A missed glossary term always flags, so term-bad recall is high by construction; chrF-bad is the independent test. Bad among unflagged = share of the items a reviewer would skip that are bad.

Translation memory: data/public/v0.2/translation_memory.csv, 118 rows, embedder `hashing-trigram`, limit 3, min score 0.5. Leakage guard: Translation memory entries whose normalized source text occurs in the item's source, or whose normalized target text occurs in the item's reference, are never retrieved.
