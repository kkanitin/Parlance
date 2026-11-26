# Parlance eval — 2026-11-26T11:21:53+00:00

- Dataset: `data/public/v0.2/test_set.jsonl` (622 items, origin: public, sha256 `0eb34ffc7264`, version `oic-insurance-acts@0.2`)
- LLM: `anthropic/claude-sonnet-5-5` (requested temperature 0.0)
- Prompt template: `translate.v1@8efe4b52`
- Concurrency: 8 model calls at a time; 0 rate-limit retries
- Git: `4190723`

| Pair | Mode | N | chrF | Term acc. | TM hit rate | Forbidden | Errors | Numbering failures | Extra text | Avg latency (ms) | Cached input | Cost (USD) | Cost / 1k items (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| en->th | full | 311 | 78.5 | 100% | 59% | 0 | 0 | 0 (0%) | 1 (0%) | 2103 | 0% | 1.3272 | 4.27 |
| en->th | llm[domain+glossary+register+context+memory+refine] | 311 | 78.3 | 100% | 59% | 0 | 0 | 1 (0%) | 0 (0%) | 2899 | 0% | 1.9641 | 6.32 |
| th->en | full | 311 | 68.2 | 100% | 25% | 0 | 0 | 0 (0%) | 0 (0%) | 1529 | 0% | 0.8733 | 2.81 |
| th->en | llm[domain+glossary+register+context+memory+refine] | 311 | 68.4 | 100% | 25% | 0 | 0 | 0 (0%) | 0 (0%) | 2693 | 0% | 1.7746 | 5.71 |

Term acc. = labelled expected terms rendered with the approved translation (micro-average). TM hit rate = items whose prompt had at least one translation memory example. Forbidden = outputs using a banned variant. Numbering failures = LLM outputs that lost the `[n]` segment numbering (the text is kept but not aligned to segments; weak models do this more). Extra text = outputs much longer than the source needs or with markdown the source does not have (often an added explanation, a repeated sentence or invented content; review them). Cached input = share of input tokens read from the provider's prompt cache (billed at about a tenth). Cost / 1k items = mean cost of a successful item x 1,000; "not priced" = LiteLLM has no price for the model (usual for local models; set PARLANCE_LLM_USD_PER_1K_INPUT_TOKENS/_OUTPUT_TOKENS), and "(configured)" marks a cost from those rates. Quality columns exclude errored items.

## Scores with 95% intervals

| Pair | Mode | chrF | Term acc. | N (chrF / terms) |
|---|---|---|---|---|
| en->th | full | 78.5 [77.2, 79.5] | 100% [100%, 100%] | 311 / 187 |
| en->th | llm[domain+glossary+register+context+memory+refine] | 78.3 [77.0, 79.5] | 100% [100%, 100%] | 311 / 187 |
| th->en | full | 68.2 [67.2, 69.1] | 100% [99%, 100%] | 311 / 187 |
| th->en | llm[domain+glossary+register+context+memory+refine] | 68.4 [67.5, 69.3] | 100% [99%, 100%] | 311 / 187 |

Each cell reads `score [95% interval]`: a bootstrap over that mode's own successful items, so it shows how precisely one score is measured on this set. To compare modes use the paired differences below, which are tighter.

## Feature contribution (`full` minus `full-minus-<feature>`)

> Add `full-minus-context`, `full-minus-domain`, `full-minus-glossary`, `full-minus-memory`, `full-minus-register` to `--modes` (or run `--ablation`) to measure every feature's contribution.

## Comparisons (variant minus `vs`)

| Pair | Variant | vs | Δ chrF | Δ Term acc. (pp) | Δ Forbidden | Δ Cost / segment (USD) | Δ Avg latency / segment (ms) | Errors (variant / vs) | p chrF | p Term | Paired N |
|---|---|---|---|---|---|---|---|---|---|---|---|
| en->th | llm[domain+glossary+register+context+memory+refine] | full | -0.1 [-0.7, +0.4] | +0 [+0, +0] | +0 | +0.00122 | +473 | 0 / 0 | 0.782 | 1.000 | 311 |
| th->en | llm[domain+glossary+register+context+memory+refine] | full | +0.2 [-0.1, +0.6] | +0 [+0, +0] | +0 | +0.00138 | +553 | 0 / 0 | 0.243 | 1.000 | 311 |

Pairs from `--compare A:B`, plus each `refine` variant against the same features without `refine`. Δ Cost and Δ Avg latency are per segment, over each variant's own successful items as in the main table (latency is model time: draft, critic and refine calls, not the quality estimate; cost covers every call, the quality estimate included); a positive value is what the variant adds. Errored items are excluded.

## Refine pass (MQM critique, then fix the flagged spans)

| Pair | Variant | Items | Segments | Sent to critic | Errors (accuracy / terminology / fluency / style) | Severity (minor / major / critical) | Segments changed | Fallbacks | Needs review (draft → final) |
|---|---|---|---|---|---|---|---|---|---|
| en->th | llm[domain+glossary+register+context+memory+refine] | 311 | 524 | 65 | 12 / 2 / 5 / 0 | 13 / 5 / 1 | 17 (3%) | 1 | 68 (13%) → 59 (11%) |
| th->en | llm[domain+glossary+register+context+memory+refine] | 311 | 655 | 132 | 23 / 1 / 12 / 1 | 26 / 10 / 1 | 29 (4%) | 0 | 132 (20%) → 116 (18%) |

Sent to critic = segments critiqued. Errors and Severity count the critic's kept annotations. Segments changed = drafts the refiner replaced. Fallbacks = items where the pass kept the draft (critique failed or unusable, refine failed or lost the numbering, or the draft lost its own). Needs review: the draft's count is known only with scope `needs_review`, which decides the draft first; without a quality estimate every segment without a hard rule has the no-signal confidence (0.5), below the default threshold, so both counts are near 100% and say little.

Δ chrF and Δ Term acc. cells read `difference [95% interval]`, computed on the items both modes translated (Paired N; term accuracy uses only the items with labelled terms). `*` marks a difference with p < 0.05 after Holm correction within each table, language pair and metric. p chrF and p Term are those corrected p-values (paired approximate randomization); raw p-values are in `comparisons.json`.

## Needs-review flagging

| Mode | Pair | Signals used | Threshold | Flagged | Bad caught | chrF-bad caught | Term-bad caught | Bad among unflagged |
|---|---|---|---|---|---|---|---|---|
| full | en->th | signals | 0.50 | 12/311 (4%) | 1/38 (3%) | 1/38 (3%) | 0/0 (–) | 12% |
| full | en->th | signals | 0.70 | 311/311 (100%) | 38/38 (100%) | 38/38 (100%) | 0/0 (–) | – |
| full | en->th | signals | 0.80 | 311/311 (100%) | 38/38 (100%) | 38/38 (100%) | 0/0 (–) | – |
| full | en->th | signals | 0.85 | 311/311 (100%) | 38/38 (100%) | 38/38 (100%) | 0/0 (–) | – |
| full | en->th | signals | 0.90 | 311/311 (100%) | 38/38 (100%) | 38/38 (100%) | 0/0 (–) | – |
| full | en->th | signals | 0.95 | 311/311 (100%) | 38/38 (100%) | 38/38 (100%) | 0/0 (–) | – |
| full | th->en | signals | 0.50 | 16/311 (5%) | 4/82 (5%) | 3/81 (4%) | 1/1 (100%) | 26% |
| full | th->en | signals | 0.70 | 307/311 (99%) | 80/82 (98%) | 79/81 (98%) | 1/1 (100%) | 50% |
| full | th->en | signals | 0.80 | 309/311 (99%) | 81/82 (99%) | 80/81 (99%) | 1/1 (100%) | 50% |
| full | th->en | signals | 0.85 | 310/311 (100%) | 82/82 (100%) | 81/81 (100%) | 1/1 (100%) | 0% |
| full | th->en | signals | 0.90 | 310/311 (100%) | 82/82 (100%) | 81/81 (100%) | 1/1 (100%) | 0% |
| full | th->en | signals | 0.95 | 311/311 (100%) | 82/82 (100%) | 81/81 (100%) | 1/1 (100%) | – |
| full | all | signals | 0.50 | 28/622 (5%) | 5/120 (4%) | 4/119 (3%) | 1/1 (100%) | 19% |
| full | all | signals | 0.70 | 618/622 (99%) | 118/120 (98%) | 117/119 (98%) | 1/1 (100%) | 50% |
| full | all | signals | 0.80 | 620/622 (100%) | 119/120 (99%) | 118/119 (99%) | 1/1 (100%) | 50% |
| full | all | signals | 0.85 | 621/622 (100%) | 120/120 (100%) | 119/119 (100%) | 1/1 (100%) | 0% |
| full | all | signals | 0.90 | 621/622 (100%) | 120/120 (100%) | 119/119 (100%) | 1/1 (100%) | 0% |
| full | all | signals | 0.95 | 622/622 (100%) | 120/120 (100%) | 119/119 (100%) | 1/1 (100%) | – |
| full | en->th | signals + quality estimate | 0.50 | 15/311 (5%) | 2/38 (5%) | 2/38 (5%) | 0/0 (–) | 12% |
| full | en->th | signals + quality estimate | 0.70 | 21/311 (7%) | 3/38 (8%) | 3/38 (8%) | 0/0 (–) | 12% |
| full | en->th | signals + quality estimate | 0.80 | 41/311 (13%) | 5/38 (13%) | 5/38 (13%) | 0/0 (–) | 12% |
| full | en->th | signals + quality estimate | 0.85 | 62/311 (20%) | 8/38 (21%) | 8/38 (21%) | 0/0 (–) | 12% |
| full | en->th | signals + quality estimate | 0.90 | 111/311 (36%) | 13/38 (34%) | 13/38 (34%) | 0/0 (–) | 12% |
| full | en->th | signals + quality estimate | 0.95 | 263/311 (85%) | 27/38 (71%) | 27/38 (71%) | 0/0 (–) | 23% |
| full | th->en | signals + quality estimate | 0.50 | 21/311 (7%) | 4/82 (5%) | 3/81 (4%) | 1/1 (100%) | 27% |
| full | th->en | signals + quality estimate | 0.70 | 46/311 (15%) | 10/82 (12%) | 9/81 (11%) | 1/1 (100%) | 27% |
| full | th->en | signals + quality estimate | 0.80 | 81/311 (26%) | 21/82 (26%) | 20/81 (25%) | 1/1 (100%) | 27% |
| full | th->en | signals + quality estimate | 0.85 | 120/311 (39%) | 33/82 (40%) | 32/81 (40%) | 1/1 (100%) | 26% |
| full | th->en | signals + quality estimate | 0.90 | 182/311 (59%) | 54/82 (66%) | 53/81 (65%) | 1/1 (100%) | 22% |
| full | th->en | signals + quality estimate | 0.95 | 290/311 (93%) | 77/82 (94%) | 76/81 (94%) | 1/1 (100%) | 24% |
| full | all | signals + quality estimate | 0.50 | 36/622 (6%) | 6/120 (5%) | 5/119 (4%) | 1/1 (100%) | 19% |
| full | all | signals + quality estimate | 0.70 | 67/622 (11%) | 13/120 (11%) | 12/119 (10%) | 1/1 (100%) | 19% |
| full | all | signals + quality estimate | 0.80 | 122/622 (20%) | 26/120 (22%) | 25/119 (21%) | 1/1 (100%) | 19% |
| full | all | signals + quality estimate | 0.85 | 182/622 (29%) | 41/120 (34%) | 40/119 (34%) | 1/1 (100%) | 18% |
| full | all | signals + quality estimate | 0.90 | 293/622 (47%) | 67/120 (56%) | 66/119 (55%) | 1/1 (100%) | 16% |
| full | all | signals + quality estimate | 0.95 | 553/622 (89%) | 104/120 (87%) | 103/119 (87%) | 1/1 (100%) | 23% |
| llm[domain+glossary+register+context+memory+refine] | en->th | signals | 0.50 | 8/311 (3%) | 1/34 (3%) | 1/34 (3%) | 0/0 (–) | 11% |
| llm[domain+glossary+register+context+memory+refine] | en->th | signals | 0.70 | 311/311 (100%) | 34/34 (100%) | 34/34 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+refine] | en->th | signals | 0.80 | 311/311 (100%) | 34/34 (100%) | 34/34 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+refine] | en->th | signals | 0.85 | 311/311 (100%) | 34/34 (100%) | 34/34 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+refine] | en->th | signals | 0.90 | 311/311 (100%) | 34/34 (100%) | 34/34 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+refine] | en->th | signals | 0.95 | 311/311 (100%) | 34/34 (100%) | 34/34 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+refine] | th->en | signals | 0.50 | 16/311 (5%) | 3/73 (4%) | 2/72 (3%) | 1/1 (100%) | 24% |
| llm[domain+glossary+register+context+memory+refine] | th->en | signals | 0.70 | 307/311 (99%) | 72/73 (99%) | 71/72 (99%) | 1/1 (100%) | 25% |
| llm[domain+glossary+register+context+memory+refine] | th->en | signals | 0.80 | 309/311 (99%) | 73/73 (100%) | 72/72 (100%) | 1/1 (100%) | 0% |
| llm[domain+glossary+register+context+memory+refine] | th->en | signals | 0.85 | 310/311 (100%) | 73/73 (100%) | 72/72 (100%) | 1/1 (100%) | 0% |
| llm[domain+glossary+register+context+memory+refine] | th->en | signals | 0.90 | 310/311 (100%) | 73/73 (100%) | 72/72 (100%) | 1/1 (100%) | 0% |
| llm[domain+glossary+register+context+memory+refine] | th->en | signals | 0.95 | 311/311 (100%) | 73/73 (100%) | 72/72 (100%) | 1/1 (100%) | – |
| llm[domain+glossary+register+context+memory+refine] | all | signals | 0.50 | 24/622 (4%) | 4/107 (4%) | 3/106 (3%) | 1/1 (100%) | 17% |
| llm[domain+glossary+register+context+memory+refine] | all | signals | 0.70 | 618/622 (99%) | 106/107 (99%) | 105/106 (99%) | 1/1 (100%) | 25% |
| llm[domain+glossary+register+context+memory+refine] | all | signals | 0.80 | 620/622 (100%) | 107/107 (100%) | 106/106 (100%) | 1/1 (100%) | 0% |
| llm[domain+glossary+register+context+memory+refine] | all | signals | 0.85 | 621/622 (100%) | 107/107 (100%) | 106/106 (100%) | 1/1 (100%) | 0% |
| llm[domain+glossary+register+context+memory+refine] | all | signals | 0.90 | 621/622 (100%) | 107/107 (100%) | 106/106 (100%) | 1/1 (100%) | 0% |
| llm[domain+glossary+register+context+memory+refine] | all | signals | 0.95 | 622/622 (100%) | 107/107 (100%) | 106/106 (100%) | 1/1 (100%) | – |
| llm[domain+glossary+register+context+memory+refine] | en->th | signals + quality estimate | 0.50 | 13/311 (4%) | 1/34 (3%) | 1/34 (3%) | 0/0 (–) | 11% |
| llm[domain+glossary+register+context+memory+refine] | en->th | signals + quality estimate | 0.70 | 21/311 (7%) | 2/34 (6%) | 2/34 (6%) | 0/0 (–) | 11% |
| llm[domain+glossary+register+context+memory+refine] | en->th | signals + quality estimate | 0.80 | 34/311 (11%) | 4/34 (12%) | 4/34 (12%) | 0/0 (–) | 11% |
| llm[domain+glossary+register+context+memory+refine] | en->th | signals + quality estimate | 0.85 | 53/311 (17%) | 6/34 (18%) | 6/34 (18%) | 0/0 (–) | 11% |
| llm[domain+glossary+register+context+memory+refine] | en->th | signals + quality estimate | 0.90 | 106/311 (34%) | 7/34 (21%) | 7/34 (21%) | 0/0 (–) | 13% |
| llm[domain+glossary+register+context+memory+refine] | en->th | signals + quality estimate | 0.95 | 276/311 (89%) | 24/34 (71%) | 24/34 (71%) | 0/0 (–) | 29% |
| llm[domain+glossary+register+context+memory+refine] | th->en | signals + quality estimate | 0.50 | 19/311 (6%) | 4/73 (5%) | 3/72 (4%) | 1/1 (100%) | 24% |
| llm[domain+glossary+register+context+memory+refine] | th->en | signals + quality estimate | 0.70 | 29/311 (9%) | 6/73 (8%) | 5/72 (7%) | 1/1 (100%) | 24% |
| llm[domain+glossary+register+context+memory+refine] | th->en | signals + quality estimate | 0.80 | 57/311 (18%) | 13/73 (18%) | 12/72 (17%) | 1/1 (100%) | 24% |
| llm[domain+glossary+register+context+memory+refine] | th->en | signals + quality estimate | 0.85 | 97/311 (31%) | 25/73 (34%) | 24/72 (33%) | 1/1 (100%) | 22% |
| llm[domain+glossary+register+context+memory+refine] | th->en | signals + quality estimate | 0.90 | 171/311 (55%) | 45/73 (62%) | 44/72 (61%) | 1/1 (100%) | 20% |
| llm[domain+glossary+register+context+memory+refine] | th->en | signals + quality estimate | 0.95 | 296/311 (95%) | 69/73 (95%) | 68/72 (94%) | 1/1 (100%) | 27% |
| llm[domain+glossary+register+context+memory+refine] | all | signals + quality estimate | 0.50 | 32/622 (5%) | 5/107 (5%) | 4/106 (4%) | 1/1 (100%) | 17% |
| llm[domain+glossary+register+context+memory+refine] | all | signals + quality estimate | 0.70 | 50/622 (8%) | 8/107 (7%) | 7/106 (7%) | 1/1 (100%) | 17% |
| llm[domain+glossary+register+context+memory+refine] | all | signals + quality estimate | 0.80 | 91/622 (15%) | 17/107 (16%) | 16/106 (15%) | 1/1 (100%) | 17% |
| llm[domain+glossary+register+context+memory+refine] | all | signals + quality estimate | 0.85 | 150/622 (24%) | 31/107 (29%) | 30/106 (28%) | 1/1 (100%) | 16% |
| llm[domain+glossary+register+context+memory+refine] | all | signals + quality estimate | 0.90 | 277/622 (45%) | 52/107 (49%) | 51/106 (48%) | 1/1 (100%) | 16% |
| llm[domain+glossary+register+context+memory+refine] | all | signals + quality estimate | 0.95 | 572/622 (92%) | 93/107 (87%) | 92/106 (87%) | 1/1 (100%) | 28% |

Unit: eval item (flagged if any of its segments needs review). Bad = sentence chrF below 60 against the reference (chrF-bad) or a labelled expected term missing or replaced by a forbidden variant (term-bad). A missed glossary term always flags, so term-bad recall is high by construction; chrF-bad is the independent test. Bad among unflagged = share of the items a reviewer would skip that are bad.

Quality estimate present for 1179 of 1179 translated segments in `full`; a segment without one counts as having no signal.

Quality estimate present for 1176 of 1176 translated segments in `llm[domain+glossary+register+context+memory+refine]`; a segment without one counts as having no signal.

Translation memory: data/public/v0.2/translation_memory.csv, 118 rows, embedder `hashing-trigram`, limit 3, min score 0.5. Leakage guard: Translation memory entries whose normalized source text occurs in the item's source, or whose normalized target text occurs in the item's reference, are never retrieved.
