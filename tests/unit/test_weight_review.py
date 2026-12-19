"""Composite weight review against reviewer ratings (PAR-210): offline, no model call."""

import json
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner, Result

from parlance import cli
from parlance.eval.judge_calibration import (
    CalibrationError,
    CalibrationSample,
    ReviewerError,
    SampledSegment,
    SegmentGrade,
    spearman,
)
from parlance.eval.scorecard import SCORING_METHOD_VERSION, ItemScores
from parlance.eval.weight_review import (
    DEFAULT_WEIGHTING,
    WEIGHTINGS,
    ScopeReview,
    SegmentLayers,
    WeightingResult,
    WeightReviewError,
    auc,
    composite,
    decide,
    segment_layers,
    weight_review,
)

SEVERITY_WEIGHTS = {"minor": 1.0, "major": 5.0, "critical": 25.0}
DEFAULT = WEIGHTINGS[DEFAULT_WEIGHTING]


def _layers(
    mqm: float | None = 90.0,
    terminology: float | None = 80.0,
    metric: float | None = 70.0,
    failed_gates: tuple[str, ...] = (),
) -> SegmentLayers:
    return SegmentLayers(
        segment="s01",
        pair="en->th",
        failed_gates=failed_gates,
        mqm=mqm,
        terminology=terminology,
        metric=metric,
        reviewer_mqm=100.0,
        accept=True,
    )


def test_composite_is_the_weighted_mean_with_the_default_weights() -> None:
    assert composite(_layers(), DEFAULT, cap=0.0) == pytest.approx(0.5 * 90 + 0.3 * 80 + 0.2 * 70)


def test_a_missing_layer_gives_its_weight_to_the_others_in_proportion() -> None:
    assert composite(_layers(terminology=None), DEFAULT, cap=0.0) == pytest.approx(
        (0.5 * 90 + 0.2 * 70) / 0.7
    )


def test_a_failed_gate_caps_the_composite_under_every_weighting() -> None:
    capped = _layers(failed_gates=("facts",))
    assert {composite(capped, weights, cap=0.0) for weights in WEIGHTINGS.values()} == {0.0}


def test_auc_counts_ties_as_half_and_needs_both_groups() -> None:
    assert auc([90, 80, 70], [True, False, False]) == 1.0
    assert auc([70, 80, 90], [True, False, False]) == 0.0
    assert auc([80, 80], [True, False]) == 0.5
    assert auc([80, 90], [True, True]) is None


def _result(
    gain: float | None, interval: tuple[float, float] | None, rho: float
) -> WeightingResult:
    return WeightingResult(
        weights={},
        spearman=rho,
        spearman_interval=None,
        gain=gain,
        gain_interval=interval,
        auc=None,
    )


def test_the_default_is_kept_unless_a_weighting_is_clearly_better() -> None:
    def scope(**results: WeightingResult) -> ScopeReview:
        return ScopeReview(
            segments=15,
            accepted=6,
            weightings={DEFAULT_WEIGHTING: _result(0.0, (0.0, 0.0), 0.5), **results},
        )

    # Big gain, but its interval includes 0.
    assert decide(scope(a=_result(0.3, (-0.1, 0.6), 0.8))) == DEFAULT_WEIGHTING
    # Interval above 0, but the gain is under the bar.
    assert decide(scope(a=_result(0.1, (0.02, 0.2), 0.6))) == DEFAULT_WEIGHTING
    # Two clear winners: the higher rho is chosen.
    assert decide(scope(a=_result(0.2, (0.05, 0.4), 0.7), b=_result(0.3, (0.1, 0.5), 0.8))) == "b"


def _segment(number: int, pair: str, judge_mqm: float) -> SampledSegment:
    return SampledSegment(
        segment=f"s{number:02d}",
        item_id=f"item-{number:02d}",
        variant="full",
        pair=pair,
        target_words=20,
        judge_mqm=judge_mqm,
        judge_errors={"minor": 0.0, "major": 0.0, "critical": 0.0},
        judge_repeats=3,
    )


def _sample(segments: list[SampledSegment]) -> CalibrationSample:
    return CalibrationSample(
        run="run",
        dataset="set",
        dataset_version="0.3",
        dataset_sha256="0" * 64,
        critic_model="critic",
        critique_template="critique.v2",
        mqm_severity_weights=SEVERITY_WEIGHTS,
        seed=20261206,
        focus_variant="full",
        focus_per_direction=len(segments),
        others_per_direction=0,
        segments=segments,
    )


def _grade(segment: SampledSegment, minors: int) -> SegmentGrade:
    return SegmentGrade(
        segment=segment.segment,
        item_id=segment.item_id,
        variant=segment.variant,
        pair=segment.pair,
        errors=[ReviewerError(category="locale", severity="minor")] * minors,
        accept=minors == 0,
        reviewer="owner" if segment.pair == "en->th" else "llm",
        reviewed_on="2026-12-19",
    )


def _row(
    segment: SampledSegment,
    *,
    mqm: float | None,
    terminology: float | None,
    metric: float | None,
    failed_gates: list[str] | None = None,
) -> ItemScores:
    return ItemScores(
        item_id=segment.item_id,
        variant=segment.variant,
        pair=segment.pair,
        doc_id="doc",
        source_words=20,
        english_words=20,
        failed_gates=failed_gates or [],
        terminology=terminology,
        metric=metric,
        mqm=mqm,
    )


def test_layers_take_gates_and_terminology_from_the_rescore_and_the_rest_from_the_run() -> None:
    segment = _segment(1, "en->th", 90.0)
    judged = [_row(segment, mqm=90.0, terminology=50.0, metric=80.0, failed_gates=["facts"])]
    rescored = [_row(segment, mqm=None, terminology=100.0, metric=81.0)]
    (layers,) = segment_layers(_sample([segment]), [_grade(segment, 1)], judged, rescored)
    assert (layers.failed_gates, layers.terminology) == ((), 100.0)
    assert (layers.mqm, layers.metric) == (90.0, 80.0)
    assert layers.reviewer_mqm == pytest.approx(95.0)  # 100 - 1 x 100 / 20 words
    assert layers.accept is False


def test_layers_refuse_a_segment_missing_from_the_scorecards() -> None:
    segment = _segment(1, "en->th", 90.0)
    with pytest.raises(WeightReviewError, match="not in the scorecards"):
        segment_layers(_sample([segment]), [_grade(segment, 0)], [])


def test_layers_refuse_an_empty_rescore_instead_of_using_the_run_gates() -> None:
    segment = _segment(1, "en->th", 90.0)
    judged = [_row(segment, mqm=90.0, terminology=50.0, metric=80.0, failed_gates=["facts"])]
    with pytest.raises(WeightReviewError, match="not in the scorecards"):
        segment_layers(_sample([segment]), [_grade(segment, 0)], judged, [])


def test_layers_refuse_a_segment_unscored_in_the_rescore() -> None:
    # An unscored row has no gates: the segment would silently lose its cap.
    segment = _segment(1, "en->th", 90.0)
    judged = [_row(segment, mqm=90.0, terminology=50.0, metric=80.0, failed_gates=["facts"])]
    unscored = _row(segment, mqm=None, terminology=None, metric=None)
    unscored = unscored.model_copy(update={"scored": False, "reason": "scoring raised"})
    with pytest.raises(WeightReviewError, match="not scored in the re-scored copy"):
        segment_layers(_sample([segment]), [_grade(segment, 0)], judged, [unscored])


def test_layers_refuse_grades_of_another_draw() -> None:
    segment = _segment(1, "en->th", 90.0)
    judged = [_row(segment, mqm=90.0, terminology=50.0, metric=80.0)]
    other = _grade(segment, 0).model_copy(update={"item_id": "item-99"})
    with pytest.raises(CalibrationError, match="another draw"):
        segment_layers(_sample([segment]), [other], judged)
    with pytest.raises(CalibrationError, match="not for the segments"):
        segment_layers(_sample([segment]), [], judged)


def test_the_review_refuses_two_reviewers_in_one_direction() -> None:
    sample, grades, rows = _fixture()
    grades[0] = grades[0].model_copy(update={"reviewer": "someone else"})
    with pytest.raises(CalibrationError, match="one reviewer per direction"):
        weight_review(sample, grades, rows, resamples=200)


def _fixture() -> tuple[CalibrationSample, list[SegmentGrade], list[ItemScores]]:
    """6 segments per direction; the reviewer's errors track terminology, not the judge."""
    segments: list[SampledSegment] = []
    grades: list[SegmentGrade] = []
    rows: list[ItemScores] = []
    for offset, pair in ((0, "en->th"), (6, "th->en")):
        for index in range(6):
            judge = [95.0, 70.0, 90.0, 80.0, 100.0, 85.0][index]
            segment = _segment(offset + index + 1, pair, judge)
            segments.append(segment)
            grades.append(_grade(segment, minors=index))
            rows.append(
                _row(segment, mqm=judge, terminology=100.0 - 10 * index, metric=80.0 + index)
            )
    return _sample(segments), grades, rows


def test_the_review_compares_every_weighting_per_direction() -> None:
    sample, grades, rows = _fixture()
    review = weight_review(sample, grades, rows, resamples=200)
    assert set(review.scopes) == {"all", "en->th", "th->en"}
    en_th = review.scopes["en->th"]
    assert (en_th.segments, en_th.accepted) == (6, 1)
    assert set(en_th.weightings) == set(WEIGHTINGS)
    assert en_th.weightings[DEFAULT_WEIGHTING].gain == 0.0
    # mqm_only is the judge's own MQM: its rho is the judge-vs-reviewer rho.
    reviewer = [100.0 - 5 * index for index in range(6)]
    judge = [95.0, 70.0, 90.0, 80.0, 100.0, 85.0]
    assert en_th.weightings["mqm_only"].spearman == pytest.approx(spearman(judge, reviewer))
    # no_judge (terminology and metric) tracks this reviewer exactly.
    assert en_th.weightings["no_judge"].spearman == pytest.approx(1.0)
    assert review.reviewers == {"en->th": "owner", "th->en": "llm"}


def _write_run(
    run_dir: Path,
    rows: list[ItemScores],
    *,
    run_id: str = "run",
    dataset_sha256: str = "0" * 64,
    version: int = SCORING_METHOD_VERSION,
) -> None:
    run_dir.mkdir()
    (run_dir / "manifest.json").write_text(
        json.dumps({"run_id": run_id, "dataset_sha256": dataset_sha256}), encoding="utf-8"
    )
    (run_dir / "scorecards.jsonl").write_text(
        "".join(row.model_dump_json() + "\n" for row in rows), encoding="utf-8"
    )
    (run_dir / "scorecard.json").write_text(
        json.dumps({"critical_cap": 0.0, "scoring_method_version": version}), encoding="utf-8"
    )


def _weights(tmp_path: Path, run_dir: Path, *extra: str) -> Result:
    sample, grades, _ = _fixture()
    results_dir = tmp_path / "results"
    results_dir.mkdir(exist_ok=True)
    (results_dir / "sample.json").write_text(sample.model_dump_json(), encoding="utf-8")
    (results_dir / "annotations.jsonl").write_text(
        "".join(grade.model_dump_json() + "\n" for grade in grades), encoding="utf-8"
    )
    return CliRunner().invoke(
        cli.app,
        [
            "judge-calibration", "weights", str(results_dir), str(run_dir),
            "--out", str(tmp_path / "out"), "--resamples", "200", *extra,
        ],
    )  # fmt: skip


def test_the_weights_command_writes_the_review(tmp_path: Path) -> None:
    _, _, rows = _fixture()
    run_dir, rescored, out = tmp_path / "run", tmp_path / "rescored", tmp_path / "out"
    _write_run(run_dir, rows)
    _write_run(rescored, rows)
    result = _weights(tmp_path, run_dir, "--rescored", str(rescored))
    assert result.exit_code == 0, result.output
    written = json.loads((out / "weights.json").read_text(encoding="utf-8"))
    assert written["deciding_scope"] == "en->th"
    assert written["decision"] in WEIGHTINGS
    assert "Decision (en->th" in result.output


@pytest.mark.parametrize(
    ("run", "rescored", "message"),
    [
        ({"run_id": "another run"}, None, "the sample was drawn from run"),
        ({"dataset_sha256": "1" * 64}, None, "another test set"),
        ({}, {"run_id": "another run"}, "the re-scored copy"),
        ({}, {"version": SCORING_METHOD_VERSION - 1}, "scoring method version"),
    ],
)
def test_the_weights_command_refuses_a_run_other_than_the_sample(
    tmp_path: Path, run: dict[str, Any], rescored: dict[str, Any] | None, message: str
) -> None:
    _, _, rows = _fixture()
    run_dir = tmp_path / "run"
    _write_run(run_dir, rows, **run)
    extra: list[str] = []
    if rescored is not None:
        _write_run(tmp_path / "rescored", rows, **rescored)
        extra = ["--rescored", str(tmp_path / "rescored")]
    result = _weights(tmp_path, run_dir, *extra)
    assert result.exit_code == 1
    assert message in result.output
    assert not (tmp_path / "out" / "weights.json").exists()
