"""Paired statistics for mode-vs-baseline comparisons.

A difference between two modes is only reported on items both modes translated
successfully (paired). For each metric we keep per-item sufficient statistics,
so a resample recomputes the corpus-level score from summed statistics instead
of averaging sentence scores:

- chrF: sacrebleu's character n-gram match statistics (the same numbers
  ``CHRF().corpus_score`` sums internally).
- Term accuracy: (hits, expected) per item, in percentage points. Only items
  with at least one labelled term take part, since the others carry no signal.

Paired bootstrap resampling over items gives the confidence interval of the
difference; a paired approximate randomization test (as in sacrebleu's
``--paired-ar``) gives its two-sided p-value. Every comparison starts a fresh
RNG from the configured seed, so a result never depends on which other modes
are in the run.

Several comparisons in one table (for example an ablation run) are corrected
with Holm's method within each family: the same table, language pair and
metric. ``significant`` uses the adjusted p-value (ADR 0006).
"""

from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from typing import Any, Literal, NamedTuple

import numpy as np
import numpy.typing as npt
from pydantic import BaseModel
from sacrebleu.metrics.chrf import CHRF

from parlance.eval.runner import ItemResult

MetricName = Literal["chrf", "term_accuracy"]
# Integer counts (chrF, term hits) or float scores (scorecard layers, PAR-202).
Stats = npt.NDArray[np.int64] | npt.NDArray[np.float64]
Score = Callable[[Stats], float]

DEFAULT_SEED = 20261107
# Differences smaller than this count as ties in the randomization test, so two
# identical systems get p = 1 despite floating-point noise.
_TIE_TOLERANCE = 1e-9


@dataclass(frozen=True)
class SignificanceConfig:
    """Resampling settings; recorded in the run manifest."""

    bootstrap_resamples: int = 1000
    permutation_trials: int = 10000
    seed: int = DEFAULT_SEED
    confidence: float = 0.95
    alpha: float = 0.05

    def __post_init__(self) -> None:
        if self.bootstrap_resamples < 1:
            raise ValueError("bootstrap_resamples must be at least 1")
        if self.permutation_trials < 1:
            raise ValueError("permutation_trials must be at least 1")
        if not 0 < self.confidence < 1:
            raise ValueError("confidence must be between 0 and 1")
        if not 0 < self.alpha < 1:
            raise ValueError("alpha must be between 0 and 1")

    def to_manifest(self) -> dict[str, Any]:
        return {
            "interval": "paired bootstrap over items, percentile interval",
            "score_interval": "bootstrap over one mode's items, percentile interval",
            "test": "paired approximate randomization, two-sided",
            "correction": "Holm, within each table, language pair and metric",
            **asdict(self),
        }


class ComparisonRequest(NamedTuple):
    """`mode` vs `baseline` for one pair; `table` groups comparisons for correction."""

    table: str
    pair: str
    mode: str
    baseline: str


class Comparison(BaseModel):
    """One metric difference: `mode` minus `baseline` on the items both translated.

    `p_adjusted` is Holm-corrected within (table, pair, metric); `significant`
    is `p_adjusted < alpha`.
    """

    table: str
    pair: str
    mode: str
    baseline: str
    metric: MetricName
    n_paired: int
    delta: float
    ci_low: float
    ci_high: float
    p_value: float
    p_adjusted: float
    significant: bool


def paired_results(
    results: Sequence[ItemResult], pair: str, mode: str, baseline: str
) -> list[tuple[ItemResult, ItemResult]]:
    """(mode result, baseline result) for every item of `pair` both modes translated."""

    def ok(r: ItemResult) -> bool:
        return r.pair == pair and r.hypothesis is not None and r.result is not None

    base = {r.item_id: r for r in results if r.mode == baseline and ok(r)}
    return [(r, base[r.item_id]) for r in results if r.mode == mode and ok(r) and r.item_id in base]


def chrf_statistics(hypotheses: Sequence[str], references: Sequence[str]) -> Stats:
    """Per-item chrF sufficient statistics, shape (items, statistics)."""
    stats = CHRF()._extract_corpus_statistics(list(hypotheses), [list(references)])
    return np.asarray(stats, dtype=np.int64).reshape(len(hypotheses), -1)


def chrf_from_statistics(summed: Stats) -> float:
    """Corpus chrF (0-100) from statistics summed over items."""
    return float(CHRF()._compute_score_from_stats(summed.tolist()).score)


def term_statistics(results: Sequence[ItemResult]) -> Stats:
    """Per-item (hits, expected terms), shape (items, 2)."""
    rows = [
        (len(r.expected_terms.hit), len(r.expected_terms.hit) + len(r.expected_terms.missed))
        for r in results
    ]
    return np.asarray(rows, dtype=np.int64).reshape(len(rows), 2)


def term_accuracy_from_statistics(summed: Stats) -> float:
    """Micro-averaged term accuracy in percent; the caller ensures expected > 0."""
    return 100 * float(summed[0]) / float(summed[1])


def _difference(stats_mode: Stats, stats_base: Stats, score: Score) -> float:
    return score(stats_mode.sum(axis=0)) - score(stats_base.sum(axis=0))


def bootstrap_interval(
    stats_mode: Stats, stats_base: Stats, score: Score, config: SignificanceConfig
) -> tuple[float, float]:
    """Percentile interval of score(mode) - score(baseline) under paired resampling.

    Both sides use the same resampled items. Resamples are drawn as per-item
    counts, so each resample's statistics are one matrix product.
    """
    n = len(stats_mode)
    rng = np.random.default_rng(config.seed)
    counts = rng.multinomial(n, np.full(n, 1 / n), size=config.bootstrap_resamples)
    sums_mode, sums_base = counts @ stats_mode, counts @ stats_base
    deltas = np.array([score(m) - score(b) for m, b in zip(sums_mode, sums_base, strict=True)])
    tail = 100 * (1 - config.confidence) / 2
    low, high = np.percentile(deltas, [tail, 100 - tail])
    return float(low), float(high)


def score_interval(stats: Stats, score: Score, config: SignificanceConfig) -> tuple[float, float]:
    """Percentile interval of one mode's corpus score under bootstrap resampling of its items.

    The same resampling as `bootstrap_interval`, on one side only (PAR-109): the
    uncertainty of an absolute score such as chrF 62.4, not of a difference.
    """
    n = len(stats)
    rng = np.random.default_rng(config.seed)
    counts = rng.multinomial(n, np.full(n, 1 / n), size=config.bootstrap_resamples)
    scores = np.array([score(summed) for summed in counts @ stats])
    tail = 100 * (1 - config.confidence) / 2
    low, high = np.percentile(scores, [tail, 100 - tail])
    return float(low), float(high)


class ScoreInterval(BaseModel):
    """One mode's absolute score on one language pair, with its bootstrap interval."""

    pair: str
    mode: str
    metric: MetricName
    n: int  # items scored (term accuracy: items with labelled terms)
    score: float
    ci_low: float
    ci_high: float


def score_intervals(
    results: Sequence[ItemResult], config: SignificanceConfig
) -> list[ScoreInterval]:
    """chrF and term accuracy with intervals for every (pair, mode), on its successful items."""
    groups: dict[tuple[str, str], list[ItemResult]] = defaultdict(list)
    for r in results:
        if r.hypothesis is not None and r.result is not None:
            groups[(r.pair, r.mode)].append(r)
    intervals = []
    for (pair, mode), ok in sorted(groups.items()):
        metrics: list[tuple[MetricName, Stats, Score]] = [
            (
                "chrf",
                chrf_statistics([r.hypothesis or "" for r in ok], [r.reference for r in ok]),
                chrf_from_statistics,
            )
        ]
        terms = term_statistics(ok)
        labelled = terms[terms[:, 1] > 0]
        if len(labelled):
            metrics.append(("term_accuracy", labelled, term_accuracy_from_statistics))
        for metric, stats, score in metrics:
            low, high = score_interval(stats, score, config)
            intervals.append(
                ScoreInterval(
                    pair=pair,
                    mode=mode,
                    metric=metric,
                    n=len(stats),
                    score=score(stats.sum(axis=0)),
                    ci_low=low,
                    ci_high=high,
                )
            )
    return intervals


def randomization_p_value(
    stats_mode: Stats, stats_base: Stats, score: Score, config: SignificanceConfig
) -> float:
    """Two-sided paired approximate randomization test.

    Each trial swaps the two systems' outputs on a random subset of the items;
    p is the share of trials (with the +1 correction) whose absolute score
    difference is at least the observed one. Ties count as extreme, so two
    identical systems get p = 1.
    """
    observed = abs(_difference(stats_mode, stats_base, score))
    rng = np.random.default_rng(config.seed)
    swap = rng.integers(2, size=(config.permutation_trials, len(stats_mode))).astype(np.int64)
    keep = 1 - swap
    sums_a = keep @ stats_mode + swap @ stats_base
    sums_b = swap @ stats_mode + keep @ stats_base
    differences = np.array([abs(score(a) - score(b)) for a, b in zip(sums_a, sums_b, strict=True)])
    extreme = int(np.sum(differences >= observed - _TIE_TOLERANCE))
    return (extreme + 1) / (config.permutation_trials + 1)


def holm(p_values: Sequence[float]) -> list[float]:
    """Holm step-down adjusted p-values, in the input order."""
    m = len(p_values)
    adjusted = [0.0] * m
    running = 0.0
    for rank, i in enumerate(sorted(range(m), key=lambda i: p_values[i])):
        running = max(running, min(1.0, (m - rank) * p_values[i]))
        adjusted[i] = running
    return adjusted


def paired_statistics(
    pairs: Sequence[tuple[ItemResult, ItemResult]],
) -> dict[MetricName, tuple[Stats, Stats, Score]]:
    """Per metric: (mode statistics, baseline statistics, score from summed statistics).

    Term accuracy keeps only items with labelled terms, and is left out when
    there are none.
    """
    if not pairs:
        return {}
    references = [m.reference for m, _ in pairs]
    metrics: dict[MetricName, tuple[Stats, Stats, Score]] = {
        "chrf": (
            chrf_statistics([m.hypothesis or "" for m, _ in pairs], references),
            chrf_statistics([b.hypothesis or "" for _, b in pairs], references),
            chrf_from_statistics,
        )
    }
    terms_mode = term_statistics([m for m, _ in pairs])
    terms_base = term_statistics([b for _, b in pairs])
    labelled = terms_base[:, 1] > 0
    if labelled.any():
        metrics["term_accuracy"] = (
            terms_mode[labelled],
            terms_base[labelled],
            term_accuracy_from_statistics,
        )
    return metrics


def compare(
    results: Sequence[ItemResult],
    request: ComparisonRequest,
    config: SignificanceConfig,
) -> list[Comparison]:
    """chrF and term accuracy differences for one request, without correction.

    A metric is left out when there is nothing to pair (no shared successful
    items, or no labelled terms on them). Use `compare_all` for corrected
    p-values.
    """
    comparisons = []
    pairs = paired_results(results, request.pair, request.mode, request.baseline)
    for metric, (stats_mode, stats_base, score) in paired_statistics(pairs).items():
        low, high = bootstrap_interval(stats_mode, stats_base, score, config)
        p_value = randomization_p_value(stats_mode, stats_base, score, config)
        comparisons.append(
            Comparison(
                **request._asdict(),
                metric=metric,
                n_paired=len(stats_mode),
                delta=_difference(stats_mode, stats_base, score),
                ci_low=low,
                ci_high=high,
                p_value=p_value,
                p_adjusted=p_value,
                significant=p_value < config.alpha,
            )
        )
    return comparisons


def compare_all(
    results: Sequence[ItemResult],
    requests: Sequence[ComparisonRequest],
    config: SignificanceConfig,
) -> list[Comparison]:
    """Every request's comparisons, Holm-corrected within (table, pair, metric)."""
    comparisons = [c for request in requests for c in compare(results, request, config)]
    families: dict[tuple[str, str, str], list[int]] = defaultdict(list)
    for index, c in enumerate(comparisons):
        families[(c.table, c.pair, c.metric)].append(index)
    for members in families.values():
        adjusted = holm([comparisons[i].p_value for i in members])
        for i, p_adjusted in zip(members, adjusted, strict=True):
            comparisons[i] = comparisons[i].model_copy(
                update={"p_adjusted": p_adjusted, "significant": p_adjusted < config.alpha}
            )
    return comparisons
