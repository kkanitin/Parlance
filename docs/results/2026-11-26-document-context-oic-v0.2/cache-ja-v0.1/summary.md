# Parlance eval — 2026-11-26T15:22:49+00:00

- Dataset: `data/public/ja-v0.1/test_set.jsonl` (668 items, origin: public, sha256 `dff64fcd29a0`, version `jlt-insurance-acts@0.1`)
- LLM: `anthropic/claude-sonnet-5-5` (requested temperature 0.0)
- Prompt template: `translate.v1@8efe4b52`
- Concurrency: 8 model calls at a time; 0 rate-limit retries
- Git: `70a95f9`

> **Review: unreviewed.** Unreviewed: references are the Ministry of Justice's published (unofficial) English translations of Japanese insurance law, not checked by a native speaker or an LLM; expected terms were labelled automatically from a draft glossary (data/public/ja-v0.1/README.md). Treat the numbers as preliminary.

| Pair | Mode | N | chrF | Term acc. | TM hit rate | Forbidden | Errors | Numbering failures | Extra text | Avg latency (ms) | Cached input | Cost (USD) | Cost / 1k items (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| en->ja | full | 334 | 77.8 | 100% | 71% | 0 | 0 | 0 (0%) | 1 (0%) | 1505 | 0% | 0.8500 | 2.54 |
| en->ja | llm[domain+glossary+register+context+memory+summary+defined_terms+window] | 334 | 83.8 | 100% | 71% | 0 | 0 | 0 (0%) | 1 (0%) | 1934 | 37% | 1.0527 | 3.15 |
| ja->en | full | 334 | 69.6 | 100% | 5% | 0 | 0 | 0 (0%) | 6 (2%) | 1352 | 0% | 0.5358 | 1.60 |
| ja->en | llm[domain+glossary+register+context+memory+summary+defined_terms+window] | 334 | 70.2 | 98% | 5% | 0 | 0 | 0 (0%) | 6 (2%) | 1909 | 47% | 0.7141 | 2.14 |

Term acc. = labelled expected terms rendered with the approved translation (micro-average). TM hit rate = items whose prompt had at least one translation memory example. Forbidden = outputs using a banned variant. Numbering failures = LLM outputs that lost the `[n]` segment numbering (the text is kept but not aligned to segments; weak models do this more). Extra text = outputs much longer than the source needs or with markdown the source does not have (often an added explanation, a repeated sentence or invented content; review them). Cached input = share of input tokens read from the provider's prompt cache (billed at about a tenth). Cost / 1k items = mean cost of a successful item x 1,000; "not priced" = LiteLLM has no price for the model (usual for local models; set PARLANCE_LLM_USD_PER_1K_INPUT_TOKENS/_OUTPUT_TOKENS), and "(configured)" marks a cost from those rates. Quality columns exclude errored items.

## Scores with 95% intervals

| Pair | Mode | chrF | Term acc. | N (chrF / terms) |
|---|---|---|---|---|
| en->ja | full | 77.8 [76.1, 79.6] | 100% [99%, 100%] | 334 / 312 |
| en->ja | llm[domain+glossary+register+context+memory+summary+defined_terms+window] | 83.8 [82.2, 85.6] | 100% [100%, 100%] | 334 / 312 |
| ja->en | full | 69.6 [68.6, 70.5] | 100% [99%, 100%] | 334 / 312 |
| ja->en | llm[domain+glossary+register+context+memory+summary+defined_terms+window] | 70.2 [69.2, 71.1] | 98% [97%, 99%] | 334 / 312 |

Each cell reads `score [95% interval]`: a bootstrap over that mode's own successful items, so it shows how precisely one score is measured on this set. To compare modes use the paired differences below, which are tighter.

## Feature contribution (`full` minus `full-minus-<feature>`)

> Add `full-minus-context`, `full-minus-domain`, `full-minus-glossary`, `full-minus-memory`, `full-minus-register` to `--modes` (or run `--ablation`) to measure every feature's contribution.

## Term consistency (same term, same rendering across the document)

| Variant | Pair | Document | Terms in 2+ items | Rendered one way | Share | Distinct renderings (mean) |
|---|---|---|---|---|---|---|
| `full` | en->ja | insurance-act | 31 | 20 | 65% | 1.32 |
| `llm[domain+glossary+register+context+memory+summary+defined_terms+window]` | en->ja | insurance-act | 31 | 27 | 87% | 1.13 |
| `full` | ja->en | insurance-act | 31 | 19 | 61% | 1.35 |
| `llm[domain+glossary+register+context+memory+summary+defined_terms+window]` | ja->en | insurance-act | 31 | 23 | 74% | 1.26 |

Terms = glossary and defined terms found in the source of at least two items of the document. A term is rendered one way when every occurrence uses the same rendering among its approved or pinned target, its forbidden variants and the renderings this run proposed; an output with none of them counts against it. Each public test set is one document per direction, so this covers one document.

## Needs-review flagging

| Mode | Pair | Signals used | Threshold | Flagged | Bad caught | chrF-bad caught | Term-bad caught | Bad among unflagged |
|---|---|---|---|---|---|---|---|---|
| full | en->ja | signals | 0.50 | 43/334 (13%) | 19/62 (31%) | 17/60 (28%) | 2/2 (100%) | 15% |
| full | en->ja | signals | 0.70 | 331/334 (99%) | 61/62 (98%) | 59/60 (98%) | 2/2 (100%) | 33% |
| full | en->ja | signals | 0.80 | 334/334 (100%) | 62/62 (100%) | 60/60 (100%) | 2/2 (100%) | – |
| full | en->ja | signals | 0.85 | 334/334 (100%) | 62/62 (100%) | 60/60 (100%) | 2/2 (100%) | – |
| full | en->ja | signals | 0.90 | 334/334 (100%) | 62/62 (100%) | 60/60 (100%) | 2/2 (100%) | – |
| full | en->ja | signals | 0.95 | 334/334 (100%) | 62/62 (100%) | 60/60 (100%) | 2/2 (100%) | – |
| full | ja->en | signals | 0.50 | 39/334 (12%) | 9/66 (14%) | 8/65 (12%) | 1/1 (100%) | 19% |
| full | ja->en | signals | 0.70 | 334/334 (100%) | 66/66 (100%) | 65/65 (100%) | 1/1 (100%) | – |
| full | ja->en | signals | 0.80 | 334/334 (100%) | 66/66 (100%) | 65/65 (100%) | 1/1 (100%) | – |
| full | ja->en | signals | 0.85 | 334/334 (100%) | 66/66 (100%) | 65/65 (100%) | 1/1 (100%) | – |
| full | ja->en | signals | 0.90 | 334/334 (100%) | 66/66 (100%) | 65/65 (100%) | 1/1 (100%) | – |
| full | ja->en | signals | 0.95 | 334/334 (100%) | 66/66 (100%) | 65/65 (100%) | 1/1 (100%) | – |
| full | all | signals | 0.50 | 82/668 (12%) | 28/128 (22%) | 25/125 (20%) | 3/3 (100%) | 17% |
| full | all | signals | 0.70 | 665/668 (100%) | 127/128 (99%) | 124/125 (99%) | 3/3 (100%) | 33% |
| full | all | signals | 0.80 | 668/668 (100%) | 128/128 (100%) | 125/125 (100%) | 3/3 (100%) | – |
| full | all | signals | 0.85 | 668/668 (100%) | 128/128 (100%) | 125/125 (100%) | 3/3 (100%) | – |
| full | all | signals | 0.90 | 668/668 (100%) | 128/128 (100%) | 125/125 (100%) | 3/3 (100%) | – |
| full | all | signals | 0.95 | 668/668 (100%) | 128/128 (100%) | 125/125 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | en->ja | signals | 0.50 | 28/334 (8%) | 3/28 (11%) | 2/27 (7%) | 1/1 (100%) | 8% |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | en->ja | signals | 0.70 | 331/334 (99%) | 28/28 (100%) | 27/27 (100%) | 1/1 (100%) | 0% |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | en->ja | signals | 0.80 | 334/334 (100%) | 28/28 (100%) | 27/27 (100%) | 1/1 (100%) | – |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | en->ja | signals | 0.85 | 334/334 (100%) | 28/28 (100%) | 27/27 (100%) | 1/1 (100%) | – |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | en->ja | signals | 0.90 | 334/334 (100%) | 28/28 (100%) | 27/27 (100%) | 1/1 (100%) | – |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | en->ja | signals | 0.95 | 334/334 (100%) | 28/28 (100%) | 27/27 (100%) | 1/1 (100%) | – |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | ja->en | signals | 0.50 | 53/334 (16%) | 16/68 (24%) | 4/56 (7%) | 13/13 (100%) | 19% |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | ja->en | signals | 0.70 | 334/334 (100%) | 68/68 (100%) | 56/56 (100%) | 13/13 (100%) | – |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | ja->en | signals | 0.80 | 334/334 (100%) | 68/68 (100%) | 56/56 (100%) | 13/13 (100%) | – |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | ja->en | signals | 0.85 | 334/334 (100%) | 68/68 (100%) | 56/56 (100%) | 13/13 (100%) | – |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | ja->en | signals | 0.90 | 334/334 (100%) | 68/68 (100%) | 56/56 (100%) | 13/13 (100%) | – |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | ja->en | signals | 0.95 | 334/334 (100%) | 68/68 (100%) | 56/56 (100%) | 13/13 (100%) | – |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | all | signals | 0.50 | 81/668 (12%) | 19/96 (20%) | 6/83 (7%) | 14/14 (100%) | 13% |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | all | signals | 0.70 | 665/668 (100%) | 96/96 (100%) | 83/83 (100%) | 14/14 (100%) | 0% |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | all | signals | 0.80 | 668/668 (100%) | 96/96 (100%) | 83/83 (100%) | 14/14 (100%) | – |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | all | signals | 0.85 | 668/668 (100%) | 96/96 (100%) | 83/83 (100%) | 14/14 (100%) | – |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | all | signals | 0.90 | 668/668 (100%) | 96/96 (100%) | 83/83 (100%) | 14/14 (100%) | – |
| llm[domain+glossary+register+context+memory+summary+defined_terms+window] | all | signals | 0.95 | 668/668 (100%) | 96/96 (100%) | 83/83 (100%) | 14/14 (100%) | – |

Unit: eval item (flagged if any of its segments needs review). Bad = sentence chrF below 60 against the reference (chrF-bad) or a labelled expected term missing or replaced by a forbidden variant (term-bad). A missed glossary term always flags, so term-bad recall is high by construction; chrF-bad is the independent test. Bad among unflagged = share of the items a reviewer would skip that are bad.

Translation memory: data/public/ja-v0.1/translation_memory.csv, 782 rows, embedder `hashing-trigram`, limit 3, min score 0.5. Leakage guard: Translation memory entries whose normalized source text occurs in the item's source, or whose normalized target text occurs in the item's reference, are never retrieved.
