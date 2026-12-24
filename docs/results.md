# Results

Every measured result, with its run settings, intervals and how to read it. Each run's
manifest, summary and comparisons are committed under [`results/`](results/). How the
numbers are produced is in [Evaluating translations](evaluation.md).

> **Review status of the test sets.** `oic-insurance-acts` v0.2 was **reviewed by an
> LLM, not a native speaker** (two ChatGPT reviewers, Cohen's κ 0.76; PAR-42). v0.3 has
> the same references, with glossary v2 and expected terms set by rule (PAR-200). v0.1,
> `jlt-insurance-acts` v0.1 (ja), `fleurs-vi-en` v0.1 (vi) and `fleurs-th-en` v0.1
> (th-fleurs) are **unreviewed**. No result here is native-reviewed.

- [Baseline: Sonnet 5.5 on the insurance test set](#baseline-sonnet-55-on-the-insurance-test-set)
- [Japanese and Vietnamese: four more directions](#japanese-and-vietnamese-four-more-directions)
- [General domain vs insurance](#general-domain-vs-insurance)
- [Which context feature helps (ablation)](#which-context-feature-helps-ablation)
- [Local model vs cloud model](#local-model-vs-cloud-model)
- [Cheaper model: Haiku 5.5 vs Sonnet 5.5](#cheaper-model-haiku-55-vs-sonnet-55)
- [Review write-back](#review-write-back)
- [Terminology QA on the human references](#terminology-qa-on-the-human-references)
- [Glossary candidate extraction](#glossary-candidate-extraction)
- [Fact check on the human references](#fact-check-on-the-human-references)
- [Speech: transcription vs translation](#speech-transcription-vs-translation)
- [Needs-review flagging: can a reviewer skip most segments?](#needs-review-flagging-can-a-reviewer-skip-most-segments)
- [Critique and refine: is a second pass worth its cost?](#critique-and-refine-is-a-second-pass-worth-its-cost)
- [Document-level context: summary, defined terms, neighbouring segments](#document-level-context-summary-defined-terms-neighbouring-segments)
- [Tuning baseline: Google, DeepL, plain LLM and Parlance on the tuning set](#tuning-baseline-google-deepl-plain-llm-and-parlance-on-the-tuning-set)
- [Exploratory: Hy-MT2-7B as a local translator on the tuning set](#exploratory-hy-mt2-7b-as-a-local-translator-on-the-tuning-set)
- [Tuning round 1: critical gate failures](#tuning-round-1-critical-gate-failures)
- [Tuning round 2: terminology](#tuning-round-2-terminology)
- [Tuning round 3: MQM major errors, fluency and style](#tuning-round-3-mqm-major-errors-fluency-and-style)
- [Model selection: Sonnet 5.5 vs Hy-MT2-7B on the tuned configuration](#model-selection-sonnet-55-vs-hy-mt2-7b-on-the-tuned-configuration)
- [Held-out validation at the tuning milestones](#held-out-validation-at-the-tuning-milestones)
- [Spot check: critical errors on other domains and languages](#spot-check-critical-errors-on-other-domains-and-languages)
- [Judge calibration: can the L4 judge be trusted?](#judge-calibration-can-the-l4-judge-be-trusted)
- [Composite weights: kept after a review against reviewer ratings](#composite-weights-kept-after-a-review-against-reviewer-ratings)
- [Quality tuning: what it achieved and where it holds](#quality-tuning-what-it-achieved-and-where-it-holds)
- [Naturalness: rewrite pass and Thai pack (ablation)](#naturalness-rewrite-pass-and-thai-pack-ablation)
- [Naturalness on general-domain Thai: the rewrite on en→th](#naturalness-on-general-domain-thai-the-rewrite-on-enth)
- [A source-aware meaning check on naturalize rewrites](#a-source-aware-meaning-check-on-naturalize-rewrites)
- [Naturalness: the gap to native Thai, statute and general text](#naturalness-the-gap-to-native-thai-statute-and-general-text)
- [Naturalness: the judge is not trusted for en→th](#naturalness-the-judge-is-not-trusted-for-enth)
- [The Thai pack: the owner's self-review](#the-thai-pack-the-owners-self-review)
- [Genre conventions: translate prompt or rewrite](#genre-conventions-translate-prompt-or-rewrite)
- [Genre defaults: formatting on, the rewrite opt-in](#genre-defaults-formatting-on-the-rewrite-opt-in)

## Baseline: Sonnet 5.5 on the insurance test set

Baseline on the public test set `oic-insurance-acts@0.2` (622 items, 311 per
direction, all reviewed by an LLM, not a native speaker), run on 2026-11-07. The run's manifest, summary and
comparisons are in [`docs/results/2026-11-07-baseline-oic-v0.2/`](results/2026-11-07-baseline-oic-v0.2/).

| Run setting | Value |
|---|---|
| Dataset | `oic-insurance-acts@0.2`, sha256 `0eb34ffc7264591b0c5379620c888bda0c2edd2f18047819e423511b1bb0b849` |
| Model | `anthropic/claude-sonnet-5-5`, requested temperature 0 |
| Prompt template | `translate.v1@8efe4b52` |
| Code | git `58f8786` |
| Translation memory | `data/public/v0.2/translation_memory.csv` (118 rows), hashing embedder, limit 3, min score 0.5, leakage guard on |
| Significance | paired bootstrap (1,000 resamples) and approximate randomization (10,000 trials), Holm-corrected, seed 20261107 |

> **Reviewed by an LLM, not a native speaker.** References and expected
> terms were checked by two ChatGPT reviewers (Cohen's κ 0.76), not by a
> native insurance translator. Statute text only; see the
> [dataset card](../data/public/v0.2/README.md) for the review and limits.

| Pair | Mode | chrF | Term acc. | Forbidden | Cost / 1k segments (USD) |
|---|---|---|---|---|---|
| en→th | google | 62.7 | 80% | 0 | 6.00 |
| en→th | plain | 74.8 | 92% | 0 | 2.46 |
| en→th | glossary | 73.2 | 100% | 0 | 2.74 |
| en→th | full | **78.4** | 100% | 0 | 4.02 |
| th→en | google | 61.9 | 87% | 0 | 4.54 |
| th→en | plain | 67.2 | 83% | 0 | 1.66 |
| th→en | glossary | 67.8 | 100% | 0 | 1.78 |
| th→en | full | **67.9** | 100% | 0 | 2.51 |

Difference from `glossary`, with 95% intervals (`*` = p < 0.05 after Holm
correction):

| Pair | Mode | Δ chrF | Δ Term acc. (pp) |
|---|---|---|---|
| en→th | full | +5.2 [+4.3, +6.0] * | +0 |
| en→th | plain | +1.5 [+0.7, +2.4] * | −8 [−11, −6] * |
| en→th | google | −10.6 [−11.8, −9.4] * | −20 [−24, −16] * |
| th→en | full | +0.1 [−0.4, +0.7] | −0 [−1, +0] |
| th→en | plain | −0.6 [−1.0, −0.2] * | −17 [−21, −13] * |
| th→en | google | −5.9 [−6.6, −5.1] * | −13 [−16, −10] * |

How to read it:

- **The glossary fixes terminology, not overall chrF.** Without it the model
  uses the approved term 92% (en→th) and 83% (th→en) of the time; with it,
  100%. chrF barely moves, and in en→th it is lower than `plain` (−1.5).
- **`full` gains +5.2 chrF in en→th and nothing measurable in th→en.** That
  matches the translation memory hit rate (59% vs 25% of items). The
  [ablation run](#which-context-feature-helps-ablation) separates the
  features: the en→th gain is translation memory.
- **Term accuracy is partly by construction.** Expected terms are labelled
  only where the reference uses the glossary's target term, so modes that
  are given the glossary are scored against the same glossary.
- **Latency:** about 2.2 s (en→th) and 1.7 s (th→en) per item for the LLM
  modes, 0.18 s for Google.

**Compared with v0.1.** The same settings on the unreviewed v0.1 (640 items;
[`docs/results/2026-11-07-baseline-oic-v0.1/`](results/2026-11-07-baseline-oic-v0.1/))
gave the same picture: `full` vs `glossary` +4.6 [+3.8, +5.5] in en→th and
+0.3 [−0.2, +0.8] in th→en. The review removed 18 items and corrected 29,
and the en→th gain held (+5.2 on v0.2). The two runs score different item
sets, so compare their conclusions, not their decimals.

**Run time and cost.** This run (622 items × 4 modes = 2,488 translations,
one at a time) took **about 64 minutes** from start to finish (manifest
`started_at` 14:00:11 to `finished_at` 15:03:52 UTC). Almost all of it is the
three LLM modes. Cost:

| Part | Calls | Cost (USD) |
|---|---|---|
| LLM, `claude-sonnet-5-5` (plain, glossary, full) | 1,866 | about 4.72 |
| Google Translate v2 | 622 | about 3.28 |
| Total | 2,488 | about 7.99 |

An `--ablation` run adds five `full-minus-*` LLM modes on top (3,110 more
calls); run one at a time, expect roughly another 1.5–2 hours and USD 9–10
at the same rates. The [ablation run](#which-context-feature-helps-ablation)
below, at `--concurrency 8`, took 20 minutes, and its five `full-minus-*`
modes cost USD 9.46.

**Rerun with `--concurrency 8`.** The same run repeated with 8 calls in
flight
([`docs/results/2026-11-08-baseline-concurrent-oic-v0.2/`](results/2026-11-08-baseline-concurrent-oic-v0.2/))
took **7.8 minutes instead of 64** (8.2x faster) for the same cost (about
USD 7.98), with no errors and no rate-limit retries. Every prompt was the
same as in the first run (same input tokens and translation memory matches
on all 2,488 calls) and results are in the same order, but the provider's
answers were not: 449–484 of 622 outputs differ per LLM mode even at
requested temperature 0 (and 24 of 622 Google outputs). Per-mode chrF moved
by at most 0.7 and term accuracy by at most 1 point; the conclusions above
hold, except that two small differences changed significance: `full` vs
`glossary` in th→en is now +0.7 [+0.2, +1.2] * (was +0.1, not significant),
and `plain` vs `glossary` in en→th is +0.7 [−0.0, +1.6] (was +1.5 *).
Differences under about 1 chrF are within what two runs of this model give
on this set; don't read much into them.

## Japanese and Vietnamese: four more directions

Does the pipeline work for languages it was not built around? Japanese and
Vietnamese were added as profiles (ADR 0004) and each test set was run in full in
`plain`, `glossary` and `full` on 2026-11-10 with the local model. Manifests,
summaries and comparisons are in
[`docs/results/2026-11-10-baseline-jlt-ja-v0.1/`](results/2026-11-10-baseline-jlt-ja-v0.1/)
and
[`docs/results/2026-11-10-baseline-fleurs-vi-v0.1/`](results/2026-11-10-baseline-fleurs-vi-v0.1/).

| Run setting | Value |
|---|---|
| Model | `ollama_chat/qwen3:8b` (8.2B, Q4_K_M, digest `500a1f067a9f`), thinking off, requested temperature 0, on the desktop GPU of the [local-model run](#local-model-vs-cloud-model) |
| Datasets | `jlt-insurance-acts@0.1` (sha256 `dff64fcd29a0…`), `fleurs-vi-en@0.1` (sha256 `28833eae3acc…`), each with its own glossary and memory (hashing embedder, limit 3, min score 0.5, leakage guard on) |
| Code | git `e4e03c8` (ja) and `210e6c1` (vi), prompt `translate.v1@8efe4b52` |
| Significance | as in the baseline above (seed 20261107), Holm-corrected |
| Errors | model timeouts after 60 s: 1 of 2,004 calls (ja), 5 of 2,082 (vi, all en→vi; that run shared the GPU with another run, so its latencies are not comparable). Comparisons use the items both modes translated. |

> **Unreviewed, not native-reviewed.** Neither set has been checked by a native
> speaker or an LLM; references are the publishers' translations and expected
> terms come from draft glossaries. Japanese is statute text (the English
> reference is the Ministry of Justice's unofficial translation); Vietnamese is
> general-domain FLoRes text, which models may have seen in training. One local
> model; the numbers are not comparable with the Claude results above.

| Pair | Mode | chrF | Term acc. | TM hit rate | Forbidden |
|---|---|---|---|---|---|
| en→ja | plain | 26.6 | 45% | – | 111 |
| en→ja | glossary | 32.8 | 90% | – | 0 |
| en→ja | full | **39.5** | 89% | 71% | 1 |
| ja→en | plain | 50.9 | 58% | – | 0 |
| ja→en | glossary | 58.8 | 98% | – | 0 |
| ja→en | full | **59.2** | 96% | 5% | 0 |
| en→vi | plain | 56.4 | 91% | – | 0 |
| en→vi | glossary | 56.4 | 99% | – | 0 |
| en→vi | full | 56.3 | 100% | 8% | 0 |
| vi→en | plain | **61.0** | 92% | – | 0 |
| vi→en | glossary | 60.9 | 98% | – | 0 |
| vi→en | full | 60.5 | 97% | 6% | 0 |

Difference from `glossary`, with 95% intervals (`*` = p < 0.05 after Holm
correction):

| Pair | Mode | Δ chrF | Δ Term acc. (pp) |
|---|---|---|---|
| en→ja | full | +6.6 [+5.4, +7.9] * | −1 [−3, +2] |
| en→ja | plain | −6.2 [−8.7, −4.4] * | −45 [−49, −42] * |
| ja→en | full | +0.4 [−0.3, +1.1] | −2 [−4, −1] * |
| ja→en | plain | −8.0 [−9.1, −7.0] * | −40 [−43, −37] * |
| en→vi | full | −0.1 [−0.7, +0.4] | +1 [+0, +3] |
| en→vi | plain | −0.0 [−0.3, +0.3] | −8 [−13, −3] * |
| vi→en | full | −0.4 [−0.8, +0.1] | −1 [−3, +0] |
| vi→en | plain | +0.1 [−0.3, +0.4] | −6 [−11, −2] * |

How to read it:

- **The pipeline ran in all four directions without changing the profile
  protocol.** Each language is one profile module; the other changes it needed
  are listed in [ADR 0004](adr/0004-language-profiles.md#validation-japanese-and-vietnamese-par-47-2026-11-10).
  No Japanese output lost its `[n]` numbering; one en→vi output did.
- **On Japanese law the glossary matters a lot.** Without it the model uses the
  Ministry's term about half the time (45% en→ja, 58% ja→en), and 111 en→ja
  outputs use a banned variant (e.g. 保険会社 "insurance company" for the legal
  party 保険者). With it, chrF rises by 6 to 8 points in both directions.
- **Translation memory helps where it matches.** `full` adds +6.6 chrF in en→ja
  (71% of items get a memory example) and nothing measurable in ja→en (5%), the
  same pattern as en→th and th→en.
- **On general-domain Vietnamese the context changes little.** chrF is flat
  across modes. The glossary lifts term accuracy by 6 to 8 points, from a high
  start (91–92%) because the model already knows common words such as Hoa Kỳ or
  Trái Đất, and memory rarely matches (6–8%). The set shows that en↔vi works end
  to end; it says little about what context is worth for Vietnamese insurance text.

## General domain vs insurance

Parlance translates text from any domain, but insurance is the only domain with
a glossary, translation memory and an LLM-reviewed test set (ADR 0010). How much does
that cost a user who translates something else, and what is the insurance
context worth? Two runs on 2026-11-10, with the same model and settings as the
baseline, answer this (PAR-109). Manifests, summaries and comparisons are in
[`docs/results/2026-11-10-general-fleurs-th-v0.1/`](results/2026-11-10-general-fleurs-th-v0.1/)
and [`docs/results/2026-11-10-domain-oic-v0.2/`](results/2026-11-10-domain-oic-v0.2/).

| Run setting | Value |
|---|---|
| Datasets | General: `fleurs-th-en@0.1`, M subset (150 items, 75 per direction; sha256 `9f37eb5476e3…`). Insurance: `oic-insurance-acts@0.2`, all 622 items (sha256 `0eb34ffc7264…`) |
| Model | `anthropic/claude-sonnet-5-5`, requested temperature 0, `--concurrency 8`; 0 errors, 0 rate-limit retries |
| Prompt template | `translate.v1@8efe4b52`, as in the baseline |
| Code | git `98703ba`. The `-dirty` flag in the manifests comes from uncommitted documentation only (PAR-110) |
| No domain | `--no-domain` variants (PAR-107) send each request with no domain: no glossary, no memory, neutral register wording. Term accuracy is still scored against the item's own glossary |
| Translation memory | Each set's own file, hashing embedder, limit 3, min score 0.5, leakage guard on |
| Run time and cost | 2 and 7.5 minutes; USD 0.80 (600 calls) and USD 4.82 (1,866 calls) |

> **Not native-reviewed.** The general set is **unreviewed**: its references
> are FLoRes-101's professional translations, which we have not checked, and its
> glossary is a draft. The insurance set was **reviewed by an LLM, not a native
> speaker** (see the baseline above). FLoRes sentences are public and may have
> been seen in training. The two sets are different texts, so compare each
> set's rows with each other, not one set's absolute chrF with the other's.

Each mode's score, with a 95% bootstrap interval over that mode's items:

| Set | Pair | Mode | chrF | Term acc. |
|---|---|---|---|---|
| general (no domain) | en→th | plain-no-domain | 57.7 [55.1, 60.1] | 84% [68%, 100%] |
| general (no domain) | en→th | full-no-domain | 57.1 [54.6, 59.3] | 84% [67%, 100%] |
| general (no domain) | th→en | plain-no-domain | 66.2 [63.5, 69.0] | 95% [83%, 100%] |
| general (no domain) | th→en | full-no-domain | 64.5 [61.7, 67.5] | 100% [100%, 100%] |
| insurance | en→th | plain | 74.6 [73.5, 75.7] | 92% [89%, 94%] |
| insurance | en→th | full-no-domain | 75.3 [74.2, 76.5] | 93% [90%, 95%] |
| insurance | en→th | full (domain `insurance`) | **78.6** [77.5, 79.6] | 100% [100%, 100%] |
| insurance | th→en | plain | 67.2 [66.3, 68.1] | 83% [79%, 87%] |
| insurance | th→en | full-no-domain | 67.1 [66.2, 68.0] | 84% [80%, 87%] |
| insurance | th→en | full (domain `insurance`) | **68.1** [67.1, 69.0] | 100% [99%, 100%] |

General-set term accuracy rests on only 17 (en→th) and 18 (th→en) items with a
labelled term, so its intervals are wide.

What the insurance domain adds on insurance text: `full` minus `full-no-domain`,
paired over 311 items per direction (`*` = p < 0.05 after Holm correction):

| Pair | Δ chrF | Δ Term acc. (pp) |
|---|---|---|
| en→th | **+3.3 [+2.6, +4.0]** * | **+7 [+5, +10]** * |
| th→en | **+1.0 [+0.4, +1.5]** * | **+16 [+13, +19]** * |

How to read it:

- **Translating insurance text with no domain loses the context's whole gain.**
  `full-no-domain` scores like `plain`: within 0.7 chrF and 1 point of term
  accuracy in both directions. That is expected, because with no domain all that
  is left to add is neutral register wording and document context, and the
  ablation found neither has a measurable effect. The domain's
  glossary, memory and wording are worth +3.3 chrF and +7 pp of terminology in
  en→th, and +1.0 chrF and +16 pp in th→en. This matches the
  [ablation](#which-context-feature-helps-ablation): memory brings the en→th
  chrF, the glossary brings the terminology.
- **Outside insurance, Parlance works as a plain translator.** On general Thai
  text, no-domain translation scores 57.7 chrF in en→th and 66.2 in th→en, with
  no errors and no broken numbering. That is lower than on insurance statutes
  (74.6 and 67.2 for `plain`), but the texts differ: short news and travel
  sentences against long, formulaic legal text. So this is not a measure of a
  domain penalty. It is the level a user can expect today when no domain data
  exists.
- **The model is not fully deterministic.** `plain` and `plain-no-domain` send
  identical prompts, because `plain` uses no domain, glossary or register. Yet
  on the general set they differ by +1.1 and +0.4 chrF (paired, neither
  significant), and by 11 points of term accuracy on 17 en→th items.
  Treat general-set differences under about 1 chrF as noise.
- **What would close the gap** is the same as for insurance: a glossary and
  approved translations for the new domain (see "Adding a domain" in
  [`agent/docs/architecture.md`](../agent/docs/architecture.md#domains)). The
  general set's draft glossary and memory are too small to show it: run with
  its `general` domain, `full` adds 1.0 chrF or less (p > 0.27).

## Which context feature helps (ablation)

`full` turns on five features at once: domain, glossary, register, document
context and translation memory. To find which of them make the difference, one
run on the same v0.2 set (622 items) translated every item with `glossary`,
`full`, and `full` with each feature removed in turn (`--ablation`, 7 modes,
4,354 translations), on 2026-11-08. Manifest, summary and comparisons are in
[`docs/results/2026-11-08-ablation-oic-v0.2/`](results/2026-11-08-ablation-oic-v0.2/).

| Run setting | Value |
|---|---|
| Dataset and memory | as in the baseline above (`oic-insurance-acts@0.2`, 118 memory rows, hashing embedder, limit 3, min score 0.5, leakage guard on) |
| Model | `anthropic/claude-sonnet-5-5`, requested temperature 0 |
| Code | git `f7a1315`, prompt `translate.v1@8efe4b52` |
| Concurrency | 8; 0 errors, 0 rate-limit retries |
| Significance | as in the baseline above (seed 20261107), Holm-corrected over the five features per pair and metric |

> **Reviewed by an LLM, not a native speaker**, like the baseline above.
> One model, statute text only.

What each feature adds: `full` minus `full` without that feature, with 95%
intervals (`*` = p < 0.05 after Holm correction). p chrF and p Term are the
Holm-corrected p-values (paired approximate randomization). Paired N is 311
items per pair for chrF and 187 items with labelled terms for term accuracy.
Δ Cost is per 1,000 segments; `full` itself costs USD 4.03 (en→th) and 2.52
(th→en).

| Pair | Feature | Δ chrF | Δ Term acc. (pp) | p chrF | p Term | Δ Cost / 1k segments (USD) |
|---|---|---|---|---|---|---|
| en→th | memory | **+3.6 [+3.0, +4.4]** * | +0 [+0, +0] | <0.001 | 1.000 | +1.05 |
| en→th | glossary | +0.4 [−0.2, +0.9] | **+7 [+5, +10]** * | 0.838 | <0.001 | +0.07 |
| en→th | register | +0.2 [−0.2, +0.6] | +0 [+0, +0] | 1.000 | 1.000 | +0.15 |
| en→th | context | +0.0 [−0.4, +0.4] | +0 [+0, +0] | 1.000 | 1.000 | +0.20 |
| en→th | domain | −0.0 [−0.4, +0.4] | +0 [+0, +0] | 1.000 | 1.000 | +0.01 |
| th→en | memory | +0.2 [−0.2, +0.7] | −0 [−1, +0] | 0.803 | 1.000 | +0.26 |
| th→en | glossary | +0.5 [+0.1, +1.0] | **+13 [+10, +17]** * | 0.129 | <0.001 | +0.10 |
| th→en | register | +0.3 [−0.0, +0.7] | +0 [+0, +0] | 0.386 | 1.000 | +0.07 |
| th→en | context | +0.1 [−0.3, +0.4] | +0 [+0, +0] | 0.803 | 1.000 | +0.35 |
| th→en | domain | +0.2 [−0.1, +0.7] | −0 [−1, +0] | 0.803 | 1.000 | +0.07 |

How to read it:

- **Translation memory is the en→th gain.** `full` beats `glossary` by
  +4.5 chrF in this run; removing memory alone takes away +3.6 of it, and
  `full` without memory is only +0.8 [+0.2, +1.7] * above `glossary`.
  Removing any other single feature keeps en→th within 0.4 chrF of `full`.
- **The glossary is the terminology gain, in both directions.** It is the
  only feature that changes term accuracy: +7 pp in en→th and +13 pp in
  th→en, even with translation memory on. Its chrF effect is small and not
  significant.
- **In th→en no feature changes chrF significantly.** `full` vs `glossary`
  is +0.5 [+0.0, +1.0], not significant here (+0.1 in the first baseline,
  +0.7 * in the concurrent rerun): under 1 chrF, which is run-to-run noise
  on this set. Memory finds a match for only 25% of th→en items (59% in
  en→th).
- **Domain, register and document context show no measurable effect** in
  either direction, while context is the most expensive of them (+0.20 and
  +0.35 per 1k segments, 5–14% of `full`'s cost). This set is a weak test of
  them, though: every item has the same domain (`insurance`) and one register
  per direction, so these features add little the model can't infer from the
  text. A set with mixed document types could show more.
- **Leave-one-out deltas don't add up.** Each row is the feature's
  contribution *given all the others*; features overlap (memory examples
  already use the approved terms), so a feature can look unneeded only
  because another covers for it.
- **Ignore the en→th latency deltas in `summary.md`.** en→th `full` took
  5.3 s per item on average in this run, against 2.2 s for every other en→th
  mode and for `full` in the baseline runs. The median moved too (5.3 s
  against 1.8–1.9 s), so the whole mode was slow, not a few calls. Its
  prompts and answers were the same size as in the baseline (941 input and
  214 output tokens per item on average, against 941 and 213–216), so the
  provider was slower while that mode ran. The +3.1 s it adds to every en→th
  row is not a cost of the features.

**Run time and cost.** 20 minutes (manifest `started_at` 12:57:36 to
`finished_at` 13:17:34 UTC) and **about USD 12.88**: USD 9.46 for the five
`full-minus-*` modes (the estimate above was USD 9–10) and USD 3.42 for
`glossary` and `full`.

## Local model vs cloud model

How close is a model on your own machine to the cloud model, and do the
glossary and translation memory narrow the gap? One run on the same v0.2 set
(622 items) compared `claude-sonnet-5-5` with `qwen3:8b` on a single desktop
GPU, each in `plain`, `glossary` and `full`, paired by item. Manifest, summary
and comparisons are in
[`docs/results/2026-11-08-local-vs-cloud-oic-v0.2/`](results/2026-11-08-local-vs-cloud-oic-v0.2/).

| Run setting | Value |
|---|---|
| Cloud model | `anthropic/claude-sonnet-5-5`, requested temperature 0 |
| Local model | `ollama_chat/qwen3:8b` (8.2B, Q4_K_M, digest `500a1f067a9f`), thinking off (`PARLANCE_LLM_COMPLETION_PARAMS={"ollama_chat/qwen3:8b": {"think": false}}`), requested temperature 0 |
| Hardware | Intel Core i5-14500, 32 GB RAM, NVIDIA RTX 3070 8 GB (driver 621.01), Windows 11 |
| Runtime | Ollama 0.40.15, LiteLLM 1.108.1 |
| Code | git `09ec276`, prompt `translate.v1@8efe4b52` |
| Dataset and memory | as in the baseline above |

> **Reviewed by an LLM, not a native speaker**, like the baseline above.
> One local model, one machine, statute text only.

| Pair | Mode | chrF cloud | chrF local | Term acc. cloud | Term acc. local | Numbering failures (local) | Avg latency cloud / local (s) | Cost / 1k segments (USD) cloud / local |
|---|---|---|---|---|---|---|---|---|
| en→th | plain | 74.4 | 52.0 | 92% | 47% | 2 (1%) | 2.1 / 2.2 | 2.47 / not priced |
| en→th | glossary | 73.5 | 54.7 | 100% | 97% | 2 (1%) | 2.2 / 2.2 | 2.67 / not priced |
| en→th | full | 78.4 | 61.4 | 100% | 98% | 2 (1%) | 2.2 / 2.5 | 4.04 / not priced |
| th→en | plain | 67.1 | 58.9 | 83% | 77% | 0 | 1.7 / 1.2 | 1.65 / not priced |
| th→en | glossary | 67.7 | 60.4 | 100% | 99% | 0 | 1.7 / 1.2 | 1.77 / not priced |
| th→en | full | 68.0 | 61.5 | 100% | 99% | 0 | 1.7 / 1.3 | 2.53 / not priced |

The gap: local minus cloud in the same mode, with 95% intervals (`*` = p < 0.05
after Holm correction):

| Pair | Mode | Δ chrF | Δ Term acc. (pp) |
|---|---|---|---|
| en→th | plain | −22.5 [−23.8, −21.2] * | −45 [−50, −40] * |
| en→th | glossary | −18.9 [−20.1, −17.6] * | −3 [−5, −1] * |
| en→th | full | −17.0 [−18.3, −15.8] * | −2 [−3, −1] * |
| th→en | plain | −8.2 [−9.0, −7.4] * | −6 [−10, −2] * |
| th→en | glossary | −7.2 [−8.0, −6.4] * | −1 [−3, −0] |
| th→en | full | −6.5 [−7.4, −5.7] * | −1 [−3, −0] |

How to read it:

- **The local model is clearly worse, most of all into Thai.** In en→th it
  loses 17–23 chrF; in th→en, 6.5–8. Even `full` on the local model (61.4)
  stays well below `plain` on the cloud model (74.4) in en→th.
- **Context narrows the gap, mostly in terminology.** Without the glossary,
  qwen3:8b uses the approved Thai term only 47% of the time (cloud: 92%). With
  it, 97–98%, so the term-accuracy gap shrinks from −45 to −2 points. The
  chrF gap shrinks less: from −22.5 to −17.0 in en→th, −8.2 to −6.5 in th→en.
- **Translation memory helps the local model more than the cloud model.**
  `full` vs `glossary` gains +6.7 chrF [+5.7, +7.8] locally against +4.9 in
  the cloud (en→th), and +1.0 vs +0.3 in th→en.
- **Latency is not the problem once thinking is off.** One request at a time,
  qwen3:8b on an RTX 3070 is about as fast as the cloud API (1.2–2.5 s per
  item). With thinking on, it took 15–27 s per item (PAR-32 smoke test).
- **Few format failures.** 6 of 1,866 local outputs lost the `[n]`
  numbering (all en→th); the cloud model lost none. One local `plain` output
  used a forbidden term variant.
- **Cost.** The cloud half cost about USD 4.71. The local half has no API
  fee; it is labelled "not priced" because the GPU's cost was not configured
  (see [Cost](local-llm.md#cost)).

So for this data a local 8B model with glossary and memory gets terminology
almost right but not the rest of the translation. Treat its output as a draft
for a human translator, not a replacement for the cloud model. Larger or
Thai-tuned local models are untested.

**Run time.** About 1 hour 55 minutes (`started_at` 02:50:44 to
`finished_at` 04:45:35 UTC): about an hour for the cloud variants, then
about 55 minutes for the local ones.

## Cheaper model: Haiku 5.5 vs Sonnet 5.5

Does a cheaper model hold up once it is given context? One run on the full
v0.2 set (622 items) compared `claude-sonnet-5-5` with `claude-haiku-5-5`
in `glossary` and `full`, paired by item. Manifest, summary and comparisons
are in
[`docs/results/2026-11-08-haiku-vs-sonnet-oic-v0.2/`](results/2026-11-08-haiku-vs-sonnet-oic-v0.2/).
Same dataset, memory and prompt template (`translate.v1@8efe4b52`) as the
baseline; both models at their default thinking and effort settings.

> **Reviewed by an LLM, not a native speaker**, like the baseline above.

| Pair | Mode | chrF Sonnet / Haiku | Term acc. Sonnet / Haiku | Cost / 1k segments (USD) Sonnet / Haiku | Cached input |
|---|---|---|---|---|---|
| en→th | glossary | 74.1 / 69.8 | 100% / 100% | 2.68 / 0.17 | 0% |
| en→th | full | 78.5 / 75.2 | 100% / 100% | 4.03 / 0.26 | 0% |
| th→en | glossary | 67.4 / 66.4 | 100% / 95% | 1.77 / 0.09 | 0% |
| th→en | full | 68.0 / 67.1 | 100% / 98% | 2.51 / 0.13 | 0% |

Haiku minus Sonnet in the same mode, with 95% intervals (`*` = p < 0.05
after Holm correction):

| Pair | Mode | Δ chrF | Δ Term acc. (pp) |
|---|---|---|---|
| en→th | glossary | −4.3 [−5.1, −3.5] * | +0 |
| en→th | full | −3.3 [−4.0, −2.6] * | +0 |
| th→en | glossary | −1.1 [−1.7, −0.5] * | −4 [−7, −3] * |
| th→en | full | −0.8 [−1.5, −0.1] * | −2 [−4, −1] * |

How to read it:

- **Haiku is significantly worse, but not by much, and context narrows the
  gap.** Into Thai it loses 4.3 chrF with the glossary and 3.3 with full
  context; into English, about 1. Translation memory helps Haiku more than
  Sonnet (+5.4 vs +4.4 chrF into Thai).
- **It costs 15–20× less** per segment (USD 0.26 vs 4.03 per 1,000 in
  en→th `full`; 0.13 vs 2.51 in th→en). Haiku with full context (75.2) scores above Sonnet with only
  the glossary (74.1) into Thai, at a tenth of the cost; that comparison
  crosses modes and models, so it has no interval in this run.
- **Terminology:** into Thai Haiku uses every approved term; into English it
  misses a few (95–98%), which the glossary check in the summary flags.
- **Prompt caching saves nothing here** (Cached input 0%): the stable part
  of the prompt is about 110 tokens, under the 512-token minimum, and making
  it longer costs more than it saves. See
  [ADR 0008](adr/0008-no-prompt-caching-for-per-segment-prompts.md).
- **Run:** about 71 minutes and USD 3.62 (Sonnet 3.42, Haiku 0.20). The
  manifest says git `f87a1d1-dirty`: the uncommitted change was PAR-50's
  cached-token recording, which adds usage fields and does not change
  translations.

So where cost matters, Haiku with glossary and memory is a reasonable
default, especially into English. Where the last few chrF points matter
(Thai output for customers), Sonnet `full` is still best.

## Review write-back

Does memory get better as reviewers use it? `parlance eval-write-back`
simulates reviewers working through a document from the start:

- **Split:** the v0.2 test set is split by unit (both directions of a clause
  stay together). The first half of each document's units is the
  "reviewed" part.
- **Write-back:** the reviewed part's references are written back as
  reviewed translations through the same path as `parlance review`.
- **Comparison:** the second half is translated in `full` mode against the
  v0.2 memory, with and without those entries, and compared item by item.

v0.2 has a single document (the Life Insurance Act), so the split is by
section within it, not by document. Results are in
[`docs/results/2026-11-08-write-back-oic-v0.2/`](results/2026-11-08-write-back-oic-v0.2/).

| Run setting | Value |
|---|---|
| Dataset and memory | `oic-insurance-acts@0.2`; 312 items written back, 310 evaluated (155 per pair); v0.2 memory (118 rows), hashing embedder, limit 3, min score 0.5, leakage guard on |
| Model | `anthropic/claude-sonnet-5-5`, requested temperature 0, mode `full` |
| Code | git `bffc563` (the manifest says `-dirty`: only this README was being edited during the run), prompt `translate.v1@8efe4b52` |
| Run | 620 translations, 8 at a time, 0 errors, USD 2.00 |

| Pair | chrF without | chrF with write-back | Δ chrF [95% CI] | p (Holm) | TM hit rate without → with |
|---|---|---|---|---|---|
| en→th | 79.6 | 81.2 | **+1.6 [+0.8, +2.4]** * | <0.001 | 55% → 73% |
| th→en | 67.4 | 68.8 | **+1.4 [+0.7, +2.2]** * | <0.001 | 27% → 45% |

> **Reviewed by an LLM, not a native speaker.** The written-back "reviews"
> are the v0.2 references, which were checked by an LLM, not by a native
> speaker. A real reviewer's corrections may help more or less.

- **Write-back helps both directions.** 18 percentage points more items find a memory
  example, and chrF rises by 1.4–1.6 points. Both gains are significant.
- **Terminology was already at the ceiling.** Term accuracy does not change
  (en→th 100% in both conditions; th→en +1 pp, not significant).
- **The leakage guard still applies.** An evaluated item can never retrieve
  its own source or reference, whatever the entry's origin. The gain comes
  from other, earlier sections that resemble it, not from the answer itself.
- **This is one document of similar statute text.** Neighbouring sections
  share wording, which is the best case for memory; the gain on mixed
  documents is likely smaller.

## Terminology QA on the human references

`parlance qa` run on the public test set's own human translations: each item's
source against its reference, with the public glossary. No model is called.
Run on 2026-11-09. The report is in
[`docs/results/2026-11-09-terminology-qa-v0.2-references/`](results/2026-11-09-terminology-qa-v0.2-references/)
(`summary.md`, `summary.json`, and `results.jsonl` with one report per pair).

```bash
uv run parlance qa --file data/public/v0.2/test_set.jsonl   --glossary-csv data/public/v0.2/glossary.csv   --out docs/results/2026-11-09-terminology-qa-v0.2-references
```

| Direction | Pairs | Terms found | Term accuracy | Forbidden |
| --- | ---: | ---: | ---: | ---: |
| en→th | 311 | 418 | 97.1% | 0 |
| th→en | 311 | 438 | 93.4% | 0 |
| **All** | 622 | 856 | **95.2%** (815 hit, 41 missed) | 0 |

> **Reviewed by an LLM, not a native speaker.** The references are those of
> `oic-insurance-acts@0.2`, checked by two ChatGPT reviewers, not by a native
> insurance translator.

What the 41 misses are:

- **19 are false matches in the source, not translation errors.** Every
  fuzzy match in the run was wrong: each matched part of a different word or
  phrase. รับอนุญาต ("receive permission") was taken for ใบอนุญาต ("licence")
  9 times, and ทางการเงิน or แสดงการเงิน ("financial") for งบการเงิน
  ("financial statement") 4 times. In English, "insure(r)" was taken for
  "insured", "actuar(ial)" for "actuary", "registra(tion)" for "Registrar",
  "capital und(er)" for "capital fund" and "(th)e insurance contract" for
  "life insurance contract". Two exact matches went wrong the same way: "life
  insurance business" inside "non-life insurance business". The pipeline
  uses this matcher too, so these terms also reach its prompts. That is a
  matcher problem to fix separately; QA reports it faithfully.
- **Some are legitimate wording the glossary does not cover.** These
  include a shared head noun ("agents or brokers" for
  ตัวแทนประกันชีวิตหรือนายหน้าประกันชีวิต, 4), an inflection ("licensed" for
  ใบอนุญาต, 2), and a reference that rephrases or drops the term.
- **No forbidden variant appears** in any reference.

**Limitation:** a term counts as missed only against the approved glossary.
A legitimate synonym or inflection in the target shows up as a miss, so read
a miss as "check this pair", not as an error. `summary.md` lists the terms
missed most often, so a reviewer can start with those.

## Glossary candidate extraction

How much of a known glossary `parlance glossary extract` (PAR-46) recovers from a
dataset's own aligned pairs, and how much of its output is usable. Statistical
extractor, default options, no model call. Run on 2026-11-25. The report is in
[`docs/results/2026-11-25-glossary-extraction-public/`](results/2026-11-25-glossary-extraction-public/)
(`summary.md`, `results.json` with every term's rank, and `labels.csv`). The target was
committed before the run: **at least 70% of the v0.2 glossary terms in the top 100, in
both directions. It was not reached.**

```bash
uv run parlance glossary measure-extraction --out docs/results/2026-11-25-glossary-extraction-public --labels docs/results/2026-11-25-glossary-extraction-public/labels.csv
```

| Dataset | Direction | Pairs | Terms | Recall@25 | Recall@50 | Recall@100 | Recall@200 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| v0.2 | en→th | 369 | 28 | 29% | 43% | **64%** | 71% |
| v0.2 | th→en | 369 | 28 | 29% | 43% | **64%** | 71% |
| ja-v0.1 | en→ja | 694 | 23 | 17% | 26% | 35% | 39% |
| vi-v0.1 | en→vi | 496 | 26 | 27% | 38% | 54% | 85% |
| th-fleurs-v0.1 | en→th | 497 | 22 | 36% | 59% | 77% | 91% |

Precision on the top v0.2 en→th candidates: **90% at 10, 68% at 25, 54% at 50**.

> **Labelled by an LLM, not a native speaker.** The top 50 candidates were labelled
> term / not a term / wrong pairing by Claude Opus 5.5. The glossaries are drafts written
> from these same documents and **none is native-reviewed** (v0.2's test set is
> LLM-reviewed; ja, vi and th-fleurs are unreviewed), so recall here is the favourable
> case. With 22 to 28 terms, one term moves recall by about 4 points. v0.2 was the
> development set for the extractor, so it is not held out.

- **Why the target is missed:** rare terms (3 to 9 pairs) rank below frequent general
  words, and some Thai targets come back one word too long (imprisonment →
  ระวางโทษจำคุก, "liable to imprisonment"). A reviewer fixes the second kind in the file.
  Recall does not count them.
- **Japanese** (35% at k = 100) uses script-run tokens (PAR-71 chose no word tokenizer),
  so a term inside a longer kanji compound cannot be a candidate. It is reported as
  measured, not tuned.
- Every candidate needs a person's decision before import (`decision` column); see
  [Propose glossary terms](usage.md#propose-glossary-terms-from-existing-translations).

## Fact check on the human references

How often the fact check (PAR-156: numbers, amounts, percentages, IDs and dates
compared between a source and its translation, no model call) flags a correct human
translation, and how many seeded errors it catches. This decides whether a fact mismatch
may become a needs-review rule (PAR-160).

**Target (set before the measured run):**

- **False positives:** at most **2%** of the items of each public test set and
  direction are flagged and labelled a false positive. Above that, a needs-review rule
  would send more than 1 correct segment in 50 to a person for no reason.
- **Seeded errors:** at least **95%** caught of each kind (a wrong digit, a Buddhist Era
  year left unconverted, a dropped amount), over the items where the kind can be seeded.

Stated up front: a probe run before this target was written showed how many references
are flagged (none on v0.1 and v0.2, 2 on ja-v0.1, 2 on vi-v0.1, 6 on th-fleurs-v0.1,
both directions counted), so the false-positive target is not blind. The seeded errors
had not been run. The checker (PAR-158) was built with these test sets in the
repository, and v0.2 item 1 is one of its acceptance criteria, so none of the sets is
held out.

Run on 2026-11-25. The report is in
[`docs/results/2026-11-25-fact-check-public/`](results/2026-11-25-fact-check-public/)
(`summary.md`, `results.json` with every flag and every missed seeded error, and
`labels.csv`). **Both targets are met.**

```bash
uv run parlance eval-facts --out docs/results/2026-11-25-fact-check-public --labels docs/results/2026-11-25-fact-check-public/labels.csv
```

| Dataset | Items (per direction) | Flagged en→X | Flagged X→en | Reference errors |
| --- | ---: | ---: | ---: | ---: |
| v0.1 | 320 | 0 | 0 | 0 |
| v0.2 | 311 | 0 | 0 | 0 |
| ja-v0.1 | 334 | 1 (0.3%) | 1 (0.3%) | 0 |
| vi-v0.1 | 347 | 1 (0.3%) | 1 (0.3%) | 0 |
| th-fleurs-v0.1 | 349 | **5 (1.4%)** | 1 (0.3%) | 0 |

| Seeded error (all but v0.1) | Caught |
| --- | ---: |
| Wrong digit | 983/992 (99.1%) |
| Buddhist Era year left unconverted | 12/12 (100%) |
| Dropped amount | 58/60 (96.7%) |

> **No reference is native-reviewed.** The v0.2 references are LLM-reviewed, not native;
> the other sets are unreviewed. Every flag was labelled by an LLM (Claude Opus 5.5), not
> a native speaker. v0.1 is left out of the pooled catch rate because v0.2 is the same
> pairs after review; with it, every kind still meets the target.

- **All 10 flags are false positives; no reference error was found.**
- **The Buddhist Era rule fires on correct general-domain Thai:** 4 of the 5 th-fleurs
  en→th flags are news sentences that keep Common Era years, normal outside legal and
  official text. A needs-review rule (PAR-160) should take that into account.
- **Every missed seeded error is a value still on both sides** (a section cited twice, an
  amount stated twice): the check compares distinct values, not counts.

## Speech: transcription vs translation

When a subtitle is wrong, did speech-to-text mishear it, or did the
translation go wrong? `parlance speech-eval` separates the two. For each
recording it scores the model transcript against the human transcript
(CER/WER). It then translates **both** transcripts the same way and scores
each translation against the human reference with chrF. chrF from the human
transcript is translation quality on its own. The drop to chrF from the model
transcript is what transcription errors cost the translation.

Run on 2026-11-10 on 80 read-speech recordings from Google FLEURS (40 per
direction). Files are in
[`docs/results/2026-11-10-speech-fleurs-v0.1/`](results/2026-11-10-speech-fleurs-v0.1/)
(`summary.md`, `run.json`, and `results.jsonl` with both transcripts and both
translations per item).

```bash
uv run parlance speech-eval prepare          # downloads the 80 recordings, checks sha256
uv run --extra audio parlance speech-eval run   # here with PARLANCE_LLM_MODEL=ollama_chat/qwen3:8b
```

| Run setting | Value |
|---|---|
| Sample | [`speech-v0.1`](../data/public/speech-v0.1/README.md): 80 FLEURS test-split recordings, 40 th→en and 40 en→th, sha256 `f0dc11a1…3eee2a` |
| Speech-to-text | faster-whisper 1.2.1 (CTranslate2 4.8.5), device `auto`. Thai: `Vinxscribe/biodatlab-whisper-th-medium-faster`; English: `large-v3-turbo` |
| Translation | `plain` mode, `ollama_chat/qwen3:8b` (Q4_K_M), thinking off, Ollama 0.40.15, LiteLLM 1.108.1 |
| Hardware | NVIDIA RTX 3070 8 GB, Windows 11; 25 minutes for the run |
| Code | git `0bec43a` |

> **Not reviewed by us.** The transcripts and reference translations are
> published human data (FLEURS/FLoRes-200), used as published. Nobody on this
> project listened to the audio or checked the texts. **Small sample:** 40
> recordings per direction of read, general-domain sentences.

| Direction | Items | CER | WER | chrF (human transcript) | chrF (model transcript) | Lost to transcription [95% CI] |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| th→en (Thai speech) | 40 | 9.7% | 21.0% | 54.0 | 49.0 | **5.1** [2.3, 7.6] |
| en→th (English speech) | 40 | 2.3% | 5.1% | 50.4 | 49.8 | 0.5 [−0.9, 2.1] |

CER/WER are micro-averaged after removing punctuation; CER ignores spaces,
and WER uses each language's tokenizer. The interval is a paired bootstrap
over items (1,000 resamples, seed 92), computed from `results.jsonl` after
the run; the tool does not report it yet. No translation call failed, and
the run cost nothing because the model is local.

What it shows:

- **English speech is nearly solved here.** 20 of 40 English transcripts
  match the human transcript exactly, and the translation loses no clear
  chrF to transcription. The worst English item is "70 km" heard as "70
  kilometers": counted as an error, though nothing was misheard.
- **Thai speech costs about 5 chrF points**, and the interval excludes zero.
  Only 6 of 40 Thai transcripts are exact. The errors are mixed:
  - Real mishearings, mostly of foreign names: "Hurricane Katrina" became
    "harley gain katharina", and "Huhne" became หุ่นเน่.
  - One hallucination: Whisper repeated a whole sentence (CER 103%). It was
    flagged as repeated text, as designed.
  - Differences in writing, not hearing: numbers read out as Thai words
    ("29¾" → ยี่สิบเก้าเศษสามส่วนสี่), and English names written in Thai
    script where the human transcript keeps Latin script. These inflate CER
    and WER more than they hurt the translation.
- **Translation is the bigger loss in both directions.** Even from a perfect
  transcript, chrF is 50–54 with this 8B local model. On the insurance test
  set, in `plain` mode, the cloud model scored 8 (th→en) and 22 (en→th) chrF
  higher than `qwen3:8b` (see
  [Local model vs cloud model](#local-model-vs-cloud-model)). That was a
  different domain, so the gap here is untested, but the translator is the
  first thing to measure next.

**Limits:** FLEURS is read speech in a quiet room, on general topics. Real
calls are spontaneous and noisier, have several speakers and use insurance
terms, so expect higher error rates there. One local translation model and
one run; the cloud model was not run on this sample.

## Needs-review flagging: can a reviewer skip most segments?

Write-up: [`docs/results/2026-11-10-flagging-oic-v0.2/`](results/2026-11-10-flagging-oic-v0.2/)
(PAR-67). The quality estimate spike behind it is in
[`docs/results/2026-11-10-qe-spike-oic-v0.2/`](results/2026-11-10-qe-spike-oic-v0.2/README.md).

**Setup:** public test set v0.2, all 622 items, `full` mode on Sonnet 5.5, with the
LLM judge (Haiku 5.5) on. Unit: the eval item; an item is flagged when any of its
segments needs review. **Bad** = sentence chrF below 60 against the reference, or a
labelled term missing or replaced by a forbidden variant: 120 of 622 items (19%), 119
of them by chrF. One cut-off for both directions puts more th→en items in the bad set
(80 of 311) than en→th (39). The judge cost $0.17 for 622 items, on top of $2.03 for
translation. v0.2 references were reviewed by an LLM, not a native speaker, so "bad"
means "far from an LLM-reviewed reference".

| Signals used | Threshold | Items flagged | Bad caught | Bad among unflagged |
|---|---|---|---|---|
| signals only (no judge) | 0.50 (hard rules only) | 4% | 3% | 19% |
| signals only (no judge) | 0.70 (default) | 99% | 99% | 25% (1 of 4) |
| signals + judge | 0.70 | 10% | 8% | 20% |
| signals + judge | 0.85 | 24% | 32% | 17% |
| signals + judge | 0.90 | 45% | 51% | 17% |
| signals + judge | 0.95 | 88% | 86% | 22% |

**The ~20% review target is not reached at a useful recall.**

- **Default configuration (no judge):** almost everything is flagged. In `full` mode,
  358 of 1,179 segments had a memory match but only 10 scored 0.7 or more, and without the judge a segment
  with no signal sits at 0.5, below the 0.7 default. So the flag is safe but saves no
  review. In `glossary` mode, with no memory, 100% of segments are flagged by
  construction. Hard rules alone (threshold 0.5) flag 4% of items (25) and catch 3% of
  bad ones. Most of those flags are glossary terms the matcher found in the source
  but the translation does not use, and that the test set does not label as expected
  terms. They are glossary deviations, or matcher false positives, worth a look, but
  they rarely coincide with low chrF. Labelled terms almost never fail with Sonnet 5.5
  and the glossary (term accuracy 100%, 1 term-bad item).
- **With the judge:** reviewing the lowest-scored 24% of items (threshold 0.85)
  catches 32% of bad items. Flagging a random 24% would catch about 24%, so the judge
  adds only a little. Of the items a reviewer would skip, 17% are still bad, against
  19% across all items. Below 0.8 the judge does no better than chance (at 0.7 it
  flags 10% and catches 8%).
- **Default threshold:** it stays at 0.7 and was not re-tuned on these results.
  Without the judge it is the safe setting (flag almost everything). With the judge,
  raise it to at least 0.85 (`PARLANCE_REVIEW_THRESHOLD`).
- **Threshold tuned on held-out items:** a threshold chosen on the S subset (50
  items) to catch 80% of bad items picks 0.95. On the other 572 items, it flags 87%
  and catches 86%. With only ~10 bad items in S, the choice is noisy.

So per-segment flagging does not yet let a reviewer skip most of this test set.
What it adds now is reasons: a hard-rule flag names a concrete deviation (a glossary
term not used, lost numbering, extra text), and the judge's reasons point at
problems such as added content or a truncated clause.

The run's manifest records git `20a4002-dirty`: the uncommitted changes at run time
were documentation only (`agent/docs/`); the code was `20a4002`. The tables were
then recomputed from the stored segment signals after one fix (3 items: a term
missed in one segment but used in a neighbouring one no longer flags), with no new
model calls. Better signals are the next
thing to try: a stronger or ensemble judge, CometKiwi where the licence allows, or
translation memory with semantic embeddings (`bge-m3`) so more segments have a
close precedent. A chrF cut-off is also a poor stand-in for "a human would change
this"; native-reviewed error labels would measure the flag directly.

## Critique and refine: is a second pass worth its cost?

PAR-169 (epic PAR-154). The `refine` feature has an MQM critic (Opus 5.5) annotate the
draft's errors and the translator (Sonnet 5.5) fix only the flagged spans.

**Target, set before the run (2026-11-26).** Keep `refine` as an opt-in feature (go) if
`full+refine` against `full` on public test set v0.2 (all 622 items) gives:

- Δ chrF ≥ +1.0, significant after Holm correction, in at least one direction;
- no significant drop in chrF or term accuracy in either direction;
- at most 5× the cost per segment of `full`.

Make it the default only if scope `needs_review` (refine only the segments the
needs-review flag picks, with the quality estimate on) meets the same bar at ≤ 2× cost
per segment. Otherwise no-go: the feature stays in the code, off, and documented as
measured.

**Runs** (each compares within its own run, paired on items):

1. Scope `all`: `full` vs `full+refine`.
2. Scope `needs_review`, LLM judge Haiku 5.5, review threshold 0.85 (the PAR-67
   recommendation): `full` vs `full+refine`.

Write-up: [`docs/results/2026-11-26-refine-oic-v0.2/`](results/2026-11-26-refine-oic-v0.2/README.md).
v0.2 references were reviewed by an LLM, not a native speaker, and the critic is an
LLM too, so differences below about one chrF point say little in either direction.

| Run | Pair | Δ chrF [95% interval] | Δ Term acc. | Cost / segment vs `full` | Δ latency / segment |
|---|---|---|---|---|---|
| scope all | en→th | +0.6 [−0.6, +2.5] | +0 pp | 3.0× | +1.7 s |
| scope all | th→en | +0.2 [−0.2, +0.5] | −0 pp | 4.2× | +1.4 s |
| needs_review | en→th | −0.1 [−0.7, +0.4] | +0 pp | 1.5× | +0.5 s |
| needs_review | th→en | +0.2 [−0.1, +0.6] | +0 pp | 2.03× | +0.6 s |

In the needs_review run, `full` has the judge on too, so its cost ratios are against
`full` with the judge.

**No-go.** No difference is significant, and none reaches +1.0. The critic flags few
segments in Sonnet's `full` drafts, and the refiner changes 3–7% of them. Those changes
raise sentence chrF on about twice as many items as they lower it, but the gain is too
diluted to show at corpus level. Some losses come from segment boundaries (the critic
sees one segment at a time), and some are fixes that follow the source but not the
LLM-reviewed reference. `refine` stays opt-in and off by default (ADR 0012). The two runs
cost about $15 in total.

## Document-level context: summary, defined terms, neighbouring segments

PAR-177 (epic PAR-155). The new document-context features are:

- `summary`: a one-call brief of the document's purpose, parties and register.
- `defined_terms`: the document's defined terms, each given one rendering.
- `window`: the neighbouring source segments, plus the model's own earlier translations.

All of them use `translate.v2`, which puts the part of the prompt that stays the same for
a whole document first. `stable_prefix` switches to v2 and adds no new section, so it
measures the reordering on its own.

**Target, set before the run (2026-11-26).** Compare against `full+stable_prefix` (the
v2 baseline), paired on items. Recommend a feature for `full`, and so for document
translation, if it meets one of these:

- **chrF:** Δ chrF ≥ +1.0, significant after Holm correction, in at least one
  direction; no significant chrF drop in any direction of either test set; and at most
  1.5× the cost per segment.
- **Consistency:** the share of terms rendered one way across the document rises by at
  least 10 points; no significant chrF drop in any direction; and the same 1.5× cost limit.

`translate.v2` replaces `translate.v1` as the base only if `full+stable_prefix` against
`full` shows no significant chrF drop in any direction.

Prompt caching (`PARLANCE_PROMPT_CACHE`, PAR-175) becomes the default only if it lowers
the cost per 1k segments by at least 15% with no change in quality.

Otherwise no-go: the features stay in the code, off, and documented as measured.

**Runs** (claude-sonnet-5-5, the full test sets; each compares within its own run):

1. Window-size sweep (1, 2, 4) with `full+window`, on v0.2 en→th only. The best size is
   used in the main runs.
2. Main runs, on `oic-insurance-acts@0.2` (en↔th) and `jlt-insurance-acts@0.1` (en↔ja).
   Variants: `full`, `full+stable_prefix`, `full` + each of `summary`, `defined_terms`
   and `window` on its own, and `full` + all three.
3. `full` + all three again, with `PARLANCE_PROMPT_CACHE=true`, to measure caching
   (before and after).

vi-v0.1 and th-fleurs-v0.1 are left out. They are unrelated FLEURS sentences with no
document order, and the eval refuses `window` on them.

The v0.2 references are LLM-reviewed, not native-reviewed, and ja-v0.1 is unreviewed.
Each test set is one document per direction, so the consistency figures cover one
document each.

**Result (2026-11-26)** ([write-up and run files](results/2026-11-26-document-context-oic-v0.2/README.md); $41.70 in all):

- **`translate.v2` as the base: go.** Against `translate.v1`, no chrF change is
  significant in any direction (−0.1 to +1.5).
- **`summary`: go.** Significant +2.6 chrF on en→ja, +0.6 on en→th and +0.8 on th→en;
  no significant drop anywhere; 1.11–1.34× the cost.
- **`window` (size 2): go.** Significant +5.0 on en→ja and +1.2 on ja→en; no
  significant drop; 1.25–1.48× the cost. In document translation it also makes the
  blocks run one at a time.
- **`defined_terms`: go on the target's terms, with a caveat.** Significant +2.3 on
  en→ja; but ja→en is −0.7 [−1.2, −0.1], which is not significant after Holm
  (p 0.06) and comes with more extra-text outputs.
- **All three together: over the cost limit** (1.52–2.01×). With the prompt cache on it
  is within the limit (1.23–1.44×).
- **Term consistency:** no variant moved it by 10 points. It was already 65–96%, over
  23–28 repeated terms per direction.
- **Prompt caching: go.** With all three features on, cost per 1k items fell 19–34%,
  and 32–47% of input was read from the cache.

Japanese gains far more than Thai. Run-to-run noise is about 1 chrF on v0.2 en→th, so
the v0.2 gains of +0.6 to +0.8 are small. The v0.2 references are LLM-reviewed, not
native-reviewed, and ja-v0.1 is unreviewed.

**Decision (ADR 0013).** `full` is unchanged. A new `document` mode (`full` +
`summary` + `window`) is the default for document translation. Measured as a pair,
against `full`:

- chrF rose +0.7 (en→th), +1.2 (th→en), +5.4 (en→ja) and +1.4 (ja→en). All four are
  significant.
- It costs 1.38–1.71× as much per segment. Into English it is over the 1.5× limit; the
  ADR keeps it as the default anyway and records the overrun.
- The prompt cache read nothing: its stable prefix is under 512 tokens.

`defined_terms` stays opt-in. Prompt caching is on by default.

## Tuning baseline: Google, DeepL, plain LLM and Parlance on the tuning set

PAR-204 (epic PAR-198). The starting point for quality tuning: every target, and each
baseline's value against it, before anything is changed.

**Targets, set before the run (2026-11-28).** These are the PAR-198 starting targets,
each pinned to the field of `scorecard.json` (`eval-score`, ADR 0014) that measures it.
They apply to Parlance's `full` mode, per direction (en→th and th→en, never averaged).
The baselines are reference points, not candidates.

| Target | Field | Starting target | Stretch target |
| --- | --- | --- | --- |
| L1 critical gate failures | `l1_failed_items` | 0 | 0, holding across every version |
| L2 glossary adherence | `terminology_adherence` | ≥ 95% | ≥ 99% |
| L2 term consistency | `terminology_consistency` | ≥ 95% | ~100% |
| L4 MQM major errors | `mqm_major_per_500_words` | ≤ 1 per 500 English-side words | ≤ 0.5 per 500 (1 per 1,000) |
| L4 MQM minor errors | `mqm_minor_per_500_words` | ≤ 5 per 500 English-side words ("a few per page", a page taken as ~250 words) | — |
| L3 COMET | `metric` (`Unbabel/wmt22-comet-da`, with the reference) | ≥ the best external baseline (Google, DeepL) | more than 3 points (the noise threshold) above `plain` |
| Overall | `overall` | no absolute target: recorded here, and must rise against the previous accepted version | — |

- **L3 is reference-based COMET.** The test set has references, so `eval-score` uses
  `wmt22-comet-da` with the reference. COMET-QE is used only for items without one, and
  there are none here.
- **L2 was meant to be measured on the v0.3 labels.** These are set by a source-only rule
  against glossary v2 (PAR-200), not by whether the reference uses the glossary's term.
  `google`, `deepl` and `plain` get no glossary. Their adherence shows how often an
  unguided translation lands on the glossary's term anyway.

  **Correction (PAR-207):** the scorer does not use the labels. It re-matches glossary v2
  against the source, so its adherence also counts terms the labels leave out on purpose.
  See [round 2](#tuning-round-2-terminology) and PAR-225. The L2 numbers in this table
  are from the old scorer. PAR-225 fixed it, and the re-score is in round 2.
- **Consistency covers the 50 tuning items per direction**, not the whole statute. A
  term counts only if it repeats inside those items.
- **The minor-error target** turns "a few per page" into a number: about two or three per
  250-word page, so ≤ 5 per 500 words. That number is a judgement made here, not a
  measured fact.
- **Reviewer acceptance** ("no edits needed", ~80%, stretch ≥ 90%) is measured by PAR-205
  with a bilingual reviewer, not in this run.
- **The L4 judge is not calibrated yet.** It is an LLM critic (Opus 5.5, `critique.v2`),
  run 3 times per item and averaged. Read its error rates as provisional until PAR-205.
  **Calibrated later:** [Advisory](#judge-calibration-can-the-l4-judge-be-trusted).

**Run.**

- **Test set:** `oic-insurance-acts@0.3` tuning set, 100 items, 50 per direction
  (PAR-199).
- **Modes:** `google`, `deepl`, `plain` (Sonnet 5.5, no context) and `full` (Sonnet 5.5,
  with glossary v2 and the v0.3 translation memory).
- **Not run:** the held-out set.
- **Recorded:** the run's configuration and scores, in Postgres (`experiments record`) and
  in its manifest.

The v0.3 references were reviewed by an LLM, not a native speaker, and the set is
statute text only. With 50 items per direction, one item is about 2 points.

**Result (2026-11-28)** ([write-up and run files](results/2026-11-28-tuning-baseline-oic-v0.3/README.md); about $14):

| Pair | Target | google | deepl | plain | **full** | Met by `full` |
|---|---|---|---|---|---|---|
| en→th | L1 failed items: 0 | 3 | 0 | 0 | **0** | yes |
| en→th | L2 adherence ≥ 95% | 80.5 | 76.4 | 87.7 | **92.7** | no (−2.3) |
| en→th | L2 consistency ≥ 95% | 48.0 | 48.0 | 80.0 | **96.0** | yes |
| en→th | Major ≤ 1.0 /500w | 7.34 | 8.51 | 3.05 | **1.75** | no (+0.75) |
| en→th | Minor ≤ 5 /500w | 12.22 | 17.61 | 4.55 | **3.51** | yes |
| en→th | COMET ≥ best external | 89.0 | 89.5 | 92.0 | **92.5** | yes (+3.0) |
| en→th | Overall | 78.5 | 82.1 | 89.5 | **93.3** | first record |
| th→en | L1 failed items: 0 | 1 | 1 | 1 | **1** | no (likely a gate false positive) |
| th→en | L2 adherence ≥ 95% | 79.3 | 73.9 | 78.7 | **95.7** | yes |
| th→en | L2 consistency ≥ 95% | 60.0 | 48.6 | 60.0 | **100.0** | yes (stretch too) |
| th→en | Major ≤ 1.0 /500w | 4.46 | 4.52 | 1.06 | **0.78** | yes |
| th→en | Minor ≤ 5 /500w | 15.01 | 14.84 | 3.35 | **8.54** | no (+3.54) |
| th→en | COMET ≥ best external | 85.6 | 85.5 | 87.0 | **87.4** | yes (+1.8) |
| th→en | Overall | 84.6 | 81.5 | 87.8 | **93.0** | first record |

- **Against the external systems,** `full` is significantly better on terminology, MQM
  and overall in both directions. It is +8 to +15 overall.
  - COMET is +1.8 to +3.5, with every interval above 0.
  - L1 is tied into English: one failed item each.
- **Against `plain`,** context lifts adherence by +5 (en→th) and +17 (th→en), and
  consistency by +16 and +40. COMET does not move (+0.5 and +0.4).
- **Context's one cost:** into English, `full` makes significantly more minor errors
  than `plain`: 8.54 against 3.35 per 500 words.
- **The single th→en L1 failure** is the same item in deepl, plain and full. A BE 2510
  date is kept as "2510 B.E." by `plain` and `full`, which the unconverted-date check
  still flags. DeepL wrote a bare "2510", which is a real error. PAR-206 confirms the
  false positive and reports it to the scoring epic.
- **The L4 numbers are provisional.** The judge was run 3 times per item and averaged.
  Its mean per-item spread is 0.8–2.5 MQM points. It is not yet calibrated against a
  human reviewer (PAR-205). Calibrated later ([PAR-205](#judge-calibration-can-the-l4-judge-be-trusted)): **Advisory**, so L4 differences are a hint only.

The v0.3 references are LLM-reviewed, not native-reviewed, and the set is statute text
only.

**Targets revisited after the baseline (2026-11-28).** One change:

- **COMET stretch:** "more than 3 points above `plain`" becomes "above `plain` with a 95%
  paired interval that excludes 0, in both directions". The 3-point noise threshold was
  set for scores that move about 2 points per item, such as MQM, adherence and overall.
  COMET ×100 moves far less:
  - All four systems lie within 3.5 points of each other.
  - The `full` − `plain` intervals are about ±0.6 wide.
  - A 3-point bar would ask `full` to beat `plain` by more than it beats Google.

  `full` does not meet the new stretch either: its intervals against `plain` are
  [−0.2, +1.1] and [−0.1, +1.0].

Kept as they were, with the reason:

- **L1 = 0.** The one failure looks like a gate false positive. That is the gate's
  problem, not the target's.
- **Adherence ≥ 95%.** en→th is 2.3 points short, which is within reach of round 2, and
  th→en already meets it.
- **Major ≤ 1.0 per 500 words.** en→th is 0.75 over, and th→en meets it.
- **Minor ≤ 5 per 500 words.** th→en at 8.54 is a real gap: `plain` meets the target at
  3.35, so the target is achievable.
- **Consistency ≥ 95%.** Both directions meet it. The stretch stays as a check on later
  rounds, because consistency here covers only 50 items per direction.

## Exploratory: Hy-MT2-7B as a local translator on the tuning set

An early read for model selection (PAR-209, epic PAR-198), not its result. PAR-209
compares models on the configuration tuned in rounds 1–3. This run uses the untuned
baseline configuration.

Tencent's translation model Hy-MT2-7B (4-bit GGUF, Ollama, one RTX 3070 8 GB) ran
`plain` and `full` on the 100-item tuning set. It was scored with the baseline's
scorecard settings and paired item by item with Sonnet 5.5 in the same mode
([write-up and run files](results/2026-12-06-hy-mt2-exploratory-oic-v0.3/README.md);
$7.39 for the critic, no API fee for translation).

| Pair | Variant | L1 failed | Adherence | Consistency | COMET | Major /500w | Minor /500w | Overall |
|---|---|---|---|---|---|---|---|---|
| en→th | full (Sonnet) | 0 | 92.7 | 96.0 | 92.5 | 1.75 | 3.51 | 93.3 |
| en→th | **full@Hy-MT2** | 0 | **97.6** | **100.0** | 90.0 | 5.00 | 14.36 | 89.7 |
| th→en | full (Sonnet) | 1 | 95.7 | 100.0 | 87.4 | 0.78 | 8.54 | 93.0 |
| th→en | **full@Hy-MT2** | **0** | 94.1 | 94.3 | 85.9 | 4.58 | 13.34 | 89.3 |

- **Terminology holds up; the translations do not.** With context, Hy-MT2 meets the
  adherence target en→th (97.6; +4.9 against Sonnet, not significant). Against Sonnet it
  has about 3 to 4 more major errors per 500 words and 5 to 11 more minor ones, all
  significant. Overall is −3.6 en→th (significant) and −3.7 th→en (interval
  [−7.5, +1.1]).
- **Context matters more for it than for Sonnet:** +24 and +27 adherence points and
  +12.7 and +10.9 overall over its own `plain`. Without context it is −12.5 and −9.4
  overall against Sonnet `plain`.
- **It is ahead of Google and DeepL overall** (89.7 and 89.3 against 78.5–84.6), and its
  major-error rate is about theirs or lower. This uses the baseline's numbers, not a
  paired comparison.
- **Fast and well-formed:** 1.6–4.1 s per item, no errors in 200 calls, 1 numbering
  failure and 1 extra-text flag in `full`.

The v0.3 references are LLM-reviewed, not native-reviewed, and the set is statute text
only. The L4 critic is not calibrated against a human reviewer yet (PAR-205), and it
varied more on Hy-MT2's output (MQM spread 2.9–3.8 in `full`) than on Sonnet's. Calibrated later ([PAR-205](#judge-calibration-can-the-l4-judge-be-trusted)): **Advisory**, so L4 differences are a hint only.

## Tuning round 1: critical gate failures

PAR-206 (epic PAR-198). Target: 0 L1 failures per direction for `full` on the tuning set,
in two runs in a row, with no L2 or composite drop beyond noise
([write-up and run files](results/2026-12-06-tuning-r1-oic-v0.3/README.md); about $2.66).

**No change was needed.** The baseline counts as run 1, and an unchanged re-run is run 2.
In both runs, en→th has 0 L1 failures. th→en has 1, `life-act-s124`, which is a false
positive of the facts gate:

- `full` writes "14 April 2510 B.E.", which is correct.
- The gate's unconverted-date check fails it, and it fails the reference ("14 April 2510
  (1967)") in the same way. English dates are parsed with the era only before the year
  ("B.E. 2510").
- The false positive is reported as PAR-224, under the scoring epic. The gate is not
  changed here.
- **Fixed later by PAR-224.** English dates now accept the era after the year
  ("2510 B.E.") and a Common Era year in brackets ("2510 (1967)"). Re-checked on every
  scored v0.3 tuning run: the baseline `20261128T030631Z`, round 1 `20261206T030225Z`
  (round 2 made no run), round 3 `20261206T034335Z` and `20261206T035630Z`, and the
  Hy-MT2 run `20261206T022721Z`. `life-act-s124-th-en` now passes for every variant that
  wrote one of those forms (baseline `plain` and `full`, round 1 `full`, round 3 run 1
  `full` and `full+summary`), DeepL's bare "April 14, 2510" still fails, and no other
  facts gate verdict changes. The fact check measurement (PAR-159) is unchanged.

Without it, `full` has 0 L1 failures in both directions in both runs.

Run 2 against run 1, paired: no layer moves beyond noise. Overall is −0.4 en→th and −0.2
th→en, and every p ≥ 0.098. The gaps left for rounds 2 and 3 are as in the baseline:

- **en→th adherence:** 92.5.
- **en→th major errors:** 1.82 per 500 words.
- **th→en minor errors:** 7.53 per 500 words.

th→en major errors were 0.78 in run 1 and 1.17 in run 2, either side of the ≤ 1.0 target,
with no significant difference. Round 3 should judge that target over more than one run.

The v0.3 references are LLM-reviewed, not native-reviewed, and the set is statute text
only. The L4 critic is not calibrated against a human reviewer yet (PAR-205). Calibrated later ([PAR-205](#judge-calibration-can-the-l4-judge-be-trusted)): **Advisory**, so L4 differences are a hint only.

## Tuning round 2: terminology

PAR-207 (epic PAR-198). Target: L2 adherence ≥ 95% and consistency ≥ 95% per direction,
measured on the labelled v0.3 terms
([write-up](results/2026-12-06-tuning-r2-oic-v0.3/README.md); no new run, nothing spent).

**No change was needed.** On the labels, Sonnet `full` meets both targets in both
directions, in both runs (the PAR-204 baseline and the PAR-206 re-run):

| Pair | Adherence on the labels | Adherence as the scorer counts it | Consistency |
|---|---|---|---|
| en→th | 97.6 / 97.0 | 92.7 / 92.5 | 96.0 / 96.0 |
| th→en | 99.0 / 99.0 | 95.7 / 95.7 | 100.0 / 100.0 |

The scorer's lower en→th number has no terminology error by the model behind it.

- **It counts terms the labels leave out on purpose:**
  - "office" matched inside "officers", and in "removed from his office", which means
    a post.
  - A fuzzy "Registrar" match.
  - "qualification" in the sense of a degree.
- **It doesn't credit correct renderings** whose target span it gives to a longer nested
  glossary term:
  - "ใบอนุญาตเป็นตัวแทนประกันชีวิต" for "life insurance agent".
  - "วรรคหนึ่ง" for "paragraph".

  The label misses left are of this kind too, plus one wrong-sense label: "power" on
  "power of attorney".

The scorer re-matches the glossary instead of using the labels. That is reported as
PAR-225 under the scoring epic. The tuning baseline's statement that L2 was "on the v0.3
labels" is corrected above.

**Re-scored after PAR-225.** The scorer now counts the labels. A target span inside a
longer glossary term counts for the shorter term when the source has only the shorter
one. The deterministic layers were re-scored on copies of both runs, without the critic.
`full` adherence is now:

- en→th: 100.0 in run 1 and 99.8 in run 2 (169 / 169 and 168 / 169 terms; it was 92.7
  and 92.5).
- th→en: 99.5 in both runs (206 / 208; it was 95.7).

Every item's adherence equals the eval's check on its labels, except s77, s98 and
s115-i03 en→th, where the nested-term rule applies. The committed scorecards and the
accepted run keep the old L2 ([details](results/2026-12-06-tuning-r2-oic-v0.3/README.md#re-scored-after-the-scorer-fix-par-225)).

The v0.3 references and labels were checked by an LLM, not a native speaker, and the set
is statute text only.

## Tuning round 3: MQM major errors, fluency and style

PAR-208 (epic PAR-198). Target: MQM major errors ≤ 1.0 per 500 English-side words
(stretch ≤ 0.5), then minor errors ≤ 5, with L1 = 0 and L2 ≥ 95% held
([write-up](results/2026-12-06-tuning-r3-oic-v0.3/README.md); 2 runs, about $16).

Two changes:

- **A measurement fix, `eval --target-locale en-US`.** The v0.3 references and glossary
  spell "license" the US way, but English targets defaulted to en-GB. The critic counted
  each "license" as a locale error: 18 of the 45 th→en minor errors in the PAR-206 re-run.
  **Earlier th→en minor-error rates were scored as en-GB and can't be compared with this
  round's.**
- **A prompt change, `translate.v3`.** It is v2 plus four rules: no notes, no full stop on
  a partial segment, natural target word order, and term capitalisation. It is used with
  `stable_prefix` behind `PARLANCE_DOCUMENT_TEMPLATE_VERSION=v3`. The default stays v2.

Each run had three variants on the same items: `full` (v1) as the control,
`full+stable_prefix` (v3) and `full+summary` (v3). `window` can't run on the tuning
split, so `document` mode was not tested.

| Pair | Variant | Major /500w (run 1 / 2) | Minor /500w | L1 |
|---|---|---|---|---|
| th→en | `full` (v1) | 0.73 / 1.17 | 4.41 / 3.96 | 1 (PAR-224) / 0 |
| th→en | `full+stable_prefix` (v3) | **0.17 / 0.22** | 3.52 / 2.96 | 0 / 0 |
| en→th | `full` (v1) | 1.23 / 2.27 | 3.64 / 3.44 | 0 / 1 |
| en→th | `full+stable_prefix` (v3) | 1.43 / 1.36 | 3.18 / 1.62 | 0 / 0 |

- **th→en meets the major-error target**, and the stretch, with v3 in both runs. The
  drop against v1 goes the same way twice, but is not significant in either run.
- **The minor-error target is met by every variant.** For th→en, the locale fix did it,
  not the prompt.
- **en→th is not met as scored.** Most of its major errors are a scorer artefact,
  PAR-226: a misaligned Thai boundary turns one moved clause into an omission plus an
  addition. The reference gets the same errors. A conservative single-pass estimate
  without them is 0.19–0.78.
- **The stop criteria are not reached.**
  - v3 had two real critical errors in run 1 that no gate caught: a dropped "officer" and
    an invented exception clause.
  - The v1 control had a corrupted section number in run 2.
  - `full+summary` cut minor errors further, but lost its segment numbering once and
    truncated an output.
- **Candidate for PAR-209:** `full+stable_prefix` on `translate.v3`, with en-US targets
  for this corpus.

The v0.3 references were reviewed by an LLM, not a native speaker, and the set is
statute text only. The critic has not been calibrated against a human reviewer yet
(PAR-205). Calibrated later ([PAR-205](#judge-calibration-can-the-l4-judge-be-trusted)): **Advisory**, so L4 differences are a hint only.

## Model selection: Sonnet 5.5 vs Hy-MT2-7B on the tuned configuration

PAR-209 (epic PAR-198). Both models run round 3's candidate configuration (`full` +
`stable_prefix`, `translate.v3`, en-US targets), with the critic and the scorecard
settings fixed. The runs were 2 paired runs on the tuning set
([write-up and run files](results/2026-12-06-model-selection-oic-v0.3/README.md);
about $12.80).

| Pair | Model | L1 | Adherence (labels) | Consistency | COMET | Major /500w (run 1 / 2) | Minor /500w | Overall | Cost / 1k items |
|---|---|---|---|---|---|---|---|---|---|
| en→th | Sonnet 5.5 | 0 / 0 | 98 | 96.0 | 92.4 / 92.5 | 1.36 / 2.73 (0.19 / 0.19 without PAR-226) | 2.34 | 95.0 / 94.4 | $4.8 |
| en→th | Hy-MT2-7B | 1 / 1 | 98 | 96.0 | 90.0 | 4.68 / 4.94 | 12.4 / 12.2 | 88.0 / 87.7 | ~$0.15 rented, ~$0.03 power |
| th→en | Sonnet 5.5 | 0 / 0 | 99 / 98 | 94.3 | 87.7 | 0.28 / 0.84 | 3.40 / 3.18 | 95.4 / 95.1 | $3.4 |
| th→en | Hy-MT2-7B | 0 / 0 | 95 | 91.4 | 86.2 | 4.74 / 5.02 | 10.71 | 90.2 / 89.8 | ~$0.05 rented, ~$0.01 power |

- **No model meets every target as scored. Sonnet 5.5 is chosen.** Its two misses are
  scorer artefacts:
  - en→th major errors (PAR-226). On round 3's single-pass estimate, read by hand, the
    rate is 0.19 in both runs.
  - th→en consistency at 94.3: one term in s87, where "Fund Management Committee" is the
    reference's wording. It is the same case as in round 3.
- **Sonnet has no critical error in either run,** neither an L1 failure nor an MQM
  critical. That is the 0-critical-errors part of the stop criteria, which round 3 did
  not reach.
- **Hy-MT2-7B is significantly worse on MQM and overall,** in both directions and both
  runs: overall −5 to −7, and +2 to +4.5 major errors per 500 words. Most of its errors
  are real: legal terms rendered wrongly ("liquidator" as "bankrupt person") and clauses
  left out. The tuned prompt barely moved it from its exploratory numbers.
- **The local model is far cheaper,** about 30× (en→th) to 70× (th→en) less than Sonnet
  per item at an RTX 3070 rental rate. The rental basis is $0.13 per GPU-hour. The electricity figure is GPU board
  power only, at about $0.12 per kWh.
- **Haiku 5.5 was not run** (the owner's choice), so "the cheapest model that meets the
  targets" is not established. Haiku stays open for PAR-213. The defaults are unchanged.
- **L2 adherence is judged on the labels.** The runs were scored with round 3's scorer,
  whose own figure undercounts (PAR-225). Re-scored offline after the PAR-224 and
  PAR-225 fixes were merged, Sonnet's adherence is 100.0 en→th and 98.8–99.0 th→en, and
  Hy-MT2's is 99.8 and 97.2. L1 and consistency don't change.

The v0.3 references were reviewed by an LLM, not a native speaker, and the set is
statute text only. The critic has not been calibrated against a human reviewer yet
(PAR-205). Calibrated later ([PAR-205](#judge-calibration-can-the-l4-judge-be-trusted)): **Advisory**, so L4 differences are a hint only.

## Held-out validation at the tuning milestones

PAR-212 (epic PAR-198). The 50-item held-out set (25 per direction) was not used in
tuning. Here it is translated once per milestone and compared with the same
configuration's tuning-set results, on the fixed scorer (PAR-224 and PAR-225)
([write-up and run files](results/2026-12-06-held-out-oic-v0.3/README.md); about $2.10).
Round 3's candidate and PAR-209's choice are the same configuration, so one run covers
both milestones. The round 1 milestone was run after the fact, with round 1's
configuration.

| Milestone | Pair | Overall: tuning → held-out | Gap [95% interval] | L1 held-out | Major /500w held-out |
|---|---|---|---|---|---|
| Round 1 (`full`, v1, en-GB) | en→th | 95.1 → 90.8 | −4.3 [−13.4, +2.1] | 1 (s129, real) | 0.75 |
| Round 1 | th→en | 95.8 → 95.6 | −0.2 [−1.7, +1.2] | 0 | 0.39 |
| Round 3 and model selection (Sonnet, v3 + `stable_prefix`, en-US) | en→th | 96.5 → 95.5 | −1.0 [−3.6, +1.3] | 0 | 0.45 |
| Round 3 and model selection | th→en | 96.1 → 96.7 | +0.5 [−0.4, +1.5] | 0 | 0.00 |

- **No sign of overfitting.** No layer is significantly worse on the held-out set at
  either milestone. The interval is an unpaired bootstrap, because the sets have
  different items.
- **The final configuration meets its targets on the held-out set,** except consistency
  as scored:
  - No critical error: no L1 failure and no MQM critical.
  - Adherence 96.8 and 96.5.
  - Major errors 0.45 and 0.00 per 500 words. Minor errors 3.16 and 3.93.
- **The consistency and terminology gaps are checker artefacts, read item by item:**
  - nested terms: "paragraph one" read as "first paragraph";
  - labels in another sense: "insured amount", "office" meaning a post, "annual report";
  - คณะกรรมการ counted inside the names of other committees;
  - "one year" against the plural "years".
- **The round 1 failure is real:** a year written with U+0E60, an unassigned character,
  in place of a Thai digit, as in round 3's s122. The final configuration doesn't have
  it on this item, but one run doesn't show it is fixed.
- The held-out outputs were read only to diagnose these misses. No configuration was
  changed, and later work must not tune on them.

The v0.3 references were reviewed by an LLM, not a native speaker, and the set is
statute text only. The critic has not been calibrated against a human reviewer yet
(PAR-205). Calibrated later ([PAR-205](#judge-calibration-can-the-l4-judge-be-trusted)): **Advisory**, so L4 differences are a hint only.

## Spot check: critical errors on other domains and languages

PAR-212 (epic PAR-198). The final configuration ran on the seeded S subsets of
`jlt-insurance-acts` v0.1 (ja), `fleurs-vi-en` v0.1 (vi) and `fleurs-th-en` v0.1
(th-fleurs). It was checked with the L1 gates only
([write-up and run files](results/2026-12-06-spot-check/README.md); $0.29).

> **Unreviewed sets, critical errors only, no quality claims.** These results are never
> averaged with the in-domain insurance results. The failures were classified by Claude,
> not a native reviewer.

| Set | L1 failed (to English / from English) | Real errors |
|---|---|---|
| ja-v0.1 (insurance) | 2 / 2 | 2 Roman item numbers kept in Japanese (value right); 1 added "Article 30" (correct, not in the source) |
| vi-v0.1 (general) | 1 / 1 | none: time format and negation gate false positives |
| th-fleurs-v0.1 (general) | 1 / 0 | none: negation gate false positive |

The gates fired on 7 of 150 items. None of them is a wrong value or a reversed meaning.
4 of the 7 are gate false positives: idioms read as negation ("unique", "unlike",
"refrain"), and a 24-hour time.

## Judge calibration: can the L4 judge be trusted?

PAR-205 (epic PAR-198). The L4 MQM judge (Opus 5.5, `critique.v2`, 3 runs averaged) was
compared with reviewer grades on a seeded, blind sample of 30 outputs from the tuning
baseline. The sample has 15 per direction, 10 of them `full`. The sample and the reading
rule were committed before grading
([write-up and files](results/2026-12-06-judge-calibration-oic-v0.3/README.md); no new
run, nothing spent).

> **Who graded.** en→th was graded by the project's owner. That is a self-review, not an
> independent or native review, and the sheet is not fully blind to the variant. th→en
> was graded by Opus 5.5, the judge's own model, at the owner's request. It is not a
> human review. The verdict was set on en→th only, before `report` was run.

| Scope | Segments | Spearman (MQM) [95%] | Judge / reviewer major+ | κ quadratic | `full` no edits [95% Wilson] |
|---|---|---|---|---|---|
| **en→th** (owner) | 15 | **0.65** [0.07, 0.94] | 0 / 0 | **0.47** | **6 / 10 = 60%** [31%, 83%] |
| th→en (LLM, supplementary) | 15 | 0.42 [−0.16, 0.83] | 3 / 1 | 0.49 | 5 / 10 = 50% [24%, 76%] |

- **Verdict: Advisory.**
  - ρ meets the 0.6 bar.
  - Quadratic κ (0.47) misses it.
  - Recall can't be measured, because no major error was flagged in en→th.

  The tuning rounds' practice stands: decide on L1 and L2, and read L4 differences only
  as a hint.
- **The judge misses a house style point.** All 9 en→th rejections are Arabic digits in
  a Thai statute, which the owner doesn't accept. The judge scores three of those
  segments MQM 100.
- **"No edits needed" is below the ~80% target in both directions.** These rates are
  for the baseline `full` (`translate.v2`, en-GB), not the final configuration. The
  intervals are about 50 points wide.
  - All 4 en→th `full` rejections are the digit rule alone.
  - th→en rejections are minor wording points, plus one accuracy major (LLM-graded).
- **No graded segment was accepted with a major or critical error.**

The v0.3 references were reviewed by an LLM, not a native speaker, and the set is
statute text only.

## Composite weights: kept after a review against reviewer ratings

PAR-210 (epic PAR-198). Do the default weights of the overall score (0.5 MQM, 0.3
terminology, 0.2 COMET) rank segments the way the reviewer does? Seven weightings were
compared on the 30 PAR-205 segments
([write-up and `weights.json`](results/2026-12-19-weight-review-oic-v0.3/README.md); no
model call, nothing spent). The reading rule was committed before computing.

| Weighting (MQM / term / COMET) | en→th ρ, deciding (owner, self-review) | vs `default` [95%] | th→en ρ (LLM-graded) |
|---|---|---|---|
| **`default` 0.5 / 0.3 / 0.2** | **0.61** [0.08, 0.95] | — | 0.58 |
| `equal` ⅓ / ⅓ / ⅓ | 0.61 | −0.01 [−0.06, 0.00] | 0.45 |
| `mqm_heavy` 0.7 / 0.2 / 0.1 | 0.58 | −0.04 [−0.16, 0.00] | 0.53 |
| `mqm_only` 1 / 0 / 0 | 0.57 | −0.04 [−0.33, +0.18] | 0.42 |
| `terminology_heavy` 0.3 / 0.5 / 0.2 | 0.61 | 0.00 | 0.34 |
| `metric_heavy` 0.3 / 0.2 / 0.5 | 0.60 | −0.02 [−0.12, 0.00] | 0.54 |
| `no_judge` 0 / 0.6 / 0.4 | 0.45 | −0.16 [−0.48, +0.06] | 0.16 |

- **Defaults kept.** The rule needed a gain of 0.15 or more in en→th, with an interval
  above 0. No weighting gains at all.
- The reason sits next to `DEFAULT_SCORING_WEIGHTS` in `src/parlance/config.py`.
- Dropping the judge is the only weighting that is worse in every scope. That fits with
  MQM doing almost all of the ranking on these segments.
- **A weak test.**
  - 15 deciding segments.
  - Every en→th reviewer error is the Arabic-digit rule.
  - The composite is recomputed from item-level layers, which differ from the scorer's
    per-unit score on 9 items. The stored `overall` gives ρ 0.65, so the reading holds.

  It shows that no tried weighting does better, not that the defaults are optimal.

The v0.3 references were reviewed by an LLM, not a native speaker, and the set is
statute text only.

## Quality tuning: what it achieved and where it holds

PAR-213 closes epic PAR-198. It compares the baselines with tuned Parlance, per
direction. Every number is on one scorer, scoring method version 3: L1, L2 and COMET
were re-scored offline, MQM is from the committed scorecards, and overall is shifted
([write-up, targets and `tables.json`](results/2026-12-19-tuning-report-oic-v0.3/README.md);
no new run, nothing spent).

> **Scope.** Validated on Thai↔English insurance law only. The v0.3 references were
> reviewed by an LLM, not a native speaker, and the set is statute text only. Other
> domains and languages were spot-checked for critical errors only and are never
> averaged in. **L4 (MQM) is Advisory** ([judge calibration](#judge-calibration-can-the-l4-judge-be-trusted)):
> read every MQM number as a hint.

**Tuned** means Sonnet 5.5 with `full` + `stable_prefix`, `translate.v3` and en-US
English targets. It is opt-in: the `full` default is unchanged. Its tuning-set figures
are the range over 4 runs: round 3's two and PAR-209's two.

| Pair | System | L1 | Adherence | Consistency | COMET | Major /500w | Minor /500w | Overall | Tuned − system, overall [95%] |
|---|---|---|---|---|---|---|---|---|---|
| en→th | `google` | 3 | 85.9 | 48.0 | 89.0 | 7.34 | 12.22 | 79.9 | +16.7 [+9.9, +24.3] |
| en→th | `deepl` | 0 | 81.4 | 48.0 | 89.5 | 8.51 | 17.61 | 83.4 | +13.1 [+9.8, +16.5] |
| en→th | `plain` | 0 | 95.1 | 80.0 | 92.0 | 3.05 | 4.55 | 91.5 | +5.0 [+1.9, +8.9] |
| en→th | baseline `full` | 0 | 100.0 | 96.0 | 92.5 | 1.75 | 3.51 | 95.3 | +1.2 [−0.2, +3.1] |
| en→th | **tuned** (4 runs) | **0** | **100.0** | **96.0** | **92.4–92.7** | **1.36–2.73** | **1.62–3.18** | **95.6–97.1** | |
| en→th | tuned, held-out | 0 | 96.8 | 81.8 | 92.8 | 0.45 | 3.16 | 95.5 | |
| th→en | `google` | 1 | 83.0 | 60.0 | 85.6 | 4.46 | 15.01 | 85.6 | +10.5 [+6.5, +15.4] |
| th→en | `deepl` | 1 | 77.5 | 48.6 | 85.5 | 4.52 | 14.84 | 82.5 | +13.6 [+8.8, +19.3] |
| th→en | `plain` | 0 | 82.5 | 60.0 | 87.0 | 1.06 | 3.35 | 90.8 | +5.4 [+3.1, +8.0] |
| th→en | baseline `full` | 0 | 99.5 | 100.0 | 87.4 | 0.78 | 8.54 | 95.9 | +0.2 [−0.6, +1.0] |
| th→en | **tuned** (4 runs) | **0** | **98.8–99.0** | **94.3** | **87.3–87.7** | **0.17–0.84** | **2.96–3.52** | **95.2–96.6** | |
| th→en | tuned, held-out | 0 | 96.5 | 90.9 | 88.3 | 0.00 | 3.93 | 96.7 | |

- **Tuned beats every external and plain-LLM baseline in both directions,** by +5 to +17
  overall. Most of the gain is context, which baseline `full` already had.
- **Tuning added little on top of baseline `full`.** Overall is +1.2 and +0.2, both
  within noise. What tuning bought:
  - no L1 failure in any tuned run. One run still had two real critical errors that no
    gate caught, a dropped "officer" en→th and an added exception clause th→en;
  - th→en minor errors fell from 8.54 to about 3.3 per 500 words, mostly from judging
    English as en-US. The th→en MQM of the baselines, judged as en-GB, does not compare
    cleanly.
- **The held-out set shows no overfitting** (PAR-212). Its lower consistency and
  adherence were read item by item, and all are checker artefacts.
- **Targets, both directions:**
  - **Met:** 0 L1 failures, adherence ≥ 95%, minor errors ≤ 5 per 500 words, and COMET
    at or above the best external system.
  - **Met in 3 of 4 runs:** 0 critical errors. See the two MQM criticals above.
  - **Met by hand, not as scored:**
    - en→th major errors: 1.36 and 2.73 as scored, about 0.19 read by hand (PAR-226);
    - th→en consistency: 94.3, one term that follows the reference's wording.
  - **Not met:**
    - the COMET stretch: tuned is not significantly above `plain` en→th;
    - "no edits needed": 60% en→th (self-review) and 50% th→en (LLM-graded), measured
      only on baseline `full`. All of the en→th rejections are Arabic digits in Thai.
- **Targets changed since the baseline:** only the COMET stretch (2026-11-28). The
  en-US locale (PAR-208), the labelled L2 (PAR-225) and the date gate (PAR-224) changed
  measurements, not targets. The weights were kept (PAR-210).
- **The cheapest model that meets the targets is not established.** Haiku 5.5 was not
  run.

The v0.3 references were reviewed by an LLM, not a native speaker, and the set is
statute text only.

## Naturalness: rewrite pass and Thai pack (ablation)

PAR-221 (epic PAR-217). Does the `naturalize` rewrite (PAR-220) make output read more
native, and does the Thai translationese pack (PAR-219) add to it? Three variants in one
run on the `oic-insurance-acts` v0.3 tuning set (50 items per direction): 1 the tuned
configuration, 2 + `naturalize`, 3 + `naturalize,language_pack`. Variants 1 and 2 also
ran on the ja and vi S subsets as a generality check
([write-up and run files](results/2026-12-20-naturalness-ablation-oic-v0.3/README.md);
about $22). The pairwise judge (`eval-naturalness`, Opus 5.5, 3 repeats) compared each
variant with the one before it, and each rewrite with its own draft.

| Pair | 2 vs 1: win rate | Rewrite vs own draft | 3 vs 2 (Thai pack) | Rewrite changed meaning (judge) | L1 failures (1 / 2 / 3) | Major /500w (1 / 2 / 3) |
|---|---|---|---|---|---|---|
| en→th | 46.7 [36.3, 57.3] | 55.7 [46.0, 65.3] | 51.7 [39.3, 62.3] | 5 of 50 (baseline 5); against own draft 4 (draft 2), with pack 8 (draft 1) | 1 / 0 / 0 | 1.82 / 1.75 / 1.75 |
| th→en | **81.0** [71.0, 89.7] | **80.3** [71.3, 88.3] | 44.7 (control: no pack for English) | **11 of 50** (baseline 1) | 0 / 0 / 0 | 0.28 / **0.78** / **1.00** |
| en→vi | **87.3** [76.7, 97.3] | **92.7** [86.7, 98.7] | – | 7 of 25 (baseline 1) | 1 / 1 | no critic |
| vi→en | **91.3** [83.3, 98.0] | **87.3** [78.7, 94.0] | – | 4 of 25 (baseline 1) | 1 / 1 | no critic |
| en→ja | 55.1 [41.7, 68.6] | 49.4 [39.7, 59.6] | – | 0 of 26 | 2 / 2 | no critic |
| ja→en | 52.8 [38.2, 68.8] | **67.4** [56.2, 79.2] | – | 1 of 24 (baseline 2) | 1 / 1 | no critic |

B's win rate counts a tie as half; above 50 means the newer text reads more native. Bold
marks a verdict beyond noise (interval above 50 and p < 0.05).

- **th→en and Vietnamese read clearly more native with the rewrite.** The gain is the
  rewrite's own: it is the same against its draft as against variant 1.
- **en→th: no naturalness gain, with or without the Thai pack.** The rewrite changed 53
  of 88 segments, but the judge prefers neither side. The pack moves the output further
  from the reference: chrF −1.6 [−2.9, −0.3] against variant 2, p 0.050, just
  significant.
- **The rewrite changes the meaning of some sentences, and the guard misses it.** On
  th→en, the judge flagged 11 items. The four read by hand all change the law, for example
  "jointly liable" became "jointly and severally liable", and an exception was added that
  the source does not have. Variant 3 invented a clause ("shall be liable to the same
  penalty"). No L1 gate fired on any of them; the critic marked some as major or critical.
  On en→th, against their own drafts, the judge flags variant 2's rewrites on 4 items
  (drafts 2) and the pack's on 8 (drafts 1). Those were not read by hand.
- **No regression where the guard looks, on TH↔EN:** no L1 failure in the naturalize
  variants, terminology adherence and consistency the same or higher. COMET falls
  0.1–0.5, not significant.
- **On ja and vi the rewrite adds no L1 failure** (each direction keeps its baseline's 1
  or 2). The sets are unreviewed, so the rest is direction only: ja→en terminology
  consistency falls 77.8 → 72.2; en→vi COMET falls 0.96 [−1.89, −0.10], not significant
  after correction; chrF falls significantly on ja→en (−4.4), en→vi (−6.6) and vi→en
  (−4.6).
- **Cost:** about 2× the model calls, 1.8–2.7× the time and 1.6–2.1× the cost per
  segment. On th→en, $1.2 more per 1,000 segments.
- **Rewrite acceptance:** 89–96% on TH↔EN and Vietnamese, 43% ja→en (lost glossary
  terms).
- **Spot check (10 items per direction, blind):** en→th, graded by the project owner as a
  self-review, agrees with the judge on 6 of 9 decided items and leans slightly to the
  rewrite (55) where the judge leans away (35): no clear winner either way, as in the full
  result. th→en, graded by another LLM (not native), agrees on 8 of 8.

The v0.3 references were reviewed by an LLM, not a native speaker, and the TH↔EN set is
statute text only. The ja and vi sets are unreviewed, so for them only the direction and
critical errors are reported, with no quality claim. The judge and the critic are LLMs;
the critic is Advisory (PAR-205). The Thai pack is unreviewed.

## Naturalness on general-domain Thai: the rewrite on en→th

PAR-233 (epic PAR-230). PAR-221 tested en→th on statute text only and found no gain. The
same three variants ran on the 75 en→th items of the `fleurs-th-en` v0.1 M subset
(news, travel guides, encyclopedia), and the judge compared each rewrite with its own
draft ([write-up and run files](results/2026-12-20-naturalness-general-th-fleurs-v0.1/README.md);
about $4).

| Genre | Rewrite vs own draft | + Thai pack, vs own draft | Rewrites flagged for meaning (draft) | Of those, change a fact (Claude's reading, provisional) | chrF / COMET, 2 − 1 |
|---|---|---|---|---|---|
| general (FLEURS) | **88.2** [82.4, 93.6] | **86.9** [81.1, 92.4] | 15 of 75 (1); with pack 7 (0) | 4; with pack 2 | **−5.5** / −1.8 (below the noise threshold) |
| statute (PAR-221) | 55.7 [46.0, 65.3] | 52.0 [42.3, 62.3] | 4 of 50 (2); with pack 8 (1) | not read | −0.4 / −0.1 |

- **"No gain on en→th" does not hold for Thai in general.** On general Thai the rewrite
  reads clearly more native, by the rule set before the run (an own-draft interval clear
  of 50). The cause is open: the statute text, or partly the judge, which was told a
  different genre for each set ("insurance legislation" against "informational prose").
- **The Thai pack's effect on general text is not measured.** With and without it, the
  rewrite beats its own draft about equally, but the two were not judged against each
  other. On statutes, where they were, the pack made no difference.
- **The rewrite changes meaning on general text too,** and no L1 gate catches it: for
  example "the FAA claims" became "the FAA states", "apparently heavily medicated" became
  "drugged", and a name was misspelt. The one new L1 failure is a facts-gate false
  positive ("1800s" as "19th century") already in the draft. Whether it changes meaning
  more than on statutes is not clear: more without the pack (20% against 8% of items),
  fewer with it (9% against 16%).

The set is unreviewed and probably seen in training, the judge is an LLM that later
[failed its check on en→th](#naturalness-the-judge-is-not-trusted-for-enth) (PAR-232), and the meaning-change readings are Claude's, not a
native speaker's. No quality claim is made.

## A source-aware meaning check on naturalize rewrites

PAR-237 (epic PAR-230). PAR-221's rewrites changed the law in places ("jointly liable" →
"jointly and severally liable") and passed every gate. A check that sees the source now
runs on each rewrite the guard accepts, and a rewrite that adds, drops or changes meaning
the draft did not keeps its draft. Measured by replaying PAR-221's 282 accepted rewrites
([write-up and files](results/2026-12-20-naturalize-meaning-check-oic-v0.3/README.md);
about $4.4).

| Candidate | The 5 meaning changes read by hand | th→en flags: real / borderline / false | USD per 1,000 checked rewrites |
|---|---|---|---|
| Critic (`critique.v2`, new major or critical accuracy error) | 4 (misses `s87`) | 5, not labelled | 7.78 |
| Meaning check, Sonnet 5.5 | 5 | 26: 7 / 8 / 11 | 0.98 |
| **Meaning check, Opus 5.5 (the default)** | **5, in 3 of 3 calls each** | **18: 9 / 5 / 4** | **2.71** |

- **The check catches every real th→en change either model found**, including three more
  than PAR-221 listed: "placed under control" → "supervision", "the amalgamation shall be
  in accordance with" → "companies shall amalgamate", and "within two months before
  expiry" → "no earlier than two months before".
- **What it costs:** one extra call per request with an accepted rewrite, $1.92 per 1,000
  translated segments on this set (the rewrite itself adds $1.2–2.2). A rejection also
  keeps the draft of its neighbouring segments, since the rewrite may move wording between
  them: 26 flags become 42 rejections of 282, and only 2 of the 16 extra were needed.
  On th→en, 13 of 179 rewrites (7.3%) are held back with nothing wrong in them, and 5 more
  for a borderline change.
- **Naturalness with the check on was not re-measured.** PAR-221's th→en win rate of 81
  is from before it, and the check holds back 29 of those 179 rewrites.
- **On general Thai** (PAR-233's run, out of sample, not read) it flags 20% of the
  rewrites, mostly the same items PAR-233's naturalness judge marked as changing meaning.

The th→en labels are Claude's (LLM-graded) and the checker is an LLM; the en→th flags were
not read. The prompt was revised once after reading the first pass's rejections on these
items, so the false-flag counts are in-sample.

## Naturalness: the gap to native Thai, statute and general text

PAR-231 (epic PAR-230). Earlier naturalness results compared our outputs with each other.
This one compares en→th output with Thai a Thai writer wrote, in two genres
([write-up and run files](results/2026-12-21-naturalness-native-gap-th/README.md); about
$18.0, including a first general run that review superseded):
- **statute:** the original Life Insurance Act, on the 50 en→th tuning items of
  `oic-insurance-acts` v0.3;
- **general:** a new set, `th-native-general` v0.1, of 48 paragraphs from Thai Wikipedia
  featured articles on Thai subjects, with no royal vocabulary, run as a round trip.

| Genre | Draft vs native | Rewrite vs native | Room to parity (draft) | Closed by the rewrite |
|---|---|---|---|---|
| statute | 17.7 [10.0, 26.0] | 18.3 [10.3, 27.3] | 32 points | about none |
| general (round trip) | 10.4 [4.2, 18.1] | 27.8 [17.4, 38.9] | 40 points | a little under half |

- **Native Thai reads clearly more native in both genres.** The drafts' intervals overlap,
  so the run shows no difference between the genres. The general rewrite closes a little
  under half of the general gap and none of the statute gap, which leaves the statute gap
  to genre conventions (PAR-234, PAR-235).
- **Memory does not explain the native wins.** The judge's model continues the Act no
  better than our own translation of it (chrF 38.1 against 37.6), nor the Wikipedia
  paragraphs (28.6 against 29.1).
- **The general result is an upper bound.** Its English is our machine translation, so
  the return leg inherits the first leg's errors. The judge flags meaning changes on both
  sides somewhat more often there.
- **The Thai pack's pattern rate misreads encyclopedic Thai.** It counts nearly three times
  as many hits on the native text as on our draft.

The statute references were reviewed by an LLM, not a native speaker. The general set is
unreviewed and probably seen in training. The judge is an LLM that later
[failed its check on en→th](#naturalness-the-judge-is-not-trusted-for-enth) (PAR-232). No
quality claim is made.

## Naturalness: the judge is not trusted for en→th

PAR-232 (epic PAR-230). The project owner, a native Thai speaker who built the pipeline (a
self-review, not an independent review), picked the more native text blind on 30 en→th
pairs, each a rewrite against its own draft
([write-up and files](results/2026-12-21-naturalness-judge-check-th/README.md); $1.19).
The rule, fixed before grading: at least 75% agreement on decided items, and the same lean.

| Judge prompt | Agreement, decided items | Rewrite rate: owner | Rewrite rate: judge | Trusted |
|---|---|---|---|---|
| `naturalness.v1` (default) | 14 of 24 (58%) | 53.3 | 82.8 | **no** |
| `naturalness.v2` (in-sample) | 12 of 20 (60%) | 53.3 | 72.8 | **no** |

- **The judge over-credits rewrites.** On general text v1 chose the rewrite on all 15
  items; the owner on 8.
- **Rewording the prompt did not fix it.** v2 is kept for the record, and v1 stays the
  default.
- **en→th win rates above are this judge's preference, not a measured gain,** PAR-233's
  88.2 most of all. The gap to native text (PAR-231) was not tested here. th→en was not
  either.

## The Thai pack: the owner's self-review

PAR-238 (epic PAR-230). The project owner, a native Thai speaker who built the pipeline,
decided on all 44 entries of the Thai translationese pack: 43 kept, 1 dropped and replaced
([write-up and decisions](results/2026-12-23-thai-pack-review/README.md); no model calls).
The pack is now `th.v3`, status **self-reviewed**, which is not an independent linguist's
review.

- **Results above used `th.v1`, before this review,** so "the Thai pack is unreviewed" stays
  true of them. Nothing was re-run with `th.v3`.
- **The pattern rate still misreads encyclopedic Thai.** The counting rules were kept, and
  they still match 28 times in 48 native Wikipedia paragraphs.

## Genre conventions: translate prompt or rewrite

PAR-235 (epic PAR-230). Thai set phrases and native excerpts were shown in the translate prompt
(A), in the naturalize rewrite (B) or in both, on 50 statute and 48 general en→th items
([write-up and files](results/2026-12-24-genre-conventions-trial-th/README.md); about $16.45).
A variant had to win both the owner's blind ranking of 24 items (a **self-review**) and the
judge, by a rule fixed before the run.

| Variant | Owner vs baseline | Judge, statute | Judge, general | Passes |
|---|---|---|---|---|
| A, translate prompt | 33.3 [16.7, 54.2] | 60.3 [50.0, 70.7] | 66.7 [53.8, 78.1] | no |
| **B, rewrite** | **60.4 [45.8, 75.0]** | 54.3 [49.3, 59.7] | 83.7 [76.0, 90.3] | **yes** |
| A+B | 41.7 [20.8, 62.5] | 64.0 [54.3, 74.0] | 80.9 [70.8, 89.6] | no |

- **B is chosen, on thin evidence:** 9 items better, 4 worse, 11 unchanged. It costs 1.7 times
  the baseline per segment on statute text and 3.6 times on general text.
- **The conventions may not be the reason.** There was no arm with the plain rewrite; PAR-239
  has to separate them.
- **The judge alone would have counted all three as gains,** including A and A+B, which the
  owner ranked below the baseline.
- Both flags stay off by default. The statute references are LLM-reviewed and the general set
  is unreviewed.

## Genre defaults: formatting on, the rewrite opt-in

PAR-239, the last story of epic PAR-230. The naturalize steps were added one at a time to one
shared draft, and a rule fixed before the runs decided the defaults
([write-up and files](results/2026-12-24-naturalness-ablation-by-genre/README.md), [ADR
0016](adr/0016-genre-defaults.md), proposed; $21.43).

| en→th, final rewrite vs its own draft | Statute | General | Pooled |
|---|---|---|---|
| Owner's blind ranking, 30 items (**self-review**) | 60.0 [33.3, 86.7] | 46.7 [20.0, 73.3] | 53.3 [36.7, 70.0] |
| Judge (not trusted for en→th) | 74.0 [67.0, 81.0] | 81.6 [75.3, 88.2] | – |
| New L1 failures | 0 | 0 | – |
| Δ chrF | +0.8* | −1.4* | – |
| Cost per segment | 1.8× | 3.8× | – |

- **The rewrite stays opt-in for both genres.** It is safe, but the owner's ranking does not show
  that it reads better. Thirty items would only show a large difference.
- **Locale formatting is on by default when a request names a genre.** On statute drafts with no
  rewrite it gains +0.7* chrF and about +1.0 COMET, on the tuning set and on 50 unseen items, with
  no L1 failure and no cost. On general text it had nothing to change.
- **Thai genre data is not shown to beat the plain rewrite:** owner 51.7 [35.0, 68.3].
- **The judge over-credits rewrites again:** on the 15 general items ranked, it chose the rewrite
  15 times and the owner 7.
- **th→en:** no new L1 failure and no L2 drop, but chrF −3.0* and COMET −0.68.
- **Japanese and Vietnamese, no language data:** no new L1 failure. The judge leans to the rewrite
  except on en→ja, where it sees no difference. Direction only, no quality claim.

| Used here | Review status |
|---|---|
| `oic-insurance-acts` v0.3 (tuning set and 50 unseen items) | reviewed by an LLM, not a native speaker |
| `th-native-general` v0.1, return leg | unreviewed; its English is machine translation |
| `jlt-insurance-acts` v0.1, `fleurs-vi-en` v0.1 | unreviewed |
| Thai pack `th.v3` | self-reviewed by the owner |

\* significant.
