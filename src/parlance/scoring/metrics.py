"""L3 automatic metrics (PAR-193): chrF, COMET and reference-free COMET-QE.

- **chrF** (sacrebleu, `translation_metrics.chrf`) whenever there is a reference: sentence chrF
  per scoring unit, corpus chrF per document. No BLEU: Thai has no word spaces.
- **COMET** `Unbabel/wmt22-comet-da` with a reference; **COMET-QE**
  `Unbabel/wmt20-comet-qe-da` (Apache-2.0) without one. Not CometKiwi: it is CC BY-NC-SA
  (non-commercial) and gated (PAR-65). Both need the optional `comet` extra (torch), are
  imported lazily and loaded once per process; the core install stays torch-free.
  Scores are 0-1 (wmt22) or unbounded (wmt20-QE), so they are x 100 and clamped to 0-100.
  The document score is the mean of the unit scores (COMET's system score).

The scorecard's metric layer is COMET/COMET-QE when it ran, else chrF (with a reference),
else None with a reason. Reference-based metrics favour literal output: a more natural
translation can score lower here, so L3 alone is not a fluency measure.

Every metric is a `QualityMetric`, so a separate GPU worker can replace the in-process
COMET later without touching the scorer.
"""

import importlib.util
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from parlance.config import Settings
from parlance.scoring.models import LayerScore
from parlance.translation_metrics import chrf, comet_predict

NO_REFERENCE = "no reference translation"
NO_COMET = "no comet extra (uv sync --extra comet)"
COMET_OFF = "COMET is off (PARLANCE_SCORING_COMET=false)"
NO_METRIC = "no reference, and {reason}"
COMET_FAILED = "COMET failed: {error}"
COMET_FAILED_WARNING = "COMET failed; the metric layer uses chrF where it can"


class QualityMetric(Protocol):
    """An automatic metric: 0-100 per segment and for the whole document."""

    name: str  # recorded on the scorecard, e.g. "chrf" or "comet:Unbabel/wmt22-comet-da"
    needs_reference: bool

    def segments(
        self,
        sources: Sequence[str],
        hypotheses: Sequence[str],
        references: Sequence[str] | None,
    ) -> list[float]: ...

    def document(
        self,
        sources: Sequence[str],
        hypotheses: Sequence[str],
        references: Sequence[str] | None,
    ) -> float: ...


class ChrfMetric:
    """chrF: sentence-level per segment, corpus-level per document."""

    name = "chrf"
    needs_reference = True

    def segments(
        self,
        sources: Sequence[str],
        hypotheses: Sequence[str],
        references: Sequence[str] | None,
    ) -> list[float]:
        refs = _required(references)
        return [chrf([h], [r]) for h, r in zip(hypotheses, refs, strict=True)]

    def document(
        self,
        sources: Sequence[str],
        hypotheses: Sequence[str],
        references: Sequence[str] | None,
    ) -> float:
        return chrf(hypotheses, _required(references))


class CometMetric:
    """A COMET model in this process (`comet` extra), reference-based or not."""

    def __init__(self, model_name: str, *, needs_reference: bool) -> None:
        self.model_name = model_name
        self.needs_reference = needs_reference
        self.name = f"{'comet' if needs_reference else 'comet-qe'}:{model_name}"

    def segments(
        self,
        sources: Sequence[str],
        hypotheses: Sequence[str],
        references: Sequence[str] | None,
    ) -> list[float]:
        if self.needs_reference:
            refs = _required(references)
            data = [
                {"src": s, "mt": h, "ref": r}
                for s, h, r in zip(sources, hypotheses, refs, strict=True)
            ]
        else:
            data = [{"src": s, "mt": h} for s, h in zip(sources, hypotheses, strict=True)]
        return [scaled(score) for score in comet_predict(self.model_name, data)]

    def document(
        self,
        sources: Sequence[str],
        hypotheses: Sequence[str],
        references: Sequence[str] | None,
    ) -> float:
        scores = self.segments(sources, hypotheses, references)
        return sum(scores) / len(scores)


def scaled(score: float) -> float:
    """A COMET score (about 0-1) on the scorecard's 0-100 scale, clamped."""
    return min(100.0, max(0.0, 100.0 * score))


@dataclass(frozen=True)
class Metrics:
    """The metrics a scorer uses; ``comet``/``comet_qe`` are None without the extra."""

    chrf: QualityMetric
    comet: QualityMetric | None
    comet_qe: QualityMetric | None
    comet_reason: str = NO_COMET  # why COMET is not available, when it is not


def comet_installed() -> bool:
    return importlib.util.find_spec("comet") is not None


def build_metrics(settings: Settings) -> Metrics:
    """chrF always; COMET and COMET-QE when the `comet` extra is installed and on."""
    if not settings.scoring_comet:
        return Metrics(chrf=ChrfMetric(), comet=None, comet_qe=None, comet_reason=COMET_OFF)
    if not comet_installed():
        return Metrics(chrf=ChrfMetric(), comet=None, comet_qe=None)
    return Metrics(
        chrf=ChrfMetric(),
        comet=CometMetric(settings.scoring_comet_model, needs_reference=True),
        comet_qe=CometMetric(settings.scoring_comet_qe_model, needs_reference=False),
    )


@dataclass(frozen=True)
class MetricScores:
    """The metric layer of a scorecard."""

    units: list[LayerScore]  # the metric the overall score uses, per unit
    document: LayerScore
    name: str | None
    chrf: LayerScore
    comet: LayerScore
    comet_model: str | None
    warnings: list[str]


def score_metrics(
    metrics: Metrics,
    sources: Sequence[str],
    hypotheses: Sequence[str],
    references: Sequence[str] | None,
) -> MetricScores:
    """Score each unit (source, translation, reference) and the document."""
    warnings: list[str] = []
    if references is not None:
        unit_chrf = [
            LayerScore.of(s) for s in metrics.chrf.segments(sources, hypotheses, references)
        ]
        document_chrf = LayerScore.of(metrics.chrf.document(sources, hypotheses, references))
    else:
        unit_chrf = [LayerScore.missing(NO_REFERENCE) for _ in sources]
        document_chrf = LayerScore.missing(NO_REFERENCE)
    comet = metrics.comet if references is not None else metrics.comet_qe
    unit_comet: list[LayerScore] | None = None
    document_comet = LayerScore.missing(metrics.comet_reason)
    if comet is not None:
        try:
            scores = comet.segments(sources, hypotheses, references)
        except Exception as exc:  # download, model or torch failure: keep chrF
            warnings.append(COMET_FAILED_WARNING)
            document_comet = LayerScore.missing(COMET_FAILED.format(error=type(exc).__name__))
        else:
            unit_comet = [LayerScore.of(score) for score in scores]
            document_comet = LayerScore.of(sum(scores) / len(scores) if scores else 0.0)
    if unit_comet is not None and comet is not None:
        units, document, name = unit_comet, document_comet, comet.name
    elif references is not None:
        units, document, name = unit_chrf, document_chrf, metrics.chrf.name
    else:
        reason = NO_METRIC.format(reason=document_comet.reason)
        units = [LayerScore.missing(reason) for _ in sources]
        document, name = LayerScore.missing(reason), None
    return MetricScores(
        units=units,
        document=document,
        name=name,
        chrf=document_chrf,
        comet=document_comet,
        comet_model=getattr(comet, "model_name", None) if unit_comet is not None else None,
        warnings=warnings,
    )


def _required(references: Sequence[str] | None) -> Sequence[str]:
    if references is None:
        raise ValueError("this metric needs a reference")
    return references
