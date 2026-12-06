# Parlance eval — 2026-12-06T02:27:21+00:00

- Dataset: `data/public/v0.3/test_set.tuning.jsonl` (100 items, origin: public, sha256 `dd5caa261058`, version `oic-insurance-acts@0.3`)
- **Tuning set**: 100 of the 622 items in `test_set.jsonl` (seed 20261127). Use the full set for published numbers.
- LLM: `anthropic/claude-sonnet-5-5` (requested temperature 0.0)
- Also: `ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M` at `http://localhost:11434` (`<mode>@` rows)
- Prompt template: `translate.v1@8efe4b52`
- Concurrency: 1 model calls at a time; 0 rate-limit retries
- Git: `c8deb09`

| Pair | Mode | N | chrF | Term acc. | TM hit rate | Forbidden | Errors | Numbering failures | Extra text | Avg latency (ms) | Cached input | Cost (USD) | Cost / 1k items (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| en->th | full@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | 50 | 65.2 | 98% | 58% | 0 | 0 | 1 (2%) | 0 (0%) | 4101 | 0% | not priced | not priced |
| en->th | plain@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | 50 | 58.3 | 73% | – | 0 | 0 | 2 (4%) | 0 (0%) | 3990 | 0% | not priced | not priced |
| th->en | full@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | 50 | 63.4 | 97% | 26% | 0 | 0 | 0 (0%) | 1 (2%) | 1554 | 0% | not priced | not priced |
| th->en | plain@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | 50 | 60.7 | 70% | – | 0 | 0 | 1 (2%) | 0 (0%) | 1575 | 0% | not priced | not priced |

Term acc. = labelled expected terms rendered with the approved translation (micro-average). TM hit rate = items whose prompt had at least one translation memory example. Forbidden = outputs using a banned variant. Numbering failures = LLM outputs that lost the `[n]` segment numbering (the text is kept but not aligned to segments; weak models do this more). Extra text = outputs much longer than the source needs or with markdown the source does not have (often an added explanation, a repeated sentence or invented content; review them). Cached input = share of input tokens read from the provider's prompt cache (billed at about a tenth). Cost / 1k items = mean cost of a successful item x 1,000; "not priced" = LiteLLM has no price for the model (usual for local models; set PARLANCE_LLM_USD_PER_1K_INPUT_TOKENS/_OUTPUT_TOKENS), and "(configured)" marks a cost from those rates. Quality columns exclude errored items.

## Scores with 95% intervals

| Pair | Mode | chrF | Term acc. | N (chrF / terms) |
|---|---|---|---|---|
| en->th | full@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | 65.2 [62.5, 68.0] | 98% [95%, 100%] | 50 / 44 |
| en->th | plain@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | 58.3 [56.0, 60.7] | 73% [67%, 79%] | 50 / 44 |
| th->en | full@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | 63.4 [60.5, 65.9] | 97% [94%, 99%] | 50 / 44 |
| th->en | plain@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | 60.7 [58.1, 63.0] | 70% [63%, 77%] | 50 / 44 |

Each cell reads `score [95% interval]`: a bootstrap over that mode's own successful items, so it shows how precisely one score is measured on this set. To compare modes use the paired differences below, which are tighter.

## Feature contribution (`full` minus `full-minus-<feature>`)

> Add `full-minus-context@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M`, `full-minus-domain@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M`, `full-minus-glossary@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M`, `full-minus-memory@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M`, `full-minus-register@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M` to `--modes` (or run `--ablation`) to measure every feature's contribution.

## Term consistency (same term, same rendering across the document)

| Variant | Pair | Document | Terms in 2+ items | Rendered one way | Share | Distinct renderings (mean) |
|---|---|---|---|---|---|---|
| `full@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M` | en->th | life-act | 25 | 25 | 100% | 1.00 |
| `plain@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M` | en->th | life-act | 25 | 12 | 48% | 1.24 |
| `full@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M` | th->en | life-act | 35 | 33 | 94% | 1.03 |
| `plain@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M` | th->en | life-act | 35 | 13 | 37% | 1.49 |

Terms = glossary and defined terms found in the source of at least two items of the document. A term is rendered one way when every occurrence uses the same rendering among its approved or pinned target, its forbidden variants and the renderings this run proposed; an output with none of them counts against it. Each public test set is one document per direction, so this covers one document.

## Needs-review flagging

| Mode | Pair | Signals used | Threshold | Flagged | Bad caught | chrF-bad caught | Term-bad caught | Bad among unflagged |
|---|---|---|---|---|---|---|---|---|
| plain@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | en->th | signals | 0.50 | 27/50 (54%) | 26/42 (62%) | 16/32 (50%) | 24/24 (100%) | 70% |
| plain@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | en->th | signals | 0.70 | 50/50 (100%) | 42/42 (100%) | 32/32 (100%) | 24/24 (100%) | – |
| plain@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | en->th | signals | 0.80 | 50/50 (100%) | 42/42 (100%) | 32/32 (100%) | 24/24 (100%) | – |
| plain@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | en->th | signals | 0.85 | 50/50 (100%) | 42/42 (100%) | 32/32 (100%) | 24/24 (100%) | – |
| plain@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | en->th | signals | 0.90 | 50/50 (100%) | 42/42 (100%) | 32/32 (100%) | 24/24 (100%) | – |
| plain@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | en->th | signals | 0.95 | 50/50 (100%) | 42/42 (100%) | 32/32 (100%) | 24/24 (100%) | – |
| plain@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | th->en | signals | 0.50 | 31/50 (62%) | 31/41 (76%) | 19/29 (66%) | 29/29 (100%) | 53% |
| plain@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | th->en | signals | 0.70 | 50/50 (100%) | 41/41 (100%) | 29/29 (100%) | 29/29 (100%) | – |
| plain@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | th->en | signals | 0.80 | 50/50 (100%) | 41/41 (100%) | 29/29 (100%) | 29/29 (100%) | – |
| plain@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | th->en | signals | 0.85 | 50/50 (100%) | 41/41 (100%) | 29/29 (100%) | 29/29 (100%) | – |
| plain@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | th->en | signals | 0.90 | 50/50 (100%) | 41/41 (100%) | 29/29 (100%) | 29/29 (100%) | – |
| plain@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | th->en | signals | 0.95 | 50/50 (100%) | 41/41 (100%) | 29/29 (100%) | 29/29 (100%) | – |
| plain@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | all | signals | 0.50 | 58/100 (58%) | 57/83 (69%) | 35/61 (57%) | 53/53 (100%) | 62% |
| plain@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | all | signals | 0.70 | 100/100 (100%) | 83/83 (100%) | 61/61 (100%) | 53/53 (100%) | – |
| plain@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | all | signals | 0.80 | 100/100 (100%) | 83/83 (100%) | 61/61 (100%) | 53/53 (100%) | – |
| plain@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | all | signals | 0.85 | 100/100 (100%) | 83/83 (100%) | 61/61 (100%) | 53/53 (100%) | – |
| plain@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | all | signals | 0.90 | 100/100 (100%) | 83/83 (100%) | 61/61 (100%) | 53/53 (100%) | – |
| plain@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | all | signals | 0.95 | 100/100 (100%) | 83/83 (100%) | 61/61 (100%) | 53/53 (100%) | – |
| full@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | en->th | signals | 0.50 | 6/50 (12%) | 3/18 (17%) | 1/16 (6%) | 2/2 (100%) | 34% |
| full@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | en->th | signals | 0.70 | 50/50 (100%) | 18/18 (100%) | 16/16 (100%) | 2/2 (100%) | – |
| full@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | en->th | signals | 0.80 | 50/50 (100%) | 18/18 (100%) | 16/16 (100%) | 2/2 (100%) | – |
| full@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | en->th | signals | 0.85 | 50/50 (100%) | 18/18 (100%) | 16/16 (100%) | 2/2 (100%) | – |
| full@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | en->th | signals | 0.90 | 50/50 (100%) | 18/18 (100%) | 16/16 (100%) | 2/2 (100%) | – |
| full@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | en->th | signals | 0.95 | 50/50 (100%) | 18/18 (100%) | 16/16 (100%) | 2/2 (100%) | – |
| full@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | th->en | signals | 0.50 | 8/50 (16%) | 7/25 (28%) | 4/22 (18%) | 5/5 (100%) | 43% |
| full@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | th->en | signals | 0.70 | 49/50 (98%) | 25/25 (100%) | 22/22 (100%) | 5/5 (100%) | 0% |
| full@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | th->en | signals | 0.80 | 49/50 (98%) | 25/25 (100%) | 22/22 (100%) | 5/5 (100%) | 0% |
| full@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | th->en | signals | 0.85 | 49/50 (98%) | 25/25 (100%) | 22/22 (100%) | 5/5 (100%) | 0% |
| full@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | th->en | signals | 0.90 | 49/50 (98%) | 25/25 (100%) | 22/22 (100%) | 5/5 (100%) | 0% |
| full@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | th->en | signals | 0.95 | 50/50 (100%) | 25/25 (100%) | 22/22 (100%) | 5/5 (100%) | – |
| full@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | all | signals | 0.50 | 14/100 (14%) | 10/43 (23%) | 5/38 (13%) | 7/7 (100%) | 38% |
| full@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | all | signals | 0.70 | 99/100 (99%) | 43/43 (100%) | 38/38 (100%) | 7/7 (100%) | 0% |
| full@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | all | signals | 0.80 | 99/100 (99%) | 43/43 (100%) | 38/38 (100%) | 7/7 (100%) | 0% |
| full@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | all | signals | 0.85 | 99/100 (99%) | 43/43 (100%) | 38/38 (100%) | 7/7 (100%) | 0% |
| full@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | all | signals | 0.90 | 99/100 (99%) | 43/43 (100%) | 38/38 (100%) | 7/7 (100%) | 0% |
| full@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | all | signals | 0.95 | 100/100 (100%) | 43/43 (100%) | 38/38 (100%) | 7/7 (100%) | – |

Unit: eval item (flagged if any of its segments needs review). Bad = sentence chrF below 60 against the reference (chrF-bad) or a labelled expected term missing or replaced by a forbidden variant (term-bad). A missed glossary term always flags, so term-bad recall is high by construction; chrF-bad is the independent test. Bad among unflagged = share of the items a reviewer would skip that are bad.

Translation memory: data/public/v0.3/translation_memory.csv, 118 rows, embedder `hashing-trigram`, limit 3, min score 0.5. Leakage guard: Translation memory entries whose normalized source text occurs in the item's source, or whose normalized target text occurs in the item's reference, are never retrieved.
