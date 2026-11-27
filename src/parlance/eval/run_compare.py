"""Paired comparison of two scored eval runs (PAR-202): a real gain, or noise?

Significance inside one run pairs its variants (ADR 0006, PAR-168). Quality tuning changes
one thing between **separate runs** (prompt v1 vs v2, glossary v1 vs v2, another model),
so `compare_runs` pairs two runs' scorecards (`eval-score`) by item id:

- The runs must be on the same test set (dataset sha256) and the same items, or the
  comparison is refused (`RunMismatchError`).
- Per direction (never averaged together) and per scorecard layer, B minus A on the items
  both runs scored, with a paired bootstrap interval and a paired approximate
  randomization p-value, reusing `eval/significance.py` with the same seeded settings.
  Statistics per item, so a resample recomputes each run-level number exactly:

  | Metric | Per-item statistics | Run-level number |
  |---|---|---|
  | L1 failure rate | (failed, 1) | % of items with a failed gate |
  | adherence, metric, MQM, overall | (score, 1) | mean |
  | MQM major / minor per 500 words | (errors, English words) | 500 × errors ÷ words |

  Terminology consistency is measured per document, not per item, so it gets a difference
  and no test.
- A difference on a 0-100 metric smaller than the noise threshold (default 3 points) is
  marked **noise**: with ~50 items per direction one item is ~2 points, so treat it as
  real only if it repeats.

Offline: reads stored runs and makes no model calls.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from pydantic import BaseModel

from parlance.eval.scorecard import WORDS_PER_RATE, ItemScores
from parlance.eval.significance import (
    SignificanceConfig,
    Stats,
    bootstrap_interval,
    randomization_p_value,
)

DEFAULT_NOISE_POINTS = 3.0


class RunMismatchError(ValueError):
    """Two runs that cannot be paired: other test set, other items, or a missing variant."""


@dataclass(frozen=True)
class ScoredRun:
    """One variant of a scored run: what a comparison pairs."""

    label: str  # e.g. runs/20261127T101500Z:full
    dataset_sha256: str
    rows: list[ItemScores]
    consistency: Mapping[str, float | None] = field(default_factory=dict)  # by pair


class RunComparison(BaseModel):
    """One metric in one direction: B minus A on the items both scored."""

    pair: str
    metric: str
    n_paired: int
    a: float | None
    b: float | None
    delta: float | None
    ci_low: float | None = None
    ci_high: float | None = None
    p_value: float | None = None
    significant: bool | None = None
    noise: bool | None = None  # None: no noise threshold for this metric's unit


@dataclass(frozen=True)
class _Metric:
    name: str
    statistics: Callable[[ItemScores], tuple[float, float] | None]
    score: Callable[[Stats], float]
    points: bool  # a 0-100 metric, compared with the noise threshold


def _mean(summed: Stats) -> float:
    return float(summed[0]) / float(summed[1])


def _percent(summed: Stats) -> float:
    return 100 * _mean(summed)


def _per_words(summed: Stats) -> float:
    return WORDS_PER_RATE * _mean(summed)


def _value(attribute: str) -> Callable[[ItemScores], tuple[float, float] | None]:
    def statistics(row: ItemScores) -> tuple[float, float] | None:
        value = getattr(row, attribute)
        return None if value is None else (float(value), 1.0)

    return statistics


def _errors(severity: str) -> Callable[[ItemScores], tuple[float, float] | None]:
    def statistics(row: ItemScores) -> tuple[float, float] | None:
        if row.mqm is None or not row.english_words:
            return None
        return (row.mqm_errors.get(severity, 0.0), float(row.english_words))

    return statistics


METRICS: tuple[_Metric, ...] = (
    _Metric("l1_failure_rate", lambda r: (float(bool(r.failed_gates)), 1.0), _percent, True),
    _Metric("terminology_adherence", _value("terminology"), _mean, True),
    _Metric("metric", _value("metric"), _mean, True),
    _Metric("mqm", _value("mqm"), _mean, True),
    _Metric("mqm_major_per_500_words", _errors("major"), _per_words, False),
    _Metric("mqm_minor_per_500_words", _errors("minor"), _per_words, False),
    _Metric("overall", _value("overall"), _mean, True),
)


def _check_pairable(a: ScoredRun, b: ScoredRun) -> None:
    if a.dataset_sha256 != b.dataset_sha256:
        raise RunMismatchError(
            f"{a.label} and {b.label} ran on different test sets (dataset sha256 "
            f"{a.dataset_sha256[:12]} vs {b.dataset_sha256[:12]}); they cannot be paired"
        )
    ids_a, ids_b = {r.item_id for r in a.rows}, {r.item_id for r in b.rows}
    if ids_a != ids_b:
        only = sorted(ids_a ^ ids_b)
        raise RunMismatchError(
            f"{a.label} and {b.label} have different items ({len(only)} differ, e.g. "
            f"{only[:3]}); they cannot be paired"
        )


def _pairs(a: ScoredRun, b: ScoredRun) -> list[str]:
    return sorted({r.pair for r in a.rows} | {r.pair for r in b.rows})


def compare_runs(
    a: ScoredRun,
    b: ScoredRun,
    config: SignificanceConfig | None = None,
    noise: float = DEFAULT_NOISE_POINTS,
) -> list[RunComparison]:
    """B minus A per direction and metric (see the module docstring)."""
    _check_pairable(a, b)
    config = config or SignificanceConfig()
    by_id_b = {r.item_id: r for r in b.rows}
    comparisons: list[RunComparison] = []
    for pair in _pairs(a, b):
        paired = [
            (row, by_id_b[row.item_id])
            for row in a.rows
            if row.pair == pair and row.scored and by_id_b[row.item_id].scored
        ]
        comparisons += [_compare(pair, metric, paired, config, noise) for metric in METRICS]
        consistency_a, consistency_b = a.consistency.get(pair), b.consistency.get(pair)
        delta = (
            None
            if consistency_a is None or consistency_b is None
            else consistency_b - consistency_a
        )
        comparisons.append(
            RunComparison(
                pair=pair,
                metric="terminology_consistency",
                n_paired=0,
                a=consistency_a,
                b=consistency_b,
                delta=delta,
                noise=None if delta is None else abs(delta) < noise,
            )
        )
    return comparisons


def _compare(
    pair: str,
    metric: _Metric,
    paired: Sequence[tuple[ItemScores, ItemScores]],
    config: SignificanceConfig,
    noise: float,
) -> RunComparison:
    rows = [
        (item_a, item_b)
        for row_a, row_b in paired
        if (item_a := metric.statistics(row_a)) is not None
        and (item_b := metric.statistics(row_b)) is not None
    ]
    stats_a = np.asarray([s for s, _ in rows], dtype=np.float64).reshape(len(rows), 2)
    stats_b = np.asarray([s for _, s in rows], dtype=np.float64).reshape(len(rows), 2)
    if not rows or not stats_a[:, 1].sum() or not stats_b[:, 1].sum():
        return RunComparison(pair=pair, metric=metric.name, n_paired=len(rows), a=None, b=None,
                             delta=None)  # fmt: skip
    value_a, value_b = metric.score(stats_a.sum(axis=0)), metric.score(stats_b.sum(axis=0))
    delta = value_b - value_a
    low, high = bootstrap_interval(stats_b, stats_a, metric.score, config)
    p_value = randomization_p_value(stats_b, stats_a, metric.score, config)
    return RunComparison(
        pair=pair,
        metric=metric.name,
        n_paired=len(rows),
        a=value_a,
        b=value_b,
        delta=delta,
        ci_low=low,
        ci_high=high,
        p_value=p_value,
        significant=p_value < config.alpha,
        noise=abs(delta) < noise if metric.points else None,
    )


def select_variant(rows: Sequence[ItemScores], variant: str | None, label: str) -> list[ItemScores]:
    """The rows of ``variant``; with None, the run's only variant (else refused)."""
    variants = list(dict.fromkeys(r.variant for r in rows))
    if variant is None:
        if len(variants) != 1:
            raise RunMismatchError(
                f"{label} has {len(variants)} variants {variants}; choose one with --variant"
            )
        variant = variants[0]
    chosen = [r for r in rows if r.variant == variant]
    if not chosen:
        raise RunMismatchError(f"{label} has no variant {variant!r}; it has {variants}")
    return chosen


def consistency_by_pair(scorecard: Mapping[str, Any], variant: str) -> dict[str, float | None]:
    """Each direction's terminology consistency for ``variant`` from a `scorecard.json`."""
    return {
        s["pair"]: s.get("terminology_consistency")
        for s in scorecard.get("summary", [])
        if s["variant"] == variant
    }


def _number(value: float | None, digits: int = 1) -> str:
    return "–" if value is None else f"{value:.{digits}f}"


def _signed(value: float | None, digits: int = 1) -> str:
    return "–" if value is None else f"{value:+.{digits}f}"


def render_comparison(a: ScoredRun, b: ScoredRun, comparisons: Sequence[RunComparison]) -> str:
    """Markdown: one table per direction, B minus A."""
    lines = [
        f"# {b.label} vs {a.label}",
        "",
        "Δ is B minus A on the items both runs scored, with a paired bootstrap interval and "
        "a paired randomization p-value. A Δ on a 0-100 metric below the noise threshold is "
        "**noise** unless it repeats. Directions are reported apart, never averaged.",
    ]
    for pair in sorted({c.pair for c in comparisons}):
        lines += [
            "",
            f"## {pair}",
            "",
            "| Metric | N | A | B | Δ | Interval | p | |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for c in (c for c in comparisons if c.pair == pair):
            digits = 2 if "per_500" in c.metric else 1
            interval = (
                "–"
                if c.ci_low is None or c.ci_high is None
                else f"[{_signed(c.ci_low, digits)}, {_signed(c.ci_high, digits)}]"
            )
            mark = "noise" if c.noise else ("*" if c.significant else "")
            lines.append(
                f"| {c.metric} | {c.n_paired or '–'} | {_number(c.a, digits)} "
                f"| {_number(c.b, digits)} | {_signed(c.delta, digits)} | {interval} "
                f"| {'–' if c.p_value is None else f'{c.p_value:.3f}'} | {mark} |"
            )
    return "\n".join(lines)
