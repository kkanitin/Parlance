"""`parlance eval-compare` and judge repeats (PAR-202): real gains vs noise across runs."""

import json
import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from parlance import cli
from parlance.eval.run_compare import (
    RunMismatchError,
    ScoredRun,
    compare_runs,
    render_comparison,
    select_variant,
)
from parlance.eval.scorecard import (
    CachedMetric,
    ItemScores,
    averaged,
    load_scores,
    write_scorecards,
)
from parlance.eval.significance import SignificanceConfig
from parlance.scoring.metrics import ChrfMetric
from tests.eval_runs import eval_run, score
from tests.fakes import ScriptedChatModel
from tests.scoring_fakes import build_scorer, clean_critique

FAST = SignificanceConfig(bootstrap_resamples=200, permutation_trials=500)


def _row(n: int, pair: str, overall: float, failed: bool = False, **extra: object) -> ItemScores:
    return ItemScores(
        item_id=f"item-{n:03d}-{pair.replace('->', '-')}",
        variant="full",
        pair=pair,
        doc_id="doc",
        source_words=20,
        english_words=20,
        failed_gates=["facts"] if failed else [],
        capped=failed,
        terminology=90.0,
        metric=70.0,
        mqm=overall,
        overall=overall,
        mqm_errors={"minor": 1.0, "major": 0.0, "critical": 0.0},
        **extra,
    )


def _run(label: str, rows: list[ItemScores], sha: str = "a" * 64) -> ScoredRun:
    return ScoredRun(label=label, dataset_sha256=sha, rows=rows)


def _rows(overall: float = 80.0, th_en: float | None = None) -> list[ItemScores]:
    return [_row(n, "en->th", overall + (n % 5)) for n in range(40)] + [
        _row(n, "th->en", (th_en if th_en is not None else overall) + (n % 5)) for n in range(40)
    ]


def _by(comparisons: list, pair: str, metric: str):  # type: ignore[no-untyped-def,type-arg]
    return next(c for c in comparisons if c.pair == pair and c.metric == metric)


def test_identical_runs_show_no_difference() -> None:
    rows = _rows()
    comparisons = compare_runs(_run("a", rows), _run("b", rows), FAST)
    for c in comparisons:
        if c.delta is not None:
            assert c.delta == pytest.approx(0.0)
        if c.p_value is not None:
            assert c.p_value == pytest.approx(1.0)
            assert c.significant is False
    assert _by(comparisons, "en->th", "overall").noise is True


def test_a_planted_change_is_found_in_its_direction_only() -> None:
    comparisons = compare_runs(_run("a", _rows()), _run("b", _rows(th_en=90.0)), FAST)
    gain = _by(comparisons, "th->en", "overall")
    assert gain.delta == pytest.approx(10.0)
    assert gain.ci_low is not None
    assert gain.ci_low > 0
    assert gain.significant is True
    assert gain.noise is False
    same = _by(comparisons, "en->th", "overall")
    assert same.delta == pytest.approx(0.0)
    assert same.noise is True


def test_a_change_below_the_noise_threshold_is_marked_noise() -> None:
    comparisons = compare_runs(_run("a", _rows()), _run("b", _rows(th_en=82.0)), FAST, noise=3)
    small = _by(comparisons, "th->en", "overall")
    assert small.delta == pytest.approx(2.0)
    assert small.noise is True
    assert _by(compare_runs(_run("a", _rows()), _run("b", _rows(th_en=82.0)), FAST, noise=1),
               "th->en", "overall").noise is False  # fmt: skip


def test_l1_failures_and_error_rates_are_paired_per_item() -> None:
    base = _rows()
    worse = [
        _row(n, r.pair, r.overall or 0, failed=n < 4) if r.pair == "en->th" else r
        for n, r in enumerate(base[:40])
    ] + base[40:]
    comparisons = compare_runs(_run("a", base), _run("b", worse), FAST)
    failures = _by(comparisons, "en->th", "l1_failure_rate")
    assert failures.delta == pytest.approx(10.0)  # 4 of 40 items now fail a gate
    minor = _by(comparisons, "en->th", "mqm_minor_per_500_words")
    assert minor.a == pytest.approx(500 * 40 / 800)
    assert minor.noise is None  # a rate, not 0-100 points


def test_mismatched_datasets_or_items_are_refused() -> None:
    rows = _rows()
    with pytest.raises(RunMismatchError, match="different test sets"):
        compare_runs(_run("a", rows), _run("b", rows, sha="b" * 64), FAST)
    with pytest.raises(RunMismatchError, match="different items"):
        compare_runs(_run("a", rows), _run("b", rows[1:]), FAST)


def test_the_report_keeps_directions_apart() -> None:
    a, b = _run("a", _rows()), _run("b", _rows(th_en=90.0))
    text = render_comparison(a, b, compare_runs(a, b, FAST))
    assert "## en->th" in text
    assert "## th->en" in text
    assert "noise" in text


def test_a_run_with_several_variants_needs_one_chosen() -> None:
    rows = [*_rows(), _row(1, "en->th", 50.0).model_copy(update={"variant": "plain"})]
    with pytest.raises(RunMismatchError, match="2 variants"):
        select_variant(rows, None, "run")
    assert {r.variant for r in select_variant(rows, "plain", "run")} == {"plain"}


def test_repeats_are_averaged_with_their_spread() -> None:
    rows = [
        _row(1, "en->th", value).model_copy(
            update={"mqm_errors": {"minor": minor, "major": 0.0, "critical": 0.0}}
        )
        for value, minor in ((70.0, 3.0), (80.0, 2.0), (90.0, 1.0))
    ]
    row = averaged(rows)
    assert (row.mqm, row.overall, row.repeats) == (80.0, 80.0, 3)
    assert row.mqm_errors["minor"] == pytest.approx(2.0)
    assert row.mqm_spread is not None
    assert (row.mqm_spread.low, row.mqm_spread.high) == (70.0, 90.0)
    assert row.mqm_spread.stdev == pytest.approx(10.0)
    assert averaged(rows[:1]).mqm_spread is None


def test_the_metric_runs_once_across_repeats() -> None:
    calls: list[int] = []

    class CountingChrf(ChrfMetric):
        def segments(self, *args: object, **kwargs: object) -> list[float]:
            calls.append(1)
            return super().segments(*args, **kwargs)  # type: ignore[arg-type]

    metric = CachedMetric(CountingChrf())
    for _ in range(3):
        metric.segments(["a b"], ["a b"], ["a b"])
    assert len(calls) == 1


def test_eval_score_repeats_the_judge_and_eval_compare_pairs_two_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    replies = iter(range(1000))

    def varying(user: str) -> str:
        """Clean on even calls; one minor fluency error on odd ones."""
        if next(replies) % 2 == 0:
            return clean_critique(user)
        first = user.split("TRANSLATION:", 1)[1].split(maxsplit=1)[0]
        count = user.count("TRANSLATION:")
        error = {"span": first, "category": "fluency", "severity": "minor", "explanation": "e"}
        segments = [{"n": n, "errors": [error] if n == 1 else []} for n in range(1, count + 1)]
        return json.dumps({"segments": segments})

    critic = ScriptedChatModel(varying)
    run_a = eval_run(tmp_path, monkeypatch, modes="plain")
    record = score(run_a, monkeypatch, scorer=lambda: build_scorer(critic_model=critic))
    assert record["judge_repeats"] == 3
    rows = load_scores(run_a)
    assert all(r.repeats == 3 for r in rows)
    assert any(r.mqm_spread is not None and r.mqm_spread.stdev > 0 for r in rows)

    run_b = tmp_path / "copy"
    shutil.copytree(run_a, run_b)
    result = CliRunner().invoke(cli.app, ["eval-compare", str(run_a), str(run_b)])
    assert result.exit_code == 0, result.output
    assert "## en->th" in result.output
    out = tmp_path / "compare.json"
    args = ["eval-compare", str(run_a), str(run_b), "--out", str(out), "--noise", "1"]
    assert CliRunner().invoke(cli.app, args).exit_code == 0
    saved = json.loads(out.read_text(encoding="utf-8"))
    assert all(c["delta"] in (None, 0.0) for c in saved["comparisons"])
    assert saved["noise_points"] == 1


def test_eval_compare_refuses_runs_on_different_test_sets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_a = eval_run(tmp_path, monkeypatch, modes="plain")
    score(run_a, monkeypatch)
    run_b = tmp_path / "other"
    shutil.copytree(run_a, run_b)
    manifest = json.loads((run_b / "manifest.json").read_text(encoding="utf-8"))
    manifest["dataset_sha256"] = "f" * 64
    (run_b / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    result = CliRunner().invoke(cli.app, ["eval-compare", str(run_a), str(run_b)])
    assert result.exit_code == 2
    assert "different test sets" in result.output


def test_unscored_runs_are_refused_with_a_hint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_a = eval_run(tmp_path, monkeypatch, modes="plain")
    result = CliRunner().invoke(cli.app, ["eval-compare", str(run_a), str(run_a)])
    assert result.exit_code == 1
    assert "eval-score" in result.output
    write_scorecards(run_a, [], [], {})  # scored, but with no variant to compare
    assert CliRunner().invoke(cli.app, ["eval-compare", str(run_a), str(run_a)]).exit_code == 2


def test_overall_is_averaged_over_the_repeats_the_critic_judged() -> None:
    """A repeat whose critic failed has overall from terminology and metric alone (98)."""
    judged = _row(1, "en->th", 60.0).model_copy(update={"overall": 70.0})
    unjudged = judged.model_copy(update={"mqm": None, "overall": 98.0, "mqm_errors": {}})
    row = averaged([judged, unjudged, judged])
    assert (row.mqm, row.overall, row.repeats) == (60.0, 70.0, 3)
    assert row.overall_spread is not None
    assert (row.overall_spread.low, row.overall_spread.high) == (70.0, 70.0)
    # With the critic on no repeat (--no-critic), overall is the mean of every repeat.
    assert averaged([unjudged, unjudged.model_copy(update={"overall": 90.0})]).overall == 94.0


def test_eval_compare_warns_when_the_runs_were_scored_differently(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    a = eval_run(tmp_path, monkeypatch, modes="plain")
    score(a, monkeypatch)
    b = tmp_path / "no-critic"
    shutil.copytree(a, b)
    score(b, monkeypatch, extra=("--no-critic",))
    result = CliRunner().invoke(cli.app, ["eval-compare", str(a), str(b)])
    assert result.exit_code == 0, result.output
    assert "scored differently" in result.output
    assert "critic_model: " in result.output
    assert "vs None" in result.output  # B had no critic


def test_eval_compare_warns_across_a_scoring_method_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A run scored before PAR-224/PAR-225 (no version: 1) vs one scored after (2)."""
    a = eval_run(tmp_path, monkeypatch, modes="plain")
    score(a, monkeypatch)
    b = tmp_path / "rescored"
    shutil.copytree(a, b)
    record = json.loads((a / "scorecard.json").read_text(encoding="utf-8"))
    del record["scoring_method_version"]
    (a / "scorecard.json").write_text(json.dumps(record), encoding="utf-8")
    result = CliRunner().invoke(cli.app, ["eval-compare", str(a), str(b)])
    assert result.exit_code == 0, result.output
    assert "scored differently" in result.output
    assert "scoring_method_version: 1 vs 3" in result.output
