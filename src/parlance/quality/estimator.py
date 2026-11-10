"""Reference-free quality estimate per segment (PAR-65).

An estimator scores (source, translation) pairs without a reference translation, so it
can run on live traffic. It is off by default; the pipeline calls it only when one is
configured (`Settings.quality_estimate`).
"""

from collections.abc import Sequence
from typing import Protocol

from pydantic import BaseModel, Field

from parlance.models import Usage
from parlance.profiles import LanguageProfile


class SegmentQuality(BaseModel):
    """One pair's estimate: 0..1 (1 = safe to publish) and a short reason."""

    score: float = Field(ge=0.0, le=1.0)
    reason: str = ""


class QualityEstimate(BaseModel):
    """Estimates for a batch of pairs, in input order (None = no estimate for that pair)."""

    scores: list[SegmentQuality | None]
    model: str
    usage: Usage
    template_id: str | None = None  # the judge prompt, for an LLM judge
    warnings: list[str] = Field(default_factory=list)


class QualityEstimator(Protocol):
    """Scores translations without a reference."""

    name: str

    def estimate(
        self,
        pairs: Sequence[tuple[str, str]],
        source: LanguageProfile,
        target: LanguageProfile,
        source_locale: str,
        target_locale: str,
    ) -> QualityEstimate:
        """One estimate per (source, translation) pair, in order."""
        ...
