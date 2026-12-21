# Parlance eval — 2026-12-21T02:46:18+00:00

- Dataset: `data/public/th-native-general-v0.1/test_set.forward.jsonl` (48 items, origin: public, sha256 `fb4e19be839b`)
- LLM: `anthropic/claude-sonnet-5-5` (requested temperature 0.0)
- Prompt template: `translate.v1@8efe4b52`
- Concurrency: 8 model calls at a time; 0 rate-limit retries
- Git: `b836338-dirty`

> **Native review pending for 48 of 48 items.** References and expected terms of those items are not yet confirmed by a native speaker; treat the numbers as preliminary.

| Pair | Mode | N | chrF | Term acc. | TM hit rate | Forbidden | Errors | Numbering failures | Extra text | Avg latency (ms) | Cached input | Cost (USD) | Cost / 1k items (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| th->en | llm[register+context+stable_prefix] | 48 | 0.0 | – | – | 0 | 0 | 0 (0%) | 0 (0%) | 2809 | 0% | 0.1735 | 3.61 |

Term acc. = labelled expected terms rendered with the approved translation (micro-average). TM hit rate = items whose prompt had at least one translation memory example. Forbidden = outputs using a banned variant. Numbering failures = LLM outputs that lost the `[n]` segment numbering (the text is kept but not aligned to segments; weak models do this more). Extra text = outputs much longer than the source needs or with markdown the source does not have (often an added explanation, a repeated sentence or invented content; review them). Cached input = share of input tokens read from the provider's prompt cache (billed at about a tenth). Cost / 1k items = mean cost of a successful item x 1,000; "not priced" = LiteLLM has no price for the model (usual for local models; set PARLANCE_LLM_USD_PER_1K_INPUT_TOKENS/_OUTPUT_TOKENS), and "(configured)" marks a cost from those rates. Quality columns exclude errored items.

## Scores with 95% intervals

| Pair | Mode | chrF | Term acc. | N (chrF / terms) |
|---|---|---|---|---|
| th->en | llm[register+context+stable_prefix] | 0.0 [0.0, 0.0] | – | 48 / 0 |

Each cell reads `score [95% interval]`: a bootstrap over that mode's own successful items, so it shows how precisely one score is measured on this set. To compare modes use the paired differences below, which are tighter.

## Speed

| Pair | Mode | Item ms p50 / p95 | Segment ms p50 / p95 | Model ms / segment p50 | Document ms mean | Calls / segment | Tokens in / out per segment | Cost / 1k segments (USD) | Retries (ms) |
|---|---|---|---|---|---|---|---|---|---|
| th->en | llm[register+context+stable_prefix] | 2,705 / 7,720 | 489 / 2,015 | 448 | 21,024 | 0.17 | 102 / 40 | 0.607 | 0 (0.0) |

Item ms = an item's wall-clock time end to end (its document's context step when it ran it, the translation and every check), without rate-limited attempts and backoff waits (Retries). Segment ms = item time over its segments. Model ms = the draft, critique, refine and naturalize calls only. Document ms = the summed item times of a document (compute time: with concurrency the items overlap). p50 and p95 are over items. Measured at concurrency 8 on Windows-11-10.0.26300-SP0, 20 CPUs; numbers from other machines or concurrency do not compare. Full numbers: `speed.json`.

Milliseconds per segment by stage (retrieve = segment, glossary, memory and prompt build; naturalize = the rewrite call; check = terms, facts and output checks and the naturalize guard):

| Pair | Mode | retrieve | translate | check |
|---|---|---|---|---|
| th->en | llm[register+context+stable_prefix] | 116 | 471 | 0.7 |

## Needs-review flagging

| Mode | Pair | Signals used | Threshold | Flagged | Bad caught | chrF-bad caught | Term-bad caught | Bad among unflagged |
|---|---|---|---|---|---|---|---|---|
| llm[register+context+stable_prefix] | th->en | signals | 0.50 | 4/48 (8%) | 4/48 (8%) | 4/48 (8%) | 0/0 (–) | 100% |
| llm[register+context+stable_prefix] | th->en | signals | 0.70 | 48/48 (100%) | 48/48 (100%) | 48/48 (100%) | 0/0 (–) | – |
| llm[register+context+stable_prefix] | th->en | signals | 0.80 | 48/48 (100%) | 48/48 (100%) | 48/48 (100%) | 0/0 (–) | – |
| llm[register+context+stable_prefix] | th->en | signals | 0.85 | 48/48 (100%) | 48/48 (100%) | 48/48 (100%) | 0/0 (–) | – |
| llm[register+context+stable_prefix] | th->en | signals | 0.90 | 48/48 (100%) | 48/48 (100%) | 48/48 (100%) | 0/0 (–) | – |
| llm[register+context+stable_prefix] | th->en | signals | 0.95 | 48/48 (100%) | 48/48 (100%) | 48/48 (100%) | 0/0 (–) | – |

Unit: eval item (flagged if any of its segments needs review). Bad = sentence chrF below 60 against the reference (chrF-bad) or a labelled expected term missing or replaced by a forbidden variant (term-bad). A missed glossary term always flags, so term-bad recall is high by construction; chrF-bad is the independent test. Bad among unflagged = share of the items a reviewer would skip that are bad.

Translation memory: none, 0 rows, embedder `–`, limit 3, min score 0.5. Leakage guard: Translation memory entries whose normalized source text occurs in the item's source, or whose normalized target text occurs in the item's reference, are never retrieved.
