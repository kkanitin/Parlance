"""One overall score from the layers, with fixed rules and no tuning (PAR-195, ADR 0014).

- **Segment** (scoring unit): the weighted mean of the layers that ran, with
  `Settings.scoring_weights` (MQM 0.5, terminology 0.3, automatic metric 0.2). A layer
  that did not run (None) gives its weight to the others **in proportion**: with
  terminology missing, MQM counts 0.5 / 0.7 and the metric 0.2 / 0.7. No layer at all:
  overall None with a reason.
- **Document**: the mean of the segment scores weighted by their source words (the
  profile's tokens with a letter or digit); segments with no score are left out. The
  document's own terminology layer (micro-averaged over its terms, plus consistency) is
  reported but does not enter this mean, so consistency moves the document's L2 field
  and never the overall score.
- **Cap**: any failed critical gate caps the score at `Settings.scoring_critical_cap`
  (default 0): a segment with a failed gate, and the document when any gate failed. A
  capped score is a score even when no layer ran.
"""

from collections.abc import Mapping, Sequence

from parlance.scoring.models import LAYER_NAMES, GateResult, LayerScore

NO_LAYER = "no layer ran"


def weighted_mean(scores: Mapping[str, float | None], weights: Mapping[str, float]) -> float | None:
    """Weighted mean of the present scores; a missing one's weight is spread in proportion.

    None when no score is present. When every present score has weight 0, their plain mean.
    """
    present = {name: score for name, score in scores.items() if score is not None}
    if not present:
        return None
    total = sum(weights[name] for name in present)
    if total == 0:
        return sum(present.values()) / len(present)
    return sum(weights[name] * score for name, score in present.items()) / total


def segment_overall(
    layers: Mapping[str, LayerScore],
    gates: Sequence[GateResult],
    weights: Mapping[str, float],
    cap: float,
) -> tuple[LayerScore, bool]:
    """A segment's overall score from its layers, and whether a failed gate capped it."""
    value = weighted_mean({name: layers[name].score for name in LAYER_NAMES}, weights)
    return _capped(value, gates, cap)


def document_overall(
    segments: Sequence[tuple[LayerScore, int]],
    gates: Sequence[GateResult],
    cap: float,
) -> tuple[LayerScore, bool]:
    """The document's overall score from (segment overall, source words) pairs."""
    scored = [(score.score, words) for score, words in segments if score.score is not None]
    words = sum(w for _, w in scored)
    if not scored:
        value = None
    elif words == 0:
        value = sum(s for s, _ in scored) / len(scored)
    else:
        value = sum(s * w for s, w in scored) / words
    return _capped(value, gates, cap)


def _capped(
    value: float | None, gates: Sequence[GateResult], cap: float
) -> tuple[LayerScore, bool]:
    if any(gate.passed is False for gate in gates):
        return LayerScore.of(cap if value is None else min(value, cap)), True
    if value is None:
        return LayerScore.missing(NO_LAYER), False
    return LayerScore.of(value), False
