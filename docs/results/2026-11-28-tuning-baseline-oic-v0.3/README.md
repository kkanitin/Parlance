# Tuning baseline on the v0.3 tuning set (PAR-204)

Where quality tuning (PAR-198) starts. Google, DeepL, a plain LLM and current Parlance
(`full`) are scored with the translation scorecard (ADR 0014) on the tuning set. Each
target is set against the scorecard field that measures it. The targets were committed
to [`docs/results.md`](../../results.md#tuning-baseline-google-deepl-plain-llm-and-parlance-on-the-tuning-set)
before this run (commit `6669c39`, which is the git sha in the manifest).

> The v0.3 references were reviewed by an LLM, not a native speaker (PAR-21, PAR-200),
> and the set is **statute text only** (Thai insurance acts). The L4 numbers come from
> an LLM critic that has not been calibrated against a human reviewer yet (PAR-205).
> Read them as provisional. With 50 items per direction, one item is about 2 points.
>
> **Calibrated later (PAR-205, 2026-12-19): Advisory.** Read L4 differences as a hint only ([result](../2026-12-06-judge-calibration-oic-v0.3/README.md#result)).

## Setup

- **Test set:** `oic-insurance-acts@0.3` tuning set (`test_set.tuning.jsonl`, sha256
  `dd5caa26…`): 100 items, 50 en→th and 50 th→en, drawn from M with seed 20261127
  (PAR-199). The held-out set was **not** run.
- **Glossary:** glossary v2, `data/public/v0.3/glossary.csv`, 57 terms. The file's
  sha256 is `d5554804…`. Loaded in both directions it is 114 terms, and the manifest's
  `glossary_sha256` (`7cbd9167…`) is a content hash over those loaded terms.
- **Translation memory:** `data/public/v0.3/translation_memory.csv`, hashing embedder,
  limit 3, min score 0.5.
- **Variants:**

  | Variant | What it is |
  |---|---|
  | `google` | Google Cloud Translation v2 (NMT) |
  | `deepl` | DeepL API, `quality_optimized`, free endpoint |
  | `plain` | Sonnet 5.5, no context |
  | `full` | Sonnet 5.5 with domain, glossary, register, context and translation memory, prompt `translate.v1@8efe4b52` |

- **Scoring:** `eval-score` with these settings:
  - L1 gates.
  - L2 adherence against glossary v2, on the 45 items per direction where glossary v2
    finds a term in the source.

    **Correction (PAR-207):** this was first written as "on the v0.3 source-rule
    labels". The scorer re-matches the glossary instead and ignores the labels. Measured
    on the labels, `full` scores 97.6 en→th
    ([round 2](../2026-12-06-tuning-r2-oic-v0.3/README.md), PAR-225).

    **Re-scored after PAR-225:** the scorer now uses the labels. The L2 adherence below
    is from the old scorer. Re-scored, `full` gets 100.0 en→th and 99.5 th→en, and
    `plain` gets 95.1 en→th. The table for every variant is in
    [round 2](../2026-12-06-tuning-r2-oic-v0.3/README.md#re-scored-after-the-scorer-fix-par-225).
  - L3 COMET `Unbabel/wmt22-comet-da` with the reference, ×100.
  - L4 MQM from an Opus 5.5 critic (`critique.v2`), run **3 times per item and averaged**.
  - Overall weights 0.5 MQM, 0.3 terminology, 0.2 metric.
  - MQM error rates per 500 English-side words: 2,565 words en→th and 2,987 th→en.
- **Recorded:** in Postgres (`experiments record`, one experiment per variant) and in
  the manifest. The run's eval used concurrency 8, with 50 rate-limit retries and no
  errors.
- **Spend:** about $14 in all:
  - translation: $0.59 for the LLM and $0.57 for Google;
  - the critic: $11.88;
  - a 4-item smoke run beforehand: $0.95.

  DeepL was on the free plan, so it cost nothing. Its $0.72 in `summary.md` is
  characters × the configured Pro price.

Reproduce:

```bash
uv run --extra comet parlance eval --set data/public/v0.3/test_set.tuning.jsonl \
  --modes google,deepl,plain,full --glossary-csv data/public/v0.3/glossary.csv \
  --memory-file data/public/v0.3/translation_memory.csv --concurrency 8
uv run --extra comet parlance eval-score runs/<id> --judge-repeats 3 --concurrency 6
uv run --extra comet parlance eval-compare runs/<id> runs/<id> --variant-a plain --variant-b full
uv run parlance experiments record runs/<id>
```

## Scorecard

| Pair | Variant | L1 failed | Adherence | Consistency | COMET | MQM | Major /500w | Minor /500w | Overall |
|---|---|---|---|---|---|---|---|---|---|
| en→th | google | 3 | 80.5 | 48.0 | 89.0 | 82.7 | 7.34 | 12.22 | 78.5 |
| en→th | deepl | 0 | 76.4 | 48.0 | 89.5 | 83.1 | 8.51 | 17.61 | 82.1 |
| en→th | plain | 0 | 87.7 | 80.0 | 92.0 | 91.1 | 3.05 | 4.55 | 89.5 |
| en→th | **full** | 0 | 92.7 | 96.0 | 92.5 | 95.1 | 1.75 | 3.51 | 93.3 |
| th→en | google | 1 | 79.3 | 60.0 | 85.6 | 89.7 | 4.46 | 15.01 | 84.6 |
| th→en | deepl | 1 | 73.9 | 48.6 | 85.5 | 88.0 | 4.52 | 14.84 | 81.5 |
| th→en | plain | 1 | 78.7 | 60.0 | 87.0 | 96.9 | 1.06 | 3.35 | 87.8 |
| th→en | **full** | 1 | 95.7 | 100.0 | 87.4 | 97.4 | 0.78 | 8.54 | 93.0 |

L1 failed counts items out of 50. Every failure is in the facts gate. Consistency is the
share of terms that repeat within the 50 tuning items of a direction and are rendered one
way each time. It covers those items only, not the whole statute.

**How much the judge varies.** Across the 3 critic calls, the mean per-item standard
deviation of MQM is 0.8–1.4 points for the LLM variants and 1.5–2.5 for Google and DeepL.
Overall varies by 0.4–1.2.

## Targets per direction (Parlance `full`)

Gap is `full` minus the target. A negative gap on adherence, consistency or COMET is a
shortfall; a positive gap on error rates is a shortfall.

### en→th

| Target | Starting | Stretch | google | deepl | plain | **full** | Gap to starting | Met |
|---|---|---|---|---|---|---|---|---|
| L1 failed items | 0 | 0, every version | 3 | 0 | 0 | **0** | 0 | yes |
| L2 adherence | ≥ 95% | ≥ 99% | 80.5 | 76.4 | 87.7 | **92.7** | −2.3 | no |
| L2 consistency | ≥ 95% | ~100% | 48.0 | 48.0 | 80.0 | **96.0** | +1.0 | yes (stretch no) |
| MQM major /500w | ≤ 1.0 | ≤ 0.5 | 7.34 | 8.51 | 3.05 | **1.75** | +0.75 | no |
| MQM minor /500w | ≤ 5 | — | 12.22 | 17.61 | 4.55 | **3.51** | −1.49 | yes |
| COMET | ≥ best external (89.5) | > plain + 3 (95.0) | 89.0 | 89.5 | 92.0 | **92.5** | +3.0 | yes (stretch no) |
| Overall | rises vs previous | — | 78.5 | 82.1 | 89.5 | **93.3** | first record | — |

### th→en

| Target | Starting | Stretch | google | deepl | plain | **full** | Gap to starting | Met |
|---|---|---|---|---|---|---|---|---|
| L1 failed items | 0 | 0, every version | 1 | 1 | 1 | **1** | +1 | no (see below) |
| L2 adherence | ≥ 95% | ≥ 99% | 79.3 | 73.9 | 78.7 | **95.7** | +0.7 | yes (stretch no) |
| L2 consistency | ≥ 95% | ~100% | 60.0 | 48.6 | 60.0 | **100.0** | +5.0 | yes (stretch yes) |
| MQM major /500w | ≤ 1.0 | ≤ 0.5 | 4.46 | 4.52 | 1.06 | **0.78** | −0.22 | yes (stretch no) |
| MQM minor /500w | ≤ 5 | — | 15.01 | 14.84 | 3.35 | **8.54** | +3.54 | no |
| COMET | ≥ best external (85.6) | > plain + 3 (90.0) | 85.6 | 85.5 | 87.0 | **87.4** | +1.8 | yes (stretch no) |
| Overall | rises vs previous | — | 84.6 | 81.5 | 87.8 | **93.0** | first record | — |

The COMET stretch shown is the one set before the run. After the run it was restated:
`full` above `plain` with a 95% paired interval that excludes 0, in both directions
([target revisit](../../results.md#tuning-baseline-google-deepl-plain-llm-and-parlance-on-the-tuning-set)).
`full` does not meet the restated stretch either: [−0.2, +1.1] en→th and [−0.1, +1.0]
th→en.

The reviewer-acceptance target ("no edits needed", ~80%) is measured by PAR-205, not here. It was measured later on this run's `full`: 60% en→th (self-review) and 50% th→en (LLM-graded) ([PAR-205](../2026-12-06-judge-calibration-oic-v0.3/README.md#result)).

## Paired differences

`eval-compare` pairs `full` against each baseline on the same 50 items per direction
(`compare-<baseline>-full.json`). Δ is `full` minus the baseline, with a 95% paired
bootstrap interval. `*` means p < 0.05, and "noise" means |Δ| < 3 points.

| Pair | Baseline | Δ adherence | Δ COMET | Δ MQM | Δ major /500w | Δ minor /500w | Δ overall |
|---|---|---|---|---|---|---|---|
| en→th | google | +12.2 * | +3.5 [+2.3, +4.8] * | +12.4 * | −5.59 * | −8.71 * | +14.9 * |
| en→th | deepl | +16.3 * | +2.9 [+1.9, +4.0] (noise) | +11.9 * | −6.76 * | −14.10 * | +11.2 * |
| en→th | plain | +5.0 * | +0.5 [−0.2, +1.1] (noise) | +4.0 * | −1.30 | −1.04 | +3.8 * |
| th→en | google | +16.4 * | +1.8 [+1.1, +2.5] (noise) | +7.7 * | −3.68 * | −6.47 * | +8.4 * |
| th→en | deepl | +21.8 * | +1.9 [+0.8, +3.1] (noise) | +9.5 * | −3.74 * | −6.31 * | +11.5 * |
| th→en | plain | +17.1 * | +0.4 [−0.1, +1.0] (noise) | +0.5 (noise) | −0.28 | **+5.19 *** | +5.2 * |

## Reading the baseline

- **Parlance is significantly better than both external systems on terminology, MQM
  and overall, in both directions.** It scores +12 to +22 adherence points, makes 3.7
  to 6.8 fewer major errors per 500 words, and is +8 to +15 overall.
  - **COMET is higher too,** by 1.8 to 3.5 points, with every interval above 0.
    `eval-compare` still marks three of those four as "noise", because its 3-point flag
    is coarse for COMET (see the target revisit in `docs/results.md`).
  - **L1 is tied** into English: one failed item each.

  On this set, the glossary and context matter more than raw fluency.
- **Against the plain LLM, the gain is terminology.** Context lifts adherence by +5
  (en→th) and +17 (th→en), and consistency by +16 and +40. COMET does not move
  (+0.4, +0.5, both within their intervals).
- **Into English, `full` makes more minor errors than `plain`.** It makes 8.54 minor
  errors per 500 words against 3.35, and the difference is significant. It is the only
  layer where context hurts. The likely cause is wording the glossary forces where a
  freer English rendering reads better, but that is a hypothesis for the later rounds.
  Round 3 (PAR-208) takes up minor errors.
- **The th→en L1 failure looks like a gate false positive for `plain` and `full`.** The
  same item, `life-act-s124-th-en`, fails the facts gate in deepl, plain and full. Its
  source date is BE 2510, and the reference writes "2510 (1967)".
  - DeepL wrote "April 14, 2510" without marking the era. That is a real error.
  - `plain` wrote "14 April 2510 B.E. (1967)" and `full` wrote "14 April 2510 B.E.".
  - The unconverted-date check reads both as a BE year left unconverted. It does not
    read the "B.E." marker as saying which calendar the year is in.

  PAR-206 confirms this and reports it to the scoring epic; it does not change the gate.
  If it is a false positive, `full` meets L1 in both directions.
- **Google has 3 en→th facts failures**: `life-act-s01`, `-s86` and `-s115-i02`. It has
  one th→en: `life-act-s118`. Ids only; the outputs are in the git-ignored run folder.
- **The MQM critical errors the critic found** are averaged over the 3 repeats. Over
  50 items, `full` has 0 (en→th) and 0.33 (th→en). `plain` has 0.67 and 2.0, DeepL 3.67
  and 4.0, and Google 5.67 and 2.67.

## What this means for the rounds

| Round | Story | Gap to close |
|---|---|---|
| 1 | PAR-206 | th→en L1: likely a gate false positive. Confirm and report it, and check en→th stays at 0. |
| 2 | PAR-207 | en→th adherence: 92.7 against ≥ 95, 2.3 points short. th→en adherence and both consistency targets are met. |
| 3 | PAR-208 | en→th major errors: 1.75 against ≤ 1.0 per 500 words. th→en minor errors: 8.54 against ≤ 5. |

## Files

- `manifest.json`, `summary.md` and `comparisons.json`: the eval run. The comparisons
  inside one run are chrF and term accuracy.
- `scorecard.json` and `scorecards.jsonl`: the scorecard configuration and summaries,
  and one row per item and variant. They hold scores only, no text.
- `compare-google-full.json`, `compare-deepl-full.json` and `compare-plain-full.json`:
  `eval-compare` output, `full` minus each baseline.
