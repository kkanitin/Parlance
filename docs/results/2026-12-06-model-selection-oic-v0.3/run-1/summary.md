# Parlance eval — 2026-12-06T05:57:09+00:00

- Dataset: `data/public/v0.3/test_set.tuning.jsonl` (100 items, origin: public, sha256 `dd5caa261058`, version `oic-insurance-acts@0.3`)
- **Tuning set**: 100 of the 622 items in `test_set.jsonl` (seed 20261127). Use the full set for published numbers.
- LLM: `anthropic/claude-sonnet-5-5` (requested temperature 0.0)
- Also: `ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M` at `http://localhost:11434` (`<mode>@` rows)
- Prompt template: `translate.v1@8efe4b52`
- Concurrency: 1 model calls at a time; 0 rate-limit retries
- Git: `c46888f`

| Pair | Mode | N | chrF | Term acc. | TM hit rate | Forbidden | Errors | Numbering failures | Extra text | Avg latency (ms) | Cached input | Cost (USD) | Cost / 1k items (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| en->th | llm[domain+glossary+register+context+memory+stable_prefix] | 50 | 77.6 | 98% | 58% | 0 | 0 | 0 (0%) | 0 (0%) | 2324 | 0% | 0.2390 | 4.78 |
| en->th | llm[domain+glossary+register+context+memory+stable_prefix]@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | 50 | 66.1 | 98% | 58% | 0 | 0 | 0 (0%) | 1 (2%) | 4585 | 0% | not priced | not priced |
| th->en | llm[domain+glossary+register+context+memory+stable_prefix] | 50 | 70.6 | 99% | 0% | 0 | 0 | 0 (0%) | 0 (0%) | 2225 | 0% | 0.1722 | 3.44 |
| th->en | llm[domain+glossary+register+context+memory+stable_prefix]@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | 50 | 62.4 | 95% | 0% | 0 | 0 | 0 (0%) | 0 (0%) | 1512 | 0% | not priced | not priced |

Term acc. = labelled expected terms rendered with the approved translation (micro-average). TM hit rate = items whose prompt had at least one translation memory example. Forbidden = outputs using a banned variant. Numbering failures = LLM outputs that lost the `[n]` segment numbering (the text is kept but not aligned to segments; weak models do this more). Extra text = outputs much longer than the source needs or with markdown the source does not have (often an added explanation, a repeated sentence or invented content; review them). Cached input = share of input tokens read from the provider's prompt cache (billed at about a tenth). Cost / 1k items = mean cost of a successful item x 1,000; "not priced" = LiteLLM has no price for the model (usual for local models; set PARLANCE_LLM_USD_PER_1K_INPUT_TOKENS/_OUTPUT_TOKENS), and "(configured)" marks a cost from those rates. Quality columns exclude errored items.

## Scores with 95% intervals

| Pair | Mode | chrF | Term acc. | N (chrF / terms) |
|---|---|---|---|---|
| en->th | llm[domain+glossary+register+context+memory+stable_prefix] | 77.6 [74.9, 80.4] | 98% [95%, 100%] | 50 / 44 |
| en->th | llm[domain+glossary+register+context+memory+stable_prefix]@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | 66.1 [63.3, 69.0] | 98% [95%, 100%] | 50 / 44 |
| th->en | llm[domain+glossary+register+context+memory+stable_prefix] | 70.6 [68.6, 72.2] | 99% [97%, 100%] | 50 / 44 |
| th->en | llm[domain+glossary+register+context+memory+stable_prefix]@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | 62.4 [59.3, 65.0] | 95% [92%, 98%] | 50 / 44 |

Each cell reads `score [95% interval]`: a bootstrap over that mode's own successful items, so it shows how precisely one score is measured on this set. To compare modes use the paired differences below, which are tighter.

## Model comparison (`<mode>@<model>` minus `<mode>` on the default model)

| Pair | Mode | vs | Δ chrF | Δ Term acc. (pp) | Δ Forbidden | Δ Avg latency (ms) | Errors (model / default) | p chrF | p Term | Paired N |
|---|---|---|---|---|---|---|---|---|---|---|
| en->th | llm[domain+glossary+register+context+memory+stable_prefix]@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | llm[domain+glossary+register+context+memory+stable_prefix] | -11.4 [-13.2, -9.2] * | +0 [-2, +2] | +0 | +2261 | 0 / 0 | <0.001 | 1.000 | 50 |
| th->en | llm[domain+glossary+register+context+memory+stable_prefix]@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | llm[domain+glossary+register+context+memory+stable_prefix] | -8.2 [-10.5, -6.1] * | -3 [-6, -1] * | +0 | -713 | 0 / 0 | <0.001 | 0.032 | 50 |

Each row is the named model minus the default model in the same mode, so a negative Δ chrF is what switching models costs, and comparing rows across modes shows whether glossary and memory narrow the gap. Errored items are excluded.

## Term consistency (same term, same rendering across the document)

| Variant | Pair | Document | Terms in 2+ items | Rendered one way | Share | Distinct renderings (mean) |
|---|---|---|---|---|---|---|
| `llm[domain+glossary+register+context+memory+stable_prefix]` | en->th | life-act | 25 | 24 | 96% | 1.04 |
| `llm[domain+glossary+register+context+memory+stable_prefix]@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M` | en->th | life-act | 25 | 24 | 96% | 1.04 |
| `llm[domain+glossary+register+context+memory+stable_prefix]` | th->en | life-act | 35 | 33 | 94% | 1.06 |
| `llm[domain+glossary+register+context+memory+stable_prefix]@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M` | th->en | life-act | 35 | 32 | 91% | 1.06 |

Terms = glossary and defined terms found in the source of at least two items of the document. A term is rendered one way when every occurrence uses the same rendering among its approved or pinned target, its forbidden variants and the renderings this run proposed; an output with none of them counts against it. Each public test set is one document per direction, so this covers one document.

Δ chrF and Δ Term acc. cells read `difference [95% interval]`, computed on the items both modes translated (Paired N; term accuracy uses only the items with labelled terms). `*` marks a difference with p < 0.05 after Holm correction within each table, language pair and metric. p chrF and p Term are those corrected p-values (paired approximate randomization); raw p-values are in `comparisons.json`.

> **Small sample.** Some comparisons have fewer than 50 paired items (smallest: 44). Intervals are wide and a difference that is not marked `*` may still be real; treat these as rough.

## Needs-review flagging

| Mode | Pair | Signals used | Threshold | Flagged | Bad caught | chrF-bad caught | Term-bad caught | Bad among unflagged |
|---|---|---|---|---|---|---|---|---|
| llm[domain+glossary+register+context+memory+stable_prefix] | en->th | signals | 0.50 | 9/50 (18%) | 3/7 (43%) | 0/4 (0%) | 3/3 (100%) | 10% |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->th | signals | 0.70 | 50/50 (100%) | 7/7 (100%) | 4/4 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->th | signals | 0.80 | 50/50 (100%) | 7/7 (100%) | 4/4 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->th | signals | 0.85 | 50/50 (100%) | 7/7 (100%) | 4/4 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->th | signals | 0.90 | 50/50 (100%) | 7/7 (100%) | 4/4 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | en->th | signals | 0.95 | 50/50 (100%) | 7/7 (100%) | 4/4 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | th->en | signals | 0.50 | 7/50 (14%) | 5/11 (45%) | 2/8 (25%) | 3/3 (100%) | 14% |
| llm[domain+glossary+register+context+memory+stable_prefix] | th->en | signals | 0.70 | 50/50 (100%) | 11/11 (100%) | 8/8 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | th->en | signals | 0.80 | 50/50 (100%) | 11/11 (100%) | 8/8 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | th->en | signals | 0.85 | 50/50 (100%) | 11/11 (100%) | 8/8 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | th->en | signals | 0.90 | 50/50 (100%) | 11/11 (100%) | 8/8 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | th->en | signals | 0.95 | 50/50 (100%) | 11/11 (100%) | 8/8 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.50 | 16/100 (16%) | 8/18 (44%) | 2/12 (17%) | 6/6 (100%) | 12% |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.70 | 100/100 (100%) | 18/18 (100%) | 12/12 (100%) | 6/6 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.80 | 100/100 (100%) | 18/18 (100%) | 12/12 (100%) | 6/6 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.85 | 100/100 (100%) | 18/18 (100%) | 12/12 (100%) | 6/6 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.90 | 100/100 (100%) | 18/18 (100%) | 12/12 (100%) | 6/6 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix] | all | signals | 0.95 | 100/100 (100%) | 18/18 (100%) | 12/12 (100%) | 6/6 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix]@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | en->th | signals | 0.50 | 9/50 (18%) | 5/18 (28%) | 2/15 (13%) | 3/3 (100%) | 32% |
| llm[domain+glossary+register+context+memory+stable_prefix]@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | en->th | signals | 0.70 | 50/50 (100%) | 18/18 (100%) | 15/15 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix]@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | en->th | signals | 0.80 | 50/50 (100%) | 18/18 (100%) | 15/15 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix]@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | en->th | signals | 0.85 | 50/50 (100%) | 18/18 (100%) | 15/15 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix]@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | en->th | signals | 0.90 | 50/50 (100%) | 18/18 (100%) | 15/15 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix]@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | en->th | signals | 0.95 | 50/50 (100%) | 18/18 (100%) | 15/15 (100%) | 3/3 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix]@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | th->en | signals | 0.50 | 11/50 (22%) | 10/29 (34%) | 4/23 (17%) | 8/8 (100%) | 49% |
| llm[domain+glossary+register+context+memory+stable_prefix]@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | th->en | signals | 0.70 | 50/50 (100%) | 29/29 (100%) | 23/23 (100%) | 8/8 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix]@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | th->en | signals | 0.80 | 50/50 (100%) | 29/29 (100%) | 23/23 (100%) | 8/8 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix]@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | th->en | signals | 0.85 | 50/50 (100%) | 29/29 (100%) | 23/23 (100%) | 8/8 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix]@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | th->en | signals | 0.90 | 50/50 (100%) | 29/29 (100%) | 23/23 (100%) | 8/8 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix]@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | th->en | signals | 0.95 | 50/50 (100%) | 29/29 (100%) | 23/23 (100%) | 8/8 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix]@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | all | signals | 0.50 | 20/100 (20%) | 15/47 (32%) | 6/38 (16%) | 11/11 (100%) | 40% |
| llm[domain+glossary+register+context+memory+stable_prefix]@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | all | signals | 0.70 | 100/100 (100%) | 47/47 (100%) | 38/38 (100%) | 11/11 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix]@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | all | signals | 0.80 | 100/100 (100%) | 47/47 (100%) | 38/38 (100%) | 11/11 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix]@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | all | signals | 0.85 | 100/100 (100%) | 47/47 (100%) | 38/38 (100%) | 11/11 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix]@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | all | signals | 0.90 | 100/100 (100%) | 47/47 (100%) | 38/38 (100%) | 11/11 (100%) | – |
| llm[domain+glossary+register+context+memory+stable_prefix]@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M | all | signals | 0.95 | 100/100 (100%) | 47/47 (100%) | 38/38 (100%) | 11/11 (100%) | – |

Unit: eval item (flagged if any of its segments needs review). Bad = sentence chrF below 60 against the reference (chrF-bad) or a labelled expected term missing or replaced by a forbidden variant (term-bad). A missed glossary term always flags, so term-bad recall is high by construction; chrF-bad is the independent test. Bad among unflagged = share of the items a reviewer would skip that are bad.

Translation memory: data/public/v0.3/translation_memory.csv, 118 rows, embedder `hashing-trigram`, limit 3, min score 0.5. Leakage guard: Translation memory entries whose normalized source text occurs in the item's source, or whose normalized target text occurs in the item's reference, are never retrieved.
