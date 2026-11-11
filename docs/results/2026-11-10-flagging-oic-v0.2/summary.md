# Parlance eval — 2026-11-10T01:55:44+00:00

- Dataset: `data/public/v0.2/test_set.jsonl` (622 items, origin: public, sha256 `0eb34ffc7264`, version `oic-insurance-acts@0.2`)
- LLM: `anthropic/claude-sonnet-5-5` (requested temperature 0.0)
- Prompt template: `translate.v1@8efe4b52`
- Concurrency: 8 model calls at a time; 0 rate-limit retries
- Git: `20a4002-dirty`

| Pair | Mode | N | chrF | Term acc. | TM hit rate | Forbidden | Errors | Numbering failures | Extra text | Avg latency (ms) | Cached input | Cost (USD) | Cost / 1k items (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| en->th | full | 311 | 78.2 | 100% | 59% | 0 | 0 | 0 (0%) | 1 (0%) | 2109 | 0% | 1.3270 | 4.27 |
| th->en | full | 311 | 68.1 | 100% | 25% | 0 | 0 | 0 (0%) | 1 (0%) | 2057 | 0% | 0.8748 | 2.81 |

Term acc. = labelled expected terms rendered with the approved translation (micro-average). TM hit rate = items whose prompt had at least one translation memory example. Forbidden = outputs using a banned variant. Numbering failures = LLM outputs that lost the `[n]` segment numbering (the text is kept but not aligned to segments; weak models do this more). Extra text = outputs much longer than the source needs or with markdown the source does not have (often an added explanation, a repeated sentence or invented content; review them). Cached input = share of input tokens read from the provider's prompt cache (billed at about a tenth). Cost / 1k items = mean cost of a successful item x 1,000; "not priced" = LiteLLM has no price for the model (usual for local models; set PARLANCE_LLM_USD_PER_1K_INPUT_TOKENS/_OUTPUT_TOKENS), and "(configured)" marks a cost from those rates. Quality columns exclude errored items.

## Feature contribution (`full` minus `full-minus-<feature>`)

> Add `full-minus-context`, `full-minus-domain`, `full-minus-glossary`, `full-minus-memory`, `full-minus-register` to `--modes` (or run `--ablation`) to measure every feature's contribution.

## Needs-review flagging

| Mode | Pair | Signals used | Threshold | Flagged | Bad caught | chrF-bad caught | Term-bad caught | Bad among unflagged |
|---|---|---|---|---|---|---|---|---|
| full | en->th | signals | 0.50 | 8/311 (3%) | 1/39 (3%) | 1/39 (3%) | 0/0 (–) | 13% |
| full | en->th | signals | 0.70 | 311/311 (100%) | 39/39 (100%) | 39/39 (100%) | 0/0 (–) | – |
| full | en->th | signals | 0.80 | 311/311 (100%) | 39/39 (100%) | 39/39 (100%) | 0/0 (–) | – |
| full | en->th | signals | 0.85 | 311/311 (100%) | 39/39 (100%) | 39/39 (100%) | 0/0 (–) | – |
| full | en->th | signals | 0.90 | 311/311 (100%) | 39/39 (100%) | 39/39 (100%) | 0/0 (–) | – |
| full | en->th | signals | 0.95 | 311/311 (100%) | 39/39 (100%) | 39/39 (100%) | 0/0 (–) | – |
| full | th->en | signals | 0.50 | 17/311 (5%) | 3/81 (4%) | 2/80 (2%) | 1/1 (100%) | 27% |
| full | th->en | signals | 0.70 | 307/311 (99%) | 80/81 (99%) | 79/80 (99%) | 1/1 (100%) | 25% |
| full | th->en | signals | 0.80 | 309/311 (99%) | 80/81 (99%) | 79/80 (99%) | 1/1 (100%) | 50% |
| full | th->en | signals | 0.85 | 310/311 (100%) | 81/81 (100%) | 80/80 (100%) | 1/1 (100%) | 0% |
| full | th->en | signals | 0.90 | 310/311 (100%) | 81/81 (100%) | 80/80 (100%) | 1/1 (100%) | 0% |
| full | th->en | signals | 0.95 | 311/311 (100%) | 81/81 (100%) | 80/80 (100%) | 1/1 (100%) | – |
| full | all | signals | 0.50 | 25/622 (4%) | 4/120 (3%) | 3/119 (3%) | 1/1 (100%) | 19% |
| full | all | signals | 0.70 | 618/622 (99%) | 119/120 (99%) | 118/119 (99%) | 1/1 (100%) | 25% |
| full | all | signals | 0.80 | 620/622 (100%) | 119/120 (99%) | 118/119 (99%) | 1/1 (100%) | 50% |
| full | all | signals | 0.85 | 621/622 (100%) | 120/120 (100%) | 119/119 (100%) | 1/1 (100%) | 0% |
| full | all | signals | 0.90 | 621/622 (100%) | 120/120 (100%) | 119/119 (100%) | 1/1 (100%) | 0% |
| full | all | signals | 0.95 | 622/622 (100%) | 120/120 (100%) | 119/119 (100%) | 1/1 (100%) | – |
| full | en->th | signals + quality estimate | 0.50 | 14/311 (5%) | 3/39 (8%) | 3/39 (8%) | 0/0 (–) | 12% |
| full | en->th | signals + quality estimate | 0.70 | 24/311 (8%) | 3/39 (8%) | 3/39 (8%) | 0/0 (–) | 13% |
| full | en->th | signals + quality estimate | 0.80 | 32/311 (10%) | 3/39 (8%) | 3/39 (8%) | 0/0 (–) | 13% |
| full | en->th | signals + quality estimate | 0.85 | 45/311 (14%) | 4/39 (10%) | 4/39 (10%) | 0/0 (–) | 13% |
| full | en->th | signals + quality estimate | 0.90 | 99/311 (32%) | 9/39 (23%) | 9/39 (23%) | 0/0 (–) | 14% |
| full | en->th | signals + quality estimate | 0.95 | 260/311 (84%) | 27/39 (69%) | 27/39 (69%) | 0/0 (–) | 24% |
| full | th->en | signals + quality estimate | 0.50 | 21/311 (7%) | 3/81 (4%) | 2/80 (2%) | 1/1 (100%) | 27% |
| full | th->en | signals + quality estimate | 0.70 | 37/311 (12%) | 7/81 (9%) | 6/80 (8%) | 1/1 (100%) | 27% |
| full | th->en | signals + quality estimate | 0.80 | 70/311 (23%) | 23/81 (28%) | 22/80 (28%) | 1/1 (100%) | 24% |
| full | th->en | signals + quality estimate | 0.85 | 105/311 (34%) | 35/81 (43%) | 34/80 (42%) | 1/1 (100%) | 22% |
| full | th->en | signals + quality estimate | 0.90 | 178/311 (57%) | 52/81 (64%) | 51/80 (64%) | 1/1 (100%) | 22% |
| full | th->en | signals + quality estimate | 0.95 | 285/311 (92%) | 76/81 (94%) | 75/80 (94%) | 1/1 (100%) | 19% |
| full | all | signals + quality estimate | 0.50 | 35/622 (6%) | 6/120 (5%) | 5/119 (4%) | 1/1 (100%) | 19% |
| full | all | signals + quality estimate | 0.70 | 61/622 (10%) | 10/120 (8%) | 9/119 (8%) | 1/1 (100%) | 20% |
| full | all | signals + quality estimate | 0.80 | 102/622 (16%) | 26/120 (22%) | 25/119 (21%) | 1/1 (100%) | 18% |
| full | all | signals + quality estimate | 0.85 | 150/622 (24%) | 39/120 (32%) | 38/119 (32%) | 1/1 (100%) | 17% |
| full | all | signals + quality estimate | 0.90 | 277/622 (45%) | 61/120 (51%) | 60/119 (50%) | 1/1 (100%) | 17% |
| full | all | signals + quality estimate | 0.95 | 545/622 (88%) | 103/120 (86%) | 102/119 (86%) | 1/1 (100%) | 22% |

Unit: eval item (flagged if any of its segments needs review). Bad = sentence chrF below 60 against the reference (chrF-bad) or a labelled expected term missing or replaced by a forbidden variant (term-bad). A missed glossary term always flags, so term-bad recall is high by construction; chrF-bad is the independent test. Bad among unflagged = share of the items a reviewer would skip that are bad.

Quality estimate present for 1179 of 1179 translated segments in `full`; a segment without one counts as having no signal.

Translation memory: data/public/v0.2/translation_memory.csv, 118 rows, embedder `hashing-trigram`, limit 3, min score 0.5. Leakage guard: Translation memory entries whose normalized source text occurs in the item's source, or whose normalized target text occurs in the item's reference, are never retrieved.
