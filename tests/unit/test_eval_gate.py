"""`parlance eval-gate` / `eval-accept` (PAR-211): no new critical error, no drop beyond noise."""

import json
import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from parlance import cli
from parlance.eval.gate import GateRefusedError, accept, check, load_accepted, scoring_basis
from parlance.eval.run_compare import ScoredRun
from parlance.eval.scorecard import SCORECARDS_NAME, ItemScores, load_scores
from parlance.eval.significance import SignificanceConfig
from tests.eval_runs import eval_run, score

FAST = SignificanceConfig(bootstrap_resamples=100, permutation_trials=200)
SCORING = scoring_basis(
    {
        "weights": {"mqm": 0.5, "terminology": 0.3, "metric": 0.2},
        "mqm_severity_weights": {"minor": 1.0, "major": 5.0, "critical": 25.0},
        "terminology_weights": {"adherence": 0.7, "consistency": 0.3},
        "critical_cap": 0.0,
        "critic_model": "anthropic/claude-opus-5-5",
        "critique_template": "critique.v2@675b0386",
        "target_locale_overrides": None,
        "comet": {"enabled": True, "model": "m", "qe_model": "q"},
    }
)


def _row(n: int, pair: str, overall: float, gates: tuple[str, ...] = ()) -> ItemScores:
    return ItemScores(
        item_id=f"item-{n:03d}-{pair.replace('->', '-')}",
        variant="full",
        pair=pair,
        doc_id="doc",
        source_words=20,
        english_words=20,
        failed_gates=list(gates),
        capped=bool(gates),
        overall=0.0 if gates else overall,
        mqm=overall,
    )


def _rows(shift: dict[str, float] | None = None) -> list[ItemScores]:
    shift = shift or {}
    return [
        _row(n, pair, 80.0 + shift.get(pair, 0.0) + n % 3)
        for pair in ("en->th", "th->en")
        for n in range(30)
    ]


def _accepted(tmp_path: Path, rows: list[ItemScores], sha: str = "a" * 64) -> Path:
    path = tmp_path / "accepted-runs.json"
    accept(
        ScoredRun(label="runs/base:full", dataset_sha256=sha, rows=rows),
        run_name="runs/base",
        variant="full",
        dataset="test_set.tuning.jsonl",
        dataset_version="oic-insurance-acts@0.2",
        judge_repeats=3,
        scoring=SCORING,
        path=path,
    )
    return path


def _check(path: Path, rows: list[ItemScores], sha: str = "a" * 64, noise: float = 3.0):  # type: ignore[no-untyped-def]
    entry = load_accepted(path)[sha]
    run = ScoredRun(label="runs/new:full", dataset_sha256=sha, rows=rows)
    return check(entry, run, scoring=SCORING, noise=noise, config=FAST)


def test_the_same_quality_passes(tmp_path: Path) -> None:
    outcome = _check(_accepted(tmp_path, _rows()), _rows())
    assert outcome.passed
    assert outcome.new_failures == []
    assert {c.pair for c in outcome.overall} == {"en->th", "th->en"}


def test_a_new_critical_error_fails_and_names_the_item_and_gate(tmp_path: Path) -> None:
    rows = _rows()
    rows[3] = _row(3, "en->th", 80.0, gates=("negation",))
    outcome = _check(_accepted(tmp_path, _rows()), rows)
    assert not outcome.passed
    [failure] = outcome.new_failures
    assert (failure.item_id, failure.gates) == ("item-003-en-th", ["negation"])


def test_a_failure_the_accepted_run_had_already_is_not_new(tmp_path: Path) -> None:
    rows = _rows()
    rows[3] = _row(3, "en->th", 80.0, gates=("facts",))
    outcome = _check(_accepted(tmp_path, rows), rows)
    assert outcome.passed


def test_a_drop_beyond_noise_fails_in_either_direction(tmp_path: Path) -> None:
    outcome = _check(_accepted(tmp_path, _rows()), _rows({"th->en": -5.0}))
    assert not outcome.passed
    [drop] = outcome.drops
    assert drop.pair == "th->en"
    assert drop.delta == pytest.approx(-5.0)


def test_a_drop_within_noise_passes(tmp_path: Path) -> None:
    outcome = _check(_accepted(tmp_path, _rows()), _rows({"en->th": -2.0}))
    assert outcome.passed
    assert outcome.drops == []


def test_mismatched_datasets_items_or_weights_are_refused(tmp_path: Path) -> None:
    path = _accepted(tmp_path, _rows())
    assert "b" * 64 not in load_accepted(path)  # no accepted run for another test set
    with pytest.raises(GateRefusedError, match="different items"):
        _check(path, _rows()[1:])
    entry = load_accepted(path)["a" * 64]
    run = ScoredRun(label="new", dataset_sha256="a" * 64, rows=_rows())
    with pytest.raises(GateRefusedError, match="weights"):
        check(entry, run, scoring={**SCORING, "weights": {"mqm": 0.6, "terminology": 0.2}})


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("critic_model", None),  # scored with --no-critic: overall has no MQM
        ("mqm_severity_weights", {"minor": 1.0, "major": 3.0, "critical": 25.0}),
        ("terminology_weights", {"adherence": 1.0, "consistency": 0.0}),
        ("critical_cap", 10.0),
        ("critique_template", "critique.v3@00000000"),
        ("target_locale_overrides", {"en": "en-US"}),
        ("comet", {"enabled": False, "model": "m", "qe_model": "q"}),
        ("scoring_method_version", 2),  # SCORING has no version: it reads as 1
    ],
)
def test_a_run_scored_differently_is_refused_and_the_field_named(
    tmp_path: Path, field: str, value: object
) -> None:
    entry = load_accepted(_accepted(tmp_path, _rows()))["a" * 64]
    run = ScoredRun(label="new", dataset_sha256="a" * 64, rows=_rows())
    with pytest.raises(GateRefusedError, match=f"{field}: {value}"):
        check(entry, run, scoring={**SCORING, field: value}, config=FAST)


def test_no_target_locale_and_an_empty_override_are_the_same_scoring() -> None:
    assert scoring_basis({"target_locale_overrides": None}) == scoring_basis(
        {"target_locale_overrides": {}}
    )


def test_a_scorecard_without_a_scoring_method_version_reads_as_version_1() -> None:
    """Runs scored before the field existed (before PAR-224 and PAR-225) are version 1."""
    assert scoring_basis({})["scoring_method_version"] == 1
    assert scoring_basis({"scoring_method_version": 2})["scoring_method_version"] == 2


def test_an_accepted_entry_without_a_scoring_method_version_reads_as_version_1(
    tmp_path: Path,
) -> None:
    path = _accepted(tmp_path, _rows())
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw["a" * 64]["scoring"].pop("scoring_method_version", None)  # accepted before the field
    path.write_text(json.dumps(raw), encoding="utf-8")
    entry = load_accepted(path)["a" * 64]
    run = ScoredRun(label="new", dataset_sha256="a" * 64, rows=_rows())

    assert check(entry, run, scoring=SCORING, config=FAST).passed  # a version 1 run compares
    with pytest.raises(GateRefusedError, match="scoring_method_version: 2 vs 1"):
        check(entry, run, scoring={**SCORING, "scoring_method_version": 2}, config=FAST)


def test_the_accepted_file_holds_no_text_and_one_entry_per_test_set(tmp_path: Path) -> None:
    path = _accepted(tmp_path, _rows())
    _accepted(tmp_path, _rows({"en->th": 1.0}))  # replaces the entry for the same test set
    _accepted(tmp_path, _rows(), sha="b" * 64)
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert sorted(raw) == ["a" * 64, "b" * 64]
    assert set(raw["a" * 64]["rows"][0]) == set(ItemScores.model_fields)


def test_accept_and_gate_through_the_cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    base = eval_run(tmp_path, monkeypatch, modes="plain")
    score(base, monkeypatch)
    accepted = tmp_path / "accepted-runs.json"
    result = CliRunner().invoke(cli.app, ["eval-accept", str(base), "--accepted", str(accepted)])
    assert result.exit_code == 0, result.output
    [entry] = json.loads(accepted.read_text(encoding="utf-8")).values()
    assert entry["run"] == base.name  # the folder name only, never a local path

    same = tmp_path / "same"
    shutil.copytree(base, same)
    gate = ["eval-gate", str(same), "--accepted", str(accepted)]
    result = CliRunner().invoke(cli.app, gate)
    assert result.exit_code == 0, result.output
    assert result.output.startswith("PASS")

    # A new critical error on one item: the gate fails and names it.
    rows = load_scores(same)
    rows[0] = rows[0].model_copy(update={"failed_gates": ["omission"], "capped": True})
    (same / SCORECARDS_NAME).write_text(
        "".join(r.model_dump_json() + "\n" for r in rows), encoding="utf-8"
    )
    result = CliRunner().invoke(cli.app, gate)
    assert result.exit_code == 1
    assert f"{rows[0].item_id} ({rows[0].pair}): omission" in result.output
    for line in (same / "results.jsonl").read_text(encoding="utf-8").splitlines():
        assert json.loads(line)["source"] not in accepted.read_text(encoding="utf-8")


def test_the_gate_refuses_a_run_scored_without_the_critic(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = eval_run(tmp_path, monkeypatch, modes="plain")
    score(base, monkeypatch)
    accepted = tmp_path / "accepted-runs.json"
    result = CliRunner().invoke(cli.app, ["eval-accept", str(base), "--accepted", str(accepted)])
    assert result.exit_code == 0, result.output
    no_critic = tmp_path / "no-critic"
    shutil.copytree(base, no_critic)
    score(no_critic, monkeypatch, extra=("--no-critic",))

    gate = ["eval-gate", str(no_critic), "--accepted", str(accepted)]
    result = CliRunner().invoke(cli.app, gate)
    assert result.exit_code == 2
    assert "critic_model: None vs" in result.output


def test_the_gate_refuses_a_test_set_with_no_accepted_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = eval_run(tmp_path, monkeypatch, modes="plain")
    score(run_dir, monkeypatch)
    missing = tmp_path / "none.json"
    result = CliRunner().invoke(cli.app, ["eval-gate", str(run_dir), "--accepted", str(missing)])
    assert result.exit_code == 2
    assert "eval-accept" in result.output


def test_the_gate_refuses_a_run_scored_with_another_scoring_method(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = eval_run(tmp_path, monkeypatch, modes="plain")
    score(base, monkeypatch)
    rescored = tmp_path / "rescored"
    shutil.copytree(base, rescored)
    # The base run was scored before the field existed (version 1, before PAR-224/PAR-225).
    record = json.loads((base / "scorecard.json").read_text(encoding="utf-8"))
    del record["scoring_method_version"]
    (base / "scorecard.json").write_text(json.dumps(record), encoding="utf-8")
    accepted = tmp_path / "accepted-runs.json"
    result = CliRunner().invoke(cli.app, ["eval-accept", str(base), "--accepted", str(accepted)])
    assert result.exit_code == 0, result.output
    [entry] = json.loads(accepted.read_text(encoding="utf-8")).values()
    assert entry["scoring"]["scoring_method_version"] == 1

    gate = ["eval-gate", str(rescored), "--accepted", str(accepted)]
    result = CliRunner().invoke(cli.app, gate)
    assert result.exit_code == 2
    assert "scoring_method_version: 3 vs 1" in result.output
