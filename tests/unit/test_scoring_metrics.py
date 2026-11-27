"""L3 automatic metrics: chrF, COMET and COMET-QE behind one protocol (PAR-193).

Offline and torch-free: COMET is replaced by a fake `QualityMetric`.
"""

import sys
from collections.abc import Sequence

import pytest

from parlance.config import Settings
from parlance.scoring import metrics as scoring_metrics
from parlance.scoring.metrics import (
    COMET_FAILED_WARNING,
    COMET_OFF,
    NO_COMET,
    NO_REFERENCE,
    ChrfMetric,
    CometMetric,
    Metrics,
    QualityMetric,
    build_metrics,
    scaled,
    score_metrics,
)

SOURCES = ["ผู้เอาประกันภัยต้องชำระเบี้ยประกันภัย", "กรมธรรม์นี้ไม่คุ้มครองสงคราม"]
HYPOTHESES = ["The insured must pay the premium.", "This policy does not cover war."]
REFERENCES = ["The insured shall pay the premium.", "This policy does not cover war."]


class FakeComet:
    """Scores every segment 0.8 (80 on the scorecard); records what it was given."""

    def __init__(self, *, needs_reference: bool, fail: bool = False) -> None:
        self.needs_reference = needs_reference
        self.model_name = "fake/comet" if needs_reference else "fake/comet-qe"
        self.name = f"comet:{self.model_name}"
        self.fail = fail
        self.calls: list[Sequence[str] | None] = []

    def segments(
        self,
        sources: Sequence[str],
        hypotheses: Sequence[str],
        references: Sequence[str] | None,
    ) -> list[float]:
        self.calls.append(references)
        if self.fail:
            raise OSError("model download failed")
        return [80.0 for _ in hypotheses]

    def document(
        self,
        sources: Sequence[str],
        hypotheses: Sequence[str],
        references: Sequence[str] | None,
    ) -> float:
        return 80.0


def _metrics(comet: QualityMetric | None = None, qe: QualityMetric | None = None) -> Metrics:
    return Metrics(chrf=ChrfMetric(), comet=comet, comet_qe=qe)


def test_with_a_reference_comet_is_the_metric_and_chrf_is_reported() -> None:
    comet, qe = FakeComet(needs_reference=True), FakeComet(needs_reference=False)
    scores = score_metrics(_metrics(comet, qe), SOURCES, HYPOTHESES, REFERENCES)
    assert scores.document.score == 80.0
    assert [unit.score for unit in scores.units] == [80.0, 80.0]
    assert scores.name == "comet:fake/comet"
    assert scores.comet_model == "fake/comet"
    assert scores.chrf.score is not None
    assert 0 < scores.chrf.score <= 100
    assert comet.calls == [REFERENCES]
    assert qe.calls == []


def test_without_a_reference_comet_qe_is_the_metric() -> None:
    comet, qe = FakeComet(needs_reference=True), FakeComet(needs_reference=False)
    scores = score_metrics(_metrics(comet, qe), SOURCES, HYPOTHESES, None)
    assert scores.document.score == 80.0
    assert scores.comet_model == "fake/comet-qe"
    assert scores.chrf.reason == NO_REFERENCE
    assert qe.calls == [None]
    assert comet.calls == []


def test_without_the_comet_extra_chrf_with_a_reference() -> None:
    scores = score_metrics(_metrics(), SOURCES, HYPOTHESES, REFERENCES)
    assert scores.name == "chrf"
    assert scores.document == scores.chrf
    assert scores.units[1].score == pytest.approx(100.0)  # identical sentence
    assert scores.comet.reason == NO_COMET
    assert scores.comet_model is None


def test_without_the_comet_extra_and_no_reference_the_layer_is_none() -> None:
    scores = score_metrics(_metrics(), SOURCES, HYPOTHESES, None)
    assert scores.document.score is None
    assert scores.document.reason
    assert "no reference" in scores.document.reason
    assert NO_COMET in scores.document.reason
    assert all(unit.score is None for unit in scores.units)
    assert scores.name is None


def test_a_failing_comet_falls_back_to_chrf_with_a_warning() -> None:
    comet = FakeComet(needs_reference=True, fail=True)
    scores = score_metrics(_metrics(comet), SOURCES, HYPOTHESES, REFERENCES)
    assert scores.name == "chrf"
    assert scores.comet.reason == "COMET failed: OSError"
    assert scores.warnings == [COMET_FAILED_WARNING]


@pytest.mark.parametrize(("raw", "score"), [(0.8312, 83.12), (1.4, 100.0), (-0.3, 0.0)])
def test_comet_scores_are_scaled_to_0_100(raw: float, score: float) -> None:
    assert scaled(raw) == pytest.approx(score)


def test_build_metrics_without_the_extra_is_chrf_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(scoring_metrics, "comet_installed", lambda: False)
    built = build_metrics(Settings(_env_file=None))
    assert built.comet is None
    assert built.comet_qe is None
    assert built.chrf.name == "chrf"


def test_build_metrics_with_the_extra_names_the_models(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(scoring_metrics, "comet_installed", lambda: True)
    built = build_metrics(Settings(_env_file=None))
    assert isinstance(built.comet, CometMetric)
    assert built.comet.name == "comet:Unbabel/wmt22-comet-da"
    assert isinstance(built.comet_qe, CometMetric)
    assert built.comet_qe.name == "comet-qe:Unbabel/wmt20-comet-qe-da"
    assert "torch" not in sys.modules  # building loads nothing


def test_comet_can_be_turned_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(scoring_metrics, "comet_installed", lambda: True)
    built = build_metrics(Settings(_env_file=None, scoring_comet=False))
    assert built.comet is None
    assert built.comet_reason == COMET_OFF


def test_no_cometkiwi() -> None:
    """CometKiwi is CC BY-NC-SA (non-commercial) and gated (PAR-65)."""
    settings = Settings(_env_file=None)
    assert "kiwi" not in settings.scoring_comet_model.lower()
    assert "kiwi" not in settings.scoring_comet_qe_model.lower()
