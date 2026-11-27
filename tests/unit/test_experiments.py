"""Experiment records (PAR-201): built from a scored run, compared, and text-free."""

from pathlib import Path

import pytest
from sqlalchemy import Boolean, DateTime, Float, Integer, String, Text
from typer.testing import CliRunner

from parlance import cli
from parlance.db import experiment, experiment_score
from parlance.eval import experiments_cli
from parlance.eval.experiments import (
    CONFIG_FIELDS,
    AmbiguousVariantError,
    Experiment,
    ExperimentRecord,
    ExperimentScore,
    InMemoryExperimentRepository,
    changed_fields,
    experiment_records,
    pick,
    render_show,
)
from parlance.eval.runner import ItemResult
from parlance.eval.scorecard import load_scorecard
from parlance.eval.scoring_cli import read_manifest
from tests.eval_runs import eval_run, score

MAX_NAME_LENGTH = 128


def _record(**changes: object) -> ExperimentRecord:
    base = Experiment(
        run_id="run-a",
        variant="full",
        dataset_file="test_set.tuning.jsonl",
        dataset_sha256="a" * 64,
        items=100,
        engine="llm",
        model="anthropic/claude-sonnet-5-5",
        temperature=0.0,
        prompt_template="translate.v1@8efe4b52",
        features="domain+glossary+register+context+memory",
        judge_repeats=3,
        weight_mqm=0.5,
        weight_terminology=0.3,
        weight_metric=0.2,
        critical_cap=0.0,
    )
    return ExperimentRecord(experiment=base.model_copy(update=changes), scores=[])


def test_no_text_column() -> None:
    for table in (experiment, experiment_score):
        for column in table.columns:
            assert not isinstance(column.type, Text), f"{table.name}.{column.name} is Text"
            assert isinstance(column.type, Integer | Float | Boolean | DateTime | String)
            if isinstance(column.type, String):
                assert column.type.length is not None
                assert column.type.length <= MAX_NAME_LENGTH, f"{table.name}.{column.name}"


def test_models_match_the_tables() -> None:
    generated = {"id", "recorded_at"}
    assert set(Experiment.model_fields) == set(experiment.c.keys()) - generated
    assert set(ExperimentScore.model_fields) == set(experiment_score.c.keys()) - {
        "id",
        "experiment_id",
    }
    assert set(CONFIG_FIELDS) <= set(Experiment.model_fields)


def test_the_compare_view_marks_exactly_the_fields_that_differ() -> None:
    a = _record()
    b = _record(run_id="run-b", prompt_template="translate.v2@12345678", glossary_sha256="b" * 64)
    assert changed_fields(a.experiment, b.experiment) == ["prompt_template", "glossary_sha256"]
    text = render_show(a, b)
    marked = [line.split("|")[1].strip() for line in text.splitlines() if "**changed**" in line]
    assert marked == ["prompt_template", "glossary_sha256"]
    assert changed_fields(a.experiment, a.experiment) == []
    assert "different test sets" in render_show(a, _record(run_id="c", dataset_sha256="c" * 64))
    assert "weights differ" in render_show(a, _record(run_id="c", weight_mqm=0.6))


def test_a_run_with_several_variants_needs_one_named() -> None:
    records = [_record(), _record(variant="plain")]
    assert pick(records, "run-a:plain").experiment.variant == "plain"
    with pytest.raises(AmbiguousVariantError, match="2 variants"):
        pick(records, "run-a")
    with pytest.raises(AmbiguousVariantError, match="no such variant"):
        pick(records, "run-a:google")
    assert pick(records[:1], "run-a").experiment.variant == "full"


def test_records_come_from_the_manifest_and_scorecard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = eval_run(tmp_path, monkeypatch)
    score(run_dir, monkeypatch)
    records = experiment_records(run_dir, read_manifest(run_dir), load_scorecard(run_dir))
    by_variant = {r.experiment.variant: r for r in records}
    assert set(by_variant) == {"plain", "glossary"}
    glossary = by_variant["glossary"].experiment
    assert glossary.features == "glossary"
    assert glossary.prompt_template is not None
    assert glossary.prompt_template.startswith("translate.v1@")
    assert glossary.model  # the run's LLM
    assert glossary.glossary_sha256 is not None
    assert glossary.judge_repeats == 3
    assert glossary.dataset_file == "smoke.jsonl"
    assert {s.pair for s in by_variant["plain"].scores} == {"en->th", "th->en"}
    assert changed_fields(by_variant["plain"].experiment, glossary) == ["features"]


def test_record_list_and_show_through_the_cli(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository = InMemoryExperimentRepository()
    monkeypatch.setattr(experiments_cli, "build_repository", lambda: repository)
    # One runs folder, as in runs/: a second run in the same second gets a "-2" name.
    first = eval_run(tmp_path, monkeypatch, modes="plain")
    second = eval_run(tmp_path, monkeypatch, modes="glossary")
    for run_dir in (first, second):
        score(run_dir, monkeypatch)
        result = CliRunner().invoke(cli.app, ["experiments", "record", str(run_dir)])
        assert result.exit_code == 0, result.output
    # Recording again replaces the run's rows.
    CliRunner().invoke(cli.app, ["experiments", "record", str(first)])
    assert len(repository.all()) == 2

    listed = CliRunner().invoke(cli.app, ["experiments", "list"])
    assert listed.exit_code == 0, listed.output
    assert f"{first.name}:plain" in listed.output

    shown = CliRunner().invoke(cli.app, ["experiments", "show", first.name, second.name])
    assert shown.exit_code == 0, shown.output
    assert "| features | – | glossary | **changed** |" in shown.output
    assert "**en->th**" in shown.output
    assert "**th->en**" in shown.output

    stored = repr(repository.all())
    for line in (first / "results.jsonl").read_text(encoding="utf-8").splitlines():
        result_row = ItemResult.model_validate_json(line)
        for text in (result_row.source, result_row.reference, result_row.hypothesis or ""):
            assert text not in stored


def test_record_needs_a_scored_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run_dir = eval_run(tmp_path, monkeypatch, modes="plain")
    monkeypatch.setattr(experiments_cli, "build_repository", InMemoryExperimentRepository)
    result = CliRunner().invoke(cli.app, ["experiments", "record", str(run_dir)])
    assert result.exit_code == 1
    assert "eval-score" in result.output
