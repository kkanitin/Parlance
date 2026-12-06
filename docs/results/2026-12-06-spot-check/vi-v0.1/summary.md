# Parlance eval — 2026-12-06T07:22:57+00:00

- Dataset: `data/public/vi-v0.1/test_set.s.jsonl` (50 items, origin: public, sha256 `9c98a4cf5cf9`, version `fleurs-vi-en@0.1`)
- Subset **S**: 50 of the 694 items in `test_set.jsonl` (seed 20261108). It shows only larger differences than the full set; use the full set for published numbers.
- LLM: `anthropic/claude-sonnet-5-5` (requested temperature 0.0)
- Prompt template: `translate.v1@8efe4b52`
- Concurrency: 8 model calls at a time; 0 rate-limit retries
- Git: `3b22be8`

> **Review: unreviewed.** Unreviewed: references are FLoRes-101's professional human translations (general-domain Wikinews/Wikivoyage/Wikijunior sentences, English original), not checked by a native speaker or an LLM; expected terms were labelled automatically from a draft glossary (data/public/vi-v0.1/README.md). Treat the numbers as preliminary.

| Pair | Mode | N | chrF | Term acc. | TM hit rate | Forbidden | Errors | Numbering failures | Extra text | Avg latency (ms) | Cached input | Cost (USD) | Cost / 1k items (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| en->vi | llm[domain+glossary+register+context+memory+stable_prefix] | 25 | 59.6 | 100% | 8% | 0 | 0 | 0 (0%) | 0 (0%) | 2023 | 0% | 0.0443 | 1.77 |
| vi->en | llm[domain+glossary+register+context+memory+stable_prefix] | 25 | 62.3 | 100% | 0% | 0 | 0 | 0 (0%) | 0 (0%) | 1613 | 0% | 0.0342 | 1.37 |

Term acc. = labelled expected terms rendered with the approved translation (micro-average). TM hit rate = items whose prompt had at least one translation memory example. Forbidden = outputs using a banned variant. Numbering failures = LLM outputs that lost the `[n]` segment numbering (the text is kept but not aligned to segments; weak models do this more). Extra text = outputs much longer than the source needs or with markdown the source does not have (often an added explanation, a repeated sentence or invented content; review them). Cached input = share of input tokens read from the provider's prompt cache (billed at about a tenth). Cost / 1k items = mean cost of a successful item x 1,000; "not priced" = LiteLLM has no price for the model (usual for local models; set PARLANCE_LLM_USD_PER_1K_INPUT_TOKENS/_OUTPUT_TOKENS), and "(configured)" marks a cost from those rates. Quality columns exclude errored items.

## Scores with 95% intervals

| Pair | Mode | chrF | Term acc. | N (chrF / terms) |
|---|---|---|---|---|
| en->vi | llm[domain+glossary+register+context+memory+stable_prefix] | 59.6 [56.4, 62.9] | 100% [100%, 100%] | 25 / 7 |
| vi->en | llm[domain+glossary+register+context+memory+stable_prefix] | 62.3 [56.4, 67.7] | 100% [100%, 100%] | 25 / 7 |

Each cell reads `score [95% interval]`: a bootstrap over that mode's own successful items, so it shows how precisely one score is measured on this set. To compare modes use the paired differences below, which are tighter.

## Term consistency (same term, same rendering across the document)

| Variant | Pair | Document | Terms in 2+ items | Rendered one way | Share | Distinct renderings (mean) |
|---|---|---|---|---|---|---|
| `llm[domain+glossary+register+context+memory+stable_prefix]` | vi->en | fleurs-test | 2 | 2 | 100% | 1.00 |

Terms = glossary and defined terms found in the source of at least two items of the document. A term is rendered one way when every occurrence uses the same rendering among its approved or pinned target, its forbidden variants and the renderings this run proposed; an output with none of them counts against it. Each public test set is one document per direction, so this covers one document.

## Needs-review flagging

| Mode | Pair | Signals used | Threshold | Flagged | Bad caught | chrF-bad caught | Term-bad caught | Bad among unflagged |
|---|---|---|---|---|---|---|---|---|
| llm[domain+glossary+register+context+memory+stable_prefix] | en->vi | signals | 0.50 | 2/25 (8%) | 1/14 (7%) | 1/14 (7%) | 0/0 (–) | 57% |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->vi | signals | 0.70 | 25/25 (100%) | 14/14 (100%) | 14/14 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->vi | signals | 0.80 | 25/25 (100%) | 14/14 (100%) | 14/14 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->vi | signals | 0.85 | 25/25 (100%) | 14/14 (100%) | 14/14 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->vi | signals | 0.90 | 25/25 (100%) | 14/14 (100%) | 14/14 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->vi | signals | 0.95 | 25/25 (100%) | 14/14 (100%) | 14/14 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | vi->en | signals | 0.50 | 1/25 (4%) | 0/13 (0%) | 0/13 (0%) | 0/0 (–) | 54% |
| llm[domain+glossary+register+context+memory+stable_prefix] | vi->en | signals | 0.70 | 25/25 (100%) | 13/13 (100%) | 13/13 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | vi->en | signals | 0.80 | 25/25 (100%) | 13/13 (100%) | 13/13 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | vi->en | signals | 0.85 | 25/25 (100%) | 13/13 (100%) | 13/13 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | vi->en | signals | 0.90 | 25/25 (100%) | 13/13 (100%) | 13/13 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | vi->en | signals | 0.95 | 25/25 (100%) | 13/13 (100%) | 13/13 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.50 | 3/50 (6%) | 1/27 (4%) | 1/27 (4%) | 0/0 (–) | 55% |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.70 | 50/50 (100%) | 27/27 (100%) | 27/27 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.80 | 50/50 (100%) | 27/27 (100%) | 27/27 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.85 | 50/50 (100%) | 27/27 (100%) | 27/27 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.90 | 50/50 (100%) | 27/27 (100%) | 27/27 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.95 | 50/50 (100%) | 27/27 (100%) | 27/27 (100%) | 0/0 (–) | – |

Unit: eval item (flagged if any of its segments needs review). Bad = sentence chrF below 60 against the reference (chrF-bad) or a labelled expected term missing or replaced by a forbidden variant (term-bad). A missed glossary term always flags, so term-bad recall is high by construction; chrF-bad is the independent test. Bad among unflagged = share of the items a reviewer would skip that are bad.

Translation memory: data/public/vi-v0.1/translation_memory.csv, 298 rows, embedder `hashing-trigram`, limit 3, min score 0.5. Leakage guard: Translation memory entries whose normalized source text occurs in the item's source, or whose normalized target text occurs in the item's reference, are never retrieved.
