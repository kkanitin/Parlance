# Parlance eval — 2026-12-19T14:31:52+00:00

- Dataset: `data/public/lyrics-native-v0.1/test_set.forward.jsonl` (65 items, origin: public, sha256 `ca289ff9537b`)
- LLM: `anthropic/claude-sonnet-5-5` (requested temperature 0.0)
- Prompt template: `translate.v1@8efe4b52`
- Concurrency: 8 model calls at a time; 0 rate-limit retries
- Git: `72f7148`

> **Native review pending for 65 of 65 items.** References and expected terms of those items are not yet confirmed by a native speaker; treat the numbers as preliminary.

| Pair | Mode | N | chrF | Term acc. | TM hit rate | Forbidden | Errors | Numbering failures | Extra text | Avg latency (ms) | Cached input | Cost (USD) | Cost / 1k items (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| en->th | llm[register+context+stable_prefix] | 48 | 0.0 | – | – | 0 | 0 | 0 (0%) | 3 (6%) | 2633 | 0% | 0.1442 | 3.00 |
| th->en | llm[register+context+stable_prefix] | 17 | 0.0 | – | – | 0 | 0 | 0 (0%) | 2 (12%) | 4966 | 0% | 0.0849 | 5.00 |

Term acc. = labelled expected terms rendered with the approved translation (micro-average). TM hit rate = items whose prompt had at least one translation memory example. Forbidden = outputs using a banned variant. Numbering failures = LLM outputs that lost the `[n]` segment numbering (the text is kept but not aligned to segments; weak models do this more). Extra text = outputs much longer than the source needs or with markdown the source does not have (often an added explanation, a repeated sentence or invented content; review them). Cached input = share of input tokens read from the provider's prompt cache (billed at about a tenth). Cost / 1k items = mean cost of a successful item x 1,000; "not priced" = LiteLLM has no price for the model (usual for local models; set PARLANCE_LLM_USD_PER_1K_INPUT_TOKENS/_OUTPUT_TOKENS), and "(configured)" marks a cost from those rates. Quality columns exclude errored items.

## Scores with 95% intervals

| Pair | Mode | chrF | Term acc. | N (chrF / terms) |
|---|---|---|---|---|
| en->th | llm[register+context+stable_prefix] | 0.0 [0.0, 0.0] | – | 48 / 0 |
| th->en | llm[register+context+stable_prefix] | 0.0 [0.0, 0.0] | – | 17 / 0 |

Each cell reads `score [95% interval]`: a bootstrap over that mode's own successful items, so it shows how precisely one score is measured on this set. To compare modes use the paired differences below, which are tighter.

## Speed

| Pair | Mode | Item ms p50 / p95 | Segment ms p50 / p95 | Model ms / segment p50 | Document ms mean | Calls / segment | Tokens in / out per segment | Cost / 1k segments (USD) | Retries (ms) |
|---|---|---|---|---|---|---|---|---|---|
| th->en | llm[register+context+stable_prefix] | 6,998 / 11,114 | 1,999 / 8,981 | 1,826 | 9,660 | 0.33 | 153 / 136 | 1.665 | 0 (0.0) |
| en->th | llm[register+context+stable_prefix] | 2,239 / 4,563 | 2,095 / 4,344 | 2,094 | 12,649 | 0.73 | 303 / 158 | 2.185 | 0 (0.0) |

Item ms = an item's wall-clock time end to end (its document's context step when it ran it, the translation and every check), without rate-limited attempts and backoff waits (Retries). Segment ms = item time over its segments. Model ms = the draft, critique and refine calls only. Document ms = the summed item times of a document (compute time: with concurrency the items overlap). p50 and p95 are over items. Measured at concurrency 8 on Windows-11-10.0.26300-SP0, 20 CPUs; numbers from other machines or concurrency do not compare. Full numbers: `speed.json`.

Milliseconds per segment by stage (retrieve = segment, glossary, memory and prompt build; check = terms, facts and output checks):

| Pair | Mode | retrieve | translate | check |
|---|---|---|---|---|
| th->en | llm[register+context+stable_prefix] | 617 | 1,655 | 1.1 |
| en->th | llm[register+context+stable_prefix] | 0.1 | 1,915 | 1.1 |

## Needs-review flagging

| Mode | Pair | Signals used | Threshold | Flagged | Bad caught | chrF-bad caught | Term-bad caught | Bad among unflagged |
|---|---|---|---|---|---|---|---|---|
| llm[register+context+stable_prefix] | en->th | signals | 0.50 | 3/48 (6%) | 3/48 (6%) | 3/48 (6%) | 0/0 (–) | 100% |
| llm[register+context+stable_prefix] | en->th | signals | 0.70 | 48/48 (100%) | 48/48 (100%) | 48/48 (100%) | 0/0 (–) | – |
| llm[register+context+stable_prefix] | en->th | signals | 0.80 | 48/48 (100%) | 48/48 (100%) | 48/48 (100%) | 0/0 (–) | – |
| llm[register+context+stable_prefix] | en->th | signals | 0.85 | 48/48 (100%) | 48/48 (100%) | 48/48 (100%) | 0/0 (–) | – |
| llm[register+context+stable_prefix] | en->th | signals | 0.90 | 48/48 (100%) | 48/48 (100%) | 48/48 (100%) | 0/0 (–) | – |
| llm[register+context+stable_prefix] | en->th | signals | 0.95 | 48/48 (100%) | 48/48 (100%) | 48/48 (100%) | 0/0 (–) | – |
| llm[register+context+stable_prefix] | th->en | signals | 0.50 | 2/17 (12%) | 2/17 (12%) | 2/17 (12%) | 0/0 (–) | 100% |
| llm[register+context+stable_prefix] | th->en | signals | 0.70 | 17/17 (100%) | 17/17 (100%) | 17/17 (100%) | 0/0 (–) | – |
| llm[register+context+stable_prefix] | th->en | signals | 0.80 | 17/17 (100%) | 17/17 (100%) | 17/17 (100%) | 0/0 (–) | – |
| llm[register+context+stable_prefix] | th->en | signals | 0.85 | 17/17 (100%) | 17/17 (100%) | 17/17 (100%) | 0/0 (–) | – |
| llm[register+context+stable_prefix] | th->en | signals | 0.90 | 17/17 (100%) | 17/17 (100%) | 17/17 (100%) | 0/0 (–) | – |
| llm[register+context+stable_prefix] | th->en | signals | 0.95 | 17/17 (100%) | 17/17 (100%) | 17/17 (100%) | 0/0 (–) | – |
| llm[register+context+stable_prefix] | all | signals | 0.50 | 5/65 (8%) | 5/65 (8%) | 5/65 (8%) | 0/0 (–) | 100% |
| llm[register+context+stable_prefix] | all | signals | 0.70 | 65/65 (100%) | 65/65 (100%) | 65/65 (100%) | 0/0 (–) | – |
| llm[register+context+stable_prefix] | all | signals | 0.80 | 65/65 (100%) | 65/65 (100%) | 65/65 (100%) | 0/0 (–) | – |
| llm[register+context+stable_prefix] | all | signals | 0.85 | 65/65 (100%) | 65/65 (100%) | 65/65 (100%) | 0/0 (–) | – |
| llm[register+context+stable_prefix] | all | signals | 0.90 | 65/65 (100%) | 65/65 (100%) | 65/65 (100%) | 0/0 (–) | – |
| llm[register+context+stable_prefix] | all | signals | 0.95 | 65/65 (100%) | 65/65 (100%) | 65/65 (100%) | 0/0 (–) | – |

Unit: eval item (flagged if any of its segments needs review). Bad = sentence chrF below 60 against the reference (chrF-bad) or a labelled expected term missing or replaced by a forbidden variant (term-bad). A missed glossary term always flags, so term-bad recall is high by construction; chrF-bad is the independent test. Bad among unflagged = share of the items a reviewer would skip that are bad.

Translation memory: none, 0 rows, embedder `–`, limit 3, min score 0.5. Leakage guard: Translation memory entries whose normalized source text occurs in the item's source, or whose normalized target text occurs in the item's reference, are never retrieved.
