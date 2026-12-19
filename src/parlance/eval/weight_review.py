"""Review the composite score's default weights against reviewer ratings (PAR-210).

The overall score of a segment is a weighted mean of its layers (`scoring.aggregate`,
PAR-195). This module recomputes that score under a few alternative weightings for the
segments of a judge calibration sample (PAR-205). It then compares each against the
reviewer's ratings:

- Spearman's rho with the reviewer's MQM, with a bootstrap interval;
- the paired difference from the default weighting, with its interval;
- the AUC of accepted against rejected segments.

Only the weights change. The aggregation rule, the proportional spreading of a missing
layer's weight and the cap on a failed gate are the scorer's own
(`aggregate.segment_overall`). They are applied to the item's layers: the scorer
computes them per scoring unit and averages over the item by words, but
`scorecards.jsonl` keeps only item-level layers. For an item with one unit the result is
the scorer's overall; for an item with several units it can differ by a few points.

Layers come from a scored run (`scorecards.jsonl`). L1 gates and L2 terminology can come
from a re-scored copy (`eval-score --no-critic`), so that a scorer fix that touches only
those layers is applied. L3 and L4 always come from the run as judged.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import cast

import numpy as np

from parlance.eval.judge_calibration import (
    CONFIDENCE,
    CalibrationSample,
    SegmentGrade,
    check_grades,
    reviewer_mqm,
    spearman,
)
from parlance.eval.scorecard import ItemScores
from parlance.scoring.aggregate import segment_overall
from parlance.scoring.models import LAYER_NAMES, GateName, GateResult, LayerScore

DEFAULT_WEIGHTING = "default"
# Fixed before computing (docs/results/2026-12-19-weight-review-oic-v0.3/README.md).
WEIGHTINGS: dict[str, dict[str, float]] = {
    "default": {"mqm": 0.5, "terminology": 0.3, "metric": 0.2},
    "equal": {"mqm": 1 / 3, "terminology": 1 / 3, "metric": 1 / 3},
    "mqm_heavy": {"mqm": 0.7, "terminology": 0.2, "metric": 0.1},
    "mqm_only": {"mqm": 1.0, "terminology": 0.0, "metric": 0.0},
    "terminology_heavy": {"mqm": 0.3, "terminology": 0.5, "metric": 0.2},
    "metric_heavy": {"mqm": 0.3, "terminology": 0.2, "metric": 0.5},
    "no_judge": {"mqm": 0.0, "terminology": 0.6, "metric": 0.4},
}
DECIDING_SCOPE = "en->th"  # the reviewer-graded direction; th->en was graded by an LLM
MIN_RHO_GAIN = 0.15
NOT_RUN = "not in the scorecard"


class WeightReviewError(ValueError):
    """The scorecards don't cover the sample's segments."""


@dataclass(frozen=True)
class SegmentLayers:
    """One sampled segment's layers, and what the reviewer said of it."""

    segment: str
    pair: str
    failed_gates: tuple[str, ...]
    mqm: float | None
    terminology: float | None
    metric: float | None
    reviewer_mqm: float
    accept: bool


def segment_layers(
    sample: CalibrationSample,
    grades: Sequence[SegmentGrade],
    judged: Sequence[ItemScores],
    rescored: Sequence[ItemScores] | None = None,
) -> list[SegmentLayers]:
    """Each segment's layers: L3 and L4 from ``judged``, L1 and L2 from ``rescored`` if given.

    The grades must be this sample's (`check_grades`, which raises `CalibrationError`), and
    every sampled segment must have a scored row in each scorecard: an unscored row has no
    gates, so its segment would lose its cap. Segments whose translation has no words (no
    reviewer MQM) are left out.
    """
    check_grades(sample, grades)
    by_grade = {grade.segment: grade for grade in grades}
    judged_rows = {(row.item_id, row.variant): row for row in judged}
    gate_rows = {
        (row.item_id, row.variant): row for row in (judged if rescored is None else rescored)
    }
    layers: list[SegmentLayers] = []
    for segment in sample.segments:
        key = (segment.item_id, segment.variant)
        grade = by_grade[segment.segment]
        if key not in judged_rows or key not in gate_rows:
            raise WeightReviewError(f"{segment.segment}: {' '.join(key)} is not in the scorecards")
        row, gates = judged_rows[key], gate_rows[key]
        for which, scores in (("run", row), ("re-scored copy", gates)):
            if not scores.scored:
                raise WeightReviewError(
                    f"{segment.segment}: {' '.join(key)} is not scored in the {which}"
                    f" ({scores.reason or 'no reason given'})"
                )
        score = reviewer_mqm(grade, segment.target_words, sample.mqm_severity_weights)
        if score is None:
            continue
        layers.append(
            SegmentLayers(
                segment=segment.segment,
                pair=segment.pair,
                failed_gates=tuple(gates.failed_gates),
                mqm=row.mqm,
                terminology=gates.terminology,
                metric=row.metric,
                reviewer_mqm=score,
                accept=grade.accept,
            )
        )
    return layers


def composite(layers: SegmentLayers, weights: Mapping[str, float], cap: float) -> float | None:
    """The item's overall score under ``weights``, by the scorer's rule on its item-level layers."""
    values = {"mqm": layers.mqm, "terminology": layers.terminology, "metric": layers.metric}
    scores: dict[str, LayerScore] = {}
    for name in LAYER_NAMES:
        value = values[name]
        scores[name] = LayerScore.missing(NOT_RUN) if value is None else LayerScore.of(value)
    gates = [GateResult(gate=cast(GateName, gate), passed=False) for gate in layers.failed_gates]
    overall, _ = segment_overall(scores, gates, weights, cap)
    return overall.score


def auc(scores: Sequence[float], accepted: Sequence[bool]) -> float | None:
    """The chance that a random accepted segment scores above a random rejected one.

    Ties count as half. None when either group is empty.
    """
    yes = [score for score, ok in zip(scores, accepted, strict=True) if ok]
    no = [score for score, ok in zip(scores, accepted, strict=True) if not ok]
    if not yes or not no:
        return None
    wins = sum(1.0 if a > b else 0.5 if a == b else 0.0 for a in yes for b in no)
    return wins / (len(yes) * len(no))


@dataclass(frozen=True)
class WeightingResult:
    weights: dict[str, float]
    spearman: float | None
    spearman_interval: tuple[float, float] | None
    gain: float | None  # rho minus the default's rho
    gain_interval: tuple[float, float] | None  # paired bootstrap
    auc: float | None


@dataclass(frozen=True)
class ScopeReview:
    segments: int
    accepted: int
    weightings: dict[str, WeightingResult]


@dataclass(frozen=True)
class WeightReview:
    reviewers: dict[str, str]
    deciding_scope: str
    min_rho_gain: float
    scopes: dict[str, ScopeReview]  # "all" and each direction
    decision: str  # the weighting to use: the default unless one clearly does better


def _percentile_interval(values: Sequence[float], resamples: int) -> tuple[float, float] | None:
    if len(values) < resamples / 2:
        return None
    tail = (1 - CONFIDENCE) / 2 * 100
    low, high = np.percentile(values, [tail, 100 - tail])
    return float(low), float(high)


def _scope_review(
    layers: Sequence[SegmentLayers],
    weightings: Mapping[str, Mapping[str, float]],
    cap: float,
    *,
    seed: int,
    resamples: int,
) -> ScopeReview:
    reviewer = [segment.reviewer_mqm for segment in layers]
    accepted = [segment.accept for segment in layers]
    composites: dict[str, list[float]] = {}
    for name, weights in weightings.items():
        values = [composite(segment, weights, cap) for segment in layers]
        if any(value is None for value in values):
            raise WeightReviewError(f"{name}: a segment has no layer at all")
        composites[name] = [value for value in values if value is not None]
    rng = np.random.default_rng(seed)
    n = len(layers)
    boot: dict[str, list[float]] = {name: [] for name in weightings}
    gains: dict[str, list[float]] = {name: [] for name in weightings}
    for _ in range(resamples if n >= 3 else 0):
        index = rng.integers(0, n, n)
        sampled = [reviewer[i] for i in index]
        base = spearman([composites[DEFAULT_WEIGHTING][i] for i in index], sampled)
        for name in weightings:
            rho = spearman([composites[name][i] for i in index], sampled)
            if rho is not None:
                boot[name].append(rho)
                if base is not None:
                    gains[name].append(rho - base)
    base_rho = spearman(composites[DEFAULT_WEIGHTING], reviewer)
    results: dict[str, WeightingResult] = {}
    for name, weights in weightings.items():
        rho = spearman(composites[name], reviewer)
        results[name] = WeightingResult(
            weights=dict(weights),
            spearman=rho,
            spearman_interval=_percentile_interval(boot[name], resamples),
            gain=None if rho is None or base_rho is None else rho - base_rho,
            gain_interval=_percentile_interval(gains[name], resamples),
            auc=auc(composites[name], accepted),
        )
    return ScopeReview(segments=n, accepted=sum(accepted), weightings=results)


def decide(scope: ScopeReview, min_gain: float = MIN_RHO_GAIN) -> str:
    """The pre-registered rule: a weighting replaces the default only if its rho is at
    least ``min_gain`` higher and the paired interval of the difference excludes 0."""
    clear = {
        name: result
        for name, result in scope.weightings.items()
        if name != DEFAULT_WEIGHTING
        and result.gain is not None
        and result.gain >= min_gain
        and result.gain_interval is not None
        and result.gain_interval[0] > 0
    }
    if not clear:
        return DEFAULT_WEIGHTING
    return max(clear, key=lambda name: clear[name].spearman or 0.0)


def weight_review(
    sample: CalibrationSample,
    grades: Sequence[SegmentGrade],
    judged: Sequence[ItemScores],
    rescored: Sequence[ItemScores] | None = None,
    *,
    cap: float = 0.0,
    weightings: Mapping[str, Mapping[str, float]] = WEIGHTINGS,
    deciding_scope: str = DECIDING_SCOPE,
    resamples: int = 2000,
) -> WeightReview:
    """Each weighting against the reviewer, per direction and pooled, and the decision."""
    if DEFAULT_WEIGHTING not in weightings:
        raise WeightReviewError(f"the weightings must include {DEFAULT_WEIGHTING!r}")
    layers = segment_layers(sample, grades, judged, rescored)
    directions = sorted({segment.pair for segment in layers})
    if deciding_scope not in directions:
        raise WeightReviewError(f"no segment in the deciding scope {deciding_scope}")

    def review(subset: Sequence[SegmentLayers]) -> ScopeReview:
        return _scope_review(subset, weightings, cap, seed=sample.seed, resamples=resamples)

    scopes = {
        "all": review(layers),
        **{pair: review([s for s in layers if s.pair == pair]) for pair in directions},
    }
    return WeightReview(
        reviewers=check_grades(sample, grades),
        deciding_scope=deciding_scope,
        min_rho_gain=MIN_RHO_GAIN,
        scopes=scopes,
        decision=decide(scopes[deciding_scope]),
    )


def _number(value: float | None) -> str:
    return "–" if value is None else f"{value:.2f}"


def _signed(value: float | None) -> str:
    return "–" if value is None else f"{value:+.2f}"


def _interval(interval: tuple[float, float] | None, signed: bool = False) -> str:
    if interval is None:
        return "–"
    show = _signed if signed else _number
    return f"[{show(interval[0])}, {show(interval[1])}]"


def render_review(review: WeightReview) -> str:
    """Markdown: one table per scope, the deciding scope first, then the decision."""
    order = [review.deciding_scope] + [s for s in review.scopes if s != review.deciding_scope]
    lines = ["Reviewers:"]
    lines += [f"- {pair}: {name}" for pair, name in review.reviewers.items()]
    for scope_name in order:
        scope = review.scopes[scope_name]
        role = "deciding" if scope_name == review.deciding_scope else "supplementary"
        lines += [
            "",
            f"**{scope_name}** ({role}; {scope.segments} segments, {scope.accepted} accepted)",
            "",
            "| Weighting | MQM / term / metric | Spearman | 95% interval "
            "| vs default | 95% interval | AUC accept |",
            "|---|---|---|---|---|---|---|",
        ]
        for name, result in scope.weightings.items():
            w = result.weights
            lines.append(
                f"| {name} | {w['mqm']:.2f} / {w['terminology']:.2f} / {w['metric']:.2f} "
                f"| {_number(result.spearman)} | {_interval(result.spearman_interval)} "
                f"| {_signed(result.gain)} | {_interval(result.gain_interval, signed=True)} "
                f"| {_number(result.auc)} |"
            )
    verdict = (
        "keep the defaults"
        if review.decision == DEFAULT_WEIGHTING
        else f"change the defaults to {review.decision}"
    )
    lines += [
        "",
        f"Decision ({review.deciding_scope}, gain >= {review.min_rho_gain:.2f} "
        f"with an interval above 0): {verdict}",
    ]
    return "\n".join(lines) + "\n"
