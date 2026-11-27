"""Hand-built scorecards for tests of the scorecard model, storage and API (PAR-189)."""

from parlance.config import DEFAULT_SCORING_WEIGHTS
from parlance.models import Usage
from parlance.scoring.models import (
    DocumentScorecard,
    GateEvidence,
    GateResult,
    LayerScore,
    ScoredError,
    SegmentScore,
)

# Customer text in the response-only fields; storage must never contain it.
SECRET_SPAN = "นายสมชาย ใจดี เลขที่กรมธรรม์ POL-2026-0042"
SECRET_EXPLANATION = "explains SECRET-EXPLANATION-TEXT"


def sample_scorecard() -> DocumentScorecard:
    """A scorecard with every kind of field filled, one failed gate and one MQM error."""
    gate_error = ScoredError(
        segment_index=0, layer="gate", category="facts", severity="critical", span=SECRET_SPAN
    )
    mqm_error = ScoredError(
        segment_index=1,
        layer="mqm",
        category="fluency",
        subtype="translationese",
        severity="minor",
        span=SECRET_SPAN,
        explanation=SECRET_EXPLANATION,
    )
    facts = GateResult(
        gate="facts",
        passed=False,
        evidence=[GateEvidence(kind="missing", segment_index=0, text=SECRET_SPAN)],
    )
    passed = [
        GateResult(gate=name, passed=True) for name in ("negation", "identifiers", "omission")
    ]
    no_format = GateResult(gate="format", passed=None, reason="not checked")
    segments = [
        SegmentScore(
            index=0,
            source_indices=[0],
            target_indices=[0],
            source_words=12,
            gates=[facts],
            terminology=LayerScore.of(100.0),
            metric=LayerScore.of(61.5),
            mqm=LayerScore.of(100.0),
            translationese_count=0,
            errors=[gate_error],
            overall=LayerScore.of(0.0),
        ),
        SegmentScore(
            index=1,
            source_indices=[1, 2],
            target_indices=[1],
            source_words=20,
            terminology=LayerScore.missing("no glossary term in this segment"),
            metric=LayerScore.of(70.0),
            mqm=LayerScore.of(95.0),
            translationese_count=1,
            errors=[mqm_error],
            overall=LayerScore.of(88.57),
        ),
    ]
    return DocumentScorecard(
        source_lang="th",
        target_lang="en",
        domain="insurance",
        has_reference=True,
        source_words=32,
        segments=segments,
        gates=[facts, *passed, no_format],
        terminology=LayerScore.of(100.0),
        terminology_adherence=LayerScore.of(100.0),
        terminology_consistency=LayerScore.missing("no glossary term in two or more segments"),
        metric=LayerScore.of(66.0),
        metric_name="comet:Unbabel/wmt22-comet-da",
        chrf=LayerScore.of(58.2),
        comet=LayerScore.of(66.0),
        comet_model="Unbabel/wmt22-comet-da",
        mqm=LayerScore.of(96.9),
        translationese_count=1,
        dropped_annotations=1,
        critic_model="anthropic/claude-opus-5-5",
        critique_template="critique.v2@00000000",
        errors=[gate_error, mqm_error],
        overall=LayerScore.of(0.0),
        capped=True,
        weights=dict(DEFAULT_SCORING_WEIGHTS),
        critical_cap=0.0,
        usage=Usage(input_tokens=300, output_tokens=120, cost_usd=0.012, pricing="provider"),
        warnings=["critique: 1 annotation(s) dropped"],
    )
