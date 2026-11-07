# ADR 0006 — Paired significance for eval comparisons

**Status:** accepted · 2026-11-07

## Context
`summary.md` reports each mode's difference from a baseline mode, and each
feature's contribution (`full` minus `full-minus-<feature>`). On test sets of
a few dozen items, a +1 chrF gain can be noise. A reported gain has to come
with a measure of how much it could move, and of how likely it is to be
chance.

## Decision
- **Paired comparisons only.** A difference is computed on the items that both
  modes translated successfully, for the same language pair. Errored items are
  dropped from both sides, and the number of paired items is reported.
- **Corpus-level scores per resample.** We keep per-item sufficient statistics
  (sacrebleu's chrF match counts; term hits and expected terms) and recompute
  the corpus score from their sum. We never average sentence-level chrF.
- **Confidence interval:** paired bootstrap over items, 1000 resamples by
  default, 95% percentile interval of the difference.
- **p-value:** paired approximate randomization, two-sided, 10,000 trials by
  default. This is the test behind sacrebleu's `--paired-ar`. Ties count as
  extreme, so two identical systems get p = 1.
- **Multiple comparisons:** Holm correction within each family. A family is
  the same table (difference vs `glossary`, or feature contribution), the same
  language pair and the same metric. A difference is marked significant when
  its Holm-adjusted p is below 0.05. Raw and adjusted p-values are both written
  to `comparisons.json`.
- **Determinism:** every comparison starts a fresh NumPy RNG from one seed.
  The seed is a CLI option with a fixed default and is recorded in
  `manifest.json`.

## Why
- Bootstrap and approximate randomization are the standard paired tests for
  MT metrics (Koehn 2004; Riezler and Maxwell 2005). Both work for corpus-level
  metrics that are not averages of sentence scores, which chrF is not.
- Holm controls the family-wise error rate like Bonferroni but rejects more.
  An ablation run makes five comparisons per pair and metric. Without
  correction, one of them would look significant by chance about a fifth of
  the time.
- One seed per comparison, rather than one stream for the whole run, means
  adding or removing a mode does not change the numbers for the others.

## Consequences
- sacrebleu's chrF statistics are read through its private
  `_extract_corpus_statistics` and `_compute_score_from_stats`, the same calls
  its own significance module makes. A unit test checks that the summed
  statistics reproduce `corpus_score`, so a sacrebleu change that breaks this
  fails CI.
- NumPy becomes a direct dependency. It was already installed through
  sacrebleu, and the core install stays torch-free.
- Intervals and p-values on the synthetic smoke set only show that the code
  runs. They say nothing about translation quality.
