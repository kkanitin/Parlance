# Parlance eval — 2026-11-10T10:52:41+00:00

- Dataset: `data/public/th-fleurs-v0.1/test_set.m.jsonl` (150 items, origin: public, sha256 `9f37eb5476e3`, version `fleurs-th-en@0.1`)
- Subset **M**: 150 of the 698 items in `test_set.jsonl` (seed 20261108). It shows only larger differences than the full set; use the full set for published numbers.
- LLM: `anthropic/claude-sonnet-5-5` (requested temperature 0.0)
- Prompt template: `translate.v1@8efe4b52`
- Concurrency: 8 model calls at a time; 0 rate-limit retries
- Git: `98703ba-dirty`

> **Review: unreviewed.** Unreviewed: references are FLoRes-101's professional human translations (general-domain Wikinews/Wikivoyage/Wikijunior sentences, English original), not checked by a native speaker or an LLM; expected terms were labelled automatically from a draft glossary (data/public/th-fleurs-v0.1/README.md). Treat the numbers as preliminary.

| Pair | Mode | N | chrF | Term acc. | TM hit rate | Forbidden | Errors | Numbering failures | Extra text | Avg latency (ms) | Cached input | Cost (USD) | Cost / 1k items (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| en->th | full | 75 | 58.1 | 100% | 8% | 0 | 0 | 0 (0%) | 1 (1%) | 1832 | 0% | 0.1407 | 1.88 |
| en->th | full-no-domain | 75 | 57.1 | 84% | 0% | 0 | 0 | 0 (0%) | 1 (1%) | 1823 | 0% | 0.1316 | 1.75 |
| en->th | plain | 75 | 58.7 | 95% | – | 0 | 0 | 0 (0%) | 0 (0%) | 1820 | 0% | 0.1157 | 1.54 |
| en->th | plain-no-domain | 75 | 57.7 | 84% | – | 0 | 0 | 0 (0%) | 0 (0%) | 1739 | 0% | 0.1153 | 1.54 |
| th->en | full | 75 | 64.4 | 100% | 0% | 0 | 0 | 0 (0%) | 1 (1%) | 1310 | 0% | 0.0800 | 1.07 |
| th->en | full-no-domain | 75 | 64.5 | 100% | 0% | 0 | 0 | 0 (0%) | 0 (0%) | 1377 | 0% | 0.0736 | 0.98 |
| th->en | plain | 75 | 66.6 | 95% | – | 0 | 0 | 0 (0%) | 0 (0%) | 1315 | 0% | 0.0697 | 0.93 |
| th->en | plain-no-domain | 75 | 66.2 | 95% | – | 0 | 0 | 0 (0%) | 0 (0%) | 1314 | 0% | 0.0701 | 0.93 |

Term acc. = labelled expected terms rendered with the approved translation (micro-average). TM hit rate = items whose prompt had at least one translation memory example. Forbidden = outputs using a banned variant. Numbering failures = LLM outputs that lost the `[n]` segment numbering (the text is kept but not aligned to segments; weak models do this more). Extra text = outputs much longer than the source needs or with markdown the source does not have (often an added explanation, a repeated sentence or invented content; review them). Cached input = share of input tokens read from the provider's prompt cache (billed at about a tenth). Cost / 1k items = mean cost of a successful item x 1,000; "not priced" = LiteLLM has no price for the model (usual for local models; set PARLANCE_LLM_USD_PER_1K_INPUT_TOKENS/_OUTPUT_TOKENS), and "(configured)" marks a cost from those rates. Quality columns exclude errored items.

## Scores with 95% intervals

| Pair | Mode | chrF | Term acc. | N (chrF / terms) |
|---|---|---|---|---|
| en->th | full | 58.1 [55.8, 60.5] | 100% [100%, 100%] | 75 / 17 |
| en->th | full-no-domain | 57.1 [54.6, 59.3] | 84% [67%, 100%] | 75 / 17 |
| en->th | plain | 58.7 [56.2, 61.3] | 95% [85%, 100%] | 75 / 17 |
| en->th | plain-no-domain | 57.7 [55.1, 60.1] | 84% [68%, 100%] | 75 / 17 |
| th->en | full | 64.4 [61.9, 66.8] | 100% [100%, 100%] | 75 / 18 |
| th->en | full-no-domain | 64.5 [61.7, 67.5] | 100% [100%, 100%] | 75 / 18 |
| th->en | plain | 66.6 [64.0, 69.3] | 95% [83%, 100%] | 75 / 18 |
| th->en | plain-no-domain | 66.2 [63.5, 69.0] | 95% [83%, 100%] | 75 / 18 |

Each cell reads `score [95% interval]`: a bootstrap over that mode's own successful items, so it shows how precisely one score is measured on this set. To compare modes use the paired differences below, which are tighter.

## Feature contribution (`full` minus `full-minus-<feature>`)

> Add `full-minus-context`, `full-minus-domain`, `full-minus-glossary`, `full-minus-memory`, `full-minus-register` to `--modes` (or run `--ablation`) to measure every feature's contribution.

## Domain (`<mode>` minus `<mode>-no-domain`)

| Pair | Mode | vs | Δ chrF | Δ Term acc. (pp) | Δ Forbidden | p chrF | p Term | Paired N |
|---|---|---|---|---|---|---|---|---|
| en->th | full | full-no-domain | +1.0 [-0.4, +2.5] | +16 [+0, +33] | +0 | 0.279 | 0.505 | 75 |
| en->th | plain | plain-no-domain | +1.1 [-0.2, +2.5] | +11 [+0, +26] | +0 | 0.279 | 0.505 | 75 |
| th->en | full | full-no-domain | -0.1 [-1.5, +1.2] | +0 [+0, +0] | +0 | 0.866 | 1.000 | 75 |
| th->en | plain | plain-no-domain | +0.4 [-0.5, +1.4] | +0 [+0, +0] | +0 | 0.834 | 1.000 | 75 |

`-no-domain` sends every request with no domain: no glossary terms or translation memory in the prompt and neutral register wording. Term accuracy is still scored against the item's own domain glossary. Errored items are excluded.

Δ chrF and Δ Term acc. cells read `difference [95% interval]`, computed on the items both modes translated (Paired N; term accuracy uses only the items with labelled terms). `*` marks a difference with p < 0.05 after Holm correction within each table, language pair and metric. p chrF and p Term are those corrected p-values (paired approximate randomization); raw p-values are in `comparisons.json`.

> **Small sample.** Some comparisons have fewer than 50 paired items (smallest: 17). Intervals are wide and a difference that is not marked `*` may still be real; treat these as rough.

## Needs-review flagging

| Mode | Pair | Signals used | Threshold | Flagged | Bad caught | chrF-bad caught | Term-bad caught | Bad among unflagged |
|---|---|---|---|---|---|---|---|---|
| plain | en->th | signals | 0.50 | 2/75 (3%) | 2/38 (5%) | 2/38 (5%) | 1/1 (100%) | 49% |
| plain | en->th | signals | 0.70 | 75/75 (100%) | 38/38 (100%) | 38/38 (100%) | 1/1 (100%) | – |
| plain | en->th | signals | 0.80 | 75/75 (100%) | 38/38 (100%) | 38/38 (100%) | 1/1 (100%) | – |
| plain | en->th | signals | 0.85 | 75/75 (100%) | 38/38 (100%) | 38/38 (100%) | 1/1 (100%) | – |
| plain | en->th | signals | 0.90 | 75/75 (100%) | 38/38 (100%) | 38/38 (100%) | 1/1 (100%) | – |
| plain | en->th | signals | 0.95 | 75/75 (100%) | 38/38 (100%) | 38/38 (100%) | 1/1 (100%) | – |
| plain | th->en | signals | 0.50 | 3/75 (4%) | 2/23 (9%) | 1/22 (5%) | 1/1 (100%) | 29% |
| plain | th->en | signals | 0.70 | 75/75 (100%) | 23/23 (100%) | 22/22 (100%) | 1/1 (100%) | – |
| plain | th->en | signals | 0.80 | 75/75 (100%) | 23/23 (100%) | 22/22 (100%) | 1/1 (100%) | – |
| plain | th->en | signals | 0.85 | 75/75 (100%) | 23/23 (100%) | 22/22 (100%) | 1/1 (100%) | – |
| plain | th->en | signals | 0.90 | 75/75 (100%) | 23/23 (100%) | 22/22 (100%) | 1/1 (100%) | – |
| plain | th->en | signals | 0.95 | 75/75 (100%) | 23/23 (100%) | 22/22 (100%) | 1/1 (100%) | – |
| plain | all | signals | 0.50 | 5/150 (3%) | 4/61 (7%) | 3/60 (5%) | 2/2 (100%) | 39% |
| plain | all | signals | 0.70 | 150/150 (100%) | 61/61 (100%) | 60/60 (100%) | 2/2 (100%) | – |
| plain | all | signals | 0.80 | 150/150 (100%) | 61/61 (100%) | 60/60 (100%) | 2/2 (100%) | – |
| plain | all | signals | 0.85 | 150/150 (100%) | 61/61 (100%) | 60/60 (100%) | 2/2 (100%) | – |
| plain | all | signals | 0.90 | 150/150 (100%) | 61/61 (100%) | 60/60 (100%) | 2/2 (100%) | – |
| plain | all | signals | 0.95 | 150/150 (100%) | 61/61 (100%) | 60/60 (100%) | 2/2 (100%) | – |
| full | en->th | signals | 0.50 | 1/75 (1%) | 1/43 (2%) | 1/43 (2%) | 0/0 (–) | 57% |
| full | en->th | signals | 0.70 | 75/75 (100%) | 43/43 (100%) | 43/43 (100%) | 0/0 (–) | – |
| full | en->th | signals | 0.80 | 75/75 (100%) | 43/43 (100%) | 43/43 (100%) | 0/0 (–) | – |
| full | en->th | signals | 0.85 | 75/75 (100%) | 43/43 (100%) | 43/43 (100%) | 0/0 (–) | – |
| full | en->th | signals | 0.90 | 75/75 (100%) | 43/43 (100%) | 43/43 (100%) | 0/0 (–) | – |
| full | en->th | signals | 0.95 | 75/75 (100%) | 43/43 (100%) | 43/43 (100%) | 0/0 (–) | – |
| full | th->en | signals | 0.50 | 1/75 (1%) | 0/28 (0%) | 0/28 (0%) | 0/0 (–) | 38% |
| full | th->en | signals | 0.70 | 75/75 (100%) | 28/28 (100%) | 28/28 (100%) | 0/0 (–) | – |
| full | th->en | signals | 0.80 | 75/75 (100%) | 28/28 (100%) | 28/28 (100%) | 0/0 (–) | – |
| full | th->en | signals | 0.85 | 75/75 (100%) | 28/28 (100%) | 28/28 (100%) | 0/0 (–) | – |
| full | th->en | signals | 0.90 | 75/75 (100%) | 28/28 (100%) | 28/28 (100%) | 0/0 (–) | – |
| full | th->en | signals | 0.95 | 75/75 (100%) | 28/28 (100%) | 28/28 (100%) | 0/0 (–) | – |
| full | all | signals | 0.50 | 2/150 (1%) | 1/71 (1%) | 1/71 (1%) | 0/0 (–) | 47% |
| full | all | signals | 0.70 | 150/150 (100%) | 71/71 (100%) | 71/71 (100%) | 0/0 (–) | – |
| full | all | signals | 0.80 | 150/150 (100%) | 71/71 (100%) | 71/71 (100%) | 0/0 (–) | – |
| full | all | signals | 0.85 | 150/150 (100%) | 71/71 (100%) | 71/71 (100%) | 0/0 (–) | – |
| full | all | signals | 0.90 | 150/150 (100%) | 71/71 (100%) | 71/71 (100%) | 0/0 (–) | – |
| full | all | signals | 0.95 | 150/150 (100%) | 71/71 (100%) | 71/71 (100%) | 0/0 (–) | – |
| plain-no-domain | en->th | signals | 0.50 | 0/75 (0%) | 0/42 (0%) | 0/42 (0%) | 0/3 (0%) | 56% |
| plain-no-domain | en->th | signals | 0.70 | 75/75 (100%) | 42/42 (100%) | 42/42 (100%) | 3/3 (100%) | – |
| plain-no-domain | en->th | signals | 0.80 | 75/75 (100%) | 42/42 (100%) | 42/42 (100%) | 3/3 (100%) | – |
| plain-no-domain | en->th | signals | 0.85 | 75/75 (100%) | 42/42 (100%) | 42/42 (100%) | 3/3 (100%) | – |
| plain-no-domain | en->th | signals | 0.90 | 75/75 (100%) | 42/42 (100%) | 42/42 (100%) | 3/3 (100%) | – |
| plain-no-domain | en->th | signals | 0.95 | 75/75 (100%) | 42/42 (100%) | 42/42 (100%) | 3/3 (100%) | – |
| plain-no-domain | th->en | signals | 0.50 | 0/75 (0%) | 0/22 (0%) | 0/21 (0%) | 0/1 (0%) | 29% |
| plain-no-domain | th->en | signals | 0.70 | 75/75 (100%) | 22/22 (100%) | 21/21 (100%) | 1/1 (100%) | – |
| plain-no-domain | th->en | signals | 0.80 | 75/75 (100%) | 22/22 (100%) | 21/21 (100%) | 1/1 (100%) | – |
| plain-no-domain | th->en | signals | 0.85 | 75/75 (100%) | 22/22 (100%) | 21/21 (100%) | 1/1 (100%) | – |
| plain-no-domain | th->en | signals | 0.90 | 75/75 (100%) | 22/22 (100%) | 21/21 (100%) | 1/1 (100%) | – |
| plain-no-domain | th->en | signals | 0.95 | 75/75 (100%) | 22/22 (100%) | 21/21 (100%) | 1/1 (100%) | – |
| plain-no-domain | all | signals | 0.50 | 0/150 (0%) | 0/64 (0%) | 0/63 (0%) | 0/4 (0%) | 43% |
| plain-no-domain | all | signals | 0.70 | 150/150 (100%) | 64/64 (100%) | 63/63 (100%) | 4/4 (100%) | – |
| plain-no-domain | all | signals | 0.80 | 150/150 (100%) | 64/64 (100%) | 63/63 (100%) | 4/4 (100%) | – |
| plain-no-domain | all | signals | 0.85 | 150/150 (100%) | 64/64 (100%) | 63/63 (100%) | 4/4 (100%) | – |
| plain-no-domain | all | signals | 0.90 | 150/150 (100%) | 64/64 (100%) | 63/63 (100%) | 4/4 (100%) | – |
| plain-no-domain | all | signals | 0.95 | 150/150 (100%) | 64/64 (100%) | 63/63 (100%) | 4/4 (100%) | – |
| full-no-domain | en->th | signals | 0.50 | 1/75 (1%) | 0/48 (0%) | 0/47 (0%) | 0/3 (0%) | 65% |
| full-no-domain | en->th | signals | 0.70 | 75/75 (100%) | 48/48 (100%) | 47/47 (100%) | 3/3 (100%) | – |
| full-no-domain | en->th | signals | 0.80 | 75/75 (100%) | 48/48 (100%) | 47/47 (100%) | 3/3 (100%) | – |
| full-no-domain | en->th | signals | 0.85 | 75/75 (100%) | 48/48 (100%) | 47/47 (100%) | 3/3 (100%) | – |
| full-no-domain | en->th | signals | 0.90 | 75/75 (100%) | 48/48 (100%) | 47/47 (100%) | 3/3 (100%) | – |
| full-no-domain | en->th | signals | 0.95 | 75/75 (100%) | 48/48 (100%) | 47/47 (100%) | 3/3 (100%) | – |
| full-no-domain | th->en | signals | 0.50 | 0/75 (0%) | 0/31 (0%) | 0/31 (0%) | 0/0 (–) | 41% |
| full-no-domain | th->en | signals | 0.70 | 75/75 (100%) | 31/31 (100%) | 31/31 (100%) | 0/0 (–) | – |
| full-no-domain | th->en | signals | 0.80 | 75/75 (100%) | 31/31 (100%) | 31/31 (100%) | 0/0 (–) | – |
| full-no-domain | th->en | signals | 0.85 | 75/75 (100%) | 31/31 (100%) | 31/31 (100%) | 0/0 (–) | – |
| full-no-domain | th->en | signals | 0.90 | 75/75 (100%) | 31/31 (100%) | 31/31 (100%) | 0/0 (–) | – |
| full-no-domain | th->en | signals | 0.95 | 75/75 (100%) | 31/31 (100%) | 31/31 (100%) | 0/0 (–) | – |
| full-no-domain | all | signals | 0.50 | 1/150 (1%) | 0/79 (0%) | 0/78 (0%) | 0/3 (0%) | 53% |
| full-no-domain | all | signals | 0.70 | 150/150 (100%) | 79/79 (100%) | 78/78 (100%) | 3/3 (100%) | – |
| full-no-domain | all | signals | 0.80 | 150/150 (100%) | 79/79 (100%) | 78/78 (100%) | 3/3 (100%) | – |
| full-no-domain | all | signals | 0.85 | 150/150 (100%) | 79/79 (100%) | 78/78 (100%) | 3/3 (100%) | – |
| full-no-domain | all | signals | 0.90 | 150/150 (100%) | 79/79 (100%) | 78/78 (100%) | 3/3 (100%) | – |
| full-no-domain | all | signals | 0.95 | 150/150 (100%) | 79/79 (100%) | 78/78 (100%) | 3/3 (100%) | – |

Unit: eval item (flagged if any of its segments needs review). Bad = sentence chrF below 60 against the reference (chrF-bad) or a labelled expected term missing or replaced by a forbidden variant (term-bad). A missed glossary term always flags, so term-bad recall is high by construction; chrF-bad is the independent test. Bad among unflagged = share of the items a reviewer would skip that are bad.

Translation memory: data/public/th-fleurs-v0.1/translation_memory.csv, 296 rows, embedder `hashing-trigram`, limit 3, min score 0.5. Leakage guard: Translation memory entries whose normalized source text occurs in the item's source, or whose normalized target text occurs in the item's reference, are never retrieved.
