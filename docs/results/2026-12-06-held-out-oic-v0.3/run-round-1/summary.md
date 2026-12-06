# Parlance eval — 2026-12-06T07:21:50+00:00

- Dataset: `data/public/v0.3/test_set.held_out.jsonl` (50 items, origin: public, sha256 `7ad96ace5576`, version `oic-insurance-acts@0.3`)
- **Held-out set**: 50 of the 622 items in `test_set.jsonl` (seed 20261127); checked only at milestones, never during tuning. Use the full set for published numbers.
- LLM: `anthropic/claude-sonnet-5-5` (requested temperature 0.0)
- Prompt template: `translate.v1@8efe4b52`
- Concurrency: 8 model calls at a time; 0 rate-limit retries
- Git: `3b22be8`

| Pair | Mode | N | chrF | Term acc. | TM hit rate | Forbidden | Errors | Numbering failures | Extra text | Avg latency (ms) | Cached input | Cost (USD) | Cost / 1k items (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| en->th | full | 25 | 73.5 | 89% | 60% | 0 | 0 | 0 (0%) | 0 (0%) | 2387 | 0% | 0.0984 | 3.94 |
| th->en | full | 25 | 69.8 | 97% | 28% | 0 | 0 | 0 (0%) | 0 (0%) | 1787 | 0% | 0.0670 | 2.68 |

Term acc. = labelled expected terms rendered with the approved translation (micro-average). TM hit rate = items whose prompt had at least one translation memory example. Forbidden = outputs using a banned variant. Numbering failures = LLM outputs that lost the `[n]` segment numbering (the text is kept but not aligned to segments; weak models do this more). Extra text = outputs much longer than the source needs or with markdown the source does not have (often an added explanation, a repeated sentence or invented content; review them). Cached input = share of input tokens read from the provider's prompt cache (billed at about a tenth). Cost / 1k items = mean cost of a successful item x 1,000; "not priced" = LiteLLM has no price for the model (usual for local models; set PARLANCE_LLM_USD_PER_1K_INPUT_TOKENS/_OUTPUT_TOKENS), and "(configured)" marks a cost from those rates. Quality columns exclude errored items.

## Scores with 95% intervals

| Pair | Mode | chrF | Term acc. | N (chrF / terms) |
|---|---|---|---|---|
| en->th | full | 73.5 [69.6, 77.0] | 89% [77%, 97%] | 25 / 22 |
| th->en | full | 69.8 [65.7, 73.1] | 97% [93%, 100%] | 25 / 22 |

Each cell reads `score [95% interval]`: a bootstrap over that mode's own successful items, so it shows how precisely one score is measured on this set. To compare modes use the paired differences below, which are tighter.

## Feature contribution (`full` minus `full-minus-<feature>`)

> Add `full-minus-context`, `full-minus-domain`, `full-minus-glossary`, `full-minus-memory`, `full-minus-register` to `--modes` (or run `--ablation`) to measure every feature's contribution.

## Term consistency (same term, same rendering across the document)

| Variant | Pair | Document | Terms in 2+ items | Rendered one way | Share | Distinct renderings (mean) |
|---|---|---|---|---|---|---|
| `full` | en->th | life-act | 11 | 9 | 82% | 1.18 |
| `full` | th->en | life-act | 22 | 20 | 91% | 1.09 |

Terms = glossary and defined terms found in the source of at least two items of the document. A term is rendered one way when every occurrence uses the same rendering among its approved or pinned target, its forbidden variants and the renderings this run proposed; an output with none of them counts against it. Each public test set is one document per direction, so this covers one document.

## Needs-review flagging

| Mode | Pair | Signals used | Threshold | Flagged | Bad caught | chrF-bad caught | Term-bad caught | Bad among unflagged |
|---|---|---|---|---|---|---|---|---|
| full | en->th | signals | 0.50 | 10/25 (40%) | 5/11 (45%) | 0/6 (0%) | 5/5 (100%) | 40% |
| full | en->th | signals | 0.70 | 25/25 (100%) | 11/11 (100%) | 6/6 (100%) | 5/5 (100%) | – |
| full | en->th | signals | 0.80 | 25/25 (100%) | 11/11 (100%) | 6/6 (100%) | 5/5 (100%) | – |
| full | en->th | signals | 0.85 | 25/25 (100%) | 11/11 (100%) | 6/6 (100%) | 5/5 (100%) | – |
| full | en->th | signals | 0.90 | 25/25 (100%) | 11/11 (100%) | 6/6 (100%) | 5/5 (100%) | – |
| full | en->th | signals | 0.95 | 25/25 (100%) | 11/11 (100%) | 6/6 (100%) | 5/5 (100%) | – |
| full | th->en | signals | 0.50 | 5/25 (20%) | 3/8 (38%) | 1/5 (20%) | 2/3 (67%) | 25% |
| full | th->en | signals | 0.70 | 25/25 (100%) | 8/8 (100%) | 5/5 (100%) | 3/3 (100%) | – |
| full | th->en | signals | 0.80 | 25/25 (100%) | 8/8 (100%) | 5/5 (100%) | 3/3 (100%) | – |
| full | th->en | signals | 0.85 | 25/25 (100%) | 8/8 (100%) | 5/5 (100%) | 3/3 (100%) | – |
| full | th->en | signals | 0.90 | 25/25 (100%) | 8/8 (100%) | 5/5 (100%) | 3/3 (100%) | – |
| full | th->en | signals | 0.95 | 25/25 (100%) | 8/8 (100%) | 5/5 (100%) | 3/3 (100%) | – |
| full | all | signals | 0.50 | 15/50 (30%) | 8/19 (42%) | 1/11 (9%) | 7/8 (88%) | 31% |
| full | all | signals | 0.70 | 50/50 (100%) | 19/19 (100%) | 11/11 (100%) | 8/8 (100%) | – |
| full | all | signals | 0.80 | 50/50 (100%) | 19/19 (100%) | 11/11 (100%) | 8/8 (100%) | – |
| full | all | signals | 0.85 | 50/50 (100%) | 19/19 (100%) | 11/11 (100%) | 8/8 (100%) | – |
| full | all | signals | 0.90 | 50/50 (100%) | 19/19 (100%) | 11/11 (100%) | 8/8 (100%) | – |
| full | all | signals | 0.95 | 50/50 (100%) | 19/19 (100%) | 11/11 (100%) | 8/8 (100%) | – |

Unit: eval item (flagged if any of its segments needs review). Bad = sentence chrF below 60 against the reference (chrF-bad) or a labelled expected term missing or replaced by a forbidden variant (term-bad). A missed glossary term always flags, so term-bad recall is high by construction; chrF-bad is the independent test. Bad among unflagged = share of the items a reviewer would skip that are bad.

Translation memory: data/public/v0.3/translation_memory.csv, 118 rows, embedder `hashing-trigram`, limit 3, min score 0.5. Leakage guard: Translation memory entries whose normalized source text occurs in the item's source, or whose normalized target text occurs in the item's reference, are never retrieved.
