# Parlance eval — 2026-12-24T09:18:13+00:00

- Dataset: `data/public/v0.3/test_set.tuning.jsonl` (50 items, origin: public, sha256 `dd5caa261058`, version `oic-insurance-acts@0.3`)
- **Tuning set**: 100 of the 622 items in `test_set.jsonl` (seed 20261127). Use the full set for published numbers.
- LLM: `anthropic/claude-sonnet-5-5` (requested temperature 0.0)
- Prompt template: `translate.v1@8efe4b52`
- Concurrency: 8 model calls at a time; 0 rate-limit retries
- Git: `75a8a75-dirty`

| Pair | Mode | N | chrF | Term acc. | TM hit rate | Forbidden | Errors | Numbering failures | Extra text | Avg latency (ms) | Cached input | Cost (USD) | Cost / 1k items (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| en->th | llm[domain+glossary+register+context+memory+genre_conventions+locale_formatting+stable_prefix] | 50 | 78.9 | 96% | 58% | 0 | 0 | 0 (0%) | 0 (0%) | 2299 | 64% | 0.2063 | 4.13 |
| en->th | llm[domain+glossary+register+context+memory+locale_formatting+stable_prefix] | 50 | 77.9 | 98% | 58% | 0 | 0 | 0 (0%) | 0 (0%) | 2320 | 0% | 0.2628 | 5.26 |
| en->th | llm[domain+glossary+register+context+memory+naturalize+genre_conventions+genre_rewrite+locale_formatting+stable_prefix] | 50 | 78.9 | 98% | 58% | 0 | 0 | 0 (0%) | 0 (0%) | 4472 | 73% | 0.3947 | 7.89 |
| en->th | llm[domain+glossary+register+context+memory+naturalize+genre_rewrite+locale_formatting+stable_prefix] | 50 | 78.7 | 97% | 58% | 0 | 0 | 0 (0%) | 0 (0%) | 4236 | 53% | 0.4358 | 8.72 |

Term acc. = labelled expected terms rendered with the approved translation (micro-average). TM hit rate = items whose prompt had at least one translation memory example. Forbidden = outputs using a banned variant. Numbering failures = LLM outputs that lost the `[n]` segment numbering (the text is kept but not aligned to segments; weak models do this more). Extra text = outputs much longer than the source needs or with markdown the source does not have (often an added explanation, a repeated sentence or invented content; review them). Cached input = share of input tokens read from the provider's prompt cache (billed at about a tenth). Cost / 1k items = mean cost of a successful item x 1,000; "not priced" = LiteLLM has no price for the model (usual for local models; set PARLANCE_LLM_USD_PER_1K_INPUT_TOKENS/_OUTPUT_TOKENS), and "(configured)" marks a cost from those rates. Quality columns exclude errored items.

## Scores with 95% intervals

| Pair | Mode | chrF | Term acc. | N (chrF / terms) |
|---|---|---|---|---|
| en->th | llm[domain+glossary+register+context+memory+genre_conventions+locale_formatting+stable_prefix] | 78.9 [76.3, 81.9] | 96% [93%, 99%] | 50 / 44 |
| en->th | llm[domain+glossary+register+context+memory+locale_formatting+stable_prefix] | 77.9 [75.2, 81.0] | 98% [95%, 100%] | 50 / 44 |
| en->th | llm[domain+glossary+register+context+memory+naturalize+genre_conventions+genre_rewrite+locale_formatting+stable_prefix] | 78.9 [76.5, 81.3] | 98% [95%, 100%] | 50 / 44 |
| en->th | llm[domain+glossary+register+context+memory+naturalize+genre_rewrite+locale_formatting+stable_prefix] | 78.7 [76.5, 81.2] | 97% [93%, 100%] | 50 / 44 |

Each cell reads `score [95% interval]`: a bootstrap over that mode's own successful items, so it shows how precisely one score is measured on this set. To compare modes use the paired differences below, which are tighter.

## Comparisons (variant minus `vs`)

| Pair | Variant | vs | Δ chrF | Δ Term acc. (pp) | Δ Forbidden | Δ Cost / segment (USD) | Δ Avg latency / segment (ms) | Errors (variant / vs) | p chrF | p Term | Paired N |
|---|---|---|---|---|---|---|---|---|---|---|---|
| en->th | llm[domain+glossary+register+context+memory+genre_conventions+locale_formatting+stable_prefix] | llm[domain+glossary+register+context+memory+locale_formatting+stable_prefix] | +1.0 [-0.1, +2.0] | -1 [-3, +0] | +0 | -0.00064 | -12 | 0 / 0 | 0.357 | 1.000 | 50 |
| en->th | llm[domain+glossary+register+context+memory+naturalize+genre_rewrite+locale_formatting+stable_prefix] | llm[domain+glossary+register+context+memory+locale_formatting+stable_prefix] | +0.8 [-0.5, +2.0] | -1 [-2, +0] | +0 | +0.00197 | +1089 | 0 / 0 | 0.831 | 1.000 | 50 |
| en->th | llm[domain+glossary+register+context+memory+naturalize+genre_conventions+genre_rewrite+locale_formatting+stable_prefix] | llm[domain+glossary+register+context+memory+locale_formatting+stable_prefix] | +0.9 [-0.4, +2.1] | +0 [+0, +0] | +0 | +0.00150 | +1223 | 0 / 0 | 0.831 | 1.000 | 50 |
| en->th | llm[domain+glossary+register+context+memory+naturalize+genre_conventions+genre_rewrite+locale_formatting+stable_prefix] | llm[domain+glossary+register+context+memory+naturalize+genre_rewrite+locale_formatting+stable_prefix] | +0.1 [-0.8, +1.2] | +1 [+0, +2] | +0 | -0.00047 | +134 | 0 / 0 | 0.831 | 1.000 | 50 |

Pairs from `--compare A:B`, plus each `refine`, `naturalize`, `language_pack`, `genre_conventions`, `genre_rewrite` or `locale_formatting` variant against the same features without it. Δ Cost and Δ Avg latency are per segment, over each variant's own successful items as in the main table (latency is model time: draft, critic, refine and naturalize calls, not the quality estimate; cost covers every call, the quality estimate included); a positive value is what the variant adds. Errored items are excluded.

## Naturalize pass (rewrite to read natively, kept only if the checks still pass)

| Pair | Variant | Items | Segments | Sent | Rewritten | Accepted | Rejected | Acceptance rate | Rejection reasons | Fallbacks | Rewrite cost (USD) | Meaning-checked | Meaning-check cost (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| en->th | llm[domain+glossary+register+context+memory+naturalize+genre_conventions+genre_rewrite+locale_formatting+stable_prefix] | 50 | 88 | 88 | 16 | 14 | 2 | 88% | facts 1, identifiers 1, terms 1 | 0 | 0.1584 | 14 | 0.0334 |
| en->th | llm[domain+glossary+register+context+memory+naturalize+genre_rewrite+locale_formatting+stable_prefix] | 50 | 88 | 88 | 15 | 12 | 3 | 80% | meaning:added 1, meaning:changed 1, terms 1 | 0 | 0.1552 | 14 | 0.0386 |

Sent = segments sent to the rewrite. Rewritten = segments the model returned changed; the guard judged each. Accepted = rewrites kept; Rejected = rewrites refused, whose segments keep the draft. Acceptance rate = accepted / rewritten (– when nothing was rewritten). Rejection reasons = rejected rewrites per reason, most frequent first: the name of a gate that fails on the rewrite with evidence the draft did not have (`negation` also when the rewrite adds or drops a negation), `length` (far shorter or longer than the draft), `terms` (an expected term the draft had is lost), `forbidden` (a forbidden variant the draft did not use), `guard_error` (a check failed) or `document:<gate>` / `document:terms` (the kept rewrites together made the whole text worse, so all were dropped), `meaning:added` / `meaning:dropped` / `meaning:changed` (the meaning check found the rewrite says something the source does not, and the draft did not), `meaning:neighbour` (next to such a rewrite, so kept with it) or `meaning_check_error` (the check failed); a rewrite with two reasons counts in both. Fallbacks = items where the pass kept every draft because the rewrite or the meaning check failed, lost its numbering, returned an empty or merged segment or was skipped (not the same as nothing to change). Rewrite cost = the rewrite calls only; Meaning-checked = rewrites the guard accepted and the meaning check judged, and its cost (both already in the main table's cost); "unknown" = some calls had no price.

## Speed

| Pair | Mode | Item ms p50 / p95 | Segment ms p50 / p95 | Model ms / segment p50 | Document ms mean | Calls / segment | Tokens in / out per segment | Cost / 1k segments (USD) | Retries (ms) |
|---|---|---|---|---|---|---|---|---|---|
| en->th | llm[domain+glossary+register+context+memory+locale_formatting+stable_prefix] | 1,588 / 7,421 | 1,195 / 2,369 | 1,184 | 117,060 | 0.57 | 654 / 168 | 2.987 | 0 (0.0) |
| en->th | llm[domain+glossary+register+context+memory+genre_conventions+locale_formatting+stable_prefix] | 1,919 / 4,525 | 1,431 / 2,577 | 1,420 | 115,914 | 0.57 | 1,320 / 130 | 2.344 | 0 (0.0) |
| en->th | llm[domain+glossary+register+context+memory+naturalize+genre_rewrite+locale_formatting+stable_prefix] | 3,426 / 7,987 | 2,201 / 6,293 | 2,183 | 213,816 | 1.28 | 1,789 / 295 | 4.952 | 0 (0.0) |
| en->th | llm[domain+glossary+register+context+memory+naturalize+genre_conventions+genre_rewrite+locale_formatting+stable_prefix] | 4,007 / 10,072 | 2,526 / 4,960 | 2,517 | 224,878 | 1.26 | 2,432 / 279 | 4.486 | 0 (0.0) |

Item ms = an item's wall-clock time end to end (its document's context step when it ran it, the translation and every check), without rate-limited attempts and backoff waits (Retries). Segment ms = item time over its segments. Model ms = the draft, critique, refine and naturalize calls only. Document ms = the summed item times of a document (compute time: with concurrency the items overlap). p50 and p95 are over items. Measured at concurrency 8 on Windows-11-10.0.26300-SP0, 20 CPUs; numbers from other machines or concurrency do not compare. Full numbers: `speed.json`.

Milliseconds per segment by stage (retrieve = segment, glossary, memory and prompt build; naturalize = the rewrite call; check = terms, facts and output checks and the naturalize guard):

| Pair | Mode | retrieve | translate | naturalize | check |
|---|---|---|---|---|---|
| en->th | llm[domain+glossary+register+context+memory+locale_formatting+stable_prefix] | 8.8 | 1,318 | – | 1.9 |
| en->th | llm[domain+glossary+register+context+memory+genre_conventions+locale_formatting+stable_prefix] | 8.1 | 1,306 | – | 1.7 |
| en->th | llm[domain+glossary+register+context+memory+naturalize+genre_rewrite+locale_formatting+stable_prefix] | 7.1 | 1,111 | 1,296 | 14 |
| en->th | llm[domain+glossary+register+context+memory+naturalize+genre_conventions+genre_rewrite+locale_formatting+stable_prefix] | 6.9 | 1,282 | 1,259 | 6.5 |

## Term consistency (same term, same rendering across the document)

| Variant | Pair | Document | Terms in 2+ items | Rendered one way | Share | Distinct renderings (mean) |
|---|---|---|---|---|---|---|
| `llm[domain+glossary+register+context+memory+genre_conventions+locale_formatting+stable_prefix]` | en->th | life-act | 25 | 23 | 92% | 1.08 |
| `llm[domain+glossary+register+context+memory+locale_formatting+stable_prefix]` | en->th | life-act | 25 | 24 | 96% | 1.04 |
| `llm[domain+glossary+register+context+memory+naturalize+genre_conventions+genre_rewrite+locale_formatting+stable_prefix]` | en->th | life-act | 25 | 24 | 96% | 1.04 |
| `llm[domain+glossary+register+context+memory+naturalize+genre_rewrite+locale_formatting+stable_prefix]` | en->th | life-act | 25 | 23 | 92% | 1.08 |

Terms = glossary and defined terms found in the source of at least two items of the document. A term is rendered one way when every occurrence uses the same rendering among its approved or pinned target, its forbidden variants and the renderings this run proposed; an output with none of them counts against it. Each public test set is one document per direction, so this covers one document.

Δ chrF and Δ Term acc. cells read `difference [95% interval]`, computed on the items both modes translated (Paired N; term accuracy uses only the items with labelled terms). `*` marks a difference with p < 0.05 after Holm correction within each table, language pair and metric. p chrF and p Term are those corrected p-values (paired approximate randomization); raw p-values are in `comparisons.json`.

> **Small sample.** Some comparisons have fewer than 50 paired items (smallest: 44). Intervals are wide and a difference that is not marked `*` may still be real; treat these as rough.

## Needs-review flagging

| Mode | Pair | Signals used | Threshold | Flagged | Bad caught | chrF-bad caught | Term-bad caught | Bad among unflagged |
|---|---|---|---|---|---|---|---|---|
| llm[domain+glossary+register+context+memory+locale_formatting+stable_prefix] | en->th | signals | 0.50 | 9/50 (18%) | 3/5 (60%) | 0/2 (0%) | 3/3 (100%) | 5% |
| llm[domain+glossary+register+context+memory+locale_formatting+stable_prefix] | en->th | signals | 0.70 | 50/50 (100%) | 5/5 (100%) | 2/2 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+locale_formatting+stable_prefix] | en->th | signals | 0.80 | 50/50 (100%) | 5/5 (100%) | 2/2 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+locale_formatting+stable_prefix] | en->th | signals | 0.85 | 50/50 (100%) | 5/5 (100%) | 2/2 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+locale_formatting+stable_prefix] | en->th | signals | 0.90 | 50/50 (100%) | 5/5 (100%) | 2/2 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+locale_formatting+stable_prefix] | en->th | signals | 0.95 | 50/50 (100%) | 5/5 (100%) | 2/2 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+genre_conventions+locale_formatting+stable_prefix] | en->th | signals | 0.50 | 11/50 (22%) | 4/7 (57%) | 0/3 (0%) | 4/4 (100%) | 8% |
| llm[domain+glossary+register+context+memory+genre_conventions+locale_formatting+stable_prefix] | en->th | signals | 0.70 | 50/50 (100%) | 7/7 (100%) | 3/3 (100%) | 4/4 (100%) | – |
| llm[domain+glossary+register+context+memory+genre_conventions+locale_formatting+stable_prefix] | en->th | signals | 0.80 | 50/50 (100%) | 7/7 (100%) | 3/3 (100%) | 4/4 (100%) | – |
| llm[domain+glossary+register+context+memory+genre_conventions+locale_formatting+stable_prefix] | en->th | signals | 0.85 | 50/50 (100%) | 7/7 (100%) | 3/3 (100%) | 4/4 (100%) | – |
| llm[domain+glossary+register+context+memory+genre_conventions+locale_formatting+stable_prefix] | en->th | signals | 0.90 | 50/50 (100%) | 7/7 (100%) | 3/3 (100%) | 4/4 (100%) | – |
| llm[domain+glossary+register+context+memory+genre_conventions+locale_formatting+stable_prefix] | en->th | signals | 0.95 | 50/50 (100%) | 7/7 (100%) | 3/3 (100%) | 4/4 (100%) | – |
| llm[domain+glossary+register+context+memory+naturalize+genre_rewrite+locale_formatting+stable_prefix] | en->th | signals | 0.50 | 9/50 (18%) | 3/6 (50%) | 0/3 (0%) | 3/3 (100%) | 7% |
| llm[domain+glossary+register+context+memory+naturalize+genre_rewrite+locale_formatting+stable_prefix] | en->th | signals | 0.70 | 50/50 (100%) | 6/6 (100%) | 3/3 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+naturalize+genre_rewrite+locale_formatting+stable_prefix] | en->th | signals | 0.80 | 50/50 (100%) | 6/6 (100%) | 3/3 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+naturalize+genre_rewrite+locale_formatting+stable_prefix] | en->th | signals | 0.85 | 50/50 (100%) | 6/6 (100%) | 3/3 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+naturalize+genre_rewrite+locale_formatting+stable_prefix] | en->th | signals | 0.90 | 50/50 (100%) | 6/6 (100%) | 3/3 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+naturalize+genre_rewrite+locale_formatting+stable_prefix] | en->th | signals | 0.95 | 50/50 (100%) | 6/6 (100%) | 3/3 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+naturalize+genre_conventions+genre_rewrite+locale_formatting+stable_prefix] | en->th | signals | 0.50 | 10/50 (20%) | 3/7 (43%) | 0/4 (0%) | 3/3 (100%) | 10% |
| llm[domain+glossary+register+context+memory+naturalize+genre_conventions+genre_rewrite+locale_formatting+stable_prefix] | en->th | signals | 0.70 | 50/50 (100%) | 7/7 (100%) | 4/4 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+naturalize+genre_conventions+genre_rewrite+locale_formatting+stable_prefix] | en->th | signals | 0.80 | 50/50 (100%) | 7/7 (100%) | 4/4 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+naturalize+genre_conventions+genre_rewrite+locale_formatting+stable_prefix] | en->th | signals | 0.85 | 50/50 (100%) | 7/7 (100%) | 4/4 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+naturalize+genre_conventions+genre_rewrite+locale_formatting+stable_prefix] | en->th | signals | 0.90 | 50/50 (100%) | 7/7 (100%) | 4/4 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+naturalize+genre_conventions+genre_rewrite+locale_formatting+stable_prefix] | en->th | signals | 0.95 | 50/50 (100%) | 7/7 (100%) | 4/4 (100%) | 3/3 (100%) | – |

Unit: eval item (flagged if any of its segments needs review). Bad = sentence chrF below 60 against the reference (chrF-bad) or a labelled expected term missing or replaced by a forbidden variant (term-bad). A missed glossary term always flags, so term-bad recall is high by construction; chrF-bad is the independent test. Bad among unflagged = share of the items a reviewer would skip that are bad.

Translation memory: data/public/v0.3/translation_memory.csv, 118 rows, embedder `hashing-trigram`, limit 3, min score 0.5. Leakage guard: Translation memory entries whose normalized source text occurs in the item's source, or whose normalized target text occurs in the item's reference, are never retrieved.
