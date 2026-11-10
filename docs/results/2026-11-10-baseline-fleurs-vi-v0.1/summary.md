# Parlance eval — 2026-11-10T05:42:37+00:00

- Dataset: `data/public/vi-v0.1/test_set.jsonl` (694 items, origin: public, sha256 `28833eae3acc`, version `fleurs-vi-en@0.1`)
- LLM: `ollama_chat/qwen3:8b` at `http://localhost:11434` (requested temperature 0.0)
- Prompt template: `translate.v1@8efe4b52`
- Concurrency: 1 model calls at a time; 0 rate-limit retries
- Git: `210e6c1-dirty`

> **Review: unreviewed.** Unreviewed: references are FLoRes-101's professional human translations (general-domain Wikinews/Wikivoyage/Wikijunior sentences, English original), not checked by a native speaker or an LLM; expected terms were labelled automatically from a draft glossary (data/public/vi-v0.1/README.md). Treat the numbers as preliminary.

| Pair | Mode | N | chrF | Term acc. | TM hit rate | Forbidden | Errors | Numbering failures | Extra text | Avg latency (ms) | Cached input | Cost (USD) | Cost / 1k items (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| en->vi | full | 347 | 56.3 | 100% | 8% | 0 | 2 | 1 (0%) | 0 (0%) | 1646 | 0% | not priced | not priced |
| en->vi | glossary | 347 | 56.4 | 99% | – | 0 | 1 | 0 (0%) | 0 (0%) | 1690 | 0% | not priced | not priced |
| en->vi | plain | 347 | 56.4 | 91% | – | 0 | 2 | 0 (0%) | 0 (0%) | 1527 | 0% | not priced | not priced |
| vi->en | full | 347 | 60.5 | 97% | 6% | 0 | 0 | 0 (0%) | 0 (0%) | 1116 | 0% | not priced | not priced |
| vi->en | glossary | 347 | 60.9 | 98% | – | 0 | 0 | 0 (0%) | 0 (0%) | 1191 | 0% | not priced | not priced |
| vi->en | plain | 347 | 61.0 | 92% | – | 0 | 0 | 0 (0%) | 0 (0%) | 1126 | 0% | not priced | not priced |

Term acc. = labelled expected terms rendered with the approved translation (micro-average). TM hit rate = items whose prompt had at least one translation memory example. Forbidden = outputs using a banned variant. Numbering failures = LLM outputs that lost the `[n]` segment numbering (the text is kept but not aligned to segments; weak models do this more). Extra text = outputs much longer than the source needs or with markdown the source does not have (often an added explanation, a repeated sentence or invented content; review them). Cached input = share of input tokens read from the provider's prompt cache (billed at about a tenth). Cost / 1k items = mean cost of a successful item x 1,000; "not priced" = LiteLLM has no price for the model (usual for local models; set PARLANCE_LLM_USD_PER_1K_INPUT_TOKENS/_OUTPUT_TOKENS), and "(configured)" marks a cost from those rates. Quality columns exclude errored items.

## Difference vs `glossary`

| Pair | Mode | Δ chrF | Δ Term acc. (pp) | TM hit rate | p chrF | p Term | Paired N |
|---|---|---|---|---|---|---|---|
| en->vi | full | -0.1 [-0.7, +0.4] | +1 [+0, +3] | 8% | 1.000 | 1.000 | 344 |
| en->vi | plain | -0.0 [-0.3, +0.3] | -8 [-13, -3] * | – | 1.000 | 0.022 | 344 |
| vi->en | full | -0.4 [-0.8, +0.1] | -1 [-3, +0] | 6% | 0.228 | 1.000 | 347 |
| vi->en | plain | +0.1 [-0.3, +0.4] | -6 [-11, -2] * | – | 0.685 | 0.034 | 347 |

## Feature contribution (`full` minus `full-minus-<feature>`)

> Add `full-minus-context`, `full-minus-domain`, `full-minus-glossary`, `full-minus-memory`, `full-minus-register` to `--modes` (or run `--ablation`) to measure every feature's contribution.

Δ chrF and Δ Term acc. cells read `difference [95% interval]`, computed on the items both modes translated (Paired N; term accuracy uses only the items with labelled terms). `*` marks a difference with p < 0.05 after Holm correction within each table, language pair and metric. p chrF and p Term are those corrected p-values (paired approximate randomization); raw p-values are in `comparisons.json`.

## Needs-review flagging

| Mode | Pair | Signals used | Threshold | Flagged | Bad caught | chrF-bad caught | Term-bad caught | Bad among unflagged |
|---|---|---|---|---|---|---|---|---|
| plain | en->vi | signals | 0.50 | 17/345 (5%) | 15/229 (7%) | 11/225 (5%) | 10/10 (100%) | 65% |
| plain | en->vi | signals | 0.70 | 345/345 (100%) | 229/229 (100%) | 225/225 (100%) | 10/10 (100%) | – |
| plain | en->vi | signals | 0.80 | 345/345 (100%) | 229/229 (100%) | 225/225 (100%) | 10/10 (100%) | – |
| plain | en->vi | signals | 0.85 | 345/345 (100%) | 229/229 (100%) | 225/225 (100%) | 10/10 (100%) | – |
| plain | en->vi | signals | 0.90 | 345/345 (100%) | 229/229 (100%) | 225/225 (100%) | 10/10 (100%) | – |
| plain | en->vi | signals | 0.95 | 345/345 (100%) | 229/229 (100%) | 225/225 (100%) | 10/10 (100%) | – |
| plain | vi->en | signals | 0.50 | 35/347 (10%) | 22/176 (12%) | 22/176 (12%) | 9/9 (100%) | 49% |
| plain | vi->en | signals | 0.70 | 347/347 (100%) | 176/176 (100%) | 176/176 (100%) | 9/9 (100%) | – |
| plain | vi->en | signals | 0.80 | 347/347 (100%) | 176/176 (100%) | 176/176 (100%) | 9/9 (100%) | – |
| plain | vi->en | signals | 0.85 | 347/347 (100%) | 176/176 (100%) | 176/176 (100%) | 9/9 (100%) | – |
| plain | vi->en | signals | 0.90 | 347/347 (100%) | 176/176 (100%) | 176/176 (100%) | 9/9 (100%) | – |
| plain | vi->en | signals | 0.95 | 347/347 (100%) | 176/176 (100%) | 176/176 (100%) | 9/9 (100%) | – |
| plain | all | signals | 0.50 | 52/692 (8%) | 37/405 (9%) | 33/401 (8%) | 19/19 (100%) | 57% |
| plain | all | signals | 0.70 | 692/692 (100%) | 405/405 (100%) | 401/401 (100%) | 19/19 (100%) | – |
| plain | all | signals | 0.80 | 692/692 (100%) | 405/405 (100%) | 401/401 (100%) | 19/19 (100%) | – |
| plain | all | signals | 0.85 | 692/692 (100%) | 405/405 (100%) | 401/401 (100%) | 19/19 (100%) | – |
| plain | all | signals | 0.90 | 692/692 (100%) | 405/405 (100%) | 401/401 (100%) | 19/19 (100%) | – |
| plain | all | signals | 0.95 | 692/692 (100%) | 405/405 (100%) | 401/401 (100%) | 19/19 (100%) | – |
| glossary | en->vi | signals | 0.50 | 5/346 (1%) | 3/228 (1%) | 3/228 (1%) | 1/1 (100%) | 66% |
| glossary | en->vi | signals | 0.70 | 346/346 (100%) | 228/228 (100%) | 228/228 (100%) | 1/1 (100%) | – |
| glossary | en->vi | signals | 0.80 | 346/346 (100%) | 228/228 (100%) | 228/228 (100%) | 1/1 (100%) | – |
| glossary | en->vi | signals | 0.85 | 346/346 (100%) | 228/228 (100%) | 228/228 (100%) | 1/1 (100%) | – |
| glossary | en->vi | signals | 0.90 | 346/346 (100%) | 228/228 (100%) | 228/228 (100%) | 1/1 (100%) | – |
| glossary | en->vi | signals | 0.95 | 346/346 (100%) | 228/228 (100%) | 228/228 (100%) | 1/1 (100%) | – |
| glossary | vi->en | signals | 0.50 | 20/347 (6%) | 11/176 (6%) | 11/176 (6%) | 2/2 (100%) | 50% |
| glossary | vi->en | signals | 0.70 | 347/347 (100%) | 176/176 (100%) | 176/176 (100%) | 2/2 (100%) | – |
| glossary | vi->en | signals | 0.80 | 347/347 (100%) | 176/176 (100%) | 176/176 (100%) | 2/2 (100%) | – |
| glossary | vi->en | signals | 0.85 | 347/347 (100%) | 176/176 (100%) | 176/176 (100%) | 2/2 (100%) | – |
| glossary | vi->en | signals | 0.90 | 347/347 (100%) | 176/176 (100%) | 176/176 (100%) | 2/2 (100%) | – |
| glossary | vi->en | signals | 0.95 | 347/347 (100%) | 176/176 (100%) | 176/176 (100%) | 2/2 (100%) | – |
| glossary | all | signals | 0.50 | 25/693 (4%) | 14/404 (3%) | 14/404 (3%) | 3/3 (100%) | 58% |
| glossary | all | signals | 0.70 | 693/693 (100%) | 404/404 (100%) | 404/404 (100%) | 3/3 (100%) | – |
| glossary | all | signals | 0.80 | 693/693 (100%) | 404/404 (100%) | 404/404 (100%) | 3/3 (100%) | – |
| glossary | all | signals | 0.85 | 693/693 (100%) | 404/404 (100%) | 404/404 (100%) | 3/3 (100%) | – |
| glossary | all | signals | 0.90 | 693/693 (100%) | 404/404 (100%) | 404/404 (100%) | 3/3 (100%) | – |
| glossary | all | signals | 0.95 | 693/693 (100%) | 404/404 (100%) | 404/404 (100%) | 3/3 (100%) | – |
| full | en->vi | signals | 0.50 | 5/345 (1%) | 2/225 (1%) | 2/225 (1%) | 0/0 (–) | 66% |
| full | en->vi | signals | 0.70 | 345/345 (100%) | 225/225 (100%) | 225/225 (100%) | 0/0 (–) | – |
| full | en->vi | signals | 0.80 | 345/345 (100%) | 225/225 (100%) | 225/225 (100%) | 0/0 (–) | – |
| full | en->vi | signals | 0.85 | 345/345 (100%) | 225/225 (100%) | 225/225 (100%) | 0/0 (–) | – |
| full | en->vi | signals | 0.90 | 345/345 (100%) | 225/225 (100%) | 225/225 (100%) | 0/0 (–) | – |
| full | en->vi | signals | 0.95 | 345/345 (100%) | 225/225 (100%) | 225/225 (100%) | 0/0 (–) | – |
| full | vi->en | signals | 0.50 | 22/347 (6%) | 11/179 (6%) | 11/179 (6%) | 3/3 (100%) | 52% |
| full | vi->en | signals | 0.70 | 347/347 (100%) | 179/179 (100%) | 179/179 (100%) | 3/3 (100%) | – |
| full | vi->en | signals | 0.80 | 347/347 (100%) | 179/179 (100%) | 179/179 (100%) | 3/3 (100%) | – |
| full | vi->en | signals | 0.85 | 347/347 (100%) | 179/179 (100%) | 179/179 (100%) | 3/3 (100%) | – |
| full | vi->en | signals | 0.90 | 347/347 (100%) | 179/179 (100%) | 179/179 (100%) | 3/3 (100%) | – |
| full | vi->en | signals | 0.95 | 347/347 (100%) | 179/179 (100%) | 179/179 (100%) | 3/3 (100%) | – |
| full | all | signals | 0.50 | 27/692 (4%) | 13/404 (3%) | 13/404 (3%) | 3/3 (100%) | 59% |
| full | all | signals | 0.70 | 692/692 (100%) | 404/404 (100%) | 404/404 (100%) | 3/3 (100%) | – |
| full | all | signals | 0.80 | 692/692 (100%) | 404/404 (100%) | 404/404 (100%) | 3/3 (100%) | – |
| full | all | signals | 0.85 | 692/692 (100%) | 404/404 (100%) | 404/404 (100%) | 3/3 (100%) | – |
| full | all | signals | 0.90 | 692/692 (100%) | 404/404 (100%) | 404/404 (100%) | 3/3 (100%) | – |
| full | all | signals | 0.95 | 692/692 (100%) | 404/404 (100%) | 404/404 (100%) | 3/3 (100%) | – |

Unit: eval item (flagged if any of its segments needs review). Bad = sentence chrF below 60 against the reference (chrF-bad) or a labelled expected term missing or replaced by a forbidden variant (term-bad). A missed glossary term always flags, so term-bad recall is high by construction; chrF-bad is the independent test. Bad among unflagged = share of the items a reviewer would skip that are bad.

Translation memory: data/public/vi-v0.1/translation_memory.csv, 298 rows, embedder `hashing-trigram`, limit 3, min score 0.5. Leakage guard: Translation memory entries whose normalized source text occurs in the item's source, or whose normalized target text occurs in the item's reference, are never retrieved.
