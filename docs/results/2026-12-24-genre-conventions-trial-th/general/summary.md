# Parlance eval — 2026-12-24T09:19:47+00:00

- Dataset: `data/public/th-native-general-v0.1/test_set.back.jsonl` (48 items, origin: public, sha256 `8b38f15fce51`)
- LLM: `anthropic/claude-sonnet-5-5` (requested temperature 0.0)
- Prompt template: `translate.v1@8efe4b52`
- Concurrency: 8 model calls at a time; 0 rate-limit retries
- Git: `75a8a75-dirty`

> **Native review pending for 48 of 48 items.** References and expected terms of those items are not yet confirmed by a native speaker; treat the numbers as preliminary.

| Pair | Mode | N | chrF | Term acc. | TM hit rate | Forbidden | Errors | Numbering failures | Extra text | Avg latency (ms) | Cached input | Cost (USD) | Cost / 1k items (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| en->th | llm[register+context+genre_conventions+locale_formatting+stable_prefix] | 48 | 67.8 | – | – | 0 | 0 | 0 (0%) | 0 (0%) | 3692 | 83% | 0.2185 | 4.55 |
| en->th | llm[register+context+locale_formatting+stable_prefix] | 48 | 66.7 | – | – | 0 | 0 | 0 (0%) | 0 (0%) | 3563 | 0% | 0.2378 | 4.95 |
| en->th | llm[register+context+naturalize+genre_conventions+genre_rewrite+locale_formatting+stable_prefix] | 48 | 64.7 | – | – | 0 | 0 | 0 (0%) | 0 (0%) | 10073 | 68% | 0.8426 | 17.56 |
| en->th | llm[register+context+naturalize+genre_rewrite+locale_formatting+stable_prefix] | 48 | 66.5 | – | – | 0 | 0 | 0 (0%) | 0 (0%) | 9622 | 53% | 0.8480 | 17.67 |

Term acc. = labelled expected terms rendered with the approved translation (micro-average). TM hit rate = items whose prompt had at least one translation memory example. Forbidden = outputs using a banned variant. Numbering failures = LLM outputs that lost the `[n]` segment numbering (the text is kept but not aligned to segments; weak models do this more). Extra text = outputs much longer than the source needs or with markdown the source does not have (often an added explanation, a repeated sentence or invented content; review them). Cached input = share of input tokens read from the provider's prompt cache (billed at about a tenth). Cost / 1k items = mean cost of a successful item x 1,000; "not priced" = LiteLLM has no price for the model (usual for local models; set PARLANCE_LLM_USD_PER_1K_INPUT_TOKENS/_OUTPUT_TOKENS), and "(configured)" marks a cost from those rates. Quality columns exclude errored items.

## Scores with 95% intervals

| Pair | Mode | chrF | Term acc. | N (chrF / terms) |
|---|---|---|---|---|
| en->th | llm[register+context+genre_conventions+locale_formatting+stable_prefix] | 67.8 [65.7, 70.0] | – | 48 / 0 |
| en->th | llm[register+context+locale_formatting+stable_prefix] | 66.7 [64.7, 68.5] | – | 48 / 0 |
| en->th | llm[register+context+naturalize+genre_conventions+genre_rewrite+locale_formatting+stable_prefix] | 64.7 [62.6, 66.5] | – | 48 / 0 |
| en->th | llm[register+context+naturalize+genre_rewrite+locale_formatting+stable_prefix] | 66.5 [64.7, 68.1] | – | 48 / 0 |

Each cell reads `score [95% interval]`: a bootstrap over that mode's own successful items, so it shows how precisely one score is measured on this set. To compare modes use the paired differences below, which are tighter.

## Comparisons (variant minus `vs`)

| Pair | Variant | vs | Δ chrF | Δ Term acc. (pp) | Δ Forbidden | Δ Cost / segment (USD) | Δ Avg latency / segment (ms) | Errors (variant / vs) | p chrF | p Term | Paired N |
|---|---|---|---|---|---|---|---|---|---|---|---|
| en->th | llm[register+context+genre_conventions+locale_formatting+stable_prefix] | llm[register+context+locale_formatting+stable_prefix] | +1.2 [+0.2, +2.2] | – | +0 | -0.00011 | +36 | 0 / 0 | 0.066 | – | 48 |
| en->th | llm[register+context+naturalize+genre_rewrite+locale_formatting+stable_prefix] | llm[register+context+locale_formatting+stable_prefix] | -0.2 [-1.2, +0.9] | – | +0 | +0.00359 | +1711 | 0 / 0 | 0.766 | – | 48 |
| en->th | llm[register+context+naturalize+genre_conventions+genre_rewrite+locale_formatting+stable_prefix] | llm[register+context+locale_formatting+stable_prefix] | -2.0 [-3.2, -0.7] * | – | +0 | +0.00356 | +1838 | 0 / 0 | 0.009 | – | 48 |
| en->th | llm[register+context+naturalize+genre_conventions+genre_rewrite+locale_formatting+stable_prefix] | llm[register+context+naturalize+genre_rewrite+locale_formatting+stable_prefix] | -1.8 [-3.0, -0.7] * | – | +0 | -0.00003 | +127 | 0 / 0 | 0.009 | – | 48 |

Pairs from `--compare A:B`, plus each `refine`, `naturalize`, `language_pack`, `genre_conventions`, `genre_rewrite` or `locale_formatting` variant against the same features without it. Δ Cost and Δ Avg latency are per segment, over each variant's own successful items as in the main table (latency is model time: draft, critic, refine and naturalize calls, not the quality estimate; cost covers every call, the quality estimate included); a positive value is what the variant adds. Errored items are excluded.

## Naturalize pass (rewrite to read natively, kept only if the checks still pass)

| Pair | Variant | Items | Segments | Sent | Rewritten | Accepted | Rejected | Acceptance rate | Rejection reasons | Fallbacks | Rewrite cost (USD) | Meaning-checked | Meaning-check cost (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| en->th | llm[register+context+naturalize+genre_conventions+genre_rewrite+locale_formatting+stable_prefix] | 48 | 170 | 170 | 123 | 93 | 30 | 76% | meaning:neighbour 19, meaning:dropped 6, meaning:changed 3, meaning:added 2 | 0 | 0.2445 | 123 | 0.3622 |
| en->th | llm[register+context+naturalize+genre_rewrite+locale_formatting+stable_prefix] | 48 | 170 | 170 | 133 | 93 | 40 | 70% | meaning:neighbour 24, meaning:changed 5, meaning:added 4, meaning:dropped 4, facts 1, length 1, negation 1 | 0 | 0.2604 | 130 | 0.3491 |

Sent = segments sent to the rewrite. Rewritten = segments the model returned changed; the guard judged each. Accepted = rewrites kept; Rejected = rewrites refused, whose segments keep the draft. Acceptance rate = accepted / rewritten (– when nothing was rewritten). Rejection reasons = rejected rewrites per reason, most frequent first: the name of a gate that fails on the rewrite with evidence the draft did not have (`negation` also when the rewrite adds or drops a negation), `length` (far shorter or longer than the draft), `terms` (an expected term the draft had is lost), `forbidden` (a forbidden variant the draft did not use), `guard_error` (a check failed) or `document:<gate>` / `document:terms` (the kept rewrites together made the whole text worse, so all were dropped), `meaning:added` / `meaning:dropped` / `meaning:changed` (the meaning check found the rewrite says something the source does not, and the draft did not), `meaning:neighbour` (next to such a rewrite, so kept with it) or `meaning_check_error` (the check failed); a rewrite with two reasons counts in both. Fallbacks = items where the pass kept every draft because the rewrite or the meaning check failed, lost its numbering, returned an empty or merged segment or was skipped (not the same as nothing to change). Rewrite cost = the rewrite calls only; Meaning-checked = rewrites the guard accepted and the meaning check judged, and its cost (both already in the main table's cost); "unknown" = some calls had no price.

## Speed

| Pair | Mode | Item ms p50 / p95 | Segment ms p50 / p95 | Model ms / segment p50 | Document ms mean | Calls / segment | Tokens in / out per segment | Cost / 1k segments (USD) | Retries (ms) |
|---|---|---|---|---|---|---|---|---|---|
| en->th | llm[register+context+locale_formatting+stable_prefix] | 3,547 / 4,992 | 1,109 / 2,135 | 1,107 | 21,406 | 0.28 | 136 / 113 | 1.399 | 0 (0.0) |
| en->th | llm[register+context+genre_conventions+locale_formatting+stable_prefix] | 3,729 / 5,391 | 1,157 / 2,444 | 1,155 | 22,182 | 0.28 | 377 / 113 | 1.285 | 0 (0.0) |
| en->th | llm[register+context+naturalize+genre_rewrite+locale_formatting+stable_prefix] | 9,684 / 13,229 | 3,219 / 6,613 | 3,199 | 58,152 | 0.85 | 1,058 / 291 | 4.988 | 0 (0.0) |
| en->th | llm[register+context+naturalize+genre_conventions+genre_rewrite+locale_formatting+stable_prefix] | 10,375 / 13,184 | 3,055 / 6,773 | 3,041 | 60,785 | 0.84 | 1,280 / 298 | 4.957 | 0 (0.0) |

Item ms = an item's wall-clock time end to end (its document's context step when it ran it, the translation and every check), without rate-limited attempts and backoff waits (Retries). Segment ms = item time over its segments. Model ms = the draft, critique, refine and naturalize calls only. Document ms = the summed item times of a document (compute time: with concurrency the items overlap). p50 and p95 are over items. Measured at concurrency 8 on Windows-11-10.0.26300-SP0, 20 CPUs; numbers from other machines or concurrency do not compare. Full numbers: `speed.json`.

Milliseconds per segment by stage (retrieve = segment, glossary, memory and prompt build; naturalize = the rewrite call; check = terms, facts and output checks and the naturalize guard):

| Pair | Mode | retrieve | translate | naturalize | check |
|---|---|---|---|---|---|
| en->th | llm[register+context+locale_formatting+stable_prefix] | 0.1 | 1,006 | – | 1.0 |
| en->th | llm[register+context+genre_conventions+locale_formatting+stable_prefix] | 0.0 | 1,042 | – | 0.9 |
| en->th | llm[register+context+naturalize+genre_rewrite+locale_formatting+stable_prefix] | 0.0 | 994 | 1,723 | 19 |
| en->th | llm[register+context+naturalize+genre_conventions+genre_rewrite+locale_formatting+stable_prefix] | 0.1 | 1,099 | 1,745 | 15 |

Δ chrF and Δ Term acc. cells read `difference [95% interval]`, computed on the items both modes translated (Paired N; term accuracy uses only the items with labelled terms). `*` marks a difference with p < 0.05 after Holm correction within each table, language pair and metric. p chrF and p Term are those corrected p-values (paired approximate randomization); raw p-values are in `comparisons.json`.

> **Small sample.** Some comparisons have fewer than 50 paired items (smallest: 48). Intervals are wide and a difference that is not marked `*` may still be real; treat these as rough.

## Needs-review flagging

| Mode | Pair | Signals used | Threshold | Flagged | Bad caught | chrF-bad caught | Term-bad caught | Bad among unflagged |
|---|---|---|---|---|---|---|---|---|
| llm[register+context+locale_formatting+stable_prefix] | en->th | signals | 0.50 | 3/48 (6%) | 1/6 (17%) | 1/6 (17%) | 0/0 (–) | 11% |
| llm[register+context+locale_formatting+stable_prefix] | en->th | signals | 0.70 | 48/48 (100%) | 6/6 (100%) | 6/6 (100%) | 0/0 (–) | – |
| llm[register+context+locale_formatting+stable_prefix] | en->th | signals | 0.80 | 48/48 (100%) | 6/6 (100%) | 6/6 (100%) | 0/0 (–) | – |
| llm[register+context+locale_formatting+stable_prefix] | en->th | signals | 0.85 | 48/48 (100%) | 6/6 (100%) | 6/6 (100%) | 0/0 (–) | – |
| llm[register+context+locale_formatting+stable_prefix] | en->th | signals | 0.90 | 48/48 (100%) | 6/6 (100%) | 6/6 (100%) | 0/0 (–) | – |
| llm[register+context+locale_formatting+stable_prefix] | en->th | signals | 0.95 | 48/48 (100%) | 6/6 (100%) | 6/6 (100%) | 0/0 (–) | – |
| llm[register+context+genre_conventions+locale_formatting+stable_prefix] | en->th | signals | 0.50 | 3/48 (6%) | 0/7 (0%) | 0/7 (0%) | 0/0 (–) | 16% |
| llm[register+context+genre_conventions+locale_formatting+stable_prefix] | en->th | signals | 0.70 | 48/48 (100%) | 7/7 (100%) | 7/7 (100%) | 0/0 (–) | – |
| llm[register+context+genre_conventions+locale_formatting+stable_prefix] | en->th | signals | 0.80 | 48/48 (100%) | 7/7 (100%) | 7/7 (100%) | 0/0 (–) | – |
| llm[register+context+genre_conventions+locale_formatting+stable_prefix] | en->th | signals | 0.85 | 48/48 (100%) | 7/7 (100%) | 7/7 (100%) | 0/0 (–) | – |
| llm[register+context+genre_conventions+locale_formatting+stable_prefix] | en->th | signals | 0.90 | 48/48 (100%) | 7/7 (100%) | 7/7 (100%) | 0/0 (–) | – |
| llm[register+context+genre_conventions+locale_formatting+stable_prefix] | en->th | signals | 0.95 | 48/48 (100%) | 7/7 (100%) | 7/7 (100%) | 0/0 (–) | – |
| llm[register+context+naturalize+genre_rewrite+locale_formatting+stable_prefix] | en->th | signals | 0.50 | 3/48 (6%) | 0/7 (0%) | 0/7 (0%) | 0/0 (–) | 16% |
| llm[register+context+naturalize+genre_rewrite+locale_formatting+stable_prefix] | en->th | signals | 0.70 | 48/48 (100%) | 7/7 (100%) | 7/7 (100%) | 0/0 (–) | – |
| llm[register+context+naturalize+genre_rewrite+locale_formatting+stable_prefix] | en->th | signals | 0.80 | 48/48 (100%) | 7/7 (100%) | 7/7 (100%) | 0/0 (–) | – |
| llm[register+context+naturalize+genre_rewrite+locale_formatting+stable_prefix] | en->th | signals | 0.85 | 48/48 (100%) | 7/7 (100%) | 7/7 (100%) | 0/0 (–) | – |
| llm[register+context+naturalize+genre_rewrite+locale_formatting+stable_prefix] | en->th | signals | 0.90 | 48/48 (100%) | 7/7 (100%) | 7/7 (100%) | 0/0 (–) | – |
| llm[register+context+naturalize+genre_rewrite+locale_formatting+stable_prefix] | en->th | signals | 0.95 | 48/48 (100%) | 7/7 (100%) | 7/7 (100%) | 0/0 (–) | – |
| llm[register+context+naturalize+genre_conventions+genre_rewrite+locale_formatting+stable_prefix] | en->th | signals | 0.50 | 3/48 (6%) | 0/13 (0%) | 0/13 (0%) | 0/0 (–) | 29% |
| llm[register+context+naturalize+genre_conventions+genre_rewrite+locale_formatting+stable_prefix] | en->th | signals | 0.70 | 48/48 (100%) | 13/13 (100%) | 13/13 (100%) | 0/0 (–) | – |
| llm[register+context+naturalize+genre_conventions+genre_rewrite+locale_formatting+stable_prefix] | en->th | signals | 0.80 | 48/48 (100%) | 13/13 (100%) | 13/13 (100%) | 0/0 (–) | – |
| llm[register+context+naturalize+genre_conventions+genre_rewrite+locale_formatting+stable_prefix] | en->th | signals | 0.85 | 48/48 (100%) | 13/13 (100%) | 13/13 (100%) | 0/0 (–) | – |
| llm[register+context+naturalize+genre_conventions+genre_rewrite+locale_formatting+stable_prefix] | en->th | signals | 0.90 | 48/48 (100%) | 13/13 (100%) | 13/13 (100%) | 0/0 (–) | – |
| llm[register+context+naturalize+genre_conventions+genre_rewrite+locale_formatting+stable_prefix] | en->th | signals | 0.95 | 48/48 (100%) | 13/13 (100%) | 13/13 (100%) | 0/0 (–) | – |

Unit: eval item (flagged if any of its segments needs review). Bad = sentence chrF below 60 against the reference (chrF-bad) or a labelled expected term missing or replaced by a forbidden variant (term-bad). A missed glossary term always flags, so term-bad recall is high by construction; chrF-bad is the independent test. Bad among unflagged = share of the items a reviewer would skip that are bad.

Translation memory: none, 0 rows, embedder `–`, limit 3, min score 0.5. Leakage guard: Translation memory entries whose normalized source text occurs in the item's source, or whose normalized target text occurs in the item's reference, are never retrieved.
