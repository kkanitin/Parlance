# Parlance eval — 2026-12-06T03:02:25+00:00

- Dataset: `data/public/v0.3/test_set.tuning.jsonl` (100 items, origin: public, sha256 `dd5caa261058`, version `oic-insurance-acts@0.3`)
- **Tuning set**: 100 of the 622 items in `test_set.jsonl` (seed 20261127). Use the full set for published numbers.
- LLM: `anthropic/claude-sonnet-5-5` (requested temperature 0.0)
- Prompt template: `translate.v1@8efe4b52`
- Concurrency: 8 model calls at a time; 0 rate-limit retries
- Git: `c45c0b5`

| Pair | Mode | N | chrF | Term acc. | TM hit rate | Forbidden | Errors | Numbering failures | Extra text | Avg latency (ms) | Cached input | Cost (USD) | Cost / 1k items (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| en->th | full | 50 | 77.3 | 97% | 58% | 0 | 0 | 0 (0%) | 0 (0%) | 2389 | 0% | 0.2174 | 4.35 |
| th->en | full | 50 | 70.2 | 99% | 26% | 0 | 0 | 0 (0%) | 0 (0%) | 1833 | 0% | 0.1477 | 2.95 |

Term acc. = labelled expected terms rendered with the approved translation (micro-average). TM hit rate = items whose prompt had at least one translation memory example. Forbidden = outputs using a banned variant. Numbering failures = LLM outputs that lost the `[n]` segment numbering (the text is kept but not aligned to segments; weak models do this more). Extra text = outputs much longer than the source needs or with markdown the source does not have (often an added explanation, a repeated sentence or invented content; review them). Cached input = share of input tokens read from the provider's prompt cache (billed at about a tenth). Cost / 1k items = mean cost of a successful item x 1,000; "not priced" = LiteLLM has no price for the model (usual for local models; set PARLANCE_LLM_USD_PER_1K_INPUT_TOKENS/_OUTPUT_TOKENS), and "(configured)" marks a cost from those rates. Quality columns exclude errored items.

## Scores with 95% intervals

| Pair | Mode | chrF | Term acc. | N (chrF / terms) |
|---|---|---|---|---|
| en->th | full | 77.3 [74.9, 79.9] | 97% [94%, 99%] | 50 / 44 |
| th->en | full | 70.2 [68.1, 72.1] | 99% [98%, 100%] | 50 / 44 |

Each cell reads `score [95% interval]`: a bootstrap over that mode's own successful items, so it shows how precisely one score is measured on this set. To compare modes use the paired differences below, which are tighter.

## Feature contribution (`full` minus `full-minus-<feature>`)

> Add `full-minus-context`, `full-minus-domain`, `full-minus-glossary`, `full-minus-memory`, `full-minus-register` to `--modes` (or run `--ablation`) to measure every feature's contribution.

## Term consistency (same term, same rendering across the document)

| Variant | Pair | Document | Terms in 2+ items | Rendered one way | Share | Distinct renderings (mean) |
|---|---|---|---|---|---|---|
| `full` | en->th | life-act | 25 | 24 | 96% | 1.04 |
| `full` | th->en | life-act | 35 | 35 | 100% | 1.00 |

Terms = glossary and defined terms found in the source of at least two items of the document. A term is rendered one way when every occurrence uses the same rendering among its approved or pinned target, its forbidden variants and the renderings this run proposed; an output with none of them counts against it. Each public test set is one document per direction, so this covers one document.

## Needs-review flagging

| Mode | Pair | Signals used | Threshold | Flagged | Bad caught | chrF-bad caught | Term-bad caught | Bad among unflagged |
|---|---|---|---|---|---|---|---|---|
| full | en->th | signals | 0.50 | 10/50 (20%) | 5/11 (45%) | 1/7 (14%) | 4/4 (100%) | 15% |
| full | en->th | signals | 0.70 | 50/50 (100%) | 11/11 (100%) | 7/7 (100%) | 4/4 (100%) | – |
| full | en->th | signals | 0.80 | 50/50 (100%) | 11/11 (100%) | 7/7 (100%) | 4/4 (100%) | – |
| full | en->th | signals | 0.85 | 50/50 (100%) | 11/11 (100%) | 7/7 (100%) | 4/4 (100%) | – |
| full | en->th | signals | 0.90 | 50/50 (100%) | 11/11 (100%) | 7/7 (100%) | 4/4 (100%) | – |
| full | en->th | signals | 0.95 | 50/50 (100%) | 11/11 (100%) | 7/7 (100%) | 4/4 (100%) | – |
| full | th->en | signals | 0.50 | 5/50 (10%) | 3/11 (27%) | 1/9 (11%) | 2/2 (100%) | 18% |
| full | th->en | signals | 0.70 | 49/50 (98%) | 11/11 (100%) | 9/9 (100%) | 2/2 (100%) | 0% |
| full | th->en | signals | 0.80 | 49/50 (98%) | 11/11 (100%) | 9/9 (100%) | 2/2 (100%) | 0% |
| full | th->en | signals | 0.85 | 49/50 (98%) | 11/11 (100%) | 9/9 (100%) | 2/2 (100%) | 0% |
| full | th->en | signals | 0.90 | 49/50 (98%) | 11/11 (100%) | 9/9 (100%) | 2/2 (100%) | 0% |
| full | th->en | signals | 0.95 | 50/50 (100%) | 11/11 (100%) | 9/9 (100%) | 2/2 (100%) | – |
| full | all | signals | 0.50 | 15/100 (15%) | 8/22 (36%) | 2/16 (12%) | 6/6 (100%) | 16% |
| full | all | signals | 0.70 | 99/100 (99%) | 22/22 (100%) | 16/16 (100%) | 6/6 (100%) | 0% |
| full | all | signals | 0.80 | 99/100 (99%) | 22/22 (100%) | 16/16 (100%) | 6/6 (100%) | 0% |
| full | all | signals | 0.85 | 99/100 (99%) | 22/22 (100%) | 16/16 (100%) | 6/6 (100%) | 0% |
| full | all | signals | 0.90 | 99/100 (99%) | 22/22 (100%) | 16/16 (100%) | 6/6 (100%) | 0% |
| full | all | signals | 0.95 | 100/100 (100%) | 22/22 (100%) | 16/16 (100%) | 6/6 (100%) | – |

Unit: eval item (flagged if any of its segments needs review). Bad = sentence chrF below 60 against the reference (chrF-bad) or a labelled expected term missing or replaced by a forbidden variant (term-bad). A missed glossary term always flags, so term-bad recall is high by construction; chrF-bad is the independent test. Bad among unflagged = share of the items a reviewer would skip that are bad.

Translation memory: data/public/v0.3/translation_memory.csv, 118 rows, embedder `hashing-trigram`, limit 3, min score 0.5. Leakage guard: Translation memory entries whose normalized source text occurs in the item's source, or whose normalized target text occurs in the item's reference, are never retrieved.
