# Parlance eval — 2026-11-26T15:22:49+00:00

- Dataset: `data/public/v0.2/test_set.jsonl` (622 items, origin: public, sha256 `0eb34ffc7264`, version `oic-insurance-acts@0.2`)
- LLM: `anthropic/claude-sonnet-5-5` (requested temperature 0.0)
- Prompt template: `translate.v1@8efe4b52`
- Concurrency: 8 model calls at a time; 0 rate-limit retries
- Git: `70a95f9`

| Pair | Mode | N | chrF | Term acc. | TM hit rate | Forbidden | Errors | Numbering failures | Extra text | Avg latency (ms) | Cached input | Cost (USD) | Cost / 1k items (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| en->th | full | 311 | 78.3 | 100% | 59% | 0 | 0 | 1 (0%) | 0 (0%) | 2039 | 0% | 1.2426 | 4.00 |
| en->th | llm[domain+glossary+register+context+memory+summary+defined_terms+window] | 311 | 78.7 | 100% | 59% | 0 | 0 | 0 (0%) | 0 (0%) | 2361 | 33% | 1.5460 | 4.97 |
| th->en | full | 311 | 68.1 | 100% | 25% | 0 | 0 | 0 (0%) | 0 (0%) | 1449 | 0% | 0.7779 | 2.50 |
| th->en | llm[domain+glossary+register+context+memory+summary+defined_terms+window] | 311 | 69.3 | 100% | 25% | 0 | 0 | 0 (0%) | 0 (0%) | 1738 | 32% | 1.1316 | 3.64 |

Term acc. = labelled expected terms rendered with the approved translation (micro-average). TM hit rate = items whose prompt had at least one translation memory example. Forbidden = outputs using a banned variant. Numbering failures = LLM outputs that lost the `[n]` segment numbering (the text is kept but not aligned to segments; weak models do this more). Extra text = outputs much longer than the source needs or with markdown the source does not have (often an added explanation, a repeated sentence or invented content; review them). Cached input = share of input tokens read from the provider's prompt cache (billed at about a tenth). Cost / 1k items = mean cost of a successful item x 1,000; "not priced" = LiteLLM has no price for the model (usual for local models; set PARLANCE_LLM_USD_PER_1K_INPUT_TOKENS/_OUTPUT_TOKENS), and "(configured)" marks a cost from those rates. Quality columns exclude errored items.

## Scores with 95% intervals

| Pair | Mode | chrF | Term acc. | N (chrF / terms) |
|---|---|---|---|---|
| en->th | full | 78.3 [76.9, 79.3] | 100% [100%, 100%] | 311 / 187 |
| en->th | llm[domain+glossary+register+context+memory+summary+defined_terms+window] | 78.7 [77.6, 79.7] | 100% [100%, 100%] | 311 / 187 |
| th->en | full | 68.1 [67.2, 69.0] | 100% [99%, 100%] | 311 / 187 |
| th->en | llm[domain+glossary+register+context+memory+summary+defined_terms+window] | 69.3 [68.3, 70.1] | 100% [99%, 100%] | 311 / 187 |

Each cell reads `score [95% interval]`: a bootstrap over that mode's own successful items, so it shows how precisely one score is measured on this set. To compare modes use the paired differences below, which are tighter.

## Feature contribution (`full` minus `full-minus-<feature>`)

> Add `full-minus-context`, `full-minus-domain`, `full-minus-glossary`, `full-minus-memory`, `full-minus-register` to `--modes` (or run `--ablation`) to measure every feature's contribution.

## Term consistency (same term, same rendering across the document)

| Variant | Pair | Document | Terms in 2+ items | Rendered one way | Share | Distinct renderings (mean) |
|---|---|---|---|---|---|---|
| `full` | en->th | life-act | 34 | 28 | 82% | 1.18 |
| `llm[domain+glossary+register+context+memory+summary+defined_terms+window]` | en->th | life-act | 34 | 29 | 85% | 1.15 |
| `full` | th->en | life-act | 34 | 30 | 88% | 1.12 |
| `llm[domain+glossary+register+context+memory+summary+defined_terms+window]` | th->en | life-act | 34 | 31 | 91% | 1.09 |

Terms = glossary and defined terms found in the source of at least two items of the document. A term is rendered one way when every occurrence uses the same rendering among its approved or pinned target, its forbidden variants and the renderings this run proposed; an output with none of them counts against it. Each public test set is one document per direction, so this covers one document.

## Needs-review flagging

| Mode | Pair | Signals used | Threshold | Flagged | Bad caught | chrF-bad caught | Term-bad caught | Bad among unflagged |
|---|---|---|---|---|---|---|---|---|
| full | en->th | signals | 0.50 | 13/311 (4%) | 1/37 (3%) | 1/37 (3%) | 0/0 (–) | 12% |
| full | en->th | signals | 0.70 | 311/311 (100%) | 37/37 (100%) | 37/37 (100%) | 0/0 (–) | – |
| full | en->th | signals | 0.80 | 311/311 (100%) | 37/37 (100%) | 37/37 (100%) | 0/0 (–) | – |
| full | en->th | signals | 0.85 | 311/311 (100%) | 37/37 (100%) | 37/37 (100%) | 0/0 (–) | – |
| full | en->th | signals | 0.90 | 311/311 (100%) | 37/37 (100%) | 37/37 (100%) | 0/0 (–) | – |
| full | en->th | signals | 0.95 | 311/311 (100%) | 37/37 (100%) | 37/37 (100%) | 0/0 (–) | – |
| full | th->en | signals | 0.50 | 16/311 (5%) | 3/72 (4%) | 2/71 (3%) | 1/1 (100%) | 23% |
| full | th->en | signals | 0.70 | 307/311 (99%) | 71/72 (99%) | 70/71 (99%) | 1/1 (100%) | 25% |
| full | th->en | signals | 0.80 | 309/311 (99%) | 71/72 (99%) | 70/71 (99%) | 1/1 (100%) | 50% |
| full | th->en | signals | 0.85 | 310/311 (100%) | 72/72 (100%) | 71/71 (100%) | 1/1 (100%) | 0% |
| full | th->en | signals | 0.90 | 310/311 (100%) | 72/72 (100%) | 71/71 (100%) | 1/1 (100%) | 0% |
| full | th->en | signals | 0.95 | 311/311 (100%) | 72/72 (100%) | 71/71 (100%) | 1/1 (100%) | – |
| full | all | signals | 0.50 | 29/622 (5%) | 4/109 (4%) | 3/108 (3%) | 1/1 (100%) | 18% |
| full | all | signals | 0.70 | 618/622 (99%) | 108/109 (99%) | 107/108 (99%) | 1/1 (100%) | 25% |
| full | all | signals | 0.80 | 620/622 (100%) | 108/109 (99%) | 107/108 (99%) | 1/1 (100%) | 50% |
| full | all | signals | 0.85 | 621/622 (100%) | 109/109 (100%) | 108/108 (100%) | 1/1 (100%) | 0% |
| full | all | signals | 0.90 | 621/622 (100%) | 109/109 (100%) | 108/108 (100%) | 1/1 (100%) | 0% |
| full | all | signals | 0.95 | 622/622 (100%) | 109/109 (100%) | 108/108 (100%) | 1/1 (100%) | – |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | en->th | signals | 0.50 | 10/311 (3%) | 0/18 (0%) | 0/18 (0%) | 0/0 (–) | 6% |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | en->th | signals | 0.70 | 311/311 (100%) | 18/18 (100%) | 18/18 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | en->th | signals | 0.80 | 311/311 (100%) | 18/18 (100%) | 18/18 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | en->th | signals | 0.85 | 311/311 (100%) | 18/18 (100%) | 18/18 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | en->th | signals | 0.90 | 311/311 (100%) | 18/18 (100%) | 18/18 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | en->th | signals | 0.95 | 311/311 (100%) | 18/18 (100%) | 18/18 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | th->en | signals | 0.50 | 16/311 (5%) | 3/62 (5%) | 2/61 (3%) | 1/1 (100%) | 20% |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | th->en | signals | 0.70 | 307/311 (99%) | 61/62 (98%) | 60/61 (98%) | 1/1 (100%) | 25% |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | th->en | signals | 0.80 | 309/311 (99%) | 61/62 (98%) | 60/61 (98%) | 1/1 (100%) | 50% |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | th->en | signals | 0.85 | 310/311 (100%) | 62/62 (100%) | 61/61 (100%) | 1/1 (100%) | 0% |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | th->en | signals | 0.90 | 310/311 (100%) | 62/62 (100%) | 61/61 (100%) | 1/1 (100%) | 0% |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | th->en | signals | 0.95 | 311/311 (100%) | 62/62 (100%) | 61/61 (100%) | 1/1 (100%) | – |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | all | signals | 0.50 | 26/622 (4%) | 3/80 (4%) | 2/79 (3%) | 1/1 (100%) | 13% |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | all | signals | 0.70 | 618/622 (99%) | 79/80 (99%) | 78/79 (99%) | 1/1 (100%) | 25% |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | all | signals | 0.80 | 620/622 (100%) | 79/80 (99%) | 78/79 (99%) | 1/1 (100%) | 50% |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | all | signals | 0.85 | 621/622 (100%) | 80/80 (100%) | 79/79 (100%) | 1/1 (100%) | 0% |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | all | signals | 0.90 | 621/622 (100%) | 80/80 (100%) | 79/79 (100%) | 1/1 (100%) | 0% |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | all | signals | 0.95 | 622/622 (100%) | 80/80 (100%) | 79/79 (100%) | 1/1 (100%) | – |

Unit: eval item (flagged if any of its segments needs review). Bad = sentence chrF below 60 against the reference (chrF-bad) or a labelled expected term missing or replaced by a forbidden variant (term-bad). A missed glossary term always flags, so term-bad recall is high by construction; chrF-bad is the independent test. Bad among unflagged = share of the items a reviewer would skip that are bad.

Translation memory: data/public/v0.2/translation_memory.csv, 118 rows, embedder `hashing-trigram`, limit 3, min score 0.5. Leakage guard: Translation memory entries whose normalized source text occurs in the item's source, or whose normalized target text occurs in the item's reference, are never retrieved.
