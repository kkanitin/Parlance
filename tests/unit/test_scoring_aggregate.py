"""Aggregation: layers per segment, roll-up to the document, critical cap (PAR-195)."""

import json

import pytest

from parlance.config import (
    DEFAULT_MQM_SEVERITY_WEIGHTS,
    DEFAULT_SCORING_WEIGHTS,
    DEFAULT_TERMINOLOGY_WEIGHTS,
)
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import Usage
from parlance.pipeline.runner import ModelCallError
from parlance.scoring.aggregate import NO_LAYER, document_overall, segment_overall, weighted_mean
from parlance.scoring.models import GateResult, LayerScore, ScoringRequest
from parlance.scoring.mqm import NO_CRITIC
from parlance.scoring.scorer import CRITIQUE_CALL_FAILED_WARNING
from parlance.scoring.scorer import Scorer as _Scorer
from parlance.translators.base import ChatCompletion
from tests.scoring_fakes import build_scorer, fake_metrics
from tests.scoring_fixtures import pair

W = DEFAULT_SCORING_WEIGHTS
PASSED = [GateResult(gate="facts", passed=True)]
FAILED = [GateResult(gate="facts", passed=False)]


def _layers(
    mqm: float | None, terminology: float | None, metric: float | None
) -> dict[str, LayerScore]:
    def layer(value: float | None) -> LayerScore:
        return LayerScore.missing("did not run") if value is None else LayerScore.of(value)

    return {"mqm": layer(mqm), "terminology": layer(terminology), "metric": layer(metric)}


def test_all_layers_present() -> None:
    score, capped = segment_overall(_layers(90.0, 80.0, 70.0), PASSED, W, 0.0)
    assert score.score == pytest.approx(0.5 * 90 + 0.3 * 80 + 0.2 * 70)
    assert not capped


@pytest.mark.parametrize(
    ("layers", "expected"),
    [
        ((None, 80.0, 70.0), (0.3 * 80 + 0.2 * 70) / 0.5),
        ((90.0, None, 70.0), (0.5 * 90 + 0.2 * 70) / 0.7),
        ((90.0, 80.0, None), (0.5 * 90 + 0.3 * 80) / 0.8),
    ],
    ids=["no-mqm", "no-terminology", "no-metric"],
)
def test_a_missing_layer_spreads_its_weight_in_proportion(
    layers: tuple[float | None, float | None, float | None], expected: float
) -> None:
    score, _ = segment_overall(_layers(*layers), PASSED, W, 0.0)
    assert score.score == pytest.approx(expected)


def test_all_layers_missing_is_none() -> None:
    score, capped = segment_overall(_layers(None, None, None), PASSED, W, 0.0)
    assert score.score is None
    assert score.reason == NO_LAYER
    assert not capped
    document, _ = document_overall([(score, 10)], PASSED, 0.0)
    assert document.score is None


def test_a_failed_critical_gate_caps_the_score() -> None:
    score, capped = segment_overall(_layers(90.0, 80.0, 70.0), FAILED, W, 0.0)
    assert score.score == 0.0
    assert capped
    lower, _ = segment_overall(_layers(10.0, 10.0, 10.0), FAILED, W, 40.0)
    assert lower.score == 10.0  # already below the cap
    none, capped = segment_overall(_layers(None, None, None), FAILED, W, 0.0)
    assert none.score == 0.0
    assert capped


def test_document_is_the_word_weighted_mean_then_capped() -> None:
    segments = [
        (LayerScore.of(100.0), 30),
        (LayerScore.of(50.0), 10),
        (LayerScore.missing("x"), 99),
    ]
    document, capped = document_overall(segments, PASSED, 0.0)
    assert document.score == pytest.approx((100 * 30 + 50 * 10) / 40)
    assert not capped
    document, capped = document_overall(segments, FAILED, 0.0)
    assert document.score == 0.0
    assert capped


def test_weighted_mean_of_nothing_is_none() -> None:
    assert weighted_mean({"mqm": None}, W) is None


def _request(pair_id: str, reference: str | None = None) -> ScoringRequest:
    fixture = pair(pair_id)
    return ScoringRequest(
        source_text=fixture["source"],
        translation_text=fixture["translation"],
        reference_text=reference,
        source_lang=fixture["source_lang"],
        target_lang=fixture["target_lang"],
        domain=None,
    )


def test_scorer_combines_every_layer_for_a_clean_pair() -> None:
    card = build_scorer().score(_request("gates-clean-th-en"))
    assert all(gate.passed for gate in card.gates)
    assert not card.capped
    assert card.mqm.score == 100.0
    assert card.metric.score == 80.0  # fake COMET-QE (no reference)
    assert card.metric_name == "comet-qe:fake/comet-qe"
    assert card.terminology.reason  # no domain, no glossary
    assert card.overall.score == pytest.approx((0.5 * 100 + 0.2 * 80) / 0.7)
    assert card.critique_template is not None
    assert card.critique_template.startswith("critique.v2@")
    assert card.usage.cost_usd == 0.003
    assert len(card.segments) == 2
    assert sum(s.source_words for s in card.segments) == card.source_words


def test_scorer_caps_a_document_with_a_failed_gate() -> None:
    card = build_scorer().score(_request("gates-changed-amount-th-en"))
    assert card.capped
    assert card.overall.score == 0.0
    facts = card.gate("facts")
    assert facts is not None
    assert facts.passed is False
    gate_errors = [e for e in card.errors if e.layer == "gate"]
    assert {(e.category, e.subtype, e.severity) for e in gate_errors} == {
        ("facts", "missing amount", "critical"),
        ("facts", "extra amount", "critical"),
    }
    assert card.segments[0].overall.score == 0.0
    assert card.segments[1].overall.score is not None
    assert card.segments[1].overall.score > 0


def test_scorer_uses_chrf_and_comet_with_a_reference() -> None:
    fixture = pair("gates-clean-th-en")
    card = build_scorer().score(_request("gates-clean-th-en", reference=fixture["translation"]))
    assert card.has_reference
    assert card.chrf.score == pytest.approx(100.0)
    assert card.metric_name == "comet:fake/comet"


def test_without_a_critic_mqm_is_none() -> None:
    scorer = _Scorer(
        glossary=InMemoryGlossaryRepository(),
        critic=None,
        metrics=fake_metrics(),
        weights=W,
        severity_weights=DEFAULT_MQM_SEVERITY_WEIGHTS,
        terminology_weights=DEFAULT_TERMINOLOGY_WEIGHTS,
        critical_cap=0.0,
    )
    card = scorer.score(_request("gates-clean-th-en"))
    assert card.mqm.reason == NO_CRITIC
    assert card.overall.score == 80.0  # the metric alone


class _BrokenChat:
    name = "fake/broken"

    def __init__(self, status_code: int | None = None) -> None:
        self.status_code = status_code

    def complete(self, system: str, user: str) -> ChatCompletion:
        error = RuntimeError("provider said no")
        if self.status_code is not None:
            error.status_code = self.status_code  # type: ignore[attr-defined]
        raise error


def test_a_failed_critic_call_leaves_mqm_none_with_a_warning() -> None:
    scorer = build_scorer(critic_model=_BrokenChat())  # type: ignore[arg-type]
    card = scorer.score(_request("gates-clean-th-en"))
    assert card.mqm.score is None
    assert CRITIQUE_CALL_FAILED_WARNING.format(error="RuntimeError") in card.warnings
    assert card.usage == Usage()


def test_a_rate_limited_critic_call_is_raised() -> None:
    scorer = build_scorer(critic_model=_BrokenChat(status_code=429))  # type: ignore[arg-type]
    with pytest.raises(ModelCallError):
        scorer.score(_request("gates-clean-th-en"))


def test_mqm_errors_reach_the_scorecard() -> None:
    error = {
        "span": "the company will pay",
        "category": "style",
        "severity": "minor",
        "subtype": "translationese",
        "explanation": "literal",
    }
    answer = json.dumps({"segments": [{"n": 1, "errors": [error]}, {"n": 2, "errors": []}]})
    card = build_scorer(answer).score(_request("gates-clean-th-en"))
    assert card.translationese_count == 1
    assert [s.translationese_count for s in card.segments] == [1, 0]
    mqm_errors = [e for e in card.errors if e.layer == "mqm"]
    assert [(e.segment_index, e.category, e.subtype) for e in mqm_errors] == [
        (0, "style", "translationese")
    ]
    assert card.mqm.score is not None
    assert card.mqm.score < 100
