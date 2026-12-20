# Parlance eval — 2026-12-20T04:48:36+00:00

- Dataset: `data/public/vi-v0.1/test_set.s.jsonl` (50 items, origin: public, sha256 `9c98a4cf5cf9`, version `fleurs-vi-en@0.1`)
- Subset **S**: 50 of the 694 items in `test_set.jsonl` (seed 20261108). It shows only larger differences than the full set; use the full set for published numbers.
- LLM: `anthropic/claude-sonnet-5-5` (requested temperature 0.0)
- Prompt template: `translate.v1@8efe4b52`
- Concurrency: 8 model calls at a time; 0 rate-limit retries
- Git: `3616067`

> **Review: unreviewed.** Unreviewed: references are FLoRes-101's professional human translations (general-domain Wikinews/Wikivoyage/Wikijunior sentences, English original), not checked by a native speaker or an LLM; expected terms were labelled automatically from a draft glossary (data/public/vi-v0.1/README.md). Treat the numbers as preliminary.

| Pair | Mode | N | chrF | Term acc. | TM hit rate | Forbidden | Errors | Numbering failures | Extra text | COMET | Avg latency (ms) | Cached input | Cost (USD) | Cost / 1k items (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| en->vi | llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | 25 | 55.3 | 100% | 8% | 0 | 0 | 0 (0%) | 0 (0%) | 0.889 | 3289 | 0% | 0.1006 | 4.02 |
| en->vi | llm[domain+glossary+register+context+memory+stable_prefix] | 25 | 61.9 | 100% | 8% | 0 | 0 | 0 (0%) | 0 (0%) | 0.898 | 1872 | 0% | 0.0504 | 2.02 |
| vi->en | llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | 25 | 57.0 | 100% | 0% | 0 | 0 | 0 (0%) | 0 (0%) | 0.871 | 2595 | 0% | 0.0689 | 2.76 |
| vi->en | llm[domain+glossary+register+context+memory+stable_prefix] | 25 | 61.6 | 100% | 0% | 0 | 0 | 0 (0%) | 0 (0%) | 0.873 | 1109 | 0% | 0.0332 | 1.33 |

Term acc. = labelled expected terms rendered with the approved translation (micro-average). TM hit rate = items whose prompt had at least one translation memory example. Forbidden = outputs using a banned variant. Numbering failures = LLM outputs that lost the `[n]` segment numbering (the text is kept but not aligned to segments; weak models do this more). Extra text = outputs much longer than the source needs or with markdown the source does not have (often an added explanation, a repeated sentence or invented content; review them). Cached input = share of input tokens read from the provider's prompt cache (billed at about a tenth). Cost / 1k items = mean cost of a successful item x 1,000; "not priced" = LiteLLM has no price for the model (usual for local models; set PARLANCE_LLM_USD_PER_1K_INPUT_TOKENS/_OUTPUT_TOKENS), and "(configured)" marks a cost from those rates. Quality columns exclude errored items.

## Scores with 95% intervals

| Pair | Mode | chrF | Term acc. | N (chrF / terms) |
|---|---|---|---|---|
| en->vi | llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | 55.3 [51.6, 59.0] | 100% [100%, 100%] | 25 / 7 |
| en->vi | llm[domain+glossary+register+context+memory+stable_prefix] | 61.9 [58.3, 65.8] | 100% [100%, 100%] | 25 / 7 |
| vi->en | llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | 57.0 [52.0, 62.0] | 100% [100%, 100%] | 25 / 7 |
| vi->en | llm[domain+glossary+register+context+memory+stable_prefix] | 61.6 [56.2, 66.5] | 100% [100%, 100%] | 25 / 7 |

Each cell reads `score [95% interval]`: a bootstrap over that mode's own successful items, so it shows how precisely one score is measured on this set. To compare modes use the paired differences below, which are tighter.

## Comparisons (variant minus `vs`)

| Pair | Variant | vs | Δ chrF | Δ Term acc. (pp) | Δ Forbidden | Δ Cost / segment (USD) | Δ Avg latency / segment (ms) | Errors (variant / vs) | p chrF | p Term | Paired N |
|---|---|---|---|---|---|---|---|---|---|---|---|
| en->vi | llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | llm[domain+glossary+register+context+memory+stable_prefix] | -6.6 [-9.0, -4.3] * | +0 [+0, +0] | +0 | +0.00186 | +1312 | 0 / 0 | <0.001 | 1.000 | 25 |
| vi->en | llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | llm[domain+glossary+register+context+memory+stable_prefix] | -4.6 [-6.9, -2.0] * | +0 [+0, +0] | +0 | +0.00115 | +1198 | 0 / 0 | 0.002 | 1.000 | 25 |

Pairs from `--compare A:B`, plus each `refine`, `naturalize` or `language_pack` variant against the same features without that pass. Δ Cost and Δ Avg latency are per segment, over each variant's own successful items as in the main table (latency is model time: draft, critic, refine and naturalize calls, not the quality estimate; cost covers every call, the quality estimate included); a positive value is what the variant adds. Errored items are excluded.

## Naturalize pass (rewrite to read natively, kept only if the checks still pass)

| Pair | Variant | Items | Segments | Sent | Rewritten | Accepted | Rejected | Acceptance rate | Rejection reasons | Fallbacks | Rewrite cost (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| en->vi | llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | 25 | 27 | 27 | 26 | 25 | 1 | 96% | terms 1 | 0 | 0.0522 |
| vi->en | llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | 25 | 31 | 31 | 23 | 22 | 1 | 96% | negation 1 | 0 | 0.0357 |

Sent = segments sent to the rewrite. Rewritten = segments the model returned changed; the guard judged each. Accepted = rewrites kept; Rejected = rewrites refused, whose segments keep the draft. Acceptance rate = accepted / rewritten (– when nothing was rewritten). Rejection reasons = rejected rewrites per reason, most frequent first: the name of a gate that fails on the rewrite with evidence the draft did not have (`negation` also when the rewrite adds or drops a negation), `length` (far shorter or longer than the draft), `terms` (an expected term the draft had is lost), `forbidden` (a forbidden variant the draft did not use), `guard_error` (a check failed) or `document:<gate>` / `document:terms` (the kept rewrites together made the whole text worse, so all were dropped); a rewrite with two reasons counts in both. Fallbacks = items where the pass kept every draft because the rewrite failed, lost its numbering, returned an empty or merged segment or was skipped (not the same as nothing to change). Rewrite cost = the rewrite calls only (already in the main table's cost); "unknown" = some calls had no price.

## Speed

| Pair | Mode | Item ms p50 / p95 | Segment ms p50 / p95 | Model ms / segment p50 | Document ms mean | Calls / segment | Tokens in / out per segment | Cost / 1k segments (USD) | Retries (ms) |
|---|---|---|---|---|---|---|---|---|---|
| en->vi | llm[domain+glossary+register+context+memory+stable_prefix] | 1,846 / 2,473 | 1,679 / 2,282 | 1,662 | 47,243 | 0.93 | 392 / 108 | 1.868 | 0 (0.0) |
| vi->en | llm[domain+glossary+register+context+memory+stable_prefix] | 884 / 1,694 | 841 / 1,694 | 838 | 27,817 | 0.81 | 324 / 42 | 1.070 | 0 (0.0) |
| en->vi | llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | 3,185 / 4,952 | 3,084 / 4,680 | 3,049 | 83,031 | 1.85 | 889 / 195 | 3.727 | 0 (0.0) |
| vi->en | llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | 2,594 / 3,428 | 2,298 / 3,171 | 2,296 | 65,305 | 1.61 | 691 / 84 | 2.223 | 0 (0.0) |

Item ms = an item's wall-clock time end to end (its document's context step when it ran it, the translation and every check), without rate-limited attempts and backoff waits (Retries). Segment ms = item time over its segments. Model ms = the draft, critique, refine and naturalize calls only. Document ms = the summed item times of a document (compute time: with concurrency the items overlap). p50 and p95 are over items. Measured at concurrency 8 on Windows-11-10.0.26300-SP0, 20 CPUs; numbers from other machines or concurrency do not compare. Full numbers: `speed.json`.

Milliseconds per segment by stage (retrieve = segment, glossary, memory and prompt build; naturalize = the rewrite call; check = terms, facts and output checks and the naturalize guard):

| Pair | Mode | retrieve | translate | naturalize | check |
|---|---|---|---|---|---|
| en->vi | llm[domain+glossary+register+context+memory+stable_prefix] | 14 | 1,733 | – | 2.2 |
| vi->en | llm[domain+glossary+register+context+memory+stable_prefix] | 1.5 | 894 | – | 1.2 |
| en->vi | llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | 10 | 1,560 | 1,485 | 19 |
| vi->en | llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | 1.0 | 852 | 1,241 | 12 |

## Term consistency (same term, same rendering across the document)

| Variant | Pair | Document | Terms in 2+ items | Rendered one way | Share | Distinct renderings (mean) |
|---|---|---|---|---|---|---|
| `llm[domain+glossary+register+context+memory+naturalize+stable_prefix]` | vi->en | fleurs-test | 2 | 2 | 100% | 1.00 |
| `llm[domain+glossary+register+context+memory+stable_prefix]` | vi->en | fleurs-test | 2 | 2 | 100% | 1.00 |

Terms = glossary and defined terms found in the source of at least two items of the document. A term is rendered one way when every occurrence uses the same rendering among its approved or pinned target, its forbidden variants and the renderings this run proposed; an output with none of them counts against it. Each public test set is one document per direction, so this covers one document.

Δ chrF and Δ Term acc. cells read `difference [95% interval]`, computed on the items both modes translated (Paired N; term accuracy uses only the items with labelled terms). `*` marks a difference with p < 0.05 after Holm correction within each table, language pair and metric. p chrF and p Term are those corrected p-values (paired approximate randomization); raw p-values are in `comparisons.json`.

> **Small sample.** Some comparisons have fewer than 50 paired items (smallest: 7). Intervals are wide and a difference that is not marked `*` may still be real; treat these as rough.

## Needs-review flagging

| Mode | Pair | Signals used | Threshold | Flagged | Bad caught | chrF-bad caught | Term-bad caught | Bad among unflagged |
|---|---|---|---|---|---|---|---|---|
| llm[domain+glossary+register+context+memory+stable_prefix] | en->vi | signals | 0.50 | 2/25 (8%) | 1/10 (10%) | 1/10 (10%) | 0/0 (–) | 39% |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->vi | signals | 0.70 | 25/25 (100%) | 10/10 (100%) | 10/10 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->vi | signals | 0.80 | 25/25 (100%) | 10/10 (100%) | 10/10 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->vi | signals | 0.85 | 25/25 (100%) | 10/10 (100%) | 10/10 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->vi | signals | 0.90 | 25/25 (100%) | 10/10 (100%) | 10/10 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->vi | signals | 0.95 | 25/25 (100%) | 10/10 (100%) | 10/10 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | vi->en | signals | 0.50 | 1/25 (4%) | 0/14 (0%) | 0/14 (0%) | 0/0 (–) | 58% |
| llm[domain+glossary+register+context+memory+stable_prefix] | vi->en | signals | 0.70 | 25/25 (100%) | 14/14 (100%) | 14/14 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | vi->en | signals | 0.80 | 25/25 (100%) | 14/14 (100%) | 14/14 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | vi->en | signals | 0.85 | 25/25 (100%) | 14/14 (100%) | 14/14 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | vi->en | signals | 0.90 | 25/25 (100%) | 14/14 (100%) | 14/14 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | vi->en | signals | 0.95 | 25/25 (100%) | 14/14 (100%) | 14/14 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.50 | 3/50 (6%) | 1/24 (4%) | 1/24 (4%) | 0/0 (–) | 49% |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.70 | 50/50 (100%) | 24/24 (100%) | 24/24 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.80 | 50/50 (100%) | 24/24 (100%) | 24/24 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.85 | 50/50 (100%) | 24/24 (100%) | 24/24 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.90 | 50/50 (100%) | 24/24 (100%) | 24/24 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.95 | 50/50 (100%) | 24/24 (100%) | 24/24 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | en->vi | signals | 0.50 | 2/25 (8%) | 2/17 (12%) | 2/17 (12%) | 0/0 (–) | 65% |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | en->vi | signals | 0.70 | 25/25 (100%) | 17/17 (100%) | 17/17 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | en->vi | signals | 0.80 | 25/25 (100%) | 17/17 (100%) | 17/17 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | en->vi | signals | 0.85 | 25/25 (100%) | 17/17 (100%) | 17/17 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | en->vi | signals | 0.90 | 25/25 (100%) | 17/17 (100%) | 17/17 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | en->vi | signals | 0.95 | 25/25 (100%) | 17/17 (100%) | 17/17 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | vi->en | signals | 0.50 | 1/25 (4%) | 0/14 (0%) | 0/14 (0%) | 0/0 (–) | 58% |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | vi->en | signals | 0.70 | 25/25 (100%) | 14/14 (100%) | 14/14 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | vi->en | signals | 0.80 | 25/25 (100%) | 14/14 (100%) | 14/14 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | vi->en | signals | 0.85 | 25/25 (100%) | 14/14 (100%) | 14/14 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | vi->en | signals | 0.90 | 25/25 (100%) | 14/14 (100%) | 14/14 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | vi->en | signals | 0.95 | 25/25 (100%) | 14/14 (100%) | 14/14 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | all | signals | 0.50 | 3/50 (6%) | 2/31 (6%) | 2/31 (6%) | 0/0 (–) | 62% |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | all | signals | 0.70 | 50/50 (100%) | 31/31 (100%) | 31/31 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | all | signals | 0.80 | 50/50 (100%) | 31/31 (100%) | 31/31 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | all | signals | 0.85 | 50/50 (100%) | 31/31 (100%) | 31/31 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | all | signals | 0.90 | 50/50 (100%) | 31/31 (100%) | 31/31 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | all | signals | 0.95 | 50/50 (100%) | 31/31 (100%) | 31/31 (100%) | 0/0 (–) | – |

Unit: eval item (flagged if any of its segments needs review). Bad = sentence chrF below 60 against the reference (chrF-bad) or a labelled expected term missing or replaced by a forbidden variant (term-bad). A missed glossary term always flags, so term-bad recall is high by construction; chrF-bad is the independent test. Bad among unflagged = share of the items a reviewer would skip that are bad.

Translation memory: data/public/vi-v0.1/translation_memory.csv, 298 rows, embedder `hashing-trigram`, limit 3, min score 0.5. Leakage guard: Translation memory entries whose normalized source text occurs in the item's source, or whose normalized target text occurs in the item's reference, are never retrieved.
