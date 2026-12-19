"""Speed and cost in `eval-compare` (PAR-229): B minus A, with the PAR-198 guardrail."""

import json
import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from parlance import cli
from parlance.eval.speed import SPEED_FILE, SpeedReport, SpeedRow, read_speed, write_speed
from parlance.eval.speed_compare import (
    SpeedComparison,
    compare_speed,
    conditions_differ,
    render_speed_comparison,
)
from tests.eval_runs import eval_run, score


def _report(variant: str = "full", **values: float) -> SpeedReport:
    row = SpeedRow(
        variant=variant,
        pair="en->th",
        items=10,
        translated=10,
        segments=20,
        timed=10,
        **{
            "segment_ms_p50": 100.0,
            "segment_ms_p95": 200.0,
            "model_ms_per_segment_p50": 80.0,
            "model_ms_per_segment_p95": 150.0,
            "model_calls_per_segment": 0.5,
            "cost_usd_per_1k_segments": 2.0,
            **values,
        },
    )
    return SpeedReport(concurrency=4, machine={"os": "Linux", "cpu_count": 8}, rows=[row])


def _by_measure(comparisons: list[SpeedComparison]) -> dict[str, SpeedComparison]:
    return {c.measure: c for c in comparisons}


def test_a_rise_over_25_percent_in_latency_or_cost_is_called_out() -> None:
    a = _report()
    b = _report(segment_ms_p50=130.0, segment_ms_p95=240.0, cost_usd_per_1k_segments=2.6)

    by_measure = _by_measure(compare_speed(a, "full", b, "full"))

    p50 = by_measure["segment_ms_p50"]
    assert (p50.a, p50.b, p50.delta) == (100.0, 130.0, 30.0)
    assert p50.change_percent == pytest.approx(30.0)
    assert p50.over_guardrail
    assert not by_measure["segment_ms_p95"].over_guardrail  # +20%
    assert by_measure["cost_usd_per_1k_segments"].over_guardrail


def test_calls_are_shown_but_never_guarded() -> None:
    a, b = _report(), _report(model_calls_per_segment=1.5)  # a refine pass: 3x the calls

    calls = _by_measure(compare_speed(a, "full", b, "full"))["model_calls_per_segment"]

    assert calls.change_percent == pytest.approx(200.0)
    assert not calls.over_guardrail


def test_a_faster_run_and_a_missing_run_are_not_called_out() -> None:
    faster = compare_speed(_report(), "full", _report(segment_ms_p50=50.0), "full")
    assert not any(c.over_guardrail for c in faster)

    missing = compare_speed(None, "full", _report(), "full")
    assert all(c.a is None and c.delta is None and not c.over_guardrail for c in missing)
    lines = "\n".join(render_speed_comparison(missing, None, _report()))
    assert "A has no speed.json" in lines
    assert "| segment_ms_p50 | – | 100 | – | – |  |" in lines


def test_the_variants_are_matched_by_name() -> None:
    a, b = _report("plain"), _report("full", segment_ms_p50=300.0)

    assert all(c.a is None for c in compare_speed(a, "full", b, "full"))
    assert _by_measure(compare_speed(a, "plain", b, "full"))["segment_ms_p50"].over_guardrail


def test_other_measurement_conditions_are_flagged() -> None:
    a = _report()
    b = _report().model_copy(update={"concurrency": 1})
    c = _report().model_copy(update={"machine": {"os": "Windows", "cpu_count": 16}})

    assert conditions_differ(a, a) == []
    assert conditions_differ(a, b) == ["concurrency 4 vs 1"]
    assert conditions_differ(a, c) == ["another machine"]
    text = "\n".join(render_speed_comparison(compare_speed(a, "full", b, "full"), a, b))
    assert "Measured differently" in text


def test_render_lists_every_guardrail_breach() -> None:
    a, b = _report(), _report(segment_ms_p50=200.0)

    text = "\n".join(render_speed_comparison(compare_speed(a, "full", b, "full"), a, b))

    assert "### en->th" in text
    assert "| segment_ms_p50 | 100 | 200 | +100 | +100% | **> +25%** |" in text
    assert "**Guardrail:** 1 latency or cost measure(s) rose more than 25%" in text


def test_eval_compare_shows_speed_and_calls_out_a_slower_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_a = eval_run(tmp_path, monkeypatch, modes="plain")
    score(run_a, monkeypatch)
    run_b = tmp_path / "slower"
    shutil.copytree(run_a, run_b)
    speed = read_speed(run_b)
    assert speed is not None
    slower = [
        row.model_copy(update={"segment_ms_p50": (row.segment_ms_p50 or 0) * 2 + 1})
        for row in speed.rows
    ]
    write_speed(run_b, speed.model_copy(update={"rows": slower}))
    out = tmp_path / "compare.json"

    result = CliRunner().invoke(
        cli.app, ["eval-compare", str(run_a), str(run_b), "--out", str(out)]
    )

    assert result.exit_code == 0, result.output
    assert "## Speed and cost" in result.output
    assert "**Guardrail:**" in result.output
    saved = json.loads(out.read_text(encoding="utf-8"))
    assert saved["guardrail_percent"] == 25.0
    assert saved["speed_conditions_differ"] == []
    assert any(c["over_guardrail"] for c in saved["speed"])


def test_eval_compare_works_for_runs_without_speed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_a = eval_run(tmp_path, monkeypatch, modes="plain")
    score(run_a, monkeypatch)
    (run_a / SPEED_FILE).unlink()
    (run_a / "results.jsonl").rename(run_a / "results.kept")  # no speed to rebuild either

    run_b = tmp_path / "copy"
    shutil.copytree(run_a, run_b)
    result = CliRunner().invoke(cli.app, ["eval-compare", str(run_a), str(run_b)])

    assert result.exit_code == 0, result.output
    assert "A and B have no speed.json" in result.output
