# Parlance eval — 2026-12-21T02:47:05+00:00

- Dataset: `data/public/th-native-general-v0.1/test_set.back.jsonl` (48 items, origin: public, sha256 `8b38f15fce51`)
- LLM: `anthropic/claude-sonnet-5-5` (requested temperature 0.0)
- Prompt template: `translate.v1@8efe4b52`
- Concurrency: 8 model calls at a time; 0 rate-limit retries
- Git: `b836338-dirty`

> **Native review pending for 48 of 48 items.** References and expected terms of those items are not yet confirmed by a native speaker; treat the numbers as preliminary.

| Pair | Mode | N | chrF | Term acc. | TM hit rate | Forbidden | Errors | Numbering failures | Extra text | Avg latency (ms) | Cached input | Cost (USD) | Cost / 1k items (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| en->th | llm[register+context+naturalize+stable_prefix] | 48 | 65.4 | – | – | 0 | 0 | 0 (0%) | 0 (0%) | 10217 | 24% | 0.9774 | 20.36 |
| en->th | llm[register+context+stable_prefix] | 48 | 67.0 | – | – | 0 | 0 | 0 (0%) | 0 (0%) | 3842 | 0% | 0.2558 | 5.33 |

Term acc. = labelled expected terms rendered with the approved translation (micro-average). TM hit rate = items whose prompt had at least one translation memory example. Forbidden = outputs using a banned variant. Numbering failures = LLM outputs that lost the `[n]` segment numbering (the text is kept but not aligned to segments; weak models do this more). Extra text = outputs much longer than the source needs or with markdown the source does not have (often an added explanation, a repeated sentence or invented content; review them). Cached input = share of input tokens read from the provider's prompt cache (billed at about a tenth). Cost / 1k items = mean cost of a successful item x 1,000; "not priced" = LiteLLM has no price for the model (usual for local models; set PARLANCE_LLM_USD_PER_1K_INPUT_TOKENS/_OUTPUT_TOKENS), and "(configured)" marks a cost from those rates. Quality columns exclude errored items.

## Scores with 95% intervals

| Pair | Mode | chrF | Term acc. | N (chrF / terms) |
|---|---|---|---|---|
| en->th | llm[register+context+naturalize+stable_prefix] | 65.4 [63.6, 67.1] | – | 48 / 0 |
| en->th | llm[register+context+stable_prefix] | 67.0 [65.1, 68.7] | – | 48 / 0 |

Each cell reads `score [95% interval]`: a bootstrap over that mode's own successful items, so it shows how precisely one score is measured on this set. To compare modes use the paired differences below, which are tighter.

## Comparisons (variant minus `vs`)

| Pair | Variant | vs | Δ chrF | Δ Term acc. (pp) | Δ Forbidden | Δ Cost / segment (USD) | Δ Avg latency / segment (ms) | Errors (variant / vs) | p chrF | p Term | Paired N |
|---|---|---|---|---|---|---|---|---|---|---|---|
| en->th | llm[register+context+naturalize+stable_prefix] | llm[register+context+stable_prefix] | -1.6 [-2.9, -0.3] * | – | +0 | +0.00424 | +1800 | 0 / 0 | 0.021 | – | 48 |

Pairs from `--compare A:B`, plus each `refine`, `naturalize` or `language_pack` variant against the same features without that pass. Δ Cost and Δ Avg latency are per segment, over each variant's own successful items as in the main table (latency is model time: draft, critic, refine and naturalize calls, not the quality estimate; cost covers every call, the quality estimate included); a positive value is what the variant adds. Errored items are excluded.

## Naturalize pass (rewrite to read natively, kept only if the checks still pass)

| Pair | Variant | Items | Segments | Sent | Rewritten | Accepted | Rejected | Acceptance rate | Rejection reasons | Fallbacks | Rewrite cost (USD) | Meaning-checked | Meaning-check cost (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| en->th | llm[register+context+naturalize+stable_prefix] | 48 | 170 | 170 | 128 | 89 | 39 | 70% | meaning:neighbour 24, meaning:changed 6, meaning:dropped 5, meaning:added 3, omission 1 | 0 | 0.3593 | 127 | 0.3597 |

Sent = segments sent to the rewrite. Rewritten = segments the model returned changed; the guard judged each. Accepted = rewrites kept; Rejected = rewrites refused, whose segments keep the draft. Acceptance rate = accepted / rewritten (– when nothing was rewritten). Rejection reasons = rejected rewrites per reason, most frequent first: the name of a gate that fails on the rewrite with evidence the draft did not have (`negation` also when the rewrite adds or drops a negation), `length` (far shorter or longer than the draft), `terms` (an expected term the draft had is lost), `forbidden` (a forbidden variant the draft did not use), `guard_error` (a check failed) or `document:<gate>` / `document:terms` (the kept rewrites together made the whole text worse, so all were dropped), `meaning:added` / `meaning:dropped` / `meaning:changed` (the meaning check found the rewrite says something the source does not, and the draft did not), `meaning:neighbour` (next to such a rewrite, so kept with it) or `meaning_check_error` (the check failed); a rewrite with two reasons counts in both. Fallbacks = items where the pass kept every draft because the rewrite or the meaning check failed, lost its numbering, returned an empty or merged segment or was skipped (not the same as nothing to change). Rewrite cost = the rewrite calls only; Meaning-checked = rewrites the guard accepted and the meaning check judged, and its cost (both already in the main table's cost); "unknown" = some calls had no price.

## Speed

| Pair | Mode | Item ms p50 / p95 | Segment ms p50 / p95 | Model ms / segment p50 | Document ms mean | Calls / segment | Tokens in / out per segment | Cost / 1k segments (USD) | Retries (ms) |
|---|---|---|---|---|---|---|---|---|---|
| en->th | llm[register+context+stable_prefix] | 3,739 / 5,778 | 1,242 / 2,426 | 1,241 | 23,080 | 0.28 | 136 / 123 | 1.505 | 0 (0.0) |
| en->th | llm[register+context+naturalize+stable_prefix] | 9,578 / 16,294 | 3,104 / 6,556 | 3,079 | 61,785 | 0.84 | 809 / 344 | 5.749 | 0 (0.0) |

Item ms = an item's wall-clock time end to end (its document's context step when it ran it, the translation and every check), without rate-limited attempts and backoff waits (Retries). Segment ms = item time over its segments. Model ms = the draft, critique, refine and naturalize calls only. Document ms = the summed item times of a document (compute time: with concurrency the items overlap). p50 and p95 are over items. Measured at concurrency 8 on Windows-11-10.0.26300-SP0, 20 CPUs; numbers from other machines or concurrency do not compare. Full numbers: `speed.json`.

Milliseconds per segment by stage (retrieve = segment, glossary, memory and prompt build; naturalize = the rewrite call; check = terms, facts and output checks and the naturalize guard):

| Pair | Mode | retrieve | translate | naturalize | check |
|---|---|---|---|---|---|
| en->th | llm[register+context+stable_prefix] | 0.1 | 1,085 | – | 1.2 |
| en->th | llm[register+context+naturalize+stable_prefix] | 0.0 | 1,077 | 1,808 | 23 |

Δ chrF and Δ Term acc. cells read `difference [95% interval]`, computed on the items both modes translated (Paired N; term accuracy uses only the items with labelled terms). `*` marks a difference with p < 0.05 after Holm correction within each table, language pair and metric. p chrF and p Term are those corrected p-values (paired approximate randomization); raw p-values are in `comparisons.json`.

> **Small sample.** Some comparisons have fewer than 50 paired items (smallest: 48). Intervals are wide and a difference that is not marked `*` may still be real; treat these as rough.

## Needs-review flagging

| Mode | Pair | Signals used | Threshold | Flagged | Bad caught | chrF-bad caught | Term-bad caught | Bad among unflagged |
|---|---|---|---|---|---|---|---|---|
| llm[register+context+stable_prefix] | en->th | signals | 0.50 | 3/48 (6%) | 0/6 (0%) | 0/6 (0%) | 0/0 (–) | 13% |
| llm[register+context+stable_prefix] | en->th | signals | 0.70 | 48/48 (100%) | 6/6 (100%) | 6/6 (100%) | 0/0 (–) | – |
| llm[register+context+stable_prefix] | en->th | signals | 0.80 | 48/48 (100%) | 6/6 (100%) | 6/6 (100%) | 0/0 (–) | – |
| llm[register+context+stable_prefix] | en->th | signals | 0.85 | 48/48 (100%) | 6/6 (100%) | 6/6 (100%) | 0/0 (–) | – |
| llm[register+context+stable_prefix] | en->th | signals | 0.90 | 48/48 (100%) | 6/6 (100%) | 6/6 (100%) | 0/0 (–) | – |
| llm[register+context+stable_prefix] | en->th | signals | 0.95 | 48/48 (100%) | 6/6 (100%) | 6/6 (100%) | 0/0 (–) | – |
| llm[register+context+naturalize+stable_prefix] | en->th | signals | 0.50 | 3/48 (6%) | 0/9 (0%) | 0/9 (0%) | 0/0 (–) | 20% |
| llm[register+context+naturalize+stable_prefix] | en->th | signals | 0.70 | 48/48 (100%) | 9/9 (100%) | 9/9 (100%) | 0/0 (–) | – |
| llm[register+context+naturalize+stable_prefix] | en->th | signals | 0.80 | 48/48 (100%) | 9/9 (100%) | 9/9 (100%) | 0/0 (–) | – |
| llm[register+context+naturalize+stable_prefix] | en->th | signals | 0.85 | 48/48 (100%) | 9/9 (100%) | 9/9 (100%) | 0/0 (–) | – |
| llm[register+context+naturalize+stable_prefix] | en->th | signals | 0.90 | 48/48 (100%) | 9/9 (100%) | 9/9 (100%) | 0/0 (–) | – |
| llm[register+context+naturalize+stable_prefix] | en->th | signals | 0.95 | 48/48 (100%) | 9/9 (100%) | 9/9 (100%) | 0/0 (–) | – |

Unit: eval item (flagged if any of its segments needs review). Bad = sentence chrF below 60 against the reference (chrF-bad) or a labelled expected term missing or replaced by a forbidden variant (term-bad). A missed glossary term always flags, so term-bad recall is high by construction; chrF-bad is the independent test. Bad among unflagged = share of the items a reviewer would skip that are bad.

Translation memory: none, 0 rows, embedder `–`, limit 3, min score 0.5. Leakage guard: Translation memory entries whose normalized source text occurs in the item's source, or whose normalized target text occurs in the item's reference, are never retrieved.
