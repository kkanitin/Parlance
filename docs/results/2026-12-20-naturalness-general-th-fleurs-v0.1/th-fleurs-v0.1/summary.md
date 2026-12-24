# Parlance eval — 2026-12-20T13:49:34+00:00

- Dataset: `data/public/th-fleurs-v0.1/test_set.m.jsonl` (75 items, origin: public, sha256 `9f37eb5476e3`, version `fleurs-th-en@0.1`)
- Subset **M**: 150 of the 698 items in `test_set.jsonl` (seed 20261108). It shows only larger differences than the full set; use the full set for published numbers.
- LLM: `anthropic/claude-sonnet-5-5` (requested temperature 0.0)
- Prompt template: `translate.v1@8efe4b52`
- Concurrency: 8 model calls at a time; 0 rate-limit retries
- Git: `d3d20c2`

> **Review: unreviewed.** Unreviewed: references are FLoRes-101's professional human translations (general-domain Wikinews/Wikivoyage/Wikijunior sentences, English original), not checked by a native speaker or an LLM; expected terms were labelled automatically from a draft glossary (data/public/th-fleurs-v0.1/README.md). Treat the numbers as preliminary.

| Pair | Mode | N | chrF | Term acc. | TM hit rate | Forbidden | Errors | Numbering failures | Extra text | COMET | Avg latency (ms) | Cached input | Cost (USD) | Cost / 1k items (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| en->th | llm[domain+glossary+register+context+memory+naturalize+language_pack+stable_prefix] | 75 | 51.6 | 100% | 8% | 0 | 0 | 0 (0%) | 1 (1%) | 0.884 | 3682 | 76% | 0.3243 | 4.32 |
| en->th | llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | 75 | 51.3 | 100% | 8% | 0 | 0 | 0 (0%) | 2 (3%) | 0.881 | 3640 | 0% | 0.3460 | 4.61 |
| en->th | llm[domain+glossary+register+context+memory+stable_prefix] | 75 | 56.8 | 100% | 8% | 0 | 0 | 0 (0%) | 2 (3%) | 0.897 | 1941 | 0% | 0.1619 | 2.16 |

Term acc. = labelled expected terms rendered with the approved translation (micro-average). TM hit rate = items whose prompt had at least one translation memory example. Forbidden = outputs using a banned variant. Numbering failures = LLM outputs that lost the `[n]` segment numbering (the text is kept but not aligned to segments; weak models do this more). Extra text = outputs much longer than the source needs or with markdown the source does not have (often an added explanation, a repeated sentence or invented content; review them). Cached input = share of input tokens read from the provider's prompt cache (billed at about a tenth). Cost / 1k items = mean cost of a successful item x 1,000; "not priced" = LiteLLM has no price for the model (usual for local models; set PARLANCE_LLM_USD_PER_1K_INPUT_TOKENS/_OUTPUT_TOKENS), and "(configured)" marks a cost from those rates. Quality columns exclude errored items.

## Scores with 95% intervals

| Pair | Mode | chrF | Term acc. | N (chrF / terms) |
|---|---|---|---|---|
| en->th | llm[domain+glossary+register+context+memory+naturalize+language_pack+stable_prefix] | 51.6 [49.1, 54.2] | 100% [100%, 100%] | 75 / 17 |
| en->th | llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | 51.3 [48.9, 53.6] | 100% [100%, 100%] | 75 / 17 |
| en->th | llm[domain+glossary+register+context+memory+stable_prefix] | 56.8 [54.2, 59.2] | 100% [100%, 100%] | 75 / 17 |

Each cell reads `score [95% interval]`: a bootstrap over that mode's own successful items, so it shows how precisely one score is measured on this set. To compare modes use the paired differences below, which are tighter.

## Comparisons (variant minus `vs`)

| Pair | Variant | vs | Δ chrF | Δ Term acc. (pp) | Δ Forbidden | Δ Cost / segment (USD) | Δ Avg latency / segment (ms) | Errors (variant / vs) | p chrF | p Term | Paired N |
|---|---|---|---|---|---|---|---|---|---|---|---|
| en->th | llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | llm[domain+glossary+register+context+memory+stable_prefix] | -5.5 [-7.4, -3.7] * | +0 [+0, +0] | +0 | +0.00217 | +1500 | 0 / 0 | <0.001 | 1.000 | 75 |
| en->th | llm[domain+glossary+register+context+memory+naturalize+language_pack+stable_prefix] | llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | +0.3 [-1.0, +1.6] | +0 [+0, +0] | +0 | -0.00025 | +37 | 0 / 0 | 0.641 | 1.000 | 75 |

Pairs from `--compare A:B`, plus each `refine`, `naturalize` or `language_pack` variant against the same features without that pass. Δ Cost and Δ Avg latency are per segment, over each variant's own successful items as in the main table (latency is model time: draft, critic, refine and naturalize calls, not the quality estimate; cost covers every call, the quality estimate included); a positive value is what the variant adds. Errored items are excluded.

## Naturalize pass (rewrite to read natively, kept only if the checks still pass)

| Pair | Variant | Items | Segments | Sent | Rewritten | Accepted | Rejected | Acceptance rate | Rejection reasons | Fallbacks | Rewrite cost (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| en->th | llm[domain+glossary+register+context+memory+naturalize+language_pack+stable_prefix] | 75 | 85 | 85 | 78 | 72 | 6 | 92% | negation 4, length 1, terms 1 | 2 | 0.1672 |
| en->th | llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | 75 | 85 | 85 | 83 | 78 | 5 | 94% | negation 4, length 1 | 1 | 0.1868 |

Sent = segments sent to the rewrite. Rewritten = segments the model returned changed; the guard judged each. Accepted = rewrites kept; Rejected = rewrites refused, whose segments keep the draft. Acceptance rate = accepted / rewritten (– when nothing was rewritten). Rejection reasons = rejected rewrites per reason, most frequent first: the name of a gate that fails on the rewrite with evidence the draft did not have (`negation` also when the rewrite adds or drops a negation), `length` (far shorter or longer than the draft), `terms` (an expected term the draft had is lost), `forbidden` (a forbidden variant the draft did not use), `guard_error` (a check failed) or `document:<gate>` / `document:terms` (the kept rewrites together made the whole text worse, so all were dropped); a rewrite with two reasons counts in both. Fallbacks = items where the pass kept every draft because the rewrite failed, lost its numbering, returned an empty or merged segment or was skipped (not the same as nothing to change). Rewrite cost = the rewrite calls only (already in the main table's cost); "unknown" = some calls had no price.

## Speed

| Pair | Mode | Item ms p50 / p95 | Segment ms p50 / p95 | Model ms / segment p50 | Document ms mean | Calls / segment | Tokens in / out per segment | Cost / 1k segments (USD) | Retries (ms) |
|---|---|---|---|---|---|---|---|---|---|
| en->th | llm[domain+glossary+register+context+memory+stable_prefix] | 1,768 / 3,152 | 1,656 / 3,152 | 1,639 | 147,259 | 0.88 | 362 / 118 | 1.905 | 0 (0.0) |
| en->th | llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | 3,413 / 7,146 | 3,348 / 7,146 | 3,311 | 290,475 | 1.76 | 870 / 233 | 4.071 | 0 (0.0) |
| en->th | llm[domain+glossary+register+context+memory+naturalize+language_pack+stable_prefix] | 3,521 / 5,383 | 3,317 / 5,291 | 3,292 | 278,594 | 1.76 | 2,309 / 253 | 3.816 | 0 (0.0) |

Item ms = an item's wall-clock time end to end (its document's context step when it ran it, the translation and every check), without rate-limited attempts and backoff waits (Retries). Segment ms = item time over its segments. Model ms = the draft, critique, refine and naturalize calls only. Document ms = the summed item times of a document (compute time: with concurrency the items overlap). p50 and p95 are over items. Measured at concurrency 8 on Windows-11-10.0.26300-SP0, 20 CPUs; numbers from other machines or concurrency do not compare. Full numbers: `speed.json`.

Milliseconds per segment by stage (retrieve = segment, glossary, memory and prompt build; naturalize = the rewrite call; check = terms, facts and output checks and the naturalize guard):

| Pair | Mode | retrieve | translate | naturalize | check |
|---|---|---|---|---|---|
| en->th | llm[domain+glossary+register+context+memory+stable_prefix] | 17 | 1,712 | – | 2.4 |
| en->th | llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | 13 | 1,641 | 1,571 | 189 |
| en->th | llm[domain+glossary+register+context+memory+naturalize+language_pack+stable_prefix] | 9.5 | 1,607 | 1,642 | 19 |

## Term consistency (same term, same rendering across the document)

| Variant | Pair | Document | Terms in 2+ items | Rendered one way | Share | Distinct renderings (mean) |
|---|---|---|---|---|---|---|
| `llm[domain+glossary+register+context+memory+naturalize+language_pack+stable_prefix]` | en->th | fleurs-test | 5 | 5 | 100% | 1.00 |
| `llm[domain+glossary+register+context+memory+naturalize+stable_prefix]` | en->th | fleurs-test | 5 | 5 | 100% | 1.00 |
| `llm[domain+glossary+register+context+memory+stable_prefix]` | en->th | fleurs-test | 5 | 5 | 100% | 1.00 |

Terms = glossary and defined terms found in the source of at least two items of the document. A term is rendered one way when every occurrence uses the same rendering among its approved or pinned target, its forbidden variants and the renderings this run proposed; an output with none of them counts against it. Each public test set is one document per direction, so this covers one document.

Δ chrF and Δ Term acc. cells read `difference [95% interval]`, computed on the items both modes translated (Paired N; term accuracy uses only the items with labelled terms). `*` marks a difference with p < 0.05 after Holm correction within each table, language pair and metric. p chrF and p Term are those corrected p-values (paired approximate randomization); raw p-values are in `comparisons.json`.

> **Small sample.** Some comparisons have fewer than 50 paired items (smallest: 17). Intervals are wide and a difference that is not marked `*` may still be real; treat these as rough.

## Needs-review flagging

| Mode | Pair | Signals used | Threshold | Flagged | Bad caught | chrF-bad caught | Term-bad caught | Bad among unflagged |
|---|---|---|---|---|---|---|---|---|
| llm[domain+glossary+register+context+memory+stable_prefix] | en->th | signals | 0.50 | 3/75 (4%) | 3/49 (6%) | 3/49 (6%) | 0/0 (–) | 64% |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->th | signals | 0.70 | 75/75 (100%) | 49/49 (100%) | 49/49 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->th | signals | 0.80 | 75/75 (100%) | 49/49 (100%) | 49/49 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->th | signals | 0.85 | 75/75 (100%) | 49/49 (100%) | 49/49 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->th | signals | 0.90 | 75/75 (100%) | 49/49 (100%) | 49/49 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->th | signals | 0.95 | 75/75 (100%) | 49/49 (100%) | 49/49 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | en->th | signals | 0.50 | 4/75 (5%) | 4/60 (7%) | 4/60 (7%) | 0/0 (–) | 79% |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | en->th | signals | 0.70 | 75/75 (100%) | 60/60 (100%) | 60/60 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | en->th | signals | 0.80 | 75/75 (100%) | 60/60 (100%) | 60/60 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | en->th | signals | 0.85 | 75/75 (100%) | 60/60 (100%) | 60/60 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | en->th | signals | 0.90 | 75/75 (100%) | 60/60 (100%) | 60/60 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+naturalize+stable_prefix] | en->th | signals | 0.95 | 75/75 (100%) | 60/60 (100%) | 60/60 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+naturalize+language_pack+stable_prefix] | en->th | signals | 0.50 | 3/75 (4%) | 3/58 (5%) | 3/58 (5%) | 0/0 (–) | 76% |
| llm[domain+glossary+register+context+memory+naturalize+language_pack+stable_prefix] | en->th | signals | 0.70 | 75/75 (100%) | 58/58 (100%) | 58/58 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+naturalize+language_pack+stable_prefix] | en->th | signals | 0.80 | 75/75 (100%) | 58/58 (100%) | 58/58 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+naturalize+language_pack+stable_prefix] | en->th | signals | 0.85 | 75/75 (100%) | 58/58 (100%) | 58/58 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+naturalize+language_pack+stable_prefix] | en->th | signals | 0.90 | 75/75 (100%) | 58/58 (100%) | 58/58 (100%) | 0/0 (–) | – |
| llm[domain+glossary+register+context+memory+naturalize+language_pack+stable_prefix] | en->th | signals | 0.95 | 75/75 (100%) | 58/58 (100%) | 58/58 (100%) | 0/0 (–) | – |

Unit: eval item (flagged if any of its segments needs review). Bad = sentence chrF below 60 against the reference (chrF-bad) or a labelled expected term missing or replaced by a forbidden variant (term-bad). A missed glossary term always flags, so term-bad recall is high by construction; chrF-bad is the independent test. Bad among unflagged = share of the items a reviewer would skip that are bad.

Translation memory: data/public/th-fleurs-v0.1/translation_memory.csv, 296 rows, embedder `hashing-trigram`, limit 3, min score 0.5. Leakage guard: Translation memory entries whose normalized source text occurs in the item's source, or whose normalized target text occurs in the item's reference, are never retrieved.
