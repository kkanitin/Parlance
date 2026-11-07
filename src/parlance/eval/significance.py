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
difference. Every comparison starts a fresh RNG from the configured seed, so a
result never depends on which other modes are in the run.
"""

from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from typing import Any, Literal

import numpy as np
import numpy.typing as npt
from pydantic import BaseModel
from sacrebleu.metrics.chrf import CHRF

from parlance.eval.runner import ItemResult

MetricName = Literal["chrf", "term_accuracy"]
Stats = npt.NDArray[np.int64]
Score = Callable[[Stats], float]

DEFAULT_SEED = 20261107


@dataclass(frozen=True)
class SignificanceConfig:
    """Resampling settings; recorded in the run manifest."""

    bootstrap_resamples: int = 1000
    seed: int = DEFAULT_SEED
    confidence: float = 0.95

    def __post_init__(self) -> None:
        if self.bootstrap_resamples < 1:
            raise ValueError("bootstrap_resamples must be at least 1")
        if not 0 < self.confidence < 1:
            raise ValueError("confidence must be between 0 and 1")

    def to_manifest(self) -> dict[str, Any]:
        return {"method": "paired bootstrap over items (percentile interval)", **asdict(self)}


class Comparison(BaseModel):
    """One metric difference: `mode` minus `baseline` on the items both translated."""

    pair: str
    mode: str
    baseline: str
    metric: MetricName
    n_paired: int
    delta: float
    ci_low: float
    ci_high: float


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
    pair: str,
    mode: str,
    baseline: str,
    config: SignificanceConfig,
) -> list[Comparison]:
    """chrF and term accuracy differences for one (pair, mode, baseline).

    A metric is left out when there is nothing to pair (no shared successful
    items, or no labelled terms on them).
    """
    comparisons = []
    statistics = paired_statistics(paired_results(results, pair, mode, baseline))
    for metric, (stats_mode, stats_base, score) in statistics.items():
        low, high = bootstrap_interval(stats_mode, stats_base, score, config)
        comparisons.append(
            Comparison(
                pair=pair,
                mode=mode,
                baseline=baseline,
                metric=metric,
                n_paired=len(stats_mode),
                delta=score(stats_mode.sum(axis=0)) - score(stats_base.sum(axis=0)),
                ci_low=low,
                ci_high=high,
            )
        )
    return comparisons
