# Parlance eval — 2026-12-20T04:46:39+00:00

- Dataset: `data/public/v0.3/test_set.tuning.jsonl` (100 items, origin: public, sha256 `dd5caa261058`, version `oic-insurance-acts@0.3`)
- **Tuning set**: 100 of the 622 items in `test_set.jsonl` (seed 20261127). Use the full set for published numbers.
- LLM: `anthropic/claude-sonnet-5-5` (requested temperature 0.0)
- Prompt template: `translate.v1@8efe4b52`
- Concurrency: 8 model calls at a time; 0 rate-limit retries
- Git: `3616067`

| Pair | Mode | N | chrF | Term acc. | TM hit rate | Forbidden | Errors | Numbering failures | Extra text | COMET | Avg latency (ms) | Cached input | Cost (USD) | Cost / 1k items (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| en->th | llm[domain+glossary+register+context+memory+naturalize+language_pack+stable_prefix] | 50 | 75.7 | 98% | 58% | 0 | 0 | 0 (0%) | 0 (0%) | 0.920 | 4328 | 62% | 0.4113 | 8.23 |
| en->th | llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | 50 | 77.3 | 98% | 58% | 0 | 0 | 0 (0%) | 0 (0%) | 0.926 | 4369 | 0% | 0.4532 | 9.06 |
| en->th | llm[domain+glossary+register+context+memory+stable_prefix] | 50 | 77.8 | 98% | 58% | 0 | 0 | 0 (0%) | 0 (0%) | 0.924 | 2451 | 0% | 0.2579 | 5.16 |
| th->en | llm[domain+glossary+register+context+memory+naturalize+language_pack+stable_prefix] | 50 | 66.2 | 99% | 0% | 0 | 0 | 0 (0%) | 0 (0%) | 0.868 | 4264 | 0% | 0.2988 | 5.98 |
| th->en | llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | 50 | 66.3 | 99% | 0% | 0 | 0 | 0 (0%) | 0 (0%) | 0.870 | 3951 | 0% | 0.2922 | 5.84 |
| th->en | llm[domain+glossary+register+context+memory+stable_prefix] | 50 | 70.4 | 98% | 0% | 0 | 0 | 0 (0%) | 0 (0%) | 0.875 | 2246 | 0% | 0.1610 | 3.22 |

Term acc. = labelled expected terms rendered with the approved translation (micro-average). TM hit rate = items whose prompt had at least one translation memory example. Forbidden = outputs using a banned variant. Numbering failures = LLM outputs that lost the `[n]` segment numbering (the text is kept but not aligned to segments; weak models do this more). Extra text = outputs much longer than the source needs or with markdown the source does not have (often an added explanation, a repeated sentence or invented content; review them). Cached input = share of input tokens read from the provider's prompt cache (billed at about a tenth). Cost / 1k items = mean cost of a successful item x 1,000; "not priced" = LiteLLM has no price for the model (usual for local models; set PARLANCE_LLM_USD_PER_1K_INPUT_TOKENS/_OUTPUT_TOKENS), and "(configured)" marks a cost from those rates. Quality columns exclude errored items.

## Scores with 95% intervals

| Pair | Mode | chrF | Term acc. | N (chrF / terms) |
|---|---|---|---|---|
| en->th | llm[domain+glossary+register+context+memory+naturalize+language_pack+stable_prefix] | 75.7 [73.0, 78.4] | 98% [95%, 100%] | 50 / 44 |
| en->th | llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | 77.3 [74.8, 79.9] | 98% [95%, 100%] | 50 / 44 |
| en->th | llm[domain+glossary+register+context+memory+stable_prefix] | 77.8 [75.2, 80.4] | 98% [95%, 100%] | 50 / 44 |
| th->en | llm[domain+glossary+register+context+memory+naturalize+language_pack+stable_prefix] | 66.2 [63.3, 68.4] | 99% [98%, 100%] | 50 / 44 |
| th->en | llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | 66.3 [63.6, 68.3] | 99% [97%, 100%] | 50 / 44 |
| th->en | llm[domain+glossary+register+context+memory+stable_prefix] | 70.4 [68.4, 72.1] | 98% [96%, 99%] | 50 / 44 |

Each cell reads `score [95% interval]`: a bootstrap over that mode's own successful items, so it shows how precisely one score is measured on this set. To compare modes use the paired differences below, which are tighter.

## Comparisons (variant minus `vs`)

| Pair | Variant | vs | Δ chrF | Δ Term acc. (pp) | Δ Forbidden | Δ Cost / segment (USD) | Δ Avg latency / segment (ms) | Errors (variant / vs) | p chrF | p Term | Paired N |
|---|---|---|---|---|---|---|---|---|---|---|---|
| en->th | llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | llm[domain+glossary+register+context+memory+stable_prefix] | -0.4 [-1.6, +0.7] | +0 [+0, +0] | +0 | +0.00222 | +1090 | 0 / 0 | 0.445 | 1.000 | 50 |
| en->th | llm[domain+glossary+register+context+memory+naturalize+language_pack+stable_prefix] | llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | -1.6 [-2.9, -0.3] * | +0 [+0, +0] | +0 | -0.00048 | -23 | 0 / 0 | 0.050 | 1.000 | 50 |
| th->en | llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | llm[domain+glossary+register+context+memory+stable_prefix] | -4.1 [-5.9, -2.7] * | +1 [+0, +2] | +0 | +0.00118 | +768 | 0 / 0 | <0.001 | 0.997 | 50 |
| th->en | llm[domain+glossary+register+context+memory+naturalize+language_pack+stable_prefix] | llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | -0.1 [-1.0, +0.7] | +0 [+0, +2] | +0 | +0.00006 | +141 | 0 / 0 | 0.833 | 1.000 | 50 |

Pairs from `--compare A:B`, plus each `refine` variant against the same features without `refine`. Δ Cost and Δ Avg latency are per segment, over each variant's own successful items as in the main table (latency is model time: draft, critic, refine and naturalize calls, not the quality estimate; cost covers every call, the quality estimate included); a positive value is what the variant adds. Errored items are excluded.

## Naturalize pass (rewrite to read natively, kept only if the checks still pass)

| Pair | Variant | Items | Segments | Sent | Rewritten | Accepted | Rejected | Acceptance rate | Rejection reasons | Fallbacks | Rewrite cost (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| en->th | llm[domain+glossary+register+context+memory+naturalize+language_pack+stable_prefix] | 50 | 88 | 88 | 56 | 53 | 3 | 95% | negation 2, facts 1, identifiers 1 | 0 | 0.1715 |
| en->th | llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | 50 | 88 | 88 | 53 | 50 | 3 | 94% | negation 2, facts 1, identifiers 1 | 0 | 0.2023 |
| th->en | llm[domain+glossary+register+context+memory+naturalize+language_pack+stable_prefix] | 50 | 111 | 111 | 99 | 88 | 11 | 89% | terms 11 | 2 | 0.1423 |
| th->en | llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | 50 | 111 | 111 | 102 | 91 | 11 | 89% | terms 10, length 1 | 0 | 0.1344 |

Sent = segments sent to the rewrite. Rewritten = segments the model returned changed; the guard judged each. Accepted = rewrites kept; Rejected = rewrites refused, whose segments keep the draft. Acceptance rate = accepted / rewritten (– when nothing was rewritten). Rejection reasons = rejected rewrites per reason, most frequent first: the name of a gate that fails on the rewrite with evidence the draft did not have (`negation` also when the rewrite adds or drops a negation), `length` (far shorter or longer than the draft), `terms` (an expected term the draft had is lost), `forbidden` (a forbidden variant the draft did not use), `guard_error` (a check failed) or `document:<gate>` / `document:terms` (the kept rewrites together made the whole text worse, so all were dropped); a rewrite with two reasons counts in both. Fallbacks = items where the pass kept every draft because the rewrite failed, lost its numbering, returned an empty or merged segment or was skipped (not the same as nothing to change). Rewrite cost = the rewrite calls only (already in the main table's cost); "unknown" = some calls had no price.

## Speed

| Pair | Mode | Item ms p50 / p95 | Segment ms p50 / p95 | Model ms / segment p50 | Document ms mean | Calls / segment | Tokens in / out per segment | Cost / 1k segments (USD) | Retries (ms) |
|---|---|---|---|---|---|---|---|---|---|
| en->th | llm[domain+glossary+register+context+memory+stable_prefix] | 1,743 / 4,163 | 1,229 / 2,482 | 1,190 | 124,305 | 0.57 | 654 / 162 | 2.930 | 0 (0.0) |
| th->en | llm[domain+glossary+register+context+memory+stable_prefix] | 1,937 / 4,361 | 1,288 / 2,643 | 1,250 | 116,616 | 0.45 | 404 / 64 | 1.450 | 0 (0.0) |
| en->th | llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | 3,476 / 12,441 | 2,509 / 5,357 | 2,474 | 222,423 | 1.14 | 1,042 / 307 | 5.151 | 0 (0.0) |
| th->en | llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | 3,219 / 8,442 | 2,341 / 3,686 | 2,312 | 203,018 | 0.90 | 643 / 135 | 2.632 | 0 (0.0) |
| en->th | llm[domain+glossary+register+context+memory+naturalize+language_pack+stable_prefix] | 3,543 / 8,132 | 2,649 / 4,514 | 2,576 | 221,840 | 1.14 | 2,074 / 296 | 4.674 | 0 (0.0) |
| th->en | llm[domain+glossary+register+context+memory+naturalize+language_pack+stable_prefix] | 3,713 / 8,641 | 2,380 / 4,250 | 2,371 | 217,215 | 0.90 | 643 / 140 | 2.692 | 0 (0.0) |

Item ms = an item's wall-clock time end to end (its document's context step when it ran it, the translation and every check), without rate-limited attempts and backoff waits (Retries). Segment ms = item time over its segments. Model ms = the draft, critique, refine and naturalize calls only. Document ms = the summed item times of a document (compute time: with concurrency the items overlap). p50 and p95 are over items. Measured at concurrency 8 on Windows-11-10.0.26300-SP0, 20 CPUs; numbers from other machines or concurrency do not compare. Full numbers: `speed.json`.

Milliseconds per segment by stage (retrieve = segment, glossary, memory and prompt build; naturalize = the rewrite call; check = terms, facts and output checks and the naturalize guard):

| Pair | Mode | retrieve | translate | naturalize | check |
|---|---|---|---|---|---|
| en->th | llm[domain+glossary+register+context+memory+stable_prefix] | 17 | 1,393 | – | 2.6 |
| th->en | llm[domain+glossary+register+context+memory+stable_prefix] | 36 | 1,012 | – | 2.4 |
| en->th | llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | 14 | 1,207 | 1,275 | 31 |
| th->en | llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | 4.2 | 863 | 916 | 45 |
| en->th | llm[domain+glossary+register+context+memory+naturalize+language_pack+stable_prefix] | 19 | 1,167 | 1,292 | 40 |
| th->en | llm[domain+glossary+register+context+memory+naturalize+language_pack+stable_prefix] | 4.4 | 914 | 1,007 | 32 |

## Term consistency (same term, same rendering across the document)

| Variant | Pair | Document | Terms in 2+ items | Rendered one way | Share | Distinct renderings (mean) |
|---|---|---|---|---|---|---|
| `llm[domain+glossary+register+context+memory+naturalize+language_pack+stable_prefix]` | en->th | life-act | 25 | 24 | 96% | 1.04 |
| `llm[domain+glossary+register+context+memory+naturalize+stable_prefix]` | en->th | life-act | 25 | 24 | 96% | 1.04 |
| `llm[domain+glossary+register+context+memory+stable_prefix]` | en->th | life-act | 25 | 24 | 96% | 1.04 |
| `llm[domain+glossary+register+context+memory+naturalize+language_pack+stable_prefix]` | th->en | life-act | 35 | 34 | 97% | 1.03 |
| `llm[domain+glossary+register+context+memory+naturalize+stable_prefix]` | th->en | life-act | 35 | 34 | 97% | 1.03 |
| `llm[domain+glossary+register+context+memory+stable_prefix]` | th->en | life-act | 35 | 32 | 91% | 1.09 |

Terms = glossary and defined terms found in the source of at least two items of the document. A term is rendered one way when every occurrence uses the same rendering among its approved or pinned target, its forbidden variants and the renderings this run proposed; an output with none of them counts against it. Each public test set is one document per direction, so this covers one document.

Δ chrF and Δ Term acc. cells read `difference [95% interval]`, computed on the items both modes translated (Paired N; term accuracy uses only the items with labelled terms). `*` marks a difference with p < 0.05 after Holm correction within each table, language pair and metric. p chrF and p Term are those corrected p-values (paired approximate randomization); raw p-values are in `comparisons.json`.

> **Small sample.** Some comparisons have fewer than 50 paired items (smallest: 44). Intervals are wide and a difference that is not marked `*` may still be real; treat these as rough.

## Needs-review flagging

| Mode | Pair | Signals used | Threshold | Flagged | Bad caught | chrF-bad caught | Term-bad caught | Bad among unflagged |
|---|---|---|---|---|---|---|---|---|
| llm[domain+glossary+register+context+memory+stable_prefix] | en->th | signals | 0.50 | 10/50 (20%) | 3/8 (38%) | 0/5 (0%) | 3/3 (100%) | 12% |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->th | signals | 0.70 | 50/50 (100%) | 8/8 (100%) | 5/5 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->th | signals | 0.80 | 50/50 (100%) | 8/8 (100%) | 5/5 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->th | signals | 0.85 | 50/50 (100%) | 8/8 (100%) | 5/5 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->th | signals | 0.90 | 50/50 (100%) | 8/8 (100%) | 5/5 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->th | signals | 0.95 | 50/50 (100%) | 8/8 (100%) | 5/5 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | th->en | signals | 0.50 | 9/50 (18%) | 6/14 (43%) | 1/9 (11%) | 5/5 (100%) | 20% |
| llm[domain+glossary+register+context+memory+stable_prefix] | th->en | signals | 0.70 | 50/50 (100%) | 14/14 (100%) | 9/9 (100%) | 5/5 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | th->en | signals | 0.80 | 50/50 (100%) | 14/14 (100%) | 9/9 (100%) | 5/5 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | th->en | signals | 0.85 | 50/50 (100%) | 14/14 (100%) | 9/9 (100%) | 5/5 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | th->en | signals | 0.90 | 50/50 (100%) | 14/14 (100%) | 9/9 (100%) | 5/5 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | th->en | signals | 0.95 | 50/50 (100%) | 14/14 (100%) | 9/9 (100%) | 5/5 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.50 | 19/100 (19%) | 9/22 (41%) | 1/14 (7%) | 8/8 (100%) | 16% |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.70 | 100/100 (100%) | 22/22 (100%) | 14/14 (100%) | 8/8 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.80 | 100/100 (100%) | 22/22 (100%) | 14/14 (100%) | 8/8 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.85 | 100/100 (100%) | 22/22 (100%) | 14/14 (100%) | 8/8 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.90 | 100/100 (100%) | 22/22 (100%) | 14/14 (100%) | 8/8 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.95 | 100/100 (100%) | 22/22 (100%) | 14/14 (100%) | 8/8 (100%) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | en->th | signals | 0.50 | 8/50 (16%) | 4/8 (50%) | 1/5 (20%) | 3/3 (100%) | 10% |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | en->th | signals | 0.70 | 50/50 (100%) | 8/8 (100%) | 5/5 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | en->th | signals | 0.80 | 50/50 (100%) | 8/8 (100%) | 5/5 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | en->th | signals | 0.85 | 50/50 (100%) | 8/8 (100%) | 5/5 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | en->th | signals | 0.90 | 50/50 (100%) | 8/8 (100%) | 5/5 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | en->th | signals | 0.95 | 50/50 (100%) | 8/8 (100%) | 5/5 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | th->en | signals | 0.50 | 6/50 (12%) | 4/17 (24%) | 1/14 (7%) | 3/3 (100%) | 30% |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | th->en | signals | 0.70 | 50/50 (100%) | 17/17 (100%) | 14/14 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | th->en | signals | 0.80 | 50/50 (100%) | 17/17 (100%) | 14/14 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | th->en | signals | 0.85 | 50/50 (100%) | 17/17 (100%) | 14/14 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | th->en | signals | 0.90 | 50/50 (100%) | 17/17 (100%) | 14/14 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | th->en | signals | 0.95 | 50/50 (100%) | 17/17 (100%) | 14/14 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | all | signals | 0.50 | 14/100 (14%) | 8/25 (32%) | 2/19 (11%) | 6/6 (100%) | 20% |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | all | signals | 0.70 | 100/100 (100%) | 25/25 (100%) | 19/19 (100%) | 6/6 (100%) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | all | signals | 0.80 | 100/100 (100%) | 25/25 (100%) | 19/19 (100%) | 6/6 (100%) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | all | signals | 0.85 | 100/100 (100%) | 25/25 (100%) | 19/19 (100%) | 6/6 (100%) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | all | signals | 0.90 | 100/100 (100%) | 25/25 (100%) | 19/19 (100%) | 6/6 (100%) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | all | signals | 0.95 | 100/100 (100%) | 25/25 (100%) | 19/19 (100%) | 6/6 (100%) | – |
| llm[domain+glossary+register+context+memory+naturalize+language_pack+stable_prefix] | en->th | signals | 0.50 | 9/50 (18%) | 3/10 (30%) | 0/7 (0%) | 3/3 (100%) | 17% |
| llm[domain+glossary+register+context+memory+naturalize+language_pack+stable_prefix] | en->th | signals | 0.70 | 50/50 (100%) | 10/10 (100%) | 7/7 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+naturalize+language_pack+stable_prefix] | en->th | signals | 0.80 | 50/50 (100%) | 10/10 (100%) | 7/7 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+naturalize+language_pack+stable_prefix] | en->th | signals | 0.85 | 50/50 (100%) | 10/10 (100%) | 7/7 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+naturalize+language_pack+stable_prefix] | en->th | signals | 0.90 | 50/50 (100%) | 10/10 (100%) | 7/7 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+naturalize+language_pack+stable_prefix] | en->th | signals | 0.95 | 50/50 (100%) | 10/10 (100%) | 7/7 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+naturalize+language_pack+stable_prefix] | th->en | signals | 0.50 | 5/50 (10%) | 4/19 (21%) | 2/17 (12%) | 2/2 (100%) | 33% |
| llm[domain+glossary+register+context+memory+naturalize+language_pack+stable_prefix] | th->en | signals | 0.70 | 50/50 (100%) | 19/19 (100%) | 17/17 (100%) | 2/2 (100%) | – |
| llm[domain+glossary+register+context+memory+naturalize+language_pack+stable_prefix] | th->en | signals | 0.80 | 50/50 (100%) | 19/19 (100%) | 17/17 (100%) | 2/2 (100%) | – |
| llm[domain+glossary+register+context+memory+naturalize+language_pack+stable_prefix] | th->en | signals | 0.85 | 50/50 (100%) | 19/19 (100%) | 17/17 (100%) | 2/2 (100%) | – |
| llm[domain+glossary+register+context+memory+naturalize+language_pack+stable_prefix] | th->en | signals | 0.90 | 50/50 (100%) | 19/19 (100%) | 17/17 (100%) | 2/2 (100%) | – |
| llm[domain+glossary+register+context+memory+naturalize+language_pack+stable_prefix] | th->en | signals | 0.95 | 50/50 (100%) | 19/19 (100%) | 17/17 (100%) | 2/2 (100%) | – |
| llm[domain+glossary+register+context+memory+naturalize+language_pack+stable_prefix] | all | signals | 0.50 | 14/100 (14%) | 7/29 (24%) | 2/24 (8%) | 5/5 (100%) | 26% |
| llm[domain+glossary+register+context+memory+naturalize+language_pack+stable_prefix] | all | signals | 0.70 | 100/100 (100%) | 29/29 (100%) | 24/24 (100%) | 5/5 (100%) | – |
| llm[domain+glossary+register+context+memory+naturalize+language_pack+stable_prefix] | all | signals | 0.80 | 100/100 (100%) | 29/29 (100%) | 24/24 (100%) | 5/5 (100%) | – |
| llm[domain+glossary+register+context+memory+naturalize+language_pack+stable_prefix] | all | signals | 0.85 | 100/100 (100%) | 29/29 (100%) | 24/24 (100%) | 5/5 (100%) | – |
| llm[domain+glossary+register+context+memory+naturalize+language_pack+stable_prefix] | all | signals | 0.90 | 100/100 (100%) | 29/29 (100%) | 24/24 (100%) | 5/5 (100%) | – |
| llm[domain+glossary+register+context+memory+naturalize+language_pack+stable_prefix] | all | signals | 0.95 | 100/100 (100%) | 29/29 (100%) | 24/24 (100%) | 5/5 (100%) | – |

Unit: eval item (flagged if any of its segments needs review). Bad = sentence chrF below 60 against the reference (chrF-bad) or a labelled expected term missing or replaced by a forbidden variant (term-bad). A missed glossary term always flags, so term-bad recall is high by construction; chrF-bad is the independent test. Bad among unflagged = share of the items a reviewer would skip that are bad.

Translation memory: data/public/v0.3/translation_memory.csv, 118 rows, embedder `hashing-trigram`, limit 3, min score 0.5. Leakage guard: Translation memory entries whose normalized source text occurs in the item's source, or whose normalized target text occurs in the item's reference, are never retrieved.
