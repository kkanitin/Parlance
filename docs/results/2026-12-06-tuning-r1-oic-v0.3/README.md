# Tuning round 1: critical gate failures on the v0.3 tuning set (PAR-206)

Round 1 of quality tuning (PAR-198) targets L1 critical gate failures: 0 per direction
for Parlance `full` on the tuning set, in two runs in a row, with no L2 or composite drop
beyond noise.

> The v0.3 references were reviewed by an LLM, not a native speaker (PAR-21, PAR-200),
> and the set is **statute text only** (Thai insurance acts). The L4 numbers come from
> an LLM critic that has not been calibrated against a human reviewer yet (PAR-205).
> With 50 items per direction, one item is about 2 points.
>
> **Calibrated later (PAR-205, 2026-12-19): Advisory.** Read L4 differences as a hint only ([result](../2026-12-06-judge-calibration-oic-v0.3/README.md#result)).

## Result

**No prompt, context or segmentation change was needed.** `full` has no real L1 failure.
The only one, in th→en, is a false positive of the facts gate. It is reported as PAR-224
under the scoring epic, and the gate is not changed here.

| Run | Pair | L1 failed (as the gate counts) | Without the PAR-224 false positive |
|---|---|---|---|
| 1: PAR-204 baseline, `20261128T030631Z` | en→th | 0 | 0 |
| 1: PAR-204 baseline, `20261128T030631Z` | th→en | 1 (`life-act-s124`) | **0** |
| 2: this re-run, `20261206T030225Z` | en→th | 0 | 0 |
| 2: this re-run, `20261206T030225Z` | th→en | 1 (`life-act-s124`) | **0** |

Run 2 changes nothing from run 1. It uses the same configuration on the same items: the
v0.3 tuning set, glossary v2, the v0.3 translation memory, Sonnet 5.5 at temperature 0,
and prompt `translate.v1@8efe4b52`. The only changes since the baseline commit are to
docs and results.

Counting this way (the baseline as run 1, plus one re-run) was agreed before the run.

## The false positive

On `life-act-s124-th-en`, the source date is `๑๔ เมษายน ๒๕๑๐`: BE 2510, 14 April 1967.
`full` writes "14 April 2510 B.E." in both runs, which is correct. The facts gate's
unconverted-date check fails it, and it fails **the reference itself**
("14 April 2510 (1967)") in the same way:

| English date | Gate |
|---|---|
| `14 April 2510 (1967)`: the reference | fails |
| `14 April 2510 B.E.`: `full`, both runs | fails |
| `14 April 2510 B.E. (1967)`: `plain` in the baseline | fails |
| `April 14, 2510`: DeepL in the baseline, no era given | fails (a real error) |
| `14 April B.E. 2510` | passes |
| `April 14, 1967` | passes |

**Cause.** The English date patterns in `profiles/en.py` accept an era marker only
**before** the year. With "2510 B.E.", the trailing "B.E." isn't read, so the year gets
two readings: BE 2510 and CE 2510. The source date has only one reading, so the check
reports the year as left unconverted. A Common Era year in brackets after it, "(1967)",
isn't read either.

The same date parsing feeds the fact check and the needs-review flag. PAR-224 records
the fix and the checks it needs.

The other th→en BE date in the tuning set, `life-act-s118`, is written
"B.E. 2510 (1967)" by `full` and passes.

## No drop beyond noise

`eval-compare` pairs run 2 with run 1 on the same 50 items per direction
(`compare-baseline-r1-full.json`). Δ is run 2 minus run 1, with a 95% paired bootstrap
interval. None of the differences is significant (every p ≥ 0.098).

| Pair | Δ adherence | Δ consistency | Δ COMET | Δ MQM | Δ major /500w | Δ minor /500w | Δ overall |
|---|---|---|---|---|---|---|---|
| en→th | −0.2 [−0.6, +0.0] | +0.0 | −0.7 [−1.6, +0.0] | −0.5 [−2.5, +1.2] | +0.06 [−1.10, +1.08] | −0.00 | −0.4 [−1.9, +0.8] |
| th→en | +0.0 | +0.0 | −0.3 [−0.9, +0.1] | −0.4 [−1.3, +0.5] | +0.39 [−0.23, +1.20] | −1.00 [−2.14, +0.14] | −0.2 [−0.7, +0.3] |

Scorecard of run 2:

| Pair | L1 failed | Adherence | Consistency | COMET | MQM | Major /500w | Minor /500w | Overall |
|---|---|---|---|---|---|---|---|---|
| en→th | 0 | 92.5 | 96.0 | 91.8 | 94.5 | 1.82 | 3.51 | 93.0 |
| th→en | 1 (false positive) | 95.7 | 100.0 | 87.0 | 97.1 | 1.17 | 7.53 | 92.8 |

**How much the judge varies.** Across the 3 critic calls, the mean per-item standard
deviation of MQM is 1.5 (en→th) and 0.7 (th→en). For overall it is 0.8 and 0.3.

## What it means for the later rounds

- **The targets that `full` misses haven't changed.** en→th adherence is 92.5 against
  ≥ 95 (round 2, PAR-207). en→th major errors are 1.82 against ≤ 1.0, and th→en minor
  errors are 7.53 against ≤ 5 (round 3, PAR-208).
- **th→en major errors move across the target with the run alone.** They are 0.78 in
  run 1 and 1.17 in run 2, against a target of ≤ 1.0. The difference is not significant
  ([−0.23, +1.20]). Round 3 should judge that target over more than one run.

## Setup

- **Test set:** `oic-insurance-acts@0.3` tuning set (`test_set.tuning.jsonl`, sha256
  `dd5caa26…`), 100 items, 50 per direction. The held-out set was **not** run.
- **Run 2:** `full` only, on git `c45c0b5`, with concurrency 8. There were no errors
  and no rate-limit retries.
- **Scoring:** `eval-score` with the baseline's settings:
  - L1 gates.
  - L2 against glossary v2 on the v0.3 labels.
  - L3 COMET `Unbabel/wmt22-comet-da`.
  - L4 MQM from an Opus 5.5 critic (`critique.v2@675b0386`), run 3 times per item.
  - Weights 0.5 / 0.3 / 0.2.
- **Recorded:** in Postgres (`experiments record`), as `20261206T030225Z:full`.
- **Spend:** about $2.66: $0.37 for translation and $2.29 for the critic.

Reproduce:

```bash
uv run --extra comet parlance eval --set data/public/v0.3/test_set.tuning.jsonl \
  --modes full --glossary-csv data/public/v0.3/glossary.csv \
  --memory-file data/public/v0.3/translation_memory.csv --concurrency 8
uv run --extra comet parlance eval-score runs/<id> --judge-repeats 3 --concurrency 6
uv run --extra comet parlance eval-compare runs/20261128T030631Z runs/<id> --variant full
uv run parlance experiments record runs/<id>
```

## Experiments

There was one experiment: the unchanged re-run. No change was tried, because the only
failure was the gate's.

## Files

- **The eval run:** `manifest.json`, `summary.md` and `comparisons.json`.
- **The scorecard:** `scorecard.json` and `scorecards.jsonl`. They hold scores only, no
  text.
- **The paired comparison:** `compare-baseline-r1-full.json`, the `eval-compare`
  output of run 2 minus run 1.
- **Not committed:** the outputs are in the git-ignored run folder
  `runs/20261206T030225Z`.
