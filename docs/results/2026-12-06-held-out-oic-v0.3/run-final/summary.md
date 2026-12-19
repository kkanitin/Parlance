# Parlance eval — 2026-12-06T07:22:10+00:00

- Dataset: `data/public/v0.3/test_set.held_out.jsonl` (50 items, origin: public, sha256 `7ad96ace5576`, version `oic-insurance-acts@0.3`)
- **Held-out set**: 50 of the 622 items in `test_set.jsonl` (seed 20261127); checked only at milestones, never during tuning. Use the full set for published numbers.
- LLM: `anthropic/claude-sonnet-5-5` (requested temperature 0.0)
- Prompt template: `translate.v1@8efe4b52`
- Concurrency: 8 model calls at a time; 0 rate-limit retries
- Git: `3b22be8`

| Pair | Mode | N | chrF | Term acc. | TM hit rate | Forbidden | Errors | Numbering failures | Extra text | Avg latency (ms) | Cached input | Cost (USD) | Cost / 1k items (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| en->th | llm[domain+glossary+register+context+memory+stable_prefix] | 25 | 75.0 | 89% | 60% | 0 | 0 | 0 (0%) | 0 (0%) | 2565 | 0% | 0.1012 | 4.05 |
| th->en | llm[domain+glossary+register+context+memory+stable_prefix] | 25 | 70.1 | 97% | 0% | 0 | 0 | 0 (0%) | 0 (0%) | 2013 | 0% | 0.0681 | 2.72 |

Term acc. = labelled expected terms rendered with the approved translation (micro-average). TM hit rate = items whose prompt had at least one translation memory example. Forbidden = outputs using a banned variant. Numbering failures = LLM outputs that lost the `[n]` segment numbering (the text is kept but not aligned to segments; weak models do this more). Extra text = outputs much longer than the source needs or with markdown the source does not have (often an added explanation, a repeated sentence or invented content; review them). Cached input = share of input tokens read from the provider's prompt cache (billed at about a tenth). Cost / 1k items = mean cost of a successful item x 1,000; "not priced" = LiteLLM has no price for the model (usual for local models; set PARLANCE_LLM_USD_PER_1K_INPUT_TOKENS/_OUTPUT_TOKENS), and "(configured)" marks a cost from those rates. Quality columns exclude errored items.

## Scores with 95% intervals

| Pair | Mode | chrF | Term acc. | N (chrF / terms) |
|---|---|---|---|---|
| en->th | llm[domain+glossary+register+context+memory+stable_prefix] | 75.0 [70.9, 78.5] | 89% [77%, 97%] | 25 / 22 |
| th->en | llm[domain+glossary+register+context+memory+stable_prefix] | 70.1 [66.5, 72.7] | 97% [93%, 100%] | 25 / 22 |

Each cell reads `score [95% interval]`: a bootstrap over that mode's own successful items, so it shows how precisely one score is measured on this set. To compare modes use the paired differences below, which are tighter.

## Term consistency (same term, same rendering across the document)

| Variant | Pair | Document | Terms in 2+ items | Rendered one way | Share | Distinct renderings (mean) |
|---|---|---|---|---|---|---|
| `llm[domain+glossary+register+context+memory+stable_prefix]` | en->th | life-act | 11 | 9 | 82% | 1.18 |
| `llm[domain+glossary+register+context+memory+stable_prefix]` | th->en | life-act | 22 | 20 | 91% | 1.09 |

Terms = glossary and defined terms found in the source of at least two items of the document. A term is rendered one way when every occurrence uses the same rendering among its approved or pinned target, its forbidden variants and the renderings this run proposed; an output with none of them counts against it. Each public test set is one document per direction, so this covers one document.

## Needs-review flagging

| Mode | Pair | Signals used | Threshold | Flagged | Bad caught | chrF-bad caught | Term-bad caught | Bad among unflagged |
|---|---|---|---|---|---|---|---|---|
| llm[domain+glossary+register+context+memory+stable_prefix] | en->th | signals | 0.50 | 11/25 (44%) | 5/8 (62%) | 0/3 (0%) | 5/5 (100%) | 21% |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->th | signals | 0.70 | 25/25 (100%) | 8/8 (100%) | 3/3 (100%) | 5/5 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->th | signals | 0.80 | 25/25 (100%) | 8/8 (100%) | 3/3 (100%) | 5/5 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->th | signals | 0.85 | 25/25 (100%) | 8/8 (100%) | 3/3 (100%) | 5/5 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->th | signals | 0.90 | 25/25 (100%) | 8/8 (100%) | 3/3 (100%) | 5/5 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->th | signals | 0.95 | 25/25 (100%) | 8/8 (100%) | 3/3 (100%) | 5/5 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | th->en | signals | 0.50 | 5/25 (20%) | 3/9 (33%) | 1/6 (17%) | 2/3 (67%) | 30% |
| llm[domain+glossary+register+context+memory+stable_prefix] | th->en | signals | 0.70 | 25/25 (100%) | 9/9 (100%) | 6/6 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | th->en | signals | 0.80 | 25/25 (100%) | 9/9 (100%) | 6/6 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | th->en | signals | 0.85 | 25/25 (100%) | 9/9 (100%) | 6/6 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | th->en | signals | 0.90 | 25/25 (100%) | 9/9 (100%) | 6/6 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | th->en | signals | 0.95 | 25/25 (100%) | 9/9 (100%) | 6/6 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.50 | 16/50 (32%) | 8/17 (47%) | 1/9 (11%) | 7/8 (88%) | 26% |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.70 | 50/50 (100%) | 17/17 (100%) | 9/9 (100%) | 8/8 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.80 | 50/50 (100%) | 17/17 (100%) | 9/9 (100%) | 8/8 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.85 | 50/50 (100%) | 17/17 (100%) | 9/9 (100%) | 8/8 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.90 | 50/50 (100%) | 17/17 (100%) | 9/9 (100%) | 8/8 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.95 | 50/50 (100%) | 17/17 (100%) | 9/9 (100%) | 8/8 (100%) | – |

Unit: eval item (flagged if any of its segments needs review). Bad = sentence chrF below 60 against the reference (chrF-bad) or a labelled expected term missing or replaced by a forbidden variant (term-bad). A missed glossary term always flags, so term-bad recall is high by construction; chrF-bad is the independent test. Bad among unflagged = share of the items a reviewer would skip that are bad.

Translation memory: data/public/v0.3/translation_memory.csv, 118 rows, embedder `hashing-trigram`, limit 3, min score 0.5. Leakage guard: Translation memory entries whose normalized source text occurs in the item's source, or whose normalized target text occurs in the item's reference, are never retrieved.
