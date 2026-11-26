# Parlance eval — 2026-11-26T14:59:58+00:00

- Dataset: `runs/par-177/sweep-data/test_set.jsonl` (311 items, origin: public, sha256 `accc6c364617`)
- LLM: `anthropic/claude-sonnet-5-5` (requested temperature 0.0)
- Prompt template: `translate.v1@8efe4b52`
- Concurrency: 4 model calls at a time; 0 rate-limit retries
- Git: `70a95f9`

| Pair | Mode | N | chrF | Term acc. | TM hit rate | Forbidden | Errors | Numbering failures | Extra text | Avg latency (ms) | Cached input | Cost (USD) | Cost / 1k items (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| en->th | full | 311 | 78.4 | 100% | 59% | 0 | 0 | 0 (0%) | 0 (0%) | 2067 | 0% | 1.2492 | 4.02 |
| en->th | llm[domain+glossary+register+context+memory+window] | 311 | 79.0 | 100% | 59% | 0 | 0 | 1 (0%) | 1 (0%) | 2021 | 0% | 1.7172 | 5.52 |

Term acc. = labelled expected terms rendered with the approved translation (micro-average). TM hit rate = items whose prompt had at least one translation memory example. Forbidden = outputs using a banned variant. Numbering failures = LLM outputs that lost the `[n]` segment numbering (the text is kept but not aligned to segments; weak models do this more). Extra text = outputs much longer than the source needs or with markdown the source does not have (often an added explanation, a repeated sentence or invented content; review them). Cached input = share of input tokens read from the provider's prompt cache (billed at about a tenth). Cost / 1k items = mean cost of a successful item x 1,000; "not priced" = LiteLLM has no price for the model (usual for local models; set PARLANCE_LLM_USD_PER_1K_INPUT_TOKENS/_OUTPUT_TOKENS), and "(configured)" marks a cost from those rates. Quality columns exclude errored items.

## Scores with 95% intervals

| Pair | Mode | chrF | Term acc. | N (chrF / terms) |
|---|---|---|---|---|
| en->th | full | 78.4 [77.2, 79.5] | 100% [100%, 100%] | 311 / 187 |
| en->th | llm[domain+glossary+register+context+memory+window] | 79.0 [77.8, 80.0] | 100% [100%, 100%] | 311 / 187 |

Each cell reads `score [95% interval]`: a bootstrap over that mode's own successful items, so it shows how precisely one score is measured on this set. To compare modes use the paired differences below, which are tighter.

## Feature contribution (`full` minus `full-minus-<feature>`)

> Add `full-minus-context`, `full-minus-domain`, `full-minus-glossary`, `full-minus-memory`, `full-minus-register` to `--modes` (or run `--ablation`) to measure every feature's contribution.

## Term consistency (same term, same rendering across the document)

| Variant | Pair | Document | Terms in 2+ items | Rendered one way | Share | Distinct renderings (mean) |
|---|---|---|---|---|---|---|
| `full` | en->th | life-act | 28 | 26 | 93% | 1.07 |
| `llm[domain+glossary+register+context+memory+window]` | en->th | life-act | 28 | 26 | 93% | 1.07 |

Terms = glossary and defined terms found in the source of at least two items of the document. A term is rendered one way when every occurrence uses the same rendering among its approved or pinned target, its forbidden variants and the renderings this run proposed; an output with none of them counts against it. Each public test set is one document per direction, so this covers one document.

## Needs-review flagging

| Mode | Pair | Signals used | Threshold | Flagged | Bad caught | chrF-bad caught | Term-bad caught | Bad among unflagged |
|---|---|---|---|---|---|---|---|---|
| full | en->th | signals | 0.50 | 11/311 (4%) | 0/34 (0%) | 0/34 (0%) | 0/0 (–) | 11% |
| full | en->th | signals | 0.70 | 311/311 (100%) | 34/34 (100%) | 34/34 (100%) | 0/0 (–) | – |
| full | en->th | signals | 0.80 | 311/311 (100%) | 34/34 (100%) | 34/34 (100%) | 0/0 (–) | – |
| full | en->th | signals | 0.85 | 311/311 (100%) | 34/34 (100%) | 34/34 (100%) | 0/0 (–) | – |
| full | en->th | signals | 0.90 | 311/311 (100%) | 34/34 (100%) | 34/34 (100%) | 0/0 (–) | – |
| full | en->th | signals | 0.95 | 311/311 (100%) | 34/34 (100%) | 34/34 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+window] | en->th | signals | 0.50 | 11/311 (4%) | 0/20 (0%) | 0/20 (0%) | 0/0 (–) | 7% |
| llm[domain+glossary+register+context+memory+window] | en->th | signals | 0.70 | 311/311 (100%) | 20/20 (100%) | 20/20 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+window] | en->th | signals | 0.80 | 311/311 (100%) | 20/20 (100%) | 20/20 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+window] | en->th | signals | 0.85 | 311/311 (100%) | 20/20 (100%) | 20/20 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+window] | en->th | signals | 0.90 | 311/311 (100%) | 20/20 (100%) | 20/20 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+window] | en->th | signals | 0.95 | 311/311 (100%) | 20/20 (100%) | 20/20 (100%) | 0/0 (–) | – |

Unit: eval item (flagged if any of its segments needs review). Bad = sentence chrF below 60 against the reference (chrF-bad) or a labelled expected term missing or replaced by a forbidden variant (term-bad). A missed glossary term always flags, so term-bad recall is high by construction; chrF-bad is the independent test. Bad among unflagged = share of the items a reviewer would skip that are bad.

Translation memory: data/public/v0.2/translation_memory.csv, 118 rows, embedder `hashing-trigram`, limit 3, min score 0.5. Leakage guard: Translation memory entries whose normalized source text occurs in the item's source, or whose normalized target text occurs in the item's reference, are never retrieved.
