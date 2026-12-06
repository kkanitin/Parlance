"""Scorecard schemas and scoring settings (PAR-189)."""

import pytest
from pydantic import BaseModel, ValidationError

from parlance.config import Settings
from parlance.scoring.models import (
    DocumentScorecard,
    GateResult,
    InlineTerm,
    LayerScore,
    ScoreResponse,
    ScoringRequest,
    SegmentScore,
)
from tests.scoring_samples import sample_scorecard


def _request() -> ScoringRequest:
    return ScoringRequest(
        source_text="ผู้เอาประกันภัยต้องชำระเบี้ยประกันภัย",
        translation_text="The insured must pay the premium.",
        reference_text="The insured shall pay the premium.",
        source_lang="th",
        target_lang="en",
        glossary=[InlineTerm(source_term="ผู้เอาประกันภัย", target_term="insured")],
    )


@pytest.mark.parametrize(
    "model",
    [
        _request(),
        sample_scorecard(),
        sample_scorecard().segments[1],
        ScoreResponse(id=7, scorecard=sample_scorecard()),
    ],
    ids=["request", "document", "segment", "response"],
)
def test_schemas_round_trip_through_json(model: BaseModel) -> None:
    again = type(model).model_validate_json(model.model_dump_json())
    assert again == model


def test_a_layer_that_did_not_run_is_none_with_a_reason_never_zero() -> None:
    missing = LayerScore.missing("no reference and no comet extra")
    assert missing.score is None
    assert missing.reason
    with pytest.raises(ValidationError):
        LayerScore()  # neither a score nor a reason
    with pytest.raises(ValidationError):
        LayerScore(score=0.0, reason="both")
    with pytest.raises(ValidationError):
        LayerScore(score=101.0)


def test_a_gate_that_did_not_run_needs_a_reason() -> None:
    assert GateResult(gate="format", passed=None, reason="not checked").passed is None
    with pytest.raises(ValidationError):
        GateResult(gate="format", passed=None)


def test_every_layer_of_a_segment_is_required() -> None:
    fields = SegmentScore.model_fields
    for name in ("terminology", "metric", "mqm", "overall"):
        assert fields[name].is_required(), name
    for name in ("terminology", "metric", "mqm", "overall", "chrf", "comet"):
        assert DocumentScorecard.model_fields[name].is_required(), name


def test_request_defaults_and_limits() -> None:
    request = ScoringRequest(
        source_text="a", translation_text="b", source_lang="en", target_lang="th"
    )
    assert request.domain == "insurance"
    assert request.reference_text is None
    assert request.glossary is None
    assert (
        ScoringRequest(
            source_text="a", translation_text="b", source_lang="en", target_lang="th", domain=""
        ).domain
        is None
    )
    with pytest.raises(ValidationError):
        ScoringRequest(source_text="", translation_text="b", source_lang="en", target_lang="th")
    with pytest.raises(ValidationError):
        ScoringRequest(
            source_text="a",
            translation_text="b",
            source_lang="en",
            target_lang="th",
            domain="d" * 65,
        )
    with pytest.raises(ValidationError):
        ScoringRequest(source_text="a", translation_text="b", source_lang="en;", target_lang="th")
    assert request.expected_terms is None  # no labels: the glossary is matched
    with pytest.raises(ValidationError, match="expected_terms"):
        ScoringRequest(
            source_text="a",
            translation_text="b",
            source_lang="en",
            target_lang="th",
            glossary=[InlineTerm(source_term="a", target_term="b")],
            expected_terms=["inline-1"],
        )


def test_scoring_config_defaults_are_pinned() -> None:
    settings = Settings(_env_file=None)
    assert settings.scoring_weights == {"mqm": 0.5, "terminology": 0.3, "metric": 0.2}
    assert settings.scoring_critical_cap == 0.0
    assert settings.mqm_severity_weights == {"minor": 1.0, "major": 5.0, "critical": 25.0}
    assert settings.scoring_terminology_weights == {"adherence": 0.7, "consistency": 0.3}


def test_defaults_are_copies() -> None:
    first = Settings(_env_file=None)
    first.scoring_weights["mqm"] = 0.0
    assert Settings(_env_file=None).scoring_weights["mqm"] == 0.5


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("scoring_weights", {"mqm": 1.0, "terminology": 1.0}),
        ("scoring_weights", {"mqm": 1.0, "terminology": 1.0, "metric": 1.0, "bleu": 1.0}),
        ("scoring_weights", {"mqm": -1.0, "terminology": 1.0, "metric": 1.0}),
        ("scoring_weights", {"mqm": 0.0, "terminology": 0.0, "metric": 0.0}),
        ("mqm_severity_weights", {"minor": 1.0, "major": 5.0}),
        ("scoring_terminology_weights", {"adherence": 1.0}),
    ],
)
def test_weights_need_their_fixed_keys_and_a_positive_sum(
    field: str, value: dict[str, float]
) -> None:
    with pytest.raises(ValidationError):
        Settings.model_validate({field: value})


def test_weights_come_from_the_environment_as_json(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "PARLANCE_SCORING_WEIGHTS", '{"mqm": 0.6, "terminology": 0.2, "metric": 0.2}'
    )
    settings = Settings(_env_file=None)
    assert settings.scoring_weights == {"mqm": 0.6, "terminology": 0.2, "metric": 0.2}
