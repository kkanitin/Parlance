"""Confidence score and needs-review flag per segment (PAR-66).

Combines the segment's risk signals (PAR-64) and the optional quality estimate (PAR-65):

- **Hard rules** always flag, with confidence 0: a missed glossary term, a forbidden
  variant, a number, amount, ID or date that differs from the source (PAR-160), a
  segment warning (numbering lost, transcription distrusted) and a
  document-level extra-text warning (the output is much longer than the source or adds
  markdown; it cannot be tied to one segment, so every segment is flagged).
- **Otherwise** confidence is the quality estimate (0..1) or, without one,
  `NO_SIGNAL_CONFIDENCE`. A translation memory match only raises it: a close approved
  precedent makes the segment safer, but having none says nothing about the
  translation. The segment needs review when confidence is below the threshold.

So with neither the quality estimate nor translation memory, every segment needs review
at the default threshold: without a signal there is no reason to skip one.
"""

from collections.abc import Collection, Sequence

from pydantic import BaseModel, Field

from parlance.fact_check import FactIssue, FactReport
from parlance.models import SegmentSignals
from parlance.pipeline.output_check import EXTRA_TEXT_WARNINGS

DEFAULT_REVIEW_THRESHOLD = 0.7
# Confidence of a segment with no graded signal (no quality estimate, no memory match).
NO_SIGNAL_CONFIDENCE = 0.5
NO_SIGNAL_REASON = "no quality signal"


class SegmentAssessment(BaseModel):
    """The decision for one segment and why."""

    confidence: float = Field(ge=0.0, le=1.0)
    needs_review: bool
    reasons: list[str] = Field(default_factory=list)


def _fact_counts(issue: FactIssue, document_facts: FactReport | None) -> bool:
    """Whether a segment's fact issue stands once the whole document is considered.

    A missing or extra fact counts only if the document-level check reports the same
    value missing or extra: the output may have moved it to a neighbouring segment. A
    currency or calendar issue is about how the segment itself writes the fact.
    """
    if document_facts is None or issue.kind not in ("missing", "extra"):
        return True
    return any(
        other.kind == issue.kind and other.fact.values == issue.fact.values
        for other in document_facts.issues
    )


def hard_rule_reasons(
    signal: SegmentSignals,
    document_warnings: Sequence[str] = (),
    document_missed: Collection[str] | None = None,
    document_facts: FactReport | None = None,
) -> list[str]:
    """Reasons that flag a segment whatever its confidence.

    With ``document_missed`` (the document-level post-check's missed terms), a term
    missed in this segment counts only if the whole translation misses it too: a
    sentence split differently in the output can put the approved term in a
    neighbouring segment, which is not an error. ``document_facts`` (the whole
    source's fact check against the whole output) does the same for facts.
    """
    reasons: list[str] = []
    if signal.terms is not None:
        reasons += [
            f"missed term {term_id}"
            for term_id in signal.terms.missed
            if document_missed is None or term_id in document_missed
        ]
        reasons += [f"forbidden variant for {term_id}" for term_id in signal.terms.forbidden_used]
    if signal.facts is not None:
        reasons += [
            issue.message for issue in signal.facts.issues if _fact_counts(issue, document_facts)
        ]
    reasons += signal.warnings
    reasons += [w for w in document_warnings if w in EXTRA_TEXT_WARNINGS]
    return reasons


def graded_confidence(signal: SegmentSignals) -> float:
    """The quality estimate (or `NO_SIGNAL_CONFIDENCE`), raised by a memory match."""
    base = NO_SIGNAL_CONFIDENCE if signal.quality_score is None else signal.quality_score
    return max(base, signal.memory_best_score or 0.0)


def assess(
    signal: SegmentSignals,
    document_warnings: Sequence[str] = (),
    threshold: float = DEFAULT_REVIEW_THRESHOLD,
    document_missed: Collection[str] | None = None,
    document_facts: FactReport | None = None,
) -> SegmentAssessment:
    """Confidence, needs-review flag and reasons for one segment."""
    hard = hard_rule_reasons(signal, document_warnings, document_missed, document_facts)
    if hard:
        return SegmentAssessment(confidence=0.0, needs_review=True, reasons=hard)
    confidence = graded_confidence(signal)
    if confidence >= threshold:
        return SegmentAssessment(confidence=confidence, needs_review=False)
    return SegmentAssessment(
        confidence=confidence, needs_review=True, reasons=[_low_reason(signal)]
    )


def _low_reason(signal: SegmentSignals) -> str:
    """Why a segment without a hard rule is below the threshold."""
    if signal.quality_score is not None and signal.quality_score >= (signal.memory_best_score or 0):
        reason = f"low quality estimate {signal.quality_score:.2f}"
        return f"{reason}: {signal.quality_reason}" if signal.quality_reason else reason
    if signal.memory_best_score:
        return f"best memory match only {signal.memory_best_score:.2f}"
    return NO_SIGNAL_REASON
