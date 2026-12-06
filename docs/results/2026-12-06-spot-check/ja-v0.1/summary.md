# Parlance eval — 2026-12-06T07:22:35+00:00

- Dataset: `data/public/ja-v0.1/test_set.s.jsonl` (50 items, origin: public, sha256 `90c6b20728f9`, version `jlt-insurance-acts@0.1`)
- Subset **S**: 50 of the 668 items in `test_set.jsonl` (seed 20261108). It shows only larger differences than the full set; use the full set for published numbers.
- LLM: `anthropic/claude-sonnet-5-5` (requested temperature 0.0)
- Prompt template: `translate.v1@8efe4b52`
- Concurrency: 8 model calls at a time; 0 rate-limit retries
- Git: `3b22be8`

> **Review: unreviewed.** Unreviewed: references are the Ministry of Justice's published (unofficial) English translations of Japanese insurance law, not checked by a native speaker or an LLM; expected terms were labelled automatically from a draft glossary (data/public/ja-v0.1/README.md). Treat the numbers as preliminary.

| Pair | Mode | N | chrF | Term acc. | TM hit rate | Forbidden | Errors | Numbering failures | Extra text | Avg latency (ms) | Cached input | Cost (USD) | Cost / 1k items (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| en->ja | llm[domain+glossary+register+context+memory+stable_prefix] | 26 | 77.7 | 100% | 69% | 0 | 0 | 0 (0%) | 0 (0%) | 1916 | 0% | 0.0703 | 2.70 |
| ja->en | llm[domain+glossary+register+context+memory+stable_prefix] | 24 | 69.5 | 100% | 0% | 0 | 0 | 0 (0%) | 1 (4%) | 1941 | 0% | 0.0520 | 2.17 |

Term acc. = labelled expected terms rendered with the approved translation (micro-average). TM hit rate = items whose prompt had at least one translation memory example. Forbidden = outputs using a banned variant. Numbering failures = LLM outputs that lost the `[n]` segment numbering (the text is kept but not aligned to segments; weak models do this more). Extra text = outputs much longer than the source needs or with markdown the source does not have (often an added explanation, a repeated sentence or invented content; review them). Cached input = share of input tokens read from the provider's prompt cache (billed at about a tenth). Cost / 1k items = mean cost of a successful item x 1,000; "not priced" = LiteLLM has no price for the model (usual for local models; set PARLANCE_LLM_USD_PER_1K_INPUT_TOKENS/_OUTPUT_TOKENS), and "(configured)" marks a cost from those rates. Quality columns exclude errored items.

## Scores with 95% intervals

| Pair | Mode | chrF | Term acc. | N (chrF / terms) |
|---|---|---|---|---|
| en->ja | llm[domain+glossary+register+context+memory+stable_prefix] | 77.7 [70.7, 84.9] | 100% [100%, 100%] | 26 / 24 |
| ja->en | llm[domain+glossary+register+context+memory+stable_prefix] | 69.5 [65.5, 73.4] | 100% [100%, 100%] | 24 / 22 |

Each cell reads `score [95% interval]`: a bootstrap over that mode's own successful items, so it shows how precisely one score is measured on this set. To compare modes use the paired differences below, which are tighter.

## Term consistency (same term, same rendering across the document)

| Variant | Pair | Document | Terms in 2+ items | Rendered one way | Share | Distinct renderings (mean) |
|---|---|---|---|---|---|---|
| `llm[domain+glossary+register+context+memory+stable_prefix]` | en->ja | insurance-act | 15 | 12 | 80% | 1.20 |
| `llm[domain+glossary+register+context+memory+stable_prefix]` | ja->en | insurance-act | 18 | 13 | 72% | 1.28 |

Terms = glossary and defined terms found in the source of at least two items of the document. A term is rendered one way when every occurrence uses the same rendering among its approved or pinned target, its forbidden variants and the renderings this run proposed; an output with none of them counts against it. Each public test set is one document per direction, so this covers one document.

## Needs-review flagging

| Mode | Pair | Signals used | Threshold | Flagged | Bad caught | chrF-bad caught | Term-bad caught | Bad among unflagged |
|---|---|---|---|---|---|---|---|---|
| llm[domain+glossary+register+context+memory+stable_prefix] | en->ja | signals | 0.50 | 3/26 (12%) | 0/3 (0%) | 0/3 (0%) | 0/0 (–) | 13% |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->ja | signals | 0.70 | 26/26 (100%) | 3/3 (100%) | 3/3 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->ja | signals | 0.80 | 26/26 (100%) | 3/3 (100%) | 3/3 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->ja | signals | 0.85 | 26/26 (100%) | 3/3 (100%) | 3/3 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->ja | signals | 0.90 | 26/26 (100%) | 3/3 (100%) | 3/3 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->ja | signals | 0.95 | 26/26 (100%) | 3/3 (100%) | 3/3 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | ja->en | signals | 0.50 | 3/24 (12%) | 1/5 (20%) | 1/5 (20%) | 0/0 (–) | 19% |
| llm[domain+glossary+register+context+memory+stable_prefix] | ja->en | signals | 0.70 | 24/24 (100%) | 5/5 (100%) | 5/5 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | ja->en | signals | 0.80 | 24/24 (100%) | 5/5 (100%) | 5/5 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | ja->en | signals | 0.85 | 24/24 (100%) | 5/5 (100%) | 5/5 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | ja->en | signals | 0.90 | 24/24 (100%) | 5/5 (100%) | 5/5 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | ja->en | signals | 0.95 | 24/24 (100%) | 5/5 (100%) | 5/5 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.50 | 6/50 (12%) | 1/8 (12%) | 1/8 (12%) | 0/0 (–) | 16% |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.70 | 50/50 (100%) | 8/8 (100%) | 8/8 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.80 | 50/50 (100%) | 8/8 (100%) | 8/8 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.85 | 50/50 (100%) | 8/8 (100%) | 8/8 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.90 | 50/50 (100%) | 8/8 (100%) | 8/8 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.95 | 50/50 (100%) | 8/8 (100%) | 8/8 (100%) | 0/0 (–) | – |

Unit: eval item (flagged if any of its segments needs review). Bad = sentence chrF below 60 against the reference (chrF-bad) or a labelled expected term missing or replaced by a forbidden variant (term-bad). A missed glossary term always flags, so term-bad recall is high by construction; chrF-bad is the independent test. Bad among unflagged = share of the items a reviewer would skip that are bad.

Translation memory: data/public/ja-v0.1/translation_memory.csv, 782 rows, embedder `hashing-trigram`, limit 3, min score 0.5. Leakage guard: Translation memory entries whose normalized source text occurs in the item's source, or whose normalized target text occurs in the item's reference, are never retrieved.
