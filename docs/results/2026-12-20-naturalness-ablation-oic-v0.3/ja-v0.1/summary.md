# Parlance eval — 2026-12-20T04:46:41+00:00

- Dataset: `data/public/ja-v0.1/test_set.s.jsonl` (50 items, origin: public, sha256 `90c6b20728f9`, version `jlt-insurance-acts@0.1`)
- Subset **S**: 50 of the 668 items in `test_set.jsonl` (seed 20261108). It shows only larger differences than the full set; use the full set for published numbers.
- LLM: `anthropic/claude-sonnet-5-5` (requested temperature 0.0)
- Prompt template: `translate.v1@8efe4b52`
- Concurrency: 8 model calls at a time; 0 rate-limit retries
- Git: `3616067`

> **Review: unreviewed.** Unreviewed: references are the Ministry of Justice's published (unofficial) English translations of Japanese insurance law, not checked by a native speaker or an LLM; expected terms were labelled automatically from a draft glossary (data/public/ja-v0.1/README.md). Treat the numbers as preliminary.

| Pair | Mode | N | chrF | Term acc. | TM hit rate | Forbidden | Errors | Numbering failures | Extra text | COMET | Avg latency (ms) | Cached input | Cost (USD) | Cost / 1k items (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| en->ja | llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | 26 | 79.0 | 100% | 69% | 0 | 0 | 0 (0%) | 0 (0%) | 0.959 | 3767 | 0% | 0.1379 | 5.30 |
| en->ja | llm[domain+glossary+register+context+memory+stable_prefix] | 26 | 78.2 | 100% | 69% | 0 | 0 | 0 (0%) | 0 (0%) | 0.959 | 1822 | 0% | 0.0720 | 2.77 |
| ja->en | llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | 24 | 65.7 | 100% | 0% | 0 | 0 | 0 (0%) | 0 (0%) | 0.860 | 2868 | 0% | 0.0909 | 3.79 |
| ja->en | llm[domain+glossary+register+context+memory+stable_prefix] | 24 | 70.1 | 100% | 0% | 0 | 0 | 0 (0%) | 1 (4%) | 0.866 | 1341 | 0% | 0.0545 | 2.27 |

Term acc. = labelled expected terms rendered with the approved translation (micro-average). TM hit rate = items whose prompt had at least one translation memory example. Forbidden = outputs using a banned variant. Numbering failures = LLM outputs that lost the `[n]` segment numbering (the text is kept but not aligned to segments; weak models do this more). Extra text = outputs much longer than the source needs or with markdown the source does not have (often an added explanation, a repeated sentence or invented content; review them). Cached input = share of input tokens read from the provider's prompt cache (billed at about a tenth). Cost / 1k items = mean cost of a successful item x 1,000; "not priced" = LiteLLM has no price for the model (usual for local models; set PARLANCE_LLM_USD_PER_1K_INPUT_TOKENS/_OUTPUT_TOKENS), and "(configured)" marks a cost from those rates. Quality columns exclude errored items.

## Scores with 95% intervals

| Pair | Mode | chrF | Term acc. | N (chrF / terms) |
|---|---|---|---|---|
| en->ja | llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | 79.0 [71.0, 87.2] | 100% [100%, 100%] | 26 / 24 |
| en->ja | llm[domain+glossary+register+context+memory+stable_prefix] | 78.2 [69.7, 85.9] | 100% [100%, 100%] | 26 / 24 |
| ja->en | llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | 65.7 [60.5, 70.9] | 100% [100%, 100%] | 24 / 22 |
| ja->en | llm[domain+glossary+register+context+memory+stable_prefix] | 70.1 [65.6, 73.8] | 100% [100%, 100%] | 24 / 22 |

Each cell reads `score [95% interval]`: a bootstrap over that mode's own successful items, so it shows how precisely one score is measured on this set. To compare modes use the paired differences below, which are tighter.

## Comparisons (variant minus `vs`)

| Pair | Variant | vs | Δ chrF | Δ Term acc. (pp) | Δ Forbidden | Δ Cost / segment (USD) | Δ Avg latency / segment (ms) | Errors (variant / vs) | p chrF | p Term | Paired N |
|---|---|---|---|---|---|---|---|---|---|---|---|
| en->ja | llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | llm[domain+glossary+register+context+memory+stable_prefix] | +0.8 [-2.6, +3.6] | +0 [+0, +0] | +0 | +0.00244 | +1872 | 0 / 0 | 0.640 | 1.000 | 26 |
| ja->en | llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | llm[domain+glossary+register+context+memory+stable_prefix] | -4.4 [-7.1, -1.5] * | +0 [+0, +0] | +0 | +0.00130 | +1309 | 0 / 0 | 0.004 | 1.000 | 24 |

Pairs from `--compare A:B`, plus each `refine` variant against the same features without `refine`. Δ Cost and Δ Avg latency are per segment, over each variant's own successful items as in the main table (latency is model time: draft, critic, refine and naturalize calls, not the quality estimate; cost covers every call, the quality estimate included); a positive value is what the variant adds. Errored items are excluded.

## Naturalize pass (rewrite to read natively, kept only if the checks still pass)

| Pair | Variant | Items | Segments | Sent | Rewritten | Accepted | Rejected | Acceptance rate | Rejection reasons | Fallbacks | Rewrite cost (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| en->ja | llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | 26 | 27 | 27 | 8 | 8 | 0 | 100% | – | 2 | 0.0667 |
| ja->en | llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | 24 | 28 | 28 | 28 | 12 | 16 | 43% | terms 15, identifiers 1, negation 1 | 0 | 0.0395 |

Sent = segments sent to the rewrite. Rewritten = segments the model returned changed; the guard judged each. Accepted = rewrites kept; Rejected = rewrites refused, whose segments keep the draft. Acceptance rate = accepted / rewritten (– when nothing was rewritten). Rejection reasons = rejected rewrites per reason, most frequent first: the name of a gate that fails on the rewrite with evidence the draft did not have (`negation` also when the rewrite adds or drops a negation), `length` (far shorter or longer than the draft), `terms` (an expected term the draft had is lost), `forbidden` (a forbidden variant the draft did not use), `guard_error` (a check failed) or `document:<gate>` / `document:terms` (the kept rewrites together made the whole text worse, so all were dropped); a rewrite with two reasons counts in both. Fallbacks = items where the pass kept every draft because the rewrite failed, lost its numbering, returned an empty or merged segment or was skipped (not the same as nothing to change). Rewrite cost = the rewrite calls only (already in the main table's cost); "unknown" = some calls had no price.

## Speed

| Pair | Mode | Item ms p50 / p95 | Segment ms p50 / p95 | Model ms / segment p50 | Document ms mean | Calls / segment | Tokens in / out per segment | Cost / 1k segments (USD) | Retries (ms) |
|---|---|---|---|---|---|---|---|---|---|
| en->ja | llm[domain+glossary+register+context+memory+stable_prefix] | 1,760 / 3,157 | 1,697 / 3,157 | 1,664 | 50,349 | 0.96 | 967 / 73 | 2.667 | 0 (0.0) |
| ja->en | llm[domain+glossary+register+context+memory+stable_prefix] | 1,146 / 2,714 | 1,075 / 2,714 | 1,072 | 32,264 | 0.86 | 502 / 94 | 1.945 | 0 (0.0) |
| en->ja | llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | 3,365 / 5,925 | 3,284 / 5,815 | 3,246 | 99,005 | 1.93 | 1,472 / 216 | 5.107 | 0 (0.0) |
| ja->en | llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | 2,653 / 4,052 | 2,560 / 4,052 | 2,527 | 69,602 | 1.71 | 921 / 141 | 3.248 | 0 (0.0) |

Item ms = an item's wall-clock time end to end (its document's context step when it ran it, the translation and every check), without rate-limited attempts and backoff waits (Retries). Segment ms = item time over its segments. Model ms = the draft, critique, refine and naturalize calls only. Document ms = the summed item times of a document (compute time: with concurrency the items overlap). p50 and p95 are over items. Measured at concurrency 8 on Windows-11-10.0.26300-SP0, 20 CPUs; numbers from other machines or concurrency do not compare. Full numbers: `speed.json`.

Milliseconds per segment by stage (retrieve = segment, glossary, memory and prompt build; naturalize = the rewrite call; check = terms, facts and output checks and the naturalize guard):

| Pair | Mode | retrieve | translate | naturalize | check |
|---|---|---|---|---|---|
| en->ja | llm[domain+glossary+register+context+memory+stable_prefix] | 107 | 1,755 | – | 2.9 |
| ja->en | llm[domain+glossary+register+context+memory+stable_prefix] | 0.8 | 1,149 | – | 1.9 |
| en->ja | llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | 28 | 1,432 | 2,196 | 12 |
| ja->en | llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | 1.0 | 1,077 | 1,382 | 26 |

## Term consistency (same term, same rendering across the document)

| Variant | Pair | Document | Terms in 2+ items | Rendered one way | Share | Distinct renderings (mean) |
|---|---|---|---|---|---|---|
| `llm[domain+glossary+register+context+memory+naturalize+stable_prefix]` | en->ja | insurance-act | 15 | 12 | 80% | 1.20 |
| `llm[domain+glossary+register+context+memory+stable_prefix]` | en->ja | insurance-act | 15 | 12 | 80% | 1.20 |
| `llm[domain+glossary+register+context+memory+naturalize+stable_prefix]` | ja->en | insurance-act | 18 | 13 | 72% | 1.28 |
| `llm[domain+glossary+register+context+memory+stable_prefix]` | ja->en | insurance-act | 18 | 14 | 78% | 1.22 |

Terms = glossary and defined terms found in the source of at least two items of the document. A term is rendered one way when every occurrence uses the same rendering among its approved or pinned target, its forbidden variants and the renderings this run proposed; an output with none of them counts against it. Each public test set is one document per direction, so this covers one document.

Δ chrF and Δ Term acc. cells read `difference [95% interval]`, computed on the items both modes translated (Paired N; term accuracy uses only the items with labelled terms). `*` marks a difference with p < 0.05 after Holm correction within each table, language pair and metric. p chrF and p Term are those corrected p-values (paired approximate randomization); raw p-values are in `comparisons.json`.

> **Small sample.** Some comparisons have fewer than 50 paired items (smallest: 22). Intervals are wide and a difference that is not marked `*` may still be real; treat these as rough.

## Needs-review flagging

| Mode | Pair | Signals used | Threshold | Flagged | Bad caught | chrF-bad caught | Term-bad caught | Bad among unflagged |
|---|---|---|---|---|---|---|---|---|
| llm[domain+glossary+register+context+memory+stable_prefix] | en->ja | signals | 0.50 | 3/26 (12%) | 1/3 (33%) | 1/3 (33%) | 0/0 (–) | 9% |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->ja | signals | 0.70 | 26/26 (100%) | 3/3 (100%) | 3/3 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->ja | signals | 0.80 | 26/26 (100%) | 3/3 (100%) | 3/3 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->ja | signals | 0.85 | 26/26 (100%) | 3/3 (100%) | 3/3 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->ja | signals | 0.90 | 26/26 (100%) | 3/3 (100%) | 3/3 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->ja | signals | 0.95 | 26/26 (100%) | 3/3 (100%) | 3/3 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | ja->en | signals | 0.50 | 2/24 (8%) | 1/7 (14%) | 1/7 (14%) | 0/0 (–) | 27% |
| llm[domain+glossary+register+context+memory+stable_prefix] | ja->en | signals | 0.70 | 24/24 (100%) | 7/7 (100%) | 7/7 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | ja->en | signals | 0.80 | 24/24 (100%) | 7/7 (100%) | 7/7 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | ja->en | signals | 0.85 | 24/24 (100%) | 7/7 (100%) | 7/7 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | ja->en | signals | 0.90 | 24/24 (100%) | 7/7 (100%) | 7/7 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | ja->en | signals | 0.95 | 24/24 (100%) | 7/7 (100%) | 7/7 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.50 | 5/50 (10%) | 2/10 (20%) | 2/10 (20%) | 0/0 (–) | 18% |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.70 | 50/50 (100%) | 10/10 (100%) | 10/10 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.80 | 50/50 (100%) | 10/10 (100%) | 10/10 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.85 | 50/50 (100%) | 10/10 (100%) | 10/10 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.90 | 50/50 (100%) | 10/10 (100%) | 10/10 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.95 | 50/50 (100%) | 10/10 (100%) | 10/10 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | en->ja | signals | 0.50 | 3/26 (12%) | 1/3 (33%) | 1/3 (33%) | 0/0 (–) | 9% |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | en->ja | signals | 0.70 | 26/26 (100%) | 3/3 (100%) | 3/3 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | en->ja | signals | 0.80 | 26/26 (100%) | 3/3 (100%) | 3/3 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | en->ja | signals | 0.85 | 26/26 (100%) | 3/3 (100%) | 3/3 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | en->ja | signals | 0.90 | 26/26 (100%) | 3/3 (100%) | 3/3 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | en->ja | signals | 0.95 | 26/26 (100%) | 3/3 (100%) | 3/3 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | ja->en | signals | 0.50 | 3/24 (12%) | 1/8 (12%) | 1/8 (12%) | 0/0 (–) | 33% |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | ja->en | signals | 0.70 | 24/24 (100%) | 8/8 (100%) | 8/8 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | ja->en | signals | 0.80 | 24/24 (100%) | 8/8 (100%) | 8/8 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | ja->en | signals | 0.85 | 24/24 (100%) | 8/8 (100%) | 8/8 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | ja->en | signals | 0.90 | 24/24 (100%) | 8/8 (100%) | 8/8 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | ja->en | signals | 0.95 | 24/24 (100%) | 8/8 (100%) | 8/8 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | all | signals | 0.50 | 6/50 (12%) | 2/11 (18%) | 2/11 (18%) | 0/0 (–) | 20% |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | all | signals | 0.70 | 50/50 (100%) | 11/11 (100%) | 11/11 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | all | signals | 0.80 | 50/50 (100%) | 11/11 (100%) | 11/11 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | all | signals | 0.85 | 50/50 (100%) | 11/11 (100%) | 11/11 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | all | signals | 0.90 | 50/50 (100%) | 11/11 (100%) | 11/11 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | all | signals | 0.95 | 50/50 (100%) | 11/11 (100%) | 11/11 (100%) | 0/0 (–) | – |

Unit: eval item (flagged if any of its segments needs review). Bad = sentence chrF below 60 against the reference (chrF-bad) or a labelled expected term missing or replaced by a forbidden variant (term-bad). A missed glossary term always flags, so term-bad recall is high by construction; chrF-bad is the independent test. Bad among unflagged = share of the items a reviewer would skip that are bad.

Translation memory: data/public/ja-v0.1/translation_memory.csv, 782 rows, embedder `hashing-trigram`, limit 3, min score 0.5. Leakage guard: Translation memory entries whose normalized source text occurs in the item's source, or whose normalized target text occurs in the item's reference, are never retrieved.
